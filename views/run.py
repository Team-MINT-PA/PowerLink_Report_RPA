# -*- coding: utf-8 -*-
"""순위 조회 — RPA 봇 콘솔 (메뉴: 순위 조회).

기능 요구는 '파워링크_노출순위_기능업데이트_요구사항정의서'(2026-11-24)를 따른다.
  · 설정 > 기준 업체: 엔카 / 헤이딜러 고정값 중 선택, 매칭어는 자동 입력
  · 상단 '추이' 탭 삭제 — 순위 조회 화면만 남긴다
  · 키워드 set: '키워드 / 구분 / 입찰가' 표로 입력하고 set 으로 저장·불러오기
  · 결과 표: 날짜 / (조회시각) / 키워드 / 순위 / 구분 / 입찰가
    조회시각은 '내려받기에 조회 시각 넣기'를 체크했을 때만 들어간다.
미노출은 문서 표기를 따라 **0위** 로 적는다.

화면은 봇이 일하는 순서 그대로 네 단계로 짰다(ui_parts.py 참고).
    ① 키워드 set → ② 수집 봇 → ③ 순위 판정 → ④ 리포트
맨 위 파이프라인 막대가 단계별 상태를, ② 의 봇 로그가 실행 과정을 실시간으로 보여 준다.
페이지 설정·헤더·푸터는 streamlit_app.py(진입점)가 맡는다.
"""
from __future__ import annotations

import io
from datetime import datetime

import pandas as pd
import streamlit as st

import ui_parts as ui
from app import archive, config as config_mod, keyword_sets
from app.collector import (
    BEYOND, ERROR, FOUND, PARSE_NCLK, PowerLinkCollector, Target, measure,
)

RANK_COL = "순위"          # 정의서: 'MO - 판매' → '순위'
OUT_RANK = 0               # 문서 표기: 미노출은 0위
FAIL_TEXT = "측정 실패"     # 0위와 구분한다. 모르는 것을 미노출이라고 적으면 안 된다
SORT_LAST = 10**6
RESULT_COLS = ["날짜", "키워드", RANK_COL, "구분", "입찰가"]
LOG_TAIL = 12              # 실행 중 화면에 보이는 로그 줄 수
UNSET = "미지정"           # 키워드 표에서 구분이 없을 때 보이는 값

ss = st.session_state


def rank_text(rank: int | None, status: str | None = None) -> str:
    """문서 표기법. 미노출은 '0위', 측정 실패는 따로 적는다."""
    if status == ERROR:
        return FAIL_TEXT
    return f"{OUT_RANK}위" if rank is None else f"{rank} 위"


def to_table(measured, rows, primary: str, when: datetime) -> pd.DataFrame:
    """결과 표. set 의 행 순서대로, 구분·입찰가를 붙여 낸다.

    순위 검색은 키워드 기준이다. 같은 키워드가 set 에 두 줄 있으면 한 번만 재고
    두 줄 모두에 같은 순위를 적는다.
    """
    day = when.strftime("%Y-%m-%d")
    by_kw = {m.keyword: m for m in measured}
    out = []
    for row in rows:
        m = by_kw.get(row.keyword)
        tr = next((t for t in m.ranks if t.name == primary), None) if m else None
        status = tr.status if tr else ERROR
        out.append({
            "날짜": day,
            "키워드": row.keyword,
            RANK_COL: rank_text(tr.rank if tr else None, status),
            "구분": row.category,
            "입찰가": keyword_sets.format_bid(row.bid),
            "_순위": tr.rank if (tr and tr.rank is not None) else SORT_LAST,
            "_상태": status,
            "_변동": bool(tr and tr.unstable),
            "_파싱": m.parse_mode if m else PARSE_NCLK,
        })
    return pd.DataFrame(out)


def estimate_seconds(n_keywords: int, repeat: int) -> int:
    # 실측 두 번: 102개 × 3회 = 129초(0.42초/건), 31개 × 3회 = 57초(0.61초/건).
    # 키워드가 적으면 동시 요청을 덜 채워 건당 시간이 늘어난다. 그 사이 값으로 잡는다.
    return max(5, round(n_keywords * repeat * 0.5))


def fmt_seconds(sec: float) -> str:
    sec = int(round(sec))
    return f"{sec // 60}분 {sec % 60}초" if sec >= 60 else f"{sec}초"


# ─────────────────────────────────────────────────────────────────── 사이드바
# 설정은 캐시하지 않는다. config.json 을 고친 뒤 새로고침만 하면 반영돼야 한다.
cfg = config_mod.load()
presets = cfg.targets or [Target(t["name"], t["patterns"])
                          for t in config_mod.DEFAULT_CONFIG["targets"]]
preset_names = [t.name for t in presets]
if ss.get("target_name") not in preset_names:
    ss["target_name"] = preset_names[0]


def _pick_target(name: str) -> None:
    ss["target_name"] = name


st.sidebar.header("조회 설정")
# 기준 업체는 고정값 중에서 고른다. 화면정의서처럼 선택된 쪽을 채운 버튼으로 보인다.
st.sidebar.markdown(ui.label("기준 업체"), unsafe_allow_html=True)
for col, name in zip(st.sidebar.columns(len(preset_names)), preset_names):
    col.button(
        name, key=f"target::{name}", width="stretch",
        type="primary" if ss["target_name"] == name else "secondary",
        on_click=_pick_target, args=(name,),
    )
target = next(t for t in presets if t.name == ss["target_name"])
st.sidebar.text_input(
    "매칭어 (자동 입력)",
    value=", ".join(target.patterns),
    disabled=True,
    help="광고의 업체명·도메인에 이 말이 들어 있으면 그 업체 광고로 봅니다. "
         "고정값은 config.json 의 targets 에서 바꿀 수 있습니다.",
)

# 다른 메뉴에 다녀오면 Streamlit 이 이 페이지 위젯 상태를 지운다. 고른 값을 위젯 밖에
# 따로 두었다가(_keep::*) 돌아왔을 때 기본값으로 다시 넣는다.
def _kept(name: str, default):
    return ss.get(f"_keep::{name}", default)


def _keep(name: str, value):
    ss[f"_keep::{name}"] = value
    return value


st.sidebar.divider()
st.sidebar.caption("봇 옵션")
repeat = st.sidebar.slider(
    "반복 측정 횟수", 1, 5, _kept("repeat", cfg.repeat),
    help="파워링크는 호출할 때마다 광고가 로테이션됩니다. 여러 번 재서 중앙값을 씁니다.",
)
max_pages = st.sidebar.slider(
    "최대 조회 페이지", 3, 20, _kept("max_pages", cfg.max_pages),
    help=f"1페이지당 15위. {cfg.max_pages}이면 {cfg.max_pages * 15}위까지 확인하고, "
         "그보다 뒤면 0위(미노출)로 적습니다.",
)
workers = st.sidebar.slider(
    "동시 요청 수", 1, 10, _kept("workers", cfg.max_workers),
    help="과하게 올리면 네이버 쪽에서 차단될 수 있습니다. 5 권장.",
)
save_history = st.sidebar.checkbox("결과를 이력에 저장", value=_kept("save_history", True))
# 한 줄에 하나씩 쓴다. 쉼표로 이으면 튜플 '값'이 되어 Streamlit 이 화면에 그려 버린다.
_keep("repeat", repeat)
_keep("max_pages", max_pages)
_keep("workers", workers)
_keep("save_history", save_history)


# ─────────────────────────────────────────────────────────────────── 머리
st.markdown(ui.page_header(
    "네이버 파워링크 노출순위",
    "모바일 파워링크(m.ad.search.naver.com) 기준 · 1페이지 15개 · 버튼을 누른 그 시각의 순위를 즉시 조회합니다",
    chips=[("기준 업체", target.name, True), ("반복", f"{repeat}회", False),
           ("최대", f"{max_pages * 15}위", False)],
), unsafe_allow_html=True)
# 파이프라인 막대. 자리만 잡아 두고, 각 단계 상태가 정해진 뒤(그리고 실행 중 계속) 채운다.
pipe = st.empty()
stages = ui.new_stages()


def draw_pipe() -> None:
    pipe.markdown(ui.pipeline_html(stages), unsafe_allow_html=True)


# ══════════════════════════════════════════════════════════ ① 키워드 set
st.markdown(ui.section_html(1, "키워드 set", "무엇을 조회할지 — 키워드 / 구분 / 입찰가"),
            unsafe_allow_html=True)

sets = keyword_sets.load(seed_keywords=cfg.keywords)
set_names = [s.name for s in sets]
# 위젯이 이미 그려진 뒤에는 그 값을 코드로 바꿀 수 없다. 새 set 을 만든 직후처럼
# 선택을 옮겨야 할 때는 표시만 남겨 두고, 다음 실행에서 위젯을 그리기 전에 반영한다.
if "_select_set" in ss:
    ss["set_name"] = ss.pop("_select_set")
if "set_name" not in ss and ss.get("_keep::set") in set_names:
    ss["set_name"] = ss["_keep::set"]      # 다른 메뉴에서 돌아온 경우
if ss.get("set_name") not in set_names:
    ss["set_name"] = set_names[0]


def _frame(rows) -> pd.DataFrame:
    """편집기에 넣을 표.

    모든 칸을 문자열로 두고 빈 값은 ''(빈 문자열)로 채운다. 편집기는 결측값을
    회색 'None' 글자로 그리기 때문이다. 입찰가도 '1,200원' 문자열로 보여 주고,
    읽을 때 keyword_sets.parse_bid 가 숫자만 뽑는다 — 엑셀에서 '1,200원' 을
    그대로 붙여넣어도 된다.
    """
    return pd.DataFrame(
        [{"keyword": r.keyword, "category": r.category or UNSET,
          "bid": keyword_sets.format_bid(r.bid)} for r in rows],
        columns=["keyword", "category", "bid"],
    )


def _reset_editor() -> None:
    """편집기를 새로 그린다. 키에 버전을 붙여 이전 편집 상태를 버린다."""
    ss.pop("work_rows", None)
    ss["editor_ver"] = ss.get("editor_ver", 0) + 1


def _request_add_row() -> None:
    # 여기서 바로 행을 붙이면 안 된다. 셀을 고치고 곧장 '행 추가'를 누르면 그 편집은
    # 버튼 클릭과 같은 실행에 실려 오는데, 콜백은 편집기를 그리기 전에 돌기 때문에
    # 고친 값이 빠진 표에 행을 붙이게 된다(실제로 입찰가 수정이 사라졌다).
    # 표시만 남기고, 편집기가 최신 내용을 돌려준 뒤에 붙인다.
    ss["add_row_pending"] = True


# 버튼 줄은 화면정의서 예시대로 '+ 새 set / set 저장 / 행 추가'. 삭제·이름 변경·엑셀 가져오기는
# '키워드 set 관리' 메뉴에 있다.
# 가로 컨테이너: 버튼은 글자 폭만큼, set 선택은 남는 폭을 쓴다. 자리가 모자라면 버튼째 다음 줄로
# 내려간다(고정 비율 칸에 넣으면 1024px 화면에서 '+ 새 / set' 처럼 글자가 꺾였다).
set_row = st.container(horizontal=True, vertical_alignment="bottom", key="set_row")
with set_row:
    set_name = st.selectbox("키워드 set", set_names, key="set_name", width="stretch",
                            label_visibility="collapsed", on_change=_reset_editor)
c_new = c_save = c_add = set_row
current = next(s for s in sets if s.name == set_name)
_keep("set", set_name)

editor_key = f"editor::{set_name}::{ss.get('editor_ver', 0)}"
draft_key = f"_draft::{set_name}"
# 저장 안 한 편집 내용(draft)은 편집기 상태와 함께 지워지므로 따로 보관한다.
# 편집기를 새로 그리는 순간(다른 메뉴에서 돌아옴)에만 draft 를 바탕 표로 쓰고,
# 그 편집기가 살아 있는 동안은 같은 바탕 표를 유지해야 편집 내역이 어긋나지 않는다.
if editor_key not in ss and ss.get("work_rows") is None and draft_key in ss:
    ss["work_rows"] = ss[draft_key]
work = ss.get("work_rows")
base = work if work is not None else _frame(current.rows)
edited = st.data_editor(
    base,
    key=editor_key,
    num_rows="dynamic",
    hide_index=True,
    width="stretch",
    # 결과가 나온 뒤에는 표를 줄여서 아래 결과가 첫 화면에 들어오게 한다(표 안에서 스크롤).
    height=min(245 if ss.get("result") is not None else 420, 40 + 35 * (len(base) + 1)),
    column_config={
        # required 는 두지 않는다. 빈 행이 빨간 경고로 보이는데, 어차피 조회·저장 때 버린다.
        "keyword": st.column_config.TextColumn("키워드"),
        # 구분이 없는 칸은 '미지정'으로 보인다. 빈 값으로 두면 편집기가 회색 'None' 을 그리고,
        # 한 번 고른 구분을 다시 비울 방법도 없다. 저장·조회 때는 빈 값으로 바뀐다
        # (keyword_sets.parse_category 가 경쟁사/판매/매매 외에는 빈 값으로 본다).
        "category": st.column_config.SelectboxColumn(
            "구분", options=[UNSET, *keyword_sets.CATEGORIES],
            help="경쟁사 / 판매 / 매매 중 선택",
        ),
        "bid": st.column_config.TextColumn(
            "입찰가 (수정 가능)", help="숫자만 넣어도 됩니다. 예: 1200 → 1,200원",
        ),
    },
)
if ss.pop("add_row_pending", False):
    blank = pd.DataFrame([{"keyword": "", "category": UNSET, "bid": ""}])
    ss["work_rows"] = pd.concat([edited.fillna(""), blank], ignore_index=True)
    ss["editor_ver"] = ss.get("editor_ver", 0) + 1
    st.rerun()
rows_now = keyword_sets.clean_rows(edited.to_dict("records"))
# 입찰가 칸에 읽을 수 없는 값을 넣으면 저장·조회 때 빈 값이 된다. 조용히 지우지 말고 알린다.
bad_bid_rows = [
    i + 1 for i, rec in enumerate(edited.fillna("").to_dict("records"))
    if str(rec.get("keyword", "")).strip() and keyword_sets.check_bid(rec.get("bid"))[1]
]
keywords = list(dict.fromkeys(r.keyword for r in rows_now))
dirty = [r.to_dict() for r in rows_now] != [r.to_dict() for r in current.rows]
if dirty:
    ss[draft_key] = edited.fillna("").copy()
else:
    ss.pop(draft_key, None)

with c_new.popover("\\+ 새 set", width="content"):
    new_name = st.text_input("새 set 이름", placeholder="예: 엔카_파워링크 기본 set")
    copy_rows = st.checkbox("지금 표 내용을 복사", value=True)
    if st.button("만들기", type="primary", disabled=not new_name.strip()):
        if new_name.strip() in set_names:
            st.error("같은 이름의 set 이 이미 있습니다.")
        else:
            keyword_sets.save_set(new_name, [r.to_dict() for r in rows_now] if copy_rows else [])
            ss["_select_set"] = new_name.strip()
            _reset_editor()
            st.rerun()

if c_save.button("set 저장", width="content", type="primary" if dirty else "secondary"):
    keyword_sets.save_set(set_name, [r.to_dict() for r in rows_now])
    _reset_editor()
    st.toast(f"'{set_name}' 을 저장했습니다 ({len(rows_now)}개 키워드).")
    st.rerun()

c_add.button("행 추가", width="content", on_click=_request_add_row)

if bad_bid_rows:
    st.warning(
        f"입찰가로 읽을 수 없는 칸이 있습니다 ({', '.join(f'{n}번째' for n in bad_bid_rows[:6])}"
        f"{' 외' if len(bad_bid_rows) > 6 else ''} 행). `1200`, `1,200원` 형식으로 "
        f"{keyword_sets.BID_MIN:,}원~{keyword_sets.BID_MAX:,}원 사이만 입찰가로 저장됩니다."
    )
st.caption(
    f"{len(rows_now)}개 키워드 · 구분: 경쟁사 / 판매 / 매매 중 선택"
    + (" · **저장하지 않은 변경이 있습니다** (조회는 지금 표 내용으로 합니다)" if dirty else ""),
    help="행 삭제: 왼쪽 칸으로 행을 선택한 뒤 표 위 휴지통.  "
         "엑셀에서 '키워드 / 구분 / 입찰가' 3열을 복사해 표에 붙여넣을 수도 있습니다.  "
         "set 삭제·이름 변경·엑셀 파일 가져오기는 '키워드 set 관리' 메뉴에서 합니다.",
)

stages["set"] = (
    ui.Stage(ui.DONE, f"{set_name} · {len(keywords)}개" + (" (미저장)" if dirty else ""))
    if keywords else ui.Stage(ui.WARN, "키워드가 없습니다")
)


# ══════════════════════════════════════════════════════════ ② 수집 봇
n_req = len(keywords) * repeat
st.markdown(
    ui.section_html(2, "수집 봇",
                    f"네이버 광고 목록을 읽는 봇 — 키워드 {len(keywords)}개 × {repeat}회 · 동시 {workers}"),
    unsafe_allow_html=True,
)
b_col, e_col = st.columns([1, 5], vertical_alignment="center")
run_clicked = b_col.button("순위 조회", type="primary", disabled=not keywords, width="stretch")
e_col.caption(f"예상 약 {fmt_seconds(estimate_seconds(len(keywords), repeat))} · "
              f"{max_pages}페이지({max_pages * 15}위)까지 확인")

console = st.container()

if run_clicked:
    collector = PowerLinkCollector(max_pages=max_pages, max_workers=workers)
    started = datetime.now()
    log: list[str] = []
    counts = {"done": 0, "retry": 0, "fail": 0}
    kw_width = min(22, max((ui.text_width(k) for k in keywords), default=8))

    with console:
        status_box = st.empty()
        bar = st.progress(0.0)
        log_box = st.empty()

    stages["collect"] = ui.Stage(ui.RUN, f"0 / {n_req} 요청")
    stages["judge"] = ui.Stage(ui.WAIT, "대기")
    stages["report"] = ui.Stage(ui.WAIT, "대기")
    draw_pipe()

    def on_result(round_no, kw, res):
        counts["done"] += 1
        counts["retry"] += res.retries
        if res.error:
            counts["fail"] += 1
        log.append(ui.log_line(round_no, repeat, kw, res, target, kw_width))
        elapsed = (datetime.now() - started).total_seconds()
        status_box.markdown(
            f"**봇 실행 중** · {round_no}회차 · 완료 {counts['done']}/{n_req} · "
            f"재시도 {counts['retry']} · 실패 {counts['fail']} · {fmt_seconds(elapsed)} 경과"
        )
        bar.progress(min(1.0, counts["done"] / max(1, n_req)))
        log_box.code("\n".join(log[-LOG_TAIL:]), language=None)
        stages["collect"].detail = f"{counts['done']} / {n_req} 요청"
        draw_pipe()

    measured = measure(collector, keywords, [target], repeat=repeat, on_result=on_result)
    elapsed = (datetime.now() - started).total_seconds()

    df_new = to_table(measured, rows_now, target.name, started)
    saved = False
    if save_history:
        meta = {r.keyword: (r.category, r.bid) for r in rows_now}
        archive.append(config_mod.HISTORY_PATH,
                       archive.to_rows(measured, source="streamlit", run_at=started,
                                       set_name=set_name, meta=meta))
        saved = True

    ss["result"] = df_new
    ss["run"] = {
        "ran_at": started, "target": target.name, "set": set_name, "elapsed": elapsed,
        "log": log, "counts": dict(counts), "requests": n_req, "saved": saved,
    }
    st.rerun()   # 결과 화면을 처음부터 다시 그린다(실행 중 쌓인 진행 표시를 정리)


df = ss.get("result")
run = ss.get("run")

if df is not None and run:
    c = run["counts"]
    errs = int((df["_상태"] == ERROR).sum())
    if errs == len(df):
        stages["collect"] = ui.Stage(ui.FAIL, "모두 실패 — 네트워크 확인")
    else:
        stages["collect"] = ui.Stage(
            ui.WARN if errs else ui.DONE,
            f"{run['requests']}건 · {fmt_seconds(run['elapsed'])}"
            + (f" · 재시도 {c['retry']}" if c["retry"] else "")
            + (f" · 실패 {errs}" if errs else ""),
        )
    with console:
        icon = "✖" if stages["collect"].status == ui.FAIL else (
            "⚠" if stages["collect"].status == ui.WARN else "✔")
        st.markdown(
            f"{icon} **{run['ran_at']:%H:%M:%S} 실행 완료** · {run['target']} · {run['set']} · "
            f"요청 {run['requests']}건 · {fmt_seconds(run['elapsed'])} · "
            f"재시도 {c['retry']} · 실패 {c['fail']}"
        )
        with st.expander(f"봇 실행 로그 ({len(run['log'])}줄)"):
            st.code("\n".join(run["log"]) or "(기록 없음)", language=None)
else:
    stages["collect"] = ui.Stage(
        ui.WAIT, f"대기 · 예상 {fmt_seconds(estimate_seconds(len(keywords), repeat))}")
    with console:
        st.caption("**순위 조회**를 누르면 봇이 키워드마다 네이버 광고 목록을 읽고, "
                   "그 과정을 여기 한 줄씩 남깁니다.")


# ══════════════════════════════════════════════════════════ ③ 순위 판정
st.markdown(
    ui.section_html(3, "순위 판정",
                    f"{repeat}회 측정의 중앙값을 대표 순위로 — 광고 로테이션으로 흔들리는 값을 정리"),
    unsafe_allow_html=True,
)

if df is not None and run:
    ran_at = run["ran_at"]
    age_min = (datetime.now() - ran_at).total_seconds() / 60
    found = int((df["_상태"] == FOUND).sum())
    first = int((df["_순위"] <= 15).sum())
    unstable = int(df["_변동"].sum())
    changed = df[df["_파싱"] != PARSE_NCLK]
    errs = df[df["_상태"] == ERROR]
    beyond = df[df["_상태"] == BEYOND]

    c1, c2, c3, c4 = st.columns(4)
    # 파워링크는 시간대마다 순위가 바뀐다. '언제 잰 값인지'가 순위만큼 중요하다.
    c1.metric("조회 시각", ran_at.strftime("%H:%M"), help=ran_at.strftime("%Y-%m-%d %H:%M:%S"))
    c2.metric("노출", f"{found} / {len(df)}")
    c3.metric("첫 페이지(15위 내)", first)
    c4.metric("걸린 시간", f"{run['elapsed']:.0f}초")

    stages["judge"] = ui.Stage(
        ui.WARN if (len(changed) or len(errs)) else ui.DONE,
        f"노출 {found}/{len(df)} · 변동 {unstable}",
    )

    if run["target"] != target.name:
        st.warning(f"아래 결과는 **{run['target']}** 기준 순위입니다. "
                   f"{target.name} 순위가 필요하면 **순위 조회**를 다시 누르세요.")
        stages["judge"] = ui.Stage(ui.WARN, f"{run['target']} 기준 결과")

    # 열어 둔 채 시간이 지나면 지금 순위가 아니다. 오래된 표를 현재로 착각하지 않게.
    if age_min >= 30:
        st.warning(
            f"이 결과는 **{ran_at:%H:%M}** 에 잰 값입니다 ({int(age_min)}분 전). "
            "파워링크는 시간대마다 순위가 바뀌니, 지금 순위가 필요하면 **순위 조회**를 다시 누르세요."
        )
    # 네이버 마크업이 바뀌면 nclk 순위 대신 '등장 순서'로 세는 안전망이 돈다.
    # 대개 맞지만 보장은 없으니 조용히 넘기지 않는다.
    if len(changed):
        st.error(
            f"{len(changed)}개 키워드에서 네이버 페이지 구조가 평소와 달랐습니다. "
            "순위를 페이지 내 등장 순서로 계산했으니 몇 개는 직접 확인해 주세요. "
            "계속 반복되면 수집기(app/collector.py) 수정이 필요합니다."
        )
    if len(errs):
        st.warning(
            f"{len(errs)}개 키워드는 **측정에 실패**했습니다(0위가 아닙니다). "
            "잠시 뒤 다시 조회하세요: " + ", ".join(errs["키워드"].tolist()[:5])
        )
    if len(beyond):
        st.info(
            f"{len(beyond)}개 키워드는 '최대 조회 페이지'까지 보고도 못 찾아 0위로 적었습니다. "
            "그 뒤에 있을 수 있으니, 필요하면 사이드바에서 페이지 수를 늘리세요."
        )
else:
    stages["judge"] = ui.Stage(ui.WAIT, f"{repeat}회 측정 → 중앙값")
    st.caption("수집이 끝나면 키워드별 대표 순위와 노출 현황이 여기 나옵니다.")


# ══════════════════════════════════════════════════════════ ④ 리포트
st.markdown(ui.section_html(4, "리포트", "날짜 / (조회시각) / 키워드 / 순위 / 구분 / 입찰가"),
            unsafe_allow_html=True)

if df is not None and run:
    ran_at = run["ran_at"]
    sort_by = st.radio("정렬", ["set 순서", "순위 좋은 순"], horizontal=True,
                       label_visibility="collapsed")
    view = df.sort_values("_순위", kind="stable") if sort_by == "순위 좋은 순" else df

    st.dataframe(
        ui.style_result(view, RESULT_COLS, RANK_COL),
        hide_index=True,
        width="stretch",
        height=min(760, 40 + 35 * len(view)),
    )
    st.caption(
        f"{ran_at:%Y-%m-%d %H:%M} 시점의 순위입니다. "
        "**0위 = 미노출**(설정한 페이지 범위 안에서 못 찾음), "
        f"**{FAIL_TEXT}** = 네트워크 등으로 값을 얻지 못함.  \n{ui.RANK_LEGEND}"
    )

    with_time = st.checkbox(
        "내려받기에 조회 시각 넣기", value=False,
        help="체크하면 날짜 다음에 '조회시각' 열이 들어갑니다. "
             "하루에 여러 번 재서 시간대별로 비교할 때 켜세요.",
    )
    stamp = ran_at.strftime("%Y%m%d_%H%M")
    out = view[RESULT_COLS].copy()
    if with_time:
        out.insert(1, "조회시각", ran_at.strftime("%H:%M"))
    d1 = d2 = st.container(horizontal=True)
    # 엑셀이 UTF-8 CSV 를 CP949 로 읽어 한글을 깨뜨린다. BOM 을 붙여야 한다.
    d1.download_button(
        "CSV 내려받기", out.to_csv(index=False).encode("utf-8-sig"),
        file_name=f"파워링크순위_{stamp}.csv", mime="text/csv", width="content",
    )
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        out.to_excel(w, sheet_name="노출순위", index=False)
    d2.download_button(
        "엑셀 내려받기", buf.getvalue(),
        file_name=f"파워링크순위_{stamp}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        width="content",
    )
    stages["report"] = ui.Stage(
        ui.DONE, "표·엑셀·CSV 준비" + (" · 이력 저장" if run.get("saved") else ""))
else:
    stages["report"] = ui.Stage(ui.WAIT, "표 · 엑셀 · CSV")
    st.caption("판정된 순위가 정의서 양식의 표로 나오고, 엑셀·CSV 로 내려받을 수 있습니다.")

draw_pipe()
