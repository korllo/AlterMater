# Independent device HTTP verification — 2026-12-07

**Result: 60 local tests passed, 0 failures, 0 errors, 0 skipped.** The candidate
now has real loopback HTTP/TLS coverage. Production HTTP/portal integration,
native PostgreSQL, firmware compilation/parser validation and physical-device
testing remain **NOT_RUN**.

This report covers changes built on PR parent
`22474273091972f1c0208b9ecfea33f50d3c4ce8`; the unchanged main baseline is
`e570a83792167396786c9c7413b7fe1fbb7b4290`. The exact tested source/test Git blob
IDs and SHA-256 hashes are in [machine-readable evidence](device-http-evidence.json).
The commit containing this report identifies the published source snapshot; the
PR conversation records subsequent CI receipts without editing shared workflows.

## Execution record

Recorded at **2026-12-07 14:34:49 Asia/Shanghai (UTC+08:00)** in a complete local
clone of the PR branch. Environment: Linux x86_64, Python **3.12.16**, SQLite
**3.53.1**, OpenSSL **3.5.9**. All credentials, owners, devices, payloads and
certificates were generated for local tests. No real customer or production data
was used.

| Command/check | Actual result |
|---|---|
| `python -m unittest discover -s tests -v` | 60/60 PASS, 0 skipped, exit 0 |
| `python -m compileall -q backend/core/device_runtime.py backend/device_http_candidate.py tests` | PASS, exit 0 |
| `git diff --check` | PASS, exit 0 |
| Diff against the parent for production server, app_db/pgwrap, firmware, workflows, deployment and protocol document | Unchanged, exit 0 |

The complete unittest output is [device-http-tests.txt](device-http-tests.txt).
These are the current aggregate counts; do not add earlier runs or the previous
12-test baseline to this total. The unchanged GitHub workflow performs backend
compile/import smoke and shell checks. It does **not** run these 60 tests.

| Suite | Count | What actually ran |
|---|---:|---|
| `test_device_runtime.py` | 19 | Temporary SQLite operations, concurrent connections, rollback/cancellation and persistence checks |
| `test_device_http.py` | 32 | Actual TCP/HTTP requests through the isolated threaded loopback server |
| `test_device_http_tls.py` | 9 | Actual host TLS handshakes with ephemeral OpenSSL CA/leaf certificates, followed by HTTP where trusted |

## Acceptance evidence

| Requirement | Evidence and observed behavior |
|---|---|
| Account/device isolation | Two owners and three devices, including two devices belonging to one owner; each state, market, revision and queue remains separate. Wrong-device credentials are rejected. |
| Authentication | Missing, malformed, duplicated, invalid, revoked and unknown-device credentials receive the same 401. URL credentials and request identity overrides do not authorize a request. |
| Revocation and rotation | Revoking a device rejects all covered reads, page/informational events and heartbeat. A waiting request using an old credential receives 401 after revoke/rotate; another device remains unaffected. |
| Long polling | Same-revision timeout returns an authenticated unchanged response. A committed update through another runtime instance wakes the correct device. Other-device updates, heartbeat and market-only changes do not complete it as changed sync. |
| Wait resource controls | Auth happens before wait admission; global and per-device caps return 429. Shutdown cancels admitted waits. Slow header bytes cannot evade the absolute read deadline. |
| Command ownership and consumption | Market, heartbeat and events never remove commands. Same-revision sync/wait consumes pending commands. Concurrent sync and wait requests consume a queued command once. |
| Queue size and persistence | Large legal queues drain as bounded FIFO batches across same-revision responses. Oversized state/market is rejected; sync size failure retains commands. Reopening the DB and restarting the test HTTP server does not replay consumed commands. |
| Transaction failure | An injected exception after dequeue SQL but before commit rolls the transaction back and preserves the command. Deliberately discarding a committed response does not replay it on retry. |
| Cancellation with a blocked DB lock | A second SQLite writer holds the transaction lock; cancellation before release causes the waiter to raise `WaitCancelled` without removing its newly committed command. |
| Legacy-shaped requests | Existing sync/wait query metadata and event bodies work when test authentication is added. MAC/rendering metadata never selects or updates another device. Non-default `face` and `time_format` survive unchanged sync/wait responses. |
| Request validation | Invalid JSON/types/RSSI/events, duplicate JSON keys, malformed revisions/timeouts, oversized bodies, wrong content type, conflicting framing and wrong routes/methods are rejected without state mutation. |
| TLS validation | Correct CA/host/dates succeeds but still requires a device credential. Unknown CA, wrong hostname, expired and future certificates fail with the expected verification category and retain queued commands. Missing trust material fails closed. |
| TLS lifecycle | Plain HTTP on the TLS listener fails. One incomplete handshake does not block another client. HTTPS long polling reauthenticates after revocation. |

During development, the cancellation regression first failed against the version
that checked cancellation only before entering `sync()`. Moving the check inside
the transaction, after lock acquisition and before dequeue, made it pass. A
bounded-queue regression also first failed while the whole queue was required to
fit one response; FIFO batch selection fixed it. These observations concern
intermediate candidate code, not a deployed production service.

## Interpretation and limits

- **Source-shaped compatibility is partial.** Unmodified firmware sends no
  device credential and is rejected. Tests do not run ArduinoJson, compile the
  firmware, or prove its 6144/8192-byte JSON document capacity. New devices still
  need complete per-device defaults and local time/calendar/i18n; runtime workers,
  timers/alarms, subscriptions and portal controls remain separate integration work.
- **Commands are at-most-once dequeue.** Response loss after commit can lose a
  command from the device's perspective. No execution receipt exists. If state
  plus the first queued command cannot fit the wire budget, the queue stays intact
  but cannot progress until the producer/runtime data is corrected. Concurrent
  response arrival order is not guaranteed by FIFO database removal.
- **Revocation has a transaction boundary.** A revocation committed first wins;
  already committed responses cannot be recalled. SQLite's 10-second lock timeout
  can extend an HTTP wait past its requested `t`. Production cancellation, pool
  limits and latency need native storage/load validation.
- **Shutdown is scoped.** Admitted waits are cancelled. Accepted read-phase
  connections expire under their deadline; daemon workers are not synchronously
  joined by `server_close()`. The harness is restricted to IPv4 loopback and is
  not a production HTTP server or reverse-proxy deployment.
- **Host TLS is host evidence.** No ESP32 CA configuration, device clock bootstrap,
  redirect policy, OTA validation or firmware transport has been changed or tested.
  Temporary TLS private keys and certificates are deleted with the fixtures and
  are not included in the repository.
- **PostgreSQL is reviewed, not implemented/tested.** The current global connection
  and per-statement commit wrapper cannot simply replace the runtime transaction.
  Native connection ownership, common device-row locking, post-wait reauthentication,
  notification races, migration and database TLS requirements are documented in
  the [integration review](../device-runtime-integration.md).

## Changed scope and rollback

The implementation changes are confined to the isolated runtime, new HTTP harness,
their three test modules, candidate/integration documentation and these evidence
files. Existing `server.py`, `app_db.py`, `pgwrap.py`, shared protocol, firmware,
workflows and deployment files are unchanged.

Leave the candidate unconnected or revert its branch commits to withdraw it. No
production migration, merge, deployment, device operation or firmware flash was
performed. Integration requires coordinated interface/schema review and separate
native database and hardware evidence.
