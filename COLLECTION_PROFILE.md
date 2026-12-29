# Collection profile

Owner-confirmed facts about the physical collection that narrow the identification candidate pool. Code: `app/services/collection_profile.py`. Settings page: Settings > Collection profile. API: `GET/PUT /api/settings/collection-profile`.

## Current exclusions

| Setting | Default | Source | Effect |
|---|---|---|---|
| `exclude_world_championship` | true | Owner, 2026-12-28: "I do not own any Pokémon World Championship Deck cards." | Products whose set or name matches "World Championship" are not candidates. |

The default comes from the environment variable `EXCLUDE_WORLD_CHAMPIONSHIP` (default `true`). A value saved in Settings is stored in the `settings` table (key `collection_profile`) and overrides the environment variable. A change applies to the next card identified, with no restart.

No other exclusion exists. Adding one needs the owner's confirmation; `PUT` rejects unknown keys.

## Rules

1. **Catalog records are kept.** An exclusion only filters candidates at identification time. The catalog index, prices and images are untouched, so turning the setting off restores the products immediately.
2. **An exclusion is not evidence.** If excluding products leaves one candidate, the recognizer still needs positive visual support for it (feature-print distance within `fp_max` and SIFT inliers at least `sift_min`). Without that, the card goes to review with the reason "unique only after collection-profile exclusion and visual does not support it". If several candidates remain, the usual rules apply (`Recognizer.gate`).
3. **No back-design inference.** Until milestone 3, `processing.py` treated a successfully paired back image as proof of a standard Pokémon back and used it to exclude World Championship cards. Codex found that this was wrong: pairing (by driver sheet numbers, duplex order or filename) only associates two images and says nothing about the back's design. That inference is gone. The recognizer is called with the image and nothing about the back.
4. **Recorded.** Each decision records `signals.profile_excluded` (the excluded product ids that matched the reading) and an evidence line naming the exclusion. Benchmark result files record the profile in `provenance.collection_profile` and, per card, `truth_excluded_by_profile`.

## Benchmarking

Results are reported for a comparable population. A card whose true product is excluded cannot be identified correctly under the profile, so it is counted separately and left out of the profile run's denominator. The independent benchmarks (pokemontcg.io queries) contain no World Championship cards, so the populations are identical. See BENCHMARK_RESULTS.md "Collection profile".

## Tests

`tests/test_collection_profile.py`: exclusion on and off; positive visual support required when an exclusion makes a candidate unique; weak visual rejected; several remaining candidates stay in review; shared artwork; the pure gate rule; setting persisted, reversible, applied to a live recognizer and rejecting unknown keys; catalog untouched; processing passes no back-design information for driver, duplex-order, filename and unpaired cards.

## Reverse holo routing (milestone 5)

`route_reverse_holo_to_bulk` (default on; Settings or `PUT /api/settings/collection-profile`): reverse holos are not sold individually. Only a confirmed Reverse Holofoil printing is routed: pricing recommends bulk with the reason, the draft is blocked, approval is refused. An uncertain finish is still asked and never assumed. The inventory record, identity, price reference and images are kept. This is routing, not an identification exclusion.

## Reverse holo rule scope (milestone 7)

The owner rule routes only ordinary reverse holos to bulk: an exact Reverse Holofoil printing of a product with no collectible-variant marker (Master Ball, Poke Ball or Energy Symbol pattern, stamped, Cosmos or Cracked Ice holo, Prerelease, League, Championship, promo, ...) in a regular set. If a same-number variant is worth more, or has no price, the card is held until you confirm which card it is. Cards without a price are never bulked.
