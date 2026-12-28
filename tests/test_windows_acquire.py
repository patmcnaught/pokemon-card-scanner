"""scan_server acquisition loop against fake_twain (simulated driver, no hardware)."""
import importlib
import json
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.services.card_visual import BackLibrary
from app.services.pairing import pair_folder
from tests.fixtures import sheet_pages

WIN = Path(__file__).resolve().parent.parent / "windows-scanner"


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("SCAN_OUTPUT_DIR", str(tmp_path / "win"))
    monkeypatch.setenv("SCANNER_TOKEN", "tok")
    monkeypatch.setenv("SCANNER_SIMULATE", "1")
    sys.path.insert(0, str(WIN))
    for m in ("scan_server", "fake_twain", "twain_ext"):
        sys.modules.pop(m, None)
    mod = importlib.import_module("scan_server")
    fake = importlib.import_module("fake_twain")
    return mod, fake, TestClient(mod.app)


def _scan(mod, client, source, fake, **body):
    mod.twain = fake.install(source)
    r = client.post("/scan", json={"dpi": 300, **body}, headers={"X-Scanner-Token": "tok"})
    assert r.status_code == 202, r.text
    for _ in range(300):
        if mod._job["state"] != "scanning":
            break
        time.sleep(0.01)
    d = Path(mod.OUTPUT_DIR) / r.json()["batch_id"]
    return mod._job, json.loads((d / "manifest.json").read_text()), d


def _pages(n):
    out = []
    for i in range(n):
        out += list(sheet_pages(i))
    return out


def test_all_pages_written_with_driver_metadata(server):
    mod, fake, client = server
    job, m, d = _scan(mod, client, fake.FakeSource(_pages(5)), fake)
    assert job["state"] == "complete" and len(m["pages"]) == 10       # old loop stopped after 1
    assert [p["sheet"] for p in m["pages"]] == [1, 1, 2, 2, 3, 3, 4, 4, 5, 5]
    assert {p["sheet_source"] for p in m["pages"]} == {"driver_document"}
    assert [p["sheet_side"] for p in m["pages"][:2]] == ["top", "bottom"]
    assert m["pages"][0]["driver_raw"]["layout_document"] == 1
    res = pair_folder(d, library=BackLibrary())
    assert len(res.pairs) == 5


def test_driver_drop_with_document_numbers_isolated(server):
    mod, fake, client = server
    job, m, d = _scan(mod, client, fake.FakeSource(_pages(6), drop={5}), fake)  # back of card 3
    res = pair_folder(d, library=BackLibrary())
    assert [p.key for p in res.pairs] == ["sheet-0001", "sheet-0002", "sheet-0004", "sheet-0005", "sheet-0006"]


def test_no_document_numbers_falls_back_to_duplex_order(server):
    mod, fake, client = server
    job, m, d = _scan(mod, client, fake.FakeSource(_pages(4), ext_docs=False, ext_side=False), fake)
    assert {p["sheet_source"] for p in m["pages"]} == {"duplex_order"}
    assert m["driver_metadata"] == {"document_number": False, "page_side": False}


def test_layout_sheet_source(server, monkeypatch):
    mod, fake, client = server
    monkeypatch.setenv("SCANNER_SHEET_SOURCE", "layout")
    job, m, d = _scan(mod, client, fake.FakeSource(_pages(3), ext_docs=False), fake)
    assert [p["sheet"] for p in m["pages"]] == [1, 1, 2, 2, 3, 3]


def test_cancel_stops_and_keeps_pages(server):
    mod, fake, client = server
    src = fake.FakeSource(_pages(6))
    orig = src._end_xfer

    def slow_end():
        if src.pos == 2:
            mod._cancel.set()
        return orig()
    src._end_xfer = slow_end
    job, m, d = _scan(mod, client, src, fake)
    assert job["state"] == "stopped" and m["status"] == "stopped"
    assert 3 <= len(m["pages"]) < 12


def test_expected_sheets_recorded(server):
    mod, fake, client = server
    job, m, d = _scan(mod, client, fake.FakeSource(_pages(2)), fake, expected_sheets=3)
    assert m["expected_sheets"] == 3
    res = pair_folder(d, library=BackLibrary())
    assert all(p.provisional_location for p in res.pairs)
