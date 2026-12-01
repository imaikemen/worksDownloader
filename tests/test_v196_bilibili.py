import http.cookiejar
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app_runtime
import download_history
import engine
import favorite_authors

CORE = engine.get_mod()
PROJECT = Path(__file__).resolve().parents[1]


def _make_bili_cookie_jar(*, logged_in: bool = False):
    jar = http.cookiejar.CookieJar()
    if logged_in:
        c = http.cookiejar.Cookie(
            version=0, name="SESSDATA", value="demo_sessdata_1080p",
            port=None, port_specified=False,
            domain=".bilibili.com", domain_specified=True, domain_initial_dot=True,
            path="/", path_specified=True, secure=True, expires=None,
            discard=False, comment=None, comment_url=None, rest={}, rfc2109=False,
        )
        jar.set_cookie(c)
    return jar


class V196BilibiliPlatformTests(unittest.TestCase):
    def test_bilibili_space_url_normalization_and_profile_detection(self):
        cases = [
            "https://space.bilibili.com/946974",
            "https://space.bilibili.com/946974/",
            "https://space.bilibili.com/946974/video",
            "https://space.bilibili.com/946974/upload/video",
            "https://space.bilibili.com/946974/dynamic",
            "https://m.bilibili.com/space/946974",
        ]
        for raw in cases:
            norm, plat = CORE.submission_url(raw)
            self.assertEqual(plat, "bilibili", raw)
            self.assertEqual(norm, "https://space.bilibili.com/946974/video", raw)
            self.assertTrue(CORE.is_creator_profile_url(norm, plat), raw)

        vid, plat = CORE.submission_url("https://www.bilibili.com/video/BV1xx411c7mD/")
        self.assertEqual(plat, "bilibili")
        self.assertFalse(CORE.is_creator_profile_url(vid, plat))
        self.assertEqual(CORE.submission_content_id(plat, vid), "BV1xx411c7mD")

    def test_bilibili_wbi_signing_and_guest_first_inventory(self):
        # Verify WBI signature produces deterministic w_rid + wts and strips forbidden chars
        signed = CORE._bili_sign_wbi({"mid": "946974", "keyword": "a!b'c(d)e*"}, "0123456789abcdef0123456789abcdef")
        self.assertIn("wts", signed)
        self.assertIn("w_rid", signed)
        self.assertEqual(len(signed["w_rid"]), 32)
        self.assertEqual(signed["keyword"], "abcde")

        # Guest-first inventory (no SESSDATA) paginates WBI arc/search directly without requiring login
        calls = []

        def fake_api_get(opener, cookie_header, path, query, *, referer="", sign_wbi=False):
            calls.append((path, dict(query), sign_wbi, cookie_header))
            if path == "/x/web-interface/card":
                return {"card": {"name": "影视飓风", "face": "http://i0.hdslb.com/bfs/face/demo.jpg", "sign": "无限进步"}}
            if path == "/x/space/wbi/arc/search":
                pn = int(query.get("pn") or 1)
                if pn == 1:
                    return {
                        "page": {"count": 2, "pn": 1, "ps": 30},
                        "list": {"vlist": [
                            {"bvid": "BV1aa411c7m1", "title": "测试视频一", "created": 1760000000, "pic": "http://i0.hdslb.com/bfs/archive/1.jpg", "author": "影视飓风"},
                            {"bvid": "BV1aa411c7m2", "title": "测试视频二", "created": 1759000000, "pic": "//i1.hdslb.com/bfs/archive/2.jpg", "author": "影视飓风"},
                        ]},
                    }
            raise AssertionError(f"unexpected path {path}")

        with patch.object(CORE, "_bili_ensure_guest_buvid", return_value={"b3": "B3_GUEST", "b4": "B4_GUEST", "b_nut": "1700000000"}), \
                patch.object(CORE, "_bili_api_get", side_effect=fake_api_get), \
                patch.object(CORE, "bilibili_creator_collections", return_value=[]):
            creator, items, collections = CORE.bilibili_creator_inventory("https://space.bilibili.com/946974", guest_only=True)

        self.assertEqual(creator["id"], "946974")
        self.assertEqual(creator["name"], "影视飓风")
        self.assertEqual(creator["account"], "946974")
        self.assertEqual(creator["avatar"], "https://i0.hdslb.com/bfs/face/demo.jpg")
        self.assertEqual(creator["access"], "public")
        self.assertTrue(creator["inventory_complete"])
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["id"], "BV1aa411c7m1")
        self.assertEqual(items[0]["preview_urls"], ["https://i0.hdslb.com/bfs/archive/1.jpg"])
        self.assertEqual(items[1]["preview_urls"], ["https://i1.hdslb.com/bfs/archive/2.jpg"])
        # Confirm buvid3/buvid4 guest cookies were attached and WBI signing was requested for arc/search
        arc_call = [c for c in calls if c[0] == "/x/space/wbi/arc/search"][0]
        self.assertTrue(arc_call[2])
        self.assertIn("buvid3=B3_GUEST", arc_call[3])
        self.assertNotIn("SESSDATA=", arc_call[3])

    def test_bilibili_optional_login_unlocks_session_and_favorite_authors(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "dest" / "B站"
            data_dir = Path(td) / "data"
            data_dir.mkdir(parents=True, exist_ok=True)

            logged_jar = _make_bili_cookie_jar(logged_in=True)

            def fake_api_get(opener, cookie_header, path, query, *, referer="", sign_wbi=False):
                if path == "/x/web-interface/card":
                    return {"card": {"name": "测试UP主", "face": "https://i0.hdslb.com/bfs/face/u.jpg", "sign": ""}}
                if path == "/x/space/wbi/arc/search":
                    self.assertIn("SESSDATA=" + "demo_sessdata_1080p", cookie_header)
                    return {
                        "page": {"count": 1, "pn": 1, "ps": 30},
                        "list": {"vlist": [
                            {"bvid": "BV1bb411c7m9", "title": "1080P作品", "created": 1760000000, "pic": "https://i0.hdslb.com/bfs/archive/9.jpg"},
                        ]},
                    }
                raise AssertionError(path)

            with patch.object(app_runtime, "DATA_DIR", data_dir), \
                    patch.object(CORE, "_bili_ensure_guest_buvid", return_value={"b3": "B3", "b4": "B4", "b_nut": "1"}), \
                    patch.object(CORE, "_bili_api_get", side_effect=fake_api_get), \
                    patch.object(CORE, "bilibili_creator_collections", return_value=[]):
                creator, items, _ = CORE.bilibili_creator_inventory("https://space.bilibili.com/12345", cookie_jar=logged_jar)
                self.assertEqual(creator["access"], "session")
                self.assertEqual(len(items), 1)
                self.assertFalse(items[0]["guest_only"])

                # Also verify guest-mode Bilibili inventory can be added to favorite_authors
                guest_manifest = {
                    "platform": "bilibili",
                    "creator": {**creator, "access": "public"},
                    "inventory": {"items": items, "complete": False, "captured_at": "2026-11-22T13:00:00Z"},
                }
                key = favorite_authors.keep("batch-bili-test", guest_manifest, browser="firefox")
                self.assertEqual(key, "bilibili:12345")

    def test_bilibili_guest_fallback_when_browser_not_logged_in(self):
        # When browser has no B站 login cookie, _load_bilibili_browser_jar must NOT raise
        with patch.object(CORE, "extract_platform_browser_cookies", side_effect=CORE.ArchiveError("platform_cookies_missing", "missing", 69)), \
                patch.object(CORE, "platform_cookie_jar", return_value=Path("/nonexistent/bili.txt")):
            jar, from_browser = engine._load_bilibili_browser_jar(CORE, "firefox")
        self.assertIsNone(jar)
        self.assertFalse(from_browser)

    def test_v196_bilibili_ui_markers_and_version(self):
        self.assertRegex(app_runtime.VERSION, r"^\d+\.\d+\.\d+$")
        self.assertIn("bilibili", favorite_authors.PLATFORMS)
        self.assertIn("bilibili", download_history.PLATFORMS)
        self.assertIn("bilibili", engine.AUTHOR_PLATFORMS)
        html = (PROJECT / "index.html").read_text("utf-8")
        self.assertIn(f"<title>作品下载助手 v{app_runtime.VERSION}</title>", html)
        self.assertIn(f"<h1>作品下载助手 v{app_runtime.VERSION}</h1>", html)
        self.assertIn(".favorite-platform.bilibili", html)
        self.assertIn("B站", html)
        self.assertIn("B站 UID", html)
        self.assertIn("1080P", html)
        # Keep zero forbidden network words in user-facing UI
        for forbidden in ("代理", "VPN", "翻墙", "Clash"):
            self.assertNotIn(forbidden, html)


if __name__ == "__main__":
    unittest.main()
