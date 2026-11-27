# -*- coding: utf-8 -*-
"""买家后台接口（/api/v1/portal/*）

本期用 ?account=<id> 模拟登录态；接入 SSO 后改为从会话取 account_id，
所有查询都必须带 account_id 过滤（见 architecture-v4.md 权限一节）。
"""

import app_db as D


def _acc(qs=None, body=None):
    if qs is not None:
        v = (qs.get("account") or [""])[0]
    else:
        v = str((body or {}).get("account") or "")
    return int(v) if v.isdigit() else None


def handle_get(path, qs, acct=None):
    p = path.rstrip("/")

    if p == "/api/v1/portal/me":
        me = D.portal_me(acct["id"] if acct else _acc(qs))
        return (me, 200) if me else ({"ok": False, "error": "not found"}, 404)

    if p == "/api/v1/portal/accounts":
        # 仅供本地演示切换身份，生产环境删除
        return {"ok": True, "items": D.q("SELECT id,email,name,company FROM accounts ORDER BY id")}, 200

    return {"ok": False, "error": "unknown endpoint"}, 404


def handle_post(path, body, acct=None):
    p = path.rstrip("/")
    aid = acct["id"] if acct else _acc(body=body)
    if not aid:
        return {"ok": False, "error": "missing account"}, 400

    if p == "/api/v1/portal/profile":
        return {"ok": True, "me": D.portal_update(aid, body)}, 200

    if p == "/api/v1/portal/feedback":
        title = (body.get("title") or "").strip()
        if not title:
            return {"ok": False, "error": "title required"}, 400
        f = D.portal_feedback_create(aid, body.get("kind"), title,
                                     (body.get("body") or "").strip(), body.get("device_id"))
        return {"ok": True, "feedback": f}, 200

    if p == "/api/v1/portal/sessions/revoke":
        sid = body.get("session_id")
        if not sid:
            return {"ok": False, "error": "missing session_id"}, 400
        D.portal_session_revoke(int(sid), aid)
        return {"ok": True, "me": D.portal_me(aid)}, 200

    return {"ok": False, "error": "unknown endpoint"}, 404
