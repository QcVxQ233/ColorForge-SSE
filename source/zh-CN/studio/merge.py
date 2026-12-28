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
            "合并仅适用于 ESP 或 ESL，其他来源请使用独立补丁。",
        )
        need(digest(data) == src.sha, "原插件在分析后已更改。请重新分析，再合并。")
        need(
            len(data) >= 24 and data[:4] == b"TES4" and not u(data, 8) & 0x40000,
            "不支持此 TES4 文件头，无法合并。",
        )
        self.flags = u(data, 8)
        self.end = 24 + u(data, 4)
        need(self.end <= len(data), "TES4 文件头被截断")
        self.hedr = None
        at = 24
        while at < self.end:
            need(at + 6 <= self.end, "TES4 子记录头不完整")
            k, size = struct.unpack_from("<4sH", data, at)
            at += 6
            if k == b"XXXX":
                need(size == 4 and at + 10 <= self.end, "TES4 扩展字段不完整")
                size, k = struct.unpack_from("<I4s", data, at)
                at += 10
            need(at + size <= self.end, "TES4 子记录越界")
            if k == b"HEDR":
                need(size == 12 and self.hedr is None, "TES4 计数信息重复或损坏")
                self.hedr = at
            at += size
        need(self.hedr is not None, "缺少 HEDR，不可合并")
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
        need(all(s.casefold() != src.name.casefold() for s in src.masters), "原插件存在自依赖，无法合并。")
        need(
            len(set(m.casefold() for m in src.masters)) == len(src.masters),
            "原插件的依赖列表重复，无法合并。",
        )

        def collect(start, end, depth):
            need(depth <= 32, "插件分组过深，无法合并。")
            pos = start
            while pos < end:
                if (len(self.records) + self.group_count) % 512 == 0:
                    check()
                need(pos + 24 <= end, "插件记录头不完整")
                kind, size, flags, fid = struct.unpack_from("<4sIII", data, pos)
                stop = pos + size + (0 if kind == b"GRUP" else 24)
                need(pos + 24 <= stop <= end, "插件记录长度错误")
                if kind == b"GRUP":
                    self.group_count += 1
                    if depth == 0:
                        name = data[pos + 8 : pos + 12]
                        need(fid == 0, "顶层不是标准类型组，无法合并。")
                        if name in TARGET:
                            need(
                                all(g.name != name for g in self.groups),
                                "同类装备记录分成多个顶层组，无法安全追加。",
                            )
                        self.groups.append(Group(name, pos, stop))
                    collect(pos + 24, stop, depth + 1)
                else:
                    need(depth > 0 and kind != b"TES4", "出现组外记录，无法合并。")
                    need(fid not in self.records, f"原插件存在重复编号 {fid:08X}，无法合并。")
                    need(fid >> 24 <= src.index, f"原插件记录 {fid:08X} 的主文件索引无效。")
                    self.records[fid] = kind
                    if flags & 0x20:
                        self.deleted.add(fid)
                    if fid >> 24 == src.index:
                        self.used.add(fid & 0xFFFFFF)
                pos = stop

        collect(self.end, len(data), 0)
        self.count = len(self.records) + self.group_count
        need(self.groups and self.records, "原插件没有可合并的记录组")
        if self.light:
            invalid = sum(idx > self.limit for idx in self.used)
            need(not invalid, f"原轻量插件已有 {invalid} 条本地记录超出 0xFFF，无法合并。请先核查原件。")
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
            reason="" if self.free else "原插件没有剩余的安全编号，请使用独立补丁。",
        )


class StringTable:
    """Extend a Skyrim STRINGS table without moving or recoding original strings."""

    def __init__(self, path):
        self.path = path
        self.target = "Strings/" + path.name
        raw = path.read_bytes()
        need(len(raw) >= 8, "本地化字符串表缺少文件头 " + path.name)
        n, size = struct.unpack_from("<II", raw)
        need(len(raw) == 8 + 8 * n + size, "本地化字符串表长度无效 " + path.name)
        self.index = raw[8 : 8 + 8 * n]
        self.values = raw[8 + 8 * n :]
        self.ids = {i: offset for i, offset in struct.iter_unpack("<II", self.index)}
        need(
            len(self.ids) == n
            and all(off < size for off in self.ids.values())
            and (not n or self.values.endswith(b"\0")),
            "本地化字符串表索引异常 " + path.name,
        )
        self.hash = digest(raw)

    def extend(self, added):
        need(not self.ids.keys() & added.keys(), "新字符串与已有本地化编号冲突")
        index = bytearray(self.index)
        values = bytearray(self.values)
        for i, t in added.items():
            index.extend(struct.pack("<II", i, len(values)))
            values.extend(z(t))
        return struct.pack("<II", len(index) // 8, len(values)) + bytes(index) + bytes(values)


def tables(assets, src):
    paths = sorted(path for _, path in language_tables(assets, src.name, "strings"))
    need(paths, "本地化插件缺少同名 STRINGS 字符串表。请补齐资源后合并，或使用独立补丁。")
    result = [StringTable(p) for p in paths]
    need(
        all(src.language_hashes.get(t.path) == t.hash for t in result),
        "本地化文件已变化，请重新分析。",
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
        return dict(available=False, remaining=None, reason="无法核对原插件：" + str(exc))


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
            need(self.src.light, "普通 ESP 已没有可分配的 FormID。请使用独立补丁。")
            idx = 0x1000 + len(self.assigned) - self.layout.free
            need(idx <= 0xFFFFFF, "合并记录过多。请减少方案。")
        fid = self.start | idx
        need(fid not in self.assigned and fid not in self.layout.records, "分配了重复 FormID")
        self.assigned.add(fid)
        return fid

    def add(self, r):
        need(r.fid in self.assigned and r.kind in TARGET and r.ed, "合并记录无效")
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
        need(self.string_id <= 0xFFFFFFFF, "本地化字符串编号不足")
        self.added[self.string_id] = r.full
        old = self.description[source_id]
        need(
            all(len(v) == 4 for v in old) and len(old) == sum(k == b"DESC" for k, _ in r.fs),
            "本地化描述引用无效，不能安全合并。",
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
            "原插件在分析后已变化，已停止合并。请重新分析。",
        )
        for name, h in self.src.override_masters.items():
            path = self.assets.files.get(key(name))
            need(path and digest(path.read_bytes()) == h, "服装主文件在分析后已变化，请重新分析。")
        for path, expected in self.src.language_hashes.items():
            need(path.is_file() and digest(path.read_bytes()) == expected, "本地化文件已变化，请重新分析。")

    def generate(self):
        layout = self.layout
        n = len(self.assigned)
        need(
            n <= layout.free,
            f"原插件可用 {layout.free} 个安全编号，本次合并需要 {n} 个，还差 {n - layout.free} 个。请减少配色或部件，或改用独立补丁。原插件及 ESL 标记保持不变。",
        )
        need(n == sum(len(g) for g in self.groups.values()), "合并记录未完整写入")
        self.check_input()
        self.remaining = layout.free - n
        self.next_id = next(self.alloc, layout.limit + 1)
        payloads = {
            k: b"".join(items[fid].binary() for fid in sorted(items))
            for k, items in self.groups.items()
            if items
        }
        self.new_groups = set(payloads) - {g.name for g in layout.groups}
        need(self.new_groups <= {b"TXST"}, "缺少原始 ARMO 或 ARMA 记录组，无法追加。")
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
        need(not pending, "未找到可插入的 TXST 位置")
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
            "合并插件头或标记与原件不符",
        )
        need(
            out.count == out.stated_count == base.count + len(self.new_groups) + len(self.assigned)
            and out.next == self.next_id,
            "合并插件记录数或下一编号不匹配",
        )
        need(
            out.records.keys() == base.records.keys() | self.assigned
            and not base.records.keys() & self.assigned,
            "合并插件出现原编号丢失或重复",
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
            need(start >= g.start + 24 and data[start : g.stop] == added, "新增记录回读不一致")
            if g.name in self.new_groups:
                need(start == g.start + 24, "新增分组内容异常")
                continue
            old = next(original, None)
            need(
                old and old.name == g.name and old.stop - old.start == start - g.start,
                "原插件分组结构发生变化",
            )
            pieces.extend((data[g.start : g.start + 4], pack(start - g.start), data[g.start + 8 : start]))
        need(
            next(original, None) is None and digest(b"".join(pieces)) == src.sha,
            "还原原插件后的 SHA-256 不符，已阻止发布。",
        )
        for table in self.strings:
            need(zipped.read(table.target) == table.extend(self.added), "本地化字符串表回读不一致")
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
