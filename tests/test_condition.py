"""Condition assessment (simulated: synthetic scans with known wear drawn on them). These test
the rules and measurements, not real-world accuracy: thresholds are provisional until the
physical calibration (CONDITION_ASSESSMENT.md)."""

import cv2
import numpy as np
import pytest

from app.services import condition as cond
from tests.test_image_derivatives import CARD_H, CARD_W, DPI, M, _front, _navy_back, _on_black


def _write(tmp_path, name, img):
    p = tmp_path / name
    cv2.imwrite(str(p), img)
    return str(p)


def _pair(tmp_path, back_img=None, front_img=None):
    return (_write(tmp_path, "f.png", front_img if front_img is not None else _on_black(_front())),
            _write(tmp_path, "b.png", back_img if back_img is not None else _on_black(_navy_back())))


class FakeModel:
    def __init__(self, reply=None, fail=False, name="fake"):
        self.reply, self.fail, self.model = reply, fail, name


@pytest.fixture
def fake_ask(monkeypatch):
    import app.services.local_vision as lv

    def ask(model, imgs, prompt, schema, **kw):
        if model.fail:
            raise ValueError("no JSON")
        return model.reply
    monkeypatch.setattr(lv, "ask_json", ask)


def reply(grade="NM", corners="none", crease="none visible"):
    return {"corners": {k: corners for k in ("front_tl", "front_tr", "front_bl", "front_br", "back_tl", "back_tr", "back_bl", "back_br")},
            "edge_whitening": "none", "creases_or_bends": crease, "scratches_or_marks": "unsure", "suggested": grade, "notes": ""}


def test_clean_card_is_never_assumed_near_mint_without_the_model(tmp_path):
    f, b = _pair(tmp_path)
    r = cond.assess(f, b, DPI, model=None)
    assert r["measured"]["back"]["measurable"] and r["suggested"] is None and r["confidence"] == "none"
    assert r.get("clean_measurements") and any("Near Mint" in x for x in r["reasons"])


def test_near_mint_needs_model_agreement(tmp_path, fake_ask):
    f, b = _pair(tmp_path)
    r = cond.assess(f, b, DPI, model=FakeModel(reply("NM")))
    assert r["suggested"] == "NM" and r["confidence"] == "medium"
    r = cond.assess(f, b, DPI, model=FakeModel(reply("unsure")))
    assert r["suggested"] is None


def test_white_wear_on_a_dark_border_is_found(tmp_path):
    back = _navy_back()
    rng = np.random.default_rng(1)
    for _ in range(140):                                   # white specks along the top and left edges
        x, y = int(rng.integers(40, CARD_W - 40)), int(rng.integers(0, 6))
        cv2.circle(back, (x, y), 2, (250, 250, 250), -1)
        cv2.circle(back, (y, int(rng.integers(40, CARD_H - 40))), 2, (250, 250, 250), -1)
    f, b = _pair(tmp_path, back_img=_on_black(back))
    r = cond.assess(f, b, DPI, model=None)
    kinds = [(o["side"], o["kind"]) for o in r["observations"]]
    assert ("back", "edge whitening") in kinds
    assert r["suggested"] in ("LP", "MP", "HP") and r["confidence"] == "low"     # measurements only


def test_chipped_corner_is_found(tmp_path):
    scan = _on_black(_navy_back())
    cv2.fillPoly(scan, [np.array([[M, M], [M + 45, M], [M, M + 45]])], (0, 0, 0))   # a chunk missing at top-left
    f, b = _pair(tmp_path, back_img=scan)
    r = cond.assess(f, b, DPI, model=None)
    tl = r["measured"]["back"]["corners"]["tl"]
    assert tl["missing"] > cond.CORNER_MINOR
    assert any(o["kind"] == "corner wear" and o["region"] == "corner tl" for o in r["observations"])


def test_scanner_streak_is_an_artifact_not_a_defect(tmp_path):
    scan = _on_black(_navy_back(), streak_col=400)
    scan[:, 400:403] = np.maximum(scan[:, 400:403], 230)       # bright line through margin and card
    f, b = _pair(tmp_path, back_img=scan)
    r = cond.assess(f, b, DPI, model=None)
    assert r["measured"]["back"]["streak_columns"]
    assert not any(o["kind"] == "edge whitening" and o["side"] == "back" for o in r["observations"])
    assert any(o["kind"] == "scanner artifact" for o in r["observations"])


def test_no_visible_edge_gives_no_suggestion(tmp_path):
    f = _write(tmp_path, "f.jpg", _front())                    # hardware crop: no background around the card
    b = _write(tmp_path, "b.jpg", _navy_back())
    r = cond.assess(f, b, DPI, model=None)
    assert r["suggested"] is None and all("not measurable" in x for x in r["reasons"][:2])


def test_model_only_wear_is_low_confidence_and_fallback_is_used(tmp_path, fake_ask):
    f, b = _pair(tmp_path)
    r = cond.assess(f, b, DPI, model=[FakeModel(fail=True, name="big"), FakeModel(reply("MP", corners="moderate"), name="small")])
    assert r["model"]["name"] == "small" and r["model"]["fallback_after"]
    assert r["suggested"] == "MP" and r["confidence"] == "low" and any("model only" in x for x in r["reasons"])


def test_possible_crease_is_flagged_for_inspection(tmp_path, fake_ask):
    f, b = _pair(tmp_path)
    r = cond.assess(f, b, DPI, model=FakeModel(reply("NM", crease="possible")))
    assert r["suggested"] != "NM" and any(o["kind"] == "possible crease or bend" for o in r["observations"])


def test_dark_silver_border_with_foil_highlights_is_not_assessable(tmp_path):
    """Regression (Basic Grass Energy, M7): a grey or silver border darker than the old brightness
    cut-off, with bright colourless foil highlights along the rim, gave a false Lightly Played."""
    back = _navy_back()
    front = _front()
    front[:, :] = (118, 120, 122)                          # dark silver, colourless (V about 120)
    rng = np.random.default_rng(3)
    for _ in range(160):                                   # foil highlights hugging the edges
        x, y = int(rng.integers(40, CARD_W - 40)), int(rng.integers(0, 6))
        cv2.circle(front, (x, CARD_H - 1 - y), 2, (245, 245, 245), -1)
        cv2.circle(front, (x, y), 2, (245, 245, 245), -1)
    f, b = _pair(tmp_path, back_img=_on_black(back), front_img=_on_black(front))
    r = cond.assess(f, b, DPI, model=None)
    assert not any(e["assessable"] for e in r["measured"]["front"]["edges"].values())
    assert not any(o["side"] == "front" and o["kind"] == "edge whitening" for o in r["observations"])
    assert r["suggested"] is None


def test_dark_border_that_merges_with_the_background_is_not_measured_as_wear(tmp_path):
    """Regression (Mega Gardevoir ex, Arceus V, M7): a near-black border on the black scanner
    background lost part of the outline and read as corners 100% missing (heavily played)."""
    front = _front()
    front[: CARD_H // 4, :] = (14, 14, 14)                  # top quarter as dark as the background
    f, b = _pair(tmp_path, front_img=_on_black(front))
    r = cond.assess(f, b, DPI, model=None)
    assert r["measured"]["front"]["measurable"] is False        # refused by the crop or by the outline check
    assert r["suggested"] is None
    m = cond.measure_side(_on_black(front), DPI, "front")         # the outline check on its own
    assert m["measurable"] is False and "outline unreliable" in m["why"]


def test_low_contrast_corner_is_unmeasured_not_worn(tmp_path, fake_ask):
    """A single dark corner (dark artwork at the card edge) is reported as not measurable,
    never as wear, and blocks Near Mint even when the model says NM."""
    front = _front()
    cv2.rectangle(front, (CARD_W - 60, 0), (CARD_W - 1, 60), (30, 28, 26), -1)   # dark top-right corner
    f, b = _pair(tmp_path, front_img=_on_black(front))
    r = cond.assess(f, b, DPI, model=FakeModel(reply()))
    tr = r["measured"]["front"]["corners"]["tr"]
    assert tr["measurable"] is False and tr["wear"] is None
    assert "front tr" in r["unmeasured_corners"]
    assert not any(o["kind"] == "corner wear" and o["region"] == "corner tr" and o["side"] == "front" for o in r["observations"])
    assert r["suggested"] != "NM"


def test_model_grade_without_a_named_defect_is_ignored(tmp_path, fake_ask):
    """qwen3-vl answered LP while calling every corner, edge and surface 'none' (M7 diagnostics):
    a grade the model does not support with a defect never lowers the suggestion."""
    f, b = _pair(tmp_path)
    r = cond.assess(f, b, DPI, model=FakeModel(reply("LP", corners="none")))
    assert r["suggested"] is None
    assert r["model"]["unsupported_grade"] == "LP"
    assert any("named no defect" in x for x in r["reasons"])


def test_budget_failure_is_retried_with_a_larger_budget_then_falls_back(tmp_path, monkeypatch):
    """Budget exhaustion is a technical failure, not an abstention: retried once with the larger
    budget, then the next model; an 'unsure' answer is an abstention and ends the chain."""
    import app.services.local_vision as lv
    calls = []

    def ask(model, imgs, prompt, schema, num_predict=600, **kw):
        calls.append((model.model, num_predict))
        if model.model == "big":
            raise lv.ModelBudgetExhausted("used up", {"done_reason": "length", "thinking_chars": 15000})
        return reply("unsure")
    monkeypatch.setattr(lv, "ask_json", ask)
    f, b = _pair(tmp_path)
    models = [FakeModel(name="big"), FakeModel(name="small"), FakeModel(name="third")]
    r = cond.assess(f, b, DPI, model=models)                   # default: no larger retry (it never helped)
    assert calls == [("big", cond.MODEL_BUDGET), ("small", cond.MODEL_BUDGET)]
    calls.clear()
    monkeypatch.setattr(cond, "MODEL_RETRY_BUDGET", 12000)     # opt-in larger retry
    r = cond.assess(f, b, DPI, model=models)
    assert calls == [("big", cond.MODEL_BUDGET), ("big", 12000), ("small", cond.MODEL_BUDGET)]
    outcomes = [(a["model"], a["outcome"]) for a in r["model_attempts"]]
    assert outcomes == [("big", "technical_failure"), ("small", "abstained")]
    assert r["model"]["name"] == "small" and r["suggested"] is None


def test_schema_violations_are_technical_failures():
    from app.services.local_vision import schema_problems
    ok = reply("LP", corners="slight")
    assert schema_problems(ok, cond.MODEL_SCHEMA) == []
    bad = dict(ok, suggested="Mint")
    assert schema_problems(bad, cond.MODEL_SCHEMA)
    missing = {k: v for k, v in ok.items() if k != "corners"}
    assert any("corners missing" in p for p in schema_problems(missing, cond.MODEL_SCHEMA))
