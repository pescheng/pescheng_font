"""One API for the interface: used by the browser version (Pyodide worker) and
by the desktop app's local server, so both behave exactly the same."""
from __future__ import annotations

import json
import os
import shutil
import tempfile

from .builder import ConversionError, Options, convert
from .cli import output_path
from .legacy import convert_docx
from .webfont import autohint, export_web


def options_from(o: dict, donor_path: str = "") -> Options:
    return Options(suffix=o.get("suffix") or "Kurdish", family_name=o.get("family") or None,
                   keheh=o.get("keheh", "auto"), kurdish_heh=o.get("heh", "locl"),
                   latin=o.get("latin", True), keep_variable=o.get("variable", True),
                   rename=o.get("rename", True), legacy=o.get("legacy") or None,
                   donor=donor_path or None, v_scale=float(o.get("vscale", 1)),
                   v_gap=float(o.get("vgap", 1)), allow_restricted=bool(o.get("allow")))


def convert_api(opts: dict, src: str, name: str, donor_path: str = "", out_dir: str = "",
                selftest: bool = False) -> dict:
    out_dir = out_dir or tempfile.mkdtemp(prefix="kurdifont-")
    for d in (out_dir, os.path.join(out_dir, "web")):
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d, exist_ok=True)
    opt = options_from(opts, donor_path)
    if name.lower().endswith((".woff", ".woff2")):        # web font in -> desktop font out
        from fontTools.ttLib import TTFont
        name = name.rsplit(".", 1)[0] + (".otf" if "CFF " in TTFont(src, lazy=True) else ".ttf")
    dst = output_path(name, out_dir, opt.suffix)
    try:
        rep = convert(src, dst, opt, log=lambda *a: None)
    except ConversionError as e:
        return {"error": str(e)}
    notes = []
    if opts.get("autohint"):
        notes.append(autohint(dst))
    paths = {"font": dst}
    for f in export_web(dst, os.path.join(out_dir, "web")):
        paths[f.rsplit(".", 1)[1]] = f
    paths.pop("woff", None)
    test = ""
    if selftest:
        try:
            from .verify import verify
            probs = verify(src, dst, opt.instance, legacy=bool(opt.legacy))
            test = "تاقیکردنەوە ✔" if not probs else "تاقیکردنەوە: " + "؛ ".join(probs)
        except Exception as e:     # uharfbuzz missing etc.
            test = ""
    lic = rep.license
    return {"paths": paths, "outname": os.path.basename(dst), "family": rep.family,
            "profile": rep.profile, "count": rep.new_glyph_count, "selftest": test,
            "warnings": rep.warnings + notes,
            "license": {"kind": lic.kind, "level": lic.level, "messages": lic.messages} if lic else None,
            "letters": [{"ch": l.char, "st": l.status, "notes": l.notes} for l in rep.letters]}


# --- entry points for the Pyodide worker (strings in, JSON string out) -------
def k_convert(js_opts: str, src: str, name: str, donor: str = "") -> str:
    return json.dumps(convert_api(json.loads(js_opts), src, name, donor, "/tmp/out"))


def k_docx(src: str, dst: str, enc: str = "", font: str = "") -> str:
    return json.dumps(convert_docx(src, dst, enc or None, font))
