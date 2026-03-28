"""Suica PDF利用明細パーサー"""
import re
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pdfplumber


@dataclass
class SuicaRecord:
    date: str                        # YYYY-MM-DD
    type: str                        # 入, ﾊﾞｽ等, 物販, 現金, ｵｰﾄ
    entry_station: Optional[str]     # 入場駅（入タイプのみ）
    exit_station: Optional[str]      # 出場駅（入タイプのみ）
    route: Optional[str]             # 路線名（ﾊﾞｽ等タイプのみ）
    amount: int                      # 利用額（正の整数、円）
    balance: int                     # 残高（円）
    raw: str                         # デバッグ用生テキスト

    def fingerprint(self) -> str:
        key = f"{self.date}|{self.type}|{self.entry_station}|{self.exit_station}|{self.route}|{self.amount}|{self.balance}"
        return hashlib.sha1(key.encode()).hexdigest()

    def place(self) -> str:
        if self.type == "入":
            return f"{self.entry_station}→{self.exit_station}"
        if self.type in ("ﾊﾞｽ等", "ｵｰﾄ"):
            return self.route or ""
        return ""

    def name(self) -> str:
        if self.type in ("入", "ﾊﾞｽ等"):
            return f"Suica {self.place()}"
        if self.type == "ｵｰﾄ":
            return f"Suicaオートチャージ（{self.route}）"
        if self.type == "現金":
            return "Suicaポイントチャージ"
        return "Suica物販"

    def comment(self) -> str:
        if self.type == "物販":
            return "Suica物販"
        return ""


_SKIP_PREFIXES = ("繰", "入金")

# 入・＊入（電車）: 入 <入場駅> 出 <出場駅> \残高 -金額
_RE_TRAIN = re.compile(
    r"^(入|＊入) (.+?) 出 (.+?) \\([\d,]+) (-[\d,]+)$"
)
# ﾊﾞｽ等: ﾊﾞｽ等 <路線> \残高 -金額
_RE_BUS = re.compile(
    r"^ﾊﾞｽ等 (.+?) \\([\d,]+) (-[\d,]+)$"
)
# 物販: 物販 \残高 -金額
_RE_GOODS = re.compile(
    r"^物販 \\([\d,]+) (-[\d,]+)$"
)
# 現金チャージ（ポイント等）: 現金 \残高 +金額
_RE_CASH = re.compile(
    r"^現金 \\([\d,]+) \+([\d,]+)$"
)
# オートチャージ（クレカ→Suica振替）: ｵｰﾄ <駅名> \残高 +金額
_RE_AUTO = re.compile(
    r"^ｵｰﾄ (.+?) \\([\d,]+) \+([\d,]+)$"
)


def _parse_filename_start(filename: str) -> tuple[int, int]:
    """ファイル名から開始年月を取得。例: JE..._20250926_... → (2025, 9)"""
    m = re.search(r"_(\d{4})(\d{2})\d{2}_", filename)
    if m:
        return int(m.group(1)), int(m.group(2))
    return 2025, 1


def _year_for_month(month: int, start_year: int, start_month: int) -> int:
    """月から年を決定。開始月より小さければ翌年。"""
    return start_year if month >= start_month else start_year + 1


def _to_int(s: str) -> int:
    return int(s.replace(",", ""))


def _parse_line(line: str, start_year: int, start_month: int) -> Optional[SuicaRecord]:
    if not re.match(r"^\d{2} \d{2} ", line):
        return None

    m = re.match(r"^(\d{2}) (\d{2}) (.+)$", line)
    if not m:
        return None

    month, day = int(m.group(1)), int(m.group(2))
    rest = m.group(3)
    year = _year_for_month(month, start_year, start_month)
    date = f"{year}-{month:02d}-{day:02d}"

    # スキップ
    for prefix in _SKIP_PREFIXES:
        if rest.startswith(prefix):
            return None

    # 電車
    mt = _RE_TRAIN.match(rest)
    if mt:
        return SuicaRecord(
            date=date,
            type="入",
            entry_station=mt.group(2).strip(),
            exit_station=mt.group(3).strip(),
            route=None,
            amount=abs(_to_int(mt.group(5))),
            balance=_to_int(mt.group(4)),
            raw=line,
        )

    # バス
    mb = _RE_BUS.match(rest)
    if mb:
        return SuicaRecord(
            date=date,
            type="ﾊﾞｽ等",
            entry_station=None,
            exit_station=None,
            route=mb.group(1).strip(),
            amount=abs(_to_int(mb.group(3))),
            balance=_to_int(mb.group(2)),
            raw=line,
        )

    # 物販
    mg = _RE_GOODS.match(rest)
    if mg:
        return SuicaRecord(
            date=date,
            type="物販",
            entry_station=None,
            exit_station=None,
            route=None,
            amount=abs(_to_int(mg.group(2))),
            balance=_to_int(mg.group(1)),
            raw=line,
        )

    # 現金チャージ（ポイント→Suica、収入として登録）
    mc = _RE_CASH.match(rest)
    if mc:
        return SuicaRecord(
            date=date,
            type="現金",
            entry_station=None,
            exit_station=None,
            route=None,
            amount=_to_int(mc.group(2)),
            balance=_to_int(mc.group(1)),
            raw=line,
        )

    # オートチャージ（クレカ→Suica振替）: group(1)=駅名, group(2)=残高, group(3)=金額
    ma = _RE_AUTO.match(rest)
    if ma:
        return SuicaRecord(
            date=date,
            type="ｵｰﾄ",
            entry_station=None,
            exit_station=None,
            route=ma.group(1).strip(),
            amount=_to_int(ma.group(3)),
            balance=_to_int(ma.group(2)),
            raw=line,
        )

    return None


def parse_pdf(pdf_path: str) -> list[SuicaRecord]:
    """PDFを読み込んでSuicaRecordのリストを返す（古い順）"""
    path = Path(pdf_path)
    start_year, start_month = _parse_filename_start(path.name)
    records = []

    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages:
            text = page.extract_text()
            if not text:
                continue
            for line in text.splitlines():
                record = _parse_line(line.strip(), start_year, start_month)
                if record:
                    records.append(record)

    return records
