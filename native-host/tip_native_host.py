#!/usr/bin/env python3
"""
Native Messaging Host for The Internet Print Omarchy companion extension.
Communicates over Chrome/Firefox stdio length-prefixed JSON protocol and
writes directly into the local-first SQLite store shared with the Omarchy widget.
"""

from __future__ import annotations

import json
import os
import struct
import sys
from pathlib import Path
from typing import Any

# Locate tip_cli.py whether run from repo or installed plugin dir
_CANDIDATES = [
    Path(__file__).resolve().parent.parent / "plugin" / "backend",
    Path.home() / ".config" / "omarchy" / "plugins" / "vedant.the-internet-print" / "backend",
    Path(__file__).resolve().parent,
]
for _cand in _CANDIDATES:
    if (_cand / "tip_cli.py").exists():
        sys.path.insert(0, str(_cand))
        break

import tip_cli  # noqa: E402


def read_message() -> dict[str, Any] | None:
    raw_len = sys.stdin.buffer.read(4)
    if not raw_len or len(raw_len) < 4:
        return None
    msg_len = struct.unpack("=I", raw_len)[0]
    if msg_len == 0 or msg_len > 10 * 1024 * 1024:
        return None
    raw_msg = sys.stdin.buffer.read(msg_len)
    if len(raw_msg) < msg_len:
        return None
    return json.loads(raw_msg.decode("utf-8"))


def send_message(payload: dict[str, Any]) -> None:
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(struct.pack("=I", len(encoded)))
    sys.stdout.buffer.write(encoded)
    sys.stdout.buffer.flush()


def handle_request(msg: dict[str, Any]) -> dict[str, Any]:
    action = str(msg.get("action") or "")
    conn = tip_cli.open_db()
    try:
        if action == "ping":
            snap = tip_cli.build_state_snapshot(conn)
            return {
                "ok": True,
                "version": "1.0.0",
                "totalCount": snap["totalCount"],
                "collectedUrls": snap["collectedCanonicalUrls"],
                "showBarCount": snap["settings"].get("showBarCount", True),
            }

        if action == "get_state":
            snap = tip_cli.build_state_snapshot(conn)
            return {
                "ok": True,
                "totalCount": snap["totalCount"],
                "collectedUrls": snap["collectedCanonicalUrls"],
                "canUndoAdd": snap["canUndoAdd"],
            }

        if action == "check_url":
            canon = tip_cli.canonical_url(str(msg.get("url") or ""))
            row = conn.execute(
                "SELECT id, title FROM articles WHERE canonical_url = ? AND archived = 0 AND removed = 0",
                (canon,),
            ).fetchone()
            snap = tip_cli.build_state_snapshot(conn)
            return {
                "ok": True,
                "collected": bool(row),
                "id": int(row["id"]) if row else None,
                "canonicalUrl": canon,
                "totalCount": snap["totalCount"],
            }

        if action == "add":
            article = msg.get("article") or {}
            res = tip_cli.add_article(
                conn,
                url=str(article.get("url") or ""),
                title=str(article.get("title") or ""),
                source=str(article.get("source") or ""),
                author=str(article.get("author") or ""),
                lead_image=str(article.get("leadImage") or ""),
                reading_time_min=int(article.get("readingTimeMin") or 0),
                word_count=int(article.get("wordCount") or 0),
                summary=str(article.get("summary") or ""),
                body=str(article.get("body") or ""),
                selection_text=str(article.get("selectionText") or ""),
                kind=str(article.get("kind") or "article"),
                extraction_status=str(article.get("extractionStatus") or "extracted"),
                fetch_if_missing=bool(msg.get("fetchIfMissing", False)),
            )
            snap = tip_cli.build_state_snapshot(conn)
            return {
                "ok": True,
                "status": res["status"],
                "updated": res.get("updated", False),
                "article": res["article"],
                "totalCount": snap["totalCount"],
                "collectedUrls": snap["collectedCanonicalUrls"],
            }

        if action == "undo_add":
            res = tip_cli.undo_add(conn)
            snap = tip_cli.build_state_snapshot(conn)
            return {
                "ok": True,
                "status": res["status"],
                "title": res.get("title", ""),
                "totalCount": snap["totalCount"],
                "collectedUrls": snap["collectedCanonicalUrls"],
            }

        if action == "remove_by_url":
            canon = tip_cli.canonical_url(str(msg.get("url") or ""))
            row = conn.execute(
                "SELECT id FROM articles WHERE canonical_url = ? AND archived = 0 AND removed = 0",
                (canon,),
            ).fetchone()
            if row:
                res = tip_cli.remove_article(conn, int(row["id"]))
                snap = tip_cli.build_state_snapshot(conn)
                return {
                    "ok": True,
                    "status": "removed",
                    "title": res["title"],
                    "totalCount": snap["totalCount"],
                    "collectedUrls": snap["collectedCanonicalUrls"],
                }
            snap = tip_cli.build_state_snapshot(conn)
            return {
                "ok": True,
                "status": "not_found",
                "totalCount": snap["totalCount"],
                "collectedUrls": snap["collectedCanonicalUrls"],
            }

        if action == "remove_by_id":
            aid = int(msg.get("id") or 0)
            res = tip_cli.remove_article(conn, aid)
            snap = tip_cli.build_state_snapshot(conn)
            return {
                "ok": True,
                "status": "removed",
                "title": res["title"],
                "totalCount": snap["totalCount"],
                "collectedUrls": snap["collectedCanonicalUrls"],
            }

        return {"ok": False, "error": f"Unknown action: {action}"}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        conn.close()


def main() -> int:
    while True:
        try:
            msg = read_message()
        except Exception as exc:
            send_message({"ok": False, "error": f"Malformed message: {exc}"})
            return 1
        if msg is None:
            break
        resp = handle_request(msg)
        send_message(resp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
