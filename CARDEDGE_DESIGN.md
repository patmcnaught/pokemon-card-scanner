# CardEdge: edge and border measurement design (draft v0.1, not approved)

Status: design only. Nothing here is built. Patrick approves the scope (section 9) before any code. The planned Qwen4 critique failed (section 11), so this draft has had only Claude's own review.

## 1. Why CardEdge

Centering-v2 (`app/services/centering.py`) already measures printed borders well on synthetic cards and is repeatable on real scans. Edge condition is the weak part. Today `app/services/condition.py` (`measure_side`, condition-v3) does this for each edge:

- **Whitening:** the share of "white" pixels (bright, colourless) in a rim band 0.8 mm wide, inside an **axis-aligned bounding box** of the card silhouette. One number per edge. No position along the edge, no length in mm.
- **Nicks:** the silhouette position per scan line from integer `argmax`, a straight line fitted to it, and the share of scan lines more than max(2 px, 0.4 mm) inside the line. Whole-pixel resolution, no depth or length.
- **Its own centering:** a first colour change above a fixed threshold (45) along 7 lines, top and bottom skipped on fronts. This duplicates centering-v2 with a cruder method, and the two can disagree in the UI.
- **Known limits (measured in M10):** repeat-scan difference of edge whitening has p95 0.016 and max 0.028, about equal to the minor threshold 0.015, so one scan cannot separate "minor" from noise. Whitening is "not assessable" on white, silver and grey borders, which covers most modern fronts. Thresholds are not calibrated against cards of known condition.

CardEdge gives edges the same treatment centering got in M9 and M10: one shared card geometry, measurements in millimetres with a stated uncertainty, a synthetic truth set, a human reference workflow, and a benchmark with a held-out split.

## 2. Goals and non-goals

Goals:

1. One card geometry (outer edge, rotation, pixels per mm) used by centering and condition, so both agree on where the card is.
2. Per-edge **defect segments**: where along the edge (mm from the corner), how long (mm), how deep (mm into the card), and what kind (whitening, missing material). Each with an uncertainty.
3. Thresholds set from measured repeat-scan noise, then from human references when they exist.
4. Condition stops computing its own centering and shows centering-v2's result.
5. Honest abstention: "not assessable" with a reason, never a confident wrong answer.

Non-goals (this track):

- Surface scratches, dents, soft creases, gloss (a flatbed with one fixed light cannot show them; unchanged from CONDITION_ASSESSMENT.md).
- Predicting a grade. Output stays evidence for a person.
- Corners. Corners keep condition-v3 until edges are validated (corners could use the same geometry later).
- Model training. No learned detector until the deterministic version has reference data to be compared with.

## 3. Shared geometry (`card_geometry`)

Move the outer-edge code already in centering-v2 (silhouette with background-noise threshold, sub-pixel half-contrast edge every 0.5 mm, robust line per edge, rotation, re-fit) into one function that returns:

- four edge lines in view pixels, the rotation angle, `ppm` (pixels per mm from the scan DPI), and the measured card size in mm;
- per edge, the **raw sub-pixel edge samples** every 0.5 mm (kept, because nicks are deviations of these samples from the line);
- sanity results (63 x 88 mm within 2.5 mm, fill, straightness) and an abstain reason.

Centering-v2 then calls it instead of its private functions, with **bit-identical output** on the synthetic and real development sets (a regression test). Condition uses it instead of the bounding box.

## 4. Edge profile measurement

For each edge, in the rotated view, along the middle part between the corner regions (6 mm from each corner, matching `CORNER_BOX_MM`):

1. **Samples.** Every 0.25 mm along the edge, a profile from 0.5 mm outside the fitted line to 2.0 mm inside, in CIELAB, averaged over 0.25 mm along the edge.
2. **Missing material (nick or chip).** Deviation d(s) = sub-pixel edge sample position minus the fitted line, in mm, positive inward. The fitted line is re-fitted with samples deeper than 3 robust sigma excluded, so one large chip does not tilt it. A segment is a run of consecutive samples with d above `NICK_MIN_MM`; report start, length and maximum depth.
3. **Whitening.** The printed border colour is the median CIELAB colour of the band 1.2 to 2.0 mm inside the edge over the whole edge. For each sample, whitening depth is how far in from the edge the colour stays closer to paper white than to the border colour (threshold: halfway in CIELAB between the two). A segment is a run with depth above `WHITE_MIN_MM`.
4. **Assessability.** Whitening is measurable only when the border colour is at least `WHITE_CONTRAST_MIN` CIELAB units from paper white. On silver and white borders it is "not assessable: border too close to white", as today, and the back (blue) carries the edge evidence for that side of the card. Missing material is measurable on any border with enough contrast against the background (`MIN_EDGE_CONTRAST` from centering-v2).
5. **Scanner artefacts.** Columns found as streaks in the background margin (existing `_streak_columns`) are excluded from samples, and the excluded length is reported.

Output per edge: segments (kind, start_mm, length_mm, depth_mm, depth_uncertainty_mm), total affected length in mm, assessable flags with reasons, excluded length, and the profile summary used for the inspector overlay.

## 5. Uncertainty and thresholds

- **Per-sample uncertainty** of the edge position: from the local contrast and image noise (the same model centering-v2 uses for border widths).
- **Repeat noise:** the 22 development cards scanned twice (M8 batches `141349` and `165012`) are measured with the new code. For each edge, the two scans are aligned by the fitted geometry (the same physical card, fed differently), and the difference in segment depth and length is the repeat noise. This needs no new scans.
- **Initial thresholds:** `NICK_MIN_MM` and `WHITE_MIN_MM` above the repeat noise on clean-looking edges, so a defect must be larger than scan-to-scan variation. 22 cards give 176 edges (front and back, 4 edges each), too few for a stable 99th percentile, so use the per-sample differences (about 250 per edge) for the percentile and report the per-edge maximum beside it. Stated as provisional until references exist.
- Condition's grade thresholds (`EDGE_MINOR` etc.) are re-expressed in millimetres of affected length and depth, keeping the current suggestion rules (Near Mint only when everything is measurable, clean and the model agrees).

## 6. Synthetic truth

Extend `centering_synth.py` with edge damage of known geometry: whitening runs (length 0.5 to 10 mm, depth 0.1 to 0.6 mm, with soft and hard boundaries), chips (semicircles and triangles, depth 0.1 to 1 mm), rough edges (random small deviations), on all five border styles, with rotation up to 2.5 degrees, blur, noise and light falloff as today. Truth is stored per segment.

Metrics: segment detection recall and precision (matched when their extents overlap by at least 50%), depth and length error (MAE, p95, max), and false segments per 1000 mm of clean edge.

## 7. Human references

Same pattern as centering references (`centering_references`): a new table `edge_references` with card, side, scan SHA-256, segments a person marked or confirmed (geometry stored with the view it refers to), a reason, a note and the automatic result at the time. Groups and the 70/30 development/validation split reuse the centering groups, so a physical card is in one split for both. Inspector: the existing edge review mode (`R`) draws the automatic segments; a person confirms, deletes or draws a segment.

## 8. Evaluation plan

1. **Synthetic (available now):** metrics in section 6 on fixed seeds; targets: depth error p95 under 0.1 mm for segments at least 0.2 mm deep, fewer than 1 false segment per 1000 mm of clean edge.
2. **Repeat scans (available now):** 22 cards x 2 scans; target: no edge changes between "clean" and "defect" across the two scans unless its depth is within the stated uncertainty of the threshold.
3. **Centering regression (available now):** centering-v2 results identical before and after the geometry change.
4. **Human references (blocked):** needs the scanner repaired and cards of known condition (CONDITION_ASSESSMENT.md calibration plan). Only then does CardEdge get an accuracy figure. Until then results are labelled software-tested.

## 9. Decisions for Patrick

1. **Scope:** approve sections 3 to 7 as CardEdge v1? Or only the geometry refactor plus synthetic benchmark (no UI, no new table) until the scanner is back?
2. **Condition's own centering:** replace it with centering-v2's result (changes what the condition panel shows)?
3. **Modern front top and bottom abstention** (18 of 44 measured): include in CardEdge, or a separate track?
4. **Deployment:** everything lands on the branch and a preview; nothing reaches 8421 without a deploy approval, as before.

## 10. Build order and owners (after approval)

| Step | Owner | Check |
|---|---|---|
| Geometry extraction and centering regression test | Claude | bit-identical centering on all sets |
| Edge profile, segments, uncertainty | Claude, hidden tests | synthetic metrics |
| Synthetic edge damage generator | Qwen4 proposal plus hidden tests (large, repetitive), Claude reviews failures | truth round trip |
| Repeat-noise study and thresholds | Claude | report on the 22 pairs |
| Condition integration, edge references, inspector | Claude | unit and browser tests |

## 11. Review record

- 2027-01-01: Qwen4 critique through the proposal-only gateway (review template from M11.6, 16K context, 4K output). Invalid structure on all 4 attempts (2 jobs with 1 retry each; the second job only asked for single quotes in quotations). A control rerun of the M11.6 t8 critique template passed at once (0 retries, 156 tok/s), so the gateway works and the cause is specific to this template (about 2.8k prompt tokens against 0.9k for t8). The gateway keeps no raw text for failed attempts, so the cause is not known. Abandoned after one diagnostic retry, as LOCAL_AI_ROUTING.md says. Templates stay in the private folder.
- Claude's own review fixed two points: the threshold percentile (too few edges for a per-edge 99th percentile) and a units mismatch for false segments.
