# Windows Scanner Server

TWAIN scan service for the Fujitsu fi-7160 (PaperStream IP driver). Setup and run: see ../DEPLOYMENT.md.

Each page is written to `SCAN_OUTPUT_DIR/batch-.../` as soon as it is acquired, with `manifest.json` (sheet, side, sha256) updated after every page. Sol pulls finished batches and verifies them.

All endpoints except `/` need the `X-Scanner-Token` header (`SCANNER_TOKEN`).

- `GET /` health
- `GET /status` scanner and current job
- `POST /scan` `{"dpi": 300|600, "duplex": true}` start a batch (202, returns batch_id)
- `POST /scan/cancel`
- `GET /batches`, `GET /batches/{id}/manifest`, `GET /batches/{id}/files/{name}` (read-only)

Run by hand only; do not add it to startup. The TWAIN code has not been run on the scanner from this revision.
