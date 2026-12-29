"""
Local card identification through Ollama vision models on Sol.

- Structured output: the request passes a JSON schema in Ollama's `format`
  field, and the reply is validated with pydantic before use.
- Timeouts, bounded retries, and a process-wide concurrency cap
  (OLLAMA_MAX_CONCURRENCY, default 1): Sol's Ollama is shared with other
  workloads.
- Every result records provider, model and prompt version in `source`.
- The model reads printed text only. It is told not to guess finish
  (holo/reverse) because flatbed scans often cannot show foil.
"""

from __future__ import annotations

import base64
import io
import json
import os
import threading
import time
from pathlib import Path
from typing import Optional

import httpx
from PIL import Image
from pydantic import BaseModel, ValidationError

from app.models.card import Confidence, Identification, Language, Variant

PROMPT_VERSION = "local-id-v1"

PROMPT = """You are reading a scanned Pokemon trading card. Report only what is printed and legible.
Fields:
- name: the card title exactly as printed (e.g. "Charizard ex", "Professor's Research").
- number: the collector number exactly as printed, e.g. "025/198", "TG05/TG30", "SWSH050". Not the Pokedex number.
- set_code: the set abbreviation printed near the collector number (e.g. "PAL"), or null if none is printed.
- hp: the HP value as digits, or null.
- language: the language of the card text.
- upside_down: true if the card image is rotated 180 degrees.
- legible: false if the name or collector number cannot be read with confidence.
Use null for anything you cannot read. Never guess or fill in from memory."""

SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": ["string", "null"]},
        "number": {"type": ["string", "null"]},
        "set_code": {"type": ["string", "null"]},
        "hp": {"type": ["string", "null"]},
        "language": {"type": "string", "enum": [l.value for l in Language]},
        "upside_down": {"type": "boolean"},
        "legible": {"type": "boolean"},
    },
    "required": ["name", "number", "set_code", "hp", "language", "upside_down", "legible"],
}


class LocalIdReply(BaseModel):
    name: Optional[str]
    number: Optional[str]
    set_code: Optional[str]
    hp: Optional[str]
    language: Language
    upside_down: bool
    legible: bool


class LocalVisionError(Exception):
    pass


_sem: Optional[threading.Semaphore] = None          # default cap for models without their own
_sem_lock = threading.Lock()
_model_sems: dict[str, threading.Semaphore] = {}


def _semaphore(model: Optional[str] = None, concurrency: Optional[int] = None) -> threading.Semaphore:
    """Per-model request cap. Measured on Sol: qwen3-vl:32b gains ~16% throughput at 2
    concurrent requests and nothing more at 4 (compute-bound)."""
    global _sem
    with _sem_lock:
        if model and concurrency:
            if model not in _model_sems:
                _model_sems[model] = threading.Semaphore(concurrency)
            return _model_sems[model]
        if _sem is None:
            _sem = threading.Semaphore(int(os.getenv("OLLAMA_MAX_CONCURRENCY", "1")))
        return _sem


def _encode(image_path: Path, max_edge: int, rotate: int = 0) -> str:
    with Image.open(image_path) as im:
        im = im.convert("RGB")
        if rotate:
            im = im.rotate(-rotate, expand=True)
        im.thumbnail((max_edge, max_edge))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode()


class OllamaVisionIdentifier:
    def __init__(self, base_url: Optional[str] = None, model: Optional[str] = None,
                 timeout: float = 180.0, retries: int = 2, max_edge: int = 1024,
                 client: Optional[httpx.Client] = None, concurrency: Optional[int] = None):
        self.base_url = (base_url or os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")).rstrip("/")
        self.model = model or os.getenv("LOCAL_VISION_MODEL", "qwen4:35b-a3b-nvfp4")
        self.timeout = timeout
        self.retries = retries
        self.max_edge = max_edge
        self.client = client or httpx.Client(timeout=timeout)
        self.concurrency = concurrency

    @property
    def source(self) -> str:
        return f"ollama:{self.model}:{PROMPT_VERSION}"

    def health(self) -> dict:
        """Is Ollama up, is the model installed, and does it report vision capability?"""
        try:
            r = self.client.post(f"{self.base_url}/api/show", json={"model": self.model}, timeout=10)
            if r.status_code == 404:
                return {"ok": False, "error": f"model {self.model} not installed"}
            r.raise_for_status()
            caps = r.json().get("capabilities", [])
            return {"ok": "vision" in caps, "model": self.model, "capabilities": caps,
                    "error": None if "vision" in caps else "model has no vision capability"}
        except Exception as e:
            return {"ok": False, "error": f"Ollama unreachable: {type(e).__name__}"}

    def read_card(self, image_path: Path, rotate: int = 0) -> tuple[LocalIdReply, dict]:
        body = {
            "model": self.model,
            "messages": [{"role": "user", "content": PROMPT,
                          "images": [_encode(image_path, self.max_edge, rotate)]}],
            "format": SCHEMA,
            "stream": False,
            "think": False,
            # Card reading needs a small context; without this Ollama loads the
            # model at its full default (262k on Sol: ~75 GB resident).
            "options": {"temperature": 0, "num_ctx": int(os.getenv("OLLAMA_NUM_CTX", "8192"))},
        }
        last = None
        for attempt in range(self.retries + 1):
            t0 = time.monotonic()
            try:
                with _semaphore(self.model, self.concurrency):
                    r = self.client.post(f"{self.base_url}/api/chat", json=body)
                r.raise_for_status()
                data = r.json()
                reply = LocalIdReply.model_validate(json.loads(data["message"]["content"]))
                meta = {"source": self.source, "seconds": round(time.monotonic() - t0, 2),
                        "attempts": attempt + 1, "eval_count": data.get("eval_count")}
                return reply, meta
            except (httpx.HTTPError, KeyError, json.JSONDecodeError, ValidationError) as e:
                last = e
                time.sleep(min(2 ** attempt, 8))
        raise LocalVisionError(f"{self.source} failed after {self.retries + 1} attempts: {type(last).__name__}: {last}")

    def identify(self, image_path: Path, rotation_angle: int = 0) -> Identification:
        reply, meta = self.read_card(image_path, rotation_angle)
        if reply.upside_down:
            reply, meta = self.read_card(image_path, (rotation_angle + 180) % 360)
        ok = reply.legible and reply.name and reply.number
        return Identification(
            name=reply.name or "Unknown",
            set_name=reply.set_code or "Unknown",
            number=reply.number or "0",
            # Finish is not decided from a flatbed scan; review or catalog decides.
            variant=Variant.NORMAL,
            language=reply.language,
            hp=reply.hp,
            confidence=Confidence.MEDIUM if ok else Confidence.LOW,
            source=meta["source"],
        )

    # ------------------------------------------------------------------ constrained choice
    def choose(self, image_paths: list[Path], options: list[str]) -> tuple[Optional[int], str]:
        """
        Pick which listed catalog entry the card is, or none. Returns (index or
        None, short evidence). The model only selects among given options; it
        is told to answer 0 when it cannot tell. Its answer is one signal, never
        accepted alone.
        """
        listing = "\n".join(f"{i + 1}. {o}" for i, o in enumerate(options))
        prompt = (
            "These images show one Pokemon trading card (the whole card, then an enlarged strip of its bottom edge). "
            "Which catalog entry below is exactly this card? Compare the collector number, set symbol, "
            "stamps or logos on the artwork, border colour, and language. If you cannot tell, or none match, answer 0.\n"
            f"{listing}\nAnswer with the number and one sentence of visible evidence.")
        schema = {"type": "object", "properties": {
            "choice": {"type": "integer", "enum": list(range(0, len(options) + 1))},
            "evidence": {"type": "string"}}, "required": ["choice", "evidence"]}
        body = {"model": self.model, "stream": False, "think": False, "format": schema,
                "options": {"temperature": 0, "num_ctx": int(os.getenv("OLLAMA_NUM_CTX", "8192"))},
                "messages": [{"role": "user", "content": prompt,
                              "images": [_encode(Path(p), self.max_edge) for p in image_paths]}]}
        with _semaphore(self.model, self.concurrency):
            r = self.client.post(f"{self.base_url}/api/chat", json=body)
            if r.status_code == 400 and "think" in r.text.lower():
                body.pop("think", None)   # models without a thinking mode reject the field
                r = self.client.post(f"{self.base_url}/api/chat", json=body)
        r.raise_for_status()
        data = json.loads(r.json()["message"]["content"])
        c = int(data.get("choice", 0))
        return (c - 1 if 1 <= c <= len(options) else None), str(data.get("evidence", ""))[:300]



def ask_json(client: "OllamaVisionIdentifier", image_paths: list, prompt: str, schema: dict,
             max_edge: Optional[int] = None, num_ctx: Optional[int] = None, num_predict: int = 600) -> dict:
    """One structured question about images to a local vision model (JSON schema in Ollama's
    `format`, temperature 0). Used for condition observations; never an answer on its own."""
    body = {"model": client.model, "stream": False, "think": False, "format": schema,
            "options": {"temperature": 0, "num_ctx": num_ctx or int(os.getenv("OLLAMA_NUM_CTX", "8192")),
                        "num_predict": num_predict},
            "messages": [{"role": "user", "content": prompt,
                          "images": [_encode(Path(p), max_edge or client.max_edge) for p in image_paths]}]}
    with _semaphore(client.model, client.concurrency):
        r = client.client.post(f"{client.base_url}/api/chat", json=body)
        if r.status_code == 400 and "think" in r.text.lower():
            body.pop("think", None)
            r = client.client.post(f"{client.base_url}/api/chat", json=body)
    r.raise_for_status()
    j = r.json()
    content = ((j.get("message") or {}).get("content") or "").strip()
    meta = {"done_reason": j.get("done_reason"), "eval_count": j.get("eval_count"),
            "thinking_chars": len((j.get("message") or {}).get("thinking") or "")}
    if not content:
        if j.get("done_reason") == "length":
            raise ModelBudgetExhausted(f"output budget of {num_predict} tokens used up before an answer "
                                       f"({meta['thinking_chars']} characters of reasoning)", meta)
        raise ModelInvalidOutput("empty answer", meta)
    try:
        out = json.loads(content)
    except json.JSONDecodeError:
        if j.get("done_reason") == "length":
            raise ModelBudgetExhausted(f"answer cut off at {num_predict} tokens", meta)
        raise ModelInvalidOutput("answer is not JSON", meta)
    problems = schema_problems(out, schema)
    if problems:
        raise ModelInvalidOutput("answer does not match the schema: " + "; ".join(problems[:3]), meta)
    return out


class ModelTechnicalFailure(Exception):
    """The model produced no usable answer (not an abstention: 'unsure' is a valid answer)."""
    def __init__(self, msg, meta=None):
        super().__init__(msg)
        self.meta = meta or {}


class ModelBudgetExhausted(ModelTechnicalFailure):
    pass


class ModelInvalidOutput(ModelTechnicalFailure):
    pass


def schema_problems(value, schema, path="") -> list[str]:
    """Minimal JSON-schema check (type object/string, enum, required, nested properties)."""
    out = []
    t = schema.get("type")
    if t == "object":
        if not isinstance(value, dict):
            return [f"{path or 'answer'} is not an object"]
        for k in schema.get("required", []):
            if k not in value:
                out.append(f"{path}{k} missing")
        for k, sub in (schema.get("properties") or {}).items():
            if k in value:
                out += schema_problems(value[k], sub, f"{path}{k}.")
    elif t == "string":
        if not isinstance(value, str):
            out.append(f"{path.rstrip('.')} is not a string")
        elif "enum" in schema and value not in schema["enum"]:
            out.append(f"{path.rstrip('.')}={value!r} not allowed")
    return out
