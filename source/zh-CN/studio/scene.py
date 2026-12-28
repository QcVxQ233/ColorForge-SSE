"""Read GLB/glTF 2.0 base colors and per-primitive material assignments, independent of Blender."""

from pathlib import Path
from dataclasses import dataclass
import io, base64, urllib.parse, struct, json, re, math, collections, os
import numpy as np
from PIL import Image
from .files import Problem, need, digest, local

VAR = "KHR_materials_variants"


def tag(t):
    return re.sub("[^a-z0-9\u4e00-\u9fff]+", "", str(t).lower())


def display(s):
    return re.sub(r"[\x00-\x1f]+", " ", s).strip()[:100] or "默认材质"


def colorslug(s):
    # Keep any user-defined name, including arbitrary variant numbers.
    return display(s)


def read_asset(file, uri):
    if uri.startswith("data:"):
        head, b = uri.split(",", 1)
        need(";base64" in head, "仅支持 Base64 数据 URI")
        return base64.b64decode(b, validate=True)
    need(not re.search("[:?&#]", uri), "GLB 外部资源必须为同目录内的本地文件")
    q = local(file.parent, urllib.parse.unquote(uri))
    need(q.is_file() and q.stat().st_size < 1024**3, "找不到本地引用 " + q.name)
    return q.read_bytes()


def yflip(uv):
    r = uv.copy()
    r[:, 1] = 1 - r[:, 1]
    return r


def short_name(name):
    return tag(re.sub(r"([._-]\d{3})$", "", name))


@dataclass(eq=False)
class Material:
    doc: object
    index: int
    name: str
    image: int
    factor: tuple
    trans: tuple
    uvset: int
    wrap: tuple
    signature: str
    mode: str

    def im(self):
        if self.image < 0:
            return None
        try:
            a = Image.open(io.BytesIO(self.doc.image(self.image)))
            need(max(a.size) <= 16384 and a.width * a.height <= 67108864, "输入贴图不能超过 8192² 像素")
            return a.convert("RGBA")
        except Problem:
            raise
        except Exception as e:
            raise Problem(f"无法解码 {self.name} 的底色，请导出嵌入 PNG/JPEG/WebP 的 GLB。{e}") from e


@dataclass(eq=False)
class Primitive:
    name: str
    mesh: str
    number: int
    uv: np.ndarray
    vertexcount: int
    material: Material
    orig: tuple

    @property
    def label(self):
        return f"{self.name} / {self.material.name}"


@dataclass(eq=False)
class Variant:
    name: str
    prims: list
    source: str
    origin: str
    uid: str = ""
    key: str = ""
    design: dict | None = None


class Document:
    def __init__(self, file):
        self.file = Path(file).resolve()
        need(self.file.is_file() and self.file.stat().st_size < 2**31, "找不到 GLB 或文件过大 " + str(file))
        self.images = {}
        self.materials = {}
        self._uv = {}
        binchunk = None
        if self.file.suffix.lower() == ".glb":
            with self.file.open("rb") as f:
                magic, ver, size = struct.unpack("<4sII", f.read(12))
                need(
                    magic == b"glTF" and ver == 2 and size == self.file.stat().st_size,
                    "GLB 2.0 文件头或长度无效",
                )
                while f.tell() < size:
                    n, kind = struct.unpack("<I4s", f.read(8))
                    need(f.tell() + n <= size, "GLB 分段长度无效")
                    if kind == b"JSON":
                        self.j = json.loads(f.read(n).rstrip(b"\0 "))
                    elif kind == b"BIN\0":
                        binchunk = f.read(n)
                    else:
                        f.seek(n, 1)
        else:
            self.j = json.loads(self.file.read_text(encoding="utf-8-sig"))
        j = self.j
        need(str(j.get("asset", {}).get("version", "")).startswith("2."), "只支持 glTF 2.x")
        self.bufs = []
        for buf in j.get("buffers", []):
            b = read_asset(self.file, buf["uri"]) if "uri" in buf else binchunk
            need(b is not None and len(b) >= buf["byteLength"], "缺少 GLB 二进制缓冲区")
            self.bufs.append(b)

    def view(self, k):
        v = self.j["bufferViews"][k]
        b = self.bufs[v.get("buffer", 0)]
        need(
            "EXT_meshopt_compression" not in v.get("extensions", {}),
            "此文件采用 Meshopt 压缩，请先导出普通 GLB",
        )
        off = v.get("byteOffset", 0)
        size = v["byteLength"]
        need(0 <= off <= off + size <= len(b), "bufferView 越界")
        return memoryview(b)[off : off + size]

    def accessor(self, k):
        a = self.j["accessors"][k]
        n = a["count"]
        dt = np.dtype(
            {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}[a["componentType"]]
        )
        need(a["type"] == "VEC2" and 0 <= n < 10000000, "材质坐标维度无效")
        if "bufferView" in a:
            ix = a["bufferView"]
            stride = self.j["bufferViews"][ix].get("byteStride", dt.itemsize * 2)
            need(2 * dt.itemsize <= stride <= 256, "无效的坐标步长")
            data = np.ndarray(
                (n, 2),
                dt,
                buffer=self.view(ix),
                offset=a.get("byteOffset", 0),
                strides=(stride, dt.itemsize),
            ).astype("f4")
        else:
            data = np.zeros((n, 2), "f4")
        if "sparse" in a:
            sp = a["sparse"]
            i = sp["indices"]
            v = sp["values"]
            ids = np.frombuffer(
                self.view(i["bufferView"]),
                {5121: "u1", 5123: "<u2", 5125: "<u4"}[i["componentType"]],
                count=sp["count"],
                offset=i.get("byteOffset", 0),
            )
            data[ids] = np.frombuffer(
                self.view(v["bufferView"]), dt, count=2 * sp["count"], offset=v.get("byteOffset", 0)
            ).reshape(-1, 2)
        if dt.kind != "f" and a.get("normalized"):
            data = np.maximum(data / np.iinfo(dt).max, -1)
        need(np.isfinite(data).all() and (not len(data) or np.abs(data).max() < 65536), "GLB 的 UV 无效")
        return data

    def image(self, i):
        if i not in self.images:
            im = self.j["images"][i]
            self.images[i] = (
                self.view(im["bufferView"]) if "bufferView" in im else read_asset(self.file, im["uri"])
            )
        return self.images[i]

    def material(self, i):
        if i in self.materials:
            return self.materials[i]
        m = self.j.get("materials", [])[i] if i >= 0 else {}
        p = m.get("pbrMetallicRoughness", {})
        sp = m.get("extensions", {}).get("KHR_materials_pbrSpecularGlossiness", {})
        fac = tuple(p.get("baseColorFactor", sp.get("diffuseFactor", [1, 1, 1, 1])))
        need(len(fac) == 4 and all(math.isfinite(a) and 0 <= a <= 1.001 for a in fac), "底色系数无效")
        tx = p.get("baseColorTexture", sp.get("diffuseTexture", {}))
        im = -1
        wrap = (10497, 10497)
        ih = ""
        if tx:
            tex = self.j["textures"][tx["index"]]
            im = tex.get("source", tex.get("extensions", {}).get("EXT_texture_webp", {}).get("source", -1))
            need(im >= 0, "不支持仅含 KTX2/BasisU 的贴图，请使用 PNG、JPEG 或 WebP")
            if "sampler" in tex:
                sm = self.j["samplers"][tex["sampler"]]
                wrap = (sm.get("wrapS", 10497), sm.get("wrapT", 10497))
            ih = digest(self.image(im))
        tr = tx.get("extensions", {}).get("KHR_texture_transform", {})
        trans = (*tr.get("offset", [0.0, 0.0]), *tr.get("scale", [1.0, 1.0]), tr.get("rotation", 0.0))
        need(len(trans) == 5 and all(math.isfinite(x) for x in trans), "KHR_texture_transform 无效")
        chan = tr.get("texCoord", tx.get("texCoord", 0))
        sig = digest(
            repr(
                (ih, tuple(float(x) for x in fac), trans, wrap, chan, m.get("alphaMode", "OPAQUE"))
            ).encode()
        )
        self.materials[i] = Material(
            self,
            i,
            display(m.get("name", f"材质 {i}")),
            im,
            fac,
            trans,
            chan,
            wrap,
            sig,
            m.get("alphaMode", "OPAQUE"),
        )
        return self.materials[i]

    def meshes(self, roots):
        nodes = self.j.get("nodes", [])
        active = set()

        def visit(idx):
            need(idx not in active and len(active) < 180, "GLB 节点图有循环或过深")
            active.add(idx)
            nd = nodes[idx]
            if "mesh" in nd:
                yield (idx, nd["mesh"], nd.get("name", ""))
            for c in nd.get("children", []):
                yield from visit(c)
            active.remove(idx)

        for r in roots:
            yield from visit(r)

    def prims(self, meshes, variant=-1):
        out = []
        seen = set()
        for node, mi, ndname in meshes:
            if mi in seen:
                continue
            seen.add(mi)
            mesh = self.j["meshes"][mi]
            name = mesh.get("name", f"Mesh_{mi}")
            for pi, prim in enumerate(mesh["primitives"]):
                if prim.get("mode", 4) not in (4, 5, 6):
                    continue
                mat = prim.get("material", -1)
                for mp in prim.get("extensions", {}).get(VAR, {}).get("mappings", []):
                    if variant in mp["variants"]:
                        mat = mp["material"]
                m = self.material(mat)
                key = (mi, pi, m.uvset)
                if key not in self._uv:
                    attr = prim.get("attributes", {})
                    vc = self.j["accessors"][attr["POSITION"]]["count"] if "POSITION" in attr else 0
                    channel = "TEXCOORD_" + str(m.uvset)
                    if "KHR_draco_mesh_compression" in prim.get("extensions", {}):
                        import DracoPy

                        dr = prim["extensions"]["KHR_draco_mesh_compression"]
                        decoded = DracoPy.decode(bytes(self.view(dr["bufferView"])))
                        vals = (
                            decoded.get_attribute_by_unique_id(dr["attributes"][channel])["data"]
                            if channel in dr["attributes"]
                            else None
                        )
                        uv = np.asarray(vals, dtype="f4") if vals is not None else np.empty((0, 2), "f4")
                    else:
                        uv = self.accessor(attr[channel]) if channel in attr else np.empty((0, 2), "f4")
                    self._uv[key] = (uv, vc)
                uv, vc = self._uv[key]
                out.append(Primitive(display(ndname or name), name, pi, uv, vc, m, (mi, pi)))
        return out

    def variants(self):
        j = self.j
        sl = j.get("scenes", [])

        def add(name, meshes, kind, var=-1):
            return Variant(display(name), self.prims(meshes, var), self.file.name, kind)

        default = sl[j.get("scene", 0)] if sl else {}
        meshes = list(self.meshes(default.get("nodes", []))) or [
            (i, i, "") for i in range(len(j.get("meshes", [])))
        ]
        defs = j.get("extensions", {}).get(VAR, {}).get("variants", [])
        if defs:
            vs = [add(v.get("name", "方案 " + str(i + 1)), meshes, "KHR", i) for i, v in enumerate(defs)]
            base = add("默认材质", meshes, "GLB 默认")
            if [p.material.signature for p in base.prims] not in [
                [p.material.signature for p in v.prims] for v in vs
            ]:
                vs.insert(0, base)
            return vs
        if len(sl) > 1:
            candidates = [
                add(s.get("name", f"场景 {i + 1}"), list(self.meshes(s.get("nodes", []))), "场景")
                for i, s in enumerate(sl)
            ]
            if len([v for v in candidates if v.prims]) > 1:
                return [v for v in candidates if v.prims]
        nodes = j.get("nodes", [])
        roots = default.get("nodes", [])
        # Only split sibling sets when their UV layouts demonstrate the repeated model.
        while roots:
            good = [
                (r, list(self.meshes([r]))) for r in roots if nodes[r].get("children") or "mesh" in nodes[r]
            ]
            good = [(r, x) for r, x in good if x]
            if len(good) == 1 and "mesh" not in nodes[good[0][0]]:
                roots = nodes[good[0][0]].get("children", [])
                continue
            if len(good) >= 2:
                groups = [add(nodes[r].get("name", str(r)), ms, "同模分组") for r, ms in good]

                def fingerprint(group):
                    return sorted(
                        digest(np.unique(np.round(p.uv, 4), axis=0).tobytes())
                        for p in group.prims
                        if len(p.uv)
                    )

                first = fingerprint(groups[0])
                if (
                    first
                    and all(fingerprint(v) == first for v in groups[1:])
                    and len(set(tuple(p.material.signature for p in v.prims) for v in groups)) > 1
                ):
                    return groups
            break
        base = add(self.file.stem, meshes, "文件")
        # Material-only palettes such as Cloth_Red, Trim_Red, Cloth_Blue, Trim_Blue
        named = self.named_palettes(base)
        return named if named else [base]

    def named_palettes(self, base):
        used = {p.material.index for p in base.prims}
        if len(self.j.get("materials", [])) <= len(used) or -1 in used:
            return []
        for side in ("tail", "head"):
            table = collections.defaultdict(dict)
            byid = {}
            for i, m in enumerate(self.j["materials"]):
                nm = m.get("name", "")
                parts = re.split(r"[\s_\-./|·]+", nm.strip())
                if len(parts) < 2:
                    continue
                stem, c = (
                    (" ".join(parts[:-1]), parts[-1]) if side == "tail" else (" ".join(parts[1:]), parts[0])
                )
                if not stem or not c:
                    continue
                table[tag(stem)][c] = i
                byid[i] = (tag(stem), c)
            eligible = [i for i in used if i in byid and len(table[byid[i][0]]) > 1]
            if not eligible or len({byid[i][1] for i in eligible}) > 1:
                continue
            colors = set.intersection(*(set(table[byid[i][0]]) for i in eligible))
            if len(colors) < 2:
                continue
            result = []
            for col in sorted(colors):
                prims = []
                for p in base.prims:
                    i = p.material.index
                    mat = self.material(table[byid[i][0]][col]) if i in eligible else p.material
                    prims.append(Primitive(p.name, p.mesh, p.number, p.uv, p.vertexcount, mat, p.orig))
                result.append(Variant(col, prims, self.file.name, "同名材质组"))
            return result
        return []


def collect(paths, log, check):
    variants = []
    files = []
    for path in paths:
        p = Path(path)
        if p.is_dir():
            files.extend(sorted(x for x in p.iterdir() if x.suffix.lower() in (".glb", ".gltf")))
        else:
            files.append(p)
    need(files, "请提供至少一个 GLB 或 glTF 文件")
    for p in dict.fromkeys(files):
        check()
        log("解析配色 · " + p.name)
        doc = Document(p)
        vs = doc.variants()
        for v in vs:
            need(v.prims, "GLB 缺少三角形几何体 " + p.name)
            variants.append(v)
    if len(variants) > 1 and all(v.origin == "文件" for v in variants):
        pref = os.path.commonprefix([v.name for v in variants])
        pref = re.split(r"([^_\- .]*)$", pref)[0]
        if pref:
            for v in variants:
                v.name = v.name[len(pref) :] or v.name
    used = set()
    for i, v in enumerate(variants):
        v.uid = f"v{i:03}"
        v.key = colorslug(v.name)
        suffix = i + 1
        while v.key in used:
            v.key = colorslug(v.name) + f" {suffix}"
            suffix += 1
        used.add(v.key)
    return variants
