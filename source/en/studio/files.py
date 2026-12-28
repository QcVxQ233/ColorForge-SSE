"""Intake of a private copy of a Skyrim outfit. Inputs are never executed."""

from pathlib import Path, PurePosixPath
import os, sys, hashlib, struct, zipfile, shutil, subprocess, re, stat, zlib
import xml.etree.ElementTree as ET
from .nif import txt


class Problem(Exception):
    pass


class Cancelled(Problem):
    pass


def need(ok, why):
    if not ok:
        raise Problem(why)


def safe_name(s):
    s = str(s).replace("\\", "/").strip("/")
    if (
        not s
        or len(s) > 520
        or re.search(r'[:\x00-\x1f*?"<>|]', s)
        or any(
            part in ("..", ".")
            or part.rstrip(" .") != part
            or re.fullmatch(r"(CON|PRN|AUX|NUL|COM\d|LPT\d)(\..*)?", part, re.I)
            for part in s.split("/")
        )
    ):
        raise Problem("Invalid relative resource path: " + s)
    return str(PurePosixPath(s))


def local(root, s):
    need(not str(s).startswith(("\\", "/")), "Absolute path rejected: " + str(s))
    p = root / safe_name(s)
    need(p.resolve().is_relative_to(root.resolve()), "Resource path is outside the folder")
    return p


def xml(p, warn=None):
    data = p.read_bytes()
    need(
        len(data) < 128 * 1024 * 1024 and b"<!ENTITY" not in data.upper(),
        "Unsafe or oversized XML file: " + p.name,
    )
    try:
        return ET.fromstring(data)
    except (ET.ParseError, LookupError, ValueError) as exc:
        # Some exported OSPs have a valid UTF-8 BOM but a damaged encoding token.
        # Accept only when the bytes and the rest of the declaration independently validate.
        if p.suffix.lower() == ".osp" and data.startswith(b"\xef\xbb\xbf<?xml"):
            header, sep, body = data[3:].partition(b"?>")
            if sep and re.fullmatch(
                rb"""<\?xml\s+version\s*=\s*["']1\.0["']\s+encoding\s*=\s*["'][^"'<>]{1,48}["']\s*""",
                header,
            ):
                try:
                    node = ET.fromstring(body.decode("utf-8"))
                except (UnicodeError, ET.ParseError):
                    pass
                else:
                    if warn:
                        warn(
                            "Invalid OSP encoding declaration. Read as UTF-8 using the byte order mark: "
                            + p.name
                        )
                    return node
        raise Problem(f"Cannot read XML file {p.name}: {exc}") from exc


def dumpxml(p, root):
    p.parent.mkdir(parents=True, exist_ok=True)
    ET.indent(root)
    ET.ElementTree(root).write(p, encoding="utf-8", xml_declaration=True)


def digest(s):
    return hashlib.sha256(s).hexdigest()


def slug(s):
    return re.sub(r"[^A-Za-z0-9_]+", "_", s).strip("_")[:32] or "Outfit"


def key(s):
    return str(s).replace("/", "\\").strip("\\").casefold()


def meshpath(s):
    return re.sub(r"^(?:data\\)?meshes\\", "", s.replace("/", "\\").lstrip("\\"), flags=re.I)


def tool_root():
    return (
        Path(sys.executable).parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[1]
    )


def respath(name):
    return Path(getattr(sys, "_MEIPASS", tool_root())) / "resources" / name


def input_files(p):
    for root, dirs, files in os.walk(p, followlinks=False):
        dirs[:] = [
            d
            for d in dirs
            if not d.startswith(".")
            and not (Path(root) / d).is_symlink()
            and not os.path.isjunction(Path(root) / d)
        ]
        for name in files:
            a = Path(root) / name
            if not a.is_symlink():
                yield a


LIMIT = 18 * 1024**3


def unzip(p, root, check):
    if p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p) as z:
            need(
                len(z.infolist()) < 160000 and sum(i.file_size for i in z.infolist()) <= LIMIT,
                "Archive is too large. Extract it first and choose the mod folder.",
            )
            for i in z.infolist():
                check()
                if i.is_dir():
                    continue
                name = i.filename
                if not (i.flag_bits & 0x800):
                    try:
                        name = name.encode("cp437").decode("gb18030")
                    except UnicodeError:
                        pass
                need(
                    not stat.S_ISLNK(i.external_attr >> 16), "Symbolic links are not supported in archives"
                )
                path = local(root, name)
                if path.suffix.lower() not in EXT:
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as f, path.open("xb") as dst:
                    shutil.copyfileobj(f, dst, 1024 * 1024)
    elif p.suffix.lower() in (".7z", ".rar"):
        exe = Path(os.getenv("SystemRoot", "C:/Windows")) / "System32/tar.exe"
        need(exe.is_file(), "bsdtar is unavailable. Extract the archive and choose the folder.")
        # Extract only the requested regular files, via stdout, without allowing symlinks.
        tmp = subprocess.run([str(exe), "-tf", str(p)], capture_output=True, creationflags=0x08000000)
        need(
            not tmp.returncode,
            "The system extractor does not support this archive. Extract it manually first.",
        )
        try:
            names = tmp.stdout.decode("utf8").splitlines()
        except UnicodeError:
            names = tmp.stdout.decode("mbcs").splitlines()
        total = 0
        for name in names:
            check()
            if Path(name).suffix.lower() not in EXT:
                continue
            dest = local(root, name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with subprocess.Popen(
                [str(exe), "-xOf", str(p), "--", name.replace("[", "[[]")],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=0x08000000,
            ) as proc:
                try:
                    with dest.open("xb") as f:
                        while buf := proc.stdout.read(1024**2):
                            total += len(buf)
                            check()
                            need(total < LIMIT, "Archive is too large")
                            f.write(buf)
                    need(
                        proc.wait() == 0,
                        "The system extractor could not read "
                        + name
                        + ". Extract it first and choose the folder.",
                    )
                finally:
                    if proc.poll() is None:
                        proc.kill()
    else:
        raise Problem("Choose a mod folder or a ZIP, 7Z or RAR archive.")


EXT = {
    ".esp",
    ".esl",
    ".esm",
    ".nif",
    ".tri",
    ".bsa",
    ".dds",
    ".xml",
    ".osp",
    ".osd",
    ".bsd",
    ".png",
    ".tga",
    ".strings",
    ".dlstrings",
    ".ilstrings",
    ".json",
}


def bsa(path, dest, check, warn=None):
    import lz4.frame, lz4.block

    with path.open("rb") as f:
        magic, ver, off, flags, nfold, nfile, lf, ln, kinds = struct.unpack("<4s8I", f.read(36))
        need(
            magic == b"BSA\0"
            and ver in (104, 105)
            and flags & 3 == 3
            and nfile <= 160000
            and nfold <= 160000
            and ln < 64000000,
            "Unsupported BSA. Extract it first: " + path.name,
        )
        length = os.fstat(f.fileno()).st_size
        need(36 <= off <= length and nfile <= ln, "BSA index out of range")
        f.seek(off)
        counts = [struct.unpack_from("<I", f.read(24 if ver == 105 else 16), 8)[0] for _ in range(nfold)]
        need(sum(counts) == nfile, "Invalid BSA index")
        files = []
        for count in counts:
            folder = txt(f.read(f.read(1)[0]))
            for j in range(count):
                _, n, p = struct.unpack("<QII", f.read(16))
                files.append((folder, n, p))
        table = f.read(ln)
        names = table.split(b"\0")
        need(
            len(table) == ln and len(names) >= nfile + 1 and all(names[:nfile]),
            "Damaged BSA filename table",
        )
        t = 0
        for name, (folder, n, p) in zip(names, files):
            check()
            fn = folder + "/" + txt(name)
            if Path(fn).suffix.lower() not in EXT:
                continue
            # Keep resolvable outfit XML files for SMP. Never invent a path for a lossy name.
            # A lossy BSA filename can contain '?', which cannot be materialised on Windows.
            if key(folder).startswith("meshes\\") and fn.lower().endswith(".xml") and "?" in txt(name):
                local(dest, fn.replace("?", "_"))  # Still reject traversal and invalid directories.
                if warn:
                    warn(
                        "A physics XML filename contains a question mark. Skipping extraction of this file and keeping the source physics for "
                        + fn
                    )
                continue
            destpath = local(dest, fn)
            size = n & 0x3FFFFFFF
            need(p + size <= length and size < 700000000, "Missing or oversized BSA entry: " + fn)
            f.seek(p)
            data = f.read(size)
            need(len(data) == size, "Incomplete BSA entry: " + fn)
            if flags & 0x100:
                data = data[1 + data[0] :]
            if bool(n & 0x40000000) != bool(flags & 4):
                expected = struct.unpack_from("<I", data)[0]
                need(expected < 700000000, "BSA entry is too large")
                if ver == 105:
                    if data[4:8] == b"\x04\x22\x4d\x18":
                        data = lz4.frame.decompress(data[4:])
                    else:
                        data = lz4.block.decompress(data[4:], uncompressed_size=expected)
                else:
                    data = zlib.decompress(data[4:])
                need(len(data) == expected, "Incorrect BSA data length")
            t += len(data)
            need(t < LIMIT, "BSA is too large")
            destpath.parent.mkdir(parents=True, exist_ok=True)
            destpath.write_bytes(data)


class Assets:
    def __init__(self, src, tmp, log, check, plugin=""):
        self.src = Path(src).expanduser().resolve()
        self.tmp = tmp
        need(self.src.exists(), "Mod not found: " + str(self.src))
        if self.src.is_file() and self.src.suffix.lower() in (".esp", ".esm", ".esl"):
            plugin = self.src.name
            root = self.src.parent
        elif self.src.is_file():
            log("Extracting the mod into a private temporary folder")
            root = tmp / "source"
            root.mkdir()
            unzip(self.src, root, check)
        else:
            root = self.src
        choices = [
            p
            for p in input_files(root)
            if p.suffix.lower() in (".esp", ".esl", ".esm")
            and not any(
                k.lower() in ("backup", "backups", "fomod", "docs") for k in p.relative_to(root).parts
            )
        ]
        if self.src.is_file() and self.src.suffix.lower() in (".esp", ".esm", ".esl"):
            choices = [p for p in choices if p == self.src]
        elif plugin:
            exact = [p for p in choices if key(p.relative_to(root)) == key(plugin)]
            choices = exact or [p for p in choices if key(p.name) == key(plugin)]
        elif len(choices) > 1:
            # Some archives ship an alternative ESP in esp/ below the real ESL.
            # Do not guess between two active plugins, variants in sibling folders or patches.
            primary = [
                p
                for p in choices
                if all(
                    q == p
                    or (
                        q.parent != p.parent
                        and q.is_relative_to(p.parent)
                        and q.stem.casefold() == p.stem.casefold()
                        and q.suffix.lower() != p.suffix.lower()
                    )
                    for q in choices
                )
            ]
            if len(primary) == 1 and any(
                (f.is_dir() and f.name.lower() in ("meshes", "textures", "calientetools"))
                or (f.is_file() and f.suffix.lower() == ".bsa")
                for f in primary[0].parent.iterdir()
            ):
                log(
                    "Using the resource root plugin "
                    + primary[0].name
                    + " and ignoring alternatives with the same name in subfolders: "
                    + ", ".join(str(p.relative_to(root)) for p in choices if p != primary[0])
                )
                choices = primary
        need(choices, "No outfit plugin found. Choose a complete mod with an ESP, ESM or ESL.")
        if len(choices) > 1:
            raise Problem(
                "Multiple plugins found. Set Outfit plugin to a filename or relative path:\n"
                + "\n".join(str(p.relative_to(root)) for p in choices[:16])
            )
        self.plugin = choices[0]
        self.root = self.plugin.parent
        self.files = {}
        self.warnings = []
        for p in self.root.iterdir():
            if p.suffix.lower() == ".bsa" and p.is_file() and not p.is_symlink():
                log("Reading BSA · " + p.name)
                folder = tmp / "bsa" / p.stem
                bsa(p, folder, check, self.warnings.append)
                self.files.update({key(a.relative_to(folder)): a for a in input_files(folder)})
        self.files.update(
            {key(a.relative_to(self.root)): a for a in input_files(self.root) if a.suffix.lower() in EXT}
        )
        self.outputs = {}

    def external_path(self, path):
        """Guard the selected input folder, including wrappers above the plugin."""
        dest = Path(path).expanduser().resolve()
        need(
            not dest.is_relative_to(self.root.resolve()) and not dest.is_relative_to(self.src.resolve()),
            "Choose an output folder outside the input mod",
        )
        return dest

    def model(self, path):
        name = key(meshpath(path))
        return self.outputs.get(name) or self.files.get("meshes\\" + name)

    def texture(self, path):
        return self.files.get("textures\\" + key(path)) or self.files.get(key(path))

    def osp(self):
        return [
            p
            for k, p in self.files.items()
            if k.startswith("calientetools\\bodyslide\\slidersets\\") and k.endswith(".osp")
        ]

    def bsfile(self, rel):
        return self.files.get("calientetools\\bodyslide\\" + key(rel))
