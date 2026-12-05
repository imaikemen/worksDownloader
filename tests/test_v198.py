import http.client
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import Mock, patch

import app_runtime
import download_history
import engine
from PIL import Image
from io import BytesIO
from quality_verification import add_legacy_badges, verified_work

CORE = engine.get_mod()
SOURCE = Path(__file__).resolve().parents[1]
NODE_CANDIDATE = Path(
    str(SOURCE / "runtime" / "node.exe")
)


class _FakeHttpResponse:
    def __init__(self, chunks, *, status=200, reason="OK", headers=None):
        self._chunks = list(chunks)
        self._pos = 0
        self.status = status
        self.reason = reason
        msg = Message()
        for k, v in (headers or {}).items():
            msg[k] = v
        self.headers = msg

    def getheader(self, name, default=None):
        val = self.headers.get(name)
        return val if val is not None else default

    def read(self, _n=-1):
        if self._pos < len(self._chunks):
            out = self._chunks[self._pos]
            self._pos += 1
            return out
        return b""

    def read1(self, n=-1):
        return self.read(n)

    def close(self):
        pass


class V198Tests(unittest.TestCase):
    def tearDown(self):
        CORE.invalidate_redbook_cache()
        with CORE._MEDIA_VALIDITY_LOCK:
            CORE._MEDIA_VALIDITY.clear()
        with CORE._IMAGE_ROUTES_LOCK:
            CORE._IMAGE_ROUTES.clear()
        CORE._DOWNLOAD_CONNECTIONS.pool = {}
        CORE._FETCH_CONNECTIONS.pool = {}

    def test_dual_domain_cookie_isolation_and_non_clobbering_across_channels(self):
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "data"
            cookie_dir = data_dir / "cookies"
            root = Path(td) / "archive"
            data_dir.mkdir(parents=True)
            with patch.object(app_runtime, "DATA_DIR", data_dir), \
                    patch.object(CORE, "platform_cookie_jar", side_effect=lambda p: cookie_dir / f"{p}.txt"), \
                    patch.object(CORE, "cookie_meta_path", side_effect=lambda: cookie_dir / "cookie-meta.json"):
                # Save domestic Xiaohongshu via extension (including a rednote cookie mixed in)
                res_xhs = CORE.save_extension_cookies(
                    "xiaohongshu",
                    [
                        {"name": "a1", "value": "cn_a1", "domain": ".xiaohongshu.com", "path": "/", "secure": True},
                        {"name": "web_session", "value": "cn_ws", "domain": ".xiaohongshu.com", "path": "/", "secure": True},
                        {"name": "web_session", "value": "rn_leak", "domain": ".rednote.com", "path": "/", "secure": True},
                    ],
                    root,
                    source_browser="chrome",
                )
                self.assertTrue(res_xhs["ok"])
                # xiaohongshu jar only contains xiaohongshu.com cookies
                xhs_text = (cookie_dir / "xiaohongshu.txt").read_text(encoding="utf-8")
                self.assertIn("cn_ws", xhs_text)
                self.assertNotIn("rn_leak", xhs_text)

                # Save overseas RedNote separately via extension — must not overwrite xiaohongshu.txt
                res_rn = CORE.save_extension_cookies(
                    "rednote",
                    [
                        {"name": "a1", "value": "rn_a1", "domain": ".rednote.com", "path": "/", "secure": True},
                        {"name": "web_session", "value": "rn_ws", "domain": ".rednote.com", "path": "/", "secure": True},
                    ],
                    root,
                    source_browser="edge",
                )
                self.assertTrue(res_rn["ok"])
                rn_text = (cookie_dir / "rednote.txt").read_text(encoding="utf-8")
                self.assertIn("rn_ws", rn_text)
                self.assertIn("cn_ws", (cookie_dir / "xiaohongshu.txt").read_text(encoding="utf-8"))

                # Manual import to xiaohongshu preserves rednote.txt untouched
                res_man_xhs = CORE.import_manual_cookies("xiaohongshu", "a1=man_cn_a1; web_session=man_cn_ws", root)
                self.assertTrue(res_man_xhs["ok"])
                self.assertIn("man_cn_ws", (cookie_dir / "xiaohongshu.txt").read_text(encoding="utf-8"))
                self.assertIn("rn_ws", (cookie_dir / "rednote.txt").read_text(encoding="utf-8"))

                # Manual import / webview save to rednote preserves xiaohongshu.txt untouched
                res_wv_rn = CORE.save_webview_cookies(
                    "rednote",
                    [
                        {"name": "a1", "value": "wv_rn_a1", "domain": ".rednote.com", "path": "/"},
                        {"name": "web_session", "value": "wv_rn_ws", "domain": ".rednote.com", "path": "/"},
                    ],
                    root,
                    source_browser="builtin",
                )
                self.assertTrue(res_wv_rn["ok"])
                self.assertIn("man_cn_ws", (cookie_dir / "xiaohongshu.txt").read_text(encoding="utf-8"))
                self.assertIn("wv_rn_ws", (cookie_dir / "rednote.txt").read_text(encoding="utf-8"))

                # Status summary preserves 5 top-level keys and independent domain details
                summary = CORE.cookie_status_summary()
                self.assertEqual(set(summary.keys()), {"douyin", "xiaohongshu", "weibo", "x", "bilibili"})
                domains = summary["xiaohongshu"]["domains"]
                self.assertEqual(domains["xhs"]["domain"], "xiaohongshu.com")
                self.assertTrue(domains["xhs"]["imported"])
                self.assertTrue(domains["xhs"]["has_session"])
                self.assertEqual(domains["xhs"]["source"], "manual")
                self.assertEqual(domains["rednote"]["domain"], "rednote.com")
                self.assertTrue(domains["rednote"]["imported"])
                self.assertTrue(domains["rednote"]["has_session"])
                self.assertEqual(domains["rednote"]["source"], "builtin")

    def test_strict_domain_routing_never_cross_contaminates(self):
        with tempfile.TemporaryDirectory() as td:
            cookie_dir = Path(td) / "cookies"
            root = Path(td) / "archive"
            with patch.object(CORE, "platform_cookie_jar", side_effect=lambda p: cookie_dir / f"{p}.txt"), \
                    patch.object(CORE, "cookie_meta_path", side_effect=lambda: cookie_dir / "cookie-meta.json"), \
                    patch.object(CORE, "_firefox_xiaohongshu_cookie_file", return_value=None):
                CORE.save_extension_cookies(
                    "xiaohongshu",
                    [
                        {"name": "a1", "value": "only_xhs_a1", "domain": ".xiaohongshu.com"},
                        {"name": "web_session", "value": "only_xhs_ws", "domain": ".xiaohongshu.com"},
                    ],
                    root,
                    source_browser="chrome",
                )
                # Domestic file resolves for xhs, NOT for rednote
                self.assertIsNotNone(CORE._resolve_xhs_cookie_file("builtin", "xhs"))
                self.assertIsNone(CORE._resolve_xhs_cookie_file("builtin", "rednote"))
                self.assertEqual(CORE._load_xhs_domain_cookies("builtin", "xhs").get("web_session"), "only_xhs_ws")
                self.assertEqual(CORE._load_xhs_domain_cookies("builtin", "rednote"), {})

                # Now add rednote cookies too
                CORE.save_extension_cookies(
                    "rednote",
                    [
                        {"name": "a1", "value": "only_rn_a1", "domain": ".rednote.com"},
                        {"name": "web_session", "value": "only_rn_ws", "domain": ".rednote.com"},
                    ],
                    root,
                    source_browser="chrome",
                )
                CORE.invalidate_redbook_cache()
                xhs_file = CORE._resolve_xhs_cookie_file("builtin", "xhs")
                rn_file = CORE._resolve_xhs_cookie_file("builtin", "rednote")
                self.assertIsNotNone(xhs_file)
                self.assertIsNotNone(rn_file)
                self.assertEqual(json.loads(xhs_file.read_text("utf-8"))["cookies"]["web_session"], "only_xhs_ws")
                self.assertEqual(json.loads(rn_file.read_text("utf-8"))["cookies"]["web_session"], "only_rn_ws")
                self.assertEqual(CORE.xhs_cookie_jar_path("https://www.xiaohongshu.com/explore/123").name, "xiaohongshu.txt")
                self.assertEqual(CORE.xhs_cookie_jar_path("https://www.rednote.com/explore/123").name, "rednote.txt")

    def test_rednote_page_note_uses_saved_rednote_cookies_and_referer(self):
        with tempfile.TemporaryDirectory() as td:
            cookie_dir = Path(td) / "cookies"
            root = Path(td) / "archive"
            note_id = "65506e64000000000202833f"
            state = {
                "note": {
                    "noteDetailMap": {
                        note_id: {
                            "note": {
                                "noteId": note_id,
                                "title": "海外笔记标题",
                                "type": "normal",
                                "imageList": [
                                    {"urlDefault": "https://sns-webpic-qc.xhscdn.com/abc/demo.jpg", "width": 1080, "height": 1440}
                                ],
                                "user": {"userId": "u123", "nickname": "RedNoteCreator"},
                            }
                        }
                    }
                }
            }
            html = f"<html><script>window.__INITIAL_STATE__={json.dumps(state)}</script></html>".encode("utf-8")
            seen_headers = {}

            def fake_fetch(url, **kwargs):
                seen_headers.update(kwargs.get("headers") or {})
                return html, "text/html", url

            with patch.object(CORE, "platform_cookie_jar", side_effect=lambda p: cookie_dir / f"{p}.txt"), \
                    patch.object(CORE, "cookie_meta_path", side_effect=lambda: cookie_dir / "cookie-meta.json"), \
                    patch.object(CORE, "fetch_limited", side_effect=fake_fetch):
                CORE.save_extension_cookies(
                    "rednote",
                    [
                        {"name": "a1", "value": "rn_page_a1", "domain": ".rednote.com"},
                        {"name": "web_session", "value": "rn_page_ws", "domain": ".rednote.com"},
                    ],
                    root,
                    source_browser="chrome",
                )
                CORE.save_extension_cookies(
                    "xiaohongshu",
                    [
                        {"name": "a1", "value": "cn_other_a1", "domain": ".xiaohongshu.com"},
                        {"name": "web_session", "value": "cn_other_ws", "domain": ".xiaohongshu.com"},
                    ],
                    root,
                    source_browser="chrome",
                )
                info = CORE._rednote_page_note(f"https://www.rednote.com/explore/{note_id}", "builtin")
            self.assertEqual(info["title"], "海外笔记标题")
            self.assertIn("web_session=rn_page_ws", seen_headers.get("Cookie", ""))
            self.assertNotIn("cn_other_ws", seen_headers.get("Cookie", ""))
            self.assertIn("rednote.com", seen_headers.get("Referer", ""))

    def test_engine_xhs_opener_cache_and_strict_domain_headers(self):
        with tempfile.TemporaryDirectory() as td:
            cookie_dir = Path(td) / "cookies"
            root = Path(td) / "archive"
            with patch.object(CORE, "platform_cookie_jar", side_effect=lambda p: cookie_dir / f"{p}.txt"), \
                    patch.object(CORE, "cookie_meta_path", side_effect=lambda: cookie_dir / "cookie-meta.json"), \
                    patch.object(engine, "_PREVIEW_OPENER_LOCAL", threading.local()):
                CORE.save_extension_cookies(
                    "xiaohongshu",
                    [{"name": "web_session", "value": "cn_v1", "domain": ".xiaohongshu.com"}],
                    root,
                    source_browser="chrome",
                )
                CORE.save_extension_cookies(
                    "rednote",
                    [{"name": "web_session", "value": "rn_v1", "domain": ".rednote.com"}],
                    root,
                    source_browser="chrome",
                )
                op_xhs_1 = engine._http_opener_with_xiaohongshu_cookie("xhs")
                op_xhs_2 = engine._http_opener_with_xiaohongshu_cookie("xhs")
                op_rn = engine._http_opener_with_xiaohongshu_cookie("rednote")
                self.assertIs(op_xhs_1, op_xhs_2)
                self.assertIsNot(op_xhs_1, op_rn)
                self.assertEqual(dict(op_xhs_1.addheaders)["Referer"], "https://www.xiaohongshu.com/")
                self.assertEqual(dict(op_rn.addheaders)["Referer"], "https://www.rednote.com/")

    def test_redbook_cli_read_daemon_ndjson_protocol(self):
        cli_path = SOURCE / "runtime" / "redbook" / "node_modules" / "@lucasygu" / "redbook" / "dist" / "cli.js"
        if not cli_path.is_file() or "read-daemon" not in cli_path.read_text(encoding="utf-8", errors="replace"):
            self.skipTest("redbook read-daemon runtime not present in standalone test checkout")
        node_bin = SOURCE / "runtime" / "node.exe"
        if not node_bin.is_file():
            node_bin = NODE_CANDIDATE
        if not node_bin.is_file():
            self.skipTest("node.exe not available in standalone test checkout")
        proc = subprocess.Popen(
            [str(node_bin), str(cli_path), "read-daemon"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        stdout_text, stderr_text = proc.communicate("not-valid-json\n", timeout=10)
        self.assertEqual(proc.returncode, 0, stderr_text)
        lines = [line for line in stdout_text.splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        payload = json.loads(lines[0])
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["error"])

    def test_ffprobe_media_validity_cache(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "source.mp4"
            dst = Path(td) / "final.mp4"
            src.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 128)
            ffprobe_calls = []

            def fake_run(cmd, **_kwargs):
                ffprobe_calls.append(list(cmd))
                joined = " ".join(cmd)
                if "codec_name" in joined:
                    return Mock(returncode=0, stdout=json.dumps({
                        "streams": [{"width": 1080, "height": 1920, "avg_frame_rate": "30/1", "codec_name": "h264", "bit_rate": "1500000"}],
                        "format": {"bit_rate": "1500000"},
                    }))
                return Mock(returncode=0, stdout="video\n")

            with patch.dict(os.environ, {"WECHAT_FORCE_EXTERNAL_FFMPEG": "1"}), \
                    patch.object(CORE, "require_executable", return_value="ffmpeg.exe"), \
                    patch.object(CORE, "sibling_executable", return_value="ffprobe.exe"), \
                    patch.object(CORE, "run_background_process", side_effect=fake_run):
                meta = CORE.probe_video_file(src)
                self.assertEqual(len(ffprobe_calls), 1)
                CORE.ensure_video_readable(src)
                self.assertEqual(len(ffprobe_calls), 1)
                CORE.commit_video(src, dst, meta)
                CORE.ensure_video_readable(dst)
                self.assertEqual(len(ffprobe_calls), 1)

    def test_persistent_https_stale_socket_retry(self):
        payload = b"\xff\xd8\xff\xe0" + b"x" * 200

        class StaleConn:
            def __init__(self):
                self.timeout = 99
                self.sock = None

            def request(self, *_args, **_kwargs):
                raise http.client.RemoteDisconnected("peer closed")

            def close(self):
                pass

        class FreshConn:
            def __init__(self, _host, _port, timeout=30):
                self.timeout = timeout
                self.sock = None

            def request(self, *_args, **_kwargs):
                pass

            def getresponse(self):
                return _FakeHttpResponse([payload], headers={"Content-Length": str(len(payload))})

            def close(self):
                pass

        CORE._DOWNLOAD_CONNECTIONS.pool = {("cdn.example.com", 443): StaleConn()}
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "out.jpg"
            with patch("urllib.request.getproxies", return_value={}), \
                    patch("http.client.HTTPSConnection", FreshConn):
                ok = CORE._download_with_persistent_https(
                    "https://cdn.example.com/a.jpg",
                    target,
                    referer="https://example.com/",
                    max_bytes=1024 * 1024,
                )
            self.assertTrue(ok)
            self.assertEqual(target.read_bytes(), payload)

        # Also test _fetch_limited_persistent_https stale socket recovery
        CORE._FETCH_CONNECTIONS.pool = {("ci.xiaohongshu.com", 443): StaleConn()}
        with patch("urllib.request.getproxies", return_value={}), \
                patch.object(CORE, "assert_public_dns"), \
                patch("http.client.HTTPSConnection", FreshConn):
            data, _mime, final_url = CORE.fetch_limited(
                "https://ci.xiaohongshu.com/demo",
                exact_hosts=CORE.XHS_MEDIA_EXACT_HOSTS,
                suffixes=CORE.XHS_MEDIA_HOST_SUFFIXES,
                max_bytes=1024 * 1024,
            )
        self.assertEqual(data, payload)
        self.assertEqual(final_url, "https://ci.xiaohongshu.com/demo")

    def test_download_video_ranges_thresholds_and_parts(self):
        headers = {"Accept-Ranges": "bytes", "ETag": '"etag-v198"'}
        with tempfile.TemporaryDirectory() as td:
            for total, expected_parts in ((8 * 1024 ** 2, 3), (16 * 1024 ** 2, 4)):
                seen_intervals = []
                barrier = threading.Barrier(expected_parts, timeout=5)
                out = Path(td) / f"video-{expected_parts}.mp4"

                def fake_range(_url, _etag, _total, interval, path, _referer, _obs, **_kw):
                    barrier.wait()
                    seen_intervals.append(interval)
                    first, last = interval
                    path.write_bytes(b"v" * (last - first + 1))

                with patch.object(CORE, "_download_media_range", side_effect=fake_range):
                    ok = CORE.download_video_ranges("https://media.example/v.mp4", headers, total, out, "")
                self.assertTrue(ok)
                self.assertEqual(len(seen_intervals), expected_parts)
                self.assertEqual(out.stat().st_size, total)

    def test_parallel_gallery_preserves_order(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "archive"
            manifest_dir = root / "jobs" / "job-weibo-order"
            manifest_dir.mkdir(parents=True)
            manifest_path = manifest_dir / "manifest.json"
            items = [
                {"has_still": True, "width": 100, "height": 100, "image_urls": [f"https://wx1.sinaimg.cn/large/{i}.jpg"]}
                for i in range(1, 4)
            ]
            manifest = {
                "job_id": "job-weibo-order",
                "platform": "weibo",
                "content_id": "wb12345",
                "title": "并发保序测试",
                "source": "https://weibo.com/1/wb12345",
                "author": "TestAuthor",
                "weibo_media": {"kind": "image_gallery", "content_id": "wb12345", "items": items},
            }

            def fake_still(urls, target, _referer, expected, **_kw):
                idx = int(Path(urls[0]).stem)
                time.sleep({1: 0.08, 2: 0.03, 3: 0.0}.get(idx, 0.0))
                target.write_bytes(f"img-{idx}-".encode("ascii") * 10)
                return expected, ".jpg", True

            with patch.object(CORE, "load_saved_platform_cookies", return_value=CORE._new_cookie_jar()), \
                    patch.object(CORE, "fetch_weibo_status", side_effect=CORE.ArchiveError("skip", "frozen")), \
                    patch.object(CORE, "download_weibo_still", side_effect=fake_still), \
                    patch.object(CORE, "commit_image", side_effect=lambda src, dst, sz: (dst.parent.mkdir(parents=True, exist_ok=True) or dst.write_bytes(src.read_bytes()), sz, False) and (dst, sz, False)):
                result = CORE.process_weibo_work(manifest, manifest_path, root)
            self.assertEqual(result["status"], "completed")
            outputs = result["outputs"]
            self.assertEqual(len(outputs), 3)
            for idx, rec in enumerate(outputs, 1):
                saved = root / rec["path"]
                self.assertIn(f"{idx:03d}.jpg", saved.name)
                self.assertTrue(saved.read_bytes().startswith(f"img-{idx}-".encode("ascii")))

    def test_v198_version_ui_extension_and_zero_forbidden_words(self):
        self.assertRegex(app_runtime.VERSION, r"^\d+\.\d+\.\d+$")
        html = (SOURCE / "index.html").read_text(encoding="utf-8")
        self.assertIn(f"<title>作品下载助手 v{app_runtime.VERSION}</title>", html)
        self.assertIn(f"<h1>作品下载助手 v{app_runtime.VERSION}</h1>", html)
        self.assertIn('<option value="xiaohongshu">小红书（国内）</option>', html)
        self.assertIn('<option value="rednote">RedNote（海外）</option>', html)
        for forbidden in ("代理", "VPN", "翻墙", "Clash"):
            self.assertNotIn(forbidden, html)
        ext_manifest = json.loads((SOURCE / "browser-extension" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(ext_manifest["version"], app_runtime.VERSION)
        popup_html = (SOURCE / "browser-extension" / "popup.html").read_text(encoding="utf-8")
        self.assertIn('data-sync="xiaohongshu"', popup_html)
        self.assertIn('data-sync="rednote"', popup_html)
        popup_js = (SOURCE / "browser-extension" / "popup.js").read_text(encoding="utf-8")
        self.assertIn('rednote: ["rednote.com"]', popup_js)

    def test_xhs_cdn_object_higher_or_1px_and_live_photo_verified_as_original(self):
        buf = BytesIO()
        Image.new("RGB", (3840, 5120), (120, 180, 200)).save(buf, format="WEBP")
        high_webp = buf.getvalue()
        fid = "notes_pre_post/1040g3k831hdstgil3i005"
        ci_raw = f"https://ci.xiaohongshu.com/{fid}"

        def fake_fetch(url, **_kwargs):
            return high_webp, "image/webp", ci_raw

        def fake_dl_video(_urls, target, _referer):
            target.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 64)

        def fake_probe(_video):
            return {"width": 1080, "height": 1440, "codec": "h264", "fps": 30.0, "bitrate": 2659239, "bytes": 88}

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            job_dir = root / "jobs" / "content-20261126T100523Z-aaaabbbb"
            job_dir.mkdir(parents=True)
            manifest_path = job_dir / "manifest.json"
            manifest = {
                "job_id": job_dir.name,
                "platform": "xiaohongshu",
                "source": "https://www.xiaohongshu.com/explore/67f54d9d000000000b0146e0",
                "content_id": "67f54d9d000000000b0146e0",
                "author_folder": "TestCreator（123）",
                "direct_archive": True,
            }
            info = {
                "id": "67f54d9d000000000b0146e0",
                "title": "高清实况测试",
                "thumbnails": [{"url": ci_raw, "urls": [ci_raw], "original_urls": [ci_raw], "width": 1920, "height": 2560}],
                "_xhs_live_photo_groups": [["https://sns-video-bd.xhscdn.com/live.mp4"]],
                "_xhs_live_variants": [[{"urls": ["https://sns-video-bd.xhscdn.com/live.mp4"], "width": 1080, "height": 1440}]],
            }
            with patch.object(CORE, "fetch_limited", side_effect=fake_fetch), \
                    patch.object(CORE, "_download_xhs_video", side_effect=fake_dl_video), \
                    patch.object(CORE, "probe_video_file", side_effect=fake_probe):
                result = CORE.finalize_xiaohongshu_image_text(manifest, manifest_path, root, info)

            self.assertEqual(result["image_quality"], "original_cdn")
            self.assertTrue(result["outputs"][0]["source_match"])
            self.assertTrue(result["outputs"][1]["source_match"])
            self.assertTrue(verified_work(result))
            row = download_history.from_manifest(root, result)
            self.assertIn("原画质", row[7])

    def test_xhs_full_size_render_never_marked_as_original_quality(self):
        buf = BytesIO()
        Image.new("RGB", (1706, 2560), (80, 90, 100)).save(buf, format="JPEG")
        render_jpg = buf.getvalue()
        render_url = "https://ci.xiaohongshu.com/demo?imageView2/2/w/0/format/jpg/v3"

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            job_dir = root / "jobs" / "content-20261126T100525Z-ccccdddd"
            job_dir.mkdir(parents=True)
            manifest_path = job_dir / "manifest.json"
            manifest = {
                "job_id": job_dir.name,
                "platform": "xiaohongshu",
                "source": "https://www.xiaohongshu.com/explore/686aa0840000000013011515",
                "content_id": "686aa0840000000013011515",
                "author_folder": "TestCreator（123）",
                "direct_archive": True,
            }
            info = {
                "id": "686aa0840000000013011515",
                "title": "衍生图测试",
                "thumbnails": [{"url": render_url, "urls": [render_url], "original_urls": [render_url], "width": 1706, "height": 2560}],
            }
            with patch.object(CORE, "fetch_limited", return_value=(render_jpg, "image/jpeg", render_url)):
                result = CORE.finalize_xiaohongshu_image_text(manifest, manifest_path, root, info)

            self.assertEqual(result["image_quality"], "full_size_render")
            self.assertFalse(verified_work(result))
            row = download_history.from_manifest(root, result)
            self.assertIn("原尺寸衍生图", row[7])
            self.assertNotIn("原画质", row[7])

    def test_legacy_xhs_manifests_upgrade_in_badges_and_history_page_while_renders_stay_unchanged(self):
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "data"
            root = Path(td) / "archive"
            data_dir.mkdir(parents=True)
            media_dir = root / "xiaohongshu" / "Creator"
            media_dir.mkdir(parents=True)

            img1 = media_dir / "1.webp"
            img2 = media_dir / "2.webp"
            mov2 = media_dir / "live2.mp4"
            img3 = media_dir / "3.jpg"
            img1.write_bytes(b"a" * 100)
            img2.write_bytes(b"b" * 120)
            mov2.write_bytes(b"c" * 140)
            img3.write_bytes(b"d" * 160)

            jobs = [
                ("content-20261126T100523Z-aaa11111", "work-higher", "超标原图", {
                    "job_id": "content-20261126T100523Z-aaa11111", "platform": "xiaohongshu",
                    "content_id": "work-higher", "title": "超标原图", "status": "completed",
                    "updated_at": "2026-11-26T10:05:23Z", "completed_at": "2026-11-26T10:05:23Z",
                    "image_quality": "original_cdn", "non_highest": False,
                    "output_dir": "xiaohongshu/Creator",
                    "outputs": [{"role": "image", "path": "xiaohongshu/Creator/1.webp", "bytes": 100,
                                 "width": 3840, "height": 5120, "source_quality": "cdn_object",
                                 "source_match": False, "retained_existing": False}],
                }),
                ("content-20261126T100523Z-bbb22222", "work-live", "实况原图", {
                    "job_id": "content-20261126T100523Z-bbb22222", "platform": "xiaohongshu",
                    "content_id": "work-live", "title": "实况原图", "status": "completed",
                    "updated_at": "2026-11-26T10:05:24Z", "completed_at": "2026-11-26T10:05:24Z",
                    "image_quality": "original_cdn", "non_highest": False,
                    "output_dir": "xiaohongshu/Creator",
                    "outputs": [
                        {"role": "image", "path": "xiaohongshu/Creator/2.webp", "bytes": 120,
                         "width": 1920, "height": 2560, "source_quality": "cdn_object",
                         "source_match": True, "retained_existing": False},
                        {"role": "live_photo_motion", "path": "xiaohongshu/Creator/live2.mp4", "bytes": 140,
                         "width": 1080, "height": 1440, "original": False, "source_match": False},
                    ],
                }),
                ("content-20261126T100525Z-ccc33333", "work-render", "衍生图", {
                    "job_id": "content-20261126T100525Z-ccc33333", "platform": "xiaohongshu",
                    "content_id": "work-render", "title": "衍生图", "status": "completed",
                    "updated_at": "2026-11-26T10:05:25Z", "completed_at": "2026-11-26T10:05:25Z",
                    "image_quality": "full_size_render", "non_highest": False,
                    "output_dir": "xiaohongshu/Creator",
                    "outputs": [{"role": "image", "path": "xiaohongshu/Creator/3.jpg", "bytes": 160,
                                 "width": 1706, "height": 2560, "source_quality": "full_size_render",
                                 "source_match": False, "retained_existing": False}],
                }),
            ]
            with patch.object(app_runtime, "DATA_DIR", data_dir):
                rows = []
                for cj, wid, _title, child in jobs:
                    jp = root / "jobs" / cj / "manifest.json"
                    jp.parent.mkdir(parents=True)
                    jp.write_text(json.dumps(child), encoding="utf-8")
                    row = list(download_history.from_manifest(root, child, child_job=cj))
                    # Simulate previously persisted legacy quality string before fix
                    if child["image_quality"] == "original_cdn":
                        row[7] = "original_cdn"
                    rows.append(tuple(row))
                download_history.save(rows)

                # Legacy grid badges upgrade real originals and skip render
                grid_items = [
                    {"id": "work-higher", "_downloaded": True, "archive_quality": "original_cdn"},
                    {"id": "work-live", "_downloaded": True, "archive_quality": "original_cdn"},
                    {"id": "work-render", "_downloaded": True, "archive_quality": "原尺寸衍生图"},
                ]
                add_legacy_badges(grid_items, "xiaohongshu", download_history.connect, CORE.JOB_ID_RE)
                self.assertIn("原画质", grid_items[0]["archive_quality"])
                self.assertIn("原画质", grid_items[1]["archive_quality"])
                self.assertNotIn("原画质", grid_items[2]["archive_quality"])

                # History page upgrades real originals in-place & persists, while render stays 原尺寸衍生图
                paged = download_history.page()["success"]["items"]
                by_id = {it["work_id"]: it["quality"] for it in paged}
                self.assertIn("原画质", by_id["work-higher"])
                self.assertIn("原画质", by_id["work-live"])
                self.assertIn("原尺寸衍生图", by_id["work-render"])
                self.assertNotIn("原画质", by_id["work-render"])


if __name__ == "__main__":
    unittest.main()
