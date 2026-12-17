"""Suica PDF → Zaim Web版 取り込みツール

Zaim 公式APIは 2026-12-07 に終了したため、Playwright で Zaim Web版の記録画面に入力する。
"""
import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from pdf_parser import parse_pdf
from planner import build_entries, load_rules
from r2_client import load_r2_client

load_dotenv()

STATE_FILE = Path(__file__).parent / "state.json"


# ── 状態管理 ─────────────────────────────────────────────────────────────────

def _load_state() -> set[str]:
    if STATE_FILE.exists():
        data = json.loads(STATE_FILE.read_text())
        return set(data.get("processed_hashes", []))
    return set()


def _save_state(hashes: set[str]) -> None:
    STATE_FILE.write_text(
        json.dumps({"processed_hashes": sorted(hashes)}, ensure_ascii=False, indent=2)
    )


def _merged_state(r2) -> set[str]:
    processed = _load_state()
    if r2:
        merged = processed | r2.download_state()
        if merged != processed:
            print(f"R2からstate同期: +{len(merged - processed)}件")
        processed = merged
    return processed


# ── サブコマンド ─────────────────────────────────────────────────────────────

def cmd_sync_state() -> None:
    """ローカルのstate.jsonをR2にアップロード（初回同期・バックアップ用）"""
    r2 = load_r2_client()
    if r2 is None:
        print("[ERROR] R2の設定が .env にありませんわ", file=sys.stderr)
        sys.exit(1)
    merged = _load_state() | r2.download_state()
    r2.upload_state(merged)
    _save_state(merged)
    print(f"R2に同期完了ですわ✨ （{len(merged)}件）")


def cmd_check_ui(save_baseline: bool, headless: bool) -> None:
    from web_client import UIChanged, ZaimWeb, fail, required_genres

    rules = load_rules()
    try:
        with ZaimWeb(rules["account"], headless=headless) as web:
            web.check_ui(required_genres(rules), save_baseline=save_baseline)
    except UIChanged as e:
        fail(str(e))


def cmd_import(pdf_path: str, dry_run: bool, from_date: str | None, limit: int | None, headless: bool) -> None:
    rules = load_rules()
    records = parse_pdf(pdf_path)
    if not records:
        print("登録対象レコードがありませんでしたわ")
        return

    r2 = load_r2_client()
    processed = _merged_state(r2)

    # --from 以前のレコードは処理済み扱い（dry-run時は保存しない）
    if from_date:
        skipped = [r for r in records if r.date < from_date and r.fingerprint() not in processed]
        for r in skipped:
            processed.add(r.fingerprint())
        if skipped:
            print(f"{from_date} より前の {len(skipped)} 件をスキップしますわ")
            if not dry_run:
                _save_state(processed)

    targets = [r for r in records if r.fingerprint() not in processed]
    entries, auto_skipped, unsupported = build_entries(targets, rules)

    # オートチャージ・0円は登録しないので処理済みにする
    for r in auto_skipped:
        processed.add(r.fingerprint())
    if auto_skipped and not dry_run:
        _save_state(processed)

    print(f"処理対象: {len(targets)} 件 / 全 {len(records)} 件"
          f"（登録 {sum(len(e.records) for e in entries)} 件を {len(entries)} 回の入力にまとめます、"
          f"オートチャージ・0円 {len(auto_skipped)} 件は登録しません）")
    for r in unsupported:
        print(f"  [手入力が必要] {r.date} {r.type} {r.amount}円（このツールは未対応）")
    if not entries:
        print("登録するものはありませんでしたわ")
        return

    if limit:
        entries = entries[:limit]

    print("\n登録予定：")
    for e in entries:
        detail = ", ".join(f"{i.amount}" + (f"（{i.comment}）" if i.comment else "") for i in e.items)
        print(f"  {e.date}  {e.genre.name:<6} ¥{e.total:>6,}  [{detail}]")

    from web_client import UIChanged, ZaimWeb, fail, required_genres

    ok = 0
    try:
        with ZaimWeb(rules["account"], headless=headless) as web:
            web.check_ui(required_genres(rules))
            if dry_run:
                print("\n[DRY RUN] 画面チェックまで行いました。登録はしていませんわ")
                return
            for e in entries:
                web.add_entry(e)
                for r in e.records:
                    processed.add(r.fingerprint())
                _save_state(processed)
                if r2:
                    r2.upload_state(processed)
                ok += 1
                print(f"  ✓ {e.date}  {e.genre.name}  ¥{e.total:,}（{len(e.items)}品目）", flush=True)
    except UIChanged as ex:
        print(f"\n完了: 成功 {ok} 件 / 残り {len(entries) - ok} 件")
        fail(str(ex))
    print(f"\n完了: 成功 {ok} 件 / {len(entries)} 件")


# ── エントリポイント ──────────────────────────────────────────────────────────

def main() -> None:
    if len(sys.argv) >= 2 and not sys.argv[1].startswith("-") and sys.argv[1] not in (
        "import", "check-ui", "sync-state"
    ):
        sys.argv = [sys.argv[0], "import"] + sys.argv[1:]

    parser = argparse.ArgumentParser(description="Suica PDF → Zaim Web版 取り込み")
    sub = parser.add_subparsers(dest="cmd")

    p_check = sub.add_parser("check-ui", help="Zaimの記録画面が基準どおりか確認する")
    p_check.add_argument("--save-baseline", action="store_true", help="今の画面を基準として保存する")
    p_check.add_argument("--headless", action="store_true", help="ブラウザを表示しない（ログイン済みのとき）")

    sub.add_parser("sync-state", help="ローカルのstate.jsonとR2を同期する")

    p_import = sub.add_parser("import", help="PDFを取り込む（デフォルト）")
    p_import.add_argument("pdf", help="SuicaのPDFファイルパス")
    p_import.add_argument("--dry-run", action="store_true", help="画面チェックと登録予定の表示だけ行う")
    p_import.add_argument("--from", dest="from_date", metavar="YYYY-MM-DD", help="この日付以降のみ登録（それ以前は処理済み扱い）")
    p_import.add_argument("--limit", type=int, help="先頭からN回分の入力だけ行う（試運転用）")
    p_import.add_argument("--headless", action="store_true", help="ブラウザを表示しない（ログイン済みのとき）")

    args = parser.parse_args()
    if args.cmd == "check-ui":
        cmd_check_ui(args.save_baseline, args.headless)
    elif args.cmd == "sync-state":
        cmd_sync_state()
    elif args.cmd == "import":
        cmd_import(args.pdf, args.dry_run, args.from_date, args.limit, args.headless)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
