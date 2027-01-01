import hashlib
import math
from numbers import Real


def group_fraction(group: str, salt: str = "") -> float:
    h = hashlib.sha256(f"{salt}:{group}".encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big") / 2**64


def split_by_group(records: list[dict], group_key: str = "group", validation_fraction: float = 0.2,
                   salt: str = "") -> tuple[list[dict], list[dict]]:
    if isinstance(validation_fraction, bool) or not isinstance(validation_fraction, Real) \
            or not math.isfinite(validation_fraction) or not 0 <= validation_fraction <= 1:
        raise ValueError(f"validation_fraction must be in 0..1, got {validation_fraction!r}")
    train, val, cache = [], [], {}
    for r in records:
        g = str(r[group_key])
        if g not in cache:
            cache[g] = group_fraction(g, salt) < validation_fraction
        (val if cache[g] else train).append(r)
    return train, val


def check_no_leakage(train: list[dict], validation: list[dict], group_key: str = "group") -> None:
    both = {str(r[group_key]) for r in train} & {str(r[group_key]) for r in validation}
    if both:
        raise ValueError(f"groups in both train and validation: {sorted(both)}")
