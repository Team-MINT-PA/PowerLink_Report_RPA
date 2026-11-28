# -*- coding: utf-8 -*-
"""파워링크 노출순위 RPA — 진입점.

이 파일은 껍데기만 맡는다: 페이지 설정, 공통 스타일, 로그인 관문, 헤더(로고 + 상단 메뉴),
사이드바 맨 위 사용자 정보, 푸터. 각 메뉴의 화면은 views/ 에 있다.

    (로그인 전)      views/login.py    3D 애니메이션 배경의 로그인 화면
    순위 조회        views/run.py      ① 키워드 set → ② 수집 봇 → ③ 순위 판정 → ④ 리포트
    실행 이력        views/history.py  지난 조회를 실행 단위로 보고 다시 내려받기
    키워드 set 관리  views/sets.py     set 목록·이름 변경·복제·삭제·엑셀 가져오기/내보내기
    매칭 시험        views/match.py    광고가 어느 업체로 잡히는지 실제 목록에서 확인 (모든 사용자)
    도움말           views/help.py     사용 순서·기호·자주 묻는 질문
    관리자           views/admin.py    기준 업체·봇 기본값·데이터·시스템 점검·계정 (마스터·관리자만)

모든 메뉴가 사이드바를 갖는다. 메뉴마다 사이드바 유무가 다르면 본문 시작 위치가 달라져
메뉴를 옮길 때마다 화면이 좌우로 흔들린다.

실행:  streamlit run streamlit_app.py
"""
from __future__ import annotations

import streamlit as st

import ui_parts as ui
from app import accounts

st.set_page_config(
    page_title=ui.PRODUCT,
    page_icon="📊",
    layout="wide",
    # expanded 로 고정하면 폰에서 사이드바가 화면을 덮어 본문이 안 보인다.
    # auto 는 넓은 화면에서만 펼치고 폰에서는 접어 둔다.
    initial_sidebar_state="auto",
)
st.markdown(ui.CSS, unsafe_allow_html=True)
ss = st.session_state

# ── 로그인 관문 ─────────────────────────────────────────────────────────────
# 계정이 지워졌거나 역할이 바뀌었으면 다시 로그인하게 한다.
if ss.get("auth_user") and accounts.role_of(ss["auth_user"]) != ss.get("auth_role"):
    for k in ("auth_user", "auth_role"):
        ss.pop(k, None)

if not ss.get("auth_user"):
    st.navigation([st.Page("views/login.py", title="로그인", icon=":material/login:")],
                  position="hidden").run()
    st.stop()

role = ss["auth_role"]

# ── 헤더 로고 ───────────────────────────────────────────────────────────────
# st.logo 는 <img> 로 그리므로 SVG 의 currentColor 가 검정이 된다.
# 지금 테마에 맞는 글자색을 박아 넣어야 다크 모드에서도 보인다.
_dark = getattr(getattr(st.context, "theme", None), "type", "light") == "dark"
_logo = ui.logo_data_uri("#fafafa" if _dark else "#1f2328")
if _logo:
    st.logo(_logo, size="large")

# ── 사이드바 맨 위: 로그인한 사람 ──────────────────────────────────────────────
# 로그아웃은 아이콘 버튼으로 둔다. 글자 버튼은 사이드바 폭에서 '로그아/웃' 으로 꺾였다.
who, out = st.sidebar.columns([5, 1], vertical_alignment="center")
who.markdown(ui.user_badge(ss["auth_user"], accounts.ROLE_LABEL.get(role, role)),
             unsafe_allow_html=True)
if out.button("", icon=":material/logout:", help="로그아웃", key="logout", type="tertiary"):
    ss.clear()
    st.rerun()
st.sidebar.divider()

# ── 메뉴 ───────────────────────────────────────────────────────────────────
pages = [
    st.Page("views/run.py", title="순위 조회", icon=":material/travel_explore:", default=True),
    st.Page("views/history.py", title="실행 이력", icon=":material/history:"),
    st.Page("views/sets.py", title="키워드 set 관리", icon=":material/list_alt:"),
    st.Page("views/match.py", title="매칭 시험", icon=":material/fact_check:"),
    st.Page("views/help.py", title="도움말", icon=":material/help:"),
]
if role in (accounts.ROLE_MASTER, accounts.ROLE_ADMIN):
    pages.append(st.Page("views/admin.py", title="관리자", icon=":material/admin_panel_settings:"))

st.navigation(pages, position="top").run()
# 페이지가 일찍 끝날 때는 st.stop() 대신 ui.stop_page() 를 쓴다 — 꼬리말을 먼저 그리고 멈춘다.
# (st.stop() 뒤에는 finally 에서 그린 요소도 화면에 전달되지 않는다.)
st.markdown(ui.footer_html(), unsafe_allow_html=True)
