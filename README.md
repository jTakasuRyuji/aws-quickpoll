# AWS Serverless QuickPoll

登壇者（オーナー）がスクリーンにQRコードを表示し、聴衆がスマートフォンからワンタップで回答できる**完全サーバレス・リアルタイムアンケートアプリ**です。

待機時の固定費ゼロ・ワンコイン予算（月額数円〜数十円目安）で安全に運用できるよう、API Gateway スロットリング＋DynamoDB 条件式リミット（**出題 2問/分・投票 1,000票/問**）の2段防御を組み込んでいます。

---

## 主な特徴

- **2〜6択の柔軟なアンケート作成**: 質問文と選択肢（2〜6個）を入力し、新しい GUID（UUID v4）で即座にアンケートを開始
- **QRコード自動生成＆ライブ投票カウント**: オーナー待機画面に投票用URLのQRコードを大きく表示し、総票数を3秒ごとに自動更新
- **リアルタイム集計グラフ＆締切制御**: 結果画面で横棒グラフと割合を表示。オーナーのみが `adminToken` で受付終了／再開を切り替え可能
- **ビルド不要の軽量フロントエンド**: 単一 HTML (`frontend/index.html`) を非公開 S3 + CloudFront (OAC) から高速配信
- **いたずら・暴発対策（追加コスト $0）**:
  - 出題 (`POST /polls`): API Gateway `1 req/s (Burst 2)` ＋ DynamoDB `2問 / 分`
  - 投票 (`POST /polls/{pollId}/vote`): API Gateway `50 req/s (Burst 200)` ＋ DynamoDB 累計 `1,000票 / 問`
  - データ自動削除: DynamoDB TTL（デフォルト7日）
  - ログ自動削除: CloudWatch Logs 保持期間（デフォルト14日）
  - 任意の AWS Budgets 月額アラート（デフォルト $3）

---

## アーキテクチャ

![AWS QuickPoll Architecture](docs/images/architecture.png)

### 画面・状態遷移

![AWS QuickPoll State Flow](docs/images/state-flow.png)

詳細は [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) を参照してください。

---

## リポジトリ構成

```text
aws-quickpoll/
├── README.md                    # 本ファイル
├── LICENSE                      # MIT License
├── template.yaml                # AWS SAM (CloudFormation) テンプレート
├── samconfig.toml.example       # SAM デプロイ設定サンプル
├── backend/
│   ├── app.py                   # AWS Lambda ハンドラ (Python 3.12 / arm64)
│   └── requirements.txt
├── frontend/
│   ├── index.html               # 単一HTML SPA（作成・QR・結果・投票）
│   └── config.example.js        # APIエンドポイント設定テンプレート
├── scripts/
│   ├── deploy.sh                # デプロイ自動化スクリプト (Linux / macOS / Git Bash)
│   ├── deploy.ps1               # デプロイ自動化スクリプト (Windows PowerShell)
│   └── smoke-test.sh            # API 疎通確認スクリプト (curl)
├── tests/
│   └── test_app.py              # Lambda ユニットテスト
├── docs/
│   ├── DEPLOY_GUIDE.md          # 詳細デプロイ・運用・削除ガイド
│   ├── ARCHITECTURE.md          # アーキテクチャ・スキーマ・コスト試算詳細
│   └── images/
│       ├── architecture.png     # アーキテクチャ図
│       └── state-flow.png       # 状態遷移図（UIサンプル付）
└── .github/
    └── workflows/
        └── ci.yml               # GitHub Actions (ユニットテスト & YAML検証)
```

---

## クイックスタート

詳細な前提条件・トラブルシューティングは [docs/DEPLOY_GUIDE.md](docs/DEPLOY_GUIDE.md) を参照してください。

### 1. デプロイ（バックエンド＋フロントエンド一括）

**macOS / Linux / Git Bash:**
```bash
# 予算アラート通知を有効にする場合（任意）
export ALERT_EMAIL="your-address@example.com"

./scripts/deploy.sh aws-quickpoll
```

**Windows (PowerShell):**
```powershell
.\scripts\deploy.ps1 -StackName aws-quickpoll -AlertEmail "your-address@example.com"
```

デプロイ完了後に表示される **`Frontend URL`** (`https://xxxx.cloudfront.net`) をブラウザで開くと、そのまま利用を開始できます。

### 2. 疎通確認（任意）

```bash
./scripts/smoke-test.sh https://<API_ID>.execute-api.ap-northeast-1.amazonaws.com
```

### 3. ローカルでユニットテストを実行

```bash
pip install boto3
python -m unittest discover -s tests -v
```

---

## 月額コスト目安（東京リージョン `ap-northeast-1`）

無期限無料枠のみ適用される環境での試算です（1ドル＝155円換算）。

| 利用規模 | CloudFront / S3 | Lambda (arm64) | HTTP API | DynamoDB | 合計目安 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 月1万req（100人×月10回） | $0 | $0 | 約$0.013 | 約$0.002 | **約2〜3円 / 月** |
| 月10万req（300人×月100回） | $0 | $0 | 約$0.13 | 約$0.03 | **約25〜30円 / 月** |

---

## ライセンス

MIT License ([LICENSE](LICENSE))
