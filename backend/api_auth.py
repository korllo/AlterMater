# -*- coding: utf-8 -*-
"""注册 / 登录 / 会话 / 设备绑定

返回三元组 (payload, status, cookies)，server 负责把 Set-Cookie 写回。
"""

import time

import app_db as D
import auth
import ratelimit as RL


def _client(headers):
    ip = headers.get("X-Forwarded-For", "").split(",")[0].strip() or headers.get("X-Real-IP", "")
    return ip or "127.0.0.1", headers.get("User-Agent", "")[:120]


def _public(a):
    if not a:
        return None
    return {k: a[k] for k in ("id", "email", "name", "company", "plan", "status", "role")
            if k in a}


def current(headers):
    return D.account_by_token(auth.session_token(headers))


def is_admin(headers):
    a = current(headers)
    return a if a and a.get("role") in ("owner", "support", "viewer") else None


def handle_get(path, qs, headers):
    p = path.rstrip("/")
    if p == "/api/v1/auth/me":
        a = current(headers)
        return {"ok": True, "authed": bool(a), "account": _public(a),
                "is_admin": bool(a and a.get("role") in ("owner", "support", "viewer")),
                "need_setup": not D.has_admin(), "demo": D.DEMO}, 200
    return {"ok": False, "error": "unknown endpoint"}, 404


def handle_post(path, body, headers):
    p = path.rstrip("/")
    ip, ua = _client(headers)

    if p == "/api/v1/auth/register":
        ok, wait = RL.hit("reg:%s" % ip, 5, 3600, 3600)
        if not ok:
            return {"ok": False, "error": "注册过于频繁，请 %d 分钟后再试" % max(1, (wait + 59) // 60),
                    "retry_after": wait}, 429
        email = (body.get("email") or "").strip()
        pw = body.get("password") or ""
        try:
            a = D.create_account(email, auth.hash_password(pw), body.get("name"),
                                 body.get("company"), role="customer")
        except ValueError as e:
            return {"ok": False, "error": str(e)}, 400
        token = auth.new_token()
        D.create_session(a["id"], token, ip, "", ua)
        return ({"ok": True, "account": _public(a)}, 200, [auth.set_cookie_header(token)])

    if p == "/api/v1/auth/login":
        email_key = (body.get("email") or "").strip().lower()
        for key, limit in (("login:ip:%s" % ip, 12), ("login:em:%s" % email_key, 8)):
            ok, wait = RL.hit(key, limit, 600, 600)
            if not ok:
                D.ex("INSERT INTO audit(actor,action,target,detail,ts,ip) VALUES(?,?,?,?,?,?)",
                     ("anon", "auth.throttle", email_key or "-", key, D.now(), ip))
                return {"ok": False, "error": "尝试次数过多，请 %d 分钟后再试" % max(1, (wait + 59) // 60),
                        "retry_after": wait}, 429
        a = D.by_email(body.get("email"))
        if not a or not auth.verify_password(body.get("password"), a.get("password_hash")):
            return {"ok": False, "error": "邮箱或密码不对"}, 401
        if a.get("status") == "suspended":
            return {"ok": False, "error": "账号已停用，请联系客服"}, 403
        RL.reset("login:ip:%s" % ip)
        RL.reset("login:em:%s" % email_key)
        token = auth.new_token()
        D.create_session(a["id"], token, ip, "", ua)
        return ({"ok": True, "account": _public(a)}, 200, [auth.set_cookie_header(token)])

    if p == "/api/v1/auth/logout":
        tok = auth.session_token(headers)
        if tok:
            D.revoke_token(tok)
        return {"ok": True}, 200, [auth.clear_cookie_header()]

    if p == "/api/v1/auth/setup-admin":
        if D.has_admin():
            return {"ok": False, "error": "管理员已存在"}, 400
        pw = body.get("password") or ""
        email = (body.get("email") or "admin@tfx1.local").strip()
        try:
            a = D.create_account(email, auth.hash_password(pw), "管理员", "TF-X1", role="owner", plan="team")
        except ValueError as e:
            return {"ok": False, "error": str(e)}, 400
        token = auth.new_token()
        D.create_session(a["id"], token, ip, "", ua)
        return ({"ok": True, "account": _public(a)}, 200, [auth.set_cookie_header(token)])

    if p == "/api/v1/auth/password":
        a = current(headers)
        if not a:
            return {"ok": False, "error": "请先登录"}, 401
        ok, wait = RL.hit("pw:%s:%s" % (ip, a["id"]), 6, 600, 600)
        if not ok:
            return {"ok": False, "error": "尝试次数过多，请 %d 分钟后再试" % max(1, (wait + 59) // 60),
                    "retry_after": wait}, 429
        old = body.get("current") or body.get("current_password") or ""
        new = body.get("password") or body.get("new_password") or ""
        if not auth.verify_password(old, a.get("password_hash")):
            return {"ok": False, "error": "原密码不正确"}, 400
        try:
            h = auth.hash_password(new)
        except ValueError as e:
            return {"ok": False, "error": str(e)}, 400
        if auth.verify_password(new, a.get("password_hash")):
            return {"ok": False, "error": "新密码不能与原密码相同"}, 400
        D.ex("UPDATE accounts SET password_hash=? WHERE id=?", (h, a["id"]))
        # 除当前会话外，其余设备上的登录全部失效
        keep = auth.session_token(headers) or ""
        D.ex("DELETE FROM sessions WHERE account_id=? AND token<>?", (a["id"], keep))
        D.ex("INSERT INTO audit(actor,action,target,detail,ts,ip) VALUES(?,?,?,?,?,?)",
             ("account:%d" % a["id"], "account.password", a["email"], "changed", D.now(), ip))
        return {"ok": True}, 200

    if p == "/api/v1/portal/bind":
        a = current(headers)
        if not a:
            return {"ok": False, "error": "请先登录"}, 401
        dev, err = D.bind_by_code(body.get("code"), a["id"], body.get("name"))
        if err:
            return {"ok": False, "error": err}, 400
        return {"ok": True, "device": dev}, 200

    return {"ok": False, "error": "unknown endpoint"}, 404
