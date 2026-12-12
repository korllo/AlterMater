"""Check the TF-X1 web preview in Chromium against real accounts on loopback."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from check_display import DisplayScenarios, isolated_backend


def install_preview(work):
    # Only the git archive has these paths. Fail on any incompatible change.
    for suffix in ("css", "js"):
        name = "display-report." + suffix
        shutil.copyfile(HERE / "web" / name, work / "backend/web/assets" / name)
    subprocess.run(["git", "apply", "--no-index", "--whitespace=error-all",
                    str(HERE / "web/clients.patch")], cwd=work, check=True)


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", action="store_true",
                        help="Exercise main's unmodified clients against the preview API")
    parser.add_argument("--screenshots", type=Path, help="Save example views in a local directory")
    args = parser.parse_args()
    with isolated_backend() as (work, accounts):
        if not args.baseline:
            install_preview(work)

        class WebFixture(DisplayScenarios, accounts):
            pass

        try:
            WebFixture.setUpClass()
            from core import store
            fixture = WebFixture()
            _, buyer = fixture.account("customer", "studio")
            _, merchant = fixture.account("owner", "merchant")
            _, other = fixture.account("customer", "another")
            # A first post-bind name refresh can advance the configuration during a test.
            # Save both names via the real Portal before establishing the starting revision.
            (a, first), (b, second) = [fixture.pair(buyer) for _ in range(2)]
            for device, name in [(first, "Study"), (second, "Kitchen")]:
                fixture.request("POST", "portal/devices/name", buyer,
                                {"device_id": device["id"], "expected_name": device["name"], "name": name})
            c, _ = fixture.pair(other)
            fixture.request("POST", "admin/pages?mac=" + a[0], buyer,
                            {"display_order": ["clock", "agent", "weather"]})
            for display in (a, b, c):
                offered = fixture.sync(display)
                fixture.sync(display, rev=offered["rev"], ack=offered.get("cmd_id", 0))
            # Simulate a missed heartbeat on the other customer's screen.
            with store.LOCK:
                store.for_device(c[0])["device"]["last_seen"] = 0
            # Pass only temporary credentials through stdin, never via URLs or arguments.
            config = {"origin": "http://127.0.0.1:" + str(fixture.http.server_port),
                      "cookie": fixture.auth.COOKIE, "buyer": buyer, "merchant": merchant,
                      "mac": a[0], "key": a[1], "second": b[0], "unowned": c[0]}
            if args.screenshots:
                args.screenshots.mkdir(parents=True, exist_ok=True)
                config["shots"] = str(args.screenshots.resolve())
            return subprocess.run(["node", str(HERE / "check_web.cjs")],
                                  input=json.dumps(config), text=True, timeout=160).returncode
        finally:
            WebFixture.doClassCleanups()


if __name__ == "__main__":
    sys.exit(run())
