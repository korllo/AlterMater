# TF-X1 display reports in the Portal and merchant console

2026-12-12 · Offline browser preview for [TF-X1 v0.4.16](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/firmware/tfx1/tfx1.ino#L3)

A customer requests Agent Status Lights from Clock. The original Portal
shows "Switched to Agent Status Lights" as soon as the request succeeds.
In this rehearsal it shows "Page requested · Agent Status Lights" and keeps
the button focused. The report answers three questions separately.

| Moment | Settings | Requested page | Last drawn |
|---|---|---|---|
| Saved on the server | Sync pending | Agent Status Lights | Clock |
| Device reports the new configuration and ACK | Up to date | Agent Status Lights | Clock |
| Device reports a new drawing | Up to date | Agent Status Lights | Agent Status Lights |
| Customer changes brightness | Sync pending | Agent Status Lights | Agent Status Lights |

The [Portal overview and page controls](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/backend/web/portal/portal.js#L127-L142)
reuse their state reads, including the existing three-second poll. The
[merchant Settings view](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/backend/web/admin/admin.js#L660-L699) updates on
selection and Refresh. Both consume the same authorized [display_status](tfx1-display.md)
object. The [report](../../tests/tfx1/web/display-report.js) introduces no
extra polling, session, credential or endpoint.

The overview canvas is a web preview. During a page change it prefers the last
reported drawing when that page is still in the saved layout. Overlays such as
weather alerts appear by name in the report. The canvas does not reproduce
these overlays. The selected button indicates the requested page. Neither an
ACK nor a matching page verifies physical pixels or backlight intensity.

## Reproduce

Use a full clone containing main commit `a48d5f844b4e0a2b250a3335f97845d34f494b46`,
Git, Python, Node.js and a Node-resolvable `playwright` package. Use its
installed Chromium or set `CHROME_BIN` to an existing Chrome executable.
The temporary directory must allow hard links for factory key registration.

```sh
python docs/verification/verify-device-evidence.py
python -I -B -X utf8 tests/tfx1/check_display.py
python -I -B -X utf8 tests/tfx1/check_web.py
```

Append `--screenshots PATH` to the browser command for seven local examples.
Append `--baseline` instead to reproduce the initial failing toast assertion
on the original clients with the same preview backend.

[check_web.py](../../tests/tfx1/check_web.py) exports the pinned backend and
account tests to a disposable directory. Only that export receives the
[client changes](../../tests/tfx1/web/clients.patch), report script and styles.
The Python fixture runs the backend on loopback using SQLite, two synthetic
customers, a merchant owner and three simulated TF-X1 devices. Temporary
session and device credentials travel to the browser runner over stdin.
Closing the process discards the export and data. No production assets,
application routes, schema, firmware or shared workflow are edited.

## Observations

Two Windows runs each passed **31 HTTP tests** and **13 browser checks**.
See [inputs, environment and individual results](tfx1-web-evidence.json) and
the [browser scenarios](../../tests/tfx1/check_web.cjs).

- A preliminary run observed another pending revision. A controlled replay
  of [the periodic name refresh](https://github.com/korllo/AlterMater/blob/a48d5f844b4e0a2b250a3335f97845d34f494b46/backend/server.py#L613-L623) after
  binding changed the default name and advanced revision 4 to 5. Saving the
  device name through the Portal first kept revision 5 stable. The fixture
  now names both screens using that route before comparing revisions.
- Two browser contexts exercise the existing customer and merchant sessions.
  The test changes devices, requests an unowned display, verifies an offline
  device and changes brightness through the keyboard. It checks live-region
  attributes and that the new report fits at Portal widths 320, 390, 768 and
  1280 pixels and at 1440 pixels in the merchant console.
- The fixture simulates a missed heartbeat and sends stale and invalid drawing
  diagnostics. Browser interception injects a failed poll, delays an earlier
  real read, substitutes a different MAC and removes the optional field.
  Failed reads clear old values, the next successful poll recovers, and a
  late response cannot replace a newer alert. An absent field hides the report.

These automated checks cover the temporary clients and synthetic telemetry.
A human usability study, a physical TF-X1, screen-reader behavior, other
browser engines and an integrated deployment remain untested.
