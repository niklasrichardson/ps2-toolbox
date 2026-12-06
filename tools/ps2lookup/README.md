# ps2lookup

Offline lookup of PS/2 Toolbox data: FRU, part, option and marketing numbers, MCA adapter (ADF) IDs and IBM machine types. It reads the published data files in this repository (`fru-lookup/fru-data.js`, `mca-lookup/catalogue-data.js`, `VERSION`). It makes no network calls.

Python 3.12 or later. No third-party dependencies.

## Install

During development, install it from a ps2-toolbox checkout:

```bash
uv pip install -e ~/Code/personal-projects/ps2-toolbox/tools/ps2lookup
```

In a uv project, use a path source to `../ps2-toolbox/tools/ps2lookup`.

The engine finds its data in this order:

1. The `data_dir` argument, or `--data-dir` on the CLI.
2. The `PS2_TOOLBOX_DIR` environment variable.
3. The ps2-toolbox checkout that holds the package (editable installs only).

If none of these works, it raises `DataError`. It never guesses a path. A non-editable install (for example from git) must use option 1 or 2.

On first use, the engine builds a SQLite index in `~/Library/Caches/ps2lookup/`. Set `PS2LOOKUP_CACHE_DIR` to use another folder. The engine rebuilds the index when `VERSION` or either data file changes.

## CLI

```bash
ps2lookup lookup 33F8354 @8efe 8573-121
ps2lookup lookup --json --kinds fru,adf --limit 5 33F8354
ps2lookup lookup --stdin --json < numbers.txt
ps2lookup version --json
```

Exit codes:

- 0: every query had at least one match.
- 1: at least one query had no match. The full output is still printed.
- 2: usage or data error. The message goes to stderr.

## Python

```python
from ps2lookup import Catalogue, DataError

catalogue = Catalogue.open(data_dir="~/Code/personal-projects/ps2-toolbox")
result = catalogue.lookup("@8efe")
for match in result.matches:
    print(match.match_type, match.score, match.kind, match.key, match.description)
results = catalogue.lookup_many(["33F8354", "8573-121"], kinds={"fru", "machine"})
print(catalogue.versions.to_dict())
```

- `Catalogue.open()` is the only call that builds or rebuilds the index.
- Lookups open the index read-only, one connection per call. A single `Catalogue` can be shared by threads in a long-running process.
- Results are frozen dataclasses. `to_dict()` gives the JSON shape below.

## Matching

Each query gives a list of candidate matches. Each match has a `match_type` and a `score`, and the list is sorted by score.

| `match_type` | Meaning | Score |
|---|---|---|
| `exact` | The query is the same as the number after trimming and upper-casing. | 1.0 |
| `normalised` | The query is the same after removing spaces, punctuation, a leading `@`, a `.ADF` suffix and a label such as `FRU` or `P/N`. A type-model such as `8573-121` gives a `machine` match on its type. | 0.9 (type-model: 0.85) |
| `related` | The query is a related number of the record (marketing, option, part number, manufacturing, assembly). `matched_on` names it. | 0.8 |
| `ocr` | The query matches only after OCR folding: O/Q to 0 and I/L to 1, then also S to 5, B to 8, Z to 2 and G to 6. `ocr_substitutions` lists the changes. OCR folding runs only when nothing matches the number itself. | 0.6, 0.4 (0.1 less on a related number) |

Kinds:

- `fru`: one FRU number from the FRU catalogue.
- `adf`: one MCA adapter ID, with all its ADF files.
- `machine`: one IBM machine type, with the documents that list FRUs for it.

## JSON (schema 1)

```json
{
  "schema_version": "1",
  "engine_version": "1.0.0",
  "data_version": "2.4.1",
  "data_commit": "e2a4f37",
  "data_hash": "sha256 of VERSION and the data files",
  "results": [
    {
      "query": "@8efe",
      "normalised": "8EFE",
      "matches": [
        {
          "kind": "adf",
          "key": "8EFE",
          "match_type": "normalised",
          "score": 0.9,
          "matched_on": {"field": "adf_id", "value": "8EFE"},
          "ocr_substitutions": [],
          "description": "IBM PS/2 SCSI Adapter",
          "category": "SCSI",
          "families": ["MCA"],
          "machines": [],
          "machine_type": null,
          "model": null,
          "fru_count": null,
          "related": [],
          "adf_ids": ["8EFE"],
          "adf_files": [{"filename": "@8efe.adf", "kind": "ADF", "sha256": "...", "version": null, "collection": "Ardent Tools", "url": "..."}],
          "sources": [{"collection": "Ardent Tools", "title": "@8efe.adf", "url": "...", "host": "www.ardent-tool.com", "ardent_tool": true, "locator": null, "method": "ADF", "label": "IBM PS/2 SCSI Adapter"}],
          "adf_links": [],
          "fru_links": [{"fru": "...", "adf_id": "8EFE", "link_type": "name_match", "score": 0.42, "fru_description": "...", "adf_name": "IBM PS/2 SCSI Adapter", "matched_tokens": ["..."], "source": null}]
        }
      ]
    }
  ]
}
```

Field notes:

- `data_commit` is the short git commit of the data folder. It ends in `-dirty` when the data files have uncommitted changes, and is `null` outside git.
- `machines`: machine types for `fru` and `machine` matches. For a planar `adf` match, it holds the system models from the Ardent Tool planar ID list.
- `sources[].ardent_tool` is true for `ardent-tool.com` and its subdomains. Use `host` to tell `www.ardent-tool.com` pages from `eprm.ardent-tool.com` EPRM pages.
- `sources[].title` is the page name. `label` is the text that the source gives for this record.
- `url` and `host` are `null` when a source has no public URL.

## FRU-to-ADF links

A `fru` match has `adf_links`, and an `adf` match has `fru_links`. Both use the same link shape. Each link has one of two types:

- `stated`: a source gives both the FRU and the ADF ID for one card. The score is 1.0, and `source` names the page. Only stated links fill `adf_ids`.
- `name_match`: the FRU description and the ADF adapter name share at least two informative words (`matched_tokens`). The score is 0.1 to 0.5, and `source` is `null`. **This is an unverified hint.** A person must check it before it is used as a fact.

Name matching only uses FRUs in the PS/2, MCA, RS/6000 or PC Server families. It only uses descriptions that name an adapter or card. It skips descriptions that name another bus (ISA, EISA, PCI, PCMCIA, VLB, AGP) or a non-card part (cable, cover, bracket and similar). ADF names without "IBM" score lower. There are at most 3 candidates per FRU and 10 per ADF ID.

Stated links come from the optional file `fru-lookup/adf-links.json`. The engine reads it only if it exists:

```json
{"links": [{"fru": "74F9415", "adf_id": "E001", "collection": "Ardent Tools", "title": "page name", "url": "https://...", "locator": "FRU table"}]}
```

The public data does not include this file yet. It must come from a crosswalk built in the PS/2 Toolbox workspace, using sources that state both numbers.

Schema 1 only adds fields. A rename or removal raises `schema_version`.

## Tests

```bash
cd tools/ps2lookup && uv run pytest -q
```
