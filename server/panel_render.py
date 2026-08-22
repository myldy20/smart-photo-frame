from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

# Native panel index order. DO NOT reorder: ESP packs these indices directly.
PANEL_RGB = np.array([
    [0, 0, 0],        # 0 black
    [255, 255, 255],  # 1 white
    [0, 255, 0],      # 2 green
    [0, 0, 255],      # 3 blue
    [255, 0, 0],      # 4 red
    [255, 255, 0],    # 5 yellow
    [255, 128, 0],    # 6 orange
], dtype=np.uint8)

# These are NOT the bytes sent to the panel. They are perceptual decision
# prototypes used only to decide which native colour index best represents a
# photographic pixel. Pure RGB primaries make most real-world greens/browns
# collapse to black/orange; these prototypes are deliberately closer to the
# colours found in photographs and to the muted appearance of ACeP panels.
MATCH_RGB = np.array([
    [24, 25, 27],      # black
    [235, 235, 230],   # white
    [68, 145, 73],     # green
    [58, 91, 165],     # blue
    [183, 57, 48],     # red
    [216, 189, 67],    # yellow
    [207, 119, 52],    # orange
], dtype=np.uint8)


def _rgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    arr = rgb.reshape((-1, 1, 3)).astype(np.uint8)
    lab = cv2.cvtColor(arr, cv2.COLOR_RGB2LAB).reshape((-1, 3)).astype(np.float32)
    return lab


MATCH_LAB = _rgb_to_lab(MATCH_RGB)


def _bayer8() -> np.ndarray:
    # 8x8 Bayer threshold matrix, normalized to (0,1).
    b2 = np.array([[0, 2], [3, 1]], dtype=np.float32)
    b4 = np.block([[4 * b2 + 0, 4 * b2 + 2], [4 * b2 + 3, 4 * b2 + 1]])
    b8 = np.block([[4 * b4 + 0, 4 * b4 + 2], [4 * b4 + 3, 4 * b4 + 1]])
    return (b8 + 0.5) / 64.0


BAYER8 = _bayer8()


def prepare_photo_tones(img: Image.Image) -> Image.Image:
    """Gentle photo pre-processing before 7-colour mapping.

    The panel has no greys and very few chroma levels. We therefore compress
    extreme highlights/shadows a little, lift midtones, and give saturation a
    modest bump before colour reduction. This preserves faces/foliage much
    better than mapping untouched sRGB to pure primaries.
    """
    img = ImageOps.exif_transpose(img.convert("RGB"))
    arr = np.asarray(img).astype(np.uint8)

    lab = cv2.cvtColor(arr, cv2.COLOR_RGB2LAB)
    l, a, b = cv2.split(lab)
    # Mild local contrast only; strong CLAHE makes e-ink photos noisy.
    clahe = cv2.createCLAHE(clipLimit=1.35, tileGridSize=(8, 8))
    l2 = clahe.apply(l)
    # Blend original and local-contrast luminance to avoid the HDR look.
    l = cv2.addWeighted(l, 0.68, l2, 0.32, 0)
    lab = cv2.merge((l, a, b))
    arr = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)

    out = Image.fromarray(arr, "RGB")
    out = ImageEnhance.Color(out).enhance(1.14)
    out = ImageEnhance.Contrast(out).enhance(0.96)
    out = ImageEnhance.Brightness(out).enhance(1.025)
    return out


def quantize_panel_indices(img: Image.Image, dither: str = "ordered") -> np.ndarray:
    """Return HxW native 0..6 panel indices using hue-aware tone dithering.

    A straight nearest-RGB palette lookup is disastrous for photographic
    material: dark foliage is numerically nearer black than pure green and
    skin/browns collapse into orange. Here colour *family* is chosen by hue,
    while brightness is represented by an ordered mixture with black/white.
    Thus dark grass becomes green+black, bright sky blue+white, etc.
    """
    prepared = prepare_photo_tones(img)
    rgb = np.asarray(prepared, dtype=np.uint8)
    h, w = rgb.shape[:2]
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    hue = hsv[..., 0]       # 0..179
    sat = hsv[..., 1]
    val = hsv[..., 2]

    # Perceptual-ish source luminance in display-encoded space. For this tiny
    # palette the goal is stable visual tone, not colorimetric reconstruction.
    rf = rgb[..., 0].astype(np.float32)
    gf = rgb[..., 1].astype(np.float32)
    bf = rgb[..., 2].astype(np.float32)
    lum = 0.2126 * rf + 0.7152 * gf + 0.0722 * bf

    # Native base colour index by hue. Cyan is folded into blue; violet is
    # split between blue/red because the panel has no cyan/magenta.
    base = np.full((h, w), 6, dtype=np.uint8)  # orange default
    base[(hue <= 6) | (hue >= 158)] = 4       # red
    base[(hue >= 7) & (hue <= 18)] = 6        # orange
    base[(hue >= 19) & (hue <= 33)] = 5       # yellow
    base[(hue >= 34) & (hue <= 78)] = 2       # green
    base[(hue >= 79) & (hue <= 157)] = 3      # blue

    # Near-neutral pixels must NEVER be assigned a chromatic colour merely
    # because it is numerically close in Lab/RGB. This was the source of blue
    # and orange 'posterisation' in greys, walls and skin highlights.
    neutral = sat < np.where(val > 210, 45, 32)
    very_dark = lum < 24
    very_light_neutral = neutral & (lum > 236)

    mode = (dither or "ordered").lower()
    if mode in {"none", "off", "0"}:
        idx = base.copy()
        idx[neutral & (lum < 132)] = 0
        idx[neutral & (lum >= 132)] = 1
        idx[very_dark] = 0
        idx[very_light_neutral] = 1
        return idx

    threshold = np.tile(BAYER8, (math.ceil(h / 8), math.ceil(w / 8)))[:h, :w]

    # Neutral luminance: black/white ordered halftone, with broad clean end
    # zones so paper/sky and deep shadows do not become needlessly stippled.
    p_white = np.clip((lum - 48.0) / (208.0 - 48.0), 0.0, 1.0)
    idx = np.where(threshold < p_white, 1, 0).astype(np.uint8)

    # Luminance of the chromatic prototypes. A coloured pixel darker than its
    # prototype becomes colour+black; a brighter one becomes colour+white.
    base_luma_table = np.array([24.0, 235.0, 123.0, 90.0, 84.0, 186.0, 133.0], dtype=np.float32)
    bl = base_luma_table[base]
    darker = lum < bl
    p_base_dark = np.clip((lum - 18.0) / np.maximum(bl - 18.0, 1.0), 0.0, 1.0)
    p_white_light = np.clip((lum - bl) / np.maximum(238.0 - bl, 1.0), 0.0, 1.0)

    chroma_idx = base.copy()
    chroma_idx[darker & (threshold >= p_base_dark)] = 0
    light_mask = ~darker
    chroma_idx[light_mask & (threshold < p_white_light)] = 1

    idx[~neutral] = chroma_idx[~neutral]
    idx[very_dark] = 0
    idx[very_light_neutral] = 1
    return idx


def indices_to_preview(indices: np.ndarray) -> Image.Image:
    return Image.fromarray(PANEL_RGB[indices], "RGB")


def pack_native(indices: np.ndarray) -> bytes:
    flat = indices.reshape(-1)
    if flat.size % 2:
        raise ValueError("Panel pixel count must be even")
    out = ((flat[0::2] & 0x0F) << 4) | (flat[1::2] & 0x0F)
    return out.astype(np.uint8).tobytes()


def palette_usage(indices: np.ndarray) -> dict[str, float]:
    names = ["black", "white", "green", "blue", "red", "yellow", "orange"]
    n = indices.size
    counts = np.bincount(indices.reshape(-1), minlength=7)
    return {names[i]: round(float(counts[i]) * 100.0 / n, 2) for i in range(7)}
