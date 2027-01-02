# CardEdge: learned card boundary and printed border detection (design v0.4, approved 2027-01-01)

Status (milestone 12): **v0.4 approved by Patrick; Experiments 0 and 1 implemented and run on the branch.** Section 17 records the implementation and every deviation; results are in CARDEDGE_EVALUATION.md. The text below is the approved design as written.

Original status: design only, for approval. No model is trained and no application code is changed. Branch `dev/cardedge-v1`. v0.1 (commit `37fa58c` on `dev/sol-phase0-1`) was a deterministic edge-condition design; that content now lives in CARDCONDITION_DESIGN.md for a later milestone. v0.2 follows the design review of 2027-01-01: CardEdge is our own specialised model for the physical card boundary and the printed border, trained locally from random weights on procedural synthetic data.

All speed, memory and accuracy figures for the model below are **estimates** to be measured in experiment 0 or 1. Figures for centering-v2 are measured (CENTERING_CALIBRATION.md).

## 1. Objective and baseline

Per card side, find eight lines: the four physical card edges and the four inner edges of the printed border. From them, centering ratios per axis, each with an uncertainty, or an abstention with a reason.

**Primary objective: modern front top and bottom.** centering-v2 measures only 18 of 44 front top/bottom axes on the development set. Known causes (CENTERING_CALIBRATION.md section 6):

- silver Scarlet & Violet borders, where the bottom inner edge is a weak step from grey silver to a dark band;
- the "Basic Energy" banner at the top of energy cards, which gives two candidate edges;
- copyright and set text in the bottom border, which leaves too few clean strips.

These are questions of which edge is the right one, not of sub-pixel precision. Once v2 finds the right edge, it is precise: on synthetic cards the mean error is 0.07 points and p95 is at most 0.16. So the model's main job is to pick the right edge, and the last sub-pixel step stays deterministic.

**Baseline:** centering-v2 stays unchanged and independent. It is measured on every evaluation set beside CardEdge, and CardEdge is never trained on v2's outputs, so the comparison stays fair.

**Units.** A *point* is one percentage point of a centering ratio (55/45 to 56/44 is one point). The *stated uncertainty* of a ratio is its 95% interval half-width in points, as in v2 (`uncertainty_pts`). To *abstain* is to report no ratio for that axis, with a reason.

**Required precision.** For a ratio r = L / (L + R) with borders L ≈ R ≈ 2.5 mm, an error of σ mm in one border width gives about 14σ points of ratio error. The existing targets (mean below 0.5 points, p95 below 1.5) need each border width to within about 0.05 mm (1 sigma). Each width comes from two lines, so each line must be accurate to about **0.03 mm, or 0.7 px at 600 DPI** (23.6 px per mm). Wider vintage borders tolerate a little more. Averaging over columns (section 3) reduces only the random part of the per-column error; a bias shared by all columns, for example a consistently wrong feature, does not average out, which is why the final position comes from a deterministic step and why bias is measured separately (section 7).

## 2. Architecture comparison

Input scale for the whole-card options: the card is 1488 x 2079 px at 600 DPI.

| Criterion | 1. CNN coordinate regression | 2. Heatmap keypoints | 3. Semantic segmentation | 4. Hybrid: edge-strip network plus deterministic refinement |
|---|---|---|---|---|
| What it predicts | 16 line parameters from a whole card at 512 px | 8 corners (outer and inner) as heatmaps, 1024 px input, stride 4 | per-pixel class (background, border, interior) with the long side at 1024 px (0.086 mm per px), then line fits | per column along each edge, a probability over depth for the outer and inner edge, plus visibility; lines fitted, then refined at full resolution |
| Expected line precision (estimate) | 1 input px = 0.17 mm; typical 1 to 3 px error = 0.17 to 0.5 mm (2 to 7 points): **fails** the 0.03 mm need | soft-argmax about 0.1 to 0.25 of a 0.34 mm cell = 0.03 to 0.09 mm per corner, with no averaging along the edge; inner corners are often hidden by art: **marginal** | 1 to 2 px boundary error at 0.085 mm per px, averaged by the line fit; a systematic boundary shift does not average out: **plausible, about 0.03 to 0.1 mm** | network picks the edge at 0.08 mm bins, averaged over about 100 to 140 columns (short and long edges); the final position comes from a sub-pixel step detector at 0.042 mm per px, the same method that gives v2's 0.07-point synthetic error: **about 0.02 to 0.04 mm** |
| Handles text, banners, weak steps | implicitly, no per-location evidence | poorly (corners only) | yes | yes: per-column visibility and a whole-edge context layer |
| Abstention and uncertainty | hard (one number) | from heatmap spread | from boundary-pixel disagreement | from per-column distributions and line-fit residuals, propagated like v2 |
| Parameters (estimate) | 1 to 5 M | 2 to 10 M | 2 to 8 M (small U-Net) | **about 1.4 M** (section 4) |
| Compute per card side (estimate) | about 1 GFLOP | 10 to 30 GFLOP | 20 to 60 GFLOP | about 30 GFLOP (4 strips x 3.7 GMAC) |
| Training data | exact lines; easy | exact corners; easy | exact masks; easy | exact lines per column; easy |
| Hardware | any | any | training memory 2 to 4 times option 4 at the same batch | trains on MPS; inference on CPU through OpenCV DNN (ONNX) |
| Reuses existing code | no | no | partly (line fits) | yes: shared geometry, v2's step detector and its uncertainty propagation |

**Recommendation: option 4.** Options 1 and 2 cannot reach the precision the centering targets need. Option 3 could, but it spends most of its capacity on interior pixels that do not matter, and its boundary bias is hard to remove. Option 4 puts the network exactly where v2 fails (choosing the edge among text, banners and weak steps) and keeps the part v2 already does well (sub-pixel position). It is also the smallest and cheapest to run. The risk it shares with every option is the gap between synthetic and real scans (section 5).

## 3. Pipeline

1. **Shared geometry** (section 6): outer edges, rotation and pixels per mm from the deterministic silhouette, as v2 does today.
2. **Strip extraction:** for each of the four edges, a rectified strip along the edge at 0.08 mm per px (12.5 px per mm): depth 128 px (1.0 mm outside the outer edge to 9.2 mm inside), length 1120 px (88 mm edges fill it, 63 mm edges are padded and masked). Colour in CIELAB, normalised. The same function is used for training and inference, so the preprocessing cannot drift between them.
3. **Network** (section 4): per column, the outer and inner edge depth distributions and a visibility score.
4. **Line fit:** weighted robust line through the per-column soft-argmax positions; weight = visibility x peak confidence.
5. **Deterministic refinement:** at full 600 DPI resolution, in each column, a sub-pixel step search within ±0.3 mm of the fitted line (v2's step detector), accepted only where a step with the expected polarity exists. Line refitted. If refinement moves the line by more than 0.15 mm, keep the network line and add uncertainty; this is reported as a diagnostic.
6. **Uncertainty and ratios:** per line, the standard error from column residuals plus the mean per-column spread, temperature-scaled on synthetic validation. Ratios and their uncertainty by the same propagation as `centering.ratio`. Abstain when the ratio uncertainty exceeds 4 points (v2's `MAX_UNCERTAINTY_PTS`), when most columns predict "no border", or when the geometry abstains.

## 4. Network (CardEdge-M0)

Input 3 x 128 x 1120: the L, a and b channels of CIELAB, each normalised, at 0.08 mm per px, so the strip covers 10.24 mm of depth and 89.6 mm along the edge (the whole edge in one pass; short edges padded and masked). Strides are applied on both axes.

| Stage | Layers | Output (C x depth x along) | Parameters (approx.) |
|---|---|---|---|
| Stem | conv 3x3, stride 2, 3 to 32, BN, ReLU | 32 x 64 x 560 | 0.9 k |
| Stage 1 | 2 residual blocks (two 3x3 convs, 32 ch) | 32 x 64 x 560 | 37 k |
| Down 2 | conv 3x3, stride 2, 32 to 64 | 64 x 32 x 280 | 18 k |
| Stage 2 | 2 residual blocks, 64 ch | 64 x 32 x 280 | 147 k |
| Down 3 | conv 3x3, stride 2, 64 to 96 | 96 x 16 x 140 | 55 k |
| Stage 3 | 2 residual blocks, 96 ch | 96 x 16 x 140 | 332 k |
| Column encoder | flatten depth (96 x 16 = 1536 per column), linear to 256, ReLU | 256 x 140 | 393 k |
| Edge context | 1-D conv along the edge, kernel 5, 256 ch, residual | 256 x 140 | 328 k |
| Heads | linear 256 to 129 (outer: 128 depth bins + absent), 256 to 129 (inner), 256 to 1 (visibility) | per column | 66 k |
| **Total** | | | **about 1.4 M** (5.6 MB fp32) |

One output column covers 0.64 mm of edge. Each depth bin is 0.08 mm; soft-argmax over the bins gives sub-bin positions. Compute is about 3.7 GMAC per strip, most of it in stages 1 and 2. Only standard layers are used (conv, batch norm, ReLU, linear, softmax), so it exports to ONNX and runs in OpenCV DNN; batch norm is folded into the convolutions at export. This is checked in experiment 0. Parameter total by layer: 0.9 + 37 + 18 + 147 + 55 + 332 + 393 + 328 + 66 = 1,377 k. Compute: stem 0.03, stage 1 1.32, down 2 0.17, stage 2 1.32, down 3 0.12, stage 3 0.74, column layers and heads 0.11 GMAC, total 3.8 GMAC per strip. Latency budget: under 1 s per card (two sides, 8 strips, about 30 GMAC) on sol's CPU, measured in experiment 0.

## 5. Synthetic dataset

**Generator** (new `training/cardedge/synth/`, numpy and Pillow, deterministic from a seed): renders one card side at 600 DPI (63 x 88 mm, corner radius 3.2 mm) with a background margin, then applies the scanner model that `centering_synth.py` already uses (rotation up to 2.5 degrees, light falloff up to 30%, blur, noise), plus mild compression and exposure change. Then the production geometry and strip extraction run on it. Ground truth: the eight lines in exact geometry, carried through the same transforms, and per-column visibility.

**Layouts and nuisances** (weighted towards the primary objective):

| Family | Share | Features rendered |
|---|---|---|
| Modern silver (SV) fronts | 30% | silver-grey border, grey-to-dark inner band (weak step), copyright and set text in the bottom border, name bar and HP at the top |
| Modern yellow fronts | 15% | yellow border, the same text elements |
| Vintage yellow fronts | 10% | wider borders, edition stamp area, different fonts |
| Energy cards | 10% | "Basic Energy" banner near the top inner edge (a second candidate edge) |
| Textured and glitter borders | 10% | noise, sparkle and foil texture in the border |
| Backs | 15% | blue back design with a soft inner edge; truth follows v2's inner-edge convention (decision 3) |
| Full art and borderless | 5% | no inner border: "absent" truth, must abstain |
| Dark border on dark background | 5% | outer edge barely visible |

Artwork inside the border is procedural (gradients, noise textures, shapes, rendered text), so it needs no outside images. Centering: the first border's share of the two borders on each axis is drawn uniformly from 0.30 to 0.70, and for 10% of sides from 0.20 to 0.80. The total of the two border widths per axis is uniform from 3.6 to 9.0 mm, so each border is 1.8 to 4.5 mm at centre. Corner radius is uniform from 2.9 to 3.5 mm (nominal 3.2). **Print tilt:** the printed frame is rotated relative to the cut card by an angle uniform in ±0.5 degrees (10% of sides up to ±1.0), independently of the scanner rotation, and each inner edge gets an independent extra skew of up to ±0.1 degrees, so opposite inner edges are not forced to be parallel. Truth is stored as lines, never as a single offset per edge.

**Sets and leakage control:**

- **Training:** an unlimited stream rendered on the fly from seeds below 10^9. No seed is used twice; visually similar examples can still occur, which is acceptable for training.
- **Validation:** 2,000 fixed sides from seeds 10^9 upward, used for early stopping and temperature scaling.
- **Test:** 2,000 fixed sides from seeds 2 x 10^9 upward, evaluated once per experiment.
- **Stress sets:** 500 sides per family in the table, from seeds 3 x 10^9 upward (no overlap with the test range), with test-pool assets and the same nuisance ranges.
- **Asset-level split:** fonts, texture images and colour palettes are split **within each family** into training (70%), validation (15%) and test (15%) pools, so every family has training assets while the test set still contains fonts and textures the model never saw. A family with fewer than 7 assets of a kind gets procedural variations instead of a split. An asset audit lists the per-family counts before training.
- **Synthetic results never stand in for real accuracy.** A model can pass every synthetic test and still fail on real scans because of the gap between the generator and reality. Real scans are checked separately (section 7).

**Physical data** (none used for training in v1):

- **M8 development pairs:** 22 cards (milestone 8 batches), each scanned twice. Used for coverage and cross-scan agreement, plus the visual audit sheets (`scripts/centering_audit.py`). This is a development set: if its results inform any change, they are no longer independent evidence, and reports say so.
- **M10 validation set:** 16 cards (milestone 10 held-out batches). Never seen by the model. Used **once**, after experiment 1, for coverage and agreement with v2. With 16 cards it can show a large coverage gain (for example 8 more axes measured) but not small accuracy differences, and it is not a promotion set.
- **Future physical set:** new cards scanned after the USB repair, with human references from the Calibration tab. Split by physical-card group, reusing the centering groups, into fine-tuning, validation and test. The test split is untouched until the promotion decision.

## 6. Shared geometry (supporting infrastructure)

Move centering-v2's outer-edge code into one `card_geometry` function: the silhouette with its background-noise threshold, a sub-pixel half-contrast edge every 0.5 mm, a robust line per edge, rotation and re-fit, and the sanity checks. It returns the edge lines, the rotation, pixels per mm, the raw edge samples and an abstain reason.

centering-v2 then calls this function, with **bit-identical results** on the synthetic and development sets; a regression test checks this. CardEdge strip extraction uses it, and so will CardCondition later. This is the only change to existing application code in the first phase, and it must not change any output.

## 7. Losses and metrics

**Losses:** per column and boundary, with truth t in mm.

- L_cls: cross-entropy over the 128 depth bins (bin width 0.08 mm, covering 10.24 mm) plus "absent", with Gaussian-smoothed targets of standard deviation σ_t = 0.08 mm.
- L_reg: smooth L1 between the soft-argmax position and t, with the soft-argmax taken over a window of ±8 bins around the peak at a fixed temperature of 1, so a second mode elsewhere does not pull the position. Masked where the boundary is absent.
- L_line: a differentiable weighted least-squares line through the column positions. L1 against the true line at 10% and 90% of the edge length (the span v2 samples), in mm. This is the quantity that is actually measured.
- L_vis: binary cross-entropy on column visibility, where truth is whether text or texture touches the edge within 0.3 mm.
- Starting weights: L_cls 1, L_reg 1, L_line 2, L_vis 0.2. L_reg and L_line start at zero and ramp up linearly over the first 10% of training, so the distributions form before the position losses act. Weights are tuned on the validation split only; the test set is never used for tuning.

**Metrics** (the same code for CardEdge and v2 on identical sets):

- Ratio error in points per axis: MAE, RMSE, median, p95, max. This is the primary metric.
- Coverage: the share of axes measured. Reported separately for modern front top and bottom.
- Confidently wrong: error above the stated uncertainty (95% half-width) plus 0.5 points, the Calibration tab rule. A ratio reported for a full-art side also counts as confidently wrong. The count must be near zero.
- Calibration of the uncertainty: the share of errors inside the stated 95% interval. Target 93 to 99%: over-coverage (too cautious) costs only coverage, while under-coverage means overconfident results, so the band is shifted upward.
- Line position error in mm at both ends of each edge, with the outer and inner edges reported separately.
- Print tilt error in degrees, and the error of the worst supported local ratio (section 13), on the synthetic test and tilt stress sets.
- With and without refinement, to show what the deterministic step adds.
- Speed per side (CPU, OpenCV DNN) and peak memory.

**Targets:**

| Stage | Target |
|---|---|
| Synthetic test | mean ratio error under 0.3 points and p95 under 1.0; coverage at least 95% on bordered stress sets; every full-art side abstains; uncertainty calibration 93 to 99% |
| Real scans before references | modern front top/bottom coverage on the M8 pairs at least 36 of 44, 82% (v2: 18 of 44, 41%); at least 95% of axes measured on both scans agree within their uncertainty; no confidently wrong result in the visual audit |
| Production promotion (needs the scanner and human references) | on the held-out physical test: mean under 0.5 points and p95 under 1.5 (the existing targets); no more confidently wrong results than v2; coverage at least v2's; Patrick approves |

## 8. Training setup, time and memory (estimates)

- **Environment:** a separate training venv (`training/requirements.txt`: torch, onnx, Pillow), kept out of the app venv. Installing it needs Patrick's approval (decision 1).
- **Hardware:** sol, PyTorch on MPS. Training is a manually started foreground job in a terminal session: no LaunchDaemon, nothing that autostarts, and nothing left running after it finishes. Ollama keeps serving.
- **Throughput:** training costs about 3x the forward pass, so about 22 GFLOP per strip. At an assumed 3 to 10 TFLOPS effective on MPS for small convolutions, that is 140 to 450 strips per second. Rendering on the fly with 12 to 16 worker processes at about 5 sides per second each gives 240 to 320 strips per second. So the generator and the GPU should roughly keep up with each other. Experiment 0 measures both.
- **Memory:** about 100 MB of activations and gradients per strip, so about 3 GB at batch 32, plus about 5 GB for the workers. That leaves ample room in 96 GB alongside Ollama.
- **First run:** about 800k strip iterations (about 200k card sides). Estimate: **30 to 95 minutes**. Validation and test sets are pre-rendered once: about 1.2 GB each, kept outside Git.
- **Model files:** ONNX plus a model card (training commit, generator version, seeds, metrics, SHA-256), stored outside Git under `~/pcs-models/cardedge/`. The app config pins the SHA-256.

## 9. Integration with the scanner application

- **No PyTorch in the application.** The app loads the ONNX model with `cv2.dnn.readNetFromONNX` (OpenCV 5.1 in the app venv supports it) and runs it on the CPU. A parity test checks ONNX in OpenCV against PyTorch to within 1e-4 on fixed inputs.
- **New package** `app/services/cardedge/`:
  - `strips.py`: strip extraction, shared with training.
  - `model.py`: loading, SHA check, inference.
  - `lines.py`: soft-argmax, line fit, refinement and uncertainty, reusing v2's step detector and `ratio`.
- **Flag:** `CARDEDGE_ENABLED`, off by default. When it is on, CardEdge runs in the existing low-priority grading job after centering-v2 and stores its result as a separate method (`cardedge-m0`) beside v2's. It never overwrites v2. Grading keeps using v2 until promotion.
- **Inspector:** a third set of guides for CardEdge, with the disagreement against v2 highlighted. The Calibration tab gets CardEdge error against references and a re-run button.
- **Where it runs:** only on the branch and, after approval, on a new preview with its own data. Nothing touches 8420 to 8424 or 8421's database without a separate deploy approval.

## 10. Recommended first experiments (after approval)

- **Experiment 0: infrastructure, no real training, about half a day.**
  - Shared geometry refactor with the bit-identical regression test.
  - Generator, with a truth round-trip test: render, extract the strip, and recover the lines to within 0.005 mm.
  - Network definition, ONNX export and the parity test in OpenCV.
  - Throughput benchmark: rendering rate, training strips per second and memory.
- **Experiment 1: first model.**
  - Train CardEdge-M0 once with fixed seeds: AdamW, learning rate 1e-3 with cosine decay and 500 warm-up steps, weight decay 1e-4, batch 32 strips, exactly 25,000 steps (800,000 strip iterations). The full configuration is saved with the model card.
  - Validation after each 100k iterations; test and stress sets once at the end.
  - Compare against v2 on the same synthetic test.
  - Ablation: with and without refinement.
  - Then the real-scan checks: coverage and agreement on the M8 pairs, audit sheets, and the M10 set once.
- **Stop rule:** if synthetic test p95 is above 1.5 points, or modern front top/bottom coverage on the stress sets is no better than v2's, stop and report. The stop rule is deliberately looser than the target (p95 under 1.0): between the two, the approach is promising but not yet good enough, and real-scan checks still run to show whether it is worth tuning. One architecture revision at most before asking Patrick.
- **Decision gate:** Patrick reviews experiment 1 before any application integration.

## 11. Decisions for Patrick

1. **Approve a separate training venv** with PyTorch, onnx and Pillow. This is a new dependency. The application venv is unchanged.
2. **Catalog images as synthetic artwork:** allow interior art from catalog images (borders stay synthetic), or keep procedural art only? Catalog art would likely narrow the gap with real scans. Image rights are unclear (PROJECT_STATUS blocker 6). The default is procedural only.
3. **Convention for the back's inner edge:** the blue back's inner edge is ambiguous by about 0.13 mm, and which edge graders use is unverified. The default is v2's convention.
4. **Scope of phase 1:** experiments 0 and 1 only, with no application integration until the decision gate?
5. **A new preview port** (for example 8425, with its own data) for integration after the gate, or branch-only?
6. **Research addendum (section 14):** approve the split into before-training, later research and needs-hardware-or-data?
7. **Centering profiles (section 15):** approve the uncertainty-aware eligibility rule and the independent profile?

## 12. Review record

- v0.1 (2027-01-01): deterministic edge-condition design. The Qwen4 critique failed on structure: 4 of 4 attempts, and a control rerun of t8 passed. That content was moved to CARDCONDITION_DESIGN.md.
- v0.2 (2027-01-01): three bounded Qwen4 critiques built from the M11.6 t8 template, each with a short excerpt: architecture (sections 1, 2, 4; 7.5 kB prompt), dataset and leakage (section 5; 4.9 kB) and evaluation (sections 7, 10; 4.9 kB). **All three failed on structure, both attempts each** (1 retry, the limit), after about 2.2k to 2.6k generated tokens per attempt, none truncated. Together with v0.1, that is 10 of 10 failed attempts on CardEdge text, while the t8 control (3.7 kB) passed at once on the same day. The gateway keeps no raw text for failed attempts, and its source is not in the platform repo, so the cause is unknown. Candidates to test later: answer length (the passing t8 run generated 2.0k tokens), or how the model escapes quotation marks from the document in its JSON. No further retries, as the routing rules require. This version has had only Claude's own review.
- **Cause found (read-only inspection of the gateway, `~/Homelab/ai-worker/proposal_v2.py`, function `validate`):** the answer must have exactly the keys `files`, `summary`, `assumptions`, `limitations` and `suggested_tests`, and each of the four notes must be at most 2,048 bytes. A full critique tends to put its missing information and recommended experiments into `limitations` and `suggested_tests` and goes over that limit; the short t8 critique did not. The fix was one sentence in the template (put the whole critique in the file; each note under 300 characters). No gateway change.
- **v0.2 critiques rerun with that fix:** 3 of 3 valid on the first attempt (0 retries, about 150 tok/s, 2.0k to 2.9k generated tokens). Claude checked every claim against the full document:

| Critique | Findings | Valid and applied | Wrong | Notes |
|---|---|---|---|---|
| Architecture (sections 1, 2, 4) | 6 + 5 missing items | 3 clarifications (strip scale in section 4, option 3 input size, column averaging reduces only random error) + batch norm folding, channels, latency budget | 3: parameter total "3.56 M" (the rows sum to 1.377 M), compute "2 to 2.5 GMAC" (it left out the spatial positions; 3.8 GMAC), and the file size that followed from the first | it saw only its excerpt, so some "missing" items were in other sections |
| Dataset and leakage (section 5) | 6 + 7 missing items | 6: stress seed range, per-family asset split, offset and width distributions, seed wording, M8 is development data, M10 power; plus corner radius variation | 0 | v2 on the synthetic test was already in section 7 |
| Evaluation (sections 7, 10) | 11 + 8 missing items | 10: soft-argmax window and loss warm-up, the definition of uncertainty, points and abstaining, line endpoints, labelled weights, full training configuration, the stop rule against the target | 0 wrong; calibration band changed the other way (93 to 99%, since overconfidence is the worse error) | |

  Result: about 19 useful findings and 3 wrong ones, mostly clarifications and no change to the recommended architecture. Reading the three critiques cost roughly 7k cloud tokens.
- v0.4 (2027-01-01): research addendum (sections 13 to 16; CARDCONDITION_DESIGN.md sections 7 to 10; INSPECTION_STATION_FEASIBILITY.md). Sources and what could not be read are listed in section 14. Only Claude has reviewed this version; no local critique was run.
- Claude's own checks: the precision arithmetic in section 1; parameter and compute totals recomputed per layer (section 4); the OpenCV ONNX loader is present in the app venv (`cv2.dnn.readNetFromONNX`, OpenCV 5.1); PyTorch is not installed anywhere on sol (decision 1).

## 13. Print tilt and local centering (v0.4, needed before training)

The network already predicts the outer and inner edge per column, so print tilt and local centering need no new architecture. Only the generator, the truth and the reporting change, and they must change before training so the model learns non-parallel inner edges.

- **Scanner rotation versus print rotation.** The shared geometry removes the card's rotation on the scanner bed by fitting the outer (cut) edges. Print tilt is the angle of each inner line relative to the mean direction of the two outer edges on that axis. This uses the cut card as the reference, not the image axes, so the feed angle cancels. A card that is not cut square shows up as non-parallel outer edges, reported separately as cut skew.
- **Border width along each edge.** From the two fitted lines, the width is linear along the edge. It is reported at 10%, 50% and 90% of the edge length (v2's sampled span), with minimum, maximum and variation (max minus min) in mm. Residuals of the per-column positions from the line are kept as a diagnostic for edges that are not straight.
- **Local centering.** At each position s along an axis, the local ratio uses the two opposite border widths at s. Report:
  - *average*: the ratio of the mean widths over the span;
  - *worst supported*: the most off-centre local ratio at any position that has column support. Because widths are linear, this is at one end of the supported span. It is never extrapolated past the last supported column.
- **Unrounded values.** Eligibility uses float ratios and their uncertainty. Rounding happens only at display, with at least one decimal (55.05/44.95 is shown as 55.1/44.9, never 55/45).
- **Precision check.** An end-position error of 0.03 mm over a 70 mm span gives a tilt error of about 0.035 degrees. A tilt of 0.1 degrees over 88 mm moves a border by 0.15 mm, about 3 points of local ratio at 2.5 mm borders, so tilt at that level is measurable and matters for worst-case centering.

## 14. Research addendum (2027-01-01): scope and timing

Sources reviewed (public pages only; no reports used as data, no algorithms, assets or layouts copied):
- TAG help articles, which are readable and dated 2026:
  - "How do I get a Pristine 10 grade?" (help.taggrading.com article 10573667);
  - "Am I able to dispute my grade?" (article 10660206).
- The TAG grading scale and DIG pages, which are readable. They describe five attribute categories (corners, edges, centering, surface, dimensions), a defect list tied to the grade, and "photometric stereoscopic imaging". They give no centering figures, units or precision.
- The glossary and the two example report pages, which load their content by script. They were **not readable**, so nothing from them is used.
- Patent US10459931B2 (Tag P LLC, priority 2015, granted 2019). Google Patents lists it as active, with an estimated expiry of 2036-01-19. Its independent claims are broad "image, then processing routine, then grade report" system claims. Dependent claims add comparison with a defect-free reference image, perceptual hashing, fingerprinting and defect locations. The specification describes a camera with switched LED lighting and a flatbed alternative. The claim text was only partly read. **This is not a legal opinion:** the project is personal use; anything commercial needs patent counsel first.

| Addition | Before the first training run | Later research (software, existing data) | Needs hardware or new physical data |
|---|---|---|---|
| 1. Print tilt | generator tilt and skew, line truth, tilt metrics (section 13). About 2 hours, inside experiment 0 | app display and inspector overlay, after experiment 1 | validation against human references |
| 2. Reference-assisted centering | nothing | landmark registration study on synthetic full art (section 16) | verified references need several physical copies of each card |
| 3. Edge and corner metrology | nothing | CardCondition sections 7 and 8: synthetic truth, repeat-scan noise on the M8 pairs | thresholds need cards of known condition |
| 4. Physical fingerprinting | nothing | repeatability study on the M8 pairs (CardCondition section 9) | hard negatives: several copies of the same product |
| 5. Condition report | nothing | design in CardCondition section 10; centering part could use v2 now | full report needs CardCondition |
| 6. Centering profiles | nothing | profile config and eligibility rule (section 15); works on v2 results too | none |
| 7. Inspection station | nothing | feasibility document only (INSPECTION_STATION_FEASIBILITY.md) | all of it |

Only item 1 touches the first training run. It adds about 2 hours to experiment 0 and does not delay it.

## 15. Centering profiles and eligibility

**Published limits, verified from official sources** (TAG help articles, read 2027-01-01):

| Profile | Front | Back (TCG) | Wording | Status |
|---|---|---|---|---|
| TAG Pristine 10 | 51/49 | 52/48 | "generally cannot exceed a single measurement of 51/49" (front) and "52/48 (TCG)" (back) | verified, verbatim |
| TAG Gem Mint 10 | 55/45 | 65/35 | "cannot generally be achieved with a single measurement outside of 55/45" (front stated; TCG back not on a readable page) | front verified; **back 65/35 unverified** (search-engine excerpt of the rubric page, which redirects and was not read) |

Two details matter for the design. First, "single measurement" means one out-of-limit local reading is enough to fail. Second, TAG notes that its summary values are rounded: a card at 55.05/44.95 "may show as 55/45" and may still fail Gem Mint. So our eligibility checks use the **worst supported local ratio, unrounded** (section 13). The limits are described as general, not absolute, and centering is only one of five attributes.

**Eligibility rule (ours):** for each profile limit X on the worst-side share, and the measured worst share w with 95% half-width U:
- *within*: w + U ≤ X;
- *outside*: w − U > X;
- *borderline*: anything else, which needs a person or a rescan;
- *not assessable*: either axis abstained.

The front and back each need both axes. The output is always worded as "measured centering is within TAG's published Pristine limit (our measurement, not a grade)". It **never** says a predicted or official grade. TAG's name appears only as a cited text label, with no logo or branding.

**Independent profile (ours, "PCS centering tiers"):** a tier from the worst supported share over both axes and both sides:
- A ≤ 52/48;
- B ≤ 55/45;
- C ≤ 60/40;
- D ≤ 65/35;
- below that, off-centre.

Print tilt above 0.2 degrees is flagged separately. The tier uses the same within, borderline and outside rule, and is worded as a measurement tier, not a grade. Profiles are data (name, source URL, date read, limits, basis) in one config file. `grading.py`'s existing PSA tolerances move into the same format later.

## 16. Reference-assisted centering (experimental, separate from training data)

Full-art and borderless cards have no printed border, so the question becomes where the artwork sits relative to the cut.

- **Landmarks:** stable printed features that do not depend on the artwork: the text box frame, the attack and weakness rule lines, the set symbol and collector number block, and the name bar. They are matched with OpenCV feature registration (ORB or SIFT, both in the app's OpenCV) to a layout template. Each scan gives an offset of the layout from the cut edges.
- **Catalog images are untrusted.** They are photos or scans that may be miscentred, cropped or rescaled. They can supply only the *relative* layout of landmarks (distances between features), never the true offset from the cut.
- **Building a verified reference:** scan N physical copies of the same card, with N at least 5. Register each to the landmark layout and take the median layout offset as the design centre. Report the spread. This assumes miscentring varies randomly between copies; an offset shared by a whole print run would not be detected, and the document says so. A person verifies the reference in the Calibration tab before it is used.
- **Timing:** a synthetic study (known offsets on procedural full art) can run after experiment 1. Real references wait for the scanner and several copies per card. None of this enters the CardEdge v1 training data.

## 17. Implementation record (milestone 12)

Approved decisions (Patrick, 2027-01-01): separate training venv (1); procedural artwork only (2); v2's blue-back inner-edge convention (3); Experiments 0 and 1 only (4); branch-only (5); research addendum split (6); uncertainty-aware eligibility and independent tiers as a future integration design, with unrounded values and worst supported local centering as our conservative interpretation, not a grading company's method (7).

Where the implementation differs from sections 1 to 16:

| Item | Design | Implemented | Why |
|---|---|---|---|
| Parameters | about 1.377 M | 1,380,579 (5.52 MB fp32) | the table omitted batch-norm scale and shift (2 per channel) |
| Column encoder, context | linear 1536 to 256; residual 1-D conv | 1x1 Conv1d (the same linear map); relu(x + conv5(x)) | exports cleanly to ONNX |
| Optimiser | AdamW, 1e-3, 500 warm-up, cosine, wd 1e-4, batch 32, 25,000 steps | as designed; cosine decays to 0; gradient norm clipped at 10 | clipping added as NaN protection |
| Batch size | 32 | 32 | measured best MPS throughput (674 strips/s; 64 gave 533) |
| Losses | as section 7 | as section 7; smooth-L1 beta 0.1 mm; reg and line ramp over the first 10% | - |
| Families | 8 families | 10: added white_border and gold_metallic (5% each, taken from the larger shares) plus an OOD-only family | brief section 8.2 lists white and gold borders |
| Print tilt, skew | section 13 | as designed; cut skew added (sd 0.02 degrees per edge) | brief section 8.2: physical cut geometry |
| Back inner edge | v2 convention | soft ramp of 2 to 5 px, truth at its 50% point | decision 3; ambiguity kept in the uncertainty discussion |
| Geometry validity | not specified | valid / clipped / absent / occluded / invalid, invalid geometry redrawn and counted | brief section 7A |
| Strip input transport | float | float16 strips between processes, float32 into the network | memory and IPC |
| Data loading | 12 to 16 workers | 31 workers, numpy batches | measured: generation is the bottleneck (about 0.9 s per side per core); torch shared-memory batches stalled on macOS |
| Uncertainty | SE of column residuals plus spread, temperature | weighted least-squares covariance x AR(1) correlation inflation (bias-corrected) x Student-t quantile on the effective sample size, plus a 0.012 mm floor per line; temperature fitted on odd validation sides, checked on even ones | Monte Carlo showed i.i.d. standard errors cover only 30 to 56% at realistic column correlation (brief 7D) |
| Average centering | mean widths over the span | fitted lines over the standard 10 to 90% span; worst supported local only over the supported span | the average must not depend on where text hides the edge |
| Extra abstention rules | absent share, too few columns, 4 points | plus: support under 20% of the span, printed border narrower than 0.30 mm anywhere (miscut), opposite border colours differ by more than 22 dE (v2's rule) | chosen on validation only, frozen before the test (CARDEDGE_EVALUATION.md section 2) |
| Refinement | v2 step detector within 0.3 mm | half-departure crossing between the medians 0.3 to 0.6 mm either side of the network line, step at least 8 dE, refit; moves over 0.15 mm rejected with added uncertainty | the same convention as v2, on a per-column profile |
| Combined method | not specified | agree within max(U) + 0.5: the lower stated uncertainty; only CardEdge with U at most 2: CardEdge; only v2: v2; disagree: abstain | Qwen4 critique: symmetric choice |
| Validation set use | early stopping and temperature | best checkpoint by validation loss; decoding rules and temperature from validation; the test set evaluated once | - |

## 18. Experiment 2 changes (milestone 12.1)

Details and evidence: CARDEDGE_EXPERIMENT_2.md (forensics, generator, matrix, results) and CARDEDGE_RESEARCH.md.

| Item | Experiment 1 | Experiment 2 | Why |
|---|---|---|---|
| Generator | `cardedge-synth-1` (`synth.py`): 10 families, each with one narrow palette, texture and inner polarity | `cardedge-synth-2` (`synth2.py`): the same geometry and truth, appearance attributes sampled independently (border colour over the Lab gamut, 7 materials, 0 to 3 frame bands of random polarity, the same materials in artwork and full art), realistic back statistics, banner and rule-line decoys, a measured scanner model | M0 learned family colour and texture templates (grayscale recovered 88/88 real back axes; a dark sparkle border collapsed synthetic coverage) |
| Visibility truth | occluded where text or art is within 0.3 mm | also occluded where the local contrast across the true line is below 6 dE in the final strip | random colours can make an edge invisible; positions there would teach invention |
| Input | CIELAB (3 channels) | one shared representation (`strips.represent`): CIELAB plus the Scharr derivatives of lightness along and across the edge; each model takes a subset (`REPR_CHANNELS`: lab3, lum1, geo3, labgeo5) | controlled input comparison with one preprocessing function for training and inference |
| Model | CardEdge-M0 | the same layout with `in_ch` 1, 3 or 5 (parameter counts within 0.05%); optional `ctx="wide"` (three dilated 1-D context convolutions, about 40 mm along the edge, +983k parameters) | the input and context questions, with everything else fixed |
| Training | one model per run | `train2.py`: several candidates on one shared generator stream (identical batches), each with its own optimiser | generation was the bottleneck; sharing makes the comparison controlled and nearly free |
| Scanner blur | encoded values | linear light on half of the sides, encoded values on the other half | linear-light blur shifts the encoded 50% crossing of a high-contrast edge by up to about 40 µm; the fi-7160's behaviour is not settled |
| Hybrid | D: agree within max(U) + 0.5 (refined lines) | `app/services/cardedge/hybrid.py` on network lines: "fallback" (CardEdge first, v2 where it abstains) and "conservative" (agreement, v2 only, CardEdge only with U at most 2 and an in-distribution side, disagreement to review) | refinement was dropped from the default path after Experiment 1 |
| Catalog full art | not used by CardEdge | the conservative hybrid sends a CardEdge-only result to review when centering-v2 abstained because the catalog marks the card full art (post hoc, stricter only) | every v2 model measures the frame of a real 30th Celebration full-art card; whether that frame is the centering reference is a grading convention |

**Outcome:** F1 (the M0 layout, CIELAB input, generator v2, 25,000 steps) was selected; results in CARDEDGE_EVALUATION.md. The architecture did not change. The wide-context variant (M5) and the gradient channels gave no measurable real gain. The open design questions are now about references, not capacity:
- where a grader puts the inner edge of a frame band;
- how full-art frames count;
- whether the 1 to 2 point per-card differences from centering-v2 belong to CardEdge or to v2.

