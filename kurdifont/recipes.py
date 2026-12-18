"""How each Kurdish letter is built from the Arabic letters of the same font.

Sorani alphabet:  ئ ا ب پ ت ج چ ح خ د ر ڕ ز ژ س ش ع غ ف ڤ ق ک گ ل ڵ م ن ھ ە و ۆ ی ێ
Kurmanji (Arabic script) uses the same set.

kind:
  redot  - remove the template's dots, add a 3-dot cluster in their place
  v      - (optionally remove dots) and add the Kurdish small "v" mark
  copy   - reuse the template outlines (possibly mixing forms of two letters)
  keheh  - Kurdish/Persian kaf (Arabic kaf with the inner hamza-mark removed
           when the design allows it)
  gaf    - keheh + an extra parallel stroke

sources: form -> (template codepoint, template form); missing keys default to
the recipe template and the same form.  Forms: base isol init medi fina.
"""

RIGHT_JOINING = ("base", "isol", "fina")
ALL_FORMS = ("base", "isol", "init", "medi", "fina")

RECIPES = [
    # --- dots -------------------------------------------------------------
    dict(cp=0x067E, name="peh", kind="redot", template=0x0628,
         cluster="down", align="top"),
    dict(cp=0x0686, name="tcheh", kind="redot", template=0x062C,
         cluster="down", align="center"),
    dict(cp=0x0698, name="jeh", kind="redot", template=0x0632,
         cluster="up", align="bottom", forms=RIGHT_JOINING),
    dict(cp=0x06A4, name="veh", kind="redot", template=0x0641,
         cluster="up", align="bottom"),
    # --- small v ------------------------------------------------------------
    dict(cp=0x0695, name="reh_v", kind="v", template=0x0631,
         where="below_head", x_ref=0x0632, forms=RIGHT_JOINING),
    dict(cp=0x06B5, name="lam_v", kind="v", template=0x0644,
         where="above_top", ligatures=True),
    dict(cp=0x06C6, name="oe", kind="v", template=0x0648,
         where="above_top", x_ref=0x0624, forms=RIGHT_JOINING),
    # ێ: dotless + v in isolated/final; keeps the two dots + v in initial/medial
    # (template may be a tuple: the first letter the font has is used; Persian
    #  fonts thus build ێ from their Persian ی and گ from their Persian ک)
    dict(cp=0x06CE, name="yeh_v", kind="v", template=(0x06CC, 0x064A),
         remove_dots={"base": True, "isol": True, "fina": True, "init": False, "medi": False},
         where={"base": "above_top", "isol": "above_top", "fina": "above_top",
                "init": "above_dots", "medi": "above_dots"}),
    # --- shapes reused --------------------------------------------------------
    dict(cp=0x06D5, name="ae", kind="copy", template=0x0647, forms=RIGHT_JOINING),
    # ی: dotless in isolated/final. Made from ى; fonts without ى use ي with the
    # two dots below removed. A font whose own ی is dotted is repaired the same way.
    dict(cp=0x06CC, name="farsi_yeh", kind="copy", template=(0x0649, 0x064A),
         sources={"init": (0x064A, "init"), "medi": (0x064A, "medi")},
         strip_below=("base", "isol", "fina")),
    # ھ: two-eyed heh. Isolated/final are made from the initial/medial heh with
    # the left connecting stroke trimmed off.
    dict(cp=0x06BE, name="heh_doachashmee", kind="copy", template=0x0647,
         sources={"base": (0x0647, "init"), "isol": (0x0647, "init"), "fina": (0x0647, "medi")},
         trim=("base", "isol", "fina")),
    # --- kaf family ---------------------------------------------------------
    dict(cp=0x06A9, name="keheh", kind="keheh", template=0x0643),
    dict(cp=0x06AF, name="gaf", kind="gaf", template=(0x06A9, 0x0643)),
]

# Arabic Presentation Forms for legacy (non-OpenType) applications.
PRESENTATION_FORMS = {
    0x067E: {"isol": 0xFB56, "fina": 0xFB57, "init": 0xFB58, "medi": 0xFB59},
    0x0686: {"isol": 0xFB7A, "fina": 0xFB7B, "init": 0xFB7C, "medi": 0xFB7D},
    0x0698: {"isol": 0xFB8A, "fina": 0xFB8B},
    0x06A4: {"isol": 0xFB6A, "fina": 0xFB6B, "init": 0xFB6C, "medi": 0xFB6D},
    0x06A9: {"isol": 0xFB8E, "fina": 0xFB8F, "init": 0xFB90, "medi": 0xFB91},
    0x06AF: {"isol": 0xFB92, "fina": 0xFB93, "init": 0xFB94, "medi": 0xFB95},
    0x06CC: {"isol": 0xFBFC, "fina": 0xFBFD, "init": 0xFBFE, "medi": 0xFBFF},
    0x06C6: {"isol": 0xFBD9, "fina": 0xFBDA},
    0x06BE: {"isol": 0xFBAA, "fina": 0xFBAB, "init": 0xFBAC, "medi": 0xFBAD},
}

# Kurdish (Sorani in Iraq) writes Arabic-Indic digits ٠١٢٣٤٥٦٧٨٩; Persian-only
# fonts may only have the Extended forms ۰۱۲۳۴۵۶۷۸۹.
ARABIC_DIGITS = range(0x0660, 0x066A)
PERSIAN_DIGITS = range(0x06F0, 0x06FA)
DIGITS_SAME_SHAPE = (0, 1, 2, 3, 7, 8, 9)

KURDISH_LETTERS = "ئابپتجچحخدرڕزژسشعغفڤقکگلڵمنھەوۆیێ"
SAMPLE_TEXT = [
    "ئ ا ب پ ت ج چ ح خ د ر ڕ ز ژ س ش ع غ ف ڤ ق ک گ ل ڵ م ن ھ ە و ۆ ی ێ",
    "کوردستان، ھەولێر، سلێمانی، دهۆک، کەرکووک",
    "زمانی کوردی زمانێکی جوانە و پیتەکانی ڕ ڵ ۆ ێ ژ ڤ گ چ پ تایبەتن",
    "بەڕێز، ئەمڕۆ ڕۆژێکی خۆشە. ڵا ـڵـ گوڵ، پێنووس، چیرۆک، ژیان، ڤیان",
    "١٢٣٤٥٦٧٨٩٠  ؟ ، ؛ « »",
]
