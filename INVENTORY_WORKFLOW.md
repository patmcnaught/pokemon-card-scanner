# Inventory workflow

How physical cards map to records so a sold card can be found without searching. Code: `app/services/inventory.py`, `app/services/processing.py` (ingest), `app/routers/workspace.py` (API), `web/src/m4/Inventory.tsx` (UI). Screenshots: `docs/screenshots/09-inventory.png`, `10-card-details.png`.

## Identity and location

- **Inventory UUID** (`inventory_uuid`): permanent, never reused.
- **SKU** `PKM-B001-R02-0047`: box 1, row 2, position 47, assigned once at ingest from the next free slot. Permanent: eBay listings refer to it, so it does not change when a card moves.
- **Current location** (`box`, `row`, `position`, `divider`): where the card is now. Equal to the SKU's slot until the card is moved; every move is kept in `details.location_history`.
- **Batch and feed order** (`batch_id`, `scan_seq`): physical order in the scanner's output tray.

## Ingest guarantees (tested)

- Slots are handed out in physical feed order, one per physical sheet, in a single SQLite transaction (`BEGIN IMMEDIATE`). Concurrent ingests cannot receive the same slot.
- Quarantined sheets and sheets the scanner skipped keep their slots, so a scanning error cannot shift the location of later cards (`tests/test_processing.py`, `tests/test_pairing.py`).
- AI processing order never affects locations: identify jobs finish in any order, while locations come from feed order at ingest.
- Ingesting the same batch twice does nothing; a restart mid-processing creates no duplicate records or slots.
- If the sheet count is uncertain, locations are marked provisional ("recount") until checked.

## Settings

Settings > Physical storage (`GET/PUT /api/inventory/storage`):

| Setting | Default |
|---|---|
| SKU prefix | PKM |
| Rows per box | 4 |
| Cards per row | 250 (box capacity = rows x cards per row) |
| Divider every | 50 cards |
| Next slot (starting position) | box 1, row 1, position 1 |

The next slot can only move forward: moving it back could hand out a slot that already holds a card, so the API refuses. A layout change applies to slots assigned after it.

## Everyday tasks

| Task | How |
|---|---|
| Find a card | Inventory search: SKU, inventory UUID, name, set or number (all words must match). Sold or removed cards are hidden unless "include sold/removed" is ticked. |
| See a batch | Batch storage map: every sheet in feed order with its slot, coloured resolved, needs review, quarantined or skipped, or removed. Divider boundaries are marked. Click a slot for its details. |
| Card details | Drawer with front and back in three views (Listing, Condition, Original scan), a note on how the image was made (whole card with its background margin, or the original scan and why), the draft's listing photos, product, printing, condition, value, price, draft state, approval (a separate step), eBay state, pairing and the invalidation history. |
| Move a card | Details > Move: box, row and position. Refused if another card in storage occupies the slot or the slot is outside the layout. The SKU stays the same. |
| Remove a card | Details > Remove: sold, lost, rescan duplicate or damaged. The record stays (with the slot, time and reason) and the slot is not reused. Restore undoes it. |
| Multiple copies | Each physical copy has its own record, slot, condition and finish. Nothing is copied between copies automatically (grouped review applies a choice only to cards you tick and confirm). |
| Rescans | A card fed again in a new batch gets a new record and slot. The review queue "Possible duplicates / rescans" flags front images within 6 bits of perceptual hash and the same product twice in one batch. Mark the extra record "rescan duplicate". Nothing is merged automatically. |
| Labels | Print labels (`/api/inventory/labels?session_id=...`): box, row and divider headers with each card's SKU and name, in location order. |

## Limits

- The occupancy check on a move covers cards in this database only.
- Sold status is set by hand (Remove > sold). Order sync from eBay is not built.
- Box capacity is the layout product (rows x cards per row); physical box sizes are not modelled beyond that.

## Routing (milestone 6)

Every identified card gets a route from its reference value and expected net (Settings > Inventory routing): bulk, lot, individual, priority, detailed review, or held (identity, finish, price, image). Bulk and lot cards stay in inventory with their photos and slots; they are not listed individually. The Dashboard's Inventory value panel totals reference value, estimated realizable net and the routes; eBay valuations and realized proceeds appear only once eBay data exists.

## Valuation categories (milestone 7)

One service (`app/services/valuation.py`) feeds every value shown. Owned reference value counts only resolved cards (identity and printing known); held cards show their floor separately and are not in the total; unpriced cards have no value; the range over unconfirmed candidates is review information only. Set and batch breakdowns add up to the same total. eBay valuation and realized proceeds stay empty until eBay data exists.
