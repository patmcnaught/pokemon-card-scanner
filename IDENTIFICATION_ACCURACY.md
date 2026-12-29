# Identification Accuracy

Milestone 3 working document: failure analysis, design of the multi-stage recognizer, experiments and limits. Benchmark numbers live in BENCHMARK_RESULTS.md.

## 1. Failure analysis of the milestone 2 benchmark

Source: `data/benchmark/results-final.json`, configuration OCR + catalog + qwen4 fallback, clean catalog images, 133 cards (67 correct, 1 false positive, 65 review). Every non-correct card was re-run through the OCR stages to capture its signals (`scripts/analyze_failures.py`, output `data/benchmark/failure_analysis.json`).

| Rank | Category | Cards | Share of 66 | Detail |
|---|---|---|---|---|
| 1 | Multiple catalog entries (same name, number, total) | 26 | 39% | reprint/stamp/promo groups (Deck Exclusives, Prize Pack, League & Championship, Battle Academy, Miscellaneous) 14; same-set pattern variants (Prismatic Evolutions Poké Ball / Master Ball) 8; Shadowless / edition / other main set 3; English vs Japanese 2 |
| 2 | Printing / finish ambiguity | 18 | 27% | 1st Edition vs Unlimited, Normal vs Reverse Holo, with a material price difference; product identity itself was correct in all 18 |
| 3 | OCR collector number | 13 | 20% | missing 8 (small print, vintage layout, unusual position), wrong printed total 3, wrong number 2 |
| 4 | Japanese names | 7 | 11% | trainer and item names (the species table covers only Pokémon) and garbled stylised text |
| 5 | Card name not read | 1 | 2% | |
| 6 | False positive | 1 | 2% | Battle Academy 2022 stamped reprint accepted as Fusion Strike original by the low-value tie rule |

Not contributing: language identification of English cards, missing catalog metadata (the truth product was in the catalog for all 133), image preprocessing of the clean set (simulated scans lost only 1 to 3 more).

Priorities derived from this:
1. Separate base identity, exact product and printing (rank 2): 18 cards are correctly identified products whose finish needs confirmation, not full review.
2. Visual comparison among the tied candidates (ranks 1 and 4): the tied products mostly have different catalog images (stamps, patterns, different Japanese cards with the same number).
3. Region OCR with preprocessing and confusion correction (rank 3).
4. Remove the low-value auto-match policy (rank 6): low value no longer allows a guessed exact product.

## 2. Recognizer (app/services/recognizer.py)

| Stage | What it does | Evaluated alternatives |
|---|---|---|
| A preprocessing | High-resolution deskewed card crop, used only for recognition; originals and listing photos untouched | grayscale/CLAHE, sharpening and inversion are used as region-OCR variants; adaptive thresholding and glare handling not needed on the simulated scans |
| B OCR | Apple Vision on the whole card; if no number: full-width bottom strip of the original plus bottom/corner crops with CLAHE, sharpen, invert; all number readings kept; OCR confusions (O/0, I/1, S/5, B/8, Z/2) in number tokens; Japanese pass with species-name translation; vintage "Name 80 HP" titles cleaned | first-hit region OCR (lost cards to noise; replaced); no second OCR engine installed (no measured need) |
| C candidates | number + printed total (+ entries listed without a total); Latin-script readings never match Japanese products; one-digit corrections; fuzzy catalog names (+ HP) when no number; oversized (jumbo) and non-standard-back products excluded | containment name matching (caused 3 wrong matches; restricted to known suffixes) |
| D visual | Apple Vision feature print + OpenCV SIFT inliers against TCGplayer images of the candidates (fetched on demand, cached) and against human-confirmed scans of the same product | pHash (weaker); CLIP/DINOv2 not installed (would need model downloads + PyTorch; built-in engines were sufficient to reach the current limit, which is information, not features) |
| E model choice | qwen4 picks among listed candidates or "cannot tell"; if not accepted, qwen3-vl:32b is asked (escalation) | qwen3.6, qwen3-vl:30b, gemma3:27b (more wrong answers) |
| F decision | Pure, replayable gates over recorded signals; thresholds calibrated on the calibration split | weak agreement rules (rejected: wrong matches) |

Decision levels: base identity (name + number), exact product (TCGplayer productId), printing (finish/edition). Edition siblings (Base Set / Shadowless) and finish variants listed as separate products (Mirror Holofoil, ball patterns) are families: the family is accepted, the member is left for confirmation. Low value never justifies a guessed product; unresolved low-value cards are tagged bulk review.

Variant protections: stamped/promotional groups (League, Championship, Prize Pack, Battle Academy, prerelease, staff, Pokémon Center, Deck/Blister Exclusives, Miscellaneous) can only be chosen when visual and a model agree, also when such a product is the only candidate; World Championship Decks are excluded when the back is standard; English and Japanese printings are separated by script; identical artwork alone never decides (feature print and SIFT need a calibrated margin, or two models plus both engines must agree).

## 3. Results against the targets (held-out, simulated scans)

| Target | Result | Met? |
|---|---|---|
| >= 90% correct automatic | test2 77.8%; test3 77.8% with escalation (English 85.8%); post-hoc test3 estimate with corrected thresholds 84.7% | no |
| < 0.5% wrong automatic | test2 0.21%, test3 0.14% (95% upper bounds 0.63% and 0.81%) | point estimates yes; not statistically proven |
| < 10% manual review | 22% | no (finish confirmations are counted as correct, not review; 266 of test3's correct matches still need a quick finish choice) |
| >= 99.5% precision among automatic matches | 99.73% (test2), 99.82% (test3) | yes (lower bounds 99.2% / 99.0%) |
| < 2 s per card | 0.75 s without escalation; 2.3 s mean with escalation (median 0.15 s) | without escalation yes; with escalation about at the limit |
| zero paid inference, Apple Silicon | yes | yes |

## 4. Why coverage stops near 78 to 85%

Remaining reviews (test2, 308 cards): ties between products with the same name, number and total where visual cannot separate them (167; mostly reprints with identical artwork differing by a small stamp, holo pattern or border: World Championship Decks, Prize Pack, League, Deck/Blister Exclusives), name-only pools after an unreadable number (83; mostly vintage), true card never a candidate (46; basic energy with hundreds of printings, OCR misreads), Japanese number pools (9). These cases need information the current images do not give reliably: a stamp of a few millimetres, a holo pattern that a flatbed scan may not show, or a back that the benchmark does not have. Real fi-7160 scans at 600 DPI with the card back may change this in both directions.

## 5. Prioritized next improvements

1. Physical scans: rerun the benchmark harness on verified fi-7160 scans (600 DPI) and recalibrate; check the World Championship back assumption.
2. Stamp detectors for the most frequent tie competitors: a small template/feature check of the known stamp locations (Prize Pack logo, League stamp, Battle Academy icon) using the candidate's own catalog image as reference; it would resolve the largest review bucket without loosening any gate.
3. Back image as evidence: non-standard backs (World Championship, some promos) are visible in duplex scans.
4. Basic energy: treat as a bulk category by design (identify the energy type and era, not the exact product) since liquidation value is near zero.
5. Corrections: every manual correction becomes a regression case and a confirmed reference image for that product, which helps repeated cards in a collection.
6. Optional, with approval: a full-catalog image index (about 59,000 images, a few GB) for retrieval when OCR fails completely; and an image-embedding model (DINOv2 or SigLIP) if the built-in engines prove insufficient on real scans.
