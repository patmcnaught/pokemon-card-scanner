# Identification Accuracy

Working document: failure analysis, recognizer design, experiments and limits. Benchmark numbers live in BENCHMARK_RESULTS.md. Milestone 4 first; milestone 3 below.

# Milestone 11: identification accuracy and premium protection

All simulated-set numbers use config `r-vis` in fast mode (OCR, catalog, both visual engines, no language model), so the difference between columns is the code. The balanced and unattended modes with local models were not re-run (about an hour per run). Tables come from `scripts/id_eval.py` on frozen result files. Nothing was tuned on held-out data.

## Sets

| Set | Cards | Role |
|---|---|---|
| dev | 453 | development (analysis and tuning) |
| calib | 409 | calibration (threshold checks) |
| test6 | 882 (English 791, Japanese 91) | **new held-out set**, built for this milestone (`build_benchmark.py --fresh-holdout --any-bucket --seed 2031`): base names never used in any earlier set. Measured twice, before and after, with no per-card inspection in between |
| test5 | 795 | earlier held-out set (used in M8); re-measured as a regression check only |
| physical | 2 x 22 real scans | the owner's 22 cards scanned twice on 2026-12-29 (development data: inventory) |

## Before and after

Before = `448378b` (the recognizer as deployed at `30faf6d`); after = `3c77462` and later (visual-only path).

| Metric | dev before | dev after | calib before | calib after | test6 before | test6 after |
|---|---:|---:|---:|---:|---:|---:|
| Cards | 453 | 453 | 409 | 409 | 882 | 882 |
| Automatic identification % | 63.4 | 67.1 | 59.9 | 65.5 | 71.9 | 74.6 |
| Correct automatic % | 62.7 | 66.4 | 59.2 | 64.8 | 71.7 | **74.4** |
| Incorrect automatic (cards) | 3 | 3 | 3 | 3 | 2 | **2** |
| Top-1 candidate % | 78.6 | 78.6 | 77.3 | 77.3 | 82.5 | 82.5 |
| Top-3 candidate % | 84.1 | 84.1 | 85.1 | 85.1 | 87.1 | 87.1 |
| Top-5 candidate % | 86.5 | 86.5 | 87.8 | 87.8 | 90.2 | 90.2 |
| Unresolved % | 36.6 | 32.9 | 40.1 | 34.5 | 28.1 | 25.4 |
| Manual intervention % (identity or exact printing) | 71.7 | 70.6 | 75.6 | 72.9 | 70.4 | 69.7 |
| Seconds per card (mean / p95) | 0.84 / 1.64 | 0.94 / 1.74 | 0.87 / 1.61 | 0.93 / 1.70 | 0.94 / 2.00 | 0.84 / 1.47 |

test5 regression check (held-out in M8, not used here): `695da8d` (M8) 541 correct / 0 wrong / 254 review (68.1%); milestone 11 563 / 0 / 232 (70.8%), top-3 88.8%.

The dev and calib "after" runs used a visual-only distance of 0.60. The final 0.70 (replayed on their recorded signals) accepts 5 more correct cards and no wrong ones; test6 was measured with the final 0.70.

Physical scans, fast mode, the deployed code `30faf6d` vs milestone 11 (`scripts/physical_regression.py`, private report in `~/pcs-private/m11-physical/report.md`):

| Metric | 30faf6d batch 141349 | M11 141349 | 30faf6d batch 165012 | M11 165012 |
|---|---:|---:|---:|---:|
| Correct automatic | 19/22 | **21/22** | 19/22 | **21/22** |
| Incorrect automatic | 0 | 0 | 0 | 0 |
| Unresolved | 2 | 0 | 2 | 0 |
| Thorough passes needed | 2 | 0 | 2 | 0 |
| Seconds per card | 2.5 | 1.63 | 2.09 | 1.54 |

The two gains are the Basic Lightning Energy and Basic Water Energy (Mega Evolution Energies), now accepted by the visual-only path. The remaining card is the Eevee whose exact product the owner has not confirmed.

Breakdowns by generation, layout (full or special art vs regular frame) and rarity are in `~/pcs-private/m11-idEval.md` (regenerate with `scripts/id_eval.py`). The remaining held-out errors were not inspected card by card, to keep test6 unseen.

## Where the 90% target stands

Correct automatic identification of the catalog product is 74.4% on held-out test6 in fast mode, 21 of 22 on the physical cards. It is not 90%.
- About 70% of cards still need a person for something, and most of that is the exact printing (finish), not the product.
- Top-5 recall is 90.2%: on about 10% of held-out cards the true card is not among the first five candidates at all, and no acceptance rule can fix that. Candidate generation (reading the number and name) is the limit.
- Lowering thresholds to close the gap was not done.

## What changed

| Change | Evidence | Result |
|---|---|---|
| Visual-only acceptance when neither the collector number nor the name was read (`Recognizer._visual_only`) | dev: 33 of 166 unresolved cards had no text read and the right card was first for 25; every wrong top pick had distance 0.84 or more and 13 or fewer inliers, most right ones under 0.70 with 150 or more | dev +17, calib +23, test6 +24 correct, 0 new wrong. Guards: calibrated confirmation strength, clear margin, never with stamped, reprint, anniversary or same-name candidates, never at $50 or more |
| Premium variant protection (`app/services/premium.py`) | 3,230 catalog card groups share name and number across sets | Bulk and lot routes hold for same-card special releases in other sets; review shows product vs exact printing with every plausible printing and its reference value |

## Investigated, not adopted

| Idea | Why not |
|---|---|
| Fix the three dev "errors" on Basic Energy (truth Mega Evolution Energies, matched Scarlet & Violet Energies) | The benchmark image for the MEE product prints "SVE EN 003": the card is physically identical to the SVE product, and the catalog lists both. A ground-truth ambiguity, not a recognizer error; left as is and documented |
| Learned candidate ranking | Not built. Top-1 already leads top-3 by only 5 to 7 points, and the cases between them are stamped variants and same-artwork reprints that the available signals cannot separate; a ranker trained on them would learn to guess |
| Image embeddings or region perceptual hashes as a new engine | The visual-only gain came from scoring the existing Apple feature print and SIFT on candidates that were already retrieved; a new engine would need its own calibration set and was out of reach in this milestone |
| Lowering acceptance thresholds | Forbidden by the brief and by the error budget |

## Premium and variant protection

- **Product vs exact printing:** `premium.printing_status()` separates the two. The review detail shows the plausible printings of the product and the special-release products of the same card, each with its catalog reference value (never a sum, never proceeds).
- **Tags from catalog metadata only:** Master Ball or Poke Ball pattern, Gold or Hyper Rare, Illustration Rare, Special Illustration Rare, Ultra Rare and special rarities, Pokemon Center, promotional stamp, 1st Edition, Shadowless, error print, alternate art, special holo, reverse holo printing.
- **Texture:** "textured" means "this rarity is usually textured (not verified from the scan)". No foil or texture detection is claimed.
- **Bulk:** an unresolved card never goes to bulk (unchanged), and now neither does a resolved ordinary card with a same-card special release in another set, until a person confirms.

# Milestone 8: physical rescan reliability

Details, root causes and before and after tables in VALIDATION_HANDOFF.md "Milestone 8". Evidence added to the recognizer:

| Evidence | What it separates | Measured | Used as |
|---|---|---|---|
| Basic Energy title structure ("Basic <token or nothing> Energy", title area only) | a Basic Energy card whose type symbol OCR could not read | `Basic • Energy`, `Basic 4 Energy`, `Basic C Energy`, `Basic Energy` on the 4 physical Energy scans | permission to take the type from the image; never a type by itself |
| Central Energy glyph (shape vs 703 catalog reference glyphs, all eras, plus card-colour conflict check) | the nine Basic Energy types | leave-one-out 670 right / 0 wrong / 33 unknown; 789 catalog images 674 / 0 / 115; physical 4 of 4 (0.66 to 0.95); 0 of 40 physical non-Energy fronts typed | name evidence for Basic Energy candidates (0.92 when equal; 0.30 on conflict; 0.80 when unknown) |
| Anniversary logo layout (red open 3 and closed 0, two dark ear tips, normalised by digit spacing) | any-size 30th Celebration logo, incl. the oversized gold Pikachu silhouette (56% of card width) | 0 of 5,134 non-anniversary catalog images; physical: both oversized Pikachus (0.91 to 0.94) and every yellow logo in both batches, 0 of 30 non-logo fronts per batch | presence evidence only (missing-logo rule unchanged) |
| Printed set code from region crops (all crops that read one must agree) | the printed code when the full-card OCR missed it | original Mega Gardevoir ex: `MEP EN 032` in 6 crops | candidate retrieval, as a full-card read |

Removed: the 0.86 floor on the closest-name fallback (inflated "Energy" to R Energy; also carried one correct physical match, Mewtwo ex 157/128, now matched on its real similarity). Candidate order now puts acceptance-relevant support (printed code and number, number, corrected number, name only) before name score.

Experiments that did not work for the oversized logo (kept for the record): the outline templates scaled 1.9 to 2.8x (Pikachus 0.34 / 0.39, plain cards up to 0.39); silhouette outline on the edge map (Pikachus 0.29 to 0.33, a Basic Energy 0.33); saturation silhouette (catalog positives scored below negatives); a template averaged from 30 catalog Pikachu Rare edge maps (physical 0.27 to 0.34 vs non-logo up to 0.30); a template cut from one physical Pikachu tested on the other (0.27 to 0.34 vs at most 0.20, too thin a margin and built from test data).

# Milestone 4

## M4.1 Where review effort goes (held-out results, `scripts/review_buckets.py`)

| Review cause | test2 (1,401) | test3 (699, escalation) |
|---|---|---|
| Stamped or promo variant among candidates (Prize Pack, League, Deck/Blister Exclusive, prerelease, staff) | 190 (13.6%) | 49 (7.0%) |
| Japanese: number read, visual does not confirm one candidate | 10 (0.7%) | 55 (7.9%) |
| Number and name not read: true card never a candidate | 48 (3.4%) | 30 (4.3%) |
| Reprints with the same number and name, visual not decisive | 33 (2.4%) | 5 (0.7%) |
| Number not read: name-only or corrected pool | 9 (0.6%) | 7 (1.0%) |
| True product missing although number read | 2 (0.1%) | 5 (0.7%) |
| Basic or special energy with many printings | 3 (0.2%) | 0 |

The World Championship ties that dominated M3 are gone: the collection profile excludes those products (owner-confirmed). The largest workflow load is not product identification but **finish confirmation**: 399 to 453 cards per 1,000 have a known product and an open finish. Most of these are worth little in every finish: 75% (test3) and 48% (test2) of finish questions are on cards where even the most valuable printing would not reach the minimum net proceeds for an individual listing. These are now deferred (REVIEW_WORKFLOW.md): the finish stays unknown and the card goes to a lot or bulk.

## M4.2 Changes and how each was evaluated

| Change | Evaluation | Result |
|---|---|---|
| Collection profile: World Championship Deck excluded (owner-confirmed); an exclusion needs positive visual support when it makes a candidate unique | test4/test5 balanced with the profile on vs off, same cards | BENCHMARK_RESULTS.md "Collection profile" |
| Back-design inference removed from processing | Unit tests for driver, duplex-order, filename and unpaired cards | Pairing never passes back information |
| Matches with no listed or only unpriced printings need a finish | Reporting correction (13 test3 matches looked resolved) | Defect fixed; regression test |
| Thorough second pass on unresolved cards (number regions at 3x with five preprocessing variants, title band, twice the visual candidates; the first pass's result is kept unless the second is accepted) | test4/test5 thorough vs balanced | BENCHMARK_RESULTS.md "Processing modes" |
| Deferred finish questions | Replay on test2/test3 held-out outputs with catalog prices | 302 of 635 and 208 of 279 finish questions deferred |
| High-value name-only rule (no acceptance from a name-only pool for products worth $50 or more) | Added after the test5 error; replay on all recorded runs | Removes the test5 error and no other; costs 3 to 18 correct matches per set |
| Classic Collection reprint rule (when an anniversary reprint with the same artwork and number is a candidate, model and visual agreement cannot accept) | Added after the second test5 error (Dark Tyranitar 19/109); replay on all recorded runs | Removes 2 errors (test2, test5) for 8 correct matches on about 3,400 cards; a broader guard on every stamped variant was rejected (20 to 44 correct per test5 run) |

## M4.3 Second-pass techniques: evaluated, deferred or rejected

| Technique | Status | Reason |
|---|---|---|
| Higher-resolution targeted crops, extra OCR preprocessing (3x, CLAHE, sharpen, invert, Otsu, plain) | Implemented as Thorough mode, benchmarked | It targets "number not read". Results: BENCHMARK_RESULTS.md |
| Additional candidate comparison (twice the visual pool) | Part of Thorough mode | Same |
| Independent model verification | Already in Balanced (qwen3-vl:32b escalation with visual agreement) | M3 |
| HP extraction | Already used for name-only pools (M3) | |
| Localized stamp detection | Deferred to real scans | Catalog references and simulated scans do not show the few-millimetre stamps reliably; the review UI shows the scan's stamp area next to each candidate's instead |
| Set symbol recognition | Deferred to real scans | The symbol is about 2 mm; at the benchmark's catalog resolution the crops are a few pixels. Shown as a magnifier for the reviewer |
| Copyright year, illustrator, attack names | Not started | The catalog index has no illustrator or attack text, so these cannot separate candidates without a new data source |
| Border comparison (yellow vs silver, Shadowless shadow) | Deferred to real scans | Requires real print colour; the magnifiers and comparison strip cover it for review |
| Another general model comparison | Not done | The brief asks for one only against a specific failure category; none of the remaining categories is a model-choice problem |

## M4.4 Finish and edition: what a static scan can show

| Property | Static flatbed scan | Needs changing light or angle |
|---|---|---|
| 1st Edition stamp, Shadowless (no shadow on the art box), promo, prerelease, staff, Pokémon Center and other stamps | Yes: printed ink, visible at 300 to 600 DPI | No |
| Set symbol, collector number, border colour, text differences | Yes | No |
| Holofoil (art box foil) | Uncertain: flatbed light is fixed, so foil may appear as flat grey, glare or texture depending on the pattern | Usually: foil flashes as the light angle changes |
| Reverse holofoil (foil outside the art box) | Uncertain, as above | Usually |
| Special patterns (Poké Ball, Master Ball, cosmos, cracked ice) | Pattern shape may be visible as texture; not verified | Usually |

**Accuracy is not claimed for any automatic finish detection: no real scanner samples exist.** What is in place:
1. **Catalog elimination:** only the product's catalog printings are offered (a common with Normal and Reverse Holofoil never shows Holofoil). Edition siblings that are separate catalog products (Base Set vs Shadowless) are offered as an edition question.
2. **Fast manual confirmation:** N / H / R / F / U keys, prices shown per option, grouped review for identical physical cards after an explicit confirmation.
3. **Deferral:** finish questions that cannot change what happens to the card are deferred (never guessed).
4. **Supplemental photo workflow:** for cards where the finish matters, V flags the card and Attach photo stores a phone photo taken with light at an angle (or a stamp close-up). Recommended capture: card flat on a dark surface, phone directly above, a desk lamp moved from one side to the other, two photos. The reviewer compares them; foil areas change brightness and flat ink does not. No automatic decision is made from photos.

Candidate techniques once real scans exist (in order): (a) stamp and edition template comparison of the scan's stamp, edition-mark and border regions against each candidate's own reference; (b) texture statistics (local variance, high-frequency energy) inside and outside the art box, calibrated on scans of known normal, holo and reverse-holo cards; (c) analysis of the two angled-light photos (difference image by region). Each would be accepted only with a calibrated, held-out false-positive rate.

## M4.5 Visual reference library

- **Owner library (built):** a manual choice in review (or a correction) stores the card's scan as a confirmed reference for that exact product (`confirmed_references`, with source `review:<action>` or `correction`), keeps the original prediction on the card and keeps the physical inventory id. Visual matching compares new scans with up to five confirmed references for that product, as well as the catalog image. A reference supports only its own product. Unverified predictions are never added. The finish or condition of one copy is never applied to another copy.
- **Full catalog library (not downloaded; needs approval):** 59,564 products at a measured 64.7 KB per 400 px TCGplayer image = **about 3.9 GB**, plus about 0.2 GB of feature-print vectors (SIFT descriptors computed on demand, or about 3.8 GB if precomputed). Benefit: candidates for cards whose number and name are not read (30 of 699 in test3, the main source of catalog searches) by nearest-neighbour search over the whole catalog instead of an empty pool; expected to turn part of the "search" bucket into "choose among candidates". **Permissions are unclear:** TCGCSV's FAQ says of card images "For the most part, you can't" use them; pokemontcg.io states no image terms. Images would stay local and uncommitted. The current on-demand cache already holds 10,580 references (668 MB).

# Milestone 3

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

## Physically verified examples (fi-7160, 600 DPI duplex)

Private regression fixtures (`~/pcs-private/physical/`, never committed; truth confirmed by Codex). They prove failure types are fixed; two cards are not an accuracy rate. Tests: `tests/test_physical_fixtures.py` (skipped where the folder is absent).

| Page | Truth | Before fixes (blind, all modes) | After fixes (all modes) | What was wrong |
|---|---|---|---|---|
| 1 | Basic Grass Energy, MEE EN 009, 30th anniversary stamp (713248) | review: true product never a candidate | matched 713248 | energy icon read as "+", number printed without a total, set code unused |
| 2 | Standard English back | unclassified, sheet quarantined | back (template features 556, correlation 0.99) | no back reference in a 2-card batch; scanner crop made the two backs look different |
| 3 | Nidoran F, 30C EN 087/128, 30th anniversary stamp (716483) | review in Fast and Balanced, matched only in Thorough | matched 716483 | "♀" read as "+": name score 0.5 dropped the right product |
| 4 | Standard English back | unclassified; crop cut it to a piece of artwork | back; crop rejected, original kept | dark border taken for scanner background |

Observed on real scans and not in the simulated benchmarks: hardware auto-crop trims 0.5 to 3.5 mm of card edge and differs per page; symbols (gender, energy) come out of OCR as "+"; modern set codes and language codes are read reliably ("30C EN", "MEE EN"); small print (flavour text, illustrator) is read correctly at 600 DPI.

## Anniversary reprints (physical test 3)

| Evidence | What it separates | Measured | Used as |
|---|---|---|---|
| Anniversary logo (edge-shape template match, any position and orientation) | reprint vs original with the same artwork and number | stamped physical fronts 0.685 to 0.934 (13/13, leave-one-template-out); backs <= 0.40; originals <= 0.45; 0 of 1,000 non-anniversary images >= 0.65 | decision evidence (present only) and safeguard |
| Printed set code ("30C EN", "MEE EN") | modern anniversary sets vs others | read on all modern 30th Celebration fronts | candidate retrieval |
| Original collector number and set symbol | nothing: reprints keep them | Sneasel 25/111, Delcatty 5/109, Crobat G 47/127 all shared with the originals | candidates only |
| Gold textured border | Classic Collection vs modern cards on physical scans | gold share 0.77 to 0.90 and texture 13.5 to 17.5 vs <= 0.14 and <= 8.3 | observation only (vintage originals have yellow borders; untested physically) |
| Copyright line | era, not printing | reprints keep the original line (e.g. "1995-2000", "2009") | not used |
| Local vision models | not needed | gate cannot accept same-artwork pairs on agreement; calls skipped | not used for these pairs |

Candidate generation: misread level text ("1V.44") and stylised suffix glyphs ("&" for G) are handled in names; with the name matched, the number 47/127 brings in both the Platinum original and the Classic Collection reprint, and the logo decides. Top-3 recall on test 3 went from 9/10 to 10/10 (regression).

