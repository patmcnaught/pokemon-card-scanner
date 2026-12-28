# Deployment

Development setup. There is no production deployment yet, and nothing is installed as a service.

## Sol (application host)

```bash
cd ~/Projects/pokemon-card-scanner
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements-dev.txt
cp .env.example .env            # then fill in values; never commit .env
python -m app.catalog refresh   # downloads the TCGCSV catalog into data/tcgcsv (not yet run on Sol)
(cd web && npm ci && npm run build)
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 9000
.venv/bin/python -m pytest -q   # 59 tests
```

Data lives in `data/` (SQLite `data/scanner.db`, catalog, scans). It is gitignored. The DB is copied to `scanner.db.bak-<timestamp>` automatically before a schema migration.

Exposure: the main app has no authentication yet. Bind to 127.0.0.1 (as above) or only on a trusted LAN until auth lands (ROADMAP).

### Settings that matter for safety and cost

| Setting | Default | Meaning |
|---|---|---|
| `CLOUD_AI_ENABLED` | false | Claude is never called unless true (and `ANTHROPIC_API_KEY` is set) |
| `LOCAL_VISION_ENABLED` | true | Use Ollama on Sol for card reading |
| `LOCAL_VISION_MODEL` | qwen4:35b-a3b-nvfp4 | Must report `vision` in `ollama show` |
| `OLLAMA_MAX_CONCURRENCY` | 1 | Sol's Ollama is shared with other workloads |
| `EBAY_ENV` | sandbox | `sandbox` or `production` |
| `EBAY_ALLOW_PRODUCTION` | unset | Must be `true` for any production publish, reprice or end |
| `EBAY_FVF_PERCENT`, `EBAY_PER_ORDER_FEE` | 13.25, 0.40 | Fee assumptions for the confirmation screen; not verified current fees |
| `SCANNER_HOST`, `SCANNER_PORT`, `SCANNER_TOKEN` | | Windows scan server address and shared secret |

## Windows PC (scanner host)

Requirements: Python 3.10+, PaperStream IP (TWAIN) driver, fi-7160 on USB.

```powershell
cd windows-scanner
python -m venv venv; .\venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:SCANNER_TOKEN = "<same long random value as Sol's .env>"
$env:SCAN_OUTPUT_DIR = "$HOME\PokemonScans"   # default; not TEMP
python scan_server.py
```

Run it by hand when scanning; do not install it as a service or startup task (gaming PC). Firewall: allow TCP 8080 inbound from Sol only. Ask before changing firewall rules on this PC.

Scan flow: Sol `POST /api/scanner/scan` (dpi 300 or 600) starts a batch; `POST /api/scanner/transfer` pulls finished batches into Sol's scan folder; create a session from the batch folder (`POST /api/sessions` with `folder`). Batches stay on the Windows PC until deleted by hand.

## Backups

Not automated yet (ROADMAP). Manual: stop the app, copy `data/scanner.db` and the scans folder to the NAS.
