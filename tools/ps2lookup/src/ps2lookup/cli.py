"""Command-line interface: ps2lookup lookup|version."""

from __future__ import annotations

import argparse
import json
import sys

from .catalogue import DATA_DIR_ENV, KINDS, Catalogue
from .errors import Error
from .models import LookupResult, Match

EXIT_OK, EXIT_NO_MATCH, EXIT_ERROR = 0, 1, 2
_SOURCES_SHOWN = 3


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ps2lookup",
        description="Look up IBM FRU, part, option and marketing numbers, MCA ADF IDs and "
                    "machine types in the local PS/2 Toolbox data. Works offline.",
        epilog="Exit codes: 0 every query matched; 1 at least one query had no match; "
               "2 usage or data error.",
    )
    parser.add_argument("--data-dir", help=f"ps2-toolbox checkout (default: ${DATA_DIR_ENV}, "
                                           "then the checkout that holds this package)")
    parser.add_argument("--cache-dir", help="folder for the lookup index (default: ~/Library/Caches/ps2lookup)")
    commands = parser.add_subparsers(dest="command", required=True)

    lookup = commands.add_parser("lookup", help="look up one or more numbers",
                                 description="Look up numbers. Each query gives ranked candidate matches.")
    lookup.add_argument("queries", nargs="*", metavar="QUERY",
                        help="FRU, P/N, option or marketing number, ADF ID (for example @8EFE) or type-model")
    lookup.add_argument("--stdin", action="store_true", help="also read queries from stdin, one per line")
    lookup.add_argument("--json", action="store_true", help="print JSON (schema 1)")
    lookup.add_argument("--kinds", default=",".join(KINDS),
                        help=f"comma-separated kinds to search (default: {','.join(KINDS)})")
    lookup.add_argument("--limit", type=int, default=20, help="maximum matches per query (default: 20)")
    lookup.add_argument("--rebuild", action="store_true", help="rebuild the index before looking up")

    version = commands.add_parser("version", help="print schema, engine and data versions")
    version.add_argument("--json", action="store_true", help="print JSON")
    version.add_argument("--rebuild", action="store_true", help="rebuild the index")
    return parser


def _link_text(item) -> str:
    if item.link_type == "stated":
        return f"stated in {item.source.title if item.source else 'source'}"
    return f"candidate, unverified, score {item.score:.2f}"


def _match_text(match: Match) -> list[str]:
    label = f"{match.kind:<7} {match.key}"
    if match.model:
        label += f"-{match.model}"
    lines = [f"  {match.match_type:<10} {match.score:.2f}  {label}  {match.description or '(no description)'}"]
    detail = []
    if match.match_type != "exact":
        detail.append(f"matched {match.matched_on.field} {match.matched_on.value}")
    if match.ocr_substitutions:
        detail.append("OCR " + ", ".join(match.ocr_substitutions))
    if match.category:
        detail.append(f"category: {match.category}")
    if match.families:
        detail.append("families: " + ", ".join(match.families))
    if match.machines:
        detail.append("machines: " + ", ".join(match.machines[:8]) + (" ..." if len(match.machines) > 8 else ""))
    if match.fru_count is not None:
        detail.append(f"FRUs: {match.fru_count}")
    if match.related:
        shown = ", ".join(f"{r.kind} {r.number}" for r in match.related[:6])
        detail.append("related: " + shown + (" ..." if len(match.related) > 6 else ""))
    indent = " " * 19
    for item in match.adf_links:
        detail.append(f"ADF {item.adf_id}: {item.adf_name or '(no name)'} ({_link_text(item)})")
    for item in match.fru_links:
        detail.append(f"FRU {item.fru}: {item.fru_description or '(no description)'} ({_link_text(item)})")
    lines += [indent + item for item in detail]
    pages = list(dict.fromkeys((s.collection, s.title, s.host or "no URL") for s in match.sources))
    for collection, title, host in pages[:_SOURCES_SHOWN]:
        lines.append(f"{indent}source: {collection} · {title} ({host})")
    if len(pages) > _SOURCES_SHOWN:
        lines.append(f"{indent}+{len(pages) - _SOURCES_SHOWN} more source pages")
    return lines


def _text(result: LookupResult) -> str:
    if not result.matches:
        return f"{result.query}: no match"
    count = len(result.matches)
    lines = [f"{result.query}: {count} match{'es' if count != 1 else ''}"]
    for match in result.matches:
        lines += _match_text(match)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        catalogue = Catalogue.open(args.data_dir, cache_dir=args.cache_dir, rebuild=args.rebuild)
        if args.command == "version":
            versions = catalogue.versions.to_dict()
            if args.json:
                print(json.dumps(versions, indent=2))
            else:
                for name, value in versions.items():
                    print(f"{name}: {value}")
            return EXIT_OK

        queries = [q.strip() for q in args.queries if q.strip()]
        if args.stdin:
            queries += [line.strip() for line in sys.stdin if line.strip()]
        if not queries:
            print("ps2lookup: error: give at least one QUERY or --stdin", file=sys.stderr)
            return EXIT_ERROR
        kinds = [k.strip() for k in args.kinds.split(",") if k.strip()]
        results = catalogue.lookup_many(queries, kinds=kinds, limit=args.limit)
    except (Error, ValueError, OSError) as exc:
        print(f"ps2lookup: error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    if args.json:
        document = {**catalogue.versions.to_dict(), "results": [r.to_dict() for r in results]}
        print(json.dumps(document, indent=2, ensure_ascii=False))
    else:
        print("\n\n".join(_text(r) for r in results))
    return EXIT_OK if all(r.matches for r in results) else EXIT_NO_MATCH


if __name__ == "__main__":
    sys.exit(main())
