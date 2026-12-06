"""Result types. Each to_dict() gives the schema 1 JSON shape, with keys in a fixed order."""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Versions:
    schema: str
    engine: str
    data: str
    data_commit: str | None
    data_hash: str

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema, "engine_version": self.engine,
            "data_version": self.data, "data_commit": self.data_commit, "data_hash": self.data_hash,
        }


@dataclass(frozen=True)
class Source:
    collection: str | None
    title: str | None
    url: str | None
    host: str | None
    ardent_tool: bool
    locator: str | None
    method: str | None
    label: str | None


@dataclass(frozen=True)
class RelatedNumber:
    kind: str
    number: str


@dataclass(frozen=True)
class AdfFile:
    filename: str
    kind: str | None
    sha256: str | None
    version: str | None
    collection: str | None
    url: str | None


@dataclass(frozen=True)
class Link:
    """A link between a FRU number and an ADF ID.

    link_type "stated": a source gives both numbers (score 1.0).
    link_type "name_match": similar names only; an unverified hint (score 0.1 to 0.5).
    """
    fru: str
    adf_id: str
    link_type: str
    score: float
    fru_description: str | None
    adf_name: str | None
    matched_tokens: tuple[str, ...]
    source: Source | None

    @classmethod
    def from_dict(cls, data: dict) -> Link:
        return cls(
            fru=data["fru"], adf_id=data["adf_id"], link_type=data["link_type"], score=data["score"],
            fru_description=data["fru_description"], adf_name=data["adf_name"],
            matched_tokens=tuple(data["matched_tokens"]),
            source=Source(**data["source"]) if data["source"] else None,
        )


@dataclass(frozen=True)
class MatchedOn:
    field: str
    value: str


@dataclass(frozen=True)
class Match:
    kind: str
    key: str
    match_type: str
    score: float
    matched_on: MatchedOn
    ocr_substitutions: tuple[str, ...]
    description: str | None
    category: str | None
    families: tuple[str, ...]
    machines: tuple[str, ...]
    machine_type: str | None
    model: str | None
    fru_count: int | None
    related: tuple[RelatedNumber, ...]
    adf_ids: tuple[str, ...]
    adf_files: tuple[AdfFile, ...]
    sources: tuple[Source, ...]
    adf_links: tuple[Link, ...]
    fru_links: tuple[Link, ...]

    @classmethod
    def from_payload(cls, kind, key, match_type, score, matched_on, subs, body, model=None) -> Match:
        return cls(
            kind=kind, key=key, match_type=match_type, score=score,
            matched_on=MatchedOn(*matched_on), ocr_substitutions=tuple(subs),
            description=body["description"], category=body["category"],
            families=tuple(body["families"]), machines=tuple(body["machines"]),
            machine_type=body["machine_type"], model=model if model is not None else body["model"],
            fru_count=body["fru_count"],
            related=tuple(RelatedNumber(**r) for r in body["related"]),
            adf_ids=tuple(body["adf_ids"]),
            adf_files=tuple(AdfFile(**f) for f in body["adf_files"]),
            sources=tuple(Source(**s) for s in body["sources"]),
            adf_links=tuple(Link.from_dict(x) for x in body["adf_links"]),
            fru_links=tuple(Link.from_dict(x) for x in body["fru_links"]),
        )

    def to_dict(self) -> dict:
        # asdict keeps field order and turns tuples of dataclasses into lists of dicts.
        return _lists(asdict(self))


def _lists(value):
    """Turn tuples into lists all the way down, so to_dict() equals the parsed JSON."""
    if isinstance(value, dict):
        return {k: _lists(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_lists(v) for v in value]
    return value


@dataclass(frozen=True)
class LookupResult:
    query: str
    normalised: str
    matches: tuple[Match, ...]

    def to_dict(self) -> dict:
        return {
            "query": self.query, "normalised": self.normalised,
            "matches": [m.to_dict() for m in self.matches],
        }
