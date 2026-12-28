# Identification Accuracy

Milestone 3 working document: failure analysis, design of the multi-stage recognizer, experiments and limits. Benchmark numbers live in BENCHMARK_RESULTS.md.

## 1. Failure analysis of the milestone 2 benchmark

Source: `data/benchmark/results-final.json`, configuration OCR + catalog + qwen4 fallback, clean catalog images, 133 cards (67 correct, 1 false positive, 65 review). Every non-correct card was re-run through the OCR stages to capture its signals (`scripts/analyze_failures.py`, output `data/benchmark/failure_analysis.json`).

| Rank | Category | Cards | Share of 66 | Detail |
|---|---|---|---|---|
| 1 | Multiple catalog entries (same name, number, total) | 26 | 39% | reprint/stamp/promo groups (Deck Exclusives, Prize Pack, League & Championship, Battle Academy, Miscellaneous) 14; same-set pattern variants (Prismatic Evolutions Poké Ball / Master Ball) 8; Shadowless / edition / other main set 3; English vs Japanese 2 |
| 2 | Printing / finish ambiguity | 18 | 27% | 1st Edition vs Unlimited, Normal vs Reverse Holo, with a material price difference; product identity itself was correct in all 18 |
| 3 | OCR collector number | 13 | 20% | missing 8 (small print, vintage layout, unusual position), wrong printed total 3, wrong number 2 |
| 4 | Japanese names | 7 | 11% | trainer and item names (the species table covers only Pokémon) and garbled stylised text |
| 5 | Card name not read | 1 | 2% | |
| 6 | False positive | 1 | 2% | Battle Academy 2022 stamped reprint accepted as Fusion Strike original by the low-value tie rule |

Not contributing: language identification of English cards, missing catalog metadata (the truth product was in the catalog for all 133), image preprocessing of the clean set (simulated scans lost only 1 to 3 more).

Priorities derived from this:
1. Separate base identity, exact product and printing (rank 2): 18 cards are correctly identified products whose finish needs confirmation, not full review.
2. Visual comparison among the tied candidates (ranks 1 and 4): the tied products mostly have different catalog images (stamps, patterns, different Japanese cards with the same number).
3. Region OCR with preprocessing and confusion correction (rank 3).
4. Remove the low-value auto-match policy (rank 6): low value no longer allows a guessed exact product.
