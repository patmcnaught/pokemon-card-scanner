# CardEdge human annotation plan (milestone 12.1: design only)

Nothing here is implemented, and nobody is asked to annotate during milestone 12.1. This is the plan for collecting human-reviewed border references once the fi-7160 is repaired. Card counts are planning estimates, not promises of accuracy.

## 1. Why references are needed

- **Physical accuracy is unverified.** Every CardEdge accuracy number so far is synthetic. Real-scan results show coverage and repeatability only. Agreement with centering-v2 is not truth.
- **Calibration under shift.** The stated uncertainty is fitted on synthetic validation. Under the synthetic-to-real shift it needs real errors to be checked or recalibrated (conformal calibration needs labelled real data; CARDEDGE_RESEARCH.md section 2.7).
- **Convention questions that only people can settle:**
  - which edge graders use on the blue back (the soft inner ramp);
  - the -0.5 point top/bottom offset between CardEdge and centering-v2 on real backs;
  - the 20 to 40 µm linear-light blur question on high-contrast edges (CARDEDGE_EXPERIMENT_2.md section 6.1).
- **Later, training data.** A modest real set, mixed with synthetic data, can correct appearance gaps the generator misses.

## 2. What to record per card side

| Item | Detail |
|---|---|
| Outer (cut) edge, 4 lines | each as **three points** at about 10%, 50% and 90% of the edge, sub-pixel on the 600 DPI original. Three points give the line and show a curved or damaged edge |
| Inner (printed) edge, 4 lines | three points each, independently of the outer line. Print tilt and local centering come from these |
| Per edge flags | confident / about 1 px / ambiguous; hidden stretches (text, art crossing, wear); "which feature" when two candidates exist (border versus banner, frame band, decorative line) |
| Side flags | borderless (full art), miscut, damage at the edge, scan problem; "no printed border" is a valid answer |
| Context | scan SHA-256, card identity and physical group, annotator, tool and schema version, time taken |

Points are stored in original-scan pixels, not in the deskewed view, so references survive detector changes.

## 3. Tool: extend the existing centering inspector (future milestone)

The inspector already has 8x zoom, a loupe, image modes, keyboard guide nudges of 0.1 px, a verification flow (`V`) and a reference table split by physical-card group (CENTERING_CALIBRATION.md section 3). What it lacks for CardEdge:

- **Lines instead of single guides.** Today each side has one axis-aligned guide in the deskewed view, which cannot record print tilt. Add three handles per edge with a fitted line drawn through them.
- **Blind mode by default.** Automatic guides stay hidden until the side is saved, then both engines' lines appear for comparison. Anchoring on a suggestion is the main bias risk. A "start from the automatic lines" mode stays available for fast correction work, and those references are marked as assisted.
- **Edge-normal profile view.** A small plot of the intensity profile across the edge at the selected handle, with the half-departure point marked. It helps place soft edges consistently (the blue back) without imposing a convention.
- **Uncertainty and reasons** per edge, as in section 2.

Precision: a careful person places a guide to about 0.5 to 1 px at 8 to 16x zoom (0.02 to 0.04 mm). Three points per line and the fit reduce the line error. The remaining human error must be measured (section 4) and subtracted from model error budgets.

## 4. Measuring human variability

- **Repeat 15 to 20% of the sides** on a different day, in blind mode, in random order. This gives intra-annotator line error and ratio error.
- **A second person on 10% of the sides**, if one is available. This gives inter-annotator error.
- **Report per edge type:** outer versus inner, front versus back, silver versus yellow versus textured.
- **If human repeatability is worse than about 0.05 mm per line**, the reference precision cannot support the p95 target of 1.5 points on thin borders. Reference precision must then be improved (more points per edge, better profile view) before any accuracy claim is made.

## 5. Identity, grouping and versioning

- **Groups:** the physical-card grouping the calibration tab uses: the front, back and every rescan of one physical card share a group. Uncertain identities are grouped by hand ("same physical card as").
- **Split:** chosen once per group from a hash of the group key, **before** annotation, as today: 30% evaluation, 70% development. The 41 unseen calibration cards are evaluation only and never tuning data. Development references may train or tune. Evaluation references never do.
- **Versions:** references are exported as immutable snapshots (`refs-v1.json`, `refs-v2.json`, ...), each with a manifest (count, schema version, tool version, SHA-256 of every scan, split per group, annotators). An experiment records the snapshot hash it used. A correction creates a new snapshot and never edits an old one.
- **Privacy:** snapshots live in `~/pcs-private/`. They hold no images, only coordinates and identities.

## 6. Scalable collection during normal review

When a person corrects guides during ordinary grading, the correction is stored as a *candidate* reference (assisted, not blind). A person promotes it to a reference with `V`. Corrections join development only (CORRECTIONS_AND_LEARNING.md). This grows the development set at no extra scanning cost, but assisted references are biased towards the suggestion. Keep blind references as the evaluation backbone.

## 7. How many cards (planning estimates)

Assumptions: the improved tool takes 1.5 to 3 minutes per side (8 lines of 3 points, flags). Each card is scanned twice on different days. Backs share one design, so fewer unique backs are needed.

| Cards annotated (both sides) | Time (estimate) | What it supports | What it does not |
|---|---|---|---|
| **25** | 1.5 to 2.5 h | First real error figures with wide intervals: mean error and gross failures per engine; systematic offsets above about 0.1 mm; the blue-back and top/bottom convention questions; human repeatability on 5 cards | per-family accuracy; training |
| **50** | 3 to 5 h | Per major family (silver, yellow, textured, backs) coverage within about ±10 points and bias within about ±0.02 mm; a first real check of the stated 95% intervals (about 100 sides, so ±4 points on the inside share) | rare families (gold, dark, energy); fine-tuning |
| **100** | 6 to 10 h | Mixed real and synthetic fine-tuning becomes plausible (about 800 labelled edges, 70 development cards). Conformal recalibration of intervals. Paired engine comparisons resolving about 0.1 point mean differences | robust long-tail evaluation |
| **250** | 15 to 25 h | A real evaluation split of about 75 cards with tight intervals; per-family evaluation including vintage, energy, gold and dark; training the visibility and abstention behaviour on real ambiguities | full coverage of special sets |
| **500** | 30 to 50 h (spread over normal review) | Real-data-dominant training, long-tail sets (promos, e-Reader, misprints), drift monitoring across scanner servicing, per-family conformal intervals | guarantees outside the collection |

Suggested first batch (25 cards, stratified): 8 modern silver or yellow fronts with copyright text, 5 textured or holo borders, 3 vintage yellow, 3 energy cards (banner), 3 dark or full art (abstention), 3 with visible print tilt or miscut. Use their backs for the back references.

## 8. Order of work after the scanner repair

1. Scan the 63-card calibration set (22 inventory plus 41 unseen) twice, as CENTERING_CALIBRATION.md section 7 describes.
2. Annotate 25 development cards in blind mode, with 5 repeated. Measure human variability.
3. Annotate the 41 unseen cards in blind mode: the independent evaluation of centering-v2, CardEdge and the hybrid.
4. Decide from those numbers whether fine-tuning on real data is worth it (section 7, 100 cards).

## 9. Priorities from the Experiment 2 results (added after the final evaluation)

These development-card axes answer the open questions fastest. Annotate them blind: the annotator sees no engine lines.
1. **The consistent 1 to 2 point differences between F1 and centering-v2** (both scans agree within 0.6 points per engine): Mew, Wooloo, Fuecoco ex and Mew ex back top/bottom; Pikachu front top/bottom. They decide which engine's edge convention is right.
2. **Frame-band and full-art conventions:** Mewtwo ex 157/128 (30th Celebration full art, where every v2 model measures a frame about 2.3 mm wide), and the sel2-style case of a border followed by a band of nearly the same colour. A grader's rule is needed before any engine can be scored on them.
3. **Dark textured borders near the miscut limit:** Mega Gardevoir ex, Lucario and Decidueye front right edges (F4 was confidently wrong on one; F1 abstains through the miscut rule).
4. **The seed-disagreement axes:** Lucario front top/bottom, Marnie's Grimmsnarl front top/bottom.

These are development cards, so annotating them settles conventions and the visible disagreements. It is not an independent evaluation: that remains the 41 reserved cards (section 8, step 3).

