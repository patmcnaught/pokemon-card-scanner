#!/usr/bin/env python3
"""
Browser checks and screenshots for milestone 9 (grading candidates and the centering
inspector), against a COPY of the synthetic demo inventory. Four demo cards get synthetic
600 DPI scans with known centering (tests/synthetic_cards.py), so no real scan ever appears in
a screenshot.

  SCANNER_DB_PATH=<copy>/scanner.db FRONTEND_DIST=<scratch build> uvicorn app.main:app --port 9010
  uv run --no-project --with playwright==1.65.3 --with-requirements requirements.txt \
      python scripts/ui_check_grading.py --db <copy>/scanner.db [--base http://127.0.0.1:9010] [--shots docs/screenshots]
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = ""):
    RESULTS.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)


def api(base, path, body=None, method=None):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def seed(db_path: Path) -> list[str]:
    """Synthetic 600 DPI scans with known centering on four matched demo cards."""
    import cv2
    from app.models.card import CardStatus
    from app.services.database import DatabaseService
    from app.services.jobs import JobQueue
    from app.services.processing import Processing
    from synthetic_cards import make_card
    db = DatabaseService(db_path)
    out = db_path.parent / "m9_scans"
    out.mkdir(exist_ok=True)
    cards = [c for s in db.list_sessions(1000, 0) for c in (db.get_session_cards(s.id) or [])
             if c.status == CardStatus.MATCHED and c.catalog_entry][:4]
    specs = [  # (front borders L R T B, style, market)
        ({"left": 2.6, "right": 2.7, "top": 2.6, "bottom": 2.6}, "yellow", 180.0),
        ({"left": 2.0, "right": 3.3, "top": 2.6, "bottom": 2.6}, "yellow", 95.0),
        ({"left": 2.5, "right": 2.5, "top": 2.5, "bottom": 2.5}, "full_art", 140.0),
        ({"left": 2.5, "right": 2.8, "top": 2.6, "bottom": 2.6}, "silver", 4.0),
    ]
    ids = []
    q = JobQueue(db_path.parent / "m9_jobs.db")
    proc = Processing(db, q)
    for c, (w, style, market) in zip(cards, specs):
        front = make_card(w, style="yellow" if style == "full_art" else style, full_art=style == "full_art", seed=len(ids) + 40)
        back = make_card({"left": 3.0, "right": 3.1, "top": 3.4, "bottom": 2.9}, style="blue_back", seed=len(ids) + 50)
        fp, bp = out / f"{c.id}_front.png", out / f"{c.id}_back.png"
        cv2.imwrite(str(fp), front)
        cv2.imwrite(str(bp), back)
        c.path, c.back_path, c.pair_status = str(fp), str(bp), "paired"
        d = dict(c.details or {})
        for k in ("centering", "centering_manual", "grading_condition", "condition_assessment", "grading_decision",
                  "derivatives", "grading_finance"):
            d.pop(k, None)
        d["needs"] = [n for n in d.get("needs") or [] if n not in ("finish", "printing")]
        d.update(scan_dpi=600, pricing={**(d.get("pricing") or {}), "market": market})
        c.details = d
        db.update_card(c)
        proc.grading(c.id)
        ids.append(c.id)
    return ids


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:9010")
    ap.add_argument("--db", required=True, type=Path, help="the demo database COPY the server uses")
    ap.add_argument("--shots", default="docs/screenshots")
    a = ap.parse_args()
    if "pcs-private" in str(a.db) or "archive" in str(a.db):
        raise SystemExit("ui_check_grading runs on the synthetic demo copy only")
    shots = Path(a.shots)
    shots.mkdir(parents=True, exist_ok=True)
    ids = seed(a.db)
    print("seeded", ids)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1680, "height": 1000})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(a.base + "/#/grading")
        pg.wait_for_selector(".gr-table tbody tr .gr-thumb")       # real rows, not the loading placeholder
        n = pg.locator(".gr-table tbody tr").count()
        check("grading view lists cards", n >= 4, f"{n} rows")
        data = api(a.base, "/api/grading/candidates")
        by = {r["id"]: r for r in data["items"]}
        check("well-centred valuable synthetic card is a strong candidate", by[ids[0]]["class"] == "strong",
              f"{by[ids[0]]['class']}: {by[ids[0]]['reasons'][:1]}")
        check("off-centre card (38/62) is not strong", by[ids[1]]["class"] in ("borderline", "unlikely"),
              by[ids[1]]["class"])
        check("full-art card without a border: centering insufficient, never strong",
              by[ids[2]]["class"] != "strong" and by[ids[2]]["centering"]["front"]["verdict"] == "insufficient",
              f"{by[ids[2]]['class']}: {by[ids[2]]['centering']['front']['why'] or by[ids[2]]['reasons'][:1]}")
        check("low-value card is unlikely (value threshold)", by[ids[3]]["class"] == "unlikely", by[ids[3]]["reasons"][:1])
        check("unmeasured cards are never strong",
              all(r["class"] != "strong" for r in data["items"] if not r["measured"]))
        pg.locator(".seg button", has_text="Strong").first.click()
        pg.wait_for_timeout(300)
        cls = pg.locator(".gr-table tbody .cls").all_inner_texts()
        check("class filter", cls and all("Strong" in c for c in cls), str(cls[:3]))
        pg.locator(".seg button", has_text="All").first.click()
        pg.wait_for_timeout(300)
        pg.locator(".gr-table tbody tr", has_text=by[ids[0]]["sku"] or ids[0]).first.click()
        pg.screenshot(path=str(shots / "m9-grading-candidates.png"))
        # calculator: entered values only
        calc = pg.locator(".gr-calc")
        calc.locator("label", has_text="Grading fee").locator("input").fill("25")
        calc.locator("label", has_text="Shipping").locator("input").fill("12")
        calc.locator("label", has_text="PSA 10 sale").locator("input").fill("420")
        calc.locator("label", has_text="PSA 9 sale").locator("input").click()
        pg.wait_for_timeout(600)
        txt = calc.inner_text()
        check("calculator shows break-even and PSA 10 net from entered values", "Break-even graded sale price: $" in txt
              and "enter the graded sale price" in txt, txt.split("Break-even")[1][:60] if "Break-even" in txt else txt[:80])
        pg.locator(".gr-detail").screenshot(path=str(shots / "m9-grading-detail-calculator.png"))

        # centering inspector with C (focus back on the list first)
        pg.locator(".gr-table tbody tr.sel td").nth(1).click()
        pg.keyboard.press("c")
        pg.wait_for_selector(".ci-panel img")
        pg.wait_for_function("() => [...document.querySelectorAll('.ci-panel img')].every(i => i.complete && i.naturalWidth > 1000)")
        check("C opens the inspector with front and back side by side", pg.locator(".ci-panel").count() == 2)
        nat = pg.evaluate("() => [...document.querySelectorAll('.ci-panel img')].map(i => i.naturalWidth)")
        check("inspector shows the full-resolution 600 DPI image", min(nat) >= 1400, str(nat))
        nlines = pg.locator(".ci-panel").first.locator("line.gl").count()
        check("eight guides per side (outer and inner)", nlines == 8, str(nlines))
        ratio = pg.locator(".ci-panel").first.locator(".ci-tab tbody tr").first.inner_text()
        check("front L/R measured near 49/51", "49/51" in ratio or "50/50" in ratio, ratio)
        outside = pg.evaluate("() => !document.querySelector('.ci-view .ci-tab') && !!document.querySelector('.ci-read .ci-tab')")
        check("measurements are outside the card image", outside)
        geo = pg.evaluate("""() => { const p = document.querySelector('.ci-panel'); const L = p.querySelectorAll('line.gl');
              const v = [...L].find(l => l.getAttribute('x1') === l.getAttribute('x2')); return [+v.getAttribute('y1'), +v.getAttribute('y2')]; }""")
        oy = pg.evaluate("""() => { const p = document.querySelector('.ci-panel'); const L = [...p.querySelectorAll('line.gl.outer')].filter(l => l.getAttribute('y1') === l.getAttribute('y2'));
              return L.map(l => +l.getAttribute('y1')).sort((a,b)=>a-b); }""")
        check("guides stop short of the corners", geo[0] > oy[0] + 0.07 * (oy[-1] - oy[0]) and geo[1] < oy[-1] - 0.07 * (oy[-1] - oy[0]),
              f"guide {geo}, card {oy}")
        pg.screenshot(path=str(shots / "m9-inspector-fit.png"))
        w1 = pg.evaluate("() => document.querySelector('.ci-panel line.gl.outer').getBoundingClientRect().width")
        for _ in range(8):
            pg.keyboard.press("=")
        z = pg.locator(".ci-bar .mono.small").inner_text()
        check("zoom reaches at least 15x", float(z.split()[1].rstrip("x")) >= 15, z)
        tf = pg.evaluate("() => [...document.querySelectorAll('.ci-stage')].map(s => s.style.transform.match(/scale\\(([^)]+)\\)/)[1])")
        check("front and back zoom together", len(set(tf)) == 1, str(tf))
        w2 = pg.evaluate("() => { const l = [...document.querySelectorAll('.ci-panel line.gl')].find(l => l.getAttribute('x1') === l.getAttribute('x2')); return l ? getComputedStyle(l).strokeWidth + '|' + getComputedStyle(l).vectorEffect : ''; }")
        check("guides stay thin when zoomed (non-scaling 1 px stroke)", w2.startswith("1px") and "non-scaling-stroke" in w2, f"{w1:.1f} -> {w2}")
        # select the inner left guide and nudge it; live ratio and saved manual guides
        pg.keyboard.press("0")
        before = pg.locator(".ci-panel").first.locator(".ci-tab tbody tr").first.inner_text()
        pg.keyboard.press("2")
        for _ in range(4):
            pg.keyboard.press("Shift+ArrowRight")
        pg.wait_for_timeout(200)
        after = pg.locator(".ci-panel").first.locator(".ci-tab tbody tr").first.inner_text()
        check("arrow keys move the selected guide and the ratio updates live", before != after, f"{before.split(chr(9))[1:2]} -> {after.split(chr(9))[1:2]}")
        pg.wait_for_timeout(900)
        cen = api(a.base, f"/api/cards/{ids[0]}/centering")
        check("manual guides are saved per card", (cen["manual"].get("front") or {}).get("source") == "manual"
              and cen["effective"]["front"]["source"] == "manual")
        # loupe and modes
        edge = pg.evaluate("""() => { const st = document.querySelector('.ci-stage').getBoundingClientRect();
              const L = [...document.querySelector('.ci-panel').querySelectorAll('line.gl.outer')].find(l => l.getAttribute('x1') === l.getAttribute('x2'));
              const W = +document.querySelector('.ci-svg').viewBox.baseVal.width; return [st.left + st.width * (+L.getAttribute('x1') / W), st.top + st.height * 0.45]; }""")
        pg.keyboard.press("l")
        pg.mouse.move(edge[0] + 6, edge[1])
        pg.wait_for_timeout(200)
        check("L shows the loupe", pg.locator(".ci-loupe").count() == 1)
        pg.screenshot(path=str(shots / "m9-inspector-loupe.png"))
        pg.keyboard.press("l")
        pg.keyboard.press("m")
        pg.keyboard.press("m")
        pg.wait_for_timeout(300)
        srcs = pg.evaluate("() => [...document.querySelectorAll('.ci-panel img')].map(i => i.getAttribute('src'))")
        check("image modes are computed on the server (edges)", all("mode=edges" in s for s in srcs), srcs[0][-30:])
        pg.wait_for_function("() => [...document.querySelectorAll('.ci-panel img')].every(i => i.complete && i.naturalWidth > 1000)")
        pg.keyboard.press("r")                      # the top-left corner at 8x, in edges mode
        pg.keyboard.press("=")
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(shots / "m9-inspector-edges-zoom.png"))
        pg.keyboard.press("Escape")
        pg.keyboard.press("0")
        pg.keyboard.press("m")
        pg.keyboard.press("m")
        # guides toggle
        pg.keyboard.press("d")
        check("D hides the guides instantly", pg.locator(".ci-panel svg.ci-svg").count() == 0)
        pg.keyboard.press("d")
        # edge and corner review
        pg.keyboard.press("r")
        pg.wait_for_timeout(200)
        check("R starts the edge and corner review", "top-left corner" in pg.locator(".ci-stop").inner_text())
        pg.keyboard.press("r")
        check("R moves to the next stop", "top-right corner" in pg.locator(".ci-stop").inner_text())
        pg.screenshot(path=str(shots / "m9-inspector-corner-review.png"))
        pg.keyboard.press("Escape")
        # presets
        pg.locator("text=+ save current view as preset").click()
        pg.locator(".ci-presets input").fill("edges 8x")
        pg.keyboard.press("Enter")
        check("view presets are saved", pg.locator(".ci-presets .pill", has_text="edges 8x").count() == 1)
        # e-Reader layout
        pg.locator(".ci-bar select").nth(1).select_option("ereader")
        pg.wait_for_timeout(1500)
        axes = pg.locator(".ci-panel").first.locator(".ci-tab tbody td:first-child").all_inner_texts()
        check("e-Reader layout pairs L/B and T/R", axes == ["L/B", "T/R"], str(axes))
        pg.locator(".ci-bar select").nth(1).select_option("standard")
        pg.wait_for_timeout(1500)
        pg.keyboard.press("Escape")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(200)
        check("Esc closes the inspector", pg.locator(".ci").count() == 0)
        # grading reservation by keyboard: A reserves, T keeps it, W and U need confirmation
        def state():
            row = next(r for r in api(a.base, "/api/grading/candidates")["items"] if r["id"] == ids[0])
            blk = json.dumps(api(a.base, f"/api/cards/{ids[0]}/blockers"))
            return bool(row["reservation"]), (row["decision"] or {}).get("action"), "reserved for grading" in blk
        pg.keyboard.press("a")
        pg.wait_for_timeout(500)
        check("A reserves the card for grading and blocks eBay approval", state() == (True, None, True), str(state()))
        pg.keyboard.press("t")
        pg.wait_for_timeout(500)
        check("T (review later) keeps the reservation", state() == (True, "review_later", True), str(state()))
        check("reserved tag shown in the list", pg.locator(".gr-table tr.sel .tag", has_text="reserved").count() == 1)
        pg.keyboard.press("w")
        pg.wait_for_timeout(300)
        check("W on a reserved card asks for confirmation", pg.locator(".gr-confirm").count() == 1
              and "Release the reservation and mark it sell raw" in pg.locator(".gr-confirm").inner_text())
        pg.screenshot(path=str(shots / "m9-reservation-confirm.png"))
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(400)
        check("Esc cancels: still reserved, decision unchanged", pg.locator(".gr-confirm").count() == 0
              and state() == (True, "review_later", True), str(state()))
        pg.keyboard.press("w")
        pg.wait_for_timeout(300)
        pg.keyboard.press("Enter")
        pg.wait_for_timeout(600)
        check("W then Enter releases and marks sell raw", state() == (False, "sell_raw", False), str(state()))
        pg.keyboard.press("a")
        pg.wait_for_timeout(500)
        check("A reserves again (sell raw ends)", state() == (True, None, True), str(state()))
        pg.locator(".gr-detail button", has_text="Review later").click()
        pg.wait_for_timeout(400)
        pg.locator(".gr-detail button", has_text="Clear decision").click()
        pg.wait_for_timeout(500)
        check("Clear decision keeps the reservation", state() == (True, None, True), str(state()))
        pg.keyboard.press("u")
        pg.wait_for_timeout(300)
        check("U asks for confirmation before releasing", pg.locator(".gr-confirm").count() == 1
              and "Release the grading reservation" in pg.locator(".gr-confirm").inner_text())
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(400)
        check("Esc keeps the reservation", state()[0] is True)
        pg.keyboard.press("u")
        pg.wait_for_timeout(300)
        pg.keyboard.press("Enter")
        pg.wait_for_timeout(600)
        check("U then Enter releases", state() == (False, None, False), str(state()))
        ev = [e["event"] for e in api(a.base, f"/api/cards/{ids[0]}/grading/history")["events"]]
        check("every step is in the audit history", ev.count("reserved") == 2 and "decision:review_later" in ev
              and "released_for_sell_raw" in ev and "decision_cleared" in ev and ev[-1] == "released", str(ev))
        # review screen: C opens the same inspector
        pg.goto(a.base + "/#/review")
        pg.wait_for_timeout(800)
        pg.locator(".rq-list .rq-item, .rq li, .rq-row").first.click() if pg.locator(".rq-list .rq-item, .rq li, .rq-row").count() else None
        pg.wait_for_timeout(300)
        pg.keyboard.press("c")
        try:
            pg.wait_for_selector(".ci-panel", timeout=5000)
            ok = True
        except Exception:
            ok = False
        check("C opens the centering inspector from Review", ok)
        pg.keyboard.press("Escape")
        pg.keyboard.press("Escape")
        pg.goto(a.base + "/#/settings")
        pg.wait_for_timeout(500)
        check("inspector shortcuts are configurable in Settings", pg.locator("h4", has_text="Centering inspector shortcuts").count() == 1)
        # ---------------------------------------------------------------- milestone 10
        pg.goto(a.base + "/#/grading")
        pg.wait_for_selector(".gr-thumb", timeout=10000)
        pg.wait_for_timeout(500)
        row_fa = pg.locator(".gr-table tbody tr", has=pg.locator("td.mono", has_text=api(a.base, f"/api/cards/{ids[2]}/centering")["sku"] or "zz"))
        check("Measured column shows what needs a person", pg.locator("th", has_text="Measured").count() == 1
              and "needs you" in (row_fa.first.inner_text() if row_fa.count() else ""))
        pg.select_option("select[aria-label='measurement completeness']", "needs")
        pg.wait_for_timeout(700)
        rows = pg.locator(".gr-table tbody tr").all_inner_texts()
        check("completeness filter: only cards that need a person", rows and all("needs you" in r for r in rows), str(len(rows)))
        pg.screenshot(path=str(shots / "m10-grading-needs.png"))
        pg.select_option("select[aria-label='measurement completeness']", "")
        pg.wait_for_timeout(500)
        pg.locator(".gr-table tbody tr").first.click()
        pg.keyboard.press("n")
        pg.wait_for_selector(".ci-panel", timeout=8000)
        pg.wait_for_timeout(1200)
        chip = pg.locator(".ci-bar .chip", has_text="Needs you").inner_text()
        check("N opens the next card that needs a person, with the count", int(chip.split()[2]) >= 2, chip)
        pg.keyboard.press("n")
        pg.wait_for_timeout(500)
        z = pg.locator(".ci-bar .mono.small").inner_text()
        check("N in the inspector focuses the first unmeasured edge (zoomed in, guide selected)",
              float(z.split()[1].rstrip("x")) >= 8 and pg.locator(".ci-needs .link.on").count() == 1
              and "selected: inner" in pg.locator(".ci-panel.active .ci-read").inner_text(), z)
        pg.screenshot(path=str(shots / "m10-inspector-needs.png"))
        for _ in range(2):
            pg.keyboard.press("Shift+ArrowRight" if "left" in pg.locator(".ci-needs .link.on").inner_text() else "Shift+ArrowLeft")
        pg.keyboard.press("n")
        pg.wait_for_timeout(300)
        for _ in range(2):
            pg.keyboard.press("Shift+ArrowLeft" if "right" in pg.locator(".ci-needs .link.on").inner_text() else "Shift+ArrowRight")
        pg.wait_for_timeout(1000)
        check("a person's guides are drawn apart from automatic ones", pg.locator(".ci-panel.active .gl.man").count() >= 2
              and pg.locator(".ci-panel.active .gl.ghost").count() >= 4,
              f"{pg.locator('.ci-panel.active .gl.man').count()} manual, {pg.locator('.ci-panel.active .gl.ghost').count()} automatic")
        pg.keyboard.press("0")
        pg.keyboard.press("v")
        pg.wait_for_timeout(300)
        check("V opens the verify form with a reason", pg.locator(".ci-verify select[aria-label='reason']").count() == 1)
        pg.keyboard.press("Enter")
        pg.wait_for_timeout(1200)
        check("Enter stores a verified reference", pg.locator(".ci-panel .tag.ok", has_text="verified reference").count() >= 1
              and "verified as a" in pg.locator(".ci-presets").inner_text(), pg.locator(".ci-presets").inner_text()[-80:])
        pg.screenshot(path=str(shots / "m10-inspector-verified.png"))
        pg.keyboard.press("Escape")
        pg.keyboard.press("Escape")
        pg.wait_for_timeout(300)
        pg.goto(a.base + "/#/calibration")
        pg.wait_for_selector(".cal-tab", timeout=8000)
        pg.wait_for_timeout(800)
        check("calibration view lists the reference", pg.locator(".cal-tab tbody tr").count() >= 1
              and pg.locator(".cal-tab tbody td.empty").count() == 0)
        pg.locator("button", has_text="Re-run current detector").click()
        pg.wait_for_timeout(4000)
        check("re-run compares the current detector without changing cards", "re-ran" in pg.locator(".cal").inner_text())
        pg.screenshot(path=str(shots / "m10-calibration.png"))
        exp = api(a.base, "/api/calibration/export")
        check("export holds the reference (private JSON, no images)", exp.get("format") == "pcs-centering-references"
              and len(exp.get("references") or []) >= 1 and "data:image" not in json.dumps(exp) and len(json.dumps(exp)) < 200_000)
        check("no page errors", not errors, "; ".join(errors[:3]))
        b.close()
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
