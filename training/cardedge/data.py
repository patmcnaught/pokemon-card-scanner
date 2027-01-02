"""
Streaming training data for CardEdge (rendered on the fly, nothing stored) and fixed evaluation
sets (manifests of (split, index, family, overrides); images are regenerated deterministically).

Training stream: worker w of n renders side indexes base + w, base + w + n, ... of the "train"
split, so no index is used twice; base changes on every resume (RESUME_STRIDE), so a resumed run
never reuses a side either. Each side gives 4 strips; a per-worker shuffle buffer mixes strips of
different sides before batching. Sides whose production geometry abstains are skipped and
counted (the count is written to the experiment folder).
"""

from __future__ import annotations

import json
import os
import random
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import IterableDataset, get_worker_info

RESUME_STRIDE = 50_000_000
KEYS = ("t_out", "t_in", "m_out", "st_in", "vis", "valid", "span")


def strip_records(r: dict):
    """Per-strip training records from a sample.build result."""
    from training.cardedge import synth
    fam = list(synth.FAMILIES).index(r["spec"]["family"]) if r["spec"]["family"] in synth.FAMILIES else -1
    for k in range(4):
        rec = {"x": r["x"][k].astype(np.float16), "lines": np.nan_to_num(r["lines"][k]).astype(np.float32),
               "family": np.int64(fam), "edge": np.int64(k)}
        for key in KEYS:
            rec[key] = r[key][k]
        yield rec


class Stream(IterableDataset):
    def __init__(self, base: int, stats_dir: str | None = None, buffer: int = 64, split: str = "train"):
        self.base, self.stats_dir, self.buffer, self.split = base, stats_dir, buffer, split

    def __iter__(self):
        import cv2
        cv2.setNumThreads(1)
        torch.set_num_threads(1)
        from training.cardedge import sample
        wi = get_worker_info()
        w, n = (wi.id, wi.num_workers) if wi else (0, 1)
        rng = random.Random(self.base + w)
        buf, stats = [], {"sides": 0, "geometry_abstained": 0, "first_index": self.base + w}
        i = self.base + w
        while True:
            r = sample.build(self.split, i)
            i += n
            stats["sides"] += 1
            if "x" not in r:
                stats["geometry_abstained"] += 1
            else:
                buf.extend(strip_records(r))
            if self.stats_dir and stats["sides"] % 100 == 0:
                stats["last_index"] = i - n
                Path(self.stats_dir, f"worker{w}.json").write_text(json.dumps(stats))
            while len(buf) >= self.buffer:
                yield buf.pop(rng.randrange(len(buf)))


def collate(recs: list[dict]) -> dict:
    """Stack records into numpy arrays. Batches cross the worker boundary as pickled numpy
    arrays, never as torch tensors: on macOS torch's default tensor sharing (file_system, via
    torch_shm_manager) stalled the first Experiment 1 launch after 900 steps and leaked shared
    memory (system free memory fell from 90% to 37%)."""
    return {k: np.stack([r[k] for r in recs]) for k in recs[0]}


def to_device(b: dict, dev) -> dict:
    o = {}
    for k, v in b.items():
        v = torch.from_numpy(v) if isinstance(v, np.ndarray) else v
        if k == "x":
            o[k] = v.to(dev, non_blocking=True).float()
        elif v.dtype == torch.bool or k in ("st_in", "family", "edge"):
            o[k] = v.to(dev)
        else:
            o[k] = v.to(dev).float()
    return o


def loader(base: int, workers: int, batch: int, stats_dir: str | None = None, prefetch: int = 4):
    from torch.utils.data import DataLoader
    return DataLoader(Stream(base, stats_dir), batch_size=batch, num_workers=workers, collate_fn=collate,
                      prefetch_factor=prefetch if workers else None, persistent_workers=bool(workers),
                      multiprocessing_context="spawn" if workers else None)


def geometry_abstained(stats_dir: str) -> dict:
    tot = {"sides": 0, "geometry_abstained": 0}
    for p in Path(stats_dir).glob("worker*.json"):
        d = json.loads(p.read_text())
        for k in tot:
            tot[k] += d.get(k, 0)
    return tot
