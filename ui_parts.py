# -*- coding: utf-8 -*-
"""화면 부품 — 봇의 구조(단계)를 화면에 드러내는 조각들.

화면은 봇이 일하는 순서 그대로 네 단계로 짠다.

    ① 키워드 set  →  ② 수집 봇  →  ③ 순위 판정  →  ④ 리포트
       무엇을 볼지      네이버에서        반복 측정을       표·엑셀·이력
                        광고 목록 읽기    중앙값으로 합침

맨 위 파이프라인 막대가 각 단계의 상태(대기/진행/완료/주의/실패)를 보여 주고,
실행 중에는 ② 의 봇 로그가 키워드 하나 끝날 때마다 한 줄씩 늘어난다.

엔진(app/)은 화면을 모른다. 이 파일은 Streamlit 화면에서만 쓴다.
"""
from __future__ import annotations

import base64
import html
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from app import __version__
from app.collector import ABSENT, BEYOND, ERROR, FOUND, PARSE_NCLK, KeywordResult, Target
from app.config import ROOT

PRODUCT = "파워링크 노출순위 RPA"
LOGO_PATH = ROOT / "assets" / "logo.svg"

# 상태
WAIT, RUN, DONE, WARN, FAIL = "wait", "run", "done", "warn", "fail"

STAGES = (
    ("set", "키워드 set"),
    ("collect", "수집 봇"),
    ("judge", "순위 판정"),
    ("report", "리포트"),
)

# 색은 반투명으로만 쓴다. Streamlit 라이트·다크 테마 어느 쪽 배경에서도 읽히게.
CSS = """
<style>
/* 파이프라인 막대: 놓인 칸의 폭으로 4칸 한 줄 ↔ 2×2 를 정한다(컨테이너 쿼리). 화면 폭으로 정하면
   사이드바가 있는 1024px 화면에서 3+1 로 깨지고 끝에 갈 곳 없는 화살표가 남았다. */
.pl-pipe-wrap{container-type:inline-size;margin:.25rem 0 1.25rem}
.pl-pipe{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:1.1rem}
.pl-step{position:relative;min-width:0;display:flex;gap:.65rem;align-items:center;padding:.65rem .85rem;
  border-radius:.65rem;border:1px solid rgba(128,128,128,.25);background:rgba(128,128,128,.05)}
.pl-num{flex:none;width:1.65rem;height:1.65rem;border-radius:50%;display:flex;align-items:center;
  justify-content:center;font-weight:700;font-size:.85rem;background:rgba(128,128,128,.2)}
.pl-title{font-weight:600;font-size:.93rem;line-height:1.25}
.pl-sub{font-size:.78rem;opacity:.72;line-height:1.3;margin-top:.1rem}
.pl-step:not(:last-child)::after{content:"→";position:absolute;right:-.95rem;top:50%;
  transform:translateY(-50%);opacity:.35;font-size:.95rem}
.pl-step > div:last-child{min-width:0}
.pl-title,.pl-sub{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
@container (max-width:760px){.pl-pipe{grid-template-columns:repeat(2,minmax(0,1fr));gap:.6rem}
  .pl-step::after{display:none}}
.pl-step.run{border-color:#ff4b4b;background:rgba(255,75,75,.08)}
.pl-step.run .pl-num{background:#ff4b4b;color:#fff;animation:plpulse 1.1s ease-in-out infinite}
.pl-step.done{border-color:rgba(22,163,74,.45)}
.pl-step.done .pl-num{background:#16a34a;color:#fff}
.pl-step.warn{border-color:rgba(217,119,6,.55)}
.pl-step.warn .pl-num{background:#d97706;color:#fff}
.pl-step.fail{border-color:rgba(220,38,38,.6)}
.pl-step.fail .pl-num{background:#dc2626;color:#fff}
@keyframes plpulse{0%,100%{opacity:1}50%{opacity:.4}}
.pl-sec{display:flex;align-items:center;flex-wrap:wrap;gap:.15rem .55rem;margin:1.4rem 0 .35rem;
  font-weight:700;font-size:1.08rem}
.pl-sec > span{white-space:nowrap}
.pl-sec .pl-num{width:1.5rem;height:1.5rem;font-size:.8rem;background:#ff4b4b;color:#fff}
.pl-sec small{font-weight:400;font-size:.8rem;opacity:.65}


/* ── 페이지 공통 ─────────────────────────────────────────── */
/* 한글은 기본값이면 글자 단위로 줄이 바뀌어 '내려받/기', '받으세/요' 처럼 단어가 잘린다.
   단어 단위로 바꾸고, 공백 없는 아주 긴 덩어리만 어디서든 끊게 한다. */
.stApp{word-break:keep-all;overflow-wrap:anywhere}
/* 버튼 글자는 한 줄로 둔다. 자리가 모자라면 버튼째 다음 줄로 내려가게 버튼 줄은 가로 컨테이너로 짠다. */
.stButton button p,.stDownloadButton button p,[data-testid="stPopover"] button p,
[data-testid="stFormSubmitButton"] button p{white-space:nowrap}
/* 헤더(로고·메뉴)와 본문이 같은 왼쪽 선에서 시작하게 한다. 본문 폭을 제한하고 가운데 두면
   화면 폭에 따라 본문만 움직여 메뉴를 옮길 때마다 제목 위치가 들쭉날쭉했다(1440px 에서 124px 차이). */
:root{--pl-gutter:2rem}
.block-container{padding-top:4.2rem;max-width:none!important;
  padding-left:var(--pl-gutter)!important;padding-right:var(--pl-gutter)!important}
/* Streamlit 헤더 줄은 왼쪽 여백이 16px 로 고정이다. 본문 여백에 맞춰 더 민다. */
[data-testid="stToolbar"] > div:first-child{padding-left:calc(var(--pl-gutter) - 16px);
  padding-right:calc(var(--pl-gutter) - 16px)}
/* 키워드 set 줄: set 선택 칸이 최소 240px 를 갖는다. 좁은 화면에서는 한 줄을 다 쓰고 버튼이 아래로 내려간다
   (버튼 사이에 끼면 휴대폰에서 set 이름이 '엔카_파워링...' 으로 잘렸다). */
.st-key-set_row{flex-wrap:wrap}
/* 줄을 차지하는 건 선택 칸을 감싼 바깥 요소(.st-key-set_name)다 — 안쪽에 걸면 효과가 없다 */
.st-key-set_row > .st-key-set_name{flex:1 1 240px!important;min-width:240px}
@media (max-width:640px){.st-key-set_row > .st-key-set_name{flex-basis:100%!important}}
/* Streamlit 마크다운의 p 글자 크기 규칙이 더 구체적이라 !important 로 눌러야 위젯 라벨과 같아진다 */
p.pl-label,.stMarkdown p.pl-label{font-size:.875rem!important;line-height:1.6!important;margin:0 0 .25rem!important}
.pl-user{display:flex;align-items:center;gap:.55rem;min-width:0}
.pl-user .pl-av{flex:none;width:2rem;height:2rem;border-radius:50%;display:flex;align-items:center;
  justify-content:center;font-weight:700;font-size:.85rem;background:rgba(255,75,75,.14);color:#ff4b4b}
.pl-user b{display:block;font-size:.88rem;line-height:1.2;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pl-user small{display:block;font-size:.74rem;opacity:.65;line-height:1.2}
.pl-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:1rem;margin-bottom:.5rem}
.pl-hero{display:flex;align-items:flex-end;justify-content:space-between;gap:1rem;flex-wrap:wrap;
  padding:.2rem 0 1rem;margin-bottom:.6rem;border-bottom:1px solid rgba(128,128,128,.18)}
.pl-hero h1{font-size:1.75rem;font-weight:800;margin:0;padding:0;line-height:1.25;letter-spacing:-.01em}
.pl-hero p{margin:.3rem 0 0;font-size:.9rem;opacity:.68}
.pl-chips{display:flex;gap:.4rem;flex-wrap:wrap}
.pl-chip{font-size:.78rem;padding:.22rem .6rem;border-radius:999px;border:1px solid rgba(128,128,128,.28);
  background:rgba(128,128,128,.06);white-space:nowrap}
.pl-chip b{font-weight:700}
.pl-chip.accent{border-color:rgba(255,75,75,.45);background:rgba(255,75,75,.08)}
.pl-card{border:1px solid rgba(128,128,128,.22);border-radius:.75rem;padding:1rem 1.1rem;
  background:rgba(128,128,128,.035);height:100%}
.pl-card h4{margin:0 0 .35rem;font-size:.98rem}
.pl-card p{margin:0;font-size:.86rem;opacity:.75;line-height:1.5}
.pl-footer{margin-top:3.5rem;padding:1.1rem 0 .6rem;border-top:1px solid rgba(128,128,128,.2);
  display:flex;justify-content:space-between;align-items:center;gap:.8rem 1.5rem;flex-wrap:wrap;
  font-size:.78rem;opacity:.72}
.pl-footer .pl-brand{display:flex;align-items:center;gap:.6rem}
.pl-footer svg{height:14px;width:auto}
.pl-footer .pl-note{flex:1 1 320px;text-align:center}
.pl-footer-wrap{container-type:inline-size}
@container (max-width:900px){.pl-footer{flex-direction:column;align-items:flex-start;gap:.4rem}
  .pl-footer .pl-note{text-align:left;flex:none}}
@media (max-width:640px){:root{--pl-gutter:1rem}.pl-footer .pl-note{text-align:left}
  .block-container{padding-top:3.6rem}}
</style>
"""

_BADGE = {DONE: "✓", WARN: "!", FAIL: "✕"}


@dataclass
class Stage:
    status: str = WAIT
    detail: str = ""


def new_stages() -> dict[str, Stage]:
    return {key: Stage() for key, _ in STAGES}


def pipeline_html(stages: dict[str, Stage]) -> str:
    parts = []
    for i, (key, title) in enumerate(STAGES, start=1):
        st_ = stages[key]
        badge = _BADGE.get(st_.status, str(i))
        parts.append(
            f'<div class="pl-step {st_.status}" title="{html.escape(title)} · {html.escape(st_.detail)}">'
            f'<div class="pl-num">{badge}</div>'
            f'<div><div class="pl-title">{html.escape(title)}</div>'
            f'<div class="pl-sub">{html.escape(st_.detail) or "&nbsp;"}</div></div></div>'
        )
    return '<div class="pl-pipe-wrap"><div class="pl-pipe">' + "".join(parts) + "</div></div>"


def section_html(num: int, title: str, sub: str = "") -> str:
    small = f"<small>{html.escape(sub)}</small>" if sub else ""
    return (f'<div class="pl-sec"><div class="pl-num">{num}</div>'
            f"<span>{html.escape(title)}</span>{small}</div>")


# ───────────────────────────────────────────────────────────────── 봇 로그


def text_width(text: str) -> int:
    """고정폭 글꼴에서의 표시 폭. 한글은 두 칸을 차지한다."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - text_width(text))


def log_line(round_no: int, repeat: int, keyword: str, res: KeywordResult,
             target: Target, kw_width: int = 18) -> str:
    """봇 로그 한 줄.  17:08:03  ✔ [1/3] p7   중고차매입          → 101위 · 재시도 1

    고정폭 칸(시각·아이콘·회차·페이지)을 앞에 두고 키워드를 뒤로 보낸다. 브라우저의
    고정폭 글꼴에서 한글이 정확히 영문 두 칸이 아니라, 키워드 뒤에 칸을 두면 줄마다
    어긋난다. 키워드 폭 맞춤(kw_width)은 결과 위치를 대략 모아 주는 정도다.
    """
    sample = res.sample_of(target)
    if sample.status == FOUND:
        icon, text = "✔", f"{sample.rank}위"
    elif sample.status == ABSENT:
        icon, text = "·", f"미노출 (광고 {res.total_ads}개 모두 확인)"
    elif sample.status == BEYOND:
        icon, text = "…", f"{res.scanned_to}위까지 없음"
    else:
        reason = (res.error or "").split("실패: ")[-1]
        icon, text = "✖", f"실패 · {reason}"
    extra = []
    if res.retries:
        extra.append(f"재시도 {res.retries}")
    if res.parse_mode != PARSE_NCLK and res.items:
        extra.append("⚠ 페이지 구조 변경")
    tail = (" · " + " · ".join(extra)) if extra else ""
    pages = f"p{res.pages_fetched}"
    return (f"{datetime.now():%H:%M:%S}  {icon} [{round_no}/{repeat}] {pages:<4} "
            f"{_pad(keyword, kw_width)} → {text}{tail}")


# ─────────────────────────────────────────────────────────────── 결과 색칠

RANK_LEGEND = "초록 = 3위 이내 · 파랑 = 첫 페이지(15위 내) · 회색 = 미노출 · 빨강 = 측정 실패"


def style_result(view: pd.DataFrame, cols: list[str], rank_col: str):
    """순위 칸만 색칠한다. 숨은 열 _상태/_순위 를 보고 정한다."""
    status = view["_상태"]
    rank = view["_순위"]

    def css(idx) -> str:
        s, r = status.loc[idx], rank.loc[idx]
        if s == ERROR:
            return "background-color: rgba(220,38,38,.16); color: #dc2626; font-weight: 600"
        if s in (ABSENT, BEYOND):
            return "color: rgba(128,128,128,.95)"
        if r <= 3:
            return "background-color: rgba(22,163,74,.18); font-weight: 600"
        if r <= 15:
            return "background-color: rgba(59,130,246,.13)"
        return ""

    def row_styles(row):
        return [css(row.name) if c == rank_col else "" for c in row.index]

    return view[cols].style.apply(row_styles, axis=1)


# ─────────────────────────────────────────────────────────────── 로고·머리·꼬리


def logo_svg() -> str:
    """assets/logo.svg 원본. fill="currentColor" 라 둘러싼 글자색을 따라간다."""
    try:
        return LOGO_PATH.read_text(encoding="utf-8")
    except OSError:
        return ""


def logo_data_uri(color: str) -> str:
    """st.logo 용. <img> 로 그려지면 currentColor 가 검정이 되므로 테마 색을 박아 넣는다."""
    svg = logo_svg()
    if not svg:
        return ""
    svg = svg.replace("currentColor", color)
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")


def _inline_logo() -> str:
    # 꼬리말에 그대로 넣는다. 크기는 CSS 가 정한다.
    # 공백을 한 칸으로 줄인다. 들여쓰기가 남아 있으면 마크다운이 코드 블록으로 오해할 수 있다.
    svg = re.sub(r'\s(width|height)="[^"]*"', "", logo_svg(), count=2)
    return re.sub(r"\s+", " ", svg).strip()


def page_header(title: str, subtitle: str = "", chips: list[tuple[str, str, bool]] | None = None) -> str:
    """페이지 머리. chips: [(라벨, 값, 강조?)]"""
    chip_html = "".join(
        f'<span class="pl-chip{" accent" if accent else ""}">{html.escape(k)} <b>{html.escape(v)}</b></span>'
        for k, v, accent in (chips or [])
    )
    sub = f"<p>{html.escape(subtitle)}</p>" if subtitle else ""
    return (f'<div class="pl-hero"><div><h1>{html.escape(title)}</h1>{sub}</div>'
            f'<div class="pl-chips">{chip_html}</div></div>')


def footer_html() -> str:
    return (
        '<div class="pl-footer-wrap"><div class="pl-footer">'
        f'<div class="pl-brand">{_inline_logo()}<span>{PRODUCT} v{__version__}</span></div>'
        '<div class="pl-note">네이버 모바일 파워링크(m.ad.search.naver.com) 기준 · '
        '버튼을 누른 그 시각의 순위 · 정확한 순위를 위해 가정용 회선에서 실행하세요</div>'
        '<div>© 2026 teammint</div>'
        '</div></div>'
    )


def card(title: str, body: str) -> str:
    return f'<div class="pl-card"><h4>{html.escape(title)}</h4><p>{html.escape(body)}</p></div>'


def card_grid(cards: list[tuple[str, str]]) -> str:
    """카드 여러 장을 같은 높이로 나란히. st.columns 에 따로 넣으면 글 길이에 따라 높이가 달라진다."""
    return '<div class="pl-grid">' + "".join(card(t, b) for t, b in cards) + "</div>"


def label(text: str) -> str:
    """위젯 라벨과 같은 크기의 제목(마크다운 기본 글자는 라벨보다 커서 줄이 안 맞는다)."""
    return f'<p class="pl-label">{html.escape(text)}</p>'


# ─────────────────────────────────────────────────────────────── 리포트 공통
RANK_COL = "순위"          # 정의서: 'MO - 판매' → '순위'
RESULT_COLS = ["날짜", "키워드", RANK_COL, "구분", "입찰가"]
FAIL_TEXT = "측정 실패"


def rank_text(rank: int | None, status: str | None = None) -> str:
    """문서 표기법. 미노출은 '0위', 측정 실패는 따로 적는다."""
    if status == ERROR:
        return FAIL_TEXT
    return "0위" if rank is None else f"{rank} 위"


def excel_bytes(df: pd.DataFrame, sheet: str = "노출순위") -> bytes:
    import io

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        df.to_excel(w, sheet_name=sheet, index=False)
    return buf.getvalue()


def csv_bytes(df: pd.DataFrame) -> bytes:
    # 엑셀이 UTF-8 CSV 를 CP949 로 읽어 한글을 깨뜨린다. BOM 을 붙여야 한다.
    return df.to_csv(index=False).encode("utf-8-sig")


def stop_page() -> None:
    """페이지를 여기서 끝낸다. 꼬리말을 먼저 그린다(st.stop() 만 쓰면 꼬리말이 빠진다)."""
    import streamlit as st

    st.markdown(footer_html(), unsafe_allow_html=True)
    st.stop()


def user_badge(user_id: str, role_label: str) -> str:
    """사이드바 맨 위의 로그인 사용자 표시."""
    initial = html.escape((user_id or "?")[:1].upper())
    return (f'<div class="pl-user"><div class="pl-av">{initial}</div>'
            f'<div><b>{html.escape(user_id)}</b><small>{html.escape(role_label)}</small></div></div>')


def login_head_html() -> str:
    """로그인 카드 머리: 로고(흰색 — 배경이 늘 어둡다) + 제목."""
    return (f'<div class="pl-login-head">{_inline_logo()}'
            f'<h2>{PRODUCT}</h2><p>로그인하고 순위 조회 봇을 시작하세요</p></div>')
