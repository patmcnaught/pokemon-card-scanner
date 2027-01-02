"""Experiment 2: generator v2, the shared representation, truth refinements, benchmark isolation,
calibration rescaling, variant export and OpenCV parity."""

import math

import cv2
import numpy as np
import pytest
import torch

from app.services.cardedge import geom, lines as LN, strips as S
from training.cardedge import dataset2, export, model as M, sample2, synth, synth2
from training.cardedge.calibrate import rescale
from training.cardedge.train import axis_records


def _clean(s):
    """No scanner effects that blur or shift the encoded values."""
    s.update(blur=[0.01, 0.01], noise=0.0, light=0.0, light_wave=0.0, gain=1.0, gamma=1.0, wb=[1.0, 1.0, 1.0], black_pt=0.0,
             sharpen=[0.0, 1.0], halftone=None, jpeg=0, dust=0, streaks=0, whitening=None, bg_level=0.0)
    return s


def test_generator_v2_is_deterministic_and_distinct_from_v1():
    s1, p1, _ = synth2.make("train", 123)
    s2, p2, _ = synth2.make("train", 123)
    assert s1 == s2 and np.array_equal(p1, p2)
    s3 = synth2.spec("train", 124)
    assert s3["border_bgr"] != s1["border_bgr"]
    v1 = synth.spec("train", 123)
    assert (v1["card_w"], v1["card_h"]) != (s1["card_w"], s1["card_h"])      # separate seed namespace


def test_v2_rendered_edges_lie_on_the_truth_lines():
    """Clean v2 render (flat materials, no blur or tone changes): the 50% crossing of the outer edge
    along strip columns within 0.01 mm of the truth, under the feed-direction scale (affine map)."""
    s = synth2.spec("val", 5, layout="front")
    s = _clean(s)
    s.update(border_mat="flat", nonuni=0.0, bands=[], rules=[], banner=None, deco_frame=False, name_bar=False, text_box=False,
             intrude=False, holo=False, copyright=False, illustrator=False, number=False, set_symbol=False, negative=None,
             feed_scale=1.003, scan_rot_deg=1.1, tilt_deg=0.3, totals=[6.0, 6.0], border_bgr=(200.0, 200.0, 200.0))
    s = synth2.resolve(s)
    page, truth = synth2.render(s)
    o_px, _ = synth2.lines_scan(truth)
    fr = S.frames(o_px, synth2.PPM)["left"]
    img = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY).astype(np.float32)
    errs = []
    for u in np.linspace(200, 900, 15):
        v = np.arange(0, 40, 0.05)
        P = fr.to_scan(np.full_like(v, u), v)
        prof = cv2.remap(img, (P[:, 0] - 0.5).astype(np.float32)[None], (P[:, 1] - 0.5).astype(np.float32)[None], cv2.INTER_LINEAR)[0]
        lo, hi = np.median(prof[:100]), np.median(prof[330:400])
        k = np.argmax((prof - lo) >= 0.5 * (hi - lo))
        vc = v[k - 1] + (0.5 * (hi - lo) - (prof[k - 1] - lo)) / (prof[k] - prof[k - 1]) * 0.05
        t = fr.line_in_strip(o_px["left"])
        errs.append((vc - (t[0] + t[1] * u)) * S.MM_PER_PX)
    assert np.abs(errs).max() < 0.01, errs


def test_symmetric_scanner_filters_do_not_move_an_edge():
    """Unsharp masking and multiplicative halftone-style modulation leave the 50% crossing of a
    symmetric blurred step in place (they are symmetric linear filters or equal on both sides)."""
    x = np.arange(400, dtype=np.float64)
    edge = 200.3
    step = 40 + 160 * (0.5 + 0.5 * np.tanh((x + 0.5 - edge) / 1.2))
    img = np.tile(step.astype(np.float32), (32, 1))
    sharp = img + 0.8 * (img - cv2.GaussianBlur(img, (0, 0), 1.0))

    def cross(row):
        lo, hi = row[:100].mean(), row[-100:].mean()
        k = int(np.argmax(row >= (lo + hi) / 2))
        return k - 1 + ((lo + hi) / 2 - row[k - 1]) / (row[k] - row[k - 1]) + 0.5
    assert abs(cross(sharp[16]) - cross(img[16])) < 0.02
    assert abs(cross(img[16] * 1.2) - cross(img[16])) < 1e-6


def _ok_side(split, start, **kw):
    for i in range(start, start + 20):
        r = sample2.build(split, i, **kw)
        if "x" in r:
            return r
    raise AssertionError("no side with geometry")


def test_representation_matches_m0_lab_and_handles_padding():
    r = _ok_side("val", 11, layout="front")
    bgr, valid = S.extract_bgr(r["page"], r["frames"])
    x_m0, _ = S.extract(r["page"], r["frames"])
    rep = S.represent(bgr, valid)
    assert np.array_equal(rep[:, :3], x_m0)                        # M0's input, bit for bit
    k = 2                                                          # a short edge: padded columns exist
    pad = ~np.repeat(valid[k], S.COL)
    assert pad.any() and np.all(rep[k][:, :, pad] == 0)
    last = np.where(~pad)[0][-1]
    # no artificial gradient at the padding boundary
    assert np.abs(rep[k, 3, :, last - 2:last + 1]).mean() < np.abs(rep[k, 3]).mean() * 3 + 0.05


def test_gradient_channels_have_the_documented_scale():
    bgr = np.zeros((4, S.DEPTH, S.ALONG, 3), np.float32)
    ramp = np.linspace(0, 255, S.ALONG, dtype=np.float32)
    bgr[:] = ramp[None, None, :, None]
    rep = S.represent(bgr, np.ones((4, S.NCOL), bool))
    L = rep[0, 0, 60]
    expect = 4 * np.gradient(L)                                    # 4x the slope of normalised L per strip pixel
    assert np.allclose(rep[0, 3, 60, 50:-50], expect[50:-50], atol=2e-3)
    assert np.abs(rep[0, 4, 5:-5, 50:-50]).max() < 1e-4


def test_low_contrast_columns_are_not_visible():
    col = {"st_in": np.ones((4, S.NCOL), np.int8), "t_in": np.full((4, S.NCOL), 40.0, np.float32)}
    lab = np.zeros((4, 3, S.DEPTH, S.ALONG), np.float32)
    lab[:, 0, 41:, :S.ALONG // 2] = 20 / 30.0                       # left half: a 20 dE step; right half: none
    lc = sample2.low_contrast(lab, col)
    assert not lc[0, :60].any() and lc[0, 80:].all()


def test_borderless_and_clipped_v2_sides_expect_abstention():
    s = synth2.resolve(synth2.spec("val", 3, stress="full_art"))
    assert all(v.startswith("abstain: borderless") for v in synth.expected(s).values())
    found = False
    for i in range(200):
        s = synth2.resolve(synth2.spec("stress", 21_000_000 + i, stress="negatives"))
        if s["negative"] == "miscut":
            ax = "left_right" if s["miscut_axis"] == 0 else "top_bottom"
            assert "miscut" in synth.expected(s)[ax]
            found = True
            break
    assert found


def test_held_out_hue_and_materials_never_appear_in_training_specs():
    for i in range(300):
        s = synth2.spec("train", 700_000_000 + i)
        assert not synth2.held_out(s["border_bgr"])
        assert s["border_mat"] not in synth2.OOD_MATERIALS and not set(s["art_mats"]) & set(synth2.OOD_MATERIALS)
    s = synth2.spec("stress", 19_000_000, stress="unseen_colour")
    assert synth2.held_out(s["border_bgr"])


def test_benchmark_sets_are_disjoint(tmp_path):
    res = dataset2.audit(str(tmp_path / "a.json"), train_sample=200)
    assert res["pass"], res


def test_temperature_rescaling_equals_measuring_at_that_temperature():
    """calibrate.rescale on T = 1 records equals measure() at T (the only use of T is the stated
    uncertainty and the 4-point rule)."""
    r = _ok_side("val", 21, layout="front")
    rng = np.random.default_rng(0)
    outs = {"outer": np.full((4, 129, 140), -8.0, np.float32), "inner": np.full((4, 129, 140), -8.0, np.float32),
            "vis": np.full((4, 140), 6.0, np.float32)}
    for k in range(4):
        for c in range(140):
            to, ti = r["t_out"][k, c], r["t_in"][k, c] + rng.normal(0, 0.6)
            outs["outer"][k, int(np.clip(to, 0, 127)), c] = 8.0
            outs["inner"][k, int(np.clip(ti, 0, 127)), c] = 8.0
    el = LN.edge_lines(outs, r["frames"])
    meta = {"measure": r["truth"]["measure"], "expected": r["truth"]["expected"], "spec": r["spec"]}
    for T in (0.1, 0.5, 3.0):
        direct = axis_records(meta, LN.measure(el, r["frames"], r["g"]["ppm"], T, strips=r["x"][:, :3]))
        scaled = rescale(axis_records(meta, LN.measure(el, r["frames"], r["g"]["ppm"], 1.0, max_unc=1e9, strips=r["x"][:, :3])), T)
        for a, b in zip(direct, scaled):
            assert a["status"] == b["status"]
            if a["status"] == "measured":
                assert math.isclose(a["unc"], b["unc"], rel_tol=1e-9)


@pytest.mark.parametrize("in_ch,ctx", [(1, "m0"), (3, "m0"), (5, "m0"), (1, "wide")])
def test_variants_export_to_onnx_with_opencv_parity(tmp_path, in_ch, ctx):
    torch.manual_seed(0)
    m = M.CardEdgeM0(in_ch, ctx)
    p = str(tmp_path / "m.onnx")
    export.export(m, p)
    x = np.random.default_rng(0).normal(0, 1, (4, in_ch, 128, 1120)).astype(np.float32)
    d = export.parity(m, p, {"x": x})["x"]["max_abs_diff"]
    assert max(d.values()) < 1e-4, d


def test_m0_checkpoint_format_is_unchanged():
    m = M.CardEdgeM0()
    assert m.in_ch == 3 and not hasattr(m, "ctx_wide") and M.n_params(m) == 1_380_579
