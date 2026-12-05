"""Connect the WorksDownloader Python core to the native iOS application.

Design highlights:
- Zero subprocesses, zero Node.js, zero Pillow C extensions, zero FFmpeg CLI.
- Uses ``ctypes.CDLL(None)`` to call 3 Swift ``@_cdecl`` C symbols exported by
  the host iOS binary (``works_ios_bridge_call``, ``works_ios_media_call``,
  ``works_ios_free_str``) with UTF-8 JSON payloads.
- Registers an ``IOSNativeMediaBackend`` into ``core.media_ops`` backed by
  Apple ``ImageIO`` and ``AVFoundation`` / ``AVMutableComposition``.
- Enables ``WORKS_IOS=1`` and ``WECHAT_REDBOOK_NATIVE=1`` so Xiaohongshu &
  RedNote run 100% in-process via ``core/redbook_native.py``.
- Serves ``index.html`` and API endpoints on ``127.0.0.1:<random_port>`` with
  Host + Origin + session token Cookie authentication, supporting both
  ``/api/ios/*`` and ``/api/android/*`` routes for seamless UI reuse.
"""

from __future__ import annotations

import base64
import ctypes
import gc
from hashlib import file_digest
import html as html_lib
from http.cookies import CookieError, SimpleCookie
from http.server import ThreadingHTTPServer
import inspect
import json
import logging
import os
from pathlib import Path
import re
import secrets
import socket
import sys
import threading
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

_LOCK = threading.Lock()
_CONNECTION: str | None = None
_SERVER: ThreadingHTTPServer | None = None
_SERVER_THREAD: threading.Thread | None = None
_HANDLER_CLS: type | None = None
_ACTIVE_TOKEN: str = ""
_ACTIVE_PORT: int = 0
_COMPONENT_ERROR = ""
_BRIDGE_SINGLETON: "IOSBridge | None" = None
_C_DISPATCH_OVERRIDE: Callable[[str, str, str], dict[str, Any]] | None = None

_SHARED_LINK_RE = re.compile(r"https?://[^\s<>\"'`\u3000-\u303f\uff00-\uffef]+", re.IGNORECASE)
_MARKDOWN_LINK_RE = re.compile(r"\[[^\]]*\]\((https?://[^)\s]+)\)")


# ---------------------------------------------------------------------------
# Low-level C symbol bridge (Swift @_cdecl <-> Python ctypes.CDLL(None))
# ---------------------------------------------------------------------------

class _NativeCSymbols:
    """Lazy loader for Swift @_cdecl symbols in the main iOS binary."""

    def __init__(self) -> None:
        self._loaded = False
        self._bridge_fn = None
        self._media_fn = None
        self._free_fn = None

    def _ensure(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        lib = ctypes.CDLL(None)
        bridge_fn = getattr(lib, "works_ios_bridge_call", None)
        media_fn = getattr(lib, "works_ios_media_call", None)
        free_fn = getattr(lib, "works_ios_free_str", None)
        if bridge_fn is not None:
            bridge_fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            bridge_fn.restype = ctypes.c_void_p
        if media_fn is not None:
            media_fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            media_fn.restype = ctypes.c_void_p
        if free_fn is not None:
            free_fn.argtypes = [ctypes.c_void_p]
            free_fn.restype = None
        self._bridge_fn = bridge_fn
        self._media_fn = media_fn
        self._free_fn = free_fn

    def call(self, channel: str, op: str, payload: dict[str, Any]) -> dict[str, Any]:
        if _C_DISPATCH_OVERRIDE is not None:
            return _C_DISPATCH_OVERRIDE(channel, op, json.dumps(payload, ensure_ascii=False))
        self._ensure()
        fn = self._media_fn if channel == "media" else self._bridge_fn
        if fn is None:
            raise RuntimeError(f"iOS native C symbol unavailable for channel '{channel}' (op={op})")
        raw_ptr = fn(op.encode("utf-8"), json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        if not raw_ptr:
            return {"ok": False, "error": f"Empty response from iOS native {channel}:{op}"}
        try:
            text = ctypes.string_at(raw_ptr).decode("utf-8", errors="replace")
        finally:
            if self._free_fn is not None:
                self._free_fn(raw_ptr)
        if not text:
            return {"ok": True}
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {"ok": True, "value": parsed}


_SYMBOLS = _NativeCSymbols()


def set_bridge_override(fn: Callable[[str, str, str], dict[str, Any]] | None) -> None:
    """Inject a mock C dispatcher for Windows/CI unit testing without an iOS binary."""
    global _C_DISPATCH_OVERRIDE
    _C_DISPATCH_OVERRIDE = fn


# ---------------------------------------------------------------------------
# High-level UI / OS bridge (interface-compatible with Android WorksApp)
# ---------------------------------------------------------------------------

class IOSBridge:
    """Native iOS UI, storage, login, and background-transfer bridge."""

    def _invoke(self, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        return _SYMBOLS.call("bridge", action, payload or {})

    def storageStatus(self) -> str:
        res = self._invoke("storage_status")
        if "raw" in res and isinstance(res["raw"], str):
            return res["raw"]
        return json.dumps(res, ensure_ascii=False)

    def enqueueExport(self, files_json: str) -> None:
        self._invoke("enqueue_export", {"files": json.loads(files_json) if isinstance(files_json, str) else files_json})

    def exportToPhotos(self, items: list[dict[str, Any]]) -> dict[str, Any]:
        return self._invoke("export_photos", {"items": items})

    def keepWorking(self) -> None:
        self._invoke("keep_working")

    def setKeepAliveMode(self, mode: str) -> dict[str, Any]:
        return self._invoke("set_keep_alive_mode", {"mode": str(mode or "smart")})

    def getKeepAliveMode(self) -> str:
        res = self._invoke("get_keep_alive_mode")
        mode = str(res.get("mode") or "smart").strip().lower()
        return mode if mode in {"smart", "always", "off"} else "smart"

    def chooseFolder(self) -> None:
        self._invoke("choose_folder")

    def openLogin(self, platform: str, title: str, url: str) -> None:
        self._invoke("open_login", {"platform": platform, "title": title, "url": url})

    def openBrowserLogin(self, url: str) -> None:
        self._invoke("open_browser_login", {"url": url})

    def offerClipboard(self, automatic: bool) -> None:
        self._invoke("offer_clipboard", {"automatic": bool(automatic)})

    def openArchive(self, path: str) -> None:
        self._invoke("open_archive", {"path": str(path)})

    def finishScreen(self) -> None:
        self._invoke("finish_screen")

    def backgroundDownload(self, url: str, dest_path: str, headers: dict[str, str] | None = None) -> dict[str, Any]:
        """Delegate a large media file download to iOS background URLSession."""
        return self._invoke(
            "background_download",
            {"url": url, "dest": str(dest_path), "headers": dict(headers or {})},
        )


def bridge() -> IOSBridge:
    global _BRIDGE_SINGLETON
    if _BRIDGE_SINGLETON is None:
        _BRIDGE_SINGLETON = IOSBridge()
    return _BRIDGE_SINGLETON


# ---------------------------------------------------------------------------
# Native ImageIO / AVFoundation / AVMutableComposition media backend
# ---------------------------------------------------------------------------

class IOSNativeMediaBackend:
    """Implements ``core.media_ops.MediaBackend`` via Swift ImageIO & AVFoundation."""

    name = "ios-native"

    def _call(self, op: str, payload: dict[str, Any]) -> dict[str, Any]:
        return _SYMBOLS.call("media", op, payload)

    def probe_image(self, source: Path | str | bytes) -> dict[str, Any]:
        if isinstance(source, (bytes, bytearray)):
            payload: dict[str, Any] = {"data_b64": base64.b64encode(bytes(source)).decode("ascii")}
        else:
            payload = {"path": str(Path(source))}
        res = self._call("image_probe", payload)
        return {
            "valid": bool(res.get("valid") and res.get("ok", True)),
            "width": int(res.get("width") or 0),
            "height": int(res.get("height") or 0),
            "format": str(res.get("format") or ""),
        }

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
            raise OSError(str(res.get("error") or "iOS ImageIO thumbnail failed"))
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


# ---------------------------------------------------------------------------
# Core unpacking, runtime setup, and local HTTP server
# ---------------------------------------------------------------------------

def unpack_core(bundle: Path, private: Path) -> Path:
    """Unpack ``works-core.zip`` safely (or return an already-unpacked directory)."""
    if bundle.is_dir():
        return bundle.resolve()
    with bundle.open("rb") as package:
        version = file_digest(package, "sha256").hexdigest()
    target = (private / ("core-" + version[:16])).resolve()
    if not (target / ".ready").is_file():
        target.mkdir(parents=True, exist_ok=True)
        with ZipFile(bundle) as package:
            for name in package.namelist():
                resolved = (target / name).resolve()
                if not resolved.is_relative_to(target):
                    raise ValueError("Invalid path in embedded source")
            package.extractall(target)
        (target / ".ready").touch()
    return target


def extract_shared_link(mod: Any, text: str) -> tuple[str, str]:
    """Extract a supported platform URL from mobile share-copy text."""
    if hasattr(mod, "shared_submission_url"):
        return mod.shared_submission_url(text)
    cleaned = html_lib.unescape(text).replace(r"\/", "/")
    cleaned = re.sub(r"(https?)\\:(?=//)", r"\1:", cleaned, flags=re.IGNORECASE)
    cleaned = _MARKDOWN_LINK_RE.sub(r"\1", cleaned)
    first_error = None
    allowed_platforms = {"douyin", "xiaohongshu", "weibo", "x", "bilibili"}
    for match in _SHARED_LINK_RE.finditer(cleaned):
        candidate = match.group().rstrip(".,!?;:)]}」』…")
        try:
            url, platform = mod.submission_url(candidate)
            if platform in allowed_platforms:
                return url, platform
        except Exception as err:
            first_error = first_error or err
    if first_error and _SHARED_LINK_RE.fullmatch(cleaned.strip()):
        raise first_error
    raise mod.ArchiveError("share_url_missing", "分享内容里没有找到支持平台的网页链接。请从平台复制作品或作者主页的分享内容。")


def configure_runtime(bundle: str | Path, state_path: str | Path, archive_path: str | Path) -> Path:
    private = Path(state_path).resolve()
    private.mkdir(parents=True, exist_ok=True)
    archive = Path(archive_path).resolve()
    archive.mkdir(parents=True, exist_ok=True)
    code = unpack_core(Path(bundle), private)

    os.environ.update(
        WORKS_ASSISTANT_DATA=str(private / "settings"),
        WORKS_DESTINATION_BASE=str(archive),
        WORKS_IOS="1",
        WECHAT_REDBOOK_NATIVE="1",
        WECHAT_SKIP_TRANSCRIPTION="1",
    )
    cacert = code / "certs" / "cacert.pem"
    if cacert.is_file():
        os.environ.setdefault("SSL_CERT_FILE", str(cacert))
    if str(code) not in sys.path:
        sys.path.insert(0, str(code))

    # Ensure ``works_ios`` is discoverable by ``server._mobile_runtime()``
    sys.modules.setdefault("works_ios", sys.modules[__name__])

    # Register native ImageIO / AVFoundation media backend into core.media_ops
    from core import media_ops  # type: ignore[import-not-found]

    media_ops.register_backend(IOSNativeMediaBackend())
    return code


class _IOSHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def _serve_resilient(srv: ThreadingHTTPServer) -> None:
    """Serve until explicitly closed; survive transient iOS suspend/resume socket errors."""
    while _SERVER is srv:
        try:
            srv.serve_forever(poll_interval=0.5)
            break
        except OSError as exc:
            if _SERVER is not srv:
                break
            logging.warning("iOS local HTTP server socket interrupted: %s", exc)
            break
        except Exception:
            logging.exception("Unexpected error in iOS local HTTP server loop")
            break


def _probe_local_server(port: int) -> bool:
    if port <= 0:
        return False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.4) as sock:
            sock.settimeout(0.4)
            req = f"GET /__ios_ping HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
            sock.sendall(req.encode("ascii"))
            head = sock.recv(128)
            return b"200" in head
    except OSError:
        return False


def start(bundle: str | Path, state_path: str | Path, archive_path: str | Path) -> str:
    global _CONNECTION, _SERVER, _SERVER_THREAD, _HANDLER_CLS, _ACTIVE_TOKEN, _ACTIVE_PORT
    with _LOCK:
        if _CONNECTION:
            return _CONNECTION
        configure_runtime(bundle, state_path, archive_path)
        import server  # type: ignore[import-not-found]

        token = secrets.token_urlsafe(32)
        _ACTIVE_TOKEN = token

        class IOSHandler(server.Handler):
            def _extract_cookie_token(self) -> str:
                raw_cookie = self.headers.get("Cookie", "")
                for part in raw_cookie.split(";"):
                    if "=" not in part:
                        continue
                    k, v = part.split("=", 1)
                    if k.strip() in {"works_ios", "works_android"}:
                        return v.strip().strip('"')
                return ""

            def _auth_reason(self) -> str:
                host = f"127.0.0.1:{self.server.server_port}"
                if self.headers.get("Host") != host:
                    return "host_mismatch"
                origin = self.headers.get("Origin")
                if origin and origin not in {"http://" + host, "null"}:
                    return "origin_mismatch"
                supplied = self._extract_cookie_token() or (self.headers.get("X-Works-Token") or "").strip()
                if not supplied:
                    return "auth_missing"
                if not secrets.compare_digest(supplied, token):
                    return "auth_mismatch"
                return ""

            def authorized(self) -> bool:
                return self._auth_reason() == ""

            def _extension_cors_origin(self) -> str:
                return ""

            def do_GET(self):
                parsed_req = urlsplit(self.path)
                path = parsed_req.path
                if path == "/__ios_ping":
                    host = f"127.0.0.1:{self.server.server_port}"
                    if self.headers.get("Host") != host:
                        return self._send_json({"ok": False, "reason": "host_mismatch"}, 403)
                    return self._send_json({"ok": True})
                if path == "/__ios_auth":
                    host = f"127.0.0.1:{self.server.server_port}"
                    if self.headers.get("Host") != host:
                        return self._send_json({"ok": False, "reason": "host_mismatch"}, 403)
                    supplied = (parse_qs(parsed_req.query).get("token") or [""])[0]
                    if not supplied or not secrets.compare_digest(supplied, token):
                        return self._send_json({"ok": False, "reason": "auth_mismatch"}, 403)
                    if not server.INDEX.is_file():
                        return self._send_json({"ok": False, "error": "index.html 缺失"}, 404)
                    body = server.INDEX.read_bytes()
                    self.send_response(200)
                    self.send_header("Set-Cookie", f"works_ios={token}; Path=/; HttpOnly; SameSite=Lax")
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    try:
                        self.wfile.write(body)
                        self.wfile.flush()
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                    self.close_connection = True
                    return
                reason = self._auth_reason()
                if reason:
                    return self._send_json({"ok": False, "reason": reason}, 403)
                if path in {"/api/ios/storage", "/api/android/storage"}:
                    return self._send_json({"ok": True, **json.loads(str(bridge().storageStatus()))})
                if path == "/api/ios/settings":
                    settings = server.app_runtime.read_settings()
                    mode = str(settings.get("ios_keep_alive_mode") or "").strip().lower()
                    if mode not in {"smart", "always", "off"}:
                        try:
                            mode = bridge().getKeepAliveMode()
                        except Exception:
                            mode = "smart"
                    return self._send_json({"ok": True, "keep_alive_mode": mode})
                if path == "/api/selfcheck" and _COMPONENT_ERROR:
                    return self._send_json({"ok": False, "error": _COMPONENT_ERROR}, 503)
                if path in {"/api/browse_folder", "/api/extension/open-folder"}:
                    return self._send_json({"ok": False}, 404)
                return super().do_GET()

            def do_POST(self):
                reason = self._auth_reason()
                if reason:
                    return self._send_json({"ok": False, "reason": reason}, 403)
                path = urlsplit(self.path).path
                if path in {"/api/ios/clipboard", "/api/android/clipboard"}:
                    try:
                        data = self._read_body()
                    except (ValueError, OSError):
                        return self._send_json({"ok": False}, 400)
                    bridge().offerClipboard(data.get("automatic") is True)
                    return self._send_json({"ok": True})
                if path in {"/api/ios/share-link", "/api/android/share-link"}:
                    mod = server.engine.get_mod()
                    try:
                        data = self._read_body()
                        value = data.get("text")
                        if not isinstance(value, str) or not 0 < len(value) <= 8192:
                            raise ValueError("分享内容为空或过长。")
                        url, platform = extract_shared_link(mod, value)
                    except (ValueError, mod.ArchiveError) as error:
                        return self._send_json({"ok": False, "error": str(error)}, 422)
                    return self._send_json({"ok": True, "url": url, "platform": platform})
                if path in {"/api/ios/choose-folder", "/api/android/choose-folder"}:
                    if server.RUNNER.busy():
                        return self._send_json({"ok": False, "error": "下载结束后可更换文件夹。"}, 409)
                    bridge().chooseFolder()
                    return self._send_json({"ok": True})
                if path in {"/api/ios/browser-login", "/api/android/browser-login"}:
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
                if path == "/api/ios/export-photos":
                    try:
                        data = self._read_body()
                        items = data.get("items")
                        if not isinstance(items, list) or not items:
                            raise ValueError("缺少可导出到相册的作品文件。")
                    except (ValueError, OSError) as error:
                        return self._send_json({"ok": False, "error": str(error)}, 400)
                    return self._send_json(bridge().exportToPhotos(items))
                if path == "/api/ios/settings":
                    try:
                        data = self._read_body()
                    except (ValueError, OSError):
                        return self._send_json({"ok": False, "error": "请求格式无效。"}, 400)
                    mode = str(data.get("keep_alive_mode") or "smart").strip().lower()
                    if mode not in {"smart", "always", "off"}:
                        return self._send_json({"ok": False, "error": "不支持的后台保活模式。"}, 400)
                    settings = server.app_runtime.read_settings()
                    settings["ios_keep_alive_mode"] = mode
                    server.app_runtime.atomic_json(server.app_runtime.CONFIG_PATH, settings)
                    try:
                        bridge().setKeepAliveMode(mode)
                    except Exception:
                        pass
                    return self._send_json({"ok": True, "keep_alive_mode": mode})
                if path in {
                    "/api/archive_root",
                    "/api/create_folder",
                    "/api/extension/open-folder",
                    "/api/extension/sync-cookies",
                }:
                    return self._send_json({"ok": False}, 404)
                result = super().do_POST()
                if path in {
                    "/api/download",
                    "/api/resume",
                    "/api/history-retry",
                    "/api/history-retry-all",
                    "/api/retry-failures",
                    "/api/favorite-authors",
                } and busy():
                    bridge().keepWorking()
                return result

        _HANDLER_CLS = IOSHandler
        service = _IOSHTTPServer(("127.0.0.1", 0), IOSHandler)
        server._HTTP_SERVER = service
        server._ACTIVE_PORT = service.server_port
        _SERVER = service
        _ACTIVE_PORT = service.server_port
        _CONNECTION = json.dumps(
            {"url": f"http://127.0.0.1:{service.server_port}/", "token": token, "cookieName": "works_ios"}
        )
        threading.Thread(target=server.restore_download_history, daemon=True, name="ios-history-import").start()
        try:
            saved_mode = str(server.app_runtime.read_settings().get("ios_keep_alive_mode") or "").strip().lower()
            if saved_mode in {"smart", "always", "off"}:
                bridge().setKeepAliveMode(saved_mode)
        except Exception:
            pass
        _SERVER_THREAD = threading.Thread(target=_serve_resilient, args=(service,), daemon=True, name="ios-interface")
        _SERVER_THREAD.start()
        return _CONNECTION


def ensure_server_alive() -> str:
    """Probe the local 127.0.0.1 server after iOS foreground resume and rebind if socket was revoked."""
    global _CONNECTION, _SERVER, _SERVER_THREAD, _ACTIVE_PORT
    with _LOCK:
        if not _ACTIVE_TOKEN or _HANDLER_CLS is None:
            return json.dumps({"ok": False, "error": "server_not_started"}, ensure_ascii=False)
        port = _ACTIVE_PORT
        thread_alive = _SERVER_THREAD is not None and _SERVER_THREAD.is_alive()
        if thread_alive and _probe_local_server(port):
            return json.dumps(
                {
                    "ok": True,
                    "restarted": False,
                    "same_port": True,
                    "url": f"http://127.0.0.1:{port}/",
                    "token": _ACTIVE_TOKEN,
                },
                ensure_ascii=False,
            )

        old_srv = _SERVER
        _SERVER = None
        if old_srv is not None:
            try:
                old_srv.server_close()
            except Exception:
                pass

        import server  # type: ignore[import-not-found]

        same_port = True
        try:
            new_srv = _IOSHTTPServer(("127.0.0.1", port), _HANDLER_CLS)
        except OSError:
            same_port = False
            new_srv = _IOSHTTPServer(("127.0.0.1", 0), _HANDLER_CLS)

        server._HTTP_SERVER = new_srv
        server._ACTIVE_PORT = new_srv.server_port
        _SERVER = new_srv
        _ACTIVE_PORT = new_srv.server_port
        _CONNECTION = json.dumps(
            {"url": f"http://127.0.0.1:{new_srv.server_port}/", "token": _ACTIVE_TOKEN, "cookieName": "works_ios"}
        )
        _SERVER_THREAD = threading.Thread(target=_serve_resilient, args=(new_srv,), daemon=True, name="ios-interface")
        _SERVER_THREAD.start()
        return json.dumps(
            {
                "ok": True,
                "restarted": True,
                "same_port": same_port,
                "url": f"http://127.0.0.1:{new_srv.server_port}/",
                "token": _ACTIVE_TOKEN,
            },
            ensure_ascii=False,
        )


def on_enter_background() -> None:
    """Release idle keep-alive sockets and collect garbage before iOS suspension."""
    try:
        mod = sys.modules.get("core.redbook_native") or sys.modules.get("redbook_native")
        if mod is not None and hasattr(mod, "get_default_backend"):
            backend = getattr(mod, "_DEFAULT_BACKEND", None)
            if backend is not None and hasattr(backend, "close"):
                try:
                    backend.close()
                except Exception:
                    pass
    except Exception:
        pass
    gc.collect()


def stop() -> None:
    """Cleanly stop the local HTTP server (used in tests or app termination)."""
    global _CONNECTION, _SERVER, _SERVER_THREAD, _HANDLER_CLS, _ACTIVE_TOKEN, _ACTIVE_PORT, _COMPONENT_ERROR
    with _LOCK:
        srv = _SERVER
        _SERVER = None
        _SERVER_THREAD = None
        _HANDLER_CLS = None
        _ACTIVE_TOKEN = ""
        _ACTIVE_PORT = 0
        _CONNECTION = None
        _COMPONENT_ERROR = ""
    if srv is not None:
        try:
            srv.shutdown()
            srv.server_close()
        except Exception:
            pass


def busy() -> bool:
    import favorite_authors  # type: ignore[import-not-found]
    import server  # type: ignore[import-not-found]

    return bool(server.RUNNER.busy() or favorite_authors.checking or server.RUNNER.automatic_view()["active"])


def check_components() -> str:
    """Verify in-process iOS runtime components without invoking any subprocess."""
    global _COMPONENT_ERROR
    try:
        import engine  # type: ignore[import-not-found]

        mod = engine.get_mod()
        media_ops = mod._get_media_ops()
        if not media_ops.is_native_media_active():
            _COMPONENT_ERROR = "iOS 原生媒体桥未就绪。"
            return _COMPONENT_ERROR
        mod._redbook_command()
        core_path = mod.transparent_core_root()
        if str(core_path) not in sys.path:
            sys.path.insert(0, str(core_path))
        from yt_dlp import YoutubeDL  # type: ignore[import-not-found]  # noqa: F401
        _COMPONENT_ERROR = ""
        return ""
    except Exception as exc:
        logging.exception("iOS component check failed")
        _COMPONENT_ERROR = f"iOS 下载组件初始化异常：{exc}"
        return _COMPONENT_ERROR


def open_login(platform: str, site: str, targets: dict, *, browser: bool = False) -> dict[str, str]:
    slot = "rednote" if platform == "rednote" or site == "rednote" else platform
    title, url = targets[(slot, "")]
    if browser:
        bridge().openBrowserLogin(url)
    else:
        bridge().openLogin(slot, title, url)
    return {"platform": slot, "url": url, "title": title}


def save_login(platform: str, cookies: str) -> str:
    import engine  # type: ignore[import-not-found]
    import server  # type: ignore[import-not-found]

    with server.MUTATION_LOCK:
        if server.RUNNER.busy():
            return json.dumps({"ok": False, "error": "请在下载结束后同步登录。"}, ensure_ascii=False)
        try:
            parsed = json.loads(cookies) if isinstance(cookies, str) else cookies
            sig = inspect.signature(engine.save_webview_cookies)
            if "mobile_sync" in sig.parameters:
                result = engine.save_webview_cookies(platform, parsed, mobile_sync=True)
            else:
                result = engine.save_webview_cookies(platform, parsed)
        except Exception as exc:
            first = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            result = {
                "ok": False,
                "code": getattr(exc, "code", ""),
                "error": engine.app_runtime.redact(first),
            }
    return json.dumps(result, ensure_ascii=False)


def collect_export_items(rows: Any) -> list[dict[str, Any]]:
    """Collect archived file paths and pair Live Photo still + motion assets for iOS export."""
    import engine  # type: ignore[import-not-found]

    mod = engine.get_mod()
    items: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for row in rows:
        if len(row) != 11 or row[3] != "success" or not mod.JOB_ID_RE.fullmatch(row[9]):
            continue
        root = Path(row[8]).resolve()
        child = mod.read_json_if_valid(root / "jobs" / row[9] / "manifest.json") or {}
        outputs = child.get("outputs") or ()
        # Pair Live Photo motion files with matching still image stem regardless of output order
        image_stems: set[str] = set()
        motion_by_stem: dict[str, Path] = {}
        for record in outputs:
            role = record.get("role")
            path = (root / str(record.get("path") or "")).resolve()
            if not (path.is_relative_to(root) and path.is_file()):
                continue
            if role == "image":
                image_stems.add(path.stem)
            elif role in {"live_motion", "live_photo_motion"}:
                motion_by_stem[path.stem] = path
        for record in outputs:
            role = record.get("role")
            if role not in {"video", "image", "audio", "live_motion", "live_photo_motion", "cover_image"}:
                continue
            path = (root / str(record.get("path") or "")).resolve()
            if not (path.is_relative_to(root) and path.is_file()):
                continue
            key = str(path)
            if key in seen_paths:
                continue
            if role == "image" and path.stem in motion_by_stem:
                motion = motion_by_stem[path.stem]
                seen_paths.add(key)
                seen_paths.add(str(motion))
                items.append({"kind": "live_photo", "image": key, "video": str(motion)})
            elif role in {"live_motion", "live_photo_motion"} and path.stem in image_stems:
                continue
            else:
                seen_paths.add(key)
                items.append({"kind": role, "path": key})
        if row[6]:
            address = (Path(row[6]) / "作者主页.txt").resolve()
            if address.is_relative_to(root) and address.is_file() and str(address) not in seen_paths:
                seen_paths.add(str(address))
                items.append({"kind": "text", "path": str(address)})
    return items


def publish_history(rows: Any) -> None:
    items = collect_export_items(rows)
    if items:
        bridge().enqueueExport(json.dumps(items, ensure_ascii=False))
