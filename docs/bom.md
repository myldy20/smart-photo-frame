# Bill of materials

This is the bill of materials for the tested 5.65-inch Smart Photo Frame build.

## Electronics

| Qty | Part | Notes |
|---:|---|---|
| 1 | ESP32-S3 development board | Tested with N16R8: 16 MB flash, 8 MB OPI PSRAM |
| 1 | Waveshare 5.65-inch 7-colour ACeP e-paper | 600×448, GDEP0565D90 / AB1024 family |
| 1 | 1S Li-ion/LiPo battery | Capacity can be chosen to suit the enclosure and desired runtime |
| 1 | 5 V buck-boost converter | Battery rail to stable 5 V for the ESP32 board |
| 1 | USB Type-C breakout / connector board | Mounted in the rear enclosure for charging/power access |
| 3 | Tactile push buttons | Photo, Art and Nature mode controls |
| 1 | 5 mm LED | Status indicator |
| 1 | LED series resistor | Choose value for the desired LED current/brightness |
| 1 | 220 kΩ resistor | Battery-voltage divider, BAT+ → ADC node |
| 1 | 100 kΩ resistor | Battery-voltage divider, ADC node → GND |
| 1 | 100 nF capacitor | ADC-node filtering |

## Enclosure hardware

| Qty | Part | Notes |
|---:|---|---|
| 8 | Round magnets, 4×2 mm | Used by the enclosure/frame retention |
| 4 | M2 screws | 6–10 mm length works; exact length is not critical for this design |

The enclosure source files are in [`hardware/enclosure/`](../hardware/enclosure/). The current editable mechanical sources are STEP files; STL exports can be added alongside them later.

## Wiring

See [`docs/hardware.md`](hardware.md) for the tested GPIO map, battery divider and Arduino board settings.
