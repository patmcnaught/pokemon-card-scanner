"""
Scan service diagnostics for the Windows PC. Read-only unless --feed-test.

Checks: Python and packages, TWAIN DSM, TWAIN sources, opening the fi-7160,
capabilities that matter for pairing (duplex, extended image info: page side
and document number), output folder, disk space, port, and optionally Sol.
With --feed-test it scans whatever is in the feeder into a normal batch and
reports the per-page driver metadata (use 2 or 3 expendable cards).

Writes a JSON report to <SCAN_OUTPUT_DIR>/logs/diagnose-<time>.json.
Usage: python diagnose.py [--feed-test] [--sol http://SOL:9000] [--simulate]
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import socket
import struct
import sys
import time
from pathlib import Path

RESULTS: list[dict] = []


def check(name: str, ok, detail="", hint=""):
    status = "PASS" if ok is True else "WARN" if ok is None else "FAIL"
    RESULTS.append({"check": name, "status": status, "detail": str(detail), "hint": hint})
    print(f"[{status}] {name}: {detail}" + (f"\n        -> {hint}" if hint and status != "PASS" else ""))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--feed-test", action="store_true")
    ap.add_argument("--sol", default="")
    ap.add_argument("--simulate", action="store_true")
    a = ap.parse_args()
    if a.simulate:
        os.environ["SCANNER_SIMULATE"] = "1"

    bits = struct.calcsize("P") * 8
    check("python", sys.version_info >= (3, 10), f"{platform.python_version()} {bits}-bit on {platform.platform()}",
          "install 64-bit Python 3.10+")
    if bits != 64:
        check("python bitness", None, "32-bit", "the 64-bit PaperStream IP driver expects 64-bit Python")

    try:
        from importlib.metadata import version
        pv = version("pytwain")
        check("pytwain", pv == "2.3.0", pv, "pip install pytwain==2.3.0 (twain_ext.py relies on 2.3.0 internals)")
    except Exception as e:
        check("pytwain", a.simulate or None, f"not installed ({e})", "run install.ps1")

    if platform.system() == "Windows" and not a.simulate:
        win = Path(os.environ.get("WINDIR", r"C:\Windows"))
        dsm = [p for p in (win / "System32" / "TWAINDSM.dll", win / "SysWOW64" / "TWAINDSM.dll", win / "twain_32.dll")
               if p.exists()]
        check("TWAIN data source manager", bool(dsm), ", ".join(map(str, dsm)) or "none found",
              "install PaperStream IP (TWAIN) for the fi-7160; it installs TWAINDSM.dll")

    out = Path(os.environ.get("SCAN_OUTPUT_DIR", Path.home() / "PokemonScans"))
    try:
        out.mkdir(parents=True, exist_ok=True)
        probe = out / ".write-test"
        probe.write_text("ok")
        probe.unlink()
        free = shutil.disk_usage(out).free / 1e9
        check("output folder", True, f"{out} writable, {free:.1f} GB free")
        check("disk space", free > 5 or None, f"{free:.1f} GB", "keep > 5 GB free (600 DPI pages are ~2-4 MB)")
    except Exception as e:
        check("output folder", False, f"{out}: {e}", "set SCAN_OUTPUT_DIR in scanner.env")

    check("SCANNER_TOKEN set", bool(os.environ.get("SCANNER_TOKEN")),
          "yes" if os.environ.get("SCANNER_TOKEN") else "no", "run install.ps1 (creates scanner.env)")

    port = int(os.environ.get("SCANNER_PORT", "8080"))
    s = socket.socket()
    in_use = s.connect_ex(("127.0.0.1", port)) == 0
    s.close()
    check("port", True, f"{port} {'in use (service running?)' if in_use else 'free'}")
    try:
        lan_ip = socket.gethostbyname(socket.gethostname())
    except Exception:
        lan_ip = "unknown"
    check("this PC's address", True, lan_ip,
          "from Sol: curl -H 'X-Scanner-Token: <token>' http://<this-ip>:8080/status")

    # ---- TWAIN
    sys.path.insert(0, str(Path(__file__).parent))
    if a.simulate:
        import fake_twain
        from fake_twain import FakeSource
        twain = fake_twain.install(FakeSource(fake_twain.simple_pages(2)))
        root = None
    else:
        try:
            import twain
        except Exception as e:
            check("import twain", False, e, "run install.ps1")
            return finish(out)
        from tkinter import Tk
        root = Tk()
        root.withdraw()
    try:
        sm = twain.SourceManager(root)
        sources = list(sm.source_list)
        check("TWAIN sources", bool(sources), sources, "is the scanner on, USB connected, PaperStream IP installed?")
        name = next((n for n in sources if any(k in n.lower() for k in ("fi-7160", "fujitsu", "paperstream"))), None)
        check("fi-7160 source", bool(name), name or "not in list",
              "use the 'PaperStream IP fi-7160' TWAIN source (not ISIS or WIA)")
        if not name:
            return finish(out)
        src = sm.open_source(name)
        check("open scanner", src is not None, name)
        caps = probe_caps(twain, src)
        for k, v in caps.items():
            check(f"capability {k}", v.get("ok"), v.get("value"), v.get("hint", ""))
        if a.feed_test:
            feed_test(src, out, name)
        try:
            src.close()
        except Exception:
            pass
        sm.close()
    except Exception as e:
        check("TWAIN session", False, f"{type(e).__name__}: {e}")
    finally:
        if root is not None:
            root.destroy()

    if a.sol:
        import urllib.request
        try:
            with urllib.request.urlopen(f"{a.sol.rstrip('/')}/api/jobs", timeout=5) as r:
                check("Sol reachable", r.status == 200, a.sol)
        except Exception as e:
            check("Sol reachable", None, f"{a.sol}: {e}", "optional; Sol pulls from this PC, not the other way")
    return finish(out)


def probe_caps(twain, src) -> dict:
    from twain_ext import ICAP_EXTIMAGEINFO, TWEI_DOCUMENTNUMBER, TWEI_PAGESIDE
    out = {}

    def get(cap):
        try:
            return src.get_capability(cap)
        except Exception as e:
            return f"unsupported ({type(e).__name__})"

    if hasattr(src, "get_capability"):
        out["duplex (CAP_DUPLEX)"] = {"value": get(getattr(twain, "CAP_DUPLEX", 4114)), "ok": True}
        out["extended image info (ICAP_EXTIMAGEINFO)"] = {"value": get(ICAP_EXTIMAGEINFO), "ok": True}
        supported = get(getattr(twain, "ICAP_SUPPORTEDEXTIMAGEINFO", 4446))
        text = str(supported)
        has_doc, has_side = str(TWEI_DOCUMENTNUMBER) in text, str(TWEI_PAGESIDE) in text
        out["TWEI_DOCUMENTNUMBER supported"] = {
            "value": has_doc, "ok": True if has_doc else None,
            "hint": "without driver sheet numbers, pairing relies on duplex order + visual checks + DUPLEX_FIRST_SIDE"}
        out["TWEI_PAGESIDE supported"] = {"value": has_side, "ok": True if has_side else None}
        out["resolutions"] = {"value": get(getattr(twain, "ICAP_XRESOLUTION", 4376)), "ok": True}
    else:
        out["capabilities"] = {"value": "simulated driver", "ok": True}
    return out


def feed_test(src, out: Path, name: str) -> None:
    """Scan what is in the feeder through the real service code path."""
    import threading
    import scan_server as ss
    from batch_writer import BatchWriter
    bid = "batch-" + time.strftime("%Y%m%d-%H%M%S")
    w = BatchWriter(out, bid, dpi=300, duplex=True)
    scanner = ss.TwainScanner()
    scanner._source = src
    duplex_on = scanner._configure(300, True)
    w.manifest["duplex"] = duplex_on
    try:
        scanner.acquire(w, threading.Event(), os.environ.get("SCANNER_SHEET_SOURCE", "auto"))
        w.finish("complete")
    except Exception as e:
        w.finish("error", str(e))
    pages = w.pages
    check("feed test pages", bool(pages), f"{len(pages)} page(s) in {w.dir}", "load 2 or 3 expendable cards")
    check("feed test duplex", duplex_on, duplex_on)
    for p in pages:
        raw = p.get("driver_raw", {})
        check(f"page {p['seq']}", True,
              f"sheet {p['sheet']} ({p['sheet_source']}), side {p['sheet_side']}, layout doc {raw.get('layout_document')}, "
              f"ext doc {raw.get('ext_document')}, ext side {raw.get('side')}, ext error {raw.get('ext_error')}")


def finish(out: Path) -> int:
    logs = out / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    path = logs / f"diagnose-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(RESULTS, indent=1))
    fails = sum(r["status"] == "FAIL" for r in RESULTS)
    print(f"\n{len(RESULTS)} checks, {fails} failed. Report: {path}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
