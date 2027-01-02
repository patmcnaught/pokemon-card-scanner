"""The future integration interface runs end to end on an exported model (untrained weights here;
this checks plumbing, hashing and abstention, not accuracy)."""

import numpy as np
import pytest
import torch

from app.services.cardedge import infer
from training.cardedge import export, model as M, synth


@pytest.fixture(scope="module")
def onnx_path(tmp_path_factory):
    p = tmp_path_factory.mktemp("m") / "m.onnx"
    torch.manual_seed(0)
    export.export(M.CardEdgeM0(), str(p))
    return str(p)


def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("CARDEDGE_ENABLED", raising=False)
    assert not infer.enabled()


def test_hash_is_enforced(onnx_path):
    with pytest.raises(ValueError):
        infer.load(onnx_path, "0" * 64)


def test_measure_side_runs_and_reports_a_versioned_result(onnx_path):
    m = infer.load(onnx_path, infer.file_sha256(onnx_path))
    s, page, truth = synth.make("overfit", 20, family="modern_yellow", negative=None)
    r = infer.measure_side(page, 600, m)
    assert r["version"] == "cardedge-m0" and r["status"] in ("measured", "abstained")
    assert set(r["axes"]) == {"left_right", "top_bottom"}
    black = np.zeros((2400, 1800, 3), np.uint8)
    r2 = infer.measure_side(black, 600, m)
    assert r2["status"] == "abstained" and r2["why"].startswith("geometry")
