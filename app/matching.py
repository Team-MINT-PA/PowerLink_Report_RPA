# -*- coding: utf-8 -*-
"""매칭 시험 — 실제 네이버 광고 목록에서 각 광고가 어느 업체로 잡히는지 본다.

순위 조회는 '업체의 첫 노출 순위' 하나만 남기지만, 여기서는 목록 전체와 잡힌 업체를 보여 준다.
매칭어가 남의 광고를 잡는지(예: '다이렉트카' → '국민다이렉트카'), 한 업체의 광고가 여러 개라
어느 순위가 쓰이는지(예: 헤이딜러 판매·마켓 광고)를 확인할 때 쓴다.

화면: views/match.py(모든 사용자), views/admin.py 기준 업체(저장 전 매칭어 시험).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from .collector import PowerLinkCollector, Target


@dataclass(frozen=True)
class MatchRow:
    rank: int
    site: str
    domain: str
    title: str
    targets: tuple[str, ...]       # 이 광고를 잡은 업체들 (보통 0개 또는 1개)


@dataclass
class MatchResult:
    keyword: str
    total_ads: int
    rows: list[MatchRow] = field(default_factory=list)
    error: str | None = None
    exhausted: bool = False         # 광고 목록을 끝까지 다 봤는가

    @property
    def scanned_to(self) -> int:
        return self.rows[-1].rank if self.rows else 0

    def hits(self, name: str) -> list[MatchRow]:
        return [r for r in self.rows if name in r.targets]

    def first_rank(self, name: str) -> int | None:
        """순위 조회가 쓰는 값 — 그 업체로 잡힌 광고 중 가장 위."""
        hits = self.hits(name)
        return hits[0].rank if hits else None

    @property
    def overlaps(self) -> list[MatchRow]:
        """두 업체 이상에 동시에 잡힌 광고 — 매칭어가 겹친다는 뜻."""
        return [r for r in self.rows if len(r.targets) > 1]


def run_match(keyword: str, targets: Sequence[Target], max_pages: int = 1,
              collector: PowerLinkCollector | None = None) -> MatchResult:
    """키워드의 광고 목록을 max_pages 까지 받아 업체별로 표시한다.

    대상 업체를 넘기지 않고 수집해 조기 종료 없이 목록 전체를 본다.
    """
    keyword = (keyword or "").strip()
    if not keyword:
        return MatchResult(keyword, 0, error="키워드를 넣어 주세요.")
    collector = collector or PowerLinkCollector(max_pages=max_pages, retries=1)
    res = collector.collect_keyword(keyword, [])
    rows = [
        MatchRow(i.rank, i.site, i.domain, i.title,
                 tuple(t.name for t in targets if t.matches(i)))
        for i in res.items
    ]
    error = res.error if not rows else None
    if not rows and not error:
        error = "이 키워드에는 파워링크 광고가 없습니다."
    return MatchResult(keyword, res.total_ads, rows, error, res.exhausted)
