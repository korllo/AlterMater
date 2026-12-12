# AlterMater device runtime integration design

**Status: design and review only.** This document records the proposed integration contract requested by A0. It does not add production Portal routes, production database tables, firmware changes, shared HTTP headers or deployment configuration. The independent candidate remains isolated.

## TF-X1 v0.4.16 compatibility review · 2026-12-12

Reviewed [main at a48d5f8](https://github.com/korllo/AlterMater/commit/a48d5f844b4e0a2b250a3335f97845d34f494b46) against [the six commits since v0.4.13](https://github.com/korllo/AlterMater/compare/25f48c72ca59ceafa52815ec37a0487c1b613c9f...a48d5f844b4e0a2b250a3335f97845d34f494b46). Main is 70 commits beyond the original candidate base. The [Linux results](verification/device-queue-linux.md) cover each source tree separately.

| Area | Main at v0.4.16 | Candidate difference and decision needed |
|---|---|---|
| Identity | [Hardware selection](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/backend/server.py#L733) validates a canonical MAC and provisioned device key before choosing device state. The registry permits explicitly listed legacy devices. | The harness uses a numeric ID and Bearer digest. Choose one credential authority and define owner binding, rotation and revocation across the registry, state and Portal. Keep uncredentialed legacy devices isolated. |
| Pairing | [Firmware sync](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/firmware/tfx1/net.h#L1452) requests `offline_pairing=2` when a local code is available. [Server selection](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/backend/server.py#L695) supports the four-letter format and mode 1's six-character format. [Binding](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/backend/app_db.py#L801) uses a 600-second setup window. A later sync can renew the same display code. The legacy six-character zero-deadline exception still exists. | Keep the Portal as the binding authority. Verify the authenticated owner, current binding and device proof on every change. Decide expiry and retirement policy for legacy enrollment. The harness has no public enrollment route. |
| Sync and ACK | [Main snapshots](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/backend/core/store.py#L565) offer one command with `cmd_id` to `ack1` clients and retire the matching head on ACK. Legacy clients dequeue on offer. Expiry, reminder and OTA handling also affect delivery. | Preserve the existing wire contract. The candidate batches strings with at-most-once dequeue. Its owner-only hold IDs are local recovery handles. They cannot acknowledge or prove device execution. |
| Payloads | The v0.4.16 query includes page layout, pairing, focus, speech, reminders, capability and ACK fields. State includes device name, quiet hours, reminder rows and optional OTA data. The firmware HTTP body cap is 32768 bytes. | The harness rejects these additional query fields and budgets 4096 bytes per response. Validate an explicit per-version projection with the target parser before wiring either side. |
| Reconnect | [StationRecovery](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/firmware/tfx1/device_policy.h#L8) spaces reconnects by 10 seconds, allows 45 seconds for DHCP and marks sync offline after 15 seconds of failures. Network generation changes retire stale connections. Boot now services USB status probes during connection attempts. | Preserve the station and SoftAP paths. Test reconnect with a pending command, lost ACK, revoked key and clock recovery on hardware. The host policy test covers timing and timer wraparound only. |
| Factory and transport | The installer retries USB transfers, checks the returning board and records boot and pairing status. Firmware uses the established CA, certificate-clock and redirect controls. | Verify provisioning, authenticated sync, OTA and recovery on a bench device after approval. A USB boot check alone establishes neither account ownership nor command receipt. |

### Proposed integration order

1. Retain main's hardware credential, Portal binding and `ack1` formats. Agree on the authoritative mapping from an authenticated device to an active owner and binding generation. Define revocation behavior for open waits, queued work and delayed receipts.
2. Choose one state and command store. Port the tested invariants into it, including byte limits, per-device transactions and owner-visible recovery. Decide which commands may safely be bypassed, which must halt dependent work and which may expire. The isolated string queue has no dependency metadata.
3. Reconcile the conflicting CI step in a coordinated change. Run both suites on the proposed combined tree, including a test of the current firmware request shape. Require native database concurrency and target-device evidence before enabling an adapter.

## Earlier detailed baseline · TF-X1 v0.4.13

The detailed findings below refer to [25f48c7](https://github.com/korllo/AlterMater/commit/25f48c72ca59ceafa52815ec37a0487c1b613c9f), 64 commits beyond the original `e570a83792167396786c9c7413b7fe1fbb7b4290` baseline. Use the v0.4.16 table above for subsequent changes.

The follow-up edits only the isolated candidate, its tests and candidate documentation. The PR's existing `.github/workflows/ci.yml` change conflicts with main's new tool-regression step. A read-only `git merge-tree` reproduced that one textual conflict. Shared CI resolution and any integration remain with A0; this follow-up does not edit the workflow, merge branches or change production files.

## 1. Portal authentication and ownership at v0.4.13

Pinned main sources (the candidate branch still carries the old production files):

- [api_auth.py](https://github.com/korllo/AlterMater/blob/25f48c72ca59ceafa52815ec37a0487c1b613c9f/backend/api_auth.py): session resolution and pairing rate limits.
- [api_portal.py](https://github.com/korllo/AlterMater/blob/25f48c72ca59ceafa52815ec37a0487c1b613c9f/backend/api_portal.py): authenticated Portal handlers and DEMO guard.
- [app_db.py](https://github.com/korllo/AlterMater/blob/25f48c72ca59ceafa52815ec37a0487c1b613c9f/backend/app_db.py): sessions, transactions, ownership and conditional binding.
- [server.py](https://github.com/korllo/AlterMater/blob/25f48c72ca59ceafa52815ec37a0487c1b613c9f/backend/server.py): production routing and device authentication.

### Current flow

api_auth.current(headers) obtains the session token from the request and calls app_db.account_by_token(). In production, server.py resolves the current account before passing it to api_portal handlers. The /api/v1/portal/bind path calls the existing bind_by_code() helper.

The previous findings have changed:

| Earlier finding at e570a837 | Implementation now present at 25f48c72 | Remaining integration gate |
|---|---|---|
| Session revocation/current flag not enforced | `account_by_token()` hashes tokens and requires `current=1`, a non-suspended account and age under 30 days; session revoke clears the token | Reauthorize owner/device changes within the chosen transaction boundary; native concurrent acceptance is still separate |
| Query/body account fallback on unauthenticated Portal calls | Non-DEMO handlers and the server reject missing authentication; account switching is DEMO-gated | Do not reuse DEMO identity in a device authority |
| Feedback device ownership not checked | `portal_feedback_create()` checks device/account ownership in `transaction()` and uses `FOR UPDATE` on PostgreSQL | Audit the complete integrated route set, not just feedback |
| Non-atomic pairing with predictable random source/no expiry | `secrets.choice()`, conditional claim/update with row-count check and audit; short codes have a 600-second deadline; API rate limits exist | The legacy six-character `bind_deadline=0` path still exists; do not claim every code expires or invent a new enrollment contract |

These are source changes made on main by other work, not fixes delivered by this PR. The current candidate does not call these handlers or use their database. Existing owner/session improvements do not automatically unify the separate hardware registry, per-device state files and command queue into one revocation transaction.

### Proposed PortalDeviceAuthority boundary

This proposal must be reconciled with the existing main implementation before approval. Do not introduce a second enrollment authority. A future adapter should accept an authenticated account object produced by the session layer and expose trusted in-process operations only:

- resolve_actor(headers): reuse the current session authority; require an active account; reject missing, expired, revoked or suspended sessions.
- get_owned_device(account_id, device_id): query by the immutable device database ID and account_id, require an active device; never infer ownership from MAC, serial text, request body owner_id or a device-reported field.
- bind_device(account_id, one_time_proof): verify a high-entropy, short-lived, single-use proof, then conditionally claim the unbound device in one transaction. Use a cryptographically secure random source, store only a digest, enforce expiry and attempt rate limits, and make the final UPDATE conditional on the proof still being valid and account_id still being unbound.
- issue_device_credential(device_id): generate a per-device 256-bit random credential, store only its digest, increment a credential version and return the plaintext once through an approved secure pairing channel. Do not log it, reuse the web session token, or expose it in query strings.
- rotate_device_credential(account_id, device_id): require owner authorization, invalidate the previous digest atomically and return the new credential once.
- revoke_device(account_id, device_id): require owner authorization, clear the digest, increment credential version, invalidate outstanding command leases, and append an audit record in the same transaction.
- unbind_device(account_id, device_id): revoke first, then clear ownership under the same agreed lock order; reassignment is a separate explicit operation.
- authorize_staff(actor, target_account, device): support/staff access must have an explicit role and target-account scope; it must not become a blanket bypass.

Before this adapter can be integrated, verify session and device ownership checks across configuration, commands, telemetry, firmware/OTA and every integrated read/write endpoint. The already-corrected Portal entry points must be preserved. This candidate PR does not modify Portal code.

### Device request authentication

The candidate currently uses a test-only Authorization: Bearer credential and X-Device-ID selector. In production, the selector is only a lookup hint; the random credential must authenticate the exact device row. The account_id must be loaded from the authoritative device row and checked against an active account. A MAC address is metadata, never a credential. Missing, malformed, revoked and unknown credentials should have a uniform denial response.

That contract differs from current main. [device_access.py](https://github.com/korllo/AlterMater/blob/25f48c72ca59ceafa52815ec37a0487c1b613c9f/backend/core/device_access.py) authenticates canonical MAC plus `X-TFX-Device-Key` (a 32-byte secret encoded as 64 lowercase hex characters) against a `.sha256` registry. It also supports explicitly enrolled `.legacy` entries when no key is supplied; this is not universal anonymous access. Factory registration and firmware NVS provisioning reject replacement by a different key, which does not provide an owner-authorized rotate/revoke lifecycle by itself.

The candidate uses a 43-character base64url Bearer token, numeric device ID and a SQLite credential digest. A0 must decide the identity mapping, authoritative credential store and migration/rotation rules. This PR neither accepts main's header nor weakens its strict candidate authentication. Old uncredentialed firmware and current factory-provisioned firmware must be evaluated separately.

### Latest firmware and state compatibility boundary

[Current `net.h`](https://github.com/korllo/AlterMater/blob/25f48c72ca59ceafa52815ec37a0487c1b613c9f/firmware/tfx1/net.h) sends additional sync fields including `page_layout`, `cap=ack1`, `speech`, `voice16`, `reminders`, `pairing`, `offline_pairing`, `focus_*`, `speech_*` and `ack`. The candidate's allowlist rejects these. Authentication changes alone cannot make v0.4.13 work with this harness.

[Current `store.py`](https://github.com/korllo/AlterMater/blob/25f48c72ca59ceafa52815ec37a0487c1b613c9f/backend/core/store.py) uses `ContextVar`, per-MAC state and separate JSON files; new devices start from defaults. It is no longer the old global-only model. Its payload now includes additional page order, device name, reminders/quiet hours, chime settings, market preferences and ACK/OTA fields. Missing weather values can be null and the default locale is English. Those snapshots are not accepted by the candidate's older strict schema.

The current firmware HTTP body limit is 32768 bytes; sync and market JSON document allocations are 49152 and 16384 bytes respectively. The candidate's 4096-byte response budget is its own constraint, not a current firmware memory or parser validation. Its fixtures remain pinned to the old request/payload shape. Choose one runtime authority before migration; do not maintain both main `store` and candidate `DeviceRuntime` as independent sources of truth.

## 2. PostgreSQL schema and transaction design

### Why the current wrapper cannot be reused as-is

Main now has `app_db.transaction()`: `_DB_LOCK` covers explicit begin, commit/rollback and PG autocommit restoration. [pgwrap.py](https://github.com/korllo/AlterMater/blob/25f48c72ca59ceafa52815ec37a0487c1b613c9f/backend/pgwrap.py) only retries disconnected SELECTs in autocommit mode; it propagates transaction errors. The earlier claim that no complete transaction helper exists is obsolete.

`app_db.db()` still caches one process-global `_LOCAL` connection, rather than a per-operation connection pool. Hardware credentials and per-device state/commands are in separate filesystem stores. A correct SQL transaction helper does not establish atomic authenticate → state read → command delivery across those stores. The following is an unapproved integration design, not a replacement wrapper or migration.

### Proposed logical schema (not a migration)

| Relation | Proposed fields / purpose |
|---|---|
| devices | existing device identity and owner; add credential_digest BYTEA nullable and credential_version BIGINT only after schema approval |
| device_runtime | device_id primary/foreign key, state JSONB, state_rev BIGINT, market JSONB, market_rev BIGINT, telemetry JSONB, updated_at |
| device_commands | command_id UUID, device_id, sequence, payload JSONB, state, lease_until, attempts, expires_at, receipt/ack timestamps, result JSONB |
| audit | actor, action, target device/account, credential version, timestamp and request correlation ID; never store plaintext credentials |

All IDs, ownership relations, revision ranges, command state transitions, JSON types and queue limits require database constraints. The only PostgreSQL DDL in this PR belongs to a disposable test fixture. There is no application migration.

### Connection and lock ownership

- Acquire one dedicated connection from a bounded pool per operation. One connection belongs to one request/transaction at a time. Do not share the current global _LOCAL connection across request threads.
- Use a short explicit transaction; rollback on every pre-commit error and release the connection in finally. Do not call app_db.ex() inside this transaction.
- Use a consistent account → device → runtime/command lock order for Portal mutations and device operations.
- A device request may first read account_id from devices without a lock to discover the account row. It must then lock the account row with SELECT ... FOR SHARE, lock the exact device row with SELECT ... FOR UPDATE, and re-check that account_id has not changed, that the account/device are active, and that the credential digest/version still match. If the owner changed during discovery, abort and retry from the beginning.
- A Portal revoke/rotate/bind operation obtains the authenticated account ID from the session, locks the account row first, then the device row, verifies account ownership, and changes credential state and command leases atomically. Account suspension/update operations must conflict with the account lock used by device authentication.
- Staff operations involving more than one account must lock account IDs in ascending order before the device row, to avoid lock-order inversion.
- For sync, read the per-device state and the selected command batch, serialize the exact response and enforce the byte budget before committing command removal. A serialization failure or rollback must leave the commands pending.
- Revoke-versus-sync has a clear transaction boundary: if revocation commits first, the old credential cannot read or dequeue; if an already-authorized sync transaction commits first, a later revocation cannot recall the response already committed for delivery.

### PostgreSQL long polling

Do not hold a row lock or pooled connection during the wait. Use a dedicated LISTEN connection:

1. Execute LISTEN for the device notification channel and commit the registration.
2. Read the current device revision and authorization in a fresh short transaction.
3. If the revision already changed, return immediately; otherwise wait for a notification or timeout.
4. After every notification, timeout or reconnect, use a fresh transaction and re-authenticate before reading state or consuming a command.
5. Treat NOTIFY as a wake-up hint only. Persisted state/revisions and command rows remain the source of truth. Never put tokens or private state in notification payloads.

The LISTEN registration must be committed before the state re-check to close the initial notification race. Notifications may coalesce; reconnect always requires a new state check.

### Native PostgreSQL acceptance criteria

The [isolated PostgreSQL 16.14 checks](verification/device-postgres-review.md) exercise binding, concurrency, rollback, notification, restore, lost COMMIT replies and loopback TLS on a reduced schema. The checklist below remains the acceptance target for a future adapter. The policy in this fixture clears queued work atomically on revocation. A denied request cannot perform another dequeue.

- Concurrent enrollment attempts for one device: exactly one succeeds.
- Concurrent syncs: no command is consumed twice.
- When revocation commits first, deny the old credential. The rejected request must leave the post-revocation queue unchanged.
- Sync commits before revoke: response is authorized by the earlier transaction boundary.
- Rotation during long poll: old token is rejected after wakeup.
- Injected SQL failure before commit: state and command changes roll back.
- If the connection fails during commit, treat the outcome as unknown. Reauthenticate on a fresh connection before looking up the original operation. The test fixture uses a caller-supplied UUID per enqueue and stores the command ID with a payload digest under the device lock. A0 must still define the retry window and behavior after expiry.
- LISTEN registration race, duplicate notifications, listener reconnect and timeout.
- Two devices under one account and two accounts under one process: no cross-device or cross-tenant state leakage.
- Migration, backup and restore against the approved PostgreSQL version.
- Database TLS must use an explicit verified CA/hostname context and fail closed; do not assume pgwrap's current configuration provides it.

SQLite BEGIN IMMEDIATE tests are not evidence of PostgreSQL row-lock correctness or production scalability.

In particular, main `_select_hardware()` checks the registry before the wait handler sleeps, and the wait path later snapshots without a second `_select_hardware()` call. Source review identifies a reauthorization gate; this round does not execute or claim a reproduced production revocation race. Candidate wait tests do not validate main's behavior.

PG configuration supports TCP and Unix sockets, but does not pass an explicit `ssl_context`. A local socket and a remote TLS connection require different acceptance checks. The local TLS fixture tests CA validation, hostname checking and refusal to downgrade with temporary certificates. Remote service identity and integration with the application driver remain untested.

## 3. Command delivery and ACK compatibility proposal

### Candidate legacy behavior and existing main ACK support

The candidate and its old-baseline fixtures use `cmd` as a string list and remove the selected batch on transaction commit. This is at-most-once dequeue, not confirmed delivery, execution or exactly-once processing. A response lost after commit can lose a command.

Current main already assigns UUID command IDs, negotiates `cap=ack1`, sends `cmd_id`, retains the head until a matching `ack`, and persists the firmware's `cmdAck` for deduplication. The old statement that main has no ACK is obsolete. Legacy clients still use a no-ACK path. Existing ACK handling is not by itself a staged execution receipt, nor proof of exactly-once physical effects across power failure.

### Future versioned envelope (design only)

The following earlier proposal is retained for comparison only. A0 must first decide whether to extend existing `ack1`; do not introduce a competing version solely from this draft. Keep the old cmd string array unchanged for legacy firmware. A separately negotiated future protocol could return an envelope such as:

    {
      "protocol": 3,
      "commands": [
        {"id": "UUID", "seq": 42, "cmd": "PAGE:clock",
         "issued_at": 0, "expires_at": 0}
      ]
    }

The future ACK request would contain command_id, sequence, stage (received, executed or failed), result_code and an optional bounded result object. Credentials remain in the Authorization header over verified HTTPS; never put them in a URL or ACK body.

Proposed command states: pending → leased → received → executed/failed, with expired as a terminal state. A lease expiry permits redelivery if no receipt arrives. Duplicate ACKs are idempotent and return the recorded state. The server verifies that the command belongs to the authenticated device and that its sequence/lease is valid.

A device should persist the highest accepted sequence or recent command IDs in NVS and avoid repeating non-idempotent actions. Even with ACK, a power loss between physical execution and receipt can cause a retry; exactly-once physical effects are not generally guaranteed. Use idempotent commands or explicit deduplication. Old firmware remains on the current string-list, at-most-once behavior.

No command ID, ACK route, lease or wire change is implemented in this PR.

## 4. ESP32 TLS certificate verification design

### Current firmware source findings

The old `TLS_VERIFY=0` / `setInsecure()` / missing-CA findings describe the earlier baseline, not current main. Current `net.h` installs the IDF CA bundle on four clients before tasks start, uses `DeviceTLSClient` and an independent SNTP-derived certificate clock, and checks certificate-chain validity dates after the SDK's CA/hostname verification. Missing usable time prevents a connection. Device headers are allowed only for the fixed HTTPS origin and five device routes; HTTPClient redirects are disabled. See [device_credential.h](https://github.com/korllo/AlterMater/blob/25f48c72ca59ceafa52815ec37a0487c1b613c9f/firmware/tfx1/device_credential.h).

Current OTA code also has manifest, target-version, SHA-256 and rollback-related handling. These must not be presented as features absent from main, or confused with an independently verified digital signature or secure boot. No existing release or bench-test claim is adopted as a result of this candidate test run.

### Remaining firmware acceptance requirements

Review and preserve the existing implementation first. These are acceptance requirements and unresolved lifecycle decisions, not an instruction to duplicate the TLS subsystem:

1. Verify the existing CA bundle, separate clients and OTA path against the pinned ESP32 Arduino build (the project references core 2.0.12). Do not infer target behavior from host OpenSSL tests.
2. Preserve fail-closed CA, hostname and certificate-date checks; never add an insecure fallback or send credentials on verification failure.
3. Preserve hostname/SAN verification for the URL host. Disable automatic redirects or follow only an explicitly allowlisted same-origin HTTPS redirect. Reject HTTPS→HTTP downgrade and cross-authority redirects; never forward credentials to another host.
4. Verify the implemented independent SNTP certificate clock. A build-time floor, persistent last-known-good epoch and cross-restart rollback policy still require review; their implementation was not established here. SNTP is a clock bootstrap, not a server-authentication root. CA and hostname verification remain mandatory.
5. Use an overlapping CA rotation plan so old and new trust anchors coexist during firmware transition. Define expiry, renewal and recovery before shipping.
6. Treat HTTPS transport and firmware authenticity separately. Verify existing manifest/hash/version/rollback behavior, then explicitly decide signed-image, secure-boot and anti-rollback requirements. Hash matching alone is not a digital signature.
7. Distinguish authorized local factory NVS provisioning from network enrollment and credential-bearing requests. Network transfer requires verified TLS; factory provisioning has a separate local authorization boundary. Review protected storage, owner-authorized rotation/revocation and logging without replacing the existing factory flow.

### ESP32 acceptance matrix (NOT RUN)

| Case | Required behavior |
|---|---|
| Approved CA, correct SAN/hostname, valid dates | TLS succeeds; authenticated request succeeds |
| Unknown CA, wrong hostname, expired or not-yet-valid certificate | TLS fails before sending credentials |
| Missing CA or unusable clock | Fail closed; no insecure fallback |
| HTTPS redirect to HTTP or another authority | Reject; never forward credential |
| CA overlap/renewal | Both approved chains work during the migration window |
| Short sync, long poll, market and OTA | Same trust and hostname policy |
| Network loss/reconnect and clock rollback | Revalidate; no downgrade or stale credential forwarding |
| OTA image signature/hash invalid | Reject image independently of TLS |

Host TLS tests in this PR exercise Python/OpenSSL only. They do not verify the ESP32 mbedTLS stack, ArduinoJson parser, NVS provisioning, OTA image signature or physical hardware.

## 5. Integration sequence and A0 gates

1. **A0 interface freeze:** approve device identity, enrollment proof, credential rotation/revocation, version negotiation, owner/staff scopes, payload schema and command ACK versioning.
2. **Runtime and Portal prerequisite:** reconcile current per-MAC state/registry/ACK with the candidate before choosing an adapter. Preserve the existing session/ownership fixes and verify transaction-scoped authorization across the integrated route set. Production changes require their own coordinated PR.
3. **PostgreSQL prerequisite:** approve schema and connection-pool policy; implement owner→device lock order, transaction boundaries, audit and LISTEN wake-up design; execute native multi-connection tests and backup/restore.
4. **Firmware prerequisite:** reconcile the current provisioned key and `ack1` contract, validate the existing TLS/time/redirect implementation and decide remaining rotation/OTA authenticity requirements. Compile the pinned firmware and run certificate-negative tests on the target ESP32 under separate authorization.
5. **Staging acceptance:** only after all gates pass, use a separate single-device staging environment with synthetic data and an explicit rollout/rollback approval. Production migration and deployment are separate decisions.
6. **PR conflict prerequisite:** A0 must coordinate `.github/workflows/ci.yml`, preserving both main's `tools` regressions and candidate `tests` validation. A green run from the earlier base is not current merged-result evidence.

## 6. Explicit non-goals in this PR

- No production Portal code, session handling, binding endpoint or ownership query is changed.
- No production PostgreSQL schema, database, pool or migration is created or touched.
- No command ACK wire format or old-firmware protocol is changed.
- No firmware source, TLS setting, NVS credential or OTA code is changed.
- No production service, real device, deployment or customer data is used.
