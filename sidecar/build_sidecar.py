"""Freeze the sidecar with PyInstaller and stage it for Tauri's externalBin.

    python sidecar/build_sidecar.py

Requires ``pyinstaller`` in the environment and (ideally) ``rustc`` on PATH so
the exact Rust host target triple can be read — Tauri looks for a sidecar named
``rocketpy-sidecar-<target-triple>[.exe]``. Assumes the monorepo layout where
``RocketPyGUI`` is a sibling of this repo (Infinity-API).
"""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent  # Infinity-API
SPEC = HERE / "rocketpy-sidecar.spec"


def target_triple() -> str:
    """The Rust host triple (from rustc), with a per-OS fallback."""
    try:
        out = subprocess.check_output(["rustc", "-Vv"], text=True)
        for line in out.splitlines():
            if line.startswith("host:"):
                return line.split(":", 1)[1].strip()
    except Exception:  # noqa: BLE001 - rustc optional; fall back below
        pass
    machine = platform.machine().lower()
    arch = (
        "x86_64"
        if machine in ("amd64", "x86_64")
        else "aarch64" if machine in ("arm64", "aarch64") else machine
    )
    if sys.platform.startswith("win"):
        return f"{arch}-pc-windows-msvc"
    if sys.platform == "darwin":
        return f"{arch}-apple-darwin"
    return f"{arch}-unknown-linux-gnu"


def main() -> None:
    subprocess.check_call(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--distpath",
            str(HERE / "dist"),
            "--workpath",
            str(HERE / "build"),
            str(SPEC),
        ],
        cwd=str(HERE),
    )

    triple = target_triple()
    ext = ".exe" if sys.platform.startswith("win") else ""
    built = HERE / "dist" / f"rocketpy-sidecar{ext}"
    if not built.exists():
        raise SystemExit(f"expected build output missing: {built}")

    dest_dir = (
        ROOT.parent / "RocketPyGUI" / "frontend" / "src-tauri" / "binaries"
    )
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"rocketpy-sidecar-{triple}{ext}"
    shutil.copy2(built, dest)
    print(f"staged sidecar -> {dest}")


if __name__ == "__main__":
    main()
