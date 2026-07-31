# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: freeze the RocketPy Studio sidecar into one binary.

Build from the sidecar/ directory:  pyinstaller rocketpy-sidecar.spec
(or use build_sidecar.py, which also stages the output for Tauri's externalBin).

Collecting rocketpy/scipy/numpy in full is deliberate — they ship data files
and compiled extensions that PyInstaller's static analysis misses. The heavy GUI
backends are excluded to keep the binary lean; the sidecar is headless.
"""

from PyInstaller.utils.hooks import collect_all, collect_submodules

datas, binaries, hiddenimports = [], [], []
for pkg in ("rocketpy", "scipy", "numpy", "engine", "src"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

hiddenimports += collect_submodules("uvicorn")
hiddenimports += [
    "websockets",
    "websockets.legacy",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.loops.auto",
    "engine",
    "src",
]

a = Analysis(
    ["run_sidecar.py"],
    pathex=[".."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib.backends._backend_tk",
        "PyQt5",
        "PySide2",
        "IPython",
        "notebook",
        "pytest",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="rocketpy-sidecar",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=True,
)
