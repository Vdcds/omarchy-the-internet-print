# The Internet Print for Omarchy

> **Bookmark the internet. Print it tomorrow.**

A 100% native Omarchy bar plugin for [The Internet Print](https://theinternetprint.site) — **no browser extension, no Electron, no AI subscription, no extra backend**. Press **`Alt + P`** anywhere on your Omarchy desktop to save the active article from any browser (or highlighted/copied URL), manage your collection from a broadsheet-styled Omarchy bar panel, and generate a typeset, printable newspaper via The Internet Print's live MCP API.

![The Internet Print Omarchy plugin preview](preview.png)

## Installation

### Option 1: Install via Omarchy Plugin CLI (Recommended)

```bash
omarchy plugin add https://github.com/Vdcds/omarchy-the-internet-print --enable
```

Click the newspaper icon on your bar — the built-in **Reader's Guide** modal walks through every keybind and lets you enable the universal `Alt + P` Hyprland shortcuts in one click (your `~/.config/hypr/bindings.lua` is never modified without your consent).

### Option 2: Install from Source

```bash
git clone https://github.com/Vdcds/omarchy-the-internet-print.git
cd omarchy-the-internet-print
./install.sh
```

## Dependencies

All dependencies ship standard on Omarchy 4.5 / 4.6+:
- `python3` (standard library only — zero pip packages required)
- `wl-clipboard` (`wl-paste` / `wl-copy`) for Wayland clipboard and primary selection capture
- `hyprctl` (Hyprland) for native active-browser URL capture via `Alt + P`
- `systemd --user` (optional, only if you enable Automatic Morning Delivery)

## Features

- **Universal Native `Alt + P` Capture (Zero Browser Extensions)**:
  - Works in **any browser** on Omarchy (Chromium, Chrome, Brave, Edge, Firefox, Zen, Vivaldi, LibreWolf, etc.) — grabs the active tab URL & title natively via Hyprland while preserving your existing clipboard.
  - Works **outside browsers too** — captures any highlighted URL (Wayland primary selection) or copied URL (clipboard).
  - Instant feedback: writes immediately to SQLite (updating your bar count in milliseconds), shows a native Omarchy notification with **Undo**, and keeps the browser title when available. Reading time defaults to a three-minute estimate until text is available.
- **First-Run Reader's Guide & Keybinds Modal**: Automatically greets new installers with all keybinds and one-click shortcut setup (reopen anytime via **Keybinds** or `?`).
- **Native Omarchy Bar Widget**: Crisp monochrome newspaper icon adapting to Omarchy's bar ink color, optional article count, subtle accent dot when a new edition is ready, left-click panel toggle, and right-click preferences.
- **Broadsheet Panel**: Classic blackletter masthead (`Chomsky`), editorial serif headlines (`Source Serif 4`), hairline rules, instant Omarchy theme adaptation, full keyboard navigation, reorder/remove/undo, multi-URL paste, and inline article preview.
- **Three Newspaper Modes**:
  - **My Print (Default)**: Strictly your collected articles in your exact order (auto-batched in parts of 10 when collecting >10 articles).
  - **Morning Edition**: Prioritizes your collected articles and tops up with fresh headlines from your preferred topics.
  - **Discover**: Browse live headlines across AI, Hacker News, Tech, Politics, Economy, Pop culture, हिन्दी, and custom subreddits, adding stories in one click.
- **Automatic Morning Delivery**: Optional persistent `systemd --user` timer (default `08:00` local time) with missed-run catch-up on next login, daily deduplication, failure preservation, and interactive Omarchy notifications.
- **Archive & Offline Access**: Local edition history with story lists, shareable links, and cached offline HTML copies.

## Default Desktop Shortcuts

Registered safely inside a delimited block in `~/.config/hypr/bindings.lua` only when you approve via the onboarding modal or run `./install.sh` (never overwrites existing bindings):

| Shortcut | Action |
|---|---|
| `Alt + P` | Add current browser article (or selected/copied URL) to The Print |
| `Super + Alt + P` | Toggle The Internet Print panel |
| `Super + Shift + Alt + P` | Add article URL from clipboard |
| `Super + Ctrl + Alt + P` | Open latest generated newspaper |
| `Super + Shift + Ctrl + P` | Generate a new edition |

## Privacy & Data Handling

- **Local-first**: Collected articles, extracted text, and edition archives live in `~/.local/share/the-internet-print/collection.db`. The data directory is owner-only (0700). SQLite files and offline HTML use 0600. Opening the collection repairs older permissions.
- **Zero passive tracking**: Nothing runs in your browser and nothing monitors browsing history. URLs are only read at the exact moment you press `Alt + P` or paste a link.
- Saving a tab, pasting links, and opening a saved item in the panel make no network requests. **Fetch preview** (CLI `retry-import ID`) sends that one URL to your configured MCP service to retrieve readable text.
- Manual and scheduled generation send selected URLs and edition preferences to that service (default `https://theinternetprint.site/api/mcp`) and return a shareable edition link. Saved excerpts stay local. Discover sends topic requests without your collection.

## Local safeguards

- MCP requests accept at most 4 MiB and reject redirects. Set the endpoint to the final API URL. Generation has a 75-second network deadline and a 90-second panel watchdog. Check Archive before retrying a timeout.
- The installer and Reader’s Guide refuse symlinked configuration destinations, including parent directories. They preserve existing keybindings and stop if the file changes during an update. If you manage bindings through symlinks, use `./install.sh --skip-shortcuts` and configure your shortcuts manually.
- Morning delivery starts only after systemd confirms that the timer is enabled and active. If a schedule change fails, local delivery stays paused even if the old timer still fires. Open Preferences, check the delivery switch and time, and save to retry.

## Removal

If installed via `omarchy plugin add`:

```bash
omarchy plugin remove vedant.the-internet-print
```

If you also installed Hyprland shortcuts or installed from source:

```bash
./uninstall.sh          # Removes plugin, timer, CLI, and managed shortcuts; preserves your articles & archive
./uninstall.sh --purge  # Also deletes ~/.local/share/the-internet-print, config, and cache
```

## License

MIT License — see [LICENSE](LICENSE). Bundled fonts (`Chomsky`, `Source Serif 4`) are open-source under the SIL Open Font License 1.1.
