# -*- coding: utf-8 -*-
"""매칭 시험 계산 테스트 — 실제로 받아 둔 '중고차조회' 1페이지 사용."""
from __future__ import annotations

import unittest

from app.collector import CollectorError, Target
from app.matching import run_match
from tests.test_collector import BOTH, FakeCollector

HEYDEALER = Target("헤이딜러", ["헤이딜러", "heydealer"])
ENCAR = Target("엔카", ["엔카", "encar"])


class MatchingTest(unittest.TestCase):
    def test_two_heydealer_ads_and_first_rank(self):
        res = run_match("중고차조회", [HEYDEALER, ENCAR], 1, FakeCollector({"중고차조회": [BOTH]}))
        self.assertIsNone(res.error)
        self.assertEqual(len(res.rows), 15)
        hits = res.hits("헤이딜러")
        self.assertEqual([(h.rank, h.domain) for h in hits],
                         [(1, "heydealer-market.com"), (4, "heydealer.com")])
        self.assertEqual(res.first_rank("헤이딜러"), 1)      # 순위 조회와 같은 값
        self.assertEqual(res.overlaps, [])

    def test_overlapping_patterns_are_reported(self):
        loose = Target("느슨한업체", ["dealer"])               # 헤이딜러 광고를 함께 잡는 매칭어
        res = run_match("중고차조회", [HEYDEALER, loose], 1, FakeCollector({"중고차조회": [BOTH]}))
        self.assertEqual([r.rank for r in res.overlaps], [1, 4])

    def test_errors(self):
        self.assertEqual(run_match("  ", [HEYDEALER], 1).error, "키워드를 넣어 주세요.")
        res = run_match("k", [HEYDEALER], 1, FakeCollector({"k": [CollectorError("HTTP 503")]}))
        self.assertIn("503", res.error)
        res = run_match("k", [HEYDEALER], 1, FakeCollector({"k": []}))
        self.assertEqual(res.error, "이 키워드에는 파워링크 광고가 없습니다.")


if __name__ == "__main__":
    unittest.main()
