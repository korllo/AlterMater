# Device runtime integration review

This review describes the independent [runtime](../backend/core/device_runtime.py)
and [loopback HTTP candidate](../backend/device_http_candidate.py), and the work
needed before connecting them to the existing server. It is not a production
migration, firmware change, or approved shared authentication contract.

The legacy source audit used commit
`22474273091972f1c0208b9ecfea33f50d3c4ce8`. The reviewed production routing,
database wrapper and firmware files have not been changed by this candidate.
See [candidate usage and boundaries](device-runtime-candidate.md) for operation
and verification commands.

## Evidence boundaries

| Evidence | What it establishes | What it does not establish |
|---|---|---|
| [Runtime tests](../tests/test_device_runtime.py) | Synthetic SQLite identity, revision, queue, rollback and cancellation behavior | Native PostgreSQL transaction behavior or production data migration |
| [HTTP tests](../tests/test_device_http.py) | Actual local TCP/HTTP requests to the independent candidate, including source-shaped legacy requests | Integration with `server.py`, authenticated enrollment, or firmware execution |
| [Host TLS tests](../tests/test_device_http_tls.py) | Host TLS and HTTP behavior under the test certificates and client configuration | ESP32 TLS behavior, secure device provisioning, OTA authenticity, or physical-device acceptance |
| Source review below | Existing code paths and implementation requirements | Successful deployment, firmware build, or hardware tests |

Tests use synthetic owners, devices and temporary data. Native PostgreSQL,
firmware compilation, firmware certificate validation and hardware operation
remain separate, unexecuted integration gates in this work.

## PostgreSQL: use explicit transaction ownership

The existing [application database](../backend/app_db.py) selects PostgreSQL with
`ALTERMATER_DB`, but caches one process-global `_LOCAL` connection in `db()`.
Its `ex()` helper commits each call. The [PostgreSQL wrapper](../backend/pgwrap.py)
sets `autocommit=False` and holds a global lock around individual execute,
commit and rollback calls. That lock does not cover an application's complete
authorization/read/update transaction. Reusing this abstraction for the runtime
would allow separate request threads to interleave statements or commit each
other's pending work. Its SQLite SQL translation also does not implement a
native runtime transaction model.

The [pg8000 maintainer documentation](https://pypi.org/project/pg8000/1.31.2/)
describes thread safety as sharing the module, not connections. The cited version
is a documentation reference, not a claim about the installed production driver
version. Pin and verify the selected driver and PostgreSQL version during native
integration.

Required design before adding production schema or routes:

1. Give each operation exclusive use of a connection and a short transaction.
   Roll back on failure and reliably release the connection. Do not call the
   existing per-statement commit helper within a multi-step runtime operation.
2. Use one canonical device authorization/runtime row as the lock target.
   Acquire it with native parameterized `SELECT ... FOR UPDATE`, then verify
   current owner, credential and revocation state. Enqueue, sync/dequeue,
   rotation, revocation and eventual ownership transfer must use the same lock
   ordering. If authorization and runtime records are separate, lock them in a
   fixed order in the same transaction.
3. Read state and remove only the selected FIFO command batch in that transaction.
   Serialize and enforce the response budget before committing removal. Ensure
   owner/device relationships, ID widths, revision constraints and JSON types
   are enforced by the approved schema. These are design requirements, not a
   migration supplied by this PR.
4. Keep database connections and row locks out of the long-poll sleep. After a
   wakeup or timeout, open a fresh transaction and authenticate again before
   exposing data or consuming a command. A revocation transaction committed
   first must prevent the later operation. A response whose authorized
   transaction committed first cannot be recalled by later revocation.
5. Bound connection, statement and lock waits. Retry complete transactions only
   where their failure semantics permit it; do not assume that a connection
   failure during commit proves rollback. A consumed response lost on the network
   is not a reason to automatically replay a device command.

[PostgreSQL row-lock documentation](https://www.postgresql.org/docs/18/explicit-locking.html)
describes conflicting row operations waiting for transaction completion and
the need for consistent lock ordering. This is the concurrency primitive to
validate with independent native database connections; the candidate's SQLite
`BEGIN IMMEDIATE` serializes writers database-wide and is not evidence for
PostgreSQL behavior or scalability.

### Notifications are wakeup hints

For native long polling, commit `LISTEN` first, inspect current state in a new
transaction, and then use notifications to trigger another state check. This
ordering handles the initial registration race documented for
[LISTEN](https://www.postgresql.org/docs/18/sql-listen.html).

Never use a notification as a credential decision, a durable command, or the
only record that state changed. Recheck persisted revisions and authorization
after reconnects, timeouts and notifications. Keep notification transactions
short: [NOTIFY](https://www.postgresql.org/docs/18/sql-notify.html) delivery occurs
after commit and can coalesce duplicate notifications. Notifications are visible
to database users, so their payloads must not contain tokens or private device
state.

Native acceptance must include concurrent enqueue/dequeue, revoke-versus-sync in
both transaction orders, rotation during a wait, rollback after an injected
failure, unknown commit outcome, listener reconnect/registration races, and
independent progress for different devices. Approved migration, backup and
restore tests are also required. None is replaced by SQLite or mocked SQL tests.

### Database transport

`pgwrap.cfg()` does not supply an explicit SSL context or timeout. The cited
pg8000 documentation permits plaintext fallback with its default `ssl_context`,
and describes `ssl_context=True` as using minimum checks. For TCP database access,
select an explicit verified SSL context with an approved CA and hostname checking;
fail when TLS or identity verification fails. Do not copy examples that disable
`check_hostname` or set `CERT_NONE`. Local Unix-socket policy, when applicable,
requires a separately documented deployment decision.

## Legacy request and payload compatibility

The source of truth for existing requests is
[firmware/tfx1/net.h](../firmware/tfx1/net.h), with event callers in
[tfx1.ino](../firmware/tfx1/tfx1.ino). The
[protocol document](protocol-v2.md) describes the separate sync and market
channels; neither channel should inherit another device's state.

| Legacy behavior | Candidate handling and remaining limit |
|---|---|
| Sync/wait sends `mac`, `fw`, `rev`, `page`, rendering diagnostics and RSSI; wait also sends `t` | Source-shaped metadata is accepted but ignored for identity and telemetry. The candidate's mandatory authentication headers are new and remain an unapproved integration proposal. |
| Market sends `rev` without a MAC or credential | The candidate selects the device through authentication. Market state/revision stays independent and never consumes commands. |
| `applySyncBody()` reads `face` and `time_format` before checking `changed` | Sync and wait include these even when unchanged. Uninitialized display values default to `flip` and `24h`. Tests exercise non-default values across unchanged polls. |
| `page_change` reports a selected page | Only the authenticated device's page changes. No event consumes commands. |
| `boot`, `face_change`, `ota_ok` and numeric `ota_fail_...` events are informational | Known forms are acknowledged without generic state writes or queue consumption. An event acknowledgment does not establish OTA success. |
| `/device/heartbeat` exists in the old backend | No such network call was found in this firmware. Its `heartbeatTask` is a local software watchdog. Candidate heartbeat tests cover the backend endpoint, not an observed firmware request. |

Unmodified firmware has no device credential on these requests. It must therefore
be rejected by the authenticated candidate. Compatibility with request and JSON
shapes is not compatibility with unauthenticated deployment. Until firmware can
authenticate safely, use only a separate, access-controlled single-device test
environment with synthetic data; do not enable an unsigned bypass on a shared
instance or infer identity from a MAC.

The runtime still returns a **partial** payload. Apart from the safe display
defaults above, new devices start with empty state. Complete per-device defaults,
schema/type validation, `local`/calendar/i18n payload construction, timer/alarm
evaluation, weather/market workers and subscriptions remain integration work.
Never seed a new device from another device's live state. Device enrollment,
owner portal controls, ownership transfer and role enforcement are not exposed
by this HTTP harness.

The firmware allocates 6144 bytes for its sync JSON document and 8192 bytes for
market. The candidate's 4096-byte UTF-8 response budget is a conservative wire
limit; it does not prove the parser's memory allocation is sufficient. Validate
the actual ArduinoJson parser, strings, nesting, payload limits and rendering on
the pinned firmware build before claiming device compatibility.

Commands are removed atomically as bounded FIFO batches; remaining commands make
subsequent same-revision sync/wait polls report a change. If state or the first
command cannot fit the response budget, the request fails without dequeuing it.
This is **at-most-once dequeue**, not confirmed delivery, execution, or exactly-once
behavior. A successful database commit followed by a lost HTTP response can lose
the command from the device's perspective. A future receipt/retry protocol
requires a coordinated contract change.

## TLS: verify every device transport path

The reviewed `net.h` defaults `TLS_VERIFY` to zero and calls `setInsecure()` in
both ordinary/long-poll setup and the separate OTA downloader. Non-HTTPS backend
URLs can take the plaintext HTTP path. There is no actual CA-loading call in this
firmware, so changing only the macro does not establish verified HTTPS.

[Build documentation](build.md) identifies ESP32 Arduino core 2.0.12. Its pinned
upstream [WiFiClientSecure implementation](https://github.com/espressif/arduino-esp32/blob/2.0.12/libraries/WiFiClientSecure/src/WiFiClientSecure.cpp)
clears insecure mode when a CA is configured. Its
[TLS implementation](https://github.com/espressif/arduino-esp32/blob/2.0.12/libraries/WiFiClientSecure/src/ssl_client.cpp)
uses required verification with CA material, sets the peer hostname and checks
verification results. The
[ESP-TLS guide](https://docs.espressif.com/projects/esp-idf/en/v4.4.5/esp32s3/api-reference/protocols/esp_tls.html)
also describes trust configuration and the risks of skipped verification.
Verify these APIs against the actual selected build rather than assuming newer
library examples apply unchanged.

Before adding credentials to firmware:

- Configure approved CA trust or an explicitly managed bundle for short requests,
  long polling and OTA. Preserve separate long/short clients for concurrency.
  Define CA renewal and recovery; do not fall back to insecure mode after errors.
- Require HTTPS before sending credentials. Preserve hostname/SAN validation and
  reject HTTP downgrade or cross-authority redirects that could forward a token.
- Resolve time bootstrap. Current firmware learns time from `server_time` in a
  sync response; verified TLS may need usable time before that first response.
  An approved clock/bootstrap strategy must not disable certificate checks or
  send credentials first to an unverified endpoint.
- Apply bounded handshake/read/reconnect behavior without weakening verification.
  TLS transport authentication does not replace device authentication, and HTTPS
  alone does not establish firmware image authenticity. Signed firmware and OTA
  rollback policy require independent validation.
- Replace embedded default network credentials through an approved provisioning
  change. Record their source location and risk only; never copy their values to
  tests, reports or logs. Credential rotation is a separate authorized operation.

| TLS acceptance case | Required result |
|---|---|
| Approved CA, correct host, valid dates | Connection and authenticated request succeed |
| Unknown CA, wrong host, expired or not-yet-valid certificate | Fail before application credentials are sent |
| Missing/invalid trust material or unusable bootstrap time | Fail closed under the approved recovery policy |
| HTTP downgrade or redirect to another authority | No automatic credential forwarding or insecure retry |
| Approved certificate/CA renewal | Tested recovery without disabling verification |
| Short request, long poll and OTA | Equivalent trust policy on each path |
| TLS errors, malformed requests and retries | No credential contents in logs or error responses |

Host TLS tests provide useful negative-path evidence for the local candidate.
The same matrix must still be exercised using the actual ESP32 build and device.

## Integration decisions still required

Freeze the identity/enrollment/rotation contract and ownership rules before
changing shared routes. Approve native PostgreSQL schema and migration separately.
Implement complete per-device payloads and worker isolation, then verify portal
controls, load limits, durable recovery, certificate bootstrap and the actual
firmware parser. Production rollout and physical-device acceptance remain
separate decisions; this review does not authorize either.
