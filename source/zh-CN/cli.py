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
        description="ColorForge SSE 服装补色助手 · 按输入动态发现配色，输出共用 BodySlide 工程，可选独立补丁或同名合并副本"
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "action", choices=["scan", "build", "doctor", "preview", "ai", "mcp", "schema", "catalog"]
    )
    parser.add_argument("--request", help="ai 请求文件，省略则读取标准输入")
    parser.add_argument("--recipe", help="自定义配色、材质和图案 JSON")
    parser.add_argument("--pbr-mode", choices=["auto", "convert"], help="沿用原着色器或转为 True PBR")
    parser.add_argument("--mod", help="Mod 目录、ZIP、7Z、RAR 或插件文件")
    parser.add_argument(
        "--glb", action="append", dest="inputs", help="GLB、glTF 或同款不同配色目录，可重复传入"
    )
    parser.add_argument("--out", dest="output", help="输出父目录，自动创建独立子目录")
    parser.add_argument(
        "--plugin-mode",
        choices=["patch", "merge"],
        default="patch",
        help="patch 独立补丁，merge 合并至同名 ESP / ESL 副本，不写回原件",
    )
    parser.add_argument("--plugin", default="", help="同包多个插件时指定文件名或相对路径")
    parser.add_argument("--bodyslide", default="", help="可信的 BodySlide x64.exe 路径")
    parser.add_argument("--preset", default="", help="指定预设 XML，取首个 Preset")
    parser.add_argument("--no-build", action="store_true", help="用原包预刷模型分析，跳过实际重刷")
    parser.add_argument(
        "--bs-only", action="store_true", help="仅整理共用 BodySlide 工程，不增加装备或插件"
    )
    parser.add_argument("--bundle-meshes", action="store_true", help="将本次重刷的一套模型随补丁提供")
    parser.add_argument(
        "--resolution",
        type=int,
        choices=[256, 512, 1024, 2048, 4096, 8192],
        default=2048,
        help="底色最长边上限",
    )
    parser.add_argument("--alpha", choices=["original", "auto", "glb"], default="original")
    parser.add_argument("--sam", action="store_true", help="另存按网格分层的 SAM 染色包")
    parser.add_argument(
        "--no-bs-archive", dest="archive_bs", action="store_false", help="不另存共用工程备份"
    )
    parser.add_argument("--profile", help="加载之前分析/编辑的映射 JSON")
    parser.add_argument("--select", action="append", default=[], help="仅所选方案编号或名称。可重复")
    parser.add_argument("--force", action="store_true", help="勾选所有匹配的方案，包括原包已有项")
    parser.add_argument("--partial", action="store_true", help="允许未匹配形状沿用原材质")
    parser.add_argument("--prefix", default="", help="补丁标识，可用英数及下划线")
    parser.add_argument(
        "--json", dest="machine", action="store_true", help="标准输出只返回 JSON，日志输出至标准错误"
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
        parser.error("--plugin-mode merge 仅适用于生成配色的 build，不能与 --bs-only 同用")
    if bs_only and (act != "build" or args["select"] or args["force"] or args["sam"] or mode == "convert"):
        parser.error("--bs-only 只用于 build，不能同时要求选色、强制包含、SAM 或转换材质")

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
        parser.error("--recipe 与 --profile 请选择一个")
    if request:
        parser.error("--request 请配合 ai 使用")
    args["inputs"] = args["inputs"] or []
    for key in ["mod", "output"]:
        if not args[key]:
            parser.error("需要 --mod 和 --out，--glb 可选")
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
                if all(s["state"] == "无可用匹配" for s in a.status.values()):
                    raise Problem("没有找到可确认的匹配。请先 scan 或用图形界面手动指定。")
                if (c.select or c.plugin_mode == "merge") and not any(a.chosen.values()):
                    raise Problem("所选配色均为已有或疑似已有。确认要添加时可配合 --force。")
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
