# CLAUDE.md

## プロジェクト概要

SuicaアプリのPDF明細 → Zaim API で支出登録するPythonツール。
ローカルMacでコマンド実行。state.jsonはCloudflare R2で永続化。

## アーキテクチャ

```
pdf_parser.py   PDFテキスト抽出（pdfplumber）→ SuicaRecord
zaim_client.py  Zaim OAuth 1.0a + 支出/収入/振替 API
r2_client.py    Cloudflare R2（boto3 S3互換）でstate.json同期
main.py         CLI（argparse）・全体制御
```

## 重要な実装メモ

### PDFフォーマット
- 残高は `\3,066` 形式（バックスラッシュ + 数字）→ regex で `\\([\d,]+)`
- 「地 押上」のようにスペース入り駅名あり → lazy regex で正しく処理済み
- 年情報なし → ファイル名 `_YYYYMMDD_` から推定（開始月以上→開始年、未満→翌年）

### Zaim API
- OAuthエンドポイントは **v2**（v1は404）
  - Request token: `https://api.zaim.net/v2/auth/request`
  - Access token: `https://api.zaim.net/v2/auth/access`
- 支出: POST `/v2/home/money/payment`
- 収入: POST `/v2/home/money/income`
- 振替: POST `/v2/home/money/transfer`

### state管理
- フィンガープリント: `SHA1(date|type|entry|exit|route|amount|balance)`
- ローカル `state.json` と R2 の和集合でマージ（どちらかにあれば処理済み扱い）
- R2未設定時はローカルのみで動作

### .envの主要設定値
- `ZAIM_TRANSPORT_CATEGORY_ID=103` / `GENRE_ID=10301`（電車）
- `ZAIM_GOODS_CATEGORY_ID=199` / `GENRE_ID=19905`（未分類）
- `ZAIM_SUICA_ACCOUNT_ID=18539228`（モバイルSuica）
- `ZAIM_AUTO_CHARGE_ACCOUNT_ID=18539215`（ビューカード ビックカメラSuicaカード）

## CLIコマンド

```bash
python main.py auth                            # OAuth認証（初回）
python main.py list-categories                 # カテゴリ一覧
python main.py list-accounts                   # 口座一覧
python main.py import <PDF> --dry-run          # 確認のみ
python main.py import <PDF>                    # 本番実行
python main.py import <PDF> --from YYYY-MM-DD  # 特定日以降のみ登録
python main.py sync-state                      # ローカルstateをR2に同期
```

## 注意事項

- `.env` / `state.json` / `*.pdf` は `.gitignore` 対象
- Cloudflare Workers Python外部パッケージは現時点（2026-03）未対応のため、Worker全処理化は将来対応
