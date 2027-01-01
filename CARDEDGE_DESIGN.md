# CardEdge: learned card boundary and printed border detection (design v0.3, for approval)

Status: design only, for approval. No model is trained and no application code is changed. Branch `dev/cardedge-v1`. v0.1 (commit `37fa58c` on `dev/sol-phase0-1`) was a deterministic edge-condition design; that content now lives in CARDCONDITION_DESIGN.md for a later milestone. v0.2 follows the design review of 2027-01-01: CardEdge is our own specialised model for the physical card boundary and the printed border, trained locally from random weights on procedural synthetic data.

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

Artwork inside the border is procedural (gradients, noise textures, shapes, rendered text), so it needs no outside images. Centering: the first border's share of the two borders on each axis is drawn uniformly from 0.30 to 0.70, and for 10% of sides from 0.20 to 0.80. The total of the two border widths per axis is uniform from 3.6 to 9.0 mm, so each border is 1.8 to 4.5 mm at centre. Corner radius is uniform from 2.9 to 3.5 mm (nominal 3.2).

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
- Claude's own checks: the precision arithmetic in section 1; parameter and compute totals recomputed per layer (section 4); the OpenCV ONNX loader is present in the app venv (`cv2.dnn.readNetFromONNX`, OpenCV 5.1); PyTorch is not installed anywhere on sol (decision 1).
