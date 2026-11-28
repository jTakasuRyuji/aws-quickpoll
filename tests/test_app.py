import json
import os
import sys
import unittest
from unittest.mock import patch

from botocore.exceptions import ClientError

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend")))
import app  # noqa: E402


class FakeDynamoTable:
    """In-memory mock matching the DynamoDB expressions used in backend/app.py."""

    def __init__(self):
        self.items = {}

    def put_item(self, Item):
        self.items[Item["pollId"]] = json.loads(json.dumps(Item))

    def get_item(self, Key):
        item = self.items.get(Key["pollId"])
        return {"Item": json.loads(json.dumps(item))} if item else {}

    def update_item(self, Key, UpdateExpression, ConditionExpression, ExpressionAttributeNames, ExpressionAttributeValues, ReturnValues=None):
        pk = Key["pollId"]
        item = self.items.get(pk)

        # Rate limit bucket update
        if pk.startswith("RATELIMIT#CREATE#"):
            limit = ExpressionAttributeValues[":limit"]
            current = item["count"] if item else 0
            if item and current >= limit:
                raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem")
            new_item = {"pollId": pk, "count": current + 1, "ttl": ExpressionAttributeValues[":ttl"]}
            self.items[pk] = new_item
            return {"Attributes": new_item}

        # Vote update
        if "counts.#idx" in UpdateExpression:
            idx = ExpressionAttributeNames["#idx"]
            max_votes = ExpressionAttributeValues[":max_votes"]
            if (
                not item
                or item.get("status") != ExpressionAttributeValues[":open"]
                or idx not in item.get("counts", {})
                or item.get("totalVotes", 0) >= max_votes
            ):
                raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem")
            item["counts"][idx] += 1
            item["totalVotes"] += 1
            return {"Attributes": json.loads(json.dumps(item))}

        # Status update
        if "adminToken = :token" in ConditionExpression:
            if not item or item.get("adminToken") != ExpressionAttributeValues[":token"]:
                raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem")
            item["status"] = ExpressionAttributeValues[":new_st"]
            return {"Attributes": json.loads(json.dumps(item))}

        raise NotImplementedError(UpdateExpression)


def make_event(route_key, body=None, path_params=None, headers=None):
    return {
        "routeKey": route_key,
        "body": json.dumps(body) if body is not None else None,
        "pathParameters": path_params or {},
        "headers": headers or {},
    }


class QuickPollTests(unittest.TestCase):
    def setUp(self):
        self.fake_table = FakeDynamoTable()
        self.env_patch = patch.dict(
            os.environ,
            {
                "TABLE_NAME": "QuickPollsTest",
                "TTL_DAYS": "7",
                "MAX_VOTES_PER_POLL": "3",
                "MAX_POLLS_PER_MINUTE": "2",
            },
        )
        self.env_patch.start()
        self.table_patch = patch.object(app, "get_table", return_value=self.fake_table)
        self.table_patch.start()

    def tearDown(self):
        self.table_patch.stop()
        self.env_patch.stop()

    def test_full_poll_lifecycle_and_vote_limit(self):
        # Create poll (4 options)
        res = app.lambda_handler(
            make_event("POST /polls", {"question": "好きなAWSサービスは？", "options": ["Lambda", "DynamoDB", "S3", "CloudFront"]}),
            None,
        )
        self.assertEqual(res["statusCode"], 201)
        created = json.loads(res["body"])
        poll_id = created["pollId"]
        admin_token = created["adminToken"]
        self.assertTrue(app.is_valid_poll_id(poll_id))

        # Get poll must NOT leak adminToken
        get_res = app.lambda_handler(make_event("GET /polls/{pollId}", path_params={"pollId": poll_id}), None)
        self.assertEqual(get_res["statusCode"], 200)
        fetched = json.loads(get_res["body"])
        self.assertNotIn("adminToken", fetched)
        self.assertEqual(fetched["totalVotes"], 0)

        # Vote 3 times (hits MAX_VOTES_PER_POLL=3)
        for idx in (0, 1, 1):
            v_res = app.lambda_handler(
                make_event("POST /polls/{pollId}/vote", {"optionIndex": idx}, path_params={"pollId": poll_id}),
                None,
            )
            self.assertEqual(v_res["statusCode"], 200)

        # 4th vote should be blocked with 409
        over_res = app.lambda_handler(
            make_event("POST /polls/{pollId}/vote", {"optionIndex": 2}, path_params={"pollId": poll_id}),
            None,
        )
        self.assertEqual(over_res["statusCode"], 409)

        # Verify counts
        final_poll = json.loads(
            app.lambda_handler(make_event("GET /polls/{pollId}", path_params={"pollId": poll_id}), None)["body"]
        )
        self.assertEqual(final_poll["counts"], {"0": 1, "1": 2, "2": 0, "3": 0})
        self.assertEqual(final_poll["totalVotes"], 3)

        # Close poll with invalid token -> 403
        bad_close = app.lambda_handler(
            make_event(
                "PATCH /polls/{pollId}/status",
                {"status": "CLOSED"},
                path_params={"pollId": poll_id},
                headers={"X-Admin-Token": "wrong-token"},
            ),
            None,
        )
        self.assertEqual(bad_close["statusCode"], 403)

        # Close poll with valid token -> 200
        ok_close = app.lambda_handler(
            make_event(
                "PATCH /polls/{pollId}/status",
                {"status": "CLOSED"},
                path_params={"pollId": poll_id},
                headers={"X-Admin-Token": admin_token},
            ),
            None,
        )
        self.assertEqual(ok_close["statusCode"], 200)
        self.assertEqual(json.loads(ok_close["body"])["status"], "CLOSED")

    def test_create_rate_limit_two_per_minute(self):
        payload = {"question": "Rate test", "options": ["A", "B"]}
        with patch.object(app.time, "time", return_value=1795750000):
            r1 = app.lambda_handler(make_event("POST /polls", payload), None)
            r2 = app.lambda_handler(make_event("POST /polls", payload), None)
            r3 = app.lambda_handler(make_event("POST /polls", payload), None)
            self.assertEqual(r1["statusCode"], 201)
            self.assertEqual(r2["statusCode"], 201)
            self.assertEqual(r3["statusCode"], 429)

        # Next minute should succeed again
        with patch.object(app.time, "time", return_value=1795750060):
            r4 = app.lambda_handler(make_event("POST /polls", payload), None)
            self.assertEqual(r4["statusCode"], 201)

    def test_validation_and_internal_key_protection(self):
        # Too few options
        r_few = app.lambda_handler(make_event("POST /polls", {"question": "Q", "options": ["Only 1"]}), None)
        self.assertEqual(r_few["statusCode"], 400)

        # Too many options
        r_many = app.lambda_handler(
            make_event("POST /polls", {"question": "Q", "options": ["1", "2", "3", "4", "5", "6", "7"]}),
            None,
        )
        self.assertEqual(r_many["statusCode"], 400)

        # Cannot fetch internal RATELIMIT key via GET /polls/{pollId}
        r_internal = app.lambda_handler(
            make_event("GET /polls/{pollId}", path_params={"pollId": "RATELIMIT#CREATE#12345"}),
            None,
        )
        self.assertEqual(r_internal["statusCode"], 404)


if __name__ == "__main__":
    unittest.main()
