#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 SQLite 数据搬到 PostgreSQL。

用法（在服务器上，用应用自己的 venv）：
  ALTERMATER_DB=postgres ALTERMATER_PG_*=/... /opt/altermater/venv/bin/python tools/migrate_to_pg.py
幂等：目标表已有同 id 行会跳过；跑完会校正自增序列。
"""

import os
import sqlite3
import sys

SRC = os.environ.get("ALTERMATER_SQLITE", "/opt/altermater/data/app.db")
APP = os.environ.get("ALTERMATER_APP", "/opt/altermater")

sys.path.insert(0, APP)
os.environ["ALTERMATER_DB"] = "postgres"

import app_db  # noqa: E402

TABLES = ["accounts", "devices", "sessions", "usage_daily", "feedback", "audit", "email_codes"]


def main():
    conn = app_db.db()          # 触发建表
    try:
        import verify
        verify._ensure()        # email_codes 是懒建的，先确保存在
    except Exception as e:
        print("email_codes 建表跳过:", e)
    src = sqlite3.connect(SRC)
    src.row_factory = sqlite3.Row

    for t in TABLES:
        try:
            cols = [r[1] for r in src.execute("PRAGMA table_info(%s)" % t)]
            if not cols:
                print("%-12s 源库无此表，跳过" % t)
                continue
            rows = src.execute("SELECT * FROM %s" % t).fetchall()
            ins = 0
            for r in rows:
                sql = "INSERT INTO %s(%s) VALUES(%s) ON CONFLICT DO NOTHING" % (
                    t, ",".join(cols), ",".join(["?"] * len(cols)))
                conn.execute(sql, tuple(r[i] for i in range(len(cols))))
                ins += 1
            conn.commit()
            # 校正序列，避免新插入撞主键
            if "id" in cols:
                conn.execute(
                    "SELECT setval(pg_get_serial_sequence('%s','id'), "
                    "COALESCE((SELECT MAX(id) FROM %s), 1))" % (t, t))
                conn.commit()
            print("%-12s 源 %3d 行，已写入 %d" % (t, len(rows), ins))
        except Exception as e:
            conn.rollback()
            print("%-12s 失败：%s: %s" % (t, type(e).__name__, e))

    print("\n=== 校验（源 / 目标） ===")
    for t in TABLES:
        try:
            a = src.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
            b = conn.execute("SELECT COUNT(*) AS n FROM %s" % t).fetchone()["n"]
        except Exception as e:
            print("%-12s 跳过（%s）" % (t, type(e).__name__))
            continue
        flag = "OK " if a == b else "差异"
        print("%-12s %3d / %3d  %s" % (t, a, b, flag))


if __name__ == "__main__":
    main()
