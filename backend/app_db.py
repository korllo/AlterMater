# -*- coding: utf-8 -*-
"""账号域数据层（SQLite）

设备运行时状态仍在 state.json；这里只放「人/设备归属/用量/工单/审计」这类关系数据。
零第三方依赖，标准库 sqlite3。
"""

import hashlib
import json
from contextlib import contextmanager
import os
import random
import re
import secrets
import sqlite3
import threading
import time

# ALTERMATER_DB=postgres 时走 PostgreSQL（pgwrap 适配层），默认仍用 SQLite
BACKEND = os.environ.get("ALTERMATER_DB", "sqlite").strip().lower()
IS_PG = BACKEND in ("postgres", "postgresql", "pg")

HERE = os.path.dirname(os.path.abspath(__file__))
# 默认与代码同级（开发机习惯）；线上用 ALTERMATER_DATA 指到可写目录
DATA_DIR = os.environ.get("ALTERMATER_DATA") or os.path.join(os.path.dirname(HERE), "data")
try:
    os.makedirs(DATA_DIR, exist_ok=True)
except OSError:
    pass
DB_APP = os.path.join(DATA_DIR, "app.db")      # 正式
DB_DEMO = os.path.join(DATA_DIR, "demo.db")    # 演示（与正式完全隔离）
DB_PATH = DB_APP

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  company TEXT,
  plan TEXT DEFAULT 'starter',
  status TEXT DEFAULT 'active',
  country TEXT, region TEXT, ip TEXT,
  created_at INTEGER, last_seen INTEGER,
  notes TEXT DEFAULT '',
  quota_minutes INTEGER DEFAULT 600,
  password_hash TEXT DEFAULT '',
  role TEXT DEFAULT 'customer'
);
CREATE TABLE IF NOT EXISTS devices (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id INTEGER NOT NULL,
  name TEXT, mac TEXT UNIQUE, model TEXT DEFAULT 'TF-X1',
  fw TEXT, status TEXT DEFAULT 'offline',
  ip TEXT, rssi INTEGER DEFAULT 0,
  bound_at INTEGER, last_seen INTEGER,
  bind_code TEXT DEFAULT '',
  bind_deadline INTEGER NOT NULL DEFAULT 0,
  placement_note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id INTEGER NOT NULL,
  ip TEXT, region TEXT, ua TEXT,
  started_at INTEGER, last_active INTEGER, current INTEGER DEFAULT 0,
  token TEXT
);
CREATE TABLE IF NOT EXISTS usage_daily (
  account_id INTEGER NOT NULL,
  day TEXT NOT NULL,
  minutes INTEGER DEFAULT 0,
  switches INTEGER DEFAULT 0,
  api_calls INTEGER DEFAULT 0,
  PRIMARY KEY (account_id, day)
);
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  account_id INTEGER, device_id INTEGER,
  kind TEXT, title TEXT, body TEXT,
  status TEXT DEFAULT 'open', priority TEXT DEFAULT 'normal',
  created_at INTEGER, updated_at INTEGER,
  reply TEXT DEFAULT '', replied_by TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  actor TEXT, action TEXT, target TEXT, detail TEXT, ts INTEGER, ip TEXT
);
CREATE TABLE IF NOT EXISTS email_codes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL, purpose TEXT NOT NULL,
  code TEXT NOT NULL, expires INTEGER NOT NULL, tries INTEGER DEFAULT 0,
  used INTEGER DEFAULT 0, created INTEGER
);
CREATE INDEX IF NOT EXISTS idx_codes_email ON email_codes(email, purpose);
CREATE INDEX IF NOT EXISTS idx_dev_acc ON devices(account_id);
CREATE INDEX IF NOT EXISTS idx_usage_day ON usage_daily(day);
CREATE INDEX IF NOT EXISTS idx_fb_status ON feedback(status);
CREATE TABLE IF NOT EXISTS agent_desktop_relays (
  account_id INTEGER PRIMARY KEY,
  digest TEXT UNIQUE NOT NULL
);
"""

PLANS = {
    "trial":   {"label": "Trial", "quota": 2500},
    "starter": {"label": "Starter", "quota": 4500},
    "pro":     {"label": "Pro", "quota": 9000},
    "team":    {"label": "Team", "quota": 20000},
}

DEMO_MAC = "44:1B:F6:D1:4E:A0"     # 本地这台真机
DEMO = False
_LOCAL = None
_DB_LOCK = threading.RLock()


def set_demo(flag):
    """切换演示/正式：连数据库都分开，演示数据绝不进正式库。"""
    global DEMO, DB_PATH, _LOCAL, IS_PG
    DEMO = bool(flag)
    IS_PG = not DEMO and BACKEND in ("postgres", "postgresql", "pg")
    DB_PATH = DB_DEMO if DEMO else DB_APP
    if _LOCAL is not None:
        try:
            _LOCAL.close()
        except Exception:
            pass
        _LOCAL = None


def db():
    global _LOCAL
    with _DB_LOCK:
        if _LOCAL is None:
            if IS_PG:
                import pgwrap
                conn = pgwrap.connect()
            else:
                os.makedirs(DATA_DIR, exist_ok=True)
                conn = sqlite3.connect(DB_PATH, check_same_thread=False)
                conn.row_factory = sqlite3.Row
            try:
                conn.executescript(SCHEMA)
                _migrate(conn)
                if DEMO:
                    _seed(conn)
                conn.commit()
            except Exception:
                conn.close()
                raise
            _LOCAL = conn
        return _LOCAL


def _migrate(conn):
    """给老库补列，避免升级时手动删库。"""
    def cols(t):
        if IS_PG:
            rows = conn.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_name=%s",
                (t,)).fetchall()
            return {r["column_name"] for r in rows}
        return {r[1] for r in conn.execute("PRAGMA table_info(%s)" % t).fetchall()}
    add = []
    if "password_hash" not in cols("accounts"):
        add.append("ALTER TABLE accounts ADD COLUMN password_hash TEXT DEFAULT ''")
    if "role" not in cols("accounts"):
        add.append("ALTER TABLE accounts ADD COLUMN role TEXT DEFAULT 'customer'")
    if "bind_code" not in cols("devices"):
        add.append("ALTER TABLE devices ADD COLUMN bind_code TEXT DEFAULT ''")
    if "bind_deadline" not in cols("devices"):
        conn.execute("ALTER TABLE devices ADD COLUMN bind_deadline INTEGER NOT NULL DEFAULT 0")
    if "placement_note" not in cols("devices"):
        conn.execute("ALTER TABLE devices ADD COLUMN placement_note TEXT NOT NULL DEFAULT ''")
    if "token" not in cols("sessions"):
        add.append("ALTER TABLE sessions ADD COLUMN token TEXT")
    for sql in add:
        try:
            conn.execute(sql)
        except Exception:
            pass
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_sess_token ON sessions(token)")
    conn.commit()
    # Old browser cookies still hold the original random token. Convert all
    # live database credentials together, so a failed migration can be retried.
    with _transaction(conn):
        rows = conn.execute("SELECT id,token FROM sessions WHERE token IS NOT NULL AND token<>'' "
                            "AND token NOT LIKE 'sha256:%'").fetchall()
        for row in rows:
            conn.execute("UPDATE sessions SET token=? WHERE id=? AND token=?",
                         (_token_hash(row["token"]), row["id"], row["token"]))


def _token_hash(token):
    return "sha256:" + hashlib.sha256(token.encode("utf-8")).hexdigest()


@contextmanager
def _transaction(conn):
    if IS_PG:
        conn.begin()
    else:
        conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        if IS_PG:
            conn.end()


@contextmanager
def transaction():
    with _DB_LOCK, _transaction(db()) as conn:
        yield conn


def q(sql, args=()):
    with _DB_LOCK:
        return [dict(r) for r in db().execute(sql, args).fetchall()]


def one(sql, args=()):
    with _DB_LOCK:
        r = db().execute(sql, args).fetchone()
    return dict(r) if r else None


def ex(sql, args=()):
    with _DB_LOCK:
        cur = db().execute(sql, args)
        db().commit()
    return cur


def now():
    return int(time.time())


# ------------------------------------------------------------------ 种子
NAMES = [
    ("michael@northwindlabs.com", "Michael Chen", "Northwind Labs", "pro", "active", "US", "California", "72.14.201.33"),
    ("sarah@studionine.co", "Sarah Patel", "Studio Nine", "trial", "active", "US", "New York", "104.28.41.7"),
    ("daniel@brookswood.com", "Daniel Brooks", "Brooks Woodworks", "starter", "active", "US", "Oregon", "67.43.9.184"),
    ("emma@wilcodesign.io", "Emma Wilson", "Wilco Design", "pro", "active", "US", "Texas", "45.61.77.12"),
    ("liam@obrienaudio.ie", "Liam O'Brien", "O'Brien Audio", "starter", "suspended", "IE", "Dublin", "89.101.4.88"),
    ("olivia@kiminteriors.com", "Olivia Kim", "Kim Interiors", "team", "active", "US", "Washington", "24.16.203.9"),
    ("noah@garciafab.com", "Noah Garcia", "Garcia Fabrication", "trial", "expired", "US", "Arizona", "70.185.44.201"),
    ("ava@thompsonlegal.com", "Ava Thompson", "Thompson Legal", "pro", "active", "US", "Illinois", "96.74.11.53"),
    ("ethan@lumenstudio.design", "Ethan Lee", "Lumen Studio", "starter", "active", "US", "Colorado", "73.202.88.140"),
    ("mia@casaverde.mx", "Mia Rodriguez", "Casa Verde", "team", "active", "MX", "Jalisco", "187.190.22.6"),
    ("lucas@berlinworkshop.de", "Lucas Müller", "Berlin Workshop", "starter", "active", "DE", "Berlin", "84.129.63.205"),
    ("harper@jonesmedia.tv", "Harper Jones", "Jones Media", "trial", "active", "US", "Georgia", "71.14.190.23"),
]

UAS = [
    "Macintosh · Chrome 122",
    "Windows · Edge 121",
    "iPhone · Safari 17",
    "iPad · Safari 17",
    "Macintosh · Safari 17",
]


def _seed(conn):
    if conn.execute("SELECT COUNT(*) c FROM accounts").fetchone()["c"]:
        return
    rnd = random.Random(20261127)
    t0 = now()
    day = 86400

    for i, (email, name, company, plan, status, cc, region, ip) in enumerate(NAMES):
        created = t0 - (3 + i * 4) * day
        last = t0 - rnd.randint(120, 6 * day)
        conn.execute(
            "INSERT INTO accounts(email,name,company,plan,status,country,region,ip,created_at,last_seen,notes,quota_minutes)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (email, name, company, plan, status, cc, region, ip, created, last, "",
             PLANS.get(plan, PLANS["starter"])["quota"]))
        aid = conn.execute("SELECT last_insert_rowid() id").fetchone()["id"]

        for d in range(1 if i % 3 else 2):
            mac = "44:1B:F6:%02X:%02X:%02X" % (rnd.randint(1, 254), rnd.randint(1, 254), rnd.randint(1, 254))
            if i == 1 and d == 0:
                mac = DEMO_MAC
            dev_status = "online" if (status == "active" and rnd.random() > 0.25) else "offline"
            conn.execute(
                "INSERT INTO devices(account_id,name,mac,model,fw,status,ip,rssi,bound_at,last_seen)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (aid, f"{name.split()[0]}’s display" + ("" if d == 0 else " 2"), mac, "TF-X1",
                 "tfx1-0.3.0" if mac == DEMO_MAC else rnd.choice(["tfx1-0.3.0", "tfx1-0.3.0", "tfx1-0.2.9"]),
                 "online" if mac == DEMO_MAC else dev_status, ip, rnd.randint(-72, -38),
                 created + day, t0 - rnd.randint(3, 40) if mac == DEMO_MAC else
                 (t0 - rnd.randint(5, 3 * day) if dev_status == "offline" else t0 - rnd.randint(3, 40))))

        for d in range(14):
            dday = time.strftime("%Y-%m-%d", time.localtime(t0 - d * day))
            if status != "active":
                minutes = 0 if rnd.random() > 0.2 else rnd.randint(5, 40)
            else:
                minutes = rnd.randint(30, 260)
            conn.execute("INSERT OR REPLACE INTO usage_daily VALUES(?,?,?,?,?)",
                         (aid, dday, minutes, int(minutes * rnd.uniform(1.2, 2.2)), int(minutes * rnd.uniform(8, 16))))

        for s in range(rnd.randint(1, 2)):
            conn.execute(
                "INSERT INTO sessions(account_id,ip,region,ua,started_at,last_active,current)"
                " VALUES(?,?,?,?,?,?,?)",
                (aid, ip, f"{cc} · {region}", rnd.choice(UAS), t0 - rnd.randint(1, 5) * day,
                 t0 - rnd.randint(60, 2 * day), 1 if s == 0 and status == "active" else 0))

    fbs = [
        (1, "bug", "Second hand freezes after switching faces", "The second hand stops after switching to the analog face. Restarting the display restores it.", "open", "high", 2),
        (2, "feature", "Request for a second time zone", "I’m in New York and my client is in London. I’d like to see both times.", "open", "normal", 4),
        (3, "other", "Change the company name on an invoice", "Our company name changed. We need a new invoice.", "replied", "normal", 6),
        (4, "bug", "Display doesn’t refresh after reconnecting to Wi-Fi", "The display still shows the old time after the router restarts.", "open", "high", 1),
        (5, "feature", "Request for calendar reminders", "I’d like reminders for events on today’s calendar.", "closed", "normal", 12),
        (6, "other", "Confirm the shipping address", "Please send the display to our new office.", "replied", "normal", 8),
        (7, "bug", "Display goes dark at low brightness", "The screen is barely visible below 5% brightness.", "open", "normal", 5),
        (8, "feature", "Request to manage 20 displays together", "We’re setting up 20 displays in our store.", "open", "high", 3),
        (9, "other", "Request for a renewal invoice", "We would like to pay annually.", "replied", "normal", 9),
    ]
    for aid, kind, title, body, status, prio, days in fbs:
        conn.execute(
            "INSERT INTO feedback(account_id,device_id,kind,title,body,status,priority,created_at,updated_at,reply,replied_by)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (aid, None, kind, title, body, status, prio, t0 - days * day, t0 - (days - 1) * day,
             "Thanks for the feedback. We’ve logged your request." if status != "open" else "", "ops@tfx1" if status != "open" else ""))

    audits = [
        ("ops@tfx1", "account.plan.update", "sarah@studionine.co", "trial → starter", 1),
        ("ops@tfx1", "account.suspend", "liam@obrienaudio.ie", "Suspended for an overdue balance", 2),
        ("support@tfx1", "feedback.reply", "#3", "Replied to the invoice question", 3),
        ("ops@tfx1", "device.unbind", "Noah Garcia’s display", "Customer replaced the display", 4),
        ("system", "device.online", "44:1B:F6:2A:9C:11", "Connected", 5),
        ("ops@tfx1", "account.create", "harper@jonesmedia.tv", "Invited to start a trial", 6),
    ]
    for actor, action, target, detail, days in audits:
        conn.execute("INSERT INTO audit(actor,action,target,detail,ts,ip) VALUES(?,?,?,?,?,?)",
                     (actor, action, target, detail, t0 - days * day, "127.0.0.1"))


def touch_device(mac, fw, online=True, ip=None, rssi=0):
    """设备上报时刷新台账；未登记的设备挂到演示账号（生产环境应走绑定码）。"""
    if not mac:
        return None
    with transaction() as conn:
        row = conn.execute("SELECT id FROM devices WHERE mac=?", (mac,)).fetchone()
        if not row and IS_PG:
            # Serialize first registration and binding-code allocation across workers.
            conn.execute("LOCK TABLE devices IN SHARE ROW EXCLUSIVE MODE")
            row = conn.execute("SELECT id FROM devices WHERE mac=?", (mac,)).fetchone()
        if row:
            conn.execute("UPDATE devices SET fw=?,status=?,last_seen=?,ip=COALESCE(NULLIF(?,''),ip),"
                         "rssi=COALESCE(?,rssi) WHERE id=?",
                         (fw, "online" if online else "offline", now(), ip or "", rssi or None, row["id"]))
            return row["id"]
        aid = conn.execute("SELECT id FROM accounts ORDER BY id LIMIT 1").fetchone() if DEMO else None
        code = "" if DEMO else _new_bind_code(conn)
        return conn.execute("INSERT INTO devices(account_id,name,mac,model,fw,status,ip,rssi,bound_at,last_seen,bind_code)"
                            " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                            (aid["id"] if aid else 0, "Unnamed display", mac, "TF-X1", fw, "online", ip or "",
                             rssi or 0, now() if aid else 0, now(), code)).lastrowid


# API-visible projections. Password hashes, tokens and pairing codes stay in the data layer.
PORTAL_ACCOUNT_FIELDS = "id,email,name,company,plan,status,created_at,quota_minutes"
MERCHANT_ACCOUNT_FIELDS = PORTAL_ACCOUNT_FIELDS + ",country,region,ip,last_seen,notes"
DEVICE_FIELDS = "id,account_id,name,mac,model,fw,status,ip,rssi,bound_at,last_seen,placement_note"
SESSION_FIELDS = "id,account_id,ip,region,ua,started_at,last_active,current"
USAGE_FIELDS = "account_id,day,minutes,switches,api_calls"
FEEDBACK_FIELDS = ("id,account_id,device_id,kind,title,body,status,priority,"
                   "created_at,updated_at,reply,replied_by")


def qualified(fields, alias):
    return ", ".join(alias + "." + field for field in fields.split(","))


def display_device_rows(rows):
    legacy_defaults = {"未命名设备": "Unnamed display", "我的屏幕": "My display"}
    for row in rows:
        row["name"] = legacy_defaults.get(row["name"], row["name"])
    return rows


def control_devices(account_id=None, mac=None):
    where, args = [], []
    if account_id is not None:
        where.append("account_id=?")
        args.append(account_id)
    if mac is not None:
        where.append("upper(mac)=upper(?)")
        args.append(mac)
    sql = "SELECT mac,name FROM devices"
    if where:
        sql += " WHERE " + " AND ".join(where)
    return display_device_rows(q(sql + " ORDER BY id", args))


# ------------------------------------------------------------------ 查询
def sweep_devices(threshold=90):
    """超过阈值没心跳的设备标离线；演示模式跳过（没有真机心跳）。"""
    if DEMO:
        return None
    ex("UPDATE devices SET status='offline' WHERE status='online' AND last_seen < ?",
       (now() - threshold,))
    return None


def overview():
    sweep_devices()
    t0 = now()
    d7 = t0 - 7 * 86400
    total = one("SELECT COUNT(*) c FROM accounts WHERE role='customer'")["c"]
    active7 = one("SELECT COUNT(DISTINCT account_id) c FROM usage_daily WHERE day>=?",
                  (time.strftime("%Y-%m-%d", time.localtime(d7)),))["c"]
    online = one("SELECT COUNT(*) c FROM devices WHERE status='online'")["c"]
    devices = one("SELECT COUNT(*) c FROM devices")["c"]
    open_fb = one("SELECT COUNT(*) c FROM feedback WHERE status='open'")["c"]
    overdue = one("SELECT COUNT(*) c FROM feedback WHERE status='open' AND created_at<?",
                  (t0 - 2 * 86400,))["c"]
    new7 = one("SELECT COUNT(*) c FROM accounts WHERE role='customer' AND created_at>=?", (d7,))["c"]
    minutes7 = one("SELECT COALESCE(SUM(minutes),0) m FROM usage_daily WHERE day>=?",
                   (time.strftime("%Y-%m-%d", time.localtime(d7)),))["m"]

    trend = []
    for d in range(13, -1, -1):
        day = time.strftime("%Y-%m-%d", time.localtime(t0 - d * 86400))
        r = one("SELECT COALESCE(SUM(minutes),0) m, COALESCE(SUM(switches),0) s FROM usage_daily WHERE day=?", (day,))
        trend.append({"day": day, "minutes": r["m"], "switches": r["s"]})

    recent = q("SELECT id,email,name,company,plan,status,country,region,created_at FROM accounts "
               "WHERE role='customer' ORDER BY created_at DESC LIMIT 5")
    plans = q("SELECT plan, COUNT(*) c FROM accounts WHERE role='customer' GROUP BY plan")
    return {
        "kpi": {"accounts": total, "active7": active7, "online": online, "devices": devices,
                "open_feedback": open_fb, "overdue": overdue, "new7": new7,
                "minutes7": minutes7},
        "trend": trend,
        "recent": recent,
        "plans": plans,
    }


def accounts(qs=None, status="", plan="", page=1, size=10):
    qs = (qs or "").strip()
    where, args = ["role='customer'"], []
    if qs:
        where.append("(email LIKE ? OR name LIKE ? OR company LIKE ? OR ip LIKE ?)")
        args += ["%%%s%%" % qs] * 4
    if status:
        where.append("status=?")
        args.append(status)
    if plan:
        where.append("plan=?")
        args.append(plan)
    w = ("WHERE " + " AND ".join(where)) if where else ""
    total = one("SELECT COUNT(*) c FROM accounts " + w, tuple(args))["c"]
    page = max(1, int(page or 1))
    size = min(50, max(5, int(size or 10)))
    rows = q("SELECT " + MERCHANT_ACCOUNT_FIELDS + " FROM accounts " + w + " ORDER BY created_at DESC LIMIT ? OFFSET ?",
             tuple(args) + (size, (page - 1) * size))
    for r in rows:
        r["device_count"] = one("SELECT COUNT(*) c FROM devices WHERE account_id=?", (r["id"],))["c"]
        r["plan_label"] = PLANS.get(r["plan"], {}).get("label", r["plan"])
    return {"items": rows, "total": total, "page": page, "size": size}


def account_detail(aid, include_usage=True):
    a = one("SELECT " + MERCHANT_ACCOUNT_FIELDS + " FROM accounts WHERE id=? AND role='customer'", (aid,))
    if not a:
        return None
    a["plan_label"] = PLANS.get(a["plan"], {}).get("label", a["plan"])
    a["devices"] = display_device_rows(
        q("SELECT " + DEVICE_FIELDS + " FROM devices WHERE account_id=? ORDER BY bound_at DESC", (aid,)))
    a["sessions"] = q("SELECT " + SESSION_FIELDS + " FROM sessions WHERE account_id=? ORDER BY last_active DESC LIMIT 10", (aid,))
    a["feedback"] = q("SELECT " + FEEDBACK_FIELDS + " FROM feedback WHERE account_id=? ORDER BY created_at DESC LIMIT 10", (aid,))
    if include_usage:
        a["usage"] = q("SELECT " + USAGE_FIELDS + " FROM usage_daily WHERE account_id=? ORDER BY day DESC LIMIT 14", (aid,))
        used = one("SELECT COALESCE(SUM(minutes),0) m FROM usage_daily WHERE account_id=? AND day>=?",
                   (aid, time.strftime("%Y-%m-%d", time.localtime(now() - 30 * 86400))))["m"]
        a["used_minutes"] = used
    return a


def update_account(aid, fields, actor="ops@tfx1"):
    allowed = {k: fields[k] for k in ("status", "plan", "notes", "quota_minutes") if k in fields}
    if not allowed:
        return None
    sets = ", ".join("%s=?" % k for k in allowed)
    with transaction() as conn:
        updated = conn.execute("UPDATE accounts SET " + sets + " WHERE id=? AND role='customer'",
                               tuple(allowed.values()) + (aid,))
        if not updated.rowcount:
            return None
        if allowed.get("status") == "suspended":
            conn.execute("UPDATE sessions SET current=0,token=NULL WHERE account_id=?", (aid,))
        a = conn.execute("SELECT email FROM accounts WHERE id=?", (aid,)).fetchone()
        conn.execute("INSERT INTO audit(actor,action,target,detail,ts,ip) VALUES(?,?,?,?,?,?)",
                     (actor, "account.update", a["email"], json.dumps(allowed, ensure_ascii=False), now(), "127.0.0.1"))
    return account_detail(aid)


def devices(qs="", status="", page=1, size=12):
    sweep_devices()
    where, args = [], []
    if qs:
        where.append("(d.name LIKE ? OR d.mac LIKE ? OR a.email LIKE ? OR d.placement_note LIKE ?)")
        args += ["%%%s%%" % qs] * 4
    if status:
        where.append("d.status=?")
        args.append(status)
    w = ("WHERE " + " AND ".join(where)) if where else ""
    total = one("SELECT COUNT(*) c FROM devices d LEFT JOIN accounts a ON a.id=d.account_id " + w, tuple(args))["c"]
    page = max(1, int(page or 1))
    size = min(50, max(5, int(size or 12)))
    rows = q("SELECT " + qualified(DEVICE_FIELDS, "d") + ", a.email, a.name owner, a.company FROM devices d LEFT JOIN accounts a ON a.id=d.account_id "
             + w + " ORDER BY d.status='online' DESC, d.last_seen DESC LIMIT ? OFFSET ?",
             tuple(args) + (size, (page - 1) * size))
    return {"items": display_device_rows(rows), "total": total, "page": page, "size": size}


def save_device_placement(body, account_id=None):
    device_id, note, expected = (body.get(k) for k in ("device_id", "placement_note", "expected_note"))
    if type(device_id) is not int or not 0 < device_id < 2**31:
        return {"ok": False, "error": "Select a device."}, 400
    if not isinstance(note, str) or not isinstance(expected, str):
        return {"ok": False, "error": "Enter a placement note."}, 400
    note = note.strip()
    if len(note) > 80 or any(not ch.isprintable() and ch != " " for ch in note):
        return {"ok": False, "error": "Use one line of up to 80 characters for the placement note."}, 400
    where, args = "id=?", [device_id]
    if account_id is not None:
        where += " AND account_id=?"
        args.append(account_id)
    with transaction() as conn:
        result = conn.execute("UPDATE devices SET placement_note=? WHERE " + where + " AND placement_note=?",
                              [note, *args, expected])
        if result.rowcount == 0:
            if not conn.execute("SELECT id FROM devices WHERE " + where, args).fetchone():
                return {"ok": False, "error": "Device not found."}, 404
            return {"ok": False, "error": "The placement note changed elsewhere. Refresh before editing it."}, 409
    return {"ok": True, "placement_note": note}, 200


def save_device_name(body, account_id):
    device_id, name, expected = (body.get(key) for key in ("device_id", "name", "expected_name"))
    if type(device_id) is not int or not 0 < device_id < 2**31:
        return {"ok": False, "error": "Select a device."}, 400
    if not isinstance(name, str) or not isinstance(expected, str):
        return {"ok": False, "error": "Enter a device name."}, 400
    name = name.strip()
    if not 1 <= len(name) <= 32 or any(not ch.isprintable() for ch in name) or len(name.encode("utf-8")) > 64:
        return {"ok": False, "error": "Use a single-line name up to 32 characters and 64 UTF-8 bytes."}, 400
    with transaction() as conn:
        lock = " FOR UPDATE" if IS_PG else ""
        where = "id=? AND account_id=?"
        args = (device_id, account_id)
        row = conn.execute("SELECT name,mac FROM devices WHERE " + where + lock, args).fetchone()
        if not row:
            return {"ok": False, "error": "Device not found."}, 404
        current = display_device_rows([dict(row)])[0]["name"]
        if current != expected and current != name:
            return {"ok": False, "error": "The name changed elsewhere. Reload and try again."}, 409
        if row["name"] != name:
            conn.execute("UPDATE devices SET name=? WHERE " + where, (name, *args))
        name = display_device_rows([{"name": name}])[0]["name"]
        return {"ok": True, "name": name, "mac": row["mac"]}, 200


def sessions(qs="", page=1, size=12):
    where, args = [], []
    if qs:
        where.append("(s.ip LIKE ? OR a.email LIKE ? OR s.region LIKE ?)")
        args += ["%%%s%%" % qs] * 3
    w = ("WHERE " + " AND ".join(where)) if where else ""
    total = one("SELECT COUNT(*) c FROM sessions s JOIN accounts a ON a.id=s.account_id " + w, tuple(args))["c"]
    page = max(1, int(page or 1))
    size = min(50, max(5, int(size or 12)))
    rows = q("SELECT " + qualified(SESSION_FIELDS, "s") + ", a.email, a.name FROM sessions s JOIN accounts a ON a.id=s.account_id "
             + w + " ORDER BY s.last_active DESC LIMIT ? OFFSET ?",
             tuple(args) + (size, (page - 1) * size))
    return {"items": rows, "total": total, "page": page, "size": size}


def usage(days=14):
    t0 = now()
    out = []
    for d in range(days - 1, -1, -1):
        day = time.strftime("%Y-%m-%d", time.localtime(t0 - d * 86400))
        r = one("SELECT COALESCE(SUM(minutes),0) m, COALESCE(SUM(switches),0) s, "
                "COALESCE(SUM(api_calls),0) a, COUNT(DISTINCT account_id) u FROM usage_daily WHERE day=?", (day,))
        out.append({"day": day, "minutes": r["m"], "switches": r["s"],
                    "api_calls": r["a"], "active_accounts": r["u"]})
    top = q("SELECT a.email, a.name, a.plan, COALESCE(SUM(u.minutes),0) minutes "
            "FROM usage_daily u JOIN accounts a ON a.id=u.account_id "
            "WHERE u.day>=? GROUP BY a.id ORDER BY minutes DESC LIMIT 6",
            (time.strftime("%Y-%m-%d", time.localtime(t0 - days * 86400)),))
    return {"series": out, "top": top}


def feedback_list(status="", kind="", qs="", page=1, size=10):
    where, args = [], []
    if status:
        where.append("f.status=?"); args.append(status)
    if kind:
        where.append("f.kind=?"); args.append(kind)
    if qs:
        where.append("(f.title LIKE ? OR f.body LIKE ? OR a.email LIKE ?)")
        args += ["%%%s%%" % qs] * 3
    w = ("WHERE " + " AND ".join(where)) if where else ""
    total = one("SELECT COUNT(*) c FROM feedback f LEFT JOIN accounts a ON a.id=f.account_id " + w, tuple(args))["c"]
    page = max(1, int(page or 1))
    size = min(50, max(5, int(size or 10)))
    rows = q("SELECT " + qualified(FEEDBACK_FIELDS, "f") + ", a.email, a.name, a.company FROM feedback f "
             "LEFT JOIN accounts a ON a.id=f.account_id " + w +
             " ORDER BY (f.status='open') DESC, f.created_at DESC LIMIT ? OFFSET ?",
             tuple(args) + (size, (page - 1) * size))
    for r in rows:
        r["overdue"] = bool(r["status"] == "open" and now() - (r["created_at"] or 0) > 2 * 86400)
    return {"items": rows, "total": total, "page": page, "size": size}


def feedback_update(fid, status=None, reply=None, actor="support@tfx1"):
    with transaction() as conn:
        lock = " FOR UPDATE" if IS_PG else ""
        if not conn.execute("SELECT id FROM feedback WHERE id=?" + lock, (fid,)).fetchone():
            return None
        if status:
            conn.execute("UPDATE feedback SET status=?, updated_at=? WHERE id=?", (status, now(), fid))
        if reply is not None:
            conn.execute("UPDATE feedback SET reply=?, replied_by=?, status=CASE WHEN status='open' THEN 'replied' ELSE status END, updated_at=? WHERE id=?",
                         (reply, actor, now(), fid))
        conn.execute("INSERT INTO audit(actor,action,target,detail,ts,ip) VALUES(?,?,?,?,?,?)",
                     (actor, "feedback.update", "#%d" % fid, json.dumps({"status": status, "reply": bool(reply)}, ensure_ascii=False), now(), "127.0.0.1"))
        return dict(conn.execute("SELECT " + FEEDBACK_FIELDS + " FROM feedback WHERE id=?", (fid,)).fetchone())


def audit_list(page=1, size=20):
    total = one("SELECT COUNT(*) c FROM audit")["c"]
    page = max(1, int(page or 1))
    size = min(100, max(5, int(size or 20)))
    return {"items": q("SELECT * FROM audit ORDER BY ts DESC LIMIT ? OFFSET ?", (size, (page - 1) * size)),
            "total": total, "page": page, "size": size}


# ------------------------------------------------------------------ 买家侧
def portal_me(account_id=None, session_id=None):
    if account_id:
        a = one("SELECT " + PORTAL_ACCOUNT_FIELDS + " FROM accounts WHERE id=?", (account_id,))
    elif DEMO:
        a = one("SELECT " + PORTAL_ACCOUNT_FIELDS + " FROM accounts ORDER BY id LIMIT 1")
    else:
        return None
    if not a:
        return None
    a["plan_label"] = PLANS.get(a["plan"], {}).get("label", a["plan"])
    a["devices"] = display_device_rows(
        q("SELECT " + DEVICE_FIELDS + " FROM devices WHERE account_id=? ORDER BY bound_at", (a["id"],)))
    a["sessions"] = q("SELECT " + SESSION_FIELDS + " FROM sessions WHERE account_id=? ORDER BY last_active DESC, id DESC LIMIT 5", (a["id"],))
    for session in a["sessions"]:
        session["active"] = bool(session["current"]) and (session["started_at"] or 0) >= now() - 30 * 86400
        session["current"] = session["id"] == session_id
    a["feedback"] = q("SELECT " + FEEDBACK_FIELDS + " FROM feedback WHERE account_id=? ORDER BY created_at DESC LIMIT 10", (a["id"],))
    used = one("SELECT COALESCE(SUM(minutes),0) m FROM usage_daily WHERE account_id=? AND day>=?",
               (a["id"], time.strftime("%Y-%m-%d", time.localtime(now() - 30 * 86400))))["m"]
    a["used_minutes"] = used
    a["usage"] = q("SELECT " + USAGE_FIELDS + " FROM usage_daily WHERE account_id=? ORDER BY day DESC LIMIT 14", (a["id"],))
    return a


def portal_update(account_id, fields, session_id=None):
    allowed = {k: fields[k] for k in ("name", "company") if k in fields and (fields[k] or k == "company")}
    if not allowed:
        return portal_me(account_id, session_id)
    sets = ", ".join("%s=?" % k for k in allowed)
    with transaction() as conn:
        conn.execute("UPDATE accounts SET " + sets + " WHERE id=?", tuple(allowed.values()) + (account_id,))
        conn.execute("INSERT INTO audit(actor,action,target,detail,ts,ip) VALUES(?,?,?,?,?,?)",
                     ("account:%d" % account_id, "portal.profile.update", str(account_id),
                      json.dumps(list(allowed), ensure_ascii=False), now(), "127.0.0.1"))
    return portal_me(account_id, session_id)


def portal_feedback_create(account_id, kind, title, body, device_id=None):
    with transaction() as conn:
        if device_id is not None:
            lock = " FOR UPDATE" if IS_PG else ""
            if not conn.execute("SELECT id FROM devices WHERE id=? AND account_id=?" + lock,
                                (device_id, account_id)).fetchone():
                return None
        fid = conn.execute("INSERT INTO feedback(account_id,device_id,kind,title,body,status,priority,created_at,updated_at)"
                           " VALUES(?,?,?,?,?,?,?,?,?)",
                           (account_id, device_id, kind or "other", title, body, "open", "normal", now(), now())).lastrowid
        conn.execute("INSERT INTO audit(actor,action,target,detail,ts,ip) VALUES(?,?,?,?,?,?)",
                     ("account:%d" % account_id, "feedback.create", "#%d" % fid, kind or "other", now(), "127.0.0.1"))
        return dict(conn.execute("SELECT " + FEEDBACK_FIELDS + " FROM feedback WHERE id=?", (fid,)).fetchone())


def portal_session_revoke(session_id, account_id):
    return bool(ex("UPDATE sessions SET current=0,token=NULL WHERE id=? AND account_id=?", (session_id, account_id)).rowcount)


# ------------------------------------------------------------------ 认证与绑定
def _new_bind_code(conn, short=False):
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if short else "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    while True:
        code = "".join(secrets.choice(alphabet) for _ in range(4 if short else 6))
        if not conn.execute("SELECT id FROM devices WHERE bind_code=? LIMIT 1", (code,)).fetchone():
            return code


def has_admin():
    return bool(one("SELECT id FROM accounts WHERE role='owner' LIMIT 1"))


def by_email(email):
    return one("SELECT * FROM accounts WHERE lower(email)=lower(?)", (email or "",))


def create_account(email, pw_hash, name, company="", role="customer", plan="trial", *, first_owner=False):
    email = (email or "").strip().lower()
    if not email or email.count("@") != 1 or not all(email.split("@")) or any(c.isspace() for c in email):
        raise ValueError("Enter a valid email address.")
    quota = PLANS.get(plan, PLANS["trial"])["quota"]
    with transaction() as conn:
        if first_owner:
            if IS_PG:
                conn.execute("LOCK TABLE accounts IN SHARE ROW EXCLUSIVE MODE")
            if conn.execute("SELECT id FROM accounts WHERE role='owner' LIMIT 1").fetchone():
                raise ValueError("An administrator already exists.")
        if conn.execute("SELECT id FROM accounts WHERE lower(email)=?", (email,)).fetchone():
            raise ValueError("This email is already registered.")
        inserted = conn.execute("INSERT INTO accounts(email,name,company,plan,status,country,region,ip,created_at,last_seen,"
                     "notes,quota_minutes,password_hash,role) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                     "ON CONFLICT (email) DO NOTHING",
                     (email, name or email.split("@")[0], company or "", plan, "trial" if plan == "trial" else "active",
                      "", "", "", now(), now(), "", quota, pw_hash, role))
        # Check the insert count before retrieving the account: a concurrent
        # registration must never receive a session for the winning account.
        if not inserted.rowcount:
            raise ValueError("This email is already registered.")
        a = conn.execute("SELECT * FROM accounts WHERE email=?", (email,)).fetchone()
        conn.execute("INSERT INTO audit(actor,action,target,detail,ts,ip) VALUES(?,?,?,?,?,?)",
                     (email, "account.register", email, role, now(), "127.0.0.1"))
        return dict(a)


def create_session(account_id, token, ip="", region="", ua="", *, expected_hash=None):
    with transaction() as conn:
        lock = " FOR UPDATE" if IS_PG else ""
        account = conn.execute("SELECT status,password_hash FROM accounts WHERE id=?" + lock, (account_id,)).fetchone()
        if not account or account["status"] == "suspended" or (expected_hash is not None and account["password_hash"] != expected_hash):
            return None
        conn.execute("INSERT INTO sessions(account_id,ip,region,ua,started_at,last_active,current,token)"
                     " VALUES(?,?,?,?,?,?,?,?)", (account_id, ip, region, ua, now(), now(), 1, _token_hash(token)))
    return token


def change_password(account, password_hash, ip, keep=None):
    with transaction() as conn:
        sql = "UPDATE accounts SET password_hash=? WHERE id=? AND password_hash=?"
        args = [password_hash, account["id"], account["password_hash"]]
        if keep is not None:
            keep = _token_hash(keep)
            sql += (" AND status<>'suspended' AND EXISTS(SELECT 1 FROM sessions "
                    "WHERE account_id=? AND token=? AND current=1 AND started_at>=?)")
            args.extend((account["id"], keep, now()-30*86400))
        if not conn.execute(sql, args).rowcount:
            return False
        if keep is None:
            conn.execute("DELETE FROM sessions WHERE account_id=?", (account["id"],))
        else:
            conn.execute("DELETE FROM sessions WHERE account_id=? AND (token<>? OR token IS NULL)", (account["id"], keep))
        conn.execute("INSERT INTO audit(actor,action,target,detail,ts,ip) VALUES(?,?,?,?,?,?)",
                     ("account:%d" % account["id"], "account.password" if keep else "account.reset",
                      account["email"], "changed" if keep else "email-code", now(), ip))
        return True


def account_by_token(token):
    if not token:
        return None
    token = _token_hash(token)
    row = one("SELECT s.id sid, a.* FROM sessions s JOIN accounts a ON a.id=s.account_id "
              "WHERE s.token=? AND s.current=1 AND a.status<>'suspended' AND s.started_at>=?",
              (token, now() - 30 * 86400))
    if not row:
        return None
    ex("UPDATE sessions SET last_active=? WHERE token=? AND current=1", (now(), token))
    ex("UPDATE accounts SET last_seen=? WHERE id=?", (now(), row["id"]))
    return row


def revoke_token(token):
    ex("DELETE FROM sessions WHERE token=?", (_token_hash(token),))


def ensure_bind_code(mac, *, short=False, setup_code=None):
    select = "SELECT id,bind_code,bind_deadline,account_id FROM devices WHERE mac=?"
    if short:
        row = one(select, (mac,))
        if not row:
            return None
        if row["account_id"]:
            return {"bound": True, "code": ""}
        if row["bind_deadline"] > now() and (setup_code is None or row["bind_code"] == setup_code):
            return {"bound": False, "code": row["bind_code"], "expires": row["bind_deadline"]}
    with transaction() as conn:
        if IS_PG:
            conn.execute("LOCK TABLE devices IN SHARE ROW EXCLUSIVE MODE")
        row = conn.execute(select, (mac,)).fetchone()
        if not row:
            return None
        if row["account_id"]:
            return {"bound": True, "code": ""}
        code = row["bind_code"]
        deadline = row["bind_deadline"]
        if short or deadline:
            if deadline > now() and (setup_code is None or code == setup_code):
                return {"bound": False, "code": code, "expires": deadline}
            if not short:
                return {"bound": False, "code": "", "expires": 0}
            deadline = now() + 600
            code = setup_code or _new_bind_code(conn, short=True)
            conn.execute("UPDATE devices SET bind_code=?,bind_deadline=? WHERE id=?", (code, deadline, row["id"]))
            return {"bound": False, "code": code, "expires": deadline}
        if not code or conn.execute("SELECT id FROM devices WHERE bind_code=? AND id<>? LIMIT 1", (code, row["id"])).fetchone():
            code = _new_bind_code(conn)
            conn.execute("UPDATE devices SET bind_code=? WHERE id=?", (code, row["id"]))
        return {"bound": False, "code": code}


def bind_by_code(code, account_id, name=None, expected_mac=None):
    code = (code or "").strip()
    if not re.fullmatch(r"(?:[A-Za-z]{4}|[A-Za-z0-9]{6})", code):
        return None, "Enter the pairing code shown on the display."
    code = code.upper()
    with transaction() as conn:
        rows = conn.execute("SELECT id,mac FROM devices WHERE bind_code=? AND COALESCE(account_id,0)=0 "
                            "AND (bind_deadline>? OR (bind_deadline=0 AND LENGTH(bind_code)=6)) LIMIT 2",
                            (code, now())).fetchall()
        if len(rows) != 1:
            return None, "This pairing code is invalid or has already been used."
        d = rows[0]
        if expected_mac and d["mac"].upper() != expected_mac:
            return None, "This code belongs to a different display."
        updated = conn.execute("UPDATE devices SET account_id=?, name=?, bind_code='', bind_deadline=0, bound_at=? WHERE id=? "
                               "AND bind_code=? AND COALESCE(account_id,0)=0 "
                               "AND (bind_deadline>? OR (bind_deadline=0 AND LENGTH(bind_code)=6))",
                               (account_id, name or "My display", now(), d["id"], code, now()))
        if not updated.rowcount:
            return None, "This pairing code is invalid or has already been used."
        conn.execute("INSERT INTO audit(actor,action,target,detail,ts,ip) VALUES(?,?,?,?,?,?)",
                     ("customer:%d" % account_id, "device.bind", d["mac"], "", now(), "127.0.0.1"))
        return dict(conn.execute("SELECT " + DEVICE_FIELDS + " FROM devices WHERE id=?", (d["id"],)).fetchone()), None


def meter(account_id, minutes=0, switches=0, api_calls=0):
    if not account_id:
        return
    day = time.strftime("%Y-%m-%d")
    ex("INSERT OR IGNORE INTO usage_daily(account_id,day,minutes,switches,api_calls) VALUES(?,?,0,0,0)",
       (account_id, day))
    ex("UPDATE usage_daily SET minutes=minutes+?, switches=switches+?, api_calls=api_calls+? "
       "WHERE account_id=? AND day=?", (minutes, switches, api_calls, account_id, day))


def usage_today(account_id):
    return one("SELECT * FROM usage_daily WHERE account_id=? AND day=?",
               (account_id, time.strftime("%Y-%m-%d"))) or {"minutes": 0, "switches": 0, "api_calls": 0}
