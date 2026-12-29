# Benchmark Results

# Physical batches (fi-7160, real scans)

| Batch | Cards | Status | Result |
|---|---|---|---|
| batch-20261229-104234 (test 1, hardware crop) | 2 | scored (truth by Codex) | 2 of 2 paired and correct in all modes (after the test 1 fixes; blind: 0 to 1 of 2) |
| batch-20261229-112351 (test 2, overscan) | 1 | scored | 1 of 1 in all modes (after the DPI fix; blind: quarantined) |
| batch-20261229-113415 (test 3, blind) | 10 | scored (truth by Codex) | blind at 325a5589: 7 correct, 0 wrong, 3 review in every mode, top-3 recall 9/10; regression after the reprint work (ef5035f, informed by this batch): 10 correct, 0 wrong, top-3 10/10, 1.0 to 1.4 s per card |

Negative control (simulated, 14 originals with Classic Collection twins): 0 classified as reprints, all left for review. Calibration split after the reprint work: 284 correct, 0 wrong.

Physical results are private (`~/pcs-private/physical/results/`); scoring uses `scripts/physical_run.py --score` on the frozen result.

# Milestone 4

All numbers are simulated scans of catalog reference images (pokemontcg.io queries, TCGplayer references), not physical scans. Result files in `data/benchmark2/results/` are never overwritten; provenance (commit at start of run, collection profile, mode, thresholds) is stored in each summary.


## Milestone 8 A/B (2026-12-29): name-score and Energy changes on the held-out simulated sets

Config `r-vis`, fast mode (OCR, catalog, both visual engines, no language model: deterministic, so the difference is the code), thresholds `data/recognizer_thresholds.json`, run back to back on the same machine: `9ec16f0` (worktree) then `695da8d` (code identical to the commit; the dirty flag is uncommitted docs and harness edits).

| Set | 9ec16f0 correct / wrong / review | 695da8d correct / wrong / review | Per-card transitions | Top-3 |
|---|---|---|---|---|
| test5 (795) | 535 / 0 / 260 | 541 / 0 / 254 | review to correct 6; correct to anything else 0 | 88.0% to 88.8% |
| test4 (139) | 71 / 0 / 68 | 71 / 0 / 68 | none | 41.7% to 43.2% |

Removing the 0.86 fallback floor and ordering by support cost no correct match on either set. Mean time 0.80 to 0.78 s (test5), 0.98 to 0.91 s (test4). Not run: the balanced configuration with the local models (about an hour per run and per commit); the gate and model paths are unchanged, but a model-in-the-loop A/B would be the next check if needed.

## Definitions (one implementation: `app/services/id_metrics.py`)

| Level | Meaning |
|---|---|
| Base identity | Right card name and number, any product (a reprint counts) |
| Exact product | Matched, and neither "printing" nor "product" left to confirm |
| Family | Matched to an edition/finish family; the exact printing is still open. Never counted as fully resolved |
| Printing known | Exact product, a printing set, and no finish question left |
| Edition known | Exact product with no edition question left |
| Printing-only confirmation | Exact product right; only the finish needs one click |
| Condition review | Always needed before listing (not part of identification) |
| Draft eligible | Printing known and condition reviewed |
| Approval eligible | Draft eligible, draft ready and priced |
| Wrong | Accepted automatically and not the true product or its family |

`scripts/benchmark_v2.py recompute` rewrites every older result's summary with these definitions into `results/recomputed/` (the originals are untouched).

## Reporting correction (test3)

The milestone 3 hand table said 277 test3 cards had a known printing with escalation (269 without). The shared implementation gives **264** (256 without). The 13 extra cards were correct matches with nothing left to confirm whose product has no printing listed, or several unpriced printings. A card without a printing is not ready to list, so they are now asked a finish question (`needs=["finish"]`), and the table above is annotated in place.

## New held-out sets

| Set | Cards | Built with | Notes |
|---|---|---|---|
| test4 | 139 (130 Japanese, 9 English) | `--fresh-holdout`, test bucket only | The test bucket had run out of English names never used anywhere |
| test5 | 795 (701 English, 94 Japanese) | `--fresh-holdout --any-bucket`, seed 2028 | Base names never used in any earlier split, any bucket |

`scripts/check_benchmark_isolation.py`: test4 and test5 share no base names with each other or any earlier split (the only overlaps are the known dev/calib/test ones from milestone 3).

## test5 (795 cards)

| Run | Code | Correct | Wrong | Review | Top 3 | Escalations | Mean / median / P95 s |
|---|---|---|---|---|---|---|---|
| Fast | before the $50 rule | 621 (78.1%) | 1 | 173 | 85.7% | 0 | 0.90 / 0.30 / 3.2 |
| Balanced, profile on | before the $50 rule | 653 (82.1%) | 2 | 140 | 85.7% | 135 | 4.25 / 0.24 / 20.7 |
| Balanced, profile off | with the $50 rule | 636 (80.0%) | 1 | 158 | 85.5% | 154 | 4.48 / 0.33 / 20.4 |
| Thorough, profile on | with the $50 rule | 658 (82.8%) | 1 | 136 | 85.9% | 135 | 7.71 / 0.35 / 35.4 |

The fast and balanced runs started before commit b1a8c2d (the $50 name-only rule) was in the running process; their rows carry no price signal. Replaying the rule (pure gate, prices injected from the catalog; an estimate, not a rerun):

| Run | Correct | Wrong |
|---|---|---|
| Fast + rule (replay) | 610 (76.7%) | 0 |
| Balanced + rule (replay) | 637 (80.1%) | 1 |

Base identity correct: 682 in fast and balanced, 693 thorough (85.8% to 87.2%). Exact printing known: fast 277, balanced 292, profile off 280, thorough 291.

### Wrong matches

1. **basep-24, "______'s Pikachu" WoTC promo ($496)**, accepted as the Pikachu World Collection promo ($310) in fast and balanced: name-only pool, visual and qwen4 agree. Fixed by the high-value name-only rule (`REC_NAME_ONLY_MAX_USD`, default 50): a product worth $50 or more is not accepted when the collector number was not read. The thorough and profile-off runs, which ran with the rule, sent it to review.
2. **me55c-19, Dark Tyranitar, ME: 30th Celebration Classic Collection**, accepted as EX Team Rocket Returns 19/109 in balanced, profile off and thorough: the anniversary reprint reuses the original artwork and the collector number, and two models plus both visual engines agreed. Fixed in commit e739cfb: when a Classic Collection product is among the candidates, model and visual agreement cannot accept; a person checks the stamp.

Both rules were added after seeing test5, so test5 is no longer a clean held-out set for them. Replay cost on all recorded runs:

| Rule | calib 409 | test2 1,401 | test3 699 | test4 139 | test5 balanced |
|---|---|---|---|---|---|
| $50 name-only | -9 correct | -18 correct | -3 correct | 0 | -16 correct, -1 wrong |
| Classic Collection reprint | -2 correct | -4 correct, -1 wrong | -1 correct | 0 | -1 correct, -1 wrong |

The next gate change needs a new held-out set (test6), built the same way as test5.

### Collection profile (World Championship exclusion), same 795 cards

No test5 or test4 card's true product is a World Championship Deck (`truth_excluded_by_profile` = 0), so the eligible population is the whole set and the comparison is like for like. 69 test5 cards had at least one World Championship product removed from their candidates.

With the $50 rule applied to both runs (replayed for profile on, live for profile off):

| Cards | Profile on | Profile off |
|---|---|---|
| 69 with an exclusion | 34 correct, 34 review, 1 wrong | 33 correct, 35 review, 1 wrong |
| 726 others | 603 correct, 123 review | 603 correct, 123 review |

The profile adds 1 correct match and no errors on test5 (the wrong match on those cards is the Dark Tyranitar reprint, present either way). The raw difference between the two balanced runs (653 vs 636) is mostly the $50 rule, which affects many of the same vintage cards. test4: 1 card affected; balanced 110 with the profile, 107 without (the 2 other flips are reader nondeterminism, below).

Without the profile, World Championship Deck reprints share the number and artwork of the regular card, so they stay in the pool as candidates that cannot be told apart and send the card to review rather than to a wrong match (12 profile-off cards name one in their review reason; 10 of them are in review with the profile on as well, mostly because of the $50 rule). So on test5 the profile saves a few reviews and changes no errors. The rule that an exclusion must never establish a candidate on its own (`_supports` check) was exercised on these runs without any new error.

### Processing modes

| Mode | test5 correct | test5 wrong | Mean s | P95 s | Notes |
|---|---|---|---|---|---|
| Fast | 610 (replay with rule) | 0 | 0.90 | 3.2 | qwen4 only, no escalation |
| Balanced | 637 (replay with rule) | 1 | 4.25 | 20.7 | escalation to qwen3-vl:32b on 135 cards (17%) |
| Thorough | 658 | 1 | 7.71 | 35.4 | balanced plus a second pass on 157 unresolved cards |

Thorough's second pass (number regions at 3x with five preprocessing variants, the title band, twice the visual candidates) was accepted on **21 cards, all correct**, 17 of them cards balanced left in review. Most were vintage English cards whose number was not read the first time (Gym, Neo, Base Set 2). The other differences between balanced and thorough are the $50 rule (12 cards moved to review) and one stamped-variant card that went to review.

On test4 the second pass ran 32 times and resolved none. That run (commit 08eaead) predates commit 2ac7b39, which keeps Japanese candidates in the second pass; test4 is 94% Japanese, so the second pass could not produce a usable Japanese candidate. It has not been rerun (test4 is spent).

Recommendation: keep Balanced as the default. Thorough adds about 2.6% coverage on vintage-heavy batches at about 1.8x the mean time; it is best used as the targeted second pass from the review screen (it never rescans or duplicates inventory), or as the mode for a vintage batch.

### test4 (139 cards, 94% Japanese)

| Run | Correct | Wrong | Review | Top 3 | Mean / P95 s |
|---|---|---|---|---|---|
| Fast | 106 (76.3%) | 0 | 33 | 39.6% | 1.56 / 3.1 |
| Balanced, profile on | 110 (79.1%) | 0 | 29 | 41.0% | 1.31 / 1.7 |
| Balanced, profile off | 107 (77.0%) | 0 | 32 | 40.3% | 1.28 / 1.8 |
| Thorough (old second pass) | 107 (77.0%) | 0 | 32 | 39.6% | 1.63 / 3.0 |

Top 3 recall is low because many Japanese reviews have no candidate at all (the number region is read, but the Japanese name is not machine-readable and the set code is often missing).

### Nondeterminism

Identical code and inputs can flip a few cards between runs because the qwen4 reader is sampled. On test4, runs with the same gate differ by up to 3 of 139 cards; on test5, 6 cards outside the excluded group changed outcome between the two balanced runs. Differences of this size between single runs are not evidence for or against a change; replay of recorded signals (pure gate) is used wherever possible.

### Review questions per 1,000 cards (test5)

From `scripts/review_buckets.py` (identification only; condition review is always needed):

| Question | Fast | Balanced | Thorough |
|---|---|---|---|
| None | 350 | 369 | 366 |
| Finish, needs a decision | 234 | 248 | 251 |
| Finish, deferred (low value) | 186 | 195 | 199 |
| Edition | 13 | 13 | 13 |
| Choose among candidates | 169 | 131 | 132 |
| Catalog search | 49 | 45 | 39 |

Resolved automatically or with one confirmation: fast 95.1%, balanced 95.5%, thorough 96.1%. Review causes (balanced, share of all cards): stamped or promo variant among candidates 7.4%, number and name not read 4.5%, same-number reprints 2.3%, Japanese without visual confirmation 1.3%, name-only pools 1.0%, other 1.1%.

### Experiments rejected

- Guarding every stamped variant against model and visual agreement: removes the Dark Tyranitar error but costs 20 to 44 correct matches per test5 run and 27 on calib. Replaced by the narrow Classic Collection rule.
- Adding "Classic Collection" to the stamped list alone: does not stop the error (the agreement rules do not check stamps).
- The test4 thorough second pass as first built (replaced the first-pass candidates, dropped Japanese candidates): 0 of 32 resolved. Fixed in 2ac7b39 before the test5 runs.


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
