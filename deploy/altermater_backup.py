"""Create private application backups and restore them into a new directory and empty PG database."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tarfile
import tempfile
import uuid


def active_config(pid):
    if pid is None:
        return os.environ, Path("/opt/altermater")
    proc = Path("/proc") / str(pid)
    fields = (proc / "environ").read_bytes().split(b"\0")
    env = dict(map(os.fsdecode, item.split(b"=", 1)) for item in fields
               if item.startswith(b"ALTERMATER_") and b"=" in item)
    return env, (proc / "cwd").resolve(strict=True)


def pg_env(config, target=None):
    # Match pgwrap.cfg(), including its defaults. Supply passwords only via subprocess env.
    return {**os.environ,
            "PGHOST": config.get("ALTERMATER_PG_HOST", "127.0.0.1"),
            "PGPORT": config.get("ALTERMATER_PG_PORT", "5432"),
            "PGUSER": config.get("ALTERMATER_PG_USER", "altermater"),
            "PGPASSWORD": config.get("ALTERMATER_PG_PASS", ""),
            "PGDATABASE": target or config.get("ALTERMATER_PG_DB", "altermater"),
            "PGCONNECT_TIMEOUT": "10"}


def snapshot_db(src, dst):
    with closing(sqlite3.connect(src.as_uri() + "?mode=ro", uri=True)) as db, \
            closing(sqlite3.connect(dst)) as copy:
        db.backup(copy)
        if copy.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError(f"SQLite snapshot failed integrity check: {src.name}")


def backup(args):
    config, default_app = active_config(args.service_pid)
    app = (args.app or default_app).resolve(strict=True)
    data = Path(config.get("ALTERMATER_DATA") or app.parent / "data").resolve()
    runtime = Path(config.get("ALTERMATER_STATE_DIR") or app).resolve(strict=True)
    dest = args.destination.resolve()
    if any(dest.is_relative_to(path) for path in (app, data, runtime)):
        raise ValueError("backup destination must be outside app, data and state directories")
    backend = config.get("ALTERMATER_DB", "sqlite").strip().lower()
    if backend not in {"sqlite", "pg", "postgres", "postgresql"}:
        raise ValueError("unknown database backend")
    postgres = backend != "sqlite"
    if not postgres and not (data / "app.db").is_file():
        raise ValueError("configured SQLite account database does not exist")
    if not (app / "server.py").is_file():
        raise ValueError("application directory has no server.py")

    dest.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=dest) as staging:
        stage = Path(staging)
        pgdump = stage / "accounts.pgdump"
        if postgres:
            env = pg_env(config)
            subprocess.run(["pg_dump", "--no-password", "--format=custom", "--no-owner",
                            "--no-acl", "--file", str(pgdump)], env=env, check=True)
            subprocess.run(["pg_restore", "--list", str(pgdump)], stdout=subprocess.DEVNULL, check=True)
        info = stage / "backup.json"
        info.write_text(json.dumps({"format": 1, "database": "postgres" if postgres else "sqlite"}))
        archive = stage / "backup.tgz"
        with tarfile.open(archive, "w:gz", dereference=False) as tar:
            tar.add(info, "backup.json")
            if postgres:
                tar.add(pgdump, "accounts.pgdump")

            state_names = {"state.json", "events.log", "device-states", "device-keys", "demo-state"}
            # Preserve audio referenced by queued commands, including uncheckpointed WAL.
            voice_dirs = {runtime / subdir / "voice-cache" for subdir in (".", "demo-state")}

            def app_filter(member):
                path = Path(member.name)
                if (path.parts[:2] in {("app", "venv"), ("app", "data")}
                        or (len(path.parts) > 1 and (path.parts[1] in state_names or path.parts[1] == "voice-cache"))
                        or "__pycache__" in path.parts or path.suffix in {".tmp", ".pyc"}):
                    return None
                return member

            tar.add(app, "app", filter=app_filter)
            # Open each state file once. Atomic replacements during tar creation must
            # not mix the size of an older file with the contents of a newer one.
            for name in sorted(state_names):
                root = runtime / name
                paths = sorted(root.rglob("*")) if root.is_dir() else [root]
                for path in paths:
                    if path.parent in voice_dirs:
                        continue
                    if path.is_file() and path.suffix != ".tmp":
                        with path.open("rb") as stream:
                            entry = tar.gettarinfo(fileobj=stream, arcname="app/" +
                                                   path.relative_to(runtime).as_posix())
                            tar.addfile(entry, stream)
            for index, directory in enumerate(sorted(voice_dirs)):
                db = directory / "alerts.sqlite3"
                if db.is_file():
                    copy = stage / f"voice-{index}.sqlite3"
                    snapshot_db(db, copy)
                    tar.add(copy, "app/" + db.relative_to(runtime).as_posix())
            if data.is_dir():
                for item in sorted(data.iterdir()):
                    if item.name.endswith(("-wal", "-shm", "-journal")):
                        continue
                    if item.suffix == ".db":
                        copy = stage / item.name
                        snapshot_db(item, copy)
                        tar.add(copy, "app/data/" + item.name)
                    else:
                        tar.add(item, "app/data/" + item.name)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        final = dest / f"altermater-{stamp}-{uuid.uuid4().hex[:8]}.tgz"
        archive.chmod(0o600)
        archive.replace(final)
        # Only expire complete backups after a new archive was published.
        backups = sorted(dest.glob("altermater-*.tgz"), key=lambda path: path.stat().st_mtime_ns,
                         reverse=True)
        for old in backups[14:]:
            old.unlink(missing_ok=True)
        print(final)


def restore(args):
    target = args.app.absolute()
    # Reserve an entirely new path. An unsuccessful restore leaves existing installations untouched.
    if args.pg_database and ("=" in args.pg_database or "://" in args.pg_database):
        raise ValueError("--pg-database accepts a database name")
    target.mkdir(mode=0o700)
    try:
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            stage = Path(tmp)
            with tarfile.open(args.archive) as tar:
                tar.extractall(stage, filter="data")
            info = json.loads((stage / "backup.json").read_text())
            if info.get("format") != 1 or info.get("database") not in {"postgres", "sqlite"}:
                raise ValueError("unsupported backup format")
            restored = stage / "app"
            if not (restored / "server.py").is_file():
                raise ValueError("missing application files")
            if info["database"] == "postgres":
                if not args.pg_database:
                    raise ValueError("use --pg-database to name a dedicated empty database")
                env = pg_env(os.environ, args.pg_database)
                query = """SELECT EXISTS(
                    SELECT 1 FROM pg_namespace WHERE nspname !~ '^pg_'
                    AND nspname NOT IN ('public', 'information_schema')
                ) OR EXISTS(
                    SELECT 1 FROM pg_depend WHERE refclassid='pg_namespace'::regclass
                    AND refobjid=to_regnamespace('public')
                ) OR EXISTS(SELECT 1 FROM pg_extension WHERE extname <> 'plpgsql')"""
                check = subprocess.check_output(["psql", "-XAtw", "-v", "ON_ERROR_STOP=1", "-c",
                                                 query], env=env, text=True)
                if check.strip() != "f":
                    raise ValueError("restore requires an empty PostgreSQL database")
                subprocess.run(["pg_restore", "--no-password", "--single-transaction", "--exit-on-error",
                                "--no-owner", "--no-acl", "-d", args.pg_database,
                                str(stage / "accounts.pgdump")], env=env, check=True)
            elif args.pg_database:
                raise ValueError("SQLite archive does not use --pg-database")
            # Same filesystem. On Windows, rename requires a nonexistent destination.
            restored.chmod(0o700)
            target.rmdir()
            restored.rename(target)
    except BaseException:
        if target.is_dir() and not any(target.iterdir()):
            target.rmdir()
        raise
    print(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    b = commands.add_parser("backup")
    b.add_argument("--app", type=Path)
    b.add_argument("--service-pid", type=int)
    b.add_argument("--destination", type=Path, default=Path("/var/backups/altermater"))
    r = commands.add_parser("restore")
    r.add_argument("archive", type=Path)
    r.add_argument("--app", type=Path, required=True)
    r.add_argument("--pg-database")
    args = parser.parse_args()
    (backup if args.command == "backup" else restore)(args)


if __name__ == "__main__":
    main()
