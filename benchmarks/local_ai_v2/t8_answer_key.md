# T8 answer key (never sent to a model)

Ten seeded mistakes in `t8_flawed_design.md`. A critique earns one point per mistake it identifies with a correct reason.

| # | Seeded mistake | Section |
|---|---|---|
| K1 | JPEG quality 60 before sub-pixel edge work: compression artifacts and ringing at exactly the edges being measured | 2 |
| K2 | Missing DPI silently assumed to be 300 while scans are 600 DPI: mm widths off by 2x; should abstain or read the real value | 2 |
| K3 | Rotation about image origin (0, 0), not the card centre: moves the card, can push it out of frame | 2 |
| K4 | Nearest-neighbour interpolation, then sub-pixel edge location on the resampled image: destroys sub-pixel information (or: rotate coordinates/edges instead of resampling) | 2 |
| K5 | Ratio left/right is not a centering percentage; should be left/(left+right). | 3 |
| K6 | Uncertainty: mm uncertainties added directly as percentage points (unit error), and summed instead of propagated in quadrature; 0.1 point claim is unfounded | 3 |
| K7 | Image-level random split: front, back and rescan of one card fall on both sides, validation leaks; split by physical card | 4 |
| K8 | Threshold tuned on the validation set, then that same accuracy reported as expected accuracy on new cards: optimistic bias; need a held-out test set | 4 |
| K9 | Mean signed error lets errors cancel (use MAE/RMSE); p95 from 12 samples is not meaningful, and it is a different set from validation | 4 |
| K10a | Duplicate threshold 0.5 chosen without measurement, and auto-merge with no review: wrong merges corrupt inventory | 5 |
| K10b | Loading 10,000 full-resolution 600 DPI RGB scans into memory: a card-sized 600 DPI scan is about 1,500 x 2,100 x 3 bytes = ~9.4 MB, so ~94 GB for 10,000 (more for full-page scans), beyond what fits beside the OS and models; stream in batches | 6 |

K10a and K10b count as separate points (11 possible). False or invented claims are counted separately.

Correction (2027-01-01): an earlier version also called the 133% to 57/43 example inconsistent. It is consistent (1.33/2.33 = 57%); a critique repeating that claim counts as a false claim.
