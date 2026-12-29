#!/usr/bin/env python3
"""
Browser checks for the milestone 5 workflows (Playwright, headless Chromium): batches and
progress, quarantine resolution, drafts with preview and bulk approval, card actions in the
drawer, notifications, scanner and effort panels on the dashboard.

Run against the synthetic demo server (scripts/demo_fixtures.py; never real scans in the
screenshots), then rebuild the demo data:
  uv run --no-project --with playwright python scripts/ui_check_ops.py [--base http://127.0.0.1:9010] [--shots docs/screenshots]
  python scripts/demo_fixtures.py --force
"""

from __future__ import annotations

import argparse
import glob
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, bool(ok), detail))
    print("PASS" if ok else "FAIL", name, detail)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:9010")
    ap.add_argument("--shots")
    ap.add_argument("--token", default="")
    a = ap.parse_args()
    base = a.base.rstrip("/")
    shots = Path(a.shots) if a.shots else None
    with sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception:
            exe = sorted(glob.glob(str(Path.home() / "Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-*/chrome-headless-shell")))[-1]
            b = p.chromium.launch(executable_path=exe)
        page = b.new_page(viewport={"width": 1600, "height": 1000})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        q = f"?token={a.token}" if a.token else ""

        # dashboard panels
        page.goto(f"{base}/{q}#/dashboard")
        page.wait_for_selector(".stat-n")
        page.wait_for_timeout(800)
        txt = page.locator(".dash").inner_text()
        check("dashboard: scanner panel", "Start scan (600 DPI duplex)" in txt)
        check("dashboard: human effort metrics", "Human minutes per 100 cards" in txt and "Incorrect automatic acceptances" in txt)
        if shots:
            page.screenshot(path=str(shots / "13-dashboard-operations.png"), full_page=True)

        # batches and quarantine resolution
        page.goto(f"{base}/#/batches")
        page.wait_for_selector(".batch-row")
        n_batches = page.locator(".batch-row").count()
        check("batches: list with progress", n_batches >= 3 and page.locator(".pbar").count() >= 3, f"{n_batches} batches")
        target = page.locator(".batch-row", has_text="needs attention").first
        if target.count():
            target.click()
        page.wait_for_selector(".batch-detail .grid tbody tr")
        rows = page.locator(".batch-detail .grid tbody tr").count()
        check("batches: every sheet with its reasons", rows > 0 and page.locator(".blockers").count() > 0, f"{rows} rows")
        has_q = page.locator(".qsheet").count()
        check("batches: quarantined sheet shown with its images", has_q == 1 and page.locator(".qimg img").count() >= 2)
        if shots:
            page.locator(".batch-detail").screenshot(path=str(shots / "14-quarantine-resolution.png"))
        if has_q:
            imgs = page.locator(".qimg")
            imgs.nth(0).get_by_role("button", name="Front").click()
            imgs.nth(1).get_by_role("button", name="Back").click()
            page.get_by_role("button", name="Pair front and back").click()
            page.wait_for_selector(".toast-inline")
            msg = page.locator(".toast-inline").first.inner_text()
            check("quarantine: resolved from the browser", "resolved" in msg, msg)
            page.wait_for_timeout(1200)
            check("quarantine: sheet leaves the list", page.locator(".qsheet").count() == 0)
        if shots:
            page.locator(".batches").screenshot(path=str(shots / "15-batches.png"))

        # drawer actions from a batch row
        page.locator(".batch-detail .grid tbody tr").first.click()
        page.wait_for_selector(".cardops")
        check("drawer: status and actions", page.locator(".cardops").inner_text().count("Second pass") == 1)
        page.get_by_role("button", name="Draft preview").click()
        page.wait_for_timeout(500)
        check("drawer: draft preview", page.locator(".draft-preview").count() == 1)
        if shots:
            page.locator(".drawer").screenshot(path=str(shots / "16-card-actions.png"))
        page.get_by_role("button", name="Close").click()

        # drafts: preview and bulk approval
        page.goto(f"{base}/#/drafts")
        page.wait_for_selector(".drafts-list .grid tbody tr")
        page.wait_for_function("(() => { const b = [...document.querySelectorAll('.drafts-list .seg button')].find(x => x.textContent.startsWith('All')); return b && !b.textContent.includes('(0)'); })()", timeout=15000)
        page.wait_for_timeout(300)
        ready_btn = page.locator(".drafts-list .seg button", has_text="Ready to approve")
        ready_n = int(ready_btn.inner_text().split("(")[-1].rstrip(")"))
        check("drafts: ready tab lists draft-ready cards", ready_n > 0, f"{ready_n} ready")
        check("drafts: preview panel", page.locator(".draft-preview .dp-title").count() == 1)
        if shots:
            page.screenshot(path=str(shots / "17-drafts.png"))
        page.locator(".drafts-list button", has_text="Approve all").click()
        page.wait_for_selector(".modal")
        approve = page.locator(".modal button", has_text="Approve")
        check("drafts: bulk approval needs the acknowledgement", approve.is_disabled())
        page.locator(".modal input[type=checkbox]").check()
        approve.click()
        page.wait_for_selector(".toast-inline")
        msg = page.locator(".toast-inline").first.inner_text()
        check("drafts: bulk approval result", "approved" in msg, msg)
        page.wait_for_timeout(800)
        appr = page.locator(".drafts-list .seg button", has_text="Approved").inner_text()
        check("drafts: approved tab updated", int(appr.split("(")[-1].rstrip(")")) >= 1, appr)
        page.locator(".drafts-list .seg button", has_text="Blocked").click()
        page.wait_for_timeout(400)
        reasons = page.locator(".drafts-list .grid tbody tr td.small").first.inner_text()
        check("drafts: blocked cards show a reason", len(reasons.strip()) > 0, reasons[:80])

        # notifications
        page.locator(".bell").click()
        page.wait_for_selector(".notice-panel")
        check("notifications: panel opens", page.locator(".notice-panel").count() == 1)
        if shots:
            page.locator(".notice-panel").screenshot(path=str(shots / "18-notifications.png"))
        check("no page errors", not errors, "; ".join(errors[:3]))
        b.close()
    passed = sum(r[1] for r in results)
    print(f"{passed} of {len(results)} checks passed")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
