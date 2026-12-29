# Condition assessment (milestone 6)

A suggestion with evidence for a person to confirm. Not a grade, not professional grading, and
never Near Mint by default. Code: `app/services/condition.py`; job `condition` (background, low
priority); review screen condition panel and overlays.

## When it runs

Only for cards whose route needs an individual listing (individual, priority, detailed review,
or no reliable price), or when the owner asks ("Assess condition" in the card drawer). Bulk and
lot cards do not need one. Every condition is set by a person in review; the suggestion is
pre-highlighted so Enter confirms it and 1 to 5 corrects it.

## What it measures (600 DPI front and back, edge-preserving condition view)

| Check | How | Reliable on |
|---|---|---|
| Corners | silhouette against an ideal rounded corner (radius 3.2 mm): missing card = chipped or worn tip; whitening just inside the corner | all borders (shape); dark or coloured borders (whitening) |
| Edge whitening | bright, colourless pixels in a 0.8 mm band that follows the real silhouette | dark or coloured borders only (the blue back, gold Classic Collection borders); white, silver and grey borders are reported as not assessable |
| Edge nicks | silhouette set back from a line fitted to the edge (a card fed slightly askew is not "nicked") | all |
| Centering | printed border width on each side along seven scan lines | backs (both directions); fronts left/right only (top and bottom borders carry text) |
| Scanner artifacts | thin vertical streaks lit across the background margin; excluded from every measurement, reported as artifacts | overscan scans |
| Creases, scratches | local vision model only, reported as observations to inspect | limited (see below) |

Local vision models (`CONDITION_MODELS`, default qwen3-vl:32b, then qwen4 as fallback) look at a
grid of the eight magnified corners plus both sides and return structured observations. The
prompt states that evenly rounded corners are by design (the first prompt made the model call
every card LP or MP).

## How the suggestion is formed

- Worst corner and worst measurable edge give a measured grade with provisional thresholds.
- A worse grade from the model wins (low confidence, "model only").
- A possible crease or bend from the model prevents Near Mint and is flagged for inspection.
- Near Mint only when both sides are measurable with visible card edges, measurements are clean
  and the model agrees. Otherwise: no suggestion ("confirm by eye").
- No visible card edge (hardware-cropped scans, no DPI): no suggestion.
- Confidence is never "high": thresholds are not calibrated.

## Limitations of flatbed scans

One fixed light angle: surface scratches, dents, print lines and holo wear are hard or impossible
to see; soft creases without a printed line break may not show; back gloss is invisible. These
are listed in every assessment, not assumed absent.

## Results on the owner's physical scans (development only, not validation)

11 overscan scans of 10 distinct cards (Nidoran F was scanned twice: the two scans are the same
card and are not independent examples). Condition was not independently known for any of them.

| Result | Cards |
|---|---|
| Corner wear above the provisional minor limit | 0 |
| Edge whitening on the blue backs (all 11 scans) | 0.000 on every edge |
| Measurement-only suggestion | 1 (Basic Grass Energy: LP, low confidence, from one front edge; probably a false positive on a light border) |
| qwen3-vl:32b answers | 5 of 10 (1 NM agreeing with clean measurements: Delcatty; 4 unsure); 5 ran out of output budget |
| qwen4 answers | 10 of 10, all "unsure" (no discrimination) |
| Final suggestions | 1 NM (medium), 1 LP (low), 8 no suggestion |

Corner deviation on these cards was 0.02 to 0.08 (measurement baseline), so the provisional minor
limit is 0.10. Processing time: about 0.4 s for the measurements, 20 to 110 s with qwen3-vl:32b.

## Physical calibration plan

Goal: thresholds and model behaviour measured on cards whose condition is known, so suggestions
can carry a stated accuracy.

1. **Cards:** 40 to 60 modern silver-border cards and 10 to 20 dark-bordered or gold-bordered cards
   (backs give the strongest whitening signal), each graded by the owner in hand under a lamp,
   with a short note of the visible defects: about 15 NM, 15 LP, 10 MP, 5 to 10 HP, 3 to 5 DMG
   (creased). Include known artifacts: a sleeve-scratched holo, a card with a soft crease, one with
   a single whitened corner, one off-centre card.
2. **Scans:** the normal 600 DPI overscan workflow; scan each card twice on different days (feed
   variation), never counting the second scan as a separate example.
3. **Truth:** a CSV (file, owner grade, defects per corner and edge, crease yes/no) kept with the
   private fixtures.
4. **Measure:** per-check ROC (corner missing, corner whitening, edge whitening, nicks) against the
   owner's defect notes; grade agreement (exact and within one grade); how often Near Mint would
   be suggested for a card that is not NM (must be near zero); model value (with and without the
   model); repeat-scan stability.
5. **Set thresholds** from the measurements; hold out a third of the cards for a final check;
   report agreement with confidence intervals; keep human confirmation regardless.
