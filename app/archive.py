# -*- coding: utf-8 -*-
"""git 에 얹기 좋은 이력 보관소."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, Sequence

from .collector import MeasuredKeyword

# 앞의 8개는 초기 형식. 뒤의 필드는 나중에 추가됐고, 예전 줄에는 없다(읽을 때 None).
#   run_id      한 번의 '순위 조회'를 묶는 ID. 같은 회차인지 시각으로 추측하지 않아도 된다
#   run_at      그 조회를 시작한 시각
#   status      found / absent / beyond / error  (app.collector 참고)
#   failed      반복 측정 중 실패한 회차 수
#   parse_mode  nclk / fallback / mixed — fallback 이 보이면 네이버 마크업이 바뀐 것
#   set_name    조회에 쓴 키워드 set 이름
#   category    키워드의 구분(경쟁사/판매/매매) — 조회 당시 값
#   bid         키워드의 입찰가(원) — 조회 당시 값. 나중에 set 을 고쳐도 이력은 그대로 남는다
FIELDS = (
    "collected_at", "keyword", "target", "rank", "total_ads", "unstable", "samples", "source",
    "run_id", "run_at", "status", "failed", "parse_mode",
    "set_name", "category", "bid",
)


def new_run_id() -> str:
    return uuid.uuid4().hex[:12]


def to_rows(
    measurements: Sequence[MeasuredKeyword],
    source: str,
    run_id: str | None = None,
    run_at: datetime | None = None,
    set_name: str | None = None,
    meta: dict[str, tuple[str, int | None]] | None = None,
) -> list[dict]:
    """수집 결과를 저장소/분석이 공통으로 쓰는 평평한 행으로 편다.

    meta: {키워드: (구분, 입찰가)} — 키워드 set 의 값을 조회 당시 그대로 남긴다.
    """
    meta = meta or {}
    run_id = run_id or new_run_id()
    if run_at is None:
        run_at = min((m.fetched_at for m in measurements), default=datetime.now())
    return [
        {
            "collected_at": m.fetched_at.isoformat(timespec="seconds"),
            "keyword": m.keyword,
            "target": tr.name,
            "rank": tr.rank,
            "total_ads": m.total_ads,
            "unstable": 1 if tr.unstable else 0,
            "samples": ",".join(str(s) for s in tr.samples),
            "source": source,
            "run_id": run_id,
            "run_at": run_at.isoformat(timespec="seconds"),
            "status": tr.status,
            "failed": tr.failed,
            "parse_mode": m.parse_mode,
            "set_name": set_name,
            "category": (meta.get(m.keyword) or ("", None))[0] or None,
            "bid": (meta.get(m.keyword) or ("", None))[1],
        }
        for m in measurements
        for tr in m.ranks
    ]


def append(path: Path, rows: Iterable[dict]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    written = 0
    with path.open("a", encoding="utf-8", newline="\n") as fp:
        for row in rows:
            fp.write(json.dumps({k: row.get(k) for k in FIELDS}, ensure_ascii=False) + "\n")
            written += 1
    return written


def load(path: Path, hours: int | None = None) -> list[dict]:
    """이력을 읽는다. 깨진 줄은 조용히 건너뛴다 — 한 줄 때문에 리포트가 죽으면 안 된다."""
    if not path.exists():
        return []
    cutoff = (
        (datetime.now() - timedelta(hours=hours)).isoformat(timespec="seconds")
        if hours
        else None
    )
    rows: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if cutoff and row.get("collected_at", "") < cutoff:
            continue
        rows.append(row)
    # 실행 시작 시각(run_at)으로 정렬한다. 한 실행의 행들은 run_at 이 같아서, 안정 정렬이
    # 파일에 적힌 순서(= 키워드 set 순서)를 그대로 지킨다. 키워드별 완료 시각으로 정렬하면
    # 먼저 끝난 키워드부터 섞여 나온다. 예전 기록(run_at 없음)은 완료 시각을 쓴다.
    rows.sort(key=lambda r: r.get("run_at") or r.get("collected_at", ""))
    return rows


def _rewrite(path: Path, rows: Iterable[dict]) -> None:
    tmp = path.with_suffix(".jsonl.tmp")
    # Path.write_text(newline=...) 는 파이썬 3.10+ 전용이라 맥 기본 3.9 에서 죽는다. open 으로 쓴다.
    with tmp.open("w", encoding="utf-8", newline="\n") as fp:
        for r in rows:
            fp.write(json.dumps({k: r.get(k) for k in FIELDS}, ensure_ascii=False) + "\n")
    tmp.replace(path)


def prune(path: Path, keep_days: int) -> int:
    """오래된 줄을 잘라낸다. 파일이 무한정 커지는 걸 막는다."""
    rows = load(path)
    cutoff = (datetime.now() - timedelta(days=keep_days)).isoformat(timespec="seconds")
    kept = [r for r in rows if r.get("collected_at", "") >= cutoff]
    if len(kept) == len(rows):
        return 0
    _rewrite(path, kept)
    return len(rows) - len(kept)


# ───────────────────────────────────────────────────────────── 실행 단위


LEGACY_GAP_SECONDS = 60


def assign_run_keys(rows: Iterable[dict]) -> list[tuple[str, dict]]:
    """각 행에 '한 번의 순위 조회'를 가리키는 키를 붙인다.

    run_id 가 있으면 그것을 쓴다. 예전 기록(run_id 없음)은 키워드마다 완료 시각이
    몇 초씩 달라, 분 단위로 자르면 14:53:59 와 14:54:00 처럼 한 실행이 둘로 쪼개진다.
    그래서 같은 업체의 기록을 시간순으로 보다가 60초 넘게 비거나, 이미 나온 키워드가
    다시 나오면(한 실행에서 키워드는 한 번뿐이다 — 연달아 누른 두 실행) 새 실행으로 본다.
    """
    rows = list(rows)
    keys: dict[int, str] = {}           # id(행) → 키. 묶을 때만 시간순으로 보고,
    last_seen: dict[str, tuple[datetime, str]] = {}   # 돌려줄 때는 들어온 순서를 지킨다
    seen_kw: dict[str, set[str]] = {}
    for r in sorted(rows, key=lambda x: x.get("collected_at") or ""):
        if r.get("run_id"):
            keys[id(r)] = str(r["run_id"])
            continue
        tgt = r.get("target") or ""
        try:
            at = datetime.fromisoformat(r.get("collected_at") or "")
        except ValueError:
            keys[id(r)] = f"{tgt}@?"
            continue
        prev = last_seen.get(tgt)
        kw = r.get("keyword") or ""
        if (prev and (at - prev[0]).total_seconds() <= LEGACY_GAP_SECONDS
                and kw not in seen_kw[prev[1]]):
            key = prev[1]
        else:
            key = f"{tgt}@{at.isoformat(timespec='seconds')}"
            seen_kw[key] = set()
        seen_kw[key].add(kw)
        last_seen[tgt] = (at, key)
        keys[id(r)] = key
    return [(keys[id(r)], r) for r in rows]


def summarize_runs(rows: Iterable[dict]) -> list[dict]:
    """이력 행을 실행 단위로 묶어 요약한다. 최근 실행이 앞에 온다."""
    groups: dict[str, list[dict]] = {}
    for key, r in assign_run_keys(rows):
        groups.setdefault(key, []).append(r)
    out = []
    for key, rs in groups.items():
        started = min((r.get("run_at") or r.get("collected_at") or "") for r in rs)
        found = [r for r in rs if r.get("rank") is not None]
        out.append({
            "key": key,
            "started": started,
            "target": rs[0].get("target") or "",
            "set_name": rs[0].get("set_name") or "",
            "source": rs[0].get("source") or "",
            "keywords": len(rs),
            "found": len(found),
            "first_page": sum(1 for r in found if r["rank"] <= 15),
            "failed": sum(1 for r in rs if r.get("status") == "error"),
        })
    out.sort(key=lambda x: x["started"], reverse=True)
    return out


def rows_of_run(rows: Iterable[dict], key: str) -> list[dict]:
    return [r for k, r in assign_run_keys(rows) if k == key]


def delete_run(path: Path, key: str) -> int:
    rows = load(path)
    kept = [r for k, r in assign_run_keys(rows) if k != key]
    removed = len(rows) - len(kept)
    if removed:
        _rewrite(path, kept)
    return removed


def clear(path: Path) -> int:
    rows = load(path)
    if rows:
        _rewrite(path, [])
    return len(rows)
