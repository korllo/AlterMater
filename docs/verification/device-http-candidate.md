# AlterMater independent device runtime verification — 2026-12-08

**Result: 81 tests passed, 0 failures, 0 errors, 0 skipped.** The SQLite storage hardening, device Schema, complete per-device legacy initialization and multi-device isolation were executed by GitHub Actions on the candidate branch. Production Portal, native PostgreSQL, firmware and hardware remain NOT_RUN.

## Tested source and execution evidence

- Main baseline: e570a83792167396786c9c7413b7fe1fbb7b4290
- Tested code/test commit: 337436c511cbb22418824a8ed9a27484f48c162e
- Tested tree: a00b12faaed76bdec6cb23cf024a1c043ce5f045
- Runner: ubuntu-26.04, image 20261129.15.1
- Python: 3.12.16
- GitHub Actions: [run 48010970074](https://github.com/korllo/AlterMater/actions/runs/48010970074)
- Backend job 147288553940: syntax check PASS; candidate offline unittest suite PASS; import/boot smoke PASS.
- Shell job 147288554347: bash syntax PASS; systemd unit lint PASS.

The exact executed test output is in [device-http-tests.txt](device-http-tests.txt); machine-readable environment, job IDs and Git blob identifiers are in [device-http-evidence.json](device-http-evidence.json).

| Suite | Tests | Result |
|---|---:|---|
| Runtime behavior | 19 | PASS |
| Real loopback HTTP | 32 | PASS |
| Host TLS with ephemeral OpenSSL certificates | 9 | PASS |
| SQLite permissions, schema, initialization and isolation | 21 | PASS |
| **Total** | **81** | **81/81 PASS, 0 skipped** |

The CI command was exactly: python -m unittest discover -s tests -v. It ran in 2.535 seconds and printed Ran 81 tests / OK. Host TLS tests generated temporary local CA/leaf certificates; no certificate or private key was committed. No production credentials, account records or customer data were used.

## A0 items 1–3: implemented and tested

### SQLite and WAL permissions
- Private parent directory owner/mode 0700.
- DB/WAL/SHM/journal owner/mode 0600, regular files only, link count one.
- Symlink path components, database/WAL symlinks, hard links, wrong owner and insecure existing modes fail closed.
- WAL and FULL synchronous mode; checks run before opening and while transactions hold the connection.
- Existing candidate rows receive validated missing defaults; malformed legacy candidate data fails closed rather than being silently repaired.

### State Schema and byte limits
- Exact top-level/nested allowlists, strict types and bounded numeric ranges.
- Boolean-as-integer, NaN/Infinity, unknown fields, invalid enums and malformed nested values rejected.
- String, array, nesting and UTF-8 serialized-size limits applied before commit.
- State ≤3072 bytes, complete sync base ≤3584 bytes, market ≤3072 bytes, HTTP response ≤4096 bytes.

### Complete legacy initialization and isolation
- Full sync field set includes local time, calendar, i18n, location, settings, agent, weather, todos, timers, active alarm, alert, chime and command list.
- Each device's timezone, locale and calendar are derived from its own stored state.
- Timers, alarm schedules, weather, alert and market data remain scoped to the device ID, including two devices under the same owner.
- State and market revisions remain independent.
- Existing unchanged-revision face/time_format behavior is retained.

## A0 items 4–7: design only

The updated [integration review](../device-runtime-integration.md) records:
- Existing Portal session-current/revocation enforcement gaps, demo account-ID fallback and missing device ownership checks.
- A trusted Portal device-authority boundary for owner-scoped bind, credential issue, rotation, revocation, unbind and audit.
- PostgreSQL per-operation connections, account→device lock order, atomic revoke/dequeue, LISTEN registration race and native concurrency tests.
- A future command-ID/lease/receipt/ACK envelope while retaining the legacy string-list protocol unchanged.
- ESP32 Arduino core 2.0.12 CA, hostname, trusted-time, redirect, CA rotation and signed-OTA verification requirements.

No Portal handler, production schema, PostgreSQL connection, shared HTTP contract or firmware file was modified.

## Limits and NOT_RUN

- The SQLite tests establish behavior on the GitHub runner; they do not establish PostgreSQL row-lock or multi-process production behavior.
- Host TLS tests do not verify ESP32 mbedTLS, device clock bootstrap, redirect handling, NVS credential storage or OTA image signatures.
- Source-shaped legacy payload tests do not compile firmware or run ArduinoJson on the target.
- The candidate has no production alarm scheduler, weather/market fetch worker, Portal adapter or command ACK implementation.
- Unmodified firmware has no device credential and must not be allowed through an unauthenticated bypass on a shared service.

Not run: production Portal integration, native PostgreSQL, production database/migration, firmware build/parser, ESP32 TLS/OTA, physical device, deployment and flashing.

The PR remains Draft. Keep this candidate unconnected until A0 approves the identity, schema and protocol contracts.
