# Validation Handoff

# Milestone 12.1 (2027-01-02): CardEdge Experiment 2, synthetic-to-real generalization (branch `dev/cardedge-v1` only)

Worktree `~/Projects/pcs-cardedge`, started from `772c478`.

**Boundaries kept:**
- Nothing deployed; no preview started; no instance on 8420 to 8424 touched (read-only HTTP checks only).
- No scanner access, and no live data, inventory, ScannerLink or ingest folder changed.
- Nothing trained on real scans; no pretrained weights or outside images; no cloud or paid compute.
- The 41 reserved cards were not accessed. The M10 cards were used read-only, as regression evidence.
- Experiment 1's code, checkpoints, exports and reports are unchanged.

Labels: simulated (synthetic) and hardware scans read only (real development replay, no ground truth).

**Commits** (in order):
1. `2ffc8b8` forensics, research, generator v2, trainer, plan
2. `854c818` plan amendments after two Qwen4 critiques, tests
3. `d37e5fa` evaluation, analysis, report and hybrid tools, annotation plan
4. `c33a16d` screening results
5. `3a32d2e` figures and interval analysis
6. `ba8f992` Stage 2 results
7. `e6f4f84` report extensions
8. `2139f00` final results and the hybrid full-art rule
9. the final documentation commit (see `git log`)

**What to review**
1. CARDEDGE_EVALUATION.md (top): the four kinds of evidence kept apart, every candidate, targets, weaknesses.
2. CARDEDGE_EXPERIMENT_2.md:
   - section 2: why Experiment 1 failed;
   - sections 7.2 to 7.9: results;
   - section 8: hybrid;
   - section 6.2: the one post hoc amendment (stricter only).
3. The private HTML report, `~/pcs-private/cardedge/exp2/reports/final/report.html`: real overlays (original, v2, M0, F1, hybrid), learning curves, coverage and calibration curves, strips, distributions, examples, audits.
4. The audit crops in `~/pcs-private/cardedge/exp2/audit/`: F4 confidently wrong on Mega Gardevoir ex; the Mewtwo ex 157/128 full-art frame.
5. CARDEDGE_RESEARCH.md and CARDEDGE_ANNOTATION_PLAN.md (section 9: what to annotate first).

**Results in one paragraph:** Experiment 1 failed on real scans mainly because generator v1 tied each card family to a narrow colour and texture template. Real near-black backs and dark sparkle fronts were read as art; grayscale input alone lifted M0 from 46 to 120 real axes. Generator v2 samples appearance independently. On one shared data stream, every v2 model measures 161 to 164 of 176 real development axes, against 45 for M0 and 134 for centering-v2. The input representation barely changes real coverage, but colour-free inputs are far less safe under shift. **F1** (M0's architecture and Lab input, generator v2, 25,000 steps) was selected by the pre-registered rules:
- real: 163 axes (82 and 81 per batch), 77 of 78 repeat pairs within the stated uncertainty;
- replicate: an independent seed measures 162;
- final synthetic test: eligible coverage 98.3%, MAE 0.051, p95 0.143 points, 0 of 236 full-art axes measured;
- every aspirational real and synthetic target is met.

**Physical accuracy is not known.** Agreement with centering-v2 is not truth, and the development cards drove the selection.

**Open issues:**
- consistent 1 to 2 point differences from v2 on 6 cards;
- a real full-art card whose frame every v2 model measures (now sent to review by the conservative hybrid);
- the runner-up F4 was confidently wrong on one real scan;
- intervals are too narrow out of distribution (81.9% inside 95%).

**Checks**
- App suite: 555 passed, 4 skipped (unchanged from Experiment 1).
- Training suite: 52 passed (Experiment 2: 15 tests in `test_exp2.py`, 7 in `test_hybrid.py`).
- ONNX to OpenCV DNN parity at most 2.7e-5 for every candidate (tolerance 1e-4).
- The new evaluation path reproduces Experiment 1's M0 exactly (22 and 23 real axes).
- Synthetic set isolation audit passed.
- No private files, card images, checkpoints or credentials in Git (verified before the final push).
- Training time: 6.2 of 14 hours.

**Decisions for Patrick**
1. **Isolated preview:** build one (a separate instance and database, not 8420 to 8424) showing F1 through the conservative hybrid beside centering-v2? Every CardEdge number would be labelled unverified, and no grading decision would rely on it. Recommended as a review aid only (details in the final summary).
2. **Full-art frames:** should centering on full-art cards with an art-coloured frame (Mewtwo ex 157/128) use that frame, or always abstain?
3. **References:** approve the annotation plan for after the scanner repair, starting with CARDEDGE_ANNOTATION_PLAN.md section 9 and then the 41 reserved cards.
4. **Optional extra compute (7.8 hours of budget left):** more seeds or a generator ablation would tighten the evidence, but more synthetic training is unlikely to raise real coverage.

# Milestone 12 (2027-01-01): CardEdge v1, Experiments 0 and 1 (branch `dev/cardedge-v1` only)

Worktree `~/Projects/pcs-cardedge`. Design v0.4 approved by Patrick. Nothing deployed, no preview started, no instance on 8420 to 8424 touched, no scanner access, no live data changed, no pretrained weights or outside images used. Label: simulated (synthetic) and hardware scans read only (real replay, no ground truth).

**Commits** (in order): `94c8055` shared geometry; `1e56c6d` generator, model, decoding; `76c217c` Experiment 0 complete; `8186052` loader fix and evaluation tools; `3f58b0e` inference interface and integration doc; `00c4429` decoding rules frozen before the test; `4a15160` temperatures and design record; final documentation commit (see `git log`).

**What to review**
1. CARDEDGE_EVALUATION.md sections 1 and 8: the verdict and the Experiment 2 proposal.
2. The HTML report: `~/pcs-private/cardedge/evaluations/exp1/report/report.html` (training curves, tables, visual comparisons; synthetic only).
3. The private real-scan sheets: `~/pcs-private/cardedge/replay/sheet-dev-141349.png` and `sheet-dev-165012.png`.
4. The synthetic contact sheets in Git: `docs/cardedge/synthetic_cards.png` and `synthetic_strips.png`.

**Results in one paragraph:** CardEdge-M0 (1,380,579 parameters) trained for 800,000 strips in 1 h 52 min. On the synthetic test it measures 94.9% of axes with a mean error of 0.081 and a p95 of 0.096 points (centering-v2: 54.0%, 0.397, 0.747). Modern front top/bottom coverage is 93.1% (v2 55.9%), and every full-art side abstains. It takes energy banners for the border (52 of 53 confidently wrong), and refinement makes it worse. On real scans it measures only 22 to 23 of 88 axes (v2 66 to 68), because it does not recognise real borders. **Not ready for a preview.**

**Checks**
- App suite: 555 passed, 4 skipped, after the geometry refactor and at the end.
- Training suite: `cd training && .venv/bin/python -m pytest -q`, 30 passed.
- centering-v2 is bit-identical on 16 synthetic, 88 development and 36 M10 sides (golden test `tests/test_card_geometry.py`).

**Rollback:** revert `94c8055` to restore the original `centering.py` (outputs are identical either way). Delete `app/services/cardedge/`, `training/` and `~/pcs-private/cardedge/` to remove everything else (CARDEDGE_INTEGRATION.md).

**Decisions for Patrick**
1. Approve Experiment 2 with the scope in CARDEDGE_EVALUATION.md section 8: closing the synthetic-to-real gap first. A second training run needs your approval.
2. Keep refinement out of the default path, and base the combined rule on the network lines.
3. Whether to merge the shared-geometry refactor (`94c8055`) into the main line independently of CardEdge. It changes no output.

# Milestone 11 (2026-12-31): identification accuracy, physical reconciliation, collection intelligence

Branch `dev/sol-phase0-1`. Commits: `448378b` (reconciliation v2, back-surface fingerprint), `49fbb32` (premium protection, correction dataset), `4b00827` (scale, analytics, visual-only identification), `020fcbe` and `3c77462` (surface only supports a match, cohort margin), `aab5441` (Collection and Corrections pages, calibration fail-closed, recovery tests), `5bd0b98` and `531bcc4` (visual-only threshold), `cc55b74` (printing panel, browser checks), `66e19f9` (background refresh, docs), and the docs commit after it.

**What was and was not touched:**
- The fi-7160 is offline (broken USB connector); nothing touched the scanner, ScannerLink or the Windows side.
- 8420, 8421, 8422 and 8423 were not modified or restarted. **8421 still runs `30faf6d`**, so milestone 11 is not deployed there (section 10).
- No live inventory, setting, SKU, reservation or calibration reference changed. No eBay calls, no uploads.
- Real scans were only read; private results are in `~/pcs-private/m11-*` (outside Git).
- A new isolated preview with synthetic data runs on **8424** (section 9).

## 1. Baseline and evaluation (frozen)

- **New held-out set test6:** 882 cards (791 English, 91 Japanese), built with `scripts/build_benchmark.py --fresh-holdout --any-bucket --seed 2031`. Its base names were never used in any earlier set. It was measured once before and once after, with no per-card inspection in between.
- **Earlier result files are untouched.** The baseline runs are in `data/benchmark2/results/` (`r-vis-fast_{dev,calib,test6}_*`).
- **Tables:** `scripts/id_eval.py` produces them, covering automatic, correct and incorrect rates, top-1/3/5, unresolved, manual intervention, time, and breakdowns by generation, layout and rarity.

| Metric (fast mode, no language model) | dev before | dev after | calib before | calib after | **test6 before** | **test6 after** |
|---|---:|---:|---:|---:|---:|---:|
| Correct automatic % | 62.7 | 66.4 | 59.2 | 64.8 | 71.7 | **74.4** |
| Incorrect automatic (cards) | 3 | 3 | 3 | 3 | 2 | **2** |
| Automatic identification % | 63.4 | 67.1 | 59.9 | 65.5 | 71.9 | 74.6 |
| Top-1 / top-3 / top-5 candidate % | 78.6 / 84.1 / 86.5 | same | 77.3 / 85.1 / 87.8 | same | 82.5 / 87.1 / 90.2 | same |
| Unresolved % | 36.6 | 32.9 | 40.1 | 34.5 | 28.1 | 25.4 |
| Manual intervention % (identity or exact printing) | 71.7 | 70.6 | 75.6 | 72.9 | 70.4 | 69.7 |
| Seconds per card, mean | 0.84 | 0.94 | 0.87 | 0.93 | 0.94 | 0.84 |

**Other checks:**
- **test5 regression check** (the M8 held-out set): 541 to 563 correct, 0 wrong in both.
- **Physical scans**, fast mode, on both real 22-card batches: 19 of 22 correct to 21 of 22, 0 wrong. Thorough passes dropped from 2 to 0, and time per card from 2.1 to 2.5 s down to 1.5 to 1.6 s.

The three dev and calib "wrong" answers are Basic Energy cards whose benchmark image prints "SVE EN 003" while the truth is the identical Mega Evolution Energies product. That is a ground-truth ambiguity (IDENTIFICATION_ACCURACY.md).

## 2. Identification

- **New:** visual-only acceptance when neither the number nor the name was read. It needs a strong, clearly separated visual match at the existing calibrated confirmation strength. It never applies when a stamped, reprint, anniversary or same-name candidate is present, or when the card could be worth $50 or more.
- **Result:** dev +17, calib +23, test6 +24 correct cards, with 0 new wrong answers.
- **The 90% target is not reached (74.4% held-out).** On about 10% of held-out cards the true card is not in the top five candidates, and most remaining manual work is the exact printing (finish). Details, and the approaches not adopted with reasons, in IDENTIFICATION_ACCURACY.md.

## 3. Premium and variant protection

- **Cross-set variants:** same-card special releases in other sets (Cosmos Holo blister exclusives, prerelease and Pokemon Center stamps, Prize Pack, Classic Collection) now hold bulk and lot routes until a person confirms. 3,230 catalog card groups span sets; before, only same-set parallels were checked.
- **Printing panel:** Review shows "Product identified / Exact printing not established", with every plausible printing and its reference value.
- **Tags and texture:** tags come from catalog metadata only; texture is never claimed from a scan.

## 4. Physical fingerprinting (calscan-v2), details in PHYSICAL_FINGERPRINTING.md

- **Feed position is no longer proof.** It is a 0.5 tie-break for candidates that fit the order of independently supported matches. An automatic "existing" match needs identity plus borders on 5 or more edges, or 4 with a matching back surface, and no rival or twin.
- **New back-surface fingerprint:** on real rescans it scores 0.62 to 0.80, against at most 0.55 for all 462 different-card pairs. Every card picks its own rescan first (22 of 22).
- **The surface only supports or stops a match,** with a 0.14 cohort margin against blur. It never rejects a candidate.
- **Unidentified rescans** are compared by artwork.
- Competing matches, margins, surface scores and feed-order consistency are shown on every row.

## 5. Offline rehearsal of the 63-card test (100 trials)

**Stack:**
- 22 existing cards: inventory is the real 165012 scans, and the stack uses augmented copies of the real 141349 scans.
- 10 real unseen cards and 31 synthetic unseen cards (6 copies of inventory products, 2 duplicated products), plus synthetic inserts.

**Scenarios:** same order, reversed or partly reordered repeat scans; 0 to 3 cards missing and 0 to 2 added; double feeds.

| Result | First pass | Repeat scan |
|---|---|---|
| Existing cards matched correctly | 2,158 of 2,189 (98.6%) | 4,708 of 6,119 (76.9%) |
| False existing matches / wrong physical copy | 0 / 0 | 0 / 0 |
| Missed existing, proposed correctly as "possible" | 31 | 1,411 |
| Missed existing, classified unseen or unresolved | 0 | 0 |
| Unseen classified unseen | 3,078 of 4,090 (978 unresolved: not identified in fast mode) | |
| Validation leakage | 0 | 0 |
| Time per trial (about 126 scans) | mean 13.2 s | |

**Without the back surface** (same trials, `--no-surface`):
- **First pass:** 1,793 of 2,189 (81.9%). The surface adds 16.7 points on genuine physical rescans, with 0 false matches in both.
- **Repeat scan:** 4,803 of 6,119 without it. Synthetic backs lose their detail under augmentation, so the surface stops some automatic matches there; those cards go to "possible", never to a wrong match.

Only the inventory comparisons of the 22 cards are independent physical evidence. Repeat observations are augmentations of one scan, and synthetic cards carry synthetic backs and soft borders, which is why many of them end as "possible". The expected count (22) is never used.

## 6. Corrections and learning (CORRECTIONS_AND_LEARNING.md)

- **Recorded:** every identity, edition or printing correction, with the prediction, ranked candidates, confidence, evidence, algorithm, scans with SHA-256, corrected identity and printing, reason and time.
- **Lifecycle:** recorded, then verified, then development set, never validation. Undo revokes.
- **Replay:** `scripts/correction_replay.py` scores any recognizer on the examples, on a database copy.
- **No automatic retraining.** Page: Corrections (`g l`).

## 7. Collection intelligence

- **Collection page** (`g o`): physical cards, unique products, duplicate copies and duplicate value, cards needing a person, possibly valuable unresolved cards, grading candidates.
- **Value:** owned reference value (resolved only), estimated net (labelled an estimate), and held floor (not in the total).
- **Breakdowns:** sale routes, value bands, condition, rarity, sets with completion from the catalog, duplicates, highest-value confirmed cards.
- **Drill-down:** every metric opens its cards (paged, sortable); a row opens the card, and Esc closes.
- **Values:** all come from the shared valuation service. Unresolved variants and candidate ranges are flags, never added.

## 8. Performance and scale (COLLECTION_SCALABILITY.md)

Same synthetic databases, before (`49fbb32`) / after (`cc55b74` plus background refresh), seconds:

| Measure | 10,000 cards | 100,000 cards |
|---|---|---|
| Dashboard, repeat / right after a card change | 1.47 / 1.47 to **0.001 / 0.10** | 15.5 / 15.5 to **0.001 / 0.04** |
| Dashboard, first after start (cold) | 1.55 to 1.80 | 16.0 to 18.6 |
| Review queue, repeat / after a change | 0.86 / 0.86 to **0.007 / 0.30** | 9.04 / 9.04 to **0.007 / 2.59** |
| Inventory text search | 0.23 to **0.018** | 2.40 to **0.138** |
| Collection analytics, first / repeat (new) | 1.60 / 0.003 | 11.0 / 0.003 |
| Memory (MB) | 343 to 439 | 1,594 to 2,283 |

Browsing at 10,000 cards is responsive: repeat calls take milliseconds and searches about 20 ms. Still slow: first computations after a start, and memory at 100,000 cards (COLLECTION_SCALABILITY.md).

## 9. Preview on 8424 (isolated, synthetic)

- **What it is:** an isolated clone at `66e19f9` in `~/pcs-private/preview-m11/app`, serving a synthetic 10,000-card inventory of real catalog products. There are no images, scanner, eBay or language models.
- **Start:** `~/pcs-private/preview-m11/run.sh`.
- **Access:** open `http://192.168.1.18:8424/?token=<APP_TOKEN>` once from the LAN (the token is in `~/pcs-private/preview-m11/preview.env`; loopback needs no token).
- **Screenshots** (synthetic): `docs/screenshots/m11-*.png`.

## 10. Deploying milestone 11 to 8421 (when you approve)

Same procedure as the c3ca327 and 30faf6d deployments (memory of the supervisor mechanics in the M10 section 0):
1. Confirm no batch is arriving and no jobs are active.
2. Back up `scanner.db` (online backup, integrity check), `data/` with SHA-256, the served `web/dist`, the calibration store and the launch environment, into `~/pcs-private/deploy-8421-<commit>.<time>/`. Write `rollback.sh` to `30faf6d`.
3. Build the frontend into a staging folder, then swap it into `web/dist` and check out the commit in the checkout.
4. Stop the 8421 process and let the Windows supervisor restart it (about 10 s).
5. Verify: the 22 records, SKUs, slots and settings identical; integrity ok; the calibration page empty; ports 8420 to 8423 answering.

**Schema changes applied on first start** (additive, with a backup first):
- a `rev` column on cards, with update triggers;
- `data_version`, `calibration_registry`, `id_corrections` and `id_correction_replays`;
- an index on storage slots.

## 11. Exact physical procedure for the 63-card batch (when the scanner is repaired)

Unchanged from the milestone 10 owner procedure (section 5 of the "physical calibration scans" section below), with these differences:
- **Repeat-scan order is a help, not a requirement.** A different, reversed or partly missing order no longer risks a wrong match; it only leaves more cards as "possible".
- **Evidence shown:** rows show the back-surface evidence and the margin over the next record. Confirm "possible" rows where the proposed record and the evidence agree; mark unseen otherwise.

**Steps:**
1. Replace the USB connector; switch the fi-7160 on and open PaperStream on the Windows PC.
2. Open the 8421 dashboard (through the tunnel, normally `http://localhost:8421` on the PC), then **Calibration scans** (`g p`). If milestone 11 has been deployed, the page shows surface evidence; with `30faf6d` it works as before.
3. **First pass:** about 21 cards per load, 3 loads, the same way up as normal batches. Type the count in "sheets", then press **Start calibration scan (600 DPI duplex)**, not the Dashboard's Start scan. Wait for `reconciled` before the next load. Keep the output piles in order, labelled 1 to 3.
4. **Check each load:** `reconciled`, "21 of 21" sheets, Quarantined 0, Missing 0, Checksums ok. Inventory still 22 cards; no new inventory batch.
5. **Review "possible" rows:** confirm a match only where identity and borders or surface agree; mark unseen otherwise. Leave unresolved cards alone.
6. **Repeat scan:** choose **Repeat scan (same order)** and feed the same loads in the same order and orientation if you can. The repeat-scan consistency panel fills in.
7. Press **Export report (private)**. The export, together with the private rehearsal and fingerprint data, is what milestone 12 should tune on. Inventory cards are development; unseen cards are validation.

## 12. Decisions for you

1. **Deploy milestone 11 to 8421?** It changes how repeat scans are matched (safer), adds the Collection and Corrections pages, and applies the schema additions above. Deploy before the 63-card test so the fingerprint evidence is recorded.
2. **Confirmed-reference library.** Since milestone 2, confirming or correcting a card adds its scan as a visual reference for that product. It is live learning from owner-verified identities. Keep it, or switch it off until corrections are evaluated through the new replay?
3. **Visual-only acceptance in production.** Measured on simulated sets and your 22 cards. Accept as is, or hold it behind a setting until the 63-card test?
4. **Eevee 074/131** (position 12): the exact product is still unconfirmed, so it stays unverified in every benchmark.
5. **Preview 8424:** keep it running, or stop it when you have looked.

## 13. Limitations

- **Identification:** 74.4% held-out (fast mode), below the 90% target. Candidate generation (reading number and name) limits about 10% of cards, and exact printing (finish) drives most manual work. Balanced and unattended modes with local models were not re-measured.
- **Back surface:** measured on one scanner on one day. The cohort gap is thin (0.152 vs 0.136), so it supports matches only. A repaired scanner or a new cable could change sharpness: check a few known cards first.
- **Rehearsal:** synthetic unseen cards have synthetic backs and soft borders, and repeat observations are augmentations, so the physical test is the real measure.
- **Scale:** cold computations still take seconds at 50,000 cards or more (see section 8). Memory at 100,000 cards is about 2 GB per process.
- **Foil and texture:** never detected; tags are catalog metadata.

---


# Milestone 10 (2026-12-31): physical calibration scans, isolated from inventory

Branch `dev/sol-phase0-1`, commit `30faf6d` (implementation) and the docs commit after it; **running on the scanner-connected 8421 since 13:56**. Nothing was scanned on the real scanner and nothing was published. 8420, 8422 and 8423 were not touched.

## 1. Inventory protection (before any change)

- **The 22 inventory records** (batch `batch-20261229-165012`) were inspected: all 22 original front and back scans are present, and their SHA-256 hashes are recorded. No grading reservations, decisions or centering references exist yet. There is 1 confirmed reference and 2 review actions.
- **Backup, verified,** in `~/pcs-private/deploy-8421-calscan.20261231-134022/`: `scanner.db` (online backup, integrity ok), `data/` (328 files, SHA-256 verified), `previous-dist/`, and `frozen-inventory.json` (every record with identification, catalog entry, details, scan hashes, settings, corrections, confirmed references, review actions, reservations and references). Also `baseline.json` (fingerprint), `8421-launch.json` (exact launch settings) and `rollback.sh` (back to `c3ca327`; the database is kept unless `RESTORE_DB=1`).
- **After deployment the inventory is identical:** the same 22 records, SKUs, storage slots, details and settings, the same counts in every table, and database integrity ok.

## 2. Calibration scan mode (how it stays out of inventory)

- **Start:** a new page, **Calibration scans** (`#/calscan`, key `g p`), starts a 600 DPI duplex scan through the existing Windows scanner connection. The batch id the scan server returns is registered at once as a calibration batch, in its own store (`~/pcs-private/scanner-link-test/calibration/`: `calibration.db`, `registry.txt`, `scans/`). If registration fails, the scan is cancelled at once.
- **Transfer and processing:** the transfer job pulls registered batches into the calibration `scans/` folder, never the inventory scan folder, writes a marker file and queues calibration jobs (`cal_ingest`, `cal_process`, `cal_reconcile`), never `ingest`.
- **Refusal at every layer:** inventory `ingest` skips calibration batches. The inventory database refuses to create a session from a registered batch id (by session id or folder name), from a folder inside the calibration folder, from a marked folder, or from images in one, whichever route asks. The old "create session from folder" API refuses before writing anything.
- **Calibration cards:**
  - They get ids `cal-<batch id>-<feed position>` (position 1 = the first card fed), with front and back paths and the SHA-256 checked against the scanner manifest.
  - They get no SKU, no storage slot (the slot counter is never read or advanced), no price, no draft and no eBay record.
  - They live only in the calibration store, which no inventory, listing or eBay code reads.
  - Original images are never moved or changed.
- **Per card:**
  - identification with the same recognizer, writing its working files into the calibration folder, with a thorough second pass for unresolved cards;
  - centering-v2 on both sides;
  - condition measurements without a model.

## 3. Reconciliation with the 22 inventory cards

- **Matching:** one to one (Hungarian assignment) across the whole run, against the inventory records and against cards of earlier runs. Signals:
  - catalog product;
  - set and collector number;
  - front image similarity (SIFT inliers on the deskewed card and a perceptual hash);
  - border geometry: eight border widths and the cut size, in both 180 degree orientations;
  - for a repeat scan, the same feed position.
- **Geometry, tuned on real scans:**
  - The same card scanned twice differs by at most 0.127 mm per border, 0.03 mm on average and 0.11 mm in cut size.
  - Three physical copies of Mega Gardevoir ex differ from each other by 0.199 mm or more.
  - The match rule (4 or more borders, mean 0.035 mm, largest 0.13 mm, cut 0.12 mm) passes 22 of 22 same-card pairs and 1 of 462 pairs of different cards.
  - Two copies of one product are never assumed to be one card: a clearly different cut makes the scan a different physical copy.
- **Classes:**
  - **Existing card** (automatic): same product, set and number or artwork, 5 or more borders agree, and no other record or scan fits as well. Or, in a repeat scan, the same feed position as the first-pass scan.
  - **Possible match**: a person confirms. Too few borders were measurable (full art), another record fits too, or identity is not confirmed.
  - **Previously unseen**.
  - **Unresolved identity**.
  - Each card shows its evidence and competing matches.
- **Decisions:** a person's decisions (confirm match, same card, mark unseen, clear) are stored with the calibration data and override the automatic result. Nothing is merged and inventory is never changed.
- **Dataset:**
  - Cards matched to inventory are development (`inventory:<card id>`).
  - Unseen cards and their repeat scans are validation (`physical:<cal id>`).
  - Possible and unresolved cards are excluded until resolved.
  - Front, back and repeat scans of one physical card share a group. Confirming a first-pass card carries to its repeat scan.
- **Report:**
  - physical cards scanned, pairings, identification rate, existing, possible, unseen and unresolved counts;
  - centering coverage by side and axis, measurement confidence, condition suggestions;
  - cards needing manual calibration, inventory records not confirmed, and repeat-scan consistency (identification, feed position, condition, centering differences);
  - a private JSON export.

## 4. Verification

- **pytest 525 passed.** New `tests/test_m10_calscan.py` (6, synthetic):
  - routing to the calibration folder next to a normal batch;
  - ids, checksums, no SKU, slot, price or draft, and the inventory snapshot unchanged;
  - refusal by ingest, by the database (id, folder, marker) and by the sessions API, with normal sessions still working;
  - the scan cancelled when registration fails;
  - reconciliation: the same card fed the other way round, another copy of an inventory product, a new card, an unidentified card;
  - repeat scans with groups;
  - a person's decisions;
  - the geometry rules.
- **Browser:** ui_check_grading 52/52 on 4 runs, ui_check 25/25 and ui_check_ops 24/24, against the deployed build.
- **Rehearsal on Sol with real scans**, before any physical use. The real scan server code ran in simulate mode with 32 real sheets in a shuffled order: the 22 inventory cards as first scanned on Dec 29 (`batch-20261229-141349`) and 10 held-out cards (`batch-20261229-113415`). A scratch server ran the new code on a copy of the 8421 database and data, with the real recognizer, unattended mode and auto transfer. The scans were started by clicking the new page in a headless browser.
  - **First pass:** pairing 32/32, identification 32/32, checksums ok; 18 existing cards matched to the right record and all 10 unseen cards recognised. The 4 full-art cards (Mewtwo ex, two Mega Gardevoir ex, Arceus V; only the 4 back borders measurable) were proposed for confirmation, each pointing at the right record. **0 wrong matches.** Centering coverage: front L/R 21/32, front T/B 14/32, back L/R 31/32, back T/B 32/32. About 2 minutes from scan start to reconciled.
  - **Repeat scan in the same order:** 32/32 correct or correctly proposed, groups and splits kept, repeat consistency 28 of 28 (the simulator replays identical images, so the centering differences are 0 there; a real rescan will differ). Confirming a first-pass card carried to its repeat scan.
  - **Isolation:** the rehearsal inventory stayed identical (records, SKUs, slots, slot counter, no new session); the batches went only to the calibration folder; the only new jobs were calibration jobs.
- **Live 8421 after deployment:**
  - The Windows supervisor restarted it within 10 s with identical arguments and settings, and the new frontend is served.
  - The Calibration scans page loads empty; the Dashboard's normal inventory scan button is unchanged; Grading lists the 22 cards; no page errors.
  - Inventory is identical to the backup.
  - The scan service answers through the tunnel, and the device reports "Check fi-7160 and PaperStream", as before: switch the scanner on and open PaperStream before scanning.

## 5. Owner procedure

1. Open the 8421 dashboard as for the December batches (through the tunnel from the Windows PC, normally `http://localhost:8421`). Click **Calibration scans** (or press `g` then `p`).
2. Select **First pass**. Type the number of cards in this load in "sheets".
3. Load about **21 cards** (3 loads for about 63 cards), the same way up as for normal batches. Press **Start calibration scan (600 DPI duplex)**. Do not use the Dashboard's normal "Start scan" button: that one scans into inventory.
4. Keep the order: take each load's output pile and set it aside without reordering, labelled load 1, 2, 3. Start the next load only after the previous one shows `reconciled`.
5. **Done** when every load shows status `reconciled`, Sheets "21 of 21", Quarantined 0, Missing 0, Checksums ok. The first-pass results show the counts. The Inventory tab still shows 22 cards and the Batches tab shows no new batch.
6. Review the **Possible match** rows (expected: the full-art cards) with *confirm match*, *confirm same card* or *mark unseen*.
7. **Repeat scan:** put the loads back in the same order and the same way up as for the first pass, select **Repeat scan (same order)**, and scan load 1, 2, 3 with the same counts. The Repeat-scan consistency panel then fills in.
8. **Export report (private)** keeps a JSON copy outside Git.

## 6. Limitations

- **Feed order:** keeping the same feed order is your part. If the repeat order differs, the same-position evidence is missing, and full-art cards (4 measurable borders) stay "possible" for confirmation; nothing is matched wrongly because of it.
- **Two copies of the same card:** if two copies of one product have cuts within 0.13 mm on every measured border (1 of 462 pairs in the data), they could match as one card. Geometry evidence is shown on every match so a person can check it.
- **Small batches:** a load of one or two cards can quarantine more often, because pairing has fewer backs to compare. Use loads of about 20.
- **Manual centering:** calibration cards are measured automatically; manual centering references are still made on inventory cards in the inspector.

---

# Milestone 10 (2026-12-31): real-world centering accuracy and grading calibration

## 0. Deployed to the scanner-connected 8421 (2026-12-31, 12:44)

- **Running commit `c3ca327`** (milestone 10 plus the calibration integrity fix: references split by physical card group, so the front, back and rescans of one card never fall in different splits; 6 leakage tests). Before: `6054742` (milestone 8), started Dec 29 19:25.
- **Pre-checks:** no active jobs, no batch arriving (newest scan Dec 29), last card edit Dec 30; database unchanged between the backup and the switch.
- **Backups** (private, verified) in `~/pcs-private/deploy-8421-c3ca327.20261231-123940/`: `scanner.db` (online backup, integrity ok), `settings.json`, `data/` (scans, derivatives, catalog images, thresholds; 328 files, SHA-256 verified), `previous-dist/` (the frontend that was served, verified), `8421-launch.json` (exact arguments and environment of the old process, mode 600), `baseline.json` (inventory fingerprint), `code-6054742/` (worktree of the old code), `new-dist/` (the deployed build), `rollback.sh`. The folder served until the switch is also kept there as `served-dist-at-switch/` (identical to `previous-dist/`).
- **Tests before deploying:** pytest 519 passed; browser suites against the exact build deployed: ui_check_grading 52/52 on 4 runs, ui_check 25/25, ui_check_ops 24/24; rehearsal of the new code on a clone of the live database and data: only three new empty tables, every card and setting unchanged.
- **How 8421 is run (found during deployment):** a Windows-side supervisor (Codex's scan service) holds one SSH session to Sol that carries the scanner tunnel (Sol `localhost:18080`) and starts 8421 from `~/Projects/pokemon-card-scanner` with a fixed environment. When the old server was stopped, that session ended and the supervisor reconnected and started 8421 again within about 10 s, with identical arguments and environment, now on the new code and frontend. The tunnel was down for those seconds only. Restarting 8421 therefore means: put code and frontend in place, stop the server, let the supervisor restart it.
- **Verified after deployment:** same arguments and environment as before; served frontend is the new build; 22 cards, SKUs, storage slots, details, approvals (none), settings, jobs, notifications and review actions identical to the baseline (only `centering_references`, `grading_reservations` and `grading_events` added, empty); database integrity ok; no new errors in `app.log`; Grading tab lists the 22 cards with the Measured column, filters and Inspect next; Calibration tab loads; Inventory, Dashboard and Settings load; no page errors. Nothing was measured, approved, scanned or published during verification.
- **Scanner connectivity:** the Windows scan service answers through the tunnel (TWAIN available) and 8421 reaches it with its token; the device reports "Check fi-7160 and PaperStream", exactly as before the deployment: switch the fi-7160 on and open PaperStream on the Windows PC before scanning.
- **Rollback:** `~/pcs-private/deploy-8421-c3ca327.20261231-123940/rollback.sh` (checks out `6054742` in the checkout, restores the previous frontend, stops 8421 and lets the supervisor restart it; starts it with the captured environment only if nothing does within 60 s; the database is kept unless `RESTORE_DB=1`).
- **Not touched:** 8420, 8422, 8423, the scanner settings and the Windows side.


Branch `dev/sol-phase0-1`, commits `f973d31` (centering-v2, standards), `d1af773` (calibration workspace, grading polish), `3832836` (condition-v3), `cf5b7e4` (CENTERING_CALIBRATION.md) and the docs commit after them. The milestone 9 reservation fix is unchanged (its 25 tests and the browser reservation flows pass). Nothing was deployed to 8420 or 8421; the 8422 preview was left running untouched; a new isolated preview runs on **8423**. No scans were initiated, nothing was published, no scanner setting or connection was changed. Real scans were only read; sets, runs, audit sheets and card-level results are in `~/pcs-private/m10-centering/` (outside Git). Committed screenshots use synthetic scans only. Full method and limitations: `CENTERING_CALIBRATION.md`.

## 1. What changed

- **Centering-v2** (`app/services/centering.py`): adaptive silhouette and sub-pixel outer edges (dark blue backs and dark full-art frames on the black background); per-strip text screening, so the copyright line in the middle of modern bottom borders no longer blocks the whole edge; a "returns and stays" text test; a running-median texture floor (foil sheen is not texture); half-departure edge placement (thin rule lines on silver borders); trimmed-mean widths with an edge-definition uncertainty; a second, independent detection method (gradient line support) that must agree or the edge abstains; per-axis widths in px and mm, method, supporting samples, confidence score; per-strip diagnostics.
- **Catalog layout** (`app/services/print_layout.py`): the cached catalog image (local only) says whether the design prints a border; full-art fronts abstain automatically. The catalog never supplies a measurement.
- **Re-measurement:** measurements carry `centering-v2`; "Measure unmeasured or outdated" queues only those; saved manual guides follow a re-measurement into its new image geometry.
- **Calibration workspace:** `V` in the inspector stores a human-verified reference (reason required) in its own table, kept across rewrites, re-measurement, restarts and upgrades; development and validation splits; Calibration tab (`g c`) with comparison, re-run (no writes to cards), private export and import matched by scan hash.
- **Grading workspace:** measured-axes column and "needs you" reasons, completeness and confidence filters, Inspect next (`N`), `N` in the inspector to jump to the next unmeasured edge (zoomed, guide selected), manual guides drawn in their own colours with faint automatic guides behind. Synchronized zoom, loupe, modes and 1 px guides are unchanged.
- **Standards:** PSA 10 (55/45, 75/25), 9 (60/40, 90/10) and 8 (65/35, 90/10) read from PSA's own pages (via search-engine page text; psacard.com refuses automated fetches), CGC Gem Mint 10 (55/45, 75/25) read directly and enabled, CGC Mint 9 recorded but unverified for trading cards (CGC states it for sports and non-sports cards), BGS left disabled (beckett.com refused fetches and copies conflict). Every grade has a source URL and verification date (2026-12-31). Verdicts stay "centering within tolerance", never a grade.
- **Condition-v3:** a dark corner just above the contrast minimum is outlined at half its own contrast (Mew ex read 0.615 missing card, Heavily Played, on one scan); a worst corner within measured repeat-scan noise (0.03) of the minor limit asks for a look instead of making a grade.

## 2. Before and after

Coverage (axes measured automatically):

| Set | Baseline `5b17d4b` (v1) | v2 |
|---|---|---|
| Development, original scan (22 cards) | 57/88 | 66/88 |
| Development, rescan (same 22 cards) | 45/88 | 68/88 |
| Validation, held out (16 eligible cards in 3 batches) | 51/64 | 56/64 |
| Validation, hardware-cropped batch (2 cards, no visible edge) | 0/8 | 0/8 |

| Axis | Dev v1 | Dev v2 | Validation v1 | Validation v2 | Target |
|---|---|---|---|---|---|
| Back left/right | 34/44 (77%) | 41/44 (93%) | 15/16 | 16/16 (100%) | 95% |
| Back top/bottom | 38/44 (86%) | 44/44 (100%) | 16/16 | 16/16 (100%) | 95% |
| Front left/right | 25/44 (57%) | 31/44 (70%) | 15/16 | 13/16 (81%) | 90% |
| Front top/bottom | 5/44 (11%) | 18/44 (41%) | 5/16 | 11/16 (69%) | 85% |
| All eligible (excluding the full-art Mewtwo ex front) | 102/172 (59%) | 134/172 (78%) | 51/64 (80%) | 56/64 (88%) | 90% |

Accuracy and repeatability:

| Measure | v1 | v2 |
|---|---|---|
| Synthetic, 900 axes (3 seeds, identical cards) | 853 measured; error mean 0.29, p95 0.66 to 0.68, max 0.93 | 856 measured; mean 0.07, p95 0.13 to 0.16, max 2.08 |
| Synthetic measured outside the stated uncertainty | 0 | 0 |
| Synthetic full art abstained | 30/30 | 30/30 |
| Cross-scan, development (axes on both scans) | 44/44 agree, mean 0.23, max 0.95 | 65/65 agree, mean 0.13, p95 0.34, max 1.16 |
| Known confidently wrong real measurements (visual audit) | none found | none found |
| Error against human-verified references | not available | not available (none exist yet) |

- The acceptance targets are met for backs, not for fronts. Front top/bottom on modern cards is the remaining gap (section 4). No abstention threshold was loosened to reach a number; the new second method and the catalog layout check add abstentions.
- Two validation front axes that v1 measured now abstain (Solgaleo left: strips disagree; Delcatty left: the two methods disagree by 1.8 mm). 21 blue back left/right values moved by 0.55 to 1.73 points from v1: the back's inner edge is ambiguous by about 0.13 mm (dark swirl outline versus light art); both versions average about 50 over the population, and v2's stated uncertainty (about 1 point there) covers the ambiguity. Owner references will settle which feature graders use.
- Mean error below 0.5 and p95 below 1.5 against independently verified references **cannot be reported yet**: no human-verified references exist. The synthetic figures (truth known) meet them; the real-scan evidence is precision (cross-scan) and the visual audit.

## 3. Tests and performance

- pytest 513 passed (new `tests/test_m10_centering.py` 16: copyright line mid-border, full-width text still abstains, dark borders on a pure black background, silver rule line, foil sheen, diamond pattern border, full art from the catalog layout (front only; outer edges kept for manual guides), layout classifier, the catalog never changes a measurement, per-axis reporting, method disagreement abstains, manual guides carried across a new crop and rotation, remap round trip, selective re-measurement keeps manual guides; `tests/test_m10_calibration.py` 10: verify rules, reference contents, manual references with reasons and splits, survival across rewrites, re-measurement and restart, re-run writes nothing, export and import by hash, split share, candidate completeness and confidence filters, condition dark corner, repeat-noise band). Profile test updated for the verified standards.
- Browser (Playwright 1.65.3, synthetic demo copies, scratch frontend build): `ui_check_grading.py` 52/52 on 4 consecutive runs (10 new M10 checks: needs column and filter, Inspect next, N focus, manual versus automatic guides, V and Enter verification, Calibration tab, re-run, export), `ui_check.py` 25/25, `ui_check_ops.py` 24/24. Against the 8423 preview: 52/52, 25/25, 24/24; pytest in the preview clone 510 passed, 3 skipped (physical fixtures need private files).
- Grading reservations: all milestone 9 reservation tests and keyboard flows pass unchanged; approval and publishing safeguards unchanged.
- Performance (Sol, one process): 0.34 s per side median (p95 0.38), 0.03 s to read a PNG, about 0.7 s per card (v1 0.5 s); peak about 600 MB per process (113 MB after imports). The 22-card batch takes 3.4 s with 8 processes. Grading jobs run one at a time at low priority.
- Condition repeatability (22 cards scanned twice, measurements only): corner missing differs by p95 0.03, max 0.057; edge whitening p95 0.016; suggestions now agree on 22/22 (2 disagreements with condition-v2).

## 4. Remaining failure modes

- Front top/bottom on silver Scarlet & Violet cards: the bottom inner edge is a weak step from grey silver into a dark info band.
- Energy cards: the "Basic Energy" banner gives two candidate top edges (abstains; the methods disagree by 1.5 mm).
- Strips covered by copyright text, set symbols or illustrator text leave too few clean strips on some bottoms.
- Black-bordered full art on the black background (Arceus V): no visible outer edge.
- Hardware-cropped scans: no background, nothing to measure.
- Blue back inner edge ambiguity (about 0.13 mm, reported in the uncertainty).
- Condition: no card of known condition yet; thresholds remain provisional; hidden scratches, dents and surface defects need angled light and are not claimed.

## 5. Recommended physical validation

1. Scan the cards listed in CENTERING_CALIBRATION.md section 6 (about 85 cards, each twice on different days, normal 600 DPI overscan, never hardware crop).
2. On the 8423 preview or after deployment: Grading tab, "Needs a person" filter, `N` for the next card, place guides, `V` with a reason, Enter. Verify at least 60 sides, including cards the automatic measurement got right ("automatic guides were correct").
3. Calibration tab: Re-run current detector, then Export (keep the file private, outside Git).
4. The next milestone reports error against development references, tunes only on those, and reports validation references once.

## 6. Isolated preview (8423)

- URL from the Windows PC: `http://192.168.1.18:8423/?token=<token>` (token in `~/pcs-private/preview-m10/preview.env` on Sol). Without the token the API returns 401.
- Isolated clone at `cf5b7e4` in `~/pcs-private/preview-m10/app`, its own synthetic demo database and frontend build; catalog read through a symlink; no scanner token, no eBay credentials, no condition model, processing on its own copy only. Started by `~/pcs-private/preview-m10/run.sh` (not supervised: start again after a Sol reboot). The 8422 preview (milestone 9) still runs unchanged.
- The demo has synthetic grading cards seeded by the browser check, one verified reference on a synthetic card, and the calibration re-run.

## 7. Deployment for Codex (scanner-connected 8421, only when the owner says so)

1. Pull `dev/sol-phase0-1` at the docs commit after `cf5b7e4` or later; build the frontend to the folder 8421 serves (never while it is serving from it, see milestone 7); restart 8421.
2. Startup creates the `centering_references` table; nothing else migrates. Existing centering measurements stay `centering-v1` until "Measure unmeasured or outdated" is clicked in the Grading tab (about 0.7 s per card, one at a time); saved manual guides are carried into the new geometry.
3. Check after restart: Grading tab shows the Measured column; `C` opens the inspector with "Needs you"; `V` on a card stores a reference and the Calibration tab lists it; reservations still block approval.
4. Grading settings may now select CGC as the company (Gem Mint 10 only verified).

## 8. Decisions for the owner

- Whether to deploy to 8421 now or after the reference cards are verified on the 8423 preview.
- Which inner edge graders use on the blue back (dark outline or light art edge): one look at a few verified backs settles it.
- Whether CGC should appear as a selectable company (enabled now, Gem Mint 10 only).
- Owner confirmation still open from milestone 8: position 12 (Eevee) variant.

---

# Milestone 9 (2026-12-30): grading candidate detection and the centering inspector

Branch `dev/sol-phase0-1`, commits `bbe9168` (backend), `71d4102` (UI) and the docs commit after them. Nothing was deployed; the owner's 8421 instance, 8420 and production were not touched; no scans were initiated and nothing was published. Real scans were read only, from isolated copies of the milestone 8 replay databases; card-specific results are in `~/pcs-private/m9-grading/` (outside Git). Committed screenshots use synthetic scans only.

## 0. Grading reservation fix (2026-12-31, commit `4fd6397`)

**Finding (preview on port 8422 at `a2e0347`):** "Review later" removed an existing grading reservation, and so did "Sell raw", with no release. A reservation was stored as the card's single decision (`details.grading_decision = set_aside`), so any later decision overwrote it and the card became approvable and publishable again. Reproduced on the preview: set aside, then review later; the "reserved for grading" blocker disappeared and the history read `set_aside, review_later`.

**Fix:**
- Reservations live in their own table (`grading_reservations`), never in the card row, with every reservation, release, decision and migration in `grading_events` (time, note, source). No job, reprocessing pass, edit or stale card write can drop one: they all write the `cards` row only.
- Only `POST /api/cards/{id}/grading/release` with `confirm: true` removes a reservation (400 without it).
- Review later and clearing the decision never touch a reservation. Sell raw on a reserved card is refused (409) unless the request carries `release_reservation: true` and `confirm: true`; the release is recorded as `released_for_sell_raw`. Reserving a card ends a "sell raw" decision. The legacy `set_aside` action still reserves.
- UI: the Grading view shows the reservation separately from the decision (a "reserved" tag, a Grading reservation panel, a History list). `A` reserves, `T` review later (keeps the reservation), `W` on a reserved card and `U` open a confirmation that needs Enter (Esc cancels); "Clear decision" keeps the reservation.
- Approval and publishing: every path already called `publish_guard.listing_problems` (single and multi-card approval, bulk draft approval, eBay publish preview and publish, and the listing service immediately before any eBay call); the guard now reads the reservation table fresh on each check and treats an unreadable check as reserved. In addition, the database refuses to store `approved` for a reserved card (`update_card` and `set_approved`), which also covers review undo restoring an older snapshot. Reserving withdraws an existing approval; reserving a published card is refused.
- Migration: at startup, cards with `grading_decision = set_aside` get a reservation (original time and note, source "migrated", a `migrated` event), their approval is withdrawn and the old key removed. The database file is backed up first (`scanner.db.bak-<time>-reservations`). Idempotent; other decisions are untouched.
- Tests no longer risk opening a real database: the shared handle points at a throwaway file during tests.

**Results:**
- pytest 487 passed (new `tests/test_m9_reservations.py` 25: review later and clearing keep the reservation; sell raw refused without release and confirm in three variants, accepted with both and recorded; release needs confirm and is the only way out; legacy action; published card refused; audit history; single, multi and bulk draft approval refused; approval withdrawn on reserve; the database refusing stored approvals; publish preview, publish and the listing service refusing a card approved behind the guard by raw SQL, with no eBay call; the guard failing closed; stale card rewrites, pricing and grading jobs and the card edit route; reprocessing; restart; migration from an `a2e0347` database including backup and idempotence; candidates list and filter).
- Browser `scripts/ui_check_grading.py` 42 / 42 on 4 consecutive runs (9 new keyboard checks: A reserves and blocks approval, T keeps the reservation, the reserved tag, W asks for confirmation, Esc cancels with nothing changed, W then Enter releases and marks sell raw, A reserves again, Clear decision keeps it, U asks, Esc keeps it, U then Enter releases, every step in the history); `ui_check.py` 25 / 25; `ui_check_ops.py` 24 / 24. Screenshot: `docs/screenshots/m9-reservation-confirm.png`.
- **Preview 8422 redeployed at `4fd6397`:** a card reserved on the running `a2e0347` preview migrated on restart (backup written, original time and note kept, `migrated` event); review later kept it; sell raw without confirmation 409; release without confirmation 400; browser checks 42 / 42 against 8422; pytest in the preview clone 484 passed, 3 skipped (the physical fixture tests need private reference files that the isolated clone does not have). That card (`batch-20261228-113000-0003`, synthetic demo) is left reserved on the preview for inspection.
- **Preview access:** `http://192.168.1.18:8422/?token=<token>` from the Windows PC (token in `~/pcs-private/preview-m9/preview.env` on Sol). Isolated clone, database (synthetic demo inventory) and frontend build in `~/pcs-private/preview-m9/`; started by `~/pcs-private/preview-m9/run.sh` (not supervised: start it again after a Sol reboot). No scanner token, no eBay credentials, no condition model. Ports 8420 and 8421 were not touched.

**For the 8421 deployment (section 6):** deploy `4fd6397` or later instead of `a2e0347`. If any card was set aside on an instance running `a2e0347`, the first start migrates it (backup first). Nothing else changes in the steps.

## 1. What was built

- **Centering measurement** (`app/services/centering.py`) from the original 600 DPI scans, both sides, during normal ingestion: a new `grading` job runs after pricing for every identified card (about 1 s per card on Sol's CPU, no model). It stores `details.centering` and, when no condition assessment exists, the deterministic corner and edge measurements (`details.grading_condition`, condition-v2 with no model). A card whose centering is within the target tolerance and whose value is at or above the grading threshold also gets the full condition assessment (with the local vision model) queued.
- **Grading standards** (`app/resources/grading_profiles.json`, overridable through the `grading_profiles` setting): PSA 10 front 55/45, back 75/25 (**verified**: psacard.com/gradingstandards, read through search result text because the page refuses automated fetches); PSA 9 front 60/40, back 90/10 and PSA 8 front 65/35, back 90/10 (**not verified**: secondary sources quoting PSA; marked with * in the UI). BGS and CGC profiles exist but are disabled until someone enters their published tolerances. Each axis is reported as pass (worst share plus its uncertainty within the limit), fail (worst share minus its uncertainty beyond it), borderline (the uncertainty straddles the limit) or insufficient evidence. Never a predicted grade.
- **Grading candidate classification** (`app/services/grading.py`, computed when read): strong, borderline, unlikely or insufficient evidence, each with its reasons and the checks behind it (identity, printing, value, centering at the target grade and the next grade down, corners, edges, surface notes from the local model, condition suggestion, a person's condition). Missing evidence is never read as good condition: any core piece missing gives "insufficient", never "strong". The value threshold is the existing owner setting `Economics.grading_usd` ($75, Settings, Review priorities).
- **Grading workspace** (new **Grading** tab): thumbnails, SKU and location, raw market value, front and back centering with uncertainty and source (automatic or manual), the target-grade verdict, condition findings, confidence, class, decision; class and decision filters, sorting (class then value, value, best centering, SKU), text filter, "Measure unmeasured cards". Keys: arrows or J/K select, **C** centering inspector, **A** set aside for grading, **W** sell raw, **T** review later, **U** release, Enter card details.
- **Reservation safeguard:** "Set aside for grading" adds a listing problem in `publish_guard.listing_problems` (used by approval, the drafts list and the eBay publisher immediately before any eBay call) and withdraws an existing approval; a card already published must be ended first. Release removes it. Every decision is kept in `grading_decision_history`.
- **Profitability calculator** (detail panel): raw value (TCGplayer market prefilled, editable), PSA 10/9/8 sale prices, grading fee, shipping and insurance, marketplace fee % (prefilled from the pricing settings, an assumption to verify) and per-order fee. Shows net at each grade, profit against selling raw and the break-even graded sale price. Graded prices and fees are the owner's inputs only (blank until entered); no graded market value or grade probability is ever estimated. Inputs are stored per card in the local database.
- **Centering inspector** (**C** in Review and in Grading; keys configurable in Settings, "Centering inspector shortcuts"), an original implementation that runs entirely on Sol (no external service, no upload), using the JoshBeeTCG centering calculator only as a functional reference:
  - front and back side by side from the full-resolution original, cropped and rotated exactly as measured; synchronized zoom from fit to **24x** and pan (wheel zooms around the pointer, drag pans, `=` `-` `0`);
  - eight independent guides per side (outer card edge in cyan, inner printed border in amber), 1 screen pixel at every zoom (non-scaling strokes), drawn only along the middle 84% of each edge so they never cross a corner; `1` outer, `2` inner, `[` `]` previous/next guide, arrows move the selected guide 1 scan pixel (Shift 10, Alt 0.1), drag with the mouse; the ratios, border widths and PSA verdicts recalculate live and are saved per card (manual guides take precedence; "Auto" (`A`) runs the automatic detection again and clears that side's manual guides);
  - automatic guides where detection succeeded; where it abstained the guides are dashed placeholders and are never saved as a measurement unless a person moves them;
  - all numbers in a table below each image, never on the card; `D` hides or shows the guides instantly;
  - loupe on `L` (2x to 8x, follows the pointer, shows the guides);
  - image modes Normal, Grayscale, Edges (gradient magnitude) and Sharpened (unsharp mask), computed by OpenCV on Sol at full resolution (`M` cycles);
  - edge and corner review (`R` next, `E` previous): steps through the four corners and four edges at 8x or more, with the corner wear, whitening and edge measurements for both sides;
  - view presets (image mode, loupe, layout, zoom) saved in the browser and applied with one click;
  - Standard (L/R, T/B) and e-Reader (L/B, T/R) layouts.

## 2. Centering method and abstention rules

1. The condition view (an axis-aligned crop of the original pixels with scanner background around the card). No valid DPI or no visible background: abstain. When the shared card detector rejects a dark back on the black background, the whole scan is used if the silhouette has background on every side.
2. Outer edge: the silhouette is sampled every 0.5 mm along the middle 72% of each edge, a line is fitted to each edge with outlier rejection, and the rotation (median edge angle) is corrected before measuring (bilinear). More than 5 degrees, an outline that is not 63 x 88 mm (±2.5) and filled, or an edge deviating more than 0.25 mm from straight: abstain.
3. Inner edge: 16 strips per edge; in each, the colour profile (CIELAB) from the outer edge inward is averaged across the strip. The edge is first found on the median profile of all 16 strips (the first colour step between 0.6 and 7 mm), then refined in each strip within 0.5 mm of it. At least 8 strips must agree within 3 robust sigma and their spread must stay under 0.18 mm.
4. Guards that make a side or axis abstain, each with its reason: text or a symbol inside the border before the edge (a mark that returns to the border colour; thin printed rule lines under 0.3 mm still count as the edge); two candidate edges on a textured border (a weak step within the texture noise of the border, measured across strips after removing the lighting trend, and a stronger one further in); opposite borders of different colour; opposite edges whose contrast differs more than 2.5x; uncertainty above 4 points.
5. Uncertainty: standard error of the agreeing strips plus half a pixel for each edge, propagated to the ratio and reported at about 95% (2 sigma). Manual guides: one scan pixel per guide.

## 3. Validation

**Synthetic cards with known border ratios** (`tests/synthetic_cards.py`): 600 DPI, rounded corners on the black background, five border styles (yellow, silver, the blue back, textured glitter, white vintage), random off-centering up to about 30/70, rotation up to ±2.5 degrees, illumination falling up to 30% across the card, scanner blur and noise.

| Set | Axes measured | Mean abs error | 95th percentile | Max | Inside reported ± |
|---|---|---|---|---|---|
| 3 random sets of 150 cards | 864 / 900 | 0.18 pts | 0.52 pts | 0.81 pts | 864 / 864 |
| Copyright-style text in the bottom border (40 cards) | top/bottom abstained 40 / 40 | | | | |
| Full art with no border (30 cards) | every axis abstained 30 / 30 | | | | |

Rotation was recovered to within 0.025 degrees. The 36 synthetic abstentions are textured or silver borders where the guards fired (never a wrong measurement).

**Real scans** (the 22 milestone 8 cards scanned twice, 88 sides, 600 DPI, isolated copies):

| Axis (automatic) | Original batch | Rescan |
|---|---|---|
| Front left/right | 12 / 22 | 13 / 22 |
| Front top/bottom | 3 / 22 | 2 / 22 |
| Back left/right | 20 / 22 | 14 / 22 |
| Back top/bottom | 22 / 22 | 16 / 22 |
| All axes | 57 / 88 | 45 / 88 |

- **Cross-scan agreement** (the same physical card scanned twice; the best available measure of real error, since no graded reference exists): 44 axes measured on both scans, **44 / 44 agree within the combined uncertainty**, mean difference 0.23 points, largest 0.95. 14 axes were measured on one scan only, 30 abstained on both.
- **Visual audit:** every measured border on the original batch fronts and the rescan backs was checked by eye on zoomed crops with the detected lines. No measured axis had a misplaced edge. During development the audit found three confident wrong answers, each now an abstention with a test: the copyright line in the bottom border of a modern front (Eevee read 71/29, Meowth 30/70), a weak first step inside a textured border, and a silver rule line on Eevee's left border.
- **Abstention reasons on real scans:** text or symbols inside the front bottom (or top) border on most modern cards; full-art fronts whose dark border merges with the black scanner background (the three Mega Gardevoir ex and Arceus V: "card outline unreliable"); rescan backs where the scanner exposure made the dark blue border too close to the background (outline not straight or not card-sized); edges with too few agreeing strips.
- **Grading candidate classes on these 22 cards** (catalog market price filled in on the copies because the replays never ran the price job): all 22 are below the $75 threshold, so 21 are unlikely (value) and 1 insufficient (no price), identically on both scans. With the value threshold set to 0, to exercise the evidence paths: original 19 insufficient (front top/bottom not measurable automatically, printing not confirmed, front outline unreliable) and 3 borderline (Mew front 45/55 at the PSA 10 limit; Lucario front 59/41 within PSA 9 only); rescan 18 insufficient, 2 borderline, 2 unlikely. The two rescan "unlikely" cards come from the existing uncalibrated condition measurements (heavy corner wear on Mew ex's dark border, a Lightly Played suggestion on a Pikachu) that do not reproduce on the original scan: measurement noise in condition-v2, conservative in direction.
- **Runtime:** centering about 0.25 s per side; the grading job (both sides plus corner and edge measurements) about 1.0 s per card; the inspector image about 0.3 s per side, cached.

## 4. Tests

- pytest 462 passed (411 before; new `tests/test_m9_grading.py` 51: known ratios for each border style, rotation, uneven light, extreme and perfect centering, reported uncertainty, full art, text in the border, no DPI, hardware crop, excessive rotation, manual guides, e-Reader pairing, the inspector image matching the measurement geometry, PSA profile and verified flags, pass/borderline/fail/insufficient with uncertainty, manual precedence, every class and its reasons, missing evidence never strong, profitability arithmetic and missing inputs, reservation blocking approval and publishing until released, withdrawal of an approval, the API for measuring, the image, manual guides, candidates, finance and settings, and the grading job queueing condition only for centred valuable cards).
- Browser (Playwright 1.65.3, headless, against a scratch frontend build and a copy of the synthetic demo inventory): new `scripts/ui_check_grading.py` 33 / 33 (4 clean repeats after fixing a lost-input race in the calculator that a repeat run exposed); existing `ui_check.py` 25 / 25 and `ui_check_ops.py` 24 / 24.
- Screenshots (synthetic scans): `docs/screenshots/m9-grading-candidates.png`, `m9-grading-detail-calculator.png`, `m9-inspector-fit.png`, `m9-inspector-loupe.png`, `m9-inspector-edges-zoom.png`, `m9-inspector-corner-review.png`.

## 5. Known limitations

- **Front top/bottom on modern cards** is mostly not measured automatically (text in the bottom border): those cards stay "insufficient" until a person places the guides in the inspector (`C`, then `2`, select the bottom guide, drag or nudge). This is deliberate: every confident automatic answer there during development was wrong.
- **Full-art fronts with a dark border** on the black background and some **rescan backs** abstain (outline unreliable). A lighter scanner background, or an outline from edge gradients instead of the background-colour mask, would recover them (not attempted).
- **No graded ground truth:** accuracy on real cards is shown by cross-scan agreement and a visual audit, not against professionally measured centering. PSA 9 and 8 tolerances are unverified.
- **Condition evidence** comes from the condition-v2 measurements (thresholds provisional, not calibrated) and the local vision model when it answers. Flatbed scans cannot show surface scratches or dents on glossy and holo areas, so every candidate, including "strong", carries that limitation; a "strong" candidate should be inspected under angled light before submission.
- The e-Reader layout changes the axis pairing only; automatic detection on e-Reader cards was not validated on a real e-Reader scan.
- Curved or bowed edges are not modelled (a bowed edge abstains as "not straight").

## 6. Deployment instructions for Codex (8421)

Do not build into `web/dist` while the owner's 8421 instance serves it except as part of the upgrade itself.

1. Check out `dev/sol-phase0-1` at or after `4fd6397` (the reservation fix; earlier code commits `bbe9168` and `71d4102`) in the checkout 8421 runs from. Do not deploy `a2e0347`: its "Review later" and "Sell raw" removed grading reservations (section 0).
2. No new Python or npm dependency (OpenCV and NumPy are already required), no model change. Two new tables (`grading_reservations`, `grading_events`) are created at startup; cards set aside under `a2e0347` are migrated after an automatic backup. Other new data lives in the card `details` JSON and two settings keys. The milestone 8 Energy reference glyphs stay as they are.
3. Build the frontend into `web/dist` and restart the 8421 server together, at a quiet moment. The job runner gains a `grading` job kind (concurrency 1).
4. New cards are measured automatically after pricing. Existing cards are measured only when someone clicks "Measure unmeasured cards" in the Grading tab (or `POST /api/grading/measure-all`); it writes only the `centering` and `grading_condition` detail keys, about 1 s per card, and queues the local-model condition assessment only for cards within PSA 10 centering tolerance at or above the $75 threshold. Leave that to the owner.
5. Check after restart: the Grading tab lists cards; `C` on a card opens the inspector with front and back; setting a card aside makes its approval show "reserved for grading"; Release clears it.
6. Optional settings: Settings, Review priorities "Potential grading candidate from" ($75) is the value threshold; grading fee, shipping and insurance defaults can be stored with `PUT /api/grading/settings`.

## 7. Commands

```
# synthetic accuracy (any seed)
.venv/bin/python -m pytest -q tests/test_m9_grading.py
# real scans on an isolated copy (output must be outside Git), and the cross-scan comparison
python scripts/grading_eval.py run --db ~/pcs-private/m8-physical-regression/after/m8-695da8d-batch-20261229-141349-r1/scanner.db \
    --out ~/pcs-private/m9-grading/batch-141349 --batch batch-20261229-141349 --fill-market
python scripts/grading_eval.py compare ~/pcs-private/m9-grading/batch-141349/grading.json \
    ~/pcs-private/m9-grading/batch-165012/grading.json --md ~/pcs-private/m9-grading/compare.md
# browser checks: copy data/demo, start a server on it with FRONTEND_DIST=<scratch build>, then
uv run --no-project --with playwright==1.65.3 --with-requirements requirements.txt \
    python scripts/ui_check_grading.py --db <copy>/scanner.db --shots docs/screenshots
```

---

# Milestone 8 (2026-12-29): physical rescan reliability

The same 22 cards scanned twice (`batch-20261229-141349` before milestone 7, `batch-20261229-165012` after). Both frozen at `9ec16f0` before any change (`~/pcs-private/m8-physical-regression/frozen/`, SHA-256 of all 88 images and manifests, catalog and thresholds re-verified in place this session). The owner's 8421 and 8420 instances were not touched; the rescan database was read only through the frozen snapshot. Scans, truth set and card-level results stay in `~/pcs-private/m8-physical-regression/` (outside Git).

## 1. Baseline (frozen, then replayed at 9ec16f0)

- **Harness** `scripts/physical_regression.py`: copies a batch into an isolated folder and runs the production flow (ingest and pairing, unattended first pass = balanced, thorough second pass for every unmatched card, as the deferred `reidentify` job does), with the instance's thresholds, catalog, back library and a copy of its reference-image cache. The code is imported from `--code` (a `git worktree` of `9ec16f0` for the baseline). Each run records commit, dirty flag, model digests, thresholds and catalog hashes and every scan hash.
- **Replay equals the stored outcomes:** 4 replays at `9ec16f0` (2 per batch) reproduce the stored status and product of all 22 positions in both batches, and the repeats are identical to each other (22 of 22). The differences between the two batches are therefore **physical scan variation**, not milestone 7 and not nondeterminism.
- **Truth set** (`truth/truth.json`, private): every position checked by eye on both scans against the catalog record (printed set code, number, name, logo, language, printing). Position 12 (Eevee PRE 074/131) is identity-known but product-unknown: plain, Poke Ball pattern and Master Ball pattern Eevee share the number and the foil pattern is not visible on a flatbed scan. Earlier docs call this card the Master Ball Eevee; **owner confirmation needed**. Both batches accept it as the variant family with "printing needed" (held, never bulked), scored as "unverifiable", neither right nor wrong.

## 2. Root causes

| Position | Card | Original | Rescan | Cause |
|---|---|---|---|---|
| 11 | Basic Lightning Energy MEE 012 | matched | review | Title OCR `Basic • Energy` vs `Basic 4 Energy`. The bullet counted as "any Energy type" (0.92) and the unique set code + number decided; the "4" did not, and the fuzzy fallback promoted R Energy on "Energy" (floored at 0.86) above it. The original match itself rested on the number alone choosing the type. |
| 22 | Basic Water Energy MEE 011 | review | review | Title `Basic Energy` (symbol omitted) and `Basic C Energy`; same R Energy promotion. |
| 1, 4 | Pikachu 023/128, 032/128 (30th Celebration) | review | review | Correct product found; blocked by "no anniversary logo" (0.47, 0.40 / 0.41). Measured: the gold silhouette is 56% of card width, the templates 23.5%; scales 0.90 to 1.10. **Controlled experiment:** the same templates scaled to 1.9 to 2.8x score the two cards 0.34 and 0.39 while plain cards reach 0.39, so size is a cause but not the only one: the oversized logo has no white outline (the templates' strongest edges), a glitter texture and attack text across it. |
| 16 | Mega Gardevoir ex MEP 032 | review | matched | Original: the full-card OCR missed `MEP EN 032`, leaving name-only candidates (four ME01 printings with an anniversary twin), correctly blocked. Nine region crops did read the code, but `parse_printed_code` only accepts lines in the bottom 20% of the image, which drops a code in the middle of a bottom-strip crop. The thorough pass had the same gap. Deterministic per scan (replayed twice each). |
| 20 | Mewtwo ex 157/128 | matched | matched | Not a failure, but found by this review: both scans matched only because the 0.86 fallback floor lifted the 157/128 candidate (OCR `Mewtwoe`). |

## 3. Changes

1. **Basic Energy path** (`app/services/energy_symbol.py`, `identify_pipeline.basic_energy_title`, `Recognizer._name_score`). The title structure "Basic <token or nothing> Energy" is recognised only in the title area; inside it the token counts as an unreadable type symbol, and nothing outside it changes. The type must then come from the card image: the central Energy glyph is segmented at several darkness levels plus an adaptive threshold (scanned blacks are lighter, and the 30th Celebration bolt is shaded) and matched by shape against 703 reference glyphs from catalog images of every English Basic Energy product (all eras; Jumbo and World Championship decks left out). A type is reported only with a clear score and margin over every other type (or every segmentation agreeing), and only if the card colour does not contradict it. Product type from the catalog name ("R Energy", "Double Turbo Energy" are not Basic Energy). Outcomes: image type equal to the product's: name score 0.92 (the existing symbol score); a different type, a type word in the title that disagrees, or two type words: 0.30; type not established: 0.80. All three are below acceptance except the first, and the existing gate (uniqueness, visual contradiction, anniversary logo) still applies. **The bullet no longer passes on the number alone.** Without reference glyphs the check reports "unavailable" and such cards go to review.
   - Classifier calibration: leave-one-out on the 703 references 670 right, 0 wrong, 33 unknown; on 789 catalog Basic Energy images (full classify) 674 right, 0 wrong, 115 unknown; colour check removed the only wrong reads seen (dark leaf on a dark green disc read as a drop); non-Energy catalog cards given a type 16 of 1,441 (irrelevant: never consulted without the title structure); physical: Lightning 0.70 and 0.66, Water 0.94 and 0.95, 0 of 40 other fronts typed.
2. **R Energy fallback** (`Recognizer.candidates`, `fuzzy_name_score`, `candidate_order`). No floor: the fallback score is the real similarity. Generic words ("Energy", "Trainer", ...) retrieve nothing. A catalog name that adds a word in front ("R Energy", "Dark Raichu") scores 0.5; a read that stops inside a mechanic suffix ("Mewtwoe" for Mewtwo ex) keeps its similarity. Candidates are ordered by support before name score: passes the name check on number evidence, then printed set code and number, number, corrected number, name only. Each candidate records `support` (how it was found, which is not acceptance confidence) and the review screen shows "found by ...". Genuine R Energy and Double Turbo Energy are still identified (tests).
3. **Printed set codes from region crops** (`Recognizer._region_code`, `_adopt_region_code`, `set_codes.parse_printed_code(min_y=...)`): first pass and thorough pass; used only when every crop that read a code agrees (a conflict is recorded and nothing is used); the crop's box is dropped (crop coordinates).
4. **Oversized anniversary logo** (`stamps.logo_layout`): the 30th Celebration logo's layout, normalised by its own size (distance d between the red digits): open "3" and closed "0" side by side, two dark ear tips of similar size at (-0.93 d, -1.025 d) and (+0.92 d, -1.025 d), upright or upside down. Geometry measured on the owner-confirmed yellow templates; **no physical scan from these batches was used to build it.** 0 detections on 2,976 random non-anniversary catalog images and 0 on 2,158 originals and same-name products of anniversary cards (the one hit was a real 30th logo card listed under "Miscellaneous"); every yellow-logo front and both oversized Pikachus detected in both batches; 0 of 30 non-logo fronts per batch. It only adds presence evidence: a missing logo is still judged by the outline templates, thresholds unchanged. Rainbow logos (striped ears) stay with the templates. Catalog recall is lower (23 of 60 Pikachu Rare images, 400 px JPEGs) and only means fewer extra detections.

## 4. Results on both physical batches (development and regression data, not independent validation)

These two batches informed the fixes, so they are regression evidence, not a measure of generalization. They are 22 physical cards scanned twice: 44 observations, not 44 independent cases.

| Metric | Original frozen | Rescan frozen | Original replay after fixes | Rescan replay after fixes |
|---|---:|---:|---:|---:|
| Correct automatic identifications | 17/22 | 17/22 | 21/22 | 21/22 |
| Incorrect automatic identifications | 0 | 0 | 0 | 0 |
| Unresolved identifications | 4 | 4 | 0 | 0 |
| Matched, exact product unverifiable (Eevee, owner) | 1 | 1 | 1 | 1 |
| Exact product accuracy | 17/22 | 17/22 | 21/22 | 21/22 |
| Top-3 candidate recall | 20/22 | 21/22 | 21/22 | 21/22 |
| Printing accuracy where known | 16/16 | 16/16 | 20/20 | 20/20 |
| Average processing time, s per card | 2.29* | 5.31* | 1.47 | 1.44 |
| Thorough passes required | 4 | 4 | 0 | 0 |

\* Frozen times are what the instance stored: the last pass only, with other jobs running. Like-for-like replays at `9ec16f0`: 3.21 and 2.13 s per card (77 s per batch); after fixes about 40 s per batch. Top-3 recall counts the Eevee as a miss (its exact product is unknown). Printing "where known": the four newly matched cards have a single catalog printing (Holofoil); no printing was confirmed for a product with several.

- **Cross-scan agreement** (same status, product and printing per position): frozen 20/22; after fixes **22/22**. Remaining difference in reasoning only: position 5 (McDonald's Pikachu) is accepted by "visual separates candidates" on one scan and "unique candidate" on the other, same product.
- **Transitions** frozen to after, both batches: correct to correct 17, review to correct 4, **correct to incorrect 0, correct to review 0**, new incorrect acceptances 0.
- **Repeat runs** (nondeterminism): baseline 2 runs per batch identical; after fixes 3 runs of the original and 2 of the rescan identical (22/22 each). No model vote decides any of these 22 cards after the fixes (no escalation, no thorough pass), so the result does not rest on model nondeterminism.
- **Specific targets:** Lightning Energy both scans correct (image type lightning 0.70 / 0.66); Water Energy both correct (0.94 / 0.95); both oversized-logo Pikachus correct in both batches (layout 0.93 / 0.91 and 0.94 / 0.93); Mega Gardevoir ex consistent (original now via `MEP EN 032` read in 6 region crops); every previously correct card still correct; premium-variant, anniversary and printing safeguards unchanged (Eevee still held as a family needing printing; no gate threshold changed).
- **Conflicting evidence:** none of the 44 observations accepted with conflicting evidence. The checks that would hold a card (Energy type conflict, region code conflict, logo present on a non-anniversary match) did not fire on these scans; they are covered by tests.

**Held-out simulated benchmarks** (side effects of the name-score change; BENCHMARK_RESULTS.md "Milestone 8 A/B"): deterministic `r-vis` fast runs at `9ec16f0` and `695da8d`, test5 535 to 541 correct, 0 wrong both, 6 review to correct, 0 losses; test4 71 to 71, 0 wrong, no change. Full suite: pytest 411 passed; browser 25/25 and 24/24.

## 5. Runtime

- Logo layout check: about 0.08 s per card, run whenever the outline templates did not already find a logo above 0.80.
- Energy glyph check: only on cards whose title has the Basic Energy structure without a readable type (4 of 44 observations), about 0.1 s.
- Region set-code parsing reuses the region OCR the pipeline already ran (no extra OCR call).
- Net effect on these batches: 77 to 40 s per batch, because no card needs the thorough pass or model escalation any more.

## 6. Remaining risks and open items

- **Eevee position 12:** the exact product (plain, Poke Ball or Master Ball pattern) is not visible on the scan; the card stays held for a person. Owner confirmation of which card it is would make it scoreable.
- **Generalization is not shown by these batches.** The Energy classifier and the logo layout were calibrated on catalog images (independent of the scans), but the physical evidence is these 22 cards. The held-out simulated benchmarks below are the check against side effects of the name-score change.
- **Glyph references must be present** on the instance (`ENERGY_GLYPHS`, default `data/energy_glyphs.npz`). Without them, every Basic Energy with an unreadable title symbol goes to review (fail safe, but a coverage loss).
- Fairy and Metal Energy have fewer references (27 and 53); unseen era designs may come back unknown (review), never a confident wrong type in the evaluation.
- The rainbow logo family relies on the outline templates as before; an oversized rainbow logo (if one exists) would not be covered.
- The thorough pass now also reads region set codes, so a card that was unresolved can resolve on a code its first pass missed; the code still has to agree across crops and match a name.

## 7. Reproducible regression commands

```bash
P=~/pcs-private; M=$P/m8-physical-regression
O=$P/archive-8421-20261229/backup/data/scans/batch-20261229-141349   # original scans (frozen hashes in $M/frozen)
R=$P/scanner-link-test/data/scans/batch-20261229-165012               # rescan
# verify the frozen inputs
(cd $O && shasum -a 256 -c $M/frozen/original_batch_sha256.txt | grep -vc OK$)   # 0
(cd $R && shasum -a 256 -c $M/frozen/rescan_batch_sha256.txt | grep -vc OK$)     # 0
# frozen outcomes (read-only databases)
python scripts/physical_regression.py frozen --db $M/frozen/original_frozen.db --batch-id batch-20261229-141349 --out $M/baseline/frozen-original.json
python scripts/physical_regression.py frozen --db $M/frozen/rescan_snapshot.db --batch-id batch-20261229-165012 --out $M/baseline/frozen-rescan.json
# replay any commit: a worktree with data and .venv symlinked, then --code it
git worktree add /tmp/wt-9ec16f0 9ec16f0 && ln -s $PWD/data /tmp/wt-9ec16f0/data && ln -s $PWD/.venv /tmp/wt-9ec16f0/.venv
python scripts/physical_regression.py run --code /tmp/wt-9ec16f0 --batch $O --label base9ec --data-seed $P/archive-8421-20261229/backup/data --out $M/baseline --repeat 2
python scripts/physical_regression.py run --code . --batch $O --label m8 --data-seed $P/archive-8421-20261229/backup/data --out $M/after --repeat 3
python scripts/physical_regression.py run --code . --batch $R --label m8 --data-seed $P/scanner-link-test/data --out $M/after --repeat 2
# tables
python scripts/physical_regression.py report --truth $M/truth/truth.json --col "Original frozen=$M/baseline/frozen-original.json" \
  --col "Original after=$M/after/m8-<commit>-batch-20261229-141349-r1/result.json" ...
python scripts/physical_regression.py compare --truth $M/truth/truth.json --pair "Cross-scan=A/result.json,B/result.json" ...
# Energy reference glyphs (catalog images; private output)
python scripts/build_energy_glyphs.py --images $M/energy_refs_all --fetch 0 --out $P/energy_glyphs/energy_glyphs.npz --evaluate
```

Outputs of this milestone: `$M/baseline/` (frozen extracts, 4 baseline replays, `baseline-report.md`), `$M/after/report-m8.md` and `compare-m8.md`, `$M/truth/truth.json`.

## 8. Deployment instructions for Codex (8421)

Do not build into `web/dist` while the owner's 8421 instance serves it except as part of the upgrade itself.

1. Check out `dev/sol-phase0-1` at or after `d9d6fbf` (code commit `695da8d`; later commits are docs only) in the checkout 8421 runs from.
2. **Energy reference glyphs:** `data/energy_glyphs.npz` is already in this checkout (gitignored; SHA-256 begins `203bc12ce5a7b03c`, same file as `~/pcs-private/energy_glyphs/energy_glyphs.npz`). Either keep it there (the default path) or add `ENERGY_GLYPHS=$HOME/pcs-private/energy_glyphs/energy_glyphs.npz` to the 8421 environment. Without it, Basic Energy cards with an unreadable title symbol go to review.
3. No new Python or npm dependency, no database migration, no model change. `STAMP_TEMPLATES_DIR` unchanged.
4. Build the frontend into `web/dist` and restart the 8421 server together, at a quiet moment.
5. Check after restart: identification evidence on a Basic Energy card shows "Energy symbol classified ..."; an oversized-logo Pikachu shows "anniversary logo present (score ..., layout:oversized)"; review candidate cards show "found by ...".
6. Physical validation: rescan the same 22 cards; expected 21 correct, 0 wrong, the Eevee held for a person.

Commits on `dev/sol-phase0-1` after `69f1327`: `fec2be5`, `6731cb6` (priority 0), `f01f92e` (priority 1), `9af9d37`, `5a3596c`, then the budget-retry change (priority 2), `3bd4478`, `8c60b6e`, `2cf4faf` (priority 3 and a thread-safety bug), `795dd02` (priority 4), then these docs. The owner's port 8421 instance was not restarted or modified; its database was only read through a snapshot copy.

1. **Premium printing safeguard (priority 0).**
   - `collection_profile.bulk_routing()` no longer matches the substring "reverse holo". The owner rule applies only to an exact `Reverse Holofoil` printing of a product with no collectible-variant marker in its name (Master Ball, Poke Ball, Energy Symbol pattern, stamped, Cosmos, Cracked Ice, Prerelease, League, Championship, Pokemon Center, promo, ...) and not in a special set (promos, collections, McDonald's, ...). Product metadata and printing are both checked (`app/services/variants.py`).
   - New route `hold_variant`: a bulk or lot card whose set has a same-number variant worth more (or an unpriced one) is held until a person confirms which card it is; review asks "Which card is this?" with all parallels. Without a catalog the check cannot run and low routes are held unless the identity is confirmed.
   - Missing prices never bulk (`hold_price`), also for reverse holos.
   - Audit of every bulk path: the route is now the only bulk classification. The price model's own low-value "bulk" label is kept as `price_recommendation` and no longer counts anywhere (four display and count sites used it); a manual correction clears the stale route immediately; reprocessing, settings apply and draft generation all go through the route.
   - **Master Ball Eevee:** the live record (`batch-20261229-141349-0011`, PRE 074/131, printing unresolved) routes `hold_identification`. If a pass guessed the ordinary reverse holo or normal printing it would route `hold_variant` (Master Ball parallel $9.17). Confirmed as Master Ball it routes `individual` at $9.17. Tests: 25 in `tests/test_premium_variants.py` (real catalog structures, the real local catalog, and an end-to-end run through identification, pricing, review confirmation and re-pricing). The live record was not touched.
   - On the 27-card snapshot no existing route changed; the 4 unidentified cards, previously unrouted, show as held for identification.
2. **One valuation service (priority 1).** `app/services/valuation.py` defines the categories: resolved (identity and printing known: listing, lot, bulk routes) counts in the owned reference value; held cards (finish or variant unknown) show only their floor, separately; unpriced cards have no value; candidate ranges are review information only. Both dashboards, the set and batch breakdowns reconcile to the same totals (tests).

| 27-card scanner snapshot | Before (`69f1327`) | After |
|---|---|---|
| Legacy dashboard "estimated market value" | $178.27 to $619.79 | removed |
| Legacy dashboard resolved market / net | $173.44 / $119.43 | $173.44 / $120.65 |
| Inventory value panel reference | $176.52 (included the unresolved Mewtwo floor) | $173.44 (21 resolved cards) |
| Estimated realizable net | $120.65 | $120.65 |
| Held minimum (not in the total) | not shown | $3.08 (1 card) |
| Review-only candidate range | in the main total | $4.83 to $446.35 (6 held cards), labelled |
| By batch | not shown | 135613: $1.02; 141349: $172.42 (6 held) |

3. **Condition reliability (priority 2).** Details and the diagnostics in CONDITION_ASSESSMENT.md "Milestone 7".
   - qwen3-vl:32b failures are output budget exhaustion: it reasons internally despite `think: false` (and a `/no_think` prompt): 11 of 20 cards ran out of 4,000 tokens; with 12,000 tokens all 4 retried cards still did (325 s each). Answers it did give: 4 Lightly Played naming no defect, 4 unsure, 1 Near Mint. qwen4 always answers and always says unsure; asked about back edges alone it says "slight" on 37 of 38 while measurements read 0.000. Neither model adds reliable condition information on these scans.
   - Model handling: schema-validated answers; outcomes recorded as answered, abstained or technical failure; one retry for connection or invalid-output failures; budget failures go to the next model (a larger retry is a setting, off by default because it never helped); a model grade that names no defect is ignored.
   - Measurement fixes (condition-v2): colourless borders at any brightness are not assessable for whitening (the Basic Grass Energy Lightly Played came from silver foil highlights on a darker silver bottom border); outline sanity check (63 x 88 mm, filled) marks a side not measurable when a dark border merges with the black background; low-contrast corners are "not measured", never wear, and block Near Mint.
   - Effect on 40 physical scans (measurements only): suggestions went from 7 HP, 2 MP, 4 LP to 3 LP (low confidence) and 37 none. All 7 HP were measurement failures.
   - Provisional suggestions are reported separately from person-confirmed and validated conditions (dashboard row; 0 validated until the calibration). Human confirmation is unchanged.
4. **Test reliability (priority 3).** Three intermittent failures, each found with an isolated 30-run loop and kept as evidence in `~/pcs-private/diagnostics/`:
   - `test_ingest_to_draft_preserves_order_and_slots` (3 of 27 runs): a real lost update; the condition job wrote a stale card over a fresh draft. Background jobs now change only their own detail keys atomically (`merge_details`). 0 of 300 repeats after.
   - `test_nas_offline_then_back`: the test sampled "queued" when the job could be mid-retry; it now asserts pending and retried (200 of 200).
   - `test_batch_progress_blockers_and_single_completion_notice` (7 of 300 repeats before, 0 of 300 after): a real missed batch-complete notification when the last two jobs finished together; the runner now calls a completion hook after the outcome is recorded.
   - Found on the way: `CatalogIndex` shared one SQLite connection across threads (dashboard 500 under concurrent requests); now one connection per thread.
   - Final: 30 of 30 isolated full runs clean on the fixed code; pytest 366 passed; browser 25 of 25 and 24 of 24.
5. **Deployment and docs (priority 4).** README, PROJECT_STATUS, WINDOWS_HANDOFF and UNATTENDED_WORKFLOW now record the hardware validation by Codex (2 batches, 27 cards, 54 images) and list what is not yet tested physically (reboot with work in flight, jams, cancel, tunnel loss, Sol restart; the 8421 server is not supervised by launchd). The 8420 preview was rebuilt with the new code and serves its own frontend build (`FRONTEND_DIST` in preview.env).
6. **For the owner's 8421 instance:** it still runs commit `69f1327` code. It serves `web/dist` from this checkout, which holds the `69f1327` frontend. To upgrade: build the frontend into `web/dist` and restart the 8421 server together, at a quiet moment (the owner's call).
7. **Review focus:** `routing.route` (`variant_conflict`, owner rule order), `variants.py` markers, `valuation.card_value` categories, `database.merge_details`, `Runner.after` and `Processing.after_job`, `condition.assess` (outline check, contrast, cited-defect rule), `_ask_model` outcomes.

---

# Milestone 6 (2026-12-29): intelligent triage and condition assessment

1. **Commits:** `f209701` (economic routing), `d97cb3d` (condition assessment, inspection regions), `283bdc2` (review and dashboard), then docs. Branch `dev/sol-phase0-1`.
2. **Economic routing** (`app/services/routing.py`; Settings > Inventory routing; `GET/PUT /api/settings/routing`, `POST /api/settings/routing/apply`): under $1 bulk, $1 to $3 lot, $3 to $10 individual if the expected net clears $1 (else lot), $10 to $50 priority, $50 and more detailed review (a person confirms identity and printing before the draft can be approved). Never bulked automatically: unresolved identity, unknown finish when a possible printing is worth $1 or more, missing prices. Confirmed reverse holos stay bulk. Bulk and lot cards keep record and photos, need no individual condition unless requested, and their drafts are blocked with the route as the reason.
3. **Condition assessment** (CONDITION_ASSESSMENT.md): deterministic measurements on the 600 DPI condition view (corner silhouette and whitening, edge whitening on dark or coloured borders, nicks against a fitted edge, centering, scanner streaks excluded) plus local vision observations (qwen3-vl:32b, qwen4 fallback). Suggestion, confidence, observations, overlay regions, reasons and limitations. Near Mint never assumed; no suggestion without visible card edges on both sides; thresholds provisional and labelled so; a person confirms every condition.
4. **Review interface:** front and back side by side with one zoom and pan (automatic for condition questions, I toggles), condition overlays (D), eight corner magnifiers, number and set-code magnifiers from the OCR line positions and the anniversary logo from the detector (fixed regions only as a labelled fallback for the number), condition suggestion panel (suggested grade pre-highlighted, Enter confirms, 1 to 5 corrects), confirm question for high-value cards; all shortcuts kept.
5. **Queues:** default "Actionable exceptions" sorted by financial impact and uncertainty; separate identification, high value, condition, finish, listing approval, bulk and lot, image queues. Bulk and lot cards never enter the actionable queue.
6. **Dashboard:** total reference market value, estimated realizable net (listing routes: expected net; lots at 50% of reference; bulk at $0.03 per card; settings, labelled estimates), individual listing value, lot and bulk totals, held cards with reasons, cards requiring attention, processing completion, estimated remaining human minutes, measured minutes per 100 cards, breakdown by set and value band. eBay valuation and realized proceeds are shown as "none yet".
7. **Workload on the 13-record preview (same data, before and after):**

| | Before (commit 5f9a90d) | After |
|---|---|---|
| Open questions | 13 (condition on every card) | 0 |
| Manual actions needed | 13 | 0 |
| Routes | none | 10 bulk (under $1), 3 lot (Classic Collection, $2.11 to $2.44) |
| Cards requiring attention | 13 | 0 |
| Reference value / estimated realizable net | $8.86 / $3.72 | $8.86 / $3.72 |

   The preview's cards are all low value, so this shows the bulk and lot path only; listing routes and the condition suggestion on real cards worth listing are untested physically. Records and photos are unchanged.
8. **Condition on physical scans (development, not validation):** 11 overscan scans of 10 distinct cards (Nidoran F twice, not independent), condition not independently known: no corner wear above the provisional limit, 0.000 whitening on every back edge; suggestions 1 NM (medium, Delcatty), 1 LP (low, Grass Energy, probably a light-border false positive), 8 none. qwen3-vl:32b answered 5 of 10 (reasoning exhausts the output budget), qwen4 10 of 10 but always "unsure". Calibration plan with known-condition cards in CONDITION_ASSESSMENT.md.
9. **Tests:** pytest 327 passed (new tests/test_routing.py 20, tests/test_condition.py 8); browser 24 of 24 (ui_check.py) and 24 of 24 (ui_check_ops.py, adds value panel, routing settings, condition suggestion, side-by-side, magnifiers, overlay toggle, synchronized zoom). An intermittent single-test failure was seen twice across about 25 full runs and could not be reproduced (open item).
10. **Preview:** rebuilt with the new code (old database kept as `.bak`), same URL and token, running.
11. **Database changes (additive):** settings key `routing`; card details `route`, `condition_assessment`, `condition_requested`, `regions`. No column changes.
12. **Review focus:** `routing.route` (no path that bulks an uncertain identity, an unknown valuable finish or an unpriced card); `condition.assess` combine rules (no Near Mint without both sides measurable and model agreement); `question` for bulk and lot cards; high-value confirm gate in `listing_problems`.

---

# Milestone 5 (2026-12-29): unattended inventory workflow

1. **Branch / commits:** `dev/sol-phase0-1`: `c65b1ec` (LAN preview), `70b3ba9` (operations backend), `c3b3c21` (browser workflows), then docs.
2. **Preview access:** `http://192.168.1.18:8420/?token=<APP_TOKEN>` (token in `~/pcs-private/preview/preview.env` on Sol, private). Isolated database from the three private physical batches (13 cards, processed by the production pipeline in balanced mode; `scripts/preview_build.py`). Access: loopback and 192.168.1.0/24 only, plus the token (401 without it, 403 from other networks); macOS firewall on Sol is off, no network change made. Running detached (survives terminal closure); boot persistence: `sudo deploy/preview/install-preview.sh` once (LaunchDaemon `com.pokemoncardscanner.preview`, KeepAlive), not yet installed (needs the owner's sudo).
3. **Automation audit:** UNATTENDED_WORKFLOW.md lists every step, its state and the remaining manual points. Windows-side items M5-1 to M5-5 (service autostart, optional scanner button, automatic edge-preserving crop and rotation, glass cleaning, production token) are in WINDOWS_HANDOFF.md.
4. **Unattended reliability:** notices and automatic retries for scanner outages, incomplete transfers, low disk space (transfers and ingest wait), stalled jobs (watchdog every 60 s) and failing jobs (one notice per job kind); every failure case in the recovery table is covered by a simulated test (UNATTENDED_WORKFLOW.md). Nothing was done to the owner's hardware or network.
5. **Intelligent processing:** new Unattended mode: balanced first pass for every card, thorough pass for unresolved cards as a separate low-priority job that waits until the batch's first passes are done. Same thresholds in every mode. Recommendation: Unattended for walk-away batches; default unchanged (Balanced) until the next physical batch measures it.
6. **Review and exceptions in the browser:** Batches page (progress bar per batch, state processing / needs attention / awaiting review / complete, every sheet in feed order with plain blocked reasons, quarantine resolution from the sheet's own images: pair, front only, not a card), Drafts page (preview, individual approval, bulk approval with acknowledgement, blocked reasons, bulk tab), card drawer (status, approve, draft preview, second pass, identify again, swap front and back with confirmation), existing Review workspace for identification, candidates, finish, edition and condition. Approval never publishes.
7. **Notifications:** batch completed or intervention required (one per batch, with counts), scanner unavailable, processing stalled, transfer failed, storage critical, failing jobs. Deduplicated by condition, cleared automatically when it resolves; bell on every page, browser alerts when allowed; sink interface for future e-mail or push (none sends externally).
8. **Collection profile:** `route_reverse_holo_to_bulk` (default on): a confirmed Reverse Holofoil printing is priced as bulk, its draft is blocked with the reason, approval refused; uncertain finishes are still asked, never assumed; the record, identity, price reference and images are kept. World Championship exclusion unchanged.
9. **Human effort metrics** (Dashboard and `GET /api/metrics/operations`): human minutes per 100 cards (measured from active review time; estimated for still-open questions, labelled), identification / finish / condition intervention %, manual actions per batch, incorrect automatic acceptances (an automatic match the owner changed), jobs recovered after interruptions, draft-ready %, bulk-recommended %. Processing time stays a secondary metric.
10. **Tests:** pytest 298 passed (new `tests/test_operations.py`, 14 tests); browser: 24 of 24 (`scripts/ui_check.py`) and 17 of 17 (`scripts/ui_check_ops.py`, new) on the synthetic demo; preview smoke over the LAN address with the token (all pages load, no page errors; private screenshots).
11. **Database changes (additive):** table `notifications`; settings keys `batch_notified:<batch>`; card details `scan_dpi` (since test 2), `bulk_route`, `pairing_history`. Reversal: `DROP TABLE notifications; DELETE FROM settings WHERE key LIKE 'batch_notified:%';`.
12. **Not done / needs others:** LaunchDaemon install (owner sudo); production instance with the scanner token (after M5-1 and M5-5); automatic edge-preserving conversion on Windows (M5-3); measured human time (needs real review sessions); notifications beyond the browser.
13. **Review focus:** `resolve_quarantine` and `correct_pairing` (only the sheet's own images, slot and SKU kept, history); `check_completion` (exactly one notice per batch); `reidentify` waiting logic in unattended mode; `drafts/approve` (every listing check per card; bulk needs confirm); access guard with the token on the LAN.

---

# Physical test 3 scored, and anniversary reprint identification (2026-12-29)

1. **Scoring the frozen blind result** (`physical_run.py --score`, no recognition rerun; result sha256 unchanged `235ae88c...`): 7 correct, 0 wrong, 3 review in each mode, as Codex expected; pairing 10 of 10. By group: previously tested cards (sheets 1, 9) 2 of 2; unseen modern cards (2, 4, 5, 6, 8) 5 of 5; Classic Collection reprints (3, 7, 10) 0 accepted, 0 wrong, 3 review. Top-3 candidate recall 9 of 10 (Crobat G 47/127 was not a candidate). Truth product IDs resolved from the catalog: 713248, 716492, 716161, 716493, 716494, 716498, 716156, 713249, 716483, 716191; added to the private `truth.json` (finish not marked as confirmed).
2. **Why the three reprints failed:** Sneasel and Delcatty were found with their originals (same artwork, same number) and the Classic Collection rule correctly refused to choose. Crobat G: the number 47/127 was read, but the name came out "Crobat & 1V.44" (stylised G as "&", LV.44 as "1V.44"), so the name scored 0.71 and the card fell into a name-only pool of plain Crobats from which the reprint was cut off.
3. **Changes (commit `ef5035f`):**
   - *Anniversary logo detection* (`app/services/stamps.py`): owner-confirmed templates of the Pikachu anniversary logo (two yellow, one rainbow energy variant; cropped from physical scans; private, `data/stamp_templates/`), matched on the card's edge map with a silhouette mask, at the card's scale, anywhere on the card, upright and upside down first, then sideways. Colour-independent. Runs on the whole card (no trim: logos can touch the border). 0.4 s per card.
   - *Gate:* for same-artwork reprint pairs, the logo accepts the single anniversary candidate only if visual matching does not prefer an original; no logo keeps review (an original is never accepted on the absence of a logo). Safeguards on every card: logo detected but a non-anniversary match, and an anniversary match of a known logo design without its logo, both go to review. "Anniversary" comes from the catalog's set and product names, never from card lists.
   - *Names:* level text removed even when misread ("1V.44", "LV.X"); a glyph may stand for the candidate's own stylised suffix (G, GL, FB, C, 4, LV.X, delta).
   - *Local AI:* models are no longer asked about same-artwork reprint pairs (agreement cannot accept them).
4. **Calibration (leave-one-template-out):** stamped physical fronts 13 of 13 at or above 0.685 (threshold 0.65); physical backs at most 0.40; originals of the three reprints (catalog images) at most 0.45; 1,000 non-anniversary catalog images: none at or above 0.65 except one Sword & Shield promo that does carry the 25th logo (catalog name does not say so). 82 of 94 catalog anniversary images detected; the misses are Japanese 25th Anniversary Collection and 20th Anniversary products (different logos), which never count against a product.
5. **Regression results (these changes were informed by this batch: not an independent accuracy estimate):**

| Run | Correct | Wrong | Review | Top-3 recall | Model calls | s/card median (max) |
|---|---|---|---|---|---|---|
| Blind, Fast | 7 | 0 | 3 | 9/10 | 4 | 1.09 (6.3) |
| Blind, Balanced | 7 | 0 | 3 | 9/10 | 7 + 3 escalations | 0.97 (144.9) |
| Blind, Thorough | 7 | 0 | 3 | 9/10 | 13 + 6 escalations | 1.01 (184.7) |
| Regression, each mode | 10 | 0 | 0 | 10/10 | 0 | 1.2 (1.4) |

   Sneasel logo 0.87, Delcatty 0.71, Crobat G 0.85: each accepted as the only anniversary candidate with visual agreement. Tests 1 and 2 unchanged (3 of 3 in every mode).
6. **Negative controls:** 14 benchmark images of original printings that have a Classic Collection twin (Base Set Pikachu and Venusaur, Neo Genesis Sneasel, Greninja BREAK, Aquapolis Lugia, the WoTC promo Pikachu and others): 0 classified as reprints, logo score 0.37 to 0.41, all left for review (none wrong). Calibration split (409 simulated cards, fast): 284 correct, 0 wrong (283 before); the only two logo hits were genuine anniversary products. A Celebrations Classic Collection Charizard (25th logo) stays in review because the 30th Classic Collection Charizard shares its number: the detector says "anniversary logo", not which anniversary.
7. **Performance:** the blind run's long times were all on the three failures: model reader and escalations on reprint pairs the models cannot resolve, and on a name-only pool caused by the candidate-generation miss. With both fixed, every card takes 1.0 to 1.4 s with no model calls and the three modes give the same result. Production default: keep Balanced (no measured benefit of Thorough on physical scans; on simulated test5 Thorough added 21 correct of 795 at 1.8x the time). Not changed.
8. **Remaining failure modes:** 25th vs 30th anniversary reprints with the same number (needs digit reading or per-anniversary templates); originals of reprinted cards always need a person (no physical original has been scanned to justify accepting on a missing logo); gold textured borders separate Classic Collection from modern cards on physical scans (gold share 0.77 to 0.90, texture 13.5 to 17.5 vs at most 0.14 and 8.3) but are recorded as observations only, since original vintage borders are also yellow and could not be tested physically; logo detection needs a template for each logo colour scheme.
9. **Next physical batch (25 to 50 unseen cards):** run blind with `scripts/physical_run.py` (results frozen with provenance, signals and confidence), score only with `--score`. Most useful contents: original vintage printings of reprinted cards (to measure whether a missing logo can be trusted), 25th Celebrations reprints, cards with stylised suffixes and LV.X, Japanese cards and a Japanese back (needs a confirmed back template), full arts and other logo colour schemes.

---

# Physical test 3 (2026-12-29): 10-card blind batch, predictions frozen, awaiting Codex's truth

1. **Frozen run:** `batch-20261229-113415` (10 sheets, 20 PNG pages, 600 DPI overscan with Codex's crop and 180 degree rotation). All checksums match the manifest (manifest sha256 `ffd27bc2...`). Run with `scripts/physical_run.py` at commit `325a5589` (clean tree) before any change, all three modes, isolated database per mode. Results are read-only in `~/pcs-private/physical/results/batch-20261229-113415-blind-325a558/` (`result.json` sha256 `235ae88c...`, `summary.md`, `provenance.json`: commit, Ollama 0.40.23, model digests qwen4:35b-a3b-nvfp4 `3586b16b...` and qwen3-vl:32b `ff2e4687...`, thresholds, set-code map, catalog (built 2026-12-28) and back-template checksums, per-file dataset checksums). No ground truth was read.
2. **Predictions (identical in Fast, Balanced and Thorough; sheet order as scanned):**

| Sheet | Pairing | Prediction | Product | Basis | Reference price | Review / draft |
|---|---|---|---|---|---|---|
| 1 | paired | Basic Grass Energy - 009 (30th Celebration), MEE 009 | 713248 | printed code MEE EN 009 + name (energy icon as "+"); visual 0.74 | $0.18 (bulk, net -$0.89) | condition only |
| 2 | paired | Hydreigon, ME: 30th Celebration 099/128 | 716492 | number + name (code read as "I30C EN", not used); visual 0.48 | $0.18 (bulk) | condition only |
| 3 | paired | review: Sneasel, Neo Genesis 025/111 or 30th Celebration Classic Collection 25/111 | - | number + name; Classic Collection rule blocks acceptance; visual favours Classic Collection (0.57 vs 0.74) | candidates $2.30 (CC) vs $7.66 to $25.86 (Neo Genesis) | identify, then condition |
| 4 | paired | Yveltal, ME: 30th Celebration 100/128 | 716493 | code 30C EN + number + name; visual 0.49 | $0.22 (bulk) | condition only |
| 5 | paired | Galarian Meowth, ME: 30th Celebration 101/128 | 716494 | code + number + name; visual 0.45 | $0.18 (bulk) | condition only |
| 6 | paired | Solgaleo, ME: 30th Celebration 105/128 | 716498 | code + number + name; visual 0.45 | $0.20 (bulk) | condition only |
| 7 | paired | review: Delcatty, EX Ruby and Sapphire 5/109 or Classic Collection 5/109 | - | number + name; Classic Collection rule; visual favours Classic Collection (0.51 vs 0.70); 3 World Championship candidates excluded | $2.11 (CC) vs $32.98 to $57.94 (EX R&S) | identify, then condition |
| 8 | paired | Basic Fire Energy - 010 (30th Celebration), MEE 010 | 713249 | code MEE EN 010 + name; visual 0.62 | $0.15 (bulk) | condition only |
| 9 | paired | Nidoran F, ME: 30th Celebration 087/128 | 716483 | code + number + name ("+" for the gender sign); visual 0.52 | $0.24 (bulk) | condition only |
| 10 | paired | review: Crobat, name only (no number read); candidates Neo Revelation 04/64, Skyridge H05, 006/144, 147/144 | - | no candidate visually close (0.90 to 0.93); local model read the card (no accepted answer); 3 World Championship candidates excluded | candidates $50 to $470 | identify, then condition |

   - Printing "Holofoil" on the 7 matches is a catalog assumption (only printing listed for those products), not seen in the scan. The 30th Celebration identity rests on the printed set code or number and name, plus visual matching; the anniversary stamp was not detected as such.
   - Confidence: 1.0 (gate accepted) on the 7 matches, 0 on the 3 reviews. Pairing 10 of 10 (front first, page side, back templates).
   - Local AI: none needed for the 7 matches. Fast made 4 model reader calls (sheet 10); Balanced 7 calls with 3 escalations to qwen3-vl:32b, Thorough 13 calls with 6 escalations and 3 second passes (none accepted), all on sheets 3, 7 and 10. The frozen run did not record the model votes (harness gap, fixed for future runs: `signals` and `confidence` are now saved).
   - Time per card: 0.9 to 1.3 s for matches in every mode; reviews 1.9 to 6.3 s (Fast), 14.7 to 145 s (Balanced), 19 to 185 s (Thorough). Ingest 3.1 to 3.2 s for 10 sheets.
   - Mode disagreements: none.
   - Drafts: built for the 7 matches, blocked only on condition review; all recommend bulk (expected net -$0.89 each at $0.99). Nothing was sent to eBay.
   - Catalog observation (not a judgement of the answer): the catalog has a 30th Celebration Classic Collection Crobat; it was not among sheet 10's candidates (name-only pool).
3. **Image quality:** all 20 condition and listing images contain the whole card with 4.0 mm of background on every side (all four corners and edges). The back red streak is gone (0 above background on all 10 backs). A faint, intermittent 1 px blue line at column 1237 is on all 10 fronts (+5 to +44 above the black background, +7 to +28 inside the card); fainter lines at columns 988 (fronts 7 to 10) and 1168 (front 1). Effect: none on recognition (every number and name in its path was read); invisible inside the card at normal size and barely visible at 3x; visible on the black margin only when magnified. Left untouched in customer images (exact pixel crops, verified).
4. **Benchmark integrity:** `physical_run.py --score RESULT --truth TRUTH` scores a frozen result without running recognition, never modifies it (scores go to new `scores-*.json` files), checks batch identity and the manifest checksum (from the result or a `provenance.json` beside it), and reports missing, unexpected, duplicate and incomplete records (`tests/test_physical_run.py`, 6 tests). Verified on tests 1 and 2: same scores as their runs. On this batch it refuses until the truth exists.
5. **Next (after Codex's truth):** score the frozen result with `--score`; then investigate reprint and special-collection identification (anniversary stamps and logos, borders, retained numbers and set symbols, copyright dates, candidate generation for name-only pools, conflicting visual and OCR evidence, local vision models), measured on this batch and the earlier fixtures, without card-specific rules.

---

# Physical test 2 (2026-12-29): overscan scan, DPI, whole-card derivatives

1. **Branch:** `dev/sol-phase0-1` (not merged). **Commits:** `0eceb0d` (DPI, crop guard, derivatives, joined codes, fixtures), `d4e06e3` (joined-code tests), then the commit adding this section.
2. **Batch:** `batch-20261229-112351`, the same Nidoran F card as test 1, scanned by Codex with hardware overscan, a controlled software crop (1786, 245, 1740, 2310) and 180 degree rotation: 1740 x 2310 PNG at 600 DPI, black background around the whole card. Checksums match the manifest. Preserved separately and read-only in `~/pcs-private/physical/batch-20261229-112351/`; truth added to `truth.json` (independent of test 1).
3. **Before the fixes (reported first, thresholds untouched):** recognition correct in all modes (716483, 0.2 to 0.6 s, no model calls), but the sheet was quarantined: on the back, the dark navy border against black looked like background in grey levels and the contour finder's landscape inner region (1296 x 879 px) was accepted; the template matcher correctly refused it (scale 0.64, rotated 90 degrees). The front's crop found the real edge but trimmed 3% (about 2.5 mm) per side. OCR read the code as "J 30CEN 087/128".
4. **Changes:**
   - *DPI:* read from the manifest at ingest, validated (a number from 150 to 1200, and the image at least about card-sized at that DPI), stored as `details.scan_dpi`, passed to pairing features, the recognition crop (and so visual matching and the model views), duplicate hashing and the image derivatives. Missing or invalid DPI takes the conservative path and is noted.
   - *Crop guard:* background compared by colour, not grey (navy border vs black bed); an outline must have the scan's orientation (landscape outline in a portrait scan is rejected); physical size within 5% with a DPI (real cards measured within 2%; a card's inner frame is 7 to 10% smaller); an image already card-sized at the DPI is the card. A second detector (colour distance to the background, streaks filtered from the mask only) runs only with a valid DPI.
   - *Derivatives:* original (immutable), recognition crop (recognizer, may trim), condition (lossless PNG), listing (JPEG), thumbnail (480 px). Condition and listing are a pure pixel crop with up to 4 mm of real scanner background, clamped to the scan; never trimmed, warped, padded, reconstructed or retouched; the scanner streak stays visible. Without a valid DPI or a validated outline they are the original scan; a hardware-cropped JPEG listing photo is the original file byte for byte.
   - *API and UI:* `/api/cards/{id}/image/{side}?variant=listing|condition|thumb|recognition|original`; the inventory drawer has Listing / Condition / Original scan views, an image note and the draft's listing photos; the review viewer uses the condition view for condition questions; magnifiers and candidate comparison are mapped through the card's position in the image.
   - *Set codes:* "30CEN 087/128" is accepted when the part before the language is a known 3-character code for that language and the token is not itself a code; words like "OPEN 10" are never split.
5. **Results (production code, isolated database per mode, `scripts/physical_run.py --truth`):**

| Dataset | Fast | Balanced | Thorough |
|---|---|---|---|
| Test 1, hardware crop (2 cards) | 2 of 2 paired, 2 correct, 0 wrong | same | same |
| Test 2, overscan (1 card) | 1 of 1 paired, 1 correct, 0 wrong | same | same |

   - Customer images, overscan card: front 1683 x 2252 px and back 1678 x 2250 px, 4.0 mm of background on every side, all corners and edges included; test 1 cards: the original scans (no background available, noted in the UI).
   - Identification 0.9 to 1.3 s per card including derivative generation; ingest 0.25 to 0.32 s per batch; no model calls.
   - UI on the real scans (isolated server, private screenshots in `~/pcs-private/physical/results/2026-12-29-ui/`): 42 of 42 checks: every view of every side loads, listing photo thumbnails, image notes, drafts blocked only on condition, review uses the condition view, no page errors.
6. **Regression:** pytest 263 passed (new `tests/test_image_derivatives.py`: navy border on black with and without DPI, landscape inner crop, missing and invalid DPI, DPI inconsistent with image size, whole-edge preservation as a pure pixel crop, original untouched, byte-identical JPEG listing, API variants; joined-code tests; physical fixtures for both datasets incl. recognition with DPI). Calibration split A/B (409 simulated cards, fast): 281 to 283 correct, 0 wrong.
7. **Known artifact:** a 4 px vertical red line on the back image (columns 1370 to 1373), present in the scanner's original JPEG (Codex). Not removed in software; Codex is addressing it on the scanner.
8. **Larger blind batch:** run `python scripts/physical_run.py ~/batch-...` (blind, all modes; results and a summary table go to `~/pcs-private/physical/results/`), then, after Codex's truth is added to `truth.json`, rerun with `--truth` for pairing and identification scores. `scripts/physical_dataset.py` still turns a truth CSV into a benchmark dataset for `benchmark_v2.py`. Add any new back design (Japanese, old) as a confirmed template first, or those sheets are quarantined.
9. **Review focus:** `detect_card` / `_check_outline` (an inner region accepted as the card, or a real card refused); `customer_crop` (anything other than a pure pixel crop; margins); DPI fallbacks; `_set_code_candidates` with `joined` codes.

---

# Physical test 1 (2026-12-29): first fi-7160 scans, pairing, cropping and set codes

1. **Branch:** `dev/sol-phase0-1` (not merged).
2. **Commits:** `d0eedfa` (back templates, page-side pairing, crop guard), `f65faa6` (printed set codes, numbers without totals, symbol-tolerant names), then the commit adding this section.
3. **Phase:** physical validation. Scans acquired by Codex on the Windows PC (fi-7160, 600 DPI duplex, PaperStream, hardware auto-crop on); everything else on Sol. Batch `batch-20261229-104234`: 2 sheets, 4 pages, manifest v2 with driver page side (document number stays 1).
4. **Ground truth (Codex):** page 1 Basic Grass Energy, MEE EN 009, 30th anniversary Pikachu stamp; page 3 Nidoran Female, 30C EN 087/128, same stamp; pages 2 and 4 standard English backs.
5. **Blind result before any change (thresholds untouched):** checksums all correct; pairing quarantined both sheets (no back reference for a 2-card batch, and the two real backs measured 0.42 apart on the thumbnail distance where 0.16 counts as a back, because the scanner crops every page differently); identifying each page separately, Fast and Balanced matched neither front, Thorough matched Nidoran F only. Causes: "♀" and the Grass energy icon read as "+", "009" printed without a total, set codes read but unused, and `crop_card` cut page 4 (a dark-bordered back) to a rotated piece of its own artwork. Full report in the conversation of 2026-12-29 and `~/pcs-private/physical/results/2026-12-29-blind-initial/`.
6. **Changes:**
   - *Front/back:* owner-confirmed back scans form the initial back library (`data/back_templates/`, or `BACK_TEMPLATES_DIR`; gitignored). Each page is compared by SIFT features on the central artwork (edges ignored), a RANSAC similarity transform (scale, translation, rotation incl. 180 degrees) and the correlation of the aligned images. Thumbnail signatures and batch clusters still cover designs without a template. Thresholds were not loosened; this is a different, stronger signal (calibration in 9).
   - *Scanner signals:* in duplex order, each sheet must be one top and one bottom page in consecutive order (driver page side); with the loading orientation (`DUPLEX_FIRST_SIDE`, default now `front`, Codex-verified) the confident page must be on its expected side. A sheet with one confident page and one unclassified page is accepted only when sequence, side and orientation agree; contradictions, two fronts, unknown back designs and non-alternating sides are quarantined as before.
   - *Cropping:* `crop_card_checked` uses a detected outline only when it has a card aspect ratio, skew of 10 degrees or less, mostly scanner background outside it, and (when the DPI is passed) a card's physical size. Otherwise the original image is kept; listing photos then are a byte copy of the original scan, and the reason is stored in `details.derivatives.crop`.
   - *Set codes:* "<CODE> <LANG> [number[/total]]" is parsed from the bottom of the card (the number may be a separate OCR line at the same height). `app/resources/set_codes.json` maps codes to catalog sets, built by `scripts/set_codes.py` from the catalog abbreviations and validated by OCR of benchmark images (24 verified, 1 conflict) and by the physical fixtures (MEE and 30C verified physically). Code + number finds products without a printed total; leading zeros are normalised; a matching code removes number status from same-number products of other sets. Language codes filter the sets.
   - *Symbols:* an unread glyph ("+", "*", "#", ...) may stand only for the gender letter or energy type that the candidate's own name has at that place (Nidoran F and Nidoran M score the same; the number decides). Real gender signs are read as F/M; names differing only in the gender letter no longer count as a name match. "Basic Grass Energy" lines keep their type word.
7. **Not done on purpose:** no identity is hardcoded anywhere in code; nothing is learned automatically from these predictions (the back library learns only from 10+ cleanly paired backs, and confirmed references only come from review actions); no thresholds were changed for identification.
8. **Revalidation (same batch, production code, isolated DB per mode, originals untouched):**

| | Fast | Balanced | Thorough |
|---|---|---|---|
| Front/back classification | 4 of 4 correct | 4 of 4 | 4 of 4 |
| Physical pairing | 2 of 2 sheets paired, 0 quarantined | same | same |
| Page 1 | matched 713248 Basic Grass Energy - 009 (30th Celebration), MEE | same | same |
| Page 3 | matched 716483 Nidoran F, ME: 30th Celebration 087/128 | same | same |
| Identification time per card | 0.20 to 0.32 s | 0.15 to 0.16 s | 0.14 to 0.16 s |
| Model calls | 0 | 0 | 0 |

   Pairing also succeeds when each back is recognised only from the other back (leave one out, `tests/test_physical_fixtures.py`); the production run includes both templates. Ingest (checksums, features, pairing) 0.26 s for 2 sheets.
   - *OCR:* page 1 "Basic + Energy", "MEE EN", "009 Illus. YOSHIROTTEN"; page 3 "Nidoran +", "30C EN", "087/128". The symbols are still read as "+"; they are now resolved by candidate context, not translated.
   - *Candidate retrieval:* page 1: the true product is found by set code + number (before: absent); page 3: the true product by number and by set code (before: dropped for a 0.5 name score).
   - *Visual check:* page 1 feature print 0.61 / SIFT 202, page 3 0.45 / 368 (no contradiction).
   - *Printing and finish:* "Holofoil" for both comes from the catalog, which lists only that printing for these products. It was not observed in the scan; static scans cannot confirm foil (IDENTIFICATION_ACCURACY.md M4.4).
   - *Pricing (TCGplayer market reference, Near Mint, catalog of 2026-12-28):* 713248 $0.18, 716483 $0.24; suggested $0.99, expected net -$0.89 each: recommendation bulk, not individual listings.
   - *Drafts:* built, not eligible: "condition not reviewed (no condition is assumed)" is now the only blocker (pairing and back photo resolved). Titles: "Pokemon Basic Grass Energy 009 MEE: Mega Evolution Energies Holo", "Pokemon Nidoran F 087/128 ME: 30th Celebration Holo". Nothing sent to eBay.
   - *Listing photos:* all four are the original scans (hardware-cropped, no background); page 4's outline was rejected ("only 31% of the image outside the outline looks like scanner background").
9. **Calibration and regression:**
   - Back templates: 0 of 1,200 catalog fronts (600 cards, clean and simulated) called a back; 120 of 120 augmented real backs (up to 6% trimmed per side, 0.85 to 1.15 scale, up to 4 degrees and 180 degrees rotation, exposure, JPEG 50 to 90, added background) recognised from the other back: at least 302 consistent features and correlation 0.945 against limits of 40 and 0.5. Fronts: at most 33 features, all through implausible transforms.
   - Crop guard on 600 benchmark cards: simulated scans with background are still cropped; 33 of 600 simulated scans now keep the whole image, all because the old crop had a non-card aspect (0.77 to 0.96: the artwork window).
   - Calibration split A/B (409 cards, fast mode, simulated scans): before the changes 278 correct, 0 wrong; after the crop guard 281 correct, 0 wrong; after the set codes 281 correct, 0 wrong (one card gained through symbol matching, sv2-278; one stamped-variant card moved to review, xy9-110, on a decision path the change does not touch: reader nondeterminism). No new wrong match.
   - Tests: 236 passed (new: 12 back-template, 13 set-code, 4 physical-fixture tests).
10. **Remaining exceptions and limits:**
   - Hardware auto-crop trims the card edge (pages 2.36 to 2.48 in wide vs 2.50): corners and edges are not fully visible, which matters for condition review. Codex is investigating the scanner setting; expect new scans with the edge preserved (the crop guard and back matcher already handle both).
   - Two physical cards only: this proves the failure types are fixed, not an accuracy rate.
   - Only English standard backs are in the template library; a Japanese or older back design in a small batch is quarantined until a confirmed template is added.
   - Most older sets print no set code; set-code retrieval helps modern cards (Scarlet & Violet era onward).
   - The decision text "number + total + name agree" is also used when no total is printed (cosmetic).
11. **Security and data:** scans, truth and results stay in `~/pcs-private/` (read-only copies; never committed); back templates in gitignored `data/back_templates/`; isolated databases per run; production inventory and eBay untouched.
12. **Validation instructions:**
```bash
git checkout dev/sol-phase0-1
uv run -q --no-project --python 3.12 --with pytest pytest -q -p no:cacheprovider tests/   # physical fixture tests run only on Sol
python scripts/set_codes.py                       # rebuilds app/resources/set_codes.json (needs local benchmark images)
mkdir -p data/back_templates && cp ~/pcs-private/back_templates/*.jpg data/back_templates/   # initial back library
```
Review focus: (a) `classify_pages` + `_sheet_problems`: any path where a page that matches no confirmed back ends up paired as a back, or a sheet that contradicts the side metadata is paired; (b) `crop_card_checked`: a legitimate scan with background that is now refused, or an inner region still accepted; (c) `_set_code_candidates`: a misread code that removes the true product's number status (only happens when another set's product with the same number matches the misread code); (d) `symbol_name_match`: any name where a glyph can stand for something other than the candidate's own gender or energy type.

---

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
