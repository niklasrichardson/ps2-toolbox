"""Links between FRU numbers and MCA adapter IDs.

Two kinds:

- stated: a source gives both the FRU (or P/N) and the ADF ID for one card.
  Read from the optional file fru-lookup/adf-links.json. Score 1.0.
- name_match: the FRU description and an ADF adapter name share informative
  words. A hint for a person to check, never a fact. Score 0.1 to 0.5.
"""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .errors import DataError

LINKS_FILE = Path("fru-lookup/adf-links.json")

MAX_ADF_LINKS = 3   # name-match candidates per FRU
MAX_FRU_LINKS = 10  # name-match candidates per ADF ID
NAME_MATCH_MAX_SCORE = 0.5
_MIN_SIMILARITY = 0.45  # before scaling to NAME_MATCH_MAX_SCORE
_NON_IBM_FACTOR = 0.7   # an IBM FRU is rarely another vendor's card

_STOP = set("""
IBM PS ADAPTER ADAPTERS ADAPTOR ADPT CARD THE FOR WITH AND MCA MICRO CHANNEL BOARD OPTION
OPTIONS ASSEMBLY ASM ASSY FRU KIT PC SYSTEM INTERNAL OF TO IN ON BIT BUS TYPE MODEL
SPECIFICATIONS SPECIFICATION FEATURE
""".split())
_TOKEN = re.compile(r"[A-Z0-9]+")
_CARD_WORDS = re.compile(r"ADAPTER|ADAPTOR|ADPT|\bCARD\b|/A\b", re.I)
_NOT_MCA = re.compile(r"\b(?:ISA|EISA|PCI|PCMCIA|PC CARD|VLB|VESA|AGP|CARDBUS)\b", re.I)
_NOT_A_CARD = re.compile(
    r"\b(?:CABLE|COVER|BRACKET|SCREW|LABEL|SHIELD|TERMINATOR|WRAP|PLUG|BEZEL|RETAINER|GUIDE)\b", re.I,
)
_MCA_FAMILIES = {"PS/2", "MCA", "RS/6000", "PC Server"}


def tokens(text: str | None) -> set[str]:
    words = _TOKEN.findall((text or "").upper())
    return {
        w for w in words
        if w not in _STOP and (len(w) > 1 or w.isdigit()) and not re.fullmatch(r"\d{4}", w)
    }


def is_card_label(label: str) -> bool:
    return bool(_CARD_WORDS.search(label)) and not _NOT_MCA.search(label) and not _NOT_A_CARD.search(label)


def link(fru, adf_id, link_type, score, fru_description, adf_name, matched_tokens=(), source=None) -> dict:
    return {
        "fru": fru, "adf_id": adf_id, "link_type": link_type, "score": score,
        "fru_description": fru_description, "adf_name": adf_name,
        "matched_tokens": sorted(matched_tokens), "source": source,
    }


@dataclass
class FruCard:
    number: str
    labels: list[str]
    families: set[str]
    links: list[dict] = field(default_factory=list)


@dataclass
class AdfCard:
    code: str
    names: list[str]
    links: list[dict] = field(default_factory=list)


def load_stated(data_dir: Path) -> list[dict]:
    """Read the optional stated-links file. Each row: fru, adf_id and source fields."""
    path = data_dir / LINKS_FILE
    if not path.is_file():
        return []
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))["links"]
        return [
            {"fru": r["fru"].upper(), "adf_id": r["adf_id"].upper().lstrip("@"),
             "collection": r.get("collection"), "title": r.get("title"),
             "url": r.get("url"), "locator": r.get("locator")}
            for r in rows
        ]
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        raise DataError(f"cannot parse links file {path}: {exc}") from exc


def name_matches(frus: dict[str, FruCard], adfs: dict[str, AdfCard]) -> list[dict]:
    """Score every card-like FRU label against every ADF adapter name."""
    documents = [(code, name, tokens(name)) for code, card in adfs.items() for name in card.names]
    documents = [d for d in documents if d[2]]
    frequency: dict[str, int] = defaultdict(int)
    by_token: dict[str, set[int]] = defaultdict(set)
    for i, (_, _, words) in enumerate(documents):
        for word in words:
            frequency[word] += 1
            by_token[word].add(i)
    count = len(documents)

    def weight(word: str) -> float:
        return math.log((count + 1) / (frequency[word] + 1)) + 1

    found = []
    for card in frus.values():
        if not card.families & _MCA_FAMILIES:
            continue
        best: dict[str, tuple] = {}
        for label in card.labels:
            if not is_card_label(label):
                continue
            query = tokens(label)
            candidates = set().union(*(by_token[w] for w in query)) if query else set()
            for i in candidates:
                code, name, words = documents[i]
                shared = query & words
                if len(shared) < 2:
                    continue
                common = sum(weight(w) for w in shared)
                similarity = math.sqrt(
                    common / sum(weight(w) for w in words) * common / sum(weight(w) for w in query)
                )
                if "IBM" not in name.upper():
                    similarity *= _NON_IBM_FACTOR
                if similarity < _MIN_SIMILARITY:
                    continue
                if code not in best or similarity > best[code][0]:
                    best[code] = (similarity, label, name, shared)
        ranked = sorted(best.items(), key=lambda item: (-item[1][0], item[0]))[:MAX_ADF_LINKS]
        for code, (similarity, label, name, shared) in ranked:
            score = round(max(0.1, NAME_MATCH_MAX_SCORE * min(similarity, 1.0)), 2)
            found.append(link(card.number, code, "name_match", score, label, name, shared))
    return found


def attach(frus: dict[str, FruCard], adfs: dict[str, AdfCard], stated: list[dict], source_of) -> None:
    """Fill FruCard.links and AdfCard.links. Stated links come first and replace a name match."""
    pairs = set()
    for row in stated:
        fru, adf = frus.get(row["fru"]), adfs.get(row["adf_id"])
        if fru is None or adf is None or (row["fru"], row["adf_id"]) in pairs:
            continue
        pairs.add((row["fru"], row["adf_id"]))
        item = link(
            row["fru"], row["adf_id"], "stated", 1.0,
            next(iter(fru.labels), None), next(iter(adf.names), None),
            source=source_of(row["collection"], row["title"], row["url"], row["locator"], "stated link"),
        )
        fru.links.append(item)
        adf.links.append(item)
    for item in name_matches(frus, adfs):
        if (item["fru"], item["adf_id"]) in pairs:
            continue
        frus[item["fru"]].links.append(item)
        adfs[item["adf_id"]].links.append(item)
    for adf in adfs.values():
        stated_links = [x for x in adf.links if x["link_type"] == "stated"]
        guesses = sorted((x for x in adf.links if x["link_type"] != "stated"),
                         key=lambda x: (-x["score"], x["fru"]))[:MAX_FRU_LINKS]
        adf.links = stated_links + guesses
