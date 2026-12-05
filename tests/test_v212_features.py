"""Unit tests for v2.1.2 features across Windows, Android, and iOS.

Covers:
- Preview thumbnail cache stats and safe clearing (never touches downloaded works/history/cookies)
- 6-platform logged-in account profile detection + cookie fingerprint caching
- Multi-channel GitHub + jsDelivr CDN update checker (domestic fallback without proxy)
- iOS background keep-alive settings API & works_ios persistence
- Pure-Python ISOBMFF AVIF dimension fallback & v2.1.2 version alignment across all 3 platforms
"""

from __future__ import annotations

import http.client
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))
if str(PROJECT / "ios" / "python") not in sys.path:
    sys.path.insert(0, str(PROJECT / "ios" / "python"))

import app_runtime  # noqa: E402
from core import media_ops  # noqa: E402
import engine  # noqa: E402
import works_ios  # noqa: E402

CORE = engine.get_mod()


class V212SettingsAndSlimTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.old_data = app_runtime.DATA_DIR
        self.old_cfg = app_runtime.CONFIG_PATH
        self.old_archive = engine.ARCHIVE_ROOT
        self.old_dest = engine._DESTINATION
        self.old_eng_cfg = engine._CONFIG_PATH
        app_runtime.DATA_DIR = Path(self.tmp.name) / "data"
        app_runtime.DATA_DIR.mkdir(parents=True, exist_ok=True)
        app_runtime.CONFIG_PATH = app_runtime.DATA_DIR / "settings.json"
        engine._CONFIG_PATH = app_runtime.CONFIG_PATH
        engine.ARCHIVE_ROOT = Path(self.tmp.name) / "archive"
        engine.ARCHIVE_ROOT.mkdir(parents=True, exist_ok=True)
        engine._DESTINATION = engine.ARCHIVE_ROOT

    def tearDown(self):
        works_ios.stop()
        works_ios.set_bridge_override(None)
        media_ops.unregister_backend()
        app_runtime.DATA_DIR = self.old_data
        app_runtime.CONFIG_PATH = self.old_cfg
        engine.ARCHIVE_ROOT = self.old_archive
        engine._DESTINATION = self.old_dest
        engine._CONFIG_PATH = self.old_eng_cfg
        self.tmp.cleanup()

    def test_preview_cache_stats_and_safe_clear_preserves_works(self):
        # Create preview thumbnails in both root/.preview and platform/.preview/douyin-clean-v1
        dy_root = engine.get_archive_root("douyin")
        p1 = dy_root / ".preview" / "douyin-clean-v1" / "7400000000000000001.jpg"
        p2 = engine.ARCHIVE_ROOT / ".preview" / "64a000000000000000000001.webp"
        p1.parent.mkdir(parents=True, exist_ok=True)
        p2.parent.mkdir(parents=True, exist_ok=True)
        p1.write_bytes(b"\xff\xd8\xff" + b"A" * 2048)
        p2.write_bytes(b"RIFF" + b"B" * 4096)

        # Create a real downloaded work outside .preview that MUST NOT be deleted
        real_work = dy_root / "作者A" / "作品1" / "原图.jpg"
        real_work.parent.mkdir(parents=True, exist_ok=True)
        real_work.write_bytes(b"\xff\xd8\xffREALWORK")

        stats = engine.preview_cache_stats()
        self.assertTrue(stats["ok"])
        self.assertEqual(stats["files"], 2)
        self.assertEqual(stats["bytes"], 2051 + 4100)

        cleared = engine.clear_preview_cache()
        self.assertTrue(cleared["ok"])
        self.assertEqual(cleared["removed_files"], 2)
        self.assertEqual(cleared["freed_bytes"], 2051 + 4100)
        self.assertEqual(cleared["files"], 0)
        self.assertEqual(cleared["bytes"], 0)
        self.assertFalse(p1.exists())
        self.assertFalse(p2.exists())
        self.assertTrue(real_work.is_file(), "Downloaded works must NEVER be touched by cache clear")

    def test_platform_account_profiles_probe_and_cache(self):
        data_root = Path(self.tmp.name) / "acct-state"
        with patch.object(CORE, "local_data_root", return_value=data_root):
            # Save Bilibili + X cookies (no network needed for fallback UID, mocked nav API for Bilibili)
            CORE.save_webview_cookies(
                "bilibili",
                [
                    {"name": "SESSDATA", "value": "sess123", "domain": ".bilibili.com", "path": "/", "secure": True},
                    {"name": "DedeUserID", "value": "123456", "domain": ".bilibili.com", "path": "/", "secure": True},
                ],
                data_root,
            )
            CORE.save_webview_cookies(
                "x",
                [
                    {"name": "auth_token", "value": "tok123", "domain": ".x.com", "path": "/", "secure": True},
                    {"name": "twid", "value": "u%3D99887766", "domain": ".x.com", "path": "/", "secure": True},
                ],
                data_root,
            )

            class _FakeResp(BytesIO):
                headers = {}
                def __enter__(self): return self
                def __exit__(self, *a): return False

            fake_opener = Mock()
            fake_opener.open.return_value = _FakeResp(
                json.dumps({"code": 0, "data": {"isLogin": True, "uname": "测试UP主", "mid": 123456, "vipLabel": {"text": "年度大会员"}}}).encode("utf-8")
            )
            with patch.object(CORE, "build_opener", return_value=fake_opener):
                accounts = CORE.fetch_platform_account_profiles(refresh=True)

            by_plat = {a["platform"]: a for a in accounts}
            self.assertEqual(len(accounts), 6)
            self.assertTrue(by_plat["bilibili"]["logged_in"])
            self.assertEqual(by_plat["bilibili"]["account_name"], "测试UP主")
            self.assertIn("年度大会员", by_plat["bilibili"]["detail"])
            self.assertTrue(by_plat["x"]["logged_in"])
            self.assertEqual(by_plat["x"]["account_id"], "99887766")
            self.assertFalse(by_plat["douyin"]["logged_in"])

            # Second call without refresh must hit cookie_meta cache without calling build_opener
            with patch.object(CORE, "build_opener", side_effect=AssertionError("Should use cached profile")):
                cached = CORE.fetch_platform_account_profiles(refresh=False)
            cached_bili = next(a for a in cached if a["platform"] == "bilibili")
            self.assertEqual(cached_bili["account_name"], "测试UP主")

    def test_check_github_update_falls_back_to_jsdelivr_when_github_unreachable(self):
        # Simulate GitHub API blocked/timeout (common in mainland China), jsDelivr CDN succeeds
        with patch.object(engine, "_check_update_github_api", side_effect=TimeoutError("github timeout")), \
                patch.object(
                    engine,
                    "_check_update_jsdelivr_tags",
                    return_value={
                        "latest_version": "2.2.0",
                        "release_url": "https://github.com/imaikemen/worksDownloader/releases/tag/v2.2.0",
                        "published_at": "",
                        "notes": "",
                        "source": "jsdelivr_cdn",
                    },
                ):
            res = engine.check_github_update()
        self.assertTrue(res["ok"])
        self.assertTrue(res["has_update"])
        self.assertEqual(res["latest_version"], "2.2.0")
        self.assertEqual(res["source"], "jsdelivr_cdn")

        # Current version >= latest -> has_update is False
        with patch.object(
            engine,
            "_check_update_github_api",
            return_value={
                "latest_version": app_runtime.VERSION,
                "release_url": f"https://github.com/imaikemen/worksDownloader/releases/tag/v{app_runtime.VERSION}",
                "published_at": "2026-12-05",
                "notes": "Bug fixes",
                "source": "github_api",
            },
        ), patch.object(engine, "_check_update_jsdelivr_tags", return_value=None):
            same = engine.check_github_update()
        self.assertTrue(same["ok"])
        self.assertFalse(same["has_update"])
        self.assertEqual(same["notes"], "Bug fixes")

    def test_isobmff_avif_dimension_parser_fallback(self):
        # Minimal valid ISOBMFF ftyp(avif) + ispe(1920x1080)
        ftyp = b"\x00\x00\x00\x10ftypavif"
        ispe = b"\x00\x00\x00\x14ispe\x00\x00\x00\x00" + (1920).to_bytes(4, "big") + (1080).to_bytes(4, "big")
        self.assertEqual(media_ops.probe_isobmff_avif_size(ftyp + ispe), (1920, 1080))
        self.assertIsNone(media_ops.probe_isobmff_avif_size(b"<html>not avif</html>"))

    def test_ios_settings_keep_alive_and_cache_endpoints(self):
        keep_alive = {"mode": "smart"}

        def mock_dispatch(channel: str, op: str, payload_json: str) -> dict:
            data = json.loads(payload_json) if payload_json else {}
            if channel == "bridge":
                if op == "set_keep_alive_mode":
                    keep_alive["mode"] = data.get("mode", "smart")
                    return {"ok": True, "mode": keep_alive["mode"]}
                if op == "get_keep_alive_mode":
                    return {"ok": True, "mode": keep_alive["mode"]}
                if op == "storage_status":
                    return {"ok": True, "label": "WorksDownloader", "filesAppVisible": True}
            return {"ok": True}

        works_ios.set_bridge_override(mock_dispatch)
        state_dir = Path(self.tmp.name) / "ios-state"
        archive_dir = Path(self.tmp.name) / "ios-archive"
        conn = json.loads(works_ios.start(PROJECT, state_dir, archive_dir))
        parsed = urlsplit(conn["url"])
        host, port, token = parsed.hostname, parsed.port, conn["token"]

        def call(method: str, path: str, body: dict | None = None):
            c = http.client.HTTPConnection(host, port, timeout=5)
            try:
                hdrs = {"Host": f"127.0.0.1:{port}", "X-Works-Token": token}
                raw = None
                if body is not None:
                    raw = json.dumps(body).encode("utf-8")
                    hdrs["Content-Type"] = "application/json"
                c.request(method, path, body=raw, headers=hdrs)
                r = c.getresponse()
                return r.status, json.loads(r.read().decode("utf-8"))
            finally:
                c.close()

        st_get, d_get = call("GET", "/api/ios/settings")
        self.assertEqual(st_get, 200)
        self.assertEqual(d_get["keep_alive_mode"], "smart")

        st_post, d_post = call("POST", "/api/ios/settings", {"keep_alive_mode": "always"})
        self.assertEqual(st_post, 200)
        self.assertEqual(d_post["keep_alive_mode"], "always")
        self.assertEqual(keep_alive["mode"], "always")

        st_cache, d_cache = call("GET", "/api/cache/info")
        self.assertEqual(st_cache, 200)
        self.assertTrue(d_cache["ok"])

        st_clear, d_clear = call("POST", "/api/cache/clear", {})
        self.assertEqual(st_clear, 200)
        self.assertTrue(d_clear["ok"])

    def test_v212_version_and_settings_ui_across_all_three_platforms(self):
        self.assertEqual(app_runtime.VERSION, "2.1.2")
        for rel, needle in (
            ("index.html", 'id="btn-settings"'),
            ("index.html", "v2.1.2"),
            ("android/core/index.html", 'id="btn-settings"'),
            ("android/core/index.html", "v2.1.2"),
            ("android/core/app_runtime.py", "VERSION = '2.1.2'"),
            ("android/app/build.gradle", 'versionName "2.1.2"'),
            ("ios/project.yml", 'MARKETING_VERSION: "2.1.2"'),
            ("ios/Info.plist", "<string>audio</string>"),
            ("build.spec", "WorksDownloader-v2.1.2-Portable"),
            ("installer/setup.iss", '#define MyAppVersion "2.1.2"'),
            ("browser-extension/manifest.json", '"version": "2.1.2"'),
        ):
            text = (PROJECT / rel).read_text(encoding="utf-8")
            self.assertIn(needle, text, msg=f"Missing {needle!r} in {rel}")
        for html_rel in ("index.html", "android/core/index.html"):
            html = (PROJECT / html_rel).read_text(encoding="utf-8")
            for forbidden in ("代理", "VPN", "翻墙", "Clash"):
                self.assertNotIn(forbidden, html, msg=f"Forbidden word {forbidden!r} in {html_rel}")


if __name__ == "__main__":
    unittest.main()
