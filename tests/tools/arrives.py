"""macOS: do dictations with the packaged app arrive in the program in front? With TextEdit, a microphone and a speech server that are stand-ins, and nothing else. python arrives.py LibreWispr.app
0.9.3 took the keyboard away from the program in front as soon as its pill appeared, so no word ever arrived. All tests that ran inside LibreWispr's own process were green."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import ApplicationServices as AX
import Quartz as Q

here, program = Path(__file__).resolve().parent, sys.argv[1] + "/Contents/MacOS/LibreWispr"
SAID, tmp, failures = "Can you send me the report by Thursday?", Path(tempfile.mkdtemp(prefix="sotto-arrives-")), []


class Listener(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def answer(self, what):
        body = json.dumps(what).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.answer({"data": [{"id": "whisper"}]})

    def do_POST(self):
        self.rfile.read(int(self.headers["content-length"]))
        self.answer({"text": SAID})


def expect(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    ok or failures.append(what)


def front():
    return subprocess.run('lsappinfo info -only name "$(lsappinfo front)"', shell=True, capture_output=True, text=True).stdout.strip().split("=")[-1].strip('"')


def text():
    """What TextEdit's document says. Asked by its process, because AppKit's own list of programs only changes while an event loop runs."""
    def look(at, deep=0):
        if AX.AXUIElementCopyAttributeValue(at, "AXRole", None)[1] == "AXTextArea":
            return str(AX.AXUIElementCopyAttributeValue(at, "AXValue", None)[1] or "")
        for part in (AX.AXUIElementCopyAttributeValue(at, "AXChildren", None)[1] or []) if deep < 6 else []:
            if (got := look(part, deep + 1)) is not None:
                return got
    pid = subprocess.run(["pgrep", "-n", "-x", "TextEdit"], capture_output=True, text=True).stdout.split()
    return look(AX.AXUIElementCreateApplication(int(pid[0]))) if pid else None


def soon(what, seconds=10):
    end = time.monotonic() + seconds
    while not what() and time.monotonic() < end:
        time.sleep(0.2)
    return what()


server = HTTPServer(("127.0.0.1", 0), Listener)
threading.Thread(target=server.serve_forever, daemon=True).start()
(tmp / "speech.pcm").write_bytes((here.parent / "data/speech.wav").read_bytes()[44:])
env = {**os.environ, "SOTTO_DEBUG": "1", **{f"XDG_{v}_HOME": str(tmp) for v in ("CONFIG", "DATA", "CACHE")}}
settings = tmp / "librewispr/config.json"
settings.parent.mkdir(parents=True)
settings.write_text(json.dumps({"setup_done": True, "setup_seen": True, "sound": "off", "cleanup": False, "stt_source": "server", "stt_url": f"http://127.0.0.1:{server.server_port}/v1", "stt_model": "whisper",
                                "mic_command": f"{sys.executable} {here / 'fake_mic.py'} {tmp / 'speech.pcm'}"}))
(tmp / "note.txt").write_text("")
for _ in range(3):  # one that has just been ended may still be there, and macOS then opens nothing
    subprocess.run(["open", "-a", "TextEdit", str(tmp / "note.txt")], check=True)
    if soon(lambda: text() == "" and front() == "TextEdit"):
        break
expect(front() == "TextEdit" and text() == "", f"an empty text in TextEdit is in front: {front()}, {text()!r}")
time.sleep(1)
app = subprocess.Popen([program, "run", "--hidden"], env=env, stdout=subprocess.DEVNULL, stderr=open(tmp / "log", "w"))
had, begun = ["TextEdit"], time.monotonic()
while time.monotonic() - begun < 12:
    if (now := front()) != had[-1].split(" ")[0]:
        had.append(f"{now} after {time.monotonic() - begun:.1f} s")
    time.sleep(0.05)
since = [0.0, *(float(h.split(" ")[-2]) for h in had[1:])]
moment = len(had) == 3 and had[1].startswith("LibreWispr") and had[2].startswith("TextEdit") and since[2] - since[1] < 0.5  # macOS brings it to the front now and then, nobody knows why, and it goes back by itself
expect(had == ["TextEdit"] or moment, f"LibreWispr starts in the background, and TextEdit keeps the keyboard: {', '.join(had)}")
if len(had) > 1:
    print("     what LibreWispr says about it:", *[x for x in (tmp / "log").read_text(errors="replace").splitlines() if "in front without a window" in x or "the menu bar was" in x] or ["nothing"], sep="\n       ", flush=True)
    print("     as macOS sees it:", *[x for x in subprocess.run(["lsappinfo", "info", f"#{app.pid}"], capture_output=True, text=True).stdout.splitlines() if x.strip()][:12], sep="\n       ", flush=True)
    print("     its windows:", [(w["kCGWindowLayer"], w.get("kCGWindowName", ""), {k: int(v) for k, v in w["kCGWindowBounds"].items()}) for w in Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly, 0)
                                if w["kCGWindowOwnerPID"] == app.pid], flush=True)
for n in (1, 2, 3):
    subprocess.run([program, "toggle"], env=env, check=True)
    time.sleep(5.6)
    listening = front()
    subprocess.run([program, "toggle"], env=env, check=True)
    expect(soon(lambda n=n: (text() or "").count(SAID) == n), f"dictation {n} arrives in TextEdit: {text()!r}")
    expect(listening == front() == "TextEdit", f"which has the keyboard all the time: {listening}, {front()}")
    time.sleep(1.5)
app.terminate()
app.wait(20)
subprocess.run(["killall", "TextEdit"], capture_output=True)
if failures:
    print("history:", [r[0] for r in sqlite3.connect(tmp / "librewispr/sotto.db").execute("SELECT text FROM history")] if (tmp / "librewispr/sotto.db").exists() else "none", "files:", sorted(str(p.relative_to(tmp)) for p in tmp.rglob("*"))[:30])
    print("\n".join(x for x in (tmp / "log").read_text().splitlines() if " window: " not in x)[-6000:])
print(f"{len(failures)} failures" if failures else "all good", flush=True)
raise SystemExit(bool(failures))
