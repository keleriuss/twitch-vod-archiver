# -*- mode: python ; coding: utf-8 -*-

import sys
import ssl
from importlib.metadata import files
from PyInstaller.utils.hooks import collect_submodules
import certifi
from packaging.version import Version

if Version(certifi.__version__) < Version("2026.10.19"):
    raise RuntimeError("Build requires certifi >= 2026.10.19")
if sys.platform == "win32" and Version(ssl.OPENSSL_VERSION.split()[1]) < Version("3.5.10"):
    raise RuntimeError("Windows builds require a Python runtime with OpenSSL >= 3.5.10")
if sys.platform == "win32":
    import pyasn1
    if Version(pyasn1.__version__) < Version("0.6.5"):
        raise RuntimeError("Windows builds require pyasn1 >= 0.6.5")


pillow_license = next(path.locate() for path in files("Pillow") if path.as_posix().endswith("licenses/LICENSE"))
licenses = [(str(pillow_license), "licenses/Pillow")]
if sys.platform == "win32":
    pyasn1_license = next(path.locate() for path in files("pyasn1") if path.name == "LICENSE.rst")
    licenses.append((str(pyasn1_license), "licenses/pyasn1"))
# Pillow draws in-memory UI images. Encoded image format loaders are unused.
pillow_decoders = collect_submodules("PIL", filter=lambda module: module.endswith("ImagePlugin"))

a = Analysis(
    ['app.py'],
    pathex=['work'],
    binaries=[],
    datas=licenses,
    hiddenimports=['yt_dlp', 'telethon', 'cryptg', 'PIL._tkinter_finder'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['numpy', 'hachoir', *pillow_decoders],
    noarchive=False,
    optimize=0,
)
if sys.platform == "win32":
    # Application dates and scheduling use Python or the Windows scheduler.
    # Tk does not request named Tcl time zones, including in file dialogs.
    a.datas = [item for item in a.datas if not item[0].replace("\\", "/").startswith("_tcl_data/tzdata/")]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='TwitchVODArchiver',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=sys.platform != 'win32',
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='TwitchVODArchiver',
)
