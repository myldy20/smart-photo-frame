# Smart Photo Frame

A battery-powered 5.65-inch seven-colour e-paper photo frame built around an ESP32-S3, a 3D-printed enclosure and a small self-hosted image server.

<p align="center">
  <img src="docs/images/finished-front.jpg" width="48%" alt="Finished Smart Photo Frame, front">
  <img src="docs/images/finished-back.jpg" width="48%" alt="Finished Smart Photo Frame, rear enclosure and kickstand">
</p>

The ESP32 stays deliberately simple: it wakes, asks the server for one panel-native 600×448 frame, verifies its CRC, refreshes the display, and returns to deep sleep. All expensive work — image discovery, metadata, cropping, portrait layout and seven-colour rendering — happens on the server.

> Current software: **v0.4.2**. Editable STEP enclosure sources are included. STL exports can be added later.

## What it does

Three hardware buttons select three independently maintained media modes:

| Button | Mode | Source |
|---|---|---|
| 1 | Photo | private Google Photos shared album |
| 2 | Art | curated public-domain museum works |
| 3 | Nature | curated open images from Wikimedia Commons |

Pressing the active mode advances to another item. Pressing a different mode switches to that mode. A timer wake can advance the current mode once per night.

### Photo mode

- Google Photos shared-album parser; no Google Photos OAuth or Partner API required
- metadata stored in SQLite, images fetched lazily when first shown
- face-aware crop for landscape-ish photos
- portrait photos use a less destructive contain/fill composition
- date and battery are small high-contrast overlay badges, so the photo keeps almost the full panel area

### Art and Nature

- Art uses public-domain museum metadata/images
- Nature uses Wikimedia Commons
- source sync builds/refreshes the metadata pool without downloading a giant library up front
- images are downloaded only when actually viewed and kept in a bounded local cache

### Seven-colour rendering

The server does not use naive RGB nearest-colour mapping. It prepares the composition first, then converts it to the panel's native seven-colour palette with ordered dithering tuned for the physical ACeP display.

The API returns exactly **134,400 bytes**: two 4-bit pixels per byte for a 600×448 panel.

## Architecture

```text
Google Photos shared album ─┐
Museum/open-data sources ───┼─> collectors -> SQLite metadata library
Wikimedia Commons ──────────┘                    |
                                                 v
                                      lazy source download/cache
                                                 |
                                                 v
                                  smart crop / portrait composition
                                                 |
                                                 v
                                    7-colour panel renderer
                                                 |
                                                 v
                             GET /api/frame -> 134400 B + CRC32
                                                 |
                                                 v
                                  ESP32-S3 -> GDEP0565D90
                                                 |
                                              deep sleep
```

## Hardware

The tested build uses:

| Part | Quantity / notes |
|---|---|
| Waveshare / Good Display 5.65" seven-colour ACeP e-paper | 1, 600×448, GDEP0565D90 / AB1024 |
| ESP32-S3 N16R8 development board | 1, 16 MB flash + 8 MB OPI PSRAM |
| 1S Li-ion/LiPo battery | 1 |
| 5 V buck-boost converter | 1 |
| PCB-mounted USB-C connector / breakout | 1 |
| Tactile push buttons | 3 |
| 5 mm status LED | 1 |
| Round magnets | 8 × 4 mm diameter × 2 mm |
| M2 screws | 4 × M2 × 6–10 mm |
| Battery divider | 220 kΩ + 100 kΩ + 100 nF |
| LED series resistor | 1, choose for the LED/current used |

Full wiring and board settings are in [docs/hardware.md](docs/hardware.md).

The enclosure is split into **outer frame**, **inner frame**, **back** and **stand**. Editable STEP sources are provided in [hardware/enclosure](hardware/enclosure/); STL exports can be added alongside them later.

## Repository layout

```text
firmware/smart_photo_frame/   ESP32-S3 firmware + private config example
server/                       FastAPI backend, renderer and source collectors
server/systemd/               service + periodic source-sync timer
scripts/                      install and cleanup helpers
docs/hardware.md              wiring, board settings and BOM
docs/images/                  sanitized finished-build photos
hardware/enclosure/           editable enclosure STEP sources
```

## Server setup

Ubuntu/Debian-style host:

```bash
git clone https://github.com/myldy20/smart-photo-frame.git
cd smart-photo-frame
./scripts/install-server.sh
```

Then edit the private configuration:

```bash
nano /opt/photoframe/.env
```

At minimum set your own `GOOGLE_PHOTOS_SHARED_ALBUM` and timezone. `.env` is excluded from Git and should stay readable only by the service user.

Run the first source sync:

```bash
/opt/photoframe/.venv/bin/python /opt/photoframe/sync_sources.py all
```

Check the backend:

```bash
curl http://127.0.0.1:8765/health
```

Useful browser previews:

```text
http://SERVER_IP:8765/api/preview?mode=photo&action=next&battery=88
http://SERVER_IP:8765/api/preview?mode=abstract&action=next&battery=88
http://SERVER_IP:8765/api/preview?mode=nature&action=next&battery=88
```

Append `&stage=prepared` to inspect the composition before seven-colour quantisation.

`abstract` is retained as the API/firmware mode name for backward compatibility; in the UI it is the **Art** mode.

## Firmware setup

1. Copy `firmware/smart_photo_frame/config.example.h` to `config.h`.
2. Put Wi-Fi credentials and the server's LAN URL into `config.h`.
3. Set the POSIX timezone string and desired nightly update time.
4. Calibrate `BAT_CAL` against a multimeter.
5. Build with a recent ESP32 Arduino core and GxEPD2.

Known-good board/panel settings and the full pinout are in [docs/hardware.md](docs/hardware.md).

The tested hardware is an ESP32-S3 N16R8 board with 8 MB OPI PSRAM. The firmware uses PSRAM for the full native frame buffer and deep sleep between updates.

## API

### `GET /health`

Returns renderer version, panel geometry, library counts and cache counts.

### `GET /api/frame`

Parameters:

- `mode=photo|abstract|nature`
- `action=current|next`
- `battery=0..100`

Response is a native 4bpp panel frame. Important response headers include `X-Frame-Bytes`, `X-CRC32`, `X-Crop` and `X-Faces`.

### `GET /api/preview`

Same mode/action selection, but returns PNG for browser tuning. `stage=prepared` bypasses final panel quantisation.

## Privacy

This project is intentionally structured so that the public repository contains **no personal album URL, Wi-Fi credentials, OAuth credentials, local runtime database or private photos**.

Treat a Google Photos shared-album URL as a secret bearer link. See [docs/privacy-and-security.md](docs/privacy-and-security.md) before publishing forks, config files or build photos.

The finished-build photos in this repository were re-encoded without EXIF/GPS metadata before publication.

## Cleanup after development

The repository contains conservative cleanup helpers:

```bash
# server
./scripts/cleanup-server.sh

# macOS Downloads: dry run first
./scripts/cleanup-mac.sh
./scripts/cleanup-mac.sh "$HOME/Downloads" --apply
```

The server cleanup preserves the live SQLite library, media/view cache, `.env`, venv and Node runtime while removing obsolete OAuth experiment files and temporary version bundles.
