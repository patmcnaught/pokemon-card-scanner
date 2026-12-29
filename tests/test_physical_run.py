"""scripts/physical_run.py scoring: pure, never reruns recognition, never modifies a frozen
result, and validates dataset identity and completeness (simulated result/truth data)."""

import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("physical_run", Path(__file__).resolve().parent.parent / "scripts" / "physical_run.py")
pr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pr)

B = "batch-20990101-000000"
TRUTH = {"batches": {B: {"pages": {
    "p1.png": {"role": "front", "sheet": 1, "product_id": 11}, "p2.png": {"role": "back", "sheet": 1},
    "p3.png": {"role": "front", "sheet": 2, "product_id": 22}, "p4.png": {"role": "back", "sheet": 2},
    "p5.png": {"role": "front", "sheet": 3, "product_id": 33}, "p6.png": {"role": "back", "sheet": 3},
    "p7.png": {"role": "front", "sheet": 4, "product_id": None}, "p8.png": {"role": "back", "sheet": 4},
}}}}


def card(front, back, status="matched", pid=None, pair="paired"):
    c = {"id": front, "front": front, "back": back, "pair_status": pair}
    if status is not None:
        c.update(status=status, product_id=pid)
    return c


def report(cards, batch=B, manifest="abc"):
    return {"batch": batch, "modes": {"fast": {"cards": cards}},
            "provenance": {"dataset": {"batch": batch, "manifest_sha256": manifest}}}


GOOD = [card("p1.png", "p2.png", pid=11), card("p3.png", "p4.png", pid=99),
        card("p5.png", "p6.png", status="review"), card("p7.png", "p8.png", status="review")]


def test_scores_each_sheet():
    r = pr.score(report(GOOD), TRUTH, {"manifest_sha256": "abc"})
    s = r["modes"]["fast"]
    assert not r["errors"]
    assert (s["correct"], s["wrong"], s["review"], s["paired_right"], s["not_in_catalog"]) == (1, 1, 2, 4, 1)
    assert s["wrong_cards"] == [{"front": "p3.png", "got": 99, "truth": 22}]
    assert [x["outcome"] for x in s["per_sheet"]] == ["correct", "wrong", "review", "review"]


def test_wrong_back_and_quarantine():
    cards = [card("p1.png", "p4.png", pid=11), card("p3.png", None, status=None, pair="quarantined")] + GOOD[2:]
    s = pr.score(report(cards), TRUTH)["modes"]["fast"]
    assert s["paired_wrong"] == 1 and s["quarantined"] == 1


def test_missing_unexpected_incomplete_and_duplicates():
    cards = [card("p1.png", "p2.png", pid=11), card("p1.png", "p2.png", pid=11),          # duplicate
             card("p5.png", "p6.png", status=None),                                        # incomplete
             card("x9.png", "x10.png", pid=5)]                                              # unexpected
    r = pr.score(report(cards), TRUTH)
    s = r["modes"]["fast"]
    assert s["duplicates"] == ["p1.png"] and any("duplicate" in e for e in r["errors"])
    assert s["incomplete"] == ["p5.png"] and s["unexpected"] == ["x9.png"]
    assert set(s["missing"]) == {"p3.png", "p7.png"}
    assert any("missing" in w for w in r["warnings"])


def test_dataset_identity():
    assert any("no pages" in e for e in pr.score(report(GOOD, batch="other"), TRUTH)["errors"])
    r = pr.score(report(GOOD), TRUTH, {"manifest_sha256": "different"})
    assert any("checksum differs" in e for e in r["errors"])
    rep = report(GOOD)
    rep["provenance"]["dataset"]["batch"] = "batch-elsewhere"
    assert any("provenance is for batch" in e for e in pr.score(rep, TRUTH)["errors"])
    rep = report(GOOD)
    del rep["provenance"]
    assert any("no dataset checksum" in w for w in pr.score(rep, TRUTH)["warnings"])


def test_score_only_never_runs_recognition_or_touches_the_result(tmp_path, monkeypatch):
    monkeypatch.setattr(pr, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("recognition ran")))
    monkeypatch.setattr(pr, "PRIVATE", tmp_path / "nowhere")
    res_dir = tmp_path / "res"
    res_dir.mkdir()
    rp = res_dir / "result.json"
    rep = report(GOOD)
    rp.write_text(json.dumps(rep))
    tp = tmp_path / "truth.json"
    tp.write_text(json.dumps(TRUTH))
    before = hashlib.sha256(rp.read_bytes()).hexdigest()
    res1, out1 = pr.score_only(rp, tp)
    res2, out2 = pr.score_only(rp, tp)
    assert hashlib.sha256(rp.read_bytes()).hexdigest() == before
    assert out1 != out2 and out1.exists() and out2.exists()          # never overwrites earlier scores
    assert res1["result_sha256"] == before and res1["modes"]["fast"]["correct"] == 1


def test_score_only_uses_provenance_file_for_older_results(tmp_path, monkeypatch):
    """Results frozen before provenance was embedded keep a provenance.json beside them."""
    batch_dir = tmp_path / "physical" / B
    batch_dir.mkdir(parents=True)
    (batch_dir / "manifest.json").write_text("{}")
    monkeypatch.setattr(pr, "PRIVATE", tmp_path)
    res_dir = tmp_path / "res"
    res_dir.mkdir()
    rep = report(GOOD)
    del rep["provenance"]
    (res_dir / "result.json").write_text(json.dumps(rep))
    (res_dir / "provenance.json").write_text(json.dumps({"dataset": {"batch": B, "manifest_sha256": "stale"}}))
    tp = tmp_path / "truth.json"
    tp.write_text(json.dumps(TRUTH))
    res, _ = pr.score_only(res_dir / "result.json", tp)
    assert any("checksum differs" in e for e in res["errors"])         # the batch folder changed since
    (res_dir / "provenance.json").write_text(json.dumps({"dataset": {"batch": B, "manifest_sha256":
                                                                    hashlib.sha256(b"{}").hexdigest()}}))
    res, _ = pr.score_only(res_dir / "result.json", tp)
    assert not res["errors"]
