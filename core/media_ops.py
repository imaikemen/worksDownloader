"""Cross-platform media & image operations abstraction layer.

On Windows / Android (default, no native backend registered), this module
delegates image helpers to Pillow and leaves video CLI paths untouched.

On iOS (``WORKS_IOS=1``), ``works_ios.py`` registers an in-process native
backend backed by Apple ``ImageIO`` and ``AVFoundation`` / ``AVMutableComposition``
through the C bridge, allowing image validation, EXIF-aware JPEG thumbnails,
AVIF decoding, video probing, cover frame extraction, and ``yt-dlp``
audio+video stream remuxing with ZERO ``subprocess`` calls and ZERO Pillow /
FFmpeg binaries.
"""

from __future__ import annotations

from io import BytesIO
import os
from pathlib import Path
import threading
from typing import Any, Protocol


class MediaBackend(Protocol):
    """Protocol implemented by platform-native in-process media bridges (e.g. iOS)."""

    name: str

    def probe_image(self, source: Path | str | bytes) -> dict[str, Any]:
        """Return ``{"valid": bool, "width": int, "height": int, "format": str}``."""
        ...

    def thumbnail_bytes(
        self,
        source: Path | str | bytes,
        max_size: tuple[int, int],
        quality: int = 84,
    ) -> bytes:
        """Decode (including EXIF transpose & AVIF/HEIC/WebP), resize, encode JPEG."""
        ...

    def thumbnail_to_file(
        self,
        source: Path | str,
        dest: Path | str,
        max_size: tuple[int, int],
        quality: int = 85,
    ) -> bool:
        """Write an EXIF-transposed JPEG thumbnail to ``dest``."""
        ...

    def probe_video(self, path: Path | str) -> dict[str, Any]:
        """Return ``{"readable": bool, "width": int, "height": int, "fps": float, "codec": str, "bitrate": int, "bytes": int}``."""
        ...

    def extract_video_cover(
        self,
        video_path: Path | str,
        cover_path: Path | str,
        at_seconds: float = 0.5,
    ) -> bool:
        """Extract a representative JPEG frame at ``at_seconds`` into ``cover_path``."""
        ...

    def remux_video_audio(
        self,
        video_path: Path | str,
        audio_path: Path | str,
        output_path: Path | str,
    ) -> bool:
        """Losslessly mux separate video + audio tracks (e.g. MP4 + M4A) into ``output_path``."""
        ...

    def remux_container(
        self,
        input_path: Path | str,
        output_path: Path | str,
    ) -> bool:
        """Remux a single media file (e.g. HLS/DASH M4A/MP4) into a clean MP4 container."""
        ...


_LOCK = threading.Lock()
_BACKEND: MediaBackend | None = None
_YTDLP_HOOKED = False


def register_backend(backend: MediaBackend | None) -> None:
    global _BACKEND
    with _LOCK:
        _BACKEND = backend


def unregister_backend() -> None:
    register_backend(None)


def get_backend() -> MediaBackend | None:
    with _LOCK:
        return _BACKEND


def is_ios_mode() -> bool:
    return os.environ.get("WORKS_IOS", "").strip().lower() in {"1", "true", "yes"}


def is_native_media_active() -> bool:
    return get_backend() is not None


def backend_label() -> str:
    backend = get_backend()
    if backend is None:
        return ""
    return str(getattr(backend, "name", "") or "ios-native")


# ---------------------------------------------------------------------------
# Image operations (Pillow default, native ImageIO on iOS)
# ---------------------------------------------------------------------------

def validate_image_file(path: Path | str) -> bool:
    file_path = Path(path)
    if not file_path.is_file() or not file_path.stat().st_size:
        return False
    backend = get_backend()
    if backend is not None:
        try:
            info = backend.probe_image(file_path)
            return bool(info and info.get("valid") and int(info.get("width") or 0) > 0 and int(info.get("height") or 0) > 0)
        except Exception:
            return False
    from PIL import Image

    with Image.open(file_path) as img:
        img.verify()
    with Image.open(file_path) as img:
        img.load()
    return True


def image_size(source: Path | str | bytes | BytesIO) -> tuple[int, int]:
    backend = get_backend()
    if backend is not None:
        raw: Path | str | bytes = source.getvalue() if isinstance(source, BytesIO) else source
        info = backend.probe_image(raw)
        width = int((info or {}).get("width") or 0)
        height = int((info or {}).get("height") or 0)
        if not (info and info.get("valid") and width > 0 and height > 0):
            raise OSError("图像文件无效或无法读取。")
        return (width, height)

    from PIL import Image

    stream = BytesIO(source) if isinstance(source, bytes) else source
    with Image.open(stream) as image:
        size = image.size
        image.load()
    return size


def thumbnail_bytes(
    source: Path | str | bytes,
    max_size: tuple[int, int] = (950, 950),
    quality: int = 84,
) -> bytes:
    backend = get_backend()
    if backend is not None:
        data = backend.thumbnail_bytes(source, max_size=max_size, quality=quality)
        if not data:
            raise OSError("原生缩略图生成失败。")
        return data

    from PIL import Image, ImageOps

    stream = BytesIO(source) if isinstance(source, bytes) else source
    out = BytesIO()
    with Image.open(stream) as image:
        image = ImageOps.exif_transpose(image)
        image.thumbnail(max_size)
        image.convert("RGB").save(out, "JPEG", quality=quality)
    return out.getvalue()


def thumbnail_to_file(
    source: Path | str,
    dest: Path | str,
    max_size: tuple[int, int] = (480, 480),
    quality: int = 85,
) -> bool:
    src_path = Path(source)
    dst_path = Path(dest)
    backend = get_backend()
    if backend is not None:
        return bool(backend.thumbnail_to_file(src_path, dst_path, max_size=max_size, quality=quality))

    from PIL import Image, ImageOps

    with Image.open(src_path) as original:
        image = ImageOps.exif_transpose(original)
        image.thumbnail(max_size)
        image.convert("RGB").save(dst_path, "JPEG", quality=quality)
    return dst_path.is_file() and dst_path.stat().st_size > 0


# ---------------------------------------------------------------------------
# Video operations (AVFoundation / AVMutableComposition on iOS)
# ---------------------------------------------------------------------------

def probe_video_native(path: Path | str) -> dict[str, Any] | None:
    backend = get_backend()
    if backend is None:
        return None
    video_path = Path(path)
    info = backend.probe_video(video_path) or {}
    size_bytes = int(info.get("bytes") or (video_path.stat().st_size if video_path.is_file() else 0))
    return {
        "readable": bool(info.get("readable")),
        "width": int(info.get("width") or 0),
        "height": int(info.get("height") or 0),
        "codec": info.get("codec"),
        "fps": float(info.get("fps") or 0.0),
        "bitrate": int(info.get("bitrate") or 0),
        "bytes": size_bytes,
    }


def extract_video_cover_native(
    video_path: Path | str,
    cover_path: Path | str,
    at_seconds: float = 0.5,
) -> bool | None:
    backend = get_backend()
    if backend is None:
        return None
    dst = Path(cover_path)
    ok = bool(backend.extract_video_cover(Path(video_path), dst, at_seconds=at_seconds))
    return ok and dst.is_file() and dst.stat().st_size > 100


def remux_video_audio_native(
    video_path: Path | str,
    audio_path: Path | str,
    output_path: Path | str,
) -> bool:
    backend = get_backend()
    if backend is None:
        raise RuntimeError("Native media backend is not registered.")
    out = Path(output_path)
    ok = bool(backend.remux_video_audio(Path(video_path), Path(audio_path), out))
    return ok and out.is_file() and out.stat().st_size > 0


def remux_container_native(
    input_path: Path | str,
    output_path: Path | str,
) -> bool:
    backend = get_backend()
    if backend is None:
        raise RuntimeError("Native media backend is not registered.")
    out = Path(output_path)
    ok = bool(backend.remux_container(Path(input_path), out))
    return ok and out.is_file() and out.stat().st_size > 0


# ---------------------------------------------------------------------------
# In-process yt-dlp postprocessor hooks (zero subprocess on iOS)
# ---------------------------------------------------------------------------

def install_inprocess_ytdlp_hooks() -> bool:
    """Install in-process ``yt_dlp`` merger/fixup hooks when a native backend is active.

    Replaces ``FFmpegMergerPP`` and container fixup postprocessors cleanly in
    memory without mutating vendored ``yt_dlp`` source files, ensuring that
    ``bestvideo[ext=mp4]+bestaudio[ext=m4a]`` and HLS downloads never invoke
    ``subprocess.Popen`` on iOS.
    """
    global _YTDLP_HOOKED
    if not is_native_media_active():
        return False
    with _LOCK:
        if _YTDLP_HOOKED:
            return True
        import yt_dlp.YoutubeDL as ytdl_mod  # type: ignore[import-not-found]
        import yt_dlp.postprocessor.ffmpeg as ff_mod  # type: ignore[import-not-found]
        from yt_dlp.utils import PostProcessingError  # type: ignore[import-not-found]

        orig_merger = ff_mod.FFmpegMergerPP
        orig_fixup_m3u8 = ff_mod.FFmpegFixupM3u8PP
        orig_fixup_m4a = ff_mod.FFmpegFixupM4aPP
        orig_fixup_stretched = ff_mod.FFmpegFixupStretchedPP
        orig_fixup_dup_moov = ff_mod.FFmpegFixupDuplicateMoovPP
        orig_fixup_ts = ff_mod.FFmpegFixupTimestampPP
        orig_fixup_dur = ff_mod.FFmpegFixupDurationPP

        class _NativeMediaMergerPP(orig_merger):
            @property
            def available(self):
                if is_native_media_active():
                    return True
                return super().available

            def can_merge(self):
                if is_native_media_active():
                    return True
                return super().can_merge()

            def run(self, info):
                if not is_native_media_active():
                    return super().run(info)
                files = list(info.get("__files_to_merge") or [])
                out_path = Path(info["filepath"])
                if len(files) == 1:
                    src = Path(files[0])
                    if src.resolve() != out_path.resolve():
                        if not remux_container_native(src, out_path):
                            raise PostProcessingError(f"原生容器封装失败：{src.name}")
                    return files, info
                if len(files) != 2:
                    raise PostProcessingError(f"原生混流暂仅支持双轨合并，收到 {len(files)} 轨。")
                tmp_out = out_path.with_suffix(".native_mux.mp4")
                tmp_out.unlink(missing_ok=True)
                try:
                    ok = remux_video_audio_native(files[0], files[1], tmp_out)
                    if not ok:
                        raise PostProcessingError("原生音视频无损合并失败。")
                    tmp_out.replace(out_path)
                finally:
                    tmp_out.unlink(missing_ok=True)
                return files, info

        def _make_native_fixup(base_cls, *, remux: bool):
            class _NativeFixupPP(base_cls):
                @property
                def available(self):
                    if is_native_media_active():
                        return remux
                    return super().available

                def run(self, info):
                    if not is_native_media_active():
                        return super().run(info)
                    if not remux:
                        return [], info
                    filepath = Path(info["filepath"])
                    tmp_out = filepath.with_suffix(".native_fixup.mp4")
                    tmp_out.unlink(missing_ok=True)
                    try:
                        if remux_container_native(filepath, tmp_out):
                            tmp_out.replace(filepath)
                    finally:
                        tmp_out.unlink(missing_ok=True)
                    return [], info

            _NativeFixupPP.__name__ = base_cls.__name__
            return _NativeFixupPP

        native_m3u8 = _make_native_fixup(orig_fixup_m3u8, remux=True)
        native_m4a = _make_native_fixup(orig_fixup_m4a, remux=True)
        native_stretched = _make_native_fixup(orig_fixup_stretched, remux=False)
        native_dup_moov = _make_native_fixup(orig_fixup_dup_moov, remux=False)
        native_ts = _make_native_fixup(orig_fixup_ts, remux=False)
        native_dur = _make_native_fixup(orig_fixup_dur, remux=False)

        ff_mod.FFmpegMergerPP = _NativeMediaMergerPP
        ff_mod.FFmpegFixupM3u8PP = native_m3u8
        ff_mod.FFmpegFixupM4aPP = native_m4a
        ff_mod.FFmpegFixupStretchedPP = native_stretched
        ff_mod.FFmpegFixupDuplicateMoovPP = native_dup_moov
        ff_mod.FFmpegFixupTimestampPP = native_ts
        ff_mod.FFmpegFixupDurationPP = native_dur

        ytdl_mod.FFmpegMergerPP = _NativeMediaMergerPP
        ytdl_mod.FFmpegFixupM3u8PP = native_m3u8
        ytdl_mod.FFmpegFixupM4aPP = native_m4a
        ytdl_mod.FFmpegFixupStretchedPP = native_stretched
        ytdl_mod.FFmpegFixupDuplicateMoovPP = native_dup_moov
        ytdl_mod.FFmpegFixupTimestampPP = native_ts
        ytdl_mod.FFmpegFixupDurationPP = native_dur

        _YTDLP_HOOKED = True
        return True
