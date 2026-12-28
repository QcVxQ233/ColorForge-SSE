"""Match by UV support, vertex counts and names. No outfit-specific tables."""

from dataclasses import dataclass
import re
from collections import defaultdict
import numpy as np
from .scene import short_name, tag, yflip, layout_name


def cells(uv, scale):
    if not len(uv):
        return np.empty(0, "i8")
    if scale == 0:
        return np.unique(np.ascontiguousarray(uv, dtype="<f2").view("<u4").ravel()).astype("i8")
    a = np.floor(uv * scale + 0.5).astype("i8")
    return np.unique(a[:, 0] * 100000000 + a[:, 1])


def code(name):
    s = short_name(re.sub(r"([_\- ]\d{1,3})(?:_(?:Opaque|Sheer|Alpha|Part[0-9]+))?$", "", name))
    return s


def sim(a, b):
    if not a or not b:
        return 0
    if a == b:
        return 1
    if min(len(a), len(b)) >= 3 and (a.endswith(b) or b.endswith(a)):
        return 0.95
    if min(len(a), len(b)) >= 4 and (b in a or a in b):
        return 0.72
    return 0


@dataclass
class Choice:
    ix: int = -1
    score: float = 0
    flip: bool = False
    why: str = "Unmatched"
    auto: bool = False
    manual: bool = False

    @property
    def accepted(self):
        return self.ix >= 0 and (self.manual or self.auto)

    def as_dict(self):
        return dict(
            index=self.ix,
            score=round(self.score, 3),
            flip=self.flip,
            reason=self.why,
            auto=self.auto,
            manual=self.manual,
        )


class Atlas:
    def __init__(self, prims):
        self.prims = prims
        self.lookup = []
        for scale in [0, 256]:
            keys = []
            ids = []
            sizes = []
            for i, p in enumerate(prims):
                c = cells(p.uv, scale)
                sizes.append(len(c))
                ids.append(np.full(len(c), i, "i4"))
                keys.append(c)
            a = np.concatenate(keys)
            b = np.concatenate(ids)
            # Direct lookup of all primitives sharing a UV cell via sorted postings.
            ix = a.argsort()
            self.lookup.append((scale, a[ix], b[ix], np.array(sizes)))

    def compare(self, uv):
        out = np.zeros(len(self.prims))
        for scale, keys, ids, sizes in self.lookup:
            a = cells(uv, scale)
            if not len(a) or not len(keys):
                continue
            lo = np.searchsorted(keys, a)
            hi = np.searchsorted(keys, a, "right")
            ns = hi - lo
            total = int(ns.sum())
            if not total:
                continue
            offsets = lo - np.cumsum(ns) + ns
            which = np.arange(total) + np.repeat(offsets, ns)
            cnt = np.bincount(ids[which], minlength=len(sizes))
            ratio = cnt / len(a)
            symmetric = 2 * cnt / np.maximum(1, sizes + len(a))
            reverse = cnt / np.maximum(1, sizes)
            value = np.maximum(symmetric, np.maximum(ratio * 0.90, reverse * 0.74))
            if scale:
                value *= 0.91
            out = np.maximum(out, value)
        return out

    def pick(self, shape):
        a = self.compare(shape.uv)
        b = self.compare(yflip(shape.uv)) if len(shape.uv) else a
        uv = np.maximum(a, b)
        size = len(shape.uv) or len(shape.verts)
        counts = np.array([p.vertexcount for p in self.prims])
        ratios = np.minimum(counts, size) / np.maximum(1, np.maximum(counts, size))
        nm = code(shape.name)
        tex = tag(re.split(r"\\", shape.textures[0])[-1].split(".")[0])
        names = np.array(
            [
                max(
                    sim(nm, code(layout_name(p.name))),
                    sim(nm, code(p.mesh)),
                    0.86 * sim(nm, code(layout_name(p.material.name))),
                    0.70 * sim(tex, tag(layout_name(p.material.name))),
                )
                for p in self.prims
            ]
        )
        # Some ports encode a material index in every target texture and shape.
        marker = re.search(r"(?:^|[\\_])m(\d{1,3})(?:[_\.]|$)", shape.textures[0], re.I)
        hinted = np.array([int(bool(marker and int(marker[1]) == p.material.index)) for p in self.prims])
        value = uv * 0.78 + names * 0.115 + ratios * 0.08 + hinted * 0.025
        choices = value.argsort()[::-1]
        best = int(choices[0])
        p = self.prims[best]
        other = max(
            (value[x] for x in choices[1:] if self.prims[x].material.signature != p.material.signature),
            default=0,
        )
        gap = value[best] - other
        match = uv[best]
        identity = names[best]
        safe = bool(
            (match >= 0.70 and gap >= 0.052)
            or (match >= 0.85 and identity >= 0.9 and gap > 0.015)
            or (match > 0.35 and identity > 0.88 and gap > 0.085 and (ratios[best] > 0.30 or hinted[best]))
            or (match >= 0.96 and gap > 0.022 and (hinted[best] or ratios[best] > 0.995))
        )
        reason = (
            f"UV {match:.0%}"
            + (" · Same name" if identity >= 0.86 else "")
            + (" · Same vertex count" if ratios[best] == 1 else "")
        )
        if match < 0.1:
            if (
                identity > 0.9
                and (p.material.image < 0 or not len(shape.uv))
                and gap > 0.035
                and ratios[best] > 0.99
            ):
                safe = p.material.image < 0
                reason = "Matching name and vertex count · Solid color"
            elif identity < 0.7:
                return Choice()
        if gap < 0.045 and not safe:
            reason += " · Similar candidates"
        return Choice(best, float(min(1, value[best] + 0.08)), bool(b[best] > a[best] + 0.10), reason, safe)


def uv_id(shape):
    from .files import digest

    return digest(cells(shape.uv, 0).tobytes())


def auto_assign(variants, entries, check, log):
    cache = {}
    result = {}
    for v in variants:
        check()
        sig = tuple((p.name, p.mesh, id(p.uv), p.vertexcount, p.material.index) for p in v.prims)
        if sig in cache:
            result[v.uid] = {k: Choice(**vars(ch)) for k, ch in cache[sig].items()}
            continue
        log(f"Matching UVs · {v.key}")
        atlas = Atlas(v.prims)
        choices = {}
        for uid, sh in entries.items():
            check()
            choices[uid] = atlas.pick(sh)
        # Reuse a reliable mapping for the same material split into opaque/sheer shapes.
        links = defaultdict(set)
        for uid, sh in entries.items():
            c = choices[uid]
            if c.auto:
                links[(sh.textures[0].lower(), code(sh.name))].add(
                    (v.prims[c.ix].material.signature, c.flip)
                )
        for uid, sh in entries.items():
            c = choices[uid]
            if (
                not c.auto
                and c.ix >= 0
                and c.score > 0.4
                and links[(sh.textures[0].lower(), code(sh.name))]
                == {(v.prims[c.ix].material.signature, c.flip)}
            ):
                c.auto = True
                c.why += " · Shared base"
        cache[sig] = choices
        result[v.uid] = choices
    return result
