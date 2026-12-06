from __future__ import annotations

import io
import json
import subprocess
import sys

import pytest

from ps2lookup.cli import main


def run(capsys, *argv):
    code = main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


def test_json_output_and_exit_zero(capsys, toolbox):
    code, out, _ = run(capsys, "--data-dir", str(toolbox), "lookup", "--json", "33F8354", "@8efe")
    assert code == 0
    document = json.loads(out)
    assert list(document) == [
        "schema_version", "engine_version", "data_version", "data_commit", "data_hash", "results",
    ]
    assert [r["query"] for r in document["results"]] == ["33F8354", "@8efe"]
    assert document["results"][1]["matches"][0]["adf_ids"] == ["8EFE"]


def test_no_match_exits_one_and_still_prints(capsys, toolbox):
    code, out, _ = run(capsys, "--data-dir", str(toolbox), "lookup", "--json", "33F8354", "ZZZZ9")
    assert code == 1
    results = json.loads(out)["results"]
    assert results[1]["matches"] == [] and results[0]["matches"]


def test_text_output(capsys, toolbox):
    code, out, _ = run(capsys, "--data-dir", str(toolbox), "lookup", "78X8905", "ZZZZ9")
    assert code == 1
    assert "78X8905: 2 matches" in out and "related" in out and "ZZZZ9: no match" in out


def test_stdin(capsys, toolbox, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO("33F8354\n\n8EFE\n"))
    code, out, _ = run(capsys, "--data-dir", str(toolbox), "lookup", "--stdin", "--json")
    assert code == 0
    assert [r["query"] for r in json.loads(out)["results"]] == ["33F8354", "8EFE"]


def test_data_error_exits_two(capsys, tmp_path):
    code, out, err = run(capsys, "--data-dir", str(tmp_path / "missing"), "lookup", "33F8354")
    assert code == 2 and out == "" and "data_dir" in err


def test_bad_kind_and_empty_query_exit_two(capsys, toolbox):
    assert run(capsys, "--data-dir", str(toolbox), "lookup", "--kinds", "memory", "x")[0] == 2
    assert run(capsys, "--data-dir", str(toolbox), "lookup")[0] == 2


def test_usage_error_exits_two(capsys):
    with pytest.raises(SystemExit) as stop:
        main(["nonsense"])
    assert stop.value.code == 2


def test_version(capsys, toolbox):
    code, out, _ = run(capsys, "--data-dir", str(toolbox), "version", "--json")
    assert code == 0 and json.loads(out)["data_version"] == "9.9.9"


def test_help_via_entry_point():
    done = subprocess.run([sys.executable, "-m", "ps2lookup.cli", "--help"], capture_output=True, text=True)
    assert done.returncode == 0 and "Exit codes" in done.stdout
