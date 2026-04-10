# Pokemon Card Scanner

A local web app for batch-scanning Pokemon cards and exporting to TCGPlayer CSV format.

## Features

- **GPU-accelerated card recognition** using `pokemon-card-recognizer`
- **Claude Vision integration** for variant classification (holo/reverse holo/full art)
- **TCGCSV catalog** for accurate TCGPlayer product ID lookup
- **Grading assessment** (optional) for high-value cards
- **Bulk operations** - set condition, pricing, merge duplicates
- **TCGPlayer CSV export** ready for bulk inventory upload

## Requirements

- Python 3.10+
- Node.js 18+
- NVIDIA GPU with CUDA support (RTX 3080 Ti tested)
- Anthropic API key (for Claude Vision)

## Setup

### 1. Clone and enter the project

```bash
cd ~/projects/pokemon-card-scanner
```

### 2. Create .env file

```bash
cp .env.example .env
# Edit .env and add your ANTHROPIC_API_KEY
```

### 3. Download the TCGCSV catalog

This downloads all Pokemon sets and product data from TCGCSV (~5-10 minutes):

```bash
source .venv/bin/activate
python -m app.catalog refresh
```

### 4. Build the frontend

```bash
cd web
npm install
npm run build
cd ..
```

### 5. Run the server

```bash
./run.sh
# Or manually:
source .venv/bin/activate
python -m uvicorn app.main:app --host 0.0.0.0 --port 9000
```

Open http://localhost:9000 (or http://media01:9000 over Tailscale).

## Development

Run backend and frontend separately for hot reloading:

**Terminal 1 - Backend:**
```bash
source .venv/bin/activate
python -m uvicorn app.main:app --host 0.0.0.0 --port 9000 --reload
```

**Terminal 2 - Frontend:**
```bash
cd web
npm run dev
```

Frontend runs on http://localhost:5173 and proxies API calls to :9000.

## Scanner Setup (USB Passthrough)

To use direct scanning from the Fujitsu FI-7160:

1. **Proxmox USB passthrough**: Add the scanner USB device to the VM
2. **Install SANE**:
   ```bash
   sudo apt install libsane-dev sane-utils
   pip install python-sane
   ```
3. **Verify scanner detected**:
   ```bash
   scanimage -L
   ```

## Usage

1. **Scan cards** using VueScan on the Mac Mini (or direct SANE scanning)
2. **Enter the folder path** containing your scanned JPGs
3. **Processing** identifies each card using GPU recognizer + Claude Vision
4. **Review** matches, adjust condition/quantity/price as needed
5. **Export CSV** for TCGPlayer bulk upload

## Configuration

Environment variables (in `.env`):

| Variable | Default | Description |
|----------|---------|-------------|
| `ANTHROPIC_API_KEY` | (required) | Claude API key |
| `CLAUDE_MODEL` | `claude-sonnet-4-5-20241022` | Claude model for vision |
| `PORT` | `9000` | Server port |
| `DEFAULT_CONDITION` | `NM` | Default card condition |
| `PRICE_PERCENT` | `90` | Default % of market price |
| `GRADING_VALUE_THRESHOLD` | `25.00` | Min value for grading check |

## Architecture

```
FastAPI Backend (:9000)
├── Card Recognizer (GPU, free)
├── Claude Vision (variant detection, ~$0.005/card)
├── TCGCSV Catalog (TCGPlayer product IDs)
└── SANE Scanner (optional direct scanning)

React Frontend
├── Folder selection / Scanner control
├── Processing progress (SSE)
├── Card review grid
├── Bulk operations
└── CSV export
```

## API Endpoints

- `POST /api/sessions` - Create new session
- `GET /api/sessions/{id}` - Get session state
- `GET /api/sessions/{id}/events` - SSE processing stream
- `POST /api/sessions/{id}/process` - Start processing
- `PATCH /api/sessions/{id}/cards/{card_id}` - Update card
- `POST /api/sessions/{id}/bulk` - Bulk update
- `POST /api/sessions/{id}/merge-duplicates` - Merge duplicates
- `POST /api/sessions/{id}/export` - Export CSV
- `GET /api/scanner/status` - Scanner status
- `POST /api/scanner/scan` - Start scanning (SSE)

## Cost Estimate

Claude Vision costs ~$0.005 per card for variant detection.

| Cards | API Cost |
|-------|----------|
| 100 | ~$0.50 |
| 500 | ~$2.50 |
| 1000 | ~$5.00 |

Grading assessment adds another ~$0.005 per qualifying card (value > threshold).
