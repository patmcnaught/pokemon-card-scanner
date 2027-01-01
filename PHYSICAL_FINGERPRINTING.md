# Physical-card fingerprinting and reconciliation (milestone 11)

How a calibration scan is matched to an existing physical card (an inventory record or an earlier calibration scan), or classified as unseen, without ever merging or changing inventory. Code: `app/services/calscan.py` (`reconcile_items`, `score_pair`) and `app/services/fingerprint.py`. Version `calscan-v2`.

## Evidence

| Evidence | What it tells apart | Source |
|---|---|---|
| Identity: same product, same set and number, or the same artwork (SIFT inliers, 25 or more) | Which catalog card | Recognizer; SIFT on the normalized front |
| Cut and borders: printed border widths on up to 8 edges (front and back), card size, both 180 degree orientations | Which physical copy (miscut is copy-specific) | centering-v2 measurements |
| Back surface: fine detail of the card back after alignment | Which physical copy, for any product, including full arts | `fingerprint.py` |
| Feed position | Nothing on its own; breaks ties only | Batch order |

### Back surface (new)

Every card back carries the same printed design, so any two backs can be aligned: SIFT homography, then a phase-correlation shift per tile (4 x 6 tiles, 8% border left out), then the median correlation of the high-pass detail (image minus a 1 px Gaussian blur, at 2000 px card height).

Measured on the 22 real cards scanned twice on 2026-12-29 (batches 141349 and 165012):

| Pairs | Score |
|---|---|
| Same card, two real scans (22) | 0.621 to 0.795, median 0.765 |
| Different cards (all 462 cross pairs) | at most 0.547 |
| Own rescan ranked first among all 22 backs | 22 of 22 (smallest margin 0.177) |

Blur and noise raise every pair's score a little, because the shared design shows through. On augmented copies of the real scans (rotation, shift, exposure, blur up to 1 px, noise, crop), 4 of 330 different-card pairs reached 0.60. So a surface "match" needs both:
- a score of 0.60 or more, and
- a margin of 0.14 or more over the same scan compared with up to 5 other cards' backs (the cohort). Augmented real rescans kept a margin of 0.152 or more; different cards reached at most 0.136.

The cohort gap is thin (0.016). That is why the surface only ever supports a match and never decides one alone.

Tried and rejected: the same measure on fronts. Three Mega Gardevoir ex copies scored 0.695 to 0.741 against each other, while same-card fronts ranged from 0.704. Identical print and foil dominate, so fronts do not separate copies of one product.

## Rules

1. A candidate needs identity evidence (same product, or set and number, or 25 or more SIFT inliers). An unidentified scan is compared by artwork with every candidate: identification can fail on one scan and succeed on the next, and the perceptual-hash prefilter used before was too fragile.
2. A different cut (borders or card size clearly differ) rejects a candidate: another physical copy.
3. A clearly different back surface never rejects a candidate (a blurred rescan can score low), but it stops an automatic match.
4. Global one-to-one assignment (Hungarian, with an explicit unmatched option for every scan) over identity, borders and surface scores.
5. **Existing** (automatic) only with identity plus independent physical evidence: borders agree on 5 or more edges, or on 4 edges with a matching back surface. There must be no rival (another record with positive physical evidence of its own) and no twin (another scan in the same run fitting the same record).
6. **Feed position is never proof.** After a first assignment, candidates whose earlier position fits the order of the independently supported matches around them get a 0.5 bonus: forward or reversed stacks, with cards missing or added in between. Then assignment runs again. The bonus can change which candidate is proposed, never the class. Rows say "feed order consistent (supporting only)".
7. Everything else is **possible** (with the proposed record and the competing ones), **unseen** (no candidate, or only rejected copies), or **unresolved** (not identified and no image match). A person decides; inventory is never merged or changed.
8. Each row reports the competing matches, the score margin over the next physical card, the border comparison, the surface score and cohort margin, and whether feed order was consistent.

Handled: missing and added cards, incorrect feed order, reversed stacks, double feeds (the sheet is quarantined), several copies of one product, near-identical copies, exposure differences, 180 degree rotation.

## Offline rehearsal of the 63-card test (`scripts/calscan_sim.py`)

**Stack composition:**
- **Existing (22):** the real inventory records (batch 165012). Their stack observations are augmented copies of the other real scan of the same card (batch 141349), so inventory comparisons are genuine rescans.
- **Real unseen (10):** batch 113415.
- **Synthetic unseen (31):** drawn from catalog images with random miscuts, including 6 further copies of inventory products and 2 products present twice. Four synthetic inserts can be added in repeat scans.

**Processing:** each observation went through the real recognizer (fast mode), centering-v2 and the real reconciliation.

**Scenarios (100 trials, seed 1):**
- feed order: same order 58, reversed stack 14, partly reordered 28;
- 0 to 3 cards missing and 0 to 2 added in the repeat scan;
- a double feed in 20% of first passes.

| Result (100 trials) | First pass vs 22 inventory records | Repeat scan vs inventory and first pass |
|---|---|---|
| Existing cards matched correctly | 2,158 of 2,189 (98.6%) | 4,708 of 6,119 (76.9%) |
| False existing matches (wrong card or wrong copy) | 0 | 0 |
| Missed existing, proposed correctly as "possible" | 31 | 1,411 |
| Missed existing, classified unseen or unresolved | 0 | 0 |
| Unseen cards classified unseen | 3,078 of 4,090 (75.3%; 978 unresolved, 34 possible) | 48 of 95 inserts |
| Validation leakage (inventory card in validation, unseen card in development, one physical card in both splits) | 0 | 0 |
| Time per trial (both runs, about 126 scans; cached features) | mean 13.2 s, max 92 s (first trial, cold caches) | |

Without the back surface (same 100 trials, `--no-surface`):
- **First pass:** 1,793 of 2,189 (81.9%), against 98.6% with it, on genuine physical rescans.
- **Repeat scan:** 4,803 of 6,119, against 4,708 with it. The synthetic backs lose their detail under augmentation, so the surface stops a few more automatic matches there (they become "possible").
- **False matches:** 0 with and without.

Before the fixes in this milestone (first v2 rules, surface rejection on, phash prefilter), the repeat scan classified 606 cards seen in the first pass as unseen. That would have created duplicate validation groups.

**Synthetic vs physical evidence:**
- Only the 22 existing cards' inventory comparisons are independent physical evidence (two real scans of each card).
- Repeat-scan observations are augmentations of the same underlying scan.
- Synthetic cards' backs carry synthetic detail, and their borders come from upscaled 400 px catalog images, so many synthetic cards end as "possible" (no usable surface or border evidence). That is the main reason the repeat-scan rate is lower.
- The numbers show the rules fail safe. They do not measure real repeat-scan accuracy: the 63-card physical test will.

The count of 22 is never used: nothing assumes how many cards should match.

## Limits and what was not done

- Surface evidence is measured on one scanner on one day. A different scanner, a very different exposure, or sleeves would need a new measurement before the surface rule is trusted.
- Corner geometry and print skew were not added. Corners come from one die, so they carry little copy information, and there is no measurement showing they help. Skew would need per-strip border profiles, which the stored measurements do not keep.
- Full-art cards depend on the back (4 borders plus surface), or go to "possible".
