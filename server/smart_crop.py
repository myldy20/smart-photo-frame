from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageEnhance, ImageFilter, ImageOps


@dataclass(frozen=True)
class CropDebug:
    method: str
    faces: int
    box: tuple[int, int, int, int]


def _cv_rgb(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("RGB"))


def detect_faces(img: Image.Image) -> list[tuple[int, int, int, int]]:
    """Conservative local face detector; false negatives beat wild crops."""
    rgb = _cv_rgb(img)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape[:2]
    scale = min(1.0, 1200.0 / max(w, h))
    small = cv2.resize(gray, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA) if scale < 1.0 else gray
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_alt2.xml")
    faces = cascade.detectMultiScale(small, scaleFactor=1.08, minNeighbors=5, minSize=(28, 28))
    inv = 1.0 / scale
    out = []
    for x, y, fw, fh in faces:
        if fw * inv < max(35, w * 0.025):
            continue
        out.append((round(x * inv), round(y * inv), round(fw * inv), round(fh * inv)))
    return out


def _target_crop_size(w: int, h: int, aspect: float) -> tuple[int, int]:
    if w / h >= aspect:
        ch = h
        cw = min(w, round(ch * aspect))
    else:
        cw = w
        ch = min(h, round(cw / aspect))
    return cw, ch


def _clamp_box(cx: float, cy: float, cw: int, ch: int, w: int, h: int) -> tuple[int, int, int, int]:
    left = round(cx - cw / 2)
    top = round(cy - ch / 2)
    left = max(0, min(left, w - cw))
    top = max(0, min(top, h - ch))
    return left, top, left + cw, top + ch


def _face_crop(w: int, h: int, faces: list[tuple[int, int, int, int]], aspect: float) -> tuple[int, int, int, int]:
    x1 = min(x for x, y, fw, fh in faces)
    y1 = min(y for x, y, fw, fh in faces)
    x2 = max(x + fw for x, y, fw, fh in faces)
    y2 = max(y + fh for x, y, fw, fh in faces)
    fw = x2 - x1
    fh = y2 - y1

    mx = max(fw * 0.48, w * 0.035)
    top_margin = max(fh * 0.55, h * 0.035)
    bottom_margin = max(fh * 1.20, h * 0.07)
    ux1 = max(0.0, x1 - mx)
    ux2 = min(float(w), x2 + mx)
    uy1 = max(0.0, y1 - top_margin)
    uy2 = min(float(h), y2 + bottom_margin)
    need_w, need_h = ux2 - ux1, uy2 - uy1

    if need_w / max(need_h, 1) > aspect:
        cw = min(w, math.ceil(need_w))
        ch = math.ceil(cw / aspect)
    else:
        ch = min(h, math.ceil(need_h))
        cw = math.ceil(ch * aspect)

    if cw > w or ch > h:
        cw, ch = _target_crop_size(w, h, aspect)
    cx = (ux1 + ux2) / 2
    cy = (uy1 + uy2) / 2 + fh * 0.12
    return _clamp_box(cx, cy, cw, ch, w, h)


def _saliency_crop(img: Image.Image, aspect: float) -> tuple[int, int, int, int]:
    rgb = _cv_rgb(img)
    h, w = rgb.shape[:2]
    cw, ch = _target_crop_size(w, h, aspect)
    if cw == w and ch == h:
        return 0, 0, w, h

    scale = min(1.0, 900.0 / max(w, h))
    small = cv2.resize(rgb, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA) if scale < 1.0 else rgb
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    mag = cv2.GaussianBlur(cv2.magnitude(gx, gy), (0, 0), 2.0)
    sh, sw = mag.shape
    yy, xx = np.mgrid[0:sh, 0:sw]
    central = 1.0 - 0.16 * np.abs((xx / max(sw - 1, 1)) - 0.5)
    upper = 1.0 + 0.07 * (1.0 - yy / max(sh - 1, 1))
    integral = cv2.integral(mag * central * upper)
    scw = max(1, round(cw * scale))
    sch = max(1, round(ch * scale))

    def rect_sum(x: int, y: int) -> float:
        x2, y2 = x + scw, y + sch
        return float(integral[y2, x2] - integral[y, x2] - integral[y2, x] + integral[y, x])

    best = (float("-inf"), 0, 0)
    if scw < sw:
        for x in np.linspace(0, sw - scw, min(41, max(2, sw - scw + 1))).astype(int):
            s = rect_sum(int(x), 0)
            if s > best[0]: best = (s, int(x), 0)
    else:
        for y in np.linspace(0, sh - sch, min(41, max(2, sh - sch + 1))).astype(int):
            s = rect_sum(0, int(y))
            if s > best[0]: best = (s, 0, int(y))
    _, sx, sy = best
    x, y = round(sx / scale), round(sy / scale)
    x = max(0, min(x, w - cw)); y = max(0, min(y, h - ch))
    return x, y, x + cw, y + ch


def _ambient_background(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Low-detail colour field derived from the picture itself.

    It is intentionally much smoother than the common blurred-video effect:
    coarse downsampling first prevents the 7-colour conversion from turning
    the side fill into noisy confetti.
    """
    w, h = size
    bg = ImageOps.fit(img.convert("RGB"), size, method=Image.Resampling.LANCZOS)
    bg = bg.resize((30, max(18, round(30 * h / w))), Image.Resampling.BOX)
    bg = bg.resize(size, Image.Resampling.BILINEAR)
    bg = bg.filter(ImageFilter.GaussianBlur(radius=10))
    bg = ImageEnhance.Color(bg).enhance(0.82)
    bg = ImageEnhance.Contrast(bg).enhance(0.80)
    bg = ImageEnhance.Brightness(bg).enhance(0.92)
    return bg


def _contain_on_ambient(img: Image.Image, size: tuple[int, int], *, border: int = 0) -> Image.Image:
    img = ImageOps.exif_transpose(img.convert("RGB"))
    ow, oh = size
    bg = _ambient_background(img, size)
    scale = min(ow / img.width, oh / img.height)
    fw, fh = max(1, round(img.width * scale)), max(1, round(img.height * scale))
    fg = img.resize((fw, fh), Image.Resampling.LANCZOS)
    x, y = (ow - fw) // 2, (oh - fh) // 2
    if border > 0:
        bg.paste((245, 245, 238), (max(0, x-border), max(0, y-border), min(ow, x+fw+border), min(oh, y+fh+border)))
    bg.paste(fg, (x, y))
    return bg


def _portrait_card(img: Image.Image, size: tuple[int, int], *, face_priority: bool) -> tuple[Image.Image, CropDebug]:
    """Crop a tall phone photo only towards ~4:5, then place it on ambient sides."""
    img = ImageOps.exif_transpose(img.convert("RGB"))
    w, h = img.size
    target_portrait_aspect = 0.82  # much gentler than forcing 600:424 ~= 1.42
    faces = []
    if face_priority:
        try: faces = detect_faces(img)
        except Exception: faces = []

    if faces:
        box = _face_crop(w, h, faces, target_portrait_aspect)
        method = "portrait-faces+ambient"
    else:
        box = _saliency_crop(img, target_portrait_aspect)
        method = "portrait-saliency+ambient"

    cropped = img.crop(box)
    card = _contain_on_ambient(cropped, size, border=2)
    return card, CropDebug(method=method, faces=len(faces), box=box)


def smart_fit_mode(img: Image.Image, size: tuple[int, int], *, mode: str) -> tuple[Image.Image, CropDebug]:
    img = ImageOps.exif_transpose(img.convert("RGB"))
    w, h = img.size
    src_aspect = w / h
    target_aspect = size[0] / size[1]

    if mode == "abstract":
        # Never crop art. A museum image should remain a complete composition.
        out = _contain_on_ambient(img, size, border=2)
        return out, CropDebug("art-contain+ambient", 0, (0, 0, w, h))

    portrait_threshold = 0.92 if mode == "photo" else 0.86
    if src_aspect < portrait_threshold:
        return _portrait_card(img, size, face_priority=(mode == "photo"))

    faces = []
    if mode == "photo":
        try: faces = detect_faces(img)
        except Exception: faces = []
    if faces:
        box = _face_crop(w, h, faces, target_aspect)
        method = "faces"
    else:
        box = _saliency_crop(img, target_aspect)
        method = "saliency"
    cropped = img.crop(box).resize(size, Image.Resampling.LANCZOS)
    return cropped, CropDebug(method, len(faces), box)

# Backward-compatible helper for any old callers.
def smart_fit(img: Image.Image, size: tuple[int, int], *, face_priority: bool = False):
    return smart_fit_mode(img, size, mode="photo" if face_priority else "nature")
