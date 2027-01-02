"""Decoding, line fits, refinement and uncertainty propagation (M12 brief sections 7D, 8.4)."""

import math

import numpy as np
import pytest

from app.services.cardedge import geom, lines as LN, strips as S
from training.cardedge import sample


def oracle_outputs(r: dict, noise_bins: float = 0.0, seed: int = 0) -> dict:
    """Logits that put a sharp Gaussian at the truth (absent where the truth is absent)."""
    rng = np.random.default_rng(seed)
    c = np.arange(128)[:, None] + 0.5
    out = {"outer": [], "inner": [], "vis": []}
    for k in range(4):
        to = r["t_out"][k] + rng.normal(0, noise_bins, S.NCOL)
        lo = np.concatenate([-0.5 * ((c - to) / 1.0) ** 2, np.full((1, S.NCOL), -50.0)])
        st = r["st_in"][k]
        ti = r["t_in"][k] + rng.normal(0, noise_bins, S.NCOL)
        li = np.concatenate([-0.5 * ((c - ti) / 1.0) ** 2, np.full((1, S.NCOL), -50.0)])
        li[:, st == sample.ABSENT] = -50.0
        li[128, st == sample.ABSENT] = 10.0
        out["outer"].append(lo)
        out["inner"].append(li)
        out["vis"].append(np.where(st == sample.VISIBLE, 8.0, -8.0))
    return {k: np.stack(v).astype(np.float32) for k, v in out.items()}


@pytest.mark.parametrize("fam,force", [("modern_yellow", {}), ("modern_silver", {"tilt_deg": 0.7}),
                                       ("back", {}), ("vintage_yellow", {"scan_rot_deg": -2.3})])
def test_oracle_outputs_recover_the_true_centering(fam, force):
    r = sample.build("overfit", 11, family=fam, negative=None, **force)
    el = LN.edge_lines(oracle_outputs(r), r["frames"])
    m = LN.measure(el, r["frames"], r["g"]["ppm"])
    t = r["truth"]["measure"]
    for ax in geom.AXES:
        assert m["axes"][ax]["status"] == "measured", m["axes"][ax]
        # error here comes only from the production geometry's frame (outer lines are decoded
        # from the truth): the mathematics must be exact to well under a hundredth of a point
        assert abs(m["axes"][ax]["first_pct"] - t["axes"][ax]["first_pct"]) < 0.05
    assert abs(m["tilt"]["print_deg"] - t["tilt"]["print_deg"]) < 0.01
    # refinement on the rendered pixels from the oracle lines stays near the truth
    rf = LN.refine(r["page"], r["frames"], el)
    mr = LN.measure(rf, r["frames"], r["g"]["ppm"])
    for ax in geom.AXES:
        if mr["axes"][ax]["status"] == "measured":
            assert abs(mr["axes"][ax]["first_pct"] - t["axes"][ax]["first_pct"]) < 0.5


def test_borderless_oracle_abstains():
    r = sample.build("overfit", 12, family="full_art")
    m = LN.measure(LN.edge_lines(oracle_outputs(r), r["frames"]), r["frames"], r["g"]["ppm"])
    assert all(v["status"] == "abstained" for v in m["axes"].values())
    assert "no printed border" in m["axes"]["left_right"]["why"]


def test_ratio_sigma_matches_monte_carlo_with_correlation():
    rng = np.random.default_rng(0)
    a, b, sa, sb = 2.2, 3.1, 0.04, 0.06
    for rho in (0.0, 0.6, -0.5):
        cov = np.array([[sa ** 2, rho * sa * sb], [rho * sa * sb, sb ** 2]])
        x = rng.multivariate_normal([a, b], cov, 400000)
        emp = np.std(100 * x[:, 0] / x.sum(1))
        assert geom.ratio_sigma(a, b, sa, sb, rho) == pytest.approx(emp, rel=0.02)


def test_line_fit_uncertainty_is_calibrated_for_correlated_column_noise():
    """Columns share receptive fields, so their errors are correlated along the edge. An i.i.d.
    least-squares standard error would be too small; the autocorrelation inflation must bring
    the 95% interval of the position at the span middle and ends back to about 95%."""
    rng = np.random.default_rng(1)
    u = np.arange(140) * 8 + 4.0
    n_trials, inside, inside_iid = 3000, {"mid": 0, "end": 0}, 0
    for _ in range(n_trials):
        # AR(1) noise along the edge, phi 0.7, marginal sd 0.4 bins
        e = np.empty(140)
        e[0] = rng.normal(0, 0.4)
        for i in range(1, 140):
            e[i] = 0.7 * e[i - 1] + rng.normal(0, 0.4 * math.sqrt(1 - 0.49))
        v = 40 + 0.002 * u + e
        f = LN.fit_line(u[14:126], v[14:126], np.ones(112))
        for key, uu in (("mid", u[70]), ("end", u[14])):
            sd = math.sqrt(geom.line_position_var(f["cov"], uu - f["u0"]))
            err = LN.at(f, uu) - (40 + 0.002 * uu)
            inside[key] += abs(err) <= 1.96 * sd
        sd_iid = math.sqrt(geom.line_position_var(f["cov"] / f["inflation"], u[70] - f["u0"]))
        inside_iid += abs(LN.at(f, u[70]) - (40 + 0.002 * u[70])) <= 1.96 * sd_iid
    assert inside_iid / n_trials < 0.85                    # naive: overconfident
    for key in inside:
        assert 0.91 <= inside[key] / n_trials <= 0.99, (key, inside[key] / n_trials)


def test_end_to_end_ratio_uncertainty_against_monte_carlo():
    """Four lines with independent correlated column noise -> ratio: analytic 95% half-width
    against the spread of the ratio over repeated noise draws."""
    rng = np.random.default_rng(2)
    u = np.arange(140) * 8 + 4.0
    def noisy(a0):
        e = np.empty(140)
        e[0] = rng.normal(0, 0.5)
        for i in range(1, 140):
            e[i] = 0.6 * e[i - 1] + rng.normal(0, 0.5 * 0.8)
        return LN.fit_line(u[14:126], (a0 + e)[14:126], np.ones(112))
    ratios, us = [], []
    for _ in range(1500):
        fo_a, fi_a, fo_b, fi_b = noisy(12.5), noisy(40.0), noisy(12.5), noisy(50.0)
        um = u[70]
        wa = (LN.at(fi_a, um) - LN.at(fo_a, um)) * S.MM_PER_PX
        wb = (LN.at(fi_b, um) - LN.at(fo_b, um)) * S.MM_PER_PX
        sa = math.sqrt(geom.line_position_var(fo_a["cov"], um - fo_a["u0"]) + geom.line_position_var(fi_a["cov"], um - fi_a["u0"])) * S.MM_PER_PX
        sb = math.sqrt(geom.line_position_var(fo_b["cov"], um - fo_b["u0"]) + geom.line_position_var(fi_b["cov"], um - fi_b["u0"])) * S.MM_PER_PX
        ratios.append(100 * wa / (wa + wb))
        us.append(geom.ratio_sigma(wa, wb, sa, sb))
    emp = np.std(ratios)
    assert np.median(us) == pytest.approx(emp, rel=0.15)
