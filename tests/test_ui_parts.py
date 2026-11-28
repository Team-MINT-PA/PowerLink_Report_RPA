# -*- coding: utf-8 -*-
"""화면 부품(ui_parts) 테스트 — 봇 로그 형식, 파이프라인 상태, 순위 색칠."""
from __future__ import annotations

import unittest
from datetime import datetime

import pandas as pd

import ui_parts as ui
from app.collector import AdItem, KeywordResult, Target

T = Target("헤이딜러", ["헤이딜러", "heydealer"])


def result(rank=None, total=70, error=None, exhausted=True, retries=0, pages=1, scanned=15):
    items = [AdItem(r, f"id{r}", "다른업체", "other.com", "", "") for r in range(1, scanned + 1)]
    if rank:
        items[rank - 1] = AdItem(rank, "x", "헤이딜러", "heydealer.com", "", "")
    return KeywordResult("k", total, items, datetime.now(), pages_fetched=pages,
                         error=error, exhausted=exhausted, retries=retries)


class LogLineTest(unittest.TestCase):
    def test_found(self):
        line = ui.log_line(1, 3, "중고차팔기", result(rank=4), T)
        self.assertIn("✔ [1/3] p1   중고차팔기", line)
        self.assertTrue(line.endswith("→ 4위"))

    def test_absent_beyond_error_retry(self):
        self.assertIn("미노출 (광고 70개 모두 확인)", ui.log_line(1, 3, "k", result(), T))
        beyond = ui.log_line(2, 3, "k", result(exhausted=False, total=200, pages=10, scanned=150), T)
        self.assertIn("150위까지 없음", beyond)
        err = ui.log_line(3, 3, "k", result(error="'k' page 3 수집 실패: HTTP 503",
                                            exhausted=False, retries=2), T)
        self.assertIn("✖ [3/3]", err)
        self.assertIn("실패 · HTTP 503 · 재시도 2", err)

    def test_fixed_columns_come_before_keyword(self):
        # 키워드 길이와 상관없이 시각·아이콘·회차·페이지 칸은 같은 위치에 온다.
        a = ui.log_line(1, 1, "중고차", result(rank=1), T, kw_width=16)
        b = ui.log_line(1, 1, "중고차매매사이트", result(rank=1, pages=12), T, kw_width=16)
        self.assertEqual(a.index("중고차"), b.index("중고차매매사이트"))
        # 키워드 폭을 맞춰 결과(→) 위치도 고정폭 기준으로는 같다.
        self.assertEqual(ui.text_width(a.split("→")[0]), ui.text_width(b.split("→")[0]))


class PipelineTest(unittest.TestCase):
    def test_states_and_order(self):
        stages = ui.new_stages()
        stages["set"] = ui.Stage(ui.DONE, "기본 set · 31개")
        stages["collect"] = ui.Stage(ui.RUN, "12 / 93 요청")
        html = ui.pipeline_html(stages)
        titles = [t for _, t in ui.STAGES]
        positions = [html.index(t) for t in titles]
        self.assertEqual(positions, sorted(positions), "단계는 봇 순서대로 그린다")
        self.assertRegex(html, r'class="pl-step done"[^>]*><div class="pl-num">✓')
        self.assertRegex(html, r'class="pl-step run"[^>]*><div class="pl-num">2')
        self.assertEqual(html.count('class="pl-step '), 4)
        # 화살표는 요소가 아니라 CSS(::after)로 그린다 — 2×2 로 접힐 때 숨기기 위해
        self.assertNotIn("pl-arrow", html)
        self.assertIn('class="pl-pipe-wrap"', html)

    def test_detail_is_escaped(self):
        stages = ui.new_stages()
        stages["set"] = ui.Stage(ui.DONE, "<script>x</script>")
        self.assertNotIn("<script>", ui.pipeline_html(stages))


class StyleTest(unittest.TestCase):
    def test_rank_colors(self):
        view = pd.DataFrame({
            "키워드": ["a", "b", "c", "d", "e"],
            "순위": ["2 위", "9 위", "40 위", "0위", "측정 실패"],
            "_순위": [2, 9, 40, 10**6, 10**6],
            "_상태": ["found", "found", "found", "absent", "error"],
        })
        styler = ui.style_result(view, ["키워드", "순위"], "순위")
        ctx = styler._compute().ctx
        css = {r: " ".join(f"{k}:{v}" for k, v in ctx.get((r, 1), [])) for r in range(5)}
        self.assertIn("22,163,74", css[0])          # 3위 이내 초록
        self.assertIn("59,130,246", css[1])         # 첫 페이지 파랑
        self.assertEqual(css[2], "")                # 16위 이하 기본
        self.assertIn("128,128,128", css[3])        # 미노출 회색
        self.assertIn("220,38,38", css[4])          # 실패 빨강
        self.assertEqual(ctx.get((0, 0), []), [])   # 다른 칸은 칠하지 않는다


if __name__ == "__main__":
    unittest.main()
