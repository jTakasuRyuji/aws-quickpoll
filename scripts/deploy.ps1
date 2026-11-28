param(
  [string]$StackName = "aws-quickpoll",
  [string]$Region = "ap-northeast-1",
  [string]$AlertEmail = "",
  [int]$MonthlyBudgetUsd = 3,
  [int]$PollTtlDays = 7,
  [int]$LogRetentionDays = 14,
  [int]$MaxVotesPerPoll = 1000,
  [int]$MaxPollsPerMinute = 2
)

$ErrorActionPreference = "Stop"

Write-Host "==> [1/4] Building SAM application..." -ForegroundColor Cyan
sam build

Write-Host "==> [2/4] Deploying CloudFormation stack: $StackName ($Region)..." -ForegroundColor Cyan
$overrides = @(
  "PollTtlDays=$PollTtlDays",
  "LogRetentionDays=$LogRetentionDays",
  "MaxVotesPerPoll=$MaxVotesPerPoll",
  "MaxPollsPerMinute=$MaxPollsPerMinute",
  "MonthlyBudgetUsd=$MonthlyBudgetUsd"
)
if ($AlertEmail -ne "") {
  $overrides += "AlertEmail=$AlertEmail"
}

sam deploy `
  --stack-name $StackName `
  --region $Region `
  --capabilities CAPABILITY_IAM `
  --resolve-s3 `
  --no-fail-on-empty-changeset `
  --parameter-overrides ($overrides -join " ")

Write-Host "==> [3/4] Fetching stack outputs & generating frontend/config.js..." -ForegroundColor Cyan
function Get-StackOutput([string]$Key) {
  return (aws cloudformation describe-stacks `
    --stack-name $StackName `
    --region $Region `
    --query "Stacks[0].Outputs[?OutputKey=='$Key'].OutputValue" `
    --output text).Trim()
}

$apiEndpoint   = Get-StackOutput "ApiEndpoint"
$bucketName    = Get-StackOutput "FrontendBucketName"
$distId        = Get-StackOutput "CloudFrontDistributionId"
$cloudFrontUrl = Get-StackOutput "CloudFrontUrl"

@"
window.QUICKPOLL_CONFIG = {
  apiEndpoint: "$apiEndpoint"
};
"@ | Set-Content -Path "frontend/config.js" -Encoding UTF8

Write-Host "==> [4/4] Uploading frontend to s3://$bucketName & invalidating CloudFront..." -ForegroundColor Cyan
aws s3 cp frontend/index.html "s3://$bucketName/index.html" `
  --cache-control "no-cache, no-store, must-revalidate" `
  --content-type "text/html; charset=utf-8"

aws s3 cp frontend/config.js "s3://$bucketName/config.js" `
  --cache-control "no-cache, no-store, must-revalidate" `
  --content-type "application/javascript; charset=utf-8"

aws cloudfront create-invalidation `
  --distribution-id $distId `
  --paths "/index.html" "/config.js" | Out-Null

Write-Host ""
Write-Host "============================================================" -ForegroundColor Green
Write-Host " Deploy completed!" -ForegroundColor Green
Write-Host " Frontend URL : $cloudFrontUrl"
Write-Host " API Endpoint : $apiEndpoint"
Write-Host " S3 Bucket    : $bucketName"
Write-Host "============================================================" -ForegroundColor Green
