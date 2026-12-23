#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_ID="vedant.the-internet-print"
PLUGIN_DEST="${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/plugins/$PLUGIN_ID"
BIN_DIR="$HOME/.local/bin"
LIB_DIR="$HOME/.local/lib/the-internet-print"
HOST_NAME="site.theinternetprint.omarchy"
CHROMIUM_EXT_ID="iebnaebhikjibmnibiokfakmpjclmigf"
FIREFOX_EXT_ID="the-internet-print@omarchy.local"
BINDINGS_LUA="${XDG_CONFIG_HOME:-$HOME/.config}/hypr/bindings.lua"
SKIP_SHORTCUTS=0
EXTRA_EXT_ID=""
ENABLE_MORNING=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-shortcuts) SKIP_SHORTCUTS=1; shift ;;
    --extra-extension-id) EXTRA_EXT_ID="${2:-}"; shift 2 ;;
    --enable-morning) ENABLE_MORNING=1; shift ;;
    -h|--help)
      echo "Usage: ./install.sh [--skip-shortcuts] [--extra-extension-id <id>] [--enable-morning]"
      exit 0
      ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

echo "==> Installing The Internet Print for Omarchy"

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

# 2. Detect installed browsers
DETECTED_BROWSERS=()
for pair in \
  "chromium:Chromium" \
  "google-chrome:Google Chrome" \
  "google-chrome-stable:Google Chrome" \
  "brave:Brave" \
  "brave-browser:Brave" \
  "microsoft-edge:Microsoft Edge" \
  "microsoft-edge-stable:Microsoft Edge" \
  "firefox:Firefox" \
  "zen-browser:Zen Browser"; do
  bin="${pair%%:*}"
  label="${pair#*:}"
  if command -v "$bin" >/dev/null 2>&1; then
    DETECTED_BROWSERS+=("$label ($bin)")
  fi
done
if [[ ${#DETECTED_BROWSERS[@]} -gt 0 ]]; then
  echo "  • Detected browsers: ${DETECTED_BROWSERS[*]}"
else
  echo "  • Detected browsers: none on PATH (installing manifests for all supported browsers)"
fi

# 3. Install Omarchy plugin files
echo "==> Installing plugin to $PLUGIN_DEST"
mkdir -p "$PLUGIN_DEST"
rm -rf "$PLUGIN_DEST/assets" "$PLUGIN_DEST/backend"
cp -a "$REPO_DIR/plugin/." "$PLUGIN_DEST/"
chmod +x "$PLUGIN_DEST/backend/tip_cli.py"

if command -v omarchy >/dev/null 2>&1; then
  echo "==> Validating plugin manifest"
  omarchy plugin validate "$PLUGIN_DEST"
fi

# 4. Install CLI & Native Messaging Host
echo "==> Installing tip-cli and native messaging host"
mkdir -p "$BIN_DIR" "$LIB_DIR"
cp "$REPO_DIR/native-host/tip_native_host.py" "$LIB_DIR/tip_native_host.py"
chmod +x "$LIB_DIR/tip_native_host.py"

cat > "$BIN_DIR/tip-cli" <<EOF
#!/usr/bin/env bash
exec python3 "$PLUGIN_DEST/backend/tip_cli.py" "\$@"
EOF
chmod +x "$BIN_DIR/tip-cli"

# Copy browser extensions to a stable user-accessible path for easy loading
EXT_DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/the-internet-print/browser-extension"
mkdir -p "$EXT_DATA_DIR"
rm -rf "$EXT_DATA_DIR/chromium" "$EXT_DATA_DIR/firefox"
cp -a "$REPO_DIR/browser-extension/." "$EXT_DATA_DIR/"

# 5. Install Native Messaging Host manifests for Chromium-family & Firefox/Zen
write_chromium_manifest() {
  local dir="$1"
  mkdir -p "$dir"
  local origins="\"chrome-extension://$CHROMIUM_EXT_ID/\""
  if [[ -n "$EXTRA_EXT_ID" ]]; then
    origins="$origins, \"chrome-extension://$EXTRA_EXT_ID/\""
  fi
  cat > "$dir/$HOST_NAME.json" <<EOF
{
  "name": "$HOST_NAME",
  "description": "The Internet Print Omarchy local collection bridge",
  "path": "$LIB_DIR/tip_native_host.py",
  "type": "stdio",
  "allowed_origins": [
    $origins
  ]
}
EOF
}

write_firefox_manifest() {
  local dir="$1"
  mkdir -p "$dir"
  cat > "$dir/$HOST_NAME.json" <<EOF
{
  "name": "$HOST_NAME",
  "description": "The Internet Print Omarchy local collection bridge",
  "path": "$LIB_DIR/tip_native_host.py",
  "type": "stdio",
  "allowed_extensions": [
    "$FIREFOX_EXT_ID"
  ]
}
EOF
}

write_chromium_manifest "$HOME/.config/chromium/NativeMessagingHosts"
write_chromium_manifest "$HOME/.config/google-chrome/NativeMessagingHosts"
write_chromium_manifest "$HOME/.config/BraveSoftware/Brave-Browser/NativeMessagingHosts"
write_chromium_manifest "$HOME/.config/microsoft-edge/NativeMessagingHosts"
write_firefox_manifest "$HOME/.mozilla/native-messaging-hosts"
if [[ -d "$HOME/.config/zen" || -d "$HOME/.zen" ]] || command -v zen-browser >/dev/null 2>&1; then
  write_firefox_manifest "$HOME/.config/zen/native-messaging-hosts"
fi

echo "  • Registered native messaging host '$HOST_NAME' (Chromium ID: $CHROMIUM_EXT_ID, Gecko ID: $FIREFOX_EXT_ID)"

# 6. Initialize local SQLite database & state snapshot
"$BIN_DIR/tip-cli" status >/dev/null

# 7. Sync systemd user timer for automatic morning delivery
if [[ "$ENABLE_MORNING" -eq 1 ]]; then
  "$BIN_DIR/tip-cli" settings-set --json '{"autoDelivery": true}' >/dev/null
else
  "$BIN_DIR/tip-cli" sync-timer >/dev/null
fi

# 8. Register safe, conflict-free Hyprland shortcuts in ~/.config/hypr/bindings.lua
if [[ "$SKIP_SHORTCUTS" -eq 0 && -f "$BINDINGS_LUA" ]]; then
  echo "==> Checking Hyprland shortcuts in $BINDINGS_LUA"
  MARKER_START="-- >>> omarchy-the-internet-print >>>"
  MARKER_END="-- <<< omarchy-the-internet-print <<<"
  if grep -qF -- "$MARKER_START" "$BINDINGS_LUA"; then
    echo "  • Shortcuts block already present in $BINDINGS_LUA (leaving intact)"
  else
    EXISTING_KEYS="$(omarchy menu keybindings --print 2>/dev/null || true)"
    BLOCK_LINES=("$MARKER_START")
    add_if_free() {
      local combo="$1"
      local label="$2"
      local cmd="$3"
      # Normalize for conflict check ("SUPER + ALT + P" -> "SUPER ALT + P")
      local normalized
      normalized="$(echo "$combo" | sed -E 's/SUPER \+ SHIFT \+ CTRL \+ P/SUPER SHIFT CTRL + P/; s/SUPER \+ SHIFT \+ ALT \+ P/SUPER SHIFT ALT + P/; s/SUPER \+ CTRL \+ ALT \+ P/SUPER CTRL ALT + P/; s/SUPER \+ ALT \+ P/SUPER ALT + P/')"
      if echo "$EXISTING_KEYS" | grep -qiF "$normalized"; then
        echo "  ! Skipping shortcut $combo (already bound)"
      else
        BLOCK_LINES+=("o.bind(\"$combo\", \"$label\", \"$cmd\")")
        echo "  • Binding $combo → $label"
      fi
    }
    add_if_free "SUPER + ALT + P" "The Internet Print panel" "omarchy-shell shell toggle $PLUGIN_ID"
    add_if_free "SUPER + SHIFT + ALT + P" "Add clipboard URL to The Print" "$BIN_DIR/tip-cli add-clipboard --notify"
    add_if_free "SUPER + CTRL + ALT + P" "Open latest newspaper" "$BIN_DIR/tip-cli open-latest --notify"
    add_if_free "SUPER + SHIFT + CTRL + P" "Generate new newspaper" "$BIN_DIR/tip-cli generate --notify"
    BLOCK_LINES+=("$MARKER_END")

    if [[ ${#BLOCK_LINES[@]} -gt 2 ]]; then
      {
        echo ""
        printf '%s\n' "${BLOCK_LINES[@]}"
      } >> "$BINDINGS_LUA"
      if command -v hyprctl >/dev/null 2>&1; then
        hyprctl reload >/dev/null 2>&1 || true
      fi
    fi
  fi
fi

# 9. Enable plugin & place on Omarchy bar
if command -v omarchy >/dev/null 2>&1; then
  echo "==> Enabling plugin on Omarchy bar"
  omarchy plugin enable "$PLUGIN_ID" 2>/dev/null || true
  omarchy bar put "$PLUGIN_ID" --section right --before omarchy.bluetooth 2>/dev/null || omarchy bar put "$PLUGIN_ID" 2>/dev/null || true
fi

echo ""
echo "✓ Installation complete!"
echo ""
echo "Remaining browser approval step (load unpacked companion extension):"
echo "  • Chromium / Chrome / Brave / Edge:"
echo "      1. Open chrome://extensions"
echo "      2. Enable 'Developer mode'"
echo "      3. Click 'Load unpacked' and select:"
echo "         $EXT_DATA_DIR/chromium"
echo "      4. Pin 'The Internet Print' to the toolbar — click once on any article!"
echo "  • Firefox / Zen Browser:"
echo "      1. Open about:debugging#/runtime/this-firefox"
echo "      2. Click 'Load Temporary Add-on…' and select:"
echo "         $EXT_DATA_DIR/firefox/manifest.json"
echo ""
