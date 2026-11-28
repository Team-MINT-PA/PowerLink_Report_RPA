# -*- coding: utf-8 -*-
"""네이버 모바일 파워링크 노출순위 수집기.

수집 대상: https://m.ad.search.naver.com/search.naver?where=m_expd&query=<키워드>

브라우저 자동화 없이 순수 HTTP 로 동작한다. 파워링크 목록 HTML 에는
    nclk(this, 'sct.title', '<광고ID>', <절대순위>)
형태로 순위가 그대로 박혀 나오고, `&page=N` 파라미터로 16위 이후 구간을
직접 요청할 수 있기 때문에 '더보기' 클릭을 흉내낼 필요가 없다.
"""
from __future__ import annotations

import html as html_mod
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from statistics import median_low
from typing import Iterable, Sequence

import requests

BASE_URL = "https://m.ad.search.naver.com/search.naver"
PAGE_SIZE = 15

# 담당자가 순위를 세는 환경과 똑같이 맞춘다: **PC 크롬(시크릿 창)으로 모바일 주소를 연다.**
# (요구사항 문서의 캡처 참고). 아이폰 UA 로 요청하면 키워드에 따라 광고 세트가 달라진다.
#   2026-11-28 실측 '중고차시세': 아이폰 UA 광고 62~69개·헤이딜러 5~6위 / PC UA 59개·4위
# 마크업은 같아서 파서는 그대로 쓴다.
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_ITEM_RE = re.compile(
    r'<li[^>]*class="list_item.*?(?=<li[^>]*class="list_item|<!--! //ad-list)', re.S
)
_RANK_RE = re.compile(r"nclk\(this,\s*'sct\.title',\s*'([^']+)',\s*(\d+)\)")
_SITE_RE = re.compile(r'<span class="site">(.*?)</span>', re.S)
_URL_RE = re.compile(r'<span class="url_link">(.*?)</span>', re.S)
# 제목은 tit_area 안쪽만 본다. 하단 '광고집행기간' 라벨도 span.tit 을 쓰기 때문에
# 블록 전체에서 span.tit 을 긁으면 그 라벨이 제목에 섞여 들어온다.
_TIT_AREA_RE = re.compile(r'<div class="tit_area">(.*?)</div>', re.S)
_TIT_RE = re.compile(r'<span class="tit">(.*?)</span>', re.S)
_DESC_RE = re.compile(r'<a[^>]*class="desc"[^>]*>(.*?)</a>', re.S)
_TOTAL_RE = re.compile(r'data-total="(\d+)"')
_TAG_RE = re.compile(r"<[^>]+>")

RANK_OUT = None  # 순위 밖(미노출)

# 측정 한 번의 결과 상태.
#   found   찾았다 (rank 에 순위)
#   absent  광고 목록을 끝까지 다 봤는데 없다 — 진짜 미노출
#   beyond  max_pages 까지만 보고 멈췄다 — 그 뒤 어딘가 있을 수도 있다
#   error   수집이 중간에 실패했다 — 있는지 없는지 모른다. **미노출로 세면 안 된다**
FOUND, ABSENT, BEYOND, ERROR = "found", "absent", "beyond", "error"

# 파싱 방식. nclk 가 정상이고, fallback 이 섞이면 네이버 마크업이 바뀐 것이다.
PARSE_NCLK, PARSE_FALLBACK, PARSE_MIXED = "nclk", "fallback", "mixed"


def _text(raw: str) -> str:
    """HTML 조각에서 태그를 걷어내고 순수 텍스트만 남긴다."""
    return html_mod.unescape(_TAG_RE.sub("", raw)).strip()


@dataclass(frozen=True)
class AdItem:
    rank: int
    ad_id: str
    site: str          # 광고주 업체명 (예: 현대글로비스오토벨)
    domain: str        # 표시 도메인 (예: autobell.co.kr)
    title: str
    desc: str

    @property
    def haystack(self) -> str:
        """업체 매칭에 사용할 문자열. 제목/설명은 오탐 위험이 있어 제외한다."""
        return f"{self.site} {self.domain}".lower()


@dataclass
class Target:
    """추적 대상 업체. patterns 중 하나가 업체명·도메인에 들어 있으면 그 업체 광고로 본다.

    부분 일치라는 점에 유의한다. 예를 들어 '헤이딜러, heydealer' 는
        heydealer.com         "내차팔땐 헤이딜러"   (내 차 판매)
        heydealer-market.com  "헤이딜러 인증중고차" (중고차 구매)
    를 둘 다 잡고, 둘 다 있으면 **더 위에 있는 쪽**의 순위를 낸다.
    """

    name: str
    patterns: Sequence[str]

    def matches(self, item: AdItem) -> bool:
        hay = item.haystack
        return any(p.lower() in hay for p in self.patterns)


@dataclass(frozen=True)
class Sample:
    """측정 1회에서 업체 하나의 결과."""

    status: str                 # FOUND / ABSENT / BEYOND / ERROR
    rank: int | None = None     # FOUND 일 때만 값이 있다

    def __str__(self) -> str:
        # 이력 파일의 samples 칸 표기. 예전 기록과 호환되게 미노출은 '-' 로 둔다.
        return {FOUND: str(self.rank), ABSENT: "-", BEYOND: ">", ERROR: "x"}[self.status]


@dataclass
class KeywordResult:
    keyword: str
    total_ads: int
    items: list[AdItem]
    fetched_at: datetime
    pages_fetched: int = 0
    truncated: bool = False   # 조기 종료로 뒷 구간을 안 본 경우
    error: str | None = None
    exhausted: bool = False   # 광고 목록을 끝까지 다 읽었는가
    parse_mode: str = PARSE_NCLK
    retries: int = 0          # 429/5xx·네트워크 오류로 다시 요청한 횟수 (봇 로그용)

    @property
    def scanned_to(self) -> int:
        """실제로 확인한 마지막 순위."""
        return self.items[-1].rank if self.items else 0

    def rank_of(self, target: Target) -> int | None:
        for item in self.items:
            if target.matches(item):
                return item.rank
        return RANK_OUT

    def sample_of(self, target: Target) -> Sample:
        """찾았는지, 없다고 확신하는지, 모르는지를 구분해서 돌려준다."""
        rank = self.rank_of(target)
        if rank is not None:
            return Sample(FOUND, rank)
        if self.error:
            return Sample(ERROR)
        return Sample(ABSENT if self.exhausted else BEYOND)


class CollectorError(RuntimeError):
    pass


class PowerLinkCollector:
    """키워드별 파워링크 목록을 수집한다.

    스레드 세이프하지 않은 requests.Session 을 스레드마다 하나씩 들고 간다.
    """

    def __init__(
        self,
        max_pages: int = 10,
        timeout: float = 15.0,
        retries: int = 2,
        delay_range: tuple[float, float] = (0.25, 0.7),
        max_workers: int = 5,
    ) -> None:
        self.max_pages = max_pages
        self.timeout = timeout
        self.retries = retries
        self.delay_range = delay_range
        self.max_workers = max_workers
        self._local = threading.local()

    # ------------------------------------------------------------------ HTTP

    @property
    def _session(self) -> requests.Session:
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session()
            sess.headers.update(
                {
                    "User-Agent": USER_AGENT,
                    "Accept-Language": "ko-KR,ko;q=0.9",
                    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
                    "Referer": "https://m.ad.search.naver.com/",
                }
            )
            self._local.session = sess
        return sess

    def _fetch(self, keyword: str, page: int) -> str:
        params = {"sm": "", "where": "m_expd", "query": keyword}
        if page > 1:
            params["page"] = str(page)

        last_exc: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                resp = self._session.get(BASE_URL, params=params, timeout=self.timeout)
                if resp.status_code == 200:
                    resp.encoding = "utf-8"
                    return resp.text
                # 429/5xx 는 잠시 물러섰다 재시도한다.
                if resp.status_code in (429, 500, 502, 503, 504):
                    last_exc = CollectorError(f"HTTP {resp.status_code}")
                else:
                    raise CollectorError(f"HTTP {resp.status_code}")
            except Exception as exc:  # noqa: BLE001 - 네트워크 예외 전반을 재시도 대상으로 본다
                last_exc = exc
            # 키워드 단위로 센다. collect_keyword 가 스레드마다 0 으로 맞춰 둔다.
            self._local.retries = getattr(self._local, "retries", 0) + 1
            time.sleep(1.5 * (attempt + 1) + random.random())
        raise CollectorError(f"'{keyword}' page {page} 수집 실패: {last_exc}")

    # ---------------------------------------------------------------- 파싱

    @staticmethod
    def parse(page_html: str, page: int) -> tuple[list[AdItem], int | None]:
        """광고 목록 HTML 을 파싱해 (항목들, 전체 광고수) 를 돌려준다.

        안전망으로 순위를 매긴 항목은 ad_id 가 빈 문자열이다(`parse_mode_of` 참고).
        """
        items: list[AdItem] = []
        for offset, block in enumerate(_ITEM_RE.findall(page_html)):
            m = _RANK_RE.search(block)
            if m:
                ad_id, rank = m.group(1), int(m.group(2))
            else:
                # 마크업이 바뀌어 nclk 가 사라진 경우의 안전망:
                # 페이지 내 등장 순서로 절대 순위를 계산한다.
                ad_id, rank = "", (page - 1) * PAGE_SIZE + offset + 1

            site = _text(_SITE_RE.search(block).group(1)) if _SITE_RE.search(block) else ""
            url_m = _URL_RE.search(block)
            domain = _text(url_m.group(1)).rstrip("/") if url_m else ""
            tit_area = _TIT_AREA_RE.search(block)
            title = (
                " ".join(_text(t) for t in _TIT_RE.findall(tit_area.group(1))).strip()
                if tit_area
                else ""
            )
            desc_m = _DESC_RE.search(block)
            desc = _text(desc_m.group(1)) if desc_m else ""

            items.append(AdItem(rank, ad_id, site, domain, title, desc))

        total_m = _TOTAL_RE.search(page_html)
        total = int(total_m.group(1)) if total_m else None
        return items, total

    # -------------------------------------------------------------- 수집기

    def collect_keyword(
        self, keyword: str, targets: Sequence[Target] = ()
    ) -> KeywordResult:
        """키워드 하나의 파워링크 목록을 수집한다.

        추적 대상(targets)이 주어지면 전원을 찾는 즉시 중단한다.
        상위권에 몰려 있는 보통의 경우 1페이지만 읽고 끝나 응답이 매우 빠르다.
        """
        keyword = keyword.strip()
        self._local.retries = 0
        fetched_at = datetime.now()
        collected: dict[int, AdItem] = {}
        total = 0
        pages = 0
        remaining = {t.name for t in targets}

        exhausted = False

        def result(**kw) -> KeywordResult:
            items = _sorted(collected)
            return KeywordResult(
                keyword, total, items, fetched_at, pages,
                parse_mode=parse_mode_of(items),
                retries=getattr(self._local, "retries", 0), **kw,
            )

        try:
            for page in range(1, self.max_pages + 1):
                if page > 1:
                    time.sleep(random.uniform(*self.delay_range))

                page_html = self._fetch(keyword, page)
                items, page_total = self.parse(page_html, page)
                pages = page
                if page_total is not None:
                    total = max(total, page_total)
                if not items:
                    exhausted = True
                    break

                for item in items:
                    collected[item.rank] = item
                for target in targets:
                    if target.name in remaining and any(target.matches(i) for i in items):
                        remaining.discard(target.name)

                highest = max(collected)
                if targets and not remaining:
                    # 대상 전원 확인 → 나머지 페이지는 볼 이유가 없다.
                    return result(truncated=highest < total, exhausted=highest >= total)
                if total and highest >= total:
                    exhausted = True
                    break
                if len(items) < PAGE_SIZE:
                    exhausted = True
                    break
        except CollectorError as exc:
            return result(error=str(exc))

        # 여기까지 exhausted 가 아니면 max_pages 에 걸려 멈춘 것이다.
        return result(exhausted=exhausted)

    def collect_many(
        self,
        keywords: Iterable[str],
        targets: Sequence[Target] = (),
        on_done=None,
    ) -> list[KeywordResult]:
        """키워드들을 동시에 수집한다.

        on_done(keyword, result) 은 **끝난 순서대로** 불린다. 진행률 표시용이며,
        결과 목록은 넘긴 키워드 순서를 그대로 지킨다.
        """
        keywords = [k.strip() for k in keywords if k and k.strip()]
        if not keywords:
            return []

        results: list[KeywordResult | None] = [None] * len(keywords)
        with ThreadPoolExecutor(max_workers=min(self.max_workers, len(keywords))) as pool:
            futures = {
                pool.submit(self.collect_keyword, kw, targets): i
                for i, kw in enumerate(keywords)
            }
            for fut in as_completed(futures):
                i = futures[fut]
                results[i] = fut.result()
                if on_done:
                    on_done(keywords[i], results[i])
        return [r for r in results if r is not None]


def _sorted(collected: dict[int, AdItem]) -> list[AdItem]:
    return [collected[r] for r in sorted(collected)]


def parse_mode_of(items: Sequence[AdItem]) -> str:
    """항목들이 nclk 로 파싱됐는지, 안전망으로 파싱됐는지."""
    fallback = sum(1 for i in items if not i.ad_id)
    if not fallback:
        return PARSE_NCLK
    return PARSE_FALLBACK if fallback == len(items) else PARSE_MIXED


# ---------------------------------------------------------------- 중앙값 집계


@dataclass
class TargetRank:
    name: str
    rank: int | None            # 대표 순위(중앙값). None 이면 순위밖 또는 측정 실패
    samples: list[Sample] = field(default_factory=list)
    status: str = FOUND         # 대표 상태 (FOUND/ABSENT/BEYOND/ERROR)
    scanned_to: int = 0         # BEYOND 일 때 어디까지 봤는지

    @property
    def valid(self) -> list[Sample]:
        return [s for s in self.samples if s.status != ERROR]

    @property
    def failed(self) -> int:
        """실패한 회차 수."""
        return len(self.samples) - len(self.valid)

    @property
    def unstable(self) -> bool:
        """반복 조회 사이에 순위가 흔들렸는지. 실패한 회차는 흔들림으로 보지 않는다."""
        return len(set(self.valid)) > 1


def aggregate(name: str, samples: Sequence[Sample], scanned_to: int = 0) -> TargetRank:
    """회차별 결과를 대표값 하나로 합친다.

    - 실패한 회차는 **표본에서 뺀다**. 미노출로 세면 네트워크 오류 두 번에
      5위가 0위로 둔갑한다.
    - 남은 표본의 과반이 '찾음'이면 그 순위들의 중앙값.
    - 아니면 미노출. 단 한 번이라도 '끝까지 못 봄(BEYOND)'이 있으면
      없다고 단정할 수 없으므로 BEYOND 로 둔다.
    - 성공한 회차가 하나도 없으면 ERROR.
    """
    samples = list(samples)
    valid = [s for s in samples if s.status != ERROR]
    if not valid:
        return TargetRank(name, RANK_OUT, samples, ERROR)
    found = [s.rank for s in valid if s.status == FOUND]
    if len(found) * 2 > len(valid):
        return TargetRank(name, median_low(found), samples, FOUND)
    status = BEYOND if any(s.status == BEYOND for s in valid) else ABSENT
    return TargetRank(name, RANK_OUT, samples, status, scanned_to if status == BEYOND else 0)


@dataclass
class MeasuredKeyword:
    keyword: str
    total_ads: int
    ranks: list[TargetRank]
    fetched_at: datetime
    error: str | None = None            # 모든 회차가 실패했을 때만
    last_items: list[AdItem] = field(default_factory=list)
    failed_rounds: int = 0              # 실패한 회차 수 (일부 실패 포함)
    parse_mode: str = PARSE_NCLK        # 회차 중 하나라도 안전망을 썼으면 그쪽을 기록


def measure(
    collector: PowerLinkCollector,
    keywords: Sequence[str],
    targets: Sequence[Target],
    repeat: int = 3,
    on_progress=None,
    on_result=None,
) -> list[MeasuredKeyword]:
    """키워드별로 repeat 회 조회한 뒤 순위 중앙값을 대표값으로 삼는다.

    파워링크는 같은 조건으로 연속 호출해도 광고가 로테이션되어 순위가
    출렁인다(실측: 15개 중 3~4개 변동). 1회성 스냅샷보다 중앙값이
    실무에서 훨씬 안정적이다.

    on_progress(진행률 0~1, 키워드)        — 진행 막대용
    on_result(회차 1~repeat, 키워드, KeywordResult) — 봇 실행 로그용
    둘 다 호출한 스레드(화면 스레드)에서, 키워드 하나가 끝날 때마다 불린다.
    """
    repeat = max(1, repeat)
    # collect_many 가 빈 키워드를 걸러내므로 여기서 먼저 같은 기준으로 맞춘다.
    # 안 그러면 빈 줄 하나에 키워드와 결과가 한 칸씩 어긋난다.
    keywords = [k.strip() for k in keywords if k and k.strip()]
    done = [0]
    total = max(1, len(keywords) * repeat)

    def ticker(round_no: int):
        def tick(kw, res):
            done[0] += 1
            if on_result:
                on_result(round_no, kw, res)
            if on_progress:
                on_progress(done[0] / total, kw)
        return tick

    rounds: list[list[KeywordResult]] = [
        collector.collect_many(keywords, targets, on_done=ticker(i + 1)) for i in range(repeat)
    ]

    out: list[MeasuredKeyword] = []
    for idx, keyword in enumerate(keywords):
        per_round = [r[idx] for r in rounds]
        ok_rounds = [r for r in per_round if not r.error]
        # 상세 목록은 마지막으로 **성공한** 회차 것을 보여 준다.
        latest = ok_rounds[-1] if ok_rounds else per_round[-1]
        errors = [r.error for r in per_round if r.error]
        scanned_to = max((r.scanned_to for r in ok_rounds), default=0)

        target_ranks = [
            aggregate(t.name, [r.sample_of(t) for r in per_round], scanned_to)
            for t in targets
        ]
        modes = {r.parse_mode for r in per_round if r.items}
        parse_mode = (
            PARSE_NCLK if modes <= {PARSE_NCLK}
            else PARSE_FALLBACK if modes == {PARSE_FALLBACK}
            else PARSE_MIXED
        )

        out.append(
            MeasuredKeyword(
                keyword=keyword,
                total_ads=max((r.total_ads for r in per_round), default=0),
                ranks=target_ranks,
                fetched_at=latest.fetched_at,
                error=errors[0] if errors and len(errors) == len(per_round) else None,
                last_items=latest.items,
                failed_rounds=len(errors),
                parse_mode=parse_mode,
            )
        )
    return out
