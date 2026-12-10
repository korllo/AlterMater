# Independent device HTTP candidate — follow-up verification

**Result: candidate 89/89 PASS; separate current-main subset 33/33 PASS. PR remains Draft with a shared CI conflict.** These are two local test runs over different source revisions, not a combined integration or production acceptance result.

Recorded: 2026-12-10T06:29:08.310038-08:00 (America/Los_Angeles).

## Source identity and conflict check

| Item | Actual value |
|---|---|
| Tested candidate code | `f5092fd455cb08b50b93bb5e6368f7d27247acce` |
| Tested candidate tree | `c4e02f265ade838644dc04078b1d7ac0b48af0d6` |
| Previous PR head | `7e144e2583f5bab1c316f5acedbf7f58e04378d7` |
| Original branch base | `e570a83792167396786c9c7413b7fe1fbb7b4290` |
| Current main reviewed/tested | `25f48c72ca59ceafa52815ec37a0487c1b613c9f` (TF-X1 v0.4.13) |
| Main advancement | 64 commits beyond the original base |
| Conflict | `.github/workflows/ci.yml`; read-only `git merge-tree` exit 1 |
| Publication | GitHub tree equals locally staged tree; fetched source/index equals published commit |

The main branch was not modified. No branch merge or rebase was performed. The work continues on the existing Draft PR branch through a non-force ref update guarded by the previous SHA. Only candidate code/tests/docs changed in this round; the pre-existing workflow change was not edited. A0 must coordinate retention of both main's `tools` tests and the candidate's `tests` step.

## Changes and regression-first evidence

1. **Schema errors:** arrays/objects in enum fields previously raised `TypeError` during set membership. A string-type guard now returns `ValueError` before a write. Tests check state, market revisions, commands and all three synthetic devices (same owner and different owner) remain unchanged; invalid locale provisioning creates no partial enrollment.
2. **Malformed metadata/JSON:** overflowed numbers such as `1e309` previously became infinity and passed through ignored POST metadata. Finite-number decoding and optional `mac` string/length validation now return 400. Valid legacy MAC strings remain inert metadata. Accepting at most 64 characters is an intentional candidate input-validation tightening, not a main protocol change.
3. **Storage failure response:** a private DB changed to mode 0640 previously broke admission/active waits with an unhandled exception. It now produces a fixed, non-cached 503 without local paths or request-handler traceback. Invalid credentials remain 401. Tests confirm no silent chmod, queue/state retention after restoring the original mode, and waiter-slot release.

The seven new test methods were first run against the unchanged parent implementation. Hardening: 25 methods, 24 errors including subtests, exit 1. HTTP: 36 methods, 15 failures / 6 errors including subtests, exit 1. The new tests exposed all three behaviors before the fix. See [red-run summary](device-http-red-summary.txt).

## Candidate verification

Command, executed again after fetching the exact published code commit:

```bash
python -m unittest discover -s tests -v
```

| Suite | Tests | Result |
|---|---:|---|
| Runtime/auth/revision/queue | 19 | PASS |
| Real loopback HTTP | 36 | PASS |
| Host TLS | 9 | PASS |
| SQLite/schema/default payload hardening | 25 | PASS |
| **Candidate total** | **89** | **0 failures, 0 errors, 0 skipped; exit 0** |

Observed duration: 1.917 seconds. Environment: Python 3.12.16, SQLite 3.53.1, OpenSSL 3.5.9 29 Sep 2026; Linux-6.18.64-x86_64-with-glibc2.41.

The existing tests still cover authentication/rotation/revocation, multiple devices under one or separate owners, long-poll reauthentication, transaction cancellation, bounded FIFO batches, restart persistence, TLS negative cases and old-baseline payload fixtures. Host TLS and request-shape fixtures are not ESP32/ArduinoJson validation.

`python -m compileall -q backend tests docs/verification/run-main-subset.py` and `git diff --check` both exited 0. [Complete test output](device-http-tests.txt) and [machine evidence with source blob hashes](device-http-evidence.json) are committed with this report.

## Separate current-main subset

Run from the candidate checkout against a separate clean checkout of pinned main:

```bash
python docs/verification/run-main-subset.py /path/to/separate/main/checkout
```

The [runner](run-main-subset.py) requires the exact main SHA, no tracked edits and no existing `backend/state.json`, sets temporary SQLite/data/state directories before imports, and permits only loopback socket operations. The selected fixtures mock email, weather, market search and voice synthesis; no production workers or hardware updater is started.

| Main module | Tests | Result |
|---|---:|---|
| Account lifecycle | 7 | PASS |
| Account/Portal/device HTTP | 20 | PASS |
| Per-device store / ACK persistence | 6 | PASS |
| **Selected-main total** | **33** | **0 failures, 0 errors, 0 skipped; exit 0** |

Observed duration: 1.166 seconds. Blocked non-loopback attempts: **0**; tracked main checkout remained clean. [Complete main output](device-main-tests.txt). A test name mentioning PG configuration exercises configuration/mocking, not a native PostgreSQL server. These 33 tests are not the full main suite and do not integrate the candidate.

## Current-main review and compatibility

The [integration review](../device-runtime-integration.md) supersedes the old current-code findings. Main now enforces current/active sessions, has transactional binding and feedback ownership checks, a complete SQL transaction helper, per-MAC persisted state, provisioned `X-TFX-Device-Key`, `ack1`/`cmd_id`/`ack`, and firmware CA/time/redirect controls. Those changes were delivered on main by other work.

The candidate keeps its own Bearer/numeric-ID/SQLite contract and legacy at-most-once queue. Current firmware sends new fields the candidate intentionally rejects and has a wider payload/schema. It is **not compatible with v0.4.13 without coordinated adaptation**. A0 must decide the single runtime/identity authority and whether to extend existing `ack1`; this PR must not create competing shared contracts.

## CI, outstanding gates and rollback

At the tested code head, GitHub returned no new `pull_request` workflow runs; PR state was Draft/open/unmerged, `mergeable=false`, `mergeable_state=dirty`. Fresh CI is **NOT_RUN** while the shared workflow conflict is outstanding. Earlier [82-test run 48012027766](https://github.com/korllo/AlterMater/actions/runs/48012027766) belongs to the previous PR head and old base; it is historical evidence only.

Remaining NOT_RUN: candidate-to-main Portal/runtime/ACK integration; full main or combined merge-result suite; native PostgreSQL concurrency/rollback/LISTEN/remote TLS; production migration/database; firmware build/target parser; ESP32 CA/hostname/time/redirect/OTA and hardware acceptance. Host tests do not satisfy these gates.

No production handler, database, firmware, shared interface or deployment configuration was edited in this follow-up. No merge, deployment, production migration, customer-data access or flashing occurred. Rollback is to leave the candidate unconnected or revert the isolated follow-up commit in a new reviewed commit; do not reset/force-push shared branches.
