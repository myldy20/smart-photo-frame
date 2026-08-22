# Hardware

The tested prototype uses:

- ESP32-S3 N16R8 development board (16 MB flash, 8 MB OPI PSRAM)
- Waveshare 5.65-inch 7-colour ACeP e-paper, 600×448
- panel flex marking AB1024 / Good Display GDEP0565D90
- 1S Li-ion/LiPo battery
- 5 V converter feeding the board's 5V input
- three active-low push buttons
- one external status LED

## E-paper wiring

| Panel | ESP32-S3 |
|---|---:|
| VCC | 3V3 |
| GND | GND |
| BUSY | GPIO7 |
| RST | GPIO8 |
| DC | GPIO9 |
| CS | GPIO10 |
| DIN / MOSI | GPIO11 |
| CLK / SCK | GPIO12 |

Do not use GPIO35-37 on an N16R8 board: they are used by octal PSRAM.

## Controls

| Function | Wiring |
|---|---|
| Photo / next photo | GPIO4 → button → GND |
| Art / next artwork | GPIO5 → button → GND |
| Nature / next image | GPIO6 → button → GND |
| Status LED | GPIO14 → resistor → LED → GND |

Buttons use `INPUT_PULLUP` and wake the ESP32-S3 from deep sleep through EXT1 `ANY_LOW`.

## Battery measurement

Voltage divider:

```text
BAT+ ── 220k ──┬── GPIO1
               ├── 100 nF ── GND
               └── 100k ──── GND
```

Calibrate `BAT_CAL` in the private `config.h` against a multimeter. A value is intentionally not committed because divider/ADC error is board-specific.

## Arduino settings

Known-good settings for the tested board:

- Board: ESP32S3 Dev Module
- CPU: 240 MHz
- Flash size: 16 MB
- PSRAM: OPI PSRAM
- Flash mode: QIO 80 MHz
- USB mode: Hardware CDC and JTAG
- USB CDC on boot: Enabled

Use a recent GxEPD2 release that contains `GxEPD2_565c_GDEP0565D90`.

## Refresh timing

This physical panel can remain BUSY slightly longer than the GxEPD2 driver's internal refresh timeout. The firmware therefore waits for BUSY to return to idle HIGH before hibernating the display. A driver's internal 25-second timeout message is not by itself proof of a failed refresh on this panel.
