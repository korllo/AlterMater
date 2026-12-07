# Device-scoped runtime and independent HTTP candidate

This supplies an isolated SQLite runtime and a separately constructed loopback HTTP server. It is not connected to `server.py`, `app_db`, the owner portal, firmware or production routes. The authentication headers described below are candidate test choices, pending coordinated integration. Existing shared interfaces and deployment configuration are untouched.

## Boundaries

- `DeviceRuntime(path)` uses a separate SQLite file in a private local directory. Never point it at a production database. PostgreSQL integration is not implemented.
- `provision(owner_id, device_id)` is a trusted server-side enrollment primitive only; it assumes verified ownership and returns a random device credential once. It is not an HTTP endpoint or a replacement for the current binding flow. Owner IDs must come from authenticated sessions, not request parameters. MAC addresses are not credentials.
- Device operations check the credential against the exact device row in the same transaction as each read/write. Only a SHA-256 digest of the 256-bit random credential is stored. Rotation replaces the digest; revocation removes it and discards pending commands. Reassignment of a device to another owner is deliberately not supported.
- State and market revisions are independent. Only sync/wait consumes queued commands, even at an equal revision. Queue consumption is atomic across local connections and persistent. This preserves legacy at-most-once dequeue semantics: a lost response may lose a command; there is no execution receipt or exactly-once delivery guarantee.
- The candidate exposes a partial sync/market-shaped payload, not a complete legacy payload. Initial state is empty except for safe display defaults in responses; an authorized caller must initialize other per-device defaults. Top-level patch values are replaced, not recursively merged. Full schema validation, local time/calendar/i18n, scheduler, weather/market workers, telemetry retention and production HTTP/portal integration are not implemented. Never seed a new device from another device's live state.

## Independent HTTP construction

`make_server(runtime, address=("127.0.0.1", 0))` in `backend/device_http_candidate.py` constructs a server without starting it. Tests call `serve_forever()` in their own thread, then `shutdown()` and `server_close()`. Only literal IPv4 loopback addresses are allowed. An optional server `SSLContext` enables host TLS tests. Plain HTTP is for local synthetic testing only. There is no CLI auto-start, external listener, administrative endpoint or unauthenticated legacy mode. Do not expose or proxy this harness publicly; [Python's HTTP server](https://docs.python.org/3.12/library/http.server.html) is a test facility.

Every supported request requires exactly one of each header:

```text
Authorization: Bearer <device credential>
X-Device-ID: <positive decimal device ID>
```

The ID is a selector, and the credential must match that exact row. Missing, malformed, duplicate, wrong-device, unknown-device and revoked credentials receive the same 401 error. URL credentials and query/body identity overrides are unsupported. Responses use `no-store`; the harness does not log raw URLs or authentication headers. Administrative primitives remain trusted in-process operations only.

All suffixes below use `/api/v1/device/` on the independent server:

| Method and suffix | Input | Behavior |
|---|---|---|
| GET `sync` | Optional `rev` | Authenticated device state and a bounded command batch |
| GET `wait` | Optional `rev`, `t` (0–28 seconds, default 25) | Sync response after change, command arrival or timeout; reauthenticates on every check |
| GET `market` | Optional `rev` | Independent market revision/payload, no command consumption |
| POST `event` | JSON `type`, `page`; optional `mac` | `page_change` updates only this device; known informational events are acknowledged without writes |
| POST `heartbeat` | JSON integer `rssi` in −127…0; optional `mac` | Updates only this device's telemetry without advancing sync revision |

Sync/wait accepts legacy `mac`, `fw`, `page`, `heap`, `rc`, `rp`, `rd`, `sd`, `ra` and `rssi` query fields as inert metadata. These do not authorize, select or update a device. Informational events `boot`, `face_change`, `ota_ok` and `ota_fail_` followed by one to three digits are acknowledged without state writes or persistent audit logging. An acknowledgment is not evidence that an OTA or hardware action occurred.

Revisions accept integers from −1 through the signed 64-bit maximum. Duplicate/unknown query fields, non-finite durations, duplicate JSON keys, non-object JSON, unsupported events, invalid RSSI and ambiguous Content-Length/Transfer-Encoding are rejected. POST requires JSON content type and Content-Length; the body limit is 4096 bytes.

## Long polling, cancellation and queue semantics

Waiting uses short transactions separated by a bounded polling interval (default 50 ms). No connection or database lock is held during sleep. Persisted changes from independent runtime instances are visible without a process-local notification registry. This favors simple verification over production-scale efficiency: every poll currently acquires SQLite's database-wide write lock.

Authentication, state selection, response encoding and command removal share a transaction. Revocation/rotation committed first prevents a later operation using the old credential. Cancellation is checked after acquiring the transaction lock and before dequeue, including when blocked on another SQLite writer. An operation already committed before revocation or shutdown cannot be recalled.

The HTTP response budget is 4096 UTF-8 bytes. Commands are removed as the largest FIFO prefix that fits; remaining commands force `changed=true` on a same-revision poll. If state or the first command cannot fit, the request returns 503 and retains the queue. Queue limits remain 64 entries of at most 1024 characters each. Producers must keep state and individual commands within the wire budget; there is no dead-letter/edit endpoint. Concurrent responses may arrive out of dequeue order. A commit followed by a lost response can lose a command from the device's perspective; a retry does not replay it. Rollback before commit retains commands.

The server allows 32 active connection workers and, by default, 8 active waits with at most 2 per device. Wait admission occurs after authentication and returns 429 at capacity. Headers/body have an absolute read deadline (default 3 seconds) as well as socket inactivity timeouts, so a slow byte stream cannot extend the read phase indefinitely. The deadline ends before long polling. TLS handshakes run in workers and do not block the accept loop. Shutdown cancels active waits; already accepted read-phase connections finish or expire under their deadline rather than being synchronously joined by `server_close()`. SQLite lock acquisition can take up to its 10-second busy timeout, so the poll interval and `t` are not hard end-to-end latency guarantees under contention. These limits are not production load-test evidence.

## Verification

From the repository root:

```sh
python -m unittest discover -s tests -v
python -m compileall -q backend/core/device_runtime.py backend/device_http_candidate.py tests
```

Use Python 3.12 or newer. TLS tests require the `openssl` executable and generate ephemeral local certificates; if it is absent, they report explicit skips. Check the summary before claiming TLS coverage. Tests use temporary databases, synthetic identities, and actual loopback TCP/HTTP or TLS sockets. Reopening a database and restarting the test HTTP server is persistence evidence, not a physical-device reboot test. The existing GitHub workflow does not execute these unittest cases. See the [verification report](verification/device-http-candidate.md) for actual results and [integration review](device-runtime-integration.md) for source findings and required PostgreSQL/TLS work.

## Integration and rollback gates

1. Before production integration, freeze authenticated enrollment, binding proof, owner/device lookup, rotation/revocation and ownership transfer. Check all reads/writes, including staff scopes and OTA. The candidate's headers do not approve a shared protocol change.
2. Keep sync/market separate. The legacy parser reads `face`/`time_format` before `changed`, so unchanged sync/wait responses preserve them with `flip`/`24h` defaults. Source-shaped fixtures do not execute ArduinoJson or firmware. The wire budget does not prove JSON heap capacity. Unmodified firmware has no credential and receives 401; any legacy experiment remains a separate access-controlled single-device environment with synthetic data.
3. Require verified HTTPS with an explicit trusted CA or managed certificate bundle, hostname checks, no insecure fallback and trustworthy time before credentials are sent. Apply equivalent checks to short requests, long polling and OTA. Test expired, untrusted and wrong-host certificates and redirect handling; use signed firmware verification as a separate OTA gate. Replace embedded default network credentials with explicit provisioning; do not log or copy their values. Any credential rotation requires owner approval.
4. Implement and test PostgreSQL transactions and migration separately, including concurrent enrollment, revoke-versus-sync and backup/restore. Validate all portal roles, data scopes, rate limits and live HTTP compatibility before rollout. Hardware build and real device verification are separate gates.
5. Rollback means leaving the candidate unconnected or reverting its isolated branch changes. No deployed schema, service, firmware or main branch is changed by these tests; no production migration or rollback is performed.
