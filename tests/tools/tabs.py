"""Notes of a lecture and of a call in a real browser, while somebody looks at their mail in another tab of the same window. On a hidden display, with a profile that is thrown away:

  quiet.sh nested.sh python tabs.py CHROME     CHROME: any browser that is built on Chromium. Without quiet.sh, there's no sound and one scene less

The desktop, the notes, the outline and the browser are real, the pages are made up. No model: a stand-in is asked to read the pictures, and keeps them."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here.parents[1])]
tmp = Path(tempfile.mkdtemp(prefix="sotto-tabs-"))
os.environ.update({"HOME": str(tmp), **{f"XDG_{v}_HOME": str(tmp) for v in ("CONFIG", "DATA", "CACHE")}, "QT_QPA_PLATFORM": "xcb"})
import numpy as np  # noqa: E402
from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from Xlib import X, display  # noqa: E402
from Xlib.ext import xtest  # noqa: E402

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
THREE = ["What a cell is", "The wall and what goes through", "The nucleus", "Division, and when it goes wrong"]
PAGES = {"lecture": SLIDE.format("Lecture 7: CPU scheduling - YouTube", json.dumps(ONE), json.dumps([[9, "(3) Lecture 8: Memory management - YouTube", TWO]])),
         "playlist": SLIDE.format("How vaccines work - YouTube", json.dumps(ONE), json.dumps([[18, "Why we get fevers - YouTube", TWO]])) + '<a style="position:fixed;left:100px;bottom:50px" href="cell.html">Next video</a>',
         "cell": SLIDE.format("What a cell is - YouTube", json.dumps(THREE), "[]"),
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


LOUD = bool(os.environ.get("SOTTO_QUIET"))  # only in the sound system that quiet.sh makes
if LOUD:
    voice = np.concatenate([np.frombuffer((here.parent / f"data/{name}.wav").read_bytes()[44:], "<i2") for name in ("speech", "code", "names")] * 7)  # a loop would have a break of its own
    for name in ("one", "two"):
        (tmp / f"{name}.wav").write_bytes(audio.wav_bytes((voice * 0.7 + np.random.default_rng(1).normal(0, 30, len(voice))).astype("<i2").tobytes()))
    for name in ("first", "second", "history"):
        page = {"first": SLIDE.format("How vaccines work - YouTube", json.dumps(ONE), "[]"), "second": SLIDE.format("Why we get fevers - YouTube", json.dumps(TWO), "[]"), "history": MAIL.replace("Inbox (8) - me@example.org - Mail", "History - YouTube")}[name]
        sound = {"first": '<audio autoplay loop src="one.wav"></audio>', "history": "",
                 "second": '<audio loop src="two.wav"></audio><script>setTimeout(()=>document.querySelector("audio").play(),250)</script>'}[name]  # it takes YouTube as long to begin the next one
        (tmp / f"{name}.html").write_text('<!doctype html><meta charset="utf-8">' + page + sound + '<a style="position:fixed;left:100px;bottom:50px" href="second.html">Next video</a>')
else:
    playing.Playing, playing.available = Quiet, lambda: True
playing.permission = lambda: ""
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


def click(x, y):
    """A real one, on the hidden display."""
    for what, more in ((X.MotionNotify, {"x": int(x), "y": int(y)}), (X.ButtonPress, {"detail": 1}), (X.ButtonRelease, {"detail": 1})):
        xtest.fake_input(d, what, **more)
        d.sync()
        spend(0.05)


engine, d = Engine(), display.Display()
TAKING, SOUND = "LibreWispr is taking notes", "LibreWispr only takes in the sound"
for kind in ("lecture", "playlist", "call", *(["first"] if LOUD else [])):
    print(f"--- a {kind}")
    playing.mic_in_use = lambda called=kind == "call": called
    seen.clear()
    profile = tmp / f"profile-{kind}"
    browser = subprocess.Popen([sys.argv[1], f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check", "--disable-sync", "--disable-background-networking",
                                "--disable-component-update", "--password-store=basic", "--autoplay-policy=no-user-gesture-required", "--window-position=60,60", "--window-size=1000,720", *((tmp / f"{p}.html").as_uri() for p in (kind, "history" if kind == "first" else "mail"))],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        spend(20, lambda: any(w["title"].startswith(("Lecture", "How", "Meet")) for w in engine.desktop.windows()))
        page, mail = (lambda: click(210, 80)), (lambda: click(450, 80))  # its two tabs
        config = Config(tmp / f"{kind}.json")
        config.data.update(sound="off", capture_folder=str(tmp / f"docs-{kind}"), capture_known=["lecture", "meeting"], inbox="", notes_speakers=False)
        notes = Notes(config, Store(tmp / f"{kind}.db"), Client(), folder=tmp / f"rec-{kind}")
        notes.desktop = engine.desktop
        c = capture.Capture(notes, engine)
        label = lambda: c.outline._label.text.split("  ")[0] if c.outline.visible else ""  # noqa: E731
        titles = lambda: [w["title"] for w in engine.desktop.windows() if "chrom" in w["app"].lower()]  # noqa: E731
        kept = lambda: [s["picture"] for s in notes.store.slides(notes.current)]  # noqa: E731
        c.begin()
        spend(7)
        expect(c.kind == ("meeting" if kind == "call" else "lecture") and label() == TAKING, f"{c.kind}: {titles()}, {label()!r}")
        if kind == "first":  # both are on the same site, and only the sound tells them apart
            spend(6)
            mail()
            spend(10)
            expect("History" in titles()[0] and label() == SOUND and len(kept()) == 1 and not any(map(reddish, [*kept(), *seen])), f"another tab while the video is still heard: no picture. {titles()}, {label()!r}, {len(kept())} slides")
            page()
            spend(12)
            click(200, 700)
            spend(9)
            expect("fevers" in titles()[0] and label() == TAKING and len(kept()) == 2, f"the next video after a click, and it plays: {titles()}, {label()!r}, {len(kept())} slides")
            still, breaks = [db <= audio.NOTHING_DB for db in notes.heard], []
            for k, quiet in enumerate(still):
                if quiet and (not k or not still[k - 1]):
                    breaks.append(f"{next((n for n, q in enumerate(still[k:]) if not q), len(still) - k) / 50:.2f} at {k / 50:.1f}")
            print("     silent, in seconds:", ", ".join(breaks))
            notes.stop()
            c.shutdown()
            notes.shutdown()
            continue
        spend(9 + 9 * (kind == "playlist"))
        expect(len(kept()) == 2 and label() == TAKING, f"the title changes with the next slide or video, and it is kept: {len(kept())} slides, {titles()}")
        mail()
        spend(12)
        shoot(kind)
        expect("Inbox" in titles()[0], f"the mail is in front: {titles()}")
        expect(len(kept()) == 2 and not any(map(reddish, [*kept(), *seen])), f"no picture of it is kept or read, however long it stays: {len(kept())} slides, {len(seen)} read")
        expect(label() == SOUND and c.outline.paused and notes.active and not notes.paused, f"the outline says so, and the sound goes on: {label()!r}")
        for _ in range(6):  # back and forth, faster than LibreWispr looks
            page()
            spend(0.6)
            mail()
            spend(0.8)
        page()
        spend(8)
        shoot(f"{kind}-back")
        expect(label() == TAKING and not any(map(reddish, [*kept(), *seen])) and len(kept()) == 2, f"back again, also after going to and fro: {len(kept())} slides, {label()!r}")
        if kind == "playlist":
            click(200, 700)  # the link to the next video
            spend(6)
            expect("What a cell" in titles()[0] and len(kept()) == 2 and label() == SOUND, f"another video after a click, and none is heard: that isn't certain. {titles()}, {label()!r}")
            shoot("one-click")
            button = c.outline._too.geometry().center()
            click(button.x(), button.y())
            spend(6)
            expect(len(kept()) == 3 and label() == TAKING and "What a cell" in titles()[0], f"one click on the outline goes on: {len(kept())} slides, {label()!r}")
        shown = len(kept())
        notes.stop()
        spend(1)
        files = list((tmp / f"docs-{kind}").rglob("*.jpg"))
        expect(len(files) == shown and not any(map(reddish, files)), f"and in Documents there are the {len(files)} slides")
        c.shutdown()
        notes.shutdown()
    finally:
        os.killpg(browser.pid, 15)
        browser.wait(10)
print(f"{len(failures)} failures" if failures else "all good", flush=True)
shutil.rmtree(tmp, ignore_errors=True)
os._exit(bool(failures))
