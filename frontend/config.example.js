// デプロイスクリプト (scripts/deploy.sh または scripts/deploy.ps1) が
// CloudFormation Outputs の ApiEndpoint を読み取って frontend/config.js を自動生成します。
// 手動デプロイする場合はこのファイルを frontend/config.js にコピーして URL を設定してください。
window.QUICKPOLL_CONFIG = {
  apiEndpoint: "https://YOUR_API_ID.execute-api.ap-northeast-1.amazonaws.com"
};
