"""Zaim Web版（https://zaim.net/money/new）へ Playwright で支出を入力するクライアント

公式APIは 2026-12-07 に終了したため、Web版の画面を操作して登録する。
画面が変わっていたら何も登録せずに止まるよう、入力の前に画面の構成を基準と比べる。
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

from planner import Entry, Genre

NEW_URL = "https://zaim.net/money/new"
PROFILE_DIR = Path(__file__).parent / ".pw-profile"
BASELINE_FILE = Path(__file__).parent / "ui_baseline.json"
LOGIN_TIMEOUT_MS = 5 * 60 * 1000


class UIChanged(Exception):
    """画面の構成が基準と違う、または操作の結果が想定と違う"""


# ── 画面の構成（シグネチャ）────────────────────────────────────────────────
# クラス名の末尾のハッシュ（___2DX3K など）はビルドごとに変わるので落として比べる。
_SIGNATURE_JS = r"""
() => {
  const q = s => document.querySelector(s);
  const qa = s => [...document.querySelectorAll(s)];
  const cls = el => el ? [...el.classList].map(c => c.replace(/___[A-Za-z0-9_-]+$/, '')).sort().join(' ') : null;
  const text = document.body.innerText;
  const amount = q('form input[name=amount]');
  const calc = amount ? amount.parentElement.querySelector('[class*="CalculatorField-module__calculator"]') : null;
  const picker = q('[class*="DatePicker-module__datePicker"]');
  const submit = q('form input[type=submit]');
  return {
    page_title_has_input: document.title.includes('家計簿を入力'),
    form_count: qa('form').length,
    tabs: ['支出', '収入', '振替'].filter(t => text.includes(t)),
    field_labels: ['品目名', 'カテゴリ', '金額', 'メモ', '合計金額', '出金元', '全体のカテゴリ', '日付', 'お店'].filter(t => text.includes(t)),
    item_rows: qa('form input[name=item_name]').length,
    item_name_class: cls(q('form input[name=item_name]')),
    category_input_class: cls(q('form input[class*="ItemForm-module__itemInput"]:not([name])')),
    amount_class: cls(amount),
    amount_readonly: amount ? amount.readOnly : null,
    calculator_class: cls(calc),
    calculator_buttons: calc ? [...calc.querySelectorAll('button')].map(b => b.innerText.trim()) : null,
    calculator_result_class: calc ? cls(calc.querySelector('input')) : null,
    comment_class: cls(q('form input[name=comment]')),
    combobox_label: !!q('form [class*="ComboBox-module__label"]'),
    combobox_supplement: !!q('form [class*="ComboBox-module__supplement"]'),
    account_select_class: cls(q('form select')),
    overall_category_input: !!q('form input[placeholder="全品目一括上書"]'),
    shop_input: !!q('form input[placeholder="お店名を入力"]'),
    date_input_class: cls(q('form input[name=date]')),
    date_picker_parts: picker ? ['colLeft', 'colCenter', 'colRight', 'date___'].filter(p => picker.querySelector(`[class*="DatePicker-module__${p}"]`)) : null,
    submit_value: submit ? submit.value : null,
  };
}
"""

_GENRES_JS = r"""
() => {
  const row = document.querySelector('form input[class*="ItemForm-module__itemInput"]:not([name])');
  let box = row; while (box && !box.querySelector('[class*="ComboBox-module__label"]')) box = box.parentElement;
  if (!box) return [];
  return [...box.querySelectorAll('[class*="ComboBox-module__label"]')].map(l => {
    const s = l.parentElement.querySelector('[class*="ComboBox-module__supplement"]');
    return [l.innerText.trim(), s ? s.innerText.trim() : ''];
  });
}
"""

_ACCOUNTS_JS = r"""() => [...document.querySelectorAll('form select option')].map(o => o.text.trim())"""


def _diff(base: dict, cur: dict) -> list[str]:
    out = []
    for k in sorted(set(base) | set(cur)):
        if base.get(k) != cur.get(k):
            out.append(f"  - {k}: 基準={base.get(k)!r} / 今回={cur.get(k)!r}")
    return out


class ZaimWeb:
    def __init__(self, account: str, headless: bool = False):
        self.account = account
        self.headless = headless
        self._pw = None
        self._ctx = None
        self.page = None

    # ── 起動・ログイン ──────────────────────────────────────────────────
    def __enter__(self) -> "ZaimWeb":
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        opts = dict(user_data_dir=str(PROFILE_DIR), headless=self.headless,
                    locale="ja-JP", viewport={"width": 1280, "height": 900})
        try:
            # 手元の Chrome を使うと Google ログインが通りやすい
            self._ctx = self._pw.chromium.launch_persistent_context(channel="chrome", **opts)
        except Exception:
            self._ctx = self._pw.chromium.launch_persistent_context(**opts)
        self.page = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        self.page.set_default_timeout(15000)
        return self

    def __exit__(self, *exc) -> None:
        try:
            if self._ctx:
                self._ctx.close()
        finally:
            if self._pw:
                self._pw.stop()

    def open_form(self) -> None:
        """記録画面を開く。ログイン画面に飛ばされたら、手でログインし終えるのを待つ"""
        p = self.page
        p.goto(NEW_URL, wait_until="domcontentloaded")
        if not p.url.startswith(NEW_URL):
            if self.headless:
                raise UIChanged("ログインが切れています。--headless を外して実行し、開いた画面でログインしてください")
            print("\n[ログイン待ち] 開いたブラウザで Zaim にログインしてください（5分待ちます）…", flush=True)
            p.wait_for_url(re.compile(r"^https://zaim\.net/"), timeout=LOGIN_TIMEOUT_MS)
            p.goto(NEW_URL, wait_until="domcontentloaded")
            if not p.url.startswith(NEW_URL):
                raise UIChanged(f"ログイン後に記録画面を開けませんでした（{p.url}）")
            print("ログインできましたわ✨", flush=True)
        p.wait_for_selector("form input[name=item_name]")
        p.wait_for_timeout(500)

    # ── 画面チェック ────────────────────────────────────────────────────
    def signature(self) -> dict:
        p = self.page
        p.locator("form input[name=date]").click()
        p.wait_for_timeout(300)
        # 開いた日付ピッカーはそのままでよい（入力の前に画面を開き直す）
        return p.evaluate(_SIGNATURE_JS)

    def check_ui(self, required: list[Genre], save_baseline: bool = False) -> None:
        """基準と比べて違えば UIChanged。save_baseline=True なら今の画面を基準として保存する"""
        self.open_form()
        sig = self.signature()
        if save_baseline:
            BASELINE_FILE.write_text(json.dumps(sig, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"画面の基準を保存しましたわ → {BASELINE_FILE.name}")
        if not BASELINE_FILE.exists():
            raise UIChanged("画面の基準（ui_baseline.json）がありません。画面を目で確認してから "
                            "`python main.py check-ui --save-baseline` を実行してください")
        base = json.loads(BASELINE_FILE.read_text(encoding="utf-8"))
        problems = _diff(base, sig)

        accounts = self.page.evaluate(_ACCOUNTS_JS)
        if self.account not in accounts:
            problems.append(f"  - 出金元の候補に「{self.account}」がありません")
        genres = {tuple(g) for g in self.page.evaluate(_GENRES_JS)}
        for g in required:
            if (g.name, g.code) not in genres:
                problems.append(f"  - カテゴリの候補に「{g.name}（{g.code}）」がありません")

        if problems:
            raise UIChanged("Zaim の記録画面が基準と違うので止めましたわ：\n" + "\n".join(problems))
        print("画面チェック OK ですわ💯", flush=True)

    # ── 入力 ────────────────────────────────────────────────────────────
    def _select_account(self) -> None:
        sel = self.page.locator("form select").first
        sel.select_option(label=self.account)
        got = sel.evaluate("s => s.options[s.selectedIndex].text.trim()")
        if got != self.account:
            raise UIChanged(f"出金元を「{self.account}」にできませんでした（{got}）")

    def _set_date(self, ymd: str) -> None:
        p = self.page
        y, m, d = (int(x) for x in ymd.split("-"))
        p.locator("form input[name=date]").click()
        picker = p.locator('[class*="DatePicker-module__datePicker"]').first
        picker.wait_for(state="visible")
        for _ in range(36):
            head = picker.locator('[class*="DatePicker-module__colCenter"]').inner_text().strip()
            mm = re.match(r"(\d{4})年(\d{1,2})月", head)
            if not mm:
                raise UIChanged(f"日付ピッカーの見出しが読めません（{head!r}）")
            cur = int(mm.group(1)) * 12 + int(mm.group(2))
            want = y * 12 + m
            if cur == want:
                break
            part = "colLeft" if cur > want else "colRight"
            picker.locator(f'[class*="DatePicker-module__{part}"]').click()
            p.wait_for_timeout(150)
        else:
            raise UIChanged(f"日付ピッカーで {y}年{m}月 にたどり着けませんでした")
        picker.locator('[class*="DatePicker-module__date___"]').filter(
            has_text=re.compile(rf"^\s*{d}\s*$")).first.click()
        p.wait_for_timeout(200)
        val = p.locator("form input[name=date]").input_value()
        if not val.startswith(f"{y}年{m}月{d}日"):
            raise UIChanged(f"日付を {ymd} にできませんでした（{val}）")

    def _row(self, kind: str, i: int):
        sel = {
            "name": "form input[name=item_name]",
            "category": 'form input[class*="ItemForm-module__itemInput"]:not([name])',
            "amount": "form input[name=amount]",
            "comment": "form input[name=comment]",
        }[kind]
        loc = self.page.locator(sel)
        if loc.count() <= i:
            raise UIChanged(f"{i + 1}行目の入力欄（{kind}）がありません")
        return loc.nth(i)

    def _set_text(self, kind: str, i: int, value: str) -> None:
        el = self._row(kind, i)
        el.click()
        el.fill(value)
        if el.input_value() != value:
            raise UIChanged(f"{i + 1}行目の{kind}に {value!r} を入れられませんでした")

    def _set_category(self, i: int, g: Genre) -> None:
        p = self.page
        el = self._row("category", i)
        el.click()
        el.fill("")
        el.type(g.name, delay=30)
        p.wait_for_timeout(300)
        # 見えている候補の中から、名前と4桁番号が両方一致するものを選ぶ
        found = p.evaluate(
            r"""([name, code]) => {
                document.querySelectorAll('[data-zs-target]').forEach(e => e.removeAttribute('data-zs-target'));
                const hit = [...document.querySelectorAll('form [class*="ComboBox-module__label"]')].filter(l =>
                    l.offsetParent !== null && l.innerText.trim() === name &&
                    ((l.parentElement.querySelector('[class*="ComboBox-module__supplement"]') || {}).innerText || '').trim() === code);
                if (hit.length !== 1) return hit.length;
                hit[0].setAttribute('data-zs-target', '1');
                return 1;
            }""", [g.name, g.code])
        if found != 1:
            raise UIChanged(f"{i + 1}行目のカテゴリ候補「{g.name}（{g.code}）」が{found}件見つかりました（1件のはず）")
        p.locator("[data-zs-target]").click()
        p.wait_for_timeout(200)
        if el.input_value() != g.name:
            raise UIChanged(f"{i + 1}行目のカテゴリを「{g.name}」にできませんでした（{el.input_value()}）")

    def _set_amount(self, i: int, amount: int) -> None:
        p = self.page
        el = self._row("amount", i)
        calc = el.locator("xpath=..").locator('[class*="CalculatorField-module__calculator"]')
        # カテゴリ選択の直後は1回目のクリックが吸われることがあるので、電卓が開くまで押し直す
        for _ in range(3):
            el.click()
            p.wait_for_timeout(250)
            if calc.is_visible():
                break
        else:
            raise UIChanged(f"{i + 1}行目の金額の電卓が開きませんでした")
        p.keyboard.type(str(amount), delay=40)
        p.keyboard.press("Enter")
        p.wait_for_timeout(250)
        if el.input_value().replace(",", "") != str(amount):
            raise UIChanged(f"{i + 1}行目の金額を {amount} にできませんでした（{el.input_value()}）")

    def _total(self) -> int:
        m = re.search(r"合計金額\s*¥\s*([\d,]+)", self.page.locator("form").inner_text())
        if not m:
            raise UIChanged("合計金額が読めません")
        return int(m.group(1).replace(",", ""))

    def add_entry(self, e: Entry) -> None:
        """1件入力して「入力する」を押す。成功の表示が出なければ UIChanged"""
        p = self.page
        self.open_form()
        self._select_account()
        self._set_date(e.date)
        for i, it in enumerate(e.items):
            self._set_text("name", i, it.name)
            self._set_category(i, e.genre)
            self._set_amount(i, it.amount)
            if it.comment:
                self._set_text("comment", i, it.comment)
        if self._total() != e.total:
            raise UIChanged(f"合計金額が合いません（画面 {self._total()} / 予定 {e.total}）。登録せずに止めます")
        p.locator("form input[type=submit]").click()
        try:
            p.get_by_text("入力しました").first.wait_for(state="visible", timeout=15000)
        except Exception as ex:
            raise UIChanged("「入力する」を押した後に「入力しました」が出ませんでした。"
                            "Zaim の履歴で、この日の記録が入ったか確認してください") from ex


def required_genres(rules: dict) -> list[Genre]:
    gs = {Genre(rules["train"]["name"], str(rules["train"]["code"])),
          Genre(rules["goods_default"]["name"], str(rules["goods_default"]["code"]))}
    for v in rules.get("overrides", {}).values():
        gs.add(Genre(v["name"], str(v["code"])))
    return sorted(gs, key=lambda g: g.code)


def fail(msg: str) -> None:
    print(f"\n[STOP] {msg}", file=sys.stderr)
    sys.exit(2)
