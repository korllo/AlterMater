# TF-X1 display status preview

See the [browser rehearsal](tfx1-web.md) for the customer and merchant views.
The HTTP test below only loads the backend projection. The browser test also
applies a small client patch inside the temporary export.

2026-12-12 · [TF-X1 v0.4.16](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/firmware/tfx1/tfx1.ino#L3) · 1.54-inch ST7789, 240 × 240

When a customer switches from Clock to Agent, the server can save the setting
before the display receives it. The display can then acknowledge the command
while its last reported drawing is still Clock. This preview lets the customer
and merchant distinguish these events using the existing backend.

## Reproduce locally

Run from a full clone of this branch containing the pinned main commit
`a48d5f844b4e0a2b250a3335f97845d34f494b46`. Use a temporary directory that supports hard links
for factory key registration.

```sh
python docs/verification/verify-device-evidence.py
python -I -B -X utf8 tests/tfx1/check_display.py
```

The runner exports the backend and [account tests](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/tools/test_accounts.py)
from that commit with Git. It clears inherited application settings, uses
disposable SQLite and state directories, restricts HTTP to loopback and creates
synthetic accounts, factory keys and device requests. Only the temporary
process installs the [preview handler](../../backend/tfx1_display_candidate.py).
Exiting discards the handler and test data. The normal server and web pages
remain unchanged. No firmware, physical panel or deployed service was tested.

Two consecutive Windows runs passed **31/31** each, with no skips.
The 21 upstream account tests run alongside [10 display scenarios](../../tests/tfx1/check_display.py).
For a negative control, append `--baseline` to the second command. The original
21 tests pass and the 10 new methods fail because the upstream response lacks
`display_status` (16 failures counting subtests).
The [record](tfx1-display-evidence.json) contains source IDs, test names,
timings and the four observed responses. The verifier checks the pinned backend
tree, account tests and candidate source files. It does not execute the tests.

## What a control session can read

Both the [customer Portal](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/backend/web/portal/portal.js#L130)
and [merchant console](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/backend/web/admin/admin.js#L667)
read `GET /api/v1/admin/state?mac=…`. In the preview, only an authorized,
successful [state response](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/backend/server.py#L936-L975)
for a selected TF-X1 outside demo mode gains a read-only `display_status`
object. It contains the five fields below. The phase column labels the test
step and is absent from the response.

| Test step | target_page | reported_page | rendered_page | sync | screen |
|---|---|---|---|---|---|
| saved | agent | clock | clock | pending | different |
| offered | agent | clock | clock | pending | different |
| acknowledged | agent | agent | clock | current | different |
| render_report | agent | agent | agent | current | matches |

The test pairs with a four-letter code, renames the device, sets the rings face,
brightness 38 and night mode, and checks the returned device payload. It then
orders Clock, Agent and Weather, selects Agent, receives `PAGE:agent` on
`device/wait`, retries on `device/sync` with the same command ID and sends an
ACK with the new revision. Only the subsequent render report produces
`matches`. This is firmware telemetry. It cannot verify physical pixels,
backlight intensity or whether a person saw the page.

- **Configuration.** Compare the [device input revision](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/backend/server.py#L636-L704)
  with the saved revision. An older revision yields `pending` and an equal
  revision yields `current`. Offering a newer revision or receiving a command
  ACK alone cannot establish this. Invalid or missing evidence yields `unknown`.
- **Page.** Compare the saved page, [device page and last render](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/firmware/tfx1/net.h#L1455-L1463)
  independently. A match requires all three, page-layout support, a positive
  render count and recent telemetry. A mismatch yields `different`. A page
  match can coexist with a pending brightness change.
- **Exceptions.** Surface `pairing` and `weather_alert` explicitly.
  `market_clock` requires an active market close fallback and both the
  selected and reported pages set to Market. Agent link updates and revocation
  use the existing routes. A separate market v2 fetch cannot confirm a
  configuration revision.
- **Freshness.** Reuse the backend's 120-second online horizon. Offline
  devices return `offline`. An old sample or a render whose reported age
  plus transit time reaches the horizon yields `stale`. A heartbeat cannot
  renew drawing evidence. Unsupported diagnostics leave the render unknown.
- **Isolation.** Track request arrival order per selected device across the
  server's 80 most recent completed reports. A late long poll cannot replace
  a newer retained input. Ignore requests started before or in the same
  second as binding. The test simulates a binding timestamp change during
  a held wait. Restart or loss of all retained reports for a device yields
  `unknown` while it is online. No new persistent data or raw credentials are
  included in the projection.

Concurrent reads cover two customers and three screens, merchant owner and
viewer access, wrong device keys, unauthorized reads and rejected writes.
Before integration, agree on the response field, binding generation and
cross-process freshness rules, then test both web clients and a physical
TF-X1 with the integrated server.
