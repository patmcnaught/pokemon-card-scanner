"""
Publishing safeguards, exercised through the real FastAPI routes with a fake
eBay client (simulated: no network, no credentials).
"""

import asyncio

import pytest
from fastapi.testclient import TestClient

import app.services.database as dbmod
from app.models import Card, CardStatus, CatalogEntry, Session
from app.models.card import Condition, Confidence, Identification, Variant
from app.routers import ebay as ebay_router
from app.services.database import DatabaseService
from app.services.ebay_client import EbayApiError
from app.services.ebay_listing import EbayListingService
from app.services.ebay_mapping import EbayMapper
from tests.fixtures import back_bytes, front_bytes


class FakeEbay:
    env = "sandbox"
    marketplace_id = "EBAY_US"

    def __init__(self):
        self.calls = []
        self.fail_offer_for = set()
        self.publish_raises = None
        self.existing_offers = {}  # sku -> offerId
        self._n = 0

    async def upload_image_from_file(self, path):
        self.calls.append(("upload", path.name))
        return f"https://i.ebayimg.test/{path.name}"

    async def bulk_create_inventory_items(self, items):
        self.calls.append(("inventory", [i["sku"] for i in items]))
        return {"responses": [{"sku": i["sku"], "statusCode": 200} for i in items]}

    async def get_offers_for_sku(self, sku):
        self.calls.append(("get_offers", sku))
        oid = self.existing_offers.get(sku)
        return [{"offerId": oid}] if oid else []

    async def bulk_create_offers(self, offers):
        self.calls.append(("create_offers", [o["sku"] for o in offers]))
        out = []
        for o in offers:
            if o["sku"] in self.fail_offer_for:
                out.append({"sku": o["sku"], "statusCode": 400, "errors": [{"message": "boom"}]})
            else:
                self._n += 1
                oid = f"OFFER-{self._n}"
                self.existing_offers[o["sku"]] = oid
                out.append({"sku": o["sku"], "statusCode": 201, "offerId": oid})
        return {"responses": out}

    async def bulk_publish_offers(self, offer_ids):
        self.calls.append(("publish", list(offer_ids)))
        if self.publish_raises:
            raise self.publish_raises
        return {"responses": [{"offerId": o, "statusCode": 200, "listingId": f"L-{o}"} for o in offer_ids]}

    def count(self, kind):
        return sum(1 for c in self.calls if c[0] == kind)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("EBAY_ENV", "sandbox")
    monkeypatch.delenv("EBAY_ALLOW_PRODUCTION", raising=False)
    db = DatabaseService(tmp_path / "t.db")
    monkeypatch.setattr(dbmod, "_db_service", db)
    imgs = tmp_path / "scans"
    imgs.mkdir()
    cards = []
    for i in range(4):
        f, b = imgs / f"c{i}-front.jpg", imgs / f"c{i}-back.jpg"
        f.write_bytes(front_bytes(i)); b.write_bytes(back_bytes(i))
        cards.append(Card(
            id=f"s1-{i:04d}", filename=f.name, path=str(f), back_filename=b.name, back_path=str(b),
            pair_status="paired", pair_method="manifest", status=CardStatus.MATCHED,
            identification=Identification(name=f"Mon{i}", set_name="Base", number=f"{i}/102",
                                          variant=Variant.NORMAL, confidence=Confidence.HIGH, source="test"),
            catalog_entry=CatalogEntry(product_id=100 + i, set_name="Base", product_name=f"Mon{i}",
                                       number=f"{i}/102", market_price=2.0),
            price_cents=199, condition=Condition.NM, details={"condition_reviewed": True},
        ))
    db.create_session(Session(id="s1", folder=str(imgs), cards=cards))
    fake = FakeEbay()
    mapper = EbayMapper(fake, "183454", "pay", "ret", "ful", "loc")
    service = EbayListingService(fake, mapper, db)
    ebay_router.set_services(fake, mapper, service, True)
    ebay_router._jobs.clear()
    from app.main import app
    client = TestClient(app)
    return client, db, fake


def _approve(client, ids, **kw):
    r = client.post("/api/sessions/s1/approve", json={"card_ids": ids, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def _publish(client, ids, **kw):
    body = {"card_ids": ids, "environment": "sandbox", "confirm": True, **kw}
    return client.post("/api/ebay/sessions/s1/publish", json=body)


def _wait(client):
    job = ebay_router._jobs["s1"]
    for _ in range(200):
        if job["status"] != "running":
            return job
        client.get("/api/ebay/sessions/s1/status")  # yield to the loop
        asyncio.run(asyncio.sleep(0.01))
    raise AssertionError("job did not finish")


def test_events_stream_is_read_only(env):
    client, db, fake = env
    _approve(client, ["s1-0000", "s1-0001"])
    r = client.get("/api/ebay/sessions/s1/events")
    assert "idle" in r.text
    assert fake.calls == [] and "s1" not in ebay_router._jobs


@pytest.mark.parametrize("body,code", [
    ({"environment": "sandbox", "confirm": True}, 422),                      # no selection
    ({"card_ids": [], "environment": "sandbox", "confirm": True}, 422),      # empty selection
    ({"card_ids": ["s1-0000"], "environment": "sandbox", "confirm": False}, 400),
    ({"card_ids": ["s1-0000"], "environment": "production", "confirm": True}, 409),
])
def test_publish_request_validation(env, body, code):
    client, db, fake = env
    _approve(client, ["s1-0000"])
    r = client.post("/api/ebay/sessions/s1/publish", json=body)
    assert r.status_code == code, r.text
    assert fake.calls == []


def test_production_requires_explicit_enable(env, monkeypatch):
    client, db, fake = env
    monkeypatch.setenv("EBAY_ENV", "production")
    _approve(client, ["s1-0000"])
    r = _publish(client, ["s1-0000"], environment="production")
    assert r.status_code == 403
    assert fake.calls == []


def test_unapproved_card_blocks_whole_request(env):
    client, db, fake = env
    _approve(client, ["s1-0000"])
    r = _publish(client, ["s1-0000", "s1-0001"])
    assert r.status_code == 409
    assert "s1-0001" in r.json()["detail"]["blocked"]
    assert fake.calls == []


def test_only_selected_cards_are_published_with_front_and_back(env):
    client, db, fake = env
    _approve(client, ["s1-0000", "s1-0001", "s1-0002"])
    r = _publish(client, ["s1-0000", "s1-0002"])
    assert r.status_code == 202, r.text
    job = _wait(client)
    assert job["status"] == "complete" and job["result"]["published"] == 2
    uploads = [c[1] for c in fake.calls if c[0] == "upload"]
    assert uploads == ["c0-front.jpg", "c0-back.jpg", "c2-front.jpg", "c2-back.jpg"]
    assert db.get_card("s1-0001").ebay_status == "not_listed"
    assert db.get_card("s1-0003").ebay_status == "not_listed"
    assert len(db.get_card("s1-0000").ebay_image_urls) == 2
    # audit trail
    ops = {o["operation"] for o in db.list_external_ops()}
    assert {"upload_image", "bulk_publish_offer", "publish_offer"} <= ops
    assert all(o["environment"] == "sandbox" for o in db.list_external_ops())


def test_repeat_publish_is_refused(env):
    client, db, fake = env
    _approve(client, ["s1-0000"])
    _publish(client, ["s1-0000"]); _wait(client)
    n = len(fake.calls)
    r = _publish(client, ["s1-0000"])
    assert r.status_code == 409 and "already listed" in str(r.json())
    assert len(fake.calls) == n


def test_events_after_job_replay_without_republishing(env):
    client, db, fake = env
    _approve(client, ["s1-0000"])
    _publish(client, ["s1-0000"]); _wait(client)
    n = fake.count("publish")
    r = client.get("/api/ebay/sessions/s1/events")
    assert "event: complete" in r.text
    r = client.get("/api/ebay/sessions/s1/events")  # browser refresh
    assert fake.count("publish") == n == 1


def test_partial_offer_failure_retry_reuses_offer(env):
    client, db, fake = env
    _approve(client, ["s1-0000", "s1-0001"])
    fake.fail_offer_for = {"s1-0001"}
    _publish(client, ["s1-0000", "s1-0001"]); job = _wait(client)
    assert job["result"]["published"] == 1
    c = db.get_card("s1-0001")
    assert c.ebay_status == "failed" and len(c.ebay_image_urls) == 2
    # Simulate the offer having been created on eBay despite the error response.
    fake.fail_offer_for = set()
    fake.existing_offers["s1-0001"] = "OFFER-EXISTING"
    uploads_before = fake.count("upload")
    _publish(client, ["s1-0001"]); job = _wait(client)
    assert job["result"]["published"] == 1
    assert fake.count("upload") == uploads_before          # images not re-uploaded
    assert fake.calls[-1] == ("publish", ["OFFER-EXISTING"])  # existing offer reused
    assert fake.count("create_offers") == 1


def test_publish_timeout_leaves_card_blocked(env):
    client, db, fake = env
    _approve(client, ["s1-0000"])
    fake.publish_raises = TimeoutError("read timeout")
    _publish(client, ["s1-0000"]); _wait(client)
    c = db.get_card("s1-0000")
    assert c.ebay_status == "publishing" and "reconcile" in c.ebay_error
    r = _publish(client, ["s1-0000"])
    assert r.status_code == 409  # cannot be published twice while outcome is unknown


def test_edit_after_approval_clears_it(env):
    client, db, fake = env
    _approve(client, ["s1-0000"])
    assert db.get_card("s1-0000").approved
    client.patch("/api/sessions/s1/cards/s1-0000", json={"price_cents": 999})
    assert not db.get_card("s1-0000").approved
    _approve(client, ["s1-0001"])
    db.bulk_update_cards("s1", condition=Condition.LP)
    assert not db.get_card("s1-0001").approved


def test_approval_refuses_unpaired_and_uncertain(env):
    client, db, fake = env
    c = db.get_card("s1-0000"); c.back_path = None; c.pair_status = "missing_back"; db.update_card(c)
    c = db.get_card("s1-0001"); c.pair_status = "uncertain"; db.update_card(c)
    r = _approve(client, ["s1-0000", "s1-0001", "other-0001"])
    assert r["changed"] == []
    assert set(r["refused"]) == {"s1-0000", "s1-0001", "other-0001"}
    r = _approve(client, ["s1-0001"], pairing_verified=True)
    assert r["changed"] == ["s1-0001"]


def test_damaged_condition_not_publishable(env):
    client, db, fake = env
    c = db.get_card("s1-0000"); c.condition = Condition.DMG; db.update_card(c)
    r = _approve(client, ["s1-0000"])
    assert "s1-0000" in r["refused"]


def test_preview_makes_no_ebay_calls(env):
    client, db, fake = env
    _approve(client, ["s1-0000"])
    r = client.post("/api/ebay/sessions/s1/publish/preview", json={"card_ids": ["s1-0000", "s1-0001"]})
    data = r.json()
    assert data["publishable"] == 1 and data["blocked"] == 1 and data["environment"] == "sandbox"
    assert fake.calls == []


def test_condition_mapping_uses_verified_ids():
    m = EbayMapper(FakeEbay(), "183454", "p", "r", "f", "l")
    assert m.map_condition(Condition.NM) == ("USED_VERY_GOOD", [{"name": "40001", "values": ["400010"]}])
    assert m.map_condition(Condition.HP)[1][0]["values"] == ["400017"]
    with pytest.raises(ValueError):
        m.map_condition(Condition.DMG)


def test_ebay_client_raises_on_http_error():
    import httpx
    from app.services.ebay_client import EbayClient

    c = EbayClient("id", "secret", "refresh", env="sandbox")
    c._access_token = "t"
    import datetime as dt
    c._token_expiry = dt.datetime.now() + dt.timedelta(hours=1)
    c._client = httpx.AsyncClient(transport=httpx.MockTransport(
        lambda req: httpx.Response(400, json={"errors": [{"errorId": 25002}]})))
    with pytest.raises(EbayApiError) as e:
        asyncio.run(c._make_request("POST", "/sell/inventory/v1/bulk_create_offer", json_data={}))
    assert e.value.status_code == 400


def test_end_listing_uses_withdraw_and_blocks_relist(env):
    import httpx, datetime as dt
    from app.services.ebay_client import EbayClient
    seen = []
    c = EbayClient("id", "secret", "refresh", env="sandbox")
    c._access_token, c._token_expiry = "t", dt.datetime.now() + dt.timedelta(hours=1)
    c._client = httpx.AsyncClient(transport=httpx.MockTransport(
        lambda req: (seen.append((req.method, req.url.path)), httpx.Response(204))[1]))
    asyncio.run(c.end_listing("OFF1"))
    assert seen == [("POST", "/sell/inventory/v1/offer/OFF1/withdraw")]
    client, db, fake = env
    card = db.get_card("s1-0000"); card.ebay_status = "ended"; card.ebay_offer_id = "OFF1"; db.update_card(card)
    r = _approve(client, ["s1-0000"])
    assert "s1-0000" in r["refused"] and "already listed (ended)" in r["refused"]["s1-0000"]
