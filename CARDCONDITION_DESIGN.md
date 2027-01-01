# CardCondition: deterministic edge condition measurement (design v0.2, future milestone)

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

## 7. Edge and corner metrology (v0.2 addendum)

All measurements are taken in the rotated view from the shared geometry (CARDEDGE_DESIGN.md section 6), in millimetres, with the physical cut card as the reference.

**Ideal contour.** The four fitted outer edge lines, joined at each corner by a circular arc tangent to both lines. The arc radius is fitted per corner (nominal 3.2 mm) from the silhouette, excluding points that deviate more than 3 robust sigma. The fitted radius is itself reported: a worn corner has a larger radius. The deviation profile d(s) is the signed distance from the ideal contour to the sub-pixel silhouette along the whole perimeter, sampled every 0.05 mm, positive inward.

| Quantity | Definition | Unit |
|---|---|---|
| Missing material area | the area between the ideal contour and the silhouette where the silhouette is inside, over each connected run | mm² |
| Protruding fibre area | the same, where the silhouette is outside the ideal contour (fibres, burrs, lifted layers); thin bright strands on the dark background are kept by a lower silhouette threshold in a 0.5 mm band outside the contour | mm² |
| Corner geometry | fitted radius, arc residual RMS, missing and protruding area within the corner region (6 mm box) | mm, mm² |
| Contour deviation | RMS and maximum of d(s) per edge, with the local line excluded (straightness, waviness) | mm |
| Localized whitening | runs where the colour just inside the edge is closer to paper white than to the border colour (section 3), with depth | mm |
| Each defect | kind, side, edge or corner, start position along the perimeter from the top-left corner clockwise, length, maximum depth, area, uncertainty | mm, mm² |

**Resolution limits (fi-7160, 600 DPI).**
- One pixel is 42 µm. The sheet feed can blur along the feed direction more than across it. The resolution (MTF) is measured per direction from the card's own slightly slanted outer edges, using the slanted-edge method, on the M8 scans. No target is needed.
- **Working assumptions until measured:** a defect must be at least 2 px deep (about 0.08 mm) and 3 px long (about 0.13 mm) to be reported. The smallest reportable area is about 0.01 mm². Fibres thinner than about 1 px (42 µm) are not reliably visible.
- Uncertainty of depth and area comes from repeat-scan differences on the M8 pairs (section 4), per defect size band.
- Anything below these limits is reported as "below scanner resolution", never as "absent".

## 8. Synthetic truth for metrology

The CardEdge generator adds defects of known geometry: semicircular and triangular chips; fibre tufts (thin strands 20 to 80 µm wide, up to 0.5 mm long); corner wear (the radius increased by 0.2 to 1.5 mm, or a flattened tip); and whitening runs. Each defect is stored with its exact area, depth and position. Metrics: area and depth error (MAE, p95, max) per size band, detection recall and precision per kind, and false defects per 1000 mm of clean perimeter.

## 9. Physical fingerprinting from edge contours

**Question:** is the deviation profile d(s) and the corner geometry repeatable enough to support the existing reconciliation engine? Today that engine uses border widths on 5 or more edges, the back surface and artwork (PHYSICAL_FINGERPRINTING.md).

- **Signature:** per edge, d(s) with the fitted line removed and band-limited to features of 0.2 to 5 mm (shorter is scanner noise, longer is feed geometry). Plus the four corner radii and arc residuals.
- **Comparison:** normalized cross-correlation of d(s) between two scans, searching over a small shift along the edge and over edge order, since a card can be fed rotated 180 degrees or flipped.
- **Study on existing data (no scanner needed):** M8 has 22 cards scanned twice. Same-card pairs (22) against different-card pairs (462), giving ROC, equal error rate and the score margin.
- **Hard negatives missing:** copies of the **same product** may share the die-cut shape. Such a signature would separate products, not copies. Until several copies of one product are scanned, the signal may only *support* a match that already has identity evidence. It never creates one.
- **Rule:** edge contour agreement becomes one more independent physical evidence type, in the same way border agreement counts. **It is never sole proof**, and it never overrides a rival with positive evidence. The existing rules in PHYSICAL_FINGERPRINTING.md are unchanged.

## 10. Per-card inspection report (original design)

An inspection page per card, built from our own measurements. It borrows no layout, terms or branding from any grading company.

- **Views:** front and back side by side. Every measured finding is a numbered marker on the image. Clicking a marker opens the existing loupe at that location (the inspector already supports zoom and edge review). A list under each side carries the same numbers.
- **Categories per side:**
  - centering (average and worst supported local ratio, print tilt, uncertainty, method: v2 or CardEdge);
  - corners (4);
  - edges (4);
  - dimensions (measured card size against 63 x 88 mm);
  - surface.
- **Per finding:** value with unit and uncertainty, severity (none, minor, moderate, heavy, from our thresholds), confidence, and one assessability state:
  - *measured, no defect above the limit*: assessable, measured, and below the threshold by more than its uncertainty;
  - *measured, defect*;
  - *borderline*: within uncertainty of a threshold;
  - *not assessable*, with a reason (silver border hides whitening, hardware-cropped scan, black border on the black background);
  - *not observable with this equipment*: surface scratches, dents and soft creases on a flatbed scan. This is stated explicitly, so "no defect found" never appears where the scanner cannot see.
- **Primary limitations:** the top three findings that limit centering-profile eligibility or the condition suggestion, each with its number and the value against the limit (for example "back top/bottom worst 53.4/46.6 against the 52/48 limit").
- **Wording:** measurements and suggestions only, never a predicted or official grade.
- **Data:** one versioned JSON document per card (schema version, method versions, findings with image coordinates in the scan's pixel frame). The page renders from it. Export is private.
- **Timing:** the centering part can render v2 results now. The rest needs sections 3 to 8.
