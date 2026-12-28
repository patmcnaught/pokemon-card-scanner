#!/usr/bin/env python3
"""Re-ask the constrained candidate choice with another local model on recorded pools."""
import json, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.services.catalog_index import CatalogIndex
from app.services.local_vision import OllamaVisionIdentifier

run, model = sys.argv[1], sys.argv[2]
rows = json.loads(Path(run).read_text())["rows"]
cat = CatalogIndex(ROOT / "data/catalog.db")
llm = OllamaVisionIdentifier(model=model)
deriv = ROOT / "data/benchmark2/deriv/r-vis-llm-calib"
right = wrong = none = 0; secs = []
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
    if idx is None:
        none += 1
    elif prods[idx].product_id == r["product_id"]:
        right += 1
    else:
        wrong += 1
n = right + wrong + none
print(f"{model}: pools {n}: right {right}, wrong {wrong}, cannot tell {none}; mean {sum(secs)/max(1,len(secs)):.1f}s")
