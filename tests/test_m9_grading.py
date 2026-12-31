"""Milestone 9: centering measurement (synthetic cards with known border ratios), grading
standards verdicts, grading candidate classification, profitability and the grading
reservation that blocks eBay publishing."""

import cv2
import numpy as np
import pytest

from app.models.card import Condition
from app.services import centering as C
from app.services import grading as G
from app.services.publish_guard import listing_problems, publish_problems
from tests.synthetic_cards import make_card, true_share
from tests.test_publish_safety import FakeEbay, env  # noqa: F401  (fixture)


def _w(l, r, t, b):
    return {"left": l, "right": r, "top": t, "bottom": b}


def _check(m, w):
    for (a, b), key in ((("left", "right"), "left_right"), (("top", "bottom"), "top_bottom")):
        ax = m["axes"][key]
        assert ax["status"] == "measured", (key, ax)
        err = abs(ax["first_pct"] - true_share(w[a], w[b]))
        assert err <= max(ax["uncertainty_pts"], 0.6), (key, err, ax)


# ------------------------------------------------------------------ synthetic accuracy

@pytest.mark.parametrize("style", ["yellow", "silver", "blue_back", "white_vintage", "textured"])
def test_known_ratios_each_border_style(style):
    w = _w(1.9, 3.3, 3.0, 2.2)               # 37/63 left/right, 58/42 top/bottom
    m = C.measure(make_card(w, style=style, seed=3), 600, "front")
    assert m["status"] == "measured"
    _check(m, w)


@pytest.mark.parametrize("angle", [-2.5, -0.7, 0.4, 1.8])
def test_rotation_is_corrected_before_measuring(angle):
    w = _w(2.2, 3.0, 2.6, 2.6)
    m = C.measure(make_card(w, angle_deg=angle, seed=5), 600, "front")
    assert abs(m["angle_deg"] - angle) < 0.05
    _check(m, w)


def test_uneven_illumination():
    w = _w(2.4, 2.8, 3.2, 2.0)
    m = C.measure(make_card(w, style="white_vintage", light=0.3, seed=8), 600, "front")
    _check(m, w)


def test_perfect_and_extreme_centering():
    for w in (_w(2.6, 2.6, 2.6, 2.6), _w(1.0, 4.2, 4.0, 1.2)):
        m = C.measure(make_card(w, seed=11), 600, "front")
        _check(m, w)


def test_uncertainty_is_reported_and_small_on_a_clean_scan():
    m = C.measure(make_card(_w(2.5, 2.7, 2.6, 2.6), seed=2), 600, "front")
    for ax in m["axes"].values():
        assert 0 < ax["uncertainty_pts"] < 1.5
    assert m["confidence"] in ("high", "medium")
    for s in C.SIDES:
        assert m["borders"][s]["agree"] >= C.MIN_AGREE


# ------------------------------------------------------------------ abstentions

def test_full_art_without_border_abstains():
    m = C.measure(make_card(_w(2.5, 2.5, 2.5, 2.5), full_art=True, seed=4), 600, "front")
    for ax in (m.get("axes") or {}).values():
        assert ax["status"] == "abstained"
    assert m["status"] == "abstained" and m["why"]


def test_text_inside_the_bottom_border_abstains_on_that_axis():
    w = _w(2.5, 2.7, 2.0, 3.6)
    m = C.measure(make_card(w, style="silver", text_in_bottom=True, art=False, seed=6), 600, "front")
    assert m["axes"]["top_bottom"]["status"] == "abstained"
    assert m["axes"]["left_right"]["status"] == "measured"


def test_no_dpi_or_no_visible_edge_abstains():
    img = make_card(_w(2.5, 2.5, 2.5, 2.5), seed=1)
    assert C.measure(img, None)["status"] == "abstained"
    assert "DPI" in C.measure(img, None)["why"]
    m = int(6 * 600 / 25.4)
    cropped = img[m + 5:-m - 5, m + 5:-m - 5]          # hardware crop: no background around the card
    assert C.measure(cropped, 600)["status"] == "abstained"


def test_rotation_beyond_five_degrees_abstains():
    m = C.measure(make_card(_w(2.5, 2.5, 2.5, 2.5), angle_deg=7, seed=1), 600, "front")
    assert m["status"] == "abstained"


def test_measurement_never_reports_axes_it_could_not_measure():
    m = C.measure(make_card(_w(2.5, 2.5, 2.5, 2.5), full_art=True, seed=9), 600, "front")
    for ax in (m.get("axes") or {}).values():
        assert "ratio" not in ax or ax["status"] == "abstained"


# ------------------------------------------------------------------ manual guides and layouts

def _auto():
    return {"version": C.VERSION, "side": "front", "dpi": 600, "angle_deg": 0.0, "crop": [0, 0, 1000, 1400],
            "view_px": [1000, 1400]}


def test_manual_guides_give_the_ratio_they_show():
    g = {"outer": {"left": 0.1, "right": 0.9, "top": 0.1, "bottom": 0.9},
         "inner": {"left": 0.15, "right": 0.85, "top": 0.14, "bottom": 0.84}}
    m = C.manual_measurement(_auto(), g)
    assert m["source"] == "manual" and m["status"] == "measured"
    assert m["axes"]["left_right"]["ratio"] == "50/50"
    assert m["axes"]["top_bottom"]["ratio"] == "40/60"
    assert m["axes"]["left_right"]["uncertainty_pts"] > 0


def test_manual_inner_outside_outer_is_not_a_measurement():
    g = {"outer": {"left": 0.2, "right": 0.9, "top": 0.1, "bottom": 0.9},
         "inner": {"left": 0.15, "right": 0.85, "top": 0.14, "bottom": 0.84}}
    m = C.manual_measurement(_auto(), g)
    assert m["axes"]["left_right"]["status"] == "abstained"


def test_ereader_layout_pairs_left_with_bottom_and_top_with_right():
    g = {"outer": {"left": 0.1, "right": 0.9, "top": 0.1, "bottom": 0.9},
         "inner": {"left": 0.13, "right": 0.87, "top": 0.15, "bottom": 0.83}}
    m = C.manual_measurement(_auto(), g, layout="ereader")
    assert set(m["axes"]) == {"left_bottom", "top_right"}
    # left 30 px vs bottom 98 px; top 70 px vs right 30 px
    assert m["axes"]["left_bottom"]["ratio"] == "23/77"
    assert m["axes"]["top_right"]["ratio"] == "70/30"


def test_deskewed_view_matches_measurement_geometry():
    w = _w(2.0, 3.0, 2.5, 2.5)
    img = make_card(w, angle_deg=1.5, seed=12)
    m = C.measure(img, 600, "front")
    v = C.deskewed_view(img, m)
    assert list(v.shape[1::-1]) == m["view_px"]
    # the guides recomputed from the stored fractions give the stored ratio
    mm = C.manual_measurement(m, {"outer": m["outer"], "inner": m["inner"]})
    assert abs(mm["axes"]["left_right"]["first_pct"] - m["axes"]["left_right"]["first_pct"]) < 0.1


# ------------------------------------------------------------------ grading standards

PROFILES = G.load_profiles()


def test_profiles_record_sources_and_only_verified_companies_are_enabled():
    psa, cgc, bgs = (PROFILES["profiles"][k] for k in ("PSA", "CGC", "BGS"))
    assert (psa["grades"]["10"]["front"], psa["grades"]["10"]["back"]) == (55, 75)
    assert (psa["grades"]["9"]["front"], psa["grades"]["9"]["back"]) == (60, 90)
    assert (cgc["grades"]["10"]["front"], cgc["grades"]["10"]["back"]) == (55, 75)
    for prof in (psa, cgc):
        for g in prof["grades"].values():
            assert g["source_url"].startswith("https://") and g["verified_on"] and g["approximate"] is True
    # CGC states Mint 9 numbers for sports and non-sports cards only, not for trading cards
    assert cgc["grades"]["9"]["verified"] is False and cgc["enabled"] is True
    # Beckett's own standard could not be read: not enabled, no grades
    assert bgs["enabled"] is False and not bgs["grades"]


@pytest.mark.parametrize("worst,unc,expected", [(52.0, 1.0, "pass"), (54.5, 1.0, "borderline"),
                                                (55.5, 1.0, "borderline"), (57.0, 1.0, "fail"), (55.0, 0.0, "pass")])
def test_axis_verdict_uses_the_uncertainty(worst, unc, expected):
    v = G.axis_verdict({"status": "measured", "worst_pct": worst, "uncertainty_pts": unc, "ratio": "x"}, 55)
    assert v["verdict"] == expected


def test_abstained_axis_is_insufficient_never_pass():
    assert G.axis_verdict({"status": "abstained", "why": "x"}, 55)["verdict"] == "insufficient"
    assert G.axis_verdict(None, 55)["verdict"] == "insufficient"


def _side(lr, tb, unc=0.8):
    def ax(r):
        if r is None:
            return {"status": "abstained", "why": "test"}
        return {"status": "measured", "first_pct": r, "worst_pct": max(r, 100 - r), "uncertainty_pts": unc,
                "ratio": f"{round(r)}/{100 - round(r)}"}
    return {"status": "measured", "axes": {"left_right": ax(lr), "top_bottom": ax(tb)}}


def test_centering_eval_front_and_back_against_each_grade():
    d = {"centering": {"front": _side(52, 53), "back": _side(70, 60)}}
    ev = G.centering_eval(d, PROFILES)
    assert ev["grades"]["10"]["verdict"] == "pass" and ev["best_pass"] == "10"
    d = {"centering": {"front": _side(58, 50), "back": _side(60, 60)}}
    ev = G.centering_eval(d, PROFILES)
    assert ev["grades"]["10"]["verdict"] == "fail" and ev["grades"]["9"]["verdict"] == "pass"
    d = {"centering": {"front": _side(52, None), "back": _side(60, 60)}}
    assert G.centering_eval(d, PROFILES)["grades"]["10"]["verdict"] == "insufficient"


def test_manual_guides_take_precedence_over_automatic():
    d = {"centering": {"front": _side(60, 50), "back": _side(50, 50)},
         "centering_manual": {"front": {**_side(52, 50), "source": "manual"}}}
    eff = G.effective_centering(d)
    assert eff["front"]["source"] == "manual" and eff["back"]["source"] == "automatic"
    assert G.centering_eval(d, PROFILES)["grades"]["10"]["verdict"] == "pass"


# ------------------------------------------------------------------ classification

def _clean_condition():
    corner = {"missing": 0.03, "whitening": 0.0, "wear": 0.03, "measurable": True}
    side = {"measurable": True, "corners": {k: corner for k in ("tl", "tr", "bl", "br")}, "edges": {}}
    return {"measured": {"front": side, "back": side}, "observations": [], "reasons": [], "unmeasured_corners": [],
            "suggested": None, "clean_measurements": True, "model": None}


def _card(env_db, cid, **details):
    c = env_db.get_card(cid)
    c.details = {**(c.details or {}), **details}
    env_db.update_card(c)
    return env_db.get_card(cid)


def _strong_details():
    return {"centering": {"front": _side(51, 52), "back": _side(55, 60)}, "grading_condition": _clean_condition(),
            "pricing": {"market": 120.0}}


def test_strong_candidate_needs_every_core_piece_of_evidence(env):
    _, db, _ = env
    c = _card(db, "s1-0000", **_strong_details())
    g = G.classify(c, PROFILES, G.GradingSettings(), 75.0)
    assert g["class"] == "strong", g["checks"]
    assert any("surface" in x for x in g["limitations"])


def test_missing_centering_is_insufficient_not_strong(env):
    _, db, _ = env
    d = _strong_details()
    d["centering"]["back"] = {"status": "abstained", "why": "card outline unreliable"}
    g = G.classify(_card(db, "s1-0000", **d), PROFILES, G.GradingSettings(), 75.0)
    assert g["class"] == "insufficient"
    assert any("centering" in r for r in g["reasons"])


def test_missing_condition_is_insufficient(env):
    _, db, _ = env
    d = _strong_details()
    d.pop("grading_condition")
    g = G.classify(_card(db, "s1-0000", **d), PROFILES, G.GradingSettings(), 75.0)
    assert g["class"] == "insufficient"


def test_unmeasurable_side_is_insufficient(env):
    _, db, _ = env
    d = _strong_details()
    d["grading_condition"]["measured"]["front"] = {"measurable": False, "why": "border colour too close"}
    g = G.classify(_card(db, "s1-0000", **d), PROFILES, G.GradingSettings(), 75.0)
    assert g["class"] == "insufficient"


def test_moderate_corner_wear_is_unlikely(env):
    _, db, _ = env
    d = _strong_details()
    d["grading_condition"]["observations"] = [{"side": "back", "region": "corner tl", "kind": "corner wear",
                                                "severity": "moderate"}]
    g = G.classify(_card(db, "s1-0000", **d), PROFILES, G.GradingSettings(), 75.0)
    assert g["class"] == "unlikely" and "corner tl" in g["reasons"][0]


def test_minor_wear_or_centering_at_the_limit_is_borderline(env):
    _, db, _ = env
    d = _strong_details()
    d["centering"]["front"] = _side(55, 50, unc=1.0)
    g = G.classify(_card(db, "s1-0000", **d), PROFILES, G.GradingSettings(), 75.0)
    assert g["class"] == "borderline"


def test_centering_outside_ten_but_within_nine_is_borderline_outside_nine_unlikely(env):
    _, db, _ = env
    d = _strong_details()
    d["centering"]["front"] = _side(58, 50)
    assert G.classify(_card(db, "s1-0000", **d), PROFILES, G.GradingSettings(), 75.0)["class"] == "borderline"
    d["centering"]["front"] = _side(64, 50)
    assert G.classify(_card(db, "s1-0000", **d), PROFILES, G.GradingSettings(), 75.0)["class"] == "unlikely"


def test_value_below_threshold_and_unconfirmed_printing(env):
    _, db, _ = env
    d = _strong_details()
    d["pricing"] = {"market": 3.0}
    assert G.classify(_card(db, "s1-0000", **d), PROFILES, G.GradingSettings(), 75.0)["class"] == "unlikely"
    d["pricing"] = {"market": 120.0}
    d["needs"] = ["finish"]
    assert G.classify(_card(db, "s1-0000", **d), PROFILES, G.GradingSettings(), 75.0)["class"] == "insufficient"
    d.pop("needs")
    d["pricing"] = {}
    assert G.classify(_card(db, "s1-0000", **d), PROFILES, G.GradingSettings(), 75.0)["class"] == "insufficient"


def test_person_condition_below_nm_is_unlikely(env):
    _, db, _ = env
    c = _card(db, "s1-0000", **_strong_details())
    c.condition = Condition.LP
    db.update_card(c)
    g = G.classify(db.get_card("s1-0000"), PROFILES, G.GradingSettings(), 75.0)
    assert g["class"] == "unlikely"


def test_crease_reported_by_model_is_unlikely(env):
    _, db, _ = env
    d = _strong_details()
    d["grading_condition"]["model"] = {"creases_or_bends": "possible"}
    assert G.classify(_card(db, "s1-0000", **d), PROFILES, G.GradingSettings(), 75.0)["class"] == "unlikely"


def test_every_classification_is_explained(env):
    _, db, _ = env
    for d in (_strong_details(), {}, {"pricing": {"market": 1.0}}):
        g = G.classify(_card(db, "s1-0001", **d), PROFILES, G.GradingSettings(), 75.0)
        assert g["reasons"] and g["checks"] and g["label"]


# ------------------------------------------------------------------ profitability

def test_profitability_math():
    r = G.profitability(100.0, {"10": 400.0, "9": 180.0, "8": None}, 25.0, 15.0, 13.25, 0.40)
    assert r["raw_net"] == round(100 * 0.8675 - 0.4, 2)
    assert r["grading_cost"] == 40.0
    assert r["grades"]["10"]["net"] == round(400 * 0.8675 - 0.4 - 40, 2)
    assert r["grades"]["10"]["profit_vs_raw"] == round(r["grades"]["10"]["net"] - r["raw_net"], 2)
    assert r["grades"]["8"]["net"] is None and "enter" in r["grades"]["8"]["why"]
    # break-even: the graded price whose net equals selling raw
    be = r["break_even_price"]
    assert abs(be * 0.8675 - 0.4 - 40 - r["raw_net"]) < 0.01


def test_profitability_never_invents_missing_inputs():
    r = G.profitability(100.0, {"10": None, "9": None, "8": None}, None, None, 13.25, 0.40)
    assert r["break_even_price"] is None and r["grading_cost"] is None
    assert "grading fee" in r["missing"] and "shipping and insurance" in r["missing"]
    assert all(v["net"] is None for v in r["grades"].values())


# ------------------------------------------------------------------ reservation blocks publishing

def test_set_aside_blocks_listing_until_released(env):
    client, db, fake = env
    c = db.get_card("s1-0000")
    assert "reserved for grading" not in " ".join(listing_problems(c))
    r = client.post("/api/cards/s1-0000/grading/decision", json={"action": "set_aside"})
    assert r.status_code == 200, r.text
    assert any("reserved for grading" in p for p in publish_problems(db.get_card("s1-0000")))
    r = client.post("/api/sessions/s1/approve", json={"card_ids": ["s1-0000"]})
    assert r.json()["changed"] == []
    assert any("reserved for grading" in p for p in r.json()["refused"]["s1-0000"])
    assert not db.get_card("s1-0000").approved
    r = client.post("/api/ebay/sessions/s1/publish", json={"card_ids": ["s1-0000"], "environment": "sandbox", "confirm": True})
    assert fake.count("publish") == 0
    # clearing the decision does not release; only an explicit, confirmed release does
    client.post("/api/cards/s1-0000/grading/decision", json={"action": None})
    assert any("reserved for grading" in p for p in listing_problems(db.get_card("s1-0000")))
    assert client.post("/api/cards/s1-0000/grading/release", json={"confirm": True}).status_code == 200
    assert not any("reserved for grading" in p for p in listing_problems(db.get_card("s1-0000")))
    assert [e["event"] for e in db.grading_events("s1-0000")] == ["reserved", "decision_cleared", "released"]


def test_sell_raw_and_review_later_do_not_block(env):
    client, db, _ = env
    for a in ("sell_raw", "review_later"):
        assert client.post("/api/cards/s1-0001/grading/decision", json={"action": a}).status_code == 200
        assert not any("reserved" in p for p in listing_problems(db.get_card("s1-0001")))
    assert client.post("/api/cards/s1-0001/grading/decision", json={"action": "bogus"}).status_code == 400


def test_set_aside_withdraws_an_approval(env):
    client, db, _ = env
    r = client.post("/api/sessions/s1/approve", json={"card_ids": ["s1-0002"]})
    assert r.json()["changed"] == ["s1-0002"] and db.get_card("s1-0002").approved
    client.post("/api/cards/s1-0002/grading/decision", json={"action": "set_aside"})
    assert not db.get_card("s1-0002").approved


# ------------------------------------------------------------------ API

def _scan_card(tmp_path, db, cid, w):
    img = make_card(w, seed=21)
    back = make_card(_w(3.0, 3.0, 3.0, 3.0), style="blue_back", seed=22)
    fp, bp = tmp_path / f"{cid}-f.png", tmp_path / f"{cid}-b.png"
    cv2.imwrite(str(fp), img)
    cv2.imwrite(str(bp), back)
    c = db.get_card(cid)
    c.path, c.back_path = str(fp), str(bp)
    c.details = {**(c.details or {}), "scan_dpi": 600, "pricing": {"market": 150.0}}
    db.update_card(c)


def test_measure_inspect_and_manual_guides_api(env, tmp_path):
    client, db, _ = env
    _scan_card(tmp_path, db, "s1-0003", _w(2.0, 3.2, 2.6, 2.6))
    r = client.post("/api/cards/s1-0003/centering/measure")
    assert r.status_code == 200, r.text
    j = r.json()
    front = j["auto"]["front"]
    assert front["axes"]["left_right"]["status"] == "measured"
    assert abs(front["axes"]["left_right"]["first_pct"] - true_share(2.0, 3.2)) < 0.8
    assert j["auto"]["back"]["axes"]["left_right"]["ratio"] == "50/50"
    img = client.get("/api/cards/s1-0003/centering/image/front")
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
    arr = cv2.imdecode(np.frombuffer(img.content, np.uint8), cv2.IMREAD_COLOR)
    assert [arr.shape[1], arr.shape[0]] == front["view_px"]
    # a person moves the left inner guide: the manual ratio wins and is kept per card
    inner = dict(front["inner"])
    outer = dict(front["outer"])
    inner["left"] = outer["left"] + (inner["left"] - outer["left"]) * 1.6
    r = client.put("/api/cards/s1-0003/centering/manual/front", json={"outer": outer, "inner": inner})
    assert r.status_code == 200, r.text
    eff = r.json()["effective"]["front"]
    assert eff["source"] == "manual"
    assert eff["axes"]["left_right"]["first_pct"] > front["axes"]["left_right"]["first_pct"] + 5
    assert db.get_card("s1-0003").details["centering_manual"]["front"]["source"] == "manual"
    # bad guides are refused; reset returns to automatic
    assert client.put("/api/cards/s1-0003/centering/manual/front", json={"outer": {"left": 2}, "inner": {}}).status_code == 400
    r = client.delete("/api/cards/s1-0003/centering/manual/front")
    assert r.json()["effective"]["front"]["source"] == "automatic"


def test_candidates_list_filters_and_counts(env, tmp_path):
    client, db, _ = env
    _scan_card(tmp_path, db, "s1-0003", _w(2.5, 2.6, 2.6, 2.6))
    client.post("/api/cards/s1-0003/centering/measure")
    r = client.get("/api/grading/candidates")
    assert r.status_code == 200
    j = r.json()
    assert j["total"] == 4 and sum(j["counts"].values()) == 4
    row = next(x for x in j["items"] if x["id"] == "s1-0003")
    assert row["centering"]["front"]["axes"]["left_right"]["ratio"]
    assert row["reasons"]
    # never-measured cards are insufficient, never strong
    for x in j["items"]:
        if x["id"] != "s1-0003":
            assert x["class"] in ("insufficient", "unlikely")
    only = client.get("/api/grading/candidates", params={"cls": "insufficient"}).json()
    assert all(x["class"] == "insufficient" for x in only["items"])


def test_finance_api_uses_entered_values_only(env):
    client, db, _ = env
    r = client.get("/api/cards/s1-0000/grading/finance").json()
    assert r["inputs"]["graded"] == {"10": None, "9": None, "8": None}
    assert r["result"]["break_even_price"] is None          # no grading fee entered yet
    r = client.put("/api/cards/s1-0000/grading/finance",
                   json={"graded": {"10": 50}, "grading_fee": 20, "shipping_insurance": 10}).json()
    assert r["result"]["grades"]["10"]["net"] is not None and r["result"]["grades"]["9"]["net"] is None
    assert client.put("/api/cards/s1-0000/grading/finance", json={"graded": {"7": 5}}).status_code == 400


def test_settings_validation(env):
    client, _, _ = env
    assert client.put("/api/grading/settings", json={"company": "BGS"}).status_code == 400
    assert client.put("/api/grading/settings", json={"target_grade": "11"}).status_code == 400
    r = client.put("/api/grading/settings", json={"target_grade": "9", "grading_fee": 25})
    assert r.status_code == 200 and r.json()["settings"]["target_grade"] == "9"


def test_grading_job_measures_and_queues_condition_for_centered_valuable_cards(env, tmp_path):
    _, db, _ = env
    from app.services.jobs import JobQueue
    from app.services.processing import Processing
    _scan_card(tmp_path, db, "s1-0003", _w(2.55, 2.6, 2.6, 2.6))
    c = db.get_card("s1-0003")
    c.details = {k: v for k, v in c.details.items() if k != "condition_reviewed"}
    db.update_card(c)
    q = JobQueue(tmp_path / "jobs.db")
    p = Processing(db, q)
    out = p.grading("s1-0003")
    assert out["front"] == "measured"
    d = db.get_card("s1-0003").details
    assert d["centering"]["front"]["axes"]["left_right"]["status"] == "measured"
    assert "grading_condition" in d
    assert q.count("condition") == 1
