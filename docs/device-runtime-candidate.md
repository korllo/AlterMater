# AlterMater device runtime candidate

For the **1.54-inch TF-X1**, see the [display status preview](verification/tfx1-display.md).
It runs the v0.4.16 backend in a temporary checkout with its existing customer and
merchant sessions, page controls, factory key authentication, sync and ACK paths.
It is independent of the older SQLite harness below.

**Status: isolated candidate only.** This runtime and its loopback HTTP harness are not connected to production server.py, app_db.py, the owner Portal, PostgreSQL, firmware or deployed devices. The HTTP authentication headers remain a proposed test contract, not an approved shared interface.

The [integration review](device-runtime-integration.md) covers TF-X1 v0.4.16 at `a48d5f844b4e0a2b250a3335f97845d34f494b46`. The candidate fixtures still target the earlier `e570a83792167396786c9c7413b7fe1fbb7b4290` request and payload shape.

## 1. SQLite storage security

The candidate requires POSIX ownership checks and O_NOFOLLOW. It fails closed on platforms that cannot provide those checks.

Before opening SQLite, the runtime verifies:

| Object | Required owner | Required mode | Other checks |
|---|---|---:|---|
| Dedicated parent directory | Effective service UID | 0700 | Real directory, no symlink path component |
| Database file | Effective service UID | 0600 | Regular file, no symlink, link count 1 |
| -wal | Effective service UID | 0600 | Regular file, no symlink, link count 1 |
| -shm | Effective service UID | 0600 | Regular file, no symlink, link count 1 |
| -journal, if present | Effective service UID | 0600 | Regular file, no symlink, link count 1 |

The parent directory must already exist and be private. Example for a dedicated candidate service account:

    install -d -m 0700 -o altermater-candidate -g altermater-candidate /var/lib/altermater-candidate
    # Configure the candidate test runtime to use /var/lib/altermater-candidate/runtime.sqlite3

SQLite is required to use WAL and FULL synchronous mode. Every operation opens its own short-lived connection, starts a transaction, checks the DB and sidecar paths while the connection is active, and checks again before releasing the transaction.

Existing files are never silently chmod'ed or repaired. An unsafe mode, owner, hard link, symlink, non-regular file or unsafe parent causes a PermissionError before application data is read or written. The candidate does not clean up WAL/SHM files manually. A valid existing candidate database is backfilled with missing default state and market fields inside a transaction. When state or market defaults are added, the corresponding revision is incremented so a client holding the previous revision receives the completed payload on its next poll; malformed or out-of-schema persisted content fails closed for inspection.

These checks protect against other local UIDs and unsafe path substitution. They are not a defence against a malicious process running as the same service UID or a compromised host.

## 2. Per-device state Schema and limits

Each enrolled device gets its own row and complete initial state. State and market data are not process-global and are not selected by MAC address.

| Domain | Schema / limit |
|---|---|
| Top-level state | Exact allowlist: locale, time_format, face, location, agent, pages, settings, weather, todos, timers, alarms, alarm, alert, chime, market_range |
| Locale / display | zh-CN or en-US; 12h or 24h; face in flip, analog, rings, minimal, modular, pixel |
| Location | Explicit city/region/country, timezone ID, UTC offset −12h…+14h, latitude −90…90, longitude −180…180 |
| Agent | Known state enum; title ≤120 chars, detail ≤240, slot ≤64, elapsed 0…86400 |
| Pages | Known page IDs; rotation ≤7 entries; interval 5…3600 seconds |
| Settings | Brightness/volume 0…100; booleans are not accepted as integers; color scheme us/cn |
| Weather | Temperature/high/low −90…130; humidity 0…100; AQI 0…1000; bounded city/text/source fields |
| Todos | At most 4, text ≤80 chars; each item has text and boolean done |
| Timers | At most 4; total 1…86400 seconds; remaining 0…86400; bounded label and optional finite start time |
| Alarm schedules | At most 16; strict HH:MM, unique weekdays 0…6, boolean enabled, label ≤48 |
| Market | At most 3 symbols; at most 60 numeric series points per symbol; known fields and market-session enums |
| Generic JSON | Depth ≤8, strings ≤512, object fields ≤64, array elements ≤64, signed 64-bit integers, finite floats only |
| Serialized state | ≤3072 UTF-8 bytes; sync admission probe without commands ≤3584 bytes on new or changed state |
| Serialized market | ≤3072 UTF-8 bytes |
| HTTP wire | Sync/market response ≤4096 bytes; request body ≤4096 bytes |
| Command queue | Up to 64 pending and held entries combined per device. Each new command must fit both the 1024-character limit and the current sync response budget. |

Unknown fields, malformed nested objects, oversized strings/arrays, NaN, Infinity, invalid ranges and boolean-as-integer values are rejected before commit. Nested object patches merge into the device's current object; arrays replace the corresponding array. This avoids a brightness-only patch deleting the other settings.

Enum fields require strings before membership checks. Arrays/objects in locale, face, page selection/rotation, agent state or market range raise `ValueError`, without changing revisions, state or pending commands. Invalid provisioning does not enroll a partial device.

The runtime validates the complete state on write, reopen and sync. It checks the 3584-byte reserve when writing new or changed state, including upgrades. Time and calendar fields can grow after admission. An unchanged row remains readable and sync measures the actual response before dequeue. Enqueue measures the command together with the current snapshot using the same 4096-byte JSON limit as the HTTP adapter. A rejected enqueue leaves the queue and revision intact.

### Oversized commands already in the queue

An older candidate could accept a multibyte command that never fit. A later state update may also make a previously valid command too large. On the standard 4096-byte sync or wait path, the runtime checks that the snapshot alone fits, then checks each head against an empty batch. It moves individually oversized heads into the device's SQLite `held_commands` table and sends the next FIFO batch. A command that only overflows a partially filled batch waits for the next poll. A poll with only oversized heads returns the current state and an empty `cmd` list. A subsequent same-revision poll can return `changed=false`.

Holding and dequeue share the authenticated transaction. A failed write or cancelled poll rolls back both. A custom smaller response budget cannot move an entry into holding. The trusted in-process `read_owner` result lists held IDs and command text. An owner can review and retrieve one entry with `take_held_command(owner_id, device_id, hold_id)`. This removes it once. Any new issuance goes through normal enqueue validation. Held commands never replay automatically, appear on the device wire or survive revocation. When all 64 slots are occupied, an owner must resolve holds or allow active commands to drain before enqueueing more.

## 3. Complete legacy firmware initialization

Trusted in-process provisioning accepts optional locale and location overrides. Every device starts from independent defaults:

- locale zh-CN, 24-hour time, flip face;
- device-owned location/timezone, agent idle, clock page and page rotation;
- brightness 60, volume 50, US market colors;
- empty weather, todos, timers, alarm schedules, active alarm and alert;
- hourly chime disabled, volume 60;
- market range 1D and an empty market snapshot.

A changed sync response now includes the full legacy field set: rev, changed, server_time, local, locale, time_format, face, location, agent, pages, settings, weather, todos, timers, market_rev, market_range, alarm, alert, chime, cmd, i18n and calendar.

The local date/time is calculated from that device's own UTC offset. The calendar is Monday-first and generated for the device-local month. The i18n payload is generated from the existing pure i18n table for the selected device locale. The unchanged-revision response still includes face and time_format because the existing firmware parser reads those before checking changed=false.

Alarm schedules are stored per device for future scheduler integration; the current legacy wire payload contains the active alarm object, not the entire schedule. The firmware consumes the last timer in the timers list. These semantics match the existing parser; no firmware source was changed.

The separate market channel starts with range 1D, updated 0, ok 0, failed 0 and symbols []. Its revision remains independent from the sync revision. Tests cover same-owner multi-device isolation for locale, timezone, calendar, timers, alarms, weather, alert and market data.

**Worker boundary:** this candidate stores state and market snapshots per device, and concurrent test writers update only the selected device row. It does not implement production weather/market fetch workers, alarm scheduling, timer workers or external subscriptions. Any future worker must be keyed by device_id and must update only that device's state; no global last-device snapshot may be reused.

## 4. Independent HTTP harness

The separate server in backend/device_http_candidate.py remains IPv4-loopback-only and offers sync, wait, market, event and heartbeat. Every request requires exactly one Authorization Bearer credential and one X-Device-ID. MAC/fw/rendering diagnostics are inert legacy metadata and never select a device. Optional POST `mac` metadata must be a string of at most 64 characters; it is never an identity selector. JSON exponent overflow (such as `1e309`) is rejected as well as literal NaN/Infinity. No enrollment, Portal, owner-management or public listener is exposed.

An unsafe storage permission detected during admission or a wait returns a fixed `503` / `storage unavailable` response. Paths and exception details are not included in the response or emitted through the request handler's traceback. Device `AccessDenied` remains `401`; it is not converted to a storage failure. A failed wait releases its slot. The server never repairs file modes; an operator must restore the private permissions before subsequent requests can succeed.

Long polling holds no database lock while sleeping. Every wake/timeout reauthenticates in a fresh transaction. Revocation committed first prevents a later operation with the old token. Commands remain legacy at-most-once dequeue: a lost response after commit can lose a command from the device's perspective; no delivery or execution receipt exists.

## 5. Verification and boundaries

The [2026-12-12 Linux verification](verification/device-queue-linux.md) covers the 90-test parent, the new queue regressions, native file modes and the separate v0.4.16 checks. Earlier [89-test evidence](verification/device-http-candidate.md) is retained for the preceding revision.

The [native PostgreSQL checks and combined-source rehearsal](verification/device-postgres-review.md) use a disposable test schema. The SQLite runtime has no PostgreSQL adapter. Production Portal binding, routes, external workers, firmware compilation, ArduinoJson, ESP32 TLS, OTA, hardware and deployment remain open. Keep the candidate disconnected until the shared identity, protocol and schema contracts are approved.
