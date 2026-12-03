"""Fetch the pinned Android media executables used by the APK."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest
from pathlib import Path, PurePosixPath
from shutil import copyfile, copyfileobj
from tarfile import open as open_tar
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent / ".native"
MEDIA = "https://github.com/tqk2811/FFmpegBuild/releases/download/Release-Android-2026-08-06/"
FFMPEG = "ffmpeg-n8.1.2-21-gce3c09c101-android-{abi}-lgpl-shared-full.tar.xz"
NODE = "https://github.com/wekan/node-patches/releases/download/v26.14.0/"
ASSETS = {
    "arm64-v8a": {
        "ffmpeg": (MEDIA + FFMPEG.format(abi="arm64-v8a"), "02612fd8ff123116d8db2acdc1dffd18f6a2e6773b8463e6d42af86ad541a446"),
        "node": (NODE + "node-android-arm64", "852762253f21949f027e9bd799211c0a410951f4ed2062c4da175de0b06ea491"),
    },
    "x86_64": {
        "ffmpeg": (MEDIA + FFMPEG.format(abi="x86_64"), "7814bb39547f20f53858435430c8874de333d39269e3b375a44abe4aab23af05"),
        "node": (NODE + "node-android-x64", "575a8ce1a9d95d660abc346980d95087d9471983d00335028fabb26d3f22f806"),
    },
}


def download(url, expected, target=None):
    if target is None:
        target = ROOT / "downloads" / url.rsplit("/", 1)[1]
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        with target.open("rb") as existing:
            if file_digest(existing, "sha256").hexdigest() == expected:
                return target
    partial = target.with_suffix(target.suffix + ".staging")
    with partial.open("wb") as output:
        total, offset = None, 0
        while total is None or offset < total:
            end = offset + 4 * 1024 * 1024 - 1
            headers = {"User-Agent": "WorksDownloader build", "Range": f"bytes={offset}-{end}"}
            for attempt in range(4):
                try:
                    opener = build_opener(ProxyHandler({})) if attempt % 2 == 0 else build_opener()
                    with opener.open(Request(url, headers=headers), timeout=18) as source:
                        payload = source.read()
                        if source.status == 206:
                            content_range = source.headers["Content-Range"]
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
        if file_digest(downloaded, "sha256").hexdigest() != expected:
            raise ValueError(f"Checksum mismatch for {target.name}")
    partial.replace(target)
    return target


def install(package):
    abi, tool = package
    archive = download(*ASSETS[abi][tool])
    directory = ROOT / "jniLibs" / abi
    directory.mkdir(parents=True, exist_ok=True)
    if tool == "node":
        copyfile(archive, directory / "libworks_node.so")
    else:
        licenses = ROOT / "licenses"
        licenses.mkdir(parents=True, exist_ok=True)
        with open_tar(archive) as source:
            for member in source:
                name = PurePosixPath(member.name)
                if not member.isfile():
                    continue
                if name.parts[0] == "bin" and name.name in {"ffmpeg", "ffprobe"}:
                    target = directory / ("libworks_" + name.name + ".so")
                elif name.parts[0] == "lib" and len(name.parts) == 2 and name.suffix == ".so":
                    target = directory / name.name
                elif name.name == "LICENSE.txt" and abi == "arm64-v8a":
                    target = licenses / "FFmpeg-build-LICENSE.txt"
                else:
                    continue
                with source.extractfile(member) as data, target.open("wb") as output:
                    copyfileobj(data, output, 1024 * 1024)
    print(abi, tool, flush=True)


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(install, ((abi, tool) for abi in ASSETS for tool in ASSETS[abi])))
