"""python example.py <ColorForgeCLI.exe> <outfit folder/archive> [preview output directory]"""
import json
import sys
import subprocess
from pathlib import Path

def call(exe, **request):
    result = subprocess.run(
        [str(exe), "ai"], input=json.dumps(request,ensure_ascii=False).encode("utf-8"), stdout=subprocess.PIPE
    )
    data=json.loads(result.stdout.decode("utf-8-sig"))
    if result.returncode or not data.get("ok"):
        raise RuntimeError(data.get("error", "ColorForge error"))
    return data

if __name__=="__main__":
    exe=Path(sys.argv[1]).resolve()
    mod=str(Path(sys.argv[2]).resolve())
    project=call(exe,action="inspect",mod=mod,anchors=True)
    for uid,slot in project["slots"].items():
        print(uid,slot["name"],slot["uv"])
    if len(sys.argv)>3:
        uid=next((u for u,t in project["slots"].items() if t["visible"]),next(iter(project["slots"])))
        x,y=project["slots"][uid]["uv"]
        design={"name":"Frost","default":{"preset":"silk","color":"#304A70"},
            "overrides":{uid:{"patterns":[{"kind":"snow","size":.11,"x":x,"y":y,"color":"#B5DFEC","effect":"stitch"}]}}}
        result=call(exe,action="preview",mod=mod,output=str(Path(sys.argv[3]).resolve()),
            outline=[uid],recipe={"looks":[design]})
        print(json.dumps(result,ensure_ascii=False,indent=2))

