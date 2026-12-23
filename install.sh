#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_ID="vedant.the-internet-print"
PLUGIN_DEST="${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/plugins/$PLUGIN_ID"
BIN_DIR="$HOME/.local/bin"
BINDINGS_LUA="${XDG_CONFIG_HOME:-$HOME/.config}/hypr/bindings.lua"
SKIP_SHORTCUTS=0
ENABLE_MORNING=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-shortcuts) SKIP_SHORTCUTS=1; shift ;;
    --enable-morning) ENABLE_MORNING=1; shift ;;
    -h|--help)
      echo "Usage: ./install.sh [--skip-shortcuts] [--enable-morning]"
      exit 0
      ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

echo "==> Installing The Internet Print (100% Native Omarchy Plugin)"

# 1. Detect Omarchy version & prerequisites
if command -v omarchy >/dev/null 2>&1; then
  OMARCHY_VER="$(omarchy version 2>/dev/null || echo 'unknown')"
  echo "  • Detected Omarchy: $OMARCHY_VER"
else
  echo "  ! Warning: 'omarchy' CLI not found on PATH; continuing with file installation."
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required." >&2
  exit 1
fi

# 2. Install Omarchy plugin files
echo "==> Installing plugin to $PLUGIN_DEST"
python3 - "$REPO_DIR" "$PLUGIN_DEST" <<'PYTHON'
import sys
from pathlib import Path

src, dest = map(Path, sys.argv[1:])
sys.path.insert(0, str(src / "backend"))
from local_files import atomic_replace, ensure_directory, revision

files = [*src.glob("assets/*"), *sorted(src.glob("backend/*.py")), *src.glob("*.qml"), src / "manifest.json"]
pending = []
for source in files:
    if source.is_symlink() or not source.is_file():
        raise SystemExit(f"Unexpected plugin source: {source}")
    target = dest / source.relative_to(src)
    ensure_directory(target.parent)
    pending.append((source, target, revision(target)))
for source, target, before in pending:
    atomic_replace(target, source.read_bytes(), 0o755 if source.name == "tip_cli.py" else 0o644, expected=before)
PYTHON

if command -v omarchy >/dev/null 2>&1; then
  echo "==> Validating plugin manifest"
  omarchy plugin validate "$PLUGIN_DEST"
fi

# 3. Install tip-cli wrapper
echo "==> Installing tip-cli to $BIN_DIR/tip-cli"
python3 "$PLUGIN_DEST/backend/tip_cli.py" install-wrapper
"$BIN_DIR/tip-cli" status >/dev/null

if [[ "$ENABLE_MORNING" -eq 1 ]]; then
  "$BIN_DIR/tip-cli" settings-set --json '{"autoDelivery": true}'
elif "$BIN_DIR/tip-cli" settings-get | python3 -c 'import json, sys; sys.exit(0 if json.load(sys.stdin)["autoDelivery"] else 1)'; then
  "$BIN_DIR/tip-cli" sync-timer
fi

if [[ "$SKIP_SHORTCUTS" -eq 0 && ( -e "$BINDINGS_LUA" || -L "$BINDINGS_LUA" ) ]]; then
  echo "==> Configuring Hyprland shortcuts in $BINDINGS_LUA"
  "$BIN_DIR/tip-cli" install-shortcuts
fi

# 4. Enable plugin & place on Omarchy bar
if command -v omarchy >/dev/null 2>&1; then
  echo "==> Enabling plugin on Omarchy bar"
  omarchy plugin enable "$PLUGIN_ID" 2>/dev/null || true
  omarchy bar put "$PLUGIN_ID" --section right --before omarchy.bluetooth 2>/dev/null || omarchy bar put "$PLUGIN_ID" 2>/dev/null || true
fi

echo ""
echo "✓ Installation complete — 100% native, zero browser extensions required!"
echo ""
echo "Open the Reader’s Guide in the panel to check your shortcuts."
echo ""
