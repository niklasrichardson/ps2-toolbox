"""Build the SQLite lookup index from the published PS/2 Toolbox data bundles.

The bundles are the public site's data files. This module is the only code
that knows their array layout; everything else reads the index.
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from . import links as links_module
from .errors import DataError
from .links import AdfCard, FruCard
from .normalise import normalise, ocr1, ocr2

FRU_BUNDLE = Path("fru-lookup/fru-data.js")
MCA_BUNDLE = Path("mca-lookup/catalogue-data.js")
VERSION_FILE = Path("VERSION")

# Raise when the index layout or the payload built here changes.
INDEX_FORMAT = "2"

_METHOD_RANK = {
    "manual parts list": 0, "FRU column": 1, "FRU index": 2, "manual FRU field": 3,
    "service parts column": 4, "FRU text column": 5, "picture index FRU": 6, "FRU label": 7,
}
_ADF_SOURCE_RANK = {
    "Ardent Tools": 0, "IBM EPRM ADF library": 1, "IBM PCCBBS mirror": 2,
    "MCABase": 3, "MCA Mafia": 4, "MCA.DAT (January 2000)": 5,
}
_PLANAR_KINDS = {"Planar ADF", "Planar support"}


def load_bundle(path: Path) -> dict:
    """Read 'window.ps2LookupData = {...};' and return the object."""
    try:
        text = path.read_text(encoding="utf-8")
        return json.loads(text[text.index("{"): text.rindex("}") + 1])
    except FileNotFoundError as exc:
        raise DataError(f"data file not found: {path}") from exc
    except (ValueError, OSError) as exc:
        raise DataError(f"cannot parse data file {path}: {exc}") from exc


def host_of(url: str | None) -> str | None:
    return urlsplit(url).hostname if url else None


def is_ardent_tool(host: str | None) -> bool:
    return bool(host) and (host == "ardent-tool.com" or host.endswith(".ardent-tool.com"))


def source(collection, title, url, locator=None, method=None, label=None) -> dict:
    host = host_of(url)
    return {
        "collection": collection, "title": title, "url": url, "host": host,
        "ardent_tool": is_ardent_tool(host), "locator": locator, "method": method, "label": label,
    }


def payload(**fields) -> dict:
    """Return a payload with every field present, in schema order."""
    base = {
        "description": None, "category": None, "families": [], "machines": [],
        "machine_type": None, "model": None, "fru_count": None,
        "related": [], "adf_ids": [], "adf_files": [], "sources": [],
        "adf_links": [], "fru_links": [],
    }
    unknown = set(fields) - set(base)
    if unknown:
        raise ValueError(f"unknown payload fields: {sorted(unknown)}")
    base.update(fields)
    return base


def _split(value: str | None) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()] if value else []


def _ordered(values) -> list:
    return list(dict.fromkeys(values))


class _Builder:
    def __init__(self) -> None:
        self.entries: list[tuple[str, str, dict]] = []
        self.terms: set[tuple[str, int, str, str]] = set()

    def add(self, kind: str, key: str, body: dict) -> int:
        self.entries.append((kind, key, body))
        return len(self.entries)  # SQLite rowid, 1-based

    def term(self, entry_id: int, field: str, value: str) -> None:
        key = normalise(value)
        if key:
            self.terms.add((key, entry_id, field, value))


def _fru(builder: _Builder, data: dict, cards: dict[str, FruCard], bodies: dict[str, dict]) -> None:
    documents = data["documents"]
    machine_parts: dict[str, set[str]] = {}
    machine_families: dict[str, Counter] = {}
    machine_documents: dict[str, list[int]] = {}

    for number, records in data["parts"]:
        records = sorted(records, key=lambda r: (not r[1], _METHOD_RANK.get(r[6], 99)))
        families, machines, related, sources = [], [], [], []
        for document_id, label, family_label, machine, links, locator, method in records:
            collection, title, url = documents[document_id]
            families += _split(family_label)
            types = _split(machine)
            machines += types
            related += [(kind, value) for kind, value in links]
            sources.append(source(collection, title, url, locator, method, label or None))
            for machine_type in types:
                machine_parts.setdefault(machine_type, set()).add(number)
                machine_families.setdefault(machine_type, Counter()).update(_split(family_label))
                machine_documents.setdefault(machine_type, []).append(document_id)
        description = next((r[1] for r in records if r[1]), None)
        cards[number.upper()] = FruCard(
            number, _ordered(r[1] for r in records if r[1]), set(families),
        )
        body = bodies[number.upper()] = payload(
            description=description,
            families=_ordered(families),
            machines=_ordered(machines),
            related=[{"kind": k, "number": v} for k, v in _ordered(related)],
            sources=sources,
        )
        entry = builder.add("fru", number, body)
        builder.term(entry, "number", number)
        for kind, value in _ordered(related):
            builder.term(entry, f"related:{kind}", value)

    for machine_type in sorted(machine_parts):
        document_ids = _ordered(machine_documents[machine_type])
        entry = builder.add("machine", machine_type, payload(
            description=f"IBM machine type {machine_type}",
            families=[name for name, _ in machine_families[machine_type].most_common()],
            machines=[machine_type],
            machine_type=machine_type,
            fru_count=len(machine_parts[machine_type]),
            sources=[source(*documents[d]) for d in document_ids],
        ))
        builder.term(entry, "machine_type", machine_type)


def _adf(builder: _Builder, data: dict, cards: dict[str, AdfCard], bodies: dict[str, dict]) -> None:
    by_code: dict[str, list[list]] = {}
    for record in data["records"]:
        if record[0]:
            by_code.setdefault(record[0].upper(), []).append(record)
    planars = {code.upper(): models for code, models in data.get("planars", {}).items()}
    planar_source = data.get("planarSource")

    for code in sorted(by_code):
        records = sorted(by_code[code], key=lambda r: _ADF_SOURCE_RANK.get(r[4], 99))
        names = [r[8] for r in records if r[10] == "ADF" and r[8] and r[8] != "?"]
        names += [r[3] for r in records if r[3] and r[3] != "?"]
        categories = Counter(r[2] for r in records if r[2] and r[2] != "Unclassified")
        planar = any(r[10] in _PLANAR_KINDS for r in records)
        files, sources, seen = [], [], set()
        for (_, filename, category, description, collection, url, version, sha256,
             adapter_name, version_basis, kind) in records:
            if filename:
                files.append({
                    "filename": filename, "kind": kind, "sha256": sha256, "version": version,
                    "collection": collection, "url": url,
                })
            if (collection, url) not in seen:
                seen.add((collection, url))
                sources.append(source(collection, filename or collection, url, method=kind,
                                      label=adapter_name or description))
        models = planars.get(code, []) if planar else []
        if models and planar_source:
            sources.append(source("Ardent Tools", "Planar ID list", planar_source, method="Planar ID"))
        cards[code] = AdfCard(code, _ordered(names))
        body = bodies[code] = payload(
            description=names[0] if names else None,
            category=categories.most_common(1)[0][0] if categories else "Unclassified",
            families=["MCA"],
            machines=models,
            adf_ids=[code],
            adf_files=files,
            sources=sources,
        )
        entry = builder.add("adf", code, body)
        builder.term(entry, "adf_id", code)
        for record in records:
            if record[1]:
                builder.term(entry, "filename", record[1])


def source_paths(data_dir: Path) -> list[Path]:
    """The files an index depends on. The optional links file counts only when present."""
    paths = [data_dir / VERSION_FILE, data_dir / FRU_BUNDLE, data_dir / MCA_BUNDLE]
    if (data_dir / links_module.LINKS_FILE).is_file():
        paths.append(data_dir / links_module.LINKS_FILE)
    return paths


def _links(fru_cards, fru_bodies, adf_cards, adf_bodies, data_dir: Path) -> None:
    links_module.attach(fru_cards, adf_cards, links_module.load_stated(data_dir), source)
    for number, card in fru_cards.items():
        body = fru_bodies[number]
        body["adf_links"] = card.links
        body["adf_ids"] = _ordered(x["adf_id"] for x in card.links if x["link_type"] == "stated")
    for code, card in adf_cards.items():
        adf_bodies[code]["fru_links"] = card.links


def build_index(data_dir: Path, target: Path, meta: dict[str, str]) -> None:
    """Write the index to a temporary file in the target folder, then rename it into place."""
    builder = _Builder()
    fru_cards, fru_bodies, adf_cards, adf_bodies = {}, {}, {}, {}
    _fru(builder, load_bundle(data_dir / FRU_BUNDLE), fru_cards, fru_bodies)
    _adf(builder, load_bundle(data_dir / MCA_BUNDLE), adf_cards, adf_bodies)
    _links(fru_cards, fru_bodies, adf_cards, adf_bodies, data_dir)

    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(prefix=target.stem + ".", suffix=".tmp", dir=target.parent)
    os.close(handle)
    try:
        with sqlite3.connect(temp_name) as db:
            db.executescript("""
                CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE entries (id INTEGER PRIMARY KEY, kind TEXT NOT NULL,
                                      key TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE TABLE terms (norm TEXT NOT NULL, ocr1 TEXT NOT NULL, ocr2 TEXT NOT NULL,
                                    entry_id INTEGER NOT NULL, field TEXT NOT NULL, value TEXT NOT NULL);
            """)
            db.executemany("INSERT INTO meta VALUES (?, ?)", sorted(meta.items()))
            db.executemany(
                "INSERT INTO entries VALUES (?, ?, ?, ?)",
                ((i, kind, key, json.dumps(body, ensure_ascii=False))
                 for i, (kind, key, body) in enumerate(builder.entries, start=1)),
            )
            db.executemany(
                "INSERT INTO terms VALUES (?, ?, ?, ?, ?, ?)",
                ((norm, ocr1(norm), ocr2(norm), entry_id, field, value)
                 for norm, entry_id, field, value in sorted(builder.terms)),
            )
            db.executescript("""
                CREATE INDEX terms_norm ON terms (norm);
                CREATE INDEX terms_ocr1 ON terms (ocr1);
                CREATE INDEX terms_ocr2 ON terms (ocr2);
            """)
        db.close()
        os.replace(temp_name, target)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise
