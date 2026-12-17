"""Before/after HTML specimen (opens in any browser, fonts embedded)."""
from __future__ import annotations

import base64
import html
import os

from .recipes import RECIPES, SAMPLE_TEXT

ZWJ = "\u200d"

PARAGRAPH = ("زمانی کوردی یەکێکە لە زمانە ھیندۆ-ئەورووپییەکان. لە ھەرێمی کوردستان "
             "بە ئەلفوبێی عەرەبیی گۆڕدراو دەنووسرێت و پیتەکانی وەک ڕ، ڵ، ۆ، ێ، ە، "
             "پ، چ، ژ، ڤ، گ و ک تایبەتن بە کوردی. ئەم دەقە بۆ تاقیکردنەوەی فۆنتەکەیە.")


def _font_face(name: str, path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    fmt = "opentype" if ext == ".otf" else "truetype"
    data = base64.b64encode(open(path, "rb").read()).decode("ascii")
    return (f"@font-face{{font-family:'{name}';"
            f"src:url(data:font/{ext[1:]};base64,{data}) format('{fmt}');}}")


def write_specimen(original: str, converted: str, out_html: str, report=None) -> str:
    rows = []
    for r in RECIPES:
        ch = chr(r["cp"])
        dual = r.get("forms") is None
        forms = [ch, ch + ZWJ, ZWJ + ch + ZWJ, ZWJ + ch] if dual else [ch, "", "", ZWJ + ch]
        cells = "".join(f"<td>{html.escape(f)}</td>" for f in forms)
        status = ""
        if report:
            lr = next((x for x in report.letters if x.cp == r["cp"]), None)
            if lr:
                status = {"added": "زیادکرا ✔", "exists": "پێشتر هەبوو", "failed": "سەرکەوتوو نەبوو ✘", "skipped": "–"}[lr.status]
        rows.append(f"<tr><th>U+{r['cp']:04X}</th><td class='old'>{ch}</td>{cells}"
                    f"<td class='st'>{status}</td></tr>")
    notes = ""
    if report:
        items = []
        for lr in report.letters:
            for n in lr.notes:
                items.append(f"<li><b>{lr.char}</b> — {html.escape(n)}</li>")
        for w in report.warnings:
            items.append(f"<li>{html.escape(w)}</li>")
        if items:
            notes = "<h2>تێبینییەکان / Notes</h2><ul dir='ltr'>" + "".join(items) + "</ul>"
    samples = "".join(f"<p>{html.escape(s)}</p>" for s in SAMPLE_TEXT)
    fam = html.escape(report.family if report else "")
    doc = f"""<!DOCTYPE html>
<html lang="ckb" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pescheng Font specimen – {fam}</title>
<style>
{_font_face('KF-Original', original)}
{_font_face('KF-Kurdish', converted)}
body{{font-family:system-ui,sans-serif;margin:0;background:#f6f6f4;color:#1d1d1b}}
header{{background:#1d3b2a;color:#fff;padding:18px 24px}}
header h1{{margin:0;font-size:22px}} header p{{margin:4px 0 0;opacity:.8}}
main{{max-width:1100px;margin:auto;padding:16px}}
section{{background:#fff;border-radius:10px;padding:16px 20px;margin:14px 0;box-shadow:0 1px 3px #0001}}
h2{{font-size:17px;margin:0 0 10px}}
.k{{font-family:'KF-Kurdish';}} .o{{font-family:'KF-Original';}}
table{{border-collapse:collapse;width:100%}}
td,th{{border-bottom:1px solid #eee;padding:6px;text-align:center}}
td{{font-family:'KF-Kurdish';font-size:40px}} td.old{{font-family:'KF-Original';color:#b33}}
td.st{{font-family:system-ui;font-size:13px}} th{{font-size:12px;color:#666;font-weight:normal}}
.cmp{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}
.cmp div{{font-size:26px;line-height:1.9}}
.big p{{font-size:34px;line-height:1.8;margin:.2em 0}}
label{{font-size:13px;color:#666}}
@media(max-width:700px){{.cmp{{grid-template-columns:1fr}}td{{font-size:28px}}}}
</style></head><body>
<header><h1>{fam}</h1><p>پێش و دوای گۆڕین — Before / after Kurdish conversion</p></header>
<main>
<section><h2>پیتە کوردییەکان — شێوەکان (تاک · سەرەتا · ناوەڕاست · کۆتایی)</h2>
<table><tr><th></th><th>فۆنتی ڕەسەن</th><th>تاک</th><th>سەرەتا</th><th>ناوەڕاست</th><th>کۆتایی</th><th></th></tr>
{''.join(rows)}</table></section>
<section class="big k"><h2 style="font-family:system-ui">نموونەی دەق</h2>{samples}</section>
<section><h2>بەراورد — ڕەسەن / کوردی</h2><div class="cmp">
<div class="o"><label style="font-family:system-ui">ڕەسەن / Original</label><br>{html.escape(PARAGRAPH)}</div>
<div class="k"><label style="font-family:system-ui">کوردی / Kurdish</label><br>{html.escape(PARAGRAPH)}</div>
</div></section>
<section><h2>عەرەبی (دەبێت وەک خۆی بێت) — Arabic must be unchanged</h2><div class="cmp">
<div class="o">بسم الله الرحمن الرحيم — لا إله إلا الله — كتب قلم ثلج</div>
<div class="k">بسم الله الرحمن الرحيم — لا إله إلا الله — كتب قلم ثلج</div>
</div></section>
{('<section>' + notes + '</section>') if notes else ''}
</main></body></html>"""
    with open(out_html, "w", encoding="utf-8") as f:
        f.write(doc)
    return out_html
