# AlterMater runtime hardening implementation plan

> For agentic workers: implement this plan task-by-task in the current isolated PR branch. Tests must run before implementation; do not merge or deploy.

**Goal:** Harden the independent SQLite runtime, validate complete per-device legacy payloads, and publish integration designs for Portal, PostgreSQL, command ACK and ESP32 TLS.

**Architecture:** Keep the existing DeviceRuntime and loopback HTTP harness isolated. Make SQLite storage fail closed on unsafe POSIX paths/modes; initialize each device from a validated legacy payload template; validate nested state and market objects before persistence; derive local time/calendar/i18n from each device's own settings. Portal/PostgreSQL/ACK/TLS work remains design-only.

**Tech Stack:** Python 3.12 standard library, sqlite3 WAL, unittest, GitHub Actions.

**Spec:** A0 review on AlterMater PR #1, comment https://github.com/korllo/AlterMater/pull/1#issuecomment-7508866411 (2026-12-08).

## Global Constraints
- Do not connect the candidate to production server.py, Portal, PostgreSQL or shared runtime.
- Do not modify production database schema, shared HTTP/wire interfaces, firmware, deployment or production credentials.
- Do not merge, deploy, flash hardware or use production/customer data.
- A0 items 1–3 are code + offline tests; items 4–7 are integration designs and acceptance gates only.
- Preserve independent per-device sync and market revisions; never use MAC as a secret or as an ownership proof.
- Keep legacy sync and market channels separate; do not add a command ACK wire change in this PR.

## Review Focus
- Symlink/hard-link substitution and unsafe permissions on existing DB/WAL/SHM files.
- Concurrent SQLite writers creating or reopening WAL sidecars while permissions are checked.
- Boolean values being accepted as integers, non-finite floats, malformed nested objects and oversized UTF-8 payloads.
- Devices under one owner accidentally sharing locale, timezone, timers, alarms, weather or market data.
- Calendar boundaries, leap years and unchanged-revision legacy fields.

## Task 1: Add failing security/schema/payload tests
**Files:** modify tests/test_device_runtime.py, tests/test_device_http.py; create tests/test_device_runtime_hardening.py; modify .github/workflows/ci.yml only to execute the candidate unittest suite.
- [ ] Add tests for private 0700 directory, 0600 DB/WAL/SHM, owner and link-count checks, symlink rejection, and fail-closed existing-file modes.
- [ ] Add tests for per-field types/ranges/allowlists, depth/array/string/serialized-size caps and NaN/Infinity rejection.
- [ ] Add tests for complete legacy payload, per-device timezone/calendar/i18n/timer/alarm defaults and independent market state.
- [ ] Run python -m unittest discover -s tests -v; expected RED against current candidate.

## Task 2: Implement secure storage, schema and complete initialization
**Files:** modify backend/core/device_runtime.py.
- [ ] Require a private owner-only POSIX parent directory and regular owner-only DB/WAL/SHM files; reject symlinks, hard links, wrong owner and group/other permissions before opening SQLite.
- [ ] Use WAL, FULL synchronous mode and per-operation short transactions; re-check DB and sidecar permissions while connections are open.
- [ ] Provision a complete independent state/market default for each device.
- [ ] Validate nested state and market schemas, type/range/length/depth/array/serialized byte limits before committing changes.
- [ ] Build legacy local, calendar, i18n, timers, alarms, weather, alert and market defaults from that device's own state.
- [ ] Preserve sync/market revision independence and current bounded at-most-once command semantics.

## Task 3: Publish integration designs and evidence
**Files:** modify docs/device-runtime-candidate.md, docs/device-runtime-integration.md, docs/verification/device-http-candidate.md; create this plan.
- [ ] Document existing Portal session/owner binding boundary and proposed device enrollment, rotation, revocation and audit adapter without adding routes.
- [ ] Document native PostgreSQL per-request connections, owner-to-device lock order, atomic revoke/dequeue, LISTEN registration race and required multi-connection tests.
- [ ] Propose command IDs, delivery leases and receipt/ACK states as a future versioned compatibility envelope; keep old firmware wire unchanged.
- [ ] Document pinned ESP32 core 2.0.12 CA/hostname/time/redirect/OTA TLS acceptance; no firmware edits.
- [ ] Record exact tests, CI results, source SHAs and all NOT_RUN gates.

## Verification
- python -m unittest discover -s tests -v
- python -m compileall -q backend/core/device_runtime.py backend/device_http_candidate.py tests
- git diff --check
- GitHub Actions must run the same unittest suite; CI smoke is not a substitute for the full test run.
