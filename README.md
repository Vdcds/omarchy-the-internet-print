# The Internet Print for Omarchy

> **Bookmark the internet. Print it tomorrow.**

A 100% native Omarchy bar plugin for [The Internet Print](https://theinternetprint.site) — **no browser extension, no Electron, no AI subscription, no extra backend**. Press **`Alt + P`** anywhere on your Omarchy desktop to save the active article from any browser (or highlighted/copied URL), manage your collection from a broadsheet-styled Omarchy bar panel, and generate a typeset, printable newspaper via The Internet Print's live MCP API.

## Architecture

```
Universal Alt+P shortcut (Hyprland activewindow + sendshortcut / Wayland selection / clipboard)
       ↓
Local SQLite store (~/.local/share/the-internet-print/collection.db)
       ↓  Atomic state snapshot (~/.cache/the-internet-print/state.json, watched via inotify)
Native Omarchy bar widget & broadsheet panel (Quickshell / Qt Quick)
       ↓  HTTP JSON-RPC 2.0 (POST https://theinternetprint.site/api/mcp)
The Internet Print live broadsheet & printable PDF
```

## Features

- **Universal Native `Alt + P` Capture (Zero Browser Extensions)**:
  - Works in **any browser** on Omarchy (Chromium, Chrome, Brave, Edge, Firefox, Zen Browser, Vivaldi, LibreWolf, etc.): natively grabs the active tab's URL and title via Hyprland without clobbering your clipboard.
  - Works **outside browsers too**: if a terminal, chat, or editor is focused, grabs any highlighted URL (Wayland primary selection) or copied URL (clipboard).
  - Instant feedback: saves immediately to SQLite (updating your bar count in milliseconds), sends a native Omarchy notification with an **Undo** button, and hydrates full readable text + reading time in the background.
- **Native Omarchy Bar Widget**: Crisp monochrome newspaper icon adapting to Omarchy's bar ink color, optional article count, subtle accent dot when a new edition is ready, left-click panel toggle, and right-click preferences.
- **Broadsheet Panel**: Classic blackletter masthead (`Chomsky`), editorial serif headlines (`Source Serif 4`), hairline rules, instant theme switching, full keyboard navigation, reorder/remove/undo, multi-URL paste, and inline article preview.
- **Three Newspaper Modes**:
  - **My Print (Default)**: Strictly your collected articles in your exact order (auto-batched in parts of 10 when collecting >10 articles).
  - **Morning Edition**: Prioritizes your collected articles and tops up with fresh headlines from your preferred topics.
  - **Discover**: Browse live headlines across AI, Hacker News, Tech, Politics, Economy, Pop culture, हिन्दी, and custom subreddits, adding stories in one click.
- **Automatic Morning Delivery**: Optional persistent `systemd --user` timer (default `08:00` local time) with missed-run catch-up on next login, daily deduplication, failure preservation, and interactive Omarchy notifications.
- **Archive & Offline Access**: Local edition history with story lists, shareable links, and cached offline HTML copies.

## Installation

```bash
chmod +x install.sh uninstall.sh
./install.sh
```

`install.sh` automatically:
1. Detects your Omarchy version and validates the plugin manifest.
2. Installs the plugin to `~/.config/omarchy/plugins/vedant.the-internet-print/`.
3. Installs `~/.local/bin/tip-cli` and initializes the local SQLite database.
4. Safely registers conflict-free Hyprland shortcuts in `~/.config/hypr/bindings.lua` without overwriting existing bindings.
5. Enables the widget on your Omarchy bar.

## Default Desktop Shortcuts

Configured safely in `~/.config/hypr/bindings.lua`:

| Shortcut | Action |
|---|---|
| `Alt + P` | Add current browser article (or selected/copied URL) to The Print |
| `Super + Alt + P` | Toggle The Internet Print panel |
| `Super + Shift + Alt + P` | Add article URL from clipboard |
| `Super + Ctrl + Alt + P` | Open latest generated newspaper |
| `Super + Shift + Ctrl + P` | Generate a new edition |

## Privacy & Data Handling

- **Local-first**: Collected articles, extracted text, and edition archives live in `~/.local/share/the-internet-print/collection.db`.
- **Zero passive tracking**: Nothing runs in your browser and nothing monitors browsing history. URLs are only read at the exact moment you press `Alt + P` or paste a link.
- **Explicit generation**: Selected public URLs are sent to `https://theinternetprint.site/api/mcp` only when you generate an edition (or enable Automatic Morning Delivery), returning a shareable broadsheet link.

## Uninstall

```bash
./uninstall.sh          # Removes plugin, timer, CLI, and managed shortcuts; preserves your articles & archive
./uninstall.sh --purge  # Also deletes ~/.local/share/the-internet-print, config, and cache
```

## Tests

```bash
python3 -m unittest discover -s tests -v
omarchy plugin validate plugin/
```
