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
    "catalog": "List material presets, texture channels, pattern effects and parameter ranges. No input files required.",
    "inspect": "Analyze an isolated copy of a mod. Return part and mesh IDs, available colors, materials and optional pattern anchors.",
    "preview": "Render local front and back previews with optional isolation, outlines and UV anchors. Save only previews and settings.",
    "build": "Export a separate patch or a merged ESP or ESL copy with a shared set of BodySlide projects. Use a new output folder.",
    "pbr_split": "Split RMAOS or ORM into lossless grayscale PNG files.",
    "pbr_pack": "Pack PNGs, DDS files or constants into RMAOS or ORM. Save linear BC7 and PNG files.",
    "pbr_surface": "Create material PNGs and DDS files from a base image with optional normals, packed maps, patterns and textures.",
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
        "Tileable material controlled by texture_scale, texture_angle and texture_strength. Full UV replacements use maps."
    )
    style["properties"]["maps"]["description"] = (
        "Full UV replacements. A grayscale mask applies the changes in white regions."
    )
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
        "Keys are part IDs, mesh IDs or texture: paths from inspect. Overrides are applied in order."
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
    need(action in DESCRIPTION, "Unknown action " + str(action))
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
                    "description": "patch creates a separate ESP. merge writes a copy with the source ESP or ESL filename. The original stays unchanged.",
                },
                sam=BOOL,
                partial=BOOL,
                bundle_meshes=BOOL,
                archive_bs=BOOL,
                prefix=FILE,
                bs_only={
                    **BOOL,
                    "description": "Export only shared BodySlide projects without a new plugin or colors.",
                },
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
        "title": "ColorForge SSE · AI request",
        "oneOf": choices,
        "$defs": definitions(),
    }


def catalog():
    return dict(
        version=__version__,
        operations=DESCRIPTION,
        plugin_modes={
            "patch": "Separate patch",
            "merge": "Merged copy with the original ESP or ESL filename",
        },
        pbr_modes={
            "auto": "Original shader",
            "convert": "Convert compatible standard materials to True PBR",
        },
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
            "origin": "UV origin at top left, clockwise rotation, range 0 to 1. Omit color to retain original PNG colors.",
        },
        packing=maptools.PACKINGS,
        bodySlide=autodetect() or None,
        workflow="Run inspect for mesh IDs, then use recipe with preview or build. Without a GLB, start with white. Use texture for a tileable material.",
    )


def check_args(action, data):
    need(isinstance(data, dict), "Arguments must be a JSON object")
    spec = schema(action)
    fields = spec["properties"]
    bad = set(data) - set(fields)
    need(not bad, "Unknown argument " + ", ".join(sorted(bad)))
    for k in spec["required"]:
        need(k in data, "Missing argument " + k)
    for k, v in data.items():
        p = fields[k]
        kind = p.get("type")
        if kind == "string":
            need(isinstance(v, str) and v.strip(), "Expected a nonempty string for " + k)
        elif kind == "array":
            need(
                isinstance(v, list) and all(isinstance(i, str) and i.strip() for i in v),
                "Expected an array of strings for " + k,
            )
        elif kind == "boolean":
            need(type(v) is bool, k + " must be a boolean")
        elif kind == "object" or "$ref" in p:
            need(isinstance(v, dict), k + " must be an object")
        elif kind == "integer":
            need(type(v) is int, k + " must be an integer")
        elif kind == "number":
            need(type(v) in (int, float) and p["minimum"] <= v <= p["maximum"], k + " is out of range")
        if "enum" in p:
            need(v in p["enum"], "Invalid argument " + k)
    need(not ("recipe" in data and "profile" in data), "Choose either recipe or profile")
    if data.get("bs_only"):
        need(
            not (
                data.get("select")
                or data.get("force")
                or data.get("sam")
                or data.get("plugin_mode") == "merge"
                or data.get("pbr_mode") == "convert"
            ),
            "BS only cannot be combined with selected colors, force, SAM, merge or shader conversion",
        )
    if "recipe" in data:
        need(isinstance(data["recipe"], (str, dict)), "recipe must be an object or a local JSON file path")


def local_file(path, root):
    need(
        isinstance(path, str) and path.strip() and not path.startswith(("\\\\", "//")),
        "Paths must point to the local file system",
    )
    p = Path(path)
    if not p.is_absolute():
        p = Path(root) / p
    p = p.resolve()
    need(not str(p).startswith(("\\\\", "//")), "Use a local path")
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
    need(pr.views or only, "No mesh to display. Check the source NIF.")
    wanted = [v for v in a.variants if a.chosen[v.uid]]
    if not wanted and not a.cfg.select:
        wanted = a.variants
    if options.get("original"):
        wanted = [None] + wanted
    need(wanted, "Selected color is disabled. Set force to true if needed.")
    target = destination(a, "Preview")
    files = []
    interim = target.parent / (".cf_preview_" + uuid.uuid4().hex)
    interim.mkdir()
    try:
        for v in wanted:
            uid = v.uid if v else "original"
            a.log("Rendering " + uid)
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
                        name=a.labels[uid] if v else "Original",
                        view="back" if i else "front",
                        file=str(target / path.name),
                    )
                )
        dump(interim / "Mapping.json", a.profile())
        dump(interim / "Preview.json", dict(files=files, omitted=pr.omitted, warnings=a.warnings))
        a.check()
        interim.rename(target)
    finally:
        if interim.exists():
            shutil.rmtree(interim, ignore_errors=True)
    return dict(
        directory=str(target),
        files=files,
        profile=str(target / "Mapping.json"),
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
        report=str(target / "Analysis.json"),
        profile=str(target / "Mapping.json"),
        warnings=a.warnings,
    )
    if not scan:
        rep = json.loads((target / "BuildReport.json").read_text(encoding="utf8"))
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
            validation=str(target / "BuildReport.json"),
            previews=[str(target / n) for n in rep["stats"].get("previews", [])],
        )
        backup = target / "Shared_BS_Backup_Only.zip"
        result["bsArchive"] = str(backup) if backup.is_file() else None
        if "sam" in rep["stats"]:
            archive = rep["stats"]["sam"].get("archive")
            result["sam"] = str(target / archive) if archive else None
    return result


def execute(request, root=None, log=lambda s: None, check=lambda: None):
    need(isinstance(request, dict), "The request must be an object")
    args = dict(request)
    act = args.pop("action", "")
    need(isinstance(act, str) and act in DESCRIPTION, "Valid actions are " + ", ".join(DESCRIPTION))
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
                "No colors enabled. Select colors or use bs_only to export just the shared projects.",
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
            instructions="Local tools. Use absolute paths. Start with inspect to get IDs. Preview, build and PBR tools write to new subfolders. No mods are installed or deleted.",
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
