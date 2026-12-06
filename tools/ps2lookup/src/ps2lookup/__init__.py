"""Offline lookup of PS/2 Toolbox FRU, MCA ADF and machine-type data."""

from .catalogue import ENGINE_VERSION, KINDS, MATCH_TYPES, SCHEMA_VERSION, Catalogue
from .errors import DataError, Error
from .models import AdfFile, Link, LookupResult, Match, MatchedOn, RelatedNumber, Source, Versions

__version__ = ENGINE_VERSION

__all__ = [
    "AdfFile", "Catalogue", "DataError", "ENGINE_VERSION", "Error", "KINDS", "Link", "LookupResult",
    "MATCH_TYPES", "Match", "MatchedOn", "RelatedNumber", "SCHEMA_VERSION", "Source", "Versions",
]
