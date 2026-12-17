"""Read a font's own licence information and warn before modifying it."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List


@dataclass
class LicenseInfo:
    level: str = "unknown"          # free | caution | restricted | unknown
    kind: str = ""
    reserved_names: List[str] = field(default_factory=list)
    messages: List[str] = field(default_factory=list)


def check_license(font, new_family: str = "") -> LicenseInfo:
    info = LicenseInfo()
    name = font["name"]
    text = " ".join(filter(None, (name.getDebugName(i) for i in (0, 7, 13, 14)))).lower()
    raw_copyright = name.getDebugName(0) or ""

    if "open font license" in text or "scripts.sil.org/ofl" in text or "openfontlicense" in text \
            or re.search(r"\bofl\b", text):
        info.level, info.kind = "free", "SIL Open Font License (OFL)"
        info.messages.append("OFL: modifying and redistributing is allowed; the modified font "
                             "must stay under OFL and must not be sold on its own.")
        rfn = re.findall(r"[Rr]eserved [Ff]ont [Nn]ames?\s*[\"“']([^\"”']+)[\"”']", raw_copyright)
        info.reserved_names = rfn
        for r in rfn:
            if new_family and r.lower() in new_family.lower():
                info.level = "caution"
                info.messages.append(
                    f"Reserved Font Name \"{r}\": the modified font may NOT use this name. "
                    f"Choose another one with --family-name.")
    elif "apache license" in text:
        info.level, info.kind = "free", "Apache License"
        info.messages.append("Apache: modification allowed; keep the licence and mark the change.")
    elif "ubuntu font licence" in text or "ubuntu font license" in text:
        info.level, info.kind = "free", "Ubuntu Font Licence"
    elif "gnu general public license" in text or re.search(r"\bgpl\b", text):
        info.level, info.kind = "free", "GPL"
        info.messages.append("GPL: modified font must also be GPL.")
    elif "mit license" in text or "permission is hereby granted" in text:
        info.level, info.kind = "free", "MIT"
    else:
        info.messages.append("No free licence found in the font. It is probably commercial: "
                             "check its EULA before modifying or sharing it.")

    if "OS/2" in font:
        fs = font["OS/2"].fsType
        if fs & 0x0002:
            info.level = "restricted"
            info.messages.append("fsType = Restricted License embedding: the maker does not allow "
                                 "embedding or modification without permission.")
        elif fs & 0x0004 and info.level != "free":
            info.messages.append("fsType = Preview & Print only.")
        if fs & 0x0100 and info.level != "free":
            info.messages.append("fsType = No subsetting.")
    return info
