#!/usr/bin/env bash
set -euo pipefail

TARGET="${1:-$HOME/Downloads}"
APPLY="${2:-}"

mapfile_cmd() { :; }

matches=()
while IFS= read -r -d '' p; do matches+=("$p"); done < <(
  find "$TARGET" -maxdepth 1 \
    \( -name 'photoframe_server_v*.zip' -o -name 'photoframe_server_v*' -o -name 'photoframe_v0_1.zip' -o -name 'photoframe_v0_1' \) \
    -print0 2>/dev/null
)

if [[ ${#matches[@]} -eq 0 ]]; then
  echo "Nothing to clean in $TARGET"
  exit 0
fi

printf 'Found:\n'
printf '  %s\n' "${matches[@]}"

if [[ "$APPLY" != "--apply" ]]; then
  echo
  echo "Dry run only. Re-run with: $0 \"$TARGET\" --apply"
  exit 0
fi

rm -rf -- "${matches[@]}"
echo "Removed ${#matches[@]} development bundle(s)."
