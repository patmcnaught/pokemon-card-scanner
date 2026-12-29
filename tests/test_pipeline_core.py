"""Inventory allocation, job queue, identification rules, pricing and drafts (simulated)."""
import asyncio
import csv
import sqlite3
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import inventory
from app.services.catalog_index import CatalogIndex, build, split_number, norm_name
from app.services.identify_pipeline import IdentifyPipeline
from app.services.jobs import JobQueue, Runner, TransientError
from app.services.listing_draft import build_title, build_draft, TITLE_MAX
from app.services.pricing import suggest


# ------------------------------------------------------------------ inventory

def test_allocation_sequential_rollover_and_sku(tmp_path):
    db = tmp_path / "inv.db"
    con = sqlite3.connect(db); con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    con.execute("INSERT INTO settings VALUES ('storage_layout', '{\"rows_per_box\": 2, \"cards_per_row\": 3, \"divider_every\": 2}')")
    con.commit(); con.close()
    a = inventory.allocate(db, 4)
    b = inventory.allocate(db, 4)
    skus = [s.sku for s in a + b]
    assert skus == ["PKM-B001-R01-0001", "PKM-B001-R01-0002", "PKM-B001-R01-0003", "PKM-B001-R02-0001",
                    "PKM-B001-R02-0002", "PKM-B001-R02-0003", "PKM-B002-R01-0001", "PKM-B002-R01-0002"]
    assert [s.divider for s in a] == [1, 1, 2, 1]
    assert len({s.inventory_uuid for s in a + b}) == 8


def test_allocation_concurrent_never_duplicates(tmp_path):
    db = tmp_path / "inv.db"
    out = []
    def worker():
        out.extend(s.sku for s in inventory.allocate(db, 25))
    ts = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert len(out) == 200 and len(set(out)) == 200


# ------------------------------------------------------------------ job queue

def test_queue_dedupe_force_and_order(tmp_path):
    q = JobQueue(tmp_path / "q.db")
    assert q.enqueue("identify", "c1") and not q.enqueue("identify", "c1")
    q.enqueue("identify", "c2", priority=5)
    assert q.claim(["identify"]).target == "c2"
    j = q.claim(["identify"]); q.complete(j)
    assert not q.enqueue("identify", "c1") and q.enqueue("identify", "c1", force=True)


def test_queue_retry_backoff_and_failure(tmp_path):
    q = JobQueue(tmp_path / "q.db", base_backoff=0.0)
    q.enqueue("price", "c1", max_attempts=2)
    j = q.claim(["price"]); assert q.fail(j, "boom") == "retry"
    j = q.claim(["price"]); assert q.fail(j, "boom") == "failed"
    assert q.stats()["by_kind"]["price"] == {"failed": 1}
    assert q.retry_failed() == 1


def test_queue_backoff_delays_claim(tmp_path):
    q = JobQueue(tmp_path / "q.db", base_backoff=60)
    q.enqueue("price", "c1"); j = q.claim(["price"]); q.fail(j, "x")
    assert q.claim(["price"]) is None


def test_queue_restart_recovery_pause_cancel(tmp_path):
    q = JobQueue(tmp_path / "q.db")
    q.enqueue("identify", "c1"); q.enqueue("identify", "c2")
    q.claim(["identify"])              # simulated crash while running
    q2 = JobQueue(tmp_path / "q.db")
    assert q2.recover() == 1
    q2.set_paused(True); assert q2.claim(["identify"]) is None
    q2.set_paused(False)
    ids = [r[0] for r in sqlite3.connect(tmp_path / "q.db").execute("SELECT id FROM jobs ORDER BY id")]
    assert q2.cancel(ids[1])
    assert q2.claim(["identify"]).target == "c1" and q2.claim(["identify"]) is None


def test_runner_transient_retries_then_succeeds(tmp_path):
    q = JobQueue(tmp_path / "q.db", base_backoff=0.0)
    calls = {"n": 0}
    def flaky(target):
        calls["n"] += 1
        if calls["n"] < 3:
            raise TransientError("NAS offline")
        return {"ok": target}
    async def main():
        r = Runner(q, {"backup": flaky}, {"backup": 1}, poll=0.01)
        r.start(); q.enqueue("backup", "b1", max_attempts=1)
        await r.drain(5); await r.stop()
    asyncio.run(main())
    assert calls["n"] == 3 and q.stats()["by_kind"]["backup"] == {"done": 1}


# ------------------------------------------------------------------ catalog + identification rules

PRODUCTS = [  # productId, name, number, set group, subtype, market
    (1, "Mothim", "011/172", 10, "Normal", 0.20), (1, "Mothim", "011/172", 10, "Reverse Holofoil", 0.30),
    (2, "Lass", "075/102", 20, "Unlimited", 1.00), (3, "Lass", "075/102", 21, "1st Edition", 9.00),
    (4, "Raichu", "014/102", 20, "Holofoil", 30.0), (4, "Raichu", "014/102", 20, "1st Edition Holofoil", 120.0),
    (5, "Indeedee", "153/198", 30, "Holofoil", 0.19), (6, "Indeedee", "153/198", 31, "Normal", 0.50),
    (7, "Aipom - 211/182", "211/182", 40, "Holofoil", 6.0), (8, "Pikachu", "025/165", 50, "Normal", 0.5),
    (9, "Pikachu", "025/165", 85, "Normal", 0.6), (10, "Charizard", "004/102", 20, "Holofoil", 300.0),
]
SETS = {10: "SWSH09: Brilliant Stars", 20: "Base Set", 21: "Base Set (Shadowless)", 30: "SV01: Scarlet & Violet Base Set",
        31: "Deck Exclusives", 40: "SV04: Paradox Rift", 50: "SV: Scarlet & Violet 151", 85: "SV2a: Pokemon Card 151"}


@pytest.fixture(scope="module")
def catalog(tmp_path_factory):
    d = tmp_path_factory.mktemp("cat")
    with open(d / "sets.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["group_id", "name", "abbreviation"])
        [w.writerow([g, n, ""]) for g, n in SETS.items() if g != 85]
    with open(d / "sets_85.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["group_id", "name", "abbreviation"]); w.writerow([85, SETS[85], ""])
    by_group = {}
    for row in PRODUCTS:
        by_group.setdefault(row[3], []).append(row)
    for g, rows in by_group.items():
        with open(d / f"products_{g}.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["productId", "name", "imageUrl", "extNumber", "extRarity", "extCardType", "marketPrice", "subTypeName"])
            for pid, name, num, _, sub, m in rows:
                w.writerow([pid, name, "", num, "Rare", "Pokemon", m, sub])
    build(d, d / "catalog.db")
    return CatalogIndex(d / "catalog.db")


def L(text, y):
    return SimpleNamespace(text=text, confidence=1.0, x=0.1, y=y, w=0.5, h=0.03)


def fake_ocr(lines, ja_lines=None):
    def ocr(path, languages=("en-US",)):
        return ja_lines if (ja_lines is not None and languages[0] == "ja-JP") else lines
    return ocr


def pipe(catalog, lines, ja=None, llm=None):
    return IdentifyPipeline(catalog, ocr=fake_ocr(lines, ja), llm=llm, derivatives_dir=None, high_value_usd=100)


def test_number_parsing():
    assert split_number("011/172") == ("11", "172") and split_number("TG05/TG30") == ("TG5", "TG30")
    assert norm_name("Team Star Grunt - 195/198") == "teamstargrunt"


def test_match_number_and_name(catalog, tmp_path):
    r = pipe(catalog, [L("STAGE1 Mothim", 0.05), L("011/172", 0.95)]).identify(tmp_path / "x.jpg")
    assert r.status == "matched" and r.product.product_id == 1 and r.printing is None
    assert r.price_printing == "Normal" and r.needs == ["finish"]   # cheapest for pricing, finish to confirm


def test_wrong_name_goes_to_review(catalog, tmp_path):
    r = pipe(catalog, [L("Pikachu", 0.05), L("011/172", 0.95)]).identify(tmp_path / "x.jpg")
    assert r.status == "review" and r.product is None


def test_shadowless_tie_goes_to_review(catalog, tmp_path):
    r = pipe(catalog, [L("TRAINER", 0.04), L("Lass", 0.08), L("75/102", 0.95)]).identify(tmp_path / "x.jpg")
    assert r.status == "review" and "several catalog entries" in r.evidence[-1]


def test_printing_ambiguity_is_product_match_needing_finish(catalog, tmp_path):
    r = pipe(catalog, [L("Raichu", 0.05), L("14/102", 0.95)]).identify(tmp_path / "x.jpg")
    assert r.status == "matched" and r.product.product_id == 4
    assert r.printing is None and r.needs == ["finish"] and "confirm finish" in r.evidence[-1]


def test_low_value_reprint_tie_is_bulk_review_not_guessed(catalog, tmp_path):
    r = pipe(catalog, [L("BASIC Indeedee", 0.05), L("153/198", 0.95)]).identify(tmp_path / "x.jpg")
    assert r.status == "review" and r.product is None and r.needs == ["product"] and r.bulk_review
    assert r.base_identity == {"name": "Indeedee", "number": "153/198"}


def test_one_digit_misread_needs_confirmation_even_if_cheap(catalog, tmp_path):
    r = pipe(catalog, [L("Mothim", 0.05), L("012/172", 0.95)]).identify(tmp_path / "x.jpg")
    assert r.status == "review" and r.bulk_review and r.candidates[0].product.product_id == 1
    assert any("corrected" in e for e in r.evidence)


def test_one_digit_misread_valuable_goes_to_review_with_candidate(catalog, tmp_path):
    r = pipe(catalog, [L("Aipom", 0.05), L("210/182", 0.95)]).identify(tmp_path / "x.jpg")
    assert r.status == "review" and r.candidates[0].product.product_id == 7


def test_japanese_pass_uses_language(catalog, tmp_path, monkeypatch):
    from app.services import jp_names
    monkeypatch.setattr(jp_names, "_table", lambda: {"ピカチュウ": "Pikachu"})
    en = [L("Te ta", 0.05), L("025/165", 0.95)]
    ja = [L("ピカチュウ", 0.05), L("たねポケモン", 0.08), L("025/165", 0.95)]
    r = pipe(catalog, en, ja).identify(tmp_path / "x.jpg")
    assert r.status == "matched" and r.product.product_id == 9 and r.product.language == "Japanese"


def test_english_vs_japanese_tie_without_language_is_review(catalog, tmp_path):
    r = pipe(catalog, [L("Pikachu", 0.05), L("025/165", 0.95)], ja=[]).identify(tmp_path / "x.jpg")
    assert r.status == "review"


def test_high_value_requires_llm_agreement(catalog, tmp_path):
    reply = SimpleNamespace(name="Charizard", number="4/102", language=SimpleNamespace(value="English"))
    agree = SimpleNamespace(read_card=lambda p: (reply, {}))
    r = pipe(catalog, [L("Charizard", 0.05), L("4/102", 0.95)], llm=agree).identify(tmp_path / "x.jpg")
    assert r.status == "matched" and "agrees" in r.evidence[-1]
    bad = SimpleNamespace(read_card=lambda p: (SimpleNamespace(name="Charmeleon", number="24/102",
                                                               language=SimpleNamespace(value="English")), {}))
    r = pipe(catalog, [L("Charizard", 0.05), L("4/102", 0.95)], llm=bad).identify(tmp_path / "x.jpg")
    assert r.status == "review"


def test_nothing_read_is_unknown(catalog, tmp_path):
    r = pipe(catalog, [], ja=[]).identify(tmp_path / "x.jpg")
    assert r.status == "unknown"


# ------------------------------------------------------------------ pricing + drafts

def test_pricing_recommendations():
    assert suggest(0.10, "Normal", True)["recommendation"] == "bulk"
    assert suggest(1.50, "Normal", True)["recommendation"] == "lot"
    r = suggest(12.0, "Normal", True)
    assert r["recommendation"] == "individual" and r["suggested_price"] == 11.99 and r["comparable_count"] is None
    assert suggest(80, None, False)["high_value_review"] and suggest(80, None, False)["confidence"] == "medium"
    assert suggest(None, None, False)["recommendation"] == "review"


def test_title_limit_and_no_unknown_finish():
    t = build_title("Pikachu with Grey Felt Hat Special Illustration Rare", "085/078",
                    "SV: Scarlet & Violet Promo Cards Black Star", "Japanese", None, "Near Mint or better")
    assert len(t) <= TITLE_MAX and "Holo" not in t
    assert "Reverse Holo" in build_title("Mothim", "011/172", "Brilliant Stars", "English", "Reverse Holofoil", None)


def test_draft_requires_reviewed_condition(catalog):
    from app.models.card import Card, Condition
    p = catalog.get(4)
    card = Card(id="c", filename="f", path="f", back_path="b", pair_status="paired", condition=Condition.NM,
                price_cents=2999, details={"derivatives": {"listing_front": "f.jpg", "listing_back": "b.jpg"}})
    d = build_draft(card, p, "PKM-B001-R01-0001")
    assert not d["ready"] and any("condition not reviewed" in x for x in d["problems"]) and d["condition"] is None
    card.details["condition_reviewed"] = True
    d = build_draft(card, p, "PKM-B001-R01-0001")
    assert d["ready"] and d["condition"] == "USED_VERY_GOOD" and "Finish" not in d["aspects"]
    assert any("printing" in w for w in d["warnings"])


def test_digit_correction_not_auto_for_valuable_cards(catalog, tmp_path):
    # Charizard 4/102 is $300: a read of 3/102 must not be "corrected" automatically
    r = pipe(catalog, [L("Charizard", 0.05), L("3/102", 0.95)]).identify(tmp_path / "x.jpg")
    assert r.status == "review" and "corrected" in " ".join(r.evidence)


def test_runner_after_hook_sees_the_job_finished(tmp_path):
    """The after hook runs once the job's outcome is recorded: two jobs finishing together both
    see each other done (the missed batch-completion notice, M7)."""
    import asyncio
    import threading
    from app.services.jobs import JobQueue, Runner
    q = JobQueue(tmp_path / "q.db", base_backoff=0.0)
    for t in ("a", "b"):
        q.enqueue("draft", t)
    gate = threading.Barrier(2)
    seen = []

    def handler(target):
        gate.wait(timeout=5)                     # both finish at the same moment
        return target

    def after(job):
        seen.append(q.count("draft"))            # queued + running drafts left, job itself excluded

    async def main():
        r = Runner(q, {"draft": handler}, {"draft": 2}, poll=0.01, after=after)
        r.start()
        await r.drain(5)
        await r.stop()
    asyncio.run(main())
    assert len(seen) == 2 and min(seen) == 0     # the later hook sees nothing running


def test_catalog_index_is_safe_across_threads(tmp_path):
    """Concurrent API requests read the catalog from several threads (M7: a shared connection
    raised sqlite3.InterfaceError and the dashboard got a 500)."""
    import sqlite3
    import threading
    from app.services.catalog_index import SCHEMA, CatalogIndex
    db = tmp_path / "catalog.db"
    con = sqlite3.connect(db)
    con.executescript(SCHEMA)
    for i in range(1, 201):
        con.execute("INSERT INTO products (product_id, category, language, group_id, set_name, set_abbr, name, number, "
                    "number_left, number_total) VALUES (?, 3, 'English', 1, 'S', 'S', ?, ?, ?, '200')",
                    (i, f"Card {i}", f"{i:03d}/200", f"{i:03d}"))
        con.execute("INSERT INTO prices (product_id, subtype, market) VALUES (?, 'Normal', ?)", (i, i / 10))
    con.commit()
    con.close()
    cat = CatalogIndex(db)
    errors = []

    def reader():
        try:
            for _ in range(30):
                for i in range(1, 201, 7):
                    assert cat.get(i).printings["Normal"]["market"] == i / 10
        except Exception as e:
            errors.append(repr(e))
    ts = [threading.Thread(target=reader) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errors == []
