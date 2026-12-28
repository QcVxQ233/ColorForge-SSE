"""Create an overlay with the original filename. The source plugin is never opened for writing."""

from dataclasses import dataclass
from pathlib import Path
import struct
from .files import Problem, need, digest, key, local
from .tes import Writer, walk, pack, u, z, language_tables

TARGET = (b"TXST", b"ARMO", b"ARMA")
BEFORE_TXST = {b"GMST", b"KYWD", b"LCRT", b"AACT"}


@dataclass(frozen=True)
class Group:
    name: bytes
    start: int
    stop: int


class Layout:
    """Index all record headers, even deleted records and unknown subgroups.

    Reading only equipment would miss FormIDs already owned by other record types.
    Unknown records and their compressed payloads stay opaque.
    """

    def __init__(self, data, src, check=lambda: None):
        need(
            Path(src.name).suffix.casefold() in (".esp", ".esl"),
            "Only ESP and ESL files can be merged. Use a separate patch for this plugin.",
        )
        need(
            digest(data) == src.sha,
            "The original plugin changed after analysis. Scan it again before merging.",
        )
        need(
            len(data) >= 24 and data[:4] == b"TES4" and not u(data, 8) & 0x40000,
            "Unsupported TES4 header. Cannot merge.",
        )
        self.flags = u(data, 8)
        self.end = 24 + u(data, 4)
        need(self.end <= len(data), "Truncated TES4 header")
        self.hedr = None
        at = 24
        while at < self.end:
            need(at + 6 <= self.end, "Incomplete TES4 subrecord header")
            k, size = struct.unpack_from("<4sH", data, at)
            at += 6
            if k == b"XXXX":
                need(size == 4 and at + 10 <= self.end, "Incomplete TES4 extended field")
                size, k = struct.unpack_from("<I4s", data, at)
                at += 10
            need(at + size <= self.end, "TES4 subrecord out of bounds")
            if k == b"HEDR":
                need(size == 12 and self.hedr is None, "Duplicate or damaged TES4 record counters")
                self.hedr = at
            at += size
        need(self.hedr is not None, "Missing HEDR. Cannot merge.")
        self.version, self.stated_count, self.next = struct.unpack_from("<fII", data, self.hedr)
        self.groups = []
        self.group_count = 0
        self.records = {}
        self.deleted = set()
        self.used = set()
        self.light = src.light
        self.limit = 0xFFF if self.light else 0xFFFFFF
        self.index = src.index
        self.localized = bool(self.flags & 0x80)
        need(
            all(s.casefold() != src.name.casefold() for s in src.masters),
            "Cannot merge a plugin that lists itself as a master.",
        )
        need(
            len(set(m.casefold() for m in src.masters)) == len(src.masters),
            "Cannot merge a plugin with duplicate masters.",
        )

        def collect(start, end, depth):
            need(depth <= 32, "Plugin group nesting is too deep to merge.")
            pos = start
            while pos < end:
                if (len(self.records) + self.group_count) % 512 == 0:
                    check()
                need(pos + 24 <= end, "Incomplete plugin record header")
                kind, size, flags, fid = struct.unpack_from("<4sIII", data, pos)
                stop = pos + size + (0 if kind == b"GRUP" else 24)
                need(pos + 24 <= stop <= end, "Incorrect plugin record length")
                if kind == b"GRUP":
                    self.group_count += 1
                    if depth == 0:
                        name = data[pos + 8 : pos + 12]
                        need(fid == 0, "Nonstandard top-level group. Cannot merge.")
                        if name in TARGET:
                            need(
                                all(g.name != name for g in self.groups),
                                "Cannot safely append records split across multiple top-level groups of the same type.",
                            )
                        self.groups.append(Group(name, pos, stop))
                    collect(pos + 24, stop, depth + 1)
                else:
                    need(depth > 0 and kind != b"TES4", "A record was found outside a group. Cannot merge.")
                    need(
                        fid not in self.records,
                        f"The source plugin contains duplicate ID {fid:08X}. Cannot merge.",
                    )
                    need(fid >> 24 <= src.index, f"Original record {fid:08X} has an invalid master index.")
                    self.records[fid] = kind
                    if flags & 0x20:
                        self.deleted.add(fid)
                    if fid >> 24 == src.index:
                        self.used.add(fid & 0xFFFFFF)
                pos = stop

        collect(self.end, len(data), 0)
        self.count = len(self.records) + self.group_count
        need(self.groups and self.records, "The original plugin has no groups to merge")
        if self.light:
            invalid = sum(idx > self.limit for idx in self.used)
            need(
                not invalid,
                f"The source light plugin already has {invalid} local records above 0xFFF. Check the source in xEdit before merging.",
            )
        self.free = self.limit - 0x800 + 1 - sum(0x800 <= v <= self.limit for v in self.used)
        # Prefer a valid high-water mark. Some published light files still contain
        # an old non-light HEDR pointer. Reuse only genuinely vacant IDs when needed.
        self.start = max(0x800, max(self.used, default=0) + 1, self.next if self.next <= self.limit else 0)
        if self.start > self.limit:
            self.start = 0x800

    def ids(self):
        for start, stop in ((self.start, self.limit + 1), (0x800, self.start)):
            for i in range(start, stop):
                if i not in self.used:
                    yield i

    def summary(self):
        return dict(
            available=bool(self.free),
            remaining=self.free,
            originalRecords=len(self.records),
            originalGroups=self.group_count,
            deletedRecords=len(self.deleted),
            localized=self.localized,
            minimum=0x800,
            maximum=self.limit,
            reason="" if self.free else "No safe IDs remain in the original plugin. Use a separate patch.",
        )


class StringTable:
    """Extend a Skyrim STRINGS table without moving or recoding original strings."""

    def __init__(self, path):
        self.path = path
        self.target = "Strings/" + path.name
        raw = path.read_bytes()
        need(len(raw) >= 8, "Missing localized string table header: " + path.name)
        n, size = struct.unpack_from("<II", raw)
        need(len(raw) == 8 + 8 * n + size, "Invalid string table length: " + path.name)
        self.index = raw[8 : 8 + 8 * n]
        self.values = raw[8 + 8 * n :]
        self.ids = {i: offset for i, offset in struct.iter_unpack("<II", self.index)}
        need(
            len(self.ids) == n
            and all(off < size for off in self.ids.values())
            and (not n or self.values.endswith(b"\0")),
            "Invalid string table index: " + path.name,
        )
        self.hash = digest(raw)

    def extend(self, added):
        need(not self.ids.keys() & added.keys(), "New string ID collides with an existing localized ID")
        index = bytearray(self.index)
        values = bytearray(self.values)
        for i, t in added.items():
            index.extend(struct.pack("<II", i, len(values)))
            values.extend(z(t))
        return struct.pack("<II", len(index) // 8, len(values)) + bytes(index) + bytes(values)


def tables(assets, src):
    paths = sorted(path for _, path in language_tables(assets, src.name, "strings"))
    need(paths, "A matching STRINGS table is missing. Supply the files or choose a separate patch.")
    result = [StringTable(p) for p in paths]
    need(
        all(src.language_hashes.get(t.path) == t.hash for t in result),
        "Localization files changed. Scan again.",
    )
    return result


def describe(assets, src, check=lambda: None):
    try:
        layout = Layout(assets.plugin.read_bytes(), src, check)
        summary = layout.summary()
        if layout.localized:
            summary["strings"] = [t.target for t in tables(assets, src)]
        return summary
    except Problem as exc:
        from .files import Cancelled

        if isinstance(exc, Cancelled):
            raise
        return dict(available=False, remaining=None, reason=str(exc))
    except (OSError, struct.error) as exc:
        return dict(available=False, remaining=None, reason="Cannot verify the source plugin: " + str(exc))


class MergeWriter(Writer):
    """Assign every new link in the original namespace, before producing the file."""

    def __init__(self, assets, src, tag, check=lambda: None):
        super().__init__(src, tag)
        self.assets = assets
        self.raw = assets.plugin.read_bytes()
        self.layout = Layout(self.raw, src, check)
        self.masters = list(src.masters)
        self.start = src.index << 24
        self.check = check
        self.alloc = self.layout.ids()
        self.assigned = set()
        self.names = {r.ed.casefold() for r in src.recs.values() if r.ed}
        self.strings = tables(assets, src) if self.layout.localized else []
        self.added = {}
        self.description = {}
        if self.strings:
            self.string_id = max((max(t.ids, default=0) for t in self.strings), default=0)
            for r in walk(self.raw):
                if r.kind == b"ARMO":
                    self.description[r.fid] = [v for k, v in r.fs if k == b"DESC"]
        self.new_groups = set()
        self.stats = {}

    def new(self):
        idx = next(self.alloc, None)
        if idx is None:
            # Light overflow is counted, never serialized. The error can then
            # give the exact shortfall after TXST deduplication across all looks.
            need(self.src.light, "No FormIDs left in the original ESP. Use a separate patch.")
            idx = 0x1000 + len(self.assigned) - self.layout.free
            need(idx <= 0xFFFFFF, "Too many records to merge. Select fewer colors.")
        fid = self.start | idx
        need(fid not in self.assigned and fid not in self.layout.records, "Duplicate FormID allocated")
        self.assigned.add(fid)
        return fid

    def add(self, r):
        need(r.fid in self.assigned and r.kind in TARGET and r.ed, "Invalid merge record")
        name = r.ed
        j = 1
        while name.casefold() in self.names:
            name = r.ed + "_" + str(j)
            j += 1
        if name != r.ed:
            r.fs = [(k, z(name) if k == b"EDID" else b) for k, b in r.fs]
        self.names.add(name.casefold())
        super().add(r)

    def armor_text(self, r, source_id):
        if not self.strings:
            return
        self.string_id += 1
        need(self.string_id <= 0xFFFFFFFF, "No localized string IDs left")
        self.added[self.string_id] = r.full
        old = self.description[source_id]
        need(
            all(len(v) == 4 for v in old) and len(old) == sum(k == b"DESC" for k, _ in r.fs),
            "Invalid localized description reference. Cannot merge safely.",
        )
        descriptions = iter(old)
        r.fs = [
            (k, pack(self.string_id) if k == b"FULL" else next(descriptions) if k == b"DESC" else b)
            for k, b in r.fs
        ]

    def can_reference(self, fid, kind):
        return fid >> 24 < len(self.masters) or (
            self.layout.records.get(fid) == kind and fid not in self.layout.deleted
        )

    def check_input(self):
        need(
            digest(self.assets.plugin.read_bytes()) == self.src.sha,
            "Merge stopped because the original plugin changed. Scan again.",
        )
        for name, h in self.src.override_masters.items():
            path = self.assets.files.get(key(name))
            need(
                path and digest(path.read_bytes()) == h,
                "The outfit master changed after analysis. Scan again.",
            )
        for path, expected in self.src.language_hashes.items():
            need(
                path.is_file() and digest(path.read_bytes()) == expected,
                "Localization files changed. Scan again.",
            )

    def generate(self):
        layout = self.layout
        n = len(self.assigned)
        need(
            n <= layout.free,
            f"The original plugin has {layout.free} free IDs. The merge requires {n}. Shortfall: {n - layout.free}. Choose fewer colors or parts, or export a separate patch. The plugin and ESL flag are unchanged.",
        )
        need(n == sum(len(g) for g in self.groups.values()), "Some merge records were not written")
        self.check_input()
        self.remaining = layout.free - n
        self.next_id = next(self.alloc, layout.limit + 1)
        payloads = {
            k: b"".join(items[fid].binary() for fid in sorted(items))
            for k, items in self.groups.items()
            if items
        }
        self.new_groups = set(payloads) - {g.name for g in layout.groups}
        need(self.new_groups <= {b"TXST"}, "No original ARMO or ARMA group available for appending")
        raw = self.raw
        header = bytearray(raw[: layout.end])
        struct.pack_into(
            "<II", header, layout.hedr + 4, layout.count + n + len(self.new_groups), self.next_id
        )
        result = [bytes(header)]
        pending = bool(self.new_groups)
        for g in layout.groups:
            self.check()
            if pending and g.name not in BEFORE_TXST:
                b = payloads[b"TXST"]
                result.append(b"GRUP" + pack(24 + len(b)) + b"TXST" + bytes(12) + b)
                pending = False
            if g.name in payloads:
                b = payloads[g.name]
                result.extend((b"GRUP" + pack(g.stop - g.start + len(b)), raw[g.start + 8 : g.stop], b))
            else:
                result.append(raw[g.start : g.stop])
        need(not pending, "Cannot find a valid insertion point for TXST")
        return b"".join(result)

    def write_tables(self, dest):
        for table in self.strings:
            self.check()
            p = local(dest, table.target)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(table.extend(self.added))

    def verify(self, data, zipped):
        """Validate the archive. Restore only header counters and group sizes to
        recover and hash the complete original byte stream without the additions."""
        src = self.src
        self.check_input()
        from copy import copy

        merged = copy(src)
        merged.sha = digest(data)
        out = Layout(data, merged, self.check)
        base = self.layout
        need(
            out.flags == base.flags and out.hedr == base.hedr and out.end == base.end,
            "Merged header or flags differ from the source",
        )
        need(
            out.count == out.stated_count == base.count + len(self.new_groups) + len(self.assigned)
            and out.next == self.next_id,
            "Incorrect record count or next ID in the merged plugin",
        )
        need(
            out.records.keys() == base.records.keys() | self.assigned
            and not base.records.keys() & self.assigned,
            "Original ID missing or duplicated in the merged plugin",
        )
        head = bytearray(data[: out.end])
        head[base.hedr + 4 : base.hedr + 12] = self.raw[base.hedr + 4 : base.hedr + 12]
        pieces = [bytes(head)]
        original = iter(base.groups)
        for g in out.groups:
            self.check()
            new = self.groups.get(g.name, {})
            added = b"".join(new[fid].binary() for fid in sorted(new))
            start = g.stop - len(added)
            need(start >= g.start + 24 and data[start : g.stop] == added, "New record verification failed")
            if g.name in self.new_groups:
                need(start == g.start + 24, "Unexpected contents in the new group")
                continue
            old = next(original, None)
            need(
                old and old.name == g.name and old.stop - old.start == start - g.start,
                "Original group structure changed",
            )
            pieces.extend((data[g.start : g.start + 4], pack(start - g.start), data[g.start + 8 : start]))
        need(
            next(original, None) is None and digest(b"".join(pieces)) == src.sha,
            "Export stopped because the restored source failed SHA-256 verification.",
        )
        for table in self.strings:
            need(
                zipped.read(table.target) == table.extend(self.added),
                "Localized string table verification failed",
            )
        self.stats = {
            **base.summary(),
            "sourceSHA256": src.sha,
            "mergedSHA256": merged.sha,
            "addedRecords": len(self.assigned),
            "addedGroups": len(self.new_groups),
            "remaining": self.remaining,
            "availableBefore": base.free,
            "originalBytesVerified": True,
            "originalFlags": base.flags,
            "nextObjectID": out.next,
            "strings": [t.target for t in self.strings],
        }
        self.stats.pop("reason", None)
        self.stats.pop("available", None)
