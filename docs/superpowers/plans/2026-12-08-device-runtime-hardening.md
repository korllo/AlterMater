# AlterMater runtime hardening implementation plan

**Status: complete for the A0-approved candidate scope (2026-12-08).** Tasks 1–3 are implemented and verified. Existing-candidate default backfill increments the relevant sync/market revision. Portal, PostgreSQL, ACK and ESP32 TLS are design-only gates; no production integration is authorized by this plan.

**Goal:** Harden the independent SQLite runtime, validate complete per-device legacy payloads, and publish integration designs for Portal, PostgreSQL, command ACK and ESP32 TLS.

**Architecture:** Keep DeviceRuntime and the loopback HTTP harness isolated. Make SQLite storage fail closed on unsafe POSIX paths/modes; initialize each device from a validated legacy payload template; validate nested state and market objects before persistence; derive local time/calendar/i18n from each device's own settings. Portal/PostgreSQL/ACK/TLS work remains design-only.

**Tech Stack:** Python 3.12 standard library, sqlite3 WAL, unittest, GitHub Actions.

**Spec:** A0 review on AlterMater PR #1, comment https://github.com/korllo/AlterMater/pull/1#issuecomment-7508866411 (2026-12-08).

## Global Constraints
- Do not connect the candidate to production server.py, Portal, PostgreSQL or shared runtime.
- Do not modify production database schema, shared HTTP/wire interfaces, firmware, deployment or production credentials.
- Do not merge, deploy, flash hardware or use production/customer data.
- A0 items 1–3 are code + offline tests; items 4–7 are integration designs and acceptance gates only.
- Preserve independent per-device sync and market revisions; never use MAC as a secret or as an ownership proof.
- Keep legacy sync and market channels separate; do not add a command ACK wire change in this PR.

## Task 1: Add failing security/schema/payload tests — COMPLETE
- [x] Add tests for private 0700 directory, 0600 DB/WAL/SHM, owner and link-count checks, symlink rejection, and fail-closed existing-file modes.
- [x] Add tests for per-field types/ranges/allowlists, depth/array/string/serialized-size caps and NaN/Infinity rejection.
- [x] Add tests for complete legacy payload, per-device timezone/calendar/i18n/timer/alarm defaults and independent market state.
- [x] Add the candidate unittest suite to GitHub Actions and observe the test-first RED run before implementation.

## Task 2: Implement secure storage, schema and complete initialization — COMPLETE
- [x] Require a private owner-only POSIX parent directory and regular owner-only DB/WAL/SHM files; reject symlinks, hard links, wrong owner and group/other permissions before opening SQLite.
- [x] Use WAL, FULL synchronous mode and per-operation short transactions; re-check DB and sidecar permissions while connections are open.
- [x] Provision a complete independent state/market default for each device and backfill validated defaults for earlier isolated candidate rows.
- [x] Validate nested state and market schemas, type/range/length/depth/array/serialized byte limits before committing changes.
- [x] Build legacy local, calendar, i18n, timers, alarms, weather, alert and market defaults from that device's own state.
- [x] Preserve sync/market revision independence and current bounded at-most-once command semantics.

## Task 3: Publish integration designs and evidence — COMPLETE
- [x] Document existing Portal session/owner binding boundary and proposed device enrollment, rotation, revocation and audit adapter without adding routes.
- [x] Document native PostgreSQL per-request connections, owner-to-device lock order, atomic revoke/dequeue, LISTEN registration race and required multi-connection tests.
- [x] Propose command IDs, delivery leases and receipt/ACK states as a future versioned compatibility envelope; keep old firmware wire unchanged.
- [x] Document pinned ESP32 core 2.0.12 CA/hostname/time/redirect/OTA TLS acceptance; no firmware edits.
- [x] Record exact tests, CI results, source SHAs and all NOT_RUN gates.

## Verification
- GitHub Actions run 48011781025 on code/test commit 069bbb234d6ad94c964e352303a673af52985f04: 82/82 tests passed, 0 failures/errors/skips.
- Suite counts: runtime 19, loopback HTTP 32, host TLS 9, SQLite/schema/payload hardening 22.
- Backend syntax check, import/boot smoke test, bash syntax and systemd lint all succeeded.
- Production Portal, native PostgreSQL, firmware build/parser, ESP32 TLS/OTA, hardware, deployment and migration remain NOT_RUN.
