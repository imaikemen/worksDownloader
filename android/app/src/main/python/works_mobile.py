"""Connect the download engine to the Android application."""

from hashlib import file_digest
from http.cookies import CookieError, SimpleCookie
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
import logging
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
from urllib.parse import urlsplit
from zipfile import ZipFile

_lock = threading.Lock()
_connection = None
_component_error = ""
_bridge_class = "io.worksdownloader.personal.WorksApp"


def bridge():
    from java import jclass
    return jclass(_bridge_class)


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
    # The fingerprint selects only bundled code. Keep settings and the archive
    # at their existing paths across APK updates.
    code = unpack_core(Path(bundle), private)
    binary = private / "bin"
    binary.mkdir(exist_ok=True)
    for name in ("ffmpeg", "ffprobe", "node"):
        location = Path(library_path) / f"libworks_{name}.so"
        if not location.is_file():
            raise FileNotFoundError(f"Android 媒体组件缺失：{name}")
        command = binary / name
        if command.is_symlink() and command.readlink() != location:
            command.unlink()
        if not command.is_symlink():
            command.symlink_to(location)
        os.environ["WECHAT_" + name.upper()] = str(command)
    os.environ.update(
        WORKS_ASSISTANT_DATA=str(private / "settings"),
        WORKS_DESTINATION_BASE=str(archive),
        WORKS_ANDROID="1",
        WECHAT_REDBOOK_CLI=str(code / "runtime/redbook/node_modules/@lucasygu/redbook/dist/cli.js"),
        PATH=str(binary) + os.pathsep + os.environ.get("PATH", ""),
        LD_LIBRARY_PATH=str(Path(library_path)),
    )
    if str(code) not in sys.path:
        sys.path.insert(0, str(code))


def start(bundle, state_path, archive_path, library_path):
    global _connection
    with _lock:
        if _connection:
            return _connection
        configure_runtime(bundle, state_path, archive_path, library_path)
        register_avif_decoder()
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


def register_avif_decoder():
    from PIL import Image, ImageFile

    Image.init()
    if "AVIF" in Image.OPEN:
        return

    def is_avif(header):
        return header[4:8] == b"ftyp" and header[8:12] in {b"avif", b"avis"}

    class AvifImage(ImageFile.ImageFile):
        format = "AVIF"
        format_description = "AV1 Image File"

        def _open(self):
            max_bytes = 100 * 1024 * 1024
            self.fp.seek(0)
            data = self.fp.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise OSError("AVIF 文件过大")
            result = subprocess.run(
                [os.environ["WECHAT_FFMPEG"], "-nostdin", "-v", "error",
                 "-protocol_whitelist", "pipe", "-i", "pipe:0", "-frames:v", "1",
                 "-vcodec", "png", "-f", "image2pipe", "pipe:1"],
                input=data, capture_output=True, timeout=30,
            )
            if result.returncode or not result.stdout:
                raise OSError("无法解码 AVIF 图像")
            with Image.open(BytesIO(result.stdout), formats=["PNG"]) as original:
                original.load()
                self._size = original.size
                self._mode = original.mode
                self.im = original.im.copy()

    Image.register_open("AVIF", AvifImage, is_avif)
    Image.register_extension("AVIF", ".avif")


def busy():
    import favorite_authors
    import server
    return server.RUNNER.busy() or favorite_authors.checking or server.RUNNER.automatic_view()["active"]


def check_components():
    global _component_error
    checks = {
        "FFmpeg": [os.environ["WECHAT_FFMPEG"], "-version"],
        "ffprobe": [os.environ["WECHAT_FFPROBE"], "-version"],
        "小红书后端": [os.environ["WECHAT_NODE"], os.environ["WECHAT_REDBOOK_CLI"], "--help"],
    }
    for name, command in checks.items():
        try:
            subprocess.run(command, capture_output=True, check=True, timeout=12)
        except (OSError, subprocess.SubprocessError):
            logging.exception("Android media tool could not run: %s", name)
            _component_error = "无法启动 Android 下载组件：" + name
            return _component_error
    return ""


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
