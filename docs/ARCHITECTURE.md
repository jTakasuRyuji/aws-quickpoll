# アーキテクチャ・技術設計書

## 1. システム構成

```mermaid
flowchart LR
    Owner["オーナー (PC Browser)"]
    Audience["聴衆 (Smartphones)"]

    subgraph AWS["AWS Cloud (ap-northeast-1)"]
        CF["Amazon CloudFront<br/>(OAC / PriceClass_200)"]
        S3["Amazon S3<br/>(非公開 Static SPA)"]
        APIGW["API Gateway HTTP API<br/>(CORS / Throttling)"]
        Lambda["AWS Lambda<br/>(Python 3.12 / arm64)"]
        DDB[("Amazon DynamoDB<br/>QuickPollsTable<br/>(On-Demand / TTL)")]
        Logs["CloudWatch Logs<br/>(14日保持)"]
    end

    Owner -->|"HTTPS (SPA)"| CF
    Audience -->|"HTTPS (SPA)"| CF
    CF -->|"OAC SigV4"| S3

    Owner -->|"POST /polls<br/>GET /polls/{id}<br/>PATCH /status"| APIGW
    Audience -->|"GET /polls/{id}<br/>POST /vote"| APIGW
    APIGW --> Lambda
    Lambda --> DDB
    Lambda -.-> Logs
```

---

## 2. API 仕様

| メソッド & パス | 用途 | 認証・制限 | 主なステータスコード |
| :--- | :--- | :--- | :--- |
| `POST /polls` | 新規アンケート開始（新GUID発行） | API GW: `1 req/s, Burst 2`<br>DDB: `2問 / 分` | `201`, `400`, `429` |
| `GET /polls/{pollId}` | 設問・ステータス・票数の取得 | UUID v4 形式検証（`adminToken` 除外） | `200`, `404` |
| `POST /polls/{pollId}/vote` | 投票（アトミック加算） | API GW: `50 req/s, Burst 200`<br>DDB: `OPEN` かつ `totalVotes < 1000` | `200`, `400`, `404`, `409`, `429` |
| `PATCH /polls/{pollId}/status` | 受付終了 (`CLOSED`) / 再開 (`OPEN`) | `X-Admin-Token` ヘッダ一致 | `200`, `400`, `401`, `403`, `404` |

---

## 3. DynamoDB シングルテーブル設計

テーブル `QuickPollsTable`（パーティションキー: `pollId (String)`、TTL属性: `ttl`）でアンケートデータと分単位レート制限カウンタを共存させています。

### アンケート項目 (`pollId = "<UUID v4>"`)
```json
{
  "pollId": "550e8400-e29b-41d4-a716-446655440000",
  "question": "次回の社内勉強会で取り上げてほしいテーマは？",
  "options": ["AWS サーバレス実践", "生成AI × 業務自動化", "コンテナ入門", "IaC設計"],
  "counts": { "0": 12, "1": 28, "2": 9, "3": 15 },
  "totalVotes": 64,
  "maxVotes": 1000,
  "status": "OPEN",
  "adminToken": "random-urlsafe-token",
  "createdAt": 1795750000,
  "ttl": 1796354800
}
```

### 出題レート制限項目 (`pollId = "RATELIMIT#CREATE#<epoch_minute>"`)
```json
{
  "pollId": "RATELIMIT#CREATE#29929166",
  "count": 2,
  "ttl": 1795750120
}
```
- `GET /polls/{pollId}` 等は先頭で UUID v4 正規表現チェックを行うため、外部から `RATELIMIT#...` 項目を取得・改ざんすることはできません。

---

## 4. 暴発・いたずら対策（2段防御）

AWS WAF（固定費 $5+/月）を導入せずにワンコイン予算を維持するため、入口の流量制御とデータ層の件数上限を組み合わせています。

1. **投票の同時アクセスと連打対策**
   - 1,000人が一斉にQRを読み取っても実際の投票タイミングは15〜30秒に分散するため、API Gateway `Rate 50 / Burst 200` で十分に吸収できます（瞬間的に429が返った場合もフロントエンドが1秒後に1回だけ自動リトライ）。
   - DynamoDB の `UpdateItem` 条件式で `totalVotes < 1000` と `status = "OPEN"` を同時に検証するため、並列リクエストでもカウント漏れや上限超過が起きません。
2. **新規出題のスパム対策**
   - API Gateway `Rate 1 / Burst 2` で入口の連打を遮断し、さらに DynamoDB の分単位バケットで厳密に `2問 / 分` に制限します。
3. **オーナー権限のシンプル化**
   - Cognito を省き、`POST /polls` 応答の `adminToken` をオーナーブラウザの `localStorage` に保存する方式としています。リロードしても締切権限を維持でき、`GET` API では常に `adminToken` を除外します。
