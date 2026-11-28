import json
import os
import re
import secrets
import time
import uuid
from decimal import Decimal

import boto3
from botocore.exceptions import ClientError

UUID_V4_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.IGNORECASE,
)

MAX_QUESTION_LEN = 200
MAX_OPTION_LEN = 80
MIN_OPTIONS = 2
MAX_OPTIONS = 6

_table = None


def get_table():
    global _table
    if _table is None:
        dynamodb = boto3.resource("dynamodb")
        _table = dynamodb.Table(os.environ["TABLE_NAME"])
    return _table


def get_int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


class DecimalEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, Decimal):
            return int(obj)
        return super().default(obj)


def response(status_code: int, body: dict):
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "no-store",
        },
        "body": json.dumps(body, cls=DecimalEncoder, ensure_ascii=False),
    }


def is_valid_poll_id(poll_id: str) -> bool:
    return bool(poll_id and UUID_V4_RE.match(poll_id))


def sanitize_poll(item: dict) -> dict:
    cleaned = dict(item)
    cleaned.pop("adminToken", None)
    return cleaned


def consume_create_rate_limit(now: int) -> bool:
    """同一分内の出題数が上限（デフォルト2問/分）未満ならカウント加算して True を返す"""
    max_per_min = get_int_env("MAX_POLLS_PER_MINUTE", 2)
    minute_bucket = now // 60
    table = get_table()
    try:
        table.update_item(
            Key={"pollId": f"RATELIMIT#CREATE#{minute_bucket}"},
            UpdateExpression="SET #cnt = if_not_exists(#cnt, :zero) + :inc, #ttl = :ttl",
            ConditionExpression="attribute_not_exists(#cnt) OR #cnt < :limit",
            ExpressionAttributeNames={"#cnt": "count", "#ttl": "ttl"},
            ExpressionAttributeValues={
                ":zero": 0,
                ":inc": 1,
                ":limit": max_per_min,
                ":ttl": now + 120,
            },
        )
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def create_poll(body: dict):
    question = str(body.get("question") or "").strip()
    raw_options = body.get("options")
    if not isinstance(raw_options, list):
        return response(400, {"error": "options は配列で指定してください"})

    options = [str(o).strip() for o in raw_options if str(o).strip()]

    if not question:
        return response(400, {"error": "質問文を入力してください"})
    if len(question) > MAX_QUESTION_LEN:
        return response(400, {"error": f"質問文は{MAX_QUESTION_LEN}文字以内で入力してください"})
    if not (MIN_OPTIONS <= len(options) <= MAX_OPTIONS):
        return response(400, {"error": f"選択肢は{MIN_OPTIONS}〜{MAX_OPTIONS}個の範囲で指定してください"})
    if any(len(o) > MAX_OPTION_LEN for o in options):
        return response(400, {"error": f"各選択肢は{MAX_OPTION_LEN}文字以内で入力してください"})

    now = int(time.time())
    if not consume_create_rate_limit(now):
        max_per_min = get_int_env("MAX_POLLS_PER_MINUTE", 2)
        return response(
            429,
            {"error": f"出題の上限（{max_per_min}問/分）に達しました。1分ほど待ってから再試行してください"},
        )

    ttl_days = get_int_env("TTL_DAYS", 7)
    max_votes = get_int_env("MAX_VOTES_PER_POLL", 1000)
    poll_id = str(uuid.uuid4())
    admin_token = secrets.token_urlsafe(24)
    counts = {str(i): 0 for i in range(len(options))}

    item = {
        "pollId": poll_id,
        "question": question,
        "options": options,
        "counts": counts,
        "totalVotes": 0,
        "maxVotes": max_votes,
        "status": "OPEN",
        "adminToken": admin_token,
        "createdAt": now,
        "ttl": now + ttl_days * 86400,
    }
    get_table().put_item(Item=item)

    return response(
        201,
        {
            "pollId": poll_id,
            "adminToken": admin_token,
            "question": question,
            "options": options,
            "counts": counts,
            "totalVotes": 0,
            "maxVotes": max_votes,
            "status": "OPEN",
            "createdAt": now,
        },
    )


def get_poll(poll_id: str):
    if not is_valid_poll_id(poll_id):
        return response(404, {"error": "アンケートが見つかりません"})

    res = get_table().get_item(Key={"pollId": poll_id})
    item = res.get("Item")
    if not item:
        return response(404, {"error": "アンケートが見つかりません"})

    return response(200, sanitize_poll(item))


def vote_poll(poll_id: str, body: dict):
    if not is_valid_poll_id(poll_id):
        return response(404, {"error": "アンケートが見つかりません"})

    option_index = body.get("optionIndex")
    if not isinstance(option_index, int) or isinstance(option_index, bool) or option_index < 0:
        return response(400, {"error": "optionIndex は0以上の整数で指定してください"})

    max_votes = get_int_env("MAX_VOTES_PER_POLL", 1000)
    try:
        res = get_table().update_item(
            Key={"pollId": poll_id},
            UpdateExpression="SET counts.#idx = counts.#idx + :inc, totalVotes = totalVotes + :inc",
            ConditionExpression=(
                "#st = :open AND attribute_exists(counts.#idx) AND totalVotes < :max_votes"
            ),
            ExpressionAttributeNames={
                "#idx": str(option_index),
                "#st": "status",
            },
            ExpressionAttributeValues={
                ":inc": 1,
                ":open": "OPEN",
                ":max_votes": max_votes,
            },
            ReturnValues="ALL_NEW",
        )
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return response(
                409,
                {"error": f"受付終了済み、上限到達（{max_votes}票）、または無効な選択肢です"},
            )
        raise

    return response(200, {"message": "投票を受け付けました", "poll": sanitize_poll(res["Attributes"])})


def update_status(poll_id: str, headers: dict, body: dict):
    if not is_valid_poll_id(poll_id):
        return response(404, {"error": "アンケートが見つかりません"})

    token = headers.get("x-admin-token")
    new_status = body.get("status")

    if not token:
        return response(401, {"error": "X-Admin-Token ヘッダが必要です"})
    if new_status not in ("OPEN", "CLOSED"):
        return response(400, {"error": "status は OPEN または CLOSED を指定してください"})

    try:
        res = get_table().update_item(
            Key={"pollId": poll_id},
            UpdateExpression="SET #st = :new_st",
            ConditionExpression="adminToken = :token",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={
                ":new_st": new_status,
                ":token": token,
            },
            ReturnValues="ALL_NEW",
        )
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return response(403, {"error": "権限がないか、アンケートが存在しません"})
        raise

    return response(200, sanitize_poll(res["Attributes"]))


def lambda_handler(event, context):
    route_key = event.get("routeKey", "")
    path_params = event.get("pathParameters") or {}
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}

    raw_body = event.get("body")
    if raw_body:
        try:
            body = json.loads(raw_body)
            if not isinstance(body, dict):
                return response(400, {"error": "JSONオブジェクト形式で送信してください"})
        except json.JSONDecodeError:
            return response(400, {"error": "不正なJSON形式です"})
    else:
        body = {}

    if route_key == "POST /polls":
        return create_poll(body)
    if route_key == "GET /polls/{pollId}":
        return get_poll(path_params.get("pollId", ""))
    if route_key == "POST /polls/{pollId}/vote":
        return vote_poll(path_params.get("pollId", ""), body)
    if route_key == "PATCH /polls/{pollId}/status":
        return update_status(path_params.get("pollId", ""), headers, body)

    return response(404, {"error": "Not Found"})
