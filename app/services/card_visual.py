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


MIN_DPI, MAX_DPI = 150, 1200
SIZE_TOL = 0.05                    # physical size check: real cards measured within 2%; a card's inner
                                   # frame is 7 to 10% smaller and must not pass
MARGIN_MM = 4.0                    # customer-facing images: background margin around the card (3 to 5 mm)


def _ring(img: np.ndarray) -> np.ndarray:
    """Pixels of the outer image border (the scanner background when there is one)."""
    H, W = img.shape[:2]
    b = max(3, min(H, W) // 100)
    return np.concatenate([img[:b].reshape(-1, img.shape[2]), img[-b:].reshape(-1, img.shape[2]),
                           img[:, :b].reshape(-1, img.shape[2]), img[:, -b:].reshape(-1, img.shape[2])])


def valid_dpi(dpi, shape=None) -> tuple[Optional[float], str]:
    """The scan DPI when it is usable, else (None, reason). A DPI is usable when it is a number
    between 150 and 1200 and, given the image size, the image is at least about card-sized at
    that DPI (a smaller image means the recorded DPI is wrong)."""
    if dpi in (None, "", 0):
        return None, "no scan DPI recorded"
    try:
        d = float(dpi)
    except (TypeError, ValueError):
        return None, f"scan DPI {dpi!r} is not a number"
    if not (MIN_DPI <= d <= MAX_DPI):
        return None, f"scan DPI {d:g} outside {MIN_DPI} to {MAX_DPI}"
    if shape is not None and max(shape[:2]) < 0.85 * CARD_INCHES[1] * d:
        return None, f"image {max(shape[:2])} px is smaller than a card at {d:g} DPI"
    return d, ""


def _outside_background_share(img: np.ndarray, pts) -> Optional[float]:
    """Share of pixels outside the detected outline whose colour is close to the image border
    (the scanner background). Card art outside the outline means the outline is an inner
    region, not the card edge. Colour, not grey level: a dark navy card border is close to a
    black scanner background in grey (physical overscan test, 2026-12-29) but not in colour.
    Simulated scans: min 0.55 (600 sampled); physical backs cropped to their artwork: 0.31."""
    H, W = img.shape[:2]
    m = np.zeros((H, W), np.uint8)
    cv2.fillConvexPoly(m, np.asarray(pts, np.int32).reshape(-1, 2), 255)
    k = max(3, int(min(H, W) * 0.015))
    m = cv2.dilate(m, np.ones((k, k), np.uint8))
    out = img[m == 0]
    if len(out) < 100:
        return None
    bg = np.median(_ring(img), axis=0)
    return float((np.abs(out.astype(np.int32) - bg.astype(np.int32)).max(axis=1) <= 30).mean())


def _background_region(img: np.ndarray) -> Optional[np.ndarray]:
    """Card outline from colour distance to the scanner background (works for black and light
    backgrounds and dark card borders). The mask is opened with a 9 px kernel so thin scanner
    streaks cannot join the card; the image itself is never changed."""
    bg = np.median(_ring(img), axis=0).astype(np.int32)
    d = np.abs(img.astype(np.int32) - bg).max(axis=2)
    m = cv2.morphologyEx((d > 40).astype(np.uint8), cv2.MORPH_OPEN, np.ones((9, 9), np.uint8))
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cs:
        return None
    c = max(cs, key=cv2.contourArea)
    if cv2.contourArea(c) < 0.05 * img.shape[0] * img.shape[1]:
        return None
    return c


def _card_sized(shape, dpi: float) -> bool:
    h, w = sorted(shape[:2], reverse=True)
    return abs(h / dpi / CARD_INCHES[1] - 1) <= SIZE_TOL and abs(w / dpi / CARD_INCHES[0] - 1) <= SIZE_TOL


def _check_outline(img: np.ndarray, pts, dpi: Optional[float]) -> Optional[str]:
    """Why this outline is not plausibly the card edge, or None."""
    H, W = img.shape[:2]
    (_, _), (rw, rh), angle = cv2.minAreaRect(np.asarray(pts, dtype=np.float32).reshape(-1, 2))
    skew = abs(((angle + 45) % 90) - 45)
    if not _card_shaped(rw, rh):
        return f"outline aspect {min(rw, rh) / max(rw, rh, 1):.3f} is not a card ({CARD_ASPECT:.3f})"
    if skew > MAX_CROP_SKEW:
        return f"outline skew {skew:.1f} degrees"
    # minAreaRect sides are unordered: orientation from the axis-aligned extent
    bx, by, bw, bh = cv2.boundingRect(np.asarray(pts, dtype=np.float32).reshape(-1, 1, 2))
    if min(W, H) / max(W, H) < 0.9 and (bw > bh) != (W > H):
        return (f"{'landscape' if bw > bh else 'portrait'} outline in a {'landscape' if W > H else 'portrait'} "
                "scan (cards are fed in the scan's orientation)")
    share = _outside_background_share(img, pts)
    if share is not None and share < MIN_OUTSIDE_BACKGROUND:
        return (f"only {share:.0%} of the image outside the outline looks like scanner background "
                "(the outline is inner artwork or a border, not the card edge)")
    if dpi:
        exp_long, exp_short = CARD_INCHES[1] * dpi, CARD_INCHES[0] * dpi
        lo, hi = 1 - SIZE_TOL, 1 + SIZE_TOL
        if not (lo * exp_long <= max(rw, rh) <= hi * exp_long and lo * exp_short <= min(rw, rh) <= hi * exp_short):
            return f"outline {max(rw, rh) / dpi:.2f} in long side at {dpi:.0f} DPI (card is {CARD_INCHES[1]} in)"
    return None


def detect_card(img: np.ndarray, dpi=None) -> tuple[Optional[np.ndarray], str]:
    """Validated card outline (contour points) and how it was decided. Two detectors: the
    light-background contour finder, then colour distance to the background; the first
    outline that passes every plausibility check is used. None: keep the original image."""
    d, dpi_note = valid_dpi(dpi, img.shape)
    note = f" (scan DPI ignored: {dpi_note})" if dpi not in (None, "", 0) and d is None else ""
    if not has_background(img):  # already a card-only image (catalog photo, hardware crop)
        return None, "whole image (no background around the card)" + note
    if d and _card_sized(img.shape, d):
        return None, f"whole image (already card-sized at {d:g} DPI)"
    reasons = []
    _, pts = measure_geometry(img)
    if pts is not None and len(pts) == 4:
        why = _check_outline(img, pts, d)
        if not why:
            return np.asarray(pts, dtype=np.float32).reshape(-1, 2), "detected outline" + note
        reasons.append(why)
    else:
        reasons.append("no four-cornered card outline")
    # The colour detector needs the scan DPI: without the physical size check, the inside of a
    # hardware-cropped card with a uniform dark border looks like a card on a background.
    c = _background_region(img) if d else None
    if c is not None:
        why = _check_outline(img, c.reshape(-1, 2), d)
        if not why:
            return c.reshape(-1, 2).astype(np.float32), "detected outline (background colour)" + note
        reasons.append(why)
    return None, f"rejected: {reasons[0]}; original kept" + note


def crop_card_checked(img: np.ndarray, dpi=None, trim: float = 0.03) -> tuple[np.ndarray, str]:
    """
    Recognition crop: the card perspective-corrected from a validated outline, minus a thin
    border (trim) so scanner background does not dominate matching. Otherwise the original
    image (never an inner region: a dark-bordered back was once cropped to its own artwork).
    Customer-facing images use customer_crop(), which never trims or warps.
    """
    pts, how = detect_card(img, dpi)
    if pts is None:
        return _portrait(img), how
    quad = cv2.boxPoints(cv2.minAreaRect(pts)) if len(pts) != 4 else pts
    card = _portrait(four_point_transform(img, quad))
    h, w = card.shape[:2]
    m = int(min(h, w) * trim)
    return (card[m:h - m, m:w - m] if m and h > 4 * m and w > 4 * m else card), how


def crop_card(img: np.ndarray, dpi=None) -> np.ndarray:
    return crop_card_checked(img, dpi)[0]


def customer_crop(img: np.ndarray, dpi=None, margin_mm: float = MARGIN_MM) -> tuple[np.ndarray, dict]:
    """
    Condition and listing images: an axis-aligned crop of the original pixels containing the
    whole card (edges and corners) plus up to margin_mm of real scanner background on each
    side, clamped to the scan. No warp, rotation, trim, padding or retouching: nothing is
    reconstructed and no defect (or scanner streak) is hidden. When the card edge cannot be
    located reliably, the original image is returned unchanged.
    """
    pts, how = detect_card(img, dpi)
    H, W = img.shape[:2]
    info = {"how": how, "cropped": False, "margins_mm": None, "card_px": None, "card_box": [0, 0, 1, 1]}
    if pts is None:
        return img, info
    if valid_dpi(dpi, img.shape)[0] is None:
        # Without the physical size check an inner frame can pass for the card edge: customer
        # images stay the original scan.
        info["how"] = how + "; no valid scan DPI, so customer images are not cropped"
        return img, info
    d = valid_dpi(dpi, img.shape)[0]
    c = _background_region(img) if d else None     # full card extent incl. rounded corners
    use = c if c is not None and _check_outline(img, c.reshape(-1, 2), d) is None else pts.reshape(-1, 1, 2)
    x, y, w, h = cv2.boundingRect(use.astype(np.int32))
    d = d or max(w, h) / CARD_INCHES[1]            # px per inch from the card itself
    m = int(round(margin_mm / 25.4 * d))
    x0, y0, x1, y1 = max(0, x - m), max(0, y - m), min(W, x + w + m), min(H, y + h + m)
    per_mm = d / 25.4
    cw, ch = x1 - x0, y1 - y0
    info["card_box_in_original"] = [round(x / W, 4), round(y / H, 4), round((x + w) / W, 4), round((y + h) / H, 4)]
    info.update(cropped=True, card_px=[int(w), int(h)],
                card_box=[round((x - x0) / cw, 4), round((y - y0) / ch, 4),
                          round((x + w - x0) / cw, 4), round((y + h - y0) / ch, 4)],
                margins_mm={"left": round((x - x0) / per_mm, 1), "right": round((x1 - x - w) / per_mm, 1),
                            "top": round((y - y0) / per_mm, 1), "bottom": round((y1 - y - h) / per_mm, 1)})
    if min(info["margins_mm"].values()) < 3.0:
        info["how"] += f"; margin limited by the scan (target {margin_mm:g} mm)"
    return img[y0:y1, x0:x1], info


def features(path: Path, dpi=None) -> PageFeatures:
    img = _load_bgr(path)
    geo, _ = measure_geometry(img)
    card = crop_card(img, dpi)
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
