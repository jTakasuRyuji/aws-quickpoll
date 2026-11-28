#!/usr/bin/env bash
set -euo pipefail

STACK_NAME="${1:-aws-quickpoll}"
REGION="${AWS_REGION:-ap-northeast-1}"
ALERT_EMAIL="${ALERT_EMAIL:-}"
MONTHLY_BUDGET_USD="${MONTHLY_BUDGET_USD:-3}"
POLL_TTL_DAYS="${POLL_TTL_DAYS:-7}"
LOG_RETENTION_DAYS="${LOG_RETENTION_DAYS:-14}"
MAX_VOTES_PER_POLL="${MAX_VOTES_PER_POLL:-1000}"
MAX_POLLS_PER_MINUTE="${MAX_POLLS_PER_MINUTE:-2}"

echo "==> [1/4] Building SAM application..."
sam build

echo "==> [2/4] Deploying CloudFormation stack: ${STACK_NAME} (${REGION})..."
PARAM_OVERRIDES="PollTtlDays=${POLL_TTL_DAYS} LogRetentionDays=${LOG_RETENTION_DAYS} MaxVotesPerPoll=${MAX_VOTES_PER_POLL} MaxPollsPerMinute=${MAX_POLLS_PER_MINUTE} MonthlyBudgetUsd=${MONTHLY_BUDGET_USD}"
if [[ -n "${ALERT_EMAIL}" ]]; then
  PARAM_OVERRIDES="${PARAM_OVERRIDES} AlertEmail=${ALERT_EMAIL}"
fi

sam deploy \
  --stack-name "${STACK_NAME}" \
  --region "${REGION}" \
  --capabilities CAPABILITY_IAM \
  --resolve-s3 \
  --no-fail-on-empty-changeset \
  --parameter-overrides ${PARAM_OVERRIDES}

echo "==> [3/4] Fetching stack outputs & generating frontend/config.js..."
get_output() {
  aws cloudformation describe-stacks \
    --stack-name "${STACK_NAME}" \
    --region "${REGION}" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" \
    --output text
}

API_ENDPOINT="$(get_output ApiEndpoint)"
BUCKET_NAME="$(get_output FrontendBucketName)"
DIST_ID="$(get_output CloudFrontDistributionId)"
CLOUDFRONT_URL="$(get_output CloudFrontUrl)"

cat > frontend/config.js <<EOF
window.QUICKPOLL_CONFIG = {
  apiEndpoint: "${API_ENDPOINT}"
};
EOF

echo "==> [4/4] Uploading frontend to s3://${BUCKET_NAME} & invalidating CloudFront..."
aws s3 cp frontend/index.html "s3://${BUCKET_NAME}/index.html" \
  --cache-control "no-cache, no-store, must-revalidate" \
  --content-type "text/html; charset=utf-8"

aws s3 cp frontend/config.js "s3://${BUCKET_NAME}/config.js" \
  --cache-control "no-cache, no-store, must-revalidate" \
  --content-type "application/javascript; charset=utf-8"

aws cloudfront create-invalidation \
  --distribution-id "${DIST_ID}" \
  --paths "/index.html" "/config.js" > /dev/null

echo ""
echo "============================================================"
echo " Deploy completed!"
echo " Frontend URL : ${CLOUDFRONT_URL}"
echo " API Endpoint : ${API_ENDPOINT}"
echo " S3 Bucket    : ${BUCKET_NAME}"
echo "============================================================"
