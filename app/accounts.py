# -*- coding: utf-8 -*-
"""로그인 계정.

역할 세 가지
  master  마스터 — 코드에 고정된 계정(app/config.py MASTER_ID). 모든 계정을 관리한다.
  admin   관리자 — 관리자 메뉴를 쓸 수 있다. 사용자(user) 계정을 관리한다.
  user    사용자 — 순위 조회·실행 이력·키워드 set·도움말만 쓴다.

마스터 외 계정은 data/users.json 에 PBKDF2 해시로 남는다(git 에 안 올라감, .gitignore 의 data/*).
예전 버전에서 정한 관리자 비밀번호(data/admin.json, 아이디 admin)도 그대로 인정한다.
로컬 PC 에서 도는 도구라 보안 장치라기보다 '잠금 장치'다.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from . import config as config_mod

USERS_PATH = config_mod.ROOT / "data" / "users.json"
ROLE_MASTER, ROLE_ADMIN, ROLE_USER = "master", "admin", "user"
ROLE_LABEL = {ROLE_MASTER: "마스터", ROLE_ADMIN: "관리자", ROLE_USER: "사용자"}
_ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{3,32}$")

_lock = threading.Lock()


@dataclass(frozen=True)
class Account:
    user_id: str
    role: str
    fixed: bool = False      # 마스터처럼 화면에서 바꿀 수 없는 계정


def _load() -> dict:
    try:
        return json.loads(USERS_PATH.read_text(encoding="utf-8")).get("users", {})
    except (json.JSONDecodeError, OSError, AttributeError):
        return {}


def _save(users: dict) -> None:
    USERS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = USERS_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"users": users}, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(USERS_PATH)


def list_accounts() -> list[Account]:
    out = [Account(uid, role, fixed=True) for uid, (role, _, _) in config_mod.FIXED_ACCOUNTS.items()]
    users = _load()
    out += [Account(uid, u.get("role", ROLE_USER)) for uid, u in sorted(users.items())
            if uid not in config_mod.FIXED_ACCOUNTS]
    if config_mod.ADMIN_ID not in users and config_mod.admin_is_set():
        out.append(Account(config_mod.ADMIN_ID, ROLE_ADMIN))      # 예전 data/admin.json
    return out


def authenticate(user_id: str, password: str) -> str | None:
    """로그인. 맞으면 역할, 틀리면 None."""
    uid = (user_id or "").strip()
    password = password or ""
    if uid in config_mod.FIXED_ACCOUNTS:            # 고정 계정은 파일보다 우선한다
        return config_mod.authenticate(uid, password)
    users = _load()
    u = users.get(uid)
    if u:
        ok = hmac.compare_digest(config_mod._hash(password, bytes.fromhex(u["salt"])), u["password_hash"])
        return u.get("role", ROLE_USER) if ok else None
    if uid == config_mod.ADMIN_ID:
        return config_mod.authenticate(uid, password)              # 예전 data/admin.json
    return None


def can_manage(actor_role: str, target_role: str) -> bool:
    """마스터는 관리자·사용자를, 관리자는 사용자만 관리한다."""
    if actor_role == ROLE_MASTER:
        return target_role in (ROLE_ADMIN, ROLE_USER)
    if actor_role == ROLE_ADMIN:
        return target_role == ROLE_USER
    return False


def set_password(user_id: str, password: str, role: str) -> None:
    """계정을 만들거나 비밀번호·역할을 바꾼다."""
    uid = (user_id or "").strip()
    if uid in config_mod.FIXED_ACCOUNTS:
        raise ValueError("코드에 고정된 계정은 화면에서 바꿀 수 없습니다.")
    if not _ID_RE.match(uid):
        raise ValueError("아이디는 영문·숫자·_ . - 로 3~32자여야 합니다.")
    if role not in (ROLE_ADMIN, ROLE_USER):
        raise ValueError("역할은 관리자 또는 사용자만 정할 수 있습니다.")
    if len(password or "") < 4:
        raise ValueError("비밀번호는 4자 이상이어야 합니다.")
    salt = os.urandom(16)
    with _lock:
        users = _load()
        users[uid] = {"role": role, "salt": salt.hex(),
                      "password_hash": config_mod._hash(password, salt)}
        _save(users)


def delete_account(user_id: str) -> None:
    if user_id in config_mod.FIXED_ACCOUNTS:
        raise ValueError("코드에 고정된 계정은 지울 수 없습니다.")
    with _lock:
        users = _load()
        users.pop(user_id, None)
        _save(users)
    if user_id == config_mod.ADMIN_ID and config_mod.ADMIN_PATH.exists():
        config_mod.ADMIN_PATH.unlink()                              # 예전 방식 비밀번호도 함께


def role_of(user_id: str) -> str | None:
    return next((a.role for a in list_accounts() if a.user_id == user_id), None)


def change_own_password(user_id: str, current: str, new: str) -> None:
    role = authenticate(user_id, current)
    if not role:
        raise ValueError("지금 비밀번호가 맞지 않습니다.")
    set_password(user_id, new, role)
