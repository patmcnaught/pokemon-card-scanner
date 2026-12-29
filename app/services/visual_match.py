"""
Visual comparison of a scanned card with catalog reference images.

Engines (no model downloads):
- "featureprint": Apple Vision VNGenerateImageFeaturePrintRequest (built into
  macOS, runs on the Neural Engine/GPU). Global image embedding; L2 distance.
- "sift": OpenCV SIFT keypoints on the normalized card, Lowe ratio test and
  RANSAC homography; score = geometric inliers (robust to scale, rotation,
  print differences in the text box).
- "phash": 64-bit DCT perceptual hash of the card; Hamming distance.

References: TCGplayer product images (400 px) fetched only for the candidates
of a card and cached in data/catalog_images/ (never committed). A visual match
supports a candidate; it never establishes a printing on its own (identical
artwork appears in several sets and printings).
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import cv2
import httpx
import numpy as np

DATA = Path(os.getenv("DATA_DIR", str(Path(__file__).resolve().parents[2] / "data")))
REF_DIR = Path(os.getenv("CATALOG_IMAGES_DIR", str(DATA / "catalog_images")))
NORM_W, NORM_H = 420, 588
UA = {"User-Agent": "pokemon-card-scanner/0.3 (personal inventory tool)"}
_vision_lock = threading.Lock()
_sift = None


# ------------------------------------------------------------------ references

def reference_path(product, client: Optional[httpx.Client] = None, offline: bool = False) -> Optional[Path]:
    if not product.image_url:
        return None
    p = REF_DIR / f"{product.product_id}_400w.jpg"
    if p.exists():
        return p
    if offline:
        return None
    url = product.image_url.replace("_200w", "_400w")
    try:
        c = client or httpx.Client(headers=UA, timeout=20)
        r = c.get(url)
        if r.status_code != 200 or len(r.content) < 2000:
            return None
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".part")
        tmp.write_bytes(r.content)
        tmp.replace(p)
        return p
    except httpx.HTTPError:
        return None


# ------------------------------------------------------------------ normalisation

def normalized_card(path: Path) -> Optional[np.ndarray]:
    """Card cropped, deskewed and resized to a fixed portrait size (recognition derivative)."""
    from app.services.card_visual import crop_card
    img = cv2.imread(str(path))
    if img is None:
        return None
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    ys, xs = np.where(g < 236)          # catalog images: trim white padding
    if len(xs) > 100 and (ys.min() > 2 or xs.min() > 2):
        img = img[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    card = crop_card(img)
    return cv2.resize(card, (NORM_W, NORM_H), interpolation=cv2.INTER_AREA)


# ------------------------------------------------------------------ engines

def featureprint(img: np.ndarray) -> Optional[np.ndarray]:
    try:
        import Vision
        from Foundation import NSData
    except Exception:
        return None
    ok, buf = cv2.imencode(".png", img)
    data = NSData.dataWithBytes_length_(buf.tobytes(), len(buf))
    with _vision_lock:
        req = Vision.VNGenerateImageFeaturePrintRequest.alloc().init()
        handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, None)
        ok, err = handler.performRequests_error_([req], None)
        if not ok or not req.results():
            return None
        obs = req.results()[0]
        raw = bytes(obs.data())
        dtype = np.float32 if obs.elementType() == 1 else np.float64
        return np.frombuffer(raw, dtype=dtype).astype(np.float32)


def sift_features(img: np.ndarray):
    global _sift
    if _sift is None:
        _sift = cv2.SIFT_create(nfeatures=800)
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    g = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(g)
    return _sift.detectAndCompute(g, None)


def sift_inliers(fa, fb) -> int:
    (ka, da), (kb, db) = fa, fb
    if da is None or db is None or len(ka) < 8 or len(kb) < 8:
        return 0
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    good = []
    for pair in matcher.knnMatch(da, db, k=2):
        if len(pair) == 2 and pair[0].distance < 0.75 * pair[1].distance:
            good.append(pair[0])
    if len(good) < 8:
        return len(good) // 2
    src = np.float32([ka[m.queryIdx].pt for m in good])
    dst = np.float32([kb[m.trainIdx].pt for m in good])
    H, mask = cv2.findHomography(src, dst, cv2.RANSAC, 6.0)
    return int(mask.sum()) if mask is not None else 0


def phash(img: np.ndarray) -> int:
    g = cv2.cvtColor(cv2.resize(img, (32, 32), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY).astype(np.float32)
    d = cv2.dct(g)[:8, :8]
    bits = (d > np.median(d)).flatten()
    return int("".join("1" if b else "0" for b in bits), 2)


@dataclass
class VisualScore:
    product_id: int
    featureprint: Optional[float] = None   # L2 distance, lower = more similar
    sift: Optional[int] = None             # inliers, higher = more similar
    phash: Optional[int] = None            # Hamming distance, lower = more similar


class VisualMatcher:
    def __init__(self, engines=("featureprint", "sift"), offline: bool = False, extra_refs=None):
        """extra_refs: optional callable product_id -> list of confirmed scan paths (same product only)."""
        self.engines = set(engines)
        self.extra_refs = extra_refs
        self.offline = offline
        self.client = httpx.Client(headers=UA, timeout=20)
        self._cache: dict[str, dict] = {}

    def _feats(self, key: str, img: np.ndarray) -> dict:
        if key in self._cache:
            return self._cache[key]
        f = {}
        if "featureprint" in self.engines:
            f["featureprint"] = featureprint(img)
        if "sift" in self.engines:
            f["sift"] = sift_features(img)
        if "phash" in self.engines:
            f["phash"] = phash(img)
        if not key.startswith("query:"):
            self._cache[key] = f
        return f

    def score(self, query_path: Path, products: list) -> list[VisualScore]:
        q = normalized_card(Path(query_path))
        if q is None:
            return []
        qf = self._feats(f"query:{query_path}", q)
        out = []
        for p in products:
            refs = []
            ref = reference_path(p, self.client, self.offline)
            if ref:
                refs.append((f"ref:{p.product_id}", ref))
            for i, extra in enumerate(self.extra_refs(p.product_id) if self.extra_refs else []):
                refs.append((f"confirmed:{p.product_id}:{extra}", Path(extra)))
            s = VisualScore(p.product_id)
            for key, path in refs:
                r = normalized_card(path)
                if r is None:
                    continue
                rf = self._feats(key, r)
                if qf.get("featureprint") is not None and rf.get("featureprint") is not None:
                    d = round(float(np.linalg.norm(qf["featureprint"] - rf["featureprint"])), 4)
                    s.featureprint = d if s.featureprint is None else min(s.featureprint, d)
                if "sift" in qf:
                    n = sift_inliers(qf["sift"], rf["sift"])
                    s.sift = n if s.sift is None else max(s.sift, n)
                if "phash" in qf:
                    h = bin(qf["phash"] ^ rf["phash"]).count("1")
                    s.phash = h if s.phash is None else min(s.phash, h)
            out.append(s)
        return out
