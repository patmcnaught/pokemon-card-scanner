import copy, hashlib
import pytest
from conftest import load

m = load("group_split")


def frac(g, salt=""):
    return int.from_bytes(hashlib.sha256(f"{salt}:{g}".encode()).digest()[:8], "big") / 2**64


def test_group_fraction():
    for g in ("card-001", "card-002", "card-003", "card-004", "x"):
        assert m.group_fraction(g) == pytest.approx(frac(g), abs=1e-15)
    assert m.group_fraction("card-001", salt="s1") == pytest.approx(frac("card-001", "s1"), abs=1e-15)


def _records(n=200):
    return [{"id": i, "group": f"card-{i % 60:03d}", "side": i % 3} for i in range(n)]


def test_split_matches_rule_and_keeps_order_and_identity():
    recs = _records()
    before = copy.deepcopy(recs)
    train, val = m.split_by_group(recs, validation_fraction=0.3, salt="v2")
    assert [r["id"] for r in val] == [r["id"] for r in recs if frac(r["group"], "v2") < 0.3]
    assert [r["id"] for r in train] == [r["id"] for r in recs if frac(r["group"], "v2") >= 0.3]
    assert all(any(r is x for x in recs) for r in train + val)
    assert recs == before
    m.check_no_leakage(train, val)


def test_non_string_group_and_custom_key():
    recs = [{"card": 7, "i": 0}, {"card": "7", "i": 1}]
    train, val = m.split_by_group(recs, group_key="card", validation_fraction=0.5)
    side = frac("7") < 0.5
    assert len(val if side else train) == 2


def test_edges():
    recs = _records(20)
    assert m.split_by_group(recs, validation_fraction=0.0) == (recs, [])
    assert m.split_by_group(recs, validation_fraction=1.0) == ([], recs)
    assert m.split_by_group([], validation_fraction=0.5) == ([], [])


@pytest.mark.parametrize("f", [-0.1, 1.5, float("nan"), "0.2", None])
def test_bad_fraction(f):
    with pytest.raises(ValueError):
        m.split_by_group(_records(5), validation_fraction=f)


def test_missing_key():
    with pytest.raises(KeyError):
        m.split_by_group([{"id": 1}])


def test_leakage_detected_sorted():
    with pytest.raises(ValueError, match=r"\['a', 'b'\]"):
        m.check_no_leakage([{"group": "b"}, {"group": "a"}, {"group": "c"}], [{"group": "a"}, {"group": "b"}])
    assert m.check_no_leakage([{"group": "a"}], [{"group": "b"}]) is None
