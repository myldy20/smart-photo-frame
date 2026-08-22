from __future__ import annotations

import io
import json
import os
import random
import re
import sqlite3
import zlib
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Response
from PIL import Image, ImageDraw, ImageFont, ImageOps

from panel_render import indices_to_preview, pack_native, palette_usage, quantize_panel_indices
from smart_crop import smart_fit_mode

WIDTH = 600
HEIGHT = 448
FRAME_BYTES = WIDTH * HEIGHT // 2
BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DB_PATH = BASE_DIR / "library.sqlite"
CACHE_DIR = BASE_DIR / "cache"
VIEW_CACHE_DIR = CACHE_DIR / "media"
CACHE_DIR.mkdir(exist_ok=True)
VIEW_CACHE_DIR.mkdir(parents=True, exist_ok=True)
TZ = ZoneInfo(os.getenv("PHOTOFRAME_TIMEZONE", "Etc/UTC"))
DITHER_MODE = os.getenv("PHOTOFRAME_DITHER", "ordered").lower()
CAPTION_HEIGHT = int(os.getenv("PHOTOFRAME_CAPTION_HEIGHT", "24"))
RECENT_WINDOW = int(os.getenv("PHOTOFRAME_RECENT_WINDOW", "20"))
CACHE_ITEMS_PER_MODE = int(os.getenv("PHOTOFRAME_CACHE_ITEMS_PER_MODE", "250"))
SOURCE_MAX_PX = int(os.getenv("PHOTOFRAME_SOURCE_MAX_PX", "1600"))

app = FastAPI(title="PhotoFrame Server", version="0.4.2")
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "MyldyPhotoFrame/0.4.2"})


def db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=20)
    con.row_factory = sqlite3.Row
    return con


def load_font(size: int, *, bold: bool = False):
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        ]
    )
    for p in candidates:
        if Path(p).exists():
            return ImageFont.truetype(p, size=size)
    return ImageFont.load_default()


# TrueType at 12-13 px was technically present but barely readable on the real
# 5.65" ACeP panel. Keep labels deliberately larger and bold.
FONT = load_font(16, bold=True)
FONT_SMALL = load_font(15, bold=True)
FONT_BADGE = load_font(17, bold=True)


def state_get(con: sqlite3.Connection, key: str):
    row = con.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
    return row[0] if row else None


def state_set(con: sqlite3.Connection, key: str, value: str):
    con.execute(
        "INSERT INTO state(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


def choose_media(mode: str, action: str) -> sqlite3.Row:
    con = db()
    current_key = f"current:{mode}"
    current = state_get(con, current_key)
    if action == "current" and current:
        row = con.execute("SELECT * FROM media WHERE id=? AND active=1", (int(current),)).fetchone()
        if row:
            con.close(); return row

    recent_ids = [r[0] for r in con.execute(
        "SELECT media_id FROM shown ORDER BY id DESC LIMIT ?", (RECENT_WINDOW,)
    ).fetchall()]
    sql = "SELECT * FROM media WHERE mode=? AND active=1"
    params: list[object] = [mode]
    if recent_ids:
        sql += f" AND id NOT IN ({','.join('?' for _ in recent_ids)})"
        params.extend(recent_ids)
    rows = con.execute(sql, params).fetchall()
    if not rows:
        rows = con.execute("SELECT * FROM media WHERE mode=? AND active=1", (mode,)).fetchall()
    if not rows:
        con.close(); raise HTTPException(503, f"No media available for mode '{mode}'. Run sync_sources.py all")

    row = random.choice(rows)
    state_set(con, current_key, str(row["id"]))
    con.execute("INSERT INTO shown(media_id,shown_at) VALUES(?,?)", (row["id"], datetime.now(TZ).isoformat()))
    con.commit(); con.close()
    return row


def _safe_name(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_.-]+", "_", value or "")
    return value[:120] or "media"


def _download_url_for(row: sqlite3.Row) -> str:
    url = row["source_url"]
    if not url:
        raise HTTPException(502, "Selected media has no URL")
    if row["source"] == "google_shared":
        w = int(row["width"] or 1600); h = int(row["height"] or 1200)
        scale = min(1.0, float(SOURCE_MAX_PX) / max(w, h))
        rw, rh = max(600, round(w * scale)), max(448, round(h * scale))
        return f"{url}=w{rw}-h{rh}"
    return url


def _cache_path(row: sqlite3.Row) -> Path:
    folder = VIEW_CACHE_DIR / row["mode"]
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{_safe_name(row['source'])}_{_safe_name(str(row['source_id']))}.jpg"


def _trim_view_cache(mode: str):
    if CACHE_ITEMS_PER_MODE <= 0:
        return
    con = db()
    prefix = str((VIEW_CACHE_DIR / mode).resolve()) + os.sep
    rows = con.execute(
        """
        SELECT m.id,m.local_path,COALESCE(MAX(s.shown_at),m.added_at) last_use
        FROM media m LEFT JOIN shown s ON s.media_id=m.id
        WHERE m.mode=? AND m.local_path LIKE ?
        GROUP BY m.id
        ORDER BY last_use DESC
        """,
        (mode, prefix + "%"),
    ).fetchall()
    for r in rows[CACHE_ITEMS_PER_MODE:]:
        p = Path(r["local_path"])
        try: p.unlink(missing_ok=True)
        except OSError: pass
        con.execute("UPDATE media SET local_path=NULL WHERE id=?", (r["id"],))
    con.commit(); con.close()


def load_media_image(row: sqlite3.Row) -> Image.Image:
    local = row["local_path"]
    if local and Path(local).exists():
        with Image.open(local) as img:
            img.load(); return ImageOps.exif_transpose(img).convert("RGB")

    r = SESSION.get(_download_url_for(row), timeout=(8, 40))
    if not r.ok:
        raise HTTPException(502, f"Image download failed: HTTP {r.status_code}")
    try:
        img = Image.open(io.BytesIO(r.content))
        img.load(); img = ImageOps.exif_transpose(img).convert("RGB")
    except Exception as e:
        raise HTTPException(502, f"Image decode failed: {e}")

    # Cache only a sane working derivative, never a giant original. This is the
    # lazy 'download when first shown' path for all modes.
    if max(img.size) > SOURCE_MAX_PX:
        scale = SOURCE_MAX_PX / max(img.size)
        img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))), Image.Resampling.LANCZOS)
    path = _cache_path(row)
    try:
        img.save(path, "JPEG", quality=88, optimize=True)
        con = db(); con.execute("UPDATE media SET local_path=? WHERE id=?", (str(path), row["id"])); con.commit(); con.close()
        _trim_view_cache(row["mode"])
    except Exception:
        pass
    return img


def format_date(value: str | None) -> str:
    if not value: return ""
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo: dt = dt.astimezone(TZ)
        return dt.strftime("%d.%m.%Y")
    except Exception:
        return str(value)


def ellipsize(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> str:
    text = " ".join((text or "").split())
    if not text: return ""
    if draw.textbbox((0, 0), text, font=font)[2] <= max_width: return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        candidate = text[:mid].rstrip() + "…"
        if draw.textbbox((0, 0), candidate, font=font)[2] <= max_width: lo = mid
        else: hi = mid - 1
    return text[:lo].rstrip() + "…"


def caption_for(mode: str, row: sqlite3.Row) -> str:
    if mode == "photo":
        return format_date(row["taken_at"])
    if mode == "abstract":
        author = row["author"] or ""
        title = row["title"] or ""
        return f"{author} · {title}" if author and title else (author or title or "Art")
    return (row["place"] or row["title"] or "Nature").removesuffix(".jpg").removesuffix(".JPG")


def photo_detail_for(row: sqlite3.Row) -> str:
    """Optional useful centre strip for personal photos.

    Shared Google Photos currently gives us the date but not GPS/place. Do not
    waste 32 px on an empty strip. If a future metadata enrichment provides a
    place (or an explicit human title), the strip automatically appears and
    uses that information.
    """
    place = " ".join((row["place"] or "").split()).strip()
    if place:
        return place

    title = " ".join((row["title"] or "").split()).strip()
    if title and title.lower() not in {"photo", "image", "untitled"}:
        return title
    return ""


def _text_size(draw: ImageDraw.ImageDraw, text: str, font) -> tuple[int, int]:
    b = draw.textbbox((0, 0), text, font=font)
    return b[2] - b[0], b[3] - b[1]


def _draw_badge(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    *,
    anchor: str = "left",
):
    """High-contrast white badge that survives seven-colour quantisation."""
    if not text:
        return
    # Pillow TrueType bounding boxes have a non-zero top bearing. Using only
    # text height for placement makes the visible glyphs look vertically off
    # centre. Centre the *ink bbox* itself inside the badge.
    bbox = draw.textbbox((0, 0), text, font=FONT_BADGE)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    pad_x, pad_y = 7, 5
    bw, bh = tw + pad_x * 2, th + pad_y * 2

    x, y = xy
    if anchor == "right":
        x -= bw

    # Square-ish boxes are intentional: the 1px black outline and pure white
    # fill stay much cleaner on ACeP than antialiased translucent pills.
    draw.rectangle((x, y, x + bw, y + bh), fill=(255, 255, 255), outline=(0, 0, 0), width=1)

    tx = x + (bw - tw) // 2 - bbox[0]
    ty = y + (bh - th) // 2 - bbox[1]
    draw.text((tx, ty), text, font=FONT_BADGE, fill=(0, 0, 0))


def compose(mode: str, action: str, battery: int | None):
    row = choose_media(mode, action)
    source = load_media_image(row)
    battery_text = "" if battery is None else f"{max(0, min(100, battery))}%"

    # Personal photos get the whole panel whenever possible. Date and battery
    # are small overlay badges; the former permanent white footer is removed.
    # A footer appears only if we actually have useful secondary metadata.
    if mode == "photo":
        detail = photo_detail_for(row)
        photo_footer_h = CAPTION_HEIGHT if detail else 0
        image_h = HEIGHT - photo_footer_h

        rendered, debug = smart_fit_mode(source, (WIDTH, image_h), mode=mode)
        canvas = Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255))
        canvas.paste(rendered, (0, 0))

        draw = ImageDraw.Draw(canvas)
        date_text = format_date(row["taken_at"])
        badge_y = 8
        if date_text:
            _draw_badge(draw, (8, badge_y), date_text, anchor="left")
        if battery_text:
            _draw_badge(draw, (WIDTH - 8, badge_y), battery_text, anchor="right")

        footer_caption = ""
        if detail:
            y0 = image_h
            draw.rectangle((0, y0, WIDTH, HEIGHT), fill=(255, 255, 255))
            footer_caption = ellipsize(draw, detail, FONT, WIDTH - 20)
            if footer_caption:
                tw, th = _text_size(draw, footer_caption, FONT)
                draw.text(
                    ((WIDTH - tw) // 2, y0 + max(1, (CAPTION_HEIGHT - th) // 2 - 1)),
                    footer_caption,
                    font=FONT,
                    fill=(0, 0, 0),
                )

        meta = {
            "id": row["id"],
            "source": row["source"],
            "source_id": row["source_id"],
            "caption": footer_caption or date_text,
            "crop_method": debug.method,
            "faces": debug.faces,
            "crop_box": debug.box,
            "photo_footer": bool(detail),
        }
        return canvas, meta

    # Art/Nature benefit from identification, so keep a real footer there, but
    # make it taller and use bold 15-16 px text for the physical panel.
    image_h = HEIGHT - CAPTION_HEIGHT
    rendered, debug = smart_fit_mode(source, (WIDTH, image_h), mode=mode)
    canvas = Image.new("RGB", (WIDTH, HEIGHT), (255, 255, 255))
    canvas.paste(rendered, (0, 0))

    draw = ImageDraw.Draw(canvas)
    y0 = image_h
    draw.rectangle((0, y0, WIDTH, HEIGHT), fill=(255, 255, 255))

    right_width = 0
    if battery_text:
        right_width, bh = _text_size(draw, battery_text, FONT_SMALL)
        draw.text(
            (WIDTH - right_width - 8, y0 + max(1, (CAPTION_HEIGHT - bh) // 2 - 1)),
            battery_text,
            font=FONT_SMALL,
            fill=(0, 0, 0),
        )

    caption = ellipsize(draw, caption_for(mode, row), FONT, WIDTH - right_width - 30)
    if caption:
        _, ch = _text_size(draw, caption, FONT)
        draw.text(
            (8, y0 + max(1, (CAPTION_HEIGHT - ch) // 2 - 1)),
            caption,
            font=FONT,
            fill=(0, 0, 0),
        )

    meta = {
        "id": row["id"],
        "source": row["source"],
        "source_id": row["source_id"],
        "caption": caption,
        "crop_method": debug.method,
        "faces": debug.faces,
        "crop_box": debug.box,
        "photo_footer": False,
    }
    return canvas, meta


def quantize(img: Image.Image):
    idx = quantize_panel_indices(img, DITHER_MODE)
    return idx, indices_to_preview(idx)


def native_frame(img: Image.Image) -> bytes:
    idx = quantize_panel_indices(img, DITHER_MODE)
    data = pack_native(idx)
    if len(data) != FRAME_BYTES:
        raise RuntimeError(f"Native frame is {len(data)}, expected {FRAME_BYTES}")
    return data


@app.get("/health")
def health():
    con = db()
    counts = {row["mode"]: row["n"] for row in con.execute(
        "SELECT mode,COUNT(*) n FROM media WHERE active=1 GROUP BY mode"
    ).fetchall()}
    cached = {row["mode"]: row["n"] for row in con.execute(
        "SELECT mode,COUNT(*) n FROM media WHERE active=1 AND local_path IS NOT NULL GROUP BY mode"
    ).fetchall()}
    con.close()
    return {
        "ok": True, "version": "0.4.2", "size": [WIDTH, HEIGHT], "frame_bytes": FRAME_BYTES,
        "dither": DITHER_MODE, "caption_height": CAPTION_HEIGHT,
        "photo_ui": "overlay-badges+conditional-footer",
        "lazy_cache_items_per_mode": CACHE_ITEMS_PER_MODE,
        "library": {"photo": counts.get("photo", 0), "art": counts.get("abstract", 0), "nature": counts.get("nature", 0)},
        "cached": {"photo": cached.get("photo", 0), "art": cached.get("abstract", 0), "nature": cached.get("nature", 0)},
    }


@app.get("/api/frame")
def frame(
    mode: str = Query("photo", pattern="^(photo|abstract|nature)$"),
    action: str = Query("next", pattern="^(next|current)$"),
    battery: int | None = Query(None, ge=0, le=100),
    battery_mv: int | None = Query(None, ge=2500, le=5000),
):
    composed, meta = compose(mode, action, battery)
    idx = quantize_panel_indices(composed, DITHER_MODE)
    data = pack_native(idx)
    crc = zlib.crc32(data) & 0xFFFFFFFF
    usage = palette_usage(idx)
    return Response(content=data, media_type="application/octet-stream", headers={
        "X-Frame-Width": str(WIDTH), "X-Frame-Height": str(HEIGHT), "X-Frame-Bytes": str(len(data)),
        "X-CRC32": f"{crc:08X}", "X-Mode": mode, "X-Source-File": str(meta["source_id"]),
        "X-Crop": meta["crop_method"], "X-Faces": str(meta["faces"]),
        "X-Palette": json.dumps(usage, separators=(",", ":")), "Cache-Control": "no-store",
    })


@app.get("/api/preview")
def preview(
    mode: str = Query("photo", pattern="^(photo|abstract|nature)$"),
    action: str = Query("current", pattern="^(next|current)$"),
    battery: int | None = Query(100, ge=0, le=100),
    stage: str = Query("panel", pattern="^(panel|prepared)$"),
):
    composed, meta = compose(mode, action, battery)
    if stage == "prepared":
        out = composed
        usage = {}
    else:
        idx = quantize_panel_indices(composed, DITHER_MODE)
        out = indices_to_preview(idx)
        usage = palette_usage(idx)
    buf = io.BytesIO(); out.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png", headers={
        "X-Crop": meta["crop_method"], "X-Faces": str(meta["faces"]), "X-Caption": meta["caption"],
        "X-Palette": json.dumps(usage, separators=(",", ":")), "Cache-Control": "no-store",
    })
