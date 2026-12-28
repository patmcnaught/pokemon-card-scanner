> **Historical.** Describes an earlier design and host. Current state: PROJECT_STATUS.md, ARCHITECTURE.md.

# Pokemon Card Scanner — Project Brief & Handoff

> **You are picking this project up mid-design.** A previous Claude Code session running on a sibling VM (`clawbot`) did the scoping, research, and environment audit. Your job is to **build the thing**. This document captures every decision and finding so you don't have to redo any of it.
>
> **Read this entire file before touching anything.** Verify the environment (§4) before you start writing code. Ask the user the open questions in §7 before finalizing choices.

---

## 1. What we're building

A local web app that ingests folders of pre-scanned Pokémon card JPGs (300 DPI, duplex, output by a Fujitsu FI-7160 auto-feed scanner on the user's Mac Mini) and produces a CSV ready for TCGPlayer bulk inventory upload.

### User flow
1. User scans a batch of cards with the FI-7160 on the Mac Mini. VueScan writes JPGs to a folder (naming convention: `card-001-front.jpg`, `card-001-back.jpg`).
2. Scans arrive on this machine (`media01`) over Tailscale — mechanism to be decided with the user (see §7).
3. App identifies each card's name, set, number, and variant (normal / holo / reverse_holo / full_art / secret_rare / other).
4. App looks up the real TCGplayer product ID from a local catalog mirror (TCGCSV).
5. User reviews matches in a web UI, corrects mistakes, applies condition + pricing.
6. App exports a CSV in TCGPlayer's bulk import format.

### Why this instead of TCGPlayer's own tool
TCGPlayer Scan & Identify is gated behind Pro Seller. The user wants the same workflow without the paywall, using hardware they already own (FI-7160 + this GPU box).

---

## 2. Stack (already decided — don't re-litigate)

| Layer | Choice | Why |
|---|---|---|
| **ID primary** | `pokemon-card-recognizer` Python library, GPU-accelerated via the local 3080 Ti | Free, fast on CUDA, no per-card cost, mature |
| **ID fallback + variant detection** | Claude Vision (`claude-sonnet-4-5`) via Anthropic Python SDK | Recognizer can't distinguish normal/holo/reverse holo. Claude can. Used only for variant classification and low-confidence cases. |
| **Catalog / TCGplayer Id lookup** | [TCGCSV](https://tcgcsv.com) — free TCGplayer catalog mirror with real `productId` | The official Pokémon TCG API does NOT expose `tcgplayer.productId`. TCGCSV does. This is the only reliable way to populate the CSV's most important column. |
| **Backend** | Python + FastAPI + Uvicorn | Native to the recognizer library; clean async; serves frontend in prod |
| **Frontend** | React + Vite (TypeScript) | User preference; fast dev loop; no SSR needed for a localhost app |
| **Session state** | In-memory only, per session | User explicitly out-of-scope'd persistence. CSV is the artifact. |
| **Package manager (JS)** | `npm` | Default; user hasn't asked for bun/pnpm |
| **Python env** | `venv` in the project directory | Simple, isolated, no conda/uv/poetry needed |

### What we explicitly rejected and why
- **Node.js backend**: The original brief asked for Node, but the identifier library is Python-native. Running it as a Python subprocess from a Node parent was deemed worse than just making the whole backend Python. User accepted.
- **CPU-only recognizer**: Too slow on this VM's vCPUs. GPU passthrough is the whole reason this runs on media01.
- **TCGPlayer Scan & Identify**: Confirmed Pro Seller gated. Not an option for free-tier sellers.
- **pokemon-card-recognizer alone, no Claude**: It doesn't distinguish variants, which TCGPlayer pricing depends on. The hybrid approach is intentional.
- **Persistent DB**: Out of scope. User wants CSV → done.

---

## 3. Architecture

```
┌──────────────────────────────┐
│  Mac Mini @ 100.67.182.121   │
│  Tailscale: patricks-mac-mini│
│  ┌────────────────────────┐  │
│  │ Fujitsu FI-7160 + Vue  │  │
│  │ Scan → ./scans/*.jpg   │  │
│  └────────────────────────┘  │
└─────────┬────────────────────┘
          │ Tailscale (Syncthing / SMB / rsync — TBD with user, §7)
          ▼
┌──────────────────────────────┐
│  media01 (you are here)      │
│  Tailscale: media01          │
│  Ubuntu, RTX 3080 Ti         │
│                              │
│  ┌────────────────────────┐  │
│  │ FastAPI backend :8000  │  │
│  │  ├─ RecognizerID (GPU) │  │
│  │  ├─ ClaudeVisionID     │  │
│  │  ├─ HybridID (default) │  │
│  │  ├─ TCGCSV catalog     │  │
│  │  ├─ Session store      │  │
│  │  └─ CSV exporter       │  │
│  ├────────────────────────┤  │
│  │ React/Vite frontend    │  │
│  │ (served by FastAPI in  │  │
│  │  prod; Vite dev server │  │
│  │  in dev)               │  │
│  └────────────────────────┘  │
└──────────────────────────────┘
           ▲
           │ Browser over Tailscale
           │ (e.g., http://media01:8000)
    User's laptop / Mac Mini
```

One machine, one process, one port. Nothing fancy.

---

## 4. Environment verification — DO THIS FIRST

The previous session audited `proxmox01` (the hypervisor) in detail but **could not get inside `media01`**. You're the first session running here. Verify the following before doing ANYTHING else. If any check fails, stop and report to the user — do not attempt driver installs or reboots on your own.

```bash
# GPU driver + CUDA runtime
nvidia-smi                    # must show RTX 3080 Ti, no errors
nvcc --version 2>/dev/null    # optional; torch ships its own CUDA runtime

# Python
python3 --version             # need 3.10 or 3.11 ideally
python3 -m pip --version      # if missing: sudo apt install python3-pip python3-venv
python3 -m venv --help >/dev/null && echo "venv OK"

# Docker (already in use for Plex/arr stack — DO NOT disrupt)
docker ps                     # see what's running

# Networking
ip -4 addr                    # confirm LAN IP
which tailscale               # probably NOT installed yet — step 2 installs it

# Disk
df -h ~
```

### Known hardware/config (from the proxmox01 audit)
- **VMID**: 100
- **Name**: `media01`
- **vCPU**: 8 cores, 1 socket, `cpu: host` (AMD Ryzen 7 5800X3D features passed through)
- **RAM**: 16 GB
- **Disks**:
  - `virtio0` — 128 GB OS disk on local-lvm (`vm-100-disk-1`)
  - `virtio1` — **passed-through 1 TB SATA SSD** (`WDC_WDS100T2B0B-00YS70_1818A5800554`). **This is the media library. Do not format, mount anywhere it isn't already mounted, or touch its contents.**
- **PCI passthrough**: `hostpci0: 0000:09:00,pcie=1,x-vga=1` — full 3080 Ti + HDMI audio, as primary display
- **Firmware**: OVMF (UEFI), q35 chipset
- **Install ISO still attached**: `ubuntu-22.04.5-live-server-amd64.iso` on ide2 (probably the install media, can ignore)

### Existing workloads on this VM (from snapshot names — verify with `docker ps`)
- Plex
- Jellyfin
- The *arr suite (sonarr, radarr, prowlarr, etc.)
- NVENC hardware transcoding via the 3080 Ti

**These must keep working.** The Pokemon scanner is an additional service, not a replacement. Coexistence notes:
- Plex uses the GPU's NVENC encoder blocks. The recognizer uses CUDA compute. Different silicon, rarely conflict.
- Keep the recognizer service idle when not processing. Don't pre-load every set's reference hashes at boot.
- Cap FastAPI to 1 or 2 workers — this is a single-user app.
- Don't `apt upgrade` the whole box; targeted installs only.

---

## 5. What's already done (context — don't redo)

- ✅ Tailscale tailnet exists, owned by `patmcnaught@`. Current nodes:
  - `clawbot` (100.79.220.126) — Linux VM where the previous session ran
  - `proxmox01` (100.90.155.64) — Proxmox host, `tailscale up --ssh` enabled
  - `patricks-mac-mini` (100.67.182.121) — Mac Mini with the FI-7160
  - `iphone183` — user's phone
  - **`media01`** — will be added by step 2 below
- ✅ Host audit complete. Proxmox 9.1.4 on Debian 13, kernel 6.17.4-2-pve. AMD-V + IOMMU enabled. 700+ GB free on `local-lvm`. 24 GB RAM free on host.
- ✅ GPU passthrough infrastructure is set up at the Proxmox level: `vfio.conf` binds `10de:2208,10de:1aef`, `blacklist-nvidia.conf` blacklists nouveau/nvidia, IOMMU on (`amd_iommu=on iommu=pt`), vfio modules loaded.
- ✅ The 3080 Ti is currently attached to `media01` via `hostpci0: 0000:09:00,pcie=1,x-vga=1`. No Proxmox host changes needed.
- ✅ Decision: hybrid recognizer + Claude Vision + TCGCSV, all running on media01.
- ✅ User chose React/Vite for the UI and has both an `ANTHROPIC_API_KEY` and a `POKEMONTCG_IO_API_KEY`.
- ✅ A plan file exists at `/home/patrickplex/.claude/plans/fluttering-baking-robin.md` on clawbot (probably empty — the plan is in this document instead).

---

## 6. Build steps — ordered

Each step is small and independently verifiable. Don't skip ahead.

### Step 1 — Verify environment
Run the checks in §4. If anything fails, stop and report.

### Step 2 — Install Tailscale on media01
```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --ssh
```
Visit the auth URL it prints. Use the same account that owns `clawbot` and `proxmox01` (`patmcnaught@`). After this, `media01` should appear in `tailscale status` from any tailnet node.

### Step 3 — Create the project
```bash
mkdir -p ~/projects/pokemon-card-scanner
cd ~/projects/pokemon-card-scanner
git init
mv ~/pokemon-scanner-brief.md ./BRIEF.md    # adjust path if you placed this brief elsewhere
```
Create `.gitignore`:
```
.venv/
node_modules/
.env
data/tcgcsv/
*.pyc
__pycache__/
dist/
build/
```
Create `.env.example`:
```
ANTHROPIC_API_KEY=sk-ant-...
POKEMONTCG_IO_API_KEY=...
SCANS_DIR=/srv/scans
CLAUDE_MODEL=claude-sonnet-4-5
HOST=0.0.0.0
PORT=8000
```
Ask the user to populate `.env` with their real keys. Never commit it.

### Step 4 — Python environment
```bash
sudo apt update
sudo apt install -y python3-pip python3-venv
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip wheel

# Core server deps
pip install fastapi "uvicorn[standard]" python-multipart python-dotenv \
            httpx pillow anthropic pydantic

# PyTorch with CUDA (match whatever CUDA version nvidia-smi shows;
# cu121 is a safe default for a recent driver)
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121

# Verify GPU is visible to torch
python3 -c "import torch; print('cuda:', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'N/A')"

# Recognizer — install AFTER torch so it uses the CUDA build
pip install pokemon-card-recognizer
```
If `torch.cuda.is_available()` is False, stop and investigate — do not proceed.

### Step 5 — Download the TCGCSV Pokemon catalog
Endpoints to explore (verify by hitting them in a browser first):
- `https://tcgcsv.com/tcgplayer/3/groups` — lists Pokemon sets (categoryId 3 = Pokemon). Each group has `groupId`, `name`, `abbreviation`, etc. The `name` here is the set name that should match what we identify.
- `https://tcgcsv.com/tcgplayer/3/<groupId>/ProductsAndPrices.csv` — per-set products with real `productId`, card name, number, rarity, and pricing.

Build a loader at `app/catalog.py`:
```python
class TCGCatalog:
    def refresh(self) -> None: ...          # downloads groups + all product CSVs into data/tcgcsv/
    def find(self, set_name: str, number: str) -> Optional[CatalogEntry]: ...
    # CatalogEntry has: productId, setName, productName, number, rarity, marketPrice
```
Normalize set names aggressively (lowercase, strip punctuation) because identification output won't match catalog formatting exactly. Keep a small alias map for known mismatches. Number matching should be flexible too (`"125/197"` vs `"125"`).

Cache the catalog on disk under `data/tcgcsv/`. Add a refresh command the user can run manually (`python -m app.catalog refresh`).

### Step 6 — Identifier service
File: `app/identify.py`

```python
from typing import Protocol, Literal, TypedDict
from pathlib import Path

Variant = Literal["normal", "holo", "reverse_holo", "full_art", "secret_rare", "other"]

class Identification(TypedDict):
    name: str
    set: str
    number: str
    variant: Variant
    hp: str | None
    confidence: Literal["high", "medium", "low"]
    source: Literal["recognizer", "claude", "hybrid"]

class Identifier(Protocol):
    def identify(self, image_path: Path) -> Identification: ...

class RecognizerIdentifier: ...     # uses pokemon-card-recognizer
class ClaudeVisionIdentifier: ...   # uses claude-sonnet-4-5
class HybridIdentifier: ...         # recognizer first, Claude for variant + low-confidence fallback
```

The `HybridIdentifier` is the default. Flow:
1. Run recognizer to get `name`, `set`, `number`. Note the recognizer's internal confidence if available.
2. If confidence is low OR the catalog lookup fails, fall back to a full Claude Vision call.
3. Otherwise, make a small Claude Vision call asking ONLY about variant (cheaper than a full ID).

Load the recognizer once at app startup (it takes a moment to initialize). Use `CardRecognizer(mode=OperatingMode.SINGLE_IMAGE, set_name="master")` for all-sets support, or `IMAGE_DIR` if you want to batch. Start with single-image; batch later if throughput is poor.

#### Claude Vision: full-ID prompt (low-confidence fallback)
Send the image as base64, media_type `image/jpeg`. The card scans are ~750×1050 px so no resizing needed. Prompt:

```
Look at this Pokémon card scan. Extract these fields exactly as printed:
1. Card name (e.g. "Charizard ex")
2. Set name (e.g. "Obsidian Flames")
3. Card number (e.g. "125/197")
4. Variant: normal, holo, reverse_holo, full_art, secret_rare, or other
5. HP if visible

Respond with JSON only:
{"name": "", "set": "", "number": "", "variant": "", "hp": "", "confidence": "high"}
```

#### Claude Vision: variant-only prompt (fast path)
```
This Pokémon card was already identified as "{name}" from "{set}" number {number}.
Classify the printing variant only:
- normal: no holofoil
- holo: holofoil on the artwork
- reverse_holo: holofoil on the card body, not the artwork
- full_art: full-bleed art spanning the whole card
- secret_rare: number exceeds the set size (e.g. 200/197) with special treatment
- other: anything else

Respond with JSON only: {"variant": "...", "confidence": "high|medium|low"}
```

### Step 7 — FastAPI backend
File: `app/main.py`

```python
# Endpoints
POST   /api/sessions                       # body: {folder: str} -> {session_id, total}
GET    /api/sessions/{sid}                 # full session state
GET    /api/sessions/{sid}/events          # SSE stream of per-card progress
GET    /api/sessions/{sid}/cards/{cid}/image  # serves original JPG
PATCH  /api/sessions/{sid}/cards/{cid}     # user edits (identification, condition, quantity, price)
POST   /api/sessions/{sid}/bulk            # body: {condition?, priceMode?, pricePercent?} → apply to all
POST   /api/sessions/{sid}/merge-duplicates
POST   /api/sessions/{sid}/export          # returns the CSV as a file download
```

Session state model:
```python
class Card:
    id: str
    filename: str
    path: Path
    status: Literal["pending", "identifying", "matched", "error"]
    identification: Identification | None
    catalog: CatalogEntry | None
    condition: Literal["NM", "LP", "MP", "HP", "DMG"]
    quantity: int
    price_cents: int | None
    error: str | None

class Session:
    id: str
    folder: Path
    cards: list[Card]
    bulk_defaults: BulkSettings
```

Concurrency: process cards with a small asyncio worker pool (4 by default). Recognizer calls are sync → run them in a ThreadPoolExecutor. Claude calls are async (use `anthropic.AsyncAnthropic`).

Serve the frontend build from FastAPI with `StaticFiles` mounted at `/`. In development, run Vite on :5173 and proxy `/api` to :8000.

### Step 8 — React/Vite frontend
```bash
npm create vite@latest web -- --template react-ts
cd web
npm install
npm install @tanstack/react-query
```
Pages/components:
- **FolderSelect** — text input for absolute path (default from `SCANS_DIR`), validate button, shows file count before processing
- **Processing** — progress bar + live card thumbnails as they come in via SSE
- **Review** — grid of cards, each with: thumbnail, editable identification fields, confidence badge, condition dropdown, quantity stepper, optional per-card price override
- **BulkBar** — "set all to NM", "price = 85% of market", "merge duplicates", "clear errors"
- **Export** — shows final row count + warnings (missing TCGplayer Ids, blank conditions), then "Download CSV" button

Use React Query for server state. Keep styling minimal — it's a single-user tool on localhost.

### Step 9 — TCGPlayer CSV format
TCGPlayer's bulk import expects these columns in this order:
```
TCGplayer Id,Product Line,Set Name,Product Name,Title,Number,Rarity,Condition,TCG Market Price,TCG Direct Low,TCG Low Price With Shipping,TCG Low Price,Total Quantity,Add to Quantity,TCG Marketplace Price,Photo URL
```

Must populate (rest can be blank or 0):
- **TCGplayer Id** — integer from TCGCSV. **Most important column.** If blank, the row may fail the import.
- **Product Line** — always `Pokemon`
- **Set Name** — from TCGCSV (exact string)
- **Product Name** — from TCGCSV (may include variant suffix like `Charizard ex - 125/197 (Reverse Holofoil)` — let the catalog decide)
- **Number** — e.g. `125/197`
- **Rarity** — from TCGCSV
- **Condition** — one of `Near Mint`, `Lightly Played`, `Moderately Played`, `Heavily Played`, `Damaged`
- **Add to Quantity** — integer (use this, not `Total Quantity`)
- **TCG Marketplace Price** — decimal with 2 places (e.g. `12.99`)

Condition code mapping (UI → CSV):
```
NM → Near Mint
LP → Lightly Played
MP → Moderately Played
HP → Heavily Played
DMG → Damaged
```

### Step 10 — Scan delivery from Mac Mini (discuss with user first)
The Mac Mini (`patricks-mac-mini`, 100.67.182.121) holds the fresh scans. Get them to a known directory on this box (`$SCANS_DIR`, default `/srv/scans`). Options to offer the user:

- **Syncthing** — install on both boxes, configure a shared folder, scans appear automatically. Best long-term. Set-and-forget.
- **Tailscale SMB mount** — Mac Mini enables File Sharing on the `Scans` folder; this box mounts it via `//100.67.182.121/Scans` (`mount -t cifs` or `systemd-mount`). Zero install.
- **rsync over Tailscale SSH** — `rsync -av patmcnaught@100.67.182.121:Scans/ /srv/scans/`. Run manually after each scan session, or cron it.
- **Upload via the UI** — last resort. Browser `webkitdirectory` picker, uploads to the backend. Works from any machine but slow for bulk.

### Step 11 — End-to-end test
- Ask the user to place a small test folder of 5–20 scans
- Run the full pipeline: select folder → process → review → adjust → export
- Open the CSV and sanity-check columns
- Ideally, run it through TCGPlayer's own CSV preview (without committing to import) to confirm format

---

## 7. Open questions — ask the user before finalizing

1. **Scan delivery**: Syncthing, SMB mount, rsync, or browser upload? (§10)
2. **Default condition**: Probably `Near Mint` (most binder pulls). Confirm.
3. **Default pricing strategy**: Fixed value? % of TCG market price (if so, what %)? Manual per-card? All three with a UI toggle?
4. **Duplicate merging**: Auto-merge `(set, number, variant, condition)` matches into single rows with summed quantities? Defaulting to "yes" unless told otherwise.
5. **Front/back pairing**: Previous session tentatively chose "fronts only" (back scans ignored for identification). Confirm. Filename convention is `card-001-front.jpg` / `card-001-back.jpg`. App should detect and skip `-back` files.
6. **Project location**: Defaulted to `~/projects/pokemon-card-scanner`. Confirm — maybe `/opt/pokemon-card-scanner` or `/srv/pokemon-card-scanner` fits media01's conventions better.
7. **Port**: Defaulted `:8000`. Make sure it doesn't clash with Plex (32400), Jellyfin (8096), or any arr services.

---

## 8. Critical technical caveats (don't rediscover these)

### Pokémon TCG API does NOT expose `tcgplayer.productId`
The `api.pokemontcg.io` card object has a `tcgplayer` field with `url`, `updatedAt`, and `prices` only — **no productId**. The URL points to `https://prices.pokemontcg.io/tcgplayer/<set-id>-<number>`, which is NOT a TCGPlayer product page. This is why TCGCSV is required. Don't bother trying to parse the URL — use TCGCSV.

You can still use the Pokémon TCG API for secondary data (rarity, HP, images, official set listings) but the productId MUST come from TCGCSV.

### `pokemon-card-recognizer` doesn't classify variants
The library outputs `name`, `set`, `number`. It does NOT distinguish normal vs. holo vs. reverse holo vs. full art. For TCGPlayer pricing this matters a lot — a reverse holo Charizard and a normal Charizard are different SKUs at different prices. The hybrid design calls Claude Vision for variant classification as a cheap follow-up step.

### Image sizing for Claude Vision
A 300 DPI scan of a standard 2.5"×3.5" card is roughly 750×1050 px. Claude resizes images whose long edge exceeds 1568 px; our scans are below that so no client-side resize needed. Cost at `claude-sonnet-4-5` is roughly $0.005 per image (~1590 input tokens at $3/M). For a 500-card scanning session with the hybrid path making ~1 Claude call per card (variant only, short prompt), expect ~$2–3 total.

### Don't mass-install NVIDIA drivers
This VM already has working GPU passthrough with nvidia-smi verified (per snapshot names `gpu-working-clean`). **Don't reinstall drivers.** If `nvidia-smi` works, the driver stack is fine. Just add the PyTorch CUDA wheel on top.

### Don't break Plex/arr
Check `docker ps` before touching anything that affects GPU state or networking. The recognizer should live in the host OS (inside the venv), not a separate container competing for GPU device access.

### TCGPlayer Scan & Identify is Pro Seller only (confirmed)
Don't suggest it to the user as an alternative. They specifically want to avoid the paywall.

---

## 9. Previous session contact

If anything in this brief is unclear, the previous session can be reached via Tailscale SSH:
```bash
tailscale ssh patrickplex@clawbot
```
That session's state is preserved in the Claude Code conversation history at `/home/patrickplex/.claude/projects/-home-patrickplex/`. It ran the host audit and wrote this brief, so it has full context on why each decision was made.

---

## 10. References

- [Pokémon TCG API docs](https://docs.pokemontcg.io) — free catalog API, cards/sets, rarities, images
- [TCGCSV](https://tcgcsv.com) — free TCGplayer mirror with real `productId` values
- [pokemon-card-recognizer on PyPI](https://pypi.org/project/pokemon-card-recognizer/) — identification library
- [Anthropic Vision docs](https://platform.claude.com/docs/en/docs/build-with-claude/vision) — base64 image input format
- [Anthropic Python SDK](https://github.com/anthropics/anthropic-sdk-python)
- [TCGPlayer Scan & Identify FAQ](https://help.tcgplayer.com/hc/en-us/articles/27302442668695) — context on what Pro Seller gets
- [Tailscale SSH docs](https://tailscale.com/kb/1193/tailscale-ssh)
- [Syncthing](https://syncthing.net) — a good option for scan delivery

---

## 11. User preferences captured so far

- **OS experience**: Linux/terminal comfortable. Comfortable editing configs, running `apt`, using `ssh`, `docker`, etc.
- **Stack**: React/Vite frontend (chosen explicitly). Python backend accepted after GPU-driven rationale.
- **Deployment style**: Localhost single-user, not a public service.
- **Secrets**: User provides `.env`, both `ANTHROPIC_API_KEY` and `POKEMONTCG_IO_API_KEY` already exist.
- **Attitude**: Prefers pragmatic, thoroughly-researched decisions over "move fast, break things." Asks clarifying questions and expects the same in return. Pushes back on premature multi-choice questions; prefers detailed discussion before committing to a direction.

---

## 12. Suggested first few actions for this session

1. Read this file (you're doing it)
2. Run the §4 environment checks
3. Create task list for the build steps in §6
4. Install Tailscale (§6 step 2) — confirm you show up in `tailscale status` from clawbot
5. Ask the user the §7 open questions (present them one at a time, not a big batch)
6. Create the project skeleton (§6 step 3)
7. Only then start coding

Good luck.
