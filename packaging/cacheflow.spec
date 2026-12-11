# PyInstaller build of CacheFlow.exe (one folder, no console window).
# Run from the repository root:  pyinstaller packaging/cacheflow.spec --noconfirm
# (packaging/build.ps1 does this and then builds the setup .exe.)
from pathlib import Path

ROOT = Path(SPECPATH).parent

a = Analysis(
    [str(ROOT / "cacheflow_app.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "web" / "static"), "web/static")],
    hiddenimports=["webview.platforms.winforms", "webview.platforms.edgechromium"],
    excludes=["tkinter", "unittest", "pydoc_data"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="CacheFlow",
    icon=str(ROOT / "packaging" / "cacheflow.ico"),
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="CacheFlow", upx=False)
