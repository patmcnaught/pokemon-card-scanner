"""Hybrid CardEdge + centering-v2 policies (app/services/cardedge/hybrid.py)."""

import pytest

from app.services.cardedge.hybrid import CE_ONLY_MAX_UNC, combine

M = lambda p, u: {"status": "measured", "first_pct": p, "unc": u}          # noqa: E731
A = lambda why="x": {"status": "abstained", "why": why}                    # noqa: E731


def test_agreement_reports_the_tighter_engine():
    r = combine(M(52.0, 0.8), M(52.3, 0.3))
    assert r["status"] == "measured" and r["source"] == "both agree: cardedge" and r["first_pct"] == 52.3
    r = combine(M(52.0, 0.2), M(52.3, 0.3))
    assert r["source"] == "both agree: v2" and r["first_pct"] == 52.0


def test_disagreement_goes_to_review_never_measured():
    r = combine(M(52.0, 0.3), M(55.0, 0.3))
    assert r["status"] == "review" and r["gap"] == pytest.approx(3.0)
    assert "first_pct" not in r


def test_only_v2_keeps_todays_behaviour():
    r = combine(M(51.0, 0.5), A("no printed border (80% of columns predict none)"))
    assert r == {**r, "status": "measured", "source": "v2 only", "first_pct": 51.0}


def test_only_cardedge_needs_a_tight_interval_and_in_distribution_side():
    assert combine(A(), M(53.0, 1.0))["status"] == "measured"
    assert combine(A(), M(53.0, CE_ONLY_MAX_UNC + 0.1))["status"] == "review"
    assert combine(A(), M(53.0, 1.0), ood=True)["status"] == "review"


def test_borderless_and_nothing():
    r = combine(A("no printed border found"), A("no printed border (100% of columns predict none)"))
    assert r["status"] == "abstained" and "borderless" in r["reason"]
    assert combine(A(), A())["reason"] == "neither engine measured"


def test_fallback_policy_prefers_cardedge_and_labels_the_fallback():
    assert combine(M(50, 1), M(58, 1), policy="fallback")["first_pct"] == 58
    r = combine(M(50, 1), A("too few"), policy="fallback")
    assert r["source"] == "v2 fallback" and "too few" in r["reason"]
    with pytest.raises(ValueError):
        combine(A(), A(), policy="other")


def test_catalog_full_art_goes_to_review():
    v2 = {"status": "abstained", "why": "left: full-art card (the catalog image shows no printed border): judge by eye"}
    ce = {"status": "measured", "first_pct": 46.1, "unc": 0.4}
    r = combine(v2, ce, policy="conservative")
    assert r["status"] == "review" and "full art" in r["reason"]
    assert combine(v2, ce, policy="fallback")["status"] == "measured"      # D has no cross-check by design
