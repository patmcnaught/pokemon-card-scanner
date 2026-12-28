"""Windows scan server <-> Sol transfer, both ends real, TWAIN absent (simulated batches)."""

import importlib
import sys
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.services.pairing import pair_folder
from app.services.scan_transfer import ScanTransfer, TransferError
from tests.fixtures import BatchWriter, back_bytes, front_bytes

WIN = Path(__file__).resolve().parent.parent / "windows-scanner"


@pytest.fixture
def server(tmp_path, monkeypatch):
    out = tmp_path / "win"
    monkeypatch.setenv("SCAN_OUTPUT_DIR", str(out))
    monkeypatch.setenv("SCANNER_TOKEN", "tok")
    sys.path.insert(0, str(WIN))
    sys.modules.pop("scan_server", None)
    mod = importlib.import_module("scan_server")
    return mod, out, TestClient(mod.app)


def _batch(out, bid, n=3, finish="complete"):
    bw = BatchWriter(out, bid)
    for i in range(n):
        bw.add_page(front_bytes(i)); bw.add_page(back_bytes(i))
    if finish:
        bw.finish(finish)
    return bw


def test_pull_complete_batch_and_pair(server, tmp_path):
    mod, out, client = server
    _batch(out, "batch-20261228-100000", 3)
    t = ScanTransfer("http://testserver", "tok", tmp_path / "sol", client)
    [r] = t.pull_all()
    assert r.status == "transferred" and r.downloaded == 6
    res = pair_folder(tmp_path / "sol" / "batch-20261228-100000")
    assert len(res.pairs) == 3 and not res.quarantined
    assert t.pull("batch-20261228-100000").status == "already_present"


def test_batch_still_scanning_is_not_pulled(server, tmp_path):
    mod, out, client = server
    _batch(out, "batch-20261228-100001", 2, finish=None)
    t = ScanTransfer("http://testserver", "tok", tmp_path / "sol", client)
    assert t.pull_all() == []
    assert t.pull("batch-20261228-100001").status == "not_final"
    assert not (tmp_path / "sol" / "batch-20261228-100001").exists()


def test_wrong_token_rejected(server, tmp_path):
    mod, out, client = server
    t = ScanTransfer("http://testserver", "nope", tmp_path / "sol", client)
    with pytest.raises(TransferError) as e:
        t.list_remote()
    assert e.value.status_code == 401


def test_interrupted_transfer_resumes(server, tmp_path):
    mod, out, client = server
    _batch(out, "batch-20261228-100002", 3)
    calls = {"n": 0}

    real_get = client.get

    def flaky_get(url, **kw):
        if "/files/" in url:
            calls["n"] += 1
            if calls["n"] == 3:
                raise httpx.ConnectError("network down")
        return real_get(url, **kw)

    client.get = flaky_get
    t = ScanTransfer("http://testserver", "tok", tmp_path / "sol", client)
    r = t.pull("batch-20261228-100002")
    assert r.status == "failed" and r.downloaded == 5
    assert not (tmp_path / "sol" / "batch-20261228-100002").exists()  # nothing half-visible
    r = t.pull("batch-20261228-100002")
    assert r.status == "transferred" and r.downloaded == 1  # only the missing file


def test_file_altered_on_server_fails_checksum(server, tmp_path):
    mod, out, client = server
    bw = _batch(out, "batch-20261228-100003", 2)
    (bw.dir / bw.pages[1]["file"]).write_bytes(back_bytes(99))
    t = ScanTransfer("http://testserver", "tok", tmp_path / "sol", client)
    r = t.pull("batch-20261228-100003")
    assert r.status == "failed" and "checksum" in r.errors[0]


def test_server_only_serves_manifest_files(server):
    mod, out, client = server
    bw = _batch(out, "batch-20261228-100004", 1)
    (bw.dir / "secret.txt").write_text("x")
    h = {"X-Scanner-Token": "tok"}
    assert client.get("/batches/batch-20261228-100004/files/secret.txt", headers=h).status_code == 404
    assert client.get("/batches/..%2F..%2Fetc/manifest", headers=h).status_code in (400, 404)


def test_scan_without_twain_reports_error_and_releases_lock(server):
    mod, out, client = server
    h = {"X-Scanner-Token": "tok"}
    assert client.post("/scan", json={"dpi": 450}, headers=h).status_code == 400
    r = client.post("/scan", json={"dpi": 300}, headers=h)
    assert r.status_code == 202
    for _ in range(100):
        if mod._job["state"] != "scanning":
            break
        time.sleep(0.01)
    assert mod._job["state"] == "error"
    assert client.post("/scan", json={"dpi": 600}, headers=h).status_code == 202  # lock released


def test_server_refuses_without_token_configured(server, monkeypatch):
    mod, out, client = server
    monkeypatch.setattr(mod, "TOKEN", "")
    assert client.get("/batches", headers={"X-Scanner-Token": ""}).status_code == 503
