from pathlib import Path
from importlib.util import find_spec

root = Path(SPECPATH)
deps = root / "deps"
draco_bin = deps if deps.is_dir() else Path(find_spec("DracoPy").origin).parent
extra = [(str(dep), ".") for dep in draco_bin.glob("msvcp*.dll")]
a = Analysis(
    [str(root / "launch.py")],
    pathex=[str(root), str(deps), str(root / "qtenv")],
    binaries=extra,
    datas=[(str(root / "resources"), "resources")],
    hiddenimports=[
        "PIL.DdsImagePlugin",
        "PIL.WebPImagePlugin",
        "lz4.frame",
        "lz4.block",
        "DracoPy",
        "ispc_texcomp",
        "PySide6.QtSvg",
        "PySide6.QtWidgets",
        "PySide6.QtGui",
        "PySide6.QtCore",
    ],
    excludes=[
        "scipy",
        "matplotlib",
        "pandas",
        "IPython",
        "notebook",
        "torch",
        "pytest",
        "cv2",
        "tensorflow",
        "PyQt5",
        "PyQt6",
        "PySide2",
        "PIL.ImageTk",
        "tkinter",
        "tkinterdnd2",
        "PySide6.QtQml",
        "PySide6.QtNetwork",
        "PySide6.QtOpenGLWidgets",
    ],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)


def app(name, iscli):
    return EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name=name,
        debug=False,
        strip=False,
        upx=False,
        console=iscli,
        version=str(root / (name + ".version.txt")),
        icon=str(root / "resources/logo.ico"),
    )


gui = app("ColorForge", False)
cli = app("ColorForgeCLI", True)
bundle = COLLECT(gui, cli, a.binaries, a.datas, strip=False, upx=False, name="ColorForge")
