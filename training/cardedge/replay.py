"""
Real-scan replay of CardEdge against centering-v2 (M12 brief section 12). Private inputs and
outputs only; nothing is trained on these scans and no result is treated as truth.

  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.replay copy --sets dev-141349,dev-165012 --out ~/pcs-private/cardedge/replay
  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.replay run --replay ~/pcs-private/cardedge/replay --onnx M.onnx --temperature T
  PYTHONPATH=. training/.venv/bin/python -m training.cardedge.replay report --replay ~/pcs-private/cardedge/replay --pair dev-141349:dev-165012

copy: the scans (and catalog images) of each set are copied into the replay folder and checked
against the SHA-256 recorded in the set file; later steps read only the copies.
run: per side centering-v2 (as centering_bench runs it, with the catalog print layout), CardEdge
network (B), refined (C) and combined (D).
report: coverage per axis group, cross-scan repeatability (same card, two scans), agreement
between CardEdge and v2, axes only CardEdge measured (need human verification), and a private
contact sheet (priority: modern silver borders, copyright text, full art, blue backs).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

SETS_DIR = Path("~/pcs-private/m10-centering/sets").expanduser()
GROUPS = ("front left_right", "front top_bottom", "back left_right", "back top_bottom")


def sha256(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    return h.hexdigest()


def copy(sets: list[str], out: Path) -> None:
    for name in sets:
        s = json.loads((SETS_DIR / f"{name}.json").read_text())
        d = out / name
        (d / "scans").mkdir(parents=True, exist_ok=True)
        cards = []
        for c in s["cards"]:
            c2 = dict(c)
            for side in ("front", "back"):
                dst = d / "scans" / Path(c[side]).name
                if not dst.exists():
                    shutil.copy2(c[side], dst)
                if sha256(dst) != c[f"{side}_sha"]:
                    raise SystemExit(f"checksum mismatch for {dst}")
                c2[side] = str(dst)
            if c.get("catalog_image") and Path(c["catalog_image"]).exists():
                dst = d / "scans" / ("catalog-" + Path(c["catalog_image"]).name)
                if not dst.exists():
                    shutil.copy2(c["catalog_image"], dst)
                c2["catalog_image"] = str(dst)
            cards.append(c2)
        (d / "set.json").write_text(json.dumps({**s, "cards": cards, "copied_from": str(SETS_DIR / f'{name}.json')}, indent=1))
        print(f"{name}: {len(cards)} cards copied and verified")


_NET = {}


def _side(args) -> dict:
    import cv2
    cv2.setNumThreads(1)
    from app.services import centering as C
    from app.services.cardedge import geom, lines as LN, strips as S
    from training.cardedge import sample
    from training.cardedge.evaluate import _combine, _net
    card, side, dpi, onnx, T = args
    Tb, Tc = T if isinstance(T, (tuple, list)) else (T, T)
    img = cv2.imread(card[side])
    pl = None
    if card.get("catalog_image"):
        from app.services import print_layout
        pl = print_layout.classify_image(card["catalog_image"])
    v2 = C.measure(img, dpi, side, card.get("layout") or "standard", pl)
    out = {"id": card["id"], "name": card["name"], "set": card.get("set"), "side": side, "print_layout": (pl or {}).get("layout"),
           "v2": v2, "methods": {}}
    meth = {"A_v2": {}, "B_net": {}, "C_refined": {}, "D_combined": {}}
    for ax in geom.AXES:
        a = (v2.get("axes") or {}).get(ax, {})
        meth["A_v2"][ax] = ({"status": "measured", "first_pct": a["first_pct"], "unc": a["uncertainty_pts"]}
                            if a.get("status") == "measured" else {"status": "abstained", "why": a.get("why") or v2.get("why")})
    g, frames = sample.geometry(img)
    out["geometry"] = g["status"]
    if frames is None:
        for t in ("B_net", "C_refined"):
            for ax in geom.AXES:
                meth[t][ax] = {"status": "abstained", "why": f"geometry: {g.get('why')}"}
    else:
        x, _ = S.extract(img, frames)
        net = _net(onnx)
        net.setInput(x.astype(np.float32))
        o, n_, v = net.forward(["outer", "inner", "vis"])
        outs = {"outer": np.asarray(o), "inner": np.asarray(n_), "vis": np.asarray(v)}
        el = LN.edge_lines(outs, frames)
        rf = LN.refine(img, frames, el)
        lines_out = {}
        for t, e, tt in (("B_net", el, Tb), ("C_refined", rf, Tc)):
            m = LN.measure(e, frames, g["ppm"], tt, strips=x)
            for ax in geom.AXES:
                p = m["axes"][ax]
                meth[t][ax] = ({"status": "measured", "first_pct": p["first_pct"], "unc": p["uncertainty_pts"],
                                "worst": p["worst_local_pct"], "worst_unc": p["worst_uncertainty_pts"]}
                               if p["status"] == "measured" else {"status": "abstained", "why": p.get("why")})
            lines_out[t] = {k: {s: (None if ln is None else [list(map(float, ln[0])), list(map(float, ln[1]))])
                                for s, ln in m["lines_scan"][k].items()} for k in ("outer", "inner")}
            if m.get("tilt"):
                out.setdefault("tilt", {})[t] = m["tilt"].get("print_deg")
        out["lines"] = lines_out
        out["refine"] = {s: rf[s].get("refine") for s in geom.SIDES}
        out["inner_why"] = {s: el[s].get("why") for s in geom.SIDES}
    for ax in geom.AXES:
        meth["D_combined"][ax] = _combine(meth["A_v2"][ax], meth["C_refined"][ax])
    out["methods"] = meth
    return out


def run(replay: Path, onnx: str, T: float, workers: int) -> None:
    for d in sorted(p for p in replay.iterdir() if (p / "set.json").exists()):
        s = json.loads((d / "set.json").read_text())
        args = [(c, side, s.get("dpi", 600), onnx, T) for c in s["cards"] for side in ("front", "back")]
        with ProcessPoolExecutor(workers) as ex:
            rows = list(ex.map(_side, args))
        with open(d / "results.jsonl", "w") as f:
            for r in rows:
                f.write(json.dumps(r, default=float) + "\n")
        print(f"{d.name}: {len(rows)} sides")


def _load(replay: Path, name: str) -> list[dict]:
    return [json.loads(l) for l in open(replay / name / "results.jsonl")]


def report(replay: Path, pairs: list[tuple[str, str]], out_md: Path) -> dict:
    res = {"coverage": {}, "repeatability": {}, "agreement": {}, "cardedge_only": [], "v2_only": []}
    names = sorted({n for p in pairs for n in p} | {p.name for p in replay.iterdir() if (p / "results.jsonl").exists()})
    for name in names:
        rows = _load(replay, name)
        cov = {}
        for m in ("A_v2", "B_net", "C_refined", "D_combined"):
            c = {}
            for g in GROUPS:
                side, ax = g.split()
                rs = [r for r in rows if r["side"] == side]
                c[g] = f"{sum(r['methods'][m][ax]['status'] == 'measured' for r in rs)}/{len(rs)}"
            c["total"] = f"{sum(r['methods'][m][ax]['status'] == 'measured' for r in rows for ax in ('left_right', 'top_bottom'))}/{2 * len(rows)}"
            cov[m] = c
        res["coverage"][name] = cov
        agree = []
        for r in rows:
            for ax in ("left_right", "top_bottom"):
                a, c = r["methods"]["A_v2"][ax], r["methods"]["C_refined"][ax]
                if a["status"] == "measured" and c["status"] == "measured":
                    d = c["first_pct"] - a["first_pct"]
                    agree.append({"id": r["id"], "name": r["name"], "side": r["side"], "axis": ax, "diff": d,
                                  "within": abs(d) <= math.hypot(a["unc"], c["unc"])})
                elif c["status"] == "measured":
                    res["cardedge_only"].append({"set": name, "id": r["id"], "name": r["name"], "side": r["side"], "axis": ax,
                                                 "first_pct": c["first_pct"], "unc": c["unc"], "v2_why": a.get("why")})
                elif a["status"] == "measured":
                    res["v2_only"].append({"set": name, "id": r["id"], "name": r["name"], "side": r["side"], "axis": ax,
                                           "v2": a["first_pct"], "cardedge_why": c.get("why")})
        dd = np.abs([x["diff"] for x in agree]) if agree else np.array([0.0])
        res["agreement"][name] = {"both_measured": len(agree), "within_combined_uncertainty": sum(x["within"] for x in agree),
                                  "mean_abs_diff": float(dd.mean()), "p95_abs_diff": float(np.percentile(dd, 95)),
                                  "max_abs_diff": float(dd.max()),
                                  "largest": sorted(agree, key=lambda x: -abs(x["diff"]))[:8]}
    for a, b in pairs:
        ra = {(r["id"].split("-")[-1], r["side"]): r for r in _load(replay, a)}
        rb = {(r["id"].split("-")[-1], r["side"]): r for r in _load(replay, b)}
        rep = {}
        for m in ("A_v2", "B_net", "C_refined", "D_combined"):
            diffs = []
            for k in ra:
                if k not in rb:
                    continue
                for ax in ("left_right", "top_bottom"):
                    x, y = ra[k]["methods"][m][ax], rb[k]["methods"][m][ax]
                    if x["status"] == "measured" and y["status"] == "measured":
                        d = x["first_pct"] - y["first_pct"]
                        diffs.append({"card": ra[k]["name"], "side": k[1], "axis": ax, "diff": d,
                                      "within": abs(d) <= math.hypot(x["unc"], y["unc"])})
            dd = np.abs([x["diff"] for x in diffs]) if diffs else np.array([0.0])
            rep[m] = {"both_scans": len(diffs), "within_combined_uncertainty": sum(x["within"] for x in diffs),
                      "mean_abs_diff": float(dd.mean()), "p95_abs_diff": float(np.percentile(dd, 95)),
                      "max_abs_diff": float(dd.max()), "worst": sorted(diffs, key=lambda x: -abs(x["diff"]))[:5]}
        res["repeatability"][f"{a} vs {b}"] = rep
    out_md.write_text(json.dumps(res, indent=1, default=float))
    return res


def _draw(img, lines: dict, col, scale, ox, oy):
    import cv2
    for part in ("outer", "inner"):
        for s, ln in (lines.get(part) or {}).items():
            if ln is None:
                continue
            p, d = np.array(ln[0]), np.array(ln[1])
            a, b = (p - 2500 * d - [ox, oy]) * scale, (p + 2500 * d - [ox, oy]) * scale
            cv2.line(img, tuple(int(v) for v in a), tuple(int(v) for v in b), col, 1 if part == "outer" else 2, cv2.LINE_AA)


def v2_lines(v2: dict) -> dict:
    """centering-v2's guides (fractions of its deskewed view) as original-scan lines."""
    from app.services import centering as C
    if v2.get("status") != "measured" and "view_px" not in v2:
        return {}
    Wv, Hv = v2["view_px"]
    out = {}
    for part in ("outer", "inner"):
        d = {}
        for s, f in (v2.get(part) or {}).items():
            if s in ("left", "right"):
                p0, p1 = (f * Wv, 0.2 * Hv), (f * Wv, 0.8 * Hv)
            else:
                p0, p1 = (0.2 * Wv, f * Hv), (0.8 * Wv, f * Hv)
            q0, q1 = np.array(C._to_original(v2, *p0)), np.array(C._to_original(v2, *p1))
            dd = (q1 - q0) / np.linalg.norm(q1 - q0)
            d[s] = [list(q0), list(dd)]
        out[part] = d
    return out


def contact_sheet(replay: Path, name: str, out: Path, limit: int = 24) -> None:
    import cv2
    rows = _load(replay, name)
    def prio(r):
        n = (r.get("set") or "") + " " + r["name"]
        silver = any(k in n for k in ("Scarlet", "Violet", "ME:", "Mega", "ex")) and r["side"] == "front"
        return (0 if r.get("print_layout") == "full_art" else 1 if silver else 2 if r["side"] == "back" else 3)
    rows = sorted(rows, key=prio)[:limit]
    tiles = []
    for r in rows:
        s = json.loads((replay / name / "set.json").read_text())
        card = next(c for c in s["cards"] if c["id"] == r["id"])
        img = cv2.imread(card[r["side"]])
        sc = 420 / img.shape[0]
        th = cv2.resize(img, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
        _draw(th, v2_lines(r["v2"]), (255, 160, 0), sc, 0, 0)                     # v2: blue-ish
        if r.get("lines"):
            _draw(th, r["lines"]["C_refined"], (0, 0, 255), sc, 0, 0)              # CardEdge: red
        pad = np.full((110, th.shape[1], 3), 255, np.uint8)
        lines_txt = [f"{r['name'][:22]} {r['side']} ({r.get('print_layout')})"]
        for ax in ("left_right", "top_bottom"):
            a, c = r["methods"]["A_v2"][ax], r["methods"]["C_refined"][ax]
            fa = f"{a['first_pct']:.1f}+-{a['unc']:.1f}" if a["status"] == "measured" else "abst"
            fc = f"{c['first_pct']:.1f}+-{c['unc']:.1f}" if c["status"] == "measured" else "abst"
            dis = ""
            if a["status"] == c["status"] == "measured":
                dis = f" d={c['first_pct'] - a['first_pct']:+.2f}"
            lines_txt.append(f"{ax[:2].upper()} v2 {fa} | CE {fc}{dis}")
        why = [w for w in (r.get("inner_why") or {}).values() if w]
        if why:
            lines_txt.append(("CE: " + why[0])[:48])
        for k, t in enumerate(lines_txt):
            cv2.putText(pad, t, (3, 16 + 22 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 0), 1, cv2.LINE_AA)
        tiles.append(np.vstack([th, pad]))
    w = max(t.shape[1] for t in tiles)
    tiles = [np.hstack([t, np.full((t.shape[0], w - t.shape[1], 3), 255, np.uint8)]) for t in tiles]
    cols = 6
    grid = [np.hstack(tiles[i:i + cols] + [np.full_like(tiles[0], 255)] * (cols - len(tiles[i:i + cols])))
            for i in range(0, len(tiles), cols)]
    legend = np.full((30, grid[0].shape[1], 3), 255, np.uint8)
    cv2.putText(legend, "orange: centering-v2 guides | red: CardEdge refined (thin outer, thick inner) | neither is ground truth",
                (5, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 1, cv2.LINE_AA)
    cv2.imwrite(str(out), np.vstack([legend] + grid))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("copy"); c.add_argument("--sets", required=True); c.add_argument("--out", required=True)
    r = sub.add_parser("run"); r.add_argument("--replay", required=True); r.add_argument("--onnx", required=True)
    r.add_argument("--temperature", type=float, required=True)
    r.add_argument("--temperature-b", type=float, default=None); r.add_argument("--workers", type=int, default=24)
    p = sub.add_parser("report"); p.add_argument("--replay", required=True); p.add_argument("--pair", action="append", default=[])
    a = ap.parse_args()
    rp = Path(getattr(a, "out", None) or a.replay).expanduser()
    if a.cmd == "copy":
        copy(a.sets.split(","), rp)
    elif a.cmd == "run":
        run(rp, a.onnx, (a.temperature_b if a.temperature_b is not None else a.temperature, a.temperature), a.workers)
    else:
        pairs = [tuple(x.split(":")) for x in a.pair]
        res = report(rp, pairs, rp / "replay_report.json")
        for d in sorted(p for p in rp.iterdir() if (p / "results.jsonl").exists()):
            contact_sheet(rp, d.name, rp / f"sheet-{d.name}.png")
        print(json.dumps({k: res[k] for k in ("coverage", "repeatability")}, indent=1, default=float)[:6000])
        print("agreement:", json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "largest"} for k, v in res["agreement"].items()}))
        print("cardedge-only axes:", len(res["cardedge_only"]), "v2-only axes:", len(res["v2_only"]))


if __name__ == "__main__":
    main()
