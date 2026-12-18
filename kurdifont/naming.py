"""Pescheng naming: every converted family gets the next number in order –
Pescheng 01, Pescheng 02, … – and keeps it. All weights of one family share
the same number (Tajawal Regular and Tajawal Bold → Pescheng 03 Regular / Bold),
and converting the same family again reuses its number."""
from __future__ import annotations

import json
import os
import re

PREFIX = "Pescheng"

_STYLE = ("thin hairline extralight ultralight light book regular normal medium "
          "semibold demibold bold extrabold ultrabold black heavy extrablack ultrablack "
          "italic oblique").split()
_STYLE_RE = re.compile(r"(?:[\s_-]+(?:extra|ultra|semi|demi)?[\s-]?(?:" + "|".join(_STYLE) + r"))+$",
                       re.IGNORECASE)


def base_family(font) -> str:
    """The family name without weight/style words ("Tajawal Medium" → "Tajawal")."""
    name = font["name"]
    fam = (name.getDebugName(16) or name.getDebugName(1) or "Font").strip()
    stripped = _STYLE_RE.sub("", fam).strip()
    return stripped or fam


def _key(fam: str) -> str:
    return re.sub(r"[^0-9a-z\u0600-\u06ff]", "", fam.lower())


def assign(store: dict, family: str) -> int:
    """Number for *family*, taking the next free one the first time. *store* is
    {"map": {key: n}} and is updated in place."""
    m = store.setdefault("map", {})
    k = _key(family)
    if k not in m:
        m[k] = max([0] + [int(v) for v in m.values()]) + 1
    return int(m[k])


def family_name(n: int) -> str:
    return f"{PREFIX} {n:02d}"


def store_path() -> str:
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "Pescheng Font", "names.json")


def load_store(path: str = "") -> dict:
    try:
        with open(path or store_path(), encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_store(store: dict, path: str = "") -> None:
    path = path or store_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(store, f, ensure_ascii=False, indent=1)
    except OSError:
        pass
