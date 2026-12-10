# -*- coding: utf-8 -*-
"""注册 / 登录 / 会话 / 设备绑定

返回三元组 (payload, status, cookies)，server 负责把 Set-Cookie 写回。
"""

import re

import app_db as D
import auth
import mailer
import ratelimit as RL
import verify


def _public(a):
    if not a:
        return None
    return {k: a[k] for k in ("id", "email", "name", "company", "plan", "status", "role")
            if k in a}


def current(headers):
    return D.account_by_token(auth.session_token(headers))


MERCHANT_READ = {
    "support": {"overview", "accounts", "devices", "sessions", "feedback"},
    "viewer": {"overview", "accounts", "devices", "sessions", "feedback", "usage"},
}
CUSTOMER_CONTROLS = {
    "firmware", "page", "pages", "face", "patch", "todos", "timer", "alarm", "locale", "timezone",
    "location", "geo/detect", "weather/refresh", "chime", "quiet", "alert/refresh", "alert/region", "alert/preview",
    "market/watchlist", "market/range", "market/preferences", "command",
}


def merchant_allowed(role, method, endpoint):
    if role == "owner":
        return True
    if method == "GET":
        if endpoint.startswith("accounts/") and endpoint[9:].isdigit():
            endpoint = "accounts"
        return endpoint in MERCHANT_READ.get(role, ())
    return role == "support" and endpoint == "feedback/update"


def device_allowed(role, method, endpoint, body):
    if role == "owner":
        return True
    if method == "GET" and endpoint in ("firmware", "market/preferences", "market/search"):
        return role == "customer"
    if method == "GET":
        return role in ("customer", "support", "viewer") and endpoint in ("state", "alert/counties")
    if role != "customer" or endpoint not in CUSTOMER_CONTROLS:
        return False
    if endpoint == "command":
        return body.get("cmd") in ("REBOOT", "SELFTEST")
    return True


def handle_get(path, qs, headers):
    p = path.rstrip("/")
    if p == "/api/v1/auth/me":
        a = current(headers)
        role = "owner" if D.DEMO else (a or {}).get("role")
        return {"ok": True, "authed": bool(a), "account": _public(a),
                "is_admin": bool(a and a.get("role") in ("owner", "support", "viewer")),
                "merchant_views": [view for view in ("overview", "accounts", "devices", "sessions", "usage",
                                                     "feedback", "audit", "settings")
                                   if merchant_allowed(role, "GET", "meta" if view == "settings" else view)],
                "need_setup": not D.has_admin(), "demo": D.DEMO,
                "mail": mailer.configured()}, 200
    return {"ok": False, "error": "unknown endpoint"}, 404


def handle_post(path, body, headers, *, client_ip="", bootstrap_local=False, secure_cookie=False):
    p = path.rstrip("/")
    ip, ua = client_ip, headers.get("User-Agent", "")[:120]
    if not isinstance(body, dict):
        return {"ok": False, "error": "Send a JSON object."}, 400
    for key in ("email", "password", "name", "company", "purpose", "code", "current",
                "current_password", "new_password", "locale"):
        if key in body and body[key] is not None and not isinstance(body[key], str):
            return {"ok": False, "error": "One or more fields have an invalid type."}, 400

    if p == "/api/v1/auth/register":
        if not D.DEMO and not mailer.configured():
            return {"ok": False, "error": "Email verification is temporarily unavailable. Please try again later."}, 503
        ok, wait = RL.hit("reg:%s" % ip, 5, 3600, 3600)
        if not ok:
            return {"ok": False, "error": "Too many registration attempts. Try again in %d min." % max(1, (wait + 59) // 60),
                    "retry_after": wait}, 429
        email = (body.get("email") or "").strip()
        pw = body.get("password") or ""
        try:
            password_hash = auth.hash_password(pw)
        except ValueError as e:
            return {"ok": False, "error": str(e)}, 400
        if mailer.configured():
            vok, verr = verify.check(email, "register", body.get("code"))
            if not vok:
                return {"ok": False, "error": verr}, 400
        try:
            a = D.create_account(email, password_hash, body.get("name"),
                                 body.get("company"), role="customer")
        except ValueError as e:
            return {"ok": False, "error": str(e)}, 400
        token = auth.new_token()
        D.create_session(a["id"], token, ip, "", ua)
        return ({"ok": True, "account": _public(a)}, 200, [auth.set_cookie_header(token, secure=secure_cookie)])

    if p == "/api/v1/auth/send-code":
        email = (body.get("email") or "").strip().lower()
        purpose = "reset" if (body.get("purpose") == "reset") else "register"
        local, sep, domain = email.partition("@")
        if (not sep or not local or "@" in domain or len(email) > 254 or
                any(c.isspace() or not c.isprintable() for c in email) or
                "." not in domain or not all(domain.split("."))):
            return {"ok": False, "error": "Enter a valid email address."}, 400
        if not mailer.configured():
            return {"ok": False, "error": "Email verification is unavailable. Contact support."}, 503
        ok, wait = RL.hit("code:ip:%s" % ip, 10, 3600, 1800)
        if not ok:
            return {"ok": False, "error": "Too many code requests. Please try again later.", "retry_after": wait}, 429
        exists = bool(D.by_email(email))
        if purpose == "register" and exists:
            return {"ok": False, "error": "This email is already registered. Sign in or reset your password."}, 409
        if purpose == "reset" and not exists:
            return {"ok": False, "error": "No account uses this email address."}, 404
        try:
            code, issued_id = verify.issue(email, purpose, receipt=True)
        except ValueError as e:
            return {"ok": False, "error": str(e)}, 429
        subject, text, html = mailer.code_mail(code, purpose, 10, body.get("locale") or "en-US")
        try:
            mailer.send(email, subject, text, html)
        except (OSError, ValueError, RuntimeError):
            # Discard only this delivery. A later-issued code belongs to a
            # different request and must survive a delayed SMTP error.
            D.ex("DELETE FROM email_codes WHERE id=? AND used=0", (issued_id,))
            return {"ok": False, "error": "We couldn't send the verification email. Please try again later."}, 503
        return {"ok": True, "sent": True, "ttl": verify.TTL}, 200

    if p == "/api/v1/auth/reset":
        email = (body.get("email") or "").strip().lower()
        pw = body.get("password") or ""
        ok, wait = RL.hit("reset:%s" % ip, 10, 3600, 1800)
        if not ok:
            return {"ok": False, "error": "Too many attempts. Please try again later.", "retry_after": wait}, 429
        try:
            h = auth.hash_password(pw)
        except ValueError as e:
            return {"ok": False, "error": str(e)}, 400
        a = D.by_email(email)
        vok, verr = verify.check(email, "reset", body.get("code"))
        if not vok:
            return {"ok": False, "error": verr}, 400
        if not a or not D.change_password(a, h, ip):
            return {"ok": False, "error": "This account changed. Please verify your email again."}, 409
        return {"ok": True}, 200

    if p == "/api/v1/auth/login":
        email_key = (body.get("email") or "").strip().lower()
        for key, limit in (("login:ip:%s" % ip, 12), ("login:em:%s" % email_key, 8)):
            ok, wait = RL.hit(key, limit, 600, 600)
            if not ok:
                D.ex("INSERT INTO audit(actor,action,target,detail,ts,ip) VALUES(?,?,?,?,?,?)",
                     ("anon", "auth.throttle", email_key or "-", key, D.now(), ip))
                return {"ok": False, "error": "Too many attempts. Try again in %d min." % max(1, (wait + 59) // 60),
                        "retry_after": wait}, 429
        a = D.by_email(body.get("email"))
        if not a or not auth.verify_password(body.get("password"), a.get("password_hash")):
            return {"ok": False, "error": "The email or password is incorrect."}, 401
        if a.get("status") == "suspended":
            return {"ok": False, "error": "This account is suspended. Contact support."}, 403
        RL.refund("login:ip:%s" % ip)
        RL.reset("login:em:%s" % email_key)
        token = auth.new_token()
        if not D.create_session(a["id"], token, ip, "", ua, expected_hash=a["password_hash"]):
            return {"ok": False, "error": "This account changed. Please sign in again."}, 401
        return ({"ok": True, "account": _public(a)}, 200, [auth.set_cookie_header(token, secure=secure_cookie)])

    if p == "/api/v1/auth/logout":
        tok = auth.session_token(headers)
        if tok:
            D.revoke_token(tok)
        return {"ok": True}, 200, [auth.clear_cookie_header(secure=secure_cookie)]

    if p == "/api/v1/auth/setup-admin":
        if not bootstrap_local:
            return {"ok": False, "error": "Set up the first administrator on the server itself."}, 403
        if D.has_admin():
            return {"ok": False, "error": "An administrator already exists."}, 400
        pw = body.get("password") or ""
        email = (body.get("email") or "admin@tfx1.local").strip()
        try:
            a = D.create_account(email, auth.hash_password(pw), "管理员", "TF-X1", role="owner", plan="team", first_owner=True)
        except ValueError as e:
            return {"ok": False, "error": str(e)}, 400
        token = auth.new_token()
        D.create_session(a["id"], token, ip, "", ua)
        return ({"ok": True, "account": _public(a)}, 200, [auth.set_cookie_header(token, secure=secure_cookie)])

    if p == "/api/v1/auth/password":
        a = current(headers)
        if not a:
            return {"ok": False, "error": "Please sign in."}, 401
        ok, wait = RL.hit("pw:%s:%s" % (ip, a["id"]), 6, 600, 600)
        if not ok:
            return {"ok": False, "error": "Too many attempts. Try again in %d min." % max(1, (wait + 59) // 60),
                    "retry_after": wait}, 429
        old = body.get("current") or body.get("current_password") or ""
        new = body.get("password") or body.get("new_password") or ""
        if not auth.verify_password(old, a.get("password_hash")):
            return {"ok": False, "error": "The current password is incorrect."}, 400
        try:
            h = auth.hash_password(new)
        except ValueError as e:
            return {"ok": False, "error": str(e)}, 400
        if auth.verify_password(new, a.get("password_hash")):
            return {"ok": False, "error": "Choose a password different from your current one."}, 400
        if not D.change_password(a, h, ip, keep=auth.session_token(headers)):
            return {"ok": False, "error": "Your session changed. Please sign in again."}, 409
        return {"ok": True}, 200

    if p == "/api/v1/portal/bind":
        a = current(headers)
        if not a:
            return {"ok": False, "error": "Please sign in."}, 401
        ok, wait = RL.hit("bind:account:%d" % a["id"], 10, 600, 600)
        if not ok:
            return {"ok": False, "error": "Too many pairing attempts. Please try again later.", "retry_after": wait}, 429
        expected_mac = body.get("mac")
        if (not isinstance(body.get("code"), str) or
                (body.get("name") is not None and not isinstance(body["name"], str)) or
                (expected_mac is not None and
                 (not isinstance(expected_mac, str) or not re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", expected_mac)))):
            return {"ok": False, "error": "Check the display and pairing code."}, 400
        short = bool(re.fullmatch(r"[A-Za-z]{4}", body["code"].strip()))
        if short:
            for key, limit, window in (("bind:short:ip:" + ip, 20, 600), ("bind:short:site", 60, 60)):
                allowed, wait = RL.hit(key, limit, window, window)
                if not allowed:
                    return {"ok": False, "error": "Too many pairing attempts. Please try again later.", "retry_after": wait}, 429
        dev, err = D.bind_by_code(body["code"], a["id"], body.get("name"), expected_mac)
        if err:
            return {"ok": False, "error": err}, 400
        RL.reset("bind:account:%d" % a["id"])
        return {"ok": True, "device": dev}, 200

    return {"ok": False, "error": "unknown endpoint"}, 404
