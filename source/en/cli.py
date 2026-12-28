"""Command-line interface. UTF-8 logs and machine-readable scan/export reports."""

from pathlib import Path
import sys

if not getattr(sys, "frozen", False):
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here / "deps"), str(here / "qtenv")]
import argparse, json, traceback
from studio.project import Project, Config
from studio.build import export
from studio.bs import autodetect
from studio.files import Problem
from studio import __version__, api


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if stream and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        description="ColorForge SSE · Discover outfit colors, share BodySlide projects and export a separate patch or a merged plugin copy."
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "action", choices=["scan", "build", "doctor", "preview", "ai", "mcp", "schema", "catalog"]
    )
    parser.add_argument("--request", help="JSON request file for ai. Defaults to standard input")
    parser.add_argument("--recipe", help="Custom color, material and pattern recipe JSON")
    parser.add_argument(
        "--pbr-mode", choices=["auto", "convert"], help="Keep the original shaders or convert to True PBR"
    )
    parser.add_argument("--mod", help="Mod folder, ZIP, 7Z, RAR or plugin file")
    parser.add_argument(
        "--glb",
        action="append",
        dest="inputs",
        help="GLB, glTF or directory with color variants. May be repeated",
    )
    parser.add_argument("--out", dest="output", help="Parent directory for a new output folder")
    parser.add_argument(
        "--plugin-mode",
        choices=["patch", "merge"],
        default="patch",
        help="patch adds a separate ESP. merge writes a copy with the original ESP or ESL filename and keeps the source intact",
    )
    parser.add_argument(
        "--plugin", default="", help="Plugin filename or relative path in a multi-plugin mod"
    )
    parser.add_argument("--bodyslide", default="", help="Trusted BodySlide x64.exe path")
    parser.add_argument("--preset", default="", help="Preset XML. Uses the first Preset entry")
    parser.add_argument(
        "--no-build", action="store_true", help="Use meshes from the source mod without rebuilding"
    )
    parser.add_argument(
        "--bs-only",
        action="store_true",
        help="Export only the shared BodySlide projects without adding a plugin or items",
    )
    parser.add_argument("--bundle-meshes", action="store_true", help="Include one set of built meshes")
    parser.add_argument(
        "--resolution",
        type=int,
        choices=[256, 512, 1024, 2048, 4096, 8192],
        default=2048,
        help="Maximum long edge of the base texture in pixels",
    )
    parser.add_argument("--alpha", choices=["original", "auto", "glb"], default="original")
    parser.add_argument(
        "--sam", action="store_true", help="Write a separate SAM package with per-mesh dye layers"
    )
    parser.add_argument(
        "--no-bs-archive", dest="archive_bs", action="store_false", help="Skip the shared project backup"
    )
    parser.add_argument("--profile", help="Use a saved mapping JSON file")
    parser.add_argument(
        "--select", action="append", default=[], help="Choose a color by ID or name. May be repeated"
    )
    parser.add_argument(
        "--force", action="store_true", help="Include all matched colors, including existing ones"
    )
    parser.add_argument(
        "--partial", action="store_true", help="Keep original materials for unmatched shapes"
    )
    parser.add_argument("--prefix", default="", help="Plugin prefix (letters, digits and underscores)")
    parser.add_argument(
        "--json", dest="machine", action="store_true", help="Write only JSON to stdout and log to stderr"
    )
    args = vars(parser.parse_args(argv))
    act = args.pop("action")
    request = args.pop("request")
    recipe = args.pop("recipe")
    mode = args.pop("pbr_mode")
    profile = args.pop("profile")
    machine = args.pop("machine")
    bs_only = args.pop("bs_only")
    if args["plugin_mode"] == "merge" and (act != "build" or bs_only):
        parser.error("--plugin-mode merge requires a color build and is incompatible with --bs-only")
    if bs_only and (act != "build" or args["select"] or args["force"] or args["sam"] or mode == "convert"):
        parser.error(
            "--bs-only requires build and cannot be combined with selection, force, SAM or shader conversion"
        )

    def log(s):
        print(s, flush=True, file=sys.stderr if machine else sys.stdout)

    def diagnostics(s):
        print(s, flush=True, file=sys.stderr)

    if act == "mcp":
        return api.serve(log=diagnostics)
    if act in ("schema", "catalog"):
        print(json.dumps(api.json_schema() if act == "schema" else api.catalog(), ensure_ascii=False))
        return 0
    if act == "ai":
        try:
            path = Path(request).resolve() if request and request != "-" else None
            data = json.loads(
                path.read_text(encoding="utf-8-sig") if path else sys.stdin.read().lstrip("\ufeff")
            )
            print(
                json.dumps(
                    api.execute(data, path.parent if path else Path.cwd(), diagnostics), ensure_ascii=False
                )
            )
            return 0
        except Exception as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
            return 2
    if act == "doctor":
        import ispc_texcomp, lz4.frame, DracoPy, numpy, PIL, PySide6
        from PySide6.QtCore import qVersion
        from gui import self_check

        print(
            json.dumps(
                {
                    "version": __version__,
                    "bodyslide": autodetect(),
                    "PIL": PIL.__version__,
                    "numpy": numpy.__version__,
                    "bc7": ispc_texcomp.__version__,
                    "qt": qVersion(),
                    "ui": self_check(),
                    "pyside": PySide6.__version__,
                    "draco": bool(DracoPy.decode),
                    "lz4": bool(lz4.frame.decompress),
                },
                ensure_ascii=False,
            )
        )
        return 0
    if recipe and profile:
        parser.error("Choose either --recipe or --profile")
    if request:
        parser.error("Use --request with the ai command")
    args["inputs"] = args["inputs"] or []
    for key in ["mod", "output"]:
        if not args[key]:
            parser.error("--mod and --out are required. --glb is optional")
    try:
        c = Config(**args)
        with Project(c, log) as a:
            a.analyze()
            api.configure(a, recipe, profile, mode=mode)
            if bs_only:
                api.only_bs(a)
            for v in a.variants:
                st = a.status[v.uid]
                log(
                    f"{v.uid}  {a.labels[v.uid]}  {st['state']}  {st['matched']}/{st['total']}"
                    + ("  ✓" if a.chosen[v.uid] else "")
                )
            if act == "build" and not bs_only:
                if all(s["state"] == "No match" for s in a.status.values()):
                    raise Problem("No confirmed matches. Run scan or assign materials in the desktop app.")
                if (c.select or c.plugin_mode == "merge") and not any(a.chosen.values()):
                    raise Problem(
                        "The selected colors already exist or may be duplicates. Use --force to include them."
                    )
            result = (
                api.previews(a, {})
                if act == "preview"
                else api.build_info(a, export(a, act == "scan"), act == "scan")
            )
            result["ok"] = True
            print(json.dumps(result, ensure_ascii=False))
        return 0
    except Exception as exc:
        if not isinstance(exc, Problem):
            traceback.print_exc(file=sys.stderr)
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())
