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


def crop_card(img: np.ndarray) -> np.ndarray:
    if not has_background(img):  # already a card-only image (e.g. a catalog photo)
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE) if img.shape[1] > img.shape[0] else img
    _, pts = measure_geometry(img)
    if pts is not None and len(pts) == 4:
        card = four_point_transform(img, pts)
    else:
        card = img
    if card.shape[1] > card.shape[0]:  # landscape -> portrait
        card = cv2.rotate(card, cv2.ROTATE_90_CLOCKWISE)
    # Drop a thin border so a few pixels of scanner background do not dominate.
    h, w = card.shape[:2]
    m = int(min(h, w) * 0.03)
    return card[m:h - m, m:w - m] if h > 4 * m and w > 4 * m else card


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
    return PageFeatures(gray, hist.astype(np.float32), geo)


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
        if self.path and self.path.exists():
            data = np.load(self.path, allow_pickle=False)
            for i, label in enumerate(data["labels"]):
                self.signatures.append(BackSignature(str(label), data["thumbs"][i], data["hists"][i]))
        if templates_dir and Path(templates_dir).exists():
            for p in sorted(Path(templates_dir).glob("*.jp*g")) + sorted(Path(templates_dir).glob("*.png")):
                f = features(p)
                self.signatures.append(BackSignature(f"template:{p.stem}", f.thumb, f.hist))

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
    return BackLibrary(data / "back_library.npz", data / "back_templates")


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
    for i, f in enumerate(feats):
        if f is None:
            out.append(PageVisual("uncertain", None, None, None, "unreadable"))
            continue
        if not refs:
            out.append(PageVisual("uncertain", None, None, f.geometry, note or "no back reference"))
            continue
        best = min(((distance(f.thumb, f.hist, r.thumb, r.hist), r.label) for r in refs), key=lambda t: t[0])
        d, label = best
        cls = "back" if d <= T_BACK else "front" if d >= T_FRONT else "uncertain"
        out.append(PageVisual(cls, round(d, 4), label, f.geometry))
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
