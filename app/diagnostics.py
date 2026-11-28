# -*- coding: utf-8 -*-
"""시스템 점검 — 관리자 화면에서 쓴다.

1. 네이버 연결·파싱: 키워드 하나의 1페이지를 받아 응답 시간, 광고 수, 파싱 방식을 본다.
   파싱 방식이 nclk 가 아니면 네이버 마크업이 바뀐 것이다.
2. 회선 점검: 네이버는 접속 IP 에 따라 다른 광고 세트를 준다. 데이터센터·VPN IP 에서는
   광고가 40% 가량 적게 나와 순위가 실제보다 좋게 찍힌다(README 3장).
   가정용 회선에서 잰 '기준 광고 수'를 저장해 두고, 지금 값이 그보다 크게 적으면 경고한다.
"""
from __future__ import annotations

import platform
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from . import __version__
from .collector import PowerLinkCollector, parse_mode_of

# 기준보다 이만큼 이상 적으면 회선을 의심한다. 실측 차이는 약 40%,
# 광고 로테이션으로 인한 평소 흔들림은 10% 안쪽이라 그 사이로 잡는다.
LINE_DROP_WARN = 0.25


@dataclass
class NaverCheck:
    ok: bool
    keyword: str
    latency_ms: int = 0
    total_ads: int = 0
    items: int = 0
    parse_mode: str = ""
    error: str = ""


def check_naver(keyword: str, collector: PowerLinkCollector | None = None) -> NaverCheck:
    collector = collector or PowerLinkCollector(retries=0)
    started = time.perf_counter()
    try:
        html = collector._fetch(keyword, 1)
    except Exception as exc:  # noqa: BLE001 — 점검 화면은 어떤 실패든 그대로 보여 준다
        return NaverCheck(False, keyword, error=str(exc))
    latency = int((time.perf_counter() - started) * 1000)
    items, total = PowerLinkCollector.parse(html, 1)
    if not items:
        return NaverCheck(False, keyword, latency, total or 0, 0, "",
                          "광고 목록을 찾지 못했습니다(페이지 구조 변경 또는 차단 의심).")
    return NaverCheck(True, keyword, latency, total or 0, len(items), parse_mode_of(items))


def line_verdict(current_ads: int, baseline_ads: int | None) -> tuple[str, str]:
    """(상태, 설명). 상태는 ok / warn / unknown."""
    if not baseline_ads:
        return "unknown", "기준값이 없습니다. 가정용 회선에서 '기준값으로 저장'을 한 번 눌러 두세요."
    drop = 1 - current_ads / baseline_ads
    if drop >= LINE_DROP_WARN:
        return "warn", (f"광고가 기준({baseline_ads}개)보다 {drop:.0%} 적습니다. "
                        "데이터센터·VPN·회사 프록시 회선이면 순위가 실제보다 좋게 나옵니다.")
    return "ok", f"기준({baseline_ads}개)과 비슷합니다({current_ads}개)."


def env_info(paths: dict[str, Path]) -> list[dict]:
    import streamlit

    rows = [
        {"항목": "프로그램 버전", "값": __version__},
        {"항목": "파이썬", "값": f"{platform.python_version()} ({sys.executable})"},
        {"항목": "Streamlit", "값": streamlit.__version__},
        {"항목": "운영체제", "값": f"{platform.system()} {platform.release()}"},
    ]
    for label, p in paths.items():
        size = p.stat().st_size if p.exists() else None
        rows.append({
            "항목": label,
            "값": f"{p}  ({'없음' if size is None else f'{size / 1024:,.1f} KB'})",
        })
    return rows
