#!/usr/bin/env python3
"""Copy a frozen SQLite snapshot into PostgreSQL, or verify a previous copy."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import sys

SOURCE = Path(os.environ.get("ALTERMATER_SQLITE", "/opt/altermater/data/app.db"))
APP = os.environ.get("ALTERMATER_APP", "/opt/altermater")
sys.path.insert(0, APP)
os.environ["ALTERMATER_DB"] = "postgres"

import app_db
import pg8000.dbapi
import pgwrap
import verify

TABLES = ("accounts", "devices", "sessions", "usage_daily", "feedback", "audit", "email_codes")


def ident(column):
    return '"' + column.replace('"', '""') + '"'


def migrate(src, cur):
    report = []
    cur.execute("LOCK TABLE " + ", ".join(TABLES) + " IN SHARE ROW EXCLUSIVE MODE")
    tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    missing = set(TABLES[:-1]) - tables
    unexpected = tables - set(TABLES) - {"sqlite_sequence"}
    if missing or unexpected:
        raise ValueError(f"unexpected source schema: missing={sorted(missing)}, extra={sorted(unexpected)}")
    for name in TABLES:
        cur.execute(f"SELECT COUNT(*) FROM {name}")
        before = cur.fetchone()[0]
        if name not in tables:  # email_codes is created on first use.
            if before:
                raise ValueError(f"{name}: source absent, target has {before} rows")
            continue
        schema = list(src.execute(f"PRAGMA table_info({name})"))
        columns = ", ".join(ident(r[1]) for r in schema)
        keys = sorted((r[5], i) for i, r in enumerate(schema) if r[5])
        if not keys:
            raise ValueError(f"{name}: source has no primary key")
        predicate = " AND ".join(f"{ident(schema[i][1])}=%s" for _, i in keys)
        placeholders = ", ".join(["%s"] * len(schema))
        insert = (f"INSERT INTO {name} ({columns}) VALUES ({placeholders}) "
                  "ON CONFLICT DO NOTHING RETURNING 1")
        added = total = 0
        for row in src.execute(f"SELECT {columns} FROM {name}"):
            total += 1
            cur.execute(insert, row)
            if cur.fetchone() is not None:
                added += 1
            else:
                cur.execute(f"SELECT {columns} FROM {name} WHERE {predicate}",
                            tuple(row[i] for _, i in keys))
                previous = cur.fetchone()
                if previous is None or tuple(previous) != row:
                    raise ValueError(f"{name}: unique key conflict with different target data (row {total})")
        cur.execute(f"SELECT COUNT(*) FROM {name}")
        after = cur.fetchone()[0]
        if before + added != after or total != after:
            raise ValueError(f"{name}: source={total}, target={after}, inserted={added}")

        if any(r[1] == "id" for r in schema):
            cur.execute("SELECT pg_get_serial_sequence(%s, 'id')", (name,))
            sequence = cur.fetchone()[0]
            if not sequence:
                raise ValueError(f"{name}: target id has no sequence")
            cur.execute(f"SELECT last_value, is_called FROM {sequence}")
            last, called = cur.fetchone()
            cur.execute(f"SELECT COALESCE(MAX(id),0) FROM {name}")
            high = cur.fetchone()[0]
            if "sqlite_sequence" in tables:
                prior = src.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (name,)).fetchone()
                if prior:
                    high = max(high, prior[0])
            if last + int(called) <= high:
                # ALTER SEQUENCE RESTART rolls back with the imported rows.
                cur.execute(f"ALTER SEQUENCE {sequence} RESTART WITH {high + 1}")
        report.append((name, total, added))
    return report


def main():
    with closing(sqlite3.connect(SOURCE.resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as src:
        src.execute("BEGIN")
        app_db.db()     # Apply the same schema upgrades as application startup.
        verify._ensure()
        with closing(pg8000.dbapi.connect(**pgwrap.cfg())) as target:
            try:
                with closing(target.cursor()) as cur:
                    report = migrate(src, cur)
                target.commit()
            except Exception:
                target.rollback()
                raise
    for table, total, added in report:
        print(f"{table}: source={total} target={total} inserted={added} identical={total - added}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Migration failed: {error}", file=sys.stderr)
        sys.exit(1)
