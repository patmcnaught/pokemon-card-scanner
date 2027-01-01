"""Fill the cost rows of LOCAL_AI_BENCHMARK_V2.md from the session transcript (run once before commit)."""
import pathlib, re, subprocess, sys
T, doc = sys.argv[1], pathlib.Path(sys.argv[2])
def row(*a):
    out = subprocess.run(["python3", str(pathlib.Path.home() / "ai-platform/scripts/cloudcost.py"), T, *a],
                         capture_output=True, text=True).stdout
    calls, ctx = re.search(r"(\d+) calls.*avg ([\d.]+\w)", out).groups()
    cr, cw, o = re.search(r"cache_read ([\d.]+\w+)\s+cache_write ([\d.]+\w+)\s+output ([\d.]+\w+)", out).groups()
    w = re.search(r"weighted ([\d.]+\w+)", out).group(1)
    return f"{calls} | {ctx} | {cr} | {cw} | {o} | {w} |"
t = doc.read_text()
t = t.replace("@@EXEC_ROW@@ |", row("--since", "2027-01-01T19:48:30Z", "--until", "2027-01-01T19:50:53Z"))
t = t.replace("@@REPORT_ROW@@ |", row("--since", "2027-01-01T19:50:53Z"))
t = t.replace("@@TOTAL_ROW@@", row())
doc.write_text(t)
