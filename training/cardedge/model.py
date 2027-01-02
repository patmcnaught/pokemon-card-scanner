"""
CardEdge-M0 (CARDEDGE_DESIGN.md section 4) and its losses (section 7).

Input (B, 3, 128, 1120): normalised CIELAB edge strips, depth along rows, the edge along columns.
Output per strip and column (140 columns of 0.64 mm):
  outer (B, 129, 140)  logits over 128 depth bins of 0.08 mm plus "absent" (index 128)
  inner (B, 129, 140)  the same for the inner (printed) edge
  vis   (B, 140)       visibility logit of the inner edge
Only standard layers (conv, batch norm, ReLU, 1-D conv as linear), so it exports to ONNX and runs
in OpenCV DNN.
"""

from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F

DEPTH, NBINS, NCOL = 128, 128, 140
ABSENT = NBINS
WINDOW = 8                              # soft-argmax window: +-8 bins around the peak


class Res(nn.Module):
    def __init__(self, c: int):
        super().__init__()
        self.c1, self.b1 = nn.Conv2d(c, c, 3, padding=1, bias=False), nn.BatchNorm2d(c)
        self.c2, self.b2 = nn.Conv2d(c, c, 3, padding=1, bias=False), nn.BatchNorm2d(c)

    def forward(self, x):
        y = F.relu(self.b1(self.c1(x)))
        return F.relu(x + self.b2(self.c2(y)))


def down(a: int, b: int) -> nn.Sequential:
    return nn.Sequential(nn.Conv2d(a, b, 3, stride=2, padding=1, bias=False), nn.BatchNorm2d(b), nn.ReLU(inplace=True))


class CardEdgeM0(nn.Module):
    """in_ch: input channels (3 for CIELAB; Experiment 2 variants use 1, 3 or 5). ctx: "m0" is the
    Experiment 1 edge-context layer (one kernel-5 conv along the 140 columns, about 3 mm); "wide"
    adds three dilated residual 1-D convs (dilation 2, 4, 8) so a column sees about 40 mm of the
    edge (Experiment 2 variant M5 only). Defaults reproduce CardEdge-M0 exactly."""

    def __init__(self, in_ch: int = 3, ctx: str = "m0"):
        super().__init__()
        self.in_ch, self.ctx_kind = in_ch, ctx
        self.stem = down(in_ch, 32)
        self.s1 = nn.Sequential(Res(32), Res(32))
        self.d2 = down(32, 64)
        self.s2 = nn.Sequential(Res(64), Res(64))
        self.d3 = down(64, 96)
        self.s3 = nn.Sequential(Res(96), Res(96))
        self.col = nn.Conv1d(96 * 16, 256, 1)
        self.ctx = nn.Conv1d(256, 256, 5, padding=2)
        if ctx == "wide":
            self.ctx_wide = nn.ModuleList([nn.Conv1d(256, 256, 5, padding=2 * d, dilation=d) for d in (2, 4, 8)])
        self.h_out = nn.Conv1d(256, NBINS + 1, 1)
        self.h_in = nn.Conv1d(256, NBINS + 1, 1)
        self.h_vis = nn.Conv1d(256, 1, 1)

    def forward(self, x):
        x = self.s3(self.d3(self.s2(self.d2(self.s1(self.stem(x))))))
        b, c, d, w = x.shape
        x = F.relu(self.col(x.reshape(b, c * d, w)))
        x = F.relu(x + self.ctx(x))
        if self.ctx_kind == "wide":
            for c in self.ctx_wide:
                x = F.relu(x + c(x))
        return self.h_out(x), self.h_in(x), self.h_vis(x)[:, 0]


def n_params(m: nn.Module) -> int:
    return sum(p.numel() for p in m.parameters() if p.requires_grad)


# ------------------------------------------------------------------ decoding (differentiable)

def soft_argmax(logits: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """(position in bins, window probability mass, absent probability) per column from
    (B, 129, N) logits. Position is sum p (b + 0.5) over +-WINDOW bins around the depth argmax,
    temperature 1, renormalised in the window, so a second mode elsewhere does not pull it."""
    p = torch.softmax(logits, 1)
    p_abs = p[:, ABSENT]
    depth = logits[:, :NBINS]
    k = depth.argmax(1, keepdim=True)                                  # (B, 1, N)
    offs = torch.arange(-WINDOW, WINDOW + 1, device=logits.device).view(1, -1, 1)
    idx = (k + offs).clamp(0, NBINS - 1)                               # (B, 17, N)
    valid = ((k + offs) >= 0) & ((k + offs) < NBINS)
    lw = depth.gather(1, idx).masked_fill(~valid, -1e4)
    pw = torch.softmax(lw, 1)
    pos = (pw * (idx.float() + 0.5)).sum(1)
    mass = (p[:, :NBINS].gather(1, idx) * valid).sum(1)
    return pos, mass, p_abs


# ------------------------------------------------------------------ losses

BIN_MM = 0.08
SIGMA_T_BINS = 1.0                       # sigma_t = 0.08 mm
W = {"cls": 1.0, "reg": 1.0, "line": 2.0, "vis": 0.2}


def gaussian_target(t: torch.Tensor) -> torch.Tensor:
    """(B, N) truth positions in bins -> (B, 129, N) smoothed targets (absent = 0)."""
    c = torch.arange(NBINS, device=t.device, dtype=t.dtype).view(1, -1, 1) + 0.5
    g = torch.exp(-0.5 * ((c - t.unsqueeze(1)) / SIGMA_T_BINS) ** 2)
    g = g / g.sum(1, keepdim=True).clamp_min(1e-12)
    return torch.cat([g, torch.zeros_like(g[:, :1])], 1)


def _masked_mean(x: torch.Tensor, m: torch.Tensor) -> torch.Tensor:
    m = m.to(x.dtype)
    return (x * m).sum() / m.sum().clamp_min(1.0)


def wls_line(u: torch.Tensor, v: torch.Tensor, w: torch.Tensor):
    """Differentiable weighted least-squares line v = a + b u per row; returns (a, b, ok)."""
    sw = w.sum(1)
    ok = (w > 0).sum(1) >= 10
    sw_ = sw.clamp_min(1e-6)
    mu = (w * u).sum(1) / sw_
    mv = (w * v).sum(1) / sw_
    du = u - mu.unsqueeze(1)
    b = (w * du * (v - mv.unsqueeze(1))).sum(1) / (w * du * du).sum(1).clamp_min(1e-6)
    a = mv - b * mu
    return a, b, ok


def losses(out, batch: dict, ramp: float) -> tuple[torch.Tensor, dict]:
    """Total loss and its parts. batch tensors (B = strips): t_out, t_in (B, N) in bins; m_out
    (B, N) bool; st_in (B, N) int (0 ignore, 1 visible, 2 occluded, 3 absent); vis (B, N) float;
    valid (B, N) bool; span (B, N) bool; lines (B, 2, 2) true (alpha, beta); u (N,) column centres.
    ramp in [0, 1] scales the position losses during their warm-up."""
    lo, li, lv = out
    st = batch["st_in"]
    m_out = batch["m_out"]
    m_in_pos = st == 1
    m_in_cls = (st == 1) | (st == 3)
    # classification over depth bins + absent
    q_out = gaussian_target(batch["t_out"])
    ce_out = -(q_out * F.log_softmax(lo, 1)).sum(1)
    q_in = gaussian_target(batch["t_in"].clamp(0, NBINS - 1))
    q_in = torch.where((st == 3).unsqueeze(1), F.one_hot(torch.full_like(st, ABSENT, dtype=torch.long), NBINS + 1)
                       .permute(0, 2, 1).to(q_in.dtype), q_in)
    ce_in = -(q_in * F.log_softmax(li, 1)).sum(1)
    l_cls = _masked_mean(ce_out, m_out) + _masked_mean(ce_in, m_in_cls)
    # soft-argmax regression in mm
    p_out, _, _ = soft_argmax(lo)
    p_in, _, _ = soft_argmax(li)
    r_out = F.smooth_l1_loss(p_out * BIN_MM, batch["t_out"] * BIN_MM, reduction="none", beta=0.1)
    r_in = F.smooth_l1_loss(p_in * BIN_MM, batch["t_in"] * BIN_MM, reduction="none", beta=0.1)
    l_reg = _masked_mean(r_out, m_out) + _masked_mean(r_in, m_in_pos)
    # line loss: WLS line through the column positions, L1 at 10% and 90% of the edge (mm)
    u = batch["u"].unsqueeze(0).expand_as(p_out)
    l_line = torch.zeros((), device=lo.device)
    n_line = 0
    for k, (pos, m) in enumerate(((p_out, m_out), (p_in, m_in_pos))):
        w = (m & batch["span"]).to(pos.dtype)
        a, b, ok = wls_line(u, pos, w)
        if ok.any():
            su = torch.where(batch["span"], u, torch.full_like(u, 1e9)).min(1).values
            eu = torch.where(batch["span"], u, torch.full_like(u, -1e9)).max(1).values
            ta, tb = batch["lines"][:, k, 0], batch["lines"][:, k, 1]
            e = (((a + b * su) - (ta + tb * su)).abs() + ((a + b * eu) - (ta + tb * eu)).abs()) * BIN_MM / 2
            l_line = l_line + e[ok].mean()
            n_line += 1
    l_line = l_line / max(1, n_line)
    # visibility
    m_vis = batch["valid"] & (st != 0)
    l_vis = _masked_mean(F.binary_cross_entropy_with_logits(lv, batch["vis"], reduction="none"), m_vis)
    total = W["cls"] * l_cls + ramp * (W["reg"] * l_reg + W["line"] * l_line) + W["vis"] * l_vis
    return total, {"cls": l_cls.detach(), "reg": l_reg.detach(), "line": l_line.detach(), "vis": l_vis.detach()}
