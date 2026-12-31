"""
Pull finished scan batches from the Windows scan server to Sol.

- Only batches whose manifest status is final (complete, stopped, error) are
  pulled; a batch still scanning is left alone.
- Each file is verified against the manifest sha256. Files already present
  with the right hash are skipped, so an interrupted transfer simply resumes.
- Files land in <dest>/.incoming/<batch>/ and the folder is renamed into
  <dest>/<batch>/ only after every file verified and manifest.json is written,
  so the rest of the app never sees a half-transferred batch.
- Nothing is ever deleted on the Windows side.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

import httpx

FINAL_STATES = {"complete", "stopped", "error"}


class TransferError(Exception):
    def __init__(self, status_code: int, path: str):
        self.status_code = status_code
        super().__init__(f"scan server returned {status_code} for {path}")


@dataclass
class TransferResult:
    batch_id: str
    status: str                  # transferred | already_present | not_final | failed
    files: int = 0
    downloaded: int = 0
    errors: list[str] = field(default_factory=list)
    dest_root: str = ""


class ScanTransfer:
    def __init__(self, base_url: str, token: str, dest_root: Path, client: httpx.Client | None = None):
        self.base = base_url.rstrip("/")
        self.dest_root = Path(dest_root)
        self.client = client or httpx.Client(timeout=60.0)
        self.headers = {"X-Scanner-Token": token}

    def _get(self, path: str) -> httpx.Response:
        r = self.client.get(f"{self.base}{path}", headers=self.headers)
        if r.status_code >= 400:
            raise TransferError(r.status_code, path)
        return r

    def list_remote(self) -> list[dict]:
        return self._get("/batches").json()

    def pull(self, batch_id: str, dest_root: Path | None = None) -> TransferResult:
        root = Path(dest_root) if dest_root else self.dest_root
        final_dir = root / batch_id
        if (final_dir / "manifest.json").exists():
            return TransferResult(batch_id, "already_present")
        manifest_bytes = self._get(f"/batches/{batch_id}/manifest").content
        manifest = json.loads(manifest_bytes)
        if manifest.get("status") not in FINAL_STATES:
            return TransferResult(batch_id, "not_final")

        incoming = root / ".incoming" / batch_id
        incoming.mkdir(parents=True, exist_ok=True)
        res = TransferResult(batch_id, "transferred", files=len(manifest["pages"]))
        for page in manifest["pages"]:
            name = page["file"]
            if "/" in name or "\\" in name or name.startswith("."):
                res.errors.append(f"{name}: unsafe file name")
                continue
            target = incoming / name
            if target.exists() and _sha(target.read_bytes()) == page["sha256"]:
                continue
            try:
                data = self._get(f"/batches/{batch_id}/files/{name}").content
            except (TransferError, httpx.HTTPError) as e:
                res.errors.append(f"{name}: {type(e).__name__}")
                continue
            if _sha(data) != page["sha256"]:
                res.errors.append(f"{name}: checksum mismatch after download")
                continue
            tmp = target.with_name(name + ".part")
            tmp.write_bytes(data)
            os.replace(tmp, target)
            res.downloaded += 1

        if res.errors:
            res.status = "failed"  # incoming folder kept; the next pull resumes
            return res
        (incoming / "manifest.json").write_bytes(manifest_bytes)
        os.replace(incoming, final_dir)
        return res

    def pull_all(self, route=None) -> list[TransferResult]:
        """route(batch_id) -> another destination root for that batch, or None for dest_root
        (calibration scans go to the calibration folder, never the inventory scan folder)."""
        out = []
        for b in self.list_remote():
            if b.get("status") in FINAL_STATES:
                dest = route(b["batch_id"]) if route else None
                r = self.pull(b["batch_id"], dest)
                r.dest_root = str(dest or self.dest_root)
                out.append(r)
        return out


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
