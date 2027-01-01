# Centering measurement and calibration (milestone 10)

> Milestone 11 (2026-12-31): `centering.py`, `condition.py`, `print_layout.py` and `calibration.py` are unchanged since `c3ca327` (`git diff` empty), so the centering and condition benchmarks below still hold. Border geometry from centering-v2 is now one of three kinds of physical evidence in calibration-scan reconciliation (PHYSICAL_FINGERPRINTING.md): identity, the cut and borders, and the back surface. Calibration-scan datasets keep the milestone 10 rules: inventory cards are development, unseen cards validation, ambiguous cards excluded, and the front, back and repeat scans of one physical card share one group. Verified centering references were not altered. Corrections recorded in the new correction dataset can join development only, never validation (CORRECTIONS_AND_LEARNING.md).

How the scanner measures centering from the 600 DPI originals, how a person checks and corrects
it, how the measurement is benchmarked, and what it cannot do. Code: `app/services/centering.py`
(`centering-v2`), `app/services/print_layout.py`, `app/services/calibration.py`,
`app/routers/calibration.py`. Centering within a tolerance is never a predicted grade.

## 1. Algorithm (centering-v2)

One side of one card:

1. **View.** An axis-aligned crop of the original pixels with real scanner background around the
   card (`card_visual.customer_crop`), or the whole scan when that detector rejects a dark card.
   No valid DPI or no background around the card: abstain.
2. **Outer edge.** A silhouette whose background threshold follows the scanner background's own
   noise (the fi-7160 background is clipped to black, so the floor is 12 instead of the old fixed
   40, which cut into dark blue backs and dark full-art frames). Every 0.5 mm along the middle of
   each edge, the edge is placed to sub-pixel where the difference from the background reaches half
   the card's own level just inside (unbiased for dark and bright borders alike). Robust line fit
   per edge; rotation from the median edge angle; the view is rotated (bilinear) and the edges are
   fitted again. Sanity checks: 63 x 88 mm within 2.5 mm, box at least 97% filled, edges straight
   within 0.25 mm.
3. **Inner printed edge, strip method.** Each edge is cut into 24 strips over the middle 80% of
   its length. Each strip's CIELAB profile from the outer edge inward is averaged across the strip.
   - *Text screening per strip.* A mark that leaves the border colour and **comes back and stays
     back for 0.25 mm** (within 1.5 mm) is text or a symbol, and that strip is set aside. Weak marks
     under the texture noise floor are not text. The copyright line in the middle of modern bottom
     borders leaves the strips at both ends usable.
   - *Median profile of the clean strips.* The first step above the noise floor between 0.6 and
     7 mm. The noise floor comes from the strip-to-strip spread after a running median of
     neighbouring strips (smooth foil sheen and lighting do not count as texture; glitter does). A
     weaker step before it that the texture could produce means two candidate edges: abstain.
   - *Per strip refinement.* Within 0.5 mm of that edge, the edge is placed at the
     **half-departure** from the strip's own border colour: the centre of a blurred step, or the
     outer side of a thin printed rule line (where a box step detector has a plateau).
   - *Agreement.* At least 8 strips, at least 60% of the clean strips, and at least 3 in each half
     of the edge must agree (within 0.25 mm or 3 robust sigma). Width: 20% trimmed mean.
4. **Second method, line support.** The pixel colour gradient of the used strips is projected along
   the edge (a Hough search for lines parallel to the deskewed edge). The strongest line between the
   outer edge and 0.5 mm past the strip estimate must stand out (2 times the band's median gradient,
   or 30% of its strongest line). The two methods must agree within 0.10 mm or 2.5 sigma; otherwise
   the edge abstains and both values are reported.
5. **Uncertainty** (about 95%, reported on the ratio): standard error of the strips, half a pixel
   for each of the two edges, and an edge-definition term: the range of the middle 60% of strips as
   a uniform spread, which does not shrink with more strips. On the blue back the swirl's dark
   outline sits up to about 0.13 mm before the edge of its light parts, so the inner edge there is
   genuinely ambiguous; the term makes the reported uncertainty cover it.
6. **Axes.** Standard layout pairs left/right and top/bottom; e-Reader pairs left/bottom and
   top/right. An axis abstains when either edge does, when the opposite borders differ in colour
   (CIELAB distance above 22) or contrast (more than 2.5 times), or when the uncertainty exceeds
   4 points.
7. **Catalog layout** (`print_layout.py`, local cached image only, never downloaded during
   measurement). The band 0.6 to 1.4 mm inside the left, right and top edges of the catalog render
   is followed along the edge, smoothed over 4 mm (glitter and cracked-ice textures average out,
   artwork does not), detrended; its variation separates printed borders (0.3 to 11 on the
   development cards) from full art (Mewtwo ex 24). Above 20: full art, and the automatic front
   measurement abstains ("judge the frame by eye"); below 15: bordered; between: unknown (no
   effect). The catalog image never supplies a width or a ratio: renders differ from the physical
   card by up to 0.3 mm in border sums and need not be centred. It is not used for text masks
   either; per-strip screening handles text without it.

Never: assuming a card is centred, filling a missing border from the opposite one, or measuring
a full-art front automatically.

### Reported per measured axis

`ratio`, `first_pct`, `worst_pct`, `uncertainty_pts`, `widths_mm` and `widths_px` of both
borders, `method` ("strip-profile + line-support" or "manual guides"), `samples` (agreeing
strips per border), `confidence_score` (0 to 1: 70% uncertainty, 30% share of usable strips that
agree; a ranking aid, not a probability). Per border: every strip's state (`used`, `rejected`,
`text`, `no_edge`) and depth, clean and text strip counts, the line-support depth and the
difference between methods, border colour and its variation along the edge.

### Diagnostics

- In the app: the inspector draws automatic guides (cyan and yellow) and a person's guides
  (violet and orange) differently, with faint dotted automatic guides behind manual ones; the
  "Needs you" list names every unmeasured edge with its reason.
- Offline: `scripts/centering_audit.py` writes a sheet per card side with zoomed insets of every
  edge at three places, the guides, and the nearest strip's state (green used, red rejected,
  yellow text, grey no edge). Cross-scan agreement cannot catch a detector that consistently picks
  the wrong feature; these sheets are read by eye.

## 2. Versions, caching and re-measurement

Each measurement stores `version` (`centering-v2`). "Measure unmeasured or outdated" in the
Grading tab (`POST /api/grading/measure-all`) queues cards with no measurement and cards measured
by an older version; `force=true` queues all. Grading jobs run one at a time at low priority, so
they never compete with scanner ingestion. A person's saved guides refer to the image geometry
(crop and rotation) of the measurement they were placed on; when a card is re-measured they are
moved into the new geometry through the original scan's pixels (`carry_manual`) and the ratios
recomputed, so nothing a person placed is lost.

## 3. Calibration workflow

1. Open a card in the centering inspector (`C` in Review or Grading, `N` in Grading for the next
   card that needs a person). The front and back come from the 600 DPI originals.
2. `N` in the inspector jumps to the next edge that was not measured, zoomed to 8x with its inner
   guide selected. Place guides with `1`/`2`, `[`/`]` and arrow keys (Shift 10 px, Alt 0.1 px);
   loupe `L`, image modes `M`, edge and corner review `R`.
3. `V` verifies the active side as a reference: choose why (automatic correct, abstained, text or
   symbol, artwork edge, decorative line, texture, outer edge, dark border, full art, damage,
   other), optional note, Enter. Without manual guides only "automatic correct" is accepted.
4. References live in their own table (`centering_references`): card, side, scan SHA-256, the
   guides with the geometry they refer to, the ratios, reason, note, the automatic result at the
   time, and a split. Reprocessing, re-measurement, restarts and upgrades do not touch them.
5. **Splits are per physical card.** Every reference belongs to a group: the catalog product by
   default (front, back and every rescan of an identified card; different copies of one product
   also share a group, which only makes the split coarser), else the inventory record (front and
   back of an unidentified card). When identity is uncertain, name the group while verifying
   ("same physical card as") or with `PUT /api/calibration/group` (card ids, group name). A group
   always has one split: 30% of groups go to `validation`, chosen once from a hash of the group
   key; a person moving one side moves the whole group; cards regrouped or imported into a group
   take its split, and a group found in both splits goes to development (part of it may already
   have been used for tuning), recorded in each moved reference (`split_changed`). References made
   before groups existed are grouped the same way at startup. Tune only against development
   references; validation references are for reporting.
6. **Calibration tab** (`g c`): every reference with the stored automatic result, error and whether
   it is inside the stated uncertainty (plus 0.5 points for guide placement), summaries per split,
   **Re-run current detector** (fresh measurements on every reference scan; card data unchanged),
   **Export** (private JSON: identities and measurements, no images) and **Import** (matched to scans
   by SHA-256, so an export moves between databases; unmatched references are reported).
7. Offline: `scripts/centering_bench.py report RUN --refs EXPORT.json` gives the same error
   statistics for a benchmark run.

## 4. Benchmark methodology

- **Sets** (`centering_bench.py make-set`): card lists built from a scanner database opened
  read-only or from the physical truth file, with scan hashes and catalog images, labelled
  `development` or `validation`. Stored in `~/pcs-private/m10-centering/sets/` (private).
- **Development:** the two 22-card batches of milestone 8 (`batch-20261229-141349` and its rescan
  `-165012`), already looked at in milestone 9. All tuning used only these.
- **Validation (held out):** batches `113415` (10 cards), `135613` (5), `112351` (1) and `104234`
  (2, hardware-cropped JPEGs with no visible card edge: ineligible). Built at the start and not
  measured until tuning was finished; not tuned on afterwards.
- **Runs** record algorithm version, commit (with a dirty flag), per-side timing and peak memory.
  The baseline was run from a `git worktree` of `5b17d4b` on the same sets.
- **Synthetic** (`centering_synth.py`): 150 random cards per seed (five border styles, off-centre up
  to 30/70, rotation up to 2.5 degrees, light falloff up to 30%, blur and noise) plus text and
  full-art sets, measured with both versions on identical cards.
- **Accuracy against truth** exists only for synthetic cards. Real scans have cross-scan agreement
  (precision) and visual audit; error against independent human references needs the owner's
  verified references (section 6).

## 5. Results (2026-12-31)

| Set | v1 | v2 |
|---|---|---|
| Development 141349 | 57/88 | 66/88 |
| Development 165012 (rescan) | 45/88 | 68/88 |
| Validation (113415, 135613, 112351; eligible) | 51/64 | 56/64 |
| Validation 104234 (no visible edge) | 0/8 | 0/8 |

Per axis, development (both scans, 44 card sides each):

| Axis | v1 | v2 |
|---|---|---|
| Front left/right | 25/44 | 31/44 |
| Front top/bottom | 5/44 | 18/44 |
| Back left/right | 34/44 | 41/44 |
| Back top/bottom | 38/44 | 44/44 |

Per axis, validation (16 eligible card sides each): front left/right 15 to 13, front top/bottom
5 to 11, back left/right 15 to 16, back top/bottom 16 to 16.

- Excluding the full-art Mewtwo ex front (no printed border; 4 axes over two scans), development
  coverage is 134/172 (78%); validation 56/64 (88%).
- **Cross-scan** (development, same 22 cards): 65 axes measured on both scans, 65/65 agree within
  combined uncertainty; mean difference 0.13, p95 0.34, max 1.16 points (v1: 44/44, mean 0.23,
  max 0.95). Nidoran F, scanned in two validation batches, reads 56/44 front top/bottom on both.
- **Synthetic** (3 seeds, 900 axes): v1 853 measured, mean error 0.29, p95 0.66 to 0.68, max 0.93;
  v2 856 measured, mean 0.07, p95 0.13 to 0.16, max 2.08 (that card's stated uncertainty covered
  it). No measured axis outside its stated uncertainty in either version. Full art abstains 30/30.
  Text across the whole bottom border abstains on 36 of 60 axes in v2 (51 in v1); the measured
  ones are within uncertainty. The milestone 9 figure (864/900) came from a different generator.
- **Visual audit** on zoomed sheets: the newly measured fronts of the first development scan
  (positions 1, 3, 4, 5, 7, 8, 13, 21), rescan sheets for positions 16, 18 and 19 (front and back),
  and all 7 axes newly measured on validation. No guide on a wrong feature was found; residual
  offsets were a pixel or two, inside the stated uncertainty. Two validation front axes that v1
  measured now abstain (Solgaleo: strips disagree; Delcatty: methods disagree).
- **Blue back left/right:** 21 back measurements (11 development, 10 validation) moved by 0.55 to
  1.73 points from v1. Both versions'
  population means are about 50 (development backs 49.97 v1, 50.14 v2), so neither shows a bias;
  the move is the edge-definition ambiguity above, now inside the stated uncertainty. Human
  references decide which feature graders use.
- **Time** (one process, Sol): 0.34 s per side median, p95 0.38 s, plus 0.03 s to read the PNG;
  about 0.7 s per card (v1 0.5 s). Peak memory per process about 600 MB (113 MB after imports).
  With 8 processes the 22-card batch takes 3.4 s.

## 6. Limitations and what the owner can provide

- **Modern fronts still abstain often on top and bottom** (18/44 measured on development). Remaining
  causes: the bottom inner edge on silver SV cards is a weak step from grey silver to a dark band;
  energy cards' "Basic Energy" banner at the top gives two candidate edges; copyright text in some
  strips leaves too few clean ones.
- **Black borders on the black background** (Arceus V full art) have no visible outer edge.
- **Hardware-cropped scans** (no background) cannot be measured.
- **The blue back's inner edge is ambiguous** by about 0.13 mm; the reported uncertainty is about
  1 point there.
- **No error figure against human references yet.** Accuracy targets (mean below 0.5, p95 below 1.5
  points) can only be checked after references exist.

**Physical cards needed for validation** (scan each twice on different days with the normal 600 DPI
overscan workflow, never with hardware crop):

1. 30 modern Scarlet & Violet or Mega Evolution fronts with yellow or silver borders (copyright line
   in the bottom border), including 10 regular silver-border cards.
2. 10 cards with textured or glitter borders (30th Celebration Pikachu promos, McDonald's promos).
3. 10 vintage or WOTC-era yellow-border cards.
4. 10 full-art or dark-bordered cards (to confirm abstention, and to place guides by hand).
5. 5 e-Reader cards, if available.
6. 20 more backs of any card (the back design is shared).

Then verify at least 60 sides in the Calibration tab (about 1 minute each with `N` and `V`),
export the references privately, and the next milestone reports error against them, split by
development and validation.
