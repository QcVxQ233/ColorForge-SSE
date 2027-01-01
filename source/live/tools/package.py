"""Validate a fresh CMake install and create a Data-relative MO2 archive."""
from __future__ import annotations

import argparse
import hashlib
import re
import struct
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
BINARY = "SKSE/Plugins/ColorForgeLive.dll"
PLUGINS = "SKSE/Plugins/ColorForgeLive"
TEXTURES = "textures/ColorForge/Live"
FILES = {
    BINARY,
    PLUGINS + ".ini",
    *(f"{PLUGINS}/{name}" for name in ("UI.otf", "Heading.otf", "NOTICE.txt", "Guide.txt")),
    *(f"{TEXTURES}/{name}{suffix}.png" for name in ("Brushed", "Lattice", "Quilt", "Twill")
      for suffix in ("", "_n")),
}


def files(stage: Path) -> dict[str, bytes]:
    paths = {path.relative_to(stage).as_posix(): path for path in stage.rglob("*") if path.is_file()}
    if set(paths) != FILES:
        raise ValueError(f"Unexpected install tree. Missing {sorted(FILES-set(paths))}, "
                         f"unexpected {sorted(set(paths)-FILES)}")
    data = {}
    for name in sorted(paths):
        path = paths[name]
        if not path.resolve().is_relative_to(stage.resolve()) or not path.stat().st_size:
            raise ValueError(f"Invalid package file {name}")
        content = path.read_bytes()
        if name != BINARY and content != (ROOT / "assets" / name).read_bytes():
            raise ValueError(f"Stale asset {name}. Reinstall the build first.")
        data[name] = content

    dll = data[BINARY]
    if len(dll) < 64 or dll[:2] != b"MZ":
        raise ValueError("Expected a Windows DLL")
    pe, = struct.unpack_from("<I", dll, 60)
    if (pe + 26 > len(dll) or dll[pe:pe+6] != b"PE\0\0\x64\x86"
            or not (dll[pe+23] & 0x20) or dll[pe+24:pe+26] != b"\x0b\x02"):
        raise ValueError("Expected a PE32+ x86-64 DLL")
    for symbol in (b"SKSEPlugin_Query", b"SKSEPlugin_Load"):
        if symbol + b"\0" not in dll:
            raise ValueError(f"Missing SKSE entry point {symbol!r}")
    version = re.search(r"project\(ColorForgeLive VERSION ([\d.]+)", (ROOT / "CMakeLists.txt").read_text())
    if not version or f"ColorForge Live {version[1]} loaded for Skyrim SE 1.5.97.".encode() not in dll:
        raise ValueError("Stale or unsupported version of ColorForge Live")
    return data


def package(stage: Path, target: Path) -> None:
    if target.suffix.lower() != ".zip" or target.resolve().is_relative_to(stage.resolve()):
        raise ValueError("Choose a .zip file outside the install tree.")
    payload = files(stage)
    with ZipFile(target, "w") as archive:
        for name, content in payload.items():
            info = ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, content, ZIP_DEFLATED, compresslevel=9)
    with ZipFile(target) as archive:
        if archive.namelist() != list(payload) or any(archive.read(k) != v for k, v in payload.items()):
            raise ValueError("ZIP verification failed")
    print(hashlib.sha256(target.read_bytes()).hexdigest(), target.name, sep="  ")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", type=Path, help="fresh cmake --install directory")
    parser.add_argument("target", type=Path, help="archive path outside stage")
    args = parser.parse_args()
    package(args.stage, args.target)
