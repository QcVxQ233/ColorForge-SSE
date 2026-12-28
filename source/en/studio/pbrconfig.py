"""Resolve explicit PBRNifPatcher texture rules for empty DDS stubs, without running the patcher."""

from dataclasses import replace
from pathlib import PureWindowsPath as WPath
import json
from .files import key, safe_name, Problem
from .nif import normalize_tex
from .tex import rgba


class LinkedMaps:
    """Selectors are literal DDS names. All file access stays in the indexed Mod."""

    def __init__(self, assets, warn):
        self.assets = assets
        self.warn = warn
        self.rules = {}
        self.resolved = {}
        self.linked = set()
        self.cache = {}
        for rel, p in sorted(assets.files.items()):
            if not rel.startswith("pbrnifpatcher\\") or not rel.endswith(".json"):
                continue
            try:
                if p.stat().st_size > 2_000_000:
                    continue
                entries = json.loads(p.read_text(encoding="utf-8-sig"))
                if isinstance(entries, dict):
                    entries = [entries]
                if not isinstance(entries, list):
                    continue
                for row in entries:
                    if not isinstance(row, dict) or not isinstance(row.get("texture"), str):
                        continue
                    # Do not apply filters that require evaluating per-mesh runtime conditions.
                    if set(row) & {
                        "match_nif",
                        "nif",
                        "mesh",
                        "nif_filter",
                        "path_contains",
                        "filter",
                        "match_diffuse",
                        "delete",
                    }:
                        continue
                    name = WPath(normalize_tex(row["texture"]))
                    selector = name.stem if name.suffix.lower() == ".dds" else name.name
                    if not selector or not (row.get("rename") or row.get("slot1")):
                        continue
                    self.rules.setdefault(selector.casefold(), []).append(
                        (name.parent, p.stem.casefold(), row)
                    )
            except (OSError, ValueError, RecursionError):
                warn("Cannot read the PBR config. Skipped " + p.name)

    def stub(self, path):
        if path not in self.cache:
            clear = None
            if path and path.stat().st_size < 16384:
                try:
                    im = rgba(path)
                    if max(im.size) <= 64:
                        bounds = im.getextrema()
                        if all(hi == 0 for lo, hi in bounds):
                            clear = "transparent"
                        elif bounds == ((0, 0), (0, 0), (0, 0), (255, 255)):
                            clear = "black"
                except Problem:
                    pass
            self.cache[path] = clear
        return self.cache[path]

    def candidates(self, base):
        source = WPath(normalize_tex(base))
        # Prefer the rule file whose own name is identical to the source texture.
        ranked = {}
        for folder, filename, row in self.rules.get(source.stem.casefold(), []):
            if folder != WPath(".") and folder != source.parent:
                continue
            renamed = row.get("rename", "")
            if not isinstance(renamed, str) or (renamed and WPath(renamed).name != renamed):
                continue
            stem = renamed or source.stem
            if stem.casefold().endswith(".dds"):
                stem = stem[:-4]
            paths = []
            for field, suffix in [("slot1", ""), ("slot2", "_n"), ("slot6", "_rmaos")]:
                default = str(WPath("PBR") / source.parent / (stem + suffix + ".dds"))
                value = row.get(field, default)
                if not isinstance(value, str):
                    break
                try:
                    target = safe_name(normalize_tex(value)).replace("/", "\\")
                except Problem:
                    break
                if not target.lower().endswith(".dds") or not self.assets.texture(target):
                    break
                paths.append(target)
            if len(paths) != 3 or self.stub(self.assets.texture(paths[0])):
                continue
            rank = (folder == source.parent, filename == source.stem.casefold())
            ranked.setdefault(rank, {})[tuple(key(s) for s in paths)] = tuple(paths)
        if ranked:
            best = ranked[max(ranked)]
            if len(best) == 1:
                return next(iter(best.values()))

    def resolve(self, tx, sh):
        if not tx[0] or sh.protected:
            return tx
        orig = self.assets.texture(tx[0])
        stub = self.stub(orig) if orig else None
        if orig and (not stub or stub == "black" and WPath(tx[0]).stem.casefold() not in self.rules):
            return tx
        if not self.rules and not orig:
            return tx
        base = key(tx[0])
        if base not in self.resolved:
            self.resolved[base] = self.candidates(tx[0])
        maps = self.resolved[base]
        if maps and (sh.can_convert or sh.pbr):
            self.warn(
                "Using actual base, normal and RMAOS maps from PBRNifPatcher. New colors use separate shared meshes and require True PBR. Runtime switching, fuzz and displacement are not transferred."
            )
            result = (*maps, tx[3] if sh.shader == 2 else "", "", "", "", "")
            self.linked.add(result)
            return result
        if stub == "transparent":
            self.warn(
                "Could not resolve PBR maps for a placeholder texture. Kept the original shape: " + tx[0]
            )
            return ("", *tx[1:])
        return tx

    def view(self, sh, tx):
        if tx in self.linked and not sh.pbr:
            return replace(sh, linked_pbr=True)
        return sh
