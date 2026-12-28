"""ColorForge local UTF-8 JSON and stdio MCP tools. No network listener and no credential needed."""

from pathlib import Path
import sys, json
from . import __version__, looks, patterns, maptools
from .files import need
from .project import Config, Project
from .bs import autodetect
from .build import export
from .lighting import Projection

DESCRIPTION = {
    "catalog": "可用材质、纹理通道、图案效果与数值范围。无需输入文件。",
    "inspect": "隔离分析 Mod，返回具体组件 ID、可用颜色和材质信息。可选定位图案中心。",
    "preview": "按选择离线渲染正、背面，支持部件独显、描边与 UV 位置。只生成预览和配方。",
    "build": "导出独立补丁或合并到同名 ESP / ESL 副本，共用一组 BS 工程。只写入新目录。",
    "pbr_split": "无损拆分 RMAOS 或 ORM 为单通道 PNG。",
    "pbr_pack": "从 PNG、DDS 或常数合并 RMAOS 或 ORM，导出线性 BC7 和 PNG。",
    "pbr_surface": "从底图及可选法线、通道图、图案与纹理生成材质 PNG 与 DDS。",
}
FILE = {"type": "string", "minLength": 1}
HEX = {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"}
BOOL = {"type": "boolean"}
RES = {"type": "integer", "enum": [256, 512, 1024, 2048, 4096, 8192]}
STRINGS = {"type": "array", "items": FILE}
PBR = {"type": "string", "enum": ["auto", "convert"]}


def enum(values):
    return {"type": "string", "enum": list(values)}


def obj(props, req=()):
    return {"type": "object", "properties": props, "required": list(req), "additionalProperties": False}


def array_of(schema):
    return {"type": "array", "items": schema}


def mapping(schema):
    return {"type": "object", "additionalProperties": schema}


def number(lo, hi):
    return {"type": "number", "minimum": lo, "maximum": hi}


def definitions():
    glyph = obj(
        {
            "kind": enum(patterns.KINDS),
            "effect": enum(patterns.EFFECTS),
            "image": FILE,
            "color": HEX,
            "enabled": BOOL,
            "tile": BOOL,
            **{k: number(*r) for k, r in patterns.LIMITS.items()},
        },
        ["kind"],
    )
    glyph["allOf"] = [
        {
            "if": {"properties": {"kind": {"const": "image"}}},
            "then": {"required": ["image"]},
            "else": {"not": {"required": ["image"]}},
        }
    ]
    style = obj(
        {
            "preset": enum(looks.PRESETS),
            **{k: HEX for k in looks.COLOR_KEYS},
            **{k: number(*r) for k, r in looks.RANGES.items()},
            "invert_y": BOOL,
            "texture_gl": BOOL,
            "tile_original": BOOL,
            "maps": obj(dict.fromkeys(looks.MAP_NAMES, FILE)),
            "texture": obj(dict.fromkeys(looks.TEXTURE_NAMES, FILE)),
            "patterns": {**array_of(glyph), "maxItems": 32},
        }
    )
    style["properties"]["texture"]["description"] = (
        "平铺材质，使用 texture_scale、texture_angle、texture_strength。与服装整张 UV 图 maps 分开。"
    )
    style["properties"]["maps"]["description"] = "整张 UV 贴图替换，mask 为白色生效的灰度蒙版。"
    ref = {"$ref": "#/$defs/style"}
    look = obj(
        {
            "name": {"type": "string", "minLength": 1, "maxLength": 100},
            "uid": {"type": "string", "pattern": "^d[0-9]+$"},
            "base": {"type": "string"},
            "enabled": BOOL,
            "default": ref,
            "overrides": mapping(ref),
            "styles": mapping(ref),
        },
        ["name"],
    )
    look["properties"]["overrides"]["description"] = (
        "键为 inspect 返回的部件 ID、网格 ID 或 texture:路径。按顺序叠加。"
    )
    recipe = obj(
        {
            "schema": {"const": 1},
            "looks": array_of(look),
            "pbr_mode": PBR,
            "include_glb": BOOL,
            "exclude": STRINGS,
        },
        ["looks"],
    )
    return {"style": style, "recipe": recipe}


def schema(action):
    need(action in DESCRIPTION, "未知操作 " + str(action))
    defs = definitions()
    params = {}
    required = []
    if action in ("inspect", "preview", "build"):
        required = ["mod"]
        params = {
            "mod": FILE,
            "inputs": STRINGS,
            "plugin": FILE,
            "preset": FILE,
            "no_build": BOOL,
            "alpha": enum(("original", "auto", "glb")),
            "pbr_mode": PBR,
            "recipe": {"oneOf": [FILE, {"$ref": "#/$defs/recipe"}]},
            "profile": FILE,
            "select": STRINGS,
            "force": BOOL,
            "resolution": RES,
        }
        if action == "inspect":
            params.update(anchors=BOOL)
        if action == "build":
            params.update(
                plugin_mode={
                    **enum(("patch", "merge")),
                    "default": "patch",
                    "description": "patch 生成独立补丁。merge 生成与源 ESP 或 ESL 同名的合并副本，不写回原件。",
                },
                sam=BOOL,
                partial=BOOL,
                bundle_meshes=BOOL,
                archive_bs=BOOL,
                prefix=FILE,
                bs_only={**BOOL, "description": "仅整理共用 BodySlide 工程，无新插件或配色。"},
            )
        if action == "preview":
            params.update(
                only=STRINGS,
                outline=STRINGS,
                rotation=number(-360, 360),
                brightness=number(0, 3),
                mode=enum(["lit", "base", "normal", "rmaos", "glow"]),
                original=BOOL,
            )
    elif action.startswith("pbr_"):
        params = {"packing": enum(maptools.PACKINGS), "source": FILE}
        if action == "pbr_split":
            required = ["source"]
        else:
            params.update(dds=BOOL, resolution=RES)
            if action == "pbr_pack":
                params.update(
                    maps=obj(dict.fromkeys(looks.CHANNELS, FILE)),
                    values=obj(dict.fromkeys(looks.CHANNELS, number(0, 1))),
                )
            else:
                required = ["source"]
                params.update(
                    maps=obj({key: FILE for key in looks.MAP_NAMES if key != "base"}),
                    style={"$ref": "#/$defs/style"},
                )
    if action not in ("inspect", "catalog"):
        params["output"] = FILE
        required.append("output")
    result = obj(params, required)
    if action in ("inspect", "build", "preview", "pbr_surface"):
        result["$defs"] = defs if action != "pbr_surface" else {"style": defs["style"]}
    return result


def json_schema():
    # Keep references local for all variants of a direct AI request.
    choices = []
    for action in DESCRIPTION:
        s = schema(action)
        s.pop("$defs", None)
        s["properties"]["action"] = {"const": action}
        s["required"].append("action")
        choices.append(s)
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "ColorForge SSE · AI 请求",
        "oneOf": choices,
        "$defs": definitions(),
    }


def catalog():
    return dict(
        version=__version__,
        operations=DESCRIPTION,
        plugin_modes={"patch": "独立补丁", "merge": "同名 ESP / ESL 合并副本"},
        pbr_modes={"auto": "沿用原着色器", "convert": "转换支持的普通材质为 True PBR"},
        presets=looks.palette_info(),
        ranges=looks.RANGES,
        colors=looks.COLOR_KEYS,
        texture=looks.TEXTURE_NAMES,
        maps=looks.MAP_NAMES,
        patterns={
            "kinds": patterns.KINDS,
            "effects": patterns.EFFECTS,
            "defaults": patterns.DEFAULT,
            "ranges": patterns.LIMITS,
            "origin": "UV 左上，顺时针，0 至 1；透明 PNG 可省略 color 以保留原色。",
        },
        packing=maptools.PACKINGS,
        bodySlide=autodetect() or None,
        workflow="先 inspect 获取网格 ID，再用 recipe 调 preview 或 build。无 GLB 时默认全白。使用 texture 导入可平铺的材质。",
    )


def check_args(action, data):
    need(isinstance(data, dict), "请求参数应为 JSON 对象")
    spec = schema(action)
    fields = spec["properties"]
    bad = set(data) - set(fields)
    need(not bad, "未知参数 " + ", ".join(sorted(bad)))
    for k in spec["required"]:
        need(k in data, "缺少参数 " + k)
    for k, v in data.items():
        p = fields[k]
        kind = p.get("type")
        if kind == "string":
            need(isinstance(v, str) and v.strip(), "需要非空字符串 " + k)
        elif kind == "array":
            need(
                isinstance(v, list) and all(isinstance(i, str) and i.strip() for i in v),
                "请用字符串数组 " + k,
            )
        elif kind == "boolean":
            need(type(v) is bool, k + " 应为布尔值")
        elif kind == "object" or "$ref" in p:
            need(isinstance(v, dict), k + " 应为对象")
        elif kind == "integer":
            need(type(v) is int, k + " 应为整数")
        elif kind == "number":
            need(type(v) in (int, float) and p["minimum"] <= v <= p["maximum"], k + " 超出范围")
        if "enum" in p:
            need(v in p["enum"], "无效参数 " + k)
    need(not ("recipe" in data and "profile" in data), "recipe 和 profile 请选择一个")
    if data.get("bs_only"):
        need(
            not (
                data.get("select")
                or data.get("force")
                or data.get("sam")
                or data.get("plugin_mode") == "merge"
                or data.get("pbr_mode") == "convert"
            ),
            "仅 BS 模式不能同时要求选色、强制包含、SAM、合并插件或转换材质",
        )
    if "recipe" in data:
        need(isinstance(data["recipe"], (str, dict)), "recipe 应为对象或 JSON 文件路径")


def local_file(path, root):
    need(
        isinstance(path, str) and path.strip() and not path.startswith(("\\\\", "//")),
        "路径须在本地文件系统",
    )
    p = Path(path)
    if not p.is_absolute():
        p = Path(root) / p
    p = p.resolve()
    need(not str(p).startswith(("\\\\", "//")), "请使用本地路径")
    return str(p)


def configure(a, recipe=None, profile=None, root=None, mode=None):
    root = Path(root or Path.cwd())
    if profile:
        file = Path(local_file(profile, root))
        data = json.loads(file.read_text(encoding="utf-8-sig"))
        a.apply_profile(data, file.parent)
    elif recipe is not None:
        if isinstance(recipe, str):
            path = Path(local_file(recipe, root))
            recipe = json.loads(path.read_text(encoding="utf-8-sig"))
            root = path.parent
        looks.recipe(a, recipe, root)
    if mode:
        a.cfg.pbr_mode = mode
    a.select_requested(explicit=bool(profile or recipe is not None))
    return a


def brief(a, anchors=False):
    result = a.report()
    result["variants"] = [
        {k: v[k] for k in ("id", "name", "enabled", "source", "origin")}
        | {"state": v["info"]["state"], "review": v["info"]["review"]}
        for v in result["variants"]
    ]
    if anchors:
        from .lighting import location

        pr = Projection(a, 520, 800)
        for uid, t in result["slots"].items():
            t["uv"] = pr.center(uid)
            t["visible"] = [i for i, v in enumerate(pr.views) if location(v, uid, pr.w) is not None]
    for uid, t in result["slots"].items():
        t.pop("textures", None)
    result["warnings"] = a.warnings
    result["bodySlide"].pop("modelResults", None)
    result["excluded"] = sorted(a.exclude)
    return result


def previews(a, options):
    from .build import destination, dump
    import uuid, shutil

    def selected(k):
        return list(dict.fromkeys(u for what in options.get(k, []) for u in looks.selection(a, what)))

    only = selected("only") or None
    highlight = selected("outline")
    pr = Projection(a, 760, 1100, only=only, size=min(1024, a.cfg.resolution))
    need(pr.views or only, "没有可显示的模型，请核对源 NIF")
    wanted = [v for v in a.variants if a.chosen[v.uid]]
    if not wanted and not a.cfg.select:
        wanted = a.variants
    if options.get("original"):
        wanted = [None] + wanted
    need(wanted, "所选配色未启用，必要时开启 force")
    target = destination(a, "预览")
    files = []
    interim = target.parent / (".cf_preview_" + uuid.uuid4().hex)
    interim.mkdir()
    try:
        for v in wanted:
            uid = v.uid if v else "original"
            a.log("渲染 " + uid)
            for i in range(len(pr.views) or 1):
                image = pr.draw(
                    v,
                    i,
                    highlight,
                    options.get("rotation", 0),
                    options.get("brightness", 1.0),
                    options.get("mode", "lit"),
                )
                path = interim / (uid + ("_back" if i else "_front") + ".png")
                a.check()
                image.save(path, compress_level=4)
                files.append(
                    dict(
                        variant=uid,
                        name=a.labels[uid] if v else "原色",
                        view="back" if i else "front",
                        file=str(target / path.name),
                    )
                )
        dump(interim / "映射.json", a.profile())
        dump(interim / "预览.json", dict(files=files, omitted=pr.omitted, warnings=a.warnings))
        a.check()
        interim.rename(target)
    finally:
        if interim.exists():
            shutil.rmtree(interim, ignore_errors=True)
    return dict(
        directory=str(target),
        files=files,
        profile=str(target / "映射.json"),
        warnings=a.warnings,
        omitted=pr.omitted,
    )


def only_bs(a):
    a.chosen = dict.fromkeys(a.chosen, False)
    a.cfg.pbr_mode = "auto"
    a.cfg.plugin_mode = "patch"


def build_info(a, target, scan=False):
    result = dict(
        directory=str(target),
        variants=len(a.variants),
        selected=[v.uid for v in a.variants if a.chosen[v.uid]],
        report=str(target / "分析.json"),
        profile=str(target / "映射.json"),
        warnings=a.warnings,
    )
    if not scan:
        rep = json.loads((target / "生成与校验.json").read_text(encoding="utf8"))
        result.update(
            stats=rep["stats"],
            archive=str(target / rep["install"]),
            plugin=rep["plugin"],
            pluginMode=rep["pluginMode"],
            merged=rep["merged"],
            merge=rep["merge"],
            required=rep["required"],
            sourceFormat=rep["sourceFormat"],
            sourceLight=rep["sourceLight"],
            patchFormat=rep["patchFormat"],
            patchMasters=rep["patchMasters"],
            group=rep["group"],
            validation=str(target / "生成与校验.json"),
            previews=[str(target / n) for n in rep["stats"].get("previews", [])],
        )
        backup = target / "共用BS工程_仅备份.zip"
        result["bsArchive"] = str(backup) if backup.is_file() else None
        if "sam" in rep["stats"]:
            archive = rep["stats"]["sam"].get("archive")
            result["sam"] = str(target / archive) if archive else None
    return result


def execute(request, root=None, log=lambda s: None, check=lambda: None):
    need(isinstance(request, dict), "请求必须为对象")
    args = dict(request)
    act = args.pop("action", "")
    need(isinstance(act, str) and act in DESCRIPTION, "可选 action 为 " + ", ".join(DESCRIPTION))
    check_args(act, args)
    root = Path(root or Path.cwd())
    for key in ("mod", "output", "preset", "profile", "source"):
        if key in args:
            args[key] = local_file(args[key], root)
    if act == "catalog":
        return {"ok": True, **catalog()}
    if act.startswith("pbr_"):
        if "maps" in args:
            args["maps"] = {k: local_file(p, root) for k, p in args["maps"].items()}
        if "style" in args:
            args["style"] = looks.verified_style(args["style"], root)
        return {"ok": True, **maptools.process(act, **args, check=check, log=log)}
    args["inputs"] = [local_file(p, root) for p in args.get("inputs", [])]
    options = {
        k: args.pop(k)
        for k in list(args)
        if k in ("anchors", "only", "outline", "rotation", "brightness", "mode", "original")
    }
    bs_only = args.pop("bs_only", False)
    profile = args.pop("profile", None)
    recipe = args.pop("recipe", None)
    mode = args.get("pbr_mode")
    args.setdefault("output", "")
    cfg = Config(**args)
    with Project(cfg, log, check) as a:
        a.analyze()
        configure(a, recipe, profile, root, mode)
        if bs_only:
            only_bs(a)
        if act == "inspect":
            result = brief(a, options.get("anchors", False))
        elif act == "preview":
            result = previews(a, options)
        else:
            need(
                bs_only or any(a.chosen.values()),
                "没有启用的配色。请明确选择配色，或用 bs_only 只导出共用工程。",
            )
            result = build_info(a, export(a))
        return {"ok": True, **result}


PROTOCOLS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]


def mcp_tools():
    return [
        dict(
            name="colorforge_" + name,
            description=description,
            inputSchema=schema(name),
            annotations=dict(
                readOnlyHint=name in ("catalog", "inspect"),
                destructiveHint=False,
                idempotentHint=name in ("catalog", "inspect"),
                openWorldHint=False,
            ),
        )
        for name, description in DESCRIPTION.items()
    ]


def rpc(msg, log=lambda s: None):
    rid = msg.get("id") if isinstance(msg, dict) else None
    head = {"jsonrpc": "2.0", "id": rid}

    def error(code, reason):
        return {**head, "error": {"code": code, "message": str(reason)}}

    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return error(-32600, "Invalid Request")
    method = msg["method"]
    if "id" not in msg:
        return None
    p = msg.get("params", {})
    if not isinstance(p, dict):
        return error(-32602, "Invalid params")
    if method == "initialize":
        version = p.get("protocolVersion")
        result = dict(
            protocolVersion=version if version in PROTOCOLS else PROTOCOLS[0],
            capabilities={"tools": {"listChanged": False}},
            serverInfo={"name": "colorforge-sse", "version": __version__},
            instructions="本地工具，绝对路径。先 inspect 取得 ID。preview、build 和 PBR 工具总会写入独立子目录，不会安装或删除 Mod。",
        )
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": mcp_tools()}
    elif method == "tools/call":
        name = p.get("name")
        args = p.get("arguments", {})
        if not isinstance(name, str) or not name.startswith("colorforge_") or name[11:] not in DESCRIPTION:
            return error(-32602, "Unknown tool")
        if not isinstance(args, dict) or "action" in args:
            return error(-32602, "Invalid tool arguments")
        try:
            response = execute({"action": name[11:], **args}, log=log)
        except Exception as exc:
            response = {"ok": False, "error": str(exc)}
        result = dict(
            content=[{"type": "text", "text": json.dumps(response, ensure_ascii=False)}],
            structuredContent=response,
            isError=not response["ok"],
        )
    else:
        return error(-32601, "Method not found")
    return {**head, "result": result}


def serve(inp=None, out=None, log=lambda s: None):
    inp = inp or sys.stdin
    out = out or sys.stdout
    for line in inp:
        if not line.strip():
            continue
        try:
            msg = json.loads(line.lstrip("\ufeff"))
            resp = rpc(msg, log)
        except json.JSONDecodeError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        except Exception as e:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32603, "message": str(e)}}
        if resp is not None:
            print(json.dumps(resp, ensure_ascii=False, separators=(",", ":")), flush=True, file=out)
    return 0
