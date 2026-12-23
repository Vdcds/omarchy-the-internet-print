#!/usr/bin/env python3
"""Automated unit and integration tests for The Internet Print Omarchy plugin."""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import socketserver
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "plugin" / "backend"))
import tip_cli  # noqa: E402


class MockMcpServer:
    def __init__(self, handler_fn):
        self.handler_fn = handler_fn
        self.requests = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                outer.requests.append(body)
                status, headers, payload = outer.handler_fn(body)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(json.dumps(payload).encode("utf-8"))

            def log_message(self, *args):
                pass

        self.httpd = socketserver.TCPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/api/mcp"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


class TipBackendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        os.environ["TIP_DATA_DIR"] = str(base / "data")
        os.environ["TIP_CONFIG_DIR"] = str(base / "config")
        os.environ["TIP_CACHE_DIR"] = str(base / "cache")
        os.environ["TIP_SKIP_SYSTEMCTL"] = "1"
        self.conn = tip_cli.open_db()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_canonical_url_and_duplicate_prevention(self):
        u1 = "https://www.Example.com/blog/post/?utm_source=hn&b=2&a=1#section"
        u2 = "https://example.com/blog/post?a=1&b=2&fbclid=xyz"
        self.assertEqual(tip_cli.canonical_url(u1), tip_cli.canonical_url(u2))

        r1 = tip_cli.add_article(self.conn, url=u1, title="First Post", body="word " * 450)
        self.assertEqual(r1["status"], "added")
        self.assertEqual(r1["article"]["readingTimeMin"], 2)

        r2 = tip_cli.add_article(self.conn, url=u2, title="Duplicate Post")
        self.assertEqual(r2["status"], "duplicate")

        snap = tip_cli.build_state_snapshot(self.conn)
        self.assertEqual(snap["totalCount"], 1)

    def test_reorder_remove_undo_and_selection(self):
        a = tip_cli.add_article(self.conn, url="https://a.example/1", title="One")["article"]
        b = tip_cli.add_article(self.conn, url="https://b.example/2", title="Two")["article"]
        c = tip_cli.add_article(self.conn, url="https://c.example/3", title="Three")["article"]

        # Move C up -> [A, C, B]
        tip_cli.reorder_article(self.conn, c["id"], "up")
        ids = [x["id"] for x in tip_cli.build_state_snapshot(self.conn)["articles"]]
        self.assertEqual(ids, [a["id"], c["id"], b["id"]])

        # Toggle selection on A
        tip_cli.toggle_select(self.conn, a["id"])
        snap = tip_cli.build_state_snapshot(self.conn)
        self.assertEqual(snap["selectedCount"], 2)
        self.assertEqual(snap["totalCount"], 3)

        # Remove B and undo remove
        tip_cli.remove_article(self.conn, b["id"])
        snap = tip_cli.build_state_snapshot(self.conn)
        self.assertEqual(snap["totalCount"], 2)
        self.assertTrue(snap["canUndoRemove"])
        self.assertEqual(snap["lastRemovedTitle"], "Two")

        restored = tip_cli.undo_remove(self.conn)
        self.assertEqual(restored["status"], "restored")
        self.assertEqual(tip_cli.build_state_snapshot(self.conn)["totalCount"], 3)

        # Undo last add (C)
        undone = tip_cli.undo_add(self.conn)
        self.assertEqual(undone["status"], "undone")
        self.assertEqual(tip_cli.build_state_snapshot(self.conn)["totalCount"], 2)

    def test_bulk_url_extraction(self):
        text = "Check https://a.example/one, also https://b.example/two?utm_medium=email and https://a.example/one!"
        urls = tip_cli.extract_urls_from_text(text)
        self.assertEqual(len(urls), 2)
        res = tip_cli.add_urls_bulk(self.conn, text, fetch_meta=False)
        self.assertEqual(res["addedCount"], 2)

    def test_my_print_batching_and_partial_import_verification(self):
        # Add 12 articles -> 2 batches (10 + 2); mock server drops article #2 to verify it is NOT archived!
        added = []
        for i in range(1, 13):
            added.append(
                tip_cli.add_article(
                    self.conn,
                    url=f"https://news.example/story-{i}",
                    title=f"Story {i}",
                    body="body text " * 100,
                )["article"]
            )

        def mock_handler(req):
            args = req["params"]["arguments"]
            urls = args["urls"]
            # Simulate server failing to import story-2
            included = [u for u in urls if not u.endswith("story-2")]
            return 200, {}, {
                "jsonrpc": "2.0",
                "id": req["id"],
                "result": {
                    "structuredContent": {
                        "editionUrl": "https://theinternetprint.site/e/test123",
                        "name": args["name"],
                        "storyCount": len(included),
                        "estimatedPages": 5,
                        "stories": [
                            {"title": f"Title {u}", "source": "news.example", "topic": "Tech", "url": u}
                            for u in included
                        ],
                    }
                },
            }

        with MockMcpServer(mock_handler) as srv:
            tip_cli.save_settings({"endpoint": srv.url, "archiveAfterGenerate": True})
            res1 = tip_cli.generate_newspaper(self.conn, mode="my_print", batch=1)
            self.assertEqual(res1["status"], "ok")
            self.assertEqual(res1["totalBatches"], 2)
            # My Print MUST NOT pass topics!
            sent_args = srv.requests[0]["params"]["arguments"]
            self.assertNotIn("topics", sent_args)
            self.assertEqual(len(sent_args["urls"]), 10)
            self.assertEqual(sent_args["maxStories"], 10)
            # 9 verified articles archived; story-2 + batch 2 (story-11, story-12) remain active!
            self.assertEqual(len(res1["failedArticles"]), 1)
            self.assertTrue(res1["failedArticles"][0]["url"].endswith("story-2"))
            remaining = [a["url"] for a in tip_cli.build_state_snapshot(self.conn)["articles"]]
            self.assertEqual(len(remaining), 3)
            self.assertIn("https://news.example/story-2", remaining)
            self.assertIn("https://news.example/story-11", remaining)
            self.assertIn("https://news.example/story-12", remaining)
            # Offline HTML cache created
            self.assertTrue(Path(res1["edition"]["localHtmlPath"]).exists())

    def test_morning_edition_and_scheduled_dedup(self):
        tip_cli.add_article(self.conn, url="https://blog.example/a", title="Collected A")

        def mock_handler(req):
            args = req["params"]["arguments"]
            return 200, {}, {
                "jsonrpc": "2.0",
                "id": req["id"],
                "result": {
                    "structuredContent": {
                        "editionUrl": "https://theinternetprint.site/e/morning1",
                        "name": args["name"],
                        "storyCount": 6,
                        "estimatedPages": 6,
                        "stories": [
                            {"title": "Collected A", "source": "blog.example", "topic": "Tech", "url": "https://blog.example/a"},
                            {"title": "Fresh AI", "source": "OpenAI", "topic": "AI", "url": "https://ai.example/1"},
                        ],
                    }
                },
            }

        with MockMcpServer(mock_handler) as srv:
            tip_cli.save_settings({"endpoint": srv.url, "preferredTopics": ["AI", "Hacker News"], "maxStories": 6})
            res = tip_cli.generate_newspaper(self.conn, mode="morning", schedule_key="2026-12-24")
            self.assertEqual(res["status"], "ok")
            sent = srv.requests[0]["params"]["arguments"]
            self.assertEqual(sent["urls"], ["https://blog.example/a"])
            self.assertEqual(sent["topics"], ["AI", "Hacker News"])
            self.assertEqual(sent["maxStories"], 6)

            # Second run for same schedule_key MUST deduplicate without calling server again!
            dup = tip_cli.generate_newspaper(self.conn, mode="scheduled", schedule_key="2026-12-24")
            self.assertEqual(dup["status"], "already_generated")
            self.assertEqual(len(srv.requests), 1)

    def test_error_handling_preserves_articles(self):
        tip_cli.add_article(self.conn, url="https://keep.example/1", title="Must Survive")

        # 1. Rate limit 429
        with MockMcpServer(lambda req: (429, {"Retry-After": "30"}, {"error": "slow down"})) as srv:
            tip_cli.save_settings({"endpoint": srv.url, "archiveAfterGenerate": True})
            res = tip_cli.generate_newspaper(self.conn, mode="my_print")
            self.assertEqual(res["status"], "error")
            self.assertIn("429", res["error"])
            self.assertEqual(tip_cli.build_state_snapshot(self.conn)["totalCount"], 1)

        # 2. MCP tool isError
        with MockMcpServer(lambda req: (200, {}, {"jsonrpc": "2.0", "id": req["id"], "result": {"isError": True, "content": [{"type": "text", "text": "No readable stories"}]}})) as srv:
            tip_cli.save_settings({"endpoint": srv.url})
            res = tip_cli.generate_newspaper(self.conn, mode="my_print")
            self.assertEqual(res["status"], "error")
            self.assertIn("No readable stories", res["error"])
            self.assertEqual(tip_cli.build_state_snapshot(self.conn)["totalCount"], 1)

        # 3. JSON-RPC protocol error
        with MockMcpServer(lambda req: (200, {}, {"jsonrpc": "2.0", "id": req["id"], "error": {"code": -32601, "message": "Method not found"}})) as srv:
            tip_cli.save_settings({"endpoint": srv.url})
            res = tip_cli.generate_newspaper(self.conn, mode="my_print")
            self.assertEqual(res["status"], "error")
            self.assertIn("Method not found", res["error"])
            self.assertEqual(tip_cli.build_state_snapshot(self.conn)["totalCount"], 1)

        # 4. Offline / unreachable port
        tip_cli.save_settings({"endpoint": "http://127.0.0.1:1/api/mcp"})
        res = tip_cli.generate_newspaper(self.conn, mode="my_print")
        self.assertEqual(res["status"], "error")
        self.assertEqual(tip_cli.build_state_snapshot(self.conn)["totalCount"], 1)

    def test_native_messaging_stdio_bridge(self):
        host_script = str(REPO_ROOT / "native-host" / "tip_native_host.py")

        def rpc(payload: dict) -> dict:
            raw = json.dumps(payload).encode("utf-8")
            frame = struct.pack("=I", len(raw)) + raw
            proc = subprocess.run(
                [sys.executable, host_script],
                input=frame,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=os.environ.copy(),
                check=True,
            )
            out = proc.stdout
            self.assertGreaterEqual(len(out), 4)
            n = struct.unpack("=I", out[:4])[0]
            return json.loads(out[4 : 4 + n].decode("utf-8"))

        ping = rpc({"action": "ping"})
        self.assertTrue(ping["ok"])
        self.assertEqual(ping["totalCount"], 0)

        added = rpc({
            "action": "add",
            "article": {
                "url": "https://sqlite.org/about.html",
                "title": "About SQLite",
                "source": "sqlite.org",
                "body": "SQLite is a C-language library " * 80,
                "readingTimeMin": 4,
            },
        })
        self.assertTrue(added["ok"])
        self.assertEqual(added["status"], "added")
        self.assertEqual(added["totalCount"], 1)

        # Verify state.json was atomically updated for the Omarchy widget
        snap = json.loads(tip_cli.state_path().read_text(encoding="utf-8"))
        self.assertEqual(snap["totalCount"], 1)
        self.assertEqual(snap["articles"][0]["title"], "About SQLite")

        # Duplicate check via native host
        dup = rpc({"action": "add", "article": {"url": "https://www.sqlite.org/about.html?utm_source=x", "title": "About SQLite"}})
        self.assertEqual(dup["status"], "duplicate")
        self.assertEqual(dup["totalCount"], 1)

        # Undo via native host
        undone = rpc({"action": "undo_add"})
        self.assertEqual(undone["status"], "undone")
        self.assertEqual(undone["totalCount"], 0)

    def test_extension_manifests_and_deterministic_id(self):
        cr = json.loads((REPO_ROOT / "browser-extension" / "chromium" / "manifest.json").read_text())
        ff = json.loads((REPO_ROOT / "browser-extension" / "firefox" / "manifest.json").read_text())

        # Must be ONE-CLICK: no default_popup!
        self.assertNotIn("default_popup", cr["action"])
        self.assertNotIn("default_popup", ff["action"])
        self.assertIn("nativeMessaging", cr["permissions"])
        self.assertIn("nativeMessaging", ff["permissions"])
        self.assertEqual(ff["browser_specific_settings"]["gecko"]["id"], "the-internet-print@omarchy.local")

        # Verify deterministic Chromium extension ID matches install.sh
        der = base64.b64decode(cr["key"])
        digest = hashlib.sha256(der).digest()[:16]
        derived_id = "".join(chr(ord("a") + (b >> 4)) + chr(ord("a") + (b & 0xF)) for b in digest)
        install_text = (REPO_ROOT / "install.sh").read_text()
        self.assertIn(f'CHROMIUM_EXT_ID="{derived_id}"', install_text)


if __name__ == "__main__":
    unittest.main()
