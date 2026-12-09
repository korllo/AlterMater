# -*- coding: utf-8 -*-
"""认证最小实现：PBKDF2 密码、随机会话令牌、Cookie 读写。

生产建议：换成成熟的 IdP（Auth0/Clerk/Supabase Auth）或至少加限流与邮件验证。
这里保证「密码不明文、令牌不可猜、会话可吊销」三条底线。
"""

import hashlib
import hmac
import os
import secrets

ITER = 200_000
COOKIE = "tfx1_sess"


def hash_password(pw: str) -> str:
    if not pw or len(pw) < 8:
        raise ValueError("Use at least 8 characters for your password.")
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, ITER)
    return "pbkdf2$%d$%s$%s" % (ITER, salt.hex(), dk.hex())


def verify_password(pw: str, stored: str) -> bool:
    if not stored or not stored.startswith("pbkdf2$"):
        return False
    try:
        _, it, salt_hex, hash_hex = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", (pw or "").encode(), bytes.fromhex(salt_hex), int(it))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


def new_token() -> str:
    return secrets.token_urlsafe(32)


def parse_cookie(header: str) -> dict:
    out = {}
    for part in (header or "").split(";"):
        if "=" in part:
            k, v = part.strip().split("=", 1)
            out[k] = v
    return out


def session_token(headers, name=COOKIE):
    return parse_cookie(headers.get("Cookie", "")).get(name)


def set_cookie_header(token: str, max_age=30 * 86400, *, secure=False) -> str:
    cookie = "%s=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%d" % (COOKIE, token, max_age)
    return cookie + ("; Secure" if secure else "")


def clear_cookie_header(*, secure=False) -> str:
    return set_cookie_header("", 0, secure=secure)
