"""Validate the actual CMake install as a self-contained, Data-relative mod."""
from hashlib import sha256
from pathlib import Path
from subprocess import run
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
DLL = "SKSE/Plugins/ColorForgeLive.dll"


def build_archive(stage: Path, output: Path, failure: str = "") -> None:
    result = run([sys.executable, str(ROOT / "tools/package.py"), str(stage), str(output)],
                 capture_output=True, text=True)
    if failure:
        if result.returncode == 0 or failure not in result.stderr or output.exists():
            raise RuntimeError(f"Expected package rejection for {failure}. {result.stderr}")
    elif result.returncode or not result.stdout.startswith(sha256(output.read_bytes()).hexdigest()):
        raise RuntimeError(f"Packaging failed. {result.stderr}")


def verify(cmake: str, binary_dir: str, config: str = "") -> None:
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        stage = folder / "Skyrim Special Edition" / "Data"
        install = [cmake, "--install", binary_dir, "--prefix", str(stage)]
        if config:
            install.extend(["--config", config])
        run(install, check=True)
        first = folder / "first.zip"
        second = folder / "second.zip"
        invalid = folder / "invalid.zip"
        build_archive(stage, first)
        build_archive(stage, second)
        if first.read_bytes() != second.read_bytes():
            raise RuntimeError("Identical staging trees must give the same archive")
        with ZipFile(first) as archive:
            entries = archive.namelist()
            if archive.testzip() is not None or any(
                not name.startswith(("SKSE/Plugins/", "textures/ColorForge/Live/")) for name in entries
            ):
                raise RuntimeError("Invalid Data layout")
            if [name for name in entries if name.lower().endswith((".dll", ".exe", ".esp"))] != [DLL]:
                raise RuntimeError("Expected just the SKSE DLL")
            if archive.read(DLL) != (stage / DLL).read_bytes():
                raise RuntimeError("Packaged and installed DLLs differ")

        extra = stage / "ColorForge.exe"
        extra.write_bytes(b"unexpected launcher")
        build_archive(stage, invalid, "unexpected")
        extra.unlink()
        guide = stage / "SKSE/Plugins/ColorForgeLive/Guide.txt"
        original = guide.read_bytes()
        guide.write_bytes(b"old instructions")
        build_archive(stage, invalid, "Stale asset")
        guide.unlink()
        build_archive(stage, invalid, "Missing")
        guide.write_bytes(original)
        (stage / DLL).write_bytes(b"truncated")
        build_archive(stage, invalid, "Expected a Windows DLL")
    print("PASS CMake install, deterministic MO2 layout, no launcher and invalid package rejection")


if __name__ == "__main__":
    verify(*sys.argv[1:])
