# zaim-suica

モバイルSuicaのPDF利用明細をパースして、Zaim Web版にPlaywrightで登録するPythonツール。

> Zaim公式APIは 2026-12-07 に終了したため、2026-12-17 にWeb版入力へ切り替えた。

## 背景

モバイルSuicaのZaim自動連携が不可になったため、SuicaアプリからダウンロードしたPDFを手動取り込みするCLIツールとして作成。

## 機能

- SuicaアプリのPDF明細をパース
- Zaim Web版（https://zaim.net/money/new）へ Playwright で支出を入力
- **1日×1カテゴリ＝1件**にまとめて入力（品目ごとに金額を入れる）
- **画面チェック**：入力の前に記録画面の構成を `ui_baseline.json` と比べ、違えば何も登録せずに止まって差分を表示
- 入力の途中でも、値が入らない・合計が合わない・「入力しました」が出ないときは止まる
- SHA1フィンガープリントによる重複チェック（`state.json` と Cloudflare R2 の和集合）

## 種別の扱い

| Suica種別 | 扱い |
|----------|------|
| 入 / ＊入（電車）、ﾊﾞｽ等 | 支出（categories.json の `train`） |
| 物販 | 支出（`overrides` で日付・金額ごとに指定、なければ `goods_default`） |
| ｵｰﾄ | 登録しない（ビューカード連携で振替が入るため） |
| 運賃0円 | 登録しない（乗り換えの記録だけ） |
| 現金 | 未対応（表示するので手入力） |
| 繰 / 入金 | スキップ |

## セットアップ

```bash
pip install -r requirements.txt
playwright install chromium   # Mac に Google Chrome があれば不要
```

`.env` は R2 の設定だけ使う（Zaim API のキー・トークンは不要。API利用規約により 2027-01-07 までに削除すること）。

### 初回：ログインと画面の基準づくり

```bash
python main.py check-ui --save-baseline
```

ブラウザが開くので Zaim にログインする（ログイン状態は `.pw-profile/` に保存され、次回から使い回す）。
Googleログインが弾かれる場合は、メールアドレスとパスワードでログインする。
画面を目で見て問題なければ、そのときの構成が `ui_baseline.json` に保存される。

## 使い方

```bash
# 画面チェックと登録予定の表示だけ（登録しない）
python main.py import <PDF> --dry-run

# 試運転：先頭の1件だけ登録
python main.py import <PDF> --limit 1

# 本番
python main.py import <PDF>

# 特定日以降のみ（それより前は処理済み扱い）
python main.py import <PDF> --from 2025-01-01
```

### 物販のカテゴリ指定（categories.json）

`categories.json` は個人の買い物の記録になるので gitignore 対象。初回は `cp categories.example.json categories.json` で作る。

```json
"overrides": {
  "2025-01-15": {"name": "飲み会など", "code": "0510"},
  "2025-01-10:500": {"name": "その他", "code": "0909", "comment": "メモに入る文字"}
}
```

`name` はカテゴリ候補の表示名、`code` はその右に出る4桁の番号（「その他」のように同名があるので番号で区別する）。

### 画面チェックで止まったら

1. 表示された差分を見て、Zaim の画面が変わったのか確認する
2. ツールの操作を直す必要があれば直す
3. 問題ないと判断したら `python main.py check-ui --save-baseline` で基準を更新する

## ファイル構成

```
├── main.py          # CLIエントリポイント
├── pdf_parser.py    # PDFパース・SuicaRecord定義
├── planner.py       # 1日×1カテゴリにまとめる・カテゴリ決定
├── web_client.py    # Zaim Web版の入力（Playwright）と画面チェック
├── categories.example.json  # categories.json のひな形
├── categories.json  # カテゴリと物販の上書き指定（gitignore対象）
├── ui_baseline.json # 画面チェックの基準（check-ui --save-baseline で作成）
├── r2_client.py     # Cloudflare R2 クライアント（state同期）
├── zaim_client.py   # 旧：Zaim API クライアント（API終了のため未使用）
├── requirements.txt
├── .env.example
├── .pw-profile/     # ブラウザのログイン状態（gitignore対象）
└── state.json       # 処理済みフィンガープリント（自動生成・gitignore対象）
```
