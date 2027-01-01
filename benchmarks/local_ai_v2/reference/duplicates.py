import math
from numbers import Real


def _unit(name, v) -> float:
    if isinstance(v, bool) or not isinstance(v, Real) or not math.isfinite(v) or not 0 <= v <= 1:
        raise ValueError(f"{name} must be a real number in [0, 1], got {v!r}")
    return float(v)


def _edges(pairs, threshold):
    threshold = _unit("threshold", threshold)
    best = {}
    for a, b, s in pairs:
        s = _unit("similarity", s)
        if a == b:
            continue
        key = (a, b) if a < b else (b, a)
        if s > best.get(key, -1.0):
            best[key] = s
    return {k: s for k, s in best.items() if s >= threshold}


def rank_candidates(pairs: list[tuple[str, str, float]], query: str, threshold: float = 0.8,
                    top_k: int = 5) -> list[tuple[str, float]]:
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1:
        raise ValueError("top_k must be an int >= 1")
    out = [(b if a == query else a, s) for (a, b), s in _edges(pairs, threshold).items() if query in (a, b)]
    out.sort(key=lambda t: (-t[1], t[0]))
    return out[:top_k]


def duplicate_groups(pairs: list[tuple[str, str, float]], threshold: float = 0.8) -> list[list[str]]:
    parent = {}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in _edges(pairs, threshold):
        parent.setdefault(a, a); parent.setdefault(b, b)
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    groups = {}
    for x in parent:
        groups.setdefault(find(x), []).append(x)
    return sorted(sorted(g) for g in groups.values() if len(g) >= 2)
