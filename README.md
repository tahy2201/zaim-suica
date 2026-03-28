# zaim-suica

モバイルSuicaのPDF利用明細をパースして、Zaim APIに自動登録するPythonツール。

## 背景

モバイルSuicaのZaim自動連携が不可になったため、SuicaアプリからダウンロードしたPDFを手動取り込みするCLIツールとして作成。

## 機能

- SuicaアプリのPDF明細をパース
- Zaim APIへ支出・収入・振替を自動登録
- SHA1フィンガープリントによる重複チェック
- Cloudflare R2による `state.json` のクラウド永続化（オプション）

## 種別マッピング

| Suica種別 | Zaim登録方式 |
|----------|------------|
| 入 / ＊入（電車） | 支出（交通費） |
| ﾊﾞｽ等 | 支出（交通費） |
| 物販 | 支出（設定カテゴリ） |
| 現金 | 収入（ポイントチャージ想定） |
| ｵｰﾄ | 振替（クレカ→Suica） |
| 繰 / 入金 | スキップ |

## セットアップ

### 1. 依存ライブラリのインストール

```bash
pip install -r requirements.txt
```

### 2. 環境変数の設定

```bash
cp .env.example .env
```

`.env` を編集して各値を設定する。

### 3. Zaim OAuth認証

[Zaim Developers Center](https://dev.zaim.net/) でアプリを登録し、Consumer Key/Secret を `.env` に記入後:

```bash
python main.py auth
```

表示されたトークンを `.env` の `ZAIM_ACCESS_TOKEN` / `ZAIM_ACCESS_TOKEN_SECRET` に記入。

### 4. カテゴリ・口座IDの確認

```bash
python main.py list-categories
python main.py list-accounts
```

対応するIDを `.env` に記入。

### 5. （オプション）Cloudflare R2によるstate永続化

Cloudflare Dashboard → R2 でバケット作成後、APIトークンを発行して `.env` に記入。

```bash
python main.py sync-state  # 初回同期
```

## 使い方

```bash
# 内容確認（Zaimには登録しない）
python main.py import <PDF> --dry-run

# 本番実行
python main.py import <PDF>

# 初回：既に登録済みの分をスキップして特定日以降のみ登録
python main.py import <PDF> --from 2026-03-20
```

## ファイル構成

```
├── main.py          # CLIエントリポイント
├── pdf_parser.py    # PDFパース・SuicaRecord定義
├── zaim_client.py   # Zaim API クライアント（OAuth 1.0a）
├── r2_client.py     # Cloudflare R2 クライアント（state同期）
├── requirements.txt
├── .env.example
└── state.json       # 処理済みフィンガープリント（自動生成・gitignore対象）
```
