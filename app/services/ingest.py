"""
Turn scan batch folders into card records with paired front/back images.

Uses app/services/pairing.py. Uncertain images are written to the quarantine
table, never turned into cards with guessed backs. Original images are never
moved, renamed or modified here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from app.models import Card, CardStatus
from app.services.pairing import PairingResult, pair_folder


def cards_from_pairing(session_id: str, res: PairingResult, start_index: int = 0) -> list[Card]:
    cards = []
    for i, pair in enumerate(sorted(res.pairs, key=lambda p: p.order)):
        cards.append(Card(
            id=f"{session_id}-{start_index + i:04d}",
            filename=pair.front.name,
            path=str(pair.front),
            back_filename=pair.back.name,
            back_path=str(pair.back),
            pair_status="paired" if pair.method != "alternating_validated" else "uncertain",
            pair_method=pair.method,
            status=CardStatus.PENDING,
        ))
    return cards


def ingest_folder(db, session_id: str, folder: Path, allow_alternating: bool = False) -> tuple[list[Card], PairingResult]:
    res = pair_folder(folder, allow_alternating=allow_alternating)
    for q in res.quarantined:
        db.add_quarantine(f"{session_id}:{q.key}", session_id, str(folder), [str(f) for f in q.files], q.reason)
    return cards_from_pairing(session_id, res), res


def attach_back(card: Card, cache: Optional[dict] = None) -> Card:
    """For a card created from a single front image, find its back via pairing of its folder."""
    folder = Path(card.path).parent
    cache = cache if cache is not None else {}
    if folder not in cache:
        cache[folder] = pair_folder(folder) if folder.exists() else None
    res = cache[folder]
    if res is not None:
        for p in res.pairs:
            if str(p.front) == card.path:
                card.back_path, card.back_filename = str(p.back), p.back.name
                card.pair_method = p.method
                card.pair_status = "paired" if p.method != "alternating_validated" else "uncertain"
                return card
    card.pair_status = "missing_back"
    return card
