# Test Results

## 2026-12-31 (milestone 11: identification, physical reconciliation, collection intelligence)

- **pytest 554 passed.** Software-tested. New test files:
  - `test_m11_fingerprint.py` (10): feed position never proof; reordered, reversed, missing and added cards; copies of one product; conflicting back surface; unidentified rescans; a private real-backs check of the three Mega Gardevoir ex copies.
  - `test_m11_premium.py` (4), `test_m11_learning.py` (3), `test_m11_identification.py` (3), `test_m11_recovery.py` (6), `test_m11_cache.py` (3).
- **Identification, simulated sets, fast mode, no language model** (`scripts/id_eval.py`):
  - held-out test6 (882 cards, new): correct 71.7% to 74.4%, wrong 2 to 2, top-5 90.2%;
  - dev 62.7% to 66.4%; calib 59.2% to 64.8%; wrong 3 to 3 on both;
  - test5 regression check: 541 to 563 correct, 0 wrong. Simulated.
- **Identification, real scans** (the 2 x 22 physical cards, read only, fast mode): 19/22 to 21/22 correct on both batches, 0 wrong, thorough passes 2 to 0. Hardware scans, replayed.
- **Back-surface fingerprint, real scans:** same card 0.621 to 0.795; different cards at most 0.547 over 462 pairs; own rescan ranked first 22 of 22. Augmented real rescans keep a cohort margin of 0.152 or more; different cards at most 0.136.
- **63-card rehearsal, 100 trials** (real and synthetic; PHYSICAL_FINGERPRINTING.md):
  - first pass 98.6% of existing cards matched, repeat scan 76.9%;
  - 0 false matches, 0 wrong copies, 0 validation leakage;
  - without the surface, the first pass drops to 81.9%.
  Simulated, with real inventory comparisons.
- **Scale, 1,000 to 100,000 synthetic cards** (COLLECTION_SCALABILITY.md): repeat page calls about 1 ms at every size, inventory text search 0.018 s at 10,000 cards and 0.138 s at 100,000; cold computations still about 2 s at 10,000 and 19 s at 100,000. Simulated.
- **Browser** (playwright 1.65.3, scratch build, fresh synthetic data per run):
  - ui_check 25/25, ui_check_ops 24/24, ui_check_grading 52/52 on 4 runs;
  - new ui_check_m11 17/17 (Collection drill-down, paging, Esc, g-keys, Corrections verify and development, printing panel, narrow layout) on a 10,000-card synthetic database.
- **Centering, condition and calibration code** unchanged since `c3ca327`, so their benchmarks are unchanged.


## 2026-12-31 (milestone 10: real-world centering accuracy and grading calibration)

- pytest 513 passed (new tests/test_m10_centering.py 16 and tests/test_m10_calibration.py 10; profile test updated). Software-tested.
- Synthetic centering, 3 seeds of 150 cards on identical cards for both versions: v1 853 of 900 axes, error mean 0.29, max 0.93; v2 856 of 900, mean 0.07, p95 0.13 to 0.16, max 2.08; none outside the stated uncertainty in either; full art abstained 30 of 30. Simulated.
- Real scans (hardware-tested scans, read only): development 57 and 45 of 88 axes (v1) to 66 and 68 of 88 (v2); held-out validation 51 to 56 of 64 eligible axes (hardware-cropped batch 0 of 8 in both); cross-scan 65 of 65 agree, mean difference 0.13 points; visual audit of newly measured axes found no misplaced edge. No human-verified references exist yet.
- Condition repeatability (22 cards twice, measurements only): suggestions agree 22 of 22 with condition-v3 (20 of 22 with condition-v2).
- Browser (playwright 1.65.3, synthetic demo copies, scratch build): ui_check_grading 52 of 52 on 4 runs, ui_check 25 of 25, ui_check_ops 24 of 24; the same against the 8423 preview; pytest in the preview clone 510 passed, 3 skipped.
- Performance: 0.34 s per side median, about 0.7 s per card, about 600 MB peak per process.

## 2026-12-31 (milestone 9 grading reservation fix)

- pytest 487 passed (new tests/test_m9_reservations.py 25 covering decisions, confirmations, every approval and publishing path, persistence through rewrites, jobs, edits, reprocessing and restart, and migration). Browser: ui_check_grading 42 of 42 on 4 consecutive runs (keyboard reservation flows), ui_check 25 of 25, ui_check_ops 24 of 24. Preview 8422 redeployed: migration of a reservation made under a2e0347 verified, browser 42 of 42 against it. Software-tested.

## 2026-12-30 (milestone 9: grading candidates and centering inspector)

- pytest 462 passed (new tests/test_m9_grading.py 51: synthetic centering with known ratios for five border styles, rotation, uneven light, extreme and perfect centering; abstention on full art, text in the border, no DPI, hardware crop, excessive rotation; manual guides and e-Reader pairing; inspector image geometry; PSA verdicts with uncertainty; classification and reasons, missing evidence never strong; profitability; reservation blocks approval and publishing until released; API and grading job). Software-tested.
- Synthetic centering accuracy (3 random sets of 150 cards): 864 of 900 axes measured, mean absolute error 0.18 points, 95th percentile 0.52, max 0.81, all inside the reported uncertainty; text in the bottom border abstained 40 of 40; full art abstained 30 of 30. Simulated.
- Real scans (hardware-tested scans, isolated copies, development data): 57 of 88 and 45 of 88 axes measured; cross-scan agreement 44 of 44 axes within uncertainty, mean difference 0.23 points; visual audit of measured borders found no misplaced edge.
- Browser: scripts/ui_check_grading.py 33 of 33 (4 clean repeats), ui_check.py 25 of 25, ui_check_ops.py 24 of 24, against a scratch frontend build and a copy of the synthetic demo inventory (playwright 1.65.3).

## 2026-12-29 (milestone 8: physical rescan reliability)

- pytest 411 passed (new tests/test_m8_recognition_reliability.py 42: Energy symbol read as punctuation, digit, letter or missing; generic "Energy"; image type conflicting with the collector number; title type word conflicting; number alone never accepting; genuine R Energy and Double Turbo Energy; fuzzy score not inflated; support-first order; region set codes parsed anywhere in a crop and adopted only when crops agree; oversized and standard logo layouts, upside down, near misses (no ears, swapped or wrong digits, misplaced ears), plain card; glyph classifier, colour conflict, no glyph, unavailable. Updated: tests/test_set_codes.py Energy cases now need the image type and gain unknown, conflict and unavailable cases; tests/test_physical_fixtures.py passes the real reference glyphs.) Browser 25 of 25 and 24 of 24 against a scratch frontend build (playwright 1.65.3).
- Physical regression (hardware-tested scans, development data): both 22-card batches 21 correct, 0 wrong, 0 unresolved, 1 unverifiable (was 17 / 0 / 4 / 1); cross-scan agreement 22/22 (was 20/22); repeat runs identical. Baseline replay at 9ec16f0 reproduced every stored outcome.

## 2026-12-29 (milestone 7 review findings)

- pytest 366 passed (new: tests/test_premium_variants.py 25, tests/test_valuation.py 5, condition regressions for silver borders, broken outlines, low-contrast corners, unsupported model grades, retries and schema; concurrency regressions for detail writes, the runner completion hook and catalog threads). 30 of 30 isolated full runs clean (previously 3 of 27 failed). Browser 25 of 25 and 24 of 24 (playwright pinned to 1.65.3). Condition diagnostics on 40 physical scans: development evidence only, condition not independently known.

## 2026-12-29 (milestone 6: triage and condition)

- pytest 327 passed (new tests/test_routing.py: value bands, holds that are never bulked, reverse holo rule, condition requirement, settings validation and API, review question, valuation; tests/test_condition.py: no assumed Near Mint, model agreement, edge whitening, chipped corner, scanner streak, no visible edge, model-only and fallback, possible crease). Browser 24 of 24 and 24 of 24. Preview workload: 13 actions before, 0 after (all 13 cards low value). Condition on 11 physical overscan scans: development only, condition not independently known.

## 2026-12-29 (milestone 5: unattended workflow)

- pytest 298 passed (new tests/test_operations.py: notifications, batch progress and single completion notice, blocked reasons, quarantine resolution, pairing swap, reprocessing rules, reverse holo routing, unattended deferred deep pass, low disk space, scanner outage, watchdog, model failure recovery, operations API). Browser: 24 of 24 (ui_check.py) and 17 of 17 (ui_check_ops.py, new) on the synthetic demo; LAN preview smoke with the token: all pages load, no page errors.

## 2026-12-29 (physical test 3 scored; anniversary reprints)

- Frozen blind result scored without rerunning recognition: 7 correct, 0 wrong, 3 review per mode (as expected by Codex). Regression after the reprint work (labelled regression): 10 of 10 in every mode, 0 model calls, 1.0 to 1.4 s per card; tests 1 and 2 unchanged.
- pytest 284 passed (new tests/test_reprints.py: gate rules for reprint pairs and safeguards, synthetic logo detector, stylised suffixes and misread levels). Negative control 14 originals: none called reprints. Calibration split 284 correct, 0 wrong. One flaky full-suite failure seen once and not reproduced in three reruns.

## 2026-12-29 (physical test 3: 10-card blind batch)

- Predictions frozen before any change (commit 325a5589), all modes; scoring waits for Codex's truth. pytest 269 passed (new `tests/test_physical_run.py`: score-only never reruns recognition or modifies results; dataset identity, missing, unexpected, duplicate and incomplete records).

## 2026-12-29 (physical test 2: overscan), branch dev/sol-phase0-1

- **Hardware-tested:** overscan scan of the same card (1740 x 2310 PNG, 600 DPI, black background). Both physical datasets pass independently in all modes: test 1 2 of 2 paired and correct, test 2 1 of 1; overscan listing and condition images keep the whole card with 4.0 mm of background per side. UI on the real scans: 42 of 42 checks (`~/pcs-private/physical/results/2026-12-29-ui/`).
- pytest 263 passed (new `tests/test_image_derivatives.py`, joined set-code tests, physical fixtures for both datasets). eslint, tsc and build clean. Calibration split A/B: 283 correct, 0 wrong (from 281).

## 2026-12-29 (physical test 1), branch dev/sol-phase0-1

- **Hardware-tested** (first real scans): one fi-7160 batch, 2 cards, 600 DPI duplex, acquired by Codex. Checksums 4 of 4; front/back 4 of 4; pairing 2 of 2 sheets (also leave-one-out on the back templates); both fronts identified as the confirmed product in Fast, Balanced and Thorough, 0.14 to 0.32 s per card, no model calls. Drafts built and correctly blocked on condition review. Details: VALIDATION_HANDOFF.md "Physical test 1".
- Before the fixes the same batch was quarantined (no back reference) and, identified page by page, only Thorough matched one card.
- New tests: `tests/test_back_templates.py` (12, simulated), `tests/test_set_codes.py` (13, simulated), `tests/test_physical_fixtures.py` (4, hardware fixtures, private). Full suite: 236 passed. Calibration split A/B (409 cards, fast): 278 to 281 correct, 0 wrong before and after.

## 2026-12-29 (milestone 4), branch dev/sol-phase0-1

- `pytest` (uv, Python 3.12): **207 passed**. New: `tests/test_collection_profile.py` (exclusion on, off, unknown back, filename pairing, ambiguous remaining candidates, artwork shared with excluded products; also processing modes and a second pass that keeps the record and never overwrites a confirmed identity), `tests/test_id_metrics.py` (every level, family never counted as resolved, the 13-card test3 correction), `tests/test_review.py` (queues, questions, priority, undo, invalidation, bulk confirmation, sessions, effort metrics, deferred finish, supplemental photos, access guard, storage moves and removal). Regression tests for both test5 wrong matches (high-value name-only, Classic Collection reprint) in `tests/test_recognizer.py`. All simulated.
- Frontend: `eslint` clean, `tsc -b` clean, `npm run build` passes.
- **Browser-tested** (Playwright headless Chromium, `scripts/ui_check.py` against the synthetic demo inventory from `scripts/demo_fixtures.py`, 121 drawn cards in 3 batches): **24 of 24 checks pass**: keyboard selection and auto-advance, zoom and magnifiers, undo, state survives a page refresh, finish key, typing in search does not trigger shortcuts, bulk change needs an acknowledgement, empty queue, unknown card (404), session summary, SKU search, card details image, narrow layout, no page errors. Screenshots in `docs/screenshots/` (synthetic images only).
- **Software-tested** identification on Sol (simulated scans of catalog images): new held-out sets test4 (139) and test5 (795) in Fast, Balanced (profile on and off) and Thorough. test5 balanced 82.1% correct, 2 wrong (both since fixed by gate rules); thorough 82.8%, 1 wrong. Details and replays in BENCHMARK_RESULTS.md "Milestone 4".
- Not tested in milestone 4: real review times (no sessions by Patrick yet), physical scans, finish detection on real foil, Stream Deck / Razer Naga mappings on real devices (keys are configurable; device mapping not exercised), any eBay endpoint.

## 2026-12-28 (milestone 3), branch dev/sol-phase0-1

`.venv/bin/python -m pytest -q`: **163 passed** (new: tests/test_recognizer.py, tests/test_corrections.py; regression tests for every wrong automatic match found on dev, test, test2 and test3). Identification benchmarks (software-tested on Sol, simulated scans, no physical scans): see BENCHMARK_RESULTS.md. Headline held-out results: test2 (1,401 cards) 77.8% correct, 0.21% wrong; test3 (699 cards) 75.5% correct without escalation and 77.8% with escalation, 0.14% wrong.

Labels used everywhere in this repo:
- **hardware-tested**: run on the real fi-7160 or against real eBay. *So far: one 2-card fi-7160 batch (physical test 1, 2026-12-29); nothing against eBay.*
- **software-tested**: real code on Sol with real software (real OCR, real catalog, real local model, real HTTP services), with simulated inputs where hardware is missing.
- **simulated**: unit/integration tests with synthetic images, fake drivers, mocked eBay/Ollama.
- **unverified**: written, not exercised.

## 2026-12-28 (second milestone), branch dev/sol-phase0-1

Command: `.venv/bin/python -m pytest -q` (Python 3.12 venv on Sol). Result: **130 passed**. Frontend: `npm run build` passes.

| File | Tests | Kind | Covers |
|---|---|---|---|
| tests/test_pairing.py | 60 | simulated | visual front/back classifier (designs, blue-tinted fronts, identical energy fronts, learned library for English, Japanese and mixed backs); clean 25-card batch; upside-down back; **pages dropped before the manifest**: single front/back at start, middle and end, multiple non-consecutive, consecutive back+front (caught by expected count and by geometry), whole sheet (provisional locations), extra duplicate page, extra blank page, reversed card, resync mode, 10 random-drop runs without driver numbers (no certain mispair) and 10 with driver numbers (no mispair at all, lost sheets exactly identified); driver numbers with gaps keep slots; files lost after the manifest do not cascade; checksum mismatch; unlisted file; jam warning; unreadable manifest; one **documented limitation** test; legacy filename and alternating modes |
| tests/test_publish_safety.py | 19 | simulated | read-only events; selection, confirm, environment and production gates; approval and its clearing; resumable publish; duplicate/timeout protection; front+back uploads; audit log; verified condition IDs; HTTP errors raise; withdrawOffer and no relisting after end |
| tests/test_pipeline_core.py | 23 | simulated | atomic slot allocation (sequential, rollover, 8 concurrent allocators, no duplicate SKU); job queue (dedupe, force, priority, backoff, failure, restart recovery, pause, cancel, transient retries); identification rules on a fixture catalog (match, wrong name, Shadowless tie, valuable printing ambiguity, low-value reprint tie, one-digit correction low vs high value, Japanese pass, EN/JP tie, high-value LLM agreement/disagreement, unknown); pricing recommendations; title limit; no unknown finish; draft requires reviewed condition |
| tests/test_processing.py | 7 | simulated (real queue, pairing and SQLite; fake identifier) | ingest to draft with order and slots (quarantined sheet keeps its slot); restart mid-processing (no duplicate ingest or slots); ingest twice; identify retry; NAS offline then back; session events read-only; tiny first batch without a back library is quarantined |
| tests/test_windows_acquire.py | 6 | simulated (real scan_server code, fake pytwain) | all pages written with driver metadata (the old loop stopped after one); driver drop isolated by document numbers; fallback to duplex order; layout sheet source; cancel keeps pages; expected_sheets recorded |
| tests/test_scan_transfer.py | 8 | simulated (both real FastAPI apps) | verified pull and pairing; scanning batch not pulled; token; resume after network drop; checksum failure; manifest-only file serving; scan error releases lock; refuses without token |
| tests/test_local_vision.py | 5 | simulated | schema request, retries, illegible, upside-down |
| tests/test_smoke.py | 2 | simulated | imports without torch; cloud AI not constructed unless enabled |

## Software-tested runs on Sol

- **End-to-end pipeline (software-tested, simulated hardware):** real `scan_server.py --simulate` fed 12 real card images (benchmark simulated scans) with synthetic backs; real Sol app started the scan via `POST /api/scanner/scan`, auto-transferred, paired, assigned SKUs PKM-B001-R01-0001..0012, identified with Apple Vision OCR + catalog + qwen4, priced and drafted. 10 s total. Result: 6 correct, 0 false positives, 6 to review (variant ties and a Japanese card that a path bug, since fixed, kept from the name table). High-value cards (Zacian V, Pikachu VMAX) were cross-checked by qwen4 automatically. No job failures.
- **Identification benchmark (software-tested):** 133 catalog images, clean and simulated scan; OCR + qwen4: 67/66 correct, 1 low-value false positive, rest uncertain. Details in LOCAL_AI.md.
- **Diagnostics (software-tested, simulated driver):** `diagnose.py --simulate --feed-test`: 17 checks pass, per-page driver metadata reported.
- **Acceptance report (software-tested):** on a simulated 10-card sticker batch with two backs deliberately swapped, the report flagged both swapped positions; single-digit stickers "1" and "9" were not read by OCR (procedure now asks for two-digit numbers; unreadable stickers are listed for a check by eye).
- **Catalog:** TCGCSV refresh (686 sets, English and Japanese) and index build (59,564 cards, 71,855 printings): real; integrity check passed after the 2026-12-28 power outage.
- **Recovery after power outage (2026-12-28):** git fsck clean; three unpushed commits and uncommitted work recovered, compiled, tested (130 passed) and pushed; benchmark results files valid; no partial downloads.

## Earlier milestone (2026-12-28, first)

59 tests and a real server boot on synthetic data; qwen4 read 12/12 names on catalog photos.

## Not tested

- fi-7160 hardware: TWAIN acquisition, PaperStream metadata, duplex order, feed reliability for cardstock, multifeed behaviour (procedure in WINDOWS_HANDOFF.md).
- Any eBay endpoint, sandbox or production (OAuth, Media API upload, bulk calls, publish, withdraw, reprice).
- Visual comparison with catalog images on real scans (disabled in benchmark due to leakage).
- qwen3.6 comparison (memory, see LOCAL_AI.md).
- Frontend for the new queue, inventory and draft endpoints (API only so far).
