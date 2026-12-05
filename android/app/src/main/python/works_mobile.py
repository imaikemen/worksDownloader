"""Connect the download engine to the Android application.

Since v2.1.2, Android uses pure-Python ``core/redbook_native.py`` and the native
Android SDK ``MediaBridge`` (ImageDecoder + MediaMetadataRetriever + MediaExtractor/MediaMuxer),
eliminating ~150+ MB of bundled Node.js, FFmpeg, ffprobe, and Pillow binaries.
"""

from __future__ import annotations

import base64
from hashlib import file_digest
from http.cookies import CookieError, SimpleCookie
from http.server import ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import secrets
import sys
import threading
from typing import Any
from urllib.parse import urlsplit
from zipfile import ZipFile

_lock = threading.Lock()
_connection = None
_component_error = ""
_bridge_class = "io.worksdownloader.personal.WorksApp"


def bridge():
    from java import jclass
    return jclass(_bridge_class)


class AndroidNativeMediaBackend:
    """Implements ``core.media_ops.MediaBackend`` via Android ImageDecoder & MediaMuxer."""

    name = "android-native"

    def _call(self, op: str, payload: dict[str, Any]) -> dict[str, Any]:
        raw = str(bridge().mediaCall(op, json.dumps(payload, ensure_ascii=False)))
        if not raw:
            return {"ok": False, "error": f"Empty response from Android MediaBridge:{op}"}
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {"ok": True, "value": parsed}

    def probe_image(self, source: Path | str | bytes) -> dict[str, Any]:
        if isinstance(source, (bytes, bytearray)):
            raw_bytes = bytes(source)
            payload: dict[str, Any] = {"data_b64": base64.b64encode(raw_bytes).decode("ascii")}
        else:
            raw_bytes = None
            payload = {"path": str(Path(source))}
        res = self._call("image_probe", payload)
        if res.get("valid") and res.get("ok", True):
            return {
                "valid": True,
                "width": int(res.get("width") or 0),
                "height": int(res.get("height") or 0),
                "format": str(res.get("format") or ""),
            }
        # Fallback for AVIF dimension probing on older Android 10-11 devices
        try:
            from core import media_ops  # type: ignore[import-not-found]
            if raw_bytes is None:
                p = Path(source)
                if p.is_file():
                    with p.open("rb") as fh:
                        raw_bytes = fh.read(128 * 1024)
            if raw_bytes:
                dims = media_ops.probe_isobmff_avif_size(raw_bytes)
                if dims:
                    return {"valid": True, "width": dims[0], "height": dims[1], "format": "image/avif"}
        except Exception:
            pass
        return {"valid": False, "width": 0, "height": 0, "format": ""}

    def thumbnail_bytes(
        self,
        source: Path | str | bytes,
        max_size: tuple[int, int],
        quality: int = 84,
    ) -> bytes:
        payload: dict[str, Any] = {
            "max_width": int(max_size[0]),
            "max_height": int(max_size[1]),
            "quality": int(quality),
        }
        if isinstance(source, (bytes, bytearray)):
            payload["data_b64"] = base64.b64encode(bytes(source)).decode("ascii")
        else:
            payload["path"] = str(Path(source))
        res = self._call("image_thumbnail", payload)
        if not res.get("ok", True) or not res.get("jpeg_b64"):
            raise OSError(str(res.get("error") or "Android ImageDecoder thumbnail failed"))
        return base64.b64decode(res["jpeg_b64"])

    def thumbnail_to_file(
        self,
        source: Path | str,
        dest: Path | str,
        max_size: tuple[int, int],
        quality: int = 85,
    ) -> bool:
        res = self._call(
            "image_thumbnail_file",
            {
                "source": str(Path(source)),
                "dest": str(Path(dest)),
                "max_width": int(max_size[0]),
                "max_height": int(max_size[1]),
                "quality": int(quality),
            },
        )
        return bool(res.get("ok"))

    def probe_video(self, path: Path | str) -> dict[str, Any]:
        video = Path(path)
        res = self._call("video_probe", {"path": str(video)})
        return {
            "readable": bool(res.get("readable") and res.get("ok", True)),
            "width": int(res.get("width") or 0),
            "height": int(res.get("height") or 0),
            "fps": float(res.get("fps") or 0.0),
            "codec": res.get("codec"),
            "bitrate": int(res.get("bitrate") or 0),
            "bytes": int(res.get("bytes") or (video.stat().st_size if video.is_file() else 0)),
        }

    def extract_video_cover(
        self,
        video_path: Path | str,
        cover_path: Path | str,
        at_seconds: float = 0.5,
    ) -> bool:
        res = self._call(
            "video_cover",
            {
                "video": str(Path(video_path)),
                "cover": str(Path(cover_path)),
                "at_seconds": float(at_seconds),
            },
        )
        return bool(res.get("ok"))

    def remux_video_audio(
        self,
        video_path: Path | str,
        audio_path: Path | str,
        output_path: Path | str,
    ) -> bool:
        res = self._call(
            "video_remux_av",
            {
                "video": str(Path(video_path)),
                "audio": str(Path(audio_path)),
                "output": str(Path(output_path)),
            },
        )
        return bool(res.get("ok"))

    def remux_container(
        self,
        input_path: Path | str,
        output_path: Path | str,
    ) -> bool:
        res = self._call(
            "video_remux_container",
            {
                "input": str(Path(input_path)),
                "output": str(Path(output_path)),
            },
        )
        return bool(res.get("ok"))


def unpack_core(archive, private):
    with archive.open("rb") as package:
        version = file_digest(package, "sha256").hexdigest()
    target = private / ("core-" + version[:16])
    if not (target / ".ready").is_file():
        with ZipFile(archive) as package:
            for name in package.namelist():
                if not (target / name).resolve().is_relative_to(target):
                    raise ValueError("Invalid path in embedded source")
            package.extractall(target)
        (target / ".ready").touch()
    return target


def configure_runtime(bundle, state_path, archive_path, library_path):
    private = Path(state_path).resolve()
    private.mkdir(parents=True, exist_ok=True)
    archive = Path(archive_path).resolve()
    archive.mkdir(parents=True, exist_ok=True)
    code = unpack_core(Path(bundle), private)
    os.environ.update(
        WORKS_ASSISTANT_DATA=str(private / "settings"),
        WORKS_DESTINATION_BASE=str(archive),
        WORKS_ANDROID="1",
        WECHAT_REDBOOK_NATIVE="1",
        WECHAT_SKIP_TRANSCRIPTION="1",
        LD_LIBRARY_PATH=str(Path(library_path)),
    )
    if str(code) not in sys.path:
        sys.path.insert(0, str(code))
    sys.modules.setdefault("works_mobile", sys.modules[__name__])

    from core import media_ops  # type: ignore[import-not-found]
    media_ops.register_backend(AndroidNativeMediaBackend())


def start(bundle, state_path, archive_path, library_path):
    global _connection
    with _lock:
        if _connection:
            return _connection
        configure_runtime(bundle, state_path, archive_path, library_path)
        import server

        token = secrets.token_urlsafe(32)

        class MobileHandler(server.Handler):
            def authorized(self):
                host = f"127.0.0.1:{self.server.server_port}"
                if self.headers.get("Host") != host:
                    return False
                origin = self.headers.get("Origin")
                if origin and origin != "http://" + host:
                    return False
                cookie = SimpleCookie()
                try:
                    cookie.load(self.headers.get("Cookie", ""))
                except CookieError:
                    return False
                access = cookie.get("works_android")
                return bool(access and secrets.compare_digest(access.value, token))

            def _extension_cors_origin(self):
                return ""

            def do_GET(self):
                if not self.authorized():
                    return self._send_json({"ok": False}, 403)
                path = urlsplit(self.path).path
                if path == "/api/android/storage":
                    return self._send_json({"ok": True, **json.loads(str(bridge().storageStatus()))})
                if path == "/api/selfcheck" and _component_error:
                    return self._send_json({"ok": False, "error": _component_error}, 503)
                if path in {"/api/browse_folder", "/api/extension/open-folder"}:
                    return self._send_json({"ok": False}, 404)
                return super().do_GET()

            def do_POST(self):
                if not self.authorized():
                    return self._send_json({"ok": False}, 403)
                path = urlsplit(self.path).path
                if path == "/api/android/clipboard":
                    try:
                        data = self._read_body()
                    except (ValueError, OSError):
                        return self._send_json({"ok": False}, 400)
                    bridge().offerClipboard(data.get("automatic") is True)
                    return self._send_json({"ok": True})
                if path == "/api/android/share-link":
                    mod = server.engine.get_mod()
                    try:
                        data = self._read_body()
                        value = data.get("text")
                        if not isinstance(value, str) or not 0 < len(value) <= 8192:
                            raise ValueError("分享内容为空或过长。")
                        url, platform = mod.shared_submission_url(value)
                    except (ValueError, mod.ArchiveError) as error:
                        return self._send_json({"ok": False, "error": str(error)}, 422)
                    return self._send_json({"ok": True, "url": url, "platform": platform})
                if path == "/api/android/choose-folder":
                    if server.RUNNER.busy():
                        return self._send_json({"ok": False, "error": "下载结束后可更换文件夹。"}, 409)
                    bridge().chooseFolder()
                    return self._send_json({"ok": True})
                if path == "/api/android/browser-login":
                    if server.RUNNER.busy():
                        return self._send_json({"ok": False, "error": "请等待当前下载暂停或结束后再打开登录页面。"}, 409)
                    try:
                        data = self._read_body()
                    except (ValueError, OSError):
                        return self._send_json({"ok": False, "error": "请求格式无效。"}, 400)
                    platform = str(data.get("platform") or "").strip().lower()
                    site = str(data.get("site") or "").strip().lower()
                    if platform not in server.engine.COOKIE_PLATFORMS:
                        return self._send_json({"ok": False, "error": "当前版本支持抖音、小红书、RedNote、微博、X 与 B站。"}, 400)
                    targets = getattr(server, "_MOBILE_LOGIN_TARGETS", server._BUILTIN_LOGIN_TARGETS)
                    info = open_login(platform, site, targets, browser=True)
                    return self._send_json({"ok": True, **info})
                if path in {"/api/archive_root", "/api/create_folder", "/api/extension/open-folder", "/api/extension/sync-cookies"}:
                    return self._send_json({"ok": False}, 404)
                result = super().do_POST()
                if path in {"/api/download", "/api/resume", "/api/history-retry", "/api/history-retry-all",
                            "/api/retry-failures", "/api/favorite-authors"} and busy():
                    bridge().keepWorking()
                return result

        service = ThreadingHTTPServer(("127.0.0.1", 0), MobileHandler)
        service.daemon_threads = True
        server._HTTP_SERVER = service
        server._ACTIVE_PORT = service.server_port
        _connection = json.dumps({"url": f"http://127.0.0.1:{service.server_port}/", "token": token})
        threading.Thread(target=server.restore_download_history, daemon=True, name="history-import").start()
        threading.Thread(target=service.serve_forever, daemon=True, name="android-interface").start()
        return _connection


def busy():
    import favorite_authors
    import server
    return server.RUNNER.busy() or favorite_authors.checking or server.RUNNER.automatic_view()["active"]


def check_components():
    global _component_error
    try:
        import engine

        mod = engine.get_mod()
        media_ops = mod._get_media_ops()
        if not media_ops.is_native_media_active():
            _component_error = "Android 原生媒体桥未就绪。"
            return _component_error
        mod._redbook_command()
        core_path = mod.transparent_core_root()
        if str(core_path) not in sys.path:
            sys.path.insert(0, str(core_path))
        from yt_dlp import YoutubeDL  # noqa: F401
        _component_error = ""
        return ""
    except Exception as exc:
        logging.exception("Android in-process component check failed")
        _component_error = f"无法启动 Android 下载组件：{exc}"
        return _component_error


def open_login(platform, site, targets, *, browser=False):
    slot = "rednote" if platform == "rednote" or site == "rednote" else platform
    title, url = targets[(slot, "")]
    if browser:
        bridge().openBrowserLogin(url)
    else:
        bridge().openLogin(slot, title, url)
    return {"platform": slot, "url": url, "title": title}


def save_login(platform, cookies):
    import engine
    import server
    with server.MUTATION_LOCK:
        if server.RUNNER.busy():
            return json.dumps({"ok": False, "error": "请在下载结束后同步登录。"}, ensure_ascii=False)
        try:
            result = engine.save_webview_cookies(platform, json.loads(cookies), mobile_sync=True)
        except Exception as exc:
            first = str(exc).splitlines()[0]
            result = {"ok": False, "code": getattr(exc, "code", ""), "error": engine.app_runtime.redact(first)}
    return json.dumps(result, ensure_ascii=False)


def publish_history(rows):
    import engine
    mod = engine.get_mod()
    files = set()
    for row in rows:
        if len(row) != 11 or row[3] != "success" or not mod.JOB_ID_RE.fullmatch(row[9]):
            continue
        root = Path(row[8]).resolve()
        child = mod.read_json_if_valid(root / "jobs" / row[9] / "manifest.json") or {}
        for record in child.get("outputs") or ():
            if record.get("role") in {"video", "image", "audio", "live_motion", "live_photo_motion", "cover_image"}:
                path = (root / str(record.get("path") or "")).resolve()
                if path.is_relative_to(root) and path.is_file():
                    files.add(str(path))
        if row[6]:
            address = (Path(row[6]) / "作者主页.txt").resolve()
            if address.is_relative_to(root) and address.is_file():
                files.add(str(address))
    if files:
        bridge().enqueueExport(json.dumps(sorted(files), ensure_ascii=False))
