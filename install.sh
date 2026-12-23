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
mkdir -p "$PLUGIN_DEST"
rm -rf "$PLUGIN_DEST/assets" "$PLUGIN_DEST/backend"
cp "$REPO_DIR/manifest.json" "$PLUGIN_DEST/"
cp "$REPO_DIR"/*.qml "$PLUGIN_DEST/"
cp -a "$REPO_DIR/assets" "$PLUGIN_DEST/"
cp -a "$REPO_DIR/backend" "$PLUGIN_DEST/"
chmod +x "$PLUGIN_DEST/backend/tip_cli.py"

if command -v omarchy >/dev/null 2>&1; then
  echo "==> Validating plugin manifest"
  omarchy plugin validate "$PLUGIN_DEST"
fi

# 3. Install tip-cli wrapper
echo "==> Installing tip-cli to $BIN_DIR/tip-cli"
mkdir -p "$BIN_DIR"
cat > "$BIN_DIR/tip-cli" <<EOF
#!/usr/bin/env bash
exec python3 "$PLUGIN_DEST/backend/tip_cli.py" "\$@"
EOF
chmod +x "$BIN_DIR/tip-cli"

# 4. Initialize local SQLite database & state snapshot
"$BIN_DIR/tip-cli" status >/dev/null

# 5. Sync systemd user timer for optional automatic morning delivery
if [[ "$ENABLE_MORNING" -eq 1 ]]; then
  "$BIN_DIR/tip-cli" settings-set --json '{"autoDelivery": true}' >/dev/null
else
  "$BIN_DIR/tip-cli" sync-timer >/dev/null
fi

# 6. Register safe, conflict-free Hyprland shortcuts in ~/.config/hypr/bindings.lua
if [[ "$SKIP_SHORTCUTS" -eq 0 && -f "$BINDINGS_LUA" ]]; then
  echo "==> Configuring Hyprland shortcuts in $BINDINGS_LUA"
  MARKER_START="-- >>> omarchy-the-internet-print >>>"
  MARKER_END="-- <<< omarchy-the-internet-print <<<"

  # Remove our previous managed block if reinstalling/upgrading, without touching user bindings
  if grep -qF -- "$MARKER_START" "$BINDINGS_LUA"; then
    python3 - "$BINDINGS_LUA" <<'PY'
import sys
from pathlib import Path
p = Path(sys.argv[1])
lines = p.read_text(encoding="utf-8").splitlines(keepends=True)
out, skip = [], False
for line in lines:
    if line.strip() == "-- >>> omarchy-the-internet-print >>>":
        skip = True; continue
    if line.strip() == "-- <<< omarchy-the-internet-print <<<":
        skip = False; continue
    if not skip:
        out.append(line)
while len(out) >= 2 and out[-1].strip() == "" and out[-2].strip() == "":
    out.pop()
p.write_text("".join(out), encoding="utf-8")
PY
    if command -v omarchy >/dev/null 2>&1; then
      omarchy restart hyprctl >/dev/null 2>&1 || true
    elif command -v hyprctl >/dev/null 2>&1; then
      hyprctl reload >/dev/null 2>&1 || true
    fi
  fi

  EXISTING_KEYS="$(omarchy menu keybindings --print 2>/dev/null || true)"
  BLOCK_LINES=("$MARKER_START")

  add_if_free() {
    local combo="$1"
    local check_pattern="$2"
    local label="$3"
    local cmd="$4"
    if echo "$EXISTING_KEYS" | grep -qiE "$check_pattern"; then
      echo "  ! Skipping shortcut $combo (already bound)"
    else
      BLOCK_LINES+=("o.bind(\"$combo\", \"$label\", \"$cmd\")")
      echo "  • Binding $combo → $label"
    fi
  }

  add_if_free "ALT + P" "^ALT \+ P[[:space:]]" "Add to The Print" "$BIN_DIR/tip-cli clip-universal --notify"
  add_if_free "SUPER + ALT + P" "^SUPER ALT \+ P[[:space:]]" "The Internet Print panel" "omarchy-shell shell toggle $PLUGIN_ID"
  add_if_free "SUPER + SHIFT + ALT + P" "^SUPER SHIFT ALT \+ P[[:space:]]" "Add clipboard URL to The Print" "$BIN_DIR/tip-cli add-clipboard --notify"
  add_if_free "SUPER + CTRL + ALT + P" "^SUPER CTRL ALT \+ P[[:space:]]" "Open latest newspaper" "$BIN_DIR/tip-cli open-latest --notify"
  add_if_free "SUPER + SHIFT + CTRL + P" "^SUPER SHIFT CTRL \+ P[[:space:]]" "Generate new newspaper" "$BIN_DIR/tip-cli generate --notify"
  BLOCK_LINES+=("$MARKER_END")

  if [[ ${#BLOCK_LINES[@]} -gt 2 ]]; then
    {
      echo ""
      printf '%s\n' "${BLOCK_LINES[@]}"
    } >> "$BINDINGS_LUA"
    if command -v omarchy >/dev/null 2>&1; then
      omarchy restart hyprctl >/dev/null 2>&1 || true
    elif command -v hyprctl >/dev/null 2>&1; then
      hyprctl reload >/dev/null 2>&1 || true
    fi
  fi
fi

# 7. Enable plugin & place on Omarchy bar
if command -v omarchy >/dev/null 2>&1; then
  echo "==> Enabling plugin on Omarchy bar"
  omarchy plugin enable "$PLUGIN_ID" 2>/dev/null || true
  omarchy bar put "$PLUGIN_ID" --section right --before omarchy.bluetooth 2>/dev/null || omarchy bar put "$PLUGIN_ID" 2>/dev/null || true
fi

echo ""
echo "✓ Installation complete — 100% native, zero browser extensions required!"
echo ""
echo "Press Alt+P on any browser tab (Chromium, Chrome, Brave, Edge, Firefox, Zen, etc.)"
echo "or on any highlighted/copied URL to add it instantly to The Internet Print."
echo ""
