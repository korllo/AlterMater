# -*- coding: utf-8 -*-
"""商家后台接口（/api/v1/mch/*）"""

import json
import urllib.parse

import app_db as D


def _q(qs, k, default=""):
    return (qs.get(k) or [default])[0]


def handle_get(path, qs, role=None):
    p = path.rstrip("/")
    for name in ("page", "size", "days"):
        value = str(_q(qs, name))
        if name in qs and (not value.isascii() or not value.isdigit() or len(value) > 9):
            return {"ok": False, "error": "Invalid page or date-range parameter."}, 400

    if p == "/api/v1/mch/device-options":
        return {"ok": True, "items": D.control_devices()}, 200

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
        a = D.account_detail(int(aid), include_usage=role in ("owner", "viewer"))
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


def handle_post(path, body, actor="demo"):
    p = path.rstrip("/")

    if not isinstance(body, dict):
        return {"ok": False, "error": "Send a JSON object."}, 400
    if p == "/api/v1/mch/devices/placement":
        return D.save_device_placement(body)
    if p in ("/api/v1/mch/accounts/update", "/api/v1/mch/feedback/update"):
        value = str(body.get("id", ""))
        if not value.isascii() or not value.isdigit() or len(value) > 10 or not 0 < int(value) < 2**31:
            return {"ok": False, "error": "Invalid record ID."}, 400
    if p == "/api/v1/mch/accounts/update":
        aid = body["id"]
        if ("status" in body and body["status"] not in ("active", "trial", "expired", "suspended")
                or "plan" in body and body["plan"] not in tuple(D.PLANS)
                or "notes" in body and not isinstance(body["notes"], str)):
            return {"ok": False, "error": "Invalid account settings."}, 400
        if "quota_minutes" in body:
            value = str(body["quota_minutes"])
            if not value.isascii() or not value.isdigit() or len(value) > 10 or int(value) >= 2**31:
                return {"ok": False, "error": "Enter a quota of zero or more whole minutes."}, 400
        a = D.update_account(int(aid), body, actor)
        return ({"ok": True, "account": a}, 200) if a else ({"ok": False, "error": "nothing to update"}, 400)

    if p == "/api/v1/mch/feedback/update":
        fid = body.get("id")
        if (not body.get("status") and body.get("reply") is None or
                ("reply" in body and not isinstance(body["reply"], str)) or
                ("status" in body and not isinstance(body["status"], str))):
            return {"ok": False, "error": "Select a ticket status or enter a reply."}, 400
        f = D.feedback_update(int(fid), body.get("status"), body.get("reply"), actor)
        return ({"ok": True, "feedback": f}, 200) if f else ({"ok": False, "error": "Ticket not found."}, 404)

    return {"ok": False, "error": "unknown endpoint"}, 404
