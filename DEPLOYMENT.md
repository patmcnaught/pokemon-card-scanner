# Deployment

Development setup. There is no production deployment yet, and nothing is installed as a service.

## Sol (application host)

```bash
cd ~/Projects/pokemon-card-scanner
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements-dev.txt
cp .env.example .env            # then fill in values; never commit .env
python -m app.catalog refresh   # TCGCSV catalog (English + Japanese) into data/tcgcsv (~10 min)
python -m app.services.catalog_index build   # data/catalog.db for identification (~2 s)
curl -sfo data/pokemon_species_names.csv -A pokemon-card-scanner https://raw.githubusercontent.com/PokeAPI/pokeapi/master/data/v2/csv/pokemon_species_names.csv
uv pip install --python .venv/bin/python pyobjc-framework-Vision   # Apple Vision OCR (macOS)
(cd web && npm ci && npm run build)
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 9000
.venv/bin/python -m pytest -q   # 130 tests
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
| `SCANNER_HOST`, `SCANNER_PORT`, `SCANNER_TOKEN` | | Windows scan server address and shared secret; with a token, Sol polls for finished batches |
| `AUTO_TRANSFER`, `TRANSFER_INTERVAL` | true, 60 | automatic pull of finished batches |
| `SCAN_DIR` | data/scans | where transferred batches live (originals, never modified) |
| `NAS_BACKUP_DIR` | unset | mounted NAS folder for verified copies of each batch (retries while offline) |
| `DUPLEX_FIRST_SIDE` | auto | `front`/`back`: which card face the scanner delivers first (set from the feed test) |
| `PAIRING_GEOMETRY` | off | `mirror`/`same` once calibrated |
| `PAIRING_AFTER_ANOMALY` | quarantine | `resync` re-pairs later sheets as uncertain |
| `ID_HIGH_VALUE_USD`, `LOW_VALUE_USD` | 20, 2 | qwen4 cross-check above; economic tie resolution below |
| `OLLAMA_NUM_CTX` | 8192 | keeps qwen4's memory use small |
| `PRICING_STRATEGY`, `SHIPPING_COST`, `SHIPPING_CHARGED`, `SUPPLIES_COST`, `MIN_NET`, `LOT_FLOOR` | balanced, 1.00, 0.00, 0.35, 1.00, 0.25 | liquidation economics (assumptions) |
| `PROCESSING_ENABLED` | true | background queue |

## Windows PC (scanner host)

Full procedure: WINDOWS_HANDOFF.md (install.ps1, diagnose.ps1, start.ps1/stop.ps1). Summary:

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
