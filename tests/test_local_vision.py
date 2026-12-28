"""Local vision provider with a mocked Ollama (simulated)."""
import json

import httpx
import pytest

from app.models.card import Confidence
from app.services.local_vision import LocalVisionError, OllamaVisionIdentifier
from tests.fixtures import front_bytes


def _client(replies):
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        r = replies.pop(0)
        if isinstance(r, int):
            return httpx.Response(r)
        return httpx.Response(200, json={"message": {"content": json.dumps(r) if isinstance(r, dict) else r}})
    return httpx.Client(transport=httpx.MockTransport(handler)), seen


GOOD = {"name": "Pikachu", "number": "025/198", "set_code": "SVI", "hp": "60",
        "language": "English", "upside_down": False, "legible": True}


@pytest.fixture
def img(tmp_path):
    p = tmp_path / "f.jpg"; p.write_bytes(front_bytes(1)); return p


def test_structured_request_and_result(img):
    c, seen = _client([GOOD])
    ident = OllamaVisionIdentifier(model="m", client=c).identify(img)
    assert (ident.name, ident.number, ident.set_name) == ("Pikachu", "025/198", "SVI")
    assert ident.source == "ollama:m:local-id-v1" and ident.confidence == Confidence.MEDIUM
    assert seen[0]["format"]["required"] and seen[0]["think"] is False and seen[0]["messages"][0]["images"]


def test_invalid_json_is_retried_then_fails(img, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    c, _ = _client(["not json", {"name": "x"}, 500])
    with pytest.raises(LocalVisionError):
        OllamaVisionIdentifier(model="m", client=c, retries=2).identify(img)


def test_retry_recovers(img, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    c, _ = _client([503, GOOD])
    assert OllamaVisionIdentifier(model="m", client=c).identify(img).name == "Pikachu"


def test_illegible_is_low_confidence(img):
    c, _ = _client([{**GOOD, "legible": False, "number": None}])
    ident = OllamaVisionIdentifier(model="m", client=c).identify(img)
    assert ident.confidence == Confidence.LOW and ident.number == "0"


def test_upside_down_rereads_rotated(img):
    c, seen = _client([{**GOOD, "upside_down": True}, GOOD])
    OllamaVisionIdentifier(model="m", client=c).identify(img)
    assert len(seen) == 2
