# Device queue and Linux verification · 2026-12-12

The isolated candidate passed all 99 tests on Linux x86-64. The mainline v0.4.16 subset passed 38 tests in a separate temporary directory. Both runs used Python 3.14.4, SQLite 3.46.1 and OpenSSL 3.5.5 as an unprivileged user. Temporary data, per-run certificates and state were removed after each run. The Python socket audit observed zero non-loopback attempts.

| Run | Result | Exit |
|---|---|---:|
| Candidate parent `1fb0e477c42c2c5783ba5423997e5f6239d69b4c` | 90 passed, 0 skipped | 0 |
| Parent runtime with eight new test methods | 98 run, 4 failures and 4 errors, 0 skipped | 1 |
| Queue fix with new clock-boundary regression | 99 run, 1 error on database reopen, 0 skipped | 1 |
| Updated candidate | 24 runtime, 41 loopback HTTP, 9 host TLS, 25 storage and schema tests passed, 0 skipped | 0 |
| [Main v0.4.16](https://github.com/korllo/AlterMater/commit/a48d5f844b4e0a2b250a3335f97845d34f494b46) | 7 lifecycle, 21 account, 6 device and 4 factory tests passed, 0 skipped | 0 |
| Main C++ station recovery policy | Compiled and ran on Linux, including timer wraparound | 0 |

The first run of the new tests reproduced HTTP 503 on old multibyte entries, on state growth after successful enqueue and when only an oversized head remained. The rollback test reached the payload error before reaching the simulated SQLite failure. Two runtime cases raised `PayloadTooLarge` and two found no owner hold list. The updated tests check exact owner and device scope, restart, revocation, contention, rollback, ordinary batch boundaries and the smaller caller budget.

The ninth regression reproduced a failure on database reopen as the local second advanced from 09 to 10. A valid 3584-byte admission probe grew by one byte. The write reserve now applies only on new or changed state. The test also checks no-op writes, a narrower caller budget, delivery after restart and continued access by another device.

Native permission cases exercised private directory and file modes, SQLite WAL/SHM, hard links, symlinks and loss of safe modes during an active wait. The device HTTP tests used loopback sockets. Host TLS used temporary certificates. The factory enrollment case used a simulated serial exchange.

## Reproduction

From a clean Linux candidate checkout with Python and OpenSSL available, run the four test modules through discovery.

```sh
python3 -B -m unittest discover -s tests -v
python3 -m compileall -q backend tests
git diff --check
```

In a separate clean checkout of main at `a48d5f844b4e0a2b250a3335f97845d34f494b46`, use a new temporary directory, SQLite and synthetic local state. The reproducer below selects the same four main test modules. The recorded run additionally verified every selected input blob and installed a loopback-only Python audit hook. The older `run-main-subset.py` is pinned to v0.4.13.

```sh
set -eu
audit_dir=$(mktemp -d)
export ALTERMATER_DB=sqlite ALTERMATER_DATA="$audit_dir/db" ALTERMATER_STATE_DIR="$audit_dir/state"
export ALTERMATER_SMTP_USER='' ALTERMATER_SMTP_PASS='' ALTERMATER_PIPER_DIR=''
python3 -B -m unittest -v tools.test_account_lifecycle tools.test_accounts tools.test_device_runtime tools.test_factory_release
g++ -std=c++17 -Wall -Wextra -Werror firmware/tests/connectivity_test.cpp -o "$audit_dir/connectivity-test"
"$audit_dir/connectivity-test"
```

## Exact source and scope

| Changed candidate input | Git blob |
|---|---|
| `backend/core/device_runtime.py` | `d6e781b069fa26830bbd3e3614787446f5be46ab` |
| `tests/test_device_runtime.py` | `96d84aae910b583bdca5a81c6d3409ebd219f722` |
| `tests/test_device_http.py` | `5d3785f0d2b906f9b93c965f80ee7ad51152f8f2` |

[Candidate output](device-queue-tests.txt) and [main subset output](device-main-0416-tests.txt) include the complete tested source manifests. The remaining candidate inputs match the parent. The earlier v0.4.16 run comprised the same 34 non-factory tests. The archived 33-test report covers v0.4.13.

The read-only merge check identified a conflict in `.github/workflows/ci.yml`. The candidate and main suites have yet to run on a combined tree. GitHub Actions, native PostgreSQL, production integration, ESP32, ArduinoJson, OTA and hardware acceptance remain separate gates.

## Rollback

Keep the candidate disconnected. Before a downgrade, stop candidate writers and inspect or export any owner-held commands. The older runtime only reads the active queue and cannot manage held entries. Preserve the database and its sidecars for recovery, then revert the candidate change through review. Avoid mixed-version writers or replaying retained commands automatically.
