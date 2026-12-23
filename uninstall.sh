#!/usr/bin/env bash
set -euo pipefail

PLUGIN_ID="vedant.the-internet-print"
PLUGIN_DEST="${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/plugins/$PLUGIN_ID"
BIN_DIR="$HOME/.local/bin"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PURGE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --purge) PURGE=1; shift ;;
    -h|--help)
      echo "Usage: ./uninstall.sh [--purge]"
      echo "  Default preserves your collected articles, settings, and newspaper archive."
      echo "  Pass --purge to also delete local data, config, and cache."
      exit 0
      ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

echo "==> Uninstalling The Internet Print for Omarchy"

# Validate destinations before removing any files, and use the same locked
# configuration updates as the in-panel installer.
python3 - "$REPO_DIR" "$PLUGIN_DEST" "$BIN_DIR" <<'PYTHON'
import sys
from pathlib import Path

src, dest, bin_dir = map(Path, sys.argv[1:])
sys.path.insert(0, str(src / "backend"))
from local_files import ensure_directory, owned_file

ensure_directory(dest.parent)
if dest.is_symlink():
    raise SystemExit(f"Refusing to uninstall through a symlink: {dest}")
ensure_directory(bin_dir)
owned_file(bin_dir / "tip-cli")
PYTHON
python3 "$REPO_DIR/backend/tip_cli.py" remove-timer
python3 "$REPO_DIR/backend/tip_cli.py" remove-shortcuts

if command -v omarchy >/dev/null 2>&1; then
  omarchy plugin disable "$PLUGIN_ID" 2>/dev/null || true
fi
rm -rf "$PLUGIN_DEST"
rm -f "$BIN_DIR/tip-cli"

# 5. Preserve personal articles & archive unless --purge requested
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/the-internet-print"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/the-internet-print"
CACHE_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/the-internet-print"

if [[ "$PURGE" -eq 1 ]]; then
  rm -rf "$DATA_DIR" "$CONFIG_DIR" "$CACHE_DIR"
  echo "  • Purged personal articles, archives, config, and cache."
else
  echo "  • Preserved your collected articles and archive in: $DATA_DIR"
  echo "    (Run './uninstall.sh --purge' to delete personal data.)"
fi

echo "✓ Uninstalled The Internet Print."
