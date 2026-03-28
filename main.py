"""Suica PDF → Zaim 自動取り込みツール"""
import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from pdf_parser import SuicaRecord, parse_pdf
from r2_client import load_r2_client
from zaim_client import ZaimClient, auth_flow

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


# ── 設定読み込み ─────────────────────────────────────────────────────────────

def _require_env(key: str) -> str:
    val = os.getenv(key, "").strip()
    if not val:
        print(f"[ERROR] .env に {key} が設定されていませんわ", file=sys.stderr)
        sys.exit(1)
    return val


def _load_client() -> ZaimClient:
    return ZaimClient(
        consumer_key=_require_env("ZAIM_CONSUMER_KEY"),
        consumer_secret=_require_env("ZAIM_CONSUMER_SECRET"),
        access_token=_require_env("ZAIM_ACCESS_TOKEN"),
        access_token_secret=_require_env("ZAIM_ACCESS_TOKEN_SECRET"),
    )


def _category_ids_for(record: SuicaRecord) -> tuple[int, int]:
    if record.type in ("入", "ﾊﾞｽ等"):
        cat = int(_require_env("ZAIM_TRANSPORT_CATEGORY_ID"))
        genre = int(_require_env("ZAIM_TRANSPORT_GENRE_ID"))
    else:
        cat = int(_require_env("ZAIM_GOODS_CATEGORY_ID"))
        genre = int(_require_env("ZAIM_GOODS_GENRE_ID"))
    return cat, genre


def _account_id() -> int | None:
    val = os.getenv("ZAIM_SUICA_ACCOUNT_ID", "").strip()
    return int(val) if val else None


def _auto_charge_account_id() -> int | None:
    val = os.getenv("ZAIM_AUTO_CHARGE_ACCOUNT_ID", "").strip()
    return int(val) if val else None


# ── サブコマンド ─────────────────────────────────────────────────────────────

def cmd_auth() -> None:
    consumer_key = _require_env("ZAIM_CONSUMER_KEY")
    consumer_secret = _require_env("ZAIM_CONSUMER_SECRET")
    token, secret = auth_flow(consumer_key, consumer_secret)
    print("\n以下を .env に追記してください：")
    print(f"ZAIM_ACCESS_TOKEN={token}")
    print(f"ZAIM_ACCESS_TOKEN_SECRET={secret}")


def cmd_list_categories() -> None:
    client = _load_client()
    categories = client.list_categories()
    genres = client.list_genres()

    genre_map: dict[int, list] = {}
    for g in genres:
        genre_map.setdefault(g["category_id"], []).append(g)

    print(f"{'ID':>6}  カテゴリ名")
    print("-" * 40)
    for c in categories:
        print(f"{c['id']:>6}  {c['name']}")
        for g in genre_map.get(c["id"], []):
            print(f"  {g['id']:>6}    └ {g['name']}")


def cmd_sync_state() -> None:
    """ローカルのstate.jsonをR2にアップロード（初回同期・バックアップ用）"""
    r2 = load_r2_client()
    if r2 is None:
        print("[ERROR] R2の設定が .env にありませんわ", file=sys.stderr)
        sys.exit(1)
    local = _load_state()
    r2_hashes = r2.download_state()
    merged = local | r2_hashes
    r2.upload_state(merged)
    print(f"R2に同期完了ですわ✨ （{len(merged)}件）")


def cmd_list_accounts() -> None:
    client = _load_client()
    accounts = client.list_accounts()
    print(f"{'ID':>6}  口座名")
    print("-" * 30)
    for a in accounts:
        print(f"{a['id']:>6}  {a['name']}")


def cmd_import(pdf_path: str, dry_run: bool, from_date: str | None = None) -> None:
    records = parse_pdf(pdf_path)
    if not records:
        print("登録対象レコードがありませんでしたわ")
        return

    # ローカル + R2 の state をマージ
    r2 = load_r2_client()
    processed = _load_state()
    if r2:
        r2_hashes = r2.download_state()
        merged = processed | r2_hashes
        if merged != processed:
            print(f"R2からstate同期: +{len(merged - processed)}件")
        processed = merged

    # --from 以前のレコードは処理済み扱いにして state に保存（dry-run時は保存しない）
    if from_date:
        skipped = [r for r in records if r.date < from_date]
        if skipped:
            for r in skipped:
                processed.add(r.fingerprint())
            if not dry_run:
                _save_state(processed)
            print(f"{from_date} より前の {len(skipped)} 件をスキップしますわ")

    targets = [r for r in records if r.fingerprint() not in processed]

    if not targets:
        print(f"全 {len(records)} 件は処理済みですわ（重複スキップ）")
        return

    print(f"処理対象: {len(targets)} 件 / 全 {len(records)} 件")

    _LABELS = {"入": "交通費", "ﾊﾞｽ等": "交通費", "物販": "物販", "現金": "収入(ポイント)", "ｵｰﾄ": "振替(オートチャージ)"}

    if dry_run:
        print("\n[DRY RUN] 以下を登録予定：")
        for r in targets:
            label = _LABELS.get(r.type, r.type)
            print(f"  {r.date}  {r.amount:>5}円  {r.place() or r.name():30}  [{label}]")
        return

    client = _load_client()
    account_id = _account_id()
    auto_id = _auto_charge_account_id()
    ok, ng = 0, 0

    for r in targets:
        try:
            if r.type == "現金":
                client.register_income(
                    amount=r.amount,
                    date=r.date,
                    category_id=19,
                    to_account_id=account_id,
                    comment="Suicaポイントチャージ",
                )
            elif r.type == "ｵｰﾄ":
                client.register_transfer(
                    amount=r.amount,
                    date=r.date,
                    from_account_id=auto_id,
                    to_account_id=account_id,
                    comment="Suicaオートチャージ",
                )
            else:
                cat_id, genre_id = _category_ids_for(r)
                client.register_payment(
                    amount=r.amount,
                    date=r.date,
                    category_id=cat_id,
                    genre_id=genre_id,
                    from_account_id=account_id,
                    name=r.name(),
                    place=r.place(),
                    comment=r.comment(),
                )
            processed.add(r.fingerprint())
            _save_state(processed)
            if r2:
                r2.upload_state(processed)
            label = _LABELS.get(r.type, r.type)
            print(f"  ✓ {r.date}  {r.amount:>5}円  {r.place() or r.name()}  [{label}]")
            ok += 1
        except Exception as e:
            print(f"  ✗ {r.date}  {r.amount:>5}円  {r.place() or r.name()}  → {e}")
            ng += 1

    print(f"\n完了: 成功 {ok} 件 / 失敗 {ng} 件")


# ── エントリポイント ──────────────────────────────────────────────────────────

def main() -> None:
    # 短縮形: python main.py <PDF> [--dry-run]
    if len(sys.argv) >= 2 and not sys.argv[1].startswith("-") and sys.argv[1] not in (
        "auth", "list-categories", "list-accounts", "import", "sync-state"
    ):
        sys.argv = [sys.argv[0], "import"] + sys.argv[1:]

    parser = argparse.ArgumentParser(description="Suica PDF → Zaim 自動取り込み")
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("auth", help="OAuth認証（初回のみ）")
    sub.add_parser("list-categories", help="カテゴリ・ジャンルID一覧を表示")
    sub.add_parser("list-accounts", help="口座ID一覧を表示")
    sub.add_parser("sync-state", help="ローカルのstate.jsonをR2に同期（初回・バックアップ用）")

    p_import = sub.add_parser("import", help="PDFを取り込む（デフォルト）")
    p_import.add_argument("pdf", help="SuicaのPDFファイルパス")
    p_import.add_argument("--dry-run", action="store_true", help="登録せず内容確認のみ")
    p_import.add_argument("--from", dest="from_date", metavar="YYYY-MM-DD", help="この日付以降のみ登録（それ以前は処理済み扱い）")

    args = parser.parse_args()

    if args.cmd == "auth":
        cmd_auth()
    elif args.cmd == "list-categories":
        cmd_list_categories()
    elif args.cmd == "list-accounts":
        cmd_list_accounts()
    elif args.cmd == "sync-state":
        cmd_sync_state()
    elif args.cmd == "import":
        cmd_import(args.pdf, args.dry_run, getattr(args, "from_date", None))
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
