"""Build the embedded ``works-core.zip`` and ``app/`` resources for the iOS IPA.

Produces a clean, reproducible bundle under ``ios/generated/`` containing:
- Root Python core modules (with Phase 1 pure-Python ``redbook_native.py`` and
  Phase 2 ``media_ops.py``)
- Vendored pure-Python ``yt_dlp`` at ``core/vendor/transparent-core``
  (unmodified so ``TRANSPARENT_CORE_SHA256`` passes identically)
- Mobile-optimized ``index.html`` adapted from ``android/core/index.html``
- Mozilla root CA bundle (``certs/cacert.pem``) for iOS OpenSSL TLS verification
- ``ios/generated/app/works_ios.py`` for direct import on ``PYTHONPATH``

Strictly excludes Node.js, ``node_modules``, FFmpeg binaries, Pillow wheels,
and Python bytecode caches.
"""

from __future__ import annotations

import argparse
from hashlib import file_digest
from pathlib import Path
import shutil
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

IOS_DIR = Path(__file__).resolve().parent
REPO_ROOT = IOS_DIR.parent
GENERATED_DIR = IOS_DIR / "generated"
APP_STAGE_DIR = GENERATED_DIR / "app"
BUNDLE_PATH = GENERATED_DIR / "works-core.zip"

ROOT_PYTHON_FILES = (
    "app_runtime.py",
    "bundled_runtime.py",
    "download_history.py",
    "engine.py",
    "favorite_authors.py",
    "quality_verification.py",
    "server.py",
    "app_icon.png",
    "LICENSE",
    "THIRD_PARTY_LICENSES.md",
)

CORE_FILES = (
    "core/media_archive.py",
    "core/redbook_native.py",
    "core/media_ops.py",
)

LICENSE_FILES = (
    "licenses/yt-dlp-LICENSE.txt",
    "licenses/redbook-LICENSE.txt",
)

TRANSPARENT_CORE_SRC = REPO_ROOT / "android" / "core" / "wechat-archive" / "vendor" / "transparent-core"
MOBILE_INDEX_SRC = REPO_ROOT / "android" / "core" / "index.html"
CACERT_SRC = IOS_DIR / ".native" / "certs" / "cacert.pem"

FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)


def _write_zip_bytes(zf: ZipFile, arcname: str, data: bytes) -> None:
    info = ZipInfo(arcname, date_time=FIXED_ZIP_TIME)
    info.compress_type = ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    zf.writestr(info, data)


def _adapt_mobile_index(raw_html: str) -> bytes:
    replacements = (
        ('<meta name="viewport" content="width=device-width, initial-scale=1">',
         '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'),
        ('<body class="android">', '<body class="android ios">'),
        ("· Android</title>", "· iOS</title>"),
        ("安卓版使用帮助", "iOS 版使用帮助"),
        (">选择文件夹</button>", ">查看保存位置</button>"),
        ("点「登录工具」中的「同步登录」", "点顶部「同步登录」（左上角「‹ 返回」可随时退出登录页）"),
        ("Chrome 的「桌面版网站」按该站设置",
         "推荐优先使用「应用内登录」（自动电脑版且支持一键同步）；内置 Safari 视图中可点「请求桌面网站」"),
        ("系统的「下载／作品下载助手」，可用「选择文件夹」更改位置",
         "系统「文件」App 的「我的 iPhone → WorksDownloader」，点「查看保存位置」可直接打开"),
        ("网页若显示手机版，可在 Chrome 的「⋮」菜单为该站开启「桌面版网站」。Chrome 的登录态由浏览器独立保存。",
         "建议优先使用「应用内登录」（自动电脑版网页、不会跳出第三方 App 且支持一键同步）。使用「默认浏览器打开」时会在应用内 Safari 打开网页，如需桌面版可在地址栏切换「请求桌面网站」。"),
        ("  throw lastErr;\n}",
         "  if (lastErr && /load failed|failed to fetch|networkerror/i.test(String(lastErr.message || lastErr))) {\n"
         "    throw new Error('本地服务连接短暂中断（可能因切换后台所致），请稍等 1 秒后重试。');\n"
         "  }\n"
         "  throw lastErr;\n}"),
    )
    adapted = raw_html
    for old, new in replacements:
        adapted = adapted.replace(old, new)
    ios_safe_area_css = (
        "\n  /* iOS edge-to-edge safe area insets */\n"
        "  body.android header.app,header.app{padding-top:calc(14px + env(safe-area-inset-top, 0px)) !important;"
        "padding-left:calc(14px + env(safe-area-inset-left, 0px)) !important;"
        "padding-right:calc(14px + env(safe-area-inset-right, 0px)) !important}\n"
        "  body.android .toast,.toast{top:calc(14px + env(safe-area-inset-top, 0px)) !important}\n"
        "  .container{padding-bottom:calc(96px + env(safe-area-inset-bottom, 0px)) !important}\n"
        "</style>"
    )
    if "</style>" in adapted:
        adapted = adapted.replace("</style>", ios_safe_area_css, 1)
    return adapted.encode("utf-8")


def build_bundle(*, require_cacert: bool = False) -> Path:
    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    APP_STAGE_DIR.mkdir(parents=True, exist_ok=True)

    # Stage works_ios.py into ios/generated/app/ (bundled into YourApp.app/app/)
    works_ios_src = IOS_DIR / "python" / "works_ios.py"
    if not works_ios_src.is_file():
        raise FileNotFoundError(f"Missing iOS entrypoint: {works_ios_src}")
    shutil.copyfile(works_ios_src, APP_STAGE_DIR / "works_ios.py")

    entries: list[tuple[str, bytes]] = []

    for rel in ROOT_PYTHON_FILES + CORE_FILES + LICENSE_FILES:
        src = REPO_ROOT / rel
        if not src.is_file():
            raise FileNotFoundError(f"Missing required project file: {src}")
        entries.append((rel, src.read_bytes()))

    # Explicit package marker so ``from core import media_ops, redbook_native`` always resolves cleanly
    entries.append(("core/__init__.py", b'"""WorksDownloader core package."""\n'))

    # Mobile-optimized frontend HTML
    if not MOBILE_INDEX_SRC.is_file():
        raise FileNotFoundError(f"Missing mobile index.html: {MOBILE_INDEX_SRC}")
    entries.append(("index.html", _adapt_mobile_index(MOBILE_INDEX_SRC.read_text(encoding="utf-8"))))

    # Vendored pure-Python yt_dlp placed where core/media_archive.py's transparent_core_root() checks first
    if not TRANSPARENT_CORE_SRC.is_dir():
        raise FileNotFoundError(f"Missing vendored transparent-core: {TRANSPARENT_CORE_SRC}")
    for path in sorted(TRANSPARENT_CORE_SRC.rglob("*")):
        if not path.is_file():
            continue
        if "__pycache__" in path.parts or path.suffix.lower() in {".pyc", ".pyo"}:
            continue
        rel = path.relative_to(TRANSPARENT_CORE_SRC).as_posix()
        entries.append((f"core/vendor/transparent-core/{rel}", path.read_bytes()))

    # Mozilla root CA bundle for iOS OpenSSL
    if CACERT_SRC.is_file():
        entries.append(("certs/cacert.pem", CACERT_SRC.read_bytes()))
    elif require_cacert:
        raise FileNotFoundError(f"Missing CA bundle: {CACERT_SRC}. Run ios/prepare_native.py first.")

    # Sort deterministically for reproducible SHA-256
    entries.sort(key=lambda item: item[0])

    tmp_bundle = BUNDLE_PATH.with_suffix(".zip.tmp")
    with ZipFile(tmp_bundle, "w", compression=ZIP_DEFLATED, compresslevel=6) as zf:
        for arcname, payload in entries:
            _write_zip_bytes(zf, arcname, payload)
    tmp_bundle.replace(BUNDLE_PATH)

    with BUNDLE_PATH.open("rb") as fh:
        digest = file_digest(fh, "sha256").hexdigest()
    size_mb = BUNDLE_PATH.stat().st_size / (1024 * 1024)
    print(f"Built {BUNDLE_PATH} ({len(entries)} files, {size_mb:.2f} MB, sha256={digest[:16]}...)", flush=True)
    return BUNDLE_PATH


def main() -> int:
    parser = argparse.ArgumentParser(description="Build embedded works-core.zip for iOS.")
    parser.add_argument("--require-cacert", action="store_true", help="Fail if certs/cacert.pem has not been downloaded.")
    args = parser.parse_args()
    build_bundle(require_cacert=args.require_cacert)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
