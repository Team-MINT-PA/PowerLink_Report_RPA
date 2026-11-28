# -*- coding: utf-8 -*-
"""매칭 시험 — 로그인한 모든 사용자가 쓴다.

키워드 하나의 실제 네이버 광고 목록을 받아, 각 광고가 어느 기준 업체(엔카/헤이딜러)로
잡히는지 보여 준다. 순위 조회 결과가 이상할 때(남의 광고를 잡았는지, 어느 광고의 순위인지)
직접 확인하는 용도다. 매칭어 자체를 바꾸는 것은 관리자 → 기준 업체에서 한다.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

import ui_parts as ui
from app import config as config_mod
from app.collector import PowerLinkCollector, Target
from app.matching import run_match

ss = st.session_state
cfg = config_mod.load()
presets = cfg.targets or [Target(t["name"], t["patterns"])
                          for t in config_mod.DEFAULT_CONFIG["targets"]]
names = [t.name for t in presets]

st.markdown(ui.page_header(
    "매칭 시험",
    "실제 네이버 광고 목록에서 어떤 광고가 어느 업체로 잡히는지 확인합니다",
    chips=[("업체", " · ".join(names), True)],
), unsafe_allow_html=True)

# ── 사이드바: 무엇을 시험할지 ───────────────────────────────────────────────
st.sidebar.header("시험 설정")
picked = st.sidebar.pills("시험할 업체", names, default=names, selection_mode="multi",
                          key="match_targets") or []
for t in presets:
    if t.name in picked:
        st.sidebar.caption(f"**{t.name}** 매칭어: {', '.join(t.patterns)}")
pages = st.sidebar.slider("볼 페이지 수", 1, 5, ss.get("_keep::match_pages", 1),
                          help="1페이지 = 15위. 늘리면 더 아래 순위까지 보지만 그만큼 오래 걸립니다.")
ss["_keep::match_pages"] = pages
st.sidebar.divider()
st.sidebar.caption("매칭어는 광고의 업체명·도메인에 **부분 일치**로 찾습니다. 매칭어를 바꾸는 것은 "
                   "관리자 메뉴의 '기준 업체'에서 합니다.")

# ── ① 키워드 ───────────────────────────────────────────────────────────────
st.markdown(ui.section_html(1, "키워드", "순위 조회와 같은 조건(모바일 파워링크, PC 크롬)으로 받아 옵니다"),
            unsafe_allow_html=True)
with st.form("match_form", border=False):
    row = st.container(horizontal=True, vertical_alignment="bottom")
    with row:
        kw = st.text_input("키워드", value=ss.get("_keep::match_kw", "중고차조회"), width="stretch",
                           placeholder="예: 내차팔기")
        go = st.form_submit_button("시험하기", type="primary", width="content")
if go:
    ss["_keep::match_kw"] = kw
    if not picked:
        st.warning("사이드바에서 시험할 업체를 하나 이상 고르세요.")
    else:
        targets = [t for t in presets if t.name in picked]
        with st.spinner(f"'{kw.strip()}' 광고 목록을 {pages}페이지까지 받는 중…"):
            ss["match_result"] = run_match(
                kw, targets, pages, PowerLinkCollector(max_pages=pages, retries=1))
        ss["match_targets_used"] = [t.name for t in targets]

res = ss.get("match_result")
used = ss.get("match_targets_used", [])
if res is None:
    st.caption("키워드를 넣고 **시험하기**를 누르세요. 결과는 다른 메뉴에 다녀와도 남아 있습니다.")
    ui.stop_page()
if res.error:
    st.error(f"'{res.keyword}': {res.error}")
    ui.stop_page()

# ── ② 업체별 요약 ───────────────────────────────────────────────────────────
st.markdown(ui.section_html(2, f"'{res.keyword}' 업체별 결과",
                            f"전체 광고 {res.total_ads}개 중 {res.scanned_to}위까지 확인"
                            + ("" if res.exhausted else " (그 뒤는 미확인)")),
            unsafe_allow_html=True)
cols = st.columns(max(1, len(used)))
for col, name in zip(cols, used):
    hits = res.hits(name)
    first = res.first_rank(name)
    col.metric(f"{name} — 순위 조회에 쓰이는 순위",
               f"{first} 위" if first else "0위 (미노출)",
               help="이 업체로 잡힌 광고 중 가장 위에 있는 광고의 순위입니다.")
    if len(hits) > 1:
        col.caption(f"광고 {len(hits)}개가 잡혔습니다 ("
                    + ", ".join(f"{h.rank}위 {h.domain}" for h in hits[:4])
                    + "). 순위 조회에는 가장 위의 순위가 쓰입니다.")
    elif hits:
        col.caption(f"광고 1개 · {hits[0].domain}")
    else:
        col.caption("확인한 범위에서 잡힌 광고가 없습니다.")

if res.overlaps:
    st.warning("두 업체 이상에 동시에 잡힌 광고가 있습니다: "
               + ", ".join(f"{r.rank}위 {r.site or r.domain} → {' · '.join(r.targets)}" for r in res.overlaps[:5])
               + ". 매칭어가 겹치니 관리자에게 매칭어를 더 구체적으로 바꿔 달라고 요청하세요.")

# ── ③ 광고 목록 ─────────────────────────────────────────────────────────────
st.markdown(ui.section_html(3, "광고 목록", "색칠된 줄이 업체로 잡힌 광고입니다"), unsafe_allow_html=True)
only_hits = st.toggle("잡힌 광고만 보기", value=False, key="match_only_hits")
rows = [r for r in res.rows if r.targets] if only_hits else res.rows
table = pd.DataFrame([{
    "순위": r.rank, "업체명": r.site or "—", "도메인": r.domain, "광고 제목": r.title,
    "잡힌 업체": " · ".join(r.targets),
} for r in rows], columns=["순위", "업체명", "도메인", "광고 제목", "잡힌 업체"])


def _highlight(row):
    if not row["잡힌 업체"]:
        return [""] * len(row)
    color = "rgba(220,38,38,.16)" if "·" in row["잡힌 업체"] else "rgba(255,75,75,.10)"
    return [f"background-color: {color}"] * len(row)


st.dataframe(table.style.apply(_highlight, axis=1), hide_index=True, width="stretch",
             height=min(640, 40 + 35 * max(1, len(table))),
             column_config={"순위": st.column_config.NumberColumn(format="%d 위", width="small")})
st.caption("업체명이 '—' 인 광고는 네이버가 업체명 없이 도메인만 보여 준 광고입니다. "
           "16위부터는 사용자가 '더보기'를 눌러야 보이는 자리입니다.")
