# CardEdge Experiment 2: synthetic-to-real generalization (milestone 12.1)

Branch `dev/cardedge-v1`, worktree `~/Projects/pcs-cardedge`, started from `772c478`. Experiment 1 is preserved unchanged (code paths, checkpoints, exports, reports). Private artifacts: `~/pcs-private/cardedge/exp2/`. Nothing is deployed, no preview runs, no live data or scanner was touched, nothing was trained on real scans.

Sections 1 to 6 and 9 were written **before** any candidate training (the plan). Results are added in sections 7 and 8 afterwards, and any change to the plan is marked as such.

## 1. Question and scope

Experiment 1 trained CardEdge-M0 on procedural cards. It was strong on synthetic data (94.9% coverage, p95 0.096 points) but measured only 22 and 23 of 88 real development axes (centering-v2: 66 and 68). Experiment 2 asks why, and whether a better generator, a different input representation or a targeted model change fixes it. Research: CARDEDGE_RESEARCH.md.

## 2. Phase B forensics: why M0 fails on real scans

Inputs: the 22 development cards scanned twice (88 sides, read-only replay copies; 85 pass the shared geometry), and 400 synthetic sides from Experiment 1's generator (training split, indexes 900,000,000 and up, never used by Experiment 1's stream). Tools: `training/cardedge/forensics.py`, `forensics_stats.py`, `forensics_infer.py`. Outputs and figures: `~/pcs-private/cardedge/exp2/forensics/` (private). centering-v2's per-sample widths only located border regions for the statistics. They were never used as truth.

### 2.1 Measured differences (medians, real versus synthetic v1)

| Property | Real | Synthetic v1 | Consequence |
|---|---|---|---|
| Back border lightness L* | **2.3** (BGR about 51, 0, 0: saturated navy) | 19.5 (mid blue) | real backs outside the trained back palette |
| Back: interior lighter than the border | **100%** of edges | 15% | reversed polarity |
| Back inner-edge contrast (dE) | 41 | 6.7 (soft ramp) | synthetic back edge far weaker |
| Silver border chroma; interior lighter | 1.9 (warm neutral); 55% | 10 (bluish); 11% (always a dark band) | polarity fixed by family in v1 |
| Real front borders by kind (137 edges with a v2 line) | 83 textured (holo mosaic, sparkle), 40 silver or white, 7 dark, 6 yellow | one texture family, one palette each | combinations never generated |
| Border noise (native 600 DPI, L*) | **0.08** | 0.68 | synthetic far noisier |
| Background level and noise | **0 and 0** (clipped black) | 4.8 and 2.1 | |
| Halftone peak ratio, 4 to 10 cycles/mm | 5 to 40 | 1.5 to 2 | real prints show screens |
| Outer edge 10 to 90% width (slanted edge) | 2.3 px | 2.3 px | blur already matched |
| Inner edge 10 to 90% width | 3.1 px | 2.6 px | real printed edges a little softer |
| Border width (mm, p10 to p90) | 2.4 to 3.7 | 1.6 to 5.1 | covered |

### 2.2 M0 intermediate outputs and inference-only interventions

On the 85 real sides with geometry, M0 measures 46 of 170 axes (backs 10 of 88, fronts 36 of 82). Outer edges are found everywhere (outer "absent" probability 0.00). The failures are inner edges rejected as "no printed border": mean inner absent probability 0.61 on backs and 0.33 on fronts, with visibility 0.44 and 0.65.

| Intervention (exploratory, not valid production preprocessing) | Real axes (backs / fronts) | Inner absent prob. (backs) |
|---|---|---|
| none | 46 (10 / 36) | 0.61 |
| **grayscale (a* = b* = 0)** | **120 (88 / 32)** | **0.00** |
| colour only (L zeroed) | 5 | 0.90 |
| blur 1.2 px | 18 | 0.74 |
| median 5x5 (texture suppression) | 40 | 0.63 |
| synthetic-like noise and lifted background | 42 | 0.62 |
| backs recoloured to the synthetic back colour | 45 (9 / 36) | 0.62 |
| backs recoloured and polarity reversed (what v1 drew) | 57 (21 / 36) | 0.46 |
| silver recoloured to synthetic silver | 44 | 0.61 |

Reverse interventions on 240 synthetic sides (M0 measures 448 of 480 axes unchanged): background set to 0: 448; denoised plus background 0: 448; halftone-like texture: 444; backs darkened to the real back lightness: 448; light mosaic border transplant: 448; **dark sparkle border transplant: 119**.

On real fronts, dark borders (L* under 35, 38 edges) are rejected as "no border" 58% of the time, lighter borders 8 to 14%. Silver borders mostly work (35 of 40 edges found). Grayscale real backs agree with centering-v2 within 1 point on 93% of axes, with a consistent -0.51 point offset on top/bottom (an inner-edge convention question, not settled without human references).

### 2.3 Ranked root causes

1. **C, learned colour dependence (direct evidence).** Removing chroma alone recovers all 88 real back axes. M0 keyed its "back" template on blue hue plus v1's back lightness and polarity. Real backs match neither, and the network answered "no border".
2. **A, generator realism and family conjunctions (direct evidence).** v1 drew each family with one narrow palette, one texture and one inner polarity. The network learned those conjunctions: a dark border with sparkle, which no family had, collapses synthetic coverage from 448 to 119 of 480. Real dark textured fronts fail in the same way, and the v1 back design has the wrong lightness, polarity and contrast.
3. **D, texture dependence for unfamiliar textures (direct for dark textured borders).** "No border" was learned from full art, whose procedural art looked unlike every border family. An unfamiliar textured border reads as artwork. A light mosaic alone does not trigger it.
4. **F, visibility:** low visibility on real backs is a symptom of the same mismatch, not a separate cause.
5. **Ruled out or minor:** B preprocessing (identical code path; grayscale fixes backs without other changes), sensor noise, the black background, blur (matched), halftone texture (no effect on synthetic), G calibration (abstentions are "no border", not uncertainty), H decoding rules (only "edge varies" on 9 to 16 edges), I architecture (with matching inputs M0 finds coherent real lines).

The dominant failure is **J, a combination of C, A and D**: a generator whose families let the network use colour and texture as shortcuts.

## 3. Generator v2 (`cardedge-synth-2`, `training/cardedge/synth2.py`)

v1 (`synth.py`) is unchanged. v2 reuses v1's geometry and truth functions unchanged (`card_lines`, `edge_states`, `expected`, the signed-distance rasterisation), so labels follow the same convention. What changes is how appearance is sampled. Attributes are drawn **independently**, so that only geometry predicts the label:

| Attribute | v2 distribution | Evidence |
|---|---|---|
| Layout | bordered front 78%, back 15%, full art 7% | |
| Border colour | neutral (silver, white, grey) 30%, yellow and gold 18%, dark (L* 3 to 25, any hue) 17%, any in-gamut Lab colour 35%. Backs: navy (L* 1 to 14, chroma 20 to 45) 65%, otherwise the general mixture | real back, silver and dark borders |
| Border material | flat 30%, metallic sheen 16%, holo mosaic (Voronoi cells 0.3 to 2 mm, optional sparkle) 14%, sparkle 10%, glitter 10%, halftone dot screen 10%, print grain 10% | real holo and sparkle borders |
| Frame bands inside the printed edge | 0 to 3 bands, 0.1 to 3 mm, colour random but at least 10 dE from the border (first band), materials incl. a shaded metallic frame | polarity and band structure randomized |
| Artwork | v1 shapes plus patches of the **same materials as borders**, fine detail, holo, dark art | "no border" must not mean "unfamiliar texture" |
| Backs | procedural swirl lighter than the border (L* +20 to +55), sharp inner edge (1 to 2.5 px ramp) | real back statistics; no real artwork copied |
| Decoys | banners on any edge (70% top), 0.1 to 4 mm inside, partial spans, light or dark, with text; up to 3 rule lines (full loops or segments stopping before the corners); decorative frames; name bars; text boxes | energy banners |
| Scanner | blur in linear light, separate x and y sigma 0.5 to 1.3 px; noise sd 0.2 to 2 (15%: 2 to 4.5); gain, gamma, white balance 0.94 to 1.06 per channel; black-point clip 0 to 20 (80% of sides); unsharp mask (60%, amount up to 0.8); halftone screen on printed areas (70%, amplitude 0.02 to 0.12, period 3 to 5 px); feed-direction scale 0.997 to 1.003; light falloff up to 15%; JPEG 10% | measured real scanner statistics |

**Truth preservation.** Every appearance operation either applies equally on both sides of an edge before blur (materials, bands, halftone modulation), or is a pointwise tone map or a symmetric linear filter applied to the whole page. None moves a line. The feed-direction scale makes the card-to-scan map affine rather than a similarity, and the truth lines are transformed with the same map. Optical blur now acts in linear light, as in a physical scanner. This shifts the 50% crossing of *encoded* values slightly towards the dark side of high-contrast edges, while the truth stays at the physical edge. That is the physically right convention, but it means a half-departure detector such as centering-v2 carries a small bias on v2 images.

**Truth refinement (`sample2.py`).** A visible inner-edge column whose contrast across the true line is below 6 dE in the final strip is labelled *occluded*: no position loss, visibility 0. Otherwise v2's random colours would teach the network to place lines it cannot see.

**Held out entirely (never drawn for training, validation or test):** border hue 130 to 170 degrees with chroma above 20 (the unseen-colour stress set), and the materials crosshatch, rings, stripes and marble (the OOD set). Verified in the audit below.

**Cost:** 0.76 s per side on one core including the shared representation (v1 0.68 s). Geometry abstains on 4.9% of validation sides (real scans: 3 of 88, 3.4%). The shortfall is mostly deliberate image clips plus dark borders on black.

## 4. Fixed benchmarks (defined before training; `training/cardedge/dataset2.py`)

| Set | Sides | Use |
|---|---|---|
| val2 | 1,000 (stored) | in-training validation, best checkpoint, temperature |
| sel2 | 1,000 | synthetic part of candidate selection |
| test2 | 2,000 | final synthetic test, **not inspected before selection** |
| stress2 (23 conditions) | 200 each | modern silver, modern yellow, vintage yellow, energy, textured, back, white, gold metallic, dark, full art, thin, thick, tilt 0.5 to 1.0 degrees, rotation 2 to 2.5 degrees, heavy print texture, blur 1.2 to 1.6 px, strong sharpening, low contrast (8 to 14 dE), isoluminant, unseen colour (held-out hue), multiple nuisances, misleading interior frames, negatives (full art, miscut, image clip) |
| ood2 | 500 | held-out materials for border and art, any hue, blur up to 2 px, noise up to 7, sharpening up to 1.5, gamma 0.7 or 1.4, vertical text |
| Experiment 1 test, stress and OOD (v1 generator) | as Experiment 1 | historical comparison and an **unseen rendering style** for every v2-trained candidate |
| Real development scans | 88 sides x 2 batches | diagnosis, monitoring and selection (development data, not independent) |
| M10 cards (16) | 64 axes | regression evidence only |

Isolation audit (`exp2/datasets/audit.json`): no seed range shared between any two sets or with the training stream; font and word pools disjoint between train, validation and test; 0 of 5,000 training specs use a held-out hue or material. **Pass.** The 41 unseen calibration cards were not accessed; they are not scanned yet.

## 5. Controlled variations (the matrix)

All candidates use CardEdge-M0's architecture, Experiment 1's optimiser, schedule, loss weights and batch, the same generator-v2 stream and the same validation. **One shared data stream** (`train2.py`): every candidate sees the same batches in the same order, and only the input channels differ. The shared 5-channel representation (`strips.represent`, the same function for training and inference) is CIELAB (identical to M0's input) plus the Scharr derivatives of lightness along and across the edge.

| ID | Generator | Input | Parameters | Question |
|---|---|---|---|---|
| M0 | v1 | CIELAB (3) | 1,380,579 | frozen Experiment 1 reference |
| M1 | v2 | CIELAB (3) | 1,380,579 | does the generator alone fix transfer? |
| M2 | v2 | lightness (1) | 1,380,003 | does removing colour help or hurt? |
| M3 | v2 | lightness plus 2 gradients (3) | 1,380,579 | do explicit gradients help? |
| M4 | v2 | CIELAB plus 2 gradients (5) | 1,381,155 | colour and gradients combined |
| M5 | v2 | chosen after M1 to M4 | | one targeted change from the screening evidence (for example wider along-edge context if banners still fail) |

M0 versus M1 isolates the generator (same input and architecture). M1 to M4 isolate the input (same generator, data and schedule). Parameter differences between M1 and M4 are under 0.05%.

**Stage 1 (screening):** M1 to M4 jointly, 6,250 steps (200,000 strips) each, validation every 1,250 steps. M5 as a separate 6,250-step run. **Stage 2:** the best one or two at 25,000 steps (800,000 strips), jointly. **Stage 3:** the best configuration again with an independent initialisation seed and an independent data stream. Budget: at most 14 hours of training in total.

## 6. Selection rules (fixed before the screening results)

Within a run, the checkpoint with the lowest val2 loss is kept, as in Experiment 1. Between candidates, in order:

1. **Safety gates** (a candidate failing any gate is not selected):
   - sel2: confidently wrong measurements at most 1.5% of measured axes;
   - sel2: every full-art axis abstains, and false measurements at most 1% of expected abstentions;
   - real development: at least 95% of axes measured on both scans agree within their combined stated uncertainty;
   - real development: every axis that differs from centering-v2 by more than 2 points is inspected visually. A candidate that picks an interior feature systematically is rejected.
2. **Primary:** real development axes measured, both batches together (of 176).
3. **Tie-breakers** (within 4 axes of each other): sel2 p95 error, then energy-banner confidently wrong on sel2, then real agreement with v2 (a signal, not truth).

Synthetic results alone never promote a candidate. Agreement with centering-v2 is a consistency signal, not accuracy.

### 6.1 Amendments before screening (from the Qwen4 critiques, section 10)

Recorded after the two critiques and before any screening result existed:

1. **Blur domain.** Blurring in linear light shifts the encoded 50% crossing of a black-to-light edge by 17 to 43 µm towards the dark side (σ 0.5 to 1.3 px; 2 to 12 µm at moderate contrast). A slanted-edge asymmetry test on real edges was inconclusive: real outer edges are asymmetric in both domains, more than either generator, probably because of the black clip and the physical cut. So generator v2 now blurs in linear light on a random half of the sides and on encoded values on the other half. The truth stays at the physical edge, and the network must read it from the profile shape. Consequence: a convention uncertainty of up to about 20 to 40 µm at high-contrast edges, which only human references on physical cards can settle. Generator version unchanged (`cardedge-synth-2`); val2 was rebuilt with this change before training.
2. **Repeatability is precision, not accuracy.** The repeatability gate is also reported per card.
3. **Development data bias.** The 22 development cards drive selection, so their numbers are optimistic for the chosen candidate. Rankings are also reported on the two halves of the cards (odd and even positions). A choice that flips between halves is called unstable. Independent physical validation remains the 41 unseen cards with human references after the scanner repair.
4. **Matched-steps reference.** Experiment 1's step-5,000 checkpoint is evaluated on the same real monitor beside the 6,250-step screening candidates. M0 at 25,000 steps is compared with a 25,000-step v2 candidate.
5. **Stage 3 is confirmatory.** If the independent replicate differs from the selected run by more than 8 real axes or fails a safety gate, the improvement is reported as not robust. It does not change the selection.
6. **M5 is exploratory.** Its change is chosen from the screening evidence, so it is reported separately from the controlled M1 to M4 comparison.
7. **Stress sets are diagnostic only.** They do not enter the selection.

## 7. Results

### 7.1 Stage 1 screening (M1 to M4 on one stream; 6,250 steps each)

Run `exp2-screen`, commit `854c818` (clean), 22:51 to 23:34 on 2027-01-01: **42 minutes of wall time for all four candidates** (GPU-bound at about 100 strips/s for four models; data wait 14 to 35%). Best checkpoint = final (step 6,250) for every candidate. Temperatures fitted on odd val2 sides: M1 0.276, M2 0.279, M3 0.285, M4 0.253 (even-side inside-95% 96.0, 94.5, 95.7, 93.9%). ONNX in OpenCV DNN against PyTorch: at most 1.2e-5.

**Selection set sel2** (1,000 v2 sides, 1,824 axes that should be measured, 176 that should abstain; every method on identical pixels; sides whose shared geometry fails count as CardEdge abstentions):

| Method | Coverage (with geometry failures) | Coverage (geometry ok) | MAE | median | p95 | p99 | max | Conf. wrong | False meas. | Inside 95% |
|---|---|---|---|---|---|---|---|---|---|---|
| A centering-v2 | 54.5% | 54.5% | 0.463 | 0.077 | 0.782 | 13.87 | 26.8 | 29 | 0/176 | 96.3% |
| M0 (frozen, T 0.112) | 38.5% | 40.6% | 0.248 | 0.053 | 0.895 | 5.21 | 8.3 | 36 | 0/176 | 54.1% |
| M1 lab3 | 92.5% | 97.3% | 0.071 | 0.036 | 0.180 | 0.373 | 14.9 | 3 | 0/176 | 95.1% |
| M2 lum1 | 92.9% | 97.8% | 0.070 | 0.039 | 0.220 | 0.506 | 2.3 | 2 | 1/176 | 93.3% |
| M3 geo3 | 92.9% | 97.8% | 0.069 | 0.038 | 0.211 | 0.467 | 2.5 | 5 | 1/176 | 94.2% |
| M4 labgeo5 | 92.4% | 97.3% | 0.072 | 0.038 | 0.180 | 0.392 | 18.6 | 3 | 0/176 | 93.7% |

Every full-art axis abstained for every method (0 of 136 measured). Banner sides: M4 96.0% coverage with 0 confidently wrong; M1 1, M2 1, M3 2; M0 5. Geometry failures cost 91 of 1,824 axes for every CardEdge model.

**Real development scans** (22 cards scanned twice, 176 axes; float32 strips; Experiment 1's M0 reproduced exactly: 22 and 23):

| Method | Axes (141349 / 165012, of 88) | front L/R | front T/B | back L/R | back T/B | Repeatable | Agree with v2 within 1 pt | Over 2 pt | Only CardEdge |
|---|---|---|---|---|---|---|---|---|---|
| centering-v2 | 66 / 68 | 31 | 18 | 41 | 44 | 65/65 | | | |
| M0 | 22 / 23 | 19 | 16 | 0 | 10 | 18/19 | 38/38 | 0 | 7 |
| M0 at step 5,000 (matched steps) | 32 / 39 | 29 | 24 | 15 | 3 | 24/30 | 41/55 | 11 | 16 |
| M1 lab3 | 82 / 80 | 37 | 37 | 44 | 44 | 76/78 | 126/129 | 0 | 33 |
| M2 lum1 | 82 / 79 | 35 | 38 | 44 | 44 | 74/77 | 118/128 | 2 | 33 |
| M3 geo3 | 83 / 80 | 37 | 39 | 43 | 44 | 74/78 (94.9%) | 119/128 | 3 | 35 |
| M4 labgeo5 | **83 / 81** | 37 | **39** | **44** | **44** | 77/79 | 126/129 | 0 | 35 |

**Selection (section 6 rules):** M3 fails the repeatability gate (94.9%). M1, M2 and M4 pass every gate and lie within 4 real axes of each other (161 to 164), so the tie-breakers decide. sel2 p95: M4 and M1 0.180, M2 0.220. Banner confidently wrong: M4 0, M1 1. **M4 is first and M1 second** for Stage 2. The ranking of M4 over M1 holds on odd cards (84 against 82) and the two tie on even cards (80 each).

**What the screening shows:**
- **The generator was the problem.** M0 against M1 (same input, same architecture, M1 with a quarter of M0's steps): real axes 45 to 162, backs 10 to 88 of 88, sel2 coverage 38.5 to 92.5%. The matched-steps M0 (step 5,000) measures only 71 real axes and is noisy, so the gain is not a training-length effect.
- **Input representation barely matters for real coverage** once the generator is fixed (161 to 164 of 176). Colour-free inputs (M2, M3) agree with centering-v2 less often (118 to 119 against 126 of about 128) and produce the only disagreements over 2 points. The colour models (M1, M4) each made one gross error on sel2 (side 357: a dark sparkle border followed by a 2.3 mm flat band of nearly the same colour; they took the band's inner edge, 18.6 and 14.9 points off, at a small stated uncertainty). This is a genuine ambiguity (which boundary is "the border" when the first frame band matches it) that human references must settle on real cards.
- **Remaining real abstentions for M4 (12 of 176 axes):**
  - 6 are the 3 sides where the shared geometry fails (v2 fails them too);
  - 3 are the miscut rule on a right edge (Decidueye, Lucario, Mega Gardevoir ex: predicted border narrower than 0.30 mm somewhere);
  - 2 are the inherited colour-match rule (Mew ex top/bottom, dE 23 and 24 against 22: a black sparkle top border against a grey-brown bottom);
  - 1 is "edge varies" (Pikachu). Safety rules were not relaxed.
- **M5 (exploratory): wider along-edge context** (M4's input plus three dilated 1-D context layers, about 40 mm per column, 2,364,963 parameters: +71%; run `exp2-screen-m5` on the same batches as M1 to M4, 35 minutes, data-bound). Real: 164 axes (M4: 164), repeatable 79/79 (M4 77/79), within 1 point of v2 on 123 of 129 (M4 126). sel2: p95 0.218 (M4 0.180), confidently wrong 7 (M4 3), banner confidently wrong 1 (M4 0). It did not meet the rule fixed before its result (beat M4 by more than 4 real axes or by more than 20% on sel2 p95), so Stage 2 trains M4 and M1 as pre-registered. More context and capacity bought nothing measurable at this length.
- **Visual audit** (native resolution, private `exp2/audit/`): on the axes only M4 measures (30th Celebration mosaic and sparkle borders, the dark textured ex borders), its inner lines lie on the visible border-to-art transition. No interior feature was picked. This is development data and not ground truth.

### 7.2 Stage 2 (M4 and M1 to 25,000 steps on one stream)

Run `exp2-full`, commit `c33a16d` (clean), 00:20 to 02:57 on 2027-01-02: **2 hours 37 minutes** for both (data-bound at 80 to 100 strips/s; 10 to 15 minutes lost to the failed Qwen4 job, section 10). Validation loss fell at every validation, so the best checkpoint is the final one (step 25,000) for both. Temperatures: F4 (M4 at 25,000) 0.233, F1 (M1 at 25,000) 0.240; even-side inside-95% 95.1 and 94.7%. ONNX parity at most 1.0e-5.

**Learning curve on the real monitor (axes of 176, both scans; monitoring only, not used for the checkpoint choice):**

| Step | 3,125 | 6,250 | 9,375 | 12,500 | 15,625 | 18,750 | 21,875 | 25,000 |
|---|---|---|---|---|---|---|---|---|
| M4 real axes | 164 | 164 | 165 | 164 | 164 | 162 | 163 | 162 |
| M1 real axes | 163 | 163 | 163 | 165 | 163 | 162 | 162 | 163 |
| M4 val2 p95 (points) | 0.304 | 0.237 | 0.217 | 0.181 | 0.173 | 0.164 | 0.145 | 0.146 |
| M1 val2 p95 (points) | 0.319 | 0.232 | 0.209 | 0.181 | 0.158 | 0.155 | 0.141 | 0.143 |

**Longer training improves synthetic accuracy but not real coverage.** val2 p95 halves from step 3,125 to step 25,000, while real coverage is flat at 162 to 165 from the first validation. The remaining real abstentions are not a training-length problem. They are bounded by the geometry failures, the safety rules and the synthetic-to-real gap on dark textured borders.

**sel2 and real development at step 25,000** (the chained script applied the section 6 rules unattended):

| Model | sel2 coverage | MAE | p95 | p99 | max | Conf. wrong | False meas. | Banner cov. / conf. wrong | Real axes (141349 / 165012) | front L/R | front T/B | back L/R | back T/B | Repeatable | v2 over 2 pt |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| F4 (M4 labgeo5) | 92.5% | 0.050 | 0.147 | 0.313 | 3.8 | 1 | 0/176 | 96.5% / 0 | 162 (82 / 80) | 38 | 36 | 44 | 44 | 77/79 | 1 |
| F1 (M1 lab3) | 93.1% | 0.050 | **0.144** | 0.233 | 7.7 | 1 | 0/176 | 96.5% / 0 | **163** (82 / 81) | 37 | 38 | 44 | 44 | 77/78 | 0 |

Both pass every automatic gate and lie within 4 real axes, so the first tie-breaker (sel2 p95) decides: **F1 is selected** (0.144 against 0.147). This margin is negligible and is not evidence that colour-only input is better than colour plus gradients. The halves agree (F1 83 and 80, F4 82 and 80).

**Visual inspection of F4's one disagreement over 2 points** (the section 6 gate; private crop `exp2/audit/audit_f4_mega_gardevoir.jpg`): Mega Gardevoir ex, front, left/right. On scan 141349, centering-v2, F4 and F1 agree (50.4 to 51.2), and all three put the right inner line on the art-to-border transition. On scan 165012, both networks read the whole dark textured right border as art and put their inner line within about 0.3 mm of the cut. F1's thin border (0.17 mm) triggers the miscut rule and it abstains. F4's is just wide enough to pass, so **F4 reports 87.2 with a stated uncertainty of 0.93: a confidently wrong real measurement**. (v2: 50.0; the same network on the other scan: 50.4.) At screening, M4 and M1 also read this border as art on scan 165012 and abstained through the same rule (0.03 and 0.11 mm). This is one case, not a systematic interior pick, so the gate as written does not reject F4. It does show that:
- dark textured borders are still read as art on some real scans (root cause D survives in a weaker form);
- the miscut rule is a load-bearing safety net and must not be relaxed;
- repeat-scan disagreement is a useful real-time warning (section 8).

## 8. Hybrid inference

(Filled in after the runs.)

## 9. Future self-supervised adaptation (design only, not executed)

Needs Patrick's approval, because it trains on private scans.
- **Data:** unlabeled real strips from scans that are neither development, M10 nor reserved cards. The reserved 41 cards stay out.
- **Objective:** a consistency loss between two photometric augmentations of the same strip (colour jitter, blur, noise), and between the two scans of the same card (the same physical border after the shared geometry aligns them). Keep the synthetic supervised loss on every batch. No entropy minimization (it pushes towards overconfidence).
- **Safety:** the student never sees labels from centering-v2 or from itself. The abstention rules and temperature are recalibrated on synthetic data, and the result is checked only against human references.
- **Evaluation:** real coverage and repeatability on a disjoint development subset, then the human-annotated set.

## 10. Local AI contribution

Two bounded critiques by Qwen4 (`qwen4:35b-a3b-nvfp4`) through the proposal-only gateway, 17 s of inference each. Assignments and outputs: `~/pcs-private/cardedge/exp2/critiques/`. Nothing generated was executed.
- **Generator critique** (8 findings): one led to a change (quantify the linear-light blur bias: amendment 1). One was already answered by a test (rasterisation under the affine feed scale). One is a valid minor point kept as a limitation (the hard 6 dE visibility cut adds label noise near the threshold). Five were not acted on: layout-appearance conjunctions that real cards share (backs lighter inside, banners mostly at the top), the held-out hue boundary, and the geometry abstention mix.
- **Design critique** (7 findings plus missing information): three led to amendments (development-data bias, matched-steps reference, Stage 3's role). The repeatability-is-not-accuracy point was a fair clarification. It miscounted the real set as 88 unique cards (it is 22 cards, 44 sides per scan). It also asked for ground truth that does not exist yet, which is the known limitation.

- **Metrics critique (failed):** submitted at 00:40 during Stage 2 training, on the assumption that a 20-second GPU job would not matter to a CPU-bound run. It timed out at the gateway's 600 s limit (`sol-46b2183d...`, status `timed_out`). Meanwhile training throughput fell from about 85 to 16 to 37 strips/s and system free memory from 86% to 41%, until Qwen4 unloaded at 00:56. Cost: about 10 to 15 minutes of training time, no output. **Lesson:** with 31 generator workers saturating the CPU, a local LLM can neither load nor generate in time, and it slows training. Local AI jobs run only when Sol is idle. The metrics questions were folded into the final review after training.
