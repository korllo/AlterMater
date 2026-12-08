# AlterMater device runtime integration design

**Status: design and review only.** This document records the proposed integration contract requested by A0. It does not add production Portal routes, production database tables, firmware changes, shared HTTP headers or deployment configuration. The independent candidate remains isolated.

Source review references the existing production baseline main commit e570a83792167396786c9c7413b7fe1fbb7b4290 and the candidate source reviewed for this round. The implementation scope is limited to backend/core/device_runtime.py, its tests, candidate documentation and the test workflow.

## 1. Existing Portal authentication and ownership findings

Relevant current files:
- [api_auth.py](../backend/api_auth.py): current session lookup and /api/v1/portal/bind.
- [api_portal.py](../backend/api_portal.py): buyer Portal read/write handlers.
- [app_db.py](../backend/app_db.py): account/session/device binding and feedback data.
- [server.py](../backend/server.py): production route authentication boundary.

### Current flow

api_auth.current(headers) obtains the session token from the request and calls app_db.account_by_token(). In production, server.py resolves the current account before passing it to api_portal handlers. The /api/v1/portal/bind path calls the existing bind_by_code() helper.

The existing Portal is not yet a safe device-authority adapter:

1. account_by_token() looks up sessions by token but does not filter current=1 or reject a suspended account. portal_session_revoke() only sets current=0, and create_session() also marks previous sessions current=0; because account_by_token() does not check that flag, an old or “revoked” session token can still resolve. This is a source-level finding, not a change made in this PR.
2. api_portal._acc() accepts an account ID from query/body when no authenticated account object is supplied. That fallback is for demo identity switching and must never be used by a production device-management adapter.
3. portal_feedback_create() accepts a device_id supplied by the caller without itself verifying that the device belongs to the account. Any future Portal action referencing a device must enforce ownership in the same transaction.
4. bind_by_code() currently performs a lookup followed by a separate update. Its short code is generated with random.choice(), has no expiry field, and the select/update is not a single conditional transaction. It is a pairing convenience, not a device credential or a safe concurrent enrollment primitive.

### Proposed PortalDeviceAuthority boundary

Do not call the current demo fallback. A future adapter should accept an authenticated account object produced by the session layer and expose trusted in-process operations only:

- resolve_actor(headers): call the corrected session authority; require an active account; reject missing, expired, revoked or suspended sessions.
- get_owned_device(account_id, device_id): query by the immutable device database ID and account_id, require an active device; never infer ownership from MAC, serial text, request body owner_id or a device-reported field.
- bind_device(account_id, one_time_proof): verify a high-entropy, short-lived, single-use proof, then conditionally claim the unbound device in one transaction. Use a cryptographically secure random source, store only a digest, enforce expiry and attempt rate limits, and make the final UPDATE conditional on the proof still being valid and account_id still being unbound.
- issue_device_credential(device_id): generate a per-device 256-bit random credential, store only its digest, increment a credential version and return the plaintext once through an approved secure pairing channel. Do not log it, reuse the web session token, or expose it in query strings.
- rotate_device_credential(account_id, device_id): require owner authorization, invalidate the previous digest atomically and return the new credential once.
- revoke_device(account_id, device_id): require owner authorization, clear the digest, increment credential version, invalidate outstanding command leases, and append an audit record in the same transaction.
- unbind_device(account_id, device_id): revoke first, then clear ownership under the same agreed lock order; reassignment is a separate explicit operation.
- authorize_staff(actor, target_account, device): support/staff access must have an explicit role and target-account scope; it must not become a blanket bypass.

Before this adapter can be integrated, the existing session lookup must enforce session revocation and account status. The Portal device ownership check must also cover feedback, configuration, command enqueue, telemetry, firmware/OTA and every read/write endpoint. The current Portal code is not modified by this candidate PR.

### Device request authentication

The candidate currently uses a test-only Authorization: Bearer credential and X-Device-ID selector. In production, the selector is only a lookup hint; the random credential must authenticate the exact device row. The account_id must be loaded from the authoritative device row and checked against an active account. A MAC address is metadata, never a credential. Missing, malformed, revoked and unknown credentials should have a uniform denial response.

Unmodified TF-X1 firmware has no credential header and must be rejected by a shared authenticated service. Do not add an unauthenticated compatibility bypass. Firmware credential provisioning and a coordinated protocol version are prerequisites.

## 2. PostgreSQL schema and transaction design

### Why the current wrapper cannot be reused as-is

app_db.db() caches one process-global connection. app_db.ex() commits after each statement. pgwrap serializes individual execute/commit/rollback calls with a process-wide lock, but it does not own a complete multi-statement transaction. This is insufficient for atomic authenticate → read state → dequeue command and revoke → invalidate credential → cancel pending delivery operations.

### Proposed logical schema (not a migration)

| Relation | Proposed fields / purpose |
|---|---|
| devices | existing device identity and owner; add credential_digest BYTEA nullable and credential_version BIGINT only after schema approval |
| device_runtime | device_id primary/foreign key, state JSONB, state_rev BIGINT, market JSONB, market_rev BIGINT, telemetry JSONB, updated_at |
| device_commands | command_id UUID, device_id, sequence, payload JSONB, state, lease_until, attempts, expires_at, receipt/ack timestamps, result JSONB |
| audit | actor, action, target device/account, credential version, timestamp and request correlation ID; never store plaintext credentials |

All IDs, ownership relations, revision ranges, command state transitions, JSON types and queue limits require database constraints. No DDL or migration is included in this PR.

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

### Native PostgreSQL acceptance tests (NOT RUN)

- Concurrent enrollment attempts for one device: exactly one succeeds.
- Concurrent syncs: no command is consumed twice.
- Revoke commits before sync: old token is denied and queue remains untouched.
- Sync commits before revoke: response is authorized by the earlier transaction boundary.
- Rotation during long poll: old token is rejected after wakeup.
- Injected SQL failure before commit: state and command changes roll back.
- Connection loss during commit: treat outcome as unknown; query durable state before retrying.
- LISTEN registration race, duplicate notifications, listener reconnect and timeout.
- Two devices under one account and two accounts under one process: no cross-device or cross-tenant state leakage.
- Migration, backup and restore against the approved PostgreSQL version.
- Database TLS must use an explicit verified CA/hostname context and fail closed; do not assume pgwrap's current configuration provides it.

SQLite BEGIN IMMEDIATE tests are not evidence of PostgreSQL row-lock correctness or production scalability.

## 3. Command delivery and ACK compatibility proposal

### Current legacy behavior

The current v2 firmware reads cmd as a list of strings. The backend removes the selected command batch when the sync response transaction commits. The firmware has no command ID or delivery/execution receipt. This is at-most-once dequeue, not confirmed delivery, execution or exactly-once processing. A response lost after commit can lose a command.

### Future versioned envelope (design only)

Keep the old cmd string array unchanged for legacy firmware. A separately negotiated future protocol version could return a command envelope such as:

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

The reviewed firmware/tfx1/net.h defaults TLS_VERIFY to 0. httpBeginEx() calls setInsecure() for both the short-request and long-poll WiFiClientSecure instances when verification is disabled. otaRun() separately calls setInsecure() on its short client. No setCACert() call was found in the reviewed path. The backend URL can also use plaintext HTTP. configTime() is called on Wi-Fi connection, but the code does not wait for a trusted/plausible clock before beginning TLS requests.

Changing only TLS_VERIFY to 1 is insufficient without loading a trust anchor and establishing a usable clock.

### Proposed future firmware change

1. Keep the separate short and long TLS clients. Load the approved CA trust bundle into both using the API supported by the pinned ESP32 Arduino core 2.0.12. Apply the same verification policy to the OTA downloader.
2. Require TLS_VERIFY=1 in the release build and remove setInsecure() fallback paths. If CA loading, certificate validation or clock validation fails, fail closed and do not send a device credential.
3. Preserve hostname/SAN verification for the URL host. Disable automatic redirects or follow only an explicitly allowlisted same-origin HTTPS redirect. Reject HTTPS→HTTP downgrade and cross-authority redirects; never forward credentials to another host.
4. Bootstrap time before the first credential-bearing TLS request. Wait for SNTP to produce a plausible date later than the firmware build-time floor; persist a last-known-good epoch in NVS and do not move it backwards. SNTP is a clock bootstrap, not a server-authentication root. The pinned CA and hostname verification remain mandatory. If trustworthy time cannot be established, fail closed rather than bypassing certificate validity checks.
5. Use an overlapping CA rotation plan so old and new trust anchors coexist during firmware transition. Define expiry, renewal and recovery before shipping.
6. Treat HTTPS transport and firmware authenticity separately. OTA must verify the signed image/hash and anti-rollback policy in addition to TLS, and preserve the known-good application partition on failure.
7. Provision per-device credentials only after TLS is verified. Store them in the device's protected storage, support owner-authorized rotation/revocation, and never log them.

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
2. **Portal prerequisite:** fix session-current/revocation enforcement and account-status checks; add transactional device ownership checks to every Portal operation. This must be a separately reviewed production Portal PR.
3. **PostgreSQL prerequisite:** approve schema and connection-pool policy; implement owner→device lock order, transaction boundaries, audit and LISTEN wake-up design; execute native multi-connection tests and backup/restore.
4. **Firmware prerequisite:** separately implement secure credential provisioning, CA verification, trusted-time bootstrap, redirect policy and signed OTA; compile the pinned firmware and run certificate-negative tests on the target ESP32.
5. **Staging acceptance:** only after all gates pass, use a separate single-device staging environment with synthetic data and an explicit rollout/rollback approval. Production migration and deployment are separate decisions.

## 6. Explicit non-goals in this PR

- No production Portal code, session handling, binding endpoint or ownership query is changed.
- No production PostgreSQL schema, database, pool or migration is created or touched.
- No command ACK wire format or old-firmware protocol is changed.
- No firmware source, TLS setting, NVS credential or OTA code is changed.
- No production service, real device, deployment or customer data is used.
