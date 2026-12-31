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


## Milestone 7: reliability investigation (2026-12-29)

Data: 40 physical overscan scans (27 from the scanner-connected batches, 13 from the earlier physical tests; some are repeat scans of the same card, so they are not independent examples). True condition is not known for any of them: everything below is development evidence, not validation.

### Local models (raw Ollama responses recorded: done_reason, token counts, reasoning length, parse result)

| Model and question | Cards | Outcome |
|---|---|---|
| qwen3-vl:32b, full question, 4,000 tokens, think off | 20 | 11 out of budget (about 14,000 characters of hidden reasoning, 104 s); 9 answered: 4 LP naming no defect, 4 unsure, 1 NM |
| same with a `/no_think` prompt | 4 failed cards | 3 out of budget, 1 unsure |
| same with 12,000 tokens | 4 failed cards | 4 out of budget (about 44,000 characters, 325 s each) |
| qwen3-vl:32b, corner tiles only, 800 tokens | 7 | 7 out of budget |
| qwen3-vl:32b, back edges only | 7 | 7 answered "none" (agrees with the measurements) |
| qwen4, full question | 38 | 38 answered, all "unsure", every corner "none" |
| qwen4, corner tiles only | 38 | none or unsure |
| qwen4, back edges only | 38 | "slight" on 37 while the measurements read 0.000 on every back edge (no discrimination) |

Conclusions: the qwen3-vl failures are technical (budget exhaustion from internal reasoning that cannot be switched off), not abstentions; more budget does not help. qwen4's uncertainty is universal: it does not discriminate. Neither model is a reliable source of condition evidence on these scans, so the measurements carry the suggestion and Near Mint (which needs model agreement) is rarely suggested. That is the intended conservative outcome; coverage is not forced.

### Changes

- Outcomes per model attempt: answered, abstained ("unsure" is a valid answer and ends the fallback chain), technical failure (budget, empty, invalid against the schema, connection). Technical failures are never shown as the model's opinion.
- Retries: one retry for connection or invalid-output failures; budget failures go straight to the next model (`CONDITION_RETRY_NUM_PREDICT` enables a larger retry; off by default).
- A model grade that names no defect is ignored; NM from a model that reports a defect is treated as unsure.
- Colourless borders (white, silver, grey at any brightness) are not assessable for edge whitening. Basic Grass Energy: its bottom silver border is darker than the old brightness cut-off and its foil highlights read as whitening, giving the false LP.
- Outline sanity check: the measured outline must be 63 x 88 mm (within 2.5 mm) and fill at least 97% of its box; otherwise the side is not measurable. Mega Gardevoir ex (twice), Arceus V and one unidentified card lost part of the outline to a dark border on the black background and read as heavily played.
- Per-corner and per-edge contrast against the background: low-contrast corners (dark full-art edges) are "not measured", never wear, and block Near Mint.

### Effect (measurements only, 40 scans)

| | condition-v1 (M6) | condition-v2 (M7) |
|---|---|---|
| Heavily Played | 7 | 0 |
| Moderately Played | 2 | 0 |
| Lightly Played | 4 | 3 (Koraidon front edge, Seismitoad and Alolan Meowth front corners; low confidence) |
| No suggestion | 27 | 37 |

All 7 Heavily Played suggestions traced to measurement failures (outline, contrast, foil). The 3 remaining Lightly Played suggestions are unverified.

### Provisional versus validated

The dashboard reports provisional suggestions (by grade), conditions confirmed by the owner, and conditions validated against cards of known condition (0 until the physical calibration plan above is run). Every individual listing still needs the owner's condition.


## Milestone 10: repeat-scan consistency (2026-12-31)

Data: the 22 cards of milestone 8 scanned twice (development data; condition not independently known). Measurements only (no model), `scripts/condition_repeat.py`, results in `~/pcs-private/m10-centering/condition-v3/` (private).

| | condition-v2 | condition-v3 |
|---|---|---|
| Suggestion differs between the two scans | 2 (Pikachu: none vs LP; Mew ex: none vs HP) | 0 |
| Corner "missing" difference between scans | p95 0.03, max 0.057 | same |
| Edge whitening difference | p95 0.016, max 0.028 | same |

Findings and changes:

- **Dark artwork mistaken for corner damage (Mew ex):** a dark corner (contrast 39 against the black background, just above the minimum of 35) crossed the silhouette's fixed threshold of 40 in places; those pixels read as missing card (0.615, Heavily Played) on one scan, while the other scan measured contrast 33 and left the corner unmeasured. Corners with contrast below 80 are now outlined at half their own contrast, with background found by connectivity from outside the corner, so dark artwork inside stays card (0.044 now). Bright corners keep the fixed threshold, so their baseline is unchanged.
- **Threshold flips from repeat-scan noise (Pikachu, back corner 0.046 vs 0.101):** a worst corner less than 0.03 (the measured p95 difference between scans) above the minor limit no longer makes Lightly Played; it blocks Near Mint and asks for a look.
- **Scanner streaks, dust and exposure:** streak columns were already excluded (milestone 6); no further artifact changed a suggestion between the two scans. Exposure changes moved the blue backs' contrast against the background (see the centering outer edge fix) but not the condition suggestions.
- **Edge wear versus background:** edge whitening stays limited to coloured or dark borders; its repeat difference (p95 0.016) is about the size of the minor limit (0.015), so a single-scan edge reading near that limit should be treated as unconfirmed until cards of known condition calibrate it.
- **Local models** are unchanged and never override deterministic evidence (milestone 7 rules). Hidden scratches, dents and surface defects need angled light; flatbed scans are not claimed to detect them. Grading candidates remain candidates, never predicted grades.

