"""
Front/back pairing for scanned card images.

Every physical card is one scanner sheet with two sides. Pairing must never
silently shift: a missing or extra image may only affect the card(s) it belongs
to, and anything uncertain is quarantined for review instead of being guessed.

Modes, in order of preference:

1. manifest   - batch folder has manifest.json written by the scanner service
                (windows-scanner/batch_writer.py). Pages carry sheet number,
                side and sha256, so pairs are keyed by sheet, not by position.
2. filename   - files named <prefix>-<NNN>-front.<ext> / <prefix>-<NNN>-back.<ext>.
                Pairs are keyed by (prefix, NNN), not by sort order.
3. alternating_validated (opt-in only) - unlabelled or legacy output where every
                page is called "front". Pages are assumed to alternate
                front/back, and that assumption is checked against the fact
                that Pokemon card backs look nearly identical. Pairing stops at
                the first page that breaks the pattern; the rest is quarantined.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
MANIFEST_NAME = "manifest.json"
NAME_RE = re.compile(r"^(?P<prefix>.*?)[-_](?P<num>\d+)[-_](?P<side>front|back)$", re.IGNORECASE)

# Image checks
BLANK_STD_MAX = 4.0          # grayscale std-dev (0-255) at or below this = blank page
THUMB = 32                   # thumbnail edge used for back-likeness
BACK_DIST_MAX = 0.10         # mean abs diff (0-1) to the reference back to count as a back


@dataclass
class CardPair:
    key: str                      # stable per-batch key, e.g. "sheet-0007" or "card-007"
    order: int                    # scan order within the batch (0-based)
    front: Path
    back: Path
    method: str
    warnings: list[str] = field(default_factory=list)


@dataclass
class QuarantineItem:
    key: str
    files: list[Path]
    reason: str


@dataclass
class PairingResult:
    method: str
    pairs: list[CardPair] = field(default_factory=list)
    quarantined: list[QuarantineItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def all_files_accounted(self) -> set[Path]:
        out: set[Path] = set()
        for p in self.pairs:
            out.update([p.front, p.back])
        for q in self.quarantined:
            out.update(q.files)
        return out


# --------------------------------------------------------------------------
# helpers


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def list_images(folder: Path) -> list[Path]:
    return sorted(
        (p for p in folder.iterdir()
         if p.is_file() and p.suffix.lower() in IMAGE_EXTS and not p.name.startswith(".")),
        key=_natural_key,
    )


def _natural_key(p: Path):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", p.name)]


def check_image(path: Path) -> Optional[str]:
    """Return a problem description, or None if the image is usable."""
    try:
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            gray = np.asarray(im.convert("L").resize((128, 128)), dtype=np.float32)
    except Exception as e:  # truncated, not an image, unreadable
        return f"corrupt or unreadable image ({type(e).__name__})"
    if float(gray.std()) <= BLANK_STD_MAX:
        return "blank image"
    return None


def _thumb(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("L").resize((THUMB, THUMB)), dtype=np.float32) / 255.0


def _dupe_groups(paths: list[Path]) -> dict[Path, str]:
    """Map each path that has an identical twin to its hash."""
    by_hash: dict[str, list[Path]] = {}
    for p in paths:
        by_hash.setdefault(sha256_file(p), []).append(p)
    return {p: h for h, ps in by_hash.items() if len(ps) > 1 for p in ps}


# --------------------------------------------------------------------------
# entry point


def pair_folder(folder: Path, allow_alternating: bool = False,
                reference_back: Optional[Path] = None) -> PairingResult:
    folder = Path(folder)
    if (folder / MANIFEST_NAME).exists():
        return _pair_manifest(folder)
    return _pair_by_name(folder, allow_alternating, reference_back)


# --------------------------------------------------------------------------
# manifest mode


def _pair_manifest(folder: Path) -> PairingResult:
    res = PairingResult(method="manifest")
    try:
        manifest = json.loads((folder / MANIFEST_NAME).read_text())
        pages = manifest["pages"]
    except Exception as e:
        files = list_images(folder)
        res.quarantined.append(QuarantineItem("manifest", files, f"unreadable manifest ({type(e).__name__})"))
        return res

    if manifest.get("status") not in (None, "complete"):
        res.warnings.append(f"batch status is {manifest.get('status')!r}: {manifest.get('error') or 'scan did not finish'}")

    listed: set[Path] = set()
    sheets: dict[int, list[dict]] = {}
    for page in pages:
        path = folder / page["file"]
        listed.add(path)
        sheets.setdefault(int(page["sheet"]), []).append({**page, "path": path})

    existing = [p for p in listed if p.exists()]
    dupes = _dupe_groups(existing)

    for order, sheet in enumerate(sorted(sheets)):
        key = f"sheet-{sheet:04d}"
        entries = sheets[sheet]
        files = [e["path"] for e in entries]
        problems: list[str] = []
        sides = [e.get("side") for e in entries]
        if sorted(s for s in sides if s) != ["back", "front"] or len(entries) != 2:
            problems.append(f"expected one front and one back, got {sides}")
        for e in entries:
            p = e["path"]
            if not p.exists():
                problems.append(f"{p.name}: missing file")
                continue
            if e.get("sha256") and sha256_file(p) != e["sha256"]:
                problems.append(f"{p.name}: checksum mismatch (incomplete or altered transfer)")
                continue
            if p in dupes:
                problems.append(f"{p.name}: identical to another page (duplicate transfer or rescan)")
            issue = check_image(p)
            if issue:
                problems.append(f"{p.name}: {issue}")
        if problems:
            res.quarantined.append(QuarantineItem(key, [f for f in files if f.exists()], "; ".join(problems)))
            continue
        by_side = {e["side"]: e["path"] for e in entries}
        res.pairs.append(CardPair(key, order, by_side["front"], by_side["back"], "manifest"))

    unexpected = [p for p in list_images(folder) if p not in listed]
    if unexpected:
        res.quarantined.append(QuarantineItem("unlisted", unexpected, "image not listed in manifest"))
    return res


# --------------------------------------------------------------------------
# filename and alternating modes


def _pair_by_name(folder: Path, allow_alternating: bool,
                  reference_back: Optional[Path]) -> PairingResult:
    files = list_images(folder)
    named: dict[tuple[str, int], dict[str, list[Path]]] = {}
    unnamed: list[Path] = []
    for p in files:
        m = NAME_RE.match(p.stem)
        if m:
            k = (m.group("prefix"), int(m.group("num")))
            named.setdefault(k, {}).setdefault(m.group("side").lower(), []).append(p)
        else:
            unnamed.append(p)

    has_back = any("back" in v for v in named.values())
    if named and not has_back:
        # Legacy scan_server output: every page labelled front. Sides unknown.
        unnamed = sorted([p for v in named.values() for ps in v.values() for p in ps], key=_natural_key) + unnamed
        named = {}

    res = PairingResult(method="filename" if named else ("alternating_validated" if allow_alternating else "none"))
    dupes = _dupe_groups(files)

    for order, k in enumerate(sorted(named)):
        prefix, num = k
        key = f"{prefix}-{num:03d}" if prefix else f"card-{num:03d}"
        sides = named[k]
        group = [p for ps in sides.values() for p in ps]
        problems = []
        if len(sides.get("front", [])) != 1 or len(sides.get("back", [])) != 1:
            problems.append(f"expected one front and one back, got "
                            f"{len(sides.get('front', []))} front / {len(sides.get('back', []))} back")
        for p in group:
            if p in dupes:
                problems.append(f"{p.name}: identical to another image")
            issue = check_image(p)
            if issue:
                problems.append(f"{p.name}: {issue}")
        if problems:
            res.quarantined.append(QuarantineItem(key, group, "; ".join(problems)))
        else:
            res.pairs.append(CardPair(key, order, sides["front"][0], sides["back"][0], "filename"))

    if unnamed:
        if allow_alternating:
            _pair_alternating(unnamed, res, dupes, reference_back, start_order=len(res.pairs) + len(res.quarantined))
        else:
            res.quarantined.append(QuarantineItem(
                "unlabelled", unnamed,
                "front/back side unknown (no manifest, no -front/-back names); "
                "re-import with alternating pairing to attempt validated pairing"))
    return res


def _pair_alternating(files: list[Path], res: PairingResult, dupes: dict[Path, str],
                      reference_back: Optional[Path], start_order: int) -> None:
    """Pair (0,1), (2,3)... but only while every page matches front/back expectations."""
    bad: dict[int, str] = {}
    for i, p in enumerate(files):
        issue = check_image(p) or ("identical to another image" if p in dupes else None)
        if issue:
            bad[i] = issue

    thumbs = {i: _thumb(p) for i, p in enumerate(files) if i not in bad}
    if reference_back is not None:
        ref = _thumb(reference_back)
    else:
        # Backs are near-identical while fronts all differ, so the densest
        # cluster of look-alike images is the back. Position is not used, so a
        # shifted sequence cannot poison the reference.
        idx = list(thumbs)
        if len(idx) < 4:
            res.quarantined.append(QuarantineItem("alternating", files, "too few images to validate alternating pairing"))
            return
        stack = np.stack([thumbs[i] for i in idx])
        dist = np.abs(stack[:, None] - stack[None, :]).mean(axis=(2, 3))
        neighbours = (dist <= BACK_DIST_MAX).sum(axis=1)
        centre = int(np.argmax(neighbours))
        members = dist[centre] <= BACK_DIST_MAX
        if members.sum() < 2:
            res.quarantined.append(QuarantineItem("alternating", files, "no consistent card-back appearance found"))
            return
        ref = np.median(stack[members], axis=0)

    def is_back(i: int) -> bool:
        return float(np.abs(thumbs[i] - ref).mean()) <= BACK_DIST_MAX

    stop_at: Optional[int] = None
    reason = ""
    for i in range(len(files)):
        expect_back = i % 2 == 1
        if i in bad:
            stop_at, reason = i, f"{files[i].name}: {bad[i]}"
            break
        if is_back(i) != expect_back:
            stop_at = i
            reason = (f"{files[i].name}: expected a {'back' if expect_back else 'front'} "
                      f"but it looks like a {'back' if is_back(i) else 'front'} (sequence shifted)")
            break
    if stop_at is None and len(files) % 2 == 1:
        stop_at, reason = len(files) - 1, f"{files[-1].name}: front without a back (odd image count)"

    n_ok = (stop_at if stop_at is not None else len(files)) // 2
    for j in range(n_ok):
        f, b = files[2 * j], files[2 * j + 1]
        res.pairs.append(CardPair(f"alt-{j + 1:04d}", start_order + j, f, b, "alternating_validated",
                                  ["pairing inferred from order and back appearance; confirm at review"]))
    if stop_at is not None:
        rest = files[2 * n_ok:]
        res.quarantined.append(QuarantineItem(f"alt-from-{n_ok + 1:04d}", rest,
                                              f"pairing stopped: {reason}; {len(rest)} image(s) need review"))
