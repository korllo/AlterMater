# -*- coding: utf-8 -*-
"""PostgreSQL 适配层：让 app_db 的 SQL 基本不用改。

只挡四处方言差异：
  1. 占位符   ?  ->  %s
  2. 自增主键 INTEGER PRIMARY KEY AUTOINCREMENT -> SERIAL PRIMARY KEY（建表时）
  3. upsert   INSERT OR REPLACE / OR IGNORE -> ON CONFLICT ...
  4. 取新 id  插入后补 RETURNING id，模拟 cursor.lastrowid

依赖 pg8000（纯 Python，免编译）。
"""

import os
import re
import threading

import pg8000.dbapi

LOCK = threading.RLock()

# 这些表的 id 是自增主键，插入后需要回 id
INSERT_ID_TABLES = ("accounts", "devices", "feedback", "audit", "sessions", "email_codes")


def cfg():
    host = os.environ.get("ALTERMATER_PG_HOST", "127.0.0.1")
    port = int(os.environ.get("ALTERMATER_PG_PORT", "5432"))
    endpoint = {"unix_sock": os.path.join(host, ".s.PGSQL.%d" % port)} if os.path.isabs(host) else {"host": host, "port": port}
    return {**endpoint, "user": os.environ.get("ALTERMATER_PG_USER", "altermater"),
            "password": os.environ.get("ALTERMATER_PG_PASS", ""), "database": os.environ.get("ALTERMATER_PG_DB", "altermater")}


def translate(sql):
    """SQLite 写法 -> PostgreSQL 写法。"""
    s = sql
    up = s.upper()

    # 建表语句也要翻译（verify.py 会直接用 ex() 建 email_codes）
    if up.lstrip().startswith("CREATE"):
        return ddl(s)

    if "INSERT OR REPLACE INTO USAGE_DAILY" in up:
        head = re.sub(r"INSERT OR REPLACE INTO\s+usage_daily", "INSERT INTO usage_daily",
                      s, flags=re.I)
        head = head.rstrip().rstrip(";")
        return head.replace("?", "%s") + \
            " ON CONFLICT (account_id, day) DO UPDATE SET minutes=EXCLUDED.minutes," \
            " switches=EXCLUDED.switches, api_calls=EXCLUDED.api_calls"

    if "INSERT OR IGNORE INTO" in up:
        head = re.sub(r"INSERT OR IGNORE INTO", "INSERT INTO", s, flags=re.I)
        return head.rstrip().rstrip(";").replace("?", "%s") + " ON CONFLICT DO NOTHING"

    if "INSERT OR REPLACE INTO" in up:
        s = re.sub(r"INSERT OR REPLACE INTO", "INSERT INTO", s, flags=re.I)

    s = s.replace("?", "%s")

    m = re.match(r"^\s*INSERT INTO\s+(\w+)", s, re.I)
    if m and "RETURNING" not in s.upper() and "ON CONFLICT" not in s.upper():
        if m.group(1).lower() in INSERT_ID_TABLES:
            s = s.rstrip().rstrip(";") + " RETURNING id"
    return s


def ddl(script):
    """把 SQLite 建表脚本翻成 PostgreSQL。"""
    out = script
    out = re.sub(r"INTEGER PRIMARY KEY AUTOINCREMENT", "SERIAL PRIMARY KEY", out, flags=re.I)
    return out


class Row(dict):
    """既支持 r["col"]，也支持 r[0]，兼容 sqlite3.Row 的用法。"""

    def __getitem__(self, k):
        if isinstance(k, int):
            return list(self.values())[k]
        return super().__getitem__(k)


class Cursor:
    def __init__(self, cur):
        self._cur = cur
        self.description = cur.description
        self.lastrowid = None
        self.rowcount = cur.rowcount
        self._cached = None

    def _cols(self):
        return [d[0] for d in (self.description or [])]

    def fetchall(self):
        if self._cached is not None:
            return self._cached
        cols = self._cols()
        return [Row(zip(cols, r)) for r in self._cur.fetchall()]

    def fetchone(self):
        if self._cached is not None:
            return self._cached[0] if self._cached else None
        cols = self._cols()
        r = self._cur.fetchone()
        return Row(zip(cols, r)) if r else None


class Conn:
    def __init__(self):
        self._c = pg8000.dbapi.connect(**cfg())
        # 关键：autocommit。
        # 原来 autocommit=False，任何一条语句失败都会让事务停在 aborted，
        # 之后所有语句都是 25P02，而调用方大多是 try/except 吞掉 —— 结果就是
        # "设备明明在同步，后台却一直显示离线"，一卡好几分钟。
        # 这里每条语句独立提交，坏状态不可能跨越语句延续。
        self._c.autocommit = True

    def begin(self):
        self._c.autocommit = False

    def end(self):
        self._c.autocommit = True

    def _reconnect(self):
        try:
            self._c.close()
        except Exception:
            pass
        self._c = pg8000.dbapi.connect(**cfg())
        self._c.autocommit = True

    def execute(self, sql, args=()):
        with LOCK:
            for attempt in (0, 1):
                cur = self._c.cursor()
                try:
                    cur.execute(translate(sql), tuple(args or ()))
                    break
                except Exception as e:
                    disconnected = any(word in str(e).lower() for word in ("closed", "network", "terminating"))
                    if attempt == 0 and self._c.autocommit and disconnected:
                        self._reconnect()
                        if sql.lstrip().upper().startswith("SELECT "):
                            continue
                    # The server may already have committed a write. Transactions
                    # are rolled back as a whole by their caller.
                    raise
            wrap = Cursor(cur)
            # 只有 INSERT ... RETURNING id 才把结果当成 lastrowid；
            # SELECT id 也是单列，不能误判（否则 one() 永远返回 None）
            if cur.description and sql.lstrip().upper().startswith("INSERT"):
                cols = [d[0] for d in cur.description]
                if cols == ["id"]:
                    r = cur.fetchone()
                    wrap.lastrowid = r[0] if r else None
                    wrap._cached = []
            return wrap

    def executescript(self, script):
        with LOCK:
            cur = self._c.cursor()
            for stmt in [x.strip() for x in ddl(script).split(";") if x.strip()]:
                cur.execute(stmt)

    def commit(self):
        with LOCK:
            self._c.commit()

    def rollback(self):
        with LOCK:
            self._c.rollback()

    def close(self):
        try:
            self._c.close()
        except Exception:
            pass


def connect():
    return Conn()
