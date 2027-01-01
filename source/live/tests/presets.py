"""Check live preset values against both shipped Python editions without importing Qt."""
import ast
import re
from pathlib import Path

root = Path(__file__).resolve().parents[1]
source = (root / "src/style.cpp").read_text("utf8").split("presets{{")[1].split("}};")[0]
rows = [ast.literal_eval(re.sub(r"(?<=\d)f\b", "", line.strip()[1:-2])) for line in source.splitlines() if line.strip()]
assert len(rows) == 16
for lang, column in [("en", 1), ("zh-CN", 2)]:
    tree = ast.parse((root.parent / lang / "studio/looks.py").read_text("utf8"))
    table = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                 and getattr(n.targets[0], "id", "") == "PRESETS")
    for (key, (label, rough, metal, spec, grain, tint)), row in zip(table.items(), rows, strict=True):
        assert (key, label) == (row[0], row[column]), row
        assert row[3:7] == tuple(x if x is not None else -1 for x in (rough, metal, spec, grain)), row
        assert row[7] == (int(tint[1:], 16) if tint else 0), row
print("16 presets match both desktop editions")
