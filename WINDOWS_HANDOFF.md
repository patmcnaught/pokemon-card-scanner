# Windows Handoff (for Codex on the gaming PC)

Branch `dev/sol-phase0-1`. Goal: install and validate the scan service with the Fujitsu fi-7160, then run the controlled physical acceptance test. Status of this code: software-tested on Sol against a simulated TWAIN driver (`fake_twain.py`); **never run on Windows or on the scanner**.

## Ground rules

- This is Patrick's gaming PC. Do not run anything while he is gaming. Nothing may autostart: no service, scheduled task or startup entry. Start and stop by hand (`start.ps1` / `stop.ps1`). The service uses no GPU.
- Do not change the firewall, network settings or drivers without Patrick's explicit OK (the firewall rule below needs it).
- Use only inexpensive expendable cards for physical tests.
- Do not delete anything under `%USERPROFILE%\PokemonScans` (originals; Sol pulls from there).
- Never commit `scanner.env` (it holds the token), scans, or logs.

## What was verified about the hardware (fi-7160 Operator's Guide, pp. 45 to 48)

- ADF document size: 50.8 to 216 mm wide, 54 to 355.6 mm long (portrait). A Pokémon card (63 x 88 mm) fits.
- Paper weight: 27 to 413 g/m². Cards (about 300 g/m² cardstock) fit; the A8-only 127 to 209 g/m² rule does not apply (cards are larger than A8).
- The "up to three cards" rule is for ISO plastic cards, not cardstock. The capacity for 300 g/m² stock is only in a graph: unknown, so start small.
- Coated paper "may not scan well": feed reliability with cards must be tested.
Source: [fi-7160 Operator's Guide p.45](https://www.manualslib.com/manual/596211/Fujitsu-Fi-7160.html?page=45) to p.48.

## 1. Prerequisites

1. Windows 11, 64-bit Python 3.10 or newer from python.org (with the `py` launcher).
2. PaperStream IP (TWAIN) driver for the fi-7160 from the PFU/Ricoh support site (64-bit TWAIN). Use the TWAIN source named like "PaperStream IP fi-7160", not ISIS or WIA.
3. Scanner on USB and powered. PaperStream Capture/ClickScan must not be holding the scanner.
4. Git checkout of this branch.

## 2. Install and diagnose (no paper fed)

```powershell
cd <repo>\windows-scanner
powershell -ExecutionPolicy Bypass -File .\install.ps1     # venv, pinned deps, scanner.env with a new token
powershell -ExecutionPolicy Bypass -File .\diagnose.ps1    # writes %USERPROFILE%\PokemonScans\logs\diagnose-*.json
```
Expect no FAIL. Record the WARN lines, especially `TWEI_DOCUMENTNUMBER supported` and `TWEI_PAGESIDE supported`.

## 3. Service and connection test without the scanner

```powershell
.\start.ps1 -Simulate
# local check
$t = (Get-Content scanner.env | Select-String '^SCANNER_TOKEN=').ToString().Split('=',2)[1]
Invoke-RestMethod http://127.0.0.1:8080/status -Headers @{ 'X-Scanner-Token' = $t }
Invoke-RestMethod -Method Post http://127.0.0.1:8080/scan -Headers @{ 'X-Scanner-Token' = $t } -ContentType 'application/json' -Body '{"dpi":300}'
Invoke-RestMethod http://127.0.0.1:8080/batches -Headers @{ 'X-Scanner-Token' = $t }
.\stop.ps1
```
Expect a batch with 10 pages (5 simulated cards) and `"status":"complete"`.

For Sol to reach the service, Patrick must approve an inbound rule limited to Sol's address:
```powershell
New-NetFirewallRule -DisplayName "Pokemon Scanner (Sol only)" -Direction Inbound -Protocol TCP -LocalPort 8080 -RemoteAddress <SOL_IP> -Action Allow
```
Then give the token to Patrick for Sol's `.env` (`SCANNER_HOST=<this PC>`, `SCANNER_PORT=8080`, `SCANNER_TOKEN=...`). Do not paste the token into GitHub or chat logs.

## 4. Feed test: 2 or 3 expendable cards

Starting PaperStream IP settings (to verify, not manufacturer guidance for cards): colour 24-bit; blank page skip OFF; multifeed detection ON (overlap/ultrasonic) and note any false alarms; paper size large enough to show the whole card with background around it (automatic page size detection is fine if it does not crop into the card); no image cleanup that alters edges.

Load 2 or 3 cards **all the same way up** (note which way: face down or face up, top edge first), then:
```powershell
.\diagnose.ps1 -FeedTest
```
Record for each page: `sheet_source`, `layout doc`, `ext doc`, `ext side`, `ext error`. This decides the pairing configuration:

| Driver reports | Set in scanner.env | Set in Sol .env |
|---|---|---|
| `ext doc` increments per sheet | `SCANNER_SHEET_SOURCE=extimageinfo` | nothing extra |
| only `layout doc` increments per sheet | `SCANNER_SHEET_SOURCE=layout` | nothing extra |
| neither | `SCANNER_SHEET_SOURCE=order` | `DUPLEX_FIRST_SIDE=front` or `back` (which card face the scanner delivers first with the loading you used) |

Also open two images and report whether the back image is mirrored relative to the front (needed to calibrate the optional `PAIRING_GEOMETRY` check).

## 5. Physical acceptance test (25 cards)

Preparation: 25 expendable cards. Put a small removable sticker on the BACK of each card with a large two-digit number `01` to `25`, in stack order (card fed first = 01). Load all cards the same way up. If the feeder will not take 25 reliably, scan in stacks of what feeds cleanly and note the size.

1. `.\start.ps1` (real scanner). On Sol, Patrick or Claude starts the scan with the count: `POST /api/scanner/scan {"dpi":300,"expected_sheets":25}`; or locally: `Invoke-RestMethod -Method Post http://127.0.0.1:8080/scan ... -Body '{"dpi":300,"expected_sheets":25}'`.
2. Wait for `job.state` = `complete` in `/status`. Note any jam, multifeed or error.
3. On Sol (Claude): transfer runs automatically; then
   `python scripts/acceptance_report.py --session <batch_id> --expected 25`
4. Restart recovery: start a second 25-card scan, and while Sol is processing, stop and restart the Sol app; rerun the report; there must be no duplicate records and the queue must finish.
5. Interruption: during a scan, pull the feeder stack after about 10 cards (or press cancel: `POST /scan/cancel`); confirm the batch is kept with status `stopped` and the pages so far.

Expected: 25 records, 50 images, 25 unique records and SKUs in scan order, zero lost images, zero wrong stickers, zero duplicates, zero eBay operations, ambiguous cards flagged, clean recovery after restart.

## 6. Report back (into VALIDATION_HANDOFF.md findings, or a new file)

- `diagnose-*.json` from steps 2 and 4, and `scan_server.log` from `%USERPROFILE%\PokemonScans\logs`
- The `manifest.json` of the feed test and of each acceptance batch (no images needed)
- The PaperStream settings used, card loading orientation, stack sizes that fed reliably, any multifeed/jam events
- The acceptance report output from Sol
- Anything that differs from this document

## Troubleshooting

- "no scanner found": PaperStream Capture holding the device; scanner asleep; wrong source (WIA).
- Duplex shows False in the manifest: the driver refused `CAP_DUPLEXENABLED`; select duplex in the PaperStream default profile and retry. Do not scan for real without duplex: every card would be quarantined.
- `ext error` present on every page: extended image info unsupported; use `SCANNER_SHEET_SOURCE=layout` or `order` as in the table above.
- 401 from the service: token mismatch between `scanner.env` and Sol's `.env`.
