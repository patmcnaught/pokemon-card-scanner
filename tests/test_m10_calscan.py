"""Physical calibration scans: isolated from inventory at every layer, identified and measured
without SKUs, drafts or eBay records, and reconciled one to one with the inventory using
product, image similarity and border geometry. Synthetic scans only."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import httpx
import pytest

from app.models import Session
from app.services import calscan
from app.services.jobs import JobQueue
from app.services.processing import Processing
from app.services.scan_transfer import ScanTransfer
from tests.synthetic_cards import make_card
from tests.test_publish_safety import FakeEbay, env  # noqa: F401  (fixture)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "windows-scanner"))
from batch_writer import BatchWriter  # noqa: E402

# physical cards: front borders (L R T B), back borders, product
A = ((2.0, 3.2, 2.6, 2.6), (3.0, 3.3, 3.4, 2.9))      # inventory card s1-0000, product 100
B = ((2.7, 2.5, 2.3, 2.9), (3.4, 2.9, 3.1, 3.2))      # inventory card s1-0001, product 101
A2 = ((2.6, 2.6, 2.9, 2.3), (2.8, 3.5, 3.0, 3.3))     # another physical copy of product 100
C = ((2.4, 2.8, 2.5, 2.7), (3.1, 3.2, 3.2, 3.1))      # a card not in inventory, product 900


def _w(t):
    return dict(zip(("left", "right", "top", "bottom"), t))


def _pages(card, seed, flip=False):
    import numpy as np
    front = make_card(_w(card[0]), seed=seed, art=True)
    # every back shows the same design (fixed artwork seed); only the borders (the cut) differ
    back = make_card(_w(card[1]), style="blue_back", seed=999, noise=0)
    # each physical card carries its own fine surface detail (halftone registration, paper, specks:
    # measured on real backs, app/services/fingerprint.py); every scan adds its own sensor noise
    phys = int(sum(v * 1000 * (k + 1) for k, v in enumerate(card[1]))) % (2 ** 31)
    tex = cv2.GaussianBlur(np.random.default_rng(phys).normal(0, 7, back.shape).astype(np.float32), (0, 0), 0.8)
    back = np.clip(back.astype(np.float32) + tex + np.random.default_rng(seed).normal(0, 2, back.shape), 0, 255).astype(np.uint8)
    if flip:
        front, back = cv2.rotate(front, cv2.ROTATE_180), cv2.rotate(back, cv2.ROTATE_180)
    return front, back


def _batch(root: Path, bid: str, cards) -> Path:
    bw = BatchWriter(root, bid, duplex=True, expected_sheets=len(cards), dpi=600)
    for card, seed, flip in cards:
        for j, img in enumerate(_pages(card, seed, flip)):
            ok, enc = cv2.imencode(".png", img)
            bw.add_page(enc.tobytes(), sheet_side="top" if j == 0 else "bottom", ext="png")
    bw.finish("complete")
    return bw.dir


class FakeScanServer:
    """The Windows scan server's /batches API over finished batch folders."""

    def __init__(self, root: Path):
        self.root = root

    def handler(self, req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p == "/batches":
            return httpx.Response(200, json=[{"batch_id": d.name, "status": json.loads((d / "manifest.json").read_text())["status"]}
                                             for d in sorted(self.root.iterdir()) if (d / "manifest.json").exists()])
        m = re.match(r"^/batches/([^/]+)/manifest$", p)
        if m:
            return httpx.Response(200, content=(self.root / m.group(1) / "manifest.json").read_bytes())
        m = re.match(r"^/batches/([^/]+)/files/([^/]+)$", p)
        if m:
            return httpx.Response(200, content=(self.root / m.group(1) / m.group(2)).read_bytes())
        return httpx.Response(404)


class FakePipeline:
    """Identification stand-in: product by the sheet's synthetic card, None for unknown cards."""
    mode = "balanced"

    def __init__(self, products: dict):
        self.products, self.dir = products, None

    def identify(self, path, key="card", mode=None, dpi=None):
        sheet = int(re.search(r"-s(\d{4})-", Path(path).name).group(1))
        pid = self.products.get((Path(path).parent.name, sheet))
        prod = SimpleNamespace(product_id=pid, name=f"Mon{pid}", set_name="Base", number=str(pid), rarity="Common") if pid else None
        return SimpleNamespace(status="matched" if pid else "unresolved", product=prod, confidence=0.97 if pid else 0.2,
                               printing="Normal", needs=[] if pid else ["identity"], seconds=0.1, candidates=[], evidence=[])


@pytest.fixture
def cal(env, tmp_path, monkeypatch):
    client, db, _ = env
    monkeypatch.setenv("CALIBRATION_DIR", str(tmp_path / "calibration"))
    calscan._store = None
    remote = tmp_path / "windows"
    remote.mkdir()
    scan_dir = tmp_path / "inventory-scans"
    scan_dir.mkdir()
    q = JobQueue(tmp_path / "jobs.db")
    t = ScanTransfer("http://scan", "tok", scan_dir, client=httpx.Client(transport=httpx.MockTransport(FakeScanServer(remote).handler)))
    # inventory: s1-0000 is physical card A (product 100), s1-0001 is B (product 101)
    for cid, card, pid in (("s1-0000", A, 100), ("s1-0001", B, 101)):
        f, b = _pages(card, seed=7)
        fp, bp = tmp_path / f"{cid}-f.png", tmp_path / f"{cid}-b.png"
        cv2.imwrite(str(fp), f)
        cv2.imwrite(str(bp), b)
        c = db.get_card(cid)
        c.path, c.back_path = str(fp), str(bp)
        c.catalog_entry.product_id = pid
        c.details = {**(c.details or {}), "scan_dpi": 600}
        db.update_card(c)
    return SimpleNamespace(client=client, db=db, q=q, transfer=t, remote=remote, scan_dir=scan_dir, tmp=tmp_path)


def _start(env_, bid, run=1, monkeypatch=None):
    from app.routers import scanner as sr
    monkeypatch.setattr(sr, "_remote", lambda method, path, **kw: {"batch_id": bid} if path == "/scan" else {})
    r = env_.client.post("/api/calscan/start", json={"run": run, "expected_sheets": 4})
    assert r.status_code == 200, r.text
    return r.json()


def _run_jobs(env_, cp: calscan.CalProcessing, proc: Processing):
    handlers = {**proc.handlers(), **cp.handlers()}
    for _ in range(200):
        job = env_.q.claim(list(handlers))
        if not job:
            return
        try:
            handlers[job.kind](job.target)
            env_.q.complete(job.id, {}) if hasattr(env_.q, "complete") else None
        except Exception as e:                 # noqa: BLE001
            env_.q.fail(job.id, str(e)) if hasattr(env_.q, "fail") else None
            raise


def _snapshot(db):
    rows = [(c.id, c.sku, c.box, c.row, c.position, c.inventory_uuid, c.price_cents, c.approved, c.ebay_status)
            for s in db.list_sessions(1000, 0) for c in db.get_session_cards(s.id)]
    return rows, db.get_setting("storage_next_slot"), len(db.list_sessions(1000, 0))


def test_calibration_scan_is_isolated_and_reconciled(cal, monkeypatch):
    before = _snapshot(cal.db)
    # a calibration run: A again (flipped in the feeder), another copy of product 100, B, a new card C,
    # and an unidentified card that matches nothing
    out = _start(cal, "batch-20261231-100000", monkeypatch=monkeypatch)
    assert out["mode"] == "calibration" and calscan.is_calibration("batch-20261231-100000")
    _batch(cal.remote, "batch-20261231-100000", [(A, 31, True), (A2, 33, False), (B, 35, False), (C, 37, False),
                                                 (((2.5, 2.5, 2.5, 2.5), (3.0, 3.0, 3.0, 3.0)), 39, False)])
    # and a normal inventory scan finished at the same time
    _batch(cal.remote, "batch-20261231-100500", [(C, 41, False)])
    products = {("batch-20261231-100000", 1): 100, ("batch-20261231-100000", 2): 100, ("batch-20261231-100000", 3): 101,
                ("batch-20261231-100000", 4): 900}
    proc = Processing(cal.db, cal.q, transfer=cal.transfer)
    cp = calscan.CalProcessing(cal.db, cal.q, FakePipeline(products))
    proc.transfer("scanner")
    store = calscan.get_store()
    # the calibration batch landed in the calibration folder with its marker; the normal one in the scan folder
    assert (store.scans / "batch-20261231-100000" / calscan.MARKER).exists()
    assert not (cal.scan_dir / "batch-20261231-100000").exists()
    assert (cal.scan_dir / "batch-20261231-100500" / "manifest.json").exists()
    kinds = {(j.kind, Path(j.target).name) for j in cal.q.list()} if hasattr(cal.q, "list") else None
    if kinds is not None:
        assert ("cal_ingest", "batch-20261231-100000") in kinds and ("ingest", "batch-20261231-100500") in kinds
        assert ("ingest", "batch-20261231-100000") not in kinds
    # process only the calibration work (the normal batch would be inventory: not run here)
    cp.cal_ingest(str(store.scans / "batch-20261231-100000"))
    cards = store.cards("batch-20261231-100000")
    assert [c["id"] for c in cards] == [f"cal-batch-20261231-100000-{i:04d}" for i in range(1, 6)]
    assert all(c["status"] == "paired" and c["checksums_ok"] == 1 and len(c["front_sha"]) == 64 for c in cards), [(c["status"], c["pair_status"], c["error"]) for c in cards]
    for c in cards:
        cp.cal_process(c["id"])
    rows = calscan.reconcile(cal.db, store)
    cls = {store.card(k)["position"]: v for k, v in rows.items()}
    assert cls[1]["class"] == "existing" and cls[1]["match_card"] == "s1-0000"        # the same physical card, flipped
    assert cls[1]["evidence"]["geometry"]["flipped"] is True and cls[1]["split"] == "development"
    assert cls[2]["class"] == "unseen" and "different cut" in cls[2]["why"]            # same product, another copy
    assert cls[2]["split"] == "validation"
    assert any(x["ref"] == "inv:s1-0000" and x["rejected"] for x in cls[2]["competing"])   # the rejected inventory copy is listed
    assert cls[3]["class"] == "existing" and cls[3]["match_card"] == "s1-0001"
    assert cls[4]["class"] == "unseen" and cls[4]["split"] == "validation"
    assert cls[5]["class"] == "unresolved" and cls[5]["split"] == "excluded"
    # inventory untouched: same records, SKUs, slots, prices, approvals, slot counter, sessions; no draft or identify jobs
    assert _snapshot(cal.db) == before
    if hasattr(cal.q, "list"):
        assert not [j for j in cal.q.list() if j.kind in ("identify", "price", "draft") and j.target.startswith("cal-")]
    # report
    rep = cal.client.get("/api/calscan/report").json()
    r1 = rep["runs"]["1"]
    assert r1["sheets"] == 5 and r1["paired"] == 5 and r1["identified"] == 4
    assert r1["classes"] == {"existing": 2, "possible": 0, "unseen": 2, "unresolved": 1}
    assert r1["centering_coverage"]["back top_bottom"] == [5, 5]
    assert set(rep["inventory_not_seen"]) >= {"s1-0002", "s1-0003"} and "s1-0000" not in rep["inventory_not_seen"]


def test_calibration_batches_can_never_become_inventory(cal, monkeypatch):
    _start(cal, "batch-20261231-110000", monkeypatch=monkeypatch)
    folder = _batch(cal.remote, "batch-20261231-110000", [(A, 51, False)])
    proc = Processing(cal.db, cal.q, transfer=cal.transfer)
    # ingest refuses the registered batch wherever its folder is
    assert proc.ingest(str(folder))["skipped"].startswith("calibration scan")
    # the database refuses a session from it, from the calibration folder, or from a marked folder
    with pytest.raises(calscan.CalibrationIsolationError):
        cal.db.create_session(Session(id="batch-20261231-110000", folder=str(folder), cards=[]))
    calscan.get_store()
    with pytest.raises(calscan.CalibrationIsolationError):
        cal.db.create_session(Session(id="other", folder=str(calscan.get_store().scans / "x"), cards=[]))
    marked = cal.tmp / "marked"
    marked.mkdir()
    calscan.mark_folder(marked)
    with pytest.raises(calscan.CalibrationIsolationError):
        cal.db.create_session(Session(id="other2", folder=str(marked), cards=[]))
    # the old "create session from a folder" API refuses it too
    r = cal.client.post("/api/sessions", json={"folder": str(folder)})
    assert r.status_code >= 400
    # calibration card ids are not inventory: no card, nothing to approve, price or publish
    assert cal.db.get_card("cal-batch-20261231-110000-0001") is None
    assert cal.client.get("/api/cards/cal-batch-20261231-110000-0001/centering").status_code == 404
    # normal inventory sessions still work
    cal.db.create_session(Session(id="batch-normal", folder=str(cal.tmp), cards=[]))
    assert cal.db.get_session("batch-normal")


def test_start_cancels_the_scan_when_registration_fails(cal, monkeypatch):
    from app.routers import scanner as sr
    calls = []
    monkeypatch.setattr(sr, "_remote", lambda method, path, **kw: calls.append(path) or ({"batch_id": "b-x"} if path == "/scan" else {}))
    monkeypatch.setattr(calscan.CalStore, "register_batch", lambda *a, **k: (_ for _ in ()).throw(OSError("disk")))
    r = cal.client.post("/api/calscan/start", json={"run": 1})
    assert r.status_code == 500 and calls == ["/scan", "/scan/cancel"]
    assert cal.client.post("/api/calscan/start", json={"run": 3}).status_code == 400


def test_repeat_scan_pairs_with_the_first_and_keeps_groups(cal, monkeypatch):
    store = calscan.get_store()
    proc = Processing(cal.db, cal.q, transfer=cal.transfer)
    products = {}
    for run, bid, seeds in ((1, "batch-20261231-120000", (61, 63)), (2, "batch-20261231-130000", (65, 67))):
        _start(cal, bid, run=run, monkeypatch=monkeypatch)
        _batch(cal.remote, bid, [(C, seeds[0], False), (A, seeds[1], False), (B, seeds[1] + 100, False)])
        products.update({(bid, 1): 900, (bid, 2): 100, (bid, 3): 101})
        proc.transfer("scanner")
        cp = calscan.CalProcessing(cal.db, cal.q, FakePipeline(products))
        cp.cal_ingest(str(store.scans / bid))
        for c in store.cards(bid):
            cp.cal_process(c["id"])
    rows = calscan.reconcile(cal.db, store)
    first_c, rep_c = rows["cal-batch-20261231-120000-0001"], rows["cal-batch-20261231-130000-0001"]
    assert first_c["class"] == "unseen" and rep_c["class"] == "existing"
    assert rep_c["match"] == "cal:cal-batch-20261231-120000-0001"
    assert rep_c["group"] == first_c["group"] and rep_c["split"] == "validation"       # one physical card, one group
    a2 = rows["cal-batch-20261231-130000-0002"]                 # A again: same feed position as its first scan
    assert a2["class"] == "existing" and a2["physical_id"] == "inv:s1-0000" and a2["group"] == "inventory:s1-0000"
    assert a2["split"] == "development" and a2["evidence"]["geometry"]["verdict"] == "match"
    rep = cal.client.get("/api/calscan/report").json()["repeat"]
    # every physical card seen in both runs: C (unseen) and A, B (inventory records)
    assert rep["pairs"] == 3 and rep["same_identification"] == 3 and rep["same_position"] == 3
    assert rep["centering_axes_both"] >= 2 and rep["centering_agree"] == rep["centering_axes_both"]


def test_a_persons_decision_overrides_and_never_touches_inventory(cal, monkeypatch):
    store = calscan.get_store()
    _start(cal, "batch-20261231-140000", monkeypatch=monkeypatch)
    _batch(cal.remote, "batch-20261231-140000", [(((2.5, 2.5, 2.5, 2.5), (3.0, 3.0, 3.0, 3.0)), 71, False),
                                                 (C, 73, False), (A2, 75, False)])
    proc = Processing(cal.db, cal.q, transfer=cal.transfer)
    proc.transfer("scanner")
    cp = calscan.CalProcessing(cal.db, cal.q, FakePipeline({}))
    cp.cal_ingest(str(store.scans / "batch-20261231-140000"))
    cid = "cal-batch-20261231-140000-0001"
    cp.cal_process(cid)
    calscan.reconcile(cal.db, store)
    before = _snapshot(cal.db)
    assert cal.client.post(f"/api/calscan/cards/{cid}/resolve", json={"decision": "existing"}).status_code == 400
    assert cal.client.post(f"/api/calscan/cards/{cid}/resolve", json={"decision": "merge"}).status_code == 400
    r = cal.client.post(f"/api/calscan/cards/{cid}/resolve", json={"decision": "existing", "target": "s1-0001"}).json()
    assert r["reconcile"]["class"] == "existing" and r["reconcile"]["match_card"] == "s1-0001"
    assert r["reconcile"]["why"] == "confirmed by a person" and r["reconcile"]["split"] == "development"
    r = cal.client.post(f"/api/calscan/cards/{cid}/resolve", json={"decision": "unseen"}).json()
    assert r["reconcile"]["class"] == "unseen" and r["reconcile"]["split"] == "validation"
    r = cal.client.post(f"/api/calscan/cards/{cid}/resolve", json={"decision": None}).json()
    assert r["reconcile"]["class"] == "unresolved"
    assert _snapshot(cal.db) == before
    assert cal.client.get(f"/api/calscan/cards/{cid}/image/front").headers["content-type"] == "image/jpeg"
    assert cal.client.get("/api/calscan/export").json()["format"] == "pcs-calibration-scans"


def test_geometry_comparison():
    g = lambda f, b: {"borders": {"front": _w(f), "back": _w(b)}, "cut": {}}
    same = calscan.compare_geometry(g(A[0], A[1]), g(tuple(x + 0.04 for x in A[0]), A[1]))
    assert same["verdict"] == "match" and same["n"] == 8
    flipped = calscan.compare_geometry(g(A[0], A[1]), g((A[0][1], A[0][0], A[0][3], A[0][2]), (A[1][1], A[1][0], A[1][3], A[1][2])))
    assert flipped["verdict"] == "match" and flipped["flipped"]
    assert calscan.compare_geometry(g(A[0], A[1]), g(A2[0], A2[1]))["verdict"] == "different"
    # every border 0.07 mm off: within the per-border limit but not the same cut on average
    shifted = calscan.compare_geometry(g(A[0], A[1]), g(tuple(x + 0.07 for x in A[0]), tuple(x + 0.07 for x in A[1])))
    assert shifted["verdict"] == "insufficient" and shifted["mean"] > calscan.GEO_MATCH_MEAN_MM
    few = calscan.compare_geometry({"borders": {"front": {"left": 2.0}}, "cut": {}}, {"borders": {"front": {"left": 2.02}}, "cut": {}})
    assert few["verdict"] == "insufficient"
