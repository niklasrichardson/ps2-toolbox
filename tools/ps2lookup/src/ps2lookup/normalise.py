"""Query normalisation and OCR folding.

Index terms and queries pass through the same functions, so a match only
depends on both sides folding to the same key.
"""

from __future__ import annotations

import re

_LABEL = re.compile(
    r"^(?:FRU(?:\s*P/?N)?|P/N|PN|PART\s*(?:NO|NUMBER)|OPTION|OPT|ADF\s*ID|ADF|"
    r"CARD\s*ID|ID|MACHINE\s*TYPE|TYPE|MTM|MT)\s*[:#.]?\s+",
)
_LABEL_NO_SPACE = re.compile(r"^(?:FRU|P/N)[:#.]?(?=[0-9])")
_ADF_FILE = re.compile(r"^@?([0-9A-F]{4})(?:-\d+|[A-Z]\d?)?\.ADF$")
_MACHINE = re.compile(r"^(\d{4})(?:\s*[-/ ]\s*|\s*)([0-9A-Z]{2,3})$")
_NON_ALNUM = re.compile(r"[^A-Z0-9]+")

# Tier 1: the commonest OCR confusions. Tier 2 adds less likely ones.
_OCR1 = str.maketrans({"O": "0", "Q": "0", "I": "1", "L": "1"})
_OCR2 = str.maketrans({"O": "0", "Q": "0", "I": "1", "L": "1", "S": "5", "B": "8", "Z": "2", "G": "6"})


def clean(query: str) -> str:
    """Upper-case, trim and remove one leading label such as 'FRU' or 'P/N'."""
    text = " ".join(query.strip().upper().split())
    text = _LABEL.sub("", text, count=1)
    text = _LABEL_NO_SPACE.sub("", text, count=1)
    return text.strip()


def normalise(value: str) -> str:
    """Fold a number to its comparison key: no '@', no '.ADF', letters and digits only."""
    text = clean(value)
    if text.startswith("@"):
        text = text[1:]
    if text.endswith(".ADF"):
        text = text[:-4]
    return _NON_ALNUM.sub("", text)


def adf_id_from_filename(value: str) -> str | None:
    """'@8efe-1.adf' -> '8EFE'. None when the text is not an ADF filename."""
    match = _ADF_FILE.match(clean(value).replace(" ", ""))
    return match.group(1) if match else None


def machine_type_model(value: str) -> tuple[str, str] | None:
    """'8573-121' -> ('8573', '121'). None when the text is not a type-model."""
    match = _MACHINE.match(clean(value))
    return (match.group(1), match.group(2)) if match else None


def ocr1(key: str) -> str:
    return key.translate(_OCR1)


def ocr2(key: str) -> str:
    return key.translate(_OCR2)


def substitutions(query_key: str, value_key: str) -> list[str]:
    """Describe the character changes between two keys of equal length, as 'O->0 at 3' (1-based)."""
    if len(query_key) != len(value_key):
        return []
    return [
        f"{q}->{v} at {i}"
        for i, (q, v) in enumerate(zip(query_key, value_key), start=1)
        if q != v
    ]
