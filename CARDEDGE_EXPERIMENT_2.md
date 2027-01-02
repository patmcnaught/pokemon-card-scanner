# CardEdge Experiment 2: synthetic-to-real generalization (milestone 12.1)

Branch `dev/cardedge-v1`, worktree `~/Projects/pcs-cardedge`, started from `772c478`. Experiment 1 is preserved unchanged (code paths, checkpoints, exports, reports). Private artifacts: `~/pcs-private/cardedge/exp2/`. Nothing is deployed, no preview runs, no live data or scanner was touched, nothing was trained on real scans.

Sections 1 to 6 and 9 were written **before** any candidate training (the plan). Results are added in sections 7 and 8 afterwards, and any change to the plan is marked as such.

**Outcome in brief.** The synthetic-to-real failure of Experiment 1 is fixed on the development scans. The selected model, F1 (M0's architecture and input, trained on generator v2), measures 163 of 176 real development axes (Experiment 1's M0: 45; centering-v2: 134). It is repeatable on 77 of 78 repeat pairs, and an independent-seed replicate (S1) measures 162. On the final synthetic test it reaches 98.3% eligible coverage, MAE 0.051 and p95 0.143 points, and measures 0 of 236 full-art axes. None of this is physical accuracy: the real cards have no ground truth, and they are development data that drove the selection. Nothing is deployed.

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

### 6.2 Amendment after the results (hybrid policy only; labelled as post hoc)

The conservative hybrid (section 8, `app/services/cardedge/hybrid.py`) now sends a CardEdge-only result to review when centering-v2 abstained because the catalog marks the card full art. Reason: on a real 30th Celebration full-art card, every v2-trained model measures a frame that the catalog calls borderless (section 7.6). The catalog carries information CardEdge does not have. This change can only move results from "measured" to "review": it changes no model, no selection and no safety threshold, and it applies to 3 of the 176 real axes. Numbers are reported with it. Without it, the conservative hybrid would measure 162 axes with 6 reviews.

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

### 7.3 Stage 3: independent replicate (S1)

Run `exp2-seed`: F1's configuration (M1, CIELAB input, M0 context) with a new initialisation seed and a new data stream (data seed 1). Commit `3a32d2e` (training code identical to Stage 2's `c33a16d`), 02:59 to 05:21 on 2027-01-02: 2 hours 21 minutes. Best = final. T 0.227 (even-side inside-95% 95.2%), ONNX parity 2.7e-5.

| | sel2 coverage | MAE | p95 | Conf. wrong | False meas. | Full art measured | Banner cov. / conf. wrong | Real axes | Repeatable | Over 2 pt from v2 |
|---|---|---|---|---|---|---|---|---|---|---|
| F1 | 93.1% | 0.050 | 0.144 | 1 | 0/176 | 0/136 | 96.5% / 0 | 163 (82 / 81) | 77/78 | 0 |
| S1 | 92.8% | 0.049 | 0.144 | 2 | 0/176 | 0/136 | 97.0% / 0 | 162 (82 / 80) | 78/78 | 0 |

S1 passes every safety gate and differs from F1 by 1 real axis, against the pre-set limit of 8 (amendment 5). **By the rule fixed in advance, the improvement is robust to the initialisation and data seeds.** Two seeds are a minimal replicate (a fair point from the final critique, section 10). The spread across more seeds is not known.

**Where the two seeds differ** (170 real axes with geometry; a signal, not accuracy): agree on 159, disagree on 2, one measures and the other abstains on 3, both abstain on 6.
- Disagree: Lucario front top/bottom (F1 60.2 ± 0.8, S1 58.9 ± 0.6, v2 59.8 ± 1.6); Mewtwo ex 157/128 front top/bottom on scan 165012 (F1 45.3 ± 1.8, S1 42.6 ± 0.5; v2 abstains as catalog full art).
- One measures: Marnie's Grimmsnarl front top/bottom on both scans (F1 51.7 and 51.9; S1 abstains, edge varies or too little support; v2 abstains, text inside the border); Mewtwo ex 157/128 top/bottom on scan 141349 (S1 42.6, F1 abstains).

On synthetic test2, the seeds agree on 3,469 of 3,677 axes that should be measured. F1's largest error on agreed axes is 3.0 points (p95 0.143). The 2 axes where they disagree carry F1 errors of 0.3 and **8.2** points, including F1's worst test2 error. Seed disagreement is therefore a useful out-of-distribution signal (used by the "conservative+seed" hybrid in section 8). It is not a guarantee: most confidently wrong results occur where the seeds agree.

### 7.4 Final synthetic test (test2, evaluated once after selection)

2,000 generator-v2 sides never seen during development or selection; every method on identical pixels through ONNX in OpenCV DNN. **Coverage** counts every axis that should be measured, with shared geometry failures as CardEdge abstentions. **Eligible coverage** excludes the sides where shared geometry failed (100 sides, 139 axes). Confidently wrong: |error| > U + 0.5 points.

| Method | Coverage | Eligible coverage | Review | MAE | median | RMSE | p95 | p99 | max | Conf. wrong | False meas. | Inside 95% |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A centering-v2 | 58.2% | - | 0 | 0.323 | 0.070 | 1.730 | 0.598 | 5.571 | 22.8 | 40 | 0/323 | 0.977 |
| B M0 (v1, frozen) | 40.4% | 42.0% | 0 | 0.325 | 0.053 | 1.453 | 1.197 | 6.905 | 28.3 | 83 | 1/323 | 0.553 |
| M1 lab3 (6,250) | 94.4% | 98.1% | 0 | 0.090 | 0.038 | 0.764 | 0.195 | 0.464 | 38.8 | 13 | 2/323 | 0.951 |
| M2 lum1 (6,250) | 93.7% | 97.4% | 0 | 0.094 | 0.040 | 0.617 | 0.229 | 0.573 | 27.0 | 16 | 3/323 | 0.939 |
| M3 geo3 (6,250) | 93.8% | 97.5% | 0 | 0.089 | 0.039 | 0.609 | 0.206 | 0.543 | 27.3 | 15 | 3/323 | 0.945 |
| M4 labgeo5 (6,250) | 94.0% | 97.7% | 0 | 0.069 | 0.037 | 0.318 | 0.183 | 0.360 | 13.0 | 10 | 3/323 | 0.940 |
| M5 wide (6,250) | 94.3% | 98.0% | 0 | 0.077 | 0.041 | 0.251 | 0.216 | 0.489 | 7.6 | 14 | 3/323 | 0.951 |
| **F1 lab3 (25,000, selected)** | 94.6% | 98.3% | 0 | 0.051 | 0.031 | 0.167 | 0.143 | 0.285 | 8.2 | 6 | 3/323 | 0.944 |
| F4 labgeo5 (25,000) | 94.7% | 98.4% | 0 | 0.050 | 0.031 | 0.101 | 0.150 | 0.297 | 2.4 | 5 | 2/323 | 0.944 |
| S1 lab3 (25,000, seed 2) | 94.7% | 98.4% | 0 | 0.047 | 0.026 | 0.111 | 0.141 | 0.271 | 2.7 | 5 | 2/323 | 0.950 |
| D: F1 then v2 | 95.2% | 99.0% | 0 | 0.091 | 0.031 | 0.847 | 0.153 | 0.359 | 21.5 | 15 | 3/323 | 0.941 |
| E: conservative F1 + v2 | 94.4% | 98.1% | 31 | 0.091 | 0.031 | 0.850 | 0.151 | 0.351 | 21.5 | 15 | 3/323 | 0.942 |

Geometry, lines and runtime on test2 (lines against the truth in mm over 10 to 90% of each edge; network time per side for four edges on one contended CPU core):

| Model | Outer line p95 (mm) | Inner line p95 (mm) | Inner max (mm) | Tilt error p95 (deg) | Worst local centering p95 / max (points) | Network s per side | ONNX size |
|---|---|---|---|---|---|---|---|
| M0 | 0.034 | 1.197 | 5.60 | 0.0486 | 1.525 / 27.8 | 0.31 | 5.5 MB |
| M1 | 0.021 | 0.021 | 5.68 | 0.0137 | 0.289 / 18.9 | 0.31 | 5.5 MB |
| M2 | 0.019 | 0.027 | 3.57 | 0.0197 | 0.330 / 13.3 | 0.31 | 5.5 MB |
| M3 | 0.019 | 0.026 | 3.57 | 0.0177 | 0.310 / 9.6 | 0.31 | 5.5 MB |
| M4 | 0.020 | 0.021 | 3.56 | 0.0144 | 0.267 / 12.9 | 0.31 | 5.5 MB |
| M5 | 0.021 | 0.025 | 3.54 | 0.0204 | 0.314 / 12.3 | 0.33 | 9.5 MB |
| F1 | 0.018 | 0.016 | 3.59 | 0.0095 | 0.212 / 6.8 | 0.31 | 5.5 MB |
| F4 | 0.018 | 0.017 | 3.59 | 0.0103 | 0.215 / 4.0 | 0.31 | 5.5 MB |
| S1 | 0.017 | 0.016 | 3.58 | 0.0103 | 0.202 / 3.5 | 0.31 | 5.5 MB |

Shared geometry and strips 0.42 s per side, decoding 8 ms, centering-v2 0.42 s, peak worker memory 3.1 GB with all nine networks loaded; measured with 31 workers in parallel (contended CPU).

F1 abstention reasons on test2 (axes that should be measured): {'geometry failed': 139, 'too few columns': 10, 'edge varies': 9, 'support in one half': 22, 'border colours differ': 9, 'no printed border': 5, 'too little support': 3, 'uncertainty too large': 1}

Shared geometry and strips took 0.42 s per side, decoding 8 ms and centering-v2 0.42 s. Peak worker memory was 3.1 GB with all nine networks loaded. Timings were taken with 31 workers in parallel, so they are upper bounds. F1's test2 abstentions on axes that should be measured: geometry failed 139, support in one half 22, too few columns 10, edge varies 9, border colours differ 9, no printed border 5, too little support 3, uncertainty too large 1.

**Against the synthetic targets** (F1): eligible coverage 98.3% (target at least 95%), MAE 0.051 (under 0.30), p95 0.143 (under 1.0), full-art false measurements 0 of 236 on test2 and 0 of 400 on the full-art stress set (target 0). All met. Coverage including geometry failures is 94.6%.

**What test2 adds to the selection evidence:**
- **The selected F1 is not the best candidate on test2 tails.** F4 and S1 have smaller RMSE (0.101 and 0.111 against 0.167) and maximum error (2.4 and 2.7 against 8.2). The tie-break on sel2 p95 (0.144 against 0.147) could not see this, and the difference comes from one side (test2 553: a thin neutral halftone border where F1's inner line slants into the adjacent band; S1 disagrees there). The safety gates are met by all three.
- **Longer training helps synthetic accuracy.** On test2, M1 at 6,250 steps has p95 0.195, RMSE 0.764 and 13 confidently wrong. F1 (the same configuration at 25,000 steps) has 0.143, 0.167 and 6.
- **Matched 25,000 steps** (amendment 4): M0 (generator v1) against F1 (generator v2), same architecture, input and schedule. test2 coverage 40.4% against 94.6%, confidently wrong 83 against 6. Real axes: 45 against 163.
- **Hybrids add coverage but import centering-v2's errors on synthetic data** (section 8).

### 7.5 Stress, out-of-distribution and cross-generator sets (diagnostic only)

**Generator v2 stress sets** (coverage / p95 / confidently wrong / false measurements):

| Condition (200 sides) | Geometry failed | centering-v2 | M0 | F1 | S1 | F4 |
|---|---|---|---|---|---|---|
| back | 3 | 66% / 0.24 / 0 / 0 | 14% / 0.29 / 0 / 0 | 99% / 0.08 / 0 / 0 | 99% / 0.08 / 0 / 0 | 99% / 0.08 / 0 / 0 |
| blur | 7 | 62% / 0.50 / 1 / 0 | 42% / 0.73 / 9 / 0 | 96% / 0.20 / 0 / 0 | 96% / 0.19 / 0 / 0 | 96% / 0.23 / 0 / 0 |
| dark border | 58 | 48% / 0.85 / 3 / 0 | 17% / 3.29 / 4 / 0 | 71% / 0.13 / 0 / 0 | 71% / 0.15 / 0 / 0 | 71% / 0.12 / 0 / 0 |
| decoys | 10 | 40% / 0.63 / 0 / 0 | 45% / 1.42 / 16 / 0 | 96% / 0.17 / 1 / 0 | 96% / 0.14 / 1 / 0 | 96% / 0.20 / 0 / 0 |
| energy | 5 | 58% / 0.69 / 0 / 0 | 38% / 0.66 / 6 / 0 | 99% / 0.17 / 1 / 0 | 98% / 0.17 / 0 / 0 | 98% / 0.16 / 0 / 0 |
| full art | 3 | 0% / - / 0 / 0 | 0% / - / 0 / 0 | 0% / - / 0 / 0 | 0% / - / 0 / 0 | 0% / - / 0 / 0 |
| gold metallic | 6 | 68% / 0.45 / 2 / 0 | 50% / 0.57 / 9 / 0 | 98% / 0.15 / 0 / 0 | 99% / 0.13 / 0 / 0 | 99% / 0.14 / 0 / 0 |
| isoluminant | 5 | 74% / 0.28 / 1 / 0 | 33% / 0.18 / 1 / 0 | 100% / 0.14 / 0 / 0 | 99% / 0.13 / 0 / 0 | 100% / 0.13 / 0 / 0 |
| low contrast | 15 | 46% / 8.16 / 70 / 0 | 54% / 1.35 / 12 / 0 | 90% / 0.18 / 5 / 3 | 90% / 0.19 / 3 / 3 | 90% / 0.18 / 5 / 3 |
| modern silver | 3 | 67% / 0.73 / 5 / 0 | 94% / 0.30 / 8 / 0 | 99% / 0.16 / 0 / 0 | 99% / 0.13 / 0 / 0 | 99% / 0.15 / 0 / 0 |
| modern yellow | 2 | 65% / 0.44 / 3 / 0 | 52% / 0.46 / 8 / 0 | 99% / 0.15 / 1 / 0 | 99% / 0.13 / 2 / 0 | 98% / 0.13 / 0 / 0 |
| multi nuisance | 15 | 10% / 1.60 / 1 / 0 | 28% / 2.73 / 6 / 0 | 91% / 0.28 / 0 / 0 | 91% / 0.30 / 1 / 0 | 91% / 0.30 / 0 / 0 |
| negatives | 68 | 67% / 0.56 / 3 / 2 | 38% / 1.13 / 6 / 3 | 97% / 0.12 / 5 / 5 | 97% / 0.16 / 4 / 4 | 98% / 0.20 / 5 / 5 |
| print texture | 8 | 54% / 0.65 / 5 / 0 | 36% / 5.25 / 18 / 0 | 97% / 0.14 / 1 / 0 | 96% / 0.16 / 0 / 0 | 95% / 0.15 / 1 / 0 |
| rotation | 8 | 59% / 0.61 / 4 / 0 | 38% / 1.50 / 11 / 0 | 96% / 0.14 / 1 / 0 | 96% / 0.13 / 1 / 0 | 96% / 0.16 / 1 / 0 |
| sharpen | 17 | 51% / 1.53 / 9 / 0 | 47% / 0.24 / 1 / 0 | 91% / 0.15 / 0 / 0 | 91% / 0.13 / 0 / 0 | 91% / 0.17 / 0 / 0 |
| textured | 22 | 48% / 0.61 / 4 / 0 | 33% / 0.47 / 5 / 0 | 90% / 0.14 / 0 / 0 | 90% / 0.14 / 1 / 0 | 90% / 0.14 / 1 / 1 |
| thick | 11 | 51% / 0.34 / 1 / 1 | 50% / 0.27 / 7 / 0 | 96% / 0.07 / 1 / 0 | 96% / 0.07 / 1 / 0 | 96% / 0.07 / 1 / 0 |
| thin | 11 | 52% / 0.99 / 3 / 0 | 30% / 2.68 / 9 / 0 | 91% / 0.29 / 0 / 0 | 91% / 0.30 / 1 / 0 | 91% / 0.37 / 1 / 0 |
| tilt | 3 | 4% / 0.85 / 0 / 0 | 44% / 1.22 / 10 / 0 | 96% / 0.13 / 0 / 0 | 96% / 0.15 / 0 / 0 | 97% / 0.14 / 0 / 0 |
| unseen colour | 6 | 64% / 0.63 / 6 / 0 | 6% / 2.18 / 3 / 0 | 82% / 0.18 / 1 / 0 | 71% / 0.15 / 0 / 0 | 84% / 0.18 / 0 / 0 |
| vintage yellow | 2 | 68% / 0.31 / 1 / 0 | 69% / 0.20 / 6 / 0 | 100% / 0.09 / 0 / 0 | 100% / 0.07 / 0 / 0 | 100% / 0.09 / 0 / 0 |
| white border | 1 | 65% / 0.46 / 3 / 0 | 73% / 0.32 / 7 / 0 | 99% / 0.15 / 0 / 0 | 99% / 0.12 / 0 / 0 | 99% / 0.14 / 0 / 0 |

- Every method abstains on every full-art axis.
- **Dark borders** are limited by the shared geometry, which fails on 58 of 200 sides. On sides with geometry, F1 measures nearly everything. Geometry on dark borders is the largest remaining coverage limit, and it is not part of the network.
- **Low contrast** is the weakest condition for CardEdge: 5 confidently wrong and 3 of 13 false measurements. centering-v2 is far worse there (70 confidently wrong, p95 8.2).
- **Unseen colour** (the held-out hue band) is where the seeds differ most (F1 82%, S1 71%), with no confidently wrong result for S1 and one for F1.

**Out-of-distribution sets** (materials and hue never generated in training):

*ood2: 500 sides, shared geometry failed on 53.*

| Method | Coverage | Eligible coverage | Review | MAE | median | RMSE | p95 | p99 | max | Conf. wrong | False meas. | Inside 95% |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A centering-v2 | 55.3% | - | 0 | 0.351 | 0.087 | 1.574 | 0.711 | 8.570 | 16.9 | 11 | 0/78 | 0.967 |
| B M0 (v1, frozen) | 31.0% | 34.3% | 0 | 0.403 | 0.076 | 1.575 | 1.214 | 6.957 | 14.6 | 23 | 0/78 | 0.448 |
| M1 lab3 (6,250) | 86.2% | 95.4% | 0 | 0.110 | 0.060 | 0.193 | 0.380 | 0.787 | 1.5 | 6 | 0/78 | 0.852 |
| M2 lum1 (6,250) | 82.2% | 91.0% | 0 | 0.186 | 0.086 | 0.493 | 0.601 | 1.287 | 7.2 | 11 | 0/78 | 0.786 |
| M3 geo3 (6,250) | 84.1% | 93.0% | 0 | 0.161 | 0.078 | 0.414 | 0.501 | 1.260 | 7.7 | 12 | 0/78 | 0.805 |
| M4 labgeo5 (6,250) | 84.4% | 93.4% | 0 | 0.154 | 0.062 | 0.910 | 0.389 | 0.823 | 19.7 | 4 | 0/78 | 0.817 |
| M5 wide (6,250) | 83.6% | 92.6% | 0 | 0.178 | 0.068 | 1.192 | 0.395 | 0.917 | 26.6 | 6 | 0/78 | 0.851 |
| **F1 lab3 (25,000, selected)** | 82.9% | 91.7% | 0 | 0.097 | 0.051 | 0.165 | 0.372 | 0.626 | 1.2 | 4 | 0/78 | 0.819 |
| F4 labgeo5 (25,000) | 83.9% | 92.9% | 0 | 0.098 | 0.052 | 0.172 | 0.358 | 0.714 | 1.3 | 4 | 0/78 | 0.819 |
| S1 lab3 (25,000, seed 2) | 83.3% | 92.2% | 0 | 0.094 | 0.049 | 0.161 | 0.333 | 0.583 | 1.2 | 3 | 0/78 | 0.812 |
| D: F1 then v2 | 87.4% | 96.8% | 0 | 0.175 | 0.055 | 1.012 | 0.430 | 0.823 | 16.9 | 8 | 0/78 | 0.821 |
| E: conservative F1 + v2 | 86.7% | 95.9% | 7 | 0.175 | 0.055 | 1.016 | 0.430 | 0.825 | 16.9 | 8 | 0/78 | 0.821 |

Under this shift, calibration degrades. F1's 95% intervals contain only 81.9% of errors (94.4% in distribution), although the errors stay small (p95 0.37, max 1.2). Real cards with unusual materials may need the same inflation. This is a deployment risk, not a solved problem.

**Cross-generator: Experiment 1's generator v1 sets** (never used to train any v2 model; in distribution for M0):

*v1 test: 2,000 sides, shared geometry failed on 30.*

| Method | Coverage | Eligible coverage | Review | MAE | median | RMSE | p95 | p99 | max | Conf. wrong | False meas. | Inside 95% |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A centering-v2 | 54.0% | - | 0 | 0.397 | 0.045 | 1.960 | 0.747 | 12.805 | 22.9 | 64 | 0/254 | 0.966 |
| B M0 (v1, frozen) | 94.9% | 95.0% | 0 | 0.081 | 0.014 | 0.613 | 0.096 | 1.885 | 13.3 | 53 | 1/254 | 0.912 |
| M1 lab3 (6,250) | 91.0% | 91.1% | 0 | 0.146 | 0.048 | 1.040 | 0.249 | 0.866 | 26.0 | 30 | 8/254 | 0.895 |
| M2 lum1 (6,250) | 97.2% | 97.3% | 0 | 0.113 | 0.043 | 0.832 | 0.232 | 0.625 | 31.1 | 28 | 7/254 | 0.898 |
| M3 geo3 (6,250) | 97.1% | 97.2% | 0 | 0.088 | 0.039 | 0.429 | 0.218 | 0.492 | 12.2 | 23 | 7/254 | 0.919 |
| M4 labgeo5 (6,250) | 89.9% | 90.0% | 0 | 0.185 | 0.044 | 1.292 | 0.243 | 2.850 | 29.3 | 50 | 8/254 | 0.870 |
| M5 wide (6,250) | 91.9% | 92.0% | 0 | 0.140 | 0.049 | 1.113 | 0.235 | 0.508 | 30.1 | 27 | 7/254 | 0.914 |
| **F1 lab3 (25,000, selected)** | 96.7% | 96.8% | 0 | 0.093 | 0.040 | 0.775 | 0.194 | 0.346 | 31.5 | 20 | 9/254 | 0.882 |
| F4 labgeo5 (25,000) | 96.4% | 96.5% | 0 | 0.064 | 0.032 | 0.342 | 0.166 | 0.302 | 14.4 | 13 | 7/254 | 0.914 |
| S1 lab3 (25,000, seed 2) | 96.1% | 96.2% | 0 | 0.087 | 0.028 | 0.704 | 0.177 | 0.399 | 23.3 | 23 | 9/254 | 0.916 |
| D: F1 then v2 | 97.3% | 97.4% | 0 | 0.140 | 0.040 | 1.101 | 0.203 | 0.451 | 31.5 | 35 | 9/254 | 0.878 |
| E: conservative F1 + v2 | 95.8% | 95.9% | 56 | 0.129 | 0.039 | 1.055 | 0.199 | 0.372 | 31.5 | 31 | 9/254 | 0.879 |

*v1 OOD: 1,000 sides, shared geometry failed on 7.*

| Method | Coverage | Eligible coverage | Review | MAE | median | RMSE | p95 | p99 | max | Conf. wrong | False meas. | Inside 95% |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A centering-v2 | 68.1% | - | 0 | 0.514 | 0.061 | 2.622 | 0.434 | 17.187 | 22.5 | 35 | 0/54 | 0.974 |
| B M0 (v1, frozen) | 0.1% | 0.1% | 0 | 10.227 | 10.227 | 10.276 | 11.130 | 11.210 | 11.2 | 2 | 0/54 | 0.000 |
| M1 lab3 (6,250) | 77.1% | 77.1% | 0 | 0.121 | 0.090 | 0.215 | 0.320 | 0.544 | 5.4 | 5 | 1/54 | 0.793 |
| M2 lum1 (6,250) | 88.3% | 88.3% | 0 | 0.374 | 0.157 | 1.434 | 0.873 | 4.625 | 23.1 | 68 | 1/54 | 0.711 |
| M3 geo3 (6,250) | 89.8% | 89.8% | 0 | 0.365 | 0.144 | 1.262 | 0.954 | 5.613 | 20.9 | 83 | 1/54 | 0.740 |
| M4 labgeo5 (6,250) | 77.8% | 77.8% | 0 | 0.126 | 0.092 | 0.185 | 0.348 | 0.693 | 1.9 | 4 | 2/54 | 0.744 |
| M5 wide (6,250) | 86.5% | 86.5% | 0 | 0.144 | 0.100 | 0.212 | 0.410 | 0.871 | 1.4 | 4 | 0/54 | 0.769 |
| **F1 lab3 (25,000, selected)** | 71.3% | 71.3% | 0 | 0.106 | 0.081 | 0.144 | 0.292 | 0.407 | 1.4 | 1 | 1/54 | 0.705 |
| F4 labgeo5 (25,000) | 76.8% | 76.8% | 0 | 0.104 | 0.075 | 0.190 | 0.268 | 0.455 | 4.4 | 2 | 0/54 | 0.724 |
| S1 lab3 (25,000, seed 2) | 72.5% | 72.5% | 0 | 0.107 | 0.078 | 0.146 | 0.306 | 0.454 | 0.6 | 0 | 0/54 | 0.682 |
| D: F1 then v2 | 89.3% | 89.3% | 0 | 0.273 | 0.081 | 1.651 | 0.328 | 7.730 | 20.1 | 19 | 1/54 | 0.754 |
| E: conservative F1 + v2 | 88.4% | 88.4% | 18 | 0.274 | 0.080 | 1.659 | 0.328 | 9.465 | 20.1 | 19 | 1/54 | 0.753 |

*v1 energy stress: 500 sides, shared geometry failed on 3.*

| Method | Coverage | Eligible coverage | Review | MAE | median | RMSE | p95 | p99 | max | Conf. wrong | False meas. | Inside 95% |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A centering-v2 | 62.0% | - | 0 | 0.570 | 0.033 | 2.669 | 0.805 | 15.697 | 18.7 | 22 | 0/23 | 0.962 |
| B M0 (v1, frozen) | 77.6% | 77.6% | 0 | 0.690 | 0.018 | 2.172 | 4.785 | 11.790 | 16.7 | 122 | 1/23 | 0.763 |
| M1 lab3 (6,250) | 96.0% | 96.0% | 0 | 0.087 | 0.053 | 0.232 | 0.243 | 0.464 | 5.6 | 5 | 3/23 | 0.886 |
| M2 lum1 (6,250) | 92.2% | 92.2% | 0 | 0.177 | 0.053 | 0.866 | 0.346 | 2.775 | 14.0 | 18 | 4/23 | 0.840 |
| M3 geo3 (6,250) | 92.2% | 92.2% | 0 | 0.152 | 0.054 | 0.691 | 0.350 | 1.343 | 14.0 | 14 | 3/23 | 0.862 |
| M4 labgeo5 (6,250) | 95.9% | 95.9% | 0 | 0.086 | 0.043 | 0.439 | 0.232 | 0.399 | 12.6 | 5 | 3/23 | 0.885 |
| M5 wide (6,250) | 96.5% | 96.5% | 0 | 0.082 | 0.051 | 0.192 | 0.237 | 0.388 | 3.7 | 7 | 4/23 | 0.923 |
| **F1 lab3 (25,000, selected)** | 97.0% | 97.0% | 0 | 0.069 | 0.042 | 0.114 | 0.213 | 0.359 | 1.7 | 2 | 2/23 | 0.867 |
| F4 labgeo5 (25,000) | 97.0% | 97.0% | 0 | 0.055 | 0.031 | 0.128 | 0.165 | 0.309 | 2.9 | 3 | 2/23 | 0.936 |
| S1 lab3 (25,000, seed 2) | 97.0% | 97.0% | 0 | 0.047 | 0.025 | 0.077 | 0.168 | 0.293 | 0.6 | 2 | 2/23 | 0.921 |
| D: F1 then v2 | 97.9% | 97.9% | 0 | 0.150 | 0.042 | 1.043 | 0.225 | 0.413 | 15.4 | 8 | 2/23 | 0.862 |
| E: conservative F1 + v2 | 96.0% | 96.0% | 18 | 0.150 | 0.042 | 1.052 | 0.224 | 0.407 | 15.4 | 8 | 2/23 | 0.861 |

- On v1's own test set, M0 keeps the best p95 (0.096, in distribution), but F1 has more coverage (96.7% against 94.9%) and fewer confidently wrong results (20 against 53).
- On v1's out-of-distribution set, M0 measures 0.1% and every v2 model measures 71 to 90%.
- **Colour-free inputs are less safe under shift.** On v1's out-of-distribution set, M2 (lightness) and M3 (lightness and gradients) are confidently wrong 68 and 83 times, against 0 to 5 for every colour model (M1, M4, M5, F1, F4, S1). Prompted by the final critique (section 10), this corrects the screening summary in 7.1: input representation barely changes real coverage, but it matters for safety under shift.

### 7.6 Real development scans: every candidate (final evaluation)

22 cards scanned twice (development data; no ground truth; float32 strips). "Minus v2" is the paired difference in axes measured, with a 95% bootstrap interval resampling the 22 physical cards. k95 is the factor by which stated intervals must grow to contain 95% of repeat-scan differences (repeat) or of differences from centering-v2 (v2). Both are lower bounds on what real accuracy would need: repeatability misses shared bias, and v2 is not truth.

| Method | Axes (141349 / 165012, of 88) | Total (of 176) | front L/R | front T/B | back L/R | back T/B | Repeatable | Within 1 pt of v2 | Over 2 pt | Only CardEdge | Odd / even cards | Minus v2 (95% interval) | Repeat k95 | v2 k95 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| centering-v2 | 66 / 68 | 134 | 31 | 18 | 41 | 44 | 65/65 | | | | | | | |
| M0 | 22 / 23 | 45 | 19 | 16 | 0 | 10 | 18/19 | 38/38 | 0 | 7 | 21 / 24 | -89 (-106 to -73) | 0.97 | 0.60 |
| M1 | 82 / 80 | 162 | 37 | 37 | 44 | 44 | 76/78 | 126/129 | 0 | 33 | 82 / 80 | +28 (15 to 42) | 0.60 | 0.63 |
| M2 | 82 / 79 | 161 | 35 | 38 | 44 | 44 | 74/77 | 118/128 | 2 | 33 | 81 / 80 | +27 (13 to 41) | 0.91 | 1.68 |
| M3 | 83 / 80 | 163 | 37 | 39 | 43 | 44 | 74/78 | 119/128 | 3 | 35 | 83 / 80 | +29 (15 to 44) | 0.87 | 1.30 |
| M4 | 83 / 81 | 164 | 37 | 39 | 44 | 44 | 77/79 | 126/129 | 0 | 35 | 84 / 80 | +30 (16 to 45) | 0.90 | 0.77 |
| M5 | 83 / 81 | 164 | 37 | 39 | 44 | 44 | 79/79 | 123/129 | 0 | 35 | 84 / 80 | +30 (16 to 45) | 0.69 | 0.83 |
| F1 | 82 / 81 | 163 | 37 | 38 | 44 | 44 | 77/78 | 118/129 | 0 | 34 | 83 / 80 | +29 (16 to 43) | 0.57 | 1.22 |
| F4 | 82 / 80 | 162 | 38 | 36 | 44 | 44 | 77/79 | 118/129 | 1 | 33 | 82 / 80 | +28 (14 to 42) | 0.73 | 1.18 |
| S1 | 82 / 80 | 162 | 37 | 37 | 44 | 44 | 78/78 | 121/129 | 0 | 33 | 82 / 80 | +28 (15 to 42) | 0.81 | 1.15 |

**Against the aspirational real targets** (F1): 82 and 81 of 88 axes per batch (target at least 75), front top/bottom 38 of 44 (target 36), back left/right 44 of 44 (target 40), back top/bottom 44 of 44 (target 42). All met on development data. This is coverage, not accuracy.

**Findings:**
- **Coverage is flat across candidates** (161 to 164) and across training length. The remaining 13 F1 abstentions: 6 axes on the 3 sides where shared geometry fails (v2 fails them too); 3 from the miscut rule (Lucario, Decidueye and Mega Gardevoir ex right edges, all on scan 165012); 2 from the colour-match rule (Mew ex top/bottom, dE 23 on both scans); 1 edge-varies (Pikachu); and 1 support-in-one-half (Mewtwo ex 157/128 top/bottom on scan 141349).
- **Agreement with centering-v2 fell with longer training** (M1 at 6,250 steps: 126 of 129 within 1 point; F1: 118 of 129). The v2 k95 rose from 0.63 to 1.22 as the fitted temperature fell from 0.276 to 0.240. Repeatability did not suffer (repeat k95 0.57). The 11 axes more than 1 point from v2 are 1.0 to 2.0 points off. They repeat on both scans to within 0.6 points, they sit mostly on back top/bottom (Mew, Wooloo, Fuecoco ex, Mew ex) plus Pikachu front top/bottom, and M1 at 6,250 steps already leaned the same way. These are consistent per card, so they are a difference in where the two engines place an edge, not noise. Which engine is right is unknown until human references exist. They are the first axes to annotate (CARDEDGE_ANNOTATION_PLAN.md).
- **F4 was confidently wrong once** (section 7.2: Mega Gardevoir ex, 87.2 ± 0.9 on one scan against 50.4 on the other). F1 avoided it only through the miscut rule.
- **Full-art disagreement with the catalog.** Mewtwo ex 157/128 (30th Celebration) is marked full art by the catalog check, and centering-v2 abstains on it. Every v2-trained model measures left/right at 46.1 on both scans (spread 0.2), and the gradient models measure top/bottom at 42.6 to 42.9. The scan shows a frame band about 2.3 mm wide around the art, with a visible inner boundary where the models put their lines (private crop `exp2/audit/audit_mewtwo_0019_edges.jpg`). Whether that frame is the centering reference for this kind of card is a grading convention for Patrick to decide. Until then, the conservative hybrid sends it to review (amendment 6.2). On synthetic data, full-art cards have no such frame, so the synthetic "0 full-art measurements" result does not transfer to this card.
- **Selection stability:** every candidate ranks the same on odd and even cards within 1 to 4 axes.

### 7.7 M10 cards (historical regression evidence only)

32 sides from three earlier batches (64 axes), read-only.

| Method | Axes (of 64) | front L/R | front T/B | back L/R | back T/B | Within 1 pt of v2 | Over 2 pt | Only CardEdge |
|---|---|---|---|---|---|---|---|---|
| centering-v2 | 56 | 13 | 11 | 16 | 16 | | | |
| M0 | 18 | 9 | 7 | 0 | 2 | 18/18 | 0 | 0 |
| M1 | 62 | 16 | 14 | 16 | 16 | 55/56 | 0 | 6 |
| M4 | 62 | 16 | 14 | 16 | 16 | 55/56 | 0 | 6 |
| M5 | 62 | 16 | 14 | 16 | 16 | 55/56 | 0 | 6 |
| F1 | 61 | 16 | 13 | 16 | 16 | 52/55 | 1 | 6 |
| F4 | 62 | 16 | 14 | 16 | 16 | 55/56 | 0 | 6 |
| S1 | 62 | 16 | 14 | 16 | 16 | 55/56 | 0 | 6 |

The v2-trained models measure 61 to 62 of 64 axes (centering-v2 56, M0 18). F1's one axis more than 2 points from v2 is Delcatty back top/bottom: F1 39.4 ± 0.1, S1 40.6 ± 1.2, v2 41.9 ± 0.7. F1's stated uncertainty there (0.1 points) is implausibly tight for a 2.5-point engine disagreement. The conservative hybrid flags it for review.

### 7.8 Calibration summary

- Synthetic, in distribution (test2): F1's intervals contain 94.4% of errors (target 95%). Temperatures fitted on odd val2 sides and checked on even sides: 94.7 to 95.2% for the final models.
- Synthetic, out of distribution: 81.9% (ood2), 70.5% (v1 OOD). Intervals are too narrow under shift.
- Real repeat scans: the F1 intervals would need only 0.57 times their width to contain 95% of repeat differences. As a precision statement they are conservative.
- Real, against centering-v2: they would need 1.22 times their width. Because v2 is not truth, this is a lower bound on real inflation only if v2 were perfect. It could be either engine's bias.
- **Conclusion:** synthetic calibration is good in distribution and does not transfer to shifted or real data. Real calibration needs human references.

### 7.9 Energy-banner hard negatives (brief section 8)

Banners (70% at the top) and rules are part of generator v2, including banners that match the border in colour, near the inner edge.

| Set | Metric | centering-v2 | M0 | F1 | S1 |
|---|---|---|---|---|---|
| sel2 banner sides (230 axes) | coverage / conf. wrong | | 5 conf. wrong at screening | 96.5% / 0 | 97.0% / 0 |
| test2 banner sides (430 axes to measure) | coverage / p95 / conf. wrong | | | 94.4% / 0.179 / 3 | |
| v2 energy stress (200 sides) | coverage / p95 / conf. wrong | 58% / 0.69 / 0 | 38% / 0.66 / 6 | 99% / 0.17 / 1 | 98% / 0.17 / 0 |
| v1 energy stress (500 sides; v1's hard case) | coverage / p95 / conf. wrong | 62% / 0.81 / 22 | 78% / 4.79 / 122 | 97% / 0.21 / 2 | 97% / 0.17 / 2 |

Experiment 1's banner failure (122 confidently wrong on v1's energy set) is gone (2). The synthetic example figure `fig_energy.jpg` in the private report shows both generators' banner cases with the truth, M0, F1 and F4.

## 8. Hybrid inference

`app/services/cardedge/hybrid.py` (research code, not imported by the application). Policies as defined in the file:
- **D (fallback):** CardEdge when it measures, otherwise centering-v2.
- **E (conservative):** agreement within max(U) + 0.5 gives "measured"; a disagreement goes to review; centering-v2 alone stands (today's behaviour); CardEdge alone stands only with U ≤ 2, not out of distribution and not a catalog full-art card.
- **E+seed:** E with "out of distribution" set when the two independent seeds (F1, S1) do not agree on the axis.

**Real development scans with F1 (176 axes, 88 sides):**

| Method | Measured | Review | Abstained | Added beyond v2 | v2 results moved to review | Sides needing a person (of 88) |
|---|---|---|---|---|---|---|
| centering-v2 alone | 134 | 0 | 42 | | | 31 |
| F1 alone | 163 | 0 | 13 | | | |
| D fallback | 168 | 0 | 8 | 34 | 0 | 5 |
| E conservative | 159 | 9 | 8 | 31 | 6 | 12 |
| E+seed | 157 | 11 | 8 | 29 | 6 | 14 |

- **E's 9 reviews:**
  - 6 are disagreements of 1 to 2 points with centering-v2 (the consistent per-card differences in 7.6);
  - 3 are the catalog full-art card.
- **E+seed's 2 extra reviews** are Marnie's Grimmsnarl front top/bottom, where only F1 measures.
- **D** gives the most coverage, but it has no cross-check. With F4 it would have reported the 87.2 on Mega Gardevoir ex without any flag. With E, that disagreement with v2 (50.0) would have gone to review.
- **M10 cards (32 sides):** sides needing a person fall from 7 (v2 alone) to 2 (D) or 3 (E; the one review is Delcatty).

**Synthetic test2 with F1** (section 7.4 table): D raises coverage from 94.6% to 95.2%, and E flags 31 axes for review. Both raise confidently wrong results from 6 to 15 and the maximum error from 8.2 to 21.5. Where F1 abstains and centering-v2 measures, both policies report v2, and v2's own gross errors come with it. On synthetic data, F1 alone is more accurate than either hybrid. The hybrid's value is operational (fewer sides for a person, with disagreements flagged), not accuracy.

**Recommendation (not implemented, not deployed):** if CardEdge is ever integrated, use E (or E+seed) as a second opinion beside centering-v2, show the source and reason for every number, and keep every safety rule. The review counts above are what a person would see on these 22 cards.

## 9. Future self-supervised adaptation (design only, not executed)

Needs Patrick's approval, because it trains on private scans.
- **Data:** unlabeled real strips from scans that are neither development, M10 nor reserved cards. The reserved 41 cards stay out.
- **Objective:** a consistency loss between two photometric augmentations of the same strip (colour jitter, blur, noise), and between the two scans of the same card (the same physical border after the shared geometry aligns them). Keep the synthetic supervised loss on every batch. No entropy minimization (it pushes towards overconfidence).
- **Safety:** the student never sees labels from centering-v2 or from itself. The abstention rules and temperature are recalibrated on synthetic data, and the result is checked only against human references.
- **Evaluation:** real coverage and repeatability on a disjoint development subset, then the human-annotated set.

## 10. Local AI contribution

Four bounded Qwen4 (`qwen4:35b-a3b-nvfp4`) jobs through the proposal-only gateway: three completed critiques (15 to 17 s of inference each) and one that timed out during training. Assignments and outputs: `~/pcs-private/cardedge/exp2/critiques/`. Nothing generated was executed.
- **Generator critique** (8 findings): one led to a change (quantify the linear-light blur bias: amendment 1). One was already answered by a test (rasterisation under the affine feed scale). One is a valid minor point kept as a limitation (the hard 6 dE visibility cut adds label noise near the threshold). Five were not acted on: layout-appearance conjunctions that real cards share (backs lighter inside, banners mostly at the top), the held-out hue boundary, and the geometry abstention mix.
- **Design critique** (7 findings plus missing information): three led to amendments (development-data bias, matched-steps reference, Stage 3's role). The repeatability-is-not-accuracy point was a fair clarification. It miscounted the real set as 88 unique cards (it is 22 cards, 44 sides per scan). It also asked for ground truth that does not exist yet, which is the known limitation.

- **Final critique of the results and failure analysis** (after all training, with Sol idle; job `pcs-cdbbff58bc2b`, 15 s, 1,695 tokens, first try). Four claims were challenged, four metric risks and three failure points were raised, and five next steps were proposed:
  - **"The v1 generator's colour templates were the main cause": partly accepted.** The Phase B interventions (grayscale input: 46 to 120 real axes; backs 88 of 88) are direct evidence about the colour templates. But generator v2 changed several things at once, so the training comparison proves the generator as a whole, not the single component. Wording in the handoff is softened to "the strongest identified cause".
  - **"Input representation barely matters": accepted.** It prompted the check in 7.5: colour-free inputs are confidently wrong 68 and 83 times on v1's OOD set, against 0 to 5 for colour inputs.
  - **"F1 is robust across seeds": accepted as a limitation.** Two seeds is minimal, so more seeds are listed as a next step.
  - **"Synthetic accuracy at 6,250 steps is not shown": rejected.** It is in 7.4 (the excerpt sent to the model left it out).
  - **Metric risks:** the OOD calibration drop is now flagged as a deployment risk (7.5). The others (coverage is not correctness; repeatability is not accuracy) were already stated.
  - **Its ranked next steps** (human references first, then more seeds, a generator ablation, miscut-threshold sensitivity and real unusual materials) match section 9 and the annotation plan, apart from the ablation, which is a reasonable addition.
  - No invented numbers were found. Nothing it produced was executed.

- **Metrics critique (failed):** submitted at 00:40 during Stage 2 training, on the assumption that a 20-second GPU job would not matter to a CPU-bound run. It timed out at the gateway's 600 s limit (`sol-46b2183d...`, status `timed_out`). Meanwhile training throughput fell from about 85 to 16 to 37 strips/s and system free memory from 86% to 41%, until Qwen4 unloaded at 00:56. Cost: about 10 to 15 minutes of training time, no output. **Lesson:** with 31 generator workers saturating the CPU, a local LLM can neither load nor generate in time, and it slows training. Local AI jobs run only when Sol is idle. The metrics questions were folded into the final review after training.
