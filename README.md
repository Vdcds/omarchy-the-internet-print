# The Internet Print for Omarchy

> **Bookmark the internet. Print it tomorrow.**

A native Omarchy bar plugin and one-click companion browser extension for [The Internet Print](https://theinternetprint.site). Collect articles all day with one click, organize them in a broadsheet-styled native Omarchy panel, and generate a typeset, printable newspaper via The Internet Print's live MCP API — no AI subscription, no Electron, no extra backend.

## Architecture

```
Browser extension (Chromium / Chrome / Brave / Edge / Firefox / Zen)
       ↓  Native Messaging (stdio JSON, host: site.theinternetprint.omarchy)
Local SQLite store (~/.local/share/the-internet-print/collection.db)
       ↓  Atomic state snapshot (~/.cache/the-internet-print/state.json, watched via inotify)
Native Omarchy bar widget & broadsheet panel (Quickshell / Qt Quick)
       ↓  HTTP JSON-RPC 2.0 (POST https://theinternetprint.site/api/mcp)
The Internet Print live broadsheet & printable PDF
```

## Features

- **One-Click Browser Extension**: Clicking the monochrome newspaper icon immediately saves the active article — no popup, no form, no redirect. Includes subtle in-page confirmation with **Undo**, collected-page indicator, optional count badge, duplicate prevention, right-click menus (*Add to The Print*, *Add link*, *Add selection*), and configurable shortcuts (`Alt+P`, `Alt+Shift+U`).
- **Native Omarchy Bar Widget**: Crisp monochrome newspaper icon with optional article count and subtle theme-accent dot when a new edition is ready. Left-click opens the panel; right-click opens Preferences directly.
- **Broadsheet Panel**: Classic blackletter masthead (`Chomsky`), editorial serif headlines (`Source Serif 4`), hairline rules, instant adaptation to all Omarchy themes, and full keyboard navigation.
- **Three Newspaper Modes**:
  - **My Print (Default)**: Strictly your collected articles in your exact order (auto-batched in parts of 10 when collecting more than 10 articles — never silently discarding articles).
  - **Morning Edition**: Prioritizes your collected articles and tops up with fresh stories from your preferred topics.
  - **Discover**: Browse live headlines across AI, Hacker News, Tech, Politics, Economy, Pop culture, हिन्दी, and custom subreddits, adding stories in one click.
- **Automatic Morning Delivery**: Optional persistent `systemd --user` timer (default `08:00` local time) with missed-run catch-up on next login, daily deduplication, failure preservation, and interactive native Omarchy notifications.
- **Archive & Offline Access**: Local edition history with story lists, shareable links, and cached offline HTML fallbacks.

## Installation

```bash
chmod +x install.sh uninstall.sh
./install.sh
```

`install.sh` automatically:
1. Detects your Omarchy version and installed browsers.
2. Installs and validates the native plugin in `~/.config/omarchy/plugins/vedant.the-internet-print/`.
3. Installs `tip-cli` (`~/.local/bin/tip-cli`) and the Native Messaging Host for Chromium, Chrome, Brave, Edge, Firefox, and Zen Browser.
4. Registers conflict-free global Hyprland shortcuts in `~/.config/hypr/bindings.lua` without overwriting existing bindings.
5. Enables the widget on your Omarchy bar.

### Load the Companion Browser Extension

Because browsers require explicit user approval to load unpacked extensions:

- **Chromium / Chrome / Brave / Edge**:
  1. Open `chrome://extensions`
  2. Enable **Developer mode**
  3. Click **Load unpacked** and select `~/.local/share/the-internet-print/browser-extension/chromium`
  4. Pin **The Internet Print** to your toolbar. (The extension uses a deterministic public key so Native Messaging connects automatically with zero ID copying.)
- **Firefox / Zen Browser**:
  1. Open `about:debugging#/runtime/this-firefox`
  2. Click **Load Temporary Add-on…** and select `~/.local/share/the-internet-print/browser-extension/firefox/manifest.json`

## Default Desktop Shortcuts

Configured safely in `~/.config/hypr/bindings.lua`:

| Shortcut | Action |
|---|---|
| `Super + Alt + P` | Toggle The Internet Print panel |
| `Super + Shift + Alt + P` | Add article URL from clipboard (works without browser extension) |
| `Super + Ctrl + Alt + P` | Open latest generated newspaper |
| `Super + Shift + Ctrl + P` | Generate a new edition |

## Privacy & Data Handling

- **Local-first**: Your collected articles, extracted text, selections, and edition history stay locally in `~/.local/share/the-internet-print/collection.db`.
- **No monitoring**: The browser extension only reads page content when you explicitly click the icon, trigger a shortcut, or use a right-click menu. No browsing history is logged or sent anywhere.
- **Paywalls respected**: Paywalled/subscriber-gated pages are detected and never bypassed.
- **Explicit generation**: Selected public article URLs are sent to `https://theinternetprint.site/api/mcp` only when you click Generate (or enable Automatic Morning Delivery), which returns a shareable edition link.
- **Selections**: Text selections are stored locally and viewable in Preview; because The Internet Print MCP API builds editions from public URLs, parent URLs are used when available and local-only selections are transparently kept local.

## Uninstall

```bash
./uninstall.sh          # Removes plugin, host, timer, and managed shortcuts; preserves your articles & archive
./uninstall.sh --purge  # Also deletes ~/.local/share/the-internet-print, config, and cache
```

## Development & Tests

```bash
python3 -m unittest discover -s tests -v
omarchy plugin validate plugin/
```
