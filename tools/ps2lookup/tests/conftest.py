from __future__ import annotations

import json
from pathlib import Path

import pytest

from ps2lookup import Catalogue

FRU = {
    "documents": [
        ["IBM EPRM", "8573 FRU P/N", "https://eprm.ardent-tool.com/eprm/1.htm"],
        ["IBM manuals", "PS/2 Hardware Maintenance Manual", "https://www.ardent-tool.com/docs/hmm.pdf"],
        ["IBM PC Service Information", "Type 8525 FRU Listing", "https://ps-2.kev009.com/x/b5e2.htm"],
    ],
    "parts": [
        ["33F8354", [
            [1, "Battery", "PS/2", "8573", [["manufacturing", "15F8409"]], "page 4", "FRU label"],
            [0, "9557 Battery", "PS/2, PC Server", "8573, 9557", [], "table 1, row 2", "manual parts list"],
        ]],
        ["00F2052", [[2, "MONO 12-Inch", "PS/2", "8525", [["marketing", "78X8905"]], "row 1", "FRU column"]]],
        ["00F2054", [[2, "MONO 12-Inch", "PS/2", "8525", [["marketing", "78X8905"]], "row 2", "FRU column"]]],
        ["0001200", [[0, "Processor", "PC Server", "8573-121", [], "row 9", "FRU column"]]],
        ["55B1234", [[0, "", "", "", [], "row 10", "FRU column"]]],
        ["74F9415", [[0, "Token Ring 16/4 Adapter/A", "PS/2", "8573", [], "row 11", "FRU column"]]],
        ["25H4379", [[0, "Ethernet 10/100 PCI Adapter", "PC Server", "", [], "row 12", "FRU column"]]],
        ["80F1939", [[0, "Token Ring 16/4 Adapter Cable", "PS/2", "", [], "row 13", "FRU column"]]],
    ],
}

MCA = {
    "records": [
        ["8EFE", None, "SCSI", "IBM PS/2 SCSI ADAPTER W/O CACHE", "MCA.DAT (January 2000)",
         "https://www.ardent-tool.com/utils/qbmca.html", None, None, None, None, "ID lookup"],
        ["8EFE", "@8EFE-1.ADF", "SCSI", "IBM PS/2 SCSI Adapter", "IBM PCCBBS mirror",
         "https://ps-2.kev009.com/pccbbs/adf_files/%408EFE-1.ADF", None, "aa", "IBM PS/2 SCSI Adapter", None, "ADF"],
        ["8EFE", "@8efe.adf", "SCSI", "IBM PS/2 SCSI Adapter", "Ardent Tools",
         "https://www.ardent-tool.com/adapters/adf/@8efe.adf", "1.3", "bb", "IBM PS/2 SCSI Adapter", "ADF header", "ADF"],
        ["FBFF", "@FBFF.ADF", "System board", "Model 50 planar", "MCA Mafia", None, None, None, None, None,
         "Planar ADF"],
        ["E001", "@e001.adf", "Token Ring", "IBM Token-Ring Network 16/4 Adapter/A", "Ardent Tools",
         "https://www.ardent-tool.com/adapters/adf/@e001.adf", None, "cc", "IBM Token-Ring Network 16/4 Adapter/A",
         None, "ADF"],
        ["8F62", "@8f62.adf", "Ethernet", "IBM 10/100 Ethernet Adapter", "Ardent Tools",
         "https://www.ardent-tool.com/adapters/adf/@8f62.adf", None, "dd", "IBM 10/100 Ethernet Adapter",
         None, "ADF"],
        [None, "@085.pep", "Unclassified", "?", "Ardent Tools", "https://www.ardent-tool.com/x/@085.pep",
         None, None, None, None, "PEP"],
    ],
    "planars": {"FBFF": ["PS/2 Model 50-021", "PS/2 Model 50Z"]},
    "planarSource": "https://www.ardent-tool.com/tech/PlanarID_List.html",
}


def write_toolbox(root: Path, version: str = "9.9.9", fru: dict = FRU, mca: dict = MCA) -> Path:
    (root / "fru-lookup").mkdir(parents=True, exist_ok=True)
    (root / "mca-lookup").mkdir(parents=True, exist_ok=True)
    (root / "VERSION").write_text(version + "\n")
    (root / "fru-lookup/fru-data.js").write_text("window.ps2LookupData = " + json.dumps(fru) + ";\n")
    (root / "mca-lookup/catalogue-data.js").write_text("window.ps2LookupData = " + json.dumps(mca) + ";\n")
    return root


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    monkeypatch.delenv("PS2_TOOLBOX_DIR", raising=False)
    monkeypatch.setenv("PS2LOOKUP_CACHE_DIR", str(tmp_path / "cache"))


@pytest.fixture
def toolbox(tmp_path) -> Path:
    return write_toolbox(tmp_path / "toolbox")


@pytest.fixture
def catalogue(toolbox) -> Catalogue:
    return Catalogue.open(toolbox)
