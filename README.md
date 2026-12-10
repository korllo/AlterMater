# AlterMater

**A 240×240 smart-clock platform: ESP32-S3 firmware + web console + hosted backend.**

AlterMater turns the TF-X1 (ESP32-S3, 8 MB flash / 8 MB PSRAM, ST7789 240×240)
into a configurable desk clock: Apple-Watch-style watch faces, calendar, alarms,
weather, and a live US-market ticker fed by first-party sources.

Everything the device shows is edited in a browser and pushed over WiFi —
the device polls a lightweight sync endpoint and repaints in ~250 ms.

---

## Repository layout

```
backend/            Zero-dependency Python 3 HTTP service (no pip installs)
  server.py         Routing: device sync, merchant API, buyer portal, static
  app_db.py         SQLite: accounts, devices, sessions, usage, tickets, audit
  api_auth.py       Register / login / logout / admin bootstrap / device bind
  api_mch.py        Merchant console API      /api/v1/mch/*
  api_portal.py     Buyer portal API          /api/v1/portal/*
  core/             Device runtime: store, i18n, geo, weather, market
  web/              index.html portal, admin/, portal/, dev/, assets/
deploy/             systemd unit, nginx vhost, install script, tunnel template
docs/               Architecture, protocol, build, console, ops, go-live
firmware/           Arduino/ESP32 sketch + generated VLW font
tools/              Font rasterizer, dump analyzer, arduino-cli bootstrap
```

## Quick start (local)

```bash
cd backend
python3 server.py --port 8080          # production mode: login required
python3 server.py --port 8080 --demo   # demo mode: seeded data, auth off
```

Open <http://127.0.0.1:8080/>. Three consoles live side by side:

| Path | Audience | Purpose |
|---|---|---|
| `/` | everyone | product portal, entry points |
| `/admin/` | merchant | accounts, devices, usage, IP, audit |
| `/portal/` | buyer | device editing, features, customization, feedback |
| `/dev/` | developer | raw device console, sync audit, market probe |

## Agent status lights

Open **Agent Status Lights** in the customer portal. Download the Windows relay
or open [TFX1-Agent-Lights.bat](TFX1-Agent-Lights.bat) from the repository folder.
The portal pairs the relay and lists displays on the same Wi-Fi. See the
[Agent status lights guide](docs/agent-lights.md) for setup and other platforms.

## Production (Ubuntu server)

```bash
sudo bash deploy/install.sh /opt/src/AlterMater
```

Installs to `/opt/altermater`, runs `altermater.service` on `127.0.0.1:18910`,
optionally fronts it with nginx on `:18911`.

Environment knobs read by the service:

| Variable | Meaning |
|---|---|
| `TFX1_PROXY` | HTTP proxy for outbound market/geo calls (e.g. `http://127.0.0.1:18081`) |
| `--host` / `--port` | bind address (default `0.0.0.0:8080`) |

Health probe: `GET /api/v1/health`.

## Data sources

| Domain | Source | Notes |
|---|---|---|
| US equities / ETFs / indices | Yahoo Finance v8 chart | first-party quotes, 5 m intraday |
| Crypto | Coinbase Exchange | `BTC-USD`, `ETH-USD`, … |
| Geo / timezone | ip-api.com → ipwho.is | visitor IP passed through Cloudflare |
| Weather | weather.com.cn `d1` | China city codes; plausible-range guarded |

Market data requires an egress route that can reach the US; set `TFX1_PROXY`
to a local proxy when the host network is restricted.

## Device protocol (v2)

```
GET  /api/v1/device/sync?mac=<MAC>&fw=<ver>    state + commands (~2.5 KB)
GET  /api/v1/device/market?mac=<MAC>&range=1D  ticker series (~1.8 KB)
POST /api/v1/device/event                       touch / render latency telemetry
```

Two channels exist because a single 12 KB payload exceeded the firmware's
`DynamicJsonDocument` budget and failed silently. See `docs/protocol-v2.md`.

## Firmware

```bash
firmware/编译.bat      # arduino-cli compile
firmware/烧录.bat      # flash over USB-CDC, COM port auto-detect
```

Target: `esp32:esp32:esp32s3:FlashSize=8M,PartitionScheme=default_8MB,PSRAM=opi,CDCOnBoot=cdc`
with ESP32 core 2.0.12. Pin map, font pipeline and rollback are in `docs/build.md`.

---

## License

Proprietary. © AlterMater. All rights reserved.
