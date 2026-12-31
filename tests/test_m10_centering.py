"""Milestone 10: centering failure modes found on real scans, turned into synthetic regression
tests (each was an abstention or a wrong edge with centering-v1), the catalog layout check, the
second detection method, per-axis reporting, and keeping manual guides across re-measurement."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from app.services import centering as C
from app.services import print_layout as PL
from tests.synthetic_cards import PPM, make_card
from tests.test_publish_safety import FakeEbay, env  # noqa: F401  (fixture)

W = {"left": 2.3, "right": 2.9, "top": 2.6, "bottom": 2.4}


def _truth(w, key):
    a, b = ("left", "right") if key == "left_right" else ("top", "bottom")
    return 100 * w[a] / (w[a] + w[b])


def _assert_accurate(m, w, keys=("left_right", "top_bottom"), tol=0.6):
    for k in keys:
        ax = m["axes"][k]
        assert ax["status"] == "measured", (k, ax.get("why"))
        err = abs(ax["first_pct"] - _truth(w, k))
        assert err <= max(tol, 0.0) and err <= ax["uncertainty_pts"], (k, err, ax["uncertainty_pts"])


@pytest.mark.parametrize("seed", [4, 7])
def test_copyright_line_in_the_middle_of_the_bottom_border_is_measured_from_its_clear_ends(seed):
    # modern fronts: v1 abstained on every such card ("text inside the border")
    m = C.measure(make_card(W, text_in_bottom=True, art=False, copyright="middle", seed=seed), 600, "front")
    _assert_accurate(m, W)
    b = m["borders"]["bottom"]
    assert b["text_strips"] >= 3 and all(s["state"] != "used" for s in b["samples"] if s["state"] == "text")


def test_text_across_the_whole_bottom_border_still_abstains():
    m = C.measure(make_card(W, style="silver", text_in_bottom=True, art=False, seed=6), 600, "front")
    assert m["axes"]["top_bottom"]["status"] == "abstained"
    assert "place the guides by hand" in m["axes"]["top_bottom"]["why"]


@pytest.mark.parametrize("style", ["dark_blue", "dark_grey"])
def test_dark_border_on_a_pure_black_background(style):
    # an underexposed blue back and a dark full-art frame: v1's fixed threshold made the outline
    # ragged ("card edge is not straight") or lost half the card
    m = C.measure(make_card(W, style=style, background=0, art=False, inner_color=(200, 190, 180), seed=3), 600, "back")
    _assert_accurate(m, W)
    assert abs(m["card_mm"][0] - 63.0) < 0.3 and abs(m["card_mm"][1] - 88.0) < 0.3


def test_silver_border_ending_in_a_thin_rule_line():
    # the border ends where the rule line starts; a step detector has a plateau across the line
    m = C.measure(make_card(W, style="silver", rule_line_mm=0.12, inner_color=(205, 205, 200), art=False, seed=4), 600, "front")
    _assert_accurate(m, W, tol=0.5)


def test_silver_foil_sheen_along_the_edge_is_not_border_texture():
    m = C.measure(make_card(W, style="silver", sheen=0.12, seed=4), 600, "front")
    _assert_accurate(m, W)


def test_regular_diamond_pattern_border():
    m = C.measure(make_card(W, style="diamond", seed=4), 600, "front")
    _assert_accurate(m, W)


def test_full_art_from_the_catalog_layout_abstains_on_the_front_only():
    img = make_card(W, seed=5)
    m = C.measure(img, 600, "front", print_layout={"layout": "full_art"})
    assert m["status"] == "abstained" and "full-art" in m["why"]
    assert m["outer"] and m["crop"] and m["view_px"]          # guides can still be placed by hand
    back = C.measure(img, 600, "back", print_layout={"layout": "full_art"})
    assert back["axes"]["left_right"]["status"] == "measured"
    unknown = C.measure(img, 600, "front", print_layout={"layout": "unknown"})
    assert unknown["axes"]["left_right"]["status"] == "measured"


def _catalog_like(full_art: bool, seed=1):
    """A 400 x 557 catalog render: edge to edge, no background."""
    card = make_card(W, full_art=full_art, margin_mm=0, noise=0, blur=0, seed=seed)
    return cv2.resize(card, (400, 557), interpolation=cv2.INTER_AREA)


def test_print_layout_from_catalog_image(tmp_path):
    for full, want in ((False, "bordered"), (True, "full_art")):
        p = tmp_path / f"{full}.jpg"
        cv2.imwrite(str(p), _catalog_like(full))
        assert PL.classify_image(p)["layout"] == want
    assert PL.classify_image(None)["layout"] == "unknown"
    wide = tmp_path / "wide.jpg"
    cv2.imwrite(str(wide), np.zeros((300, 500, 3), np.uint8))
    assert PL.classify_image(wide)["layout"] == "unknown"


def test_print_layout_never_supplies_a_measurement():
    img = make_card(W, seed=5)
    a = C.measure(img, 600, "front")
    b = C.measure(img, 600, "front", print_layout={"layout": "bordered", "band_variation": {"left": 0}})
    assert a["axes"] == b["axes"]


def test_each_measured_axis_reports_widths_method_samples_and_confidence():
    m = C.measure(make_card(W, seed=2), 600, "front")
    assert m["version"] == "centering-v2"
    for k, (a, b) in (("left_right", ("left", "right")), ("top_bottom", ("top", "bottom"))):
        ax = m["axes"][k]
        assert set(ax["widths_mm"]) == {a, b} and set(ax["widths_px"]) == {a, b}
        assert abs(ax["widths_px"][a] / PPM - ax["widths_mm"][a]) < 0.01
        assert ax["method"] == "strip-profile + line-support"
        assert ax["samples"][a] >= C.MIN_AGREE and 0 <= ax["confidence_score"] <= 1
    for e, bd in m["borders"].items():
        assert len(bd["samples"]) == C.STRIPS
        assert {s["state"] for s in bd["samples"]} <= {"used", "rejected", "text", "no_edge", "found"}
        assert abs(abs(bd["line_support_mm"] - bd["width_mm"]) - bd["methods_diff_mm"]) <= 0.002


def test_the_two_detection_methods_must_agree():
    img = make_card(W, seed=2)
    m = C.measure(img, 600, "front")
    v = C.deskewed_view(img, m)
    H, Wv = v.shape[:2]
    outer = {s: m["outer"][s] * (Wv if s in ("left", "right") else H) for s in C.SIDES}
    lab = C._lab(cv2.GaussianBlur(v, (3, 3), 0))
    good = dict(m["borders"]["left"])
    C._cross_check(good, lab, "left", outer, 600 / 25.4)
    assert good["measured"]
    bad = {**m["borders"]["left"], "width_px": m["borders"]["left"]["width_px"] + 0.4 * PPM}
    bad["width_mm"] = bad["width_px"] / PPM
    C._cross_check(bad, lab, "left", outer, 600 / 25.4)
    assert not bad["measured"] and "disagree" in bad["why"]


def test_manual_guides_follow_a_remeasurement_with_a_new_crop_and_rotation():
    img = make_card(_w := {"left": 2.0, "right": 3.0, "top": 2.6, "bottom": 2.6}, angle_deg=1.2, seed=9)
    m1 = C.measure(img, 600, "front")
    g = {"outer": dict(m1["outer"]), "inner": dict(m1["inner"])}
    man = C.manual_measurement(m1, g)
    # the same scan measured with a different crop and a slightly different rotation
    m2 = {**m1, "crop": [m1["crop"][0] + 37, m1["crop"][1] + 21, m1["crop"][2] - 15, m1["crop"][3] - 9],
          "angle_deg": m1["angle_deg"] + 0.05}
    m2["view_px"] = [m2["crop"][2] - m2["crop"][0], m2["crop"][3] - m2["crop"][1]]
    carried = C.carry_manual({"front": man}, {"front": m2})["front"]
    assert carried["crop"] == m2["crop"] and carried["carried_from"]["crop"] == m1["crop"]
    for k in ("left_right", "top_bottom"):
        assert abs(carried["axes"][k]["first_pct"] - man["axes"][k]["first_pct"]) < 0.1
    # same geometry: unchanged
    assert C.carry_manual({"front": man}, {"front": m1})["front"] is man


def test_remap_round_trip():
    img = make_card(W, angle_deg=-0.8, seed=3)
    m1 = C.measure(img, 600, "front")
    m2 = {**m1, "crop": [m1["crop"][0] + 10, m1["crop"][1] + 5, m1["crop"][2], m1["crop"][3]], "angle_deg": m1["angle_deg"] - 0.03}
    m2["view_px"] = [m2["crop"][2] - m2["crop"][0], m2["crop"][3] - m2["crop"][1]]
    g = {"outer": dict(m1["outer"]), "inner": dict(m1["inner"])}
    back = C.remap_guides(C.remap_guides(g, m1, m2), m2, m1)
    for part in ("outer", "inner"):
        for s, f in g[part].items():
            assert abs(back[part][s] - f) < 1e-4


def test_measure_all_requeues_outdated_versions_and_keeps_manual_guides(env, tmp_path, monkeypatch):
    client, db, _ = env
    from app.routers import grading as R
    from app.services.jobs import JobQueue
    from app.services.processing import Processing
    from tests.test_m9_grading import _scan_card
    q = JobQueue(tmp_path / "jobs.db")
    monkeypatch.setattr(R, "_queue", lambda: q)
    _scan_card(tmp_path, db, "s1-0003", {"left": 2.0, "right": 3.2, "top": 2.6, "bottom": 2.6})
    client.post("/api/cards/s1-0003/centering/measure")
    auto = db.get_card("s1-0003").details["centering"]["front"]
    g = {"outer": auto["outer"], "inner": {**auto["inner"], "left": auto["inner"]["left"] + 0.002}}
    assert client.put("/api/cards/s1-0003/centering/manual/front", json=g).status_code == 200
    before = db.get_card("s1-0003").details["centering_manual"]["front"]["axes"]["left_right"]["first_pct"]
    # pretend the stored measurement came from the previous algorithm, with another crop
    c = db.get_card("s1-0003")
    cen = dict(c.details["centering"])
    cen["version"] = "centering-v1"
    c.details = {**c.details, "centering": cen}
    db.update_card(c)
    r = client.post("/api/grading/measure-all").json()
    assert r["outdated"] >= 1 and r["version"] == C.VERSION
    assert q.count("grading") >= 1
    Processing(db, q).grading("s1-0003")
    d = db.get_card("s1-0003").details
    assert d["centering"]["version"] == C.VERSION
    after = d["centering_manual"]["front"]["axes"]["left_right"]["first_pct"]
    assert abs(after - before) < 0.1
    # a current measurement is not queued again
    q2 = JobQueue(tmp_path / "jobs2.db")
    monkeypatch.setattr(R, "_queue", lambda: q2)
    r2 = client.post("/api/grading/measure-all").json()
    assert "s1-0003" not in [j["target"] for j in q2.list("grading")] if hasattr(q2, "list") else r2["outdated"] == 0
