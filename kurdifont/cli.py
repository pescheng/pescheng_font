"""Command line interface:  python -m kurdifont FONT [FONT ...] [options]"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

from . import __version__
from .builder import ConversionError, Options, convert


def _parse_instance(s: str):
    out = {}
    for part in filter(None, (s or "").split(",")):
        k, v = part.split("=")
        out[k.strip()] = float(v)
    return out


def output_path(src: str, out_dir: str | None, suffix: str) -> str:
    base, ext = os.path.splitext(os.path.basename(src))
    base = base.split("[")[0]
    tag = suffix.replace(" ", "") or "Kurdish"
    if "-" in base:
        fam, style = base.split("-", 1)
        name = f"{fam}{tag}-{style}"
    else:
        name = f"{base}-{tag}"
    return os.path.join(out_dir or os.path.dirname(os.path.abspath(src)), name + ext.lower())


def text_main(argv) -> int:
    from .legacy import ENCODINGS, convert_file
    p = argparse.ArgumentParser(prog="kurdifont text",
                                description="Convert Ali-K / Ali-Web / Dylan / Zarnegar text "
                                            "(.txt or .docx) to Unicode Kurdish")
    p.add_argument("input")
    p.add_argument("output")
    p.add_argument("--encoding", choices=list(ENCODINGS), help="default: detect from font names (docx) / alik")
    p.add_argument("--font", default="", help="replace the old font names with this font (docx)")
    p.add_argument("--all", action="store_true", help="convert every run, not only runs in legacy fonts")
    a = p.parse_args(argv)
    print(convert_file(a.input, a.output, a.encoding, a.font, a.all))
    return 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "text":
        return text_main(argv[1:])
    p = argparse.ArgumentParser(
        prog="kurdifont",
        description="Add full Kurdish (Sorani/Kurmanji) support to Arabic and Persian fonts "
                    "(پ چ ژ ڤ ڕ ڵ ۆ ێ ە ی ک گ ھ) – keeps Arabic exactly as it was.")
    p.add_argument("fonts", nargs="+", help="TTF/OTF files or folders")
    p.add_argument("-o", "--output", help="output file (one input) or folder")
    p.add_argument("--suffix", default="Kurdish", help="added to the family name (default: Kurdish)")
    p.add_argument("--family-name", help="new family name (overrides --suffix)")
    p.add_argument("--keheh", choices=["auto", "arabic", "persian"], default="auto",
                   help="shape of ک/گ: auto (default), arabic (keep ك shape), persian (remove inner mark)")
    p.add_argument("--instance", default="", help="variable fonts: axis values, e.g. wght=700,wdth=100")
    p.add_argument("--only", help="only these letters, e.g. \"ڕڵۆێ\"")
    p.add_argument("--kurdish-heh", choices=["locl", "always", "off"], default="locl",
                   help="draw ه as ھ in Kurdish text: locl = only text tagged Kurdish (default)")
    p.add_argument("--arabic-yeh", choices=["locl", "always", "off"], default="locl",
                   help="draw Arabic ي as Kurdish ی (no dots at word end): locl = Kurdish-tagged text (default)")
    p.add_argument("--naming", choices=["pescheng", "suffix"], default="pescheng",
                   help="pescheng (default): Pescheng 01, 02, … in order; suffix: '<family> Kurdish'")
    p.add_argument("--no-collision-fix", action="store_true",
                   help="do not space apart letters whose strokes reach into the letter before")
    p.add_argument("--no-latin", action="store_true", help="do not add Kurmanji Latin ç ê î ş û")
    p.add_argument("--allow-restricted", action="store_true",
                   help="convert even if the font's licence flags forbid it (only for your own fonts)")
    p.add_argument("--donor", help="borrow letters from this font (e.g. a Persian font for ک گ)")
    p.add_argument("--donor-letters", default="کگ", help="letters to borrow (default: کگ)")
    p.add_argument("--legacy", choices=["alik", "aliweb", "dylan"],
                   help="the input is an old non-Unicode Kurdish font (Ali-K…): re-encode it")
    p.add_argument("--static", action="store_true",
                   help="variable fonts: make a static instance instead of keeping them variable")
    p.add_argument("--v-scale", type=float, default=1.0, help="size of the synthetic Kurdish v mark")
    p.add_argument("--v-gap", type=float, default=1.0, help="distance of the v from the letter (×)")
    p.add_argument("--keep-names", action="store_true", help="do not rename the font family")
    p.add_argument("--no-legacy-forms", action="store_true",
                   help="do not map Arabic Presentation Forms for old programs")
    p.add_argument("--no-vmetrics-fix", action="store_true", help="never change usWinAscent/Descent")
    p.add_argument("--web", action="store_true", help="also write WOFF2/WOFF + CSS for websites")
    p.add_argument("--autohint", action="store_true",
                   help="re-hint the whole font with ttfautohint (static TrueType only)")
    p.add_argument("--specimen", action="store_true", help="also write a before/after HTML page")
    p.add_argument("--no-verify", action="store_true", help="skip the HarfBuzz self-test")
    p.add_argument("--report", help="write a JSON report here")
    p.add_argument("--version", action="version", version=f"Pescheng Font (kurdifont {__version__})")
    a = p.parse_args(argv)

    files = []
    for f in a.fonts:
        if os.path.isdir(f):
            files += sorted(sum((glob.glob(os.path.join(f, "*." + e)) for e in ("ttf", "otf", "woff", "woff2")), []))
        else:
            files.append(f)
    if not files:
        p.error("no font files found")

    opt = Options(suffix=a.suffix, family_name=a.family_name, keheh=a.keheh,
                  instance=_parse_instance(a.instance),
                  only={ord(c) for c in a.only} if a.only else None,
                  legacy_forms=not a.no_legacy_forms, fix_vmetrics=not a.no_vmetrics_fix,
                  v_scale=a.v_scale, v_gap=a.v_gap, rename=not a.keep_names,
                  kurdish_heh=a.kurdish_heh, arabic_yeh=a.arabic_yeh,
                  fix_collisions=not a.no_collision_fix, latin=not a.no_latin,
                  allow_restricted=a.allow_restricted,
                  donor=a.donor, donor_letters=a.donor_letters, keep_variable=not a.static,
                  legacy=a.legacy)
    reports, failed = [], 0
    for src in files:
        if len(files) == 1 and a.output and not os.path.isdir(a.output):
            dst = a.output
        else:
            if a.output:
                os.makedirs(a.output, exist_ok=True)
            dst = output_path(src, a.output, a.suffix)
        print(f"\n▶ {src}")
        fopt = opt
        if a.naming == "pescheng" and not a.family_name and not a.keep_names:
            from dataclasses import replace
            from fontTools.ttLib import TTFont
            from . import naming
            store = naming.load_store()
            base = naming.base_family(TTFont(src, lazy=True))
            num = naming.assign(store, base)
            naming.save_store(store)
            fopt = replace(opt, family_name=naming.family_name(num), replace_family=base)
            if not (len(files) == 1 and a.output and not os.path.isdir(a.output)):
                style = os.path.splitext(os.path.basename(src))[0].split("[")[0]
                style = style.split("-", 1)[1] if "-" in style else "Regular"
                dst = os.path.join(os.path.dirname(dst), f"Pescheng{num:02d}-{style}"
                                   + os.path.splitext(dst)[1])
        try:
            rep = convert(src, dst, fopt, log=lambda m: print("  " + m))
        except ConversionError as e:
            print(f"  ✘ {e}")
            failed += 1
            continue
        print(rep.summary())
        print(f"  → {dst}")
        if a.autohint:
            from .webfont import autohint
            print("  " + autohint(dst))
        if a.web:
            from .webfont import export_web
            for f in export_web(dst, a.output if a.output and os.path.isdir(a.output) else None):
                print(f"  web → {f}")
        if not a.no_verify:
            from .verify import verify
            problems = verify(src, dst, opt.instance, legacy=bool(opt.legacy),
                              arabic_check="always" not in (opt.kurdish_heh, opt.arabic_yeh))
            print("  self-test: " + ("OK ✔" if not problems else "\n    ".join([""] + problems)))
        if a.specimen:
            from .specimen import write_specimen
            html_path = os.path.splitext(dst)[0] + "-specimen.html"
            write_specimen(src, dst, html_path, rep)
            print(f"  specimen → {html_path}")
        reports.append({"input": src, "output": dst, "family": rep.family,
                        "new_glyphs": rep.new_glyph_count, "warnings": rep.warnings,
                        "letters": [{"char": l.char, "codepoint": f"U+{l.cp:04X}", "status": l.status,
                                     "glyphs": l.glyphs, "notes": l.notes} for l in rep.letters]})
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            json.dump(reports, f, ensure_ascii=False, indent=2)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
