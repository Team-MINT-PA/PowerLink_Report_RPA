# -*- coding: utf-8 -*-
"""관리자·데이터 기능 테스트 — 설정 부분 저장, 비밀번호, 실행 단위 묶기, set 관리."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from app import archive, config as config_mod, diagnostics, keyword_sets


class TempDirTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()


class ConfigTest(TempDirTest):
    def setUp(self):
        super().setUp()
        self._orig = (config_mod.CONFIG_PATH, config_mod.ADMIN_PATH)
        config_mod.CONFIG_PATH = self.dir / "config.json"
        config_mod.ADMIN_PATH = self.dir / "data" / "admin.json"
        config_mod.CONFIG_PATH.write_text(json.dumps(
            {"keywords": ["a"], "repeat": 3, "line_check": {"keyword": "k", "baseline": 50}}),
            encoding="utf-8")

    def tearDown(self):
        config_mod.CONFIG_PATH, config_mod.ADMIN_PATH = self._orig
        super().tearDown()

    def test_save_keeps_unknown_keys(self):
        cfg = config_mod.load()
        cfg.repeat = 5
        config_mod.save(cfg)
        raw = config_mod.load_raw()
        self.assertEqual(raw["repeat"], 5)
        self.assertEqual(raw["line_check"], {"keyword": "k", "baseline": 50})

    def test_admin_password(self):
        self.assertFalse(config_mod.admin_is_set())
        with self.assertRaises(ValueError):
            config_mod.set_admin_password("123")
        config_mod.set_admin_password("1234")
        self.assertTrue(config_mod.admin_is_set())
        self.assertTrue(config_mod.check_admin_password("1234"))
        self.assertFalse(config_mod.check_admin_password("12345"))
        stored = config_mod.ADMIN_PATH.read_text(encoding="utf-8")
        self.assertNotIn("1234\"", stored)                       # 평문 저장 안 함
        self.assertNotIn("admin", config_mod.load_raw())          # config.json 에 안 섞음


class LoginTest(ConfigTest):
    def test_master_fixed_account(self):
        self.assertEqual(config_mod.authenticate("dhxogns920", "1234"), "master")
        self.assertEqual(config_mod.authenticate("  dhxogns920 ", "1234"), "master")
        self.assertIsNone(config_mod.authenticate("dhxogns920", "12345"))
        self.assertIsNone(config_mod.authenticate("dhxogns920", ""))
        # 평문 비밀번호가 코드에 그대로 있지 않다
        src = Path(config_mod.__file__).read_text(encoding="utf-8")
        self.assertNotIn('"1234"', src)

    def test_admin_account_needs_password_set_by_master(self):
        self.assertIsNone(config_mod.authenticate("admin", "1234"))     # 아직 없음
        config_mod.set_admin_password("abcd")
        self.assertEqual(config_mod.authenticate("admin", "abcd"), "admin")
        self.assertIsNone(config_mod.authenticate("admin", "1234"))
        self.assertIsNone(config_mod.authenticate("someone", "abcd"))


class RunGroupingTest(unittest.TestCase):
    @staticmethod
    def legacy(at, kw, target="헤이딜러", rank=1):
        return {"collected_at": at, "keyword": kw, "target": target, "rank": rank}

    def test_legacy_run_crossing_minute_is_one_run(self):
        rows = [self.legacy("2026-08-16T14:53:58", "a"), self.legacy("2026-08-16T14:54:01", "b")]
        runs = archive.summarize_runs(rows)
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["keywords"], 2)

    def test_back_to_back_legacy_runs_split_on_repeated_keyword(self):
        rows = [self.legacy("2026-08-16T15:18:48", "a"), self.legacy("2026-08-16T15:18:50", "b"),
                self.legacy("2026-08-16T15:19:06", "a"), self.legacy("2026-08-16T15:19:08", "b")]
        self.assertEqual([r["keywords"] for r in archive.summarize_runs(rows)], [2, 2])

    def test_targets_are_separate_runs(self):
        rows = [self.legacy("2026-07-31T19:02:34", "a", "엔카"),
                self.legacy("2026-07-31T19:02:34", "a", "헤이딜러")]
        self.assertEqual(len(archive.summarize_runs(rows)), 2)

    def test_run_id_wins_and_delete_run(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "h.jsonl"
            archive.append(path, [
                {"collected_at": "2026-11-28T10:00:05", "keyword": "b", "target": "엔카",
                 "rank": None, "status": "error", "run_id": "r1", "run_at": "2026-11-28T10:00:00"},
                {"collected_at": "2026-11-28T10:00:02", "keyword": "a", "target": "엔카",
                 "rank": 3, "status": "found", "run_id": "r1", "run_at": "2026-11-28T10:00:00"},
                self.legacy("2026-08-16T14:53:58", "a"),
            ])
            rows = archive.load(path)
            run = archive.summarize_runs(rows)[0]
            self.assertEqual((run["key"], run["keywords"], run["found"], run["failed"]), ("r1", 2, 1, 1))
            # 한 실행 안에서는 파일에 적힌 순서(= set 순서)를 지킨다
            self.assertEqual([r["keyword"] for r in archive.rows_of_run(rows, "r1")], ["b", "a"])
            self.assertEqual(archive.delete_run(path, "r1"), 2)
            self.assertEqual(len(archive.load(path)), 1)
            self.assertEqual(archive.clear(path), 1)
            self.assertEqual(archive.load(path), [])


class KeywordSetAdminTest(TempDirTest):
    def test_rename(self):
        path = self.dir / "s.json"
        keyword_sets.load(path, seed_keywords=["a"])
        keyword_sets.save_set("둘째", [{"keyword": "b"}], path)
        keyword_sets.rename_set("둘째", "엔카 set", path)
        self.assertEqual([s.name for s in keyword_sets.load(path)], ["기본 set", "엔카 set"])
        with self.assertRaises(ValueError):
            keyword_sets.rename_set("엔카 set", "기본 set", path)

    def test_import_by_header(self):
        table = pd.DataFrame({"키워드": ["내차팔기"], "구분": ["판매"], "입찰가": ["1,200원"]})
        self.assertEqual([r.to_dict() for r in keyword_sets.rows_from_table(table)],
                         [{"keyword": "내차팔기", "category": "판매", "bid": 1200}])

    def test_no_guessing_without_keyword_header(self):
        # 예전 버그: 머리글이 없으면 앞의 세 열을 키워드·구분·입찰가로 '추측'해서,
        # 행 번호·전화번호·계정 코드가 든 엉뚱한 파일도 입찰가가 채워진 set 이 됐다.
        unrelated = pd.DataFrame({"No": ["1", "2"], "전화번호": ["01012345678", "0212345678"],
                                  "계정": ["ab123", "cd45678"]})
        self.assertEqual(keyword_sets.detect_columns(unrelated.columns), {})
        with self.assertRaises(ValueError):
            keyword_sets.rows_from_table(unrelated)

    def test_unrelated_columns_flagged_when_forced(self):
        # 사용자가 억지로 열을 골라도 입찰가는 비고, 경고가 쌓여 '이상함'으로 잡힌다.
        unrelated = pd.DataFrame({"No": ["1", "2", "3"], "계정": ["ab123", "50", "12345678901"]})
        res = keyword_sets.import_table(unrelated, {"keyword": "No", "bid": "계정"})
        self.assertEqual([r.bid for r in res.rows], [None, None, None])
        self.assertEqual(res.bad_bids, [(2, "형식"), (3, "범위"), (4, "범위")])
        self.assertEqual(res.numeric_keywords, 3)
        self.assertTrue(res.suspicious)

    def test_good_file_is_not_suspicious(self):
        table = pd.DataFrame({"키워드": ["내차팔기", "중고차"], "구분": ["판매", "기타"],
                              "입찰가": ["1200", ""]})
        res = keyword_sets.import_table(table, keyword_sets.detect_columns(table.columns))
        self.assertFalse(res.suspicious)
        self.assertEqual((res.unknown_categories, res.bad_bids), (1, []))


class BidTest(unittest.TestCase):
    def test_accepted_formats(self):
        for raw in ("1200", "1,200", "1,200원", "1200 원", 1200, 1200.0, " 70 ", 100000):
            self.assertIsNotNone(keyword_sets.parse_bid(raw), raw)

    def test_rejected(self):
        cases = {"abc12": "형식", "010-1234-5678": "형식", "1.200": "형식", 1200.5: "형식",
                 "12345678901": "범위", 50: "범위", 100001: "범위"}
        for raw, why in cases.items():
            self.assertEqual(keyword_sets.check_bid(raw), (None, why), raw)

    def test_empty_is_not_a_problem(self):
        for raw in (None, "", "  ", float("nan")):
            self.assertEqual(keyword_sets.check_bid(raw), (None, None))


class LineVerdictTest(unittest.TestCase):
    def test_verdicts(self):
        self.assertEqual(diagnostics.line_verdict(56, None)[0], "unknown")
        self.assertEqual(diagnostics.line_verdict(54, 59)[0], "ok")
        self.assertEqual(diagnostics.line_verdict(37, 59)[0], "warn")   # README 실측: 56 → 37


if __name__ == "__main__":
    unittest.main()
