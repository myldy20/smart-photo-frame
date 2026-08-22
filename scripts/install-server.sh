#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/photoframe}"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SERVER_SRC="$REPO_ROOT/server"
RUN_USER="${SUDO_USER:-$USER}"

echo "Installing Smart Photo Frame server to $APP_DIR"

sudo mkdir -p "$APP_DIR"
sudo cp "$SERVER_SRC"/*.py "$APP_DIR/"
sudo cp "$SERVER_SRC"/shared_album.mjs "$APP_DIR/"
sudo cp "$SERVER_SRC"/requirements.txt "$APP_DIR/"
sudo cp "$SERVER_SRC"/package.json "$APP_DIR/"

if [[ ! -f "$APP_DIR/.env" ]]; then
  sudo cp "$SERVER_SRC/.env.example" "$APP_DIR/.env"
  echo "Created $APP_DIR/.env from the public example. Edit it before source sync."
fi

sudo chown -R "$RUN_USER:$RUN_USER" "$APP_DIR"
chmod 600 "$APP_DIR/.env" 2>/dev/null || true

if [[ ! -x "$APP_DIR/.venv/bin/python" ]]; then
  python3 -m venv "$APP_DIR/.venv"
fi
"$APP_DIR/.venv/bin/pip" install --upgrade pip
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"

cd "$APP_DIR"
npm install --omit=dev

for unit in photoframe.service photoframe-sync.service photoframe-sync.timer; do
  sed "s/__USER__/$RUN_USER/g" "$SERVER_SRC/systemd/$unit" | sudo tee "/etc/systemd/system/$unit" >/dev/null
done

sudo systemctl daemon-reload
sudo systemctl enable --now photoframe.service
sudo systemctl enable --now photoframe-sync.timer

for _ in $(seq 1 30); do
  if curl -fsS --max-time 2 http://127.0.0.1:8765/health >/dev/null 2>&1; then
    echo "Backend is ready:"
    curl -fsS http://127.0.0.1:8765/health
    echo
    exit 0
  fi
  sleep 1
done

echo "Backend did not become ready in 30 seconds" >&2
sudo systemctl status photoframe --no-pager || true
exit 1
