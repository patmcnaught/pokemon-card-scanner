"""
Local, deterministic front/back classification and scan geometry.

No language model is involved. Each page is cropped to the card, reduced to
a small structure thumbnail plus a hue/saturation histogram, and compared with
known card-back signatures (0 and 180 degrees).

Where back signatures come from:
1. The back library (data/back_library.npz): signatures learned from batches
   that paired cleanly, plus any reference scans placed in
   data/back_templates/ (English, Japanese, old designs). Nothing here ships
   Pokemon artwork in the repository.
2. The batch itself: card backs are near-identical, so a large tight cluster
   is a back candidate. A stack of identical fronts (bulk energy) also forms a
   tight cluster, so a batch cluster is only trusted when it matches the
   library, or when it is the single large cluster and the library is empty.

Result per page: "back", "front" or "uncertain" with the distance used.
Thresholds are calibrated on synthetic fixtures and must be re-checked on real
scans (TEST_RESULTS.md, WINDOWS_HANDOFF.md acceptance test).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from app.services.image_processing import find_card_contour, four_point_transform

THUMB_W, THUMB_H = 32, 44
HUE_BINS, SAT_BINS = 18, 3

# Distances are in [0, ~1]. Calibrated on synthetic fixtures (tests/test_card_visual.py).
T_BACK = float(os.getenv("BACK_DIST_BACK", "0.16"))    # <= : back
T_FRONT = float(os.getenv("BACK_DIST_FRONT", "0.26"))  # >= : front; between: uncertain
T_CLUSTER = 0.14                                       # pages this close are "the same design"
MIN_CLUSTER_SHARE = 0.25                               # backs are ~50% of a duplex batch


@dataclass
class Geometry:
    angle: float        # skew in degrees, (-45, 45]
    cx: float           # card centre x as a fraction of image width
    cy: float           # card centre y as a fraction of image height
    found: bool


@dataclass
class PageFeatures:
    thumb: np.ndarray
    hist: np.ndarray
    geometry: Geometry
    gray: Optional[np.ndarray] = None    # normalised central artwork for template matching


@dataclass
class PageVisual:
    cls: str                       # back | front | uncertain
    distance: Optional[float]
    reference: Optional[str]       # which signature matched
    geometry: Optional[Geometry] = None
    note: str = ""


@dataclass
class BackSignature:
    label: str
    thumb: np.ndarray
    hist: np.ndarray


# --------------------------------------------------------------- features


def _load_bgr(path: Path) -> np.ndarray:
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"unreadable image {path}")
    return img


def measure_geometry(img: np.ndarray) -> tuple[Geometry, Optional[np.ndarray]]:
    h, w = img.shape[:2]
    try:
        pts = find_card_contour(img)
    except Exception:
        pts = None
    if pts is None:
        return Geometry(0.0, 0.5, 0.5, False), None
    pts = np.asarray(pts, dtype=np.float32).reshape(-1, 2)
    (cx, cy), (rw, rh), angle = cv2.minAreaRect(pts)
    if rw > rh:  # make the long side vertical so angle means the same for every card
        angle -= 90
    while angle <= -45:
        angle += 90
    while angle > 45:
        angle -= 90
    return Geometry(float(angle), float(cx / w), float(cy / h), True), pts


def has_background(img: np.ndarray) -> bool:
    """True if the image border is uniform (scanner bed, light or dark) rather than card art."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    b = max(3, min(g.shape) // 100)
    border = np.concatenate([g[:b].ravel(), g[-b:].ravel(), g[:, :b].ravel(), g[:, -b:].ravel()])
    return float(border.std()) < 18.0


CARD_ASPECT = 63.0 / 88.0          # short / long side of a standard card
ASPECT_TOL = 0.05                   # +- on the short/long ratio
MAX_CROP_SKEW = 10.0                # degrees; a fed card is never skewed more than this
MIN_OUTSIDE_BACKGROUND = 0.5       # share of pixels outside the outline that look like the scanner bed
CARD_INCHES = (2.5, 3.5)


def _portrait(img: np.ndarray) -> np.ndarray:
    return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE) if img.shape[1] > img.shape[0] else img


def _card_shaped(w: float, h: float) -> bool:
    return min(w, h) > 0 and abs(min(w, h) / max(w, h) - CARD_ASPECT) <= ASPECT_TOL


def _outside_background_share(g: np.ndarray, pts) -> Optional[float]:
    """Share of pixels outside the detected outline whose grey level is close to the image
    border (the scanner background). Card art outside the outline means the outline is an
    inner region, not the card edge. Simulated scans: min 0.55 (600 sampled); the physical
    card back that was once cropped to its own artwork: 0.31."""
    H, W = g.shape
    m = np.zeros_like(g)
    cv2.fillConvexPoly(m, np.asarray(pts, np.int32).reshape(-1, 2), 255)
    k = max(3, int(min(H, W) * 0.015))
    m = cv2.dilate(m, np.ones((k, k), np.uint8))
    out = g[m == 0]
    if len(out) < 100:
        return None
    b = max(3, min(H, W) // 100)
    ring = np.concatenate([g[:b].ravel(), g[-b:].ravel(), g[:, :b].ravel(), g[:, -b:].ravel()])
    return float((np.abs(out.astype(np.int32) - int(np.median(ring))) <= 30).mean())


def crop_card_checked(img: np.ndarray, dpi: Optional[float] = None) -> tuple[np.ndarray, str]:
    """
    Card image plus how it was obtained: "detected outline", "whole image (...)" or
    "rejected: ...". A detected outline is used only when its geometry is plausible for a
    card: card aspect ratio, small skew, scanner background (not card art) outside it, and
    with the scan DPI also the physical size. Otherwise the original image is returned untouched, never an inner
    region (a dark-bordered card back once produced a crop of its own artwork).
    """
    if not has_background(img):  # already a card-only image (catalog photo, hardware crop)
        return _portrait(img), "whole image (no background around the card)"
    _, pts = measure_geometry(img)
    if pts is None or len(pts) != 4:
        return _portrait(img), "rejected: no four-cornered card outline; original kept"
    H, W = img.shape[:2]
    (_, _), (rw, rh), angle = cv2.minAreaRect(np.asarray(pts, dtype=np.float32).reshape(-1, 2))
    skew = abs(((angle + 45) % 90) - 45)
    why = None
    if not _card_shaped(rw, rh):
        why = f"outline aspect {min(rw, rh) / max(rw, rh, 1):.3f} is not a card ({CARD_ASPECT:.3f})"
    elif skew > MAX_CROP_SKEW:
        why = f"outline skew {skew:.1f} degrees"
    elif (share := _outside_background_share(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), pts)) is not None \
            and share < MIN_OUTSIDE_BACKGROUND:
        why = (f"only {share:.0%} of the image outside the outline looks like scanner background "
               "(the outline is inner artwork or a border, not the card edge)")
    elif dpi:
        exp_long, exp_short = CARD_INCHES[1] * dpi, CARD_INCHES[0] * dpi
        if not (0.9 * exp_long <= max(rw, rh) <= 1.1 * exp_long and 0.9 * exp_short <= min(rw, rh) <= 1.1 * exp_short):
            why = f"outline {max(rw, rh) / dpi:.2f} in long side at {dpi:.0f} DPI (card is {CARD_INCHES[1]} in)"
    if why:
        return _portrait(img), f"rejected: {why}; original kept"
    card = _portrait(four_point_transform(img, pts))
    # Drop a thin border so a few pixels of scanner background do not dominate.
    h, w = card.shape[:2]
    m = int(min(h, w) * 0.03)
    return (card[m:h - m, m:w - m] if h > 4 * m and w > 4 * m else card), "detected outline"


def crop_card(img: np.ndarray, dpi: Optional[float] = None) -> np.ndarray:
    return crop_card_checked(img, dpi)[0]


def features(path: Path) -> PageFeatures:
    img = _load_bgr(path)
    geo, _ = measure_geometry(img)
    card = crop_card(img)
    small = cv2.resize(card, (THUMB_W, THUMB_H), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gray = (gray - gray.mean()) / (gray.std() + 1e-6)  # robust to exposure differences
    hsv = cv2.cvtColor(cv2.resize(card, (96, 132)), cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [HUE_BINS, SAT_BINS], [0, 180, 0, 256]).flatten()
    hist = hist / (hist.sum() + 1e-6)
    return PageFeatures(gray, hist.astype(np.float32), geo, match_gray(card))


# --------------------------------------------------------------- template matching
# Owner-confirmed back scans are compared with each page by local features, not by a
# whole-image thumbnail: SIFT keypoints on the central artwork (so a few millimetres of
# edge lost to scanner cropping do not matter), a RANSAC similarity transform (corrects
# scale, translation and rotation, including upside down), then the correlation of the
# aligned images. A back of the same design gives hundreds of consistent matches and a high
# correlation; a card front gives a handful. Calibration: see tests/test_back_templates.py
# and IDENTIFICATION_ACCURACY.md (physical backs vs thousands of catalog fronts).

MATCH_H = 640
CENTRAL_MARGIN = 0.08
BACK_MIN_INLIERS = int(os.getenv("BACK_MIN_INLIERS", "40"))
BACK_MIN_NCC = float(os.getenv("BACK_MIN_NCC", "0.5"))
NOT_BACK_MAX_INLIERS = int(os.getenv("NOT_BACK_MAX_INLIERS", "15"))


@dataclass
class BackTemplate:
    label: str
    gray: np.ndarray
    kp: list
    des: Optional[np.ndarray]


@dataclass
class TemplateMatch:
    label: str
    verdict: str          # back | not_back | unclear
    inliers: int
    scale: Optional[float] = None
    rotation: Optional[float] = None
    ncc: Optional[float] = None

    def describe(self) -> str:
        geo = f", scale {self.scale:.2f}, rotation {self.rotation:.0f}" if self.scale is not None else ""
        ncc = f", correlation {self.ncc:.2f}" if self.ncc is not None else ""
        return f"{self.label}: {self.inliers} consistent features{geo}{ncc}"


def match_gray(card_bgr: np.ndarray) -> np.ndarray:
    h, w = card_bgr.shape[:2]
    g = cv2.cvtColor(cv2.resize(card_bgr, (max(1, round(w * MATCH_H / h)), MATCH_H), interpolation=cv2.INTER_AREA),
                     cv2.COLOR_BGR2GRAY)
    g = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(g)
    mh, mw = int(g.shape[0] * CENTRAL_MARGIN), int(g.shape[1] * CENTRAL_MARGIN)
    return g[mh:g.shape[0] - mh, mw:g.shape[1] - mw]


def _keypoints(gray: np.ndarray):
    return cv2.SIFT_create(nfeatures=1500).detectAndCompute(gray, None)


def make_template(label: str, card_bgr: np.ndarray) -> BackTemplate:
    g = match_gray(card_bgr)
    kp, des = _keypoints(g)
    return BackTemplate(label, g, kp, des)


def match_template(page_gray: np.ndarray, page_kd, t: BackTemplate) -> TemplateMatch:
    kp, des = page_kd
    if des is None or t.des is None or len(kp) < 8 or len(t.kp) < 8:
        return TemplateMatch(t.label, "not_back", 0)
    good = [m for m, n in (p for p in cv2.BFMatcher(cv2.NORM_L2).knnMatch(des, t.des, k=2) if len(p) == 2)
            if m.distance < 0.75 * n.distance]
    if len(good) < 6:
        return TemplateMatch(t.label, "not_back", len(good))
    src = np.float32([kp[m.queryIdx].pt for m in good])
    dst = np.float32([t.kp[m.trainIdx].pt for m in good])
    M, mask = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=5.0,
                                          maxIters=2000, confidence=0.995)
    if M is None or mask is None:
        return TemplateMatch(t.label, "not_back", 0)
    inl = int(mask.sum())
    scale = float(np.hypot(M[0, 0], M[1, 0]))
    rot = float(np.degrees(np.arctan2(M[1, 0], M[0, 0])))
    th, tw = t.gray.shape
    warped = cv2.warpAffine(page_gray, M, (tw, th))
    valid = cv2.warpAffine(np.ones_like(page_gray, np.float32), M, (tw, th)) > 0.5
    ncc = 0.0
    if valid.mean() >= 0.5:
        a = cv2.GaussianBlur(warped, (5, 5), 0).astype(np.float32)[valid]
        b = cv2.GaussianBlur(t.gray, (5, 5), 0).astype(np.float32)[valid]
        a, b = (a - a.mean()) / (a.std() + 1e-6), (b - b.mean()) / (b.std() + 1e-6)
        ncc = float((a * b).mean())
    geom_ok = 0.8 <= scale <= 1.25 and min(abs(rot), abs(abs(rot) - 180)) <= 8
    if geom_ok and inl >= BACK_MIN_INLIERS and ncc >= BACK_MIN_NCC:
        verdict = "back"
    elif inl < NOT_BACK_MAX_INLIERS or not geom_ok:
        verdict = "not_back"      # few consistent features, or only an implausible transform
    else:
        verdict = "unclear"
    return TemplateMatch(t.label, verdict, inl, round(scale, 3), round(rot, 1), round(ncc, 3))


def best_template_match(f: "PageFeatures", templates: list[BackTemplate]) -> Optional[TemplateMatch]:
    if not templates or f.gray is None:
        return None
    kd = _keypoints(f.gray)
    rank = {"back": 2, "unclear": 1, "not_back": 0}
    return max((match_template(f.gray, kd, t) for t in templates), key=lambda m: (rank[m.verdict], m.inliers))


def distance(a_thumb, a_hist, b_thumb, b_hist) -> float:
    """Structure + colour distance; rotation-tolerant (0 or 180 degrees)."""
    s0 = float(np.abs(a_thumb - b_thumb).mean())
    s180 = float(np.abs(a_thumb[::-1, ::-1] - b_thumb).mean())
    structure = min(s0, s180) / 2.0            # z-scored pixels: ~0 same, ~1.1 unrelated
    colour = float(np.abs(a_hist - b_hist).sum()) / 2.0   # 0..1
    return 0.6 * structure + 0.4 * colour


# --------------------------------------------------------------- library


class BackLibrary:
    def __init__(self, path: Optional[Path] = None, templates_dir: Optional[Path] = None):
        self.path = Path(path) if path else None
        self.signatures: list[BackSignature] = []
        self.templates: list[BackTemplate] = []     # owner-confirmed back scans (feature matching)
        if self.path and self.path.exists():
            data = np.load(self.path, allow_pickle=False)
            for i, label in enumerate(data["labels"]):
                self.signatures.append(BackSignature(str(label), data["thumbs"][i], data["hists"][i]))
        if templates_dir and Path(templates_dir).exists():
            for p in sorted(Path(templates_dir).glob("*.jp*g")) + sorted(Path(templates_dir).glob("*.png")):
                f = features(p)
                self.signatures.append(BackSignature(f"template:{p.stem}", f.thumb, f.hist))
                self.templates.append(make_template(f"template:{p.stem}", crop_card(_load_bgr(p))))

    def nearest(self, f: PageFeatures) -> tuple[Optional[float], Optional[str]]:
        best, label = None, None
        for s in self.signatures:
            d = distance(f.thumb, f.hist, s.thumb, s.hist)
            if best is None or d < best:
                best, label = d, s.label
        return best, label

    def learn(self, label: str, back_feats: list[PageFeatures], max_size: int = 24) -> bool:
        """Add the median back of a cleanly paired batch, unless already known."""
        if len(back_feats) < 5:
            return False
        thumb = np.median(np.stack([f.thumb for f in back_feats]), axis=0)
        hist = np.median(np.stack([f.hist for f in back_feats]), axis=0)
        for s in self.signatures:
            if distance(thumb, hist, s.thumb, s.hist) <= T_CLUSTER / 2:
                return False
        self.signatures.append(BackSignature(label, thumb, hist))
        self.signatures = self.signatures[-max_size:]
        self.save()
        return True

    def save(self) -> None:
        if not self.path:
            return
        learned = [s for s in self.signatures if not s.label.startswith("template:")]
        if not learned:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp.npz")
        np.savez(tmp, labels=np.array([s.label for s in learned]),
                 thumbs=np.stack([s.thumb for s in learned]), hists=np.stack([s.hist for s in learned]))
        os.replace(tmp, self.path)


def default_library() -> BackLibrary:
    data = Path(os.getenv("DATA_DIR", str(Path(__file__).resolve().parents[2] / "data")))
    return BackLibrary(data / "back_library.npz", Path(os.getenv("BACK_TEMPLATES_DIR", str(data / "back_templates"))))


# --------------------------------------------------------------- classification


def classify_pages(feats: list[Optional[PageFeatures]], library: Optional[BackLibrary] = None) -> list[PageVisual]:
    """Classify each page (None entries = unreadable pages, returned as uncertain)."""
    library = library or BackLibrary()
    idx = [i for i, f in enumerate(feats) if f is not None]
    refs: list[BackSignature] = list(library.signatures)
    note = ""

    if idx:
        n = len(idx)
        D = np.zeros((n, n), np.float32)
        for a in range(n):
            for b in range(a + 1, n):
                fa, fb = feats[idx[a]], feats[idx[b]]
                D[a, b] = D[b, a] = distance(fa.thumb, fa.hist, fb.thumb, fb.hist)
        # Greedy clusters: medoid with the most close neighbours, remove, repeat.
        remaining = set(range(n))
        big_clusters = []
        while remaining:
            rem = sorted(remaining)
            counts = [(sum(1 for j in rem if D[i, j] <= T_CLUSTER), i) for i in rem]
            size, centre = max(counts)
            members = [j for j in rem if D[centre, j] <= T_CLUSTER]
            if size < max(3, MIN_CLUSTER_SHARE * n):
                break
            big_clusters.append(members)
            remaining -= set(members)

        def cluster_sig(members, label):
            fs = [feats[idx[m]] for m in members]
            return BackSignature(label, np.median(np.stack([f.thumb for f in fs]), axis=0),
                                 np.median(np.stack([f.hist for f in fs]), axis=0))

        sigs = [cluster_sig(m, f"batch-cluster-{k}") for k, m in enumerate(big_clusters)]
        matched = [s for s in sigs if any(distance(s.thumb, s.hist, l.thumb, l.hist) <= T_BACK
                                          for l in library.signatures)]
        if matched:
            refs += matched
        elif len(sigs) == 1:
            # One repeated design and nothing known matches: a back design not yet in
            # the library (e.g. a Japanese-only batch). Repeated fronts would need a
            # second large cluster, which is handled below.
            refs.append(sigs[0])
            note = "new back design (not in library)" if library.signatures else ""
        elif len(sigs) > 1:
            note = ("several repeated designs and no known back signature: cannot tell card backs "
                    "from repeated fronts (add a back template)")
            refs = []

    out: list[PageVisual] = []
    templates = getattr(library, "templates", [])
    for i, f in enumerate(feats):
        if f is None:
            out.append(PageVisual("uncertain", None, None, None, "unreadable"))
            continue
        if refs:
            d, label = min(((distance(f.thumb, f.hist, r.thumb, r.hist), r.label) for r in refs), key=lambda t: t[0])
            vis = PageVisual("back" if d <= T_BACK else "front" if d >= T_FRONT else "uncertain", round(d, 4), label,
                             f.geometry)
        else:
            vis = PageVisual("uncertain", None, None, f.geometry, note or "no back reference")
        tm = best_template_match(f, templates)
        if tm is not None:
            # Feature matching against owner-confirmed backs is the stronger signal: it works for
            # one-card batches and tolerates cropping and orientation differences.
            if tm.verdict == "back":
                vis = PageVisual("back", round(1 - (tm.ncc or 0), 4), tm.label, f.geometry,
                                 f"matches a confirmed back ({tm.describe()})")
            elif vis.cls == "back":
                vis.note = f"batch back signature; no confirmed back template matches ({tm.describe()})"
            elif tm.verdict == "not_back" and (vis.cls == "front" or vis.distance is None):
                vis = PageVisual("front", vis.distance, tm.label, f.geometry,
                                 f"not a known back design ({tm.describe()})")
            else:
                vis.note = (vis.note + "; " if vis.note else "") + f"template match unclear ({tm.describe()})"
        out.append(vis)
    return out


def geometry_consistent(front: Geometry, back: Geometry, mode: str,
                        tol_angle: float = 1.5, tol_pos: float = 0.03) -> Optional[bool]:
    """
    Do the two sides look like one sheet passing two sensors at the same time?

    mode: "off" (no check), "mirror" (back image is mirrored left-right: angle
    sign flips, x mirrored) or "same". The right mode for the fi-7160 must be
    set from the physical acceptance test. Returns None when not checkable.
    """
    if mode == "off" or not (front.found and back.found):
        return None
    if mode == "mirror":
        return abs(front.angle + back.angle) <= tol_angle and abs(front.cy - back.cy) <= tol_pos \
            and abs(front.cx - (1 - back.cx)) <= tol_pos
    return abs(front.angle - back.angle) <= tol_angle and abs(front.cy - back.cy) <= tol_pos \
        and abs(front.cx - back.cx) <= tol_pos
