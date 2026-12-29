#!/usr/bin/env python3
"""
Browser checks and screenshots of the milestone 4 UI against the SYNTHETIC demo
inventory (scripts/demo_fixtures.py). Mutates the demo database: rebuild it with
`python scripts/demo_fixtures.py --force` afterwards.

  uv run --no-project --with playwright==1.65.3 python scripts/ui_check.py [--base http://127.0.0.1:9010] [--shots docs/screenshots]
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = ""):
    RESULTS.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)


def api(base, path, body=None, method=None):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:9010")
    ap.add_argument("--shots", default="docs/screenshots")
    a = ap.parse_args()
    shots = Path(a.shots)
    shots.mkdir(parents=True, exist_ok=True)
    base = a.base
    errors: list[str] = []

    with sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception:   # use an already-downloaded headless shell instead of downloading a new one
            shells = sorted(Path.home().glob("Library/Caches/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell"))
            if not shells:
                raise
            b = p.chromium.launch(executable_path=str(shells[-1]))
        ctx = b.new_context(viewport={"width": 1600, "height": 1000})
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "404" not in m.text else None)

        def shot(name, clip_sel=None):
            if clip_sel:
                page.locator(clip_sel).first.screenshot(path=str(shots / f"{name}.png"))
            else:
                page.screenshot(path=str(shots / f"{name}.png"))

        # ---- dashboard
        page.goto(base + "/#/dashboard")
        page.wait_for_selector(".stat-n")
        check("dashboard renders counts", page.locator(".stat").count() >= 10)
        vbox = page.locator(".box", has_text="Reference market value (resolved cards)").first.inner_text()
        check("dashboard separates resolved reference, estimate, confirmed, held and eBay values",
              all(t in vbox for t in ("Estimated realizable net", "Confirmed listing value",
                                      "Held cards, minimum (not in the total)", "eBay valuation")))
        check("dashboard owned value shows no candidate range", "Estimated market value" not in vbox)
        check("cloud spend shown as zero", page.get_by_text("$0.00 spent").count() >= 1)
        shot("01-dashboard")
        page.locator(".box", has_text="Processing and local AI").first.screenshot(path=str(shots / "02-processing.png"))

        # ---- review: candidates
        page.evaluate("localStorage.clear()")
        page.goto(base + "/#/review")
        page.wait_for_selector(".rq-row")
        page.select_option("select[aria-label='Review queue']", "candidates")
        page.wait_for_selector(".cand")
        page.wait_for_function("[...document.querySelectorAll('.cand img, .viewer img')].every(i => i.complete && i.naturalWidth > 0)", timeout=10000)
        check("candidate catalog images and the scan load", True)
        shot("03-review-candidates")
        page.locator(".compare").first.screenshot(path=str(shots / "04-candidate-comparison.png"))
        first_id = page.locator(".rq-row.active .mono").inner_text()
        total_before = len(api(base, "/api/review/queue?queue=candidates")["items"])

        # keyboard: Space toggles side, Z zooms
        page.keyboard.press("Space")
        check("Space toggles to back", "BACK" in page.locator(".viewer-badge").inner_text())
        page.keyboard.press("Space")
        page.keyboard.press("z")
        check("Z zooms", page.locator(".viewer-zoom").count() == 1)
        page.keyboard.press("z")
        page.locator(".loupe").nth(3).click()
        check("loupe click zooms to region", page.locator(".viewer-zoom").count() == 1)
        page.keyboard.press("z")

        # select candidate 2 by key: auto-advance
        page.keyboard.press("2")
        page.wait_for_selector(".toast")
        page.wait_for_timeout(600)
        after_id = page.locator(".rq-row.active .mono").inner_text()
        check("key 2 selects a candidate and advances", after_id != first_id, f"{first_id} -> {after_id}")
        total_after = len(api(base, "/api/review/queue?queue=candidates")["items"])
        check("resolved card leaves the candidates queue", total_after == total_before - 1, f"{total_before}->{total_after}")

        # undo
        page.keyboard.press("Meta+z")
        page.wait_for_timeout(800)
        check("Cmd+Z undoes and returns to the card", page.locator(".rq-row.active .mono").inner_text() == first_id)
        check("undo restores the queue", len(api(base, "/api/review/queue?queue=candidates")["items"]) == total_before)

        # persistence after refresh
        page.keyboard.press("ArrowRight")
        page.wait_for_timeout(300)
        cur = page.locator(".rq-row.active .mono").inner_text()
        page.reload()
        page.wait_for_selector(".rq-row.active")
        check("current card persists after refresh", page.locator(".rq-row.active .mono").inner_text() == cur)

        # ---- finish confirmation
        page.select_option("select[aria-label='Review queue']", "finish")
        page.wait_for_selector(".opt")
        page.wait_for_timeout(400)
        shot("05-finish-confirmation")
        opts = page.locator(".opt").all_inner_texts()
        check("finish options show only the product's printings with keys", any(o.startswith("N") for o in opts), "; ".join(opts))
        before = api(base, "/api/review/queue?queue=finish")["total"]
        page.keyboard.press("n" if any(o.startswith("N") for o in opts) else "Enter")
        page.wait_for_timeout(700)
        check("finish key confirms and removes from finish queue", api(base, "/api/review/queue?queue=finish")["total"] == before - 1)

        # ---- shortcuts do not fire while typing
        page.select_option("select[aria-label='Review queue']", "unidentified")
        page.wait_for_selector(".search input")
        sid = page.locator(".rq-row.active .mono").inner_text()
        page.locator(".search input").fill("")
        page.locator(".search input").type("s 2 pikachu")
        page.wait_for_timeout(900)
        check("typing in search does not trigger shortcuts", page.locator(".rq-row.active .mono").inner_text() == sid)
        shot("06-manual-search")
        page.keyboard.press("Escape")

        # ---- bulk safeguards
        page.select_option("select[aria-label='Review queue']", "condition")
        page.wait_for_selector(".rq-row")
        boxes = page.locator(".rq-row input[type=checkbox]")
        boxes.nth(0).check()
        boxes.nth(1).check()
        page.get_by_role("button", name="Apply…").click()
        apply_btn = page.locator(".modal .btn", has_text="Apply to 2")
        check("bulk apply disabled until acknowledged", apply_btn.is_disabled())
        shot("07-bulk-confirmation")
        page.locator(".modal .ack input").check()
        apply_btn.click()
        page.wait_for_timeout(700)
        check("bulk applied to exactly the 2 selected cards", "Applied to 2 cards" in page.locator(".toast").inner_text())

        # ---- empty and error states
        page.select_option("select[aria-label='Review queue']", "verify")
        page.wait_for_timeout(500)
        if api(base, "/api/review/queue?queue=verify")["total"] == 0:
            check("empty queue state", page.get_by_text("This queue is empty").count() == 1)
        r = page.request.get(base + "/api/review/cards/does-not-exist")
        check("unknown card returns 404", r.status == 404)

        # ---- session: start, act, summary
        page.select_option("select[aria-label='Review queue']", "unresolved")
        page.wait_for_selector(".rq-row")
        page.get_by_role("button", name="Start session").click()
        page.wait_for_timeout(300)
        page.mouse.move(800, 400)
        page.wait_for_timeout(1200)
        page.keyboard.press("s")
        page.wait_for_timeout(500)
        page.get_by_role("button", name="End").click()
        page.wait_for_selector(".modal")
        check("session summary shown", page.get_by_text("Review session summary").count() == 1)
        shot("08-session-summary")
        page.keyboard.press("Escape")

        # ---- inventory and card details
        page.goto(base + "/#/inventory")
        page.wait_for_selector(".grid tbody tr")
        shot("09-inventory")
        sku = page.locator(".grid tbody tr .mono").first.inner_text()
        page.locator("input.grow").fill(sku)
        page.wait_for_timeout(500)
        check("inventory search by SKU", page.locator(".grid tbody tr").count() == 1)
        page.locator(".grid tbody tr").first.click()
        page.wait_for_selector(".drawer .kvt")
        page.wait_for_function("(() => { const i = document.querySelector('.drawer-img'); return i && i.complete && i.naturalWidth > 0; })()", timeout=10000)
        check("card details show the scan image", True)
        shot("10-card-details")
        page.get_by_role("button", name="Close").click()

        # ---- settings
        page.goto(base + "/#/settings")
        page.wait_for_selector(".mode")
        shot("11-local-ai-settings")

        # ---- responsive
        page.set_viewport_size({"width": 900, "height": 1000})
        page.goto(base + "/#/review")
        page.wait_for_selector(".rq-row")
        shot("12-review-narrow")
        check("narrow layout stacks panels", page.evaluate(
            "getComputedStyle(document.querySelector('.review')).gridTemplateColumns.split(' ').length") == 1)
        b.close()

    real = [e for e in errors if "Failed to load resource" not in e]
    check("no page errors", not real, "; ".join(real[:3]))
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)} of {len(RESULTS)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
