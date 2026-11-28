# -*- coding: utf-8 -*-
"""로그인 계정 테스트 — 마스터 고정, 사용자·관리자 계정, 권한 범위, 예전 admin.json 호환."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app import accounts, config as config_mod


class AccountsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self._orig = (accounts.USERS_PATH, config_mod.ADMIN_PATH)
        accounts.USERS_PATH = d / "users.json"
        config_mod.ADMIN_PATH = d / "admin.json"

    def tearDown(self):
        accounts.USERS_PATH, config_mod.ADMIN_PATH = self._orig
        self.tmp.cleanup()

    def test_master_always_works_and_is_protected(self):
        self.assertEqual(accounts.authenticate("dhxogns920", "1234"), "master")
        self.assertIsNone(accounts.authenticate("dhxogns920", "x"))
        with self.assertRaises(ValueError):
            accounts.set_password("dhxogns920", "abcd", "admin")
        with self.assertRaises(ValueError):
            accounts.delete_account("dhxogns920")
        self.assertEqual(accounts.list_accounts()[0].user_id, "dhxogns920")

    def test_amelia_fixed_user(self):
        self.assertEqual(accounts.authenticate("amelia", "260124"), "user")
        self.assertIsNone(accounts.authenticate("amelia", "1234"))
        with self.assertRaises(ValueError):
            accounts.set_password("amelia", "abcd", "admin")      # 화면에서 권한 올리기 불가
        with self.assertRaises(ValueError):
            accounts.delete_account("amelia")
        fixed = [a.user_id for a in accounts.list_accounts() if a.fixed]
        self.assertEqual(fixed, ["dhxogns920", "amelia"])
        src = Path(accounts.config_mod.__file__).read_text(encoding="utf-8")
        self.assertNotIn("260124", src)                            # 평문 비밀번호 없음

    def test_user_lifecycle(self):
        accounts.set_password("kim.ad", "pass1", "user")
        self.assertEqual(accounts.authenticate("kim.ad", "pass1"), "user")
        self.assertIsNone(accounts.authenticate("kim.ad", "wrong"))
        accounts.change_own_password("kim.ad", "pass1", "pass2")
        self.assertIsNone(accounts.authenticate("kim.ad", "pass1"))
        self.assertEqual(accounts.authenticate("kim.ad", "pass2"), "user")
        accounts.delete_account("kim.ad")
        self.assertIsNone(accounts.authenticate("kim.ad", "pass2"))
        stored = accounts.USERS_PATH.read_text(encoding="utf-8")
        self.assertNotIn("pass2", stored)

    def test_validation(self):
        for bad_id in ("ab", "한글아이디", "a b c"):
            with self.assertRaises(ValueError):
                accounts.set_password(bad_id, "abcd", "user")
        with self.assertRaises(ValueError):
            accounts.set_password("kim", "abc", "user")
        with self.assertRaises(ValueError):
            accounts.set_password("kim", "abcd", "master")

    def test_permissions(self):
        self.assertTrue(accounts.can_manage("master", "admin"))
        self.assertTrue(accounts.can_manage("admin", "user"))
        self.assertFalse(accounts.can_manage("admin", "admin"))
        self.assertFalse(accounts.can_manage("admin", "master"))
        self.assertFalse(accounts.can_manage("user", "user"))

    def test_legacy_admin_json_still_logs_in(self):
        config_mod.set_admin_password("old1")           # 예전 방식(data/admin.json)
        self.assertEqual(accounts.authenticate("admin", "old1"), "admin")
        self.assertIn("admin", [a.user_id for a in accounts.list_accounts()])
        accounts.delete_account("admin")
        self.assertIsNone(accounts.authenticate("admin", "old1"))


if __name__ == "__main__":
    unittest.main()
