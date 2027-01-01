import math
import pytest
from conftest import load

m = load("duplicates")
P = [("a", "b", 0.95), ("c", "a", 0.85), ("a", "d", 0.5), ("b", "a", 0.97), ("a", "a", 1.0), ("e", "f", 0.9)]


def norm(r):
    return [(x, pytest.approx(s)) for x, s in r]


def test_rank_examples():
    assert [tuple(x) for x in m.rank_candidates(P, "a")] == norm([("b", 0.97), ("c", 0.85)])
    assert [tuple(x) for x in m.rank_candidates(P, "a", threshold=0.0, top_k=2)] == norm([("b", 0.97), ("c", 0.85)])
    assert list(m.rank_candidates(P, "zzz")) == []


def test_rank_all_and_ties():
    r = m.rank_candidates(P, "a", threshold=0.0, top_k=10)
    assert [x[0] for x in r] == ["b", "c", "d"]
    ties = [("q", "z", 0.9), ("y", "q", 0.9), ("q", "m", 0.9), ("q", "n", 0.95)]
    assert [x[0] for x in m.rank_candidates(ties, "q", top_k=3)] == ["n", "m", "y"]
    assert [x[0] for x in m.rank_candidates(P, "a", threshold=0.97)] == ["b"]


def test_max_of_duplicates_either_order():
    pairs = [("x", "y", 0.81), ("y", "x", 0.99), ("x", "y", 0.9)]
    assert [tuple(t) for t in m.rank_candidates(pairs, "y")] == norm([("x", 0.99)])


def test_groups():
    assert [list(g) for g in m.duplicate_groups(P)] == [["a", "b", "c"], ["e", "f"]]
    assert [list(g) for g in m.duplicate_groups(P, threshold=0.96)] == [["a", "b"]]
    assert list(m.duplicate_groups([("a", "a", 1.0)])) == []
    chain = [("k", "j", 0.9), ("j", "i", 0.9), ("h", "g", 0.9), ("b2", "i", 0.9)]
    assert [list(g) for g in m.duplicate_groups(chain)] == [["b2", "i", "j", "k"], ["g", "h"]]


def test_groups_scale():
    pairs = [(f"n{i:05d}", f"n{i + 1:05d}", 0.9) for i in range(20000)]
    g = m.duplicate_groups(pairs)
    assert len(g) == 1 and len(g[0]) == 20001


@pytest.mark.parametrize("pairs", [[("x", "y", 1.2)], [("x", "y", -0.1)], [("x", "y", math.nan)],
                                   [("x", "y", 0.9), ("p", "q", 2.0)], [("x", "y", "0.9")]])
def test_invalid_scores(pairs):
    with pytest.raises(ValueError):
        m.rank_candidates(pairs, "x")


@pytest.mark.parametrize("kw", [dict(threshold=1.5), dict(threshold=-0.1), dict(top_k=0), dict(top_k=2.0)])
def test_invalid_args(kw):
    with pytest.raises(ValueError):
        m.rank_candidates(P, "a", **kw)


def test_groups_invalid():
    with pytest.raises(ValueError):
        m.duplicate_groups([("x", "y", 1.5)])
