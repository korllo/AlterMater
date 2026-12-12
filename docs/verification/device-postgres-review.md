# Native PostgreSQL and source compatibility · 2026-12-12

**22 transaction and recovery tests and 4 TLS tests passed** on disposable PostgreSQL 16.14 clusters on Windows with Python 3.12.16 and pg8000 1.31.8. The TLS suite uses cryptography 51.0.1 and the Python client uses OpenSSL 3.5.9. The [machine-readable record](device-postgres-evidence.json) identifies the five test files by Git blob, the two immutable input revisions for the compatibility run, and all 55 Linux input blobs. Run `python docs/verification/verify-device-evidence.py` from a full clone containing both input commits to compare HEAD with the recorded blobs. It checks 68 distinct main inputs, the six candidate files selected for the rehearsal and 13 candidate inputs at the delivery commit. The PR description links that commit. Historical HTTP reports describe earlier snapshots.

## What the database experiment showed

The [fixture](../../tests/native_pg/cluster.py) creates a new cluster under a temporary directory with random SCRAM credentials and loopback networking. It accepts a binary directory only. It ignores inherited PostgreSQL connection settings and uses synthetic devices and commands. Each run stops the local server and removes its files. The [transaction proposal](../../tests/native_pg/contract.py) is test code, isolated from the SQLite candidate, Portal, server, and application PostgreSQL helper.

In the initial 11-test control, the binding lookup had no device row lock. Four clients returned the same legacy command and a blocked reader returned an old command after revocation committed. Two tests failed. This was a control in the reduced schema, with no production traffic. The control can be reproduced by omitting only the final device-row `FOR UPDATE` from `contract.revision` in a scratch copy. Concurrent schedules can vary.

With the device lock, the same 11 tests passed. The [14-case baseline](https://github.com/korllo/AlterMater/blob/6193d64bb95bf983e94110f17459b14b718d554d/docs/verification/device-postgres-review.md) added account suspension, rolled-back ACK and restore coverage. Its [checks](../../tests/native_pg/check_transactions.py) exercise these boundaries.

| Boundary | Observation |
|---|---|
| Binding | Concurrent claims have one winner. Owner, device, binding generation and credential must match. Account suspension excludes both devices and leaves another account responsive. |
| Transaction order | Each request owns a connection. It locks the owner with `FOR SHARE` before selecting the device `FOR UPDATE` and rechecking identity. Both revoke-first and dequeue-first cases use `pg_blocking_pids` to confirm a real wait. A sibling device progresses while the first row remains locked. |
| Legacy and receipt modes | Four concurrent legacy readers consume one command once. Receipt mode retries the same offer. A guessed, stale, duplicate or prior-binding ACK cannot advance an unrelated head. This model checks receipt only. |
| Recovery | A SQL error rolls back revision and dequeue. Closing before commit preserves the command. An aborted ACK leaves the earlier offer and emits no wake-up. |
| Waiting | The listener commits registration, then reads durable state on a fresh connection. Coverage includes the registration gap, reconnect, duplicate wake-up coalescing, rotation, a real socket wake-up and a quiet timeout. Notification payloads are empty. |
| Backup | A local `pg_dump` archive restored into a separate empty database preserves binding generation, pending offer ID, completed enqueue result and sequence progress. The source database retains the original offer. |

The fixture has simplified tables, synthetic identities and numeric command IDs. It clears pending commands on revocation. It uses the existing proposal for ordering and an empty shared notification channel. Device enrollment proof, production schema migration, a connection pool, execution receipts, live database TLS, and backup of live data remain outside this evidence.

## Lost COMMIT responses

The [recovery tests](../../tests/native_pg/check_recovery.py) force an actual COMMIT to wait on a deferred foreign key check. A control session holds the referenced row. It verifies the waiting backend with `pg_blocking_pids`. The test shuts down the client's read side and closes the connection before releasing that row. The server can either commit or fail the constraint. A socket deadline bounds the client wait on Windows. An independent connection then locks the device and reads the durable revision to distinguish the outcomes.

Blindly repeating a committed enqueue produced two commands in the 18-test control. To reproduce the control in a disposable copy, replace both `tx.queue_once` calls in `check_queue_recovery` with `tx.queue` and omit the request ID arguments. The committed case should fail the pending-count assertion.

- The caller creates one UUID per logical enqueue and retains that ID across retries. Each request authenticates the current owner, device, generation and credential under lock before inspecting any earlier outcome.
- A new request stores a body digest and command ID in the same transaction as the command and revision. If the first attempt rolled back, retrying can insert once. After a commit, a retry returns the earlier ID without changing the revision or issuing another notification. A different body for the same ID is rejected.
- The mapping survives dequeue and fixture backup/restore. Revocation clears it. The test retains results for the lifetime of a binding. A production design still needs a retry window, retention limits and rules for expired IDs.
- A receipt retry sends the same previously offered command ID. The test covers both COMMIT outcomes and checks that the next head remains pending. Legacy at-most-once delivery and device execution guarantees are unchanged.

## PostgreSQL TLS on loopback

The [transport suite](../../tests/native_pg/check_tls.py) issues a temporary CA and a certificate valid for the loopback IP. The client checks the certificate and host. A live query checks the encrypted session through `pg_stat_ssl`. The suite rejects an unknown CA, an incorrect host name and a plaintext attempt. The transaction suite independently checks that an explicit TLS client refuses a plaintext-only fixture. The tests exercise local policy with synthetic credentials. Remote routing, service certificates, production `pgwrap` configuration and ESP32 TLS still require separate acceptance.

## Reproduce the native checks

Use a non-root account, a temporary Python environment and matching local PostgreSQL 16 binaries (`initdb`, `pg_ctl`, `postgres`, `pg_dump`, `pg_restore`). The test is explicitly invoked so normal offline discovery has no new dependency.

```sh
python -m pip install pg8000==1.31.8 cryptography==51.0.1
python -B -W always::ResourceWarning tests/native_pg/check_transactions.py --bin-dir "$(pg_config --bindir)"
python -B -W always::ResourceWarning tests/native_pg/check_tls.py --bin-dir "$(pg_config --bindir)"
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
