# Project Status

Last updated: 2027-01-02 (sol), **branch `dev/cardedge-v1`: milestone 12.1, CardEdge Experiment 2 done; stopped for review by Patrick and Codex.** The main line (`dev/sol-phase0-1`, milestone 11) is unchanged by this branch; 8421 still runs `30faf6d`; nothing deployed.

## Milestone 12.1 (2027-01-02): CardEdge Experiment 2, synthetic-to-real (branch only)

- **Why Experiment 1 failed:** generator v1 tied each card family to a narrow colour and texture template. Real backs are near-black navy (L* 2.3) and real dark fronts are sparkle-textured, and the model read both as art. Direct evidence: feeding M0 grayscale raised its real axes from 46 to 120 (backs 88 of 88).
- **Fix:** generator v2 (`synth2.py`) samples colour, material, bands, banners and scanner effects independently. Eight models (five screening candidates, two full-length runs and one independent-seed replicate) were trained in 6.2 hours of Sol MPS training (budget 14 hours).
- **Selected: F1** (M0's architecture and Lab input, generator v2, 25,000 steps):
  - real development axes 163 of 176 (v2 134, M0 45), repeatable 77 of 78;
  - independent-seed replicate 162;
  - synthetic test: eligible coverage 98.3%, MAE 0.051, p95 0.143, 0 full-art measurements.
  - All real and synthetic targets are met. **Not physical accuracy:** there are no references; the 41 reserved cards are untouched.
- **Open issues:**
  - 1 to 2 point consistent differences from v2 on a few cards;
  - a real full-art card whose frame every v2 model measures;
  - one confidently wrong real scan for the runner-up F4;
  - OOD calibration (81.9% inside 95%).
- **Next:** decide whether to build an isolated preview with the conservative hybrid; annotate references after the scanner repair (CARDEDGE_ANNOTATION_PLAN.md section 9). Needs Patrick's decision.
- Details: CARDEDGE_EVALUATION.md (top), CARDEDGE_EXPERIMENT_2.md, VALIDATION_HANDOFF.md "Milestone 12.1"; private report `~/pcs-private/cardedge/exp2/reports/final/report.html`.

## Milestone 12 (2027-01-01): CardEdge v1, first custom-trained model (branch only)

- **Built:** shared outer geometry (`app/services/card_geometry.py`, centering-v2 bit-identical), procedural synthetic generator with exact truth, strip extraction, CardEdge-M0 (1,380,579 parameters, 5.5 MB), decoding with correlation-aware uncertainty, refinement, evaluation and replay tools, an isolated training venv. Not integrated, disabled, nothing deployed.
- **Trained:** 25,000 steps (800,000 strips) on MPS in 1 h 52 min, about 124 strips/s (bound by procedural generation), 4.4 GB GPU memory, deterministic.
- **Synthetic test (2,000 sides):** network lines measure 94.9% of axes (centering-v2 54.0%), mean error 0.081 points (v2 0.397), p95 0.096 (v2 0.747), modern front top/bottom coverage 93.1% (v2 55.9%); full art always abstains. Weakness: energy banners (52 of 53 confidently wrong). Refinement made results worse. Label: simulated.
- **Real scans (22 development cards twice, read only):** CardEdge measures only 22 and 23 of 88 axes (v2 66 and 68); it says "no printed border" on most real borders (the synthetic-to-real gap). Where it measures it is repeatable (18/19) and within 0.3 to 0.4 points of v2. Label: hardware scans (read only), no ground truth.
- **Verdict then:** not ready for an isolated preview; Experiment 2 (milestone 12.1) addressed the gap.
- Details: CARDEDGE_EVALUATION.md, CARDEDGE_TRAINING.md, CARDEDGE_DATASET.md, CARDEDGE_INTEGRATION.md, VALIDATION_HANDOFF.md "Milestone 12".

## Previous state (main line, milestone 11)

Last updated: 2026-12-31 (sol), milestone 11 on branch `dev/sol-phase0-1` (identification +2.7 points on held-out test6 with no new wrong answers, reconciliation v2 with a back-surface fingerprint and feed position never proof, premium cross-set variant protection, correction dataset, Collection page, caches for 100,000 cards, recovery tests; isolated synthetic preview on 8424). **8421 still runs `30faf6d`** (milestone 11 not deployed; decision in VALIDATION_HANDOFF.md section 12). The fi-7160 is offline (broken USB connector). Previews on 8422 (M9), 8423 (M10), 8424 (M11).

Scope: eBay is the only selling marketplace. TCGplayer (via TCGCSV) is used only for catalog identification and as a reference price. The TCGplayer CSV exports are deprecated.

Labels: hardware-tested / software-tested / simulated / unverified (definitions in TEST_RESULTS.md). **Hardware-tested so far: three fi-7160 batches (13 cards: 2 hardware-cropped, 11 overscan incl. a 10-card blind test; 600 DPI duplex (acquisition and manifest by Codex on the Windows PC; checksums, pairing, cropping and identification on Sol).** See VALIDATION_HANDOFF.md "Physical test 1".

## Current state and next (2027-01-01)

- **Deployed:** 8421 (scanner-connected) still runs `30faf6d`. Milestone 11 is on the branch, not deployed (VALIDATION_HANDOFF.md section 10 has the deploy steps, which need Patrick's approval). Previews on 8420, 8422, 8423 and 8424 are unchanged.
- **Scanner:** offline until the USB connector is repaired. The 63-card physical calibration scan is pending.
- **Milestone 11.6 (local AI benchmark):** done, no application code changed. Qwen4 is the best local model, but delegating small functions cost about 3x the cloud tokens of writing them directly. Routing: LOCAL_AI_ROUTING.md.
- **Milestone 11.7 (context optimization):** done. This repo now has a short `CLAUDE.md` (boundaries plus a read-on-demand index). Global instructions were slimmed outside the repo.
- **CardEdge:** see milestones 12.1 and 12 above (design v0.4 approved; Experiments 0, 1 and 2 done on `dev/cardedge-v1`).

## Milestone 11.5 (2027-01-01): local AI pilot

Five tasks ran on Sol's local models through the proposal-only gateway; no proposal was executed or merged. Results, reviews and next steps: LOCAL_AI_PILOT.md. No application code changed.

## Milestone 11 (2026-12-31)

| Area | State | Label |
|---|---|---|
| Identification | visual-only acceptance; test6 held-out 71.7% to 74.4% correct, 2 wrong before and after; physical 19/22 to 21/22, 0 wrong | simulated / hardware scans (read only) |
| Premium protection | cross-set special releases hold bulk and lot; product vs exact printing in Review | software-tested |
| Physical reconciliation | calscan-v2: back-surface fingerprint (real rescans 22/22 ranked first), feed position never proof; 100 rehearsal trials with 0 false merges and 0 leakage | hardware scans (read only) and simulated |
| Corrections | private dataset, verify before development, replay | software-tested |
| Collection intelligence | Collection page with drill-down, shared valuation | software-tested |
| Scale | caches and SQL search; see COLLECTION_SCALABILITY.md | simulated |
| Recovery | 6 new tests; calibration fails closed via the inventory database's own registry | software-tested |

Not done: the 90% identification target (74.4% held-out, fast mode); balanced or unattended mode re-measurement with local models; surface fingerprint on a second scanner or day.

## Scanner integration on hardware (verified by Codex, 2026-12-29)

Codex validated two dashboard-initiated physical batches end to end: **27 cards, 54 images**, delivered to the scanner-connected instance on Sol (port 8421).

**Verified physically:**
- Windows scan service starts automatically at Windows login, with a dedicated SSH identity and a supervised SSH tunnel to Sol.
- 600 DPI calibrated duplex overscan; automatic crop and rotation on Windows; original images preserved.
- Atomic PNG batch delivery and automatic transfer to Sol.
- Sequential inventory allocation, unattended recognition and second-pass execution on Sol.

**Not yet tested physically:**
- Recovery after a Windows reboot mid-batch or between batches (startup at login is configured; a reboot with work in flight has not been exercised).
- Interruptions: paper jam or double feed mid-batch, cancel during a batch, network or tunnel loss during transfer, Sol restart during transfer or processing.
- Sol side: the port 8421 server was started from an SSH session and is not supervised by launchd, so it does not restart after a Sol reboot (and may stop if that session ends). A LaunchDaemon like the preview's (`deploy/preview/install-preview.sh`) needs the owner's sudo.

## Centering accuracy and calibration (milestone 10)

- **Software-tested:** centering-v2 on synthetic cards (856 of 900 axes, error mean 0.07, p95 at most 0.16, none outside the stated uncertainty; full art abstains), each corrected failure mode as a regression test, calibration references (storage, survival across rewrites and restarts, re-run, export and import), grading workspace (52 browser checks).
- **Real scans, read only (hardware scans):** development (22 cards twice) 57 and 45 of 88 axes to 66 and 68 of 88; held-out validation (16 cards) 51 to 56 of 64; backs 93 to 100%, fronts 41 to 81% depending on axis; cross-scan agreement 65/65; visual audit found no confidently wrong measurement.
- **Unverified:** error against human-verified references (none yet: the workflow is ready, cards to scan are listed in CENTERING_CALIBRATION.md); which inner edge graders use on the blue back; real e-Reader cards.
- Details: CENTERING_CALIBRATION.md and VALIDATION_HANDOFF.md "Milestone 10".

## Grading candidates and centering (milestone 9)

- **Software-tested:** centering measurement (synthetic cards with known ratios: 864 of 900 axes measured, mean error 0.18 points, worst 0.81, all within the reported uncertainty; text in the border and full art abstain), grading candidate classification, reservation safeguard (set aside blocks approval and publishing until released), profitability arithmetic, centering inspector (33 browser checks).
- **Real scans, read from isolated copies (hardware scans, development data):** 22 cards scanned twice: 57 of 88 and 45 of 88 axes measured automatically; the 44 axes measured on both scans agree within uncertainty (mean difference 0.23 points). Front top/bottom on modern cards is rarely automatic (text in the bottom border): those cards need the inspector.
- **Unverified:** accuracy against professionally graded centering (no graded reference cards); PSA 9 and 8 tolerances (secondary sources); BGS and CGC (not configured); automatic detection on real e-Reader cards.
- Details, limitations and deployment: VALIDATION_HANDOFF.md "Milestone 9".

## Instances

- **Scanner-connected instance (primary, in use by the owner):** port 8421 on Sol (localhost; reached from Windows through the SSH tunnel), database `~/pcs-private/scanner-link-test/scanner.db`, unattended mode, started and restarted by the Windows-side supervisor over the tunnel session (stopping it makes the supervisor restart it from this checkout within about 10 s). Preserve it and its inventory; it serves `web/dist` from this checkout (build development frontends elsewhere with `FRONTEND_DIST`).
- **Preview (older development records, not the primary application):** port 8420, below.

## Preview access (milestone 5)

`http://192.168.1.18:8420/?token=<token>` from the Windows PC (token in `~/pcs-private/preview/preview.env` on Sol). Isolated preview database with the 13 physically scanned cards. Running detached on Sol; to keep it running across reboots run once on Sol: `sudo ~/Projects/pokemon-card-scanner/deploy/preview/install-preview.sh`. Workflow and open Windows items: UNATTENDED_WORKFLOW.md, WINDOWS_HANDOFF.md (M5-1 to M5-5).

## Pipeline status

| Stage | Status | Label |
|---|---|---|
| Windows scan service: duplex, 300/600 DPI, per-page writes + manifest, token auth, cancel, logging | Implemented; acquisition uses pytwain's event loop | hardware-tested (Codex, 2026-12-29: 2 batches, 27 cards, 54 images, 600 DPI duplex overscan with crop and rotation); reboot and interruption recovery not tested physically |
| Driver page metadata (TWEI_PAGESIDE, TWEI_DOCUMENTNUMBER, image layout document number) | Read per page and stored raw in the manifest | simulated; whether PaperStream provides them is unknown until `diagnose.ps1 -FeedTest` |
| Install / start / stop / diagnostics scripts | Implemented; Codex runs the service at Windows login with a supervised SSH tunnel | hardware-tested for startup at login and normal batches (Codex); recovery after a reboot with work in flight not tested |
| Transfer to Sol (sha256-verified, resumable, staged) | Implemented, auto-polling job | software-tested (real services, localhost) |
| Front/back pairing | Manifest v2: driver sheet numbers when available, else duplex order checked against driver page side (top/bottom), sequence and loading orientation (front first, Codex-verified) plus visual classification; first anomaly quarantines the rest of the batch | simulated (70+ tests) + hardware-tested on 1 batch (2 sheets paired correctly, also with each back recognised only from the other) |
| Visual front/back classification | Owner-confirmed back templates matched by local features (SIFT on central artwork, RANSAC similarity, aligned correlation), plus thumbnail signatures and batch clusters for designs without a template; no LLM | hardware-tested on 2 real backs; calibrated on 1,200 catalog fronts (0 called a back) and 120 augmented real backs (all recognised) |
| Inventory: permanent UUID, SKU, batch, scan order, box/row/divider/position, labels | Implemented; every physical sheet (incl. quarantined and skipped) keeps its slot | simulated + software-tested end to end |
| Persistent job queue (transfer, ingest, identify, price, draft, backup) | Implemented; restart recovery, retries, pause/cancel, NAS retry | simulated + software-tested end to end |
| Local identification (milestone 3 recognizer: region OCR, catalog, visual matching, qwen4 + qwen3-vl:32b escalation, calibrated gates) | Implemented; three decision levels (base identity, exact product, printing) | software-tested on independent held-out sets: test2 77.8% correct / 0.21% wrong (1,401 cards); test3 77.8% / 0.14% with escalation (699 cards), English 85.8%; test5 (795 cards, M4) balanced 82.1% / 2 wrong, thorough 82.8% / 1 wrong, both error types now blocked by gate rules |
| Manual corrections and confirmed-reference library | Implemented (API and review UI) | simulated |
| Collection profile (World Championship Deck excluded, owner-confirmed) | Implemented, reversible setting | simulated + software-tested on test4/test5 |
| Processing modes (Fast, Balanced, Thorough) and second pass on existing records | Implemented | software-tested on test4/test5 |
| Rapid review workspace (keyboard-first, zoom, magnifiers, candidate comparison, finish/edition/condition, search, undo, grouped review, sessions) | Implemented | simulated (API tests) + browser-tested on the synthetic demo inventory (24 checks) |
| Review queues, economic priority, deferred finish questions | Implemented | simulated; deferral replayed on held-out outputs |
| Human effort metrics (active time, per-session summary) | Implemented | simulated; no real review sessions measured yet |
| Dashboard (pipeline, value, processing, AI, effort, queues) | Implemented | browser-tested on demo data |
| Inventory browser, batch storage map, move, remove, search | Implemented | simulated + browser-tested |
| Supplemental photos for finish evidence | Implemented (upload and view) | simulated |
| LAN access guard (loopback and private networks; optional APP_TOKEN) | Implemented | simulated |
| TCGCSV catalog (English + Japanese) | Downloaded and indexed on Sol (59,564 cards) | software-tested |
| Pricing (eBay price from TCGplayer reference, fees, shipping, supplies, individual/lot/bulk) | Implemented; all costs are settings | simulated; fee defaults unverified |
| Local eBay listing drafts | Implemented; never claims unknown finish or unreviewed condition | simulated + software-tested |
| Publishing safeguards (selection, approval, confirmation, environment, audit, idempotency) | Implemented (first milestone) | simulated |
| Condition assessment | Not built; condition must be set by the reviewer (no Near Mint by default for publishing) | missing |
| Review UI for quarantine resolution and draft preview/approval | Not built (review covers identification, finish and condition) | missing |
| Orders / sold sync, repricing schedules | Not built | missing |
| User accounts on the main app | Not built (LAN guard and optional token only) | missing |

## eBay documentation check (official Inventory and Media API contracts, 2026-12-28)

| Item | Finding | Code |
|---|---|---|
| Image upload | No Inventory API image method exists; Media API `createImageFromFile` (POST /commerce/media/v1_beta/image/create_image_from_file, multipart field `image`, scope sell.inventory, 201 with Location header, URL via getImage) | Fixed in milestone 1; sandbox host unverified |
| Trading card condition | USED_VERY_GOOD + descriptor 40001 with 400010/400015/400016/400017 | Fixed |
| Title / description / images | Title max 80, description max 4000, up to 24 images | Enforced in drafts |
| Bulk limits | 25 per bulkCreateOrReplaceInventoryItem, bulkCreateOffer, bulkPublishOffer, bulkUpdatePriceQuantity (one SKU per price call) | Client chunks by 25 |
| Ending a listing | withdrawOffer (POST /offer/{id}/withdraw) ends a listing; deleteOffer is for unpublished offers | Fixed (was deleteOffer) |
| Repricing | updateOffer replaces the whole offer | Fixed in milestone 1 (bulkUpdatePriceQuantity; field names partly unverified) |
| getOffers empty vs 404, publishOffer on a published offer, Media API sandbox host, category 183454 item specifics | Not verifiable without credentials or from the docs read | Unverified; handled defensively |

## Blockers needing Patrick

1. **Physical test window on the gaming PC:** Codex needs the PC (not while gaming) to follow WINDOWS_HANDOFF.md, and your OK for one inbound firewall rule limited to Sol's address.
2. **25 expendable cards with numbered back stickers** for the acceptance test.
3. **eBay sandbox account and API keys** in Sol's `.env` (never in git) to validate the eBay calls; production stays disabled.
4. **Public repository:** still public; consider making it private (BRIEF.md contains a Tailscale IP and host names).
6. **Full catalog image library (optional):** about 3.9 GB for 59,564 reference images; would give candidates when nothing is read (the main source of catalog searches). Image permissions are unclear (IDENTIFICATION_ACCURACY.md M4.5). Not downloaded.
5. **Local worker question (open since milestone 1):** may sandboxed local workers run their generated tests for this repo? Until answered, the lead writes the code.

## Next

ROADMAP.md: physical acceptance test and calibration (300/600 DPI duplex; `scripts/physical_dataset.py` turns real scans plus a truth CSV into a benchmark), first measured review sessions, then retrieval when the number is not read, stamp and edition evidence from real scans, eBay sandbox validation, condition assessment.

Run the workspace on demo data: `python scripts/demo_fixtures.py`, then `SCANNER_DB_PATH=data/demo/scanner.db CATALOG_IMAGES_DIR=data/demo/catalog_images CATALOG_IMAGES_OFFLINE=1 PROCESSING_ENABLED=false LOCAL_VISION_ENABLED=false .venv/bin/python -m uvicorn app.main:app --port 9010` and open http://127.0.0.1:9010 (build the frontend first: `cd web && npm run build`).
