"""Shared identification/workflow level definitions (app/services/id_metrics.py)."""
from app.services.id_metrics import benchmark_levels, card_levels, summarise_levels


def test_family_match_is_not_fully_resolved():
    lv = card_levels("matched", ["printing"], None, {"number": "4/102"})
    assert lv["product_family_known"] and not lv["exact_product_known"] and not lv["exact_printing_known"]
    assert lv["printing_only_confirmation"] and not lv["identification_review"]


def test_matched_without_printing_is_not_printing_known():
    """The test3 report counted 13 such matches as resolved (277 instead of 264)."""
    lv = card_levels("matched", [], None, {"number": "1/2"})
    assert lv["exact_product_known"] and not lv["exact_printing_known"] and not lv["finish_known"]


def test_edition_known_only_without_open_edition_choice():
    assert not card_levels("matched", ["finish"], None, {}, ["1st Edition Holofoil", "Unlimited Holofoil"])["edition_known"]
    assert card_levels("matched", ["finish"], None, {}, ["Normal", "Reverse Holofoil"])["edition_known"]


def test_draft_and_approval_need_condition_review():
    lv = card_levels("matched", [], "Normal", {"number": "1/2"})
    assert lv["exact_printing_known"] and lv["condition_review"] and not lv["eligible_for_draft"]
    lv = card_levels("matched", [], "Normal", {"number": "1/2"}, condition_reviewed=True)
    assert lv["eligible_for_draft"] and not lv["eligible_for_approval"]
    assert card_levels("matched", [], "Normal", {}, condition_reviewed=True, draft_ready=True,
                       priced=True)["eligible_for_approval"]


def test_benchmark_counts_correctness_separately():
    rows = [{"product_id": 1, "outcome": "correct", "needs": [], "printing_known": True, "base_ok": True},
            {"product_id": 2, "outcome": "correct", "needs": [], "printing_known": False, "base_ok": True},
            {"product_id": 3, "outcome": "false_positive", "needs": [], "printing_known": True, "base_ok": False},
            {"product_id": 4, "outcome": "correct", "needs": ["printing"], "printing_known": False, "base_ok": True},
            {"product_id": 5, "outcome": "review", "needs": ["product"], "printing_known": False, "base_ok": True}]
    s = summarise_levels(rows)
    assert s["correct_exact_printing_known"] == 1 and s["exact_printing_known"] == 2   # system view includes the wrong one
    assert s["correct_product_family_known"] == 1 and s["identification_review"] == 1 and s["wrong"] == 1
    assert benchmark_levels(rows[2])["wrong"] and not benchmark_levels(rows[2])["correct_exact_product_known"]
