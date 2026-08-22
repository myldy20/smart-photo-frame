# Enclosure

The finished frame uses a four-part 3D-printed enclosure:

- `outer_frame`
- `inner_frame`
- `back`
- `stand`

Editable CAD sources are included directly in this directory, XZ-compressed to keep the public repository small:

```text
stand.step.xz
back.step.xz
outer_frame.step.xz
inner_frame.step.xz
```

After decompression they are ordinary editable STEP files. On a system with `xz` installed:

```bash
xz -dk *.step.xz
```

STEP is kept as the primary editable source format. STL exports can be added later for one-click printing without replacing the editable sources.

## Mechanical hardware

The tested assembly uses:

- 8 × round magnets, **4 mm diameter × 2 mm**
- 4 × **M2 screws**, approximately **6–10 mm** long

The rear panel includes the kickstand and access for the PCB-mounted USB-C connector. The three mode buttons and status LED are exposed through the enclosure.

## Finished build

<p align="center">
  <img src="../../docs/images/finished-front.jpg" width="48%" alt="Finished frame, front">
  <img src="../../docs/images/finished-back.jpg" width="48%" alt="Finished frame, rear">
</p>
