# -*- coding: utf-8 -*-
"""관리자 — 기준 업체 고정값·봇 기본값·데이터·시스템 점검·계정.

메인 로그인(views/login.py)의 역할을 그대로 쓴다. 이 메뉴는 마스터·관리자에게만 보인다
(streamlit_app.py). 사이드바에서 관리 항목을 고르면 본문이 그 항목으로 바뀐다.
  · 마스터  dhxogns920 — 코드에 고정. 관리자·사용자 계정을 모두 관리한다.
  · 관리자  — 사용자(user) 계정만 관리한다.
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

import ui_parts as ui
from app import accounts, archive, config as config_mod, diagnostics, keyword_sets
from app.collector import Target
from app.matching import run_match

ss = st.session_state
role = ss.get("auth_role")
me = ss.get("auth_user")

st.markdown(ui.page_header(
    "관리자",
    "기준 업체 고정값 · 봇 기본값 · 데이터 · 시스템 점검 · 계정",
    chips=[("로그인", f"{me} · {accounts.ROLE_LABEL.get(role, role)}", True)],
), unsafe_allow_html=True)

if role not in (accounts.ROLE_MASTER, accounts.ROLE_ADMIN):
    st.error("관리자 메뉴는 마스터·관리자 계정만 쓸 수 있습니다.")
    ui.stop_page()

SECTIONS = {
    "기준 업체": "순위 조회의 엔카/헤이딜러 버튼과 매칭어",
    "봇 기본값": "반복 횟수·조회 페이지·동시 요청의 처음 값",
    "데이터 관리": "이력 백업·정리·삭제",
    "시스템 점검": "네이버 연결·회선 점검·실행 환경",
    "계정": "로그인 계정 추가·초기화·삭제",
}
st.sidebar.header("관리 항목")
section = st.sidebar.radio("관리 항목", list(SECTIONS), key="admin_section",
                           label_visibility="collapsed",
                           captions=list(SECTIONS.values()))
st.markdown(ui.section_html(list(SECTIONS).index(section) + 1, section, SECTIONS[section]),
            unsafe_allow_html=True)

raw = config_mod.load_raw()
cfg = config_mod.load()

# ══════════════════════════════════════════════════════════ 기준 업체
if section == "기준 업체":
    st.caption("순위 조회 사이드바에 버튼으로 나오는 고정값입니다. 매칭어는 광고의 업체명·도메인에 "
               "**부분 일치**로 찾으므로, 너무 짧으면 남의 광고를 잡습니다"
               "(예: '다이렉트카' → '국민다이렉트카').")
    tdf = pd.DataFrame([{"업체명": t.name, "매칭어 (콤마 구분)": ", ".join(t.patterns)}
                        for t in cfg.targets])
    edited_t = st.data_editor(tdf, num_rows="dynamic", hide_index=True, width="stretch",
                              key="admin_targets")
    new_targets = []
    for row in edited_t.fillna("").to_dict("records"):
        nm = str(row["업체명"]).strip()
        pats = [p.strip() for p in str(row["매칭어 (콤마 구분)"]).split(",") if p.strip()]
        if nm:
            new_targets.append({"name": nm, "patterns": pats or [nm]})
    short = [p for t in new_targets for p in t["patterns"] if len(p) < 2]
    if short:
        st.warning(f"한 글자 매칭어는 거의 모든 광고를 잡습니다: {', '.join(short)}")
    names = [t["name"] for t in new_targets]
    if len(set(names)) != len(names):
        st.error("업체명이 겹칩니다.")
    elif st.button("기준 업체 저장", type="primary", disabled=not new_targets):
        config_mod.update_raw({"targets": new_targets})
        st.toast("기준 업체를 저장했습니다. 순위 조회 화면에 바로 반영됩니다.")
        st.rerun()

    st.divider()
    st.markdown("**저장 전 매칭 시험** — 위 표에서 고친 매칭어(아직 저장 안 한 것 포함)로 실제 네이버 "
                "1페이지를 시험합니다. 저장된 매칭어로 자세히 보려면 '매칭 시험' 메뉴를 쓰세요.")
    m1, m2 = st.columns([3, 1], vertical_alignment="bottom")
    test_kw = m1.text_input("키워드", value="중고차조회", key="admin_match_kw")
    if m2.button("시험하기", width="stretch"):
        targets = [Target(t["name"], t["patterns"]) for t in new_targets]
        res = run_match(test_kw, targets, 1)          # 매칭 시험 메뉴와 같은 계산
        if res.error:
            st.error(f"광고를 받지 못했습니다: {res.error}")
        else:
            st.dataframe(pd.DataFrame([{
                "순위": r.rank, "업체명": r.site, "도메인": r.domain, "제목": r.title,
                "잡힌 업체": " · ".join(r.targets),
            } for r in res.rows]), hide_index=True, width="stretch")
            st.caption("'잡힌 업체'가 엉뚱한 광고에 붙어 있으면 그 업체의 매칭어를 더 구체적으로 바꾸세요.")

# ══════════════════════════════════════════════════════════ 봇 기본값
if section == "봇 기본값":
    st.caption("순위 조회 화면 사이드바의 처음 값입니다. 화면에서 바꾼 값은 그 창에서만 유지됩니다.")
    b1, b2, b3 = st.columns(3)
    rep = b1.slider("반복 측정 횟수", 1, 5, cfg.repeat)
    pages = b2.slider("최대 조회 페이지", 3, 20, cfg.max_pages, help="1페이지 = 15위")
    workers = b3.slider("동시 요청 수", 1, 10, cfg.max_workers, help="높이면 빨라지지만 차단 위험. 5 권장")
    st.caption(f"키워드 100개 기준 예상 약 {round(100 * rep * 0.5)}초 · {pages * 15}위까지 확인")
    if st.button("기본값 저장", type="primary"):
        config_mod.update_raw({"repeat": rep, "max_pages": pages, "max_workers": workers})
        for k in ("repeat", "max_pages", "workers"):
            ss.pop(f"_keep::{k}", None)   # 순위 조회 화면이 새 기본값으로 다시 시작하게
        st.toast("기본값을 저장했습니다.")

# ══════════════════════════════════════════════════════════ 데이터 관리
if section == "데이터 관리":
    hist_path = config_mod.HISTORY_PATH
    rows = archive.load(hist_path)
    runs = archive.summarize_runs(rows)
    d1, d2, d3, d4 = st.columns(4)
    d1.metric("저장된 실행", f"{len(runs)}회")
    d2.metric("이력 줄 수", f"{len(rows):,}")
    d3.metric("파일 크기", f"{hist_path.stat().st_size / 1024:,.0f} KB" if hist_path.exists() else "—")
    d4.metric("가장 오래된 기록", (rows[0].get("collected_at") or "")[:10] if rows else "—")

    st.markdown("**내려받기 (백업)**")
    e1, e2, e3, _ = st.columns([1, 1, 1, 2])
    if rows:
        all_df = pd.DataFrame(rows)
        e1.download_button("이력 전체 (엑셀)", ui.excel_bytes(all_df, sheet="이력"),
                           file_name=f"파워링크_이력_{datetime.now():%Y%m%d}.xlsx", width="stretch",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        e2.download_button("이력 원본 (jsonl)", hist_path.read_bytes(), width="stretch",
                           file_name=f"history_{datetime.now():%Y%m%d}.jsonl")
    if keyword_sets.SETS_PATH.exists():
        e3.download_button("키워드 set (json)", keyword_sets.SETS_PATH.read_bytes(), width="stretch",
                           file_name=f"keyword_sets_{datetime.now():%Y%m%d}.json")

    st.markdown("**정리**")
    k1, k2 = st.columns(2)
    with k1:
        keep_days = st.number_input("이보다 오래된 기록 지우기 (일)", 7, 3650, 90, step=30)
        if st.button("오래된 기록 정리", disabled=not rows):
            n = archive.prune(hist_path, int(keep_days))
            st.toast(f"{n:,}줄을 지웠습니다." if n else "지울 기록이 없습니다.")
            st.rerun()
    with k2:
        labels = {r["key"]: f'{r["started"].replace("T", " ")[:16]} · {r["target"]} · {r["keywords"]}개'
                  for r in runs}
        pick = st.selectbox("실행 하나 지우기", list(labels), format_func=labels.get,
                            index=None, placeholder="지울 실행 선택")
        if st.button("선택한 실행 지우기", disabled=pick is None):
            n = archive.delete_run(hist_path, pick)
            st.toast(f"{n}줄을 지웠습니다.")
            st.rerun()

    with st.expander("이력 전체 삭제"):
        st.warning("저장된 실행 이력을 모두 지웁니다. 되돌릴 수 없으니 먼저 위에서 백업하세요.")
        confirm = st.text_input("확인을 위해 '전체 삭제' 라고 입력", key="admin_clear_confirm")
        if st.button("전체 삭제", type="primary", disabled=confirm.strip() != "전체 삭제"):
            n = archive.clear(hist_path)
            st.toast(f"{n:,}줄을 지웠습니다.")
            st.rerun()

# ══════════════════════════════════════════════════════════ 시스템 점검
if section == "시스템 점검":
    line = raw.get("line_check") or {}
    st.markdown("**네이버 연결 · 회선 점검**")
    st.caption("네이버는 접속 IP 에 따라 다른 광고 세트를 줍니다. 데이터센터·VPN 회선에서는 광고가 "
               "40% 가량 적게 나와 순위가 실제보다 좋게 찍힙니다. 가정용 회선에서 한 번 '기준값으로 저장'을 "
               "해 두면, 이후 같은 키워드의 광고 수로 회선을 점검합니다.")
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    check_kw = c1.text_input("점검 키워드", value=line.get("keyword") or "내차팔기", key="admin_check_kw")
    if c2.button("점검하기", type="primary", width="stretch"):
        ss["admin_check"] = diagnostics.check_naver(check_kw)
    chk = ss.get("admin_check")
    if chk:
        if not chk.ok:
            st.error(f"네이버 연결 실패: {chk.error}")
        else:
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("응답 시간", f"{chk.latency_ms} ms")
            m2.metric("전체 광고 수", chk.total_ads)
            m3.metric("1페이지 광고", chk.items)
            m4.metric("파싱 방식", "정상(nclk)" if chk.parse_mode == "nclk" else f"⚠ {chk.parse_mode}")
            if chk.parse_mode != "nclk":
                st.warning("네이버 페이지 구조가 바뀐 것으로 보입니다. 순위는 예비 방식으로 계산됩니다.")
            same_kw = line.get("keyword") == chk.keyword
            verdict, msg = diagnostics.line_verdict(chk.total_ads, line.get("baseline") if same_kw else None)
            {"ok": st.success, "warn": st.warning, "unknown": st.info}[verdict](
                msg if same_kw or not line else
                f"기준값은 '{line.get('keyword')}' 키워드로 저장돼 있습니다. 같은 키워드로 점검하세요.")
            if st.button(f"지금 값({chk.total_ads}개)을 '{chk.keyword}' 기준값으로 저장"):
                config_mod.update_raw({"line_check": {
                    "keyword": chk.keyword, "baseline": chk.total_ads,
                    "saved_at": datetime.now().isoformat(timespec="seconds")}})
                st.toast("기준값을 저장했습니다.")
                st.rerun()
    if line:
        st.caption(f"저장된 기준값: '{line.get('keyword')}' 광고 {line.get('baseline')}개 "
                   f"({str(line.get('saved_at', ''))[:16].replace('T', ' ')} 저장)")

    st.divider()
    st.markdown("**실행 환경**")
    st.dataframe(pd.DataFrame(diagnostics.env_info({
        "설정 파일": config_mod.CONFIG_PATH,
        "키워드 set 파일": keyword_sets.SETS_PATH,
        "이력 파일": config_mod.HISTORY_PATH,
    })), hide_index=True, width="stretch")

# ══════════════════════════════════════════════════════════ 계정
if section == "계정":
    rows = []
    for a in accounts.list_accounts():
        rows.append({"아이디": a.user_id, "역할": accounts.ROLE_LABEL.get(a.role, a.role),
                     "비고": "코드에 고정 (화면에서 못 바꿈)" if a.fixed else ("나" if a.user_id == me else "")})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

    allowed_roles = [r for r in (accounts.ROLE_USER, accounts.ROLE_ADMIN) if accounts.can_manage(role, r)]
    left, right = st.columns(2, gap="large")

    with left:
        st.markdown("**계정 추가 · 비밀번호 초기화**")
        st.caption("같은 아이디를 넣으면 그 계정의 비밀번호(와 역할)를 새로 정합니다."
                   + ("" if role == accounts.ROLE_MASTER else " 관리자는 사용자 계정만 다룰 수 있습니다."))
        with st.form("acct_set", clear_on_submit=True):
            new_id = st.text_input("아이디 (영문·숫자 3~32자)")
            new_role = st.radio("역할", allowed_roles, horizontal=True,
                                format_func=lambda r: accounts.ROLE_LABEL[r])
            p1 = st.text_input("비밀번호 (4자 이상)", type="password")
            p2 = st.text_input("한 번 더", type="password")
            if st.form_submit_button("저장", type="primary", width="stretch"):
                existing = accounts.role_of(new_id.strip())
                if p1 != p2:
                    st.error("두 비밀번호가 다릅니다.")
                elif existing and not accounts.can_manage(role, existing):
                    st.error("이 계정은 바꿀 권한이 없습니다.")
                else:
                    try:
                        accounts.set_password(new_id, p1, new_role)
                    except ValueError as exc:
                        st.error(str(exc))
                    else:
                        st.toast(f"'{new_id.strip()}' 계정을 저장했습니다.")
                        st.rerun()

    with right:
        st.markdown("**계정 삭제**")
        deletable = [a.user_id for a in accounts.list_accounts()
                     if not a.fixed and a.user_id != me and accounts.can_manage(role, a.role)]
        target_id = st.selectbox("지울 계정", deletable, index=None, placeholder="계정 선택",
                                 key="acct_del_pick")
        sure = st.checkbox("지우겠습니다 (되돌릴 수 없음)", key="acct_del_sure")
        if st.button("계정 삭제", disabled=not (target_id and sure)):
            accounts.delete_account(target_id)
            st.toast(f"'{target_id}' 계정을 지웠습니다.")
            st.rerun()

        st.divider()
        st.markdown("**내 비밀번호 바꾸기**")
        if role == accounts.ROLE_MASTER:
            st.caption(f"마스터 계정({config_mod.MASTER_ID})은 코드에 고정돼 있어 여기서 바꿀 수 없습니다. "
                       "바꾸려면 app/config.py 의 마스터 해시를 새로 만들어야 합니다(README 참고).")
        else:
            with st.form("acct_own", clear_on_submit=True):
                cur = st.text_input("지금 비밀번호", type="password")
                n1 = st.text_input("새 비밀번호 (4자 이상)", type="password")
                n2 = st.text_input("새 비밀번호 한 번 더", type="password")
                if st.form_submit_button("바꾸기", type="primary", width="stretch"):
                    if n1 != n2:
                        st.error("새 비밀번호 두 개가 다릅니다.")
                    else:
                        try:
                            accounts.change_own_password(me, cur, n1)
                            st.success("비밀번호를 바꿨습니다.")
                        except ValueError as exc:
                            st.error(str(exc))
