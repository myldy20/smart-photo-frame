#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/photoframe}"

echo "Cleaning obsolete Smart Photo Frame development artifacts"

# Old OAuth/Ambient experiment: no longer used by the shared-album architecture.
if [[ -f "$APP_DIR/.env" ]]; then
  sed -i \
    -e '/^GOOGLE_CLIENT_ID=/d' \
    -e '/^GOOGLE_CLIENT_SECRET=/d' \
    -e '/^PHOTOFRAME_DISPLAY_NAME=/d' \
    "$APP_DIR/.env"
  chmod 600 "$APP_DIR/.env"
fi
rm -f \
  "$APP_DIR/google_tokens.json" \
  "$APP_DIR/google_device.json" \
  "$APP_DIR/google_sources.json" \
  "$APP_DIR/google_photos.py" \
  "$APP_DIR/.env.cleanup-backup"

# Python build noise.
find "$APP_DIR" -type d -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null || true
find "$APP_DIR" -maxdepth 1 -type f -name '*.bak.*' -mtime +7 -delete 2>/dev/null || true

# Temporary bundles used during development. Keep the live /opt/photoframe tree.
find "$HOME" -maxdepth 1 -type f \( -name 'photoframe_server_v*.zip' -o -name 'photoframe_v0_1.zip' \) -print -delete
find "$HOME" -maxdepth 1 -type d \( -name 'photoframe_server_v*' -o -name 'photoframe_v0_1' \) -print -exec rm -rf {} +

echo "Done. Live data, .env shared-album link, SQLite library, media cache, venv and Node runtime were preserved."
