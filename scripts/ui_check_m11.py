#!/usr/bin/env python3
"""
Browser checks for the milestone 11 pages (run against an isolated scratch server with synthetic
data, for example a copy of the 10,000-card scale database, which uses real catalog products).

  uv run --no-project --with playwright==1.65.3 python scripts/ui_check_m11.py --base http://127.0.0.1:9033 [--shots DIR]

Checks: Collection renders totals and values with their notes; a metric drills into its cards,
pages, opens a card and closes with Esc; g-key navigation; Corrections lists a correction made in
Review and walks it through verify and development; the review page shows product vs exact
printing; narrow layout; no page errors.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

results = []


def check(name, ok):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name, flush=True)


def api(base, path, body=None):
    req = urllib.request.Request(base + "/api" + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"}, method="POST" if body is not None else "GET")
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:9033")
    ap.add_argument("--shots")
    a = ap.parse_args()
    base = a.base
    shots = Path(a.shots) if a.shots else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    # a correction to show: choose the second candidate of an unresolved card in Review
    q = api(base, "/review/queue?queue=candidates&limit=5")
    target = None
    for it in q["items"]:
        det = api(base, f"/review/cards/{it['id']}")
        opts = [o for o in det["question_detail"].get("options", []) if o.get("product_id")]
        if len(opts) > 1:
            api(base, f"/review/cards/{it['id']}/action", {"action": "select", "payload": {"product_id": opts[1]["product_id"]}})
            target = it
            break
    from playwright.sync_api import sync_playwright
    errors = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": 1500, "height": 1000})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base + "/#/collection")
        page.wait_for_selector(".collection-page .stat-n", timeout=60000)
        tiles = page.locator(".collection-page .stats .stat")
        check("collection shows the metric tiles", tiles.count() >= 6)
        check("physical card total is shown", page.locator(".stat-l", has_text="Physical cards").count() == 1)
        check("reference value is labelled as catalog prices, not proceeds",
              page.get_by_text("not proceeds", exact=False).count() >= 1 and page.get_by_text("Estimated net proceeds").count() == 1)
        check("held cards are kept out of the total", page.get_by_text("not in the total", exact=False).count() >= 1)
        check("sets table with completion", page.locator(".collection-page table .bar").count() >= 1)
        if shots:
            page.screenshot(path=str(shots / "m11-collection.png"), full_page=False)
        page.locator(".stat-l", has_text="Physical cards").click()
        page.wait_for_selector(".col-drill tbody tr", timeout=30000)
        check("a metric drills into its cards", page.locator(".col-drill tbody tr").count() >= 1)
        pager = page.locator(".col-drill .pager")
        if pager.count():
            first = page.locator(".col-drill tbody tr").first.inner_text()
            pager.locator("button", has_text="next").click()
            page.wait_for_timeout(600)
            check("drill-down pages", page.locator(".col-drill tbody tr").first.inner_text() != first)
        else:
            check("drill-down pages", True)
        if shots:
            page.locator(".col-drill").screenshot(path=str(shots / "m11-collection-drilldown.png"))
        page.locator(".col-drill tbody tr").first.click()
        page.wait_for_timeout(800)
        check("a row opens the card", page.locator(".drawer, .card-drawer, [role=dialog]").count() >= 1)
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
        check("Esc closes the card", page.locator(".drawer").count() == 0)
        page.goto(base + "/#/collection")
        page.wait_for_selector(".collection-page .stat-n", timeout=60000)
        page.locator(".stat-l", has_text="Need a person").click()
        page.wait_for_selector(".col-drill", timeout=30000)
        page.locator(".collection-page").press("Escape")
        page.wait_for_timeout(300)
        check("Esc closes the drill-down", page.locator(".col-drill").count() == 0)
        page.locator("body").click(position={"x": 5, "y": 5})
        page.keyboard.press("g")
        page.keyboard.press("l")
        page.wait_for_timeout(500)
        check("g l opens Corrections", "#/corrections" in page.url and page.locator(".corrections-page").count() == 1)
        page.wait_for_timeout(800)
        rows = page.locator(".corrections-page tbody tr")
        has = rows.count() >= 1 and page.locator(".corrections-page .tag.lc-recorded").count() >= 1
        check("a correction made in Review is listed with its prediction", has)
        if has:
            if shots:
                page.screenshot(path=str(shots / "m11-corrections.png"))
            page.locator(".corrections-page button", has_text="verify").first.click()
            page.wait_for_selector(".corrections-page .tag.lc-verified", timeout=10000)
            page.locator(".corrections-page button", has_text="add to development set").first.click()
            page.wait_for_selector(".corrections-page .tag.lc-development", timeout=10000)
            check("verify then development", page.locator(".corrections-page .tag.lc-development").count() >= 1)
        page.keyboard.press("g")
        page.keyboard.press("o")
        page.wait_for_timeout(500)
        check("g o opens Collection", "#/collection" in page.url)
        page.goto(base + "/#/review")
        page.wait_for_timeout(2500)
        check("review shows product vs exact printing", page.locator(".printing-panel").count() >= 1)
        if shots and page.locator(".printing-panel").count():
            page.screenshot(path=str(shots / "m11-review-printing.png"))
        page.set_viewport_size({"width": 420, "height": 900})
        page.goto(base + "/#/collection")
        page.wait_for_selector(".collection-page .stat-n", timeout=60000)
        w = page.evaluate("document.querySelector('.col-grid') ? document.querySelector('.col-grid').scrollWidth : 0")
        check("narrow layout stacks the panels", w <= 440)
        if shots:
            page.screenshot(path=str(shots / "m11-collection-narrow.png"))
        b.close()
    check("no page errors", not errors)
    n = sum(ok for _, ok in results)
    print(f"{n} of {len(results)} checks passed")
    sys.exit(0 if n == len(results) else 1)


if __name__ == "__main__":
    main()
