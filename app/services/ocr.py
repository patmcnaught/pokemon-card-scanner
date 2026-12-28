"""
Local OCR with Apple's Vision framework (macOS, no model download).

Measured on Sol: about 0.06 s per card image after a one-time warm-up of about
20 s per process. Returns text lines with confidence and a bounding box in
normalized coordinates with the origin at the TOP-left (converted from
Vision's bottom-left).
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from pathlib import Path

_lock = threading.Lock()   # Vision requests are created per call; keep calls serial


@dataclass
class OcrLine:
    text: str
    confidence: float
    x: float
    y: float        # top of the box, 0 = top of image
    w: float
    h: float


def available() -> bool:
    try:
        import Vision  # noqa: F401
        return True
    except Exception:
        return False


def read_lines(image_path: Path, languages: tuple[str, ...] = ("en-US",)) -> list[OcrLine]:
    """English by default. Japanese needs ("ja-JP", "en-US"): with English first,
    Vision returns Japanese text as Latin/Cyrillic look-alikes."""
    import Vision
    from Foundation import NSURL

    with _lock:
        req = Vision.VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        req.setUsesLanguageCorrection_(False)
        req.setRecognitionLanguages_(list(languages))
        if hasattr(req, "setAutomaticallyDetectsLanguage_"):
            req.setAutomaticallyDetectsLanguage_(False)
        handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(
            NSURL.fileURLWithPath_(str(image_path)), None)
        ok, err = handler.performRequests_error_([req], None)
        if not ok:
            raise RuntimeError(f"Vision OCR failed: {err}")
        out = []
        for r in req.results() or []:
            cand = r.topCandidates_(1)[0]
            bb = r.boundingBox()
            top = 1.0 - (bb.origin.y + bb.size.height)
            out.append(OcrLine(str(cand.string()), float(cand.confidence()),
                               float(bb.origin.x), float(top), float(bb.size.width), float(bb.size.height)))
    return out


_CJK = re.compile(r"[぀-ヿ一-鿿]")


def has_japanese(lines: list[OcrLine]) -> bool:
    text = "".join(l.text for l in lines)
    return len(_CJK.findall(text)) >= 3
