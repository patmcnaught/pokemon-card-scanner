# Benchmark Results (milestone 3)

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
