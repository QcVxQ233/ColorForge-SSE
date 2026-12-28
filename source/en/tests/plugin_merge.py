"""No game files required. Exercise merging in a temporary folder only."""

from pathlib import Path
import sys, struct, tempfile, zlib, zipfile, shutil

app = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(app), str(app / "deps")]
from studio.tes import Source, Rec, walk, pack, z, clone, u
from studio.files import Assets, Problem, Cancelled, digest
from studio.merge import MergeWriter, Layout, describe
from studio import api


def reject(fn, part=""):
    try:
        fn()
    except Problem as exc:
        assert part in str(exc), (part, str(exc))
        return
    raise AssertionError("Unsafe merge accepted")


def group(k, content, typ=0):
    return b"GRUP" + pack(len(content) + 24) + k + pack(typ) + bytes.fromhex("23450100abcd0000") + content


def fixture(flags=0x200, next_id=0x808, occupied=(), localized=False, two_groups=False):
    def rec(k, i, data=(), flags=0):
        return Rec(k, i, flags, [(b"EDID", z(k.decode() + str(i))), *data]).binary()

    master = "Skyrim.esm"
    desc = [(b"FULL", pack(11)), (b"DESC", pack(30))] if localized else [(b"FULL", z("黑钢铠甲"))]
    item = rec(b"ARMO", 0x01000800, [(b"MODL", pack(0x01000801)), *desc, (b"VMAD", b"old bytes")])
    b = item[24:]
    encoded = pack(len(b)) + zlib.compress(b)
    compressed = item[:4] + pack(len(encoded)) + pack(0x40000) + item[12:24] + encoded
    additions = b"".join(rec(b"MISC", 0x01000000 | i) for i in occupied)
    unknown = rec(b"REFR", 0x01000803, [(b"DATA", b"original payload")], flags=0x20)
    top = group(b"KYWD", rec(b"KYWD", 0x1234)) + group(b"ARMO", compressed)
    top += group(b"MISC", additions) + group(b"CELL", group(pack(0x00000230), unknown, 6))
    top += group(b"ARMA", rec(b"ARMA", 0x01000801))
    if two_groups:
        top += group(b"ARMA", b"")
    head = Rec(
        b"TES4",
        0,
        flags | 0x80 if localized else flags,
        [
            (b"HEDR", struct.pack("<fII", 1.7, 10 + len(occupied), next_id)),
            (b"CNAM", z("keep author")),
            (b"MAST", z(master)),
            (b"DATA", bytes(8)),
            (b"ONAM", pack(0x1234)),
            (b"SNAM", z("x" * 66000)),
        ],
    )
    return head.binary() + top


def dataset(folder, raw, ext=".esp", name="Test"):
    target = folder / (name + ext)
    target.write_bytes(raw)
    assets = Assets(target, folder, lambda s: None, lambda: None)
    return assets, Source(assets)


def add(writer, n):
    for j in range(n):
        fid = writer.new()
        writer.add(Rec(b"TXST", fid, 0, [(b"EDID", z("material" + str(j))), (b"TX00", z("fabric.dds"))]))


def basic(root):
    for ext, flags in [(".esp", 0), (".esp", 0x200), (".esl", 0x201), (".esl", 1), (".esp", 1)]:
        raw = fixture(flags, 0x809, (0x802, 0x808))
        a, src = dataset(root, raw, ext)
        w = MergeWriter(a, src, "Demo")
        assert w.masters == ["Skyrim.esm"] and w.layout.deleted == {0x01000803}
        assert w.can_reference(0x01000801, b"ARMA") and not w.can_reference(0x01000803, b"REFR")
        assert not w.can_reference(0x01000801, b"TXST") and w.can_reference(0x124, b"ARMA")
        add(w, 3)
        result = w.generate()
        w.verify(result, None)
        assert w.stats["sourceSHA256"] == digest(raw) == digest(a.plugin.read_bytes())
        assert w.stats["originalBytesVerified"] and w.stats["addedGroups"] == 1
        assert sorted(w.assigned) == [0x01000809, 0x0100080A, 0x0100080B]
        assert result.index(b"KYWD") < result.index(b"TXST") < result.index(b"ARMO")
        assert next(walk(result)).flags == flags
        assert next(r for r in walk(result) if r.kind == b"ARMO").fs == src.items[0].fs
        reject(lambda: w.verify(result.replace(b"original payload", b"tampered payload"), None))
        reject(lambda: w.verify(result.replace(b"keep author", b"new! author"), None))
        reject(lambda: w.verify(result.replace(b"fabric.dds", b"broken.dds"), None))
        reject(lambda: w.verify(result[:-1], None))
        a.plugin.write_bytes(raw + b"x")
        reject(w.check_input, "changed")
        a.plugin.write_bytes(raw)
    print("ESP, master-flagged ESP, ESPFE, native ESL, compressed records, groups and restoration OK")


def boundary(root):
    # 800 and 801 are the armor and addon, 803 is a deleted reference in a child group.
    used = [i for i in range(0x804, 0x1000) if i not in {0x809, 0xFFF}]
    a, src = dataset(root, fixture(next_id=0xFFF, occupied=used))
    assert describe(a, src)["remaining"] == 3
    w = MergeWriter(a, src, "Demo")
    add(w, 3)
    assert w.assigned == {0x01000FFF, 0x01000802, 0x01000809}
    b = w.generate()
    w.verify(b, None)
    assert w.stats["remaining"] == 0 and w.next_id == 0x1000 and w.layout.deleted.isdisjoint(w.assigned)
    w = MergeWriter(a, src, "Demo")
    add(w, 5)
    reject(w.generate, "Shortfall: 2")
    a, src = dataset(root, fixture(next_id=0x5421, occupied=used + [0xFFF, 0x802, 0x809]))
    assert not describe(a, src)["available"]
    reject(lambda: Layout(a.plugin.read_bytes()[:-2], src))
    for bad, why in [
        (fixture(occupied=[0x1000]), "above"),
        (fixture(occupied=[0x800]), "duplicate"),
        (fixture(two_groups=True), "multiple"),
    ]:
        a, src = dataset(root, bad)
        assert not describe(a, src)["available"]
        reject(lambda: MergeWriter(a, src, "Demo"), why)
    a, src = dataset(root, fixture(1), ".esm")
    assert not describe(a, src)["available"]
    reject(lambda: MergeWriter(a, src, "Demo"), "ESP and ESL")
    a, src = dataset(root, fixture(0, 0x2100, occupied=[0x2201]))
    w = MergeWriter(a, src, "Demo")
    add(w, 2)
    assert min(w.assigned) == 0x01002202
    w.verify(w.generate(), None)
    assert not w.layout.light
    a, src = dataset(root, fixture())

    def cancel():
        raise Cancelled("testing")

    try:
        describe(a, src, cancel)
    except Cancelled:
        pass
    else:
        raise AssertionError("Intake cancellation swallowed")
    print("Occupied and deleted IDs, fragmented capacity, full ESP and invalid source refusal OK")


def localized(root):
    raw = fixture(localized=True)
    a, src = dataset(root, raw, name="Local")
    assert not describe(a, src)["available"]
    reject(lambda: MergeWriter(a, src, "Demo"), "STRINGS")
    lang = root / "Strings"
    lang.mkdir()
    for name, i, text in [
        ("English.strings", 11, "Coat"),
        ("schinese.strings", 11, "大衣"),
        ("schinese.dlstrings", 30, "说明"),
    ]:
        data = z(text)
        if "dlstrings" in name:
            data = pack(len(data)) + data
        (lang / ("Local_" + name)).write_bytes(pack(1) + pack(len(data)) + pack(i) + pack(0) + data)
    before = {p.name: digest(p.read_bytes()) for p in lang.iterdir()}
    a, src = dataset(root, raw, name="Local")
    assert src.items[0].full == "Coat"
    w = MergeWriter(a, src, "Demo")
    copied = clone(src.items[0], w.new(), src.items[0].ed, name="大衣（天青）")
    w.armor_text(copied, src.items[0].fid)
    w.add(copied)
    assert copied.ed != src.items[0].ed
    assert u(copied.d[b"DESC"]) == 30 and u(copied.d[b"FULL"]) == 12
    result = w.generate()
    out = root / "out"
    out.mkdir()
    target = out / "Local.esp"
    target.write_bytes(result)
    w.write_tables(out)
    with zipfile.ZipFile(root / "copied.zip", "w") as zfile:
        for p in out.rglob("*"):
            if p.is_file():
                zfile.write(p, p.relative_to(out).as_posix())
    with zipfile.ZipFile(root / "copied.zip") as zfile:
        w.verify(result, zfile)
    assert len(w.stats["strings"]) == 2 and w.stats["addedGroups"] == 0
    assert all(digest((lang / name).read_bytes()) == sha for name, sha in before.items())
    shutil.copyfile(lang / "Local_schinese.dlstrings", out / "Strings" / "Local_schinese.dlstrings")
    x = Source(Assets(target, out, lambda s: None, lambda: None))
    assert [r.full for r in x.items] == ["Coat", "大衣（天青）"] and all(
        r.get(b"DESC") == "说明" for r in x.items
    )
    assert (out / "Strings" / "Local_English.strings").read_bytes().endswith(z("Coat") + z("大衣（天青）"))
    (lang / "Local_English.strings").write_bytes(b"incomplete")
    reject(w.check_input, "Localization")
    print("Localized titles, per-language tables, description references and EDID collisions OK")


def table_scope(root):
    mod = root / "MixedPlugins"
    tab = mod / "Strings"
    tab.mkdir(parents=True)
    for name in ("Gear", "Gear_Coat", "Gear_DLC"):
        (mod / (name + ".esp")).write_bytes(fixture(localized=True))

    def write(name, text, i=11):
        data = z(text)
        if name.lower().endswith(".dlstrings"):
            data = pack(len(data)) + data
        table = tab / name
        table.write_bytes(pack(1) + pack(len(data)) + pack(i) + pack(0) + data)
        return table

    def load(name):
        assets = Assets(mod / (name + ".esp"), root, lambda _: None, lambda: None)
        return assets, Source(assets)

    other = write("Gear_Coat_SChinese.strings", "外套")
    write("Gear_DLC_EN.strings", "Wrong plugin")
    write("Gear_Coat_SChinese.dlstrings", "其他描述", 30)
    a, src = load("Gear")
    assert not describe(a, src)["available"]
    assert src.items[0].full != "外套"
    eng = write("Gear_English.strings", "Armor")
    write("Gear_French.strings", "Armure")
    write("Gear_English.dlstrings", "Description", 30)
    a, src = load("Gear")
    assert src.items[0].full == "Armor" and src.items[0].get(b"DESC") == "Description"
    assert set(describe(a, src)["strings"]) == {
        "Strings/Gear_English.strings",
        "Strings/Gear_French.strings",
    }
    before = eng.read_bytes()
    write(eng.name, "Revised")
    reject(lambda: MergeWriter(a, src, "Example"), "Localization")
    eng.write_bytes(before)
    w = MergeWriter(a, src, "Example")
    write(other.name, "新外套")
    w.check_input()
    write("Gear_English.dlstrings", "Updated", 30)
    reject(w.check_input, "Localization")
    a, src = load("Gear_Coat")
    assert src.items[0].full == "新外套" and src.items[0].get(b"DESC") == "其他描述"
    assert describe(a, src)["strings"] == ["Strings/Gear_Coat_SChinese.strings"]
    write("Gear_zh_CN.strings", "盔甲")
    a, src = load("Gear")
    assert src.items[0].full == "Armor" and len(describe(a, src)["strings"]) == 3
    assert src.items[0].get(b"DESC") == "Updated"
    write("Gear_English.strings", "Unrelated ID", 12)
    write("Gear_English.dlstrings", "Unrelated text", 31)
    write("Gear_zh_CN.dlstrings", "精钢", 30)
    a, src = load("Gear")
    assert src.items[0].full == "盔甲" and src.items[0].get(b"DESC") == "精钢"
    w = MergeWriter(a, src, "Fallback")
    write("Gear_zh_CN.dlstrings", "已更新", 30)
    reject(w.check_input, "Localization")
    write("Gear_en_GB.strings", "Armour")
    a, src = load("Gear")
    assert src.items[0].full == "Armour" and src.items[0].get(b"DESC") == "已更新"
    write("Gear_English.strings", "Armor")
    a, src = load("Gear")
    assert src.items[0].full == "Armor"
    print("Sibling plugin language isolation, locale suffixes and input changes OK")


def main():
    with tempfile.TemporaryDirectory(prefix="CF_MergeRegression_") as temp:
        root = Path(temp)
        basic(root)
        boundary(root)
        localized(root)
        table_scope(root)
        for props in [
            {"plugin_mode": "merge", "bs_only": True},
            {"plugin_mode": "direct"},
            {"plugin_mode": True},
        ]:
            reject(lambda: api.execute({"action": "build", "mod": "test", "output": "out", **props}))
        api.check_args("build", {"mod": "test", "output": "out", "plugin_mode": "merge"})
        assert api.schema("build")["properties"]["plugin_mode"]["enum"] == ["patch", "merge"]
    assert not root.exists()
    print("MERGE_REGRESSION_OK")


if __name__ == "__main__":
    main()
