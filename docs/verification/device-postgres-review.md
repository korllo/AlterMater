# Native PostgreSQL and source compatibility · 2026-12-12

**14 of 14 native cases passed twice** in two new PostgreSQL 16.14 clusters on Windows with Python 3.12.16 and pg8000 1.31.8. The [machine-readable record](device-postgres-evidence.json) identifies the three test files by Git blob, the two immutable input revisions for the compatibility run, and all 55 Linux input blobs. Run `python docs/verification/verify-device-evidence.py` from a full clone containing both input commits to compare HEAD with the recorded blobs. It checks 68 distinct main inputs, the six candidate files selected for the rehearsal and 11 candidate inputs at the delivery commit. The PR description links that commit. Historical HTTP reports describe earlier snapshots.

## What the database experiment showed

The [fixture](../../tests/native_pg/cluster.py) creates a new cluster under a temporary directory with random SCRAM credentials and loopback networking. It accepts a binary directory only. It ignores inherited PostgreSQL connection settings and uses synthetic devices and commands. Each run stops the local server and removes its files. The [transaction proposal](../../tests/native_pg/contract.py) is test code, isolated from the SQLite candidate, Portal, server, and application PostgreSQL helper.

In the initial 11-test control, the binding lookup had no device row lock. Four clients returned the same legacy command and a blocked reader returned an old command after revocation committed. Two tests failed. This was a control in the reduced schema, with no production traffic. The control can be reproduced by omitting only the final device-row `FOR UPDATE` from `contract.revision` in a scratch copy. Concurrent schedules can vary.

With the device lock, the same 11 tests passed. The final suite adds account suspension, rolled-back ACK and restore coverage. Its [checks](../../tests/native_pg/check_transactions.py) exercise these boundaries.

| Boundary | Observation |
|---|---|
| Binding | Concurrent claims have one winner. Owner, device, binding generation and credential must match. Account suspension excludes both devices and leaves another account responsive. |
| Transaction order | Each request owns a connection. It locks the owner with `FOR SHARE` before selecting the device `FOR UPDATE` and rechecking identity. Both revoke-first and dequeue-first cases use `pg_blocking_pids` to confirm a real wait. A sibling device progresses while the first row remains locked. |
| Legacy and receipt modes | Four concurrent legacy readers consume one command once. Receipt mode retries the same offer. A guessed, stale, duplicate or prior-binding ACK cannot advance an unrelated head. This model checks receipt only. |
| Recovery | A SQL error rolls back revision and dequeue. Closing before commit preserves the command. An aborted ACK leaves the earlier offer and emits no wake-up. |
| Waiting | The listener commits registration, then reads durable state on a fresh connection. Coverage includes the registration gap, reconnect, duplicate wake-up coalescing, rotation, a real socket wake-up and a quiet timeout. Notification payloads are empty. |
| Backup | A local `pg_dump` archive restored into a separate empty database preserves binding generation, pending offer ID and sequence progress. The source database retains the original offer. |

The fixture has simplified tables, synthetic identities and numeric command IDs. It clears pending commands on revocation. It uses the existing proposal for ordering and an empty shared notification channel. Device enrollment proof, production schema migration, a connection pool, execution receipts, remote database TLS, ambiguous disconnect during commit and backup of live data remain outside this evidence.

## Reproduce the native checks

Use a non-root account, a temporary Python environment and matching local PostgreSQL 16 binaries (`initdb`, `pg_ctl`, `postgres`, `pg_dump`, `pg_restore`). The test is explicitly invoked so normal offline discovery has no new dependency.

```sh
python -m pip install pg8000==1.31.8
python -B tests/native_pg/check_transactions.py --bin-dir "$(pg_config --bindir)"
```

On Windows pass the absolute PostgreSQL bin directory to `--bin-dir`. An exit code of zero requires the database checks to complete. No external DSN or service is required.

## Combined-source rehearsal

The [candidate snapshot](https://github.com/korllo/AlterMater/commit/c60dd4bc58ee2c9ae542f6ce49e60a1257a411ae) contributes six files, the isolated runtime, HTTP adapter and four offline test modules. [Main v0.4.16](https://github.com/korllo/AlterMater/commit/a48d5f844b4e0a2b250a3335f97845d34f494b46) supplies the other 49 Linux inputs, including `core/i18n.py`. The two discovery roots run in separate Python processes because both contain a module named `test_device_runtime`.

| Check | Result |
|---|---|
| Candidate discovery on main dependencies | 99 passed, zero skipped |
| Main tools discovery | 103 discovered, 99 passed, four platform or optional tests skipped |
| C++ station recovery policy | Compiled with warnings as errors and passed |
| Windows supplemental checks | 3 passed on complete repeat, including 5 firmware views and 63 Portal combinations |

Linux used Python 3.14.4, disposable SQLite, separate temporary state, synthetic serial exchange and loopback HTTP/TLS. The Python socket audit recorded no non-loopback attempts. The four Linux skips were the Windows launcher, firmware web UI, Portal navigation and optional Piper voice. The first Windows attempt exceeded its batch deadline. The next completed run had one Chrome subprocess timeout for `late_buyer` at 320 pixels. All three widths passed on targeted retry and the complete Windows run then passed unchanged. Only the Piper wideband case remains unrun across platforms.

Rehearse in an empty temporary directory from a full clone with both input commits. The recorded run extracted the manifest subset. These commands use a full main archive for convenience.

```sh
set -eu
root=$(mktemp -d)
main=a48d5f844b4e0a2b250a3335f97845d34f494b46
candidate=c60dd4bc58ee2c9ae542f6ce49e60a1257a411ae
git archive "$main" | tar -x -C "$root"
git archive "$candidate" backend/core/device_runtime.py backend/device_http_candidate.py tests | tar -x -C "$root"
cd "$root"
export ALTERMATER_DB=sqlite ALTERMATER_DATA="$root/db" ALTERMATER_STATE_DIR="$root/state"
export ALTERMATER_SMTP_USER='' ALTERMATER_SMTP_PASS='' ALTERMATER_PIPER_DIR=''
python3 -B -m unittest discover -s tests -v
python3 -B -m unittest discover -s tools -p 'test_*.py' -v
g++ -std=c++17 -Wall -Wextra -Werror firmware/tests/connectivity_test.cpp -o "$root/connectivity"
"$root/connectivity"
```

The rehearsal leaves both refs and the shared workflow unchanged. The actual merge still conflicts in `.github/workflows/ci.yml`. Retain both discovery steps when coordinating that change. Merged-tree CI, an authenticated adapter and target firmware tests are still required.

## Rollback

This change contains only offline checks and documentation. Stop using the test runner or revert this follow-up through review. No production data needs conversion. The [previous SQLite rollback notes](device-queue-linux.md#rollback) still apply to the isolated runtime.
