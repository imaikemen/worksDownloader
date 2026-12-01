import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from PIL import Image

import app_runtime
import download_history
import engine
import favorite_authors

CORE = engine.get_mod()
PROJECT = Path(__file__).resolve().parents[1]


def _jpeg_bytes(size=(1200, 1600), color="navy"):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def _make_x_tweet(tid, author_id, screen_name, text, *, kind="photo", retweet=False):
    media = []
    if kind == "photo":
        media = [{
            "type": "photo",
            "media_url_https": f"https://pbs.twimg.com/media/pic_{tid}.jpg",
            "original_info": {"width": 1200, "height": 1600},
        }]
    elif kind == "video":
        media = [{
            "type": "video",
            "media_url_https": f"https://pbs.twimg.com/ext_tw_video_thumb/{tid}/pu/img/thumb.jpg",
            "original_info": {"width": 1080, "height": 1920},
            "video_info": {
                "variants": [
                    {"content_type": "video/mp4", "bitrate": 832000, "url": f"https://video.twimg.com/ext_tw_video/{tid}/pu/vid/480x852/low.mp4"},
                    {"content_type": "video/mp4", "bitrate": 2176000, "url": f"https://video.twimg.com/ext_tw_video/{tid}/pu/vid/1080x1920/high.mp4"},
                    {"content_type": "application/x-mpegURL", "url": f"https://video.twimg.com/pl/{tid}.m3u8"},
                ]
            },
        }]
    legacy = {
        "id_str": str(tid),
        "user_id_str": str(author_id),
        "full_text": text,
        "created_at": "Fri Nov 20 12:00:00 +0000 2026",
        "extended_entities": {"media": media},
    }
    if retweet:
        legacy["retweeted_status_result"] = {"result": {"rest_id": "999"}}
    return {
        "__typename": "Tweet",
        "rest_id": str(tid),
        "core": {
            "user_results": {
                "result": {
                    "rest_id": str(author_id),
                    "legacy": {
                        "screen_name": screen_name,
                        "name": "Demo X Creator",
                        "profile_image_url_https": "https://pbs.twimg.com/profile_images/1/a_normal.jpg",
                    },
                }
            }
        },
        "legacy": legacy,
    }


def _timeline_payload(tweets, cursor=""):
    entries = [
        {"entryId": f"tweet-{t['rest_id']}", "content": {"itemContent": {"tweet_results": {"result": t}}}}
        for t in tweets
    ]
    if cursor:
        entries.append({"entryId": "cursor-bottom-1", "content": {"cursorType": "Bottom", "value": cursor}})
    return {
        "data": {
            "user": {
                "result": {
                    "timeline_v2": {
                        "timeline": {
                            "instructions": [{"type": "TimelineAddEntries", "entries": entries}]
                        }
                    }
                }
            }
        }
    }


class V195XPlatformTests(unittest.TestCase):
    def test_x_url_detection_and_normalization(self):
        norm, plat = CORE.submission_url("https://twitter.com/elonmusk/media")
        self.assertEqual((norm, plat), ("https://x.com/elonmusk", "x"))
        self.assertTrue(CORE.is_creator_profile_url(norm, plat))

        st_url, st_plat = CORE.submission_url("https://mobile.x.com/demo_user/status/1850000000000000001/photo/1")
        self.assertEqual((st_url, st_plat), ("https://x.com/demo_user/status/1850000000000000001", "x"))
        self.assertFalse(CORE.is_creator_profile_url(st_url, st_plat))
        self.assertEqual(CORE.submission_content_id("x", st_url), "1850000000000000001")

        # Reserved paths are never treated as creator profiles.
        self.assertFalse(CORE.is_creator_profile_url("https://x.com/explore", "x"))
        self.assertFalse(CORE.is_creator_profile_url("https://x.com/home", "x"))

    def test_x_inventory_filters_retweets_foreign_tweets_and_enforces_10_per_minute_continue(self):
        author_id = "44196397"
        screen = "demo_creator"
        # Build 15 own original media tweets + 1 retweet + 1 foreign/liked tweet + 1 text-only tweet
        page1_tweets = [
            _make_x_tweet(2000000000000000100 + i, author_id, screen, f"原创作品 #{i + 1}", kind="video" if i == 0 else "photo")
            for i in range(13)
        ]
        page1_tweets.append(_make_x_tweet(2000000000000000901, author_id, screen, "转发别人", retweet=True))
        page1_tweets.append(_make_x_tweet(2000000000000000902, "99999999", "other_user", "别人发的赞过"))
        page1_tweets.append(_make_x_tweet(2000000000000000903, author_id, screen, "纯文字无图", kind="none"))

        def fake_graphql(_opener, _ct0, op, variables, **_kwargs):
            if op == "UserByScreenName":
                return {
                    "data": {
                        "user": {
                            "result": {
                                "rest_id": author_id,
                                "legacy": {
                                    "screen_name": screen,
                                    "name": "测试X博主",
                                    "description": "个人简介",
                                    "profile_image_url_https": "https://pbs.twimg.com/profile_images/1/pic_normal.jpg",
                                },
                            }
                        }
                    }
                }
            if op == "UserMedia":
                if not variables.get("cursor"):
                    return _timeline_payload(page1_tweets, cursor="CUR_PAGE_2")
                return _timeline_payload([
                    _make_x_tweet(2000000000000000201, author_id, screen, "第二页作品 A"),
                    _make_x_tweet(2000000000000000202, author_id, screen, "第二页作品 B"),
                ], cursor="")
            raise AssertionError(op)

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            data_dir = base / "data"
            dest = base / "dest"
            data_dir.mkdir()
            with patch.object(app_runtime, "DATA_DIR", data_dir), \
                    patch.object(app_runtime, "CONFIG_PATH", data_dir / "settings.json"), \
                    patch.object(engine, "_CONFIG_PATH", data_dir / "settings.json"), \
                    patch.object(engine, "_EXPLICIT_ROOT", ""), \
                    patch.object(engine, "_DESTINATION", dest), \
                    patch.object(CORE, "_x_opener", return_value=(None, CORE.http.cookiejar.CookieJar(), "ct0_tok")), \
                    patch.object(CORE, "_x_graphql_get", side_effect=fake_graphql), \
                    patch.object(engine, "_load_x_browser_jar", return_value=(CORE.http.cookiejar.CookieJar(), True)), \
                    patch.object(CORE, "save_platform_cookies"), \
                    patch.object(engine, "background_generate_covers"):
                res = engine.inspect_creator(f"https://x.com/{screen}", browser="firefox")
                self.assertTrue(res["ok"])
                self.assertEqual(res["platform"], "x")
                self.assertEqual(len(res["items"]), 10)
                ids = [it["id"] for it in res["items"]]
                self.assertNotIn("2000000000000000901", ids)
                self.assertNotIn("2000000000000000902", ids)
                self.assertNotIn("2000000000000000903", ids)
                self.assertTrue(res["x_pagination"]["has_more"])
                self.assertGreater(res["x_pagination"]["cooldown_remaining"], 0)
                self.assertEqual(Path(res["archive_root"]), (dest / "X").resolve())
                self.assertIn("_400x400.", res["creator"]["avatar"])

                # Calling continue before 60s cooldown expires must be blocked.
                with self.assertRaises(engine.EngineError) as rate_err:
                    engine.continue_x_inventory(res["job_id"], browser="firefox")
                self.assertIn("速率限制", str(rate_err.exception))

                # Fast-forward cooldown past 60s and continue -> drains 3 buffered + 2 from page 2 = 5 new (total 15)
                app_runtime.atomic_json(engine._x_rate_limit_path(), {"next_allowed_at": time.time() - 5})
                cont = engine.continue_x_inventory(res["job_id"], browser="firefox")
                self.assertTrue(cont["ok"])
                self.assertEqual(cont["added"], 5)
                self.assertEqual(len(cont["items"]), 15)
                self.assertFalse(cont["x_pagination"]["has_more"])

    def test_x_graphql_auto_refreshes_query_id_on_404(self):
        calls = []

        class FakeResp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self, _n=-1): return b'{"data":{"ok":true}}'

        class FakeOpener:
            def open(self, req, timeout=20):
                calls.append(req.full_url)
                if len(calls) == 1:
                    raise HTTPError(req.full_url, 404, "Not Found", {}, None)
                return FakeResp()

        with patch.object(CORE, "_x_load_query_ids", return_value={"UserMedia": "OLD_QID"}), \
                patch.object(CORE, "_x_discover_query_ids", return_value={"UserMedia": "NEW_QID"}) as disc:
            payload = CORE._x_graphql_get(FakeOpener(), "ct0_tok", "UserMedia", {"userId": "1"})
        self.assertEqual(payload, {"data": {"ok": True}})
        disc.assert_called_once()
        self.assertIn("/OLD_QID/UserMedia", calls[0])
        self.assertIn("/NEW_QID/UserMedia", calls[1])

    def test_x_process_original_photo_marks_source_match_and_verified(self):
        from quality_verification import verified_work
        img_bytes = _jpeg_bytes((1200, 1600))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mpath = root / "jobs" / "content-20261122T120000Z-abcd1234" / "manifest.json"
            mpath.parent.mkdir(parents=True)
            manifest = {
                "job_id": "content-20261122T120000Z-abcd1234",
                "platform": "x",
                "content_id": "1850000000000000001",
                "source": "https://x.com/demo/status/1850000000000000001",
                "title": "X原图测试",
                "direct_archive": True,
                "author_folder": "测试X博主（demo）",
                "x_media": {
                    "kind": "image_gallery",
                    "content_id": "1850000000000000001",
                    "item_count": 1,
                    "items": [{
                        "kind": "image",
                        "has_still": True,
                        "image_urls": ["https://pbs.twimg.com/media/pic_1?format=jpg&name=orig"],
                        "preview_urls": ["https://pbs.twimg.com/media/pic_1?format=jpg&name=medium"],
                        "width": 1200,
                        "height": 1600,
                    }],
                },
            }

            def fake_dl(url, target, referer, *, max_bytes):
                target.write_bytes(img_bytes)

            with patch.object(CORE, "_download_x_media_url", side_effect=fake_dl):
                done = CORE.process_x_work(manifest, mpath, root)
            self.assertEqual(done["status"], "completed")
            self.assertTrue(done["outputs"][0]["source_match"])
            self.assertTrue(verified_work(done))
            self.assertTrue(CORE._child_output_files_exist(root, done))

    def test_v195_x_ui_markers_and_strict_no_proxy_wording(self):
        self.assertRegex(app_runtime.VERSION, r"^\d+\.\d+\.\d+$")
        self.assertIn("x", favorite_authors.PLATFORMS)
        self.assertIn("x", download_history.PLATFORMS)
        self.assertIn("x", engine.AUTHOR_PLATFORMS)
        html = (PROJECT / "index.html").read_text("utf-8")
        self.assertIn('id="x-network-float"', html)
        self.assertIn("请确认网络状况", html)
        self.assertIn('id="btn-x-continue-inspect"', html)
        self.assertIn("/api/inspect-continue", html)
        self.assertIn('<option value="x">X</option>', html)
        self.assertIn(".favorite-platform.x", html)
        # Ensure zero proxy/VPN wording anywhere in user-facing HTML
        for forbidden in ("代理", "VPN", "翻墙", "Clash"):
            self.assertNotIn(forbidden, html)

    def test_x_discover_client_web_main_js_core_schema_date_and_virtual_nic_dns(self):
        # 1. _x_discover_query_ids must match client-web/main.<hash>.js (no extra prefix segment)
        class FakeResp:
            def __init__(self, body: bytes):
                self._b = body
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self, n=-1): return self._b

        class FakeOpener:
            def open(self, req, timeout=15):
                if req.full_url == "https://x.com/":
                    return FakeResp(b'<script src="https://abs.twimg.com/responsive-web/client-web/main.9ee9fca0f8949e1ca.js"></script>')
                return FakeResp(b'queryId:"AMIBMjtxEEATh4z8V9GtRg",operationName:"UserByScreenName";queryId:"iTSlWbsmD00dAE7Sk9xvIw",operationName:"UserMedia"')

        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"WORKS_ASSISTANT_DATA": td}):
            ops = CORE._x_discover_query_ids(FakeOpener())
            self.assertEqual(ops["UserByScreenName"], "AMIBMjtxEEATh4z8V9GtRg")
            self.assertEqual(ops["UserMedia"], "iTSlWbsmD00dAE7Sk9xvIw")

        # 2. Newer X core/avatar user schema
        uid, screen, name, avatar, _ = CORE._x_extract_user_fields({
            "rest_id": "2009914993261817856",
            "core": {"name": "困晕喵啦", "screen_name": "RezeU77"},
            "avatar": {"image_url": "https://pbs.twimg.com/profile_images/1/abc_normal.jpg"},
            "legacy": {},
        })
        self.assertEqual((uid, screen, name), ("2009914993261817856", "RezeU77", "困晕喵啦"))
        self.assertTrue(avatar.endswith("_400x400.jpg"))

        # 3. RFC 2822 created_at parsing
        ts = CORE._x_parse_created_at("Sat Jan 10 09:07:39 +0000 2026")
        self.assertIsInstance(ts, int)
        self.assertGreater(ts, 1700000000)

        # 4. Virtual NIC mapped addresses allowed for domain names, while loopback/LAN/literals stay blocked
        CORE._PUBLIC_DNS_CACHE.clear()
        with patch.object(CORE.socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("198.18.1.107", 443)), (23, 1, 6, "", ("fdfe:dcba:9876::16b", 443, 0, 0))]):
            CORE.assert_public_dns("pbs.twimg.com")
        CORE._PUBLIC_DNS_CACHE.clear()
        with patch.object(CORE.socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("127.0.0.1", 443))]):
            with self.assertRaises(CORE.ArchiveError):
                CORE.assert_public_dns("evil.example")
        CORE._PUBLIC_DNS_CACHE.clear()
        with patch.object(CORE.socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("198.18.1.107", 443))]):
            with self.assertRaises(CORE.ArchiveError):
                CORE.assert_public_dns("198.18.1.107")


if __name__ == "__main__":
    unittest.main()
