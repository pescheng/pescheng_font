import json, os
import sys
HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(HERE, "..", "kurdifont")
CDN = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/"
t = open(os.path.join(HERE, "ui-template.html"), encoding="utf-8").read()
src = {f: open(os.path.join(PKG, f), encoding="utf-8").read()
       for f in sorted(os.listdir(PKG)) if f.endswith(".py") and f not in ("app.py", "preview.py")}
blob = json.dumps(src, ensure_ascii=False).replace("<", "\\u003c")
web = t.replace("__PYSRC__", blob).replace("__MODE__", "pyodide").replace("__PYO__", CDN)
open(os.path.join(HERE, "kurdifont-web.html"), "w", encoding="utf-8").write(web)
local = t.replace("__PYSRC__", "{}").replace("__MODE__", "local").replace("__PYO__", "")
open(os.path.join(PKG, "ui.html"), "w", encoding="utf-8").write(local)
print("web", len(web)//1024, "KB · local", len(local)//1024, "KB")
