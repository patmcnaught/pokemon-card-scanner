# CardCondition: deterministic edge condition measurement (design v0.1, future milestone)

Status: design only, parked for a later milestone. This is the edge-condition part of CARDEDGE_DESIGN.md v0.1 (commit `37fa58c`), moved here when CardEdge v0.2 became the border detection model track. Nothing is built. It depends on the shared card geometry in CARDEDGE_DESIGN.md section 6.

## 1. Problem

Today `app/services/condition.py` (`measure_side`, condition-v3) does this for each edge:

- **Whitening:** the share of "white" pixels (bright, colourless) in a rim band 0.8 mm wide, inside an **axis-aligned bounding box** of the card silhouette. One number per edge. No position along the edge, no length in mm.
- **Nicks:** the silhouette position per scan line from integer `argmax`, a straight line fitted to it, and the share of scan lines more than max(2 px, 0.4 mm) inside the line. Whole-pixel resolution, no depth or length.
- **Its own centering:** a first colour change above a fixed threshold (45) along 7 lines, top and bottom skipped on fronts. This duplicates centering-v2 with a cruder method, and the two can disagree in the UI.
- **Known limits (measured in M10):** repeat-scan difference of edge whitening has p95 0.016 and max 0.028, about equal to the minor threshold 0.015, so one scan cannot separate "minor" from noise. Whitening is "not assessable" on white, silver and grey borders, which covers most modern fronts. Thresholds are not calibrated against cards of known condition.

## 2. Goals and non-goals

Goals: per-edge defect segments in millimetres with uncertainty; thresholds from measured repeat-scan noise, then from human references; condition shows centering-v2 (or the CardEdge model, once promoted) instead of its own centering; honest abstention with a reason.

Non-goals: surface scratches, dents, soft creases and gloss (a flatbed with one fixed light cannot show them); predicting a grade; corners (kept on condition-v3 until edges are validated).

## 3. Edge profile measurement

For each edge, in the rotated view from the shared geometry, along the middle part between the corner regions (6 mm from each corner, matching `CORNER_BOX_MM`):

1. **Samples.** Every 0.25 mm along the edge, a profile from 0.5 mm outside the fitted line to 2.0 mm inside, in CIELAB, averaged over 0.25 mm along the edge.
2. **Missing material (nick or chip).** Deviation d(s) = sub-pixel edge sample position minus the fitted line, in mm, positive inward. The line is re-fitted with samples deeper than 3 robust sigma excluded, so one large chip does not tilt it. A segment is a run of consecutive samples with d above `NICK_MIN_MM`; report start, length and maximum depth.
3. **Whitening.** The printed border colour is the median CIELAB colour of the band 1.2 to 2.0 mm inside the edge over the whole edge. For each sample, whitening depth is how far in from the edge the colour stays closer to paper white than to the border colour (threshold: halfway in CIELAB between the two). A segment is a run with depth above `WHITE_MIN_MM`.
4. **Assessability.** Whitening is measurable only when the border colour is at least `WHITE_CONTRAST_MIN` CIELAB units from paper white. On silver and white borders it is "not assessable: border too close to white", and the back (blue) carries the edge evidence for that side of the card. Missing material is measurable on any border with enough contrast against the background (`MIN_EDGE_CONTRAST`).
5. **Scanner artefacts.** Streak columns (existing `_streak_columns`) are excluded, and the excluded length is reported.

Output per edge: segments (kind, start_mm, length_mm, depth_mm, depth_uncertainty_mm), total affected length, assessable flags with reasons, excluded length, and the profile summary for the inspector overlay.

## 4. Uncertainty and thresholds

- Per-sample edge position uncertainty from local contrast and image noise.
- Repeat noise from the 22 development cards scanned twice (M8 batches `141349` and `165012`), aligned by the fitted geometry. 22 cards give 176 edges (front and back, 4 edges each), too few for a stable per-edge 99th percentile, so the percentile uses per-sample differences (about 250 per edge) with the per-edge maximum reported beside it.
- `NICK_MIN_MM` and `WHITE_MIN_MM` above repeat noise on clean-looking edges; provisional until references exist. Condition's grade thresholds are re-expressed in millimetres, keeping the current suggestion rules.

## 5. Synthetic truth, references and evaluation

- Synthetic edge damage of known geometry (whitening runs 0.5 to 10 mm long and 0.1 to 0.6 mm deep, chips 0.1 to 1 mm deep, rough edges) on the CardEdge generator's border styles. Metrics: segment recall and precision (extents overlap at least 50%), depth and length error (MAE, p95, max), false segments per 1000 mm of clean edge. Target: depth p95 under 0.1 mm for segments at least 0.2 mm deep; under 1 false segment per 1000 mm.
- Repeat scans: no edge flips between clean and defect across two scans unless within the stated uncertainty of the threshold.
- `edge_references` table, same pattern and the same physical-card groups and split as `centering_references`; inspector edge review mode (`R`) to confirm, delete or draw segments.
- Accuracy against cards of known condition waits for the scanner and the CONDITION_ASSESSMENT.md calibration plan.

## 6. Review record

- Qwen4 critique of v0.1 failed on structure (see CARDEDGE_DESIGN.md review record). Claude's own review fixed the threshold percentile and a units mismatch.
