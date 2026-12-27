"""What macOS has written down about programs that crashed here in the last hour: why, and where the thread was that did it. For CI, after a test that ended without a word."""
import json
import time
from pathlib import Path

time.sleep(8)  # it takes a moment to write that
for f in sorted((Path.home() / "Library/Logs/DiagnosticReports").glob("*.ips"), key=lambda f: f.stat().st_mtime):
    if time.time() - f.stat().st_mtime > 3600:
        continue
    try:
        about = json.loads(f.read_text().split("\n", 1)[1])
        images, threads = about["usedImages"], about["threads"]
    except (ValueError, KeyError, IndexError):
        continue
    print(f"{f.name}: {about.get('exception')} {about.get('termination', {}).get('indicator', '')} {about.get('asi', '')}")
    for n, t in enumerate(threads):
        if t.get("triggered") or "sotto" in t.get("name", ""):
            print(f"  thread {n} {t.get('name') or t.get('queue') or ''}{', which crashed' if t.get('triggered') else ''}")
            for frame in t["frames"][:25]:
                print(f"    {images[frame['imageIndex']].get('name', '?'):28} {frame.get('symbol', hex(frame['imageOffset']))}")
