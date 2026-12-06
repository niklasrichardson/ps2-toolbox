from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

import ps2lookup.catalogue as catalogue_module
from ps2lookup import Catalogue, DataError
from ps2lookup.normalise import adf_id_from_filename, clean, machine_type_model, normalise

from conftest import write_toolbox

REPO_ROOT = Path(__file__).resolve().parents[3]


def keys(result):
    return [(m.kind, m.key, m.match_type) for m in result.matches]


@pytest.mark.parametrize("raw, expected", [
    ("33f8354", "33F8354"), (" 33F 8354 ", "33F8354"), ("33F-8354", "33F8354"),
    ("@8efe", "8EFE"), ("8EFE.adf", "8EFE"), ("FRU 33F8354", "33F8354"), ("P/N: 33F8354", "33F8354"),
    ("FRU P/N 33F8354", "33F8354"), ("FRU33F8354", "33F8354"), ("ADF ID @8EFE", "8EFE"),
])
def test_normalise(raw, expected):
    assert normalise(raw) == expected


def test_parsers():
    assert clean("  fru   33f8354 ") == "33F8354"
    assert adf_id_from_filename("@8efe-1.adf") == "8EFE"
    assert adf_id_from_filename("33F8354") is None
    assert machine_type_model("8573-121") == ("8573", "121")
    assert machine_type_model("Type 8573 121") == ("8573", "121")
    assert machine_type_model("8573") is None


def test_exact_fru(catalogue):
    result = catalogue.lookup("33f8354")
    match = result.matches[0]
    assert (match.kind, match.key, match.match_type, match.score) == ("fru", "33F8354", "exact", 1.0)
    # Labelled records sort by method: the manual parts list comes first.
    assert match.description == "9557 Battery"
    assert match.families == ("PS/2", "PC Server")
    assert match.machines == ("8573", "9557")
    assert [(r.kind, r.number) for r in match.related] == [("manufacturing", "15F8409")]
    eprm = match.sources[0]
    assert (eprm.host, eprm.ardent_tool, eprm.title) == ("eprm.ardent-tool.com", True, "8573 FRU P/N")
    assert match.sources[1].host == "www.ardent-tool.com"


def test_normalised_fru(catalogue):
    assert keys(catalogue.lookup("FRU 33F 8354")) == [("fru", "33F8354", "normalised")]


def test_related_number_returns_every_part(catalogue):
    result = catalogue.lookup("78x8905")
    assert keys(result) == [("fru", "00F2052", "related"), ("fru", "00F2054", "related")]
    assert result.matches[0].matched_on.field == "related:marketing"
    assert result.matches[0].score == 0.8


def test_ocr_tier1(catalogue):
    result = catalogue.lookup("OOO12OO")
    match = result.matches[0]
    assert (match.key, match.match_type, match.score) == ("0001200", "ocr", 0.6)
    assert match.ocr_substitutions == ("O->0 at 1", "O->0 at 2", "O->0 at 3", "O->0 at 6", "O->0 at 7")


def test_ocr_tier2_only_when_tier1_fails(catalogue):
    match = catalogue.lookup("33F83S4").matches[0]
    assert (match.key, match.match_type, match.score) == ("33F8354", "ocr", 0.4)
    assert match.ocr_substitutions == ("S->5 at 6",)


def test_ocr_not_used_when_number_matches(catalogue):
    # 55B1234 matches exactly, so OCR folding (B->8) must not add other candidates.
    assert [m.match_type for m in catalogue.lookup("55B1234").matches] == ["exact"]


def test_adf_lookup(catalogue):
    for query in ("@8efe", "8EFE", "8efe.ADF", "ADF ID @8EFE"):
        match = catalogue.lookup(query).matches[0]
        assert (match.kind, match.key) == ("adf", "8EFE"), query
        assert match.adf_ids == ("8EFE",)
        assert match.description == "IBM PS/2 SCSI Adapter"
        assert match.category == "SCSI"
    assert catalogue.lookup("8EFE").matches[0].match_type == "exact"
    assert catalogue.lookup("@8efe").matches[0].match_type == "normalised"
    match = catalogue.lookup("@8EFE-1.ADF").matches[0]
    assert match.match_type == "exact" and match.matched_on.field == "filename"
    filenames = {f.filename for f in match.adf_files}
    assert filenames == {"@8EFE-1.ADF", "@8efe.adf"}
    # Ardent Tools is the preferred source, so it comes first.
    assert match.sources[0].collection == "Ardent Tools"


def test_planar_adf_lists_models_and_handles_missing_url(catalogue):
    match = catalogue.lookup("FBFF").matches[0]
    assert match.machines == ("PS/2 Model 50-021", "PS/2 Model 50Z")
    no_url = [s for s in match.sources if s.url is None][0]
    assert (no_url.host, no_url.ardent_tool) == (None, False)
    assert match.sources[-1].title == "Planar ID list"


def test_machine_type_model(catalogue):
    result = catalogue.lookup("8573-121")
    assert keys(result) == [("machine", "8573-121", "exact"), ("machine", "8573", "normalised")]
    by_type = result.matches[1]
    assert (by_type.machine_type, by_type.model, by_type.score, by_type.fru_count) == ("8573", "121", 0.85, 2)


def test_kinds_and_limit(catalogue):
    assert catalogue.lookup("8573-121", kinds={"fru"}).matches == ()
    assert len(catalogue.lookup("78X8905", limit=1).matches) == 1
    with pytest.raises(ValueError):
        catalogue.lookup("x", kinds={"memory"})


def test_no_match(catalogue):
    result = catalogue.lookup("ZZZZ9")
    assert result.matches == () and result.normalised == "ZZZZ9"


def test_lookup_many_keeps_order(catalogue):
    results = catalogue.lookup_many(["8EFE", "nothing", "33F8354"])
    assert [r.query for r in results] == ["8EFE", "nothing", "33F8354"]
    assert [bool(r.matches) for r in results] == [True, False, True]


def test_to_dict_shape(catalogue):
    match = catalogue.lookup("33F8354").to_dict()["matches"][0]
    assert list(match) == [
        "kind", "key", "match_type", "score", "matched_on", "ocr_substitutions", "description",
        "category", "families", "machines", "machine_type", "model", "fru_count", "related",
        "adf_ids", "adf_files", "sources", "adf_links", "fru_links",
    ]
    assert list(match["sources"][0]) == [
        "collection", "title", "url", "host", "ardent_tool", "locator", "method", "label",
    ]
    assert match["matched_on"] == {"field": "number", "value": "33F8354"}


def test_versions(catalogue):
    versions = catalogue.versions.to_dict()
    assert list(versions) == ["schema_version", "engine_version", "data_version", "data_commit", "data_hash"]
    assert versions["schema_version"] == "1" and versions["data_version"] == "9.9.9"
    assert versions["data_commit"] is None  # fixture folder is not a git checkout


def test_data_dir_errors(tmp_path, monkeypatch):
    with pytest.raises(DataError, match="data_dir"):
        Catalogue.open(tmp_path / "missing")
    monkeypatch.setenv("PS2_TOOLBOX_DIR", str(tmp_path / "missing"))
    with pytest.raises(DataError, match="PS2_TOOLBOX_DIR"):
        Catalogue.open()


def test_installed_outside_checkout_does_not_guess(tmp_path, monkeypatch):
    fake = tmp_path / "venv/lib/python3.12/site-packages/ps2lookup/catalogue.py"
    monkeypatch.setattr(catalogue_module, "__file__", str(fake))
    with pytest.raises(DataError) as error:
        Catalogue.open()
    assert "data_dir" in str(error.value) and "PS2_TOOLBOX_DIR" in str(error.value)


def test_env_data_dir(toolbox, monkeypatch):
    monkeypatch.setenv("PS2_TOOLBOX_DIR", str(toolbox))
    assert Catalogue.open().versions.data == "9.9.9"


def test_index_is_reused_then_rebuilt_on_data_change(toolbox, tmp_path):
    cache = tmp_path / "cache"
    first = Catalogue.open(toolbox)
    stamp = first.index_path.stat().st_mtime_ns
    assert Catalogue.open(toolbox).index_path.stat().st_mtime_ns == stamp
    write_toolbox(toolbox, version="9.9.10")
    second = Catalogue.open(toolbox)
    assert second.index_path != first.index_path
    assert second.versions.data == "9.9.10"
    assert list(cache.glob("*.sqlite")) == [second.index_path]  # old index of this folder pruned
    assert not list(cache.glob("*.tmp"))


def test_other_folders_indexes_are_kept(toolbox, tmp_path):
    other = Catalogue.open(write_toolbox(tmp_path / "other", version="1.0.0"))
    Catalogue.open(toolbox)
    write_toolbox(toolbox, version="9.9.10")
    Catalogue.open(toolbox)
    assert other.index_path.exists()


def test_lookup_is_read_only(catalogue):
    path = catalogue.index_path
    os.chmod(path, 0o444)
    try:
        before = path.stat().st_mtime_ns
        assert catalogue.lookup("33F8354").matches
        assert path.stat().st_mtime_ns == before
        assert not list(path.parent.glob("*-journal")) and not list(path.parent.glob("*-wal"))
    finally:
        os.chmod(path, 0o644)


def test_missing_index_raises_data_error(catalogue):
    catalogue.index_path.unlink()
    with pytest.raises(DataError):
        catalogue.lookup("33F8354")


def test_threads_share_one_catalogue(catalogue):
    queries = ["33F8354", "8EFE", "78X8905", "8573-121"] * 25
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(catalogue.lookup, queries))
    assert all(r.matches for r in results)


def test_bad_bundle_raises_data_error(toolbox):
    (toolbox / "fru-lookup/fru-data.js").write_text("window.ps2LookupData = {broken;")
    with pytest.raises(DataError, match="cannot parse"):
        Catalogue.open(toolbox)


@pytest.mark.skipif(not (REPO_ROOT / "fru-lookup/fru-data.js").is_file(), reason="needs the ps2-toolbox data")
def test_real_data_smoke():
    real = Catalogue.open(REPO_ROOT)
    assert real.versions.data == (REPO_ROOT / "VERSION").read_text().strip()
    assert real.lookup("33F8354").matches[0].match_type == "exact"
    adf = real.lookup("@8EFE").matches[0]
    assert (adf.kind, adf.key, adf.category) == ("adf", "8EFE", "SCSI")
    assert real.lookup("78X8905").matches[0].match_type == "related"
    assert real.lookup("OOO12OO").matches[0].key == "0001200"
    assert any(m.kind == "machine" and m.key == "8573" for m in real.lookup("8573-121").matches)


def test_name_match_links_are_unverified_hints(catalogue):
    fru = catalogue.lookup("74F9415").matches[0]
    assert fru.adf_ids == ()  # name matches never fill adf_ids
    (link,) = fru.adf_links
    assert (link.fru, link.adf_id, link.link_type, link.source) == ("74F9415", "E001", "name_match", None)
    assert 0.1 <= link.score <= 0.5
    assert link.fru_description == "Token Ring 16/4 Adapter/A"
    assert link.adf_name == "IBM Token-Ring Network 16/4 Adapter/A"
    assert set(link.matched_tokens) >= {"TOKEN", "RING"}
    adf = catalogue.lookup("E001").matches[0]
    assert [x.fru for x in adf.fru_links] == ["74F9415"]


def test_name_match_skips_other_buses_and_non_cards(catalogue):
    assert catalogue.lookup("25H4379").matches[0].adf_links == ()  # PCI card
    assert catalogue.lookup("80F1939").matches[0].adf_links == ()  # a cable
    assert catalogue.lookup("8F62").matches[0].fru_links == ()


def test_stated_links_fill_adf_ids(toolbox):
    (toolbox / "fru-lookup/adf-links.json").write_text(json.dumps({"links": [
        {"fru": "74f9415", "adf_id": "@e001", "collection": "Ardent Tools", "title": "Token-Ring 16/4 Adapter/A",
         "url": "https://www.ardent-tool.com/adapters/tr.html", "locator": "FRU table"},
        {"fru": "33F8354", "adf_id": "8EFE", "collection": "Ardent Tools", "title": "SCSI", "url": None},
        {"fru": "NOSUCH1", "adf_id": "8EFE", "collection": "x", "title": "x", "url": None},
    ]}))
    catalogue = Catalogue.open(toolbox)
    fru = catalogue.lookup("74F9415").matches[0]
    assert fru.adf_ids == ("E001",)
    (link,) = fru.adf_links  # the stated link replaces the name match for the same pair
    assert (link.link_type, link.score) == ("stated", 1.0)
    assert (link.source.title, link.source.host, link.source.ardent_tool) == (
        "Token-Ring 16/4 Adapter/A", "www.ardent-tool.com", True)
    assert catalogue.lookup("33F8354").matches[0].adf_ids == ("8EFE",)
    assert [x.fru for x in catalogue.lookup("8EFE").matches[0].fru_links] == ["33F8354"]
    assert catalogue.versions.data_hash != Catalogue.open(write_toolbox(toolbox.parent / "plain")).versions.data_hash


def test_bad_links_file_raises_data_error(toolbox):
    (toolbox / "fru-lookup/adf-links.json").write_text('{"links": [{"fru": 1}]}')
    with pytest.raises(DataError, match="links file"):
        Catalogue.open(toolbox)
