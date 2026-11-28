# -*- coding: utf-8 -*-
"""config.json 읽기/쓰기.

설정의 단일 출처는 프로젝트 루트의 config.json 이다.
기준 업체 고정값과 측정 옵션이 여기 들어 있고, 메모장으로 직접 고쳐도 된다.
키워드는 keyword_sets.json(app/keyword_sets.py)에서 set 단위로 관리한다.
여기의 keywords 는 set 파일이 아직 없을 때 첫 set 을 만드는 데만 쓴다.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path

from .collector import Target

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
HISTORY_PATH = ROOT / "data" / "history.jsonl"
# 관리자 비밀번호 해시. config.json 과 달리 git 에 올리지 않는다(.gitignore 의 data/*).
ADMIN_PATH = ROOT / "data" / "admin.json"

# 요구사항 문서의 31개 키워드. 표 순서를 그대로 지킨다 —
# 담당자가 쓰는 리포트와 행 순서가 어긋나면 대조가 어려워진다.
DEFAULT_KEYWORDS = [
    "중고차매매사이트", "내차시세조회", "차량조회", "중고차조회", "중고차가격",
    "자동차시세", "차량가액조회", "중고차판매", "중고차시세조회사이트",
    "중고자동차매매사이트", "캠핑카", "캠핑카중고", "중고차팔기", "내차시세",
    "내차팔기", "중고자동차", "중고차", "중고차사이트", "중고차시세",
    "중고차시세조회", "중고차판매사이트", "차량판매", "중고차어플", "중고차앱",
    "중고차추천", "중고차거래", "중고차매매", "중고차매입", "중고차사이트순위",
    "중고차판매어플", "중고차할부",
]

DEFAULT_CONFIG: dict = {
    "keywords": DEFAULT_KEYWORDS,
    # 기준 업체 고정값. 화면에서 이 중 하나를 고르면 매칭어가 자동으로 채워진다.
    # (기능 업데이트 요구사항정의서 2026-11-24 ①: 엔카 / 헤이딜러 2개)
    # 매칭어는 부분 일치라 느슨하면 남의 광고를 잡는다.
    # 예전에 '다이렉트카' 하나만 두었더니 '국민다이렉트카'가 걸려 1위로 둔갑했다.
    "targets": [
        {"name": "엔카", "patterns": ["엔카", "encar"]},
        {"name": "헤이딜러", "patterns": ["헤이딜러", "heydealer"]},
    ],
    "repeat": 3,
    "max_workers": 5,
    "max_pages": 10,
}

_lock = threading.Lock()


@dataclass
class AppConfig:
    keywords: list[str] = field(default_factory=list)
    targets: list[Target] = field(default_factory=list)
    repeat: int = 3
    max_workers: int = 5
    max_pages: int = 10

    @property
    def primary_target(self) -> Target | None:
        return self.targets[0] if self.targets else None

    def to_dict(self) -> dict:
        return {
            "keywords": self.keywords,
            "targets": [{"name": t.name, "patterns": list(t.patterns)} for t in self.targets],
            "repeat": self.repeat,
            "max_workers": self.max_workers,
            "max_pages": self.max_pages,
        }


def _coerce(raw: dict) -> AppConfig:
    merged = {**DEFAULT_CONFIG, **(raw or {})}
    targets = [
        Target(name=t["name"], patterns=list(t.get("patterns") or [t["name"]]))
        for t in merged.get("targets", [])
        if t.get("name")
    ]
    return AppConfig(
        keywords=[k.strip() for k in merged.get("keywords", []) if str(k).strip()],
        targets=targets,
        repeat=max(1, min(5, int(merged.get("repeat", 3)))),
        max_workers=max(1, min(10, int(merged.get("max_workers", 5)))),
        max_pages=max(1, min(30, int(merged.get("max_pages", 10)))),
    )


def load() -> AppConfig:
    with _lock:
        if not CONFIG_PATH.exists():
            CONFIG_PATH.write_text(
                json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            return _coerce(DEFAULT_CONFIG)
        try:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            # 설정 파일이 깨져도 서비스는 떠야 한다.
            raw = {}
        return _coerce(raw)


def load_raw() -> dict:
    """config.json 을 있는 그대로 읽는다(관리자 정보 등 AppConfig 밖의 항목 포함)."""
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def update_raw(patch: dict) -> dict:
    """config.json 의 일부 항목만 바꾼다. 나머지 항목은 그대로 둔다.

    통째로 덮어쓰면 화면이 모르는 항목(관리자 비밀번호, 회선 점검 기준값 등)이 지워진다.
    """
    with _lock:
        raw = load_raw()
        raw.update(patch)
        tmp = CONFIG_PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(CONFIG_PATH)
        return raw


def save(cfg: AppConfig) -> AppConfig:
    update_raw(cfg.to_dict())
    return cfg


# ──────────────────────────────────────────────────────────────── 관리자
# 비밀번호는 평문으로 두지 않는다. PBKDF2 해시와 소금값만 data/admin.json 에 남긴다.
# 저장소(config.json)에 섞지 않는 건 해시라도 git 에 올라가지 않게 하기 위해서다.
# 로컬 PC 에서 쓰는 도구라 '실수로 설정을 바꾸지 않게' 막는 정도의 잠금이다.
_PBKDF2_ROUNDS = 200_000


def _hash(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ROUNDS).hex()


def _load_admin() -> dict:
    try:
        return json.loads(ADMIN_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def admin_is_set() -> bool:
    return bool(_load_admin().get("password_hash"))


def set_admin_password(password: str) -> None:
    if len(password) < 4:
        raise ValueError("비밀번호는 4자 이상이어야 합니다.")
    salt = os.urandom(16)
    ADMIN_PATH.parent.mkdir(parents=True, exist_ok=True)
    ADMIN_PATH.write_text(json.dumps(
        {"password_hash": _hash(password, salt), "salt": salt.hex()}), encoding="utf-8")


# 마스터 관리자 — 코드에 고정한 계정(요청 사항). 아래 FIXED_ACCOUNTS 에 함께 들어간다. 화면에서 바꾸거나 지울 수 없고,
# 일반 관리자(admin) 비밀번호를 정하거나 초기화할 수 있다.
# 비밀번호는 평문 대신 해시로 둔다. 다만 4자리 숫자는 해시여도 금방 풀리므로, 이 저장소를
# 다른 사람과 나눈다면 비밀번호를 바꾸거나 이 계정을 빼야 한다(바꾸는 법: README '관리자').
MASTER_ID = "dhxogns920"
_MASTER_SALT = bytes.fromhex("81e8a646ff9641e7863770f6c6412c0b")
_MASTER_HASH = "d1be31cea4d1d9250c3b4ffb73cf11f0c450caee43a70211d58f05b69034842a"
ADMIN_ID = "admin"            # 일반 관리자 아이디. 비밀번호는 data/admin.json

ROLE_MASTER, ROLE_ADMIN, ROLE_USER = "master", "admin", "user"

# 코드에 고정한 계정들(요청 사항). 화면에서 바꾸거나 지울 수 없다. 비밀번호는 해시로만 둔다.
#   dhxogns920  마스터 — 모든 계정 관리
#   amelia      사용자 — 순위 조회·실행 이력·키워드 set·도움말
FIXED_ACCOUNTS: dict[str, tuple[str, bytes, str]] = {
    MASTER_ID: (ROLE_MASTER, _MASTER_SALT, _MASTER_HASH),
    "amelia": (ROLE_USER, bytes.fromhex("daf0213ca826117d31d4d99223b273cd"),
               "2144abea6307177363d5b409dab12cc0f0c36a900f9da785be03dcc7bd125252"),
}


def authenticate(user_id: str, password: str) -> str | None:
    """고정 계정·예전 admin 로그인. 맞으면 역할, 틀리면 None. (그 밖의 계정은 app/accounts.py)"""
    uid = (user_id or "").strip()
    if uid in FIXED_ACCOUNTS:
        role, salt, expected = FIXED_ACCOUNTS[uid]
        return role if hmac.compare_digest(_hash(password or "", salt), expected) else None
    if uid == ADMIN_ID and check_admin_password(password or ""):
        return ROLE_ADMIN
    return None


def check_admin_password(password: str) -> bool:
    admin = _load_admin()
    if not admin.get("password_hash") or not admin.get("salt"):
        return False
    expected = admin["password_hash"]
    return hmac.compare_digest(_hash(password, bytes.fromhex(admin["salt"])), expected)


def parse_keywords(text: str) -> list[str]:
    """'중고차팔기, 내차팔기' 또는 줄바꿈/탭 구분 입력을 리스트로 바꾼다.

    엑셀에서 셀 여러 개를 그대로 복사해 붙여넣어도 인식되도록
    콤마·줄바꿈·탭을 모두 구분자로 취급하고 중복은 순서를 지키며 제거한다.
    """
    if not text:
        return []
    parts = [p.strip().strip('"').strip("'") for p in re_split(text)]
    seen: dict[str, None] = {}
    for p in parts:
        if p:
            seen.setdefault(p, None)
    return list(seen)


def re_split(text: str) -> list[str]:
    import re

    return re.split(r"[,\n\r\t;]+", text)
