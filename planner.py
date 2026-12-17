"""SuicaRecord を Zaim Web版に入力する単位（1日×1区分＝1件）にまとめる"""
import json
from dataclasses import dataclass, field
from pathlib import Path

from pdf_parser import SuicaRecord

CATEGORIES_FILE = Path(__file__).parent / "categories.json"


@dataclass(frozen=True)
class Genre:
    """Zaim の支出ジャンル。name は候補の表示名、code は右側の4桁番号"""
    name: str
    code: str


@dataclass
class Item:
    name: str
    amount: int
    comment: str = ""


@dataclass
class Entry:
    """Zaim Web版の1回の「入力する」で登録する単位"""
    date: str                       # YYYY-MM-DD
    genre: Genre
    items: list[Item] = field(default_factory=list)
    records: list[SuicaRecord] = field(default_factory=list)

    @property
    def total(self) -> int:
        return sum(i.amount for i in self.items)


def load_rules(path: Path = CATEGORIES_FILE) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _genre(d: dict) -> Genre:
    return Genre(name=d["name"], code=str(d["code"]))


def genre_for(record: SuicaRecord, rules: dict) -> tuple[Genre, str]:
    """レコードの登録先ジャンルとメモを返す。

    物販は categories.json の overrides で上書きできる:
      "2025-01-10:500"  … その日のその金額の物販だけ
      "2025-01-15"      … その日の物販すべて
    """
    if record.type in ("入", "ﾊﾞｽ等"):
        return _genre(rules["train"]), ""
    if record.type == "物販":
        ov = rules.get("overrides", {})
        hit = ov.get(f"{record.date}:{record.amount}") or ov.get(record.date)
        if hit:
            return _genre(hit), hit.get("comment", "")
        return _genre(rules["goods_default"]), ""
    raise ValueError(f"未対応の種別です: {record.type}")


def item_name(record: SuicaRecord) -> str:
    if record.type == "入":
        return f"Suica {record.entry_station}→{record.exit_station}"
    if record.type == "ﾊﾞｽ等":
        return f"Suica {record.route}"
    return "Suica物販"


# Web版に入れないもの：オートチャージはビューカード連携で振替が入る／0円は乗り換えの記録だけ
SKIP_TYPES = ("ｵｰﾄ",)
UNSUPPORTED_TYPES = ("現金",)


def build_entries(records: list[SuicaRecord], rules: dict) -> tuple[list[Entry], list[SuicaRecord], list[SuicaRecord]]:
    """(登録する Entry, 自動で飛ばすレコード, 手入力が必要なレコード) を返す"""
    entries: dict[tuple[str, str], Entry] = {}
    skipped, unsupported = [], []
    for r in records:
        if r.type in SKIP_TYPES or r.amount == 0:
            skipped.append(r)
            continue
        if r.type in UNSUPPORTED_TYPES:
            unsupported.append(r)
            continue
        genre, comment = genre_for(r, rules)
        key = (r.date, genre.code)
        e = entries.setdefault(key, Entry(date=r.date, genre=genre))
        e.items.append(Item(name=item_name(r), amount=r.amount, comment=comment))
        e.records.append(r)
    ordered = sorted(entries.values(), key=lambda e: (e.date, e.genre.code))
    return ordered, skipped, unsupported
