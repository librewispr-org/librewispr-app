"""Notes of a lecture and of a call in a real browser, while somebody looks at their mail in another tab of the same window. On a hidden display, without sound, with a profile that is thrown away:

  nested.sh python tabs.py CHROME     CHROME: any browser that is built on Chromium

The desktop, the notes, the outline and the browser are real, the pages are made up. No model: a stand-in is asked to read the pictures, and keeps them."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here.parents[1])]
tmp = Path(tempfile.mkdtemp(prefix="sotto-tabs-"))
os.environ.update({"HOME": str(tmp), **{f"XDG_{v}_HOME": str(tmp) for v in ("CONFIG", "DATA", "CACHE")}, "QT_QPA_PLATFORM": "xcb"})
from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

qt = QApplication([])
from sotto import audio, capture, playing  # noqa: E402
from sotto.config import Config  # noqa: E402
from sotto.desktop.x11 import Desktop  # noqa: E402
from sotto.notes import Notes  # noqa: E402
from sotto.store import Store  # noqa: E402
from sotto.system import StayAwake  # noqa: E402

SLIDE = """<title>{0}</title><body style="margin:0;background:#fff;font:26px sans-serif"><div id=s style="margin:20px;width:820px;height:470px;background:#103050;color:#fff;padding:30px;box-sizing:border-box"></div>
<script>const say=(t,lines)=>{{document.title=t;document.getElementById('s').innerHTML='<h2>'+lines[0]+'</h2>'+lines.slice(1).map(x=>'<p>'+x+'</p>').join('')}};
say({0!r},{1});const at={2};let n=0;setInterval(()=>{{n++;const x=at.find(x=>x[0]==n);x&&say(x[1],x[2])}},1000)</script>"""
MAIL = """<title>Inbox (8) - me@example.org - Mail</title><body style="margin:0;background:#8a1c1c;color:#fff;font:22px sans-serif;padding:30px"><h2>Inbox</h2>""" + "".join(
    f"<p>{x}</p>" for x in ("Dr. Weber: Your test results are ready", "City Bank: Your account is overdrawn", "HR: Your notice, confidential", "Landlord: Rent for March"))
ONE, TWO = ["CPU scheduling", "Round robin: time slice q", "Shortest job first", "Starvation"], ["Memory management", "Pages and frames", "What a page fault costs", "Thrashing"]
PAGES = {"lecture": SLIDE.format("Lecture 7: CPU scheduling - YouTube", json.dumps(ONE), json.dumps([[9, "(3) Lecture 7: Memory management - YouTube", TWO]])),
         "call": SLIDE.format("Meet - abc-defg-hij", json.dumps(ONE), json.dumps([[9, "Ana is presenting - Meet - abc-defg-hij", TWO]])), "mail": MAIL}
for name, text in PAGES.items():
    (tmp / f"{name}.html").write_text('<!doctype html><meta charset="utf-8">' + text)
seen, failures = [], []


class Engine(QObject):
    takeNotes, escaped = Signal(bool), Signal()
    hotkeyLabel, recorder = "Right Ctrl", None

    def __init__(self):
        super().__init__()
        self.desktop, self.keys = Desktop(), type("Keys", (), {"capture_escape": lambda *a: None})()

    def tell(self, *what):
        pass
    offer = tell


class Client:
    writer = "server"

    def transcribe(self, pcm):
        return ""

    def check(self, warm=False, about=None):
        return {}

    def look(self, jpeg, prompt):
        seen.append(jpeg)
        return f"Slide {len(seen)}"

    def ask(self, *a, **k):
        return ""


class Quiet:
    alone, mic, name = True, None, ""

    def __init__(self, *_):
        self.over = False

    def start(self, lane):
        pass

    def now(self):
        return self

    def read(self):
        time.sleep(0.02)
        return b"" if self.over else bytes(640)

    def stop(self):
        self.over = True
    close = stop


playing.Playing, playing.available, playing.permission, playing.mic_in_use = Quiet, lambda: True, lambda: "", lambda: True
audio.Later, audio.open_source = lambda *_: Quiet(), Quiet
StayAwake.__init__ = lambda self: setattr(self, "_proc", None)


def expect(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    ok or failures.append(what)


def spend(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        qt.processEvents()
        time.sleep(0.01)


def reddish(picture):
    i = QImage.fromData(picture) if isinstance(picture, bytes) else QImage(str(picture))
    c = i.scaled(1, 1, mode=__import__("PySide6.QtCore").QtCore.Qt.TransformationMode.SmoothTransformation).pixelColor(0, 0)
    return c.red() > 1.4 * c.blue()


def shoot(name):
    if folder := os.environ.get("SOTTO_SHOTS"):
        Path(folder).mkdir(parents=True, exist_ok=True)
        qt.primaryScreen().grabWindow(0).save(str(Path(folder) / f"tabs-{name}.png"))


engine = Engine()
for kind in ("lecture", "call"):
    print(f"--- a {kind}")
    seen.clear()
    profile = tmp / f"profile-{kind}"
    browser = subprocess.Popen([sys.argv[1], f"--user-data-dir={profile}", "--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check", "--disable-sync", "--disable-background-networking",
                                "--disable-component-update", "--password-store=basic", "--mute-audio", "--window-position=60,60", "--window-size=1000,720", (tmp / f"{kind}.html").as_uri()],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        spend(20, lambda: any("CPU" in w["title"] or "Meet" in w["title"] for w in engine.desktop.windows()))
        port = (profile / "DevToolsActivePort").read_text().split()[0]

        def devtools(path, method="GET"):
            return urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/json/{path}", method=method), timeout=5).read()
        config = Config(tmp / f"{kind}.json")
        config.data.update(sound="off", capture_folder=str(tmp / f"docs-{kind}"), capture_known=["lecture", "meeting"], inbox="", notes_speakers=False)
        notes = Notes(config, Store(tmp / f"{kind}.db"), Client(), folder=tmp / f"rec-{kind}")
        notes.desktop = engine.desktop
        c = capture.Capture(notes, engine)
        label = lambda: c.outline._label.text.split("  ")[0] if c.outline.visible else ""  # noqa: E731
        titles = lambda: [w["title"] for w in engine.desktop.windows() if "chrom" in w["app"].lower()]  # noqa: E731
        c.begin()
        spend(7)
        expect(c.kind == ("meeting" if kind == "call" else "lecture") and label() == "LibreWispr is taking notes", f"{c.kind}: {titles()}, {label()!r}")
        spend(9)
        kept = lambda: [s["picture"] for s in notes.store.slides(notes.current)]  # noqa: E731
        expect(len(kept()) == 2 and label() == "LibreWispr is taking notes", f"the title changes with the next slide, and it is kept: {len(kept())} slides, {titles()}")
        page = next(t["id"] for t in json.loads(devtools("list")) if t["type"] == "page")
        mail = json.loads(devtools(f"new?{(tmp / 'mail.html').as_uri()}", "PUT"))["id"]
        devtools(f"activate/{mail}")
        spend(12)
        shoot(kind)
        expect("Inbox" in titles()[0], f"the mail is in front: {titles()}")
        expect(len(kept()) == 2 and not any(map(reddish, [*kept(), *seen])), f"no picture of it is kept or read: {len(kept())} slides, {len(seen)} read")
        expect(label() == "LibreWispr only takes in the sound" and c.outline.paused and notes.active and not notes.paused, f"the outline says so, and the sound goes on: {label()!r}")
        for _ in range(6):  # back and forth, faster than LibreWispr looks
            devtools(f"activate/{page}")
            spend(0.7)
            devtools(f"activate/{mail}")
            spend(0.9)
        devtools(f"activate/{page}")
        spend(8)
        shoot(f"{kind}-back")
        expect(label() == "LibreWispr is taking notes" and not any(map(reddish, [*kept(), *seen])) and len(kept()) == 2, f"back again, also after going to and fro: {len(kept())} slides, {label()!r}")
        notes.stop()
        spend(1)
        files = list((tmp / f"docs-{kind}").rglob("*.jpg"))
        expect(len(files) == 2 and not any(map(reddish, files)), f"and in Documents there are the {len(files)} slides")
        c.shutdown()
        notes.shutdown()
    finally:
        os.killpg(browser.pid, 15)
        browser.wait(10)
print(f"{len(failures)} failures" if failures else "all good", flush=True)
shutil.rmtree(tmp, ignore_errors=True)
os._exit(bool(failures))
