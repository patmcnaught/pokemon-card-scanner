# Benchmark Results

<!-- M4 -->

# Milestone 3

All numbers are from Sol (M5 Ultra, 96 GB), local only, zero cloud inference. **No physical fi-7160 scans exist yet**: every query is either an independent card image (pokemontcg.io, English) or a TCGplayer image (Japanese, same source as the references), run both as-is ("clean") and through a scanner simulation ("sim": resolution change, background, skew, rotation, uneven light, colour shift, blur, noise, dust, border clipping, JPEG). Ground truth is the TCGplayer productId. Visual references are TCGplayer images, so for Japanese queries visual matching is same-source and optimistic.

Outcomes: **correct** = automatically matched to the exact product (or, for edition/finish families, to the family with the printing explicitly left for confirmation and the truth among the listed options); **wrong** = automatically matched to a different product; **review** = not accepted. Intervals are Wilson 95%.

## Datasets

| Set | Cards | Use | Notes |
|---|---|---|---|
| milestone 2 benchmark | 133 | baseline | TCGplayer images, same-source |
| dev | 453 | development, failure analysis | split by base card name (hash) |
| calibration | 409 | threshold calibration only | the model consulted on every multi-candidate pool so decisions can be replayed |
| test (original held-out) | 391 | evaluated once with fixed thresholds | four defects found here were then fixed (see below); kept as the official held-out result |
| test2 (fresh held-out) | 1,401 | evaluation of the fixed recognizer | base names never used in dev, calibration or test; built after the fixes |

812 + 783 candidate cards were excluded during dataset building because their true product was ambiguous inside the mapped set (mostly pattern variants): the benchmark under-represents those cards.

## Original held-out test (391 cards), thresholds fixed beforehand

| Run | Split / variant | n | Correct auto | Wrong auto | Review | Precision (95% CI) | Wrong rate (95% CI) | Top-3 recall | Printing determined | Mean / P95 s | CPU s | Peak RSS MB | Refs fetched |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| v1-ocr | test / sim | 391 | 189 (48.3%) | 0 | 202 (51.7%) | 100.00% [98.0, 100.0] | 0.00% [0.0, 1.0] | 79.8% | 91 of 189 | 0.142 / 0.331 | 54.8 | 427.2 | 0 |
| v1-ocr-llm | test / sim | 391 | 236 (60.4%) | 3 | 152 (38.9%) | 98.74% [96.4, 99.6] | 0.77% [0.3, 2.2] | 90.3% | 118 of 236 | 0.573 / 1.231 | 70.3 | 502.6 | 0 |
| r-ocr | test / sim | 391 | 203 (51.9%) | 0 | 188 (48.1%) | 100.00% [98.1, 100.0] | 0.00% [0.0, 1.0] | 82.6% | 93 of 203 | 0.205 / 0.635 | 80.8 | 464.0 | 0 |
| r-vis | test / sim | 391 | 231 (59.1%) | 1 | 159 (40.7%) | 99.57% [97.6, 99.9] | 0.26% [0.1, 1.4] | 82.6% | 106 of 231 | 0.583 / 2.598 | 248.9 | 1736.4 | 996 |
| r-vis-llm | test / sim | 391 | 280 (71.6%) | 1 | 110 (28.1%) | 99.64% [98.0, 99.9] | 0.26% [0.1, 1.4] | 82.6% | 143 of 280 | 1.272 / 2.0 | 244.8 | 1899.2 | 122 |
| r-vis-llm | test / clean | 391 | 290 (74.2%) | 4 | 97 (24.8%) | 98.64% [96.5, 99.5] | 1.02% [0.4, 2.6] | 88.2% | 147 of 290 | 0.686 / 2.067 | 197.6 | 931.1 | 94 |

Incremental benefit on the same cards (simulated scans): milestone 2 OCR 189 correct, 0 wrong; region OCR and catalog fixes +14 (203, 0 wrong); visual matching +28 (231, 1 wrong); constrained local-model choice +49 (280, 1 wrong). The milestone 2 "OCR + qwen4" fallback made 3 wrong matches on these cards.

Wrong matches on this set (all four fixed afterwards, with regression tests):
1. Venusaur Base Set matched as Base Set (Shadowless): an extra Celebrations reprint candidate disabled the edition-family rule (also: the query image may itself be a Shadowless card; pokemontcg.io does not distinguish).
2. Lightning Energy (DP) matched as Fire Energy (Base Set 2): the generic word "Energy" counted as a name match.
3. Grass Energy (Black and White) matched as Grass Energy (EX Holon Phantoms): OCR misread the printed total and a different real card matched exactly.
4. Florges (BREAKthrough) matched as its League stamped promo: visual alone chose between variants that differ by a small stamp.

Other metrics (full recognizer, sim): base identity (name + number) correct for 284 of 391; truth among candidates 93%; printing fully determined for 143 of the 280 correct matches (the rest need a finish/edition confirmation); 37 unresolved cards tagged bulk review (low value); model consulted for 231 cards; 1.27 s mean, 2.0 s P95; peak RSS 1.9 GB (Python process; qwen4 runs in Ollama, about 32 GB resident at 8k context).

## Development and calibration runs

| Run | Split / variant | n | Correct auto | Wrong auto | Review | Precision (95% CI) | Wrong rate (95% CI) | Top-3 recall | Printing determined | Mean / P95 s | CPU s | Peak RSS MB | Refs fetched |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| r-vis | dev / sim | 453 | 283 (62.5%) | 1 | 169 (37.3%) | 99.65% [98.0, 99.9] | 0.22% [0.0, 1.2] | 84.3% | 116 of 283 | 0.326 / 1.068 | 244.1 | 1936.8 | 89 |
| r-vis-llm-calib | calib / sim | 409 | 304 (74.3%) | 1 | 104 (25.4%) | 99.67% [98.2, 99.9] | 0.24% [0.0, 1.4] | 85.6% | 135 of 304 | 1.074 / 3.267 | 281.6 | 1871.3 | 1100 |

Calibration (replay of the acceptance gates over a threshold grid, target zero wrong matches): 305 correct, 0 wrong of 409 (Wilson lower bound on precision 98.8%); after the held-out fixes 302 correct, 0 wrong. Chosen thresholds are the code defaults in `app/services/recognizer.py`.

## Component experiments

| Experiment | Data | Result | Kept? |
|---|---|---|---|
| Visual engine on candidate pools (truth in pool) | 118 dev pools | top-1: SIFT 88%, Apple feature print 83%, pHash 76%; feature print + SIFT agree on 97, of which 91 correct | SIFT + feature print with calibrated margins; pHash dropped |
| "Strong visual alone" for name-only pools | calibration replay | no threshold added coverage without wrong matches | disabled |
| Accept model pick when it equals the visual top-1 without margins | calibration replay | +26 correct, +2 wrong (92% on those cards) | rejected |
| Region OCR, first number found | 60 dev cards | lost 3 cards versus milestone 2 (noise read as numbers) | replaced by collecting all readings |
| qwen4 constrained choice on hard pools | 147 calibration pools | right 83, wrong 32, cannot tell 32; 0.6 s | yes, only in agreement with visual |
| qwen3.6 constrained choice | same 147 pools | right 85, wrong 39, cannot tell 23; 0.6 s | no (more wrong answers) |

## Fresh held-out test2 (1,401 cards), code as of the original-test fixes

Base names never used in dev, calibration or test (isolation verified by `scripts/check_benchmark_isolation.py`). Evaluated before any fix it informed.

| Run | Split / variant | n | Correct auto | Wrong auto | Review | Precision (95% CI) | Wrong rate (95% CI) | Top-3 recall | Printing determined | Mean / P95 s | CPU s | Peak RSS MB | Refs fetched |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| r-ocr | test2 / sim | 1401 | 836 (59.7%) | 0 | 565 (40.3%) | 100.00% [99.5, 100.0] | 0.00% [0.0, 0.3] | 87.6% | 302 of 836 | 0.186 / 0.646 | 270.9 | 543.9 | 0 |
| r-vis | test2 / sim | 1401 | 905 (64.6%) | 1 | 495 (35.3%) | 99.89% [99.4, 100.0] | 0.07% [0.0, 0.4] | 87.6% | 346 of 905 | 0.496 / 1.999 | 786.5 | 4353.2 | 2834 |
| r-vis-llm | test2 / sim | 1401 | 1090 (77.8%) | 3 | 308 (22.0%) | 99.73% [99.2, 99.9] | 0.21% [0.1, 0.6] | 88.2% | 445 of 1090 | 1.015 / 2.812 | 807.3 | 1852.9 | 392 |

Full recognizer on test2: English independent images 969 of 1,263 correct (76.7%), 2 wrong; Japanese same-source 121 of 138 (87.7%), 1 wrong. Precision 99.73% (95% CI 99.2 to 99.9); wrong-match rate 0.21% (95% CI 0.07 to 0.63), so the 0.5% target is met on the point estimate but not proven by the interval. Base identity correct for 1,227 of 1,401. Mean 1.0 s, median 0.16 s, P95 2.8 s per card.

Wrong matches on test2 (fixed afterwards with regression tests): Unown [W] matched as Unown [M] (prefix name containment); Leavanny matched as its Deck Exclusives variant (visual alone on a subtle variant); Japanese Will's Xatu matched as Will's Exeggutor (one-digit misread plus weak single-candidate visual confirmation).

Remaining reviews on test2 (308): number ties with the truth in the pool 167 (qwen4 right 66, no answer 56, wrong 45), name-only pools with the truth in the pool 83, truth not among candidates 46, Japanese number pools 9. The most frequent competitor in unresolved ties was a World Championship Deck reprint (168 competitor entries), then Prize Pack (44), League & Championship (26), Deck Exclusives (16), Blister Exclusives (13).

## Local model comparison for constrained candidate choice (147 hard calibration pools)

| Model | Right | Wrong | Cannot tell | Mean time per call | Resident memory |
|---|---|---|---|---|---|
| qwen4:35b-a3b-nvfp4 | 83 | 32 | 32 | 0.6 s | about 32 GB (8k context) |
| qwen3.6:35b-mlx | 85 | 39 | 23 | 0.6 s | 46.6 GB |
| qwen3-vl:32b | **96** | **9** | 42 | 16.7 s | 22.7 GB |
| qwen3-vl:30b | 87 | 27 | 33 | 6.0 s | 20.0 GB |
| gemma3:27b | 84 | 40 | 23 | 2.4 s | 16.8 GB |

qwen3-vl:32b makes a quarter of qwen4's wrong choices but is about 28 times slower, so it is used only as an escalation when qwen4's choice is not accepted, and its answer still needs to agree with the visual winner. New models pulled for this comparison (disk): qwen3-vl:32b 20 GB, qwen3-vl:30b 19 GB, gemma3:27b 17 GB.

## Rules evaluated by calibration replay (no held-out data used)

| Rule | Calibration effect | Kept? |
|---|---|---|
| Stamped variants (League, Prize Pack, Battle Academy, ...) need visual + model agreement | 302 to 299 correct, 0 wrong | yes (safety) |
| Deck/Blister Exclusives as subtle variants; single-candidate visual confirmation requires feature print <= 0.55 and SIFT >= 80 | to 284 correct, 0 wrong | yes (safety) |
| Exclude World Championship Deck products when pairing recognized a standard back | 284 to 290 correct, 0 wrong | yes (assumption: WCD cards have a distinct back; verify physically) |

## Benchmark isolation and reproducibility

- Dataset files are never overwritten by the builder (explicit `--force` required); result files are never overwritten (timestamp suffix); every result records git commit, dataset SHA-256 and thresholds.
- `data/benchmark2/MANIFEST.json` holds dataset hashes.
- Known flaw: the original dev, calibration and test splits share 4 to 7 base names each, because the name normalizer was fixed after those splits were drawn (the split is a hash of the normalized name). test2 and test3 share no base names or products with any other set.
- The benchmark passes "standard back" to the recognizer because its cards come from regular sets; in production this comes from duplex pairing.


## Fresh held-out test3 (699 cards): with and without escalation

Base names used in no earlier set (verified). Built and run once after the test2 fixes; same code, same thresholds, same cards for both runs. Skews modern (the older series' names were largely used by earlier sets): Sword & Shield 155, Scarlet & Violet 129, Sun & Moon 102, Japanese 141, vintage under 60.

| Run | Split / variant | n | Correct auto | Wrong auto | Review | Precision (95% CI) | Wrong rate (95% CI) | Top-3 recall | Printing determined | Mean / P95 s | CPU s | Peak RSS MB | Refs fetched |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| r-vis-llm | test3 / sim | 699 | 528 (75.5%) | 1 | 170 (24.3%) | 99.81% [98.9, 100.0] | 0.14% [0.0, 0.8] | 89.6% | 256 of 528 | 0.749 / 2.274 | 381.9 | 2438.7 | 1337 |
| r-vis-llm-esc | test3 / sim | 699 | 544 (77.8%) | 1 | 154 (22.0%) | 99.82% [99.0, 100.0] | 0.14% [0.0, 0.8] | 89.7% | 264 of 544 | 2.306 / 11.727 | 347.5 | 1564.1 | 2 |

| | Without escalation | With escalation (qwen4 then qwen3-vl:32b) |
|---|---|---|
| Correct automatic | 528 of 699 (75.5%) | **544 (77.8%)** |
| Wrong automatic | 1 (0.14%, 95% CI 0.03 to 0.81) | 1 (same card) |
| Review | 170 (24.3%) | 154 (22.0%) |
| English independent (558) | 464 (83.2%) | **479 (85.8%)** |
| Japanese same-source (141) | 64 (45%) | 65 (46%) |
| Exact product with printing known | ~~269~~ **256** (corrected, see milestone 4 "Reporting correction") | ~~277~~ **264** (corrected) |
| Exact product, finish to confirm | 258 (+13 with no printing listed) | 266 (+13 with no printing listed) |
| Family match, edition to confirm | 1 | 1 |
| Base identity (name + number) correct | 627 | 628 |
| Top-3 recall | 89.6% | 89.7% |
| Escalation rate | none | 81 cards (11.6%) |
| Time per card: mean / median / P95 | 0.75 / 0.27 / 2.27 s | 2.31 / 0.15 / 11.7 s |
| Accepted via the two-model + two-visual-engine rule | none | 14 |

Escalation added 16 correct matches and no wrong ones on unseen data, at about 1.5 s extra mean time per card.

The one wrong match (both runs): Garchomp C (Supreme Victors) matched as its League promo. TCGplayer lists the regular card as number "60" without a printed total, so it never became a candidate and the stamped promo looked unique. Fixed afterwards: entries without a total are candidates, and a lone stamped candidate needs model agreement or strong visual confirmation (regression tests).

Japanese coverage fell from 88% (test2) to 46% (test3). Cause: the single-candidate visual confirmation thresholds added after test2 (feature print <= 0.55, SIFT >= 80) were set by hand from one example, not calibrated; correct Japanese matches scored 0.55 to 0.61. Recalibrated on the calibration split to feature print <= 0.70, SIFT >= 150 (306 correct, 0 wrong; the recorded test2 Xatu error, 0.733 / 42, stays rejected). **Post-hoc estimate** (replaying test3's recorded signals with the corrected thresholds; test3 informed this change, so this is not a held-out result): 575 correct (82.3%) without escalation, 592 (84.7%) with escalation, 1 wrong.

## Escalation experiments (calibration split, replay unless noted)

| Experiment | Result | Kept? |
|---|---|---|
| Escalate to qwen3-vl:32b, accept only if it agrees with a clear visual winner | +2 correct of 67 escalated, 0 wrong | yes, but little effect alone |
| Accept when qwen4 and qwen3-vl pick the same candidate (rule A) | +30 correct, +2 wrong | rejected |
| Accept when both models pick it and both visual engines rank it first, no margin (rule B) | +21 correct, 0 wrong; test3: 14 accepted, 0 wrong | yes |
| qwen3-vl:32b with 768 px images instead of 1024 | right 92 / wrong 8 / cannot tell 47 (vs 96 / 9 / 42); 20.6 s vs 16.0 s per call | no (not faster, slightly worse) |
| qwen4 repeated on the same pools | right 80 / wrong 35 vs 83 / 32 first time | finding: not fully deterministic at temperature 0 |

## Throughput (Sol M5 Ultra, nothing else loaded)

qwen3-vl:32b escalation requests: 17.3 s each sequentially; 14.6 s effective at 2 concurrent requests (+16%); no further gain at 4 (compute-bound). The app now gives each model its own request cap (escalation 2) and runs identification jobs 3 at a time so OCR and visual work (CPU, Neural Engine) overlap model calls (GPU). End-to-end batch throughput with this setting has not been measured yet. At the test3 escalation rate (11.6%) sequential processing averages about 2.3 s per card (about 26 cards per minute, roughly 40 minutes for 1,000 cards).

## Remaining limitations

- No physical fi-7160 scans: all accuracy figures are on catalog-quality images and simulated scans.
- Japanese results use same-source images (optimistic for visual matching).
- Cards whose true product was ambiguous inside its set (pattern variants) were excluded when building the datasets (about 800 per build), so those cases are under-represented.
- Coverage is below the 90% target: the review pile is dominated by reprints with identical artwork that differ only by a small stamp or holo pattern, by unreadable vintage numbers, and by basic energy with hundreds of near-identical printings.
- The World Championship Deck exclusion assumes those cards have a distinct back; verify with a physical card.
- The sub-0.5% wrong-match target is met on every held-out point estimate (0.14% to 0.26%) but the 95% intervals reach 0.6% to 0.8%; proving it needs about 600+ held-out cards with zero errors.
