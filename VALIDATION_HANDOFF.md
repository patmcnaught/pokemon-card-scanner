# Validation Handoff

Two milestones on one branch; the newest is first. Windows/physical steps for Codex are in WINDOWS_HANDOFF.md.

---

# Milestone 2 (2026-12-28): walk-away pipeline, drop-safe pairing, local identification

## 1. Branch
`dev/sol-phase0-1`. Not merged; merging needs Patrick's approval.

## 2. Commits
From `1a3d0fd` (visual pairing) through the commit that adds this file. Main code commits: `1a3d0fd` pairing, `b23df72` Windows acquisition, `02c7ad9` identification/inventory/queue/pricing/drafts, `a606346` withdrawOffer, `9dd924a` paths and simulate, `a21755f` Windows scripts, `6f187ad` acceptance report, `d848c5c` TCGplayer export deprecation. A power outage hit during this milestone; recovery is described in TEST_RESULTS.md (no work lost).

## 3. Phase
Codex finding 1 (duplex pairing reliability) addressed; items 2 to 8 of the milestone brief implemented to the extent possible without hardware or eBay credentials.

## 4. Summary
- **Pairing:** pytwain's private transfer steps are used to read TWEI_DOCUMENTNUMBER/TWEI_PAGESIDE (and DAT_IMAGELAYOUT) per page; driver sheet numbers become sheets. Otherwise, duplex order is verified by a local front/back classifier, and the first anomaly (front/front, back/back, unclassified, blank/corrupt/duplicate page, order flip vs DUPLEX_FIRST_SIDE) quarantines the rest of the batch. Tests drop pages before the manifest (single, multiple, consecutive, whole sheet, extra pages, random).
- **Old scanner bug found:** the acquisition loop called `GetXferStatus`/`TWXF_PENDING` (not in pytwain 2.3.0) and transferred before MSG_XFERREADY, so it could deliver at most one image per batch; rewritten on pytwain's event loop.
- **Identification:** TCGCSV catalog (English + Japanese) on Sol, SQLite index, Apple Vision OCR, qwen4 fallback, ranked candidates, explicit rules for ties, printings, digit corrections and high-value cross-checks.
- **Inventory, queue, pricing, drafts:** one record and slot per physical sheet; durable SQLite queue with restart recovery; eBay pricing from TCGplayer reference; local drafts.
- **Windows package:** install/start/stop/diagnose scripts, simulate mode, acceptance report with sticker-based pairing proof.

## 5. Files
New: `app/services/{card_visual,catalog_index,ocr,jp_names,identify_pipeline,inventory,jobs,processing,pricing,listing_draft}.py`, `app/routers/pipeline.py`, `windows-scanner/{twain_ext,fake_twain,diagnose}.py`, `windows-scanner/*.ps1`, `scripts/{benchmark_id,acceptance_report}.py`, tests `test_pipeline_core.py`, `test_processing.py`, `test_windows_acquire.py`, WINDOWS_HANDOFF.md.
Changed: `pairing.py`, `batch_writer.py`, `scan_server.py`, `database.py`, `models/card.py`, `models/ebay.py`, `ebay_client.py`, `ebay_listing.py`, `ebay_mapping.py`, `publish_guard.py`, `local_vision.py`, `catalog.py`, `main.py`, routers `sessions.py`, `collection.py`, `scanner.py`, tests, docs.

## 6. Architecture decisions
DECISIONS.md, entries dated 2026-12-28 after "Lead writes M1 code directly".

## 7. New dependencies
Sol: `pyobjc-framework-Vision` (macOS OCR). Windows: `pytwain==2.3.0` pinned. Data downloads (not in git): TCGCSV catalog, PokeAPI species names CSV.

## 8. Database migrations
Additive, with automatic backup: cards columns `inventory_uuid` (unique), `sku` (unique), `batch_id`, `scan_seq`, `box`, `row_num`, `position`, `divider`, `location_provisional`, `details` (JSON). New tables `settings`, `pricing_history`, `jobs`. New statuses `quarantined`, `missing_scan`. Separate read-only `data/catalog.db`.

## 9. Tests executed
`.venv/bin/python -m pytest -q`; real end-to-end run (scan simulator to drafts); 133-card benchmark; diagnostics in simulate mode; acceptance report on a simulated sticker batch; `npm run build`.

## 10. Actual results
130 passed. End to end: 12 cards in 10 s, 6 correct, 0 false positives, 6 to review. Benchmark OCR + qwen4: 67/133 clean, 66/133 simulated scans, 1 low-value false positive each. Details: TEST_RESULTS.md, LOCAL_AI.md.

## 11. Known limitations
- Nothing hardware-tested; classifier thresholds and geometry convention are calibrated on synthetic images only.
- Without driver sheet numbers, an expected count or calibrated geometry, losing the back of card k and the front of card k+1 is undetectable (pinned in a test).
- Cards must be loaded the same way up in duplex-order mode; one reversed card quarantines the rest of its batch.
- First batch needs at least about 6 cards (or a back template) before the back library exists.
- Benchmark images are catalog photos; real-scan accuracy unknown.
- No review UI for the new endpoints; condition must be set via API before drafts are ready.

## 12. Unresolved issues
- Media API sandbox host, getOffers 404 vs empty, publishOffer on a published offer, category 183454 item specifics: unverified.
- qwen3.6 comparison not run (memory).
- Fee, shipping and supply defaults are assumptions.
- Open question to Patrick: sandboxed local workers for this repo.

## 13. Security
Scanner token required; Windows scripts make no firewall, service or startup changes; main app still unauthenticated; repo public; no card images or catalog data committed.

## 14. Data integrity
Originals never modified; transfers verified; every physical sheet has one record and slot (quarantined and skipped included); slot allocation is atomic; ingest idempotent; queue restart-safe; nothing mispaired is marked certain in the drop tests.

## 15. External integrations requiring testing
fi-7160 + PaperStream IP (WINDOWS_HANDOFF.md), eBay sandbox, NAS mount for backups.

## 16. Independent validation
```bash
git checkout dev/sol-phase0-1
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements-dev.txt
.venv/bin/python -m pytest -q          # expect 130 passed (macOS for OCR-dependent tools; tests mock OCR)
```
Review focus:
1. `app/services/pairing.py` `_pair_manifest`: construct a drop or extra-page pattern (without driver numbers, with DUPLEX_FIRST_SIDE set) that yields a `paired` (certain) pair mixing two physical cards, other than the documented limitation. `tests/test_pairing.py::Batch` makes this easy.
2. `windows-scanner/twain_ext.py` and `scan_server.py::acquire` against pytwain 2.3.0 source: state handling (layout in state 6, EXTIMAGEINFO in state 7, `_end_xfer` always called), ctypes struct layout (`_pack_ = 2`, TW_UINTPTR).
3. `identify_pipeline.py::_decide`/`_economic_tie_break`: any path that auto-matches above LOW_VALUE_USD without number + total + name agreement.
4. `inventory.allocate` and `processing.ingest`: any path that could give two records the same slot or shift later slots.
5. WINDOWS_HANDOFF.md: run it on the PC.

## 17. Next steps
Physical acceptance test and calibration (M3), review UI (M4), eBay sandbox validation (M6).

---

# Milestone 1 (2026-12-28): baseline, pairing, safe publishing

Branch `dev/sol-phase0-1` from `763219f`; commits `3c2a42a`, `2492f32`, `307cb0f`, `592a30e`, `00e4603`. Summary: app made to start on Apple Silicon; `sqlite3.Row.get` crash fixed; manifest batches and verified transfer; first pairing version; POST-only, selected, approved, confirmed publishing with read-only events; eBay client fixes (Media API upload, condition IDs, errors raise, reprice); local vision provider; cloud AI off by default. 59 tests at the time. Codex reviewed this milestone; its remaining finding (duplex pairing) is addressed in milestone 2.
