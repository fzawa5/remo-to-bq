# Remo to BQ

Nature Remo のセンサーデータを定期取得し、更新されたイベントだけを BigQuery に保存する Cloud Run Functions 用のスクリプトです。
センサー種別ごとに BigQuery テーブルを分離します。

## BigQueryテーブル設計

`sql/create_table.sql` を参照してください。

## 重複・未更新データの扱い

1回の実行で取得した `newest_events` を展開後、センサー種別ごとの各テーブルで `device_id` 単位の最大 `event_created_at` を参照します。
`event_created_at` が既存最大より**新しい場合のみ**挿入します。
同一時刻の再取得は保存されません。

## 必要な環境変数

- `NATURE_API_TOKEN` (必須): Bearer トークン
- `BQ_TABLE_HUMIDITY` (必須): `project.dataset.table`
- `BQ_TABLE_ILLUMINANCE` (必須): `project.dataset.table`
- `BQ_TABLE_MOTION` (必須): `project.dataset.table`
- `BQ_TABLE_TEMPERATURE` (必須): `project.dataset.table`
- `NATURE_API_URL` (任意): デフォルト `https://api.nature.global/1/devices`
- `REQUEST_TIMEOUT_SECONDS` (任意): デフォルト `30`

## エントリポイント

- 関数名: `collect_sensor_data`
- トリガー: HTTP（Cloud Scheduler から定期実行）

## デプロイ例

まず Secret Manager にトークンを保存します。

```bash
printf '%s' 'YOUR_BEARER_TOKEN' | \
gcloud secrets create NATURE_API_TOKEN \
  --data-file=-
```

Cloud Run Functions の実行サービスアカウントに、シークレット単位で最小権限を付与します。

```bash
gcloud secrets add-iam-policy-binding NATURE_API_TOKEN \
  --member="serviceAccount:YOUR_SERVICE_ACCOUNT_EMAIL" \
  --role="roles/secretmanager.secretAccessor"
```

その後、関数をデプロイします。

```bash
gcloud functions deploy collect_sensor_data \
  --gen2 \
  --runtime python313 \
  --region asia-northeast1 \
  --source . \
  --entry-point collect_sensor_data \
  --trigger-http \
  --set-env-vars BQ_TABLE_HUMIDITY=YOUR_PROJECT.YOUR_DATASET.humidity,BQ_TABLE_ILLUMINANCE=YOUR_PROJECT.YOUR_DATASET.illuminance,BQ_TABLE_MOTION=YOUR_PROJECT.YOUR_DATASET.motion,BQ_TABLE_TEMPERATURE=YOUR_PROJECT.YOUR_DATASET.temperature \
  --set-secrets NATURE_API_TOKEN=projects/YOUR_PROJECT/secrets/NATURE_API_TOKEN:latest
```

Cloud Scheduler で上記関数のHTTPエンドポイントを定期起動する構成にしてください。
