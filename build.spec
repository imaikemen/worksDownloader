# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

datas = [
    ('index.html', '.'),
    ('app_icon.ico', '.'),
    ('app_icon.png', '.'),
    ('licenses', 'licenses'),
    ('browser-extension', 'browser-extension'),
]
if Path('runtime').is_dir() and any(Path('runtime').iterdir()):
    datas.append(('runtime', 'runtime'))

for file in Path('core').rglob('*'):
    if file.is_file() and '__pycache__' not in file.parts and not file.name.endswith(('.pyc', '.bak.v1')):
        datas.append((str(file), str(file.parent)))

# Bundle a single SHA-256 verified vendored yt_dlp (avoids duplicate site-packages copy)
vendor = Path('android/core/wechat-archive/vendor/transparent-core')
for file in vendor.rglob('*'):
    if file.is_file() and '__pycache__' not in file.parts and file.suffix != '.pyc':
        destination = Path('core/vendor/transparent-core') / file.parent.relative_to(vendor)
        datas.append((str(file), str(destination)))

binaries = []
hiddenimports = [
    'PIL.Image', 'PIL.ImageOps', 'PIL.JpegImagePlugin', 'PIL.PngImagePlugin',
    'PIL.WebPImagePlugin', 'PIL.AvifImagePlugin', 'PIL.GifImagePlugin',
    'configparser', 'sqlite3', 'ipaddress', 'mimetypes', 'http.cookiejar',
    'html.parser', 'html', 'html.entities', 'argparse', 'tempfile', 'uuid', 'shutil',
    'socket', 'ssl', 'datetime', 'urllib.request', 'urllib.parse', 'urllib.error',
    # Stdlib modules imported dynamically by vendored yt_dlp in core/vendor/transparent-core
    'xml', 'xml.etree.ElementTree', 'fileinput', 'netrc', 'optparse', 'shlex',
    'getpass', 'hmac', 'glob', 'quopri', 'email.header', 'email.message', 'email.utils',
    'unicodedata', 'zipfile', 'gzip', 'zlib', 'calendar', 'array', 'binascii',
    'bisect', 'heapq', 'msvcrt', 'secrets', 'struct', 'dataclasses', 'asyncio',
    'core.media_ops', 'core.redbook_native',
]

# In-process FFmpeg libraries via PyAV (~26 MB vs ~270 MB static ffmpeg.exe + ffprobe.exe)
pyav_ret = collect_all('av')
datas += pyav_ret[0]
binaries += pyav_ret[1]
hiddenimports += pyav_ret[2]

desktop = collect_all('webview')
datas += desktop[0]
binaries += desktop[1]
hiddenimports += desktop[2]

excludes = [
    'tkinter', '_tkinter', 'unittest', 'pydoc', 'doctest', 'test', 'lib2to3',
    'setuptools', 'pkg_resources', 'pip', 'wheel', 'pytest',
    'numpy', 'scipy', 'matplotlib', 'cv2', 'yt_dlp',
    'PyQt5', 'PyQt6', 'PySide6', 'gi', 'wx', 'qtpy',
    'webview.platforms.cocoa', 'webview.platforms.gtk',
    'webview.platforms.qt', 'webview.platforms.android',
]

a = Analysis(
    ['server.py'],
    pathex=['.'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='WorksDownloader-v2.1.2-Portable',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='app_icon.ico',
)
