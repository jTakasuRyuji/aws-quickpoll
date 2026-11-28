# デプロイ・運用ガイド (AWS QuickPoll)

本ガイドでは、ローカル環境から AWS への初回デプロイ、動作確認、カスタマイズ、およびリソースの完全削除（クリーンアップ）までの手順を解説します。

---

## 1. 前提条件

以下がローカルPCにインストール・設定済みであることを確認してください。

| ツール | 確認コマンド | 備考 |
| :--- | :--- | :--- |
| **AWS CLI v2** | `aws --version` | `aws configure` で認証情報とリージョン (`ap-northeast-1`) を設定済み |
| **AWS SAM CLI** | `sam --version` | v1.100 以降推奨 |
| **Python 3.12** | `python3.12 --version` | Lambda ランタイム (`python3.12`) と**同じバージョン**が必要（`sam build` はバージョン一致を検証する。3.13 等では不可）。ユニットテスト用も兼ねる |
| **Git** | `git --version` | GitHub 連携用 |

認証確認：
```bash
aws sts get-caller-identity
```

---

## 2. GitHub への登録手順

展開したディレクトリを新規 GitHub リポジトリにプッシュする場合の例です。

```bash
cd aws-quickpoll
git init -b main
git add .
git commit -m "feat: initial AWS Serverless QuickPoll release"

# GitHub CLI (gh) を使う場合
gh repo create aws-quickpoll --public --source=. --remote=origin --push

# または手動でリモートを追加する場合
# git remote add origin https://github.com/<YOUR_USER>/aws-quickpoll.git
# git push -u origin main
```

> **注意:** `frontend/config.js` と `samconfig.toml` は `.gitignore` により除外されているため、デプロイ固有のURLやアカウント設定が誤って公開リポジトリへコミットされることはありません。

---

## 3. AWS への初回デプロイ

### 方法A: 自動デプロイスクリプトを使う（推奨）

SAM のビルド・デプロイ、CloudFormation Outputs の取得、`frontend/config.js` の生成、S3 アップロード、CloudFront キャッシュ無効化までを1コマンドで実行します。

**macOS / Linux / Git Bash:**
```bash
# 予算アラートメールを受け取りたい場合のみ設定（任意）
export ALERT_EMAIL="you@example.com"
export MONTHLY_BUDGET_USD=3

chmod +x scripts/deploy.sh scripts/smoke-test.sh
./scripts/deploy.sh aws-quickpoll
```

**Windows (PowerShell):**
```powershell
.\scripts\deploy.ps1 `
  -StackName aws-quickpoll `
  -Region ap-northeast-1 `
  -AlertEmail "you@example.com" `
  -MonthlyBudgetUsd 3
```

### 方法B: 手動で1ステップずつデプロイする

```bash
# 1. ビルド
sam build

# 2. デプロイ（対話形式）
sam deploy --guided

# 3. 出力された ApiEndpoint を frontend/config.js に書き込む
cp frontend/config.example.js frontend/config.js
# -> frontend/config.js 内の apiEndpoint を書き換え

# 4. S3 へアップロード
aws s3 cp frontend/index.html s3://<FrontendBucketName>/index.html \
  --cache-control "no-cache, no-store, must-revalidate" \
  --content-type "text/html; charset=utf-8"

aws s3 cp frontend/config.js s3://<FrontendBucketName>/config.js \
  --cache-control "no-cache, no-store, must-revalidate" \
  --content-type "application/javascript; charset=utf-8"

# 5. CloudFront キャッシュ無効化
aws cloudfront create-invalidation \
  --distribution-id <CloudFrontDistributionId> \
  --paths "/index.html" "/config.js"
```

---

## 4. デプロイパラメータ一覧

`template.yaml` で変更可能なパラメータです。

| パラメータ名 | デフォルト値 | 説明 |
| :--- | :--- | :--- |
| `CorsAllowOrigin` | `""`（空欄） | 空欄時は自動生成された CloudFront URL のみ許可。ローカル開発時のみ `*` 等を指定 |
| `PollTtlDays` | `7` | DynamoDB のアンケートデータ自動削除日数（1〜90日） |
| `LogRetentionDays` | `14` | Lambda の CloudWatch Logs 保持日数 |
| `MaxVotesPerPoll` | `1000` | 1問あたりの最大投票数 |
| `MaxPollsPerMinute` | `2` | 1分間あたりの最大新規出題数 |
| `AlertEmail` | `""`（空欄） | 指定した場合のみ AWS Budgets の月額通知を作成 |
| `MonthlyBudgetUsd` | `3` | AWS Budgets の月額閾値（USD / アカウント全体） |

---

## 5. 動作確認

1. デプロイ完了時に表示された **`Frontend URL`** (`https://xxxx.cloudfront.net`) をPCブラウザで開きます。
2. 質問文と選択肢（2〜6個）を入力し、「新GUIDでアンケートを開始」をクリックします。
3. 表示された QR コードをスマートフォンで読み取り、選択肢をタップして「投票する」を押します。
4. PC側の総票数が3秒以内に `+1` されること、「結果画面へ遷移」で棒グラフが表示されることを確認します。
5. 「受付を締め切る」を押した後、別ブラウザ／シークレットウィンドウから同じ投票URLを開き「受付終了」と表示されることを確認します。

API 単体の自動確認を行う場合：
```bash
./scripts/smoke-test.sh https://<API_ID>.execute-api.ap-northeast-1.amazonaws.com
```

---

## 6. クリーンアップ（完全削除手順）

S3 バケット内にファイルが残っていると CloudFormation スタックの削除が失敗するため、**先に S3 バケットを空にしてから**スタックを削除してください。

```bash
STACK_NAME="aws-quickpoll"
REGION="ap-northeast-1"

# 1. バケット名を取得して空にする
BUCKET=$(aws cloudformation describe-stacks \
  --stack-name "${STACK_NAME}" \
  --region "${REGION}" \
  --query "Stacks[0].Outputs[?OutputKey=='FrontendBucketName'].OutputValue" \
  --output text)

aws s3 rm "s3://${BUCKET}" --recursive

# 2. スタック削除
sam delete --stack-name "${STACK_NAME}" --region "${REGION}"
```

> **注意（SAM 管理バケットについて）:** `sam deploy --resolve-s3` が使う管理バケット `aws-sam-cli-managed-default-samclisourcebucket-*` はスタックの外にあるため、上記の手順では削除されません。残しておいて問題ありません。もしこのバケットも削除した場合は、次回デプロイ時に自動では再作成されず `S3 Bucket does not exist` で失敗します（復旧方法は「7. トラブルシューティング」を参照）。

---

## 7. トラブルシューティング

* **画面上部に「APIエンドポイントが未設定です」と表示される**
  - `frontend/config.js` が S3 へアップロードされていないか、CloudFront に古い 404 キャッシュが残っています。`scripts/deploy.sh` を再実行するか、CloudFront で `/config.js` の Invalidation を実行してください。
* **ブラウザコンソールで CORS エラーが出る**
  - CloudFront URL 以外のオリジン（例：`http://localhost:8080`）からアクセスしています。CloudFront URL からアクセスするか、開発時のみ `CorsAllowOrigin='*'` でデプロイしてください。
* **新規作成時に「出題の上限（2問/分）に達しました」と表示される**
  - 暴発防止のレート制限が正常に機能しています。1分ほど待ってから再試行してください。上限を変更したい場合は `MaxPollsPerMinute` パラメータを変更して再デプロイします。
* **CloudFront で `/vote/{id}` をリロードすると画面が表示されない**
  - `template.yaml` の `CustomErrorResponses`（403/404 → `/index.html` 200）が反映されているか確認してください。初回作成直後はエッジ伝播に数分かかる場合があります。
* **`sam build` が Python のバージョン不一致で失敗する（CloudShell 利用時など）**
  - 症状: `PythonPipBuilder:Validation - Binary validation failed for python ... did not satisfy constraints for runtime: python3.12`
  - 原因: `sam build` は、ビルド環境の Python が `template.yaml` の Lambda ランタイム（`python3.12`）と一致することを要求する。AWS CloudShell のデフォルト Python は 3.13 系のため、そのままでは失敗する（ローカルPCでも同様に、ランタイムと一致するバージョンが必要）。
  - 対処（CloudShell）: `sudo dnf install -y python3.12 python3.12-pip`
  - 注意: CloudShell で dnf により入れたパッケージは、永続化されるホームディレクトリの外にあるため、環境が再作成されると消える。その場合は同じコマンドで入れ直す。
    - `python3.12-pip` も必須。本体だけを入れると、次に `Failed to find a Python runtime containing pip on the PATH` で失敗する。
* **CloudFront 作成時に「Your account must be verified」でスタック作成が失敗する**
  - 症状: `AWS::CloudFront::Distribution` が 403 で失敗し、`Your account must be verified before you can add new CloudFront resources` と表示される。スタックはロールバックされる。
  - 原因: アカウントが未確認の状態では、新規の CloudFront ディストリビューションを作成できない（テンプレートや IAM の問題ではない。同時に表示される IAM ロール等の失敗は `Resource creation cancelled`、つまり巻き添え）。
  - 対処: AWS Support に「アカウントと請求」のケースを起票し、アカウント確認を依頼する。確認完了後、ロールバック済みスタックを削除してから再デプロイする。
* **デプロイ時に `S3 Bucket does not exist` で失敗する（SAM 管理バケット削除後）**
  - 症状: `Managed S3 bucket: aws-sam-cli-managed-default-samclisourcebucket-*` と表示された直後、`Unable to upload artifact ... S3 Bucket does not exist` で終了する。
  - 原因: `--resolve-s3` が使う管理バケットの名前はアカウントとリージョンから決定的に決まるが、バケットを削除済みの場合、SAM はこの流れでは再作成しない。
  - 対処: 同名のバケットを手動で作成し、バージョニングを有効化してから再デプロイする。
    ```bash
    aws s3 mb s3://aws-sam-cli-managed-default-samclisourcebucket-<hash> --region ap-northeast-1
    aws s3api put-bucket-versioning --bucket aws-sam-cli-managed-default-samclisourcebucket-<hash> --versioning-configuration Status=Enabled
    ```
