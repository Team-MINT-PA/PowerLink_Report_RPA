# -*- coding: utf-8 -*-
"""키워드 set 저장소.

기능 업데이트 요구사항정의서(2026-11-24) ③:
    '키워드 / 구분 / 입찰가' 를 set 으로 저장해 두고 불러와서 쓴다.
    구분은 경쟁사 / 판매 / 매매 중 하나, 입찰가는 원 단위 숫자이고 set 안에서 고칠 수 있다.
    순위 검색은 키워드 기준이고, 구분·입찰가는 결과에 같이 붙어 나오기만 한다.

파일은 프로젝트 루트의 keyword_sets.json 하나다. config.json 처럼 메모장으로 고쳐도 된다.

    {
      "sets": [
        {"name": "엔카_파워링크 기본 set",
         "rows": [{"keyword": "내차팔기", "category": "판매", "bid": 1200}, ...]}
      ]
    }
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .config import DEFAULT_KEYWORDS, ROOT

SETS_PATH = ROOT / "keyword_sets.json"
CATEGORIES = ("경쟁사", "판매", "매매")
DEFAULT_SET_NAME = "기본 set"

_lock = threading.Lock()


@dataclass
class KeywordRow:
    keyword: str
    category: str = ""          # CATEGORIES 중 하나, 또는 미지정("")
    bid: int | None = None      # 원 단위. 모르면 None

    def to_dict(self) -> dict:
        return {"keyword": self.keyword, "category": self.category, "bid": self.bid}


@dataclass
class KeywordSet:
    name: str
    rows: list[KeywordRow] = field(default_factory=list)

    @property
    def keywords(self) -> list[str]:
        """조회할 키워드. 같은 키워드가 두 줄 있어도 한 번만 조회한다(순서 유지)."""
        return list(dict.fromkeys(r.keyword for r in self.rows))


# ──────────────────────────────────────────────────────────────── 값 정리


# 네이버 파워링크 입찰가 범위. 이 밖의 숫자는 입찰가가 아니라 다른 열(전화번호·ID 등)일
# 가능성이 높으므로 입찰가로 읽지 않는다.
BID_MIN, BID_MAX = 70, 100_000
# 인정하는 형식: 1200 / 1,200 / 1200원 / 1,200원 (엑셀 숫자 셀의 1200.0 포함)
_BID_RE = re.compile(r"^(\d{1,3}(?:,\d{3})+|\d+)(?:\.0+)?\s*원?$")

BID_BAD_FORMAT = "형식"   # 숫자 외 글자가 섞임 (예: 'abc12', '010-1234-5678')
BID_OUT_OF_RANGE = "범위"  # 70원 ~ 100,000원 밖


def check_bid(raw) -> tuple[int | None, str | None]:
    """(입찰가, 문제). 빈 값은 (None, None), 읽을 수 없으면 (None, 사유).

    예전에는 글자 속 숫자를 모두 이어 붙였다. 그래서 'abc12' 가 12원,
    '010-1234-5678' 이 01012345678원이 됐다. 이제는 형식과 범위를 모두 본다.
    """
    if raw is None or isinstance(raw, bool):
        return None, (BID_BAD_FORMAT if isinstance(raw, bool) else None)
    if isinstance(raw, (int, float)):
        if raw != raw:  # NaN
            return None, None
        if float(raw) != int(raw):
            return None, BID_BAD_FORMAT
        value = int(raw)
    else:
        text = str(raw).strip()
        if not text or text.lower() in ("nan", "none"):
            return None, None
        m = _BID_RE.match(text)
        if not m:
            return None, BID_BAD_FORMAT
        value = int(m.group(1).replace(",", ""))
    if not BID_MIN <= value <= BID_MAX:
        return None, BID_OUT_OF_RANGE
    return value, None


def parse_bid(raw) -> int | None:
    """입찰가로 읽을 수 있으면 원 단위 정수, 아니면 None."""
    return check_bid(raw)[0]


def parse_category(raw) -> str:
    text = "" if raw is None or raw != raw else str(raw).strip()
    return text if text in CATEGORIES else ""


def clean_rows(rows: Iterable[dict]) -> list[KeywordRow]:
    """화면 편집기나 파일에서 온 행을 정리한다. 키워드가 빈 줄은 버린다."""
    out: list[KeywordRow] = []
    for r in rows:
        kw = r.get("keyword")
        kw = "" if kw is None or kw != kw else str(kw).strip()
        if not kw:
            continue
        out.append(KeywordRow(kw, parse_category(r.get("category")), parse_bid(r.get("bid"))))
    return out


def format_bid(bid: int | None) -> str:
    """결과 표 표기. 1200 → '1,200원', 없으면 빈칸."""
    return "" if bid is None else f"{bid:,}원"


# ──────────────────────────────────────────────────────────────── 읽기/쓰기


def _seed(keywords: Iterable[str] | None = None) -> list[KeywordSet]:
    """파일이 없을 때의 첫 set. 기존 키워드 목록을 구분·입찰가 없이 옮긴다."""
    kws = list(keywords) if keywords else list(DEFAULT_KEYWORDS)
    return [KeywordSet(DEFAULT_SET_NAME, [KeywordRow(k) for k in kws])]


def load(path: Path | None = None, seed_keywords: Iterable[str] | None = None) -> list[KeywordSet]:
    """set 목록을 읽는다. 파일이 없거나 깨졌으면 첫 set 을 만들어 돌려준다."""
    path = path or SETS_PATH
    with _lock:
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                sets = [
                    KeywordSet(str(s["name"]).strip(), clean_rows(s.get("rows") or []))
                    for s in raw.get("sets", [])
                    if str(s.get("name", "")).strip()
                ]
                if sets:
                    return sets
            except (json.JSONDecodeError, OSError, AttributeError, TypeError, KeyError):
                # 깨진 파일은 덮어쓰지 않는다. 손으로 고치다 실수한 것일 수 있다.
                return _seed(seed_keywords)
        sets = _seed(seed_keywords)
        _write(path, sets)
        return sets


def _write(path: Path, sets: list[KeywordSet]) -> None:
    data = {"sets": [{"name": s.name, "rows": [r.to_dict() for r in s.rows]} for s in sets]}
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)  # 쓰는 도중 꺼져도 원본이 반쯤 잘리지 않게


def save_set(name: str, rows: Iterable[dict], path: Path | None = None) -> KeywordSet:
    """set 하나를 저장한다. 같은 이름이 있으면 덮어쓰고, 없으면 맨 뒤에 추가한다."""
    path = path or SETS_PATH
    name = name.strip()
    if not name:
        raise ValueError("set 이름이 비어 있습니다.")
    new = KeywordSet(name, clean_rows(rows))
    sets = load(path)
    with _lock:
        for i, s in enumerate(sets):
            if s.name == name:
                sets[i] = new
                break
        else:
            sets.append(new)
        _write(path, sets)
    return new


def delete_set(name: str, path: Path | None = None) -> None:
    path = path or SETS_PATH
    sets = load(path)
    remaining = [s for s in sets if s.name != name]
    if not remaining:
        raise ValueError("마지막 set 은 지울 수 없습니다.")
    with _lock:
        _write(path, remaining)


def rename_set(old: str, new: str, path: Path | None = None) -> None:
    path = path or SETS_PATH
    new = new.strip()
    if not new:
        raise ValueError("새 이름이 비어 있습니다.")
    sets = load(path)
    if any(s.name == new for s in sets):
        raise ValueError(f"'{new}' 이름의 set 이 이미 있습니다.")
    for s in sets:
        if s.name == old:
            s.name = new
            break
    else:
        raise ValueError(f"'{old}' set 을 찾을 수 없습니다.")
    with _lock:
        _write(path, sets)


# ──────────────────────────────────────────────────────── 엑셀 가져오기/내보내기
# 열 이름은 정의서의 '키워드 / 구분 / 입찰가' 를 기본으로, 흔한 변형도 받아 준다.
_COLUMN_ALIASES = {
    "keyword": ("키워드", "keyword", "검색어"),
    "category": ("구분", "category", "분류"),
    "bid": ("입찰가", "bid", "입찰금액", "입찰가(원)"),
}


@dataclass
class ImportResult:
    rows: list[KeywordRow]
    bad_bids: list[tuple[int, str]] = field(default_factory=list)  # (엑셀 행 번호, 사유)
    unknown_categories: int = 0     # 구분 칸에 값은 있는데 경쟁사/판매/매매가 아님
    numeric_keywords: int = 0       # 숫자만 있는 키워드 — 행 번호·ID 열을 고른 건 아닌지
    skipped: int = 0                # 키워드가 빈 행

    @property
    def suspicious(self) -> bool:
        """절반 이상이 이상하면 열을 잘못 고른 것으로 본다."""
        n = max(1, len(self.rows))
        return self.numeric_keywords * 2 >= n or len(self.bad_bids) * 2 >= n


def detect_columns(columns) -> dict[str, object]:
    """머리글에서 '키워드 / 구분 / 입찰가'(또는 흔한 변형)를 찾는다. 못 찾은 항목은 빠진다.

    **추측하지 않는다.** 예전에는 키워드 머리글이 없으면 앞의 세 열을 순서대로
    키워드·구분·입찰가로 읽었는데, 엉뚱한 파일(행 번호·전화번호·계정 열)도 그럴듯한
    set 이 돼 버렸다. 못 찾으면 화면에서 사용자가 열을 직접 고른다.
    """
    by_name = {str(c).strip().lower(): c for c in columns}
    found: dict[str, object] = {}
    for field_name, aliases in _COLUMN_ALIASES.items():
        for a in aliases:
            if a.lower() in by_name:
                found[field_name] = by_name[a.lower()]
                break
    return found


def import_table(table, mapping: dict[str, object | None], first_data_row: int = 2) -> ImportResult:
    """표를 키워드 행으로 바꾼다.

    mapping: {"keyword": 열, "category": 열 또는 None, "bid": 열 또는 None}
    first_data_row: 첫 데이터 줄의 엑셀 행 번호(머리글이 있으면 2, 없으면 1) — 경고에 쓴다.
    """
    kw_col = mapping.get("keyword")
    if kw_col is None:
        raise ValueError("키워드 열을 골라야 합니다.")
    cat_col, bid_col = mapping.get("category"), mapping.get("bid")
    result = ImportResult(rows=[])
    for offset, rec in enumerate(table.to_dict("records")):
        kw = rec.get(kw_col)
        kw = "" if kw is None or kw != kw else str(kw).strip()
        if not kw:
            result.skipped += 1
            continue
        raw_cat = rec.get(cat_col) if cat_col is not None else None
        category = parse_category(raw_cat)
        if not category and raw_cat is not None and raw_cat == raw_cat and str(raw_cat).strip():
            result.unknown_categories += 1
        bid = None
        if bid_col is not None:
            bid, problem = check_bid(rec.get(bid_col))
            if problem:
                result.bad_bids.append((first_data_row + offset, problem))
        if re.fullmatch(r"[\d\s.,\-]+", kw):
            result.numeric_keywords += 1
        result.rows.append(KeywordRow(kw, category, bid))
    return result


def rows_from_table(table) -> list[KeywordRow]:
    """머리글로 열을 찾을 수 있는 표만 바로 읽는다. 키워드 열을 못 찾으면 오류."""
    mapping = detect_columns(table.columns)
    if "keyword" not in mapping:
        raise ValueError("머리글에서 '키워드' 열을 찾지 못했습니다.")
    return import_table(table, mapping).rows


def to_table_records(rows: Iterable[KeywordRow]) -> list[dict]:
    """엑셀로 내보낼 행. 열 이름은 정의서와 같게."""
    return [{"키워드": r.keyword, "구분": r.category, "입찰가": r.bid} for r in rows]
