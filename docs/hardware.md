# Hardware

The tested build uses:

- ESP32-S3 N16R8 development board (16 MB flash, 8 MB OPI PSRAM)
- Waveshare 5.65-inch 7-colour ACeP e-paper, 600×448
- panel flex marking AB1024 / Good Display GDEP0565D90
- 1S Li-ion/LiPo battery
- 5 V buck-boost converter feeding the board's 5V input
- PCB-mounted USB-C connector / breakout for enclosure power access
- three active-low tactile push buttons
- one external 5 mm status LED
- eight round 4×2 mm magnets
- four M2 screws, 6–10 mm long

## Bill of materials

| Part | Qty | Notes |
|---|---:|---|
| 5.65" seven-colour ACeP panel | 1 | 600×448, GDEP0565D90 / AB1024 |
| ESP32-S3 N16R8 board | 1 | 16 MB flash, 8 MB OPI PSRAM |
| 1S Li-ion/LiPo battery | 1 | Capacity depends on the enclosure/build |
| 5 V buck-boost module | 1 | Feeds the ESP32 board's 5V input |
| USB-C connector / breakout PCB | 1 | Mounted in the printed enclosure |
| Tactile push button | 3 | Photo / Art / Nature |
| 5 mm LED | 1 | External status indicator |
| LED series resistor | 1 | Choose for the LED/current used |
| 220 kΩ resistor | 1 | Battery ADC divider |
| 100 kΩ resistor | 1 | Battery ADC divider |
| 100 nF capacitor | 1 | Battery ADC filtering |
| Round magnet 4×2 mm | 8 | Enclosure |
| M2 screw | 4 | M2 × 6–10 mm; exact length is not critical |

The printed enclosure source is in [../hardware/enclosure](../hardware/enclosure/).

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
| Status LED | GPIO14 → series resistor → 5 mm LED → GND |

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
