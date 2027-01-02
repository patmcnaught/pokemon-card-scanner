"""Ground-truth verification for the CardEdge synthetic generator (M12 brief section 8.4).

Mathematical transformation error (exact maps, expected at floating-point level) is tested
separately from rasterisation error (the rendered edge against the analytic line) and from
detector error (production geometry against the truth)."""

import math

import numpy as np
import pytest

from app.services.cardedge import geom, strips as S
from training.cardedge import sample, synth

ROUND_TRIP_MM = 0.005          # v0.4 target for exact coordinate transformations


def _spec(**kw):
    base = dict(tilt_deg=0.0, edge_skew_deg=[0.0] * 4, cut_skew=[0.0] * 4, negative=None, family="modern_yellow",
                side="front")
    base.update(kw)
    return synth.resolve(synth.spec("overfit", 0, **base))


def _mm_lines(lines_px: dict, ppm: float) -> dict:
    return {k: (None if v is None else (v[0] / ppm, v[1])) for k, v in lines_px.items()}


def test_known_centering_ratio_and_border_widths():
    s = _spec(totals=[6.0, 7.0], shares=[0.4, 0.55], card_w=63.0, card_h=88.0)
    o, i = synth.card_lines(s)
    m = geom.measure_lines(o, i)
    assert m["axes"]["left_right"]["first_pct"] == pytest.approx(40.0, abs=1e-9)
    assert m["axes"]["top_bottom"]["first_pct"] == pytest.approx(55.0, abs=1e-9)
    e = m["edges"]
    assert e["left"]["w50"] == pytest.approx(2.4, abs=1e-9) and e["right"]["w50"] == pytest.approx(3.6, abs=1e-9)
    assert e["top"]["w50"] == pytest.approx(3.85, abs=1e-9) and e["bottom"]["w50"] == pytest.approx(3.15, abs=1e-9)
    assert m["axes"]["left_right"]["worst_local_pct"] == pytest.approx(60.0, abs=1e-9)


@pytest.mark.parametrize("rot", [-2.4, 0.0, 1.7])
def test_scanner_rotation_cancels_and_transforms_round_trip(rot):
    s = _spec(scan_rot_deg=rot, tilt_deg=0.37, edge_skew_deg=[0.05, -0.08, 0.02, 0.09], cut_skew=[0.03, -0.02, 0.01, 0.0])
    o, i = synth.card_lines(s)
    truth = geom.measure_lines(o, i)
    A, t, _ = synth.scan_affine(s)
    tr = {"A": A, "t": t}
    o_px, i_px = synth.lines_scan({**tr, "outer_mm": o, "inner_mm": i})
    # scan pixels -> strip lines (alpha, beta) -> scan pixels -> mm: the prediction path
    fr = S.frames(o_px, synth.PPM)
    o2 = {k: fr[k].line_to_scan(*fr[k].line_in_strip(o_px[k])) for k in geom.SIDES}
    i2 = {k: fr[k].line_to_scan(*fr[k].line_in_strip(i_px[k])) for k in geom.SIDES}
    m = geom.measure_lines(_mm_lines(o2, synth.PPM), _mm_lines(i2, synth.PPM))
    for ax in geom.AXES:
        assert abs(m["axes"][ax]["first_pct"] - truth["axes"][ax]["first_pct"]) < 1e-6
        for k in range(2):
            assert abs(m["axes"][ax]["widths_mm"][k] - truth["axes"][ax]["widths_mm"][k]) < ROUND_TRIP_MM / 100
    for side in geom.SIDES:
        for key in ("w10", "w50", "w90"):
            assert abs(m["edges"][side][key] - truth["edges"][side][key]) < ROUND_TRIP_MM / 100
    assert abs(m["tilt"]["print_deg"] - truth["tilt"]["print_deg"]) < 1e-6
    # forward and inverse strip maps, pixel-to-millimetre scale
    f = fr["left"]
    u, v = np.array([3.0, 500.0, 1100.0]), np.array([0.0, 60.0, 127.0])
    P = f.to_scan(u, v)
    uu, vv = f.to_strip(P)
    assert np.abs(uu - u).max() * S.MM_PER_PX < 1e-9 and np.abs(vv - v).max() * S.MM_PER_PX < 1e-9
    assert np.linalg.norm(P[1] - P[0]) / synth.PPM == pytest.approx(S.MM_PER_PX * math.hypot(497, 60), rel=1e-12)


def test_print_tilt_and_independent_edge_skew():
    s = _spec(tilt_deg=0.6)
    o, i = synth.card_lines(s)
    tl = geom.tilt(o, i)
    for side in geom.SIDES:
        assert tl["edges_deg"][side] == pytest.approx(0.6, abs=1e-9)
    assert tl["print_deg"] == pytest.approx(0.6, abs=1e-9)
    sk = [0.05, -0.08, 0.02, 0.09]
    s = _spec(tilt_deg=-0.3, edge_skew_deg=sk)
    tl = geom.tilt(*synth.card_lines(s))
    for k, side in enumerate(geom.SIDES):
        assert tl["edges_deg"][side] == pytest.approx(-0.3 + sk[k], abs=1e-9)


def test_cut_skew_is_reported_separately_from_print_tilt():
    s = _spec(cut_skew=[0.1, -0.05, 0.0, 0.0])
    o, i = synth.card_lines(s)
    tl = geom.tilt(o, i)
    assert tl["cut_parallel_deg"]["left_right"] == pytest.approx(-0.15, abs=1e-9)
    # the printed frame is square; tilt is measured against the mean cut direction of each axis
    assert tl["edges_deg"]["left"] == pytest.approx(-0.025, abs=1e-9)
    assert tl["edges_deg"]["top"] == pytest.approx(0.0, abs=1e-9)


def test_local_centering_is_worst_at_a_supported_end():
    s = _spec(tilt_deg=0.5, totals=[6.0, 6.0], shares=[0.5, 0.5])
    o, i = synth.card_lines(s)
    m = geom.measure_lines(o, i)
    ax = m["axes"]["top_bottom"]
    # 0.5 degrees over 80% of 63 mm moves each border by about 0.22 mm in opposite senses
    assert ax["first_pct"] == pytest.approx(50.0, abs=1e-6)
    assert ax["worst_local_pct"] > 53.0 and ax["worst_at"] in (0.1, 0.9)
    sup = geom.measure_lines(o, i, support={"top": (0.3, 0.7), "bottom": (0.2, 0.8)})
    assert sup["axes"]["top_bottom"]["span"] == [0.3, 0.7]
    assert sup["axes"]["top_bottom"]["worst_local_pct"] < ax["worst_local_pct"]


def test_borderless_and_miscut_sides_are_labelled_and_expected_to_abstain():
    fa = synth.resolve(synth.spec("overfit", 1, family="full_art"))
    assert set(fa["edge_states"].values()) == {"absent"}
    assert all(v.startswith("abstain") for v in synth.expected(fa).values())
    n = 0
    for k in range(400):
        sp = synth.spec("overfit", 100 + k)
        if sp["negative"] != "miscut":
            continue
        sp = synth.resolve(sp)
        ax = ("left", "right") if sp["miscut_axis"] == 0 else ("top", "bottom")
        assert any(sp["edge_states"][a] == "clipped" for a in ax)
        assert synth.expected(sp)["left_right" if sp["miscut_axis"] == 0 else "top_bottom"].startswith("abstain")
        n += 1
    assert n >= 5


def test_invalid_geometry_is_rejected_and_counted_never_silently_assigned():
    # thick borders with a large tilt push an inner edge past the strip window
    s = synth.spec("overfit", 7, family="vintage_yellow", border_class="thick", totals=[11.0, 11.0], shares=[0.79, 0.5],
                   tilt_deg=1.0, negative=None)
    s = synth.resolve(s)
    assert sum(s["rejected"].values()) >= 1
    assert all(v == "valid" for v in s["edge_states"].values())


def test_rendered_edges_lie_on_the_truth_lines():
    """Rasterisation error: a clean render (no blur, noise or lighting). The 50% crossing of the
    outer and inner edges, found along strip columns, against the analytic truth."""
    s = _spec(blur_px=0.01, noise=0.0, light=0.0, light_wave=0.0, gain=1.0, gamma=1.0, jpeg=0, dust=0, streaks=0,
              whitening=None, scan_rot_deg=1.3, tilt_deg=0.4, holo=False, copyright=False, illustrator=False,
              number=False, set_symbol=False, intrude=False, deco_frame=False, name_bar=False, totals=[6.0, 6.0])
    page, truth = synth.render(s)
    o_px, i_px = synth.lines_scan(truth)
    fr = S.frames(o_px, synth.PPM)["left"]
    # sample a fine profile across the outer edge at many along positions (scan pixel spacing / 8)
    errs = []
    import cv2
    img = cv2.cvtColor(page, cv2.COLOR_BGR2GRAY).astype(np.float32)
    for u in np.linspace(200, 900, 15):
        v = np.arange(0, 40, 0.05)
        P = fr.to_scan(np.full_like(v, u), v)
        prof = cv2.remap(img, (P[:, 0] - 0.5).astype(np.float32)[None], (P[:, 1] - 0.5).astype(np.float32)[None],
                         cv2.INTER_LINEAR)[0]
        lo, hi = np.median(prof[:100]), np.median(prof[330:400])
        k = np.argmax((prof - lo) >= 0.5 * (hi - lo))
        vc = v[k - 1] + (0.5 * (hi - lo) - (prof[k - 1] - lo)) / (prof[k] - prof[k - 1]) * 0.05
        t = fr.line_in_strip(o_px["left"])
        errs.append((vc - (t[0] + t[1] * u)) * S.MM_PER_PX)
    errs = np.array(errs)
    assert np.abs(errs).max() < 0.01, errs            # rasterisation error under 0.01 mm


def test_column_truth_visibility_and_production_geometry():
    r = sample.build("overfit", 3, family="modern_yellow", copyright=True, copyright_pos="middle", intrude=False,
                     negative=None)
    assert r["geometry"] == "ok"
    st = r["st_in"]
    bottom, top = geom.SIDES.index("bottom"), geom.SIDES.index("top")
    assert (st[bottom] == sample.OCCLUDED).sum() > 5          # the copyright line hides part of the bottom edge
    assert (st[top] == sample.VISIBLE).sum() > 50
    # outer truth near the design position: detector (geometry) error within 0.1 mm
    m = r["m_out"]
    assert np.abs(r["t_out"][m] - S.V0).max() * S.MM_PER_PX < 0.1
    # widths from column truth equal the analytic widths at the same along positions
    o_px, i_px = synth.lines_scan(r["truth"])
    fr = r["frames"]["left"]
    k = geom.SIDES.index("left")
    cols = np.where(st[k] == sample.VISIBLE)[0]
    w_col = (r["t_in"][k, cols] - r["t_out"][k, cols]) * S.MM_PER_PX
    o_mm, i_mm = r["truth"]["outer_mm"], r["truth"]["inner_mm"]
    c = geom.corners(o_mm)
    # along positions in card mm: the estimated frame's along position differs from the true
    # corner's by the geometry error, so compare through the scan points of the column centres
    P = fr.to_scan(fr.column_u()[cols], r["t_out"][k, cols])
    mm = (P - r["truth"]["t"]) @ np.linalg.inv(r["truth"]["A"]).T
    s_along = (mm - c["left"][0]) @ geom.orient(o_mm["left"], "left")[1]
    w_true = geom.width_at(geom.orient(o_mm["left"], "left"), i_mm["left"], c["left"][0], s_along, "left")
    assert np.abs(w_col - w_true).max() < ROUND_TRIP_MM


def test_generation_is_deterministic():
    a = synth.make("val", 5)
    b = synth.make("val", 5)
    assert np.array_equal(a[1], b[1])
    assert a[0] == b[0]
