"""Disposable local PostgreSQL for the offline contract checks. No external DSN."""
from contextlib import contextmanager
from functools import partial
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile

import pg8000.dbapi


@contextmanager
def cluster(bin_dir, *, tls_setup=None):
    """Own a new cluster for this process only, even if PG* is set."""
    binary = Path(bin_dir).resolve(strict=True)
    user = "device_fixture"
    password = secrets.token_hex(32)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PG")}
    with tempfile.TemporaryDirectory(prefix="device-pg-") as tmp:
        root = Path(tmp)
        data = root / "data"
        bootstrap = root / "bootstrap"

        def run(tool, *args, login=False):
            path = binary / (tool + (".exe" if os.name == "nt" else ""))
            child_env = dict(env, PGPASSWORD=password) if login else env
            subprocess.run([str(path), *args], check=True, cwd=root, env=child_env,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=90,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

        try:
            bootstrap.write_text(password + "\n", encoding="ascii")
            run("initdb", "-D", str(data), "-U", user, "--auth=scram-sha-256",
                "--encoding=UTF8", "--locale=C", "--pwfile=" + str(bootstrap))
        finally:
            bootstrap.unlink(missing_ok=True)

        tls_context = False
        if tls_setup is not None:
            tls_context = tls_setup(data)
            env.update(PGSSLMODE="verify-full", PGSSLROOTCERT=str(data / "root.crt"))

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]

        def restore_backup():
            flags = ("-h", "127.0.0.1", "-p", str(port), "-U", user, "-w")
            dump = str(root / "fixture.dump")
            run("pg_dump", *flags, "-Fc", "-f", dump, "postgres", login=True)
            run("pg_restore", *flags, "--exit-on-error", "-d", "restore_fixture", dump, login=True)

        try:
            options = f"-h 127.0.0.1 -p {port} -c statement_timeout=10000"
            if os.name != "nt":
                options += " -k ."
            log = root / "server.log"
            try:
                run("pg_ctl", "-D", str(data), "-l", str(log), "-w", "-t", "20",
                    "-o", options, "start")
            except subprocess.CalledProcessError as exc:
                if log.exists():
                    raise RuntimeError(log.read_text(errors="replace")[-1200:]) from exc
                raise
            connect = partial(pg8000.dbapi.connect, host="127.0.0.1", port=port, database="postgres",
                              user=user, password=password, ssl_context=tls_context, timeout=15)
            yield connect, restore_backup
        finally:
            if (data / "postmaster.pid").exists():
                run("pg_ctl", "-D", str(data), "-m", "fast", "-w", "-t", "20", "stop")
