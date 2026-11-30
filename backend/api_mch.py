# -*- coding: utf-8 -*-
"""商家后台接口（/api/v1/mch/*）"""

import json
import urllib.parse

import app_db as D


def _q(qs, k, default=""):
    return (qs.get(k) or [default])[0]


def handle_get(path, qs):
    p = path.rstrip("/")

    if p == "/api/v1/mch/alerts":
        import monitor
        return {"ok": True, "items": monitor.items(), "mail": __import__("mailer").configured()}, 200

    if p == "/api/v1/mch/firmware":
        import server
        return server._firmware_manifest(), 200

    if p == "/api/v1/mch/overview":
        return D.overview(), 200

    if p == "/api/v1/mch/accounts":
        return D.accounts(_q(qs, "q"), _q(qs, "status"), _q(qs, "plan"),
                          _q(qs, "page", 1), _q(qs, "size", 10)), 200

    if p.startswith("/api/v1/mch/accounts/"):
        aid = p.rsplit("/", 1)[-1]
        if not aid.isdigit():
            return {"ok": False, "error": "bad id"}, 400
        a = D.account_detail(int(aid))
        return (a, 200) if a else ({"ok": False, "error": "not found"}, 404)

    if p == "/api/v1/mch/devices":
        return D.devices(_q(qs, "q"), _q(qs, "status"), _q(qs, "page", 1), _q(qs, "size", 12)), 200

    if p == "/api/v1/mch/sessions":
        return D.sessions(_q(qs, "q"), _q(qs, "page", 1), _q(qs, "size", 12)), 200

    if p == "/api/v1/mch/usage":
        return D.usage(int(_q(qs, "days", 14))), 200

    if p == "/api/v1/mch/feedback":
        return D.feedback_list(_q(qs, "status"), _q(qs, "kind"), _q(qs, "q"),
                               _q(qs, "page", 1), _q(qs, "size", 10)), 200

    if p == "/api/v1/mch/audit":
        return D.audit_list(_q(qs, "page", 1), _q(qs, "size", 20)), 200

    if p == "/api/v1/mch/meta":
        return {"plans": D.PLANS, "ok": True}, 200

    return {"ok": False, "error": "unknown endpoint"}, 404


def handle_post(path, body):
    p = path.rstrip("/")

    if p == "/api/v1/mch/firmware/push":
        import server
        from core import store
        info = server._firmware_manifest()
        if not info.get("ok"):
            return {"ok": False, "error": "服务器上还没有固件文件"}, 400
        url = body.get("url") or ("https://%s%s" % (
            (body.get("host") or "altermater.spotairpod.com"), info["url"]))
        with store.LOCK:
            store.STATE.setdefault("cmd", []).append(
                "OTA:%s#%d" % (url, int(info.get("size") or 0)))
            store.bump("firmware:push")
        return {"ok": True, "version": info["version"], "url": url}, 200

    if p == "/api/v1/mch/accounts/update":
        aid = body.get("id")
        if not aid:
            return {"ok": False, "error": "missing id"}, 400
        a = D.update_account(int(aid), body)
        return ({"ok": True, "account": a}, 200) if a else ({"ok": False, "error": "nothing to update"}, 400)

    if p == "/api/v1/mch/feedback/update":
        fid = body.get("id")
        if not fid:
            return {"ok": False, "error": "missing id"}, 400
        f = D.feedback_update(int(fid), body.get("status"), body.get("reply"))
        return {"ok": True, "feedback": f}, 200

    return {"ok": False, "error": "unknown endpoint"}, 404
