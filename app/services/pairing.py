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
import os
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
    order: int                    # physical order within the batch (0-based)
    front: Path
    back: Path
    method: str
    warnings: list[str] = field(default_factory=list)
    status: str = "paired"        # paired | uncertain (needs a human check before approval)
    provisional_location: bool = False


@dataclass
class QuarantineItem:
    key: str
    files: list[Path]
    reason: str
    order: Optional[int] = None   # physical sheet order, when the item is one known sheet


@dataclass
class SheetSlot:
    """One physical sheet in feed order, whether or not it could be paired."""
    order: int
    key: str
    status: str                   # paired | quarantined | missing (driver skipped the number)
    provisional_location: bool = False


@dataclass
class PairingResult:
    method: str
    pairs: list[CardPair] = field(default_factory=list)
    quarantined: list[QuarantineItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    sheets: list[SheetSlot] = field(default_factory=list)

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
                reference_back: Optional[Path] = None, library=None,
                geometry_mode: Optional[str] = None, after_anomaly: Optional[str] = None,
                learn: bool = False, first_side: Optional[str] = None) -> PairingResult:
    """
    first_side: which card face the scanner delivers first in duplex order when
    cards are loaded the documented way ("front" or "back"). Set it from the
    physical acceptance test (DUPLEX_FIRST_SIDE). "auto" uses the batch
    majority, which cannot rule out a lost first page, so every pair in a
    batch with an odd page count is downgraded to uncertain.
    """
    folder = Path(folder)
    if (folder / MANIFEST_NAME).exists():
        # Default "front": with the documented loading orientation the fi-7160 delivers the
        # front first (physically verified by Codex, 2026-12-29). "auto" infers it per batch.
        return _pair_manifest(folder, library, geometry_mode, after_anomaly, learn,
                              first_side or os.getenv("DUPLEX_FIRST_SIDE", "front"))
    return _pair_by_name(folder, allow_alternating, reference_back)


# --------------------------------------------------------------------------
# manifest mode


def _pair_manifest(folder: Path, library, geometry_mode, after_anomaly, learn, first_side) -> PairingResult:
    from app.services import card_visual as cv

    geometry_mode = geometry_mode or os.getenv("PAIRING_GEOMETRY", "off")
    after_anomaly = after_anomaly or os.getenv("PAIRING_AFTER_ANOMALY", "quarantine")
    res = PairingResult(method="manifest")
    try:
        manifest = json.loads((folder / MANIFEST_NAME).read_text())
        pages = manifest["pages"]
    except Exception as e:
        res.quarantined.append(QuarantineItem("manifest", list_images(folder), f"unreadable manifest ({type(e).__name__})"))
        return res

    if manifest.get("status") not in (None, "complete"):
        res.warnings.append(f"batch status is {manifest.get('status')!r}: {manifest.get('error') or 'scan did not finish'}")

    # ---- per-page checks
    for page in pages:
        page["path"] = folder / page["file"]
        # v1 manifests labelled sides front/back by acquisition order
        page.setdefault("sheet_source", "duplex_order" if manifest.get("duplex", True) else "simplex")
    listed = {p["path"] for p in pages}
    dupes = _dupe_groups([p for p in listed if p.exists()])
    for page in pages:
        path = page["path"]
        if not path.exists():
            page["problem"], page["transfer_only"] = "missing file", True
        elif page.get("sha256") and sha256_file(path) != page["sha256"]:
            page["problem"], page["transfer_only"] = "checksum mismatch (incomplete or altered transfer)", True
        elif path in dupes:
            page["problem"] = "identical to another page (duplicate delivery or rescan)"
        else:
            page["problem"] = check_image(path)

    # ---- visual front/back classification of every readable page
    library = library if library is not None else cv.default_library()
    feats = []
    for page in pages:
        try:
            feats.append(None if page["problem"] else cv.features(page["path"], manifest.get("dpi")))
        except Exception:
            page["problem"] = "card could not be analysed"
            feats.append(None)
    visuals = cv.classify_pages(feats, library)
    for page, vis in zip(pages, visuals):
        page["visual"] = vis

    by_driver = all(p.get("sheet_source") == "driver_document" for p in pages) and bool(pages)
    # Driver page-side metadata (TWEI_PAGESIDE): each sheet must be one top and one bottom page
    # in consecutive order. With a known loading orientation it says which page is the front.
    side_meta = bool((manifest.get("driver_metadata") or {}).get("page_side")) and bool(pages) and \
        all(p.get("sheet_side") in ("top", "bottom") for p in pages)
    sheets: dict[int, list[dict]] = {}
    for page in pages:
        sheets.setdefault(int(page["sheet"]), []).append(page)
    order_keys = sorted(sheets)
    if by_driver:
        res.method = "manifest:driver_document"
        full = list(range(order_keys[0], order_keys[-1] + 1)) if order_keys else []
        missing = [n for n in full if n not in sheets]
        if missing:
            res.warnings.append(f"driver sheet numbers missing: {missing} (sheets fed but not delivered)")
        order_keys = full
    else:
        res.method = "manifest:duplex_order" if manifest.get("duplex", True) else "manifest:simplex"

    expected = manifest.get("expected_sheets")
    count_mismatch = expected is not None and int(expected) != len(order_keys)
    if count_mismatch:
        res.warnings.append(f"expected {expected} sheets, scanner delivered {len(order_keys)}: "
                            "storage locations are provisional until the stack is recounted")

    # Duplex-order only: a lost page leaves an odd page count, and flips the
    # front/back order of every later sheet. Cards must be loaded the same way up.
    odd_pages = False
    majority = None
    if not by_driver and manifest.get("duplex", True):
        if first_side in ("front", "back"):
            majority = f"{first_side}_first"
        else:
            orient = [_orientation(sheets[n]) for n in order_keys if sheets.get(n)]
            orient = [o for o in orient if o]
            if orient:
                majority = max(set(orient), key=orient.count)
        if len(pages) % 2 == 1:
            res.warnings.append(f"odd number of pages ({len(pages)}): a page was lost before the manifest")
            if first_side not in ("front", "back"):
                # Without a known loading orientation a lost first page is indistinguishable
                # from a lost last page, so no pair in this batch can be trusted as certain.
                odd_pages = True
                res.warnings.append("loading orientation not configured (DUPLEX_FIRST_SIDE): every pair "
                                    "is uncertain and storage locations are provisional; rescan recommended")
    count_mismatch = count_mismatch or odd_pages

    anomaly_at: Optional[int] = None
    anomaly_reason = ""
    clean_backs = []

    for order, n in enumerate(order_keys):
        key = f"sheet-{n:04d}"
        entries = sheets.get(n, [])
        if not entries:
            res.sheets.append(SheetSlot(order, key, "missing", True))
            continue
        files = [e["path"] for e in entries if e["path"].exists()]
        provisional = count_mismatch or anomaly_at is not None

        if anomaly_at is not None and after_anomaly != "resync":
            res.quarantined.append(QuarantineItem(key, files, f"after sequence anomaly at sheet {anomaly_at}: "
                                                  f"{anomaly_reason}; pairing from here cannot be trusted", order))
            res.sheets.append(SheetSlot(order, key, "quarantined", True))
            continue

        problems, cascade = _sheet_problems(entries, by_driver, geometry_mode, cv, side_meta, first_side)
        if not problems and majority and _orientation(entries) != majority:
            problems, cascade = ["front/back order reversed relative to the rest of the batch "
                                 "(card loaded the other way up, or a page was lost before this sheet)"], True
        if problems:
            res.quarantined.append(QuarantineItem(key, files, "; ".join(problems), order))
            res.sheets.append(SheetSlot(order, key, "quarantined", provisional))
            if cascade and not by_driver and anomaly_at is None:
                anomaly_at, anomaly_reason = n, "; ".join(problems)
            continue

        front, back, note = _faces(entries)
        status = "uncertain" if (anomaly_at is not None or count_mismatch) else "paired"
        warns = [note] if note else []
        if anomaly_at is not None:
            warns.append(f"re-synchronised after anomaly at sheet {anomaly_at}; confirm pairing at review")
        res.pairs.append(CardPair(key, order, front["path"], back["path"], res.method, warns, status, provisional))
        res.sheets.append(SheetSlot(order, key, "paired", provisional))
        clean_backs.append(feats[pages.index(back)])

    unexpected = [p for p in list_images(folder) if p not in listed]
    if unexpected:
        res.quarantined.append(QuarantineItem("unlisted", unexpected, "image not listed in manifest"))

    if learn and anomaly_at is None and not count_mismatch and len(clean_backs) >= 10:
        library.learn(f"learned:{manifest.get('batch_id', folder.name)}", [f for f in clean_backs if f is not None])
    return res


def _sheet_problems(entries: list[dict], by_driver: bool, geometry_mode: str, cv, side_meta: bool = False,
                    first_side: Optional[str] = None) -> tuple[list[str], bool]:
    """Problems for one sheet, and whether they could mean the page sequence shifted."""
    problems, cascade = [], False
    for e in entries:
        if e["problem"]:
            problems.append(f"{e['path'].name}: {e['problem']}")
            # A page lost only in transfer was acquired as recorded: the sequence is intact.
            cascade = cascade or not e.get("transfer_only")
    if len(entries) != 2:
        problems.append(f"{len(entries)} page(s) on this sheet, expected 2")
        cascade = True
    if problems:
        return problems, cascade
    if side_meta:
        a, b = sorted(entries, key=lambda e: e["seq"])
        if {a["sheet_side"], b["sheet_side"]} != {"top", "bottom"} or int(b["seq"]) != int(a["seq"]) + 1:
            return ["driver side metadata does not show one top and one bottom page in sequence"], True
    classes = sorted(e["visual"].cls for e in entries)
    if classes == ["back", "front"]:
        pass
    elif by_driver and classes in (["back", "uncertain"], ["front", "uncertain"]):
        pass  # sheet grouping is trusted; the confident page decides the faces
    elif side_meta and first_side in ("front", "back") and classes in (["back", "uncertain"], ["front", "uncertain"]):
        # Sequence, page side and loading orientation agree on the faces; the confident page
        # must be on the side where its face is expected, otherwise it is an anomaly.
        front_side = "top" if first_side == "front" else "bottom"
        sure = next(e for e in entries if e["visual"].cls != "uncertain")
        expected = "front" if sure["sheet_side"] == front_side else "back"
        if sure["visual"].cls != expected:
            problems.append(f"{sure['path'].name} looks like a {sure['visual'].cls} but the scanner delivered it "
                            f"on the {sure['sheet_side']} side, where the {expected} is expected")
            cascade = True
    else:
        names = {"front": "front", "back": "back", "uncertain": "unclassified page"}
        problems.append(f"sheet has {names[classes[0]]} + {names[classes[1]]}, expected one front and one back")
        cascade = True
    if not problems and geometry_mode != "off":
        a, b = entries
        f, bk = (a, b) if a["visual"].cls != "back" else (b, a)
        ok = cv.geometry_consistent(f["visual"].geometry, bk["visual"].geometry, geometry_mode)
        if ok is False:
            problems.append("front and back skew/position do not match one sheet")
            cascade = True
    return problems, cascade


def _orientation(entries: list[dict]) -> Optional[str]:
    """front_first / back_first for a clean two-page sheet, else None."""
    if len(entries) != 2 or any(e.get("problem") for e in entries):
        return None
    a, b = sorted(entries, key=lambda e: e["seq"])
    cls = (a["visual"].cls, b["visual"].cls)
    return {("front", "back"): "front_first", ("back", "front"): "back_first"}.get(cls)


def _faces(entries: list[dict]) -> tuple[dict, dict, str]:
    a, b = entries
    if a["visual"].cls == "back" or b["visual"].cls == "front":
        a, b = b, a
    note = ""
    if "uncertain" in (a["visual"].cls, b["visual"].cls):
        note = "one side could not be classified; faces decided from the other side"
    return a, b, note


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
