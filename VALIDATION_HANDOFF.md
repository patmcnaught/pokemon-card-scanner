# Validation Handoff

# Milestone 4 (2026-12-29): identification refinement, rapid review and inventory workflow

1. **Branch:** `dev/sol-phase0-1` (not merged; merging needs Patrick's approval).
2. **Commits:** `918e42a` (collection profile) to the commit adding this section, 16+ commits after `b1798bc` (Codex's M3 review point). Key: `918e42a` collection profile and removal of the back inference, `f247ae1` shared metrics, `08eaead` review backend, `0e46f69` review UI, `744bee9` deferred finish, `c830f18` supplemental photos, `2ac7b39` thorough second pass, `b1a8c2d` high-value name-only rule, `e739cfb` Classic Collection reprint rule.
3. **Phase:** milestone 4, on Sol only. No Windows PC, scanner, physical cards or eBay involved.
4. **Summary:** owner-confirmed World Championship exclusion as a reversible setting; processing.py no longer infers a standard back from pairing; one metrics implementation (test3 printing-known corrected from 277 to 264); Fast, Balanced and Thorough modes with a second pass that never rescans; keyboard-first review workspace with undo, sessions and measured active time; economic priority and deferred finish questions; dashboard; inventory browser and storage map; supplemental photos; LAN access guard; two new held-out sets; two gate rules from the test5 errors; evaluation models removed (36.1 GB).
5. **Files:** new `app/services/{collection_profile,id_metrics,review}.py`, `app/routers/{review,workspace}.py`, `web/src/m4/*`, `scripts/{demo_fixtures,ui_check,review_buckets,physical_dataset}.py`, `tests/test_{collection_profile,id_metrics,review}.py`, COLLECTION_PROFILE.md, REVIEW_WORKFLOW.md, INVENTORY_WORKFLOW.md, HUMAN_EFFORT_METRICS.md, `docs/screenshots/`. Changed `recognizer.py` (profile, modes, second pass, gate rules), `processing.py`, `identify_pipeline.py`, `inventory.py` (configure, move, remove), `main.py` (access guard, routers), `database.py` and `visual_match.py` (path overrides for the demo), `catalog_index.py` (search), `benchmark_v2.py` (modes, recompute, provenance), `build_benchmark.py` (`--any-bucket`), `web/src/main.tsx` (new shell; the legacy screen is still reachable).
6. **Decisions:** DECISIONS.md entries marked (M4).
7. **New dependencies:** none in Python or npm. Playwright is used only by `scripts/ui_check.py` through `uv run --with playwright` (not a project dependency). Models removed: qwen3-vl:30b and gemma3:27b (authorized); no model added.
8. **Database:** new tables `review_sessions` and `review_actions` (additive, created on start); new settings keys `collection_profile`, `economics`, `processing_mode` and the storage layout; card `details` gains `phash`, `location_history`, `invalidations`, `prediction_original`, `review_selection`, `photos`. No existing column changed. Reversal: stop the app, back up `data/scanner.db`, then `DROP TABLE review_actions; DROP TABLE review_sessions; DELETE FROM settings WHERE key IN ('collection_profile','economics','processing_mode');` (the JSON fields in `details` are ignored by earlier code).
9. **Tests executed:** pytest 207 passed; eslint, tsc and build clean; 24 of 24 browser checks; benchmarks test4 and test5 in all modes plus profile off; replays of every new gate rule on calib, test2, test3, test4 and test5.
10. **Results:** test5 (795): balanced 82.1% correct with 2 wrong (both fixed since; replay with the fixes about 80% correct, 0 wrong on the recorded signals), thorough 82.8% with 1 wrong (fixed since). Resolved automatically or with one confirmation 95.5% (balanced). The World Championship profile adds 1 correct match and no errors on test5. The thorough second pass was accepted on 21 cards, all correct. Tables in BENCHMARK_RESULTS.md "Milestone 4".
11. **Known limitations:** simulated scans only; test5 informed two gate rules after use, so the next gate change needs test6; real review times not measured; finish cannot be determined from static scans (no claims made); Stream Deck and Naga mappings are configurable key bindings, not tested on devices; reader nondeterminism moves a few cards per run.
12. **Unresolved:** retrieval when the number is not read (largest source of catalog searches); stamp-level discrimination; real finish evidence; the ~59k full reference library (deferred, licences unclear).
13. **Security:** zero cloud inference; services bind to localhost or LAN, access guard rejects public addresses, `APP_TOKEN` optional; scanner probe off by default; screenshots use drawn synthetic cards; `data/` stays gitignored.
14. **Data integrity:** review actions store before and after snapshots and are undoable; an identity change clears price, draft, approval and suggested price and re-prices; undo never restores an approval; listed cards cannot change identity from review; confirmed or manual identities are never overwritten by a second pass; SKUs are permanent and moves are recorded; identification confirmation is separate from publishing approval.
15. **External integrations to test:** none new. eBay untouched; no listings created, revised or ended.
16. **Validation instructions:**
```bash
git checkout dev/sol-phase0-1
uv run -q --no-project --python 3.12 --with pytest pytest -q -p no:cacheprovider tests/   # 207 passed
cd web && npx eslint . && npx tsc -b && npm run build && cd ..
python scripts/demo_fixtures.py --force          # synthetic inventory in data/demo
SCANNER_DB_PATH=data/demo/scanner.db CATALOG_IMAGES_DIR=data/demo/catalog_images CATALOG_IMAGES_OFFLINE=1 \
  PROCESSING_ENABLED=false LOCAL_VISION_ENABLED=false WATCHER_ENABLED=false \
  .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 9010 &
uv run --no-project --with playwright python scripts/ui_check.py --base http://127.0.0.1:9010   # 24 checks
python scripts/benchmark_v2.py recompute         # shared metrics over all stored results
python scripts/review_buckets.py data/benchmark2/results/r-vis-llm-esc-balanced_test5_sim_795.json
```
Review focus: (a) `Recognizer.gate` with `profile_excluded`: can an exclusion alone make a candidate win? (b) `ReviewService.act` and `undo`: any path where an identity change leaves a stale price, draft or approval, or undo restores an approval; (c) `finish_deferred`: can a card worth listing individually be deferred? (d) `access_guard`: any way to reach the API from a public address; (e) whether any M4 threshold was tuned on held-out data beyond the two documented post-test5 rules.
17. **Next steps:** physical acceptance test (WINDOWS_HANDOFF.md) and real review sessions to measure effort; test6 before any further gate change; retrieval when the number is not read; stamp and finish evidence from real scans; eBay sandbox.

---

# Milestone 3 (2026-12-28): identification accuracy

1. **Branch:** `dev/sol-phase0-1` (not merged).
2. **Commits:** from `dbe9a4c` (failure analysis) to the commit adding this section; key: `18ae8f0` identification levels / no low-value shortcuts, `cc052cb` replayable gates, `9175dab` corrections, `ed506cf` escalation, `25e9e18` World Championship back rule, plus defect fixes after each held-out set.
3. **Phase:** milestone 3 (identification accuracy), on Sol only; no Windows, scanner or physical cards involved.
4. **Summary:** multi-stage recognizer (region OCR, catalog candidates, Apple feature print + SIFT visual matching, constrained local-model choice with qwen3-vl:32b escalation, calibrated replayable gates); three decision levels; manual correction system with a confirmed-reference library; independent 1,253 + 1,401 + 699 card benchmarks with grouped, verified-disjoint splits.
5. **Files:** new `app/services/{recognizer,visual_match,corrections}.py`, `scripts/{build_benchmark,scan_sim,benchmark_v2,benchmark_table,analyze_failures,visual_engine_eval,llm_choice_compare,check_benchmark_isolation}.py`, `tests/test_{recognizer,corrections}.py`, IDENTIFICATION_ACCURACY.md, BENCHMARK_RESULTS.md; changed `identify_pipeline.py`, `catalog_index.py` (HP, name normalization), `local_vision.py` (constrained choice, per-model caps), `processing.py`, `publish_guard.py`, `listing_draft.py`, routers, `main.py`.
6. **Decisions:** DECISIONS.md entries marked (M3).
7. **New dependencies:** none in Python. New local models pulled (disk): qwen3-vl:32b 20 GB (used), qwen3-vl:30b 19 GB and gemma3:27b 17 GB (evaluated, not used; can be removed with `ollama rm`).
8. **Database:** new tables `corrections`, `confirmed_references` (additive). Catalog index rebuilt with HP and a corrected name normalization (`python -m app.services.catalog_index build`).
9. **Tests executed:** `pytest` (163 passed); benchmarks on dev 453, calibration 409, test 391, test2 1,401, test3 699 cards (simulated scans and clean images).
10. **Results:** held-out test2 77.8% correct, 0.21% wrong (precision 99.73%); test3 77.8% correct with escalation (English 85.8%), 0.14% wrong (precision 99.82%), 2.3 s mean per card (0.75 s without escalation). Full tables in BENCHMARK_RESULTS.md.
11. **Known limitations:** below the 90% coverage and 10% review targets; no physical scans; Japanese same-source; pattern-variant cards under-represented; sub-0.5% error not statistically proven; World Championship back assumption unverified; original dev/calib/test splits overlap by 4 to 7 base names (test2/test3 clean).
12. **Unresolved:** stamp-level discrimination (largest remaining review bucket); basic energy; end-to-end throughput with concurrent jobs not measured.
13. **Security:** no cloud inference; benchmark images and results stay in gitignored `data/` (image licences unclear: TCGCSV calls card images a grey area; pokemontcg.io states no terms).
14. **Data integrity:** corrections keep the original prediction; confirmed references only support their own product; publishing still blocked until product, printing/finish and condition are confirmed.
15. **External integrations to test:** none new; eBay untouched; no listings created or modified.
16. **Validation instructions:**
```bash
git checkout dev/sol-phase0-1
.venv/bin/python -m pytest -q                                    # 163 passed
python -m app.services.catalog_index build                         # after app.catalog refresh
python scripts/build_benchmark.py                                  # local only; refuses to overwrite existing sets
python scripts/check_benchmark_isolation.py
python scripts/benchmark_v2.py run --configs r-vis-llm-esc --split test3 --variant sim
python scripts/benchmark_v2.py calibrate --run data/benchmark2/results/<calibration run>.json
```
Review focus: (a) `Recognizer.gate`: find a signal combination that accepts a wrong product without two independent agreeing signals; (b) `candidates()`: any path where the true product is silently excluded (the Garchomp case showed how a missing catalog total made a promo look unique); (c) whether any threshold or rule was tuned on held-out data rather than the calibration split (DECISIONS.md "Held-out sets are used once"); (d) `corrections.py`: a correction must never change another product's references.
17. **Next steps:** physical scan benchmark and recalibration; stamp detectors for the frequent tie competitors; back-image evidence; basic energy as a bulk category; optional full-catalog image index (needs approval).

---

Three milestones on one branch; the newest is first. Windows/physical steps for Codex are in WINDOWS_HANDOFF.md.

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
