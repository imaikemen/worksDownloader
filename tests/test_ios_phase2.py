import base64
import http.client
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
from zipfile import ZipFile

PROJECT = Path(__file__).resolve().parents[1]
IOS_PY = PROJECT / "ios" / "python"
if str(IOS_PY) not in sys.path:
    sys.path.insert(0, str(IOS_PY))

import app_runtime
import engine
from core import media_ops
import works_ios

CORE = engine.get_mod()
VALID_MP4 = PROJECT / "tests" / "fixtures" / "valid.mp4"


def _make_fake_ios_dispatcher(recorded: list[tuple[str, str, dict]]):
    """Simulate Swift @_cdecl works_ios_bridge_call & works_ios_media_call."""

    def dispatch(channel: str, op: str, payload_json: str) -> dict:
        payload = json.loads(payload_json) if payload_json else {}
        recorded.append((channel, op, payload))

        if channel == "media":
            if op == "image_probe":
                if payload.get("path"):
                    p = Path(payload["path"])
                    raw = p.read_bytes() if p.is_file() else b""
                else:
                    raw = base64.b64decode(payload.get("data_b64") or "")
                valid = raw.startswith((b"\xff\xd8\xff", b"\x89PNG", b"RIFF", b"\x00\x00\x00")) and len(raw) >= 16
                return {"ok": valid, "valid": valid, "width": 1080 if valid else 0, "height": 1440 if valid else 0, "format": "jpeg"}
            if op == "image_thumbnail":
                fake_jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 128 + b"\xff\xd9"
                return {"ok": True, "jpeg_b64": base64.b64encode(fake_jpeg).decode("ascii")}
            if op == "image_thumbnail_file":
                dst = Path(payload["dest"])
                dst.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 128 + b"\xff\xd9")
                return {"ok": True}
            if op == "video_probe":
                p = Path(payload["path"])
                raw = p.read_bytes() if p.is_file() else b""
                readable = len(raw) > 12 and raw[4:8] == b"ftyp"
                return {
                    "ok": readable,
                    "readable": readable,
                    "width": 1920 if readable else 0,
                    "height": 1080 if readable else 0,
                    "fps": 30.0 if readable else 0.0,
                    "codec": "h264" if readable else None,
                    "bitrate": 4500000 if readable else 0,
                    "bytes": len(raw),
                }
            if op == "video_cover":
                cover = Path(payload["cover"])
                cover.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 256 + b"\xff\xd9")
                return {"ok": True}
            if op == "video_remux_av":
                vid = Path(payload["video"])
                aud = Path(payload["audio"])
                out = Path(payload["output"])
                if not (vid.is_file() and aud.is_file()):
                    return {"ok": False, "error": "missing track"}
                # Simulate passthrough mux output
                out.write_bytes(vid.read_bytes() + aud.read_bytes())
                return {"ok": True}
            if op == "video_remux_container":
                inp = Path(payload["input"])
                out = Path(payload["output"])
                if not inp.is_file():
                    return {"ok": False, "error": "missing input"}
                out.write_bytes(inp.read_bytes())
                return {"ok": True}
            return {"ok": False, "error": f"unknown media op: {op}"}

        # bridge channel
        if op == "storage_status":
            return {
                "label": "文件 App / 我的 iPhone / WorksDownloader",
                "path": "/var/mobile/Documents/WorksDownloader",
                "filesAppVisible": True,
                "exporting": False,
                "error": "",
            }
        if op == "export_photos":
            return {"ok": True, "saved": len(payload.get("items") or [])}
        return {"ok": True}

    return dispatch


class MediaOpsAndYtDlpHookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.calls: list[tuple[str, str, dict]] = []
        works_ios.set_bridge_override(_make_fake_ios_dispatcher(self.calls))
        media_ops.register_backend(works_ios.IOSNativeMediaBackend())

    def tearDown(self):
        media_ops.unregister_backend()
        works_ios.set_bridge_override(None)
        self.tmp.cleanup()

    def test_image_and_video_ops_zero_pil_zero_subprocess(self):
        img = Path(self.tmp.name) / "sample.jpg"
        img.write_bytes(b"\xff\xd8\xff\xe0" + b"A" * 64 + b"\xff\xd9")
        bad_img = Path(self.tmp.name) / "broken.jpg"
        bad_img.write_bytes(b"not-an-image")

        video = Path(self.tmp.name) / "clip.mp4"
        shutil.copyfile(VALID_MP4, video)
        cover = Path(self.tmp.name) / "cover.jpg"

        with patch.dict(os.environ, {"WORKS_IOS": "1", "WECHAT_REDBOOK_NATIVE": "1"}, clear=False), \
                patch.object(subprocess, "Popen", side_effect=AssertionError("iOS forbids Popen")), \
                patch.object(subprocess, "run", side_effect=AssertionError("iOS forbids subprocess.run")), \
                patch.object(CORE, "run_background_process", side_effect=AssertionError("iOS forbids background process")):
            # Image validation & sizing without Pillow
            self.assertTrue(CORE.valid_media_file(img, "image"))
            self.assertFalse(CORE.valid_media_file(bad_img, "image"))
            self.assertEqual(CORE.image_size(img), (1080, 1440))
            self.assertEqual(CORE.image_size(img.read_bytes()), (1080, 1440))

            # Thumbnailing without Pillow
            jpeg_bytes = media_ops.thumbnail_bytes(img, max_size=(192, 192), quality=84)
            self.assertTrue(jpeg_bytes.startswith(b"\xff\xd8\xff"))
            thumb_out = Path(self.tmp.name) / "thumb.jpg"
            self.assertTrue(media_ops.thumbnail_to_file(img, thumb_out, max_size=(480, 480), quality=85))
            self.assertTrue(thumb_out.is_file())

            # Video readability, probing & cover extraction without ffprobe/ffmpeg
            CORE.ensure_video_readable(video)
            info = CORE.probe_video_file(video)
            self.assertEqual((info["width"], info["height"]), (1920, 1080))
            self.assertEqual(info["codec"], "h264")
            self.assertEqual(engine._find_ffmpeg(), "ios-native")
            self.assertTrue(engine._ensure_video_cover(video, cover, "ios-native"))
            self.assertTrue(cover.is_file() and cover.stat().st_size > 100)

    def test_ytdlp_inprocess_merger_and_fixup_zero_subprocess(self):
        core_path = CORE.transparent_core_root()
        if str(core_path) not in sys.path:
            sys.path.insert(0, str(core_path))

        self.assertTrue(media_ops.install_inprocess_ytdlp_hooks())
        from yt_dlp import YoutubeDL  # type: ignore[import-not-found]
        import yt_dlp.YoutubeDL as ytdl_mod  # type: ignore[import-not-found]

        vid = Path(self.tmp.name) / "source.f137.mp4"
        aud = Path(self.tmp.name) / "source.f140.m4a"
        out = Path(self.tmp.name) / "source.mp4"
        shutil.copyfile(VALID_MP4, vid)
        aud.write_bytes(b"\x00\x00\x00\x18ftypM4A " + b"\x01" * 64)

        with patch.object(subprocess, "Popen", side_effect=AssertionError("yt-dlp must not spawn ffmpeg!")), \
                patch.object(subprocess, "run", side_effect=AssertionError("yt-dlp must not run ffmpeg!")):
            with YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
                merger = ytdl_mod.FFmpegMergerPP(ydl)
                self.assertTrue(merger.available)
                self.assertTrue(merger.can_merge())
                files_to_delete, info = merger.run({
                    "filepath": str(out),
                    "__files_to_merge": [str(vid), str(aud)],
                })
                self.assertEqual(files_to_delete, [str(vid), str(aud)])
                self.assertTrue(out.is_file())
                self.assertEqual(out.stat().st_size, vid.stat().st_size + aud.stat().st_size)

                fixup = ytdl_mod.FFmpegFixupM3u8PP(ydl)
                self.assertTrue(fixup.available)
                fixup.run({"filepath": str(out)})

        ops_called = [op for ch, op, _ in self.calls if ch == "media"]
        self.assertIn("video_remux_av", ops_called)
        self.assertIn("video_remux_container", ops_called)


class FivePlatformAndWorksIosServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_data = app_runtime.DATA_DIR
        self.old_cfg = app_runtime.CONFIG_PATH
        self.calls: list[tuple[str, str, dict]] = []
        works_ios.stop()
        works_ios.set_bridge_override(_make_fake_ios_dispatcher(self.calls))

    def tearDown(self):
        works_ios.stop()
        media_ops.unregister_backend()
        works_ios.set_bridge_override(None)
        app_runtime.DATA_DIR = self.old_data
        app_runtime.CONFIG_PATH = self.old_cfg
        self.tmp.cleanup()

    def test_unpack_core_blocks_zip_slip(self):
        evil_zip = Path(self.tmp.name) / "evil.zip"
        with ZipFile(evil_zip, "w") as zf:
            zf.writestr("../escape.txt", "boom")
        with self.assertRaises(ValueError):
            works_ios.unpack_core(evil_zip, Path(self.tmp.name) / "state")

    def test_live_photo_pairing_regardless_of_manifest_order(self):
        root = Path(self.tmp.name) / "archive"
        job_id = "content-20261204T000000Z-12345678"
        work_dir = root / "小红书" / "测试作者" / "作品1"
        job_dir = root / "jobs" / job_id
        work_dir.mkdir(parents=True, exist_ok=True)
        job_dir.mkdir(parents=True, exist_ok=True)

        img = work_dir / "01.jpg"
        mov = work_dir / "01.mov"
        vid = work_dir / "clip.mp4"
        img.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 32)
        mov.write_bytes(b"\x00\x00\x00\x18ftypqt  " + b"0" * 32)
        vid.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 32)

        # Intentionally place live_motion BEFORE image to verify order-independent pairing
        manifest = {
            "outputs": [
                {"role": "live_photo_motion", "path": str(mov.relative_to(root))},
                {"role": "image", "path": str(img.relative_to(root))},
                {"role": "video", "path": str(vid.relative_to(root))},
            ]
        }
        (job_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

        row = ("xiaohongshu", "n1", "作品1", "success", "", "", str(work_dir.parent), "", str(root), job_id, "")
        items = works_ios.collect_export_items([row])
        kinds = [item["kind"] for item in items]
        self.assertEqual(kinds, ["live_photo", "video"])
        self.assertEqual(items[0]["image"], str(img.resolve()))
        self.assertEqual(items[0]["video"], str(mov.resolve()))

    def test_works_ios_http_auth_routes_and_five_platform_share_links(self):
        state_dir = Path(self.tmp.name) / "state"
        archive_dir = Path(self.tmp.name) / "archive"

        with patch.dict(os.environ, {}, clear=False), \
                patch.object(subprocess, "Popen", side_effect=AssertionError("iOS forbids Popen")), \
                patch.object(subprocess, "run", side_effect=AssertionError("iOS forbids subprocess.run")), \
                patch.object(CORE, "run_background_process", side_effect=AssertionError("iOS forbids background process")):
            conn_info = json.loads(works_ios.start(PROJECT, state_dir, archive_dir))
            self.assertEqual(conn_info["cookieName"], "works_ios")
            self.assertEqual(works_ios.check_components(), "")

            parsed = urlsplit(conn_info["url"])
            host, port, token = parsed.hostname, parsed.port, conn_info["token"]

            def req(method: str, path: str, *, cookie: str | None = f"works_ios={token}", origin: str | None = None, body: dict | None = None):
                c = http.client.HTTPConnection(host, port, timeout=5)
                try:
                    hdrs = {"Host": f"127.0.0.1:{port}"}
                    if cookie is not None:
                        hdrs["Cookie"] = cookie
                    if origin is not None:
                        hdrs["Origin"] = origin
                    raw = None
                    if body is not None:
                        raw = json.dumps(body).encode("utf-8")
                        hdrs["Content-Type"] = "application/json"
                    c.request(method, path, body=raw, headers=hdrs)
                    r = c.getresponse()
                    return r.status, json.loads(r.read().decode("utf-8"))
                finally:
                    c.close()

            # 1. Auth enforcement + /__ios_auth direct 200 HTML + Set-Cookie + X-Works-Token
            st_no_auth, body_no_auth = req("GET", "/api/ios/storage", cookie=None)
            self.assertEqual(st_no_auth, 403)
            self.assertEqual(body_no_auth["reason"], "auth_missing")
            self.assertEqual(req("GET", "/api/ios/storage", origin="https://evil.example")[0], 403)
            self.assertEqual(req("GET", "/__ios_auth?token=wrong", cookie=None)[0], 403)

            auth_conn = http.client.HTTPConnection(host, port, timeout=5)
            try:
                auth_conn.request("GET", f"/__ios_auth?token={token}", headers={"Host": f"127.0.0.1:{port}"})
                auth_resp = auth_conn.getresponse()
                html_body = auth_resp.read().decode("utf-8")
                self.assertEqual(auth_resp.status, 200)
                self.assertIn("<!doctype html>", html_body.lower())
                set_cookie = auth_resp.getheader("Set-Cookie") or ""
                self.assertIn(f"works_ios={token}", set_cookie)
                self.assertIn("HttpOnly", set_cookie)
                self.assertIn("SameSite=Lax", set_cookie)
            finally:
                auth_conn.close()

            # X-Works-Token header auth works even without Cookie header
            hdr_conn = http.client.HTTPConnection(host, port, timeout=5)
            try:
                hdr_conn.request(
                    "GET",
                    "/api/ios/storage",
                    headers={"Host": f"127.0.0.1:{port}", "X-Works-Token": token},
                )
                hdr_resp = hdr_conn.getresponse()
                hdr_data = json.loads(hdr_resp.read().decode("utf-8"))
                self.assertEqual(hdr_resp.status, 200)
                self.assertTrue(hdr_data["ok"])
            finally:
                hdr_conn.close()

            # 2. Storage status (both /api/ios/* and compatible /api/android/* + works_android cookie alias)
            status, data = req("GET", "/api/ios/storage")
            self.assertEqual(status, 200)
            self.assertTrue(data["filesAppVisible"])
            self.assertIn("WorksDownloader", data["label"])
            status2, _ = req("GET", "/api/android/storage", cookie=f"works_android={token}")
            self.assertEqual(status2, 200)

            # 3. Selfcheck reports ready with ios-native media + native redbook
            status, sc = req("GET", "/api/selfcheck")
            self.assertEqual(status, 200)
            self.assertTrue(sc["ok"])
            self.assertTrue(sc["download_ready"])
            self.assertEqual(sc["ffmpeg"], "ios-native")
            self.assertEqual(sc["ffprobe"], "ios-native")
            self.assertTrue(sc["redbook"])

            # 4. Five-platform share-copy link extraction
            samples = [
                ("复制打开抖音，看看【作者】 https://www.douyin.com/video/7400000000000000001 精彩视频", "douyin"),
                ("小红书好物分享 https://www.xiaohongshu.com/explore/6600000000000000000000aa?xsec_token=abc 快来看", "xiaohongshu"),
                ("RedNote post https://www.rednote.com/explore/6600000000000000000000bb", "xiaohongshu"),
                ("微博正文 https://weibo.com/1234567890/P1a2b3c4d 分享", "weibo"),
                ("Check this tweet https://x.com/example/status/1800000000000000001", "x"),
                ("【B站视频】https://www.bilibili.com/video/BV1xx411c7mD 一键三连", "bilibili"),
            ]
            for text, expected_platform in samples:
                st, payload = req("POST", "/api/ios/share-link", body={"text": text})
                self.assertEqual(st, 200, msg=f"Failed for {expected_platform}: {payload}")
                self.assertEqual(payload["platform"], expected_platform)

            # 5. Native UI bridge hooks (clipboard, login, browser-login, export-photos, exit)
            self.assertEqual(req("POST", "/api/ios/clipboard", body={"automatic": False})[0], 200)
            self.assertEqual(req("POST", "/api/ios/export-photos", body={"items": [{"kind": "image", "path": "/tmp/a.jpg"}]})[1]["saved"], 1)
            st_login, login_data = req("POST", "/api/builtin-login/open", body={"platform": "xiaohongshu", "site": "rednote"})
            self.assertEqual(st_login, 200)
            self.assertEqual(login_data["platform"], "rednote")
            self.assertIn("rednote.com/login", login_data["url"])
            st_wb, wb_data = req("POST", "/api/builtin-login/open", body={"platform": "weibo"})
            self.assertEqual(st_wb, 200)
            self.assertIn("passport.weibo.com/sso/signin", wb_data["url"])
            st_browser, browser_data = req("POST", "/api/android/browser-login", body={"platform": "douyin"})
            self.assertEqual(st_browser, 200)
            self.assertEqual(browser_data["platform"], "douyin")
            self.assertIn("douyin.com/jingxuan", browser_data["url"])
            self.assertEqual(req("POST", "/api/exit", body={})[0], 200)

            # 6. Loopback liveness ping, server revival after simulated socket revocation, and background GC
            st_ping, ping_data = req("GET", "/__ios_ping", cookie=None)
            self.assertEqual(st_ping, 200)
            self.assertTrue(ping_data["ok"])
            alive = json.loads(works_ios.ensure_server_alive())
            self.assertTrue(alive["ok"])
            self.assertFalse(alive["restarted"])

            # Simulate iOS suspending and revoking the listening socket
            old_srv = works_ios._SERVER
            old_srv.shutdown()
            old_srv.server_close()
            revived = json.loads(works_ios.ensure_server_alive())
            self.assertTrue(revived["ok"])
            self.assertTrue(revived["restarted"])
            revived_parsed = urlsplit(revived["url"])
            c_ping = http.client.HTTPConnection(revived_parsed.hostname, revived_parsed.port, timeout=5)
            try:
                c_ping.request("GET", "/__ios_ping", headers={"Host": f"127.0.0.1:{revived_parsed.port}"})
                self.assertEqual(c_ping.getresponse().status, 200)
            finally:
                c_ping.close()
            works_ios.on_enter_background()

            # 7. Desktop-only endpoints blocked
            self.assertEqual(req("GET", "/api/browse_folder")[0], 404)
            self.assertEqual(req("POST", "/api/archive_root", body={})[0], 404)

            bridge_ops = [op for ch, op, _ in self.calls if ch == "bridge"]
            for expected_op in ("storage_status", "offer_clipboard", "export_photos", "open_login", "open_browser_login", "finish_screen"):
                self.assertIn(expected_op, bridge_ops)

    def test_mobile_share_links_douyin_iesdouyin_and_xhs_profile(self):
        # 1. Share copy text extraction (Douyin + Xiaohongshu mobile share text)
        self.assertEqual(
            CORE.shared_submission_url("2- 长按复制，查看TA的更多作品。 https://v.douyin.com/7jIr8yDIkbo/ 2@8.com"),
            ("https://v.douyin.com/7jIr8yDIkbo/", "douyin"),
        )
        self.assertEqual(
            CORE.shared_submission_url("小红书号：123456 快来小红书看看TA吧！ http://xhslink.com/m/SampleUser123，复制本条信息"),
            ("https://xhslink.com/m/SampleUser123", "xiaohongshu"),
        )

        # 2. Direct 302 capture without requesting landing page (including iesdouyin.com & http->https upgrade)
        cases = [
            ("https://v.douyin.com/7jIr8yDIkbo/", "https://www.iesdouyin.com/share/user/MS4wDemo?sec_uid=MS4wDemo",
             "https://www.douyin.com/user/MS4wDemo", True),
            ("https://v.douyin.com/Test/", "https://www.iesdouyin.com/share/video/7400000000000000001/",
             "https://www.douyin.com/video/7400000000000000001", False),
            ("https://v.douyin.com/Test/", "https://www.iesdouyin.com/share/slides/7400000000000000002/",
             "https://www.douyin.com/note/7400000000000000002", False),
            ("https://xhslink.com/m/SampleUser",
             "http://m.xiaohongshu.com/user/profile/64a000000000000000000001?xsec_token=tok&xsec_source=app_share",
             "https://www.xiaohongshu.com/user/profile/64a000000000000000000001?xsec_token=tok&xsec_source=app_share", True),
            ("https://xhslink.com/a/SampleNote",
             "https://www.xiaohongshu.com/user/profile/64a000000000000000000001/64a000000000000000000002?xsec_token=tok",
             "https://www.xiaohongshu.com/explore/64a000000000000000000002?xsec_token=tok", False),
            ("https://xhslink.com/m/H5User",
             "https://www.xiaohongshu.com/h5/user/profile/64a000000000000000000001?xsec_token=tok",
             "https://www.xiaohongshu.com/user/profile/64a000000000000000000001?xsec_token=tok", True),
            ("https://t.cn/Test", "http://m.weibo.cn/profile/1700001",
             "https://weibo.com/u/1700001", True),
            ("https://b23.tv/Test", "https://m.bilibili.com/space/1700001",
             "https://space.bilibili.com/1700001/video", True),
            ("https://t.co/Test", "https://mobile.twitter.com/example_user/status/1770000001",
             "https://x.com/example_user/status/1770000001", False),
        ]
        for short, location, expected, creator in cases:
            with self.subTest(short=short, location=location):
                _, platform = CORE.submission_url(short)
                case = self

                def opening(handler):
                    class Opener:
                        def open(self, request, timeout):
                            handler.redirect_request(request, None, 302, "Found", {}, location)
                            case.fail("Short link must stop at 302 destination without fetching landing page")
                    return Opener()

                with patch.object(CORE, "assert_public_dns"), patch.object(CORE, "build_opener", side_effect=opening):
                    resolved = CORE.resolve_transparent_core_url(short, platform)
                self.assertEqual(resolved, expected)
                self.assertEqual(CORE.is_creator_profile_url(resolved, platform), creator)

    def test_ios_mobile_sync_cookie_validation_and_expiry_formats(self):
        data_root = Path(self.tmp.name) / "cookie-state"
        with patch.object(CORE, "local_data_root", return_value=data_root), \
                patch.dict(os.environ, {"WORKS_IOS": "1"}):
            # Missing UIFID must trigger mobile_login_context_missing so LoginViewController lands on /user/self
            with self.assertRaises(CORE.ArchiveError) as err:
                CORE.save_webview_cookies(
                    "douyin",
                    [{"name": "sessionid", "value": "abc", "domain": ".douyin.com", "path": "/", "secure": True, "httponly": True}],
                    data_root,
                    mobile_sync=True,
                )
            self.assertEqual(err.exception.code, "mobile_login_context_missing")

            # Valid Unix timestamp AND ISO-8601 expiry should both be preserved (not 0/expired)
            saved = CORE.save_webview_cookies(
                "douyin",
                [
                    {"name": "sessionid", "value": "abc", "domain": ".douyin.com", "path": "/", "secure": True, "httponly": True, "expires": 1893456000},
                    {"name": "UIFID", "value": "uifid-val", "domain": "www.douyin.com", "host_only": True, "path": "/aweme/v1/web/", "secure": True, "httponly": True, "expires": "2030-01-01T00:00:00Z"},
                ],
                data_root,
                mobile_sync=True,
            )
            self.assertTrue(saved["ok"])
            jar = CORE.load_saved_platform_cookies("douyin")
            vals = CORE._request_cookie_values(jar, CORE._DOUYIN_INVENTORY_URL)
            self.assertEqual(vals["UIFID"], "uifid-val")
            self.assertEqual(vals["sessionid"], "abc")
            for c in jar:
                self.assertIsNotNone(c.expires)
                self.assertGreater(c.expires, 1800000000)
            summary = CORE.cookie_status_summary()["douyin"]
            self.assertTrue(summary["has_session"])
            self.assertFalse(summary["needs_sync"])

    def test_real_works_core_zip_bundle_contents_and_unpack_boot(self):
        bundle = PROJECT / "ios" / "generated" / "works-core.zip"
        if not bundle.is_file():
            self.skipTest("Run ios/build_core_bundle.py first to verify generated zip")

        with ZipFile(bundle) as zf:
            names = set(zf.namelist())
        # Verify critical pure-Python files and CA bundle exist
        for required in (
            "index.html",
            "server.py",
            "engine.py",
            "core/__init__.py",
            "core/media_archive.py",
            "core/redbook_native.py",
            "core/media_ops.py",
            "core/vendor/transparent-core/yt_dlp/__init__.py",
            "certs/cacert.pem",
        ):
            self.assertIn(required, names, msg=f"Missing {required} in works-core.zip")
        # Verify ZERO Node.js / FFmpeg / Windows executables leaked into the iOS bundle
        for name in names:
            self.assertNotIn("node_modules/", name)
            self.assertFalse(name.endswith((".exe", ".dll", ".so", ".pyc")), msg=f"Forbidden binary in zip: {name}")

        # Verify unpacked transparent-core matches exact TRANSPARENT_CORE_SHA256 & iOS HTML adaptation
        state_dir = Path(self.tmp.name) / "zip-state"
        unpacked = works_ios.unpack_core(bundle, state_dir)
        self.assertTrue((unpacked / ".ready").is_file())
        self.assertEqual(
            CORE.transparent_core_sha256(unpacked / "core" / "vendor" / "transparent-core"),
            CORE.TRANSPARENT_CORE_SHA256,
        )
        html_text = (unpacked / "index.html").read_text(encoding="utf-8")
        self.assertIn("· iOS</title>", html_text)
        self.assertIn("applySharedLink", html_text)
        self.assertIn("body.android .toast,.toast{top:calc(14px + env(safe-area-inset-top", html_text)
        self.assertIn("本地服务连接短暂中断", html_text)


if __name__ == "__main__":
    unittest.main()
