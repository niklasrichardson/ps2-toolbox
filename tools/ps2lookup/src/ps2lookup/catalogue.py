"""The lookup engine: open (and if needed build) the index, then answer queries read-only."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

from . import build
from .errors import DataError
from .models import LookupResult, Match, Versions
from .normalise import (
    adf_id_from_filename, clean, machine_type_model, normalise, ocr1, ocr2, substitutions,
)

SCHEMA_VERSION = "1"
ENGINE_VERSION = "1.0.0"
KINDS = ("fru", "adf", "machine")
MATCH_TYPES = ("exact", "normalised", "ocr", "related")

DATA_DIR_ENV = "PS2_TOOLBOX_DIR"
CACHE_DIR_ENV = "PS2LOOKUP_CACHE_DIR"

_PRIMARY_FIELDS = {"number", "adf_id", "filename", "machine_type"}
_SCORES = {
    ("exact", False): 1.0, ("normalised", False): 0.9, ("related", False): 0.8,
    ("ocr", False): 0.6, ("ocr", True): 0.4,
}
_TYPE_MODEL_SCORE = 0.85
_KIND_ORDER = {kind: i for i, kind in enumerate(KINDS)}


def _default_cache_dir() -> Path:
    if os.environ.get(CACHE_DIR_ENV):
        return Path(os.environ[CACHE_DIR_ENV])
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "ps2lookup"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ps2lookup"


def _is_data_dir(path: Path) -> bool:
    return all(p.is_file() for p in build.source_paths(path))


def resolve_data_dir(data_dir: str | os.PathLike | None = None) -> Path:
    """Use data_dir, then $PS2_TOOLBOX_DIR, then the checkout that holds this package."""
    for label, candidate in (("data_dir", data_dir), (DATA_DIR_ENV, os.environ.get(DATA_DIR_ENV))):
        if candidate:
            path = Path(candidate).expanduser().resolve()
            if not _is_data_dir(path):
                raise DataError(
                    f"{label} {path} is not a PS/2 Toolbox folder: it needs "
                    + ", ".join(str(p) for p in (build.VERSION_FILE, build.FRU_BUNDLE, build.MCA_BUNDLE))
                )
            return path
    # tools/ps2lookup/src/ps2lookup/catalogue.py -> repository root, only in a source checkout.
    here = Path(__file__).resolve()
    if len(here.parents) > 4 and _is_data_dir(here.parents[4]):
        return here.parents[4]
    raise DataError(
        f"cannot find PS/2 Toolbox data: pass data_dir or set {DATA_DIR_ENV} "
        "to a ps2-toolbox checkout"
    )


def _data_hash(data_dir: Path) -> str:
    digest = hashlib.sha256(f"index-format {build.INDEX_FORMAT}\n".encode())
    for path in build.source_paths(data_dir):
        digest.update(path.relative_to(data_dir).as_posix().encode() + b"\n")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _git_commit(data_dir: Path) -> str | None:
    """Short commit of the data folder, with '-dirty' when the data files differ from it."""
    try:
        commit = subprocess.run(
            ["git", "-C", str(data_dir), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5, check=True,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "-C", str(data_dir), "status", "--porcelain", "--",
             *(str(p) for p in (build.VERSION_FILE, build.FRU_BUNDLE, build.MCA_BUNDLE))],
            capture_output=True, text=True, timeout=5, check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return f"{commit}-dirty" if status else commit or None


def _prune(folder: Path, keep: Path, data_dir: Path) -> None:
    """Delete older indexes built from the same data folder. Other folders' indexes stay."""
    for old in folder.glob("*.sqlite"):
        if old == keep:
            continue
        try:
            with sqlite3.connect(f"{old.as_uri()}?mode=ro", uri=True) as db:
                row = db.execute("SELECT value FROM meta WHERE key = 'data_dir'").fetchone()
            db.close()
        except sqlite3.Error:
            continue
        if row and row[0] == str(data_dir):
            old.unlink(missing_ok=True)


class Catalogue:
    """A read-only view of one index. Safe to share between threads.

    Each lookup opens its own read-only SQLite connection. Only open()
    builds or rebuilds the index file.
    """

    def __init__(self, index_path: Path, versions: Versions) -> None:
        self.index_path = index_path
        self.versions = versions

    @classmethod
    def open(cls, data_dir: str | os.PathLike | None = None, *, cache_dir: str | os.PathLike | None = None,
             rebuild: bool = False) -> Catalogue:
        root = resolve_data_dir(data_dir)
        data_version = (root / build.VERSION_FILE).read_text(encoding="utf-8").strip()
        data_hash = _data_hash(root)
        versions = Versions(
            schema=SCHEMA_VERSION, engine=ENGINE_VERSION, data=data_version,
            data_commit=_git_commit(root), data_hash=data_hash,
        )
        folder = Path(cache_dir).expanduser() if cache_dir else _default_cache_dir()
        index = folder / f"{data_version}-{data_hash[:16]}.sqlite"
        if rebuild or not index.is_file():
            build.build_index(root, index, {
                "index_format": build.INDEX_FORMAT, "data_version": data_version,
                "data_hash": data_hash, "data_dir": str(root),
            })
            _prune(folder, keep=index, data_dir=root)
        return cls(index, versions)

    def _connect(self) -> sqlite3.Connection:
        try:
            return sqlite3.connect(f"{self.index_path.as_uri()}?mode=ro", uri=True)
        except sqlite3.Error as exc:
            raise DataError(f"cannot open index {self.index_path}: {exc}") from exc

    def lookup(self, query: str, *, kinds: Iterable[str] | None = None, limit: int = 20) -> LookupResult:
        return self.lookup_many([query], kinds=kinds, limit=limit)[0]

    def lookup_many(self, queries: Iterable[str], *, kinds: Iterable[str] | None = None,
                    limit: int = 20) -> list[LookupResult]:
        wanted = set(kinds) if kinds is not None else set(KINDS)
        unknown = wanted - set(KINDS)
        if unknown:
            raise ValueError(f"unknown kinds: {', '.join(sorted(unknown))}; use {', '.join(KINDS)}")
        if limit < 1:
            raise ValueError("limit must be 1 or more")
        db = self._connect()
        try:
            return [self._lookup(db, q, wanted, limit) for q in queries]
        except sqlite3.Error as exc:
            raise DataError(f"cannot read index {self.index_path}: {exc}") from exc
        finally:
            db.close()

    def _lookup(self, db: sqlite3.Connection, query: str, kinds: set[str], limit: int) -> LookupResult:
        key = normalise(query)
        found: dict[int, tuple] = {}  # entry id -> (score, match_type, matched_on, subs, model)

        def offer(entry_id, score, match_type, matched_on, subs=(), model=None):
            best = found.get(entry_id)
            if best is None or score > best[0]:
                found[entry_id] = (score, match_type, matched_on, list(subs), model)

        def terms(column: str, values: list[str]):
            values = [v for v in dict.fromkeys(values) if v]
            if not values:
                return []
            marks = ",".join("?" * len(values))
            return db.execute(
                f"SELECT t.entry_id, t.field, t.value, t.norm FROM terms t JOIN entries e ON e.id = t.entry_id "
                f"WHERE t.{column} IN ({marks}) AND e.kind IN ({','.join('?' * len(kinds))})",
                [*values, *sorted(kinds)],
            ).fetchall()

        typed = " ".join(clean(query).split())
        keys = [key, adf_id_from_filename(query)]
        for entry_id, field, value, _ in terms("norm", keys):
            if field in _PRIMARY_FIELDS:
                exact = " ".join(value.strip().upper().split()) == typed
                match_type = "exact" if exact else "normalised"
            else:
                match_type = "related"
            offer(entry_id, _SCORES[(match_type, False)], match_type, (field, value))

        type_model = machine_type_model(query)
        if type_model:
            machine_type, model = type_model
            for entry_id, field, value, _ in terms("norm", [machine_type]):
                if field == "machine_type":
                    offer(entry_id, _TYPE_MODEL_SCORE, "normalised", (field, value), model=model)

        # OCR folding: only when nothing matched the number itself.
        if not any(m[1] != "related" for m in found.values()):
            for column, fold, tier2 in (("ocr1", ocr1, False), ("ocr2", ocr2, True)):
                rows = terms(column, [fold(k) for k in keys if k])
                for entry_id, field, value, norm in rows:
                    if entry_id in found:
                        continue
                    score = _SCORES[("ocr", tier2)] - (0.1 if field not in _PRIMARY_FIELDS else 0.0)
                    offer(entry_id, round(score, 2), "ocr", (field, value), substitutions(key, norm))
                if found:
                    break

        if not found:
            return LookupResult(query, key, ())
        marks = ",".join("?" * len(found))
        rows = db.execute(f"SELECT id, kind, key, payload FROM entries WHERE id IN ({marks})", list(found))
        matches = []
        for entry_id, kind, entry_key, body in rows:
            score, match_type, matched_on, subs, model = found[entry_id]
            matches.append(Match.from_payload(
                kind, entry_key, match_type, score, matched_on, subs, json.loads(body), model,
            ))
        matches.sort(key=lambda m: (-m.score, _KIND_ORDER[m.kind], m.key))
        return LookupResult(query, key, tuple(matches[:limit]))
