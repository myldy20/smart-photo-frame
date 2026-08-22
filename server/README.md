# Server

FastAPI backend for the Smart Photo Frame.

Runtime files (`.env`, SQLite database, downloaded media, view cache, Python venv and Node modules) are deliberately excluded from Git.

The shared-album collector uses a small local Node 22 runtime because the parser package currently requires a newer Node than some LTS server distributions provide. `scripts/install-server.sh` installs that runtime locally under `/opt/photoframe/node_modules`; it does not replace the system Node installation.

Source sync is designed to be resilient: Photo, Art and Nature are independent collectors, and image bytes are downloaded lazily as items are shown instead of eagerly mirroring the source libraries.
