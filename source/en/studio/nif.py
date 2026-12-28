"""Small read-only Skyrim SE mesh reader. All application indices are geometry indices."""

import struct, re
from dataclasses import dataclass
import numpy as np


def u(b, i=0):
    return struct.unpack_from("<I", b, i)[0]


def h(b, i=0):
    return struct.unpack_from("<H", b, i)[0]


def txt(b):
    for enc in ("utf-8", "gb18030", "cp1252"):
        try:
            return bytes(b).rstrip(b"\0").decode(enc)
        except UnicodeError:
            pass
    return bytes(b).decode("utf8", "replace")


class Stream:
    def __init__(self, b):
        self.b = b
        self.i = 0

    def take(self, n):
        if n < 0 or self.i + n > len(self.b):
            raise ValueError("NIF data out of bounds")
        self.i += n
        return self.b[self.i - n : self.i]

    def uint(self):
        return u(self.take(4))

    def short(self):
        return h(self.take(2))

    def string(self):
        return txt(self.take(self.uint()))


def blocks(b):
    s = Stream(b)
    s.take(b.index(b"\n") + 1)
    if s.uint() != 0x14020007 or s.take(1) != b"\1" or s.uint() != 12:
        raise ValueError("A Skyrim SE or AE 20.2.0.7 NIF is required")
    count = s.uint()
    version = s.uint()
    if count > 200000:
        raise ValueError("Too many NIF blocks")
    if version != 100:
        raise ValueError(
            f"Detected a BS{version} mesh. Convert a copy to a Skyrim SE or AE BS100 NIF before importing."
        )
    for _ in range(3):
        s.take(s.take(1)[0])
    types = [s.string() for _ in range(s.short())]
    keys = np.frombuffer(s.take(2 * count), "<u2")
    sizes = np.frombuffer(s.take(4 * count), "<u4")
    n = s.uint()
    s.uint()
    strings = [s.string() for _ in range(n)]
    s.take(s.uint() * 4)
    return [(types[int(k) & 0x7FFF], s.take(int(n))) for k, n in zip(keys, sizes)], strings


# Ordering in the records is different from the shader's in-memory ordering.
TX_TO_NIF = (0, 1, 5, 2, 3, 4, 6, 7)


@dataclass(eq=False)
class Shape:
    name: str
    index: int
    textures: tuple
    verts: np.ndarray
    uv: np.ndarray
    shader: int
    transform: tuple
    flags1: int = 0
    flags2: int = 0
    gloss: float = 0.04
    spec: float = 1.0
    emission: float = 0.0
    linked_pbr: bool = False

    @property
    def pbr(self):
        return self.linked_pbr or bool(self.flags2 & 0x00800000) and self.shader in (0, 2, 11)

    @property
    def can_convert(self):
        return not self.protected and self.shader in (0, 1, 2) and not (self.flags1 & 0x1000)

    @property
    def protected(self):
        n = self.name.casefold()
        tex = self.textures[0].casefold().replace("/", "\\")
        return (
            not tex
            or tex.endswith(("flat_n.dds", "flat_normal.dds", "collisioninvisible.dds", "blank.dds"))
            or self.shader in (4, 5, 6)
            or any(
                a in tex
                for a in (
                    "actors\\character\\",
                    "femalebody",
                    "femalehands",
                    "femalefeet",
                    "malebody",
                    "malehands",
                    "malefeet",
                )
            )
            or re.search(
                r"(^3ba($|[._ ])|^cbbe|^bhunp|virtualground|virtualhead|collision|collider|^body$|^hands?$|^feet$|^ref$|vagina|_anus|^smp[_ ]?(body|ref))",
                n,
            )
            is not None
        )

    @property
    def tx(self):
        return tuple(self.textures[i] for i in TX_TO_NIF)


def normalize_tex(s):
    return re.sub(r"^(?:data\\)?textures\\", "", s.strip().replace("/", "\\").lstrip("\\"), flags=re.I)


def shapes(b):
    bb, st = blocks(b)
    out = []
    for k, block in bb:
        if k in ("NiTriShape", "NiTriStrips"):
            raise ValueError("Legacy NiTriShape detected. Convert to an SE NIF first.")
        if k not in ("BSTriShape", "BSDynamicTriShape", "BSSubIndexTriShape", "BSMeshLODTriShape"):
            continue
        name = st[u(block)] if u(block) < len(st) else ""
        off = 4 * u(block, 4)
        skin, shader = struct.unpack_from("<II", block, 88 + off)
        tx = []
        shader_type = -1
        sf1 = sf2 = 0
        gloss, spec, glow = 0.04, 1.0, 0.0
        trans = (0.0, 0.0, 1.0, 1.0)
        if shader != 0xFFFFFFFF and bb[shader][0] == "BSLightingShaderProperty":
            d = bb[shader][1]
            shader_type = u(d)
            p = 24 + 4 * u(d, 8)
            sf1, sf2 = struct.unpack_from("<2I", d, p - 8)
            gloss = struct.unpack_from("<f", d, p + 48)[0]
            spec = struct.unpack_from("<f", d, p + 64)[0]
            glow = struct.unpack_from("<f", d, p + 32)[0]
            trans = struct.unpack_from("<4f", d, p)
            ti = u(d, p + 16)
            if ti < len(bb) and bb[ti][0] == "BSShaderTextureSet":
                rd = Stream(bb[ti][1])
                tx = [normalize_tex(rd.string()) for _ in range(rd.uint())]
        tx = tuple((tx + [""] * 9)[:9])
        if skin < len(bb) and bb[skin][0] in ("BSDismemberSkinInstance", "NiSkinInstance"):
            pi = u(bb[skin][1], 4)
        else:
            pi = -1
        if 0 <= pi < len(bb) and bb[pi][0] == "NiSkinPartition" and u(bb[pi][1], 4):
            d = bb[pi][1]
            stride = u(d, 8)
            n = u(d, 4) // max(stride, 1)
            start = 20
            desc = d[12:20]
        else:
            d = block
            start = 116 + off
            desc = d[100 + off : 108 + off]
            stride = (desc[0] & 15) * 4
            n = h(d, 110 + off)
        if n > 65535 or (n and (stride < 4 or start + n * stride > len(d))):
            raise ValueError("Cannot read vertex data for " + name)

        def attr(dtype, at, cols):
            if not n or at + np.dtype(dtype).itemsize * cols > stride:
                return np.empty((0, cols), dtype=np.float32)
            return np.ndarray(
                (n, cols), dtype, buffer=d, offset=start + at, strides=(stride, np.dtype(dtype).itemsize)
            ).astype("f4", copy=True)

        verts = attr("<f4", 0, 3) if n and desc[5] & 16 else np.empty((0, 3), "f4")
        uv = attr("<f2", (desc[1] & 15) * 4, 2) if n and desc[5] & 32 else np.empty((0, 2), "f4")
        if k == "BSDynamicTriShape" and n and not len(verts):
            # Skyrim SE dynamic shapes keep homogeneous XYZ in a separate final array.
            tail = 16 * n
            if len(block) >= 124 + off + tail and u(block, len(block) - tail - 4) == tail:
                verts = (
                    np.frombuffer(block, "<f4", count=n * 4, offset=len(block) - tail)
                    .reshape(n, 4)[:, :3]
                    .copy()
                )
        if not np.all(np.isfinite(verts)):
            raise ValueError("Invalid vertex coordinates in " + name)
        if not np.all(np.isfinite(uv)):
            uv = np.empty((0, 2), "f4")
        out.append(Shape(name, len(out), tx, verts, uv, shader_type, trans, sf1, sf2, gloss, spec, glow))
    return out
