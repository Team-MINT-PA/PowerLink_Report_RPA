# -*- coding: utf-8 -*-
"""수집기 회귀 테스트.

fixtures/ 의 HTML 은 2026-11-28 에 실제 m.ad.search.naver.com 에서 PC 크롬 UA 로
받은 응답이다('중고차팔기' 1·2페이지, '중고차조회' 1페이지). 네이버 마크업이 바뀌면 새로 받아 교체하고, 아래 기대값을
그 페이지에 맞게 고친다.

실행:  python -m unittest discover -s tests
"""
from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from app import analytics, archive
from app.collector import (
    ABSENT, BEYOND, ERROR, FOUND, PARSE_FALLBACK, PARSE_NCLK,
    CollectorError, PowerLinkCollector, Sample, Target, aggregate, measure,
)
from app import config as config_mod, keyword_sets

FIX = Path(__file__).parent / "fixtures"
P1 = (FIX / "중고차팔기_p1.html").read_text(encoding="utf-8")
P2 = (FIX / "중고차팔기_p2.html").read_text(encoding="utf-8")
# 헤이딜러 광고가 두 개 다 있는 페이지: 1위 heydealer-market.com(구매), 4위 heydealer.com(판매)
BOTH = (FIX / "중고차조회_p1.html").read_text(encoding="utf-8")

HEYDEALER = Target("헤이딜러", ["헤이딜러", "heydealer"])  # 정의서 ① 고정값
NOBODY = Target("없는업체", ["존재하지않는업체zzz"])


class FakeCollector(PowerLinkCollector):
    """네트워크 대신 정해 둔 응답을 돌려준다.

    pages: {키워드: [1페이지, 2페이지, ...]}. 원소가 예외면 그 페이지에서 실패한다.
    목록보다 뒤 페이지는 빈 응답(광고 없음)이다.
    """

    def __init__(self, pages: dict, **kw):
        kw.setdefault("delay_range", (0, 0))
        super().__init__(**kw)
        self.pages = pages

    def _fetch(self, keyword: str, page: int) -> str:
        seq = self.pages.get(keyword, [])
        if page > len(seq):
            return ""
        got = seq[page - 1]
        if isinstance(got, Exception):
            raise got
        return got


class ParseTest(unittest.TestCase):
    def test_page1_absolute_ranks(self):
        items, total = PowerLinkCollector.parse(P1, 1)
        self.assertEqual([i.rank for i in items], list(range(1, 16)))
        self.assertEqual(total, 70)
        self.assertTrue(all(i.ad_id for i in items), "nclk 로 순위를 읽어야 한다")
        self.assertEqual(items[0].site, "헤이딜러")
        self.assertEqual(items[0].domain, "heydealer.com")

    def test_page2_continues_ranks(self):
        items, _ = PowerLinkCollector.parse(P2, 2)
        self.assertEqual([i.rank for i in items], list(range(16, 31)))

    def test_title_excludes_period_label(self):
        items, _ = PowerLinkCollector.parse(P1, 1)
        self.assertFalse(any("광고집행기간" in i.title for i in items))

    def test_fallback_when_nclk_disappears(self):
        # 마크업이 바뀌어 nclk 가 사라져도 등장 순서로 같은 순위를 낸다.
        stripped = re.sub(r"nclk\(this,\s*'sct\.title'[^)]*\)", "", P2)
        items, _ = PowerLinkCollector.parse(stripped, 2)
        self.assertEqual([i.rank for i in items], list(range(16, 31)))
        self.assertFalse(any(i.ad_id for i in items))


class PresetTest(unittest.TestCase):
    def test_presets_match_spec(self):
        # 정의서 ①: 엔카(엔카, encar) / 헤이딜러(헤이딜러, heydealer)
        for cfg in (config_mod._coerce(config_mod.DEFAULT_CONFIG), config_mod.load()):
            self.assertEqual(
                [(t.name, list(t.patterns)) for t in cfg.targets],
                [("엔카", ["엔카", "encar"]), ("헤이딜러", ["헤이딜러", "heydealer"])],
            )

    def test_heydealer_takes_higher_of_two_ads(self):
        # 헤이딜러는 판매(heydealer.com)·구매(heydealer-market.com) 광고를 따로 낸다.
        # 매칭어가 둘 다 잡으므로 더 위에 있는 광고(여기선 1위 마켓)의 순위가 나온다.
        c = FakeCollector({"중고차조회": [BOTH]})
        r = c.collect_keyword("중고차조회", [HEYDEALER])
        self.assertEqual(r.rank_of(HEYDEALER), 1)
        self.assertEqual(r.items[0].domain, "heydealer-market.com")


class KeywordSetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "sets.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_seed_when_missing(self):
        sets = keyword_sets.load(self.path, seed_keywords=["a", "b"])
        self.assertEqual([s.name for s in sets], [keyword_sets.DEFAULT_SET_NAME])
        self.assertEqual(sets[0].keywords, ["a", "b"])
        self.assertTrue(self.path.exists())

    def test_save_load_roundtrip(self):
        keyword_sets.load(self.path, seed_keywords=["a"])
        keyword_sets.save_set("엔카_파워링크 기본 set", [
            {"keyword": " 내차팔기 ", "category": "판매", "bid": "1,200원"},
            {"keyword": "중고차매매사이트", "category": "매매", "bid": 850.0},
            {"keyword": "헤이딜러", "category": "경쟁사", "bid": None},
            {"keyword": "", "category": "판매", "bid": 100},          # 빈 키워드는 버린다
            {"keyword": "x", "category": "엉뚱한값", "bid": float("nan")},
        ], self.path)
        sets = keyword_sets.load(self.path)
        self.assertEqual([s.name for s in sets], [keyword_sets.DEFAULT_SET_NAME, "엔카_파워링크 기본 set"])
        rows = [r.to_dict() for r in sets[1].rows]
        self.assertEqual(rows, [
            {"keyword": "내차팔기", "category": "판매", "bid": 1200},
            {"keyword": "중고차매매사이트", "category": "매매", "bid": 850},
            {"keyword": "헤이딜러", "category": "경쟁사", "bid": None},
            {"keyword": "x", "category": "", "bid": None},
        ])

    def test_overwrite_and_delete(self):
        keyword_sets.load(self.path, seed_keywords=["a"])
        keyword_sets.save_set("s", [{"keyword": "k", "bid": 100}], self.path)
        keyword_sets.save_set("s", [{"keyword": "k", "bid": 200}], self.path)
        sets = keyword_sets.load(self.path)
        self.assertEqual(len(sets), 2)
        self.assertEqual(sets[1].rows[0].bid, 200)
        keyword_sets.delete_set("s", self.path)
        self.assertEqual(len(keyword_sets.load(self.path)), 1)
        with self.assertRaises(ValueError):
            keyword_sets.delete_set(keyword_sets.DEFAULT_SET_NAME, self.path)

    def test_broken_file_is_not_overwritten_on_load(self):
        self.path.write_text("{ 깨진 json", encoding="utf-8")
        sets = keyword_sets.load(self.path, seed_keywords=["a"])
        self.assertEqual(sets[0].keywords, ["a"])
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{ 깨진 json")

    def test_duplicate_keywords_queried_once(self):
        s = keyword_sets.KeywordSet("s", keyword_sets.clean_rows(
            [{"keyword": "a"}, {"keyword": "b"}, {"keyword": "a"}]))
        self.assertEqual(s.keywords, ["a", "b"])

    def test_format_bid(self):
        self.assertEqual(keyword_sets.format_bid(1200), "1,200원")
        self.assertEqual(keyword_sets.format_bid(None), "")


class CollectKeywordTest(unittest.TestCase):
    def test_found_stops_early(self):
        c = FakeCollector({"k": [P1, P2]})
        r = c.collect_keyword("k", [HEYDEALER])
        self.assertEqual(r.pages_fetched, 1)  # 1위라 2페이지는 안 읽는다
        self.assertEqual(r.sample_of(HEYDEALER), Sample(FOUND, 1))
        self.assertEqual(r.parse_mode, PARSE_NCLK)

    def test_error_is_not_absent(self):
        c = FakeCollector({"k": [P1, CollectorError("HTTP 503")]})
        r = c.collect_keyword("k", [NOBODY])
        self.assertIsNotNone(r.error)
        self.assertEqual(r.sample_of(NOBODY).status, ERROR)

    def test_beyond_when_max_pages_reached(self):
        # 전체 70개인데 2페이지(30위)까지만 봤다 → 없다고 단정할 수 없다.
        c = FakeCollector({"k": [P1, P2, P2]}, max_pages=2)
        r = c.collect_keyword("k", [NOBODY])
        self.assertEqual(r.sample_of(NOBODY).status, BEYOND)
        self.assertEqual(r.scanned_to, 30)

    def test_absent_when_list_exhausted(self):
        c = FakeCollector({"k": [P1, P2]}, max_pages=10)  # 3페이지부터 빈 응답
        r = c.collect_keyword("k", [NOBODY])
        self.assertTrue(r.exhausted)
        self.assertEqual(r.sample_of(NOBODY).status, ABSENT)

    def test_fallback_parse_mode_reported(self):
        stripped = re.sub(r"nclk\(this,\s*'sct\.title'[^)]*\)", "", P1)
        c = FakeCollector({"k": [stripped]})
        r = c.collect_keyword("k", [HEYDEALER])
        self.assertEqual(r.parse_mode, PARSE_FALLBACK)


class AggregateTest(unittest.TestCase):
    def test_failed_rounds_do_not_become_zero(self):
        # 예전 로직: 5위, 실패, 실패 → 과반 미노출 → 0위. 지금은 5위.
        tr = aggregate("t", [Sample(FOUND, 5), Sample(ERROR), Sample(ERROR)])
        self.assertEqual((tr.status, tr.rank, tr.failed), (FOUND, 5, 2))
        self.assertFalse(tr.unstable)

    def test_all_failed(self):
        tr = aggregate("t", [Sample(ERROR)] * 3)
        self.assertEqual((tr.status, tr.rank), (ERROR, None))

    def test_median(self):
        tr = aggregate("t", [Sample(FOUND, 7), Sample(FOUND, 3), Sample(FOUND, 5)])
        self.assertEqual(tr.rank, 5)
        self.assertTrue(tr.unstable)

    def test_majority_absent(self):
        tr = aggregate("t", [Sample(ABSENT), Sample(ABSENT), Sample(FOUND, 2)])
        self.assertEqual((tr.status, tr.rank), (ABSENT, None))

    def test_beyond_wins_over_absent(self):
        tr = aggregate("t", [Sample(BEYOND), Sample(ABSENT), Sample(ABSENT)], scanned_to=150)
        self.assertEqual((tr.status, tr.scanned_to), (BEYOND, 150))


class MeasureTest(unittest.TestCase):
    def test_blank_keyword_does_not_shift_results(self):
        c = FakeCollector({"있음": [P1], "없음": []})
        out = measure(c, ["있음", "  ", "없음"], [HEYDEALER], repeat=2)
        self.assertEqual([m.keyword for m in out], ["있음", "없음"])
        self.assertEqual(out[0].ranks[0].rank, 1)
        self.assertEqual(out[1].ranks[0].status, ABSENT)


class ArchiveTest(unittest.TestCase):
    def test_roundtrip_and_error_rows_skipped(self):
        c = FakeCollector({"ok": [P1], "bad": [CollectorError("HTTP 503")]})
        measured = measure(c, ["ok", "bad"], [HEYDEALER], repeat=1)
        rows = archive.to_rows(measured, source="test")
        self.assertEqual(len({r["run_id"] for r in rows}), 1)
        self.assertEqual([r["status"] for r in rows], [FOUND, ERROR])
        self.assertEqual(rows[1]["samples"], "x")

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "h.jsonl"
            archive.append(path, rows)
            back = archive.load(path)
        self.assertEqual(len(back), 2)
        points = analytics.to_points(back)
        self.assertEqual([p.keyword for p in points], ["ok"])

    def test_old_rows_still_load(self):
        old = {"collected_at": "2026-07-31T19:02:34", "keyword": "내차팔기", "target": "헤이딜러",
               "rank": 1, "total_ads": 56, "unstable": 0, "samples": "1,1,1", "source": "manual"}
        data = analytics.build([old], ["헤이딜러"])  # 예전 이력의 업체명
        self.assertEqual(data["kpi"]["avg_rank"], 1)


if __name__ == "__main__":
    unittest.main()
