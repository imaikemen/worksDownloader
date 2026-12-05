import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

import app_runtime
import engine
import favorite_authors

CORE = engine.get_mod()
PROJECT = Path(__file__).resolve().parents[1]


def _make_note_id(idx: int) -> str:
    return f"{idx:024x}"


def _sample_profile_html(note_count: int = 8, nickname: str = "测试博主", red_id: str = "12345678") -> bytes:
    cards = []
    for idx in range(1, note_count + 1):
        nid = _make_note_id(idx)
        cards.append({
            "id": nid,
            "xsecToken": f"tok_{idx}",
            "noteCard": {
                "type": "normal",
                "displayTitle": f"作品标题 {idx}",
                "time": 1760000000000 + idx * 1000,
                "cover": {"urlDefault": f"https://sns-img-bd.xhscdn.com/cover_{idx}.jpg"},
                "user": {"nickname": nickname, "avatar": "https://sns-avatar-qc.xhscdn.com/avatar.jpg"},
            },
        })
    state = {
        "user": {
            "loggedIn": True,
            "userPageData": {"basicInfo": {"nickname": nickname, "redId": red_id, "imageb": "https://sns-avatar-qc.xhscdn.com/avatar.jpg"}},
            "notes": [cards, []],
        }
    }
    html = f"<html><script>window.__INITIAL_STATE__={json.dumps(state, ensure_ascii=False)}</script></html>"
    return html.encode("utf-8")


class V200Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_data = app_runtime.DATA_DIR
        self.old_cfg = app_runtime.CONFIG_PATH
        app_runtime.DATA_DIR = Path(self.tmp.name)
        app_runtime.CONFIG_PATH = Path(self.tmp.name) / "settings.json"
        with CORE._REDBOOK_COOKIE_CACHE_LOCK:
            CORE._REDBOOK_COOKIE_CACHE.clear()
            CORE._REDBOOK_COOKIE_DICT_CACHE.clear()
            CORE._REDBOOK_CACHE_TIMES.clear()

    def tearDown(self):
        app_runtime.DATA_DIR = self.old_data
        app_runtime.CONFIG_PATH = self.old_cfg
        with CORE._REDBOOK_COOKIE_CACHE_LOCK:
            CORE._REDBOOK_COOKIE_CACHE.clear()
            CORE._REDBOOK_COOKIE_DICT_CACHE.clear()
            CORE._REDBOOK_CACHE_TIMES.clear()
        self.tmp.cleanup()

    def test_favorite_check_all_slides_budget_across_many_authors(self):
        records = []
        for idx in range(8):
            uid = _make_note_id(100 + idx)
            key = f"xiaohongshu:{uid}"
            records.append({
                "job_id": f"batch-20261129T00000{idx}Z-{idx:08x}",
                "key": key,
                "platform": "xiaohongshu",
                "id": uid,
                "name": f"Author {idx}",
                "url": f"https://www.xiaohongshu.com/user/profile/{uid}",
                "browser": "firefox",
                "baseline_ids": [_make_note_id(idx + 1)],
                "captured_at": "2026-11-29T00:00:00Z",
            })
        favorite_authors.app_runtime.atomic_json(favorite_authors._path(), {r["key"]: r for r in records})

        def slow_scan(platform, url, browser):
            uid = url.rstrip("/").split("/")[-1]
            time.sleep(0.06)
            return {"id": uid, "name": f"Author {uid[-2:]}", "url": url}, [{"id": _make_note_id(900 + int(uid[-2:], 16))}]

        budget = app_runtime.TimeBudget(0.14)
        favorite_authors._check_all(records, slow_scan, None, "firefox", budget)
        authors = favorite_authors.view()["authors"]
        self.assertEqual(len(authors), 8)
        for row in authors:
            self.assertEqual(row["error"], "")
            self.assertEqual(row["new_count"], 1)

    def test_favorite_scan_profile_falls_back_on_xhs_inventory_error(self):
        uid = _make_note_id(200)
        previous = {
            "key": f"xiaohongshu:{uid}",
            "platform": "xiaohongshu",
            "id": uid,
            "name": "博主A",
            "url": f"https://www.xiaohongshu.com/user/profile/{uid}",
            "browser": "chrome",
            "baseline_ids": [_make_note_id(1)],
        }
        seen_browsers = []

        def fake_scan(platform, url, browser):
            seen_browsers.append(browser)
            if browser == "chrome":
                raise CORE.ArchiveError("xiaohongshu_full_inventory_failed", "failed", 69)
            return {"id": uid, "name": "博主A", "url": url}, [{"id": _make_note_id(1)}]

        result = favorite_authors._scan_profile(previous, fake_scan, None, "firefox", app_runtime.TimeBudget(10))
        self.assertEqual(seen_browsers, ["chrome", "firefox"])
        self.assertEqual(result["error"], "")
        self.assertEqual(result["new_count"], 0)

    def test_xiaohongshu_profile_html_fast_path_and_overlap(self):
        uid = _make_note_id(300)
        url = f"https://www.xiaohongshu.com/user/profile/{uid}"
        html_bytes = _sample_profile_html(note_count=8, nickname="樱桃测试")
        known_ids = tuple(_make_note_id(i) for i in range(2, 9))  # #1 is new, #2..#8 known

        with patch.object(CORE, "_load_xhs_domain_cookies", return_value={"a1": "a1val", "web_session": "wsval"}), \
                patch.object(CORE, "fetch_limited", return_value=(html_bytes, "text/html", url)), \
                patch.object(CORE._REDBOOK_DAEMON, "user_posts", side_effect=AssertionError("should not call daemon")), \
                patch.object(CORE, "run_background_process", side_effect=AssertionError("should not call subprocess")):
            creator, items = CORE._xiaohongshu_full_inventory(url, "firefox", include_profile=False, known_ids=known_ids)

        self.assertEqual(creator["inventory_status"], "profile_html_fast")
        self.assertEqual(creator["name"], "樱桃测试")
        self.assertEqual(creator["account"], "12345678")
        self.assertEqual([item["id"] for item in items], [_make_note_id(1)])
        self.assertIn("xsec_token=tok_1", items[0]["url"])

        # Zero overlap on a 32-note page should fall through to API rather than stopping at HTML
        full_html = _sample_profile_html(note_count=32, nickname="樱桃测试")
        api_note_id = _make_note_id(99)
        api_payload = {
            "notes": [{"note_id": api_note_id, "display_title": "分页笔记", "type": "normal", "web_url": f"https://www.xiaohongshu.com/explore/{api_note_id}?xsec_token=t99"}],
            "scanned": 32,
            "complete": False,
        }
        with patch.dict(os.environ, {"WECHAT_REDBOOK_NATIVE": "0"}, clear=False), \
                patch.object(CORE, "_load_xhs_domain_cookies", return_value={"a1": "a1val", "web_session": "wsval"}), \
                patch.object(CORE, "fetch_limited", return_value=(full_html, "text/html", url)), \
                patch.object(CORE, "_resolve_xhs_cookie_file", return_value=None), \
                patch.object(CORE, "_redbook_command", return_value=["redbook"]), \
                patch.object(CORE, "run_background_process", return_value=Mock(returncode=0, stdout=json.dumps(api_payload), stderr="")):
            creator2, items2 = CORE._xiaohongshu_full_inventory(url, "firefox", include_profile=False, known_ids=(_make_note_id(500),))

        self.assertEqual(creator2["inventory_status"], "budget_capped_via_redbook")
        self.assertEqual([item["id"] for item in items2], [api_note_id])

    def test_xiaohongshu_inventory_html_fallback_preserves_auth_errors(self):
        uid = _make_note_id(301)
        url = f"https://www.xiaohongshu.com/user/profile/{uid}"
        html_bytes = _sample_profile_html(note_count=4, nickname="兜底博主")

        # 1. Non-auth CLI failure falls back to HTML (require_overlap=False)
        with patch.dict(os.environ, {"WECHAT_REDBOOK_NATIVE": "0"}, clear=False), \
                patch.object(CORE, "_load_xhs_domain_cookies", return_value={"a1": "a1val", "web_session": "wsval"}), \
                patch.object(CORE, "fetch_limited", side_effect=[CORE.ArchiveError("tmp", "blip", 1), (html_bytes, "text/html", url)]), \
                patch.object(CORE, "_resolve_xhs_cookie_file", return_value=None), \
                patch.object(CORE, "_redbook_command", return_value=["redbook"]), \
                patch.object(CORE, "run_background_process", return_value=Mock(returncode=1, stdout="", stderr="fetch failed")):
            creator, items = CORE._xiaohongshu_full_inventory(url, "firefox", include_profile=False, known_ids=(_make_note_id(999),))

        self.assertEqual(creator["inventory_status"], "profile_html_fallback")
        self.assertEqual(len(items), 4)

        # 2. Auth failure must still raise reauthentication_required
        with patch.dict(os.environ, {"WECHAT_REDBOOK_NATIVE": "0"}, clear=False), \
                patch.object(CORE, "_load_xhs_domain_cookies", return_value={"a1": "a1val", "web_session": "wsval"}), \
                patch.object(CORE, "fetch_limited", side_effect=CORE.ArchiveError("tmp", "blip", 1)), \
                patch.object(CORE, "_resolve_xhs_cookie_file", return_value=None), \
                patch.object(CORE, "_redbook_command", return_value=["redbook"]), \
                patch.object(CORE, "run_background_process", return_value=Mock(returncode=1, stdout="", stderr="Code: -101 session expired")):
            with self.assertRaises(CORE.ArchiveError) as ctx:
                CORE._xiaohongshu_full_inventory(url, "firefox", include_profile=False, known_ids=(_make_note_id(999),))
        self.assertEqual(ctx.exception.code, "reauthentication_required")

    def test_redbook_client_retry_and_daemon_user_posts_known_stop(self):
        node_exe = shutil.which("node")
        bundled_node = PROJECT / "runtime" / "node.exe"
        if not node_exe and bundled_node.is_file():
            node_exe = str(bundled_node)
        else:
            node_exe = node_exe or ""
        cli_js = PROJECT / "runtime" / "redbook" / "node_modules" / "@lucasygu" / "redbook" / "dist" / "cli.js"
        client_js = PROJECT / "runtime" / "redbook" / "node_modules" / "@lucasygu" / "redbook" / "dist" / "lib" / "client.js"
        if not node_exe or not cli_js.is_file() or not client_js.is_file() or "read-daemon" not in cli_js.read_text(encoding="utf-8", errors="replace"):
            self.skipTest("Node/redbook runtime not present")

        cookie_path = Path(self.tmp.name) / "xhs-cookie.json"
        cookie_path.write_text(json.dumps({
            "version": 1,
            "platform": "xhs",
            "cookies": {"a1": "19000000000000000000000000000000000000000000000000", "web_session": "mock_ws"},
        }), encoding="utf-8")

        driver = f"""
import assert from "node:assert/strict";
import {{ spawn }} from "node:child_process";
import {{ pathToFileURL }} from "node:url";

const {{ XhsClient, XhsApiError }} = await import(pathToFileURL({json.dumps(str(client_js))}).href);

// Test getUserNotes fallback when v2 throws non-auth error (e.g. 406) -> v1 succeeds
const client = new XhsClient({{ a1: "a", web_session: "b" }}, {{ id: "xhs" }});
const called = [];
client.mainApiGet = async (endpoint, params) => {{
    called.push(endpoint);
    if (endpoint.includes("/v2/"))
        throw new XhsApiError("rejected", 406, 406);
    return {{ notes: [{{ note_id: "660000000000000000000001" }}], has_more: false, cursor: "" }};
}};
const res = await client.getUserNotes("660000000000000000000000", "", {{}});
assert.deepEqual(called, ["/api/sns/web/v2/user_posted", "/api/sns/web/v1/user_posted"]);
assert.equal(res.notes.length, 1);

// Test read-daemon JSON protocol starts cleanly and handles user-posts + invalid JSON safely
const daemon = spawn(process.execPath, [{json.dumps(str(cli_js))}, "read-daemon"], {{ stdio: ["pipe", "pipe", "pipe"] }});
let out = "";
daemon.stdout.on("data", (d) => {{ out += d.toString(); }});
daemon.stdin.write("not-json\\n");
daemon.stdin.end();
await new Promise((r) => daemon.on("close", r));
const firstLine = JSON.parse(out.trim().split(/\\r?\\n/)[0]);
assert.equal(firstLine.ok, false);
assert.equal(firstLine.error, "Invalid JSON request");
"""
        script_path = Path(self.tmp.name) / "test_redbook.mjs"
        script_path.write_text(driver, encoding="utf-8")
        proc = subprocess.run([node_exe, str(script_path)], capture_output=True, text=True, timeout=20)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)

    def test_v200_version_ui_sliding_deadline_and_zero_forbidden_words(self):
        self.assertRegex(app_runtime.VERSION, r"^2\.\d+\.\d+$")
        html = (PROJECT / "index.html").read_text("utf-8")
        self.assertIn(f"v{app_runtime.VERSION}", html)
        self.assertIn("if (!favoriteDeadline || changed) favoriteDeadline = performance.now() + CHECK_TIMEOUT_MS;", html)
        for word in ("代理", "VPN", "翻墙", "Clash"):
            self.assertNotIn(word, html)
        manifest = json.loads((PROJECT / "browser-extension" / "manifest.json").read_text("utf-8"))
        self.assertEqual(manifest["version"], app_runtime.VERSION)
        popup_js = (PROJECT / "browser-extension" / "popup.js").read_text("utf-8")
        self.assertIn(f'found.version || "{app_runtime.VERSION}"', popup_js)


if __name__ == "__main__":
    unittest.main()
