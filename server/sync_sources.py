from __future__ import annotations

import argparse
import html
import json
import os
import random
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
DB_PATH = BASE_DIR / "library.sqlite"
MEDIA_DIR = BASE_DIR / "media"
NODE22 = BASE_DIR / "node_modules" / "node" / "bin" / "node"
ALBUM_HELPER = BASE_DIR / "shared_album.mjs"

ALBUM_URL = os.getenv("GOOGLE_PHOTOS_SHARED_ALBUM", "").strip()
ART_TARGET = int(os.getenv("PHOTOFRAME_ART_TARGET", "60"))
NATURE_TARGET = int(os.getenv("PHOTOFRAME_NATURE_TARGET", "80"))

UA = "MyldyPhotoFrame/0.4 (+personal e-ink frame)"
SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": UA,
    # Art Institute explicitly recommends identifying API clients.
    "AIC-User-Agent": UA,
})
_RETRY = Retry(
    total=2,
    connect=2,
    read=2,
    status=2,
    backoff_factor=0.8,
    status_forcelist=(429, 500, 502, 503, 504),
    allowed_methods=frozenset({"GET"}),
    respect_retry_after_header=True,
)
SESSION.mount("https://", HTTPAdapter(max_retries=_RETRY))


def _get_json(url: str, *, params: dict | None = None, timeout=(8, 30)) -> dict:
    r = SESSION.get(url, params=params, timeout=timeout)
    r.raise_for_status()
    return r.json()


def db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS media (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          mode TEXT NOT NULL,
          source TEXT NOT NULL,
          source_id TEXT NOT NULL,
          source_url TEXT,
          local_path TEXT,
          title TEXT,
          author TEXT,
          place TEXT,
          taken_at TEXT,
          width INTEGER,
          height INTEGER,
          license TEXT,
          attribution_url TEXT,
          added_at TEXT NOT NULL,
          active INTEGER NOT NULL DEFAULT 1,
          UNIQUE(source, source_id)
        );
        CREATE INDEX IF NOT EXISTS idx_media_mode_active ON media(mode, active);
        CREATE TABLE IF NOT EXISTS shown (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          media_id INTEGER NOT NULL,
          shown_at TEXT NOT NULL,
          FOREIGN KEY(media_id) REFERENCES media(id)
        );
        CREATE INDEX IF NOT EXISTS idx_shown_media ON shown(media_id, shown_at);
        CREATE TABLE IF NOT EXISTS state (
          key TEXT PRIMARY KEY,
          value TEXT
        );
        """
    )
    return con


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def upsert_media(con: sqlite3.Connection, row: dict):
    cols = [
        "mode", "source", "source_id", "source_url", "local_path", "title", "author",
        "place", "taken_at", "width", "height", "license", "attribution_url", "added_at", "active"
    ]
    values = [row.get(c) for c in cols]
    con.execute(
        f"""
        INSERT INTO media ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})
        ON CONFLICT(source, source_id) DO UPDATE SET
          source_url=excluded.source_url,
          local_path=COALESCE(excluded.local_path, media.local_path),
          title=COALESCE(excluded.title, media.title),
          author=COALESCE(excluded.author, media.author),
          place=COALESCE(excluded.place, media.place),
          taken_at=COALESCE(excluded.taken_at, media.taken_at),
          width=COALESCE(excluded.width, media.width),
          height=COALESCE(excluded.height, media.height),
          license=COALESCE(excluded.license, media.license),
          attribution_url=COALESCE(excluded.attribution_url, media.attribution_url),
          active=excluded.active
        """,
        values,
    )


def sync_family() -> int:
    print("family: reading shared Google Photos album…", flush=True)
    if not ALBUM_URL:
        raise RuntimeError("GOOGLE_PHOTOS_SHARED_ALBUM is empty in .env")
    if not NODE22.exists():
        raise RuntimeError(f"Bundled Node 22 not found at {NODE22}; run update_v0_3.sh")

    p = subprocess.run(
        [str(NODE22), str(ALBUM_HELPER), ALBUM_URL],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=180,
    )
    if p.returncode != 0:
        raise RuntimeError(f"Google Photos parser failed:\n{p.stderr.strip()}")
    items = json.loads(p.stdout or "[]")

    con = db()
    # Mark current source rows inactive first; rows present in this snapshot are reactivated.
    con.execute("UPDATE media SET active=0 WHERE source='google_shared'")
    count = 0
    for item in items:
        if item.get("isVideo") is True:
            continue
        uid = item.get("uid")
        url = item.get("posterUrl") or item.get("url")
        if not uid or not url:
            continue
        stamp = item.get("imageUpdateDate") or item.get("albumAddDate")
        taken = None
        if stamp:
            taken = datetime.fromtimestamp(float(stamp) / 1000.0, timezone.utc).isoformat()
        upsert_media(
            con,
            {
                "mode": "photo",
                "source": "google_shared",
                "source_id": uid,
                "source_url": url,
                "local_path": None,
                "title": None,
                "author": None,
                "place": None,
                "taken_at": taken,
                "width": item.get("width"),
                "height": item.get("height"),
                "license": "private-shared-album",
                "attribution_url": None,  # keep the private shared-album URL only in .env
                "added_at": now_iso(),
                "active": 1,
            },
        )
        count += 1
    con.commit()
    con.close()
    return count


def _download(url: str, path: Path, timeout: int = 45):
    path.parent.mkdir(parents=True, exist_ok=True)
    r = SESSION.get(url, timeout=timeout)
    r.raise_for_status()
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(r.content)
    tmp.replace(path)


def count_mode(con: sqlite3.Connection, mode: str, source: str | None = None) -> int:
    if source:
        return con.execute(
            "SELECT COUNT(*) FROM media WHERE mode=? AND source=? AND active=1", (mode, source)
        ).fetchone()[0]
    return con.execute("SELECT COUNT(*) FROM media WHERE mode=? AND active=1", (mode,)).fetchone()[0]


def _sync_art_met(con: sqlite3.Connection, target: int) -> int:
    """Fallback art source: public-domain paintings by well-known artists from The Met."""
    have = count_mode(con, "abstract")
    need = max(0, target - have)
    if need == 0:
        return have

    artists = [
        "Claude Monet", "Vincent van Gogh", "Rembrandt", "Edgar Degas",
        "Pierre-Auguste Renoir", "Paul Cezanne", "Paul Gauguin", "Edouard Manet",
        "J. M. W. Turner", "Francisco Goya", "Johannes Vermeer", "El Greco",
        "Camille Pissarro", "Georges Seurat", "Henri Rousseau", "Gustave Courbet",
        "John Singer Sargent", "Winslow Homer", "Mary Cassatt", "Katsushika Hokusai",
    ]
    random.shuffle(artists)
    candidate_ids: list[int] = []

    print(f"art: building candidate pool from The Met (need {need})", flush=True)
    for artist in artists:
        if len(candidate_ids) >= max(need * 8, 160):
            break
        print(f"art: search {artist}", flush=True)
        try:
            payload = _get_json(
                "https://collectionapi.metmuseum.org/public/collection/v1/search",
                params={
                    "artistOrCulture": "true",
                    "hasImages": "true",
                    "medium": "Paintings",
                    "q": artist,
                },
                timeout=(8, 25),
            )
            ids = payload.get("objectIDs") or []
            random.shuffle(ids)
            candidate_ids.extend(ids[:25])
        except Exception as e:
            print(f"WARN: Met search for {artist!r} failed: {e}", file=sys.stderr)
            continue

    candidate_ids = list(dict.fromkeys(candidate_ids))
    random.shuffle(candidate_ids)
    added = 0

    for oid in candidate_ids:
        if added >= need:
            break
        sid = str(oid)
        if con.execute(
            "SELECT 1 FROM media WHERE source='met' AND source_id=?", (sid,)
        ).fetchone():
            continue
        try:
            a = _get_json(
                f"https://collectionapi.metmuseum.org/public/collection/v1/objects/{oid}",
                timeout=(8, 25),
            )
        except Exception:
            continue
        image_url = a.get("primaryImageSmall") or a.get("primaryImage")
        if not a.get("isPublicDomain") or not image_url:
            continue
        medium = (a.get("medium") or "").lower()
        object_name = (a.get("objectName") or "").lower()
        if "paint" not in medium and "paint" not in object_name:
            continue

        upsert_media(
            con,
            {
                "mode": "abstract",
                "source": "met",
                "source_id": sid,
                "source_url": image_url,
                "local_path": None,
                "title": a.get("title"),
                "author": a.get("artistDisplayName"),
                "place": None,
                "taken_at": a.get("objectDate"),
                "width": None,
                "height": None,
                "license": "Public Domain",
                "attribution_url": a.get("objectURL") or f"https://www.metmuseum.org/art/collection/search/{sid}",
                "added_at": now_iso(),
                "active": 1,
            },
        )
        con.commit()
        added += 1
        if added == 1 or added % 5 == 0 or added >= need:
            print(f"art: catalogued {added}/{need}", flush=True)
        time.sleep(0.15)

    total = count_mode(con, "abstract")
    print(f"art: done, {total} catalog works", flush=True)
    return total


def sync_art(target: int = ART_TARGET) -> int:
    """Grow the Art pool from The Met."""
    con = db()
    have = count_mode(con, "abstract")
    if have >= target:
        con.close()
        print(f"art: already have {have}/{target}", flush=True)
        return have
    try:
        return _sync_art_met(con, target)
    finally:
        con.close()


def _strip_html(text: str | None) -> str:
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def sync_nature(target: int = NATURE_TARGET) -> int:
    """Grow pool from Wikimedia Commons Featured pictures of landscapes."""
    con = db()
    have = count_mode(con, "nature", "commons")
    need = max(0, target - have)
    if need == 0:
        con.close()
        return have

    categories = [
        "Category:Featured pictures of landscapes",
        "Category:Featured pictures of mountains",
        "Category:Featured pictures of forests",
        "Category:Featured pictures of coasts",
        "Category:Featured pictures of bodies of water",
        "Category:Featured pictures of natural phenomena",
    ]
    random.shuffle(categories)
    added = 0
    print(f"nature: syncing Wikimedia Commons (need {need})", flush=True)

    for category in categories:
        if added >= need:
            break
        cont = None
        pages_seen = 0
        print(f"nature: category {category.removeprefix('Category:')}", flush=True)
        while added < need and pages_seen < 5:
            pages_seen += 1
            params = {
                "action": "query",
                "format": "json",
                "generator": "categorymembers",
                "gcmtitle": category,
                "gcmtype": "file",
                "gcmlimit": "50",
                "prop": "imageinfo",
                "iiprop": "url|size|extmetadata",
                "iiurlwidth": "1600",
            }
            if cont:
                params.update(cont)
            try:
                payload = _get_json(
                    "https://commons.wikimedia.org/w/api.php",
                    params=params,
                    timeout=(8, 30),
                )
            except Exception as e:
                print(f"WARN: Commons category request failed: {e}", file=sys.stderr)
                break
            entries = list(payload.get("query", {}).get("pages", {}).values())
            random.shuffle(entries)
            for p in entries:
                if added >= need:
                    break
                ii = (p.get("imageinfo") or [{}])[0]
                url = ii.get("thumburl") or ii.get("url")
                if not url:
                    continue
                title = p.get("title", "").removeprefix("File:")
                source_id = str(p.get("pageid") or title)
                exists = con.execute(
                    "SELECT id FROM media WHERE source='commons' AND source_id=?", (source_id,)
                ).fetchone()
                if exists:
                    continue
                meta = ii.get("extmetadata") or {}
                license_name = (meta.get("LicenseShortName") or {}).get("value", "")
                artist = _strip_html((meta.get("Artist") or {}).get("value"))
                desc = _strip_html((meta.get("ImageDescription") or {}).get("value"))
                upsert_media(
                    con,
                    {
                        "mode": "nature",
                        "source": "commons",
                        "source_id": source_id,
                        "source_url": url,
                        "local_path": None,
                        "title": desc or title,
                        "author": artist,
                        "place": title,
                        "taken_at": None,
                        "width": ii.get("width"),
                        "height": ii.get("height"),
                        "license": license_name,
                        "attribution_url": f"https://commons.wikimedia.org/wiki/{p.get('title','').replace(' ', '_')}",
                        "added_at": now_iso(),
                        "active": 1,
                    },
                )
                con.commit()
                added += 1
                if added == 1 or added % 10 == 0 or added >= need:
                    print(f"nature: catalogued {added}/{need}", flush=True)
                time.sleep(0.2)
            cont = payload.get("continue")
            if not cont:
                break
    total = count_mode(con, "nature", "commons")
    print(f"nature: done, {total} catalog images", flush=True)
    con.close()
    return total


def status():
    con = db()
    rows = con.execute(
        "SELECT mode,source,COUNT(*) n FROM media WHERE active=1 GROUP BY mode,source ORDER BY mode,source"
    ).fetchall()
    for row in rows:
        print(f"{row['mode']:10s} {row['source']:16s} {row['n']}")
    con.close()


def sync_all():
    jobs = [
        ("family", sync_family, "active album items"),
        ("art", sync_art, "catalog works"),
        ("nature", sync_nature, "catalog images"),
    ]
    failures = 0
    for label, fn, suffix in jobs:
        try:
            print(f"{label + ':':8s} {fn()} {suffix}")
        except Exception as e:
            failures += 1
            print(f"WARN: {label} sync failed: {e}", file=sys.stderr)
    if failures:
        print(f"sync completed with {failures} source warning(s)", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["all", "family", "art", "nature", "status"])
    args = parser.parse_args()
    try:
        if args.command == "all": sync_all()
        elif args.command == "family": print(sync_family())
        elif args.command == "art": print(sync_art())
        elif args.command == "nature": print(sync_nature())
        else: status()
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
