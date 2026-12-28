"""TES5 plugin reader and small non-destructive ARMO/ARMA/TXST patch writer."""

from pathlib import Path
from dataclasses import dataclass
import re, struct, zlib
from .nif import u, txt, normalize_tex
from .files import need, meshpath, digest


def pack(i):
    return struct.pack("<I", i)


def z(s):
    return s.encode("utf-8") + b"\0"


def walk(b, start=0, end=None, depth=0):
    at = start
    end = len(b) if end is None else end
    need(depth <= 32, "ESP data nested too deeply")
    while at < end:
        kind, size, flags, fid = struct.unpack_from("<4sIII", b, at)
        nxt = at + size + (0 if kind == b"GRUP" else 24)
        need(at + 24 <= nxt <= end, "Incorrect ESP record length")
        if kind == b"GRUP":
            if b[at + 8 : at + 12] in (b"ARMA", b"ARMO", b"TXST") or depth:
                yield from walk(b, at + 24, nxt, depth + 1)
        elif kind in (b"TES4", b"ARMA", b"ARMO", b"TXST") and not flags & 0x20:
            payload = b[at + 24 : nxt]
            if flags & 0x40000:
                n = u(payload)
                need(n < 64 * 1024 * 1024, "Compressed ESP record is too large")
                payload = zlib.decompressobj().decompress(payload[4:], n + 1)
                need(len(payload) == n, "Damaged compressed record")
            yield Rec(kind, fid, flags & ~0x40000, list(fields(payload)))
        at = nxt


def fields(b):
    pos = 0
    while pos < len(b):
        a, n = struct.unpack_from("<4sH", b, pos)
        pos += 6
        if a == b"XXXX":
            n = u(b, pos)
            a = b[pos + 4 : pos + 8]
            pos += 10
        need(pos + n <= len(b), "Incorrect ESP subrecord length")
        yield a, b[pos : pos + n]
        pos += n


def sub(a, b):
    if len(b) > 65535:
        return b"XXXX\x04\0" + pack(len(b)) + a + b"\0\0" + b
    return a + struct.pack("<H", len(b)) + b


def alt_read(b):
    if not b:
        return {}
    at = 4
    out = {}
    for _ in range(u(b)):
        n = u(b, at)
        at += 4
        raw = b[at : at + n]
        at += n
        fid, index = struct.unpack_from("<II", b, at)
        at += 8
        out[(txt(raw), index)] = fid
    need(at == len(b), "Invalid alternate texture field length")
    return out


def alt_write(d):
    return pack(len(d)) + b"".join(
        pack(len(name.encode())) + name.encode() + pack(fid) + pack(i)
        for (name, i), fid in sorted(d.items(), key=lambda e: -e[0][1])
    )


def model_keys(num):
    return tuple(s.encode() for s in ("MOD" + num, "MO" + num + "T", "MO" + num + "S"))


@dataclass
class Rec:
    kind: bytes
    fid: int
    flags: int
    fs: list

    @property
    def d(self):
        return dict(self.fs)

    def get(self, k):
        return txt(self.d.get(k, b""))

    @property
    def ed(self):
        return self.get(b"EDID")

    @property
    def full(self):
        return self.get(b"FULL") or self.ed

    @property
    def links(self):
        return [u(v) for k, v in self.fs if k == b"MODL" and len(v) == 4]

    @property
    def slot(self):
        return self.d.get(b"BOD2", self.d.get(b"BODT", b""))[:4]

    def models(self):
        for no in "23" + "45" if self.kind == b"ARMA" else "24":
            model, _, alts = model_keys(no)
            if self.get(model):
                yield no, meshpath(self.get(model)), alt_read(self.d.get(alts))

    @property
    def textures(self):
        return tuple(normalize_tex(self.get(f"TX0{j}".encode())) for j in range(8))

    def binary(self):
        data = b"".join(sub(k, v) for k, v in self.fs)
        return self.kind + struct.pack("<IIIIHH", len(data), self.flags, self.fid, 0, 44, 0) + data


def clone(rec, form, ed, name="", links=None, alts=None, redirects=None):
    links = links or {}
    alts = alts or {}
    redirects = redirects or {}
    new = []
    d = rec.d
    for k, v in rec.fs:
        if k == b"EDID":
            v = z(ed)
        if k == b"FULL" and name:
            v = z(name)
        if k == b"MODL" and len(v) == 4 and u(v) in links:
            v = pack(links[u(v)])
        if k[:3] == b"MOD" and k[-1:] in (b"2", b"3", b"4", b"5"):
            no = chr(k[-1])
            if no in redirects:
                v = z(redirects[no])
        if k[:2] == b"MO" and k[3:] == b"S" and chr(k[2]) in alts:
            continue
        new.append((k, v))
        for no, maps in alts.items():
            md, mt, ms = model_keys(no)
            if k == (mt if mt in d else md) and maps:
                new.append((ms, alt_write(maps)))
    if b"EDID" not in d:
        new.insert(0, (b"EDID", z(ed)))
    if name and b"FULL" not in d:
        at = next((i for i, (k, _) in enumerate(new) if k in (b"MOD2", b"MOD4", b"EITM", b"BOD2")), 1)
        new.insert(at, (b"FULL", z(name)))
    return Rec(rec.kind, form, rec.flags, new)


def language_tables(assets, plugin, ext):
    """Identify tables for exactly this plugin, including plugin names with underscores."""
    prefix = "strings\\" + Path(plugin).stem.casefold() + "_"
    # The filename can contain a locale separator, as in zh_CN. A longer
    # sibling plugin stem always wins, e.g. Gear_DLC_EN belongs to Gear_DLC.
    siblings = {
        "strings\\" + Path(k).stem + "_"
        for k in assets.files
        if "\\" not in k and k.endswith((".esp", ".esm", ".esl"))
    }
    longer = [s for s in siblings if len(s) > len(prefix) and s.startswith(prefix)]
    for k, path in assets.files.items():
        if not k.startswith(prefix) or not k.endswith("." + ext) or any(k.startswith(s) for s in longer):
            continue
        locale = k[len(prefix) : -len(ext) - 1]
        if re.fullmatch(r"[^\\./_]+|[a-z]{2,3}_[a-z]{2,4}(?:_[a-z]{2})?", locale):
            yield locale, path


class Source:
    def __init__(self, assets):
        self.name = assets.plugin.name
        raw = assets.plugin.read_bytes()
        self.sha = digest(raw)
        records = list(walk(raw))
        need(records and records[0].kind == b"TES4", "Invalid TES5 plugin")
        head = records[0]
        self.masters = [txt(b) for a, b in head.fs if a == b"MAST"]
        need(len(self.masters) < 252, "Too many masters")
        self.index = len(self.masters)
        self.recs = {r.fid: r for r in records[1:]}
        suffix = Path(self.name).suffix.lower()
        self.light = bool(head.flags & 0x200 or suffix == ".esl")
        self.format = (
            "ESL" if suffix == ".esl" else suffix[1:].upper() + (" (ESL flag)" if self.light else "")
        )
        self.invalid_light_ids = (
            [i for i in self.recs if i >> 24 == self.index and (i & 0xFFFFFF) > 0xFFF] if self.light else []
        )
        self.language_hashes = {}
        if head.flags & 0x80:
            self.localize(assets)
        self.items = [
            r
            for r in self.recs.values()
            if r.kind == b"ARMO" and r.fid >> 24 == self.index and not r.flags & 0x4 and r.links
        ]
        self.override_masters = {}
        if not self.items:
            self.outfit_overrides(assets)
        need(
            self.items,
            "This plugin has no supported armor. Choose a plugin with its own ARMO records or a body patch with local ARMA records and the outfit master in the same folder.",
        )

    def outfit_overrides(self, assets):
        # Body-specific patches sometimes define only their own ARMA records.
        # Only borrow local record IDs from the verified outfit master. A body patch
        # may add masters or reorder them. Its own ARMO and ARMA fields already use
        # the patch namespace, so do not rewrite any of their embedded FormIDs.
        candidates = [
            r
            for r in self.recs.values()
            if r.kind == b"ARMO"
            and r.fid >> 24 < self.index
            and not r.flags & 4
            and any(a.fid >> 24 == self.index for a in self.arms(r))
        ]
        for i in sorted({r.fid >> 24 for r in candidates}):
            name = self.masters[i]
            if Path(name).name != name or name.lower() in {
                "skyrim.esm",
                "update.esm",
                "dawnguard.esm",
                "hearthfires.esm",
                "dragonborn.esm",
            }:
                continue
            path = assets.files.get(name.casefold())
            if (
                not path
                or path.parent != assets.root
                or path.suffix.lower() not in (".esp", ".esl", ".esm")
            ):
                continue
            raw = path.read_bytes()
            records = list(walk(raw))
            need(records and records[0].kind == b"TES4", "Cannot read the outfit master " + name)
            parents = [txt(b).casefold() for a, b in records[0].fs if a == b"MAST"]
            available = [s.casefold() for s in self.masters]
            need(
                len(parents) < 252
                and len(set(parents)) == len(parents)
                and len(set(available)) == len(available)
                and set(parents).issubset(set(available) - {name.casefold()}),
                "Missing or duplicate outfit master dependencies. Cannot read materials safely for " + name,
            )
            own = len(parents)

            def mapped(fid):
                return (i << 24) | (fid & 0xFFFFFF)

            originals = {mapped(r.fid) for r in records if r.kind == b"ARMO" and r.fid >> 24 == own}
            local_items = [r for r in candidates if r.fid in originals]
            if not local_items:
                continue
            self.override_masters[name] = digest(raw)
            self.items.extend(local_items)
            for r in records[1:]:
                if r.kind == b"TXST" and r.fid >> 24 == own:
                    # Only TXST fields known to be free of nested FormIDs may move
                    # between different master tables.
                    if parents != available[:i] and any(
                        k not in {b"EDID", b"OBND", b"DNAM", b"DODT"} and not re.fullmatch(rb"TX0[0-7]", k)
                        for k, _ in r.fs
                    ):
                        continue
                    fid = mapped(r.fid)
                    self.recs.setdefault(fid, Rec(r.kind, fid, r.flags, r.fs))

    def localize(self, assets):
        tables = {}

        def preference(entry):
            lang = entry[0]
            # Prefer an author-supplied English table. A translated plugin can
            # also contain a partial table, in which case keep the original
            # labels for individual entries that English does not cover.
            if lang == "english":
                return 0, lang
            if re.fullmatch(r"en(?:[-_]?[a-z]{2})?", lang):
                return 1, lang
            if re.fullmatch(
                r"(?:s|t|simplified|traditional)?chinese|zh(?:[-_]?(?:cn|tw|hk|hans|hant))*", lang
            ):
                return 2, lang
            return 3, lang

        for ext in ("strings", "dlstrings"):
            choices = sorted(language_tables(assets, self.name, ext), key=preference)
            tab = {}
            field = b"FULL" if ext == "strings" else b"DESC"
            needed = {
                u(value)
                for record in self.recs.values()
                if record.kind == b"ARMO"
                for kind, value in record.fs
                if kind == field and len(value) == 4
            }
            for index, (_, path) in enumerate(choices):
                # All STRINGS files are extended on merge, even those not
                # needed for display. Track their hashes for change detection.
                complete = index > 0 and not needed
                if complete and ext != "strings":
                    continue
                b = path.read_bytes()
                self.language_hashes[path] = digest(b)
                if complete:
                    continue
                error = "Invalid localization file format: " + path.name
                need(len(b) >= 8, error)
                n, size = struct.unpack_from("<II", b)
                base = 8 + 8 * n
                need(base + size == len(b), error)
                for i in range(n):
                    j, off = struct.unpack_from("<II", b, 8 + 8 * i)
                    off += base
                    need(off < len(b), error)
                    if ext == "dlstrings":
                        need(off + 4 <= len(b), error)
                        length = u(b, off)
                        off += 4
                        need(off + length <= len(b), error)
                        value = b[off : off + length].split(b"\0", 1)[0]
                    else:
                        stop = b.find(b"\0", off)
                        need(stop >= off, error)
                        value = b[off:stop]
                    if j in needed:
                        tab[j] = txt(value)
                        needed.remove(j)
            tables[ext] = tab
        for r in self.recs.values():
            if r.kind == b"ARMO":

                def translate(k, b):
                    if k not in (b"FULL", b"DESC") or len(b) != 4:
                        return b
                    idx = u(b)
                    fallback = (r.ed or f"Armor_{r.fid:X}") if k == b"FULL" else ""
                    return z(tables["strings" if k == b"FULL" else "dlstrings"].get(idx, fallback))

                r.fs = [(k, translate(k, v)) for k, v in r.fs]

    def arms(self, item):
        return [self.recs[i] for i in item.links if i in self.recs and self.recs[i].kind == b"ARMA"]


class Writer:
    def __init__(self, src, tag):
        self.src = src
        self.tag = tag
        self.masters = src.masters + [src.name]
        self.start = len(self.masters) << 24
        self.n = 0x800
        self.groups = {b"TXST": {}, b"ARMO": {}, b"ARMA": {}}
        self.txids = {}
        self.keys = set()

    def new(self):
        i = self.start + self.n
        self.n += 1
        return i

    def add(self, r):
        need(r.fid not in self.groups[r.kind], "Duplicate record ID")
        self.groups[r.kind][r.fid] = r

    def tx(self, paths, old=None):
        paths = tuple(paths)
        cache = (paths, old.fid if old else 0)
        if cache in self.txids:
            return self.txids[cache]
        i = self.new()
        ed = f"{self.tag}_T{i - self.start:04X}"
        if old:
            fs = []
            emitted = False
            for k, v in old.fs:
                if k in {f"TX0{j}".encode() for j in range(8)}:
                    if not emitted:
                        fs.extend((f"TX0{j}".encode(), z(path)) for j, path in enumerate(paths) if path)
                        emitted = True
                    continue
                fs.append((k, z(ed) if k == b"EDID" else v))
            need(b"TX00" in old.d, "The original TXST has no base color field")
            if b"EDID" not in old.d:
                fs.insert(0, (b"EDID", z(ed)))
        else:
            fs = [(b"EDID", z(ed)), (b"OBND", bytes(12))]
            fs.extend((f"TX0{j}".encode(), z(p)) for j, p in enumerate(paths) if p)
            fs.append((b"DNAM", bytes(2)))
        self.add(Rec(b"TXST", i, 0, fs))
        self.txids[cache] = i
        return i

    def generate(self):
        groups = b""
        count = 0
        for k, entries in self.groups.items():
            if not entries:
                continue
            payload = b"".join(entries[i].binary() for i in sorted(entries))
            groups += b"GRUP" + pack(len(payload) + 24) + k + bytes(12) + payload
            count += 1 + len(entries)
        hdr = [(b"HEDR", struct.pack("<fII", 1.7, count, self.n)), (b"CNAM", z("ColorForge SSE"))]
        for s in self.masters:
            hdr.extend([(b"MAST", z(s)), (b"DATA", bytes(8))])
        hdr.append((b"INTV", pack(1)))
        return Rec(b"TES4", 0, 0x200 if self.n <= 0x1000 else 0, hdr).binary() + groups
