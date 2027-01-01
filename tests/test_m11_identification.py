"""Milestone 11 visual-only acceptance: a card whose collector number and name were not read is
accepted only on a strong visual match clearly ahead of every other candidate, never when a
stamped, same-artwork reprint, anniversary or same-name printing is a candidate, and never above
the name-only value limit."""
from app.services.recognizer import Recognizer, Thresholds

T = Thresholds()


def sig(scores, **kw):
    base = {"numbered": [], "corrected": [], "named": [], "jp_numbered": [], "llm": None, "families": {},
            "visual_only": list(scores), "scores": scores, "vo_names": {p: f"card{p}" for p in scores},
            "max_price": {p: 1.0 for p in scores}, "stamped": [], "art_reprint": [], "anniversary": []}
    base.update(kw)
    return base


def test_strong_separated_visual_match_is_accepted():
    win, how = Recognizer._gate(sig({1: (0.45, 400), 2: (0.80, 40), 3: (0.85, 30)}), T)
    assert win == 1 and "number and name not read" in how


def test_weak_or_close_visual_matches_go_to_review():
    assert Recognizer._gate(sig({1: (0.72, 400), 2: (0.95, 20)}), T)[0] is None          # not strong
    assert Recognizer._gate(sig({1: (0.45, 120), 2: (0.90, 20)}), T)[0] is None          # too few inliers
    assert Recognizer._gate(sig({1: (0.45, 400), 2: (0.50, 100)}), T)[0] is None         # runner-up close
    assert Recognizer._gate(sig({1: (0.45, 400), 2: (0.70, 200)}), T)[0] is None         # inliers not 3x


def test_risky_candidates_block_visual_only_acceptance():
    s = {1: (0.45, 400), 2: (0.80, 40)}
    assert Recognizer._gate(sig(s, stamped=[1]), T)[0] is None
    assert Recognizer._gate(sig(s, art_reprint=[2], vo_names={1: "pikachu", 2: "pikachu"}), T)[0] is None
    assert Recognizer._gate(sig(s, vo_names={1: "pikachu", 2: "pikachu"}), T)[0] is None   # same card, other printing
    assert Recognizer._gate(sig(s, max_price={1: 80.0, 2: 1.0}), T)[0] is None
    off = Thresholds(visual_only=False)
    assert Recognizer._gate(sig(s), off)[0] is None
