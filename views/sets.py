# -*- coding: utf-8 -*-
"""키워드 set 관리 — set 목록·이름 변경·복제·삭제·엑셀 가져오기/내보내기.

순위 조회 화면에는 정의서 예시대로 '+ 새 set / set 저장 / 행 추가'만 두고,
나머지 관리는 여기서 한다. 특히 엑셀 가져오기는 담당자가 받는
'기본 키워드 및 입찰가 데이터'를 손으로 옮겨 적지 않고 바로 set 으로 만들기 위한 것이다.
"""
from __future__ import annotations

import io

import pandas as pd
import streamlit as st

import ui_parts as ui
from app import config as config_mod, keyword_sets
from app.keyword_sets import CATEGORIES, format_bid

ss = st.session_state
cfg = config_mod.load()
sets = keyword_sets.load(seed_keywords=cfg.keywords)


def _after_change(select: str | None = None) -> None:
    """순위 조회 화면의 편집기가 바뀐 파일을 다시 읽게 한다."""
    ss.pop("work_rows", None)
    ss["editor_ver"] = ss.get("editor_ver", 0) + 1
    if select:
        ss["_select_set"] = select


st.markdown(ui.page_header(
    "키워드 set 관리",
    "set 을 정리하고, 엑셀로 받은 키워드·구분·입찰가를 그대로 가져옵니다",
    chips=[("set", f"{len(sets)}개", True),
           ("키워드 합계", f"{sum(len(s.rows) for s in sets)}개", False)],
), unsafe_allow_html=True)

# ══════════════════════════════════════════════════════════ set 목록
st.markdown(ui.section_html(1, "set 목록", "구분·입찰가가 얼마나 채워졌는지 한눈에"),
            unsafe_allow_html=True)
overview = pd.DataFrame([{
    "set": s.name,
    "키워드": len(s.rows),
    **{c: sum(1 for r in s.rows if r.category == c) for c in CATEGORIES},
    "구분 미지정": sum(1 for r in s.rows if not r.category),
    "입찰가 입력": f"{sum(1 for r in s.rows if r.bid is not None)} / {len(s.rows)}",
} for s in sets])
st.dataframe(overview, hide_index=True, width="stretch")

# ══════════════════════════════════════════════════════════ 선택한 set
st.markdown(ui.section_html(2, "set 다루기", "사이드바에서 고른 set — 미리보기 · 이름 변경 · 복제 · 삭제 · 엑셀 내보내기"),
            unsafe_allow_html=True)
names = [s.name for s in sets]
# 그려진 위젯 값은 코드로 못 바꾼다. 이름 변경·복제 뒤 선택을 옮길 때는 표시만 남겼다가
# 다음 실행에서 위젯을 그리기 전에 반영한다.
if "_mgr_select" in ss:
    ss["mgr_set"] = ss.pop("_mgr_select")
if ss.get("mgr_set") not in names:
    last = ss.get("_keep::set")             # 순위 조회에서 마지막으로 고른 set
    ss["mgr_set"] = last if last in names else names[0]
# set 선택은 사이드바에 둔다. 아래 '다루기' 탭들이 모두 이 선택을 따른다.
st.sidebar.header("set 선택")
name = st.sidebar.selectbox("다룰 set", names, key="mgr_set")
current = next(s for s in sets if s.name == name)
n = len(current.rows)
c_cat = sum(1 for r in current.rows if r.category)
c_bid = sum(1 for r in current.rows if r.bid is not None)
m1, m2 = st.sidebar.columns(2)
m1.metric("키워드", n)
m2.metric("구분 채움", f"{c_cat}/{n}")
st.sidebar.progress(c_bid / n if n else 0.0, text=f"입찰가 입력 {c_bid}/{n}")
st.sidebar.page_link("views/run.py", label="이 set 으로 순위 조회하기", icon=":material/travel_explore:")
st.sidebar.caption("순위 조회 화면에서 이 set 을 골라 바로 조회할 수 있습니다.")

t_view, t_rename, t_copy, t_export, t_delete = st.tabs(
    ["미리보기", "이름 변경", "복제", "엑셀 내보내기", "삭제"])

with t_view:
    preview = pd.DataFrame(keyword_sets.to_table_records(current.rows))
    if preview.empty:
        st.caption("키워드가 없는 set 입니다. 순위 조회 화면에서 행을 추가하거나 엑셀로 가져오세요.")
    else:
        preview["입찰가"] = [format_bid(r.bid) for r in current.rows]
        st.dataframe(preview, hide_index=True, width="stretch",
                     height=min(420, 40 + 35 * len(preview)))

with t_rename:
    new_name = st.text_input("새 이름", value=name, key="mgr_rename")
    if st.button("이름 바꾸기", type="primary", disabled=new_name.strip() in ("", name)):
        try:
            keyword_sets.rename_set(name, new_name)
        except ValueError as exc:
            st.error(str(exc))
        else:
            _after_change(new_name.strip() if ss.get("_keep::set") == name else None)
            ss["_mgr_select"] = new_name.strip()
            st.toast(f"'{name}' → '{new_name.strip()}'")
            st.rerun()

with t_copy:
    copy_name = st.text_input("복제본 이름", value=f"{name} 복사본", key="mgr_copy")
    if st.button("복제하기", type="primary", disabled=not copy_name.strip()):
        if copy_name.strip() in names:
            st.error("같은 이름의 set 이 이미 있습니다.")
        else:
            keyword_sets.save_set(copy_name, [r.to_dict() for r in current.rows])
            _after_change()
            ss["_mgr_select"] = copy_name.strip()
            st.toast(f"'{copy_name.strip()}' 을 만들었습니다.")
            st.rerun()

with t_export:
    out = pd.DataFrame(keyword_sets.to_table_records(current.rows),
                       columns=["키워드", "구분", "입찰가"])
    st.caption("정의서와 같은 '키워드 / 구분 / 입찰가' 3열로 내보냅니다. "
               "엑셀에서 고친 뒤 아래 '가져오기'로 다시 넣을 수 있습니다.")
    st.download_button("엑셀로 내려받기", ui.excel_bytes(out, sheet="키워드 set"),
                       file_name=f"키워드set_{name}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

with t_delete:
    if len(sets) < 2:
        st.caption("마지막 하나 남은 set 은 지울 수 없습니다.")
    else:
        st.warning(f"**{name}** ({len(current.rows)}개 키워드)을 지웁니다. 되돌릴 수 없습니다.")
        sure = st.checkbox("지우겠습니다", key="mgr_del_sure")
        if st.button("삭제", type="primary", disabled=not sure):
            keyword_sets.delete_set(name)
            _after_change()
            st.toast(f"'{name}' 을 지웠습니다.")
            st.rerun()

# ══════════════════════════════════════════════════════════ 가져오기
st.markdown(ui.section_html(3, "엑셀·CSV 가져오기",
                            "머리글이 '키워드 / 구분 / 입찰가'인 표 — 아니면 열을 직접 고릅니다"),
            unsafe_allow_html=True)

# 양식 버튼은 업로드 칸 위 안내 줄 오른쪽에 둔다. 업로드 칸 옆에 두면 파일을 올렸을 때
# 업로드 칸 높이가 바뀌어 버튼이 엉뚱한 높이로 내려갔다.
st.caption("정의서 양식(키워드 / 구분 / 입찰가)으로 된 엑셀이 가장 정확합니다. "
           "처음이라면 사이드바의 '빈 양식 받기'로 시작하세요.")
template = pd.DataFrame([
    {"키워드": "내차팔기", "구분": "판매", "입찰가": 1200},
    {"키워드": "중고차매매사이트", "구분": "매매", "입찰가": 850},
    {"키워드": "헤이딜러", "구분": "경쟁사", "입찰가": 300},
])
st.sidebar.divider()
st.sidebar.header("가져오기")
st.sidebar.download_button("빈 양식 받기 (엑셀)", ui.excel_bytes(template, sheet="키워드 set"),
                           file_name="키워드set_양식.xlsx", width="stretch",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
st.sidebar.caption("양식에 키워드·구분·입찰가를 채워 본문 ③ 에 올리세요.")
upload = st.file_uploader("파일 선택", type=["xlsx", "xls", "csv"], label_visibility="collapsed")


def read_table(file, sheet, has_header: bool) -> pd.DataFrame:
    data = file.getvalue()
    header = 0 if has_header else None
    if file.name.lower().endswith(".csv"):
        # 엑셀에서 'CSV' 로 저장하면 CP949 인 경우가 많다.
        for enc in ("utf-8-sig", "cp949"):
            try:
                df = pd.read_csv(io.BytesIO(data), encoding=enc, dtype=str, header=header)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ValueError("CSV 인코딩을 알 수 없습니다. 엑셀(xlsx)로 저장해서 올려 주세요.")
    else:
        df = pd.read_excel(io.BytesIO(data), dtype=str, sheet_name=sheet, header=header)
    if not has_header:
        df.columns = [f"{i + 1}열" for i in range(df.shape[1])]
    return df


if upload is not None:
    # ── 시트 ──
    sheet = 0
    if not upload.name.lower().endswith(".csv"):
        try:
            sheets = pd.ExcelFile(io.BytesIO(upload.getvalue())).sheet_names
        except Exception as exc:  # noqa: BLE001
            st.error(f"엑셀 파일을 열지 못했습니다: {exc}")
            ui.stop_page()
        if len(sheets) > 1:
            sheet = st.selectbox(f"시트 선택 (이 파일에는 시트가 {len(sheets)}개 있습니다)", sheets)

    has_header = not st.checkbox("첫 줄이 머리글이 아니라 데이터입니다", value=False,
                                 help="체크하면 열 이름 대신 '1열, 2열 …' 로 보여 줍니다.")
    try:
        table = read_table(upload, sheet, has_header)
    except Exception as exc:  # noqa: BLE001 — 어떤 파일이든 이유를 보여 준다
        st.error(f"파일을 읽지 못했습니다: {exc}")
        ui.stop_page()
    if table.empty:
        st.warning("이 시트에는 데이터가 없습니다.")
        ui.stop_page()

    # ── 열 연결 ── 머리글로 찾은 열만 미리 골라 두고, 못 찾은 것은 사용자가 고른다.
    # (예전처럼 앞의 세 열을 멋대로 키워드·구분·입찰가로 보지 않는다.)
    found = keyword_sets.detect_columns(table.columns) if has_header else {}
    cols = list(table.columns)
    NONE = "(가져오지 않음)"
    if len(found) == 3:
        st.caption("머리글에서 '키워드 / 구분 / 입찰가' 열을 찾았습니다. 다르면 아래에서 바꾸세요.")
    else:
        missing = [label for key, label in (("keyword", "키워드"), ("category", "구분"), ("bid", "입찰가"))
                   if key not in found]
        st.info(f"머리글에서 **{' / '.join(missing)}** 열을 찾지 못했습니다. 어느 열인지 직접 골라 주세요. "
                "정의서 양식(키워드 / 구분 / 입찰가)이 아닌 파일이면 다른 파일을 올리세요.")
    m1, m2, m3 = st.columns(3)
    kw_col = m1.selectbox("키워드 열", cols, index=cols.index(found["keyword"]) if "keyword" in found else None,
                          placeholder="열 선택")
    cat_pick = m2.selectbox("구분 열", [NONE, *cols],
                            index=1 + cols.index(found["category"]) if "category" in found else 0)
    bid_pick = m3.selectbox("입찰가 열", [NONE, *cols],
                            index=1 + cols.index(found["bid"]) if "bid" in found else 0)

    if kw_col is None:
        ui.stop_page()
    result = keyword_sets.import_table(table, {
        "keyword": kw_col,
        "category": None if cat_pick == NONE else cat_pick,
        "bid": None if bid_pick == NONE else bid_pick,
    }, first_data_row=2 if has_header else 1)
    imported = result.rows
    if not imported:
        st.warning("고른 키워드 열에 값이 없습니다.")
        ui.stop_page()

    # ── 점검 결과 ──
    st.success(f"{len(imported)}개 키워드를 읽었습니다"
               + (f" (키워드가 빈 {result.skipped}행은 건너뜀)" if result.skipped else "") + ".")
    if result.bad_bids:
        where = ", ".join(f"{row}행" for row, _ in result.bad_bids[:8])
        more = f" 외 {len(result.bad_bids) - 8}곳" if len(result.bad_bids) > 8 else ""
        st.warning(
            f"입찰가로 읽지 못한 칸 **{len(result.bad_bids)}개** (엑셀 {where}{more}) — 비워서 가져옵니다. "
            f"입찰가는 `1200`, `1,200`, `1,200원` 형식이고 "
            f"{keyword_sets.BID_MIN:,}원~{keyword_sets.BID_MAX:,}원 사이여야 합니다.")
    if result.numeric_keywords:
        st.warning(f"숫자만 있는 키워드가 **{result.numeric_keywords}개** 있습니다. "
                   "행 번호나 ID 열을 키워드 열로 고른 건 아닌지 확인하세요.")
    if result.unknown_categories:
        st.info(f"구분 값이 경쟁사·판매·매매가 아닌 칸 {result.unknown_categories}개는 미지정으로 들어갑니다.")

    pv = pd.DataFrame(keyword_sets.to_table_records(imported))
    pv["입찰가"] = [format_bid(r.bid) for r in imported]
    st.dataframe(pv, hide_index=True, width="stretch", height=min(300, 40 + 35 * len(pv)))

    mode = st.radio("어디에 넣을까요?", ["새 set 으로 만들기", "기존 set 덮어쓰기"], horizontal=True)
    if mode == "새 set 으로 만들기":
        target_name = st.text_input("새 set 이름", value=upload.name.rsplit(".", 1)[0])
        clash = target_name.strip() in names
        if clash:
            st.caption("같은 이름의 set 이 있습니다. 다른 이름을 쓰거나 '기존 set 덮어쓰기'를 고르세요.")
    else:
        target_name = st.selectbox("덮어쓸 set", names)
        clash = False
        st.caption(f"'{target_name}' 의 키워드가 모두 이 파일 내용으로 바뀝니다.")

    # 절반 이상이 이상하면 열을 잘못 골랐거나 다른 종류의 파일일 가능성이 크다. 한 번 더 묻는다.
    sure = True
    if result.suspicious:
        st.error("읽은 값의 절반 이상이 키워드·입찰가로 보기 어렵습니다. "
                 "열을 잘못 골랐거나 키워드 파일이 아닐 수 있습니다.")
        sure = st.checkbox("내용을 확인했고, 그래도 가져오겠습니다", key="import_force")
    if st.button("가져오기", type="primary", disabled=clash or not target_name.strip() or not sure):
        keyword_sets.save_set(target_name, [r.to_dict() for r in imported])
        _after_change(target_name.strip())
        ss["_mgr_select"] = target_name.strip()
        st.toast(f"'{target_name.strip()}' 에 {len(imported)}개 키워드를 넣었습니다.")
        st.rerun()
