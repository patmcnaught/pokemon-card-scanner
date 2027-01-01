"""Summarize runs.jsonl from a run folder: one row per job (template, status, tokens, seconds, tok/s, proposal
path), plus totals. usage: collect.py RUN_DIR [--paths]"""
import json, pathlib, sys

d = pathlib.Path(sys.argv[1])
rows, tot = [], {"prompt": 0, "gen": 0, "inf_s": 0.0, "wall_s": 0}
for line in (d / "runs.jsonl").read_text().splitlines():
    j = json.loads(line)
    try:
        r = json.loads(j["r"])
    except ValueError:
        r = {"status": "client_error: " + j["r"][:80]}
    if "prompt_tokens" not in r and r.get("id"):               # failed job: read counters from result.json
        res = json.loads((d / "runs" / r["id"] / "result.json").read_text()).get("result") or {}
        r.update(prompt_tokens=res.get("prompt_tokens", 0), generated_tokens=res.get("generated_tokens", 0),
                 inference_seconds=res.get("inference_seconds", 0), retries=res.get("retry_count"))
    prop = ""
    if r.get("files"):
        prop = str(d / "runs" / r["id"] / "proposed" / r["files"][0])
    rows.append((j["template"], r.get("status", "?"), r.get("prompt_tokens", 0), r.get("generated_tokens", 0),
                 r.get("inference_seconds", 0), r.get("gen_tokens_per_s", ""), r.get("retries", ""), j["wall_s"], prop))
    tot["prompt"] += r.get("prompt_tokens", 0) or 0
    tot["gen"] += r.get("generated_tokens", 0) or 0
    tot["inf_s"] += r.get("inference_seconds", 0) or 0
    tot["wall_s"] += j["wall_s"]
print("template|status|prompt|gen|inf_s|tok/s|retries|wall_s")
for r in rows:
    print("|".join(str(x) for x in r[:8]))
print("TOTAL", json.dumps({k: round(v, 1) for k, v in tot.items()}), "jobs", len(rows))
if "--paths" in sys.argv:
    for r in rows:
        print(r[0], r[8])
