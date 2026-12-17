"""Render shaped text to a PIL image (HarfBuzz + FreeType), used by the GUI
preview. Works the same on Windows, macOS and Linux, independent of the
system's own text engine."""
from __future__ import annotations

from fontTools.misc.transform import Transform
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont


def _bidi_class(ch):
    o = ord(ch)
    if 0x0660 <= o <= 0x0669 or 0x06F0 <= o <= 0x06F9:
        return "AN"                        # Arabic-Indic number
    if 0x0590 <= o <= 0x08FF or 0xFB1D <= o <= 0xFDFF or 0xFE70 <= o <= 0xFEFF:
        return "R"
    if ch.isalnum():
        return "L"
    return "N"


def bidi_runs(line):
    """Split a line into (text, is_rtl) runs in *visual* order (simplified UBA:
    numbers act as R for neutrals, LTR runs keep their internal order)."""
    cls = [_bidi_class(ch) for ch in line]
    strong = [c for c in cls if c in ("L", "R")]
    para_rtl = (strong[0] == "R") if strong else False
    as_dir = {"R": "R", "AN": "R", "L": "L"}
    resolved = []
    for i, c in enumerate(cls):
        if c != "N":
            resolved.append(c)
            continue
        prev = next((as_dir[cls[j]] for j in range(i - 1, -1, -1) if cls[j] != "N"),
                    "R" if para_rtl else "L")
        nxt = next((as_dir[cls[j]] for j in range(i + 1, len(cls)) if cls[j] != "N"),
                   "R" if para_rtl else "L")
        resolved.append(prev if prev == nxt else ("R" if para_rtl else "L"))
    runs = []
    for ch, c in zip(line, resolved):
        if runs and runs[-1][1] == c:
            runs[-1][0] += ch
        else:
            runs.append([ch, c])
    if not para_rtl:
        return [(t, c == "R") for t, c in runs], False
    # RTL paragraph: consecutive LTR/number runs form a block kept in logical
    # order; blocks and RTL runs are reversed.
    blocks = []
    for t, c in runs:
        if c != "R" and blocks and blocks[-1][0] == "ltr":
            blocks[-1][1].append((t, False))
        elif c != "R":
            blocks.append(["ltr", [(t, False)]])
        else:
            blocks.append(["rtl", [(t, True)]])
    blocks.reverse()
    return [r for _, rs in blocks for r in rs], True


def render_text(font_path: str, text: str, size: int = 44, width: int = 900,
                lang: str = "ckb", margin: int = 16, line_gap: float = 1.7):
    import uharfbuzz as hb
    from fontTools.pens.freetypePen import FreeTypePen
    from PIL import Image

    font = TTFont(font_path)
    gs = font.getGlyphSet()
    order = font.getGlyphOrder()
    upm = font["head"].unitsPerEm
    face = hb.Face(hb.Blob.from_file_path(font_path))
    hbf = hb.Font(face)
    s = size / upm
    line_h = size * line_gap
    lines = text.split("\n")
    height = int(line_h * len(lines) + margin * 2)
    pen = FreeTypePen(gs)
    shaped_lines = []
    for line in lines:
        runs, para_rtl = bidi_runs(line)
        shaped = []
        for txt, rtl in runs:
            buf = hb.Buffer()
            buf.add_str(txt)
            buf.direction = "rtl" if rtl else "ltr"
            buf.script = "Arab" if rtl else "Latn"
            buf.language = lang
            hb.shape(hbf, buf, {})
            shaped.append(buf)
        units = sum(p.x_advance for b in shaped for p in b.glyph_positions)
        shaped_lines.append((shaped, para_rtl, units))
    widest = max((u for *_, u in shaped_lines), default=1) or 1
    s = min(s, (width - 2 * margin) / widest)      # shrink long lines to fit
    line_h = s * upm * line_gap
    height = int(line_h * len(lines) + margin * 2)
    for i, (shaped, para_rtl, units) in enumerate(shaped_lines):
        total = units * s
        x = (width - margin - total) if para_rtl else margin
        baseline = height - margin - (i + 0.72) * line_h
        for buf in shaped:
            for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
                gx = x + pos.x_offset * s
                gy = baseline + pos.y_offset * s
                gs[order[info.codepoint]].draw(TransformPen(pen, Transform(s, 0, 0, s, gx, gy)))
                x += pos.x_advance * s
    img = pen.image(width=width, height=height, contain=False)
    # FreeTypePen gives an alpha mask: put black ink on white paper
    bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
    ink = Image.new("RGBA", img.size, (20, 20, 20, 255))
    bg.paste(ink, (0, 0), img.getchannel("A") if img.mode == "RGBA" else img)
    return bg.convert("RGB")
