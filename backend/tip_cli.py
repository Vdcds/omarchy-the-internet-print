#!/usr/bin/env python3
"""
The Internet Print — Local-first SQLite collection store, MCP JSON-RPC 2.0
client, clipboard clipper, archive manager, and morning delivery runner.

Zero external dependencies (Python 3 standard library only).
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import shlex
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from local_files import atomic_replace, configuration_lock, ensure_directory, owned_file, revision

APP_SLUG = "the-internet-print"
PLUGIN_ID = "vedant.the-internet-print"
MAX_URLS_PER_EDITION = 10
MAX_MCP_BYTES = 4 * 1024 * 1024
GENERATION_TIMEOUT = 75
DEFAULT_ENDPOINT = "https://theinternetprint.site/api/mcp"
DEFAULT_SITE_URL = "https://theinternetprint.site"
USER_AGENT = "Omarchy-TheInternetPrint/1.0 (+https://theinternetprint.site)"

TRACKING_PARAMS = {
    "ref",
    "ref_src",
    "ref_url",
    "fbclid",
    "gclid",
    "dclid",
    "mc_cid",
    "mc_eid",
    "igshid",
    "si",
    "s",
    "t",
    "_hsenc",
    "_hsmi",
    "mkt_tok",
    "spm",
    "yclid",
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "mastheadName": "The Internet Print",
    "preferredTopics": ["AI", "Hacker News", "Tech"],
    "customTopics": [],
    "customSubreddits": [],
    "defaultMode": "my_print",  # "my_print" | "morning"
    "autoDelivery": False,
    "deliveryTime": "08:00",
    "targetPages": 6,
    "maxStories": 6,
    "lang": "en",  # "en" | "hi"
    "size": "A4",  # "A4" | "Letter"
    "color": False,
    "printStyle": "classic",  # "classic" | "tabloid" | "sunday"
    "sectionBreaks": True,
    "includeCrossword": True,
    "crosswordDifficulty": "medium",  # "easy" | "medium" | "hard"
    "includeComic": True,
    "includeWatch": True,
    "includeSher": False,
    "desktopNotifications": True,
    "showBarCount": True,
    "archiveAfterGenerate": False,
    "archiveRetentionDays": 90,
    "archiveMaxCount": 50,
    "endpoint": DEFAULT_ENDPOINT,
    "privacyAcknowledged": False,
    "onboardingComplete": False,
}


def xdg_data_dir() -> Path:
    override = os.environ.get("TIP_DATA_DIR")
    if override:
        return Path(override)
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_SLUG


def xdg_config_dir() -> Path:
    override = os.environ.get("TIP_CONFIG_DIR")
    if override:
        return Path(override)
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP_SLUG


def xdg_cache_dir() -> Path:
    override = os.environ.get("TIP_CACHE_DIR")
    if override:
        return Path(override)
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / APP_SLUG


def db_path() -> Path:
    return xdg_data_dir() / "collection.db"


def editions_dir() -> Path:
    return xdg_data_dir() / "editions"


def config_path() -> Path:
    return xdg_config_dir() / "config.json"


def state_path() -> Path:
    return xdg_cache_dir() / "state.json"


def discover_cache_path() -> Path:
    return xdg_cache_dir() / "discover.json"


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def local_today_key() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d")


def is_valid_http_url(raw: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(raw.strip())
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


def canonical_url(raw: str) -> str:
    raw = str(raw or "").strip()
    if not raw:
        return ""
    try:
        parts = urllib.parse.urlsplit(raw)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            return raw
        scheme = parts.scheme.lower()
        host = (parts.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        port = f":{parts.port}" if parts.port and not ((scheme == "http" and parts.port == 80) or (scheme == "https" and parts.port == 443)) else ""
        path = parts.path or "/"
        if path != "/":
            path = path.rstrip("/")
        query_pairs = urllib.parse.parse_qsl(parts.query, keep_blank_values=False)
        filtered = [
            (k, v)
            for (k, v) in query_pairs
            if not k.lower().startswith("utm_") and k.lower() not in TRACKING_PARAMS
        ]
        filtered.sort()
        query = urllib.parse.urlencode(filtered, doseq=True)
        return urllib.parse.urlunsplit((scheme, f"{host}{port}", path, query, ""))
    except Exception:
        return raw


def source_from_url(url: str) -> str:
    try:
        parsed = urllib.parse.urlsplit(url)
        host = (parsed.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        if host in ("x.com", "twitter.com"):
            return "X"
        if host == "news.ycombinator.com":
            return "Hacker News"
        if host == "reddit.com" or host.endswith(".reddit.com"):
            m = re.match(r"^/r/([^/]+)", parsed.path, re.I)
            return f"r/{m.group(1)}" if m else "Reddit"
        if host.endswith(".substack.com"):
            sub = host.split(".")[0]
            return f"Substack ({sub})" if sub else "Substack"
        if host == "medium.com" or host.endswith(".medium.com"):
            return "Medium"
        if host.endswith(".wikipedia.org") or host == "wikipedia.org":
            return "Wikipedia"
        return host or "Web"
    except Exception:
        return "Web"


def estimate_reading_time(word_count: int, text: str = "") -> int:
    wc = int(word_count or 0)
    if wc <= 0 and text:
        wc = len(re.findall(r"\S+", text))
    if wc <= 0:
        return 3
    return max(1, round(wc / 225))


def protect_existing_file(path: Path) -> None:
    # Opening and closing another descriptor for a SQLite file can drop POSIX locks.
    info = owned_file(path)
    if info and stat.S_IMODE(info.st_mode) != 0o600:
        try:
            os.chmod(path, 0o600, follow_symlinks=False)
        except FileNotFoundError:
            # SQLite may remove a journal when another client disconnects.
            pass


def atomic_write_json(path: Path, data: Any, *, expected=...) -> None:
    ensure_directory(path.parent, private=True)
    atomic_replace(path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"), expected=expected)


def atomic_write_text(path: Path, text: str) -> None:
    ensure_directory(path.parent, private=True)
    atomic_replace(path, text.encode("utf-8"))


def load_settings() -> dict[str, Any]:
    settings = dict(DEFAULT_SETTINGS)
    cfg = config_path()
    if owned_file(cfg):
        try:
            loaded = json.loads(cfg.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                settings.update(loaded)
        except Exception:
            pass
    return normalize_settings(settings)


def normalize_settings(settings: dict[str, Any]) -> dict[str, Any]:
    settings["autoDelivery"] = settings.get("autoDelivery") is True
    # Normalize types defensively
    settings["targetPages"] = max(2, min(12, int(settings.get("targetPages") or 6)))
    settings["maxStories"] = max(1, min(10, int(settings.get("maxStories") or 6)))
    if settings.get("lang") not in ("en", "hi"):
        settings["lang"] = "en"
    if settings.get("size") not in ("A4", "Letter"):
        settings["size"] = "A4"
    if settings.get("printStyle") not in ("classic", "tabloid", "sunday"):
        settings["printStyle"] = "classic"
    if settings.get("crosswordDifficulty") not in ("easy", "medium", "hard"):
        settings["crosswordDifficulty"] = "medium"
    if settings.get("defaultMode") not in ("my_print", "morning"):
        settings["defaultMode"] = "my_print"
    if not isinstance(settings.get("preferredTopics"), list):
        settings["preferredTopics"] = ["AI", "Hacker News", "Tech"]
    if not isinstance(settings.get("customTopics"), list):
        settings["customTopics"] = []
    if not isinstance(settings.get("customSubreddits"), list):
        settings["customSubreddits"] = []
    delivery = str(settings.get("deliveryTime") or "08:00").strip()
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", delivery):
        delivery = "08:00"
    settings["deliveryTime"] = delivery
    endpoint = str(settings.get("endpoint") or DEFAULT_ENDPOINT).strip()
    if not is_valid_http_url(endpoint):
        endpoint = DEFAULT_ENDPOINT
    settings["endpoint"] = endpoint
    settings["archiveRetentionDays"] = max(1, min(3650, int(settings.get("archiveRetentionDays") or 90)))
    settings["archiveMaxCount"] = max(5, min(500, int(settings.get("archiveMaxCount") or 50)))
    return settings


def save_settings(patch: dict[str, Any]) -> dict[str, Any]:
    with configuration_lock(xdg_config_dir()):
        cfg = config_path()
        initial = revision(cfg)
        current = load_settings()
        updated = normalize_settings({**current, **{k: v for k, v in patch.items() if k in DEFAULT_SETTINGS}})
        schedule_changed = current["autoDelivery"] != updated["autoDelivery"] or (
            updated["autoDelivery"] and current["deliveryTime"] != updated["deliveryTime"]
        )
        retry = current.get("timerSyncPending") and "autoDelivery" in patch
        if schedule_changed or retry:
            commit_schedule(current, updated, initial)
        else:
            atomic_write_json(cfg, updated, expected=initial)
        return updated


def open_db() -> sqlite3.Connection:
    path = db_path()
    ensure_directory(path.parent, private=True)
    ensure_directory(editions_dir(), private=True)
    # Pre-create the main file privately. SQLite derives journal/WAL modes from it.
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        protect_existing_file(path)
    else:
        os.close(fd)
    for suffix in ("-wal", "-shm", "-journal"):
        protect_existing_file(path.with_name(path.name + suffix))
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS articles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL,
            canonical_url TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            source TEXT NOT NULL,
            author TEXT DEFAULT '',
            lead_image TEXT DEFAULT '',
            reading_time_min INTEGER DEFAULT 3,
            word_count INTEGER DEFAULT 0,
            summary TEXT DEFAULT '',
            body TEXT DEFAULT '',
            selection_text TEXT DEFAULT '',
            kind TEXT DEFAULT 'article',
            extraction_status TEXT DEFAULT 'extracted',
            selected INTEGER DEFAULT 1,
            sort_order INTEGER NOT NULL,
            archived INTEGER DEFAULT 0,
            removed INTEGER DEFAULT 0,
            removed_at TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_articles_active
            ON articles(archived, removed, sort_order);

        CREATE TABLE IF NOT EXISTS editions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            mode TEXT NOT NULL,
            generated_at TEXT NOT NULL,
            story_count INTEGER NOT NULL,
            estimated_pages INTEGER DEFAULT 0,
            actual_pages INTEGER DEFAULT 0,
            edition_url TEXT NOT NULL,
            local_pdf_path TEXT DEFAULT '',
            local_html_path TEXT DEFAULT '',
            articles_json TEXT NOT NULL,
            settings_json TEXT NOT NULL,
            is_unread INTEGER DEFAULT 1,
            schedule_key TEXT DEFAULT ''
        );

        CREATE INDEX IF NOT EXISTS idx_editions_generated
            ON editions(generated_at DESC);

        CREATE TABLE IF NOT EXISTS meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )
    if not get_meta(conn, "private_editions"):
        for page in editions_dir().glob("edition-*.html"):
            protect_existing_file(page)
        set_meta(conn, "private_editions", "1")
    conn.commit()
    return conn


def get_meta(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row else default


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )


def row_to_article(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "url": row["url"],
        "canonicalUrl": row["canonical_url"],
        "title": row["title"],
        "source": row["source"],
        "author": row["author"] or "",
        "leadImage": row["lead_image"] or "",
        "readingTimeMin": int(row["reading_time_min"] or 3),
        "wordCount": int(row["word_count"] or 0),
        "summary": row["summary"] or "",
        "body": row["body"] or "",
        "selectionText": row["selection_text"] or "",
        "kind": row["kind"] or "article",
        "extractionStatus": row["extraction_status"] or "extracted",
        "selected": bool(row["selected"]),
        "sortOrder": int(row["sort_order"]),
        "archived": bool(row["archived"]),
        "createdAt": row["created_at"],
        "updatedAt": row["updated_at"],
    }


def row_to_edition(row: sqlite3.Row) -> dict[str, Any]:
    try:
        articles = json.loads(row["articles_json"] or "[]")
    except Exception:
        articles = []
    try:
        ed_settings = json.loads(row["settings_json"] or "{}")
    except Exception:
        ed_settings = {}
    return {
        "id": int(row["id"]),
        "title": row["title"],
        "mode": row["mode"],
        "generatedAt": row["generated_at"],
        "storyCount": int(row["story_count"] or 0),
        "estimatedPages": int(row["estimated_pages"] or 0),
        "actualPages": int(row["actual_pages"] or 0),
        "editionUrl": row["edition_url"],
        "localPdfPath": row["local_pdf_path"] or "",
        "localHtmlPath": row["local_html_path"] or "",
        "articles": articles,
        "settings": ed_settings,
        "isUnread": bool(row["is_unread"]),
        "scheduleKey": row["schedule_key"] or "",
    }


def load_discover_cache() -> dict[str, Any]:
    path = discover_cache_path()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {"topic": "All", "fetchedAt": "", "stories": [], "error": ""}


def build_state_snapshot(conn: sqlite3.Connection) -> dict[str, Any]:
    settings = load_settings()
    rows = conn.execute(
        """
        SELECT * FROM articles
        WHERE archived = 0 AND removed = 0
        ORDER BY sort_order ASC, id ASC
        """
    ).fetchall()
    articles = [row_to_article(r) for r in rows]
    selected_articles = [a for a in articles if a["selected"]]
    selected_http_urls = [a for a in selected_articles if is_valid_http_url(a["url"])]
    total_reading = sum(int(a["readingTimeMin"] or 3) for a in selected_articles)
    all_reading = sum(int(a["readingTimeMin"] or 3) for a in articles)
    batch_count = max(1, (len(selected_http_urls) + MAX_URLS_PER_EDITION - 1) // MAX_URLS_PER_EDITION) if selected_http_urls else 1

    ed_rows = conn.execute(
        """
        SELECT * FROM editions
        ORDER BY generated_at DESC, id DESC
        LIMIT 50
        """
    ).fetchall()
    editions = [row_to_edition(r) for r in ed_rows]
    latest_edition = editions[0] if editions else None
    has_unread = any(e["isUnread"] for e in editions)

    last_removed_id = get_meta(conn, "last_removed_id", "")
    last_removed_title = ""
    can_undo_remove = False
    if last_removed_id.isdigit():
        rem = conn.execute(
            "SELECT id, title FROM articles WHERE id = ? AND removed = 1",
            (int(last_removed_id),),
        ).fetchone()
        if rem:
            can_undo_remove = True
            last_removed_title = rem["title"]

    last_added_id = get_meta(conn, "last_added_id", "")
    can_undo_add = False
    if last_added_id.isdigit():
        add_row = conn.execute(
            "SELECT id FROM articles WHERE id = ? AND removed = 0 AND archived = 0",
            (int(last_added_id),),
        ).fetchone()
        can_undo_add = bool(add_row)

    # Compact preview payload (keep state.json crisp and fast for QML FileView)
    compact_articles = []
    for a in articles:
        compact_articles.append(
            {
                **a,
                "body": (a["body"] or "")[:12000],
            }
        )

    snapshot = {
        "schemaVersion": 1,
        "updatedAt": now_iso(),
        "totalCount": len(articles),
        "selectedCount": len(selected_articles),
        "selectedUrlCount": len(selected_http_urls),
        "totalReadingMin": total_reading,
        "allReadingMin": all_reading,
        "maxUrlsPerEdition": MAX_URLS_PER_EDITION,
        "batchCount": batch_count,
        "articles": compact_articles,
        "collectedCanonicalUrls": [a["canonicalUrl"] for a in articles],
        "canUndoRemove": can_undo_remove,
        "lastRemovedTitle": last_removed_title,
        "canUndoAdd": can_undo_add,
        "editions": editions,
        "latestEdition": latest_edition,
        "hasUnreadEdition": has_unread,
        "settings": settings,
        "discover": load_discover_cache(),
        "lastError": get_meta(conn, "last_error", ""),
        "lastScheduleKey": get_meta(conn, "last_schedule_key", ""),
        "siteUrl": derive_site_url(settings["endpoint"]),
        "shortcutsInstalled": are_shortcuts_installed(),
    }
    return snapshot


def bindings_lua_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "hypr" / "bindings.lua"


MARKER_START = "-- >>> omarchy-the-internet-print >>>"
MARKER_END = "-- <<< omarchy-the-internet-print <<<"


def are_shortcuts_installed() -> bool:
    path = bindings_lua_path()
    try:
        if not owned_file(path):
            return False
        block = path.read_text(encoding="utf-8").partition(MARKER_START)[2].partition(MARKER_END)[0]
        return '"ALT + P"' in block
    except (OSError, UnicodeError):
        return False


def install_wrapper() -> Path:
    path = Path.home() / ".local" / "bin" / "tip-cli"
    script = shlex.quote(str(Path(__file__).resolve()))
    atomic_replace(path, f'#!/usr/bin/env bash\nexec python3 {script} "$@"\n'.encode(), 0o700)
    return path


def install_shortcuts_native(*, remove: bool = False) -> dict[str, Any]:
    with configuration_lock(xdg_config_dir()):
        path = bindings_lua_path()
        if remove and not path.parent.exists():
            return {"status": "absent"}
        ensure_directory(path.parent)
        initial = revision(path)
        if initial is None:
            if remove:
                return {"status": "absent"}
            raise FileNotFoundError(f"No Hyprland bindings file at {path}")
        original = path.read_bytes().decode("utf-8")
        lines = original.splitlines(keepends=True)
        starts = [i for i, line in enumerate(lines) if line.strip() == MARKER_START]
        ends = [i for i, line in enumerate(lines) if line.strip() == MARKER_END]
        if starts or ends:
            if len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0]:
                raise ValueError("Incomplete or duplicate Print shortcut block. Check bindings.lua.")
            del lines[starts[0]:ends[0] + 1]
        elif remove:
            return {"status": "absent"}
        text = "".join(lines)
        result = {"status": "removed"}
        if not remove:
            wrapper = install_wrapper()
            block, added, skipped = shortcut_block(shlex.quote(str(wrapper)), text)
            if text and not text.endswith("\n"):
                text += "\n"
            text += block
            result = {"status": "ok", "installed": added, "skipped": skipped, "cliPath": str(wrapper)}
        if text != original:
            mode = stat.S_IMODE(path.lstat().st_mode) & 0o755
            atomic_replace(path, text.encode("utf-8"), mode, expected=initial)
            if not os.environ.get("TIP_SKIP_HYPRCTL"):
                cmd = ["omarchy", "restart", "hyprctl"] if shutil.which("omarchy") else ["hyprctl", "reload"]
                subprocess.run(cmd, check=True, capture_output=True, timeout=10)
        return result


def shortcut_block(cli_wrapper: str, existing_text: str) -> tuple[str, list[str], list[str]]:
    existing_keys = ""
    if shutil.which("omarchy"):
        try:
            existing_keys = subprocess.check_output(
                ["omarchy", "menu", "keybindings", "--print"],
                stderr=subprocess.DEVNULL,
                timeout=4,
            ).decode("utf-8", errors="replace")
        except Exception:
            existing_keys = ""

    desired = [
        ("ALT + P", r"^ALT \+ P\s", "Add to The Print", f"{cli_wrapper} clip-universal --notify"),
        ("SUPER + ALT + P", r"^SUPER ALT \+ P\s", "The Internet Print panel", f"omarchy-shell shell toggle {PLUGIN_ID}"),
        ("SUPER + SHIFT + ALT + P", r"^SUPER SHIFT ALT \+ P\s", "Add clipboard URL to The Print", f"{cli_wrapper} add-clipboard --notify"),
        ("SUPER + CTRL + ALT + P", r"^SUPER CTRL ALT \+ P\s", "Open latest newspaper", f"{cli_wrapper} open-latest --notify"),
        ("SUPER + SHIFT + CTRL + P", r"^SUPER SHIFT CTRL \+ P\s", "Generate new newspaper", f"{cli_wrapper} generate --notify"),
    ]

    block = [MARKER_START + "\n"]
    added_combos: list[str] = []
    skipped_combos: list[str] = []
    for combo, pattern, label, cmd in desired:
        # Don't conflict against our own previous lines in existing_keys if they're already ours
        conflict = bool(re.search(r"""(?:o|hl)\.(?:re)?bind\(\s*["']""" + re.escape(combo) + r"""["']""",
                                  existing_text, re.I))
        for row in existing_keys.splitlines():
            if re.search(pattern, row, re.I) and label.lower() not in row.lower():
                conflict = True
                break
        if conflict:
            skipped_combos.append(combo)
        else:
            block.append(f'o.bind("{combo}", "{label}", {json.dumps(cmd, ensure_ascii=False)})\n')
            added_combos.append(combo)
    block.append(MARKER_END + "\n")
    return "".join(block), added_combos, skipped_combos


def derive_site_url(endpoint: str) -> str:
    try:
        parts = urllib.parse.urlsplit(endpoint)
        if parts.scheme and parts.netloc:
            return f"{parts.scheme}://{parts.netloc}"
    except Exception:
        pass
    return DEFAULT_SITE_URL


def write_state_snapshot(conn: sqlite3.Connection) -> dict[str, Any]:
    snap = build_state_snapshot(conn)
    atomic_write_json(state_path(), snap)
    return snap


# ------------------------------------------------------------------ MCP Client


class McpError(Exception):
    def __init__(self, message: str, code: str = "mcp_error", retry_after: int = 0):
        super().__init__(message[:500])
        self.code = code
        self.retry_after = retry_after


class NoMcpRedirects(urllib.request.HTTPRedirectHandler):
    # urllib's default redirect handler drains the entire response before following.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@contextmanager
def request_deadline(seconds: float):
    # Each CLI runs one request on its main thread. A socket timeout alone
    # restarts on every read, so also bound DNS, headers and the entire body.
    def expired(signum, frame):
        raise TimeoutError("MCP deadline exceeded")

    previous = signal.signal(signal.SIGALRM, expired)
    try:
        signal.setitimer(signal.ITIMER_REAL, seconds)
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def read_mcp_response(req: urllib.request.Request, timeout: float) -> str:
    opener = urllib.request.build_opener(NoMcpRedirects())
    try:
        with request_deadline(timeout), opener.open(req, timeout=timeout) as resp:
            length = resp.headers.get("Content-Length")
            if length is not None and int(length) > MAX_MCP_BYTES:
                raise McpError("MCP response too large.", code="response_too_large")
            data = resp.read(MAX_MCP_BYTES + 1)
            if len(data) > MAX_MCP_BYTES:
                raise McpError("MCP response too large.", code="response_too_large")
            return data.decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        # Never consume arbitrary error pages or echo them into desktop notifications.
        exc.close()
        if exc.code == 429:
            try:
                retry_after = max(0, int(exc.headers.get("Retry-After", "60")))
            except (ValueError, TypeError):
                retry_after = 60
            raise McpError(
                f"Rate limited by The Internet Print (HTTP 429). Retry in {retry_after}s.",
                code="rate_limit", retry_after=retry_after,
            ) from exc
        raise McpError(f"HTTP {exc.code} from MCP endpoint.", code=f"http_{exc.code}") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, TimeoutError):
            raise McpError("Request to The Internet Print timed out.", code="timeout") from exc
        raise McpError(f"Network error contacting The Internet Print: {exc.reason}", code="network_error") from exc
    except TimeoutError as exc:
        raise McpError("Request to The Internet Print timed out.", code="timeout") from exc
    except McpError:
        raise
    except Exception as exc:
        raise McpError(f"Unexpected MCP transport error: {exc}", code="transport_error") from exc


def mcp_request(
    method: str,
    params: dict[str, Any] | None = None,
    endpoint: str | None = None,
    timeout: int = 45,
) -> dict[str, Any]:
    settings = load_settings()
    url = endpoint or settings["endpoint"] or DEFAULT_ENDPOINT
    payload = {
        "jsonrpc": "2.0",
        "id": int(time.time() * 1000) % 1000000,
        "method": method,
        "params": params if params is not None else {},
    }
    raw_body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=raw_body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    text = read_mcp_response(req, timeout)

    # Support both plain JSON and SSE wrapped JSON-RPC responses
    parsed: dict[str, Any] | None = None
    stripped = text.strip()
    if stripped.startswith("{"):
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise McpError(f"Invalid JSON from MCP endpoint: {exc}", code="invalid_json")
    else:
        for line in stripped.splitlines():
            if line.startswith("data:"):
                candidate = line[5:].strip()
                if candidate.startswith("{"):
                    try:
                        parsed = json.loads(candidate)
                        break
                    except json.JSONDecodeError:
                        continue
    if not isinstance(parsed, dict):
        raise McpError("Unparseable response from MCP server.", code="invalid_response")

    if "error" in parsed and parsed["error"]:
        err = parsed["error"]
        msg = err.get("message", "Unknown JSON-RPC error") if isinstance(err, dict) else str(err)
        code = str(err.get("code", "jsonrpc_error")) if isinstance(err, dict) else "jsonrpc_error"
        raise McpError(f"MCP error ({code}): {msg}", code=code)

    result = parsed.get("result")
    if not isinstance(result, dict):
        raise McpError("Missing result object in JSON-RPC response.", code="missing_result")
    if result.get("isError") is True:
        msg = "Tool call failed"
        content = result.get("content")
        if isinstance(content, list) and content:
            first = content[0]
            if isinstance(first, dict) and first.get("text"):
                msg = str(first["text"])
        raise McpError(msg, code="tool_error")

    return result


def mcp_call_tool(name: str, arguments: dict[str, Any], endpoint: str | None = None, timeout: int = 55) -> dict[str, Any]:
    result = mcp_request(
        "tools/call",
        {"name": name, "arguments": arguments},
        endpoint=endpoint,
        timeout=timeout,
    )
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        return structured
    # Fallback: parse text content JSON if structuredContent absent
    content = result.get("content")
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text" and item.get("text"):
                try:
                    decoded = json.loads(item["text"])
                    if isinstance(decoded, dict):
                        return decoded
                except Exception:
                    pass
    return result


def mcp_tools_list(endpoint: str | None = None) -> list[dict[str, Any]]:
    result = mcp_request("tools/list", {}, endpoint=endpoint, timeout=20)
    tools = result.get("tools")
    return tools if isinstance(tools, list) else []


# ----------------------------------------------------------- Article Actions


def add_article(
    conn: sqlite3.Connection,
    *,
    url: str,
    title: str = "",
    source: str = "",
    author: str = "",
    lead_image: str = "",
    reading_time_min: int = 0,
    word_count: int = 0,
    summary: str = "",
    body: str = "",
    selection_text: str = "",
    kind: str = "article",
    extraction_status: str = "extracted",
) -> dict[str, Any]:
    url = str(url or "").strip()
    selection_text = str(selection_text or "").strip()

    if kind == "selection" and selection_text and not is_valid_http_url(url):
        # Local-only note/selection without a public URL
        digest = re.sub(r"\W+", "", selection_text[:48].lower())
        canon = f"local-selection://{int(time.time())}-{digest}"
        url = canon
    else:
        if not is_valid_http_url(url):
            raise ValueError(f"Invalid public URL: {url}")
        canon = canonical_url(url)
        if kind == "selection" and selection_text:
            # Allow saving a selection alongside or referencing a webpage without colliding with the full article
            h = hex(abs(hash(selection_text[:200])))[2:10]
            canon = f"{canon}#selection-{h}"

    existing = conn.execute(
        "SELECT * FROM articles WHERE canonical_url = ?",
        (canon,),
    ).fetchone()

    if existing and int(existing["removed"]) == 0 and int(existing["archived"]) == 0:
        # Duplicate prevention! Update richer metadata if newly extracted, otherwise report duplicate
        updated = False
        if (not existing["body"] or len(existing["body"]) < 100) and body and len(body) > len(existing["body"] or ""):
            wc = word_count or len(re.findall(r"\S+", body))
            rt = reading_time_min or estimate_reading_time(wc, body)
            conn.execute(
                """
                UPDATE articles
                SET title = COALESCE(NULLIF(?, ''), title),
                    author = COALESCE(NULLIF(?, ''), author),
                    lead_image = COALESCE(NULLIF(?, ''), lead_image),
                    summary = COALESCE(NULLIF(?, ''), summary),
                    body = ?,
                    word_count = ?,
                    reading_time_min = ?,
                    extraction_status = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (title, author, lead_image, summary, body[:40000], wc, rt, extraction_status, now_iso(), existing["id"]),
            )
            conn.commit()
            updated = True
        row = conn.execute("SELECT * FROM articles WHERE id = ?", (existing["id"],)).fetchone()
        write_state_snapshot(conn)
        return {
            "status": "duplicate",
            "updated": updated,
            "article": row_to_article(row),
        }

    if not (body or selection_text) and extraction_status == "extracted":
        extraction_status = "pending"
    source = (source or source_from_url(url))[:80]
    if not title:
        if selection_text:
            title = selection_text.splitlines()[0][:120]
        else:
            title = source
    title = re.sub(r"\s+", " ", title).strip()[:280]
    effective_text = selection_text or body or summary
    wc = int(word_count or 0) or len(re.findall(r"\S+", effective_text))
    rt = int(reading_time_min or 0) or estimate_reading_time(wc, effective_text)
    ts = now_iso()

    max_order_row = conn.execute(
        "SELECT COALESCE(MAX(sort_order), 0) AS m FROM articles WHERE archived = 0 AND removed = 0"
    ).fetchone()
    next_order = int(max_order_row["m"]) + 10

    if existing:
        # Re-add previously archived or removed article cleanly
        conn.execute(
            """
            UPDATE articles
            SET url = ?, title = ?, source = ?, author = ?, lead_image = ?,
                reading_time_min = ?, word_count = ?, summary = ?, body = ?,
                selection_text = ?, kind = ?, extraction_status = ?,
                selected = 1, sort_order = ?, archived = 0, removed = 0, removed_at = '',
                updated_at = ?
            WHERE id = ?
            """,
            (
                url,
                title,
                source,
                author[:120],
                lead_image[:2048],
                rt,
                wc,
                summary[:400],
                body[:40000],
                selection_text[:12000],
                kind,
                extraction_status,
                next_order,
                ts,
                existing["id"],
            ),
        )
        article_id = int(existing["id"])
    else:
        cur = conn.execute(
            """
            INSERT INTO articles (
                url, canonical_url, title, source, author, lead_image,
                reading_time_min, word_count, summary, body, selection_text,
                kind, extraction_status, selected, sort_order, archived, removed,
                removed_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, 0, 0, '', ?, ?)
            """,
            (
                url,
                canon,
                title,
                source,
                author[:120],
                lead_image[:2048],
                rt,
                wc,
                summary[:400],
                body[:40000],
                selection_text[:12000],
                kind,
                extraction_status,
                next_order,
                ts,
                ts,
            ),
        )
        article_id = int(cur.lastrowid)

    set_meta(conn, "last_added_id", str(article_id))
    conn.commit()
    row = conn.execute("SELECT * FROM articles WHERE id = ?", (article_id,)).fetchone()
    snap = write_state_snapshot(conn)
    return {
        "status": "added",
        "article": row_to_article(row),
        "totalCount": snap["totalCount"],
    }


def remove_article(conn: sqlite3.Connection, article_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM articles WHERE id = ?", (article_id,)).fetchone()
    if not row:
        raise ValueError(f"Article {article_id} not found")
    conn.execute(
        "UPDATE articles SET removed = 1, removed_at = ?, updated_at = ? WHERE id = ?",
        (now_iso(), now_iso(), article_id),
    )
    set_meta(conn, "last_removed_id", str(article_id))
    conn.commit()
    snap = write_state_snapshot(conn)
    return {"status": "removed", "id": article_id, "title": row["title"], "totalCount": snap["totalCount"]}


def undo_remove(conn: sqlite3.Connection) -> dict[str, Any]:
    last_id = get_meta(conn, "last_removed_id", "")
    if not last_id.isdigit():
        return {"status": "empty"}
    row = conn.execute("SELECT * FROM articles WHERE id = ? AND removed = 1", (int(last_id),)).fetchone()
    if not row:
        set_meta(conn, "last_removed_id", "")
        conn.commit()
        write_state_snapshot(conn)
        return {"status": "empty"}
    conn.execute(
        "UPDATE articles SET removed = 0, removed_at = '', updated_at = ? WHERE id = ?",
        (now_iso(), int(last_id)),
    )
    set_meta(conn, "last_removed_id", "")
    conn.commit()
    snap = write_state_snapshot(conn)
    return {"status": "restored", "article": row_to_article(row), "totalCount": snap["totalCount"]}


def undo_add(conn: sqlite3.Connection) -> dict[str, Any]:
    last_id = get_meta(conn, "last_added_id", "")
    if not last_id.isdigit():
        return {"status": "empty"}
    row = conn.execute(
        "SELECT * FROM articles WHERE id = ? AND removed = 0 AND archived = 0",
        (int(last_id),),
    ).fetchone()
    if not row:
        return {"status": "empty"}
    conn.execute(
        "UPDATE articles SET removed = 1, removed_at = ?, updated_at = ? WHERE id = ?",
        (now_iso(), now_iso(), int(last_id)),
    )
    set_meta(conn, "last_added_id", "")
    conn.commit()
    snap = write_state_snapshot(conn)
    return {"status": "undone", "id": int(last_id), "title": row["title"], "totalCount": snap["totalCount"]}


def toggle_select(conn: sqlite3.Connection, article_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT selected FROM articles WHERE id = ?", (article_id,)).fetchone()
    if not row:
        raise ValueError(f"Article {article_id} not found")
    next_val = 0 if int(row["selected"]) else 1
    conn.execute("UPDATE articles SET selected = ?, updated_at = ? WHERE id = ?", (next_val, now_iso(), article_id))
    conn.commit()
    snap = write_state_snapshot(conn)
    return {"status": "ok", "id": article_id, "selected": bool(next_val), "selectedCount": snap["selectedCount"]}


def select_all(conn: sqlite3.Connection, value: bool) -> dict[str, Any]:
    conn.execute(
        "UPDATE articles SET selected = ?, updated_at = ? WHERE archived = 0 AND removed = 0",
        (1 if value else 0, now_iso()),
    )
    conn.commit()
    snap = write_state_snapshot(conn)
    return {"status": "ok", "selectedCount": snap["selectedCount"]}


def reorder_article(conn: sqlite3.Connection, article_id: int, direction: str) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT id FROM articles WHERE archived = 0 AND removed = 0 ORDER BY sort_order ASC, id ASC"
    ).fetchall()
    ids = [int(r["id"]) for r in rows]
    if article_id not in ids:
        raise ValueError(f"Article {article_id} not in active collection")
    idx = ids.index(article_id)
    if direction == "up" and idx > 0:
        ids[idx - 1], ids[idx] = ids[idx], ids[idx - 1]
    elif direction == "down" and idx < len(ids) - 1:
        ids[idx + 1], ids[idx] = ids[idx], ids[idx + 1]
    elif direction == "top" and idx > 0:
        ids.insert(0, ids.pop(idx))
    elif direction == "bottom" and idx < len(ids) - 1:
        ids.append(ids.pop(idx))
    ts = now_iso()
    for pos, aid in enumerate(ids):
        conn.execute("UPDATE articles SET sort_order = ?, updated_at = ? WHERE id = ?", ((pos + 1) * 10, ts, aid))
    conn.commit()
    write_state_snapshot(conn)
    return {"status": "ok", "order": ids}


def retry_import(conn: sqlite3.Connection, article_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM articles WHERE id = ?", (article_id,)).fetchone()
    if not row:
        raise ValueError(f"Article {article_id} not found")
    url = row["url"]
    if not is_valid_http_url(url):
        raise ValueError("Cannot server-import a local-only note without a public URL.")
    try:
        imported = mcp_call_tool("import_article", {"url": url}, timeout=25)
        body = str(imported.get("body") or "")
        wc = int(imported.get("words") or 0) or len(re.findall(r"\S+", body))
        rt = estimate_reading_time(wc, body)
        conn.execute(
            """
            UPDATE articles
            SET title = COALESCE(NULLIF(?, ''), title),
                source = COALESCE(NULLIF(?, ''), source),
                author = COALESCE(NULLIF(?, ''), author),
                summary = COALESCE(NULLIF(?, ''), summary),
                body = ?,
                word_count = ?,
                reading_time_min = ?,
                extraction_status = 'extracted',
                updated_at = ?
            WHERE id = ?
            """,
            (
                str(imported.get("title") or ""),
                str(imported.get("source") or ""),
                str(imported.get("author") or ""),
                str(imported.get("summary") or ""),
                body[:40000],
                wc,
                rt,
                now_iso(),
                article_id,
            ),
        )
        set_meta(conn, "last_error", "")
        conn.commit()
        updated = conn.execute("SELECT * FROM articles WHERE id = ?", (article_id,)).fetchone()
        write_state_snapshot(conn)
        return {"status": "ok", "article": row_to_article(updated)}
    except Exception as exc:
        conn.execute(
            "UPDATE articles SET extraction_status = 'failed', updated_at = ? WHERE id = ?",
            (now_iso(), article_id),
        )
        set_meta(conn, "last_error", str(exc))
        conn.commit()
        write_state_snapshot(conn)
        return {"status": "error", "error": str(exc), "id": article_id}


def extract_urls_from_text(text: str) -> list[str]:
    found = re.findall(r"https?://[^\s<>\"'()\[\]{}]+", str(text or ""))
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in found:
        u = raw.rstrip(".,;:!?")
        if is_valid_http_url(u):
            c = canonical_url(u)
            if c not in seen:
                seen.add(c)
                cleaned.append(u)
    return cleaned


def add_urls_bulk(conn: sqlite3.Connection, text: str) -> dict[str, Any]:
    urls = extract_urls_from_text(text)
    if not urls:
        return {"status": "empty", "added": [], "duplicates": [], "errors": ["No valid http/https URLs found."]}
    added = []
    duplicates = []
    errors = []
    for u in urls:
        try:
            res = add_article(conn, url=u, kind="link", extraction_status="pending")
            if res["status"] == "added":
                added.append(res["article"])
            else:
                duplicates.append(res["article"])
        except Exception as exc:
            errors.append(f"{u}: {exc}")
    return {
        "status": "ok",
        "added": added,
        "duplicates": duplicates,
        "errors": errors,
        "addedCount": len(added),
        "duplicateCount": len(duplicates),
    }


def read_clipboard(primary: bool = False) -> str:
    cmds = (
        [["wl-paste", "-p", "-n"], ["xclip", "-o", "-selection", "primary"]]
        if primary
        else [["wl-paste", "-n"], ["xclip", "-o", "-selection", "clipboard"]]
    )
    for cmd in cmds:
        if shutil.which(cmd[0]):
            try:
                out = subprocess.check_output(cmd, stderr=subprocess.DEVNULL, timeout=2)
                return out.decode("utf-8", errors="replace").strip()
            except Exception:
                continue
    return ""


def write_clipboard(text: str) -> None:
    if shutil.which("wl-copy"):
        try:
            subprocess.run(
                ["wl-copy"],
                input=text.encode("utf-8"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=2,
                check=False,
            )
            return
        except Exception:
            pass
    if shutil.which("xclip"):
        try:
            subprocess.run(
                ["xclip", "-i", "-selection", "clipboard"],
                input=text.encode("utf-8"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=2,
                check=False,
            )
        except Exception:
            pass


def clear_clipboard() -> None:
    if shutil.which("wl-copy"):
        try:
            subprocess.run(["wl-copy", "--clear"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, check=False)
        except Exception:
            pass


BROWSER_CLASS_PATTERNS = (
    "chromium",
    "chrome",
    "brave",
    "edge",
    "firefox",
    "zen",
    "vivaldi",
    "librewolf",
    "floorp",
    "waterfox",
    "opera",
    "helium",
    "epiphany",
    "qutebrowser",
    "thorium",
    "ungoogled",
)

BROWSER_TITLE_SUFFIX_RE = re.compile(
    r"\s+[-—–|]\s+(?:"
    r"Chromium|Google Chrome|Brave|Microsoft\s*Edge|Mozilla Firefox|Firefox|"
    r"Zen Browser|Zen|Vivaldi|LibreWolf|Floorp|Waterfox|Opera|Helium|"
    r"qutebrowser|Thorium"
    r")(?:\s*\([^)]*\))?\s*$",
    re.I,
)


def get_active_hypr_window() -> dict[str, Any]:
    if not shutil.which("hyprctl"):
        return {}
    try:
        raw = subprocess.check_output(["hyprctl", "activewindow", "-j"], stderr=subprocess.DEVNULL, timeout=2)
        data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def is_browser_window(win: dict[str, Any]) -> bool:
    cls = f"{win.get('class', '')} {win.get('initialClass', '')}".lower()
    if not cls.strip():
        return False
    return any(pat in cls for pat in BROWSER_CLASS_PATTERNS)


def clean_browser_title(raw_title: str) -> str:
    title = str(raw_title or "").strip()
    if not title:
        return ""
    cleaned = BROWSER_TITLE_SUFFIX_RE.sub("", title).strip()
    return cleaned or title


def capture_browser_url_hyprland(win: dict[str, Any]) -> str:
    """Grab the active browser tab URL natively via Hyprland sendshortcut without clobbering the user's clipboard."""
    addr = str(win.get("address") or "").strip()
    if not addr or not shutil.which("hyprctl") or not shutil.which("wl-paste") or not shutil.which("wl-copy"):
        return ""

    # Snapshot previous clipboard (preserve text or detect non-text so we don't clobber images/files)
    had_text_clip = False
    prev_clip = ""
    try:
        types = subprocess.check_output(["wl-paste", "--list-types"], stderr=subprocess.DEVNULL, timeout=1).decode("utf-8", errors="replace")
        if any(t.startswith("text/") or t in ("UTF8_STRING", "STRING") for t in types.splitlines()):
            prev_clip = read_clipboard(primary=False)
            had_text_clip = True
    except Exception:
        prev_clip = read_clipboard(primary=False)
        had_text_clip = bool(prev_clip)

    sentinel = f"__TIP_CLIP_{os.getpid()}_{int(time.time() * 1000)}__"
    target = f"address:{addr}"
    grabbed = ""
    try:
        write_clipboard(sentinel)
        # Brief settle so physical Alt+P release doesn't interfere
        time.sleep(0.06)
        subprocess.run(["hyprctl", "dispatch", "sendshortcut", f"CTRL, L, {target}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, check=False)
        time.sleep(0.09)
        subprocess.run(["hyprctl", "dispatch", "sendshortcut", f"CTRL, C, {target}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, check=False)

        # Wait up to 0.36s for the browser to publish the URL to Wayland clipboard
        for _ in range(9):
            time.sleep(0.04)
            cur = read_clipboard(primary=False)
            if cur and cur != sentinel:
                grabbed = cur
                break

        # Unfocus address bar so reading position/shortcuts stay clean
        subprocess.run(["hyprctl", "dispatch", "sendshortcut", f", Escape, {target}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, check=False)
    finally:
        if had_text_clip:
            write_clipboard(prev_clip)
        else:
            clear_clipboard()

    urls = extract_urls_from_text(grabbed)
    return urls[0] if urls else ""


def clip_universal(conn: sqlite3.Connection) -> dict[str, Any]:
    """
    Universal Omarchy Alt+P capture:
    1. If a browser window is focused, grab its active tab URL & title natively via Hyprland.
    2. Otherwise (or if tab has no public URL), check Wayland primary selection, then clipboard.
    """
    win = get_active_hypr_window()
    url = ""
    fallback_title = ""
    captured_from = ""

    if is_browser_window(win):
        url = capture_browser_url_hyprland(win)
        if url:
            fallback_title = clean_browser_title(str(win.get("title") or ""))
            captured_from = "browser"

    if not url:
        sel_urls = extract_urls_from_text(read_clipboard(primary=True))
        if sel_urls:
            url = sel_urls[0]
            captured_from = "selection"

    if not url:
        clip_urls = extract_urls_from_text(read_clipboard(primary=False))
        if clip_urls:
            url = clip_urls[0]
            captured_from = "clipboard"

    if not url:
        return {
            "status": "empty",
            "capturedFrom": "none",
            "error": "No public article URL found in active browser tab, selection, or clipboard.",
        }

    res = add_article(
        conn,
        url=url,
        title=fallback_title,
        kind="article" if captured_from == "browser" else "link",
        extraction_status="pending",
    )
    res["capturedFrom"] = captured_from
    return res


# ----------------------------------------------------------- Discover


def fetch_discover(conn: sqlite3.Connection, topic: str = "All", subreddits: list[str] | None = None, limit: int = 12) -> dict[str, Any]:
    args: dict[str, Any] = {"topic": topic or "All", "limit": max(1, min(25, int(limit or 12)))}
    clean_subs = [s.strip().lstrip("r/").strip("/") for s in (subreddits or []) if s.strip()]
    if clean_subs:
        args["subreddits"] = clean_subs[:5]
        args["topic"] = "Reddit"
    try:
        data = mcp_call_tool("get_front_page", args, timeout=25)
        stories = data.get("stories") if isinstance(data.get("stories"), list) else []
        stories = [story for story in stories[:args["limit"]] if isinstance(story, dict)]
        payload = {
            "topic": args["topic"],
            "subreddits": clean_subs,
            "fetchedAt": now_iso(),
            "count": len(stories),
            "stories": stories,
            "error": "",
        }
        atomic_write_json(discover_cache_path(), payload)
        write_state_snapshot(conn)
        return payload
    except Exception as exc:
        cached = load_discover_cache()
        cached["error"] = str(exc)
        atomic_write_json(discover_cache_path(), cached)
        write_state_snapshot(conn)
        return cached


# ----------------------------------------------------------- Offline Snapshot


def write_offline_edition_html(
    edition_id: int,
    title: str,
    generated_at: str,
    edition_url: str,
    stories: list[dict[str, Any]],
    local_articles_by_canon: dict[str, dict[str, Any]],
    estimated_pages: int,
) -> str:
    """Create a self-contained printable offline HTML fallback of the edition."""
    out_path = editions_dir() / f"edition-{edition_id}.html"
    date_label = generated_at[:10]
    blocks = []
    for i, st in enumerate(stories, 1):
        st_url = str(st.get("url") or "")
        local = local_articles_by_canon.get(canonical_url(st_url), {})
        body_text = local.get("body") or local.get("summary") or st.get("summary") or ""
        paras = "".join(
            f"<p>{html.escape(p.strip())}</p>"
            for p in re.split(r"\n{2,}", body_text)
            if p.strip()
        )
        if not paras:
            paras = f'<p class="muted">Read full formatted edition online: <a href="{html.escape(st_url)}">{html.escape(st_url)}</a></p>'
        meta_bits = [b for b in (st.get("source"), local.get("author"), st.get("topic")) if b]
        blocks.append(
            f"""
            <article>
              <div class="num">{i:02d}</div>
              <h2>{html.escape(str(st.get("title") or "Untitled"))}</h2>
              <div class="meta">{html.escape(" · ".join(meta_bits))}</div>
              {paras}
              <div class="src"><a href="{html.escape(st_url)}">{html.escape(st_url)}</a></div>
            </article>
            """
        )
    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{html.escape(title)} — {html.escape(date_label)}</title>
<style>
  body {{ font-family: Georgia, "Liberation Serif", serif; background: #faf9f6; color: #1e1e1b; max-width: 820px; margin: 36px auto; padding: 0 24px; line-height: 1.55; }}
  header {{ text-align: center; border-bottom: 3px double #1e1e1b; padding-bottom: 14px; margin-bottom: 24px; }}
  h1 {{ font-size: 38px; margin: 0 0 6px; letter-spacing: -0.5px; }}
  .sub {{ font-family: sans-serif; font-size: 13px; color: #666; }}
  .banner {{ font-family: sans-serif; font-size: 13px; background: #f0eee6; padding: 10px 14px; border-left: 3px solid #e84a24; margin-bottom: 24px; }}
  article {{ border-bottom: 1px solid #deddd6; padding: 16px 0; }}
  .num {{ font-family: monospace; font-size: 12px; color: #666; }}
  h2 {{ margin: 4px 0 6px; font-size: 22px; }}
  .meta {{ font-family: sans-serif; font-size: 12px; color: #666; margin-bottom: 10px; }}
  .src {{ font-family: sans-serif; font-size: 12px; margin-top: 8px; word-break: break-all; }}
  .muted {{ color: #666; font-style: italic; }}
  a {{ color: #1e1e1b; }}
  @media print {{ .banner {{ display: none; }} body {{ margin: 0; max-width: none; background: #fff; }} }}
</style>
</head>
<body>
  <header>
    <h1>{html.escape(title)}</h1>
    <div class="sub">{html.escape(date_label)} · {len(stories)} stories · est. {estimated_pages} pages (offline cache)</div>
  </header>
  <div class="banner">
    Offline archive copy cached by Omarchy plugin. Full typeset broadsheet &amp; PDF:
    <a href="{html.escape(edition_url)}">{html.escape(edition_url)}</a>
  </div>
  {''.join(blocks)}
</body>
</html>
"""
    atomic_write_text(out_path, doc)
    return str(out_path)


# ----------------------------------------------------------- Newspaper Generation


def prune_archive(conn: sqlite3.Connection, settings: dict[str, Any]) -> None:
    max_count = int(settings.get("archiveMaxCount") or 50)
    retention_days = int(settings.get("archiveRetentionDays") or 90)
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=retention_days)).replace(microsecond=0).isoformat()
    old_rows = conn.execute(
        """
        SELECT id, local_html_path, local_pdf_path FROM editions
        WHERE generated_at < ?
           OR id NOT IN (SELECT id FROM editions ORDER BY generated_at DESC, id DESC LIMIT ?)
        """,
        (cutoff, max_count),
    ).fetchall()
    for r in old_rows:
        for p in (r["local_html_path"], r["local_pdf_path"]):
            if p and os.path.isfile(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass
        conn.execute("DELETE FROM editions WHERE id = ?", (r["id"],))


def generate_newspaper(
    conn: sqlite3.Connection,
    *,
    mode: str = "my_print",
    batch: int = 1,
    archive_included: bool | None = None,
    schedule_key: str = "",
) -> dict[str, Any]:
    settings = load_settings()
    if mode not in ("my_print", "morning", "scheduled"):
        mode = settings["defaultMode"]

    # Prevent duplicate scheduled run for the same day
    if schedule_key:
        existing_sched = conn.execute(
            "SELECT * FROM editions WHERE schedule_key = ? LIMIT 1",
            (schedule_key,),
        ).fetchone()
        if existing_sched:
            return {
                "status": "already_generated",
                "edition": row_to_edition(existing_sched),
            }

    rows = conn.execute(
        """
        SELECT * FROM articles
        WHERE archived = 0 AND removed = 0 AND selected = 1
        ORDER BY sort_order ASC, id ASC
        """
    ).fetchall()
    selected_articles = [row_to_article(r) for r in rows]
    local_only = [a for a in selected_articles if not is_valid_http_url(a["url"])]
    valid_articles = [a for a in selected_articles if is_valid_http_url(a["url"])]

    batch_idx = max(1, int(batch or 1))
    total_batches = max(1, (len(valid_articles) + MAX_URLS_PER_EDITION - 1) // MAX_URLS_PER_EDITION) if valid_articles else 1
    if batch_idx > total_batches:
        batch_idx = total_batches
    start = (batch_idx - 1) * MAX_URLS_PER_EDITION
    batch_articles = valid_articles[start : start + MAX_URLS_PER_EDITION]

    effective_mode = mode
    if mode == "scheduled":
        effective_mode = settings["defaultMode"]
        if effective_mode == "my_print" and not batch_articles:
            # For scheduled morning delivery when collection is empty, fall back to morning topics
            effective_mode = "morning"

    if effective_mode == "my_print" and not batch_articles:
        msg = (
            "No public article URLs selected. Local-only text selections cannot be sent to The Internet Print API."
            if local_only
            else "Your collection is empty. Add at least one article before generating My Print."
        )
        set_meta(conn, "last_error", msg)
        conn.commit()
        write_state_snapshot(conn)
        return {"status": "error", "error": msg}

    # Build MCP build_newspaper arguments
    masthead = str(settings.get("mastheadName") or "The Internet Print").strip()[:60]
    if total_batches > 1 and effective_mode == "my_print":
        masthead = f"{masthead} (Pt {batch_idx}/{total_batches})"[:60]

    mcp_args: dict[str, Any] = {
        "name": masthead,
        "targetPages": int(settings["targetPages"]),
        "size": settings["size"],
        "lang": settings["lang"],
        "color": bool(settings["color"]),
        "printStyle": settings["printStyle"],
        "sectionBreaks": bool(settings["sectionBreaks"]),
        "includeWatch": bool(settings["includeWatch"]),
        "includeCrossword": bool(settings["includeCrossword"]),
        "crosswordDifficulty": settings["crosswordDifficulty"],
        "includeComic": bool(settings["includeComic"]),
        "includeSher": bool(settings["includeSher"]),
    }

    submitted_urls = [a["url"] for a in batch_articles]
    if effective_mode == "my_print":
        # Exclusively user's collected articles, in chosen order, NO unrelated topics!
        mcp_args["urls"] = submitted_urls
        mcp_args["maxStories"] = len(submitted_urls)
    else:
        # Morning Edition: prioritize collected articles + top up with preferred topics
        topics = list(settings.get("preferredTopics") or []) + list(settings.get("customTopics") or [])
        topics = [t.strip() for t in topics if str(t).strip()]
        if not topics:
            topics = ["AI", "Hacker News", "Tech"]
        if submitted_urls:
            mcp_args["urls"] = submitted_urls
        mcp_args["topics"] = topics
        mcp_args["maxStories"] = max(len(submitted_urls), int(settings["maxStories"]))
        mcp_args["maxStories"] = min(MAX_URLS_PER_EDITION, mcp_args["maxStories"])

    try:
        result = mcp_call_tool("build_newspaper", mcp_args, timeout=GENERATION_TIMEOUT)
        returned_stories = result.get("stories", [])
        if (not isinstance(returned_stories, list) or len(returned_stories) > MAX_URLS_PER_EDITION
                or not all(isinstance(story, dict) for story in returned_stories)):
            raise McpError("Invalid story list in edition.", code="invalid_response")
        story_count = int(result.get("storyCount") or len(returned_stories))
        estimated_pages = int(result.get("estimatedPages") or 0)
    except Exception as exc:
        # NEVER discard or archive user articles on failure!
        set_meta(conn, "last_error", str(exc))
        conn.commit()
        write_state_snapshot(conn)
        return {"status": "error", "error": str(exc)}

    edition_url = str(result.get("editionUrl") or "").strip()
    if not is_valid_http_url(edition_url):
        err = "The Internet Print returned an edition without a valid editionUrl."
        set_meta(conn, "last_error", err)
        conn.commit()
        write_state_snapshot(conn)
        return {"status": "error", "error": err}

    generated_at = now_iso()

    # Verify which submitted articles actually made it into the generated edition!
    returned_canons = {canonical_url(str(s.get("url") or "")) for s in returned_stories}
    included_article_ids: list[int] = []
    failed_articles: list[dict[str, Any]] = []
    for art in batch_articles:
        if art["canonicalUrl"] in returned_canons:
            included_article_ids.append(art["id"])
        else:
            failed_articles.append({"id": art["id"], "url": art["url"], "title": art["title"]})

    should_archive = settings["archiveAfterGenerate"] if archive_included is None else bool(archive_included)
    if should_archive and included_article_ids:
        placeholders = ",".join("?" for _ in included_article_ids)
        conn.execute(
            f"UPDATE articles SET archived = 1, updated_at = ? WHERE id IN ({placeholders})",
            [generated_at, *included_article_ids],
        )

    cur = conn.execute(
        """
        INSERT INTO editions (
            title, mode, generated_at, story_count, estimated_pages, actual_pages,
            edition_url, local_pdf_path, local_html_path, articles_json, settings_json,
            is_unread, schedule_key
        ) VALUES (?, ?, ?, ?, ?, 0, ?, '', '', ?, ?, 1, ?)
        """,
        (
            str(result.get("name") or masthead),
            mode,
            generated_at,
            story_count,
            estimated_pages,
            edition_url,
            json.dumps(returned_stories, ensure_ascii=False),
            json.dumps(mcp_args, ensure_ascii=False),
            schedule_key,
        ),
    )
    edition_id = int(cur.lastrowid)

    # Save offline HTML fallback for the edition
    local_map = {a["canonicalUrl"]: a for a in batch_articles}
    try:
        offline_html = write_offline_edition_html(
            edition_id=edition_id,
            title=str(result.get("name") or masthead),
            generated_at=generated_at,
            edition_url=edition_url,
            stories=returned_stories,
            local_articles_by_canon=local_map,
            estimated_pages=estimated_pages,
        )
        conn.execute("UPDATE editions SET local_html_path = ? WHERE id = ?", (offline_html, edition_id))
    except Exception:
        pass

    if schedule_key:
        set_meta(conn, "last_schedule_key", schedule_key)
    set_meta(conn, "last_error", "")
    prune_archive(conn, settings)
    conn.commit()

    ed_row = conn.execute("SELECT * FROM editions WHERE id = ?", (edition_id,)).fetchone()
    edition = row_to_edition(ed_row)
    write_state_snapshot(conn)

    warnings: list[str] = []
    if failed_articles:
        warnings.append(
            f"{len(failed_articles)} article(s) could not be imported by the server and were kept in your collection."
        )
    if local_only:
        warnings.append(
            f"{len(local_only)} local-only selection(s) were kept locally (API requires public URLs)."
        )
    if total_batches > 1 and effective_mode == "my_print":
        warnings.append(
            f"Generated part {batch_idx} of {total_batches} (API limit is {MAX_URLS_PER_EDITION} URLs per edition)."
        )

    return {
        "status": "ok",
        "edition": edition,
        "includedIds": included_article_ids,
        "failedArticles": failed_articles,
        "warnings": warnings,
        "batch": batch_idx,
        "totalBatches": total_batches,
    }


# ----------------------------------------------------------- Notifications & Desktop Helpers


def self_cli_command() -> str:
    installed = Path.home() / ".local" / "bin" / "tip-cli"
    if installed.exists():
        return str(installed)
    return str(Path(__file__).resolve())


def send_notification(
    headline: str,
    body: str,
    *,
    exec_cmd: list[str] | None = None,
    actions: list[tuple[str, list[str]]] | None = None,
    respect_setting: bool = True,
) -> None:
    if respect_setting and not load_settings().get("desktopNotifications", True):
        return
    icon_path = Path(__file__).resolve().parent.parent / "assets" / "newspaper.svg"
    if shutil.which("omarchy"):
        cmd = ["omarchy", "notification", "send", "--app-name", "The Internet Print"]
        if icon_path.exists():
            cmd.extend(["-i", str(icon_path)])
        cmd.extend([headline, body])
        if actions:
            for label, act_cmd in actions:
                cmd.extend(["--action", label, *act_cmd])
        elif exec_cmd:
            cmd.extend(["--exec", *exec_cmd])
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except Exception:
            pass
    if shutil.which("notify-send"):
        cmd = ["notify-send", "-a", "The Internet Print"]
        if icon_path.exists():
            cmd.extend(["-i", str(icon_path)])
        cmd.extend([headline, body])
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass


def notify_edition_ready(edition: dict[str, Any], is_morning: bool = False) -> None:
    stories = edition["storyCount"]
    noun = "story" if stories == 1 else "stories"
    if edition.get("actualPages", 0) > 0:
        pages_text = f"{edition['actualPages']} pages"
    elif edition.get("estimatedPages", 0) > 0:
        pages_text = f"~{edition['estimatedPages']} pages (est.)"
    else:
        pages_text = "ready to print"
    lead = "Your morning paper is ready." if is_morning else "Your newspaper is ready."
    body = f"{lead}\n{stories} {noun} · {pages_text}"
    cli = self_cli_command()
    send_notification(
        "The Internet Print",
        body,
        actions=[
            ("Read newspaper", [cli, "open-edition", str(edition["id"])]),
            ("Open collection", ["omarchy-shell", "shell", "open", PLUGIN_ID]),
        ],
    )


def open_target(url_or_path: str) -> bool:
    for opener in ("xdg-open", "gio"):
        if shutil.which(opener):
            cmd = [opener, "open", url_or_path] if opener == "gio" else [opener, url_or_path]
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    return False


def is_online(endpoint: str) -> bool:
    try:
        site = derive_site_url(endpoint)
        req = urllib.request.Request(site, method="HEAD", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=3):
            return True
    except Exception:
        return False


def open_edition(conn: sqlite3.Connection, edition_id: int | None = None, notify_if_empty: bool = False) -> dict[str, Any]:
    if edition_id is not None:
        row = conn.execute("SELECT * FROM editions WHERE id = ?", (edition_id,)).fetchone()
    else:
        row = conn.execute("SELECT * FROM editions ORDER BY generated_at DESC, id DESC LIMIT 1").fetchone()
    if not row:
        if notify_if_empty:
            send_notification("The Internet Print", "No generated editions yet. Collect articles and generate one first.")
        return {"status": "empty"}
    ed = row_to_edition(row)
    conn.execute("UPDATE editions SET is_unread = 0 WHERE id = ?", (ed["id"],))
    conn.commit()
    write_state_snapshot(conn)

    settings = load_settings()
    target = ed["editionUrl"]
    used_offline = False
    if ed["localPdfPath"] and os.path.isfile(ed["localPdfPath"]) and not is_online(settings["endpoint"]):
        target = ed["localPdfPath"]
        used_offline = True
    elif ed["localHtmlPath"] and os.path.isfile(ed["localHtmlPath"]) and not is_online(settings["endpoint"]):
        target = ed["localHtmlPath"]
        used_offline = True
    open_target(target)
    return {"status": "opened", "edition": ed, "target": target, "offline": used_offline}


# ----------------------------------------------------------- Systemd Morning Timer


def timer_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "systemd/user/the-internet-print-morning.timer"


def systemctl(*args: str) -> str:
    if os.environ.get("TIP_SKIP_SYSTEMCTL"):
        raise RuntimeError("Timer changes were skipped. Delivery is not confirmed.")
    try:
        result = subprocess.run(["systemctl", "--user", *args], check=True, capture_output=True, text=True, timeout=12)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"systemctl {args[0]} failed. Check your user session and retry.") from exc
    return result.stdout


def apply_timer(settings: dict[str, Any]) -> dict[str, Any]:
    timer = timer_path()
    ensure_directory(timer.parent)
    service = timer.with_suffix(".service")
    previous_service, previous_timer = revision(service), revision(timer)
    script = str(Path(__file__).resolve()).replace("%", "%%").replace("$", "$$")
    if any(c in script for c in "\r\n"):
        raise ValueError("Invalid installation path.")
    cli = "/usr/bin/python3 " + json.dumps(script, ensure_ascii=False)
    hour_min = settings["deliveryTime"]
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", hour_min):
        raise ValueError("Invalid delivery time.")
    enabled = settings["autoDelivery"] is True

    service_content = f"""[Unit]
Description=The Internet Print — Automatic Morning Edition Delivery
After=network-online.target graphical-session.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart={cli} scheduled-delivery
Environment=PATH=%h/.local/bin:/usr/share/omarchy/bin:/usr/local/bin:/usr/bin:/bin
"""

    timer_content = f"""[Unit]
Description=The Internet Print — Daily Morning Delivery ({hour_min})

[Timer]
OnCalendar=*-*-* {hour_min}:00
Persistent=true
RandomizedDelaySec=60
Unit=the-internet-print-morning.service

[Install]
WantedBy=timers.target
"""

    atomic_replace(service, service_content.encode(), expected=previous_service)
    atomic_replace(timer, timer_content.encode(), expected=previous_timer)
    systemctl("daemon-reload")
    if enabled:
        systemctl("enable", timer.name)
        systemctl("restart", timer.name)  # Also reschedule an already active timer.
    else:
        systemctl("disable", "--now", timer.name)
    state = systemctl("show", timer.name, "-p", "UnitFileState", "-p", "ActiveState").splitlines()
    expected = {"UnitFileState=enabled", "ActiveState=active"} if enabled else {
        "UnitFileState=disabled", "ActiveState=inactive"
    }
    if not expected.issubset(state):
        raise RuntimeError("Could not verify the morning timer state. Check systemd and retry.")
    return {
        "enabled": enabled, "deliveryTime": hour_min, "servicePath": str(service),
        "timerPath": str(timer), "systemctlApplied": True,
    }


def commit_schedule(current: dict, updated: dict, initial) -> dict[str, Any]:
    # Caller holds the configuration lock. A crash or failed disable must never
    # leave a stale timer authorized to submit URLs. Save retries a failed change.
    cfg = config_path()
    pending = {**current, "autoDelivery": False, "timerSyncPending": True}
    atomic_write_json(cfg, pending, expected=initial)
    before_sync = revision(cfg)
    result = apply_timer(updated)
    updated.pop("timerSyncPending", None)
    atomic_write_json(cfg, updated, expected=before_sync)
    return result


def sync_systemd_timer() -> dict[str, Any]:
    with configuration_lock(xdg_config_dir()):
        initial = revision(config_path())
        settings = load_settings()
        return commit_schedule(settings, settings, initial)


def remove_timer() -> None:
    with configuration_lock(xdg_config_dir()):
        timer = timer_path()
        service = timer.with_suffix(".service")
        if not timer.parent.exists():
            return
        ensure_directory(timer.parent)
        has_timer, has_service = owned_file(timer), owned_file(service)
        if not (has_timer or has_service):
            return
        if has_timer:
            systemctl("disable", "--now", timer.name)
        if has_service:
            systemctl("stop", service.name)
        timer.unlink(missing_ok=True)
        service.unlink(missing_ok=True)
        systemctl("daemon-reload")


# ----------------------------------------------------------- CLI Dispatch


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tip-cli", description="The Internet Print local store & MCP CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status")
    sub.add_parser("tools-list")

    p_add = sub.add_parser("add")
    p_add.add_argument("--url", default="")
    p_add.add_argument("--title", default="")
    p_add.add_argument("--source", default="")
    p_add.add_argument("--author", default="")
    p_add.add_argument("--lead-image", default="")
    p_add.add_argument("--reading-time", type=int, default=0)
    p_add.add_argument("--word-count", type=int, default=0)
    p_add.add_argument("--summary", default="")
    p_add.add_argument("--body", default="")
    p_add.add_argument("--selection", default="")
    p_add.add_argument("--kind", default="article")
    p_add.add_argument("--extraction-status", default="extracted")
    p_add.add_argument("--json-stdin", action="store_true")
    p_add.add_argument("--notify", action="store_true")

    p_bulk = sub.add_parser("add-urls")
    p_bulk.add_argument("--text", default="")
    p_bulk.add_argument("--no-fetch", action="store_true")
    p_bulk.add_argument("--notify", action="store_true")

    p_clip = sub.add_parser("add-clipboard")
    p_clip.add_argument("--no-fetch", action="store_true")
    p_clip.add_argument("--notify", action="store_true")

    p_univ = sub.add_parser("clip-universal")
    p_univ.add_argument("--no-hydrate", action="store_true")
    p_univ.add_argument("--notify", action="store_true")

    p_chk = sub.add_parser("check-url")
    p_chk.add_argument("url")

    p_rm = sub.add_parser("remove")
    p_rm.add_argument("id", type=int)

    sub.add_parser("undo-remove")
    p_uadd = sub.add_parser("undo-add")
    p_uadd.add_argument("--notify", action="store_true")

    p_sel = sub.add_parser("toggle-select")
    p_sel.add_argument("id", type=int)

    p_sall = sub.add_parser("select-all")
    p_sall.add_argument("value", choices=["0", "1", "true", "false"])

    p_re = sub.add_parser("reorder")
    p_re.add_argument("id", type=int)
    p_re.add_argument("direction", choices=["up", "down", "top", "bottom"])

    p_retry = sub.add_parser("retry-import", help="Send this article URL to the configured MCP service for a preview")
    p_retry.add_argument("id", type=int)

    p_disc = sub.add_parser("discover")
    p_disc.add_argument("--topic", default="All")
    p_disc.add_argument("--subreddits", default="")
    p_disc.add_argument("--limit", type=int, default=12)

    p_gen = sub.add_parser("generate")
    p_gen.add_argument("--mode", default="")
    p_gen.add_argument("--batch", type=int, default=1)
    p_gen.add_argument("--archive-included", action="store_true")
    p_gen.add_argument("--keep-articles", action="store_true")
    p_gen.add_argument("--open", action="store_true")
    p_gen.add_argument("--notify", action="store_true")
    p_gen.add_argument("--schedule-key", default="")

    p_sched = sub.add_parser("scheduled-delivery")
    p_sched.add_argument("--force", action="store_true")

    p_read = sub.add_parser("mark-read")
    p_read.add_argument("id", nargs="?", type=int, default=None)

    p_open = sub.add_parser("open-edition")
    p_open.add_argument("id", type=int)

    p_olat = sub.add_parser("open-latest")
    p_olat.add_argument("--notify", action="store_true")

    p_del = sub.add_parser("delete-edition")
    p_del.add_argument("id", type=int)

    sub.add_parser("settings-get")
    p_sset = sub.add_parser("settings-set")
    p_sset.add_argument("--json", dest="json_str", default="")
    p_sset.add_argument("--json-stdin", action="store_true")

    sub.add_parser("sync-timer")
    sub.add_parser("install-shortcuts")
    sub.add_parser("remove-shortcuts")
    sub.add_parser("install-wrapper")
    sub.add_parser("remove-timer")

    args = parser.parse_args(argv)
    conn = open_db()
    try:
        if args.cmd == "status":
            snap = write_state_snapshot(conn)
            print(json.dumps(snap, ensure_ascii=False))
            return 0

        if args.cmd == "tools-list":
            tools = mcp_tools_list()
            print(json.dumps({"status": "ok", "tools": tools}, ensure_ascii=False))
            return 0

        if args.cmd == "add":
            if args.json_stdin:
                payload = json.loads(sys.stdin.read() or "{}")
            else:
                payload = {
                    "url": args.url,
                    "title": args.title,
                    "source": args.source,
                    "author": args.author,
                    "leadImage": args.lead_image,
                    "readingTimeMin": args.reading_time,
                    "wordCount": args.word_count,
                    "summary": args.summary,
                    "body": args.body,
                    "selectionText": args.selection,
                    "kind": args.kind,
                    "extractionStatus": args.extraction_status,
                }
            res = add_article(
                conn,
                url=payload.get("url", ""),
                title=payload.get("title", ""),
                source=payload.get("source", ""),
                author=payload.get("author", ""),
                lead_image=payload.get("leadImage", "") or payload.get("lead_image", ""),
                reading_time_min=int(payload.get("readingTimeMin") or payload.get("reading_time_min") or 0),
                word_count=int(payload.get("wordCount") or payload.get("word_count") or 0),
                summary=payload.get("summary", ""),
                body=payload.get("body", ""),
                selection_text=payload.get("selectionText", "") or payload.get("selection_text", ""),
                kind=payload.get("kind", "article"),
                extraction_status=payload.get("extractionStatus", "") or payload.get("extraction_status", "extracted"),
            )
            if args.notify:
                if res["status"] == "added":
                    send_notification("Added to The Print", f"{res['article']['title']}\n{res['article']['source']} · {res['article']['readingTimeMin']} min")
                else:
                    send_notification("Already in The Print", res["article"]["title"])
            print(json.dumps(res, ensure_ascii=False))
            return 0

        if args.cmd == "add-urls":
            raw = args.text if args.text else sys.stdin.read()
            res = add_urls_bulk(conn, raw)
            if args.notify:
                if res.get("addedCount", 0) > 0:
                    first = res["added"][0]
                    msg = first["title"] if res["addedCount"] == 1 else f"Added {res['addedCount']} articles to your next edition."
                    send_notification("Added to The Print", msg)
                elif res.get("duplicateCount", 0) > 0:
                    send_notification("Already in The Print", res["duplicates"][0]["title"])
                else:
                    send_notification("The Internet Print", "No valid article URL found.")
            print(json.dumps(res, ensure_ascii=False))
            return 0

        if args.cmd == "add-clipboard":
            clip = read_clipboard()
            res = add_urls_bulk(conn, clip)
            if args.notify:
                if res.get("addedCount", 0) > 0:
                    first = res["added"][0]
                    msg = (
                        f"{first['title']}\n{first['source']} · {first['readingTimeMin']} min"
                        if res["addedCount"] == 1
                        else f"Added {res['addedCount']} articles from clipboard."
                    )
                    send_notification("Added to The Print", msg)
                elif res.get("duplicateCount", 0) > 0:
                    send_notification("Already in The Print", res["duplicates"][0]["title"])
                else:
                    send_notification("The Internet Print", "Clipboard does not contain an article URL.")
            print(json.dumps(res, ensure_ascii=False))
            return 0

        if args.cmd == "clip-universal":
            res = clip_universal(conn)
            if args.notify:
                cli = self_cli_command()
                if res.get("status") == "added":
                    art = res["article"]
                    send_notification(
                        "Added to The Print",
                        f"{art['title']}\n{art['source']}",
                        actions=[
                            ("Undo", [cli, "undo-add", "--notify"]),
                            ("Open panel", ["omarchy-shell", "shell", "open", PLUGIN_ID]),
                        ],
                    )
                elif res.get("status") == "duplicate":
                    art = res["article"]
                    send_notification("Already in The Print", art["title"])
                else:
                    send_notification(
                        "The Internet Print",
                        "Open an article in your browser (or copy/select a URL) and press Alt+P.",
                    )
            print(json.dumps(res, ensure_ascii=False))
            return 0

        if args.cmd == "check-url":
            canon = canonical_url(args.url)
            row = conn.execute(
                "SELECT id, title FROM articles WHERE canonical_url = ? AND archived = 0 AND removed = 0",
                (canon,),
            ).fetchone()
            print(json.dumps({"collected": bool(row), "id": int(row["id"]) if row else None, "canonicalUrl": canon}))
            return 0

        if args.cmd == "remove":
            res = remove_article(conn, args.id)
            print(json.dumps(res, ensure_ascii=False))
            return 0

        if args.cmd == "undo-remove":
            res = undo_remove(conn)
            print(json.dumps(res, ensure_ascii=False))
            return 0

        if args.cmd == "undo-add":
            res = undo_add(conn)
            if args.notify and res.get("status") == "undone":
                send_notification("Removed from The Print", res.get("title", "Last article removed."))
            print(json.dumps(res, ensure_ascii=False))
            return 0

        if args.cmd == "toggle-select":
            res = toggle_select(conn, args.id)
            print(json.dumps(res, ensure_ascii=False))
            return 0

        if args.cmd == "select-all":
            res = select_all(conn, args.value in ("1", "true"))
            print(json.dumps(res, ensure_ascii=False))
            return 0

        if args.cmd == "reorder":
            res = reorder_article(conn, args.id, args.direction)
            print(json.dumps(res, ensure_ascii=False))
            return 0

        if args.cmd == "retry-import":
            res = retry_import(conn, args.id)
            print(json.dumps(res, ensure_ascii=False))
            return 0

        if args.cmd == "discover":
            subs = [s.strip() for s in args.subreddits.split(",") if s.strip()] if args.subreddits else []
            res = fetch_discover(conn, topic=args.topic, subreddits=subs, limit=args.limit)
            print(json.dumps(res, ensure_ascii=False))
            return 0

        if args.cmd == "generate":
            settings = load_settings()
            mode = args.mode or settings["defaultMode"]
            arch: bool | None = None
            if args.archive_included:
                arch = True
            elif args.keep_articles:
                arch = False
            res = generate_newspaper(
                conn,
                mode=mode,
                batch=args.batch,
                archive_included=arch,
                schedule_key=args.schedule_key,
            )
            if res.get("status") == "ok":
                if args.notify:
                    notify_edition_ready(res["edition"], is_morning=(mode != "my_print"))
                if args.open:
                    open_edition(conn, res["edition"]["id"])
            elif args.notify:
                send_notification("The Internet Print — Generation Failed", res.get("error", "Could not generate newspaper."))
            print(json.dumps(res, ensure_ascii=False))
            return 0 if res.get("status") in ("ok", "already_generated") else 1

        if args.cmd == "scheduled-delivery":
            # A persistent timer may fire during enable. Wait for the verified decision.
            with configuration_lock(xdg_config_dir()):
                settings = load_settings()
            if not args.force and not settings.get("autoDelivery", False):
                print(json.dumps({"status": "disabled"}))
                return 0
            key = "" if args.force else local_today_key()
            res = generate_newspaper(conn, mode="scheduled", batch=1, archive_included=None, schedule_key=key)
            if res.get("status") == "ok":
                notify_edition_ready(res["edition"], is_morning=True)
            elif res.get("status") == "error":
                send_notification(
                    "The Internet Print",
                    f"Morning delivery could not complete (articles preserved).\n{res.get('error', '')}",
                )
            print(json.dumps(res, ensure_ascii=False))
            return 0 if res.get("status") in ("ok", "already_generated") else 1

        if args.cmd == "mark-read":
            if args.id is not None:
                conn.execute("UPDATE editions SET is_unread = 0 WHERE id = ?", (args.id,))
            else:
                conn.execute("UPDATE editions SET is_unread = 0")
            conn.commit()
            write_state_snapshot(conn)
            print(json.dumps({"status": "ok"}))
            return 0

        if args.cmd == "open-edition":
            res = open_edition(conn, args.id)
            print(json.dumps(res, ensure_ascii=False))
            return 0

        if args.cmd == "open-latest":
            res = open_edition(conn, None, notify_if_empty=args.notify)
            print(json.dumps(res, ensure_ascii=False))
            return 0

        if args.cmd == "delete-edition":
            row = conn.execute("SELECT local_html_path, local_pdf_path FROM editions WHERE id = ?", (args.id,)).fetchone()
            if row:
                for p in (row["local_html_path"], row["local_pdf_path"]):
                    if p and os.path.isfile(p):
                        try:
                            os.unlink(p)
                        except OSError:
                            pass
                conn.execute("DELETE FROM editions WHERE id = ?", (args.id,))
                conn.commit()
            write_state_snapshot(conn)
            print(json.dumps({"status": "deleted", "id": args.id}))
            return 0

        if args.cmd == "settings-get":
            print(json.dumps(load_settings(), ensure_ascii=False))
            return 0

        if args.cmd == "settings-set":
            raw = sys.stdin.read() if args.json_stdin else args.json_str
            patch = json.loads(raw or "{}")
            updated = save_settings(patch)
            write_state_snapshot(conn)
            print(json.dumps(updated, ensure_ascii=False))
            return 0

        if args.cmd == "sync-timer":
            res = sync_systemd_timer()
            write_state_snapshot(conn)
            print(json.dumps(res, ensure_ascii=False))
            return 0

        if args.cmd == "install-wrapper":
            with configuration_lock(xdg_config_dir()):
                install_wrapper()
            return 0

        if args.cmd == "remove-timer":
            remove_timer()
            return 0

        if args.cmd in ("install-shortcuts", "remove-shortcuts"):
            res = install_shortcuts_native(remove=args.cmd == "remove-shortcuts")
            write_state_snapshot(conn)
            print(json.dumps(res, ensure_ascii=False))
            return 0

    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        error = {"status": "error", "error": str(exc)[:300]}
        if args.cmd in ("settings-set", "sync-timer"):
            try:
                snap = write_state_snapshot(conn)
                if snap["settings"].get("timerSyncPending"):
                    error.update(systemctlApplied=False, error="Delivery is paused. " + error["error"])
            except (OSError, ValueError, RuntimeError):
                pass  # Report the original error even if the snapshot path is unsafe.
        print(json.dumps(error))
        return 1
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
