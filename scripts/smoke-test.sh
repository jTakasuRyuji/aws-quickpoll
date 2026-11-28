#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <API_ENDPOINT>"
  echo "Example: $0 https://xxxxxxxxxx.execute-api.ap-northeast-1.amazonaws.com"
  exit 1
fi

API="${1%/}"

echo "1) POST /polls (create poll)"
CREATE_RES=$(curl -sS -X POST "${API}/polls" \
  -H "Content-Type: application/json" \
  -d '{"question":"Smoke Test Question","options":["Option A","Option B","Option C"]}')
echo "${CREATE_RES}"

POLL_ID=$(python3 -c 'import json,sys; print(json.loads(sys.stdin.read())["pollId"])' <<< "${CREATE_RES}")
ADMIN_TOKEN=$(python3 -c 'import json,sys; print(json.loads(sys.stdin.read())["adminToken"])' <<< "${CREATE_RES}")

echo "2) GET /polls/${POLL_ID}"
curl -sS "${API}/polls/${POLL_ID}"
echo ""

echo "3) POST /polls/${POLL_ID}/vote (optionIndex=1)"
curl -sS -X POST "${API}/polls/${POLL_ID}/vote" \
  -H "Content-Type: application/json" \
  -d '{"optionIndex":1}'
echo ""

echo "4) PATCH /polls/${POLL_ID}/status (CLOSED)"
curl -sS -X PATCH "${API}/polls/${POLL_ID}/status" \
  -H "Content-Type: application/json" \
  -H "X-Admin-Token: ${ADMIN_TOKEN}" \
  -d '{"status":"CLOSED"}'
echo ""

echo "5) POST /polls/${POLL_ID}/vote after CLOSED (expect HTTP 409)"
HTTP_CODE=$(curl -sS -o /dev/null -w "%{http_code}" -X POST "${API}/polls/${POLL_ID}/vote" \
  -H "Content-Type: application/json" \
  -d '{"optionIndex":0}')
echo "HTTP Status: ${HTTP_CODE}"
if [[ "${HTTP_CODE}" != "409" ]]; then
  echo "ERROR: Expected 409 after closing poll"
  exit 1
fi

echo "All smoke tests passed!"
