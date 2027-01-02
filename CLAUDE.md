# Pokemon card scanner: project instructions (always loaded; keep under ~1,500 tokens)

Scans Pokemon cards on a Fujitsu fi-7160 (through a Windows PC), identifies them, grades condition and centering, manages inventory and prepares eBay listings. Sol runs the server and the local models.

**This checkout is the CardEdge worktree** (`~/Projects/pcs-cardedge`, branch `dev/cardedge-v1`): milestone 12, CardEdge v1, our first custom-trained vision model (card edge and printed border detection). Branch-only research: not integrated, not deployed, disabled by default. Current state: PROJECT_STATUS.md; design CARDEDGE_DESIGN.md; results CARDEDGE_EVALUATION.md.

## Read on demand (do not read by default)

| Need | File |
|---|---|
| Current milestone, deployment state, priorities | `PROJECT_STATUS.md` (top sections) |
| Last milestone handoff and deploy steps | `VALIDATION_HANDOFF.md`: read only the newest `# Milestone` section (the file is very large) |
| Decisions and their reasons | `DECISIONS.md` |
| Deployment, ports, recovery | `DEPLOYMENT.md`, `RECOVERY.md` |
| Local AI use | `LOCAL_AI_ROUTING.md` (routing), `LOCAL_AI_BENCHMARK_V2.md` (evidence) |
| Topic detail | `ARCHITECTURE.md`, `CENTERING_CALIBRATION.md`, `PHYSICAL_FINGERPRINTING.md`, `IDENTIFICATION_ACCURACY.md`, `TEST_RESULTS.md` |
| CardEdge | `CARDEDGE_DESIGN.md`, `CARDEDGE_DATASET.md`, `CARDEDGE_TRAINING.md`, `CARDEDGE_EVALUATION.md`, `CARDEDGE_INTEGRATION.md` |

## Safety boundaries (always)

- **Ports 8420 to 8424 are live or preview instances: do not stop, restart, rebuild or modify them** without Patrick's explicit approval for that deploy. 8421 is the scanner-connected primary instance. A Windows supervisor relaunches it within seconds of a stop, and it serves the repo's `web/dist`, so never build the frontend into `web/dist` in this checkout: build to a separate folder. 8420, 8422, 8423 and 8424 are previews with their own data.
- Never change live inventory, settings, SKUs, reservations, calibration references or databases outside an approved deploy. Back up before any approved migration.
- Do not touch the scanner hardware, ScannerLink or the Windows side. The scanner is offline until a USB repair.
- eBay is the only marketplace: no eBay publishing without Patrick's approval. TCGplayer data is for catalog and reference prices only.
- Real scans and private results stay outside Git, in `~/pcs-private/`. Never commit scans, tokens, credentials or host addresses.
- Local AI output is an untrusted proposal (proposal-only gateway, validators off). Never apply it unreviewed, and never run it outside a sandbox.

## Working rules

- Tests: `.venv/bin/python -m pytest -q` (the `testpaths` setting is `tests`). Browser checks need repeat runs before you trust them.
- Label results honestly: hardware-tested / software-tested / simulated / unverified (TEST_RESULTS.md).
- Held-out sets are used once; build a new disjoint set after fixes they informed.
- Commit and push every small verified milestone on the working branch: **`dev/cardedge-v1` in this worktree** (`dev/sol-phase0-1` is the main line in `~/Projects/pokemon-card-scanner`). Do not merge either way and do not push to `master` without Patrick.
- CardEdge training code runs only in the isolated venv `training/.venv` (`training/requirements.lock`; PyTorch is never added to the app venv): `cd training && .venv/bin/python -m pytest -q`, tools as `PYTHONPATH=. training/.venv/bin/python -m training.cardedge.<tool>`. App tests in this worktree: `../pokemon-card-scanner/.venv/bin/python -m pytest -q`. Datasets, checkpoints, exports and reports stay in `~/pcs-private/cardedge/`; never commit `*.pt` or `*.onnx`. No pretrained weights or outside images. Training is a supervised foreground job: no services, nothing that autostarts, nothing on mars.
- At milestone end: update PROJECT_STATUS.md (short, current), put details in a milestone doc, add decisions to DECISIONS.md, and keep this file unchanged unless a boundary changes.
