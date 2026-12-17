# CLAUDE.md

## プロジェクト概要

SuicaアプリのPDF明細 → Zaim Web版に Playwright で支出登録するPythonツール。
Zaim公式APIは 2026-12-07 に終了（410 Gone）。2026-12-17 にWeb版入力へ移行。
ローカルMacでコマンド実行。state.jsonはCloudflare R2で永続化。

## アーキテクチャ

```
pdf_parser.py   PDFテキスト抽出（pdfplumber）→ SuicaRecord
planner.py      SuicaRecord → Entry（1日×1カテゴリ）、categories.json でカテゴリ決定
web_client.py   Zaim Web版の入力（Playwright）・画面チェック（ui_baseline.json と比較）
r2_client.py    Cloudflare R2（boto3 S3互換）でstate.json同期
main.py         CLI（argparse）・全体制御
zaim_client.py  旧API用（未使用）
```

## 重要な実装メモ

### PDFフォーマット
- 残高は `\3,066` 形式（バックスラッシュ + 数字）→ regex で `\\([\d,]+)`
- 「地 押上」のようにスペース入り駅名あり → lazy regex で正しく処理済み
- 年情報なし → ファイル名 `_YYYYMMDD_` から推定（開始月以上→開始年、未満→翌年）

### Zaim Web版の記録画面（2026-12 時点）
- URL: https://zaim.net/money/new 。ログイン切れは id.kufu.jp に飛ぶ
- 品目行は最初3行、最後の行に品目名を入れると1行増える
- カテゴリ欄は文字を入れると候補が絞られる。候補は `ComboBox-module__label`（名前）＋ `ComboBox-module__supplement`（4桁番号）。同名（その他）があるので番号で選ぶ
- 金額欄は readonly。クリックで電卓（`CalculatorField-module__calculator`）が開き、キーボードで数字→Enterで確定。カテゴリ選択の直後は1回目のクリックが吸われる
- 日付はピッカー（`DatePicker-module__colLeft/colCenter/colRight/date`）。JSの click() では反応せず、実クリックが必要
- 出金元は select（モバイルSuica）
- 「入力する」で画面が再読み込みされ「入力しました」が出る
- 複数カテゴリを1件に混ぜると、履歴一覧では先頭のカテゴリだけが表示されるので、1件＝1カテゴリにしている
- クラス名末尾のハッシュ（___2DX3K など）はビルドで変わるので、前方一致で扱う

### state管理
- フィンガープリント: `SHA1(date|type|entry|exit|route|amount|balance)`
- ローカル `state.json` と R2 の和集合でマージ（どちらかにあれば処理済み扱い）
- R2未設定時はローカルのみで動作

### 設定
- `categories.json`: 出金元・電車・物販の既定・物販の上書き
- `.env`: R2 の設定のみ使用（Zaim API のキー・トークンは 2027-01-07 までに削除する）

## CLIコマンド

```bash
python main.py check-ui [--save-baseline]                 # 画面チェック（基準の保存）
python main.py import <PDF> --dry-run                     # 画面チェック＋登録予定の表示
python main.py import <PDF> [--from YYYY-MM-DD] [--limit N]  # 本番
python main.py sync-state                                 # ローカルstateとR2を同期
```

## 注意事項

- `.env` / `state.json` / `*.pdf` / `.pw-profile/` / `categories.json` は `.gitignore` 対象（リポジトリは public。個人の日付・金額・買い物の中身をコミットしない）
- 画面チェックで止まったら、差分を確認してから `check-ui --save-baseline` で基準を更新する
