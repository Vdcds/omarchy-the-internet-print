#!/usr/bin/env python3
"""Automated unit and integration tests for The Internet Print Omarchy plugin."""

from __future__ import annotations

import http.server
import io
import json
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "backend"))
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
                if callable(payload):
                    payload(self.wfile)
                else:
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
        self.enterContext(mock.patch.dict(os.environ, {
            "HOME": str(base), "XDG_CONFIG_HOME": str(base / ".config"), "TIP_SKIP_HYPRCTL": "1"
        }))
        os.environ["TIP_DATA_DIR"] = str(base / "data")
        os.environ["TIP_CONFIG_DIR"] = str(base / "config")
        os.environ["TIP_CACHE_DIR"] = str(base / "cache")
        os.environ["TIP_SKIP_SYSTEMCTL"] = "1"
        self.conn = tip_cli.open_db()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_private_sqlite_and_upgrade_under_permissive_umask(self):
        old = os.umask(0)
        self.addCleanup(os.umask, old)
        with mock.patch.dict(os.environ, {"TIP_DATA_DIR": str(Path(self.tmp.name) / "legacy")}):
            db = tip_cli.db_path()
            files = [db, Path(str(db) + "-wal"), Path(str(db) + "-shm")]
            with closing(tip_cli.open_db()) as conn:
                tip_cli.add_article(conn, url="https://example.com/private")
                for path in files:
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                    path.chmod(0o644)
                db.parent.chmod(0o755)
                tip_cli.editions_dir().chmod(0o755)
                reopened = tip_cli.open_db()
                try:
                    self.assertEqual(tip_cli.build_state_snapshot(reopened)["totalCount"], 1)
                    for path in files:
                        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                    for path in (db.parent, tip_cli.editions_dir()):
                        self.assertEqual(path.stat().st_mode & 0o777, 0o700)
                finally:
                    reopened.close()

    def test_sqlite_symlinks_are_refused(self):
        target = Path(self.tmp.name) / "unrelated"
        target.write_text("unchanged")
        target.chmod(0o644)
        for suffix in ("", "-wal", "-shm", "-journal"):
            with self.subTest(suffix=suffix), mock.patch.dict(os.environ, {
                "TIP_DATA_DIR": str(Path(self.tmp.name) / ("test-db" + suffix))
            }):
                db = tip_cli.db_path()
                db.parent.mkdir()
                Path(str(db) + suffix).symlink_to(target)
                with self.assertRaises(PermissionError):
                    tip_cli.open_db()
                self.assertEqual(target.stat().st_mode & 0o777, 0o644)
                self.assertEqual(target.read_text(), "unchanged")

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
        res = tip_cli.add_urls_bulk(self.conn, text)
        self.assertEqual(res["addedCount"], 2)

    def test_save_paths_are_offline_until_explicit_preview(self):
        with mock.patch("urllib.request.OpenerDirector.open") as network, mock.patch("subprocess.Popen") as child, \
             mock.patch.object(tip_cli, "read_clipboard", return_value="https://example.com/clipboard"), \
             mock.patch.object(tip_cli, "get_active_hypr_window", return_value={"class": "zen"}), \
             mock.patch.object(tip_cli, "capture_browser_url_hyprland", return_value="https://example.com/tab"), \
             mock.patch("builtins.print"):
            for args in (["add", "--url", "https://example.com/single"], ["add-clipboard"],
                         ["add-urls", "--text", "https://example.com/a https://example.com/b"], ["clip-universal"]):
                self.assertEqual(tip_cli.main(args), 0)
            articles = tip_cli.build_state_snapshot(self.conn)["articles"]
            self.assertEqual(len(articles), 5)
            network.assert_not_called()
            child.assert_not_called()
        with mock.patch.object(tip_cli, "mcp_call_tool", return_value={"body": "Sample text"}) as call:
            preview = tip_cli.retry_import(self.conn, articles[0]["id"])
            self.assertEqual(preview["article"]["body"], "Sample text")
            call.assert_called_once_with("import_article", {"url": articles[0]["url"]}, timeout=25)

    def test_same_title_does_not_archive_an_unverified_url(self):
        tip_cli.add_urls_bulk(self.conn, "https://example.com/a https://example.com/b")
        first = tip_cli.build_state_snapshot(self.conn)["articles"][0]
        result = {"editionUrl": "https://example.com/edition", "stories": [first]}
        with mock.patch.object(tip_cli, "mcp_call_tool", return_value=result):
            tip_cli.generate_newspaper(self.conn, archive_included=True)
        remaining = tip_cli.build_state_snapshot(self.conn)["articles"]
        self.assertEqual([a["url"] for a in remaining], ["https://example.com/b"])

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
            self.assertEqual(Path(res1["edition"]["localHtmlPath"]).stat().st_mode & 0o777, 0o600)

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

    def test_mcp_body_limits_and_errors(self):
        tip_cli.add_article(self.conn, url="https://example.com/kept")
        cases = [(200, {"Content-Length": "100000000"}, "too large"),
                 (200, {}, "too large"), (503, {}, "HTTP 503"),
                 (302, {"Location": "/other"}, "HTTP 302"),
                 (429, {"Retry-After": "invalid"}, "429")]
        for status, headers, expected in cases:
            with self.subTest(status=status, headers=headers), mock.patch.object(tip_cli, "MAX_MCP_BYTES", 256), \
                 MockMcpServer(lambda _: (status, headers, {"error": "secret" * 1000})) as srv:
                tip_cli.save_settings({"endpoint": srv.url})
                res = tip_cli.generate_newspaper(self.conn, archive_included=True)
                self.assertIn(expected, res["error"])
                self.assertNotIn("secret", res["error"])
                self.assertEqual(len(srv.requests), 1)
                self.assertEqual(tip_cli.build_state_snapshot(self.conn)["totalCount"], 1)

    def test_trickling_response_has_wall_clock_deadline(self):
        def trickle(stream):
            try:
                for _ in range(50):
                    stream.write(b" ")
                    time.sleep(0.04)
            except ConnectionError:
                pass

        tip_cli.add_article(self.conn, url="https://example.com/slow")
        with MockMcpServer(lambda _: (200, {}, trickle)) as srv, \
             mock.patch.object(tip_cli, "GENERATION_TIMEOUT", 0.3):
            tip_cli.save_settings({"endpoint": srv.url})
            start = time.monotonic()
            res = tip_cli.generate_newspaper(self.conn, archive_included=True)
            self.assertLess(time.monotonic() - start, 1.5)
            self.assertIn("timed out", res["error"])
            self.assertEqual(tip_cli.build_state_snapshot(self.conn)["totalCount"], 1)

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

    def test_universal_alt_p_browser_and_fallback_capture(self):
        # Browser class recognition & title suffix cleanup
        self.assertTrue(tip_cli.is_browser_window({"class": "chromium", "initialClass": "chromium"}))
        self.assertTrue(tip_cli.is_browser_window({"class": "zen", "initialClass": "zen"}))
        self.assertTrue(tip_cli.is_browser_window({"class": "firefox", "initialClass": "firefox"}))
        self.assertFalse(tip_cli.is_browser_window({"class": "Alacritty", "initialClass": "Alacritty"}))

        self.assertEqual(tip_cli.clean_browser_title("Why SQLite Is Everywhere - Chromium"), "Why SQLite Is Everywhere")
        self.assertEqual(tip_cli.clean_browser_title("Inside the New Space Race — Zen Browser"), "Inside the New Space Race")
        self.assertEqual(tip_cli.clean_browser_title("Broadsheet — Mozilla Firefox"), "Broadsheet")

        # 1. Active browser window captures URL + cleaned title directly
        with mock.patch.object(tip_cli, "get_active_hypr_window", return_value={"class": "zen", "address": "0x1", "title": "The Need to Read — Zen Browser"}), \
             mock.patch.object(tip_cli, "capture_browser_url_hyprland", return_value="https://paulgraham.com/read.html"):
            res = tip_cli.clip_universal(self.conn)
            self.assertEqual(res["status"], "added")
            self.assertEqual(res["capturedFrom"], "browser")
            self.assertEqual(res["article"]["title"], "The Need to Read")

            # Pressing Alt+P again on same page prevents duplicates
            dup = tip_cli.clip_universal(self.conn)
            self.assertEqual(dup["status"], "duplicate")

        # 2. Non-browser window falls back to Wayland primary selection, then clipboard
        with mock.patch.object(tip_cli, "get_active_hypr_window", return_value={"class": "Alacritty", "address": "0x2", "title": "Terminal"}), \
             mock.patch.object(tip_cli, "read_clipboard", side_effect=lambda primary=False: "https://sqlite.org/about.html" if primary else ""):
            res = tip_cli.clip_universal(self.conn)
            self.assertEqual(res["status"], "added")
            self.assertEqual(res["capturedFrom"], "selection")

        with mock.patch.object(tip_cli, "get_active_hypr_window", return_value={"class": "Alacritty", "address": "0x2", "title": "Terminal"}), \
             mock.patch.object(tip_cli, "read_clipboard", side_effect=lambda primary=False: "" if primary else "https://en.wikipedia.org/wiki/Broadsheet"):
            res = tip_cli.clip_universal(self.conn)
            self.assertEqual(res["status"], "added")
            self.assertEqual(res["capturedFrom"], "clipboard")

        # 3. Verify install.sh registers universal ALT + P binding
        install_text = (REPO_ROOT / "install.sh").read_text()
        self.assertIn('"$BIN_DIR/tip-cli" install-shortcuts', install_text)

    def test_redirected_writes_refused(self):
        victim = Path(self.tmp.name) / "victim"
        victim.write_text("original")
        bindings = tip_cli.bindings_lua_path()
        wrapper = Path.home() / ".local/bin/tip-cli"
        timer = tip_cli.timer_path()
        bindings.parent.mkdir(parents=True)
        bindings.write_text("-- user settings")
        for target, action in [(wrapper, tip_cli.install_shortcuts_native),
                               (bindings, tip_cli.install_shortcuts_native),
                               (timer, tip_cli.sync_systemd_timer),
                               (timer.with_suffix(".service"), tip_cli.sync_systemd_timer),
                               (tip_cli.config_path(), lambda: tip_cli.save_settings({"color": True}))]:
            with self.subTest(target=target):
                target.parent.mkdir(parents=True, exist_ok=True)
                target.unlink(missing_ok=True)
                target.symlink_to(victim)
                with self.assertRaises(PermissionError):
                    action()
                self.assertTrue(target.is_symlink())
                self.assertEqual(victim.read_text(), "original")
                target.unlink()
        self.assertFalse(timer.with_suffix(".service").exists())
        timer.parent.rmdir()
        timer.parent.symlink_to(victim.parent, target_is_directory=True)
        with self.assertRaises(PermissionError):
            tip_cli.sync_systemd_timer()
        self.assertFalse((victim.parent / timer.name).exists())

    def test_interrupted_and_competing_shortcut_updates(self):
        path = tip_cli.bindings_lua_path()
        path.parent.mkdir(parents=True)
        path.write_bytes(b"-- original\r\n")
        path.chmod(0o600)
        with mock.patch.object(tip_cli, "install_wrapper", return_value=Path("/tmp/tip-cli")), \
             mock.patch("shutil.which", return_value=None), mock.patch("os.replace", side_effect=OSError("disk error")):
            with self.assertRaises(OSError):
                tip_cli.install_shortcuts_native()
        self.assertEqual(path.read_bytes(), b"-- original\r\n")
        self.assertFalse(list(path.parent.glob(".tip-*")))

        def edited(*args):
            path.write_text("-- external edit\n")
            return "block", [], []

        with mock.patch.object(tip_cli, "shortcut_block", side_effect=edited):
            with self.assertRaisesRegex(RuntimeError, "changed during update"):
                tip_cli.install_shortcuts_native()
        self.assertEqual(path.read_text(), "-- external edit\n")
        with mock.patch("shutil.which", return_value=None), ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _: tip_cli.install_shortcuts_native(), range(8)))
        self.assertEqual(path.read_text().count(tip_cli.MARKER_START), 1)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        tip_cli.install_shortcuts_native(remove=True)
        self.assertEqual(path.read_text(), "-- external edit\n")
        damaged = "-- existing\n" + tip_cli.MARKER_START + "\n-- keep me\n"
        path.write_text(damaged)
        with self.assertRaises(ValueError):
            tip_cli.install_shortcuts_native()
        self.assertEqual(path.read_text(), damaged)

    def test_concurrent_settings_merge(self):
        patches = [{"color": True}, {"targetPages": 9}, {"lang": "hi"}, {"mastheadName": "Daily"}]
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(tip_cli.save_settings, patches))
        for patch in patches:
            self.assertLessEqual(patch.items(), tip_cli.load_settings().items())

    def test_timer_failure_revokes_delivery_and_reports_error(self):
        os.environ.pop("TIP_SKIP_SYSTEMCTL", None)
        for failure in ("daemon-reload", "enable", "restart", "disable", "show", "wrong-state"):
            with self.subTest(failure=failure):
                enabling = failure != "disable"
                tip_cli.atomic_write_json(tip_cli.config_path(), {**tip_cli.DEFAULT_SETTINGS, "autoDelivery": not enabling})

                def run(cmd, **kwargs):
                    self.assertTrue(kwargs["check"])
                    self.assertGreater(kwargs["timeout"], 0)
                    if cmd[2] == failure:
                        raise subprocess.CalledProcessError(1, cmd)
                    return subprocess.CompletedProcess(cmd, 0, stdout="ActiveState=inactive\nUnitFileState=disabled\n")

                out = io.StringIO()
                with mock.patch("subprocess.run", side_effect=run), redirect_stdout(out):
                    code = tip_cli.main(["settings-set", "--json", json.dumps({"autoDelivery": enabling})])
                self.assertEqual(code, 1)
                self.assertFalse(json.loads(out.getvalue())["systemctlApplied"])
                self.assertFalse(tip_cli.load_settings()["autoDelivery"])
                self.assertFalse(json.loads(tip_cli.state_path().read_text())["settings"]["autoDelivery"])
                with mock.patch.object(tip_cli, "generate_newspaper") as build, redirect_stdout(io.StringIO()):
                    self.assertEqual(tip_cli.main(["scheduled-delivery"]), 0)
                    build.assert_not_called()

    def test_timer_enable_reschedule_and_verified_disable(self):
        os.environ.pop("TIP_SKIP_SYSTEMCTL", None)
        with mock.patch("subprocess.run") as run:
            run.return_value.stdout = "UnitFileState=enabled\nActiveState=active\n"
            tip_cli.save_settings({"autoDelivery": True})
            tip_cli.save_settings({"deliveryTime": "09:45"})
            timer = tip_cli.timer_path()
            self.assertIn("09:45:00", timer.read_text())
            self.assertTrue(tip_cli.load_settings()["autoDelivery"])
            self.assertEqual([c.args[0][2] for c in run.call_args_list].count("restart"), 2)
            run.return_value.stdout = "UnitFileState=disabled\nActiveState=inactive\n"
            tip_cli.save_settings({"autoDelivery": False})
            self.assertFalse(tip_cli.load_settings()["autoDelivery"])
            self.assertIn(["systemctl", "--user", "disable", "--now", timer.name], [c.args[0] for c in run.call_args_list])
            self.assertTrue(tip_cli.sync_systemd_timer()["systemctlApplied"])

    def test_source_install_reinstall_uninstall_under_temporary_home(self):
        # Use inert stand-ins for desktop tools. No command may modify the real desktop.
        tools = Path(self.tmp.name) / "tools"
        tools.mkdir()
        for tool in ("omarchy", "hyprctl", "systemctl"):
            (tools / tool).symlink_to("/usr/bin/true")
        bindings = tip_cli.bindings_lua_path()
        bindings.parent.mkdir(parents=True)
        bindings.write_text('-- original\no.bind("ALT + P", "Already mine", "example")\n')
        original = bindings.read_bytes()
        tip_cli.add_article(self.conn, url="https://example.com/preserved")
        env = {**os.environ, "PATH": f"{tools}:/usr/bin"}
        for script in ("install.sh", "install.sh", "uninstall.sh"):
            proc = subprocess.run([str(REPO_ROOT / script)], env=env, capture_output=True, text=True, timeout=20)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            if script == "install.sh":
                self.assertEqual(bindings.read_text().count(tip_cli.MARKER_START), 1)
                self.assertEqual(bindings.read_text().count('"ALT + P"'), 1)
        self.assertEqual(bindings.read_bytes(), original)
        self.assertEqual(tip_cli.build_state_snapshot(self.conn)["totalCount"], 1)

    def test_onboarding_default_and_shortcut_installer(self):
        snap = tip_cli.build_state_snapshot(self.conn)
        self.assertFalse(snap["settings"]["onboardingComplete"])

        # Test safe shortcut installation into temp XDG_CONFIG_HOME
        tmp_cfg = Path(self.tmp.name) / "xdg_cfg"
        hypr_dir = tmp_cfg / "hypr"
        hypr_dir.mkdir(parents=True)
        bindings = hypr_dir / "bindings.lua"
        bindings.write_text('-- user binding\no.bind("SUPER + Q", "Close", hl.dsp.window.close())\n', encoding="utf-8")

        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(tmp_cfg), "TIP_SKIP_HYPRCTL": "1"}):
            self.assertFalse(tip_cli.are_shortcuts_installed())
            res = tip_cli.install_shortcuts_native()
            self.assertEqual(res["status"], "ok")
            self.assertIn("ALT + P", res["installed"])
            self.assertTrue(tip_cli.are_shortcuts_installed())
            # Existing user binding must remain untouched!
            content = bindings.read_text(encoding="utf-8")
            self.assertIn('o.bind("SUPER + Q"', content)
            self.assertIn('o.bind("ALT + P"', content)
            self.assertIn("clip-universal --notify", content)


if __name__ == "__main__":
    unittest.main()
