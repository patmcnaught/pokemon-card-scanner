#!/usr/bin/env python3
"""Re-ask the constrained candidate choice with another local model on recorded pools."""
import json, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.services.catalog_index import CatalogIndex
from app.services.local_vision import OllamaVisionIdentifier

import httpx
run, model = sys.argv[1], sys.argv[2]
max_edge = int(sys.argv[3]) if len(sys.argv) > 3 else 1024
rows = json.loads(Path(run).read_text())["rows"]
cat = CatalogIndex(ROOT / "data/catalog.db")
llm = OllamaVisionIdentifier(model=model, max_edge=max_edge, timeout=600)
deriv = ROOT / "data/benchmark2/deriv/r-vis-llm-calib"
right = wrong = none = 0; secs = []
choices = {}
for r in rows:
    sig = r.get("signals") or {}
    pool = (sig.get("numbered") or sig.get("corrected") or sig.get("named") or [])[:16]
    d = deriv / f"sim-{r['id']}"
    if len(pool) < 2 or not (d / "rec_card.jpg").exists() or "llm" not in sig:
        continue
    imgs = [d / "rec_card.jpg"] + ([d / "llm_bottom_sharp.png"] if (d / "llm_bottom_sharp.png").exists() else [])
    prods = [cat.get(p) for p in pool]
    opts = [f"{p.name} | {p.set_name} | #{p.number} | {p.rarity or ''} | {p.language}" for p in prods]
    t = time.time()
    try:
        idx, _ = llm.choose(imgs, opts)
    except Exception:
        idx = None
    secs.append(time.time() - t)
    choices[r["id"]] = prods[idx].product_id if idx is not None else None
    if idx is None:
        none += 1
    elif prods[idx].product_id == r["product_id"]:
        right += 1
    else:
        wrong += 1
n = right + wrong + none
ps = httpx.get("http://127.0.0.1:11434/api/ps").json().get("models", [])
mem = next((round(m["size_vram"] / 1e9, 1) for m in ps if m["name"] == model), None)
httpx.post("http://127.0.0.1:11434/api/generate", json={"model": model, "keep_alive": 0}, timeout=60)  # unload
out = ROOT / "data/benchmark2/results" / f"choices_{model.replace(':', '_')}_{max_edge}.json"
out.write_text(json.dumps(choices))
print(f"{model} (max_edge {max_edge}): pools {n}: right {right}, wrong {wrong}, cannot tell {none}; "
      f"mean {sum(secs)/max(1,len(secs)):.1f}s; resident {mem} GB")
