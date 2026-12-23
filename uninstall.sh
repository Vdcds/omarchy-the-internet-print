#!/usr/bin/env bash
set -euo pipefail

PLUGIN_ID="vedant.the-internet-print"
PLUGIN_DEST="${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/plugins/$PLUGIN_ID"
BIN_DIR="$HOME/.local/bin"
LIB_DIR="$HOME/.local/lib/the-internet-print"
HOST_NAME="site.theinternetprint.omarchy"
BINDINGS_LUA="${XDG_CONFIG_HOME:-$HOME/.config}/hypr/bindings.lua"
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

# 1. Disable & remove Omarchy plugin
if command -v omarchy >/dev/null 2>&1; then
  omarchy plugin disable "$PLUGIN_ID" 2>/dev/null || true
fi
rm -rf "$PLUGIN_DEST"

# 2. Disable & remove systemd user timer/service
if command -v systemctl >/dev/null 2>&1; then
  systemctl --user disable --now the-internet-print-morning.timer 2>/dev/null || true
  systemctl --user stop the-internet-print-morning.service 2>/dev/null || true
fi
rm -f \
  "$HOME/.config/systemd/user/the-internet-print-morning.timer" \
  "$HOME/.config/systemd/user/the-internet-print-morning.service"
if command -v systemctl >/dev/null 2>&1; then
  systemctl --user daemon-reload 2>/dev/null || true
fi

# 3. Remove CLI, native host, and browser native messaging manifests
rm -f "$BIN_DIR/tip-cli"
rm -rf "$LIB_DIR"
rm -f \
  "$HOME/.config/chromium/NativeMessagingHosts/$HOST_NAME.json" \
  "$HOME/.config/google-chrome/NativeMessagingHosts/$HOST_NAME.json" \
  "$HOME/.config/BraveSoftware/Brave-Browser/NativeMessagingHosts/$HOST_NAME.json" \
  "$HOME/.config/microsoft-edge/NativeMessagingHosts/$HOST_NAME.json" \
  "$HOME/.mozilla/native-messaging-hosts/$HOST_NAME.json" \
  "$HOME/.config/zen/native-messaging-hosts/$HOST_NAME.json"

# 4. Cleanly remove only our managed shortcut block from ~/.config/hypr/bindings.lua
if [[ -f "$BINDINGS_LUA" ]] && grep -qF -- "-- >>> omarchy-the-internet-print >>>" "$BINDINGS_LUA"; then
  python3 - "$BINDINGS_LUA" <<'PY'
import sys
from pathlib import Path
p = Path(sys.argv[1])
lines = p.read_text(encoding="utf-8").splitlines(keepends=True)
out = []
skip = False
for line in lines:
    if line.strip() == "-- >>> omarchy-the-internet-print >>>":
        skip = True
        continue
    if line.strip() == "-- <<< omarchy-the-internet-print <<<":
        skip = False
        continue
    if not skip:
        out.append(line)
# Trim trailing duplicate blank lines left behind
while len(out) >= 2 and out[-1].strip() == "" and out[-2].strip() == "":
    out.pop()
p.write_text("".join(out), encoding="utf-8")
PY
  if command -v hyprctl >/dev/null 2>&1; then
    hyprctl reload >/dev/null 2>&1 || true
  fi
fi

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
