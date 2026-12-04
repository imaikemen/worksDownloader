"""Fetch and verify pinned iOS runtime components (Python.xcframework + CA bundle).

Mirrors ``android/prepare_native.py`` with strict SHA-256 verification and
resumable chunked downloads. No Node.js or FFmpeg binaries are downloaded —
Xiaohongshu runs in pure Python (``core/redbook_native.py``) and media tasks
use Apple's built-in ``ImageIO`` and ``AVFoundation`` frameworks.
"""

from __future__ import annotations

import argparse
from hashlib import file_digest
from pathlib import Path
from shutil import rmtree
import tarfile
from urllib.request import ProxyHandler, Request, build_opener

IOS_DIR = Path(__file__).resolve().parent
NATIVE_ROOT = IOS_DIR / ".native"
SUPPORT_DIR = IOS_DIR / "Support"
CERTS_DIR = NATIVE_ROOT / "certs"

PYTHON_SUPPORT_URL = (
    "https://github.com/beeware/Python-Apple-support/releases/download/"
    "3.13-b18/Python-3.13-iOS-support.b18.tar.gz"
)
PYTHON_SUPPORT_SHA256 = "d06acf2a9c7964a8689566353a0e707402eff822037de5e29ba0e16040f7047d"

CACERT_URL = "https://curl.se/ca/cacert-2026-12-03.pem"
CACERT_SHA256 = "e356a5219f234da64b8589947e3a6f1ed9fc0906358c8d354d804bf3c0ff2f12"


def download(url: str, expected_sha256: str, target: Path, *, chunked: bool = True) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        with target.open("rb") as existing:
            if file_digest(existing, "sha256").hexdigest() == expected_sha256:
                return target
    partial = target.with_suffix(target.suffix + ".staging")
    with partial.open("wb") as output:
        total: int | None = None
        offset = 0
        while total is None or offset < total:
            headers = {"User-Agent": "WorksDownloader iOS build"}
            if chunked:
                end = offset + 4 * 1024 * 1024 - 1
                headers["Range"] = f"bytes={offset}-{end}"
            for attempt in range(4):
                try:
                    opener = build_opener() if attempt % 2 == 0 else build_opener(ProxyHandler({}))
                    with opener.open(Request(url, headers=headers), timeout=30) as source:
                        payload = source.read()
                        if chunked and source.status == 206:
                            content_range = source.headers.get("Content-Range", "")
                            if not content_range.startswith(f"bytes {offset}-"):
                                raise OSError(f"Wrong download range: {content_range}")
                            total = int(content_range.rsplit("/", 1)[1])
                        elif source.status == 200 and offset == 0:
                            total = len(payload)
                        else:
                            raise OSError(f"Unexpected HTTP status: {source.status}")
                    if not payload:
                        raise OSError("Empty download")
                    output.write(payload)
                    offset += len(payload)
                    break
                except OSError:
                    if attempt == 3:
                        raise
    with partial.open("rb") as downloaded:
        actual = file_digest(downloaded, "sha256").hexdigest()
        if actual != expected_sha256:
            partial.unlink(missing_ok=True)
            raise ValueError(f"Checksum mismatch for {target.name}: got {actual}, expected {expected_sha256}")
    partial.replace(target)
    return target


def install_cacert() -> Path:
    dest = CERTS_DIR / "cacert.pem"
    download(CACERT_URL, CACERT_SHA256, dest, chunked=False)
    print(f"Verified CA bundle -> {dest}", flush=True)
    return dest


def install_python_support() -> Path:
    archive = download(
        PYTHON_SUPPORT_URL,
        PYTHON_SUPPORT_SHA256,
        NATIVE_ROOT / "downloads" / "Python-3.13-iOS-support.b18.tar.gz",
    )
    marker = SUPPORT_DIR / ".python-3.13-b18.ready"
    xcframework = SUPPORT_DIR / "Python.xcframework"
    if marker.is_file() and xcframework.is_dir():
        print(f"Python.xcframework already prepared at {xcframework}", flush=True)
        return xcframework

    if SUPPORT_DIR.exists():
        rmtree(SUPPORT_DIR)
    SUPPORT_DIR.mkdir(parents=True, exist_ok=True)

    with tarfile.open(archive, "r:gz") as tar:
        support_resolved = SUPPORT_DIR.resolve()
        for member in tar.getmembers():
            dest = (SUPPORT_DIR / member.name).resolve()
            if not dest.is_relative_to(support_resolved):
                raise ValueError(f"Unsafe tar entry: {member.name}")
        tar.extractall(SUPPORT_DIR, filter="data")

    if not xcframework.is_dir():
        raise FileNotFoundError(f"Expected {xcframework} after extracting Python-Apple-support")
    marker.write_text(PYTHON_SUPPORT_SHA256 + "\n", encoding="utf-8")
    print(f"Prepared Python.xcframework -> {xcframework}", flush=True)
    return xcframework


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare verified iOS native build dependencies.")
    parser.add_argument("--cacert-only", action="store_true", help="Only fetch the Mozilla CA bundle.")
    args = parser.parse_args()
    install_cacert()
    if not args.cacert_only:
        install_python_support()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
