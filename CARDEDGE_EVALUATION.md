# CardEdge evaluation

Experiment 2 (milestone 12.1) is first. Experiment 1 (milestone 12) is preserved unchanged below it. Full Experiment 2 detail: CARDEDGE_EXPERIMENT_2.md. Private report: `~/pcs-private/cardedge/exp2/reports/final/report.html`.

# Experiment 2 evaluation (milestone 12.1)

**Selected model:** F1, CardEdge-M0's architecture and CIELAB input, trained on generator v2 for 25,000 steps (run `exp2-full`, commit `c33a16d`). Temperature 0.240. ONNX in OpenCV DNN, at most 8.6e-6 from PyTorch. **Replicate:** S1 (same configuration, new initialisation and data seeds). Every model was evaluated through ONNX in OpenCV DNN on identical pixels. Nothing here is physical accuracy.

## Four kinds of evidence, kept apart

| Kind | What it shows | F1 | centering-v2 | Experiment 1 M0 |
|---|---|---|---|---|
| Synthetic performance (test2, 2,000 unseen v2 sides, evaluated once after selection) | accuracy against exact truth, on procedural cards only | eligible coverage 98.3%, MAE 0.051, p95 0.143, max 8.2 points, 6 confidently wrong, 0 of 236 full-art axes measured | coverage 58.2%, p95 0.60, max 22.8, 40 confidently wrong | eligible coverage 42.0%, p95 1.20, 83 confidently wrong |
| Real-world coverage (22 development cards scanned twice, 176 axes) | how often it commits to a number on real scans | 163 (82 and 81 per batch) | 134 (66 and 68) | 45 (22 and 23) |
| Repeatability (same card and axis on both scans) | precision only; misses shared bias | 77 of 78 within stated uncertainty, mean difference 0.15 points | 65 of 65 | 18 of 19 |
| Verified physical accuracy | error against a trusted human reference | **not measured**: no references exist yet | not measured | not measured |

The development cards drove selection, so their numbers are optimistic for F1. The 41 reserved cards were not touched. Agreement with centering-v2 (118 of 129 axes within 1 point) is consistency between engines, not accuracy.

## Every candidate

Real: development scans (of 176 axes). test2: final synthetic test. Steps: 6,250 for M1 to M5, 25,000 for F1, F4, S1 and M0.

| Model | Generator, input | Real axes | Repeatable | Over 2 pt from v2 | sel2 gates | test2 eligible coverage | test2 MAE | test2 p95 | test2 max | test2 conf. wrong | Outcome |
|---|---|---|---|---|---|---|---|---|---|---|---|
| M0 | v1, Lab | 45 | 18/19 | 0 | fails (conf. wrong) | 42.0% | 0.325 | 1.197 | 28.3 | 83 | Experiment 1 reference |
| M1 | v2, Lab | 162 | 76/78 | 0 | pass | 98.1% | 0.090 | 0.195 | 38.8 | 13 | second in screening; became F1 |
| M2 | v2, lightness | 161 | 74/77 | 2 | pass | 97.4% | 0.094 | 0.229 | 27.0 | 16 | lost tie-breaks |
| M3 | v2, lightness + gradients | 163 | 74/78 | 3 | fails repeatability | 97.5% | 0.089 | 0.206 | 27.3 | 15 | rejected |
| M4 | v2, Lab + gradients | 164 | 77/79 | 0 | pass | 97.7% | 0.069 | 0.183 | 13.0 | 10 | first in screening; became F4 |
| M5 | v2, M4 + wide context | 164 | 79/79 | 0 | pass | 98.0% | 0.077 | 0.216 | 7.6 | 14 | exploratory; no gain |
| **F1** | v2, Lab | **163** | 77/78 | 0 | pass | 98.3% | 0.051 | 0.143 | 8.2 | 6 | **selected** (sel2 p95 tie-break) |
| F4 | v2, Lab + gradients | 162 | 77/79 | 1 | pass | 98.4% | 0.050 | 0.150 | 2.4 | 5 | not selected; one confidently wrong real scan |
| S1 | v2, Lab (seed 2) | 162 | 78/78 | 0 | pass | 98.4% | 0.047 | 0.141 | 2.7 | 5 | replicate: robust by the pre-set rule |

## Targets

| Target (from the brief) | F1 | Met |
|---|---|---|
| Real: at least 75 of 88 axes per development batch | 82 and 81 | yes (development data) |
| Real: front top/bottom at least 36 of 44 | 38 | yes |
| Real: back left/right at least 40 of 44 | 44 | yes |
| Real: back top/bottom at least 42 of 44 | 44 | yes |
| Synthetic: at least 95% eligible coverage | 98.3% | yes |
| Synthetic: MAE under 0.30 points | 0.051 | yes |
| Synthetic: p95 under 1.0 point | 0.143 | yes |
| Synthetic: 0 false measurements on borderless full art | 0 of 236 (test2), 0 of 400 (stress) | yes on synthetic. One real catalog full-art card has a frame that every v2 model measures (section 7.6 of CARDEDGE_EXPERIMENT_2.md) |

## Where it is weak

- **Out-of-distribution calibration.** On unseen materials and hue, F1's 95% intervals contain only 81.9% of errors (errors stay small: p95 0.37).
- **Low-contrast borders:** 5 confidently wrong and 3 of 13 false measurements in the stress set.
- **Dark borders:** the shared geometry (not the network) fails on 29% of dark-border stress sides.
- **Real tail risk:** F4 reported 87.2 ± 0.9 on one real scan where the truth is near 50. F1 avoided the same misreading only through the miscut rule.
- **Real agreement with centering-v2 fell with longer training** (126 to 118 of 129 within 1 point). The 1 to 2 point differences are consistent per card and unexplained until references exist.
- **Two seeds only.**

## Hybrid (research code, not deployed)

On the real development scans, the conservative policy (F1 plus centering-v2; disagreements and unsupported CardEdge-only results go to a person) measures 159 of 176 axes and sends 9 to review. The sides needing a person fall from 31 of 88 (centering-v2 alone) to 12. On synthetic test2, either hybrid imports centering-v2's gross errors (confidently wrong 6 to 15). Details: CARDEDGE_EXPERIMENT_2.md section 8.

## Reproduction and locations

- Evaluations: `~/pcs-private/cardedge/exp2/evaluations/{screen,stage2,stage3,final}/`
- Models and temperatures: `~/pcs-private/cardedge/exp2/models.json`
- Exports: `~/pcs-private/cardedge/exp2/exports/`
- Registry: `~/pcs-private/cardedge/exp2/registry/registry.json`
- Scripts: `~/pcs-private/cardedge/exp2/run_final_eval.sh` and `run_after_stage3.sh`
- Commands: `training/cardedge/evaluate2.py` (synth, real), `analysis2.py select` and `report2.py`, all documented in CARDEDGE_TRAINING.md.

---

# CardEdge Experiment 1 evaluation (milestone 12)

Model: CardEdge-M0, step 25,000 (best and final), ONNX SHA-256 `7e46c803...e17744`, run through OpenCV DNN (the planned production path). Temperatures from split validation: network lines T = 0.112, refined lines T = 0.352. Every set was evaluated once. Nothing in this document is evidence of accuracy on physical cards.

Methods, on identical rendered pixels:
- **A:** centering-v2, unchanged.
- **B:** CardEdge network lines.
- **C:** B plus full-resolution refinement.
- **D:** combined. If A and C agree within max(U) + 0.5 points, report the one with the lower stated uncertainty. If only C measures and U ≤ 2, report C. If only A measures, report A. If they disagree, abstain for review.

"Points" are percentage points of the first-border share. Headline numbers use every side of a set: sides whose shared geometry failed count as abstentions for B, C and D.

## 1. Verdict

- **Synthetic: strong.** On the 2,000-side test set, the network lines (B) measure 94.9% of the axes that should be measured, against 54.0% for centering-v2. Mean error is 0.081 points (v2: 0.397), p95 0.096 (v2: 0.747), and modern front top/bottom coverage is 93.1% (v2: 55.9%). The mean and p95 targets are met, and the stop rule is not triggered.
- **Synthetic failure that matters:** energy banners. 52 of B's 53 confidently wrong test measurements are energy cards, where the network takes the banner for the printed border.
- **Real scans: it does not transfer.** On the 22 development cards scanned twice, CardEdge measures **22 and 23 of 88 axes, against v2's 66 and 68**. Most abstentions say "no printed border": the network does not recognise real borders. The same happens on the synthetic out-of-distribution set (unseen colours and halftone: 0.1% coverage). It fails safe, not wrong, but it fails.
- **Refinement hurts** on every bordered family except dark borders. The network's lines are already more precise than the deterministic step on synthetic data.
- **Not ready** for an isolated application preview. Section 8 has the recommendation.

## 2. Decisions made on validation before the test

- **Decoding rules:** added after the step-3,125 validation and frozen in commit `00c4429` before any test evaluation:
  - a printed border narrower than 0.30 mm anywhere between the corners is a miscut (the truth's own validity rule);
  - supported columns must cover at least 20% of the span;
  - opposite border colours must match within 22 dE (centering-v2's rule).

  On validation, confidently wrong fell from 25 to 6, false measurements from 20 to 4 and the maximum error from 14.8 to 4.1 points, for 1 point of coverage (`~/pcs-private/cardedge/diagnostics/decoding-rules-validation.md`).
- **Temperature:** fitted on odd validation sides and checked on even ones (Qwen4 critique, finding 1). Network lines: T = 0.112, 94.4% of held-out validation errors inside the stated 95% interval. Refined lines: T = 0.352, 95.0% inside. The raw uncertainty was about 9 times too cautious for network lines.
- **A calibration bug** (NaN errors of false measurements poisoned the quantile, giving T = 0.001) was found when calibration printed T. The evaluation that had just started with that T was stopped and its partial output deleted unread. Calibration and the single evaluation were then rerun.
- **The combined rule** was made symmetric before the test (Qwen4 finding 2).

## 3. Synthetic test (2,000 sides, 30 with failed geometry: 23 image-clip negatives plus 7 others)

| Method | Coverage | MAE | RMSE | Median | p95 | Max | Confidently wrong | False meas. | Inside 95% | Worst-local p95 | Modern front TB coverage |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A centering-v2 | 54.0% | 0.397 | - | - | 0.747 | 22.88 | 64 | 0 | 96.6% | - | 55.9% |
| B network | **94.9%** | **0.081** | - | - | **0.096** | 13.27 | 53 | 1 | 91.2% | 0.150 | **93.1%** |
| C refined | 94.8% | 0.130 | - | - | 0.367 | 13.10 | 69 | 1 | 92.8% | 0.481 | 93.1% |
| D combined | 95.1% | 0.120 | - | - | 0.331 | 16.97 | 50 | 1 | 93.5% | 0.393 | 92.2% |

RMSE and median for every method and set are in `summary.json` and the HTML report. Confidently wrong means error above the stated uncertainty + 0.5 points, plus false measurements.

**Equal coverage** (test; each method's axes ranked by its own stated uncertainty):

| Coverage | A MAE / p95 | B MAE / p95 | C MAE / p95 | D MAE / p95 |
|---|---|---|---|---|
| 50% | 0.377 / 0.624 | 0.059 / 0.049 | 0.109 / 0.138 | 0.061 / 0.114 |
| 70% | not reached | 0.062 / 0.060 | 0.098 / 0.158 | 0.061 / 0.139 |
| 90% | not reached | 0.068 / 0.079 | 0.111 / 0.238 | 0.084 / 0.261 |

At v2's own coverage, the network's p95 error is about 13 times smaller. The gain does not come from rejecting more cards.

**Line position error** (test, at 10% and 90% of each edge, mm):

| | MAE | median | p95 | max |
|---|---|---|---|---|
| B outer | 0.0016 | 0.0012 | 0.0049 | 0.038 |
| B inner | 0.033 | 0.0019 | 0.013 | 2.96 (wrong feature) |
| C outer | 0.0064 | 0.0049 | 0.017 | 0.23 |
| C inner | 0.040 | 0.0047 | 0.066 | 2.98 |

Per edge, B's p95 is 0.004 to 0.005 mm for outer lines and 0.012 to 0.016 mm for inner lines. **Print tilt error** (B): median 0.0015 degrees, p95 0.009, max 0.72 (a wrong-feature pick). **Worst supported local centering** (B): median 0.021, p95 0.150 points.

## 4. Stress sets (500 sides each)

| Set | A coverage / p95 / conf. wrong | B coverage / p95 / conf. wrong | C coverage / p95 / conf. wrong | D coverage / p95 / conf. wrong |
|---|---|---|---|---|
| modern silver | 63.0% / 0.71 / 3 | **99.3% / 0.042 / 1** | 99.2% / 0.65 / 16 | 99.0% / 0.60 / 17 |
| modern yellow | 65.0% / 0.48 / 14 | 95.1% / 0.108 / 2 | 95.1% / 0.20 / 3 | 94.9% / 0.20 / 7 |
| vintage yellow | 66.1% / 0.30 / 2 | 96.3% / 0.032 / 0 | 96.3% / 0.09 / 0 | 96.2% / 0.09 / 0 |
| energy banner | 62.0% / 0.81 / 22 | **77.6% / 4.79 / 122** | 77.5% / 4.66 / 119 | 84.2% / 2.52 / 80 |
| textured | 44.3% / 0.39 / 5 | 98.9% / 0.099 / 0 | 98.9% / 0.13 / 1 | 99.1% / 0.13 / 4 |
| blue back | 6.4% / 9.30 / 48 | 100.0% / 0.087 / 1 | 99.5% / 0.43 / 10 | 93.6% / 0.42 / 11 |
| white border | 71.7% / 0.42 / 13 | 97.6% / 0.069 / 0 | 97.6% / 0.10 / 0 | 98.5% / 0.11 / 7 |
| gold metallic | 64.1% / 0.47 / 21 | 97.7% / 0.100 / 0 | 97.7% / 0.12 / 3 | 96.1% / 0.12 / 6 |
| dark border | 70.6% / 0.37 / 5 | 72.7% / 0.217 / 3 | 72.5% / 0.20 / 1 | 90.2% / 0.30 / 4 |
| full art (expected: abstain) | 0 measured | 0 measured | 0 measured | 0 measured |
| print tilt 0.5 to 1.0 degrees | 5.1% / 1.93 / 2 | 93.3% / 0.093 / 9 | 93.3% / 0.39 / 19 | 92.7% / 0.38 / 19 |
| negatives (full art, miscut, image clip, full-width text) | 34.2% / 14.6 / 16 | 89.3% / 0.079 / 7 (2 false) | 89.6% / 0.32 / 10 (4 false) | 91.8% / 0.86 / 21 (4 false) |
| out of distribution | 68.1% / 0.43 / 35 | **0.1%** / - / 2 | 0.1% / - / 2 | 68.1% / 0.44 / 36 |

- **Bordered stress coverage of at least 95% (target):** met for silver, yellow, vintage, textured, back, white and gold. **Missed for energy (77.6%) and dark borders (72.7%).** On dark borders the shared geometry failed on 10 sides, and most remaining misses are outer edges too close to the background. v2 has the same limit there (70.6%).
- **Full art:** every borderless side abstained in every method (0 false measurements), including 500 of 500 in the full-art stress set. The target is met.
- **centering-v2 on synthetic backs (6.4%) is not representative:** v2 measures 93 to 100% of real backs (CENTERING_CALIBRATION.md). The synthetic swirl back differs from the real blue back in ways that break v2's strip agreement. This is a generator-realism gap, and it makes the synthetic A-versus-B comparison on backs unfair to v2.

## 5. Breakdowns (test, A against B: coverage / p95 / confidently wrong)

| Group | A | B |
|---|---|---|
| fronts | 62.3% / 0.54 / 27 | 94.0% / 0.105 / 53 |
| backs | 7.5% / 6.70 / 37 | 100% / 0.081 / 0 |
| text in the bottom border (top/bottom axis) | 56.6% / 0.82 / 27 | 92.4% / 0.134 / 20 |
| print tilt above 0.5 degrees | 3.8% / 1.97 / 0 | 97.6% / 0.077 / 2 |
| thin borders (under 2 mm) | 55.6% / 1.72 / 29 | 90.3% / 0.140 / 10 |
| thick borders (over 4 mm) | 53.2% / 0.37 / 16 | 96.7% / 0.063 / 23 |
| hard nuisances (4 or more) | 50.1% / 0.63 / 9 | 94.5% / 0.097 / 9 |
| falloff over 20% | 52.5% / 0.69 / 17 | 93.3% / 0.086 / 16 |
| rotation over 1.5 degrees | 54.3% / 0.76 / 24 | 94.2% / 0.082 / 17 |

Per family (test, B): confidently wrong is 0 everywhere except energy (52) and modern yellow (1). Coverage is 95 to 100% on every bordered family except energy (76.9%) and dark border (71.6%). Full breakdowns for all methods are in the HTML report.

## 6. Failure summaries (test, inner line at mid-edge against the truth, B)

| Failure | Count |
|---|---|
| deeper feature taken as the printed border (banner, frame band, decorative line) by 0.3 mm or more | 160 of 7,346 edges (mostly energy banners) |
| text taken as the printed border | 0 |
| borderless side given a border | 0 |
| dark-border side with outer error over 0.1 mm or failed geometry | 2 of 114 |
| other inner edge too shallow by 0.3 mm or more | 1 |

## 7. Real scans (read-only copies, no ground truth)

22 development cards scanned twice (M8 batches `141349` and `165012`), plus the 16 M10 cards as historical regression evidence only (they informed earlier engineering and are not independent). Copies were checked against the recorded SHA-256, and nothing was trained on them.

| Set | A v2 | B network | C refined | D combined |
|---|---|---|---|---|
| dev 141349 (88 axes) | 66 | 22 | 22 | 69 |
| dev 165012 rescan (88) | 68 | 23 | 23 | 72 |
| front left/right, both scans (44) | 31 | 19 | 19 | 33 |
| front top/bottom, both scans (44) | 18 | 16 | 16 | 23 |
| back left/right, both scans (44) | 41 | **0** | 0 | 41 |
| back top/bottom, both scans (44) | 44 | 10 | 10 | 44 |
| M10 cards (64 axes, historical) | 56 | 18 | 18 | 56 |

- **Repeatability** (same axis on both scans; precision, not accuracy):
  - A: 65 of 65 within combined uncertainty, mean difference 0.13, max 1.16 points.
  - B: 18 of 19, mean 0.08, max 0.30.
  - C: 17 of 19.
  - D: 64 of 68, mean 0.18, max 1.16.
- **Agreement with v2 where both measure:** 16 of 19 and 18 of 19 axes within combined uncertainty; mean difference 0.30 to 0.37 points, max 0.95 (Wooloo front left/right, several back top/bottom).
- **Axes only CardEdge measured:** 7, all development fronts (5 top/bottom, 2 left/right). They need human verification before anyone relies on them.
- **Why CardEdge abstains:** mostly "no printed border" (57 to 100% of columns predict none) on blue backs, silver and modern fronts and full art. Secondarily, "edge varies" and "support in one half only".
- **Target check:** modern front top/bottom coverage was 16 of 44 against a target of at least 36 of 44 (v2: 18). **Not met.**
- **Private contact sheets** (original scan, v2 guides, CardEdge guides, values, disagreement, reasons): `~/pcs-private/cardedge/replay/sheet-*.png`; numbers in `replay_report.json`.

## 8. Answers for the decision

1. **Trained successfully?** Yes. 25,000 steps, no instability, deterministic.
2. **Improved (synthetic):** silver, yellow, vintage, textured, white, gold, backs, print tilt, thin borders, text in the border.
3. **Regressed or unsolved:** energy banners, where confidently wrong rose from 22 to 122 on the stress set, the clearest regression against v2. Dark borders stayed at the geometry limit. Unseen border colours give no coverage. **Real scans: coverage fell from 66/68 to 22/23 of 88.**
4. **Confidently chose a wrong edge:** 53 of 3,555 measured test axes (1.5%), 52 of them on energy cards. On real scans, no CardEdge measurement is known to be wrong, but there is no truth.
5. **Refinement:** no. It worsened line precision (outer p95 0.005 to 0.017 mm) and ratio p95 (0.096 to 0.367). It helped only on dark borders.
6. **Hybrid:** on synthetic, D's coverage (95.1%) is only slightly above B's and its error is higher (it inherits C's refinement and v2's outliers). On real scans, D adds 3 to 5 axes over v2 but with slightly worse repeatability. It is not clearly better than either engine alone.
7. **Unverified on physical cards:** everything about accuracy. There are no human-verified references yet. The 41 unseen calibration cards are preserved for that.
8. **Ready for an isolated preview?** **No.** On real scans it would mostly abstain, so it adds nothing over v2 except a few axes that still need verification.

**Experiment 2 should investigate** (ordered by expected value; each needs Patrick's approval):
- **Close the synthetic-to-real gap first.** Measure which real border appearances the network rejects: colour statistics, print texture, scanner response and real back design, compared between real strips and synthetic ones. Then widen the generator's colour and texture distributions (random border colours, halftone, real-like back patterns) rather than adding families one at a time. Optionally add a small amount of self-supervised consistency on unlabelled real strips, without labels from v2.
- **Energy banner:** give the banner a realistic position distribution and a context cue (an inner edge continuing across the strip versus a band ending at the card's sides), and evaluate with the opposite-edge consistency check.
- **Drop refinement from the default path,** or replace it with a network-residual check. Keep it only for dark outer edges.
- **Make the combined rule use B, not C.**
- **Re-run the real-scan replay, then the 41 unseen cards** with human references after the scanner repair (the physical promotion targets).

## 9. Reproduction and locations

- Pipeline: `~/pcs-private/cardedge/run_exp1_eval.sh`. Evaluation rows: `~/pcs-private/cardedge/evaluations/exp1/*.jsonl`. Summary: `report/summary.json`. **HTML report: `~/pcs-private/cardedge/evaluations/exp1/report/report.html`** (synthetic only).
- Calibration: `evaluations/exp1/calibration.json`. ONNX parity: `evaluations/exp1/export.json`.
- Real-scan replay: `~/pcs-private/cardedge/replay/` (private).
- Timing per side on one CPU thread (test): render 0.49 s (synthetic only), centering-v2 0.42 s, geometry and strips 0.43 s, OpenCV DNN 0.31 s, decoding 0.008 s, refinement 0.05 s. One card on sol, with OpenCV using all threads for the network: about 0.9 s, under the 1 s target. Peak evaluation worker memory: 2.6 GB.
