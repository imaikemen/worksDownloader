# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

datas = [('index.html', '.'), ('app_icon.ico', '.'), ('app_icon.png', '.'), ('licenses', 'licenses'), ('browser-extension', 'browser-extension')]
if Path('runtime').is_dir():
    datas.append(('runtime', 'runtime'))

for file in Path('core').rglob('*'):
    if file.is_file() and '__pycache__' not in file.parts and not file.name.endswith(('.pyc', '.bak.v1')):
        datas.append((str(file), str(file.parent)))

vendor = Path('android/core/wechat-archive/vendor/transparent-core')
for file in vendor.rglob('*'):
    if file.is_file() and '__pycache__' not in file.parts and file.suffix != '.pyc':
        destination = Path('core/vendor/transparent-core') / file.parent.relative_to(vendor)
        datas.append((str(file), str(destination)))

binaries = []
hiddenimports = [
    'PIL.Image', 'PIL.JpegImagePlugin', 'PIL.PngImagePlugin',
    'PIL.WebPImagePlugin', 'PIL.AvifImagePlugin', 'PIL.GifImagePlugin',
    'configparser', 'sqlite3', 'ipaddress', 'mimetypes', 'http.cookiejar',
    'html.parser', 'html', 'argparse', 'tempfile', 'uuid', 'shutil',
    'socket', 'ssl', 'datetime', 'urllib.request', 'urllib.parse', 'urllib.error',
]

tmp_ret = collect_all('yt_dlp')
datas += tmp_ret[0]
binaries += tmp_ret[1]
hiddenimports += tmp_ret[2]

desktop = collect_all('webview')
datas += desktop[0]
binaries += desktop[1]
hiddenimports += desktop[2]

a = Analysis(
    ['server.py'],
    pathex=['.'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='WorksDownloader-v2.1.1-Portable',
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
