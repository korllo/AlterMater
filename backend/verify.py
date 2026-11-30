# -*- coding: utf-8 -*-
"""邮箱验证码：注册、找回密码。

规则：6 位数字、10 分钟有效、同一邮箱同一用途最多试 5 次、用过即作废。
存 SQLite，重启不丢；多进程也能共用。
"""

import random
import time

import app_db as D

TTL = 600
MAX_TRIES = 5
_READY = False


def _ensure():
    global _READY
    if _READY:
        return
    D.ex("""CREATE TABLE IF NOT EXISTS email_codes(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT NOT NULL,
        purpose TEXT NOT NULL,
        code TEXT NOT NULL,
        expires INTEGER NOT NULL,
        tries INTEGER DEFAULT 0,
        used INTEGER DEFAULT 0,
        created INTEGER
    )""")
    D.ex("CREATE INDEX IF NOT EXISTS idx_codes_email ON email_codes(email, purpose)")
    _READY = True


def issue(email, purpose):
    """生成并落库，返回验证码。同一邮箱只保留最新一条。"""
    _ensure()
    email = (email or "").strip().lower()
    code = "%06d" % random.randint(0, 999999)
    D.ex("UPDATE email_codes SET used=1 WHERE email=? AND purpose=? AND used=0", (email, purpose))
    D.ex("INSERT INTO email_codes(email,purpose,code,expires,tries,used,created) VALUES(?,?,?,?,0,0,?)",
         (email, purpose, code, int(time.time()) + TTL, D.now()))
    return code


def check(email, purpose, code):
    """校验；返回 (ok, error)。"""
    _ensure()
    email = (email or "").strip().lower()
    code = (code or "").strip()
    if len(code) != 6 or not code.isdigit():
        return False, "验证码是 6 位数字"
    row = D.one("SELECT * FROM email_codes WHERE email=? AND purpose=? AND used=0 "
                "ORDER BY id DESC LIMIT 1", (email, purpose))
    if not row:
        return False, "请先获取验证码"
    if row["expires"] < int(time.time()):
        return False, "验证码已过期，请重新获取"
    if row["tries"] >= MAX_TRIES:
        return False, "尝试次数过多，请重新获取"
    if row["code"] != code:
        D.ex("UPDATE email_codes SET tries=tries+1 WHERE id=?", (row["id"],))
        return False, "验证码不正确"
    D.ex("UPDATE email_codes SET used=1 WHERE id=?", (row["id"],))
    return True, None


def last_sent(email, purpose):
    _ensure()
    row = D.one("SELECT created FROM email_codes WHERE email=? AND purpose=? ORDER BY id DESC LIMIT 1",
                ((email or "").strip().lower(), purpose))
    return float(row["created"]) if row and row["created"] else 0.0
