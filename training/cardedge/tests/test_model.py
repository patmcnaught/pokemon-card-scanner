"""CardEdge-M0 network and loss checks (M12 brief section 8.6)."""

import numpy as np
import pytest
import torch

from training.cardedge import model as M


def _batch(B=4, seed=0):
    g = torch.Generator().manual_seed(seed)
    N = M.NCOL
    st = torch.randint(0, 4, (B, N), generator=g).to(torch.int8)      # as the data loader delivers it
    t_out = 12.5 + 0.3 * torch.randn(B, N, generator=g)
    t_in = 40 + 5 * torch.rand(B, N, generator=g)
    lines = torch.zeros(B, 2, 2)
    lines[:, 0, 0], lines[:, 1, 0] = 12.5, 42.0
    return {"t_out": t_out, "t_in": t_in, "m_out": torch.rand(B, N, generator=g) > 0.1, "st_in": st,
            "vis": (st == 1).float(), "valid": torch.ones(B, N, dtype=torch.bool),
            "span": torch.zeros(B, N, dtype=torch.bool).index_fill_(1, torch.arange(14, 126), True),
            "lines": lines, "u": torch.arange(N, dtype=torch.float32) * 8 + 4}


def test_parameter_count_and_shapes():
    m = M.CardEdgeM0()
    n = M.n_params(m)
    # design: 1.377 M (the table omits batch-norm affine parameters: 2 per channel)
    assert 1_370_000 < n < 1_390_000, n
    o, i, v = m(torch.zeros(2, 3, 128, 1120))
    assert o.shape == (2, 129, 140) and i.shape == (2, 129, 140) and v.shape == (2, 140)


def test_loss_is_finite_and_every_parameter_gets_a_gradient():
    torch.manual_seed(0)
    m = M.CardEdgeM0()
    x = torch.randn(4, 3, 128, 1120)
    loss, parts = M.losses(m(x), _batch(), ramp=1.0)
    assert torch.isfinite(loss) and all(torch.isfinite(v) for v in parts.values())
    loss.backward()
    for name, p in m.named_parameters():
        assert p.grad is not None and torch.isfinite(p.grad).all(), name
        assert p.grad.abs().sum() > 0, name


def test_masked_columns_do_not_affect_the_loss():
    torch.manual_seed(1)
    m = M.CardEdgeM0().eval()
    out = m(torch.randn(2, 3, 128, 1120))
    b = _batch(2)
    l1, _ = M.losses(out, b, 1.0)
    b2 = {k: (v.clone() if torch.is_tensor(v) else v) for k, v in b.items()}
    ign = (~b["m_out"])
    b2["t_out"][ign] = 99.0                       # change truth where the outer edge is masked
    b2["t_in"][(b["st_in"] == 0) | (b["st_in"] == 2) | (b["st_in"] == 3)] = 77.0   # not used as a position
    b2["vis"][b["st_in"] == 0] = 0.5
    l2, _ = M.losses(out, b2, 1.0)
    assert torch.allclose(l1, l2)


def test_absent_target_prefers_the_absent_class():
    N = M.NCOL
    b = _batch(1)
    b["st_in"][:] = 3
    logits_abs = torch.full((1, 129, N), -5.0); logits_abs[:, M.ABSENT] = 5.0
    logits_pos = torch.full((1, 129, N), -5.0); logits_pos[:, 40] = 5.0
    out_o = torch.zeros(1, 129, N)
    la, _ = M.losses((out_o, logits_abs, torch.zeros(1, N)), b, 0.0)
    lp, _ = M.losses((out_o, logits_pos, torch.zeros(1, N)), b, 0.0)
    assert la < lp


def test_soft_argmax_window_ignores_a_distant_second_mode():
    N = 3
    lg = torch.full((1, 129, N), -20.0)
    lg[0, 30] = 5.0
    lg[0, 31] = 5.0
    lg[0, 90] = 4.9                                 # second mode far away
    pos, mass, pabs = M.soft_argmax(lg)
    assert torch.allclose(pos, torch.full((1, N), 31.0), atol=1e-4)
    assert (mass < 0.75).all() and (pabs < 1e-6).all()


def test_eval_mode_is_batch_size_independent_and_reproducible():
    torch.manual_seed(3)
    m = M.CardEdgeM0().eval()
    x = torch.randn(5, 3, 128, 1120)
    with torch.no_grad():
        full = m(x)
        one = m(x[2:3])
    for a, b in zip(full, one):
        assert torch.allclose(a[2:3], b, atol=1e-5)
    torch.manual_seed(3)
    m2 = M.CardEdgeM0().eval()
    with torch.no_grad():
        again = m2(x[2:3])
    for a, b in zip(one, again):
        assert torch.equal(a, b)


def test_line_loss_is_zero_for_a_perfect_prediction():
    N = M.NCOL
    b = _batch(1)
    b["m_out"][:] = True
    b["st_in"][:] = 1
    u = b["u"]
    b["t_out"] = (12.5 + 0.001 * u).unsqueeze(0)
    b["t_in"] = (42.0 - 0.002 * u).unsqueeze(0)
    b["lines"][0, 0] = torch.tensor([12.5, 0.001])
    b["lines"][0, 1] = torch.tensor([42.0, -0.002])
    # sharp logits exactly at the truth: build them from the Gaussian target
    lo = torch.log(M.gaussian_target(b["t_out"]) + 1e-12)
    li = torch.log(M.gaussian_target(b["t_in"]) + 1e-12)
    _, parts = M.losses((lo, li, torch.full((1, N), 10.0)), b, 1.0)
    assert parts["line"] < 0.005 and parts["reg"] < 1e-3
