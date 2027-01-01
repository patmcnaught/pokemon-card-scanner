"""Milestone 11: physical-card reconciliation v2. Feed position is never proof of identity;
independent physical evidence (cut and borders, back surface) must support every automatic
match; copies of one product are told apart; one-to-one with explicit unmatched options."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.services import calscan, fingerprint

E = ("left", "right", "top", "bottom")


def _geo(front, back, cut=(63.0, 88.0)):
    return {"borders": {"front": dict(zip(E, front)) if front else {}, "back": dict(zip(E, back))},
            "cut": {"front": list(cut), "back": list(cut)}, "phash": "0" * 16}


def _inv(cid, pid, front, back):
    return {"ref": f"inv:{cid}", "physical": f"inv:{cid}", "kind": "inventory", "card_id": cid, "sku": cid.upper(),
            "path": cid, "back_path": f"{cid}-back", "name": f"P{pid}", "set": "S", "number": str(pid),
            "product_id": pid, "slot": [1, 1, 1], "features": _geo(front, back)}


def _cal(cid, run, pos, pid, front, back, physical):
    return {"ref": f"cal:{cid}", "kind": "calibration", "card_id": cid, "path": cid, "back_path": f"{physical}-back",
            "name": f"P{pid}", "set": "S", "number": str(pid), "product_id": pid, "run": run, "position": pos,
            "features": _geo(front, back)}


def _surface_by_physical(c, p):
    """Stub of the back-surface comparison: the same physical back matches, others differ."""
    a, b = c["back_path"], p["back_path"]
    if not a or not b:
        return {"verdict": "unavailable", "score": None}
    return {"verdict": "match", "score": 0.75} if a == b else {"verdict": "different", "score": 0.30}


def _no_surface(c, p):
    return {"verdict": "unavailable", "score": None}


SIFT = lambda a, b: 80     # noqa: E731  (same artwork for same-product pairs)

A_F, A_B = (2.0, 2.4, 2.1, 2.6), (2.2, 2.0, 2.5, 2.3)
B_F, B_B = (2.6, 1.8, 2.4, 2.3), (1.9, 2.5, 2.0, 2.8)
C_F, C_B = (2.3, 2.1, 1.9, 2.9), (2.4, 1.8, 2.7, 2.1)


def test_feed_position_alone_never_makes_an_existing_match():
    # run 1: a full-art card (no front borders, backs measured) seen once
    inv = []
    r1 = [_cal("r1-1", 1, 1, 7, None, A_B, "x")]
    # run 2 at the same feed position, same product, but its back cannot be compared and only the
    # 4 back borders agree: not enough independent physical evidence
    r2 = [_cal("r2-1", 2, 1, 7, None, A_B, "y")]
    r2[0]["back_path"] = None
    rows = calscan.reconcile_items(inv, {1: r1, 2: r2}, {}, sift=SIFT, surface=_surface_by_physical)
    assert rows["r2-1"]["class"] == "possible" and rows["r2-1"]["match"] == "cal:r1-1"
    assert rows["r2-1"]["physical_id"] is None and rows["r2-1"]["split"] == "excluded"


def test_backs_only_geometry_with_matching_surface_is_an_existing_match():
    inv = [_inv("i1", 7, None, A_B)]
    r1 = [_cal("r1-1", 1, 5, 7, None, A_B, "i1")]
    rows = calscan.reconcile_items(inv, {1: r1}, {}, sift=SIFT, surface=_surface_by_physical)
    assert rows["r1-1"]["class"] == "existing" and rows["r1-1"]["match_card"] == "i1"
    assert "back surface agrees" in rows["r1-1"]["why"]
    # without the surface, four borders are not enough
    rows = calscan.reconcile_items(inv, {1: r1}, {}, sift=SIFT, surface=_no_surface)
    assert rows["r1-1"]["class"] == "possible"


def test_copies_of_one_product_are_told_apart_and_reordering_does_not_matter():
    inv = [_inv("i1", 9, A_F, A_B), _inv("i2", 9, B_F, B_B), _inv("i3", 9, C_F, C_B)]
    # the stack is fed in a different order than the inventory scans
    r1 = [_cal("r1-1", 1, 1, 9, C_F, C_B, "i3"), _cal("r1-2", 1, 2, 9, A_F, A_B, "i1"),
          _cal("r1-3", 1, 3, 9, B_F, B_B, "i2")]
    rows = calscan.reconcile_items(inv, {1: r1}, {}, sift=SIFT, surface=_surface_by_physical)
    got = {k: (v["class"], v.get("match_card")) for k, v in rows.items()}
    assert got == {"r1-1": ("existing", "i3"), "r1-2": ("existing", "i1"), "r1-3": ("existing", "i2")}
    for v in rows.values():
        assert v["evidence"]["margin"] is None        # no other copy left as a candidate
        assert all(c.get("rejected") for c in v["competing"])     # the other copies are excluded


def test_reversed_stack_with_missing_and_added_cards():
    inv = []
    cards = [(A_F, A_B), (B_F, B_B), (C_F, C_B), ((2.1, 2.2, 2.3, 2.4), (2.5, 2.6, 2.7, 1.9)),
             ((1.9, 2.8, 2.0, 2.2), (2.3, 2.2, 2.1, 2.6))]
    r1 = [_cal(f"r1-{n}", 1, n, 20 + n, f, b, f"p{n}") for n, (f, b) in enumerate(cards, 1)]
    # run 2: stack reversed, card 3 missing, a new card inserted
    order = [5, 4, "new", 2, 1]
    r2 = []
    for pos, n in enumerate(order, 1):
        if n == "new":
            r2.append(_cal("r2-new", 2, pos, 99, (2.0, 2.0, 2.0, 2.0), (2.0, 2.0, 2.0, 2.0), "pnew"))
        else:
            f, b = cards[n - 1]
            r2.append(_cal(f"r2-{n}", 2, pos, 20 + n, f, b, f"p{n}"))
    rows = calscan.reconcile_items(inv, {1: r1, 2: r2}, {}, sift=SIFT, surface=_surface_by_physical)
    for n in (1, 2, 4, 5):
        assert rows[f"r2-{n}"]["class"] == "existing" and rows[f"r2-{n}"]["match_card"] == f"r1-{n}"
        assert rows[f"r2-{n}"]["group"] == rows[f"r1-{n}"]["group"]
    assert rows["r2-new"]["class"] == "unseen"
    assert rows["r1-3"]["class"] == "unseen"   # missing from run 2: nothing claims it


def test_wrong_feed_order_cannot_pull_a_copy_onto_the_wrong_record():
    # two copies of one product; run 2 swaps their order. Position would point at the wrong copy;
    # the physical evidence decides
    r1 = [_cal("r1-1", 1, 1, 5, A_F, A_B, "pa"), _cal("r1-2", 1, 2, 5, B_F, B_B, "pb")]
    r2 = [_cal("r2-1", 2, 1, 5, B_F, B_B, "pb"), _cal("r2-2", 2, 2, 5, A_F, A_B, "pa")]
    rows = calscan.reconcile_items([], {1: r1, 2: r2}, {}, sift=SIFT, surface=_surface_by_physical)
    assert rows["r2-1"]["match_card"] == "r1-2" and rows["r2-1"]["class"] == "existing"
    assert rows["r2-2"]["match_card"] == "r1-1" and rows["r2-2"]["class"] == "existing"


def test_indistinguishable_copies_stay_possible_even_at_the_same_position():
    # two copies whose borders cannot be measured and whose backs cannot be compared
    r1 = [_cal("r1-1", 1, 1, 5, None, (), "pa"), _cal("r1-2", 1, 2, 5, None, (), "pb")]
    r2 = [_cal("r2-1", 2, 1, 5, None, (), "pa"), _cal("r2-2", 2, 2, 5, None, (), "pb")]
    rows = calscan.reconcile_items([], {1: r1, 2: r2}, {}, sift=SIFT, surface=_no_surface)
    assert {rows["r2-1"]["class"], rows["r2-2"]["class"]} == {"possible"}
    assert all(rows[k]["physical_id"] is None and rows[k]["split"] == "excluded" for k in ("r2-1", "r2-2"))


def test_a_conflicting_back_surface_stops_an_automatic_match_without_rejecting():
    inv = [_inv("i1", 3, A_F, A_B)]
    r1 = [_cal("r1-1", 1, 1, 3, A_F, A_B, "someone-else")]   # same borders by chance, other back
    rows = calscan.reconcile_items(inv, {1: r1}, {}, sift=SIFT, surface=_surface_by_physical)
    assert rows["r1-1"]["class"] == "possible" and "back surface differs" in rows["r1-1"]["why"]
    assert rows["r1-1"]["physical_id"] is None and rows["r1-1"]["split"] == "excluded"


def test_an_unidentified_rescan_is_compared_by_artwork():
    inv = [_inv("i1", 3, A_F, A_B)]
    c = _cal("r1-1", 1, 1, None, A_F, A_B, "i1")
    c["product_id"] = c["number"] = c["set"] = None
    c["features"]["phash"] = "f" * 16                       # a very different perceptual hash
    rows = calscan.reconcile_items(inv, {1: [c]}, {}, sift=SIFT, surface=_surface_by_physical)
    assert rows["r1-1"]["match_card"] == "i1" and rows["r1-1"]["class"] == "existing"


def test_order_bonus_is_marked_supporting_only():
    cards = [(A_F, A_B), (B_F, B_B), (C_F, C_B)]
    r1 = [_cal(f"r1-{n}", 1, n, 40, f, b, f"p{n}") for n, (f, b) in enumerate(cards, 1)]
    r2 = [_cal(f"r2-{n}", 2, n, 40, f, b, f"p{n}") for n, (f, b) in enumerate(cards, 1)]
    r2[1]["back_path"] = None                      # the middle card: back not comparable
    r2[1]["features"]["borders"]["front"] = {}     # and only its back borders measured
    rows = calscan.reconcile_items([], {1: r1, 2: r2}, {}, sift=SIFT, surface=_surface_by_physical)
    mid = rows["r2-2"]
    assert mid["match_card"] == "r1-2" and mid["evidence"]["order_consistent"] is True
    assert mid["class"] == "possible" and "supporting only" in mid["why"]


PRIVATE = Path(os.getenv("PCS_FINGERPRINT_SCANS", "~/pcs-private/archive-8421-20261229/archive/scans")).expanduser()


@pytest.mark.skipif(not (PRIVATE / "batch-20261229-141349").exists(), reason="private real scans not on this machine")
def test_real_backs_rescan_scores_above_other_cards():  # pragma: no cover - private data
    import glob

    import cv2
    other = Path("~/pcs-private/scanner-link-test/data/scans/batch-20261229-165012").expanduser()
    if not other.exists():
        pytest.skip("second real batch not present")

    def back(folder, pos):
        ps = sorted(glob.glob(f"{folder}/*-s{pos:04d}-p*.png"))
        im = [cv2.imread(p) for p in ps]
        blue = [float(((i[..., 0].astype(int) - i[..., 2].astype(int)) > 40).mean()) for i in im]
        return ps[0] if blue[0] > blue[1] else ps[1]
    a = {p: back(PRIVATE / "batch-20261229-141349", p) for p in (8, 14, 16)}   # three Mega Gardevoir ex copies
    b = {p: back(other, p) for p in (8, 14, 16)}
    for p in a:
        same = fingerprint.compare_backs(a[p], b[p], 600, 600)
        assert same["verdict"] == "match", (p, same)
        for q in a:
            if q != p:
                assert fingerprint.compare_backs(a[p], b[q], 600, 600)["score"] < fingerprint.SURF_MATCH
