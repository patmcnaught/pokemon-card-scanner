# CardEdge synthetic dataset (milestone 12)

Generator `training/cardedge/synth.py`, version `cardedge-synth-1`. Every image is procedural: no catalog art, scans, third-party images, measurements or pretrained weights. Images are never stored in bulk. Each side is regenerated deterministically from `(split, index, overrides)`, and the manifests record every choice.

## Frames and truth

- **Card frame:** millimetres, origin at the nominal top-left corner of the cut, x right, y down.
- **Scan frame:** pixels of the rendered 600 DPI page, pixel-edge convention (pixel k covers [k, k+1)). The map is `P = A p + t` with `A = ppm x R(scanner rotation)`, a similarity, so true lines map exactly.
- **Strip frame** (`app/services/cardedge/strips.py`): 0.08 mm per pixel. 128 rows of depth start 1.0 mm outside the outer edge (v = 12.5), and 1120 columns run along the edge, starting 0.8 mm before its start corner (u = 10). The map from a strip to the scan is affine.
- **Truth** is recorded before rasterisation: eight lines (point and direction) in card millimetres, transformed exactly into scan and strip coordinates.
- **Edge drawing:** every pixel's coverage of the cut shape and of the printed frame comes from its signed distance to the true lines (a one-pixel box filter; rounded corners use the corner circle). So the 50% level of a rendered edge lies on the true line. Measured rasterisation error is under 0.01 mm (test `test_rendered_edges_lie_on_the_truth_lines`).
- **Blue back:** the inner edge is a soft ramp of 2 to 5 px whose 50% point is the truth. This is centering-v2's inner-edge convention (decision 3). Which edge graders use is unverified, so the convention is a documented ambiguity (about 0.13 mm on real backs).

## Geometry model

| Quantity | Distribution |
|---|---|
| Card size | 62.85 to 63.15 x 87.85 to 88.15 mm |
| Corner radius | 2.9 to 3.5 mm |
| Cut skew (each outer edge about its midpoint) | normal, sd 0.02 degrees, clipped at 3 sd (miscuts: sd 0.25) |
| Border total per axis | 3.6 to 9.0 mm (vintage 5.5 to 10.5; backs 4.5 to 8.5); 10% thin 2.0 to 3.6; 8% thick 9.0 to 11.0 |
| First border share | 0.30 to 0.70 (10% of sides: 0.20 to 0.80) |
| Print tilt (printed frame about its centre) | uniform within 0.5 degrees either way (10% of sides: within 1.0) |
| Extra skew per inner edge | uniform within 0.1 degrees either way, so opposite inner edges need not be parallel |
| Inner corner radius | 0 to 1.5 mm |
| Scanner rotation | uniform within 2.5 degrees either way, independent of print tilt |
| Background margin | 3.5 to 8 mm, level 0 to 14 (the clipped black fi-7160 background) |

## Validity of synthetic geometry (brief section 7A)

Each edge is classified from its width along the whole edge (corner to corner, 45 samples):

| State | Rule | Handling |
|---|---|---|
| valid | width at least 0.30 mm everywhere and at most 8.6 mm | truth assigned, axis expected to be measured |
| clipped | width below 0.30 mm somewhere (the printed border runs into the cut) | only on intended miscuts; columns narrower than 0.15 mm are labelled "absent (clipped)"; the axis is expected to abstain |
| absent | no printed border (full art, borderless) | every column "absent"; both axes expected to abstain |
| occluded | text or art within 0.3 mm of the printed edge at a column | truth kept, column labelled occluded (no position loss, visibility 0) |
| invalid | inner edge deeper than 8.6 mm (beyond the 10.24 mm strip with context) | never rendered: the geometry is redrawn and the rejection counted by reason |

`resolve()` redraws border totals, shares, tilt and skews until a side matches its intent: a normal side needs every edge valid, a miscut needs a clipped edge on its axis and valid edges on the other. Rejections are stored in the spec (`rejected`) and summed in the manifests. For example, the test set had 5 "printed border crosses the cut" and 2 "inner edge outside the strip window" redraws, and the tilt stress set had 18. Nothing is silently assigned: a side that fails 50 redraws raises an error.

Negative examples, where the correct outcome is abstention: full art (5% of the stream), miscuts (3%), the card clipped by the image edge (1%; the geometry must abstain), and text across the whole bottom border (stress set only).

## Families and features

| Family | Training share | Rendering |
|---|---|---|
| modern_silver | 26% | metallic silver with sheen and noise, a dark band of 0.2 to 1.2 mm inside the printed edge (the weak step), optional dark rule line |
| modern_yellow | 13% | yellow border, coloured type band of 0.5 to 2.5 mm |
| vintage_yellow | 9% | wider yellow borders |
| energy | 9% | a light "BASIC ..." banner 0.3 to 2.5 mm inside the top printed edge (the second candidate edge) |
| textured | 8% | glitter cells, sparkle, holo rainbow in the border |
| back | 15% | blue border with mottling, a swirl design, a soft inner edge |
| white_border | 5% | near-white border |
| gold_metallic | 5% | gold with sheen |
| full_art | 5% | art to the cut, no printed border |
| dark_border | 5% | dark grey border on the black background |
| ood_colour_halftone | 0% (OOD set only) | red, green or purple borders, halftone dots, vertical text along the left border, heavier blur and noise |

Features drawn across families: copyright-style text (middle, left or full width of the bottom border), illustrator-style text, collector-number-like text, set-symbol-like shapes, name bar and HP area at the top, text box at the bottom (asymmetric layouts), decorative internal frames 0.4 to 2.5 mm inside the band (decoys), artwork intruding across the printed edge, holo effects. Nuisances: illumination falloff up to 30% in a random direction with low-frequency waves, gain 0.85 to 1.15, gamma 0.85 to 1.2, Gaussian blur 0.5 to 1.3 px, sensor noise sd 1 to 5, streaks along the feed direction, dust, JPEG (30% of sides, quality 70 to 95), edge whitening (25% of sides, 0.05 to 0.3 mm, irregular along the edge).

Text uses OpenCV's Hershey fonts (8 faces, upright or italic: 16 font assets) with procedural words built from syllables. No real names, logos or card text are used.

## Sets and isolation (brief section 8.3)

| Set | Seeds | Sides | Assets |
|---|---|---|---|
| training stream | 0 to 999,999,999 (a resumed run moves its base by 50,000,000) | unlimited, rendered on the fly | train pools |
| overfit check | 5,000,000,000 + | 64 | train pools |
| validation | 1,000,000,000 + | 2,000 | validation pools |
| test | 2,000,000,000 + | 2,000 | test pools |
| stress, one per family (10) | 3,000,000,000 + family x 1,000,000 | 500 each | test pools |
| stress tilt (0.5 to 1.0 degrees) | 3,020,000,000 + | 500 | test pools |
| stress negatives (full art, miscut, image clipped, full-width text) | 3,021,000,000 + | 500 | test pools |
| out of distribution | 4,000,000,000 + | 1,000 | test pools plus the OOD family's rendering |

- **Asset split:** within each family, each asset kind (20 palettes, 16 fonts, 10,000 texture seeds, 60 words) is split 70/15/15 into train, validation and test pools by a fixed per-family permutation. Every kind has at least 7 assets, so none falls back to procedural variation only.
- **Other randomness** (shapes, art layout, nuisances) comes from per-side generators seeded by the split's seed range. No seed is shared between sets.
- **Audit** (`dataset.py audit`, output `~/pcs-private/cardedge/manifests/audit.json`): the asset pools have no overlap for any family and kind; no seed is shared between any two sets; every fixed-set item uses only assets from its set's pool; none of the 15 fixed sets shares a (family, palette, font, texture, words) key with 20,000 training draws. Result: **pass**.
- The test, stress and OOD sets share the test asset pool with one another. They are all final evaluation sets, evaluated once.

## Reproduction

```
cd ~/Projects/pcs-cardedge
PYTHONPATH=. training/.venv/bin/python -m training.cardedge.dataset manifests --out ~/pcs-private/cardedge/manifests
PYTHONPATH=. training/.venv/bin/python -m training.cardedge.dataset audit --manifests ~/pcs-private/cardedge/manifests --out ~/pcs-private/cardedge/manifests/audit.json
PYTHONPATH=. training/.venv/bin/python -m training.cardedge.dataset build --set val --out ~/pcs-private/cardedge/datasets/val
PYTHONPATH=. training/.venv/bin/python -m training.cardedge.contact_sheet --out docs/cardedge
```

The stored validation set is 2,000 sides of float16 strips (6.9 GB, with 26 sides whose geometry abstained and which have no strips). The contact sheets in `docs/cardedge/` are synthetic only.
