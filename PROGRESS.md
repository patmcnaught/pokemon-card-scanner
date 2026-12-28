> **Historical.** Describes an earlier design and host. Current state: PROJECT_STATUS.md, ARCHITECTURE.md.

# Pokemon Card Scanner - Development Progress

## Overview

A local web app for batch-scanning Pokemon cards and exporting to TCGPlayer CSV format. Built with FastAPI backend and React frontend.

## Architecture

```
├── app/                    # FastAPI backend
│   ├── main.py            # App entry point, lifespan, routes
│   ├── models/            # Pydantic models
│   │   ├── card.py        # Card, Identification, Condition, Language, Centering
│   │   ├── catalog.py     # CatalogEntry
│   │   └── session.py     # Session, BulkSettings
│   ├── routers/
│   │   ├── sessions.py    # Session CRUD, card processing, export
│   │   ├── scanner.py     # SANE scanner integration
│   │   └── catalog.py     # Card search API
│   └── services/
│       ├── catalog.py     # TCGCSV catalog lookup
│       ├── claude_vision.py    # Claude API for card ID + variant detection
│       ├── identifier.py  # Hybrid identification pipeline
│       ├── image_processing.py # OpenCV card detection, centering analysis
│       └── database.py    # SQLite persistence
├── web/                   # React frontend (Vite + TypeScript)
│   └── src/
│       ├── App.tsx        # Main UI components
│       ├── App.css        # Premium collector theme
│       ├── api.ts         # API client
│       └── types.ts       # TypeScript interfaces
└── data/
    ├── tcgcsv/            # TCGPlayer catalog data
    └── scanner.db         # SQLite database
```

## Features Implemented

### Card Identification
- **Claude Vision API** - Primary identification using claude-sonnet-4-5
  - Extracts: card name, set code, number, variant, HP, language
  - Variant detection: normal, holo, reverse_holo, full_art, secret_rare
  - Language detection: English, Japanese, Korean, Chinese, German, French, Italian, Spanish, Portuguese

### Catalog Matching
- **TCGCSV Integration** - Local catalog from TCGPlayer data
  - 392 Pokemon sets loaded
  - Lookup by set name + card number + variant
  - Returns product_id, market_price, rarity

### Manual Card Search
- Search endpoint: `GET /api/catalog/search?q=pikachu`
- Frontend modal for manually selecting cards when auto-ID fails
- Assigns product_id and updates card status to "matched"

### Centering Analysis (OpenCV)
- Measures border widths on all 4 sides
- Calculates L/R and T/B ratios (e.g., "55/45")
- Estimates PSA grade eligibility:
  - ≤5% deviation → PSA 10 eligible
  - ≤10% deviation → PSA 9 eligible
  - ≤15% deviation → PSA 8 range
  - ≤20% deviation → PSA 7 range

### Image Processing
- Auto-rotation (scanner produces upside-down images)
- Card detection and perspective correction
- Brightness/contrast enhancement
- JPEG output for web display

### Session Management
- SQLite persistence for sessions and cards
- Session history view
- Gallery of scanned batches
- Delete sessions/batches

### Export
- TCGPlayer bulk CSV format
- Columns: TCGplayer Id, Product Line, Set Name, Product Name, Number, Rarity, Condition, Language, Quantity, Price

## Data Model

### Card
```python
Card:
  id: str
  filename: str
  path: str
  status: pending | identifying | matched | review | error
  identification: Identification | null
  catalog_entry: CatalogEntry | null
  condition: NM | LP | MP | HP | DMG
  quantity: int
  price_cents: int | null
  centering: CenteringAnalysis | null
  language: English | Japanese | Korean | ...
```

### Identification
```python
Identification:
  name: str           # "Pikachu"
  set_name: str       # "SVI" or "Scarlet & Violet"
  number: str         # "025/198"
  variant: normal | holo | reverse_holo | full_art | secret_rare
  language: English | Japanese | ...
  confidence: high | medium | low
  source: "claude"
```

### CenteringAnalysis
```python
CenteringAnalysis:
  left_right: "55/45"
  top_bottom: "50/50"
  left_pct: 55
  right_pct: 45
  top_pct: 50
  bottom_pct: 50
  grade_estimate: "PSA 10 eligible"
```

## API Endpoints

### Sessions
- `GET /api/sessions` - List all sessions
- `POST /api/sessions` - Create session from folder path
- `GET /api/sessions/{id}` - Get session with cards
- `DELETE /api/sessions/{id}` - Delete session
- `GET /api/sessions/{id}/events` - SSE stream for processing
- `PATCH /api/sessions/{id}/cards/{card_id}` - Update card (condition, price, product_id)
- `POST /api/sessions/{id}/export` - Download TCGPlayer CSV

### Catalog
- `GET /api/catalog/search?q=pikachu&limit=50` - Search cards
- `GET /api/catalog/sets` - List all sets

### Scanner
- `GET /api/scanner/status` - Check scanner availability
- `GET /api/scanner/batches` - List scanned batches
- `DELETE /api/scanner/batches/{id}` - Delete batch

## UI Features

- **Premium collector theme** - Dark navy with gold accents
- **Typography** - Space Grotesk display font
- **Card grid** - Status indicators (green=matched, yellow=review, red=error)
- **Expanded card view** - Condition, quantity, price editing
- **Centering display** - Color-coded L/R and T/B ratios with PSA estimate
- **Language badge** - Shows non-English languages
- **Search modal** - Manual card lookup with results list
- **History view** - Past sessions with stats
- **Gallery view** - Browse scanned batches

## Known Issues / TODO

### Scanner Issues
- Scans coming out incorrectly (user reports)
- Need alternative input method

### Needed: Photo Upload
- Allow uploading photos instead of scanner-only
- Mobile camera capture support
- Drag-and-drop upload zone

### Future Enhancements
- Batch queue for high volume
- Parallel processing option
- Better centering algorithm (detect actual card art border, not just color transition)
- Corner/edge wear detection (ML model needed)

## Running the App

```bash
# Backend
cd pokemon-card-scanner
source .venv/bin/activate
python -m uvicorn app.main:app --host 0.0.0.0 --port 9000

# Frontend dev (optional)
cd web
npm run dev

# Build frontend
cd web
npm run build
```

Access at: http://localhost:9000

## Environment Variables

```
ANTHROPIC_API_KEY=sk-ant-...   # Required for Claude Vision
CLAUDE_MODEL=claude-sonnet-4-5  # Model to use
GRADING_VALUE_THRESHOLD=25.0    # Min value for grading analysis
DEFAULT_CONDITION=NM
PRICE_PERCENT=90                # Default % of market price
```
