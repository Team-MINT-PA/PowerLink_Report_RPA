# -*- coding: utf-8 -*-
"""실행 이력 — 지난 순위 조회를 실행 단위로 다시 보고 내려받는다.

정의서에서 삭제한 '추이' 탭(시간에 따른 순위 차트)과는 다르다. 여기서는 그래프를
그리지 않고, 그때 받은 결과표를 그대로 다시 꺼내 볼 수 있게만 한다.
이력은 '결과를 이력에 저장'이 켜진 조회만 남는다. 지우기는 관리자 메뉴에서 한다.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

import ui_parts as ui
from app import archive, config as config_mod
from app.keyword_sets import format_bid

rows = archive.load(config_mod.HISTORY_PATH)
runs = archive.summarize_runs(rows)

st.markdown(ui.page_header(
    "실행 이력",
    "지난 순위 조회를 실행 단위로 다시 보고, 그때의 결과표를 내려받습니다",
    chips=[("저장된 실행", f"{len(runs)}회", True)],
), unsafe_allow_html=True)

if not runs:
    st.sidebar.header("이력 보기")
    st.sidebar.caption("저장된 실행이 생기면 여기서 기간·업체로 거를 수 있습니다.")
    st.info("아직 저장된 실행이 없습니다. 순위 조회 때 사이드바의 '결과를 이력에 저장'을 켜 두면 여기에 쌓입니다.")
    ui.stop_page()

# ── 거르기 (사이드바) ────────────────────────────────────────────────────────
# 선택 버튼(pills)으로 둔다. 칩 입력칸은 칩이 줄바꿈되며 높이가 들쭉날쭉했다.
PERIODS = {"오늘": 0, "최근 7일": 7, "최근 30일": 30, "전체": None}
st.sidebar.header("이력 보기")
period = st.sidebar.pills("기간", list(PERIODS), default="최근 7일", key="hist_period") or "최근 7일"
targets = sorted({r["target"] for r in runs if r["target"]})
picked_targets = st.sidebar.pills("기준 업체", targets, default=targets, selection_mode="multi",
                                  key="hist_targets") or []

days = PERIODS[period]
if days is None:
    cutoff = ""
elif days == 0:
    cutoff = datetime.now().strftime("%Y-%m-%d")
else:
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
shown = [r for r in runs if r["started"] >= cutoff and r["target"] in picked_targets]

st.sidebar.divider()
st.sidebar.caption("선택한 조건의 실행")
s1, s2 = st.sidebar.columns(2)
s1.metric("실행", f"{len(shown)}회")
s2.metric("측정 실패", sum(r["failed"] for r in shown))
st.sidebar.caption("지우기·백업은 관리자 → 데이터 관리에서 합니다.")

if not shown:
    st.info("조건에 맞는 실행이 없습니다. 사이드바에서 기간을 넓혀 보세요.")
    ui.stop_page()

table = pd.DataFrame([{
    "실행 시각": r["started"].replace("T", " ")[:16],
    "기준 업체": r["target"],
    "키워드 set": r["set_name"] or "—",
    "키워드": r["keywords"],
    "노출": f'{r["found"]} / {r["keywords"]}',
    "첫 페이지": r["first_page"],
    "실패": r["failed"],
} for r in shown])

st.caption(f"{len(shown)}회 · 줄을 누르면 그 실행의 결과표가 아래에 나옵니다")
event = st.dataframe(
    table, hide_index=True, width="stretch",
    height=min(420, 40 + 35 * len(table)),
    on_select="rerun", selection_mode="single-row", key="runs_table",
)
selected = event.selection.rows if event and event.selection else []
idx = selected[0] if selected else 0
run = shown[idx]

# ── 선택한 실행 ────────────────────────────────────────────────────────────
started = run["started"]
st.markdown(ui.section_html(
    1, f"{started.replace('T', ' ')[:16]} · {run['target']}",
    ("선택한 실행" if selected else "가장 최근 실행") + (f" · {run['set_name']}" if run["set_name"] else ""),
), unsafe_allow_html=True)

detail = archive.rows_of_run(rows, run["key"])
c1, c2, c3, c4 = st.columns(4)
c1.metric("키워드", run["keywords"])
c2.metric("노출", f'{run["found"]} / {run["keywords"]}')
c3.metric("첫 페이지(15위 내)", run["first_page"])
c4.metric("측정 실패", run["failed"])

day = started[:10]
report = pd.DataFrame([{
    "날짜": day,
    "키워드": r.get("keyword", ""),
    ui.RANK_COL: ui.rank_text(r.get("rank"), r.get("status")),
    "구분": r.get("category") or "",
    "입찰가": format_bid(r.get("bid")),
    "_순위": r["rank"] if r.get("rank") is not None else 10**6,
    "_상태": r.get("status") or ("found" if r.get("rank") is not None else "absent"),
} for r in detail])

st.dataframe(ui.style_result(report, ui.RESULT_COLS, ui.RANK_COL),
             hide_index=True, width="stretch", height=min(620, 40 + 35 * len(report)))
legacy = not any(r.get("set_name") or r.get("category") for r in detail)
st.caption(ui.RANK_LEGEND + (" · 이 실행은 구분·입찰가를 저장하기 전 기록이라 그 칸이 비어 있습니다."
                              if legacy else ""))

with_time = st.checkbox("내려받기에 조회 시각 넣기", value=False, key="hist_with_time")
out = report[ui.RESULT_COLS].copy()
if with_time:
    out.insert(1, "조회시각", started[11:16])
stamp = started.replace("-", "").replace(":", "").replace("T", "_")[:13]
with st.container(horizontal=True):
    st.download_button("CSV 내려받기", ui.csv_bytes(out), file_name=f"파워링크순위_{stamp}.csv",
                       mime="text/csv", width="content")
    st.download_button("엑셀 내려받기", ui.excel_bytes(out), file_name=f"파워링크순위_{stamp}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       width="content")
