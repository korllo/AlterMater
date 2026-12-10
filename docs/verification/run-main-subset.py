"""Run three audited main test modules with synthetic storage and loopback only.

Usage: python docs/verification/run-main-subset.py /path/to/separate/main/checkout
This is a pinned source audit, not candidate integration or a deployment test.
"""
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


EXPECTED_MAIN = "25f48c72ca59ceafa52815ec37a0487c1b613c9f"
MODULES = (
    "tools.test_account_lifecycle",
    "tools.test_accounts",
    "tools.test_device_runtime",
)


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Pass a separate clean checkout of the pinned main commit")
    checkout = Path(sys.argv[1]).resolve(strict=True)

    def git(*args):
        return subprocess.check_output(["git", "-C", str(checkout), *args], text=True).strip()

    if git("rev-parse", "HEAD") != EXPECTED_MAIN or git("status", "--porcelain", "--untracked-files=no"):
        raise SystemExit("Checkout must match the pinned main SHA with no tracked edits")
    # store imports its historical default before configure() consults the
    # temporary environment. Refuse reused checkouts that could expose real data.
    legacy_state = checkout / "backend" / "state.json"
    if legacy_state.exists() or legacy_state.is_symlink():
        raise SystemExit("Use a fresh checkout without backend/state.json")

    blocked = []

    def require_loopback(host):
        if host == "localhost":
            return
        try:
            if ipaddress.ip_address(host).is_loopback:
                return
        except (ValueError, TypeError):
            pass
        blocked.append("non-loopback socket operation")
        raise PermissionError("Main subset audit permits loopback sockets only")

    def socket_audit(event, args):
        if event in ("socket.connect", "socket.bind"):
            address = args[1]
            require_loopback(address[0] if isinstance(address, tuple) else address)
        elif event in ("socket.getaddrinfo", "socket.gethostbyname"):
            require_loopback(args[0])
        elif event == "socket.sendto":
            address = args[-1]
            require_loopback(address[0] if isinstance(address, tuple) else address)

    sys.addaudithook(socket_audit)
    os.chdir(checkout)
    sys.path.insert(0, str(checkout))
    with tempfile.TemporaryDirectory(prefix="mp02-main-audit-") as folder:
        root = Path(folder)
        os.environ.update(
            ALTERMATER_DB="sqlite", ALTERMATER_DATA=str(root / "db"),
            ALTERMATER_STATE_DIR=str(root / "runtime"),
            ALTERMATER_SMTP_USER="", ALTERMATER_SMTP_PASS="", ALTERMATER_PIPER_DIR="",
        )
        suite = unittest.defaultTestLoader.loadTestsFromNames(MODULES)
        print(json.dumps({"main_sha": EXPECTED_MAIN, "modules": MODULES,
                          "storage": "temporary synthetic SQLite/state",
                          "network": "loopback-only audit hook"}), flush=True)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    clean = not git("status", "--porcelain", "--untracked-files=no")
    print(json.dumps({"tests": result.testsRun, "failures": len(result.failures),
                      "errors": len(result.errors), "skipped": len(result.skipped),
                      "blocked_network_attempts": len(blocked),
                      "tracked_checkout_clean": clean}), flush=True)
    return 0 if result.wasSuccessful() and not blocked and clean else 1


if __name__ == "__main__":
    raise SystemExit(main())
