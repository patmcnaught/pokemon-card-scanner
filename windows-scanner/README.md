# Windows Scanner Server

A lightweight TWAIN-based scan server for the Fujitsu FI-7160.

## Setup on Windows VM

1. Install Python 3.10+ from python.org

2. Create virtual environment:
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```

3. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```

4. Ensure PaperStream IP is installed (provides TWAIN driver)

5. Run the server:
   ```powershell
   python scan_server.py
   ```

Server runs on port 8080 by default.

## Endpoints

- `GET /` - Health check
- `GET /status` - Scanner availability
- `POST /scan` - Scan all cards in ADF, returns base64 images
- `GET /scan/stream` - Scan with NDJSON streaming

## Firewall

Allow inbound TCP port 8080:
```powershell
New-NetFirewallRule -DisplayName "Pokemon Scanner" -Direction Inbound -LocalPort 8080 -Protocol TCP -Action Allow
```
