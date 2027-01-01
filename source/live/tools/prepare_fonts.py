"""Optional rebuild of the two bundled OFL font subsets using fontTools."""
import sys
from pathlib import Path
from fontTools import subset
from fontTools.ttLib import TTFont

directory = Path(sys.argv[1])
out = Path(__file__).resolve().parents[1] / "assets/SKSE/Plugins/ColorForgeLive"
latin = set(range(32, 256)) | set(range(0x2000, 0x2070)) | {0x2190, 0x2192, 0x25cf, 0x2212}
zh = {ord(c) for c in map(chr, range(0x4e00, 0xa000)) if c.encode("gb2312", errors="ignore")}
zh.update(range(0x3000, 0x3040))
zh.update(range(0xff01, 0xff60))
for weight, name in [("Regular", "UI"), ("Bold", "Heading")]:
    font = TTFont(directory / f"NotoSansCJK-{weight}.ttc", fontNumber=2, recalcTimestamp=False)
    options = subset.Options()
    options.layout_features = []
    options.hinting = False
    sub = subset.Subsetter(options=options)
    sub.populate(unicodes=(latin | zh) if weight == "Regular" else latin)
    sub.subset(font)
    family = "ColorForge " + name
    ps = family.replace(" ", "") + "-" + weight
    for n in list(font["name"].names):
        label = {1:family, 2:weight, 3:ps, 4:family+" "+weight, 6:ps}.get(n.nameID)
        if label:
            font["name"].setName(label, n.nameID, n.platformID, n.platEncID, n.langID)
    font["CFF "].cff.fontNames = [ps]
    font.save(out / f"{name}.otf")
