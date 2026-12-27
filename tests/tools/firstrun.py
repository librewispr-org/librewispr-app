"""The first run, for real on a hidden Linux display: an empty computer, one click, the key and the microphone while it downloads, three tries, the user's own words, and on into another program.
nested.sh python firstrun.py FOLDER   FOLDER has the archive of Parakeet small, the file of Text Edit 0.8B and llama.cpp's archive,
under any name that contains "110m", "0.8b" and "llama". They are served from this computer at SOTTO_TEST_MB (25) MB a second."""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

here = Path(__file__).resolve().parent
tmp = Path(tempfile.mkdtemp(prefix="sotto-firstrun-"))
for v in ("CONFIG", "DATA", "CACHE"):
    os.environ[f"XDG_{v}_HOME"] = str(tmp)
os.environ.pop("SOTTO_MODELS", None)
have = [p for p in Path(sys.argv[1]).iterdir() if p.is_file()]
FILES = {what: next(p for p in have if mark in p.name.lower()) for what, mark in (("sherpa", "110m"), ("openwhispr", "0.8b"), ("llama", "llama"))}
MB = float(os.environ.get("SOTTO_TEST_MB", "25"))


def voice(name):
    """What the microphone hears from now on, or silence."""
    (tmp / "speech.pcm").write_bytes((here.parent / f"data/{name}.wav").read_bytes()[44:] if name else bytes(320_000))


voice("")


class Shop(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        path = next(p for what, p in FILES.items() if self.path.startswith(f"/{what}"))
        self.send_response(200)
        self.send_header("content-length", str(path.stat().st_size))
        self.end_headers()
        with open(path, "rb") as f:
            while part := f.read(round(MB * 100_000)):
                self.wfile.write(part)
                time.sleep(0.1)


shop = ThreadingHTTPServer(("127.0.0.1", 0), Shop)
threading.Thread(target=shop.serve_forever, daemon=True).start()

from Xlib import XK, X, display  # noqa: E402
from Xlib.ext import xtest  # noqa: E402

from sotto import app, locallm, localstt, sounds, system, teach  # noqa: E402

fetch = localstt._fetch
localstt._fetch = locallm._fetch = lambda url, *a: fetch(f"http://127.0.0.1:{shop.server_port}/{url.rsplit('/', 1)[1]}", *a)
localstt.recommended = lambda *_: "parakeet-small"
locallm.recommended = lambda *_: "text-edit-0.8b"
app.microphones = lambda: [{"value": "", "label": "System default"}, {"value": "usb", "label": "USB headset"}]
sounds.play = lambda *a: None
app.rival = lambda: ""  # another one may really be running here
teach.account_name = lambda: "Kyra Nguyen"
opened = time.monotonic()
a = app.App(sys.argv[:1])
a.config.data.update(mic_command=f"{sys.executable} {here / 'fake_mic.py'} {tmp / 'speech.pcm'}")
d, failures = display.Display(), []


def pump(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        a.qt.processEvents()
        if until():
            return True
        time.sleep(0.004)
    return until()


def expect(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    ok or failures.append(what)


def key(name, down):
    xtest.fake_input(d, X.KeyPress if down else X.KeyRelease, d.keysym_to_keycode(XK.string_to_keysym(name)))
    d.sync()


def find(text, at=None):
    for c in (at or a.window.contentItem()).childItems():
        if c.isVisible():
            if c.property("text") == text:
                return c
            if got := find(text, c):
                return got


def click(text):
    c = find(text)
    p = c.mapToGlobal(c.width() / 2, c.height() / 2)
    xtest.fake_input(d, X.MotionNotify, x=int(p.x()), y=int(p.y()))
    xtest.fake_input(d, X.ButtonPress, 1)
    xtest.fake_input(d, X.ButtonRelease, 1)
    d.sync()


def shot(name):
    pump(0.3)
    if folder := os.environ.get("SOTTO_SHOTS"):
        a.window.grabWindow().save(f"{folder}/firstrun-{name}.png")


def says(text, at=None):
    """Something that contains this, wherever it is in the window."""
    for c in (at or a.window.contentItem()).childItems():
        if c.isVisible() and (text in str(c.property("text")) or says(text, c)):
            return True
    return False


def hold(seconds):
    key("Control_R", True)
    pump(seconds)
    key("Control_R", False)
    return time.monotonic()


def tap():
    key("Control_R", True)
    pump(0.06)
    key("Control_R", False)
    pump(0.1)


editor = subprocess.Popen([sys.executable, here / "textbox.py", tmp / "typed", "notepad"])  # another program that is open, by the name of one that everybody knows
expect(pump(5, lambda: find("Welcome to LibreWispr") and find("Download")), f"it opens on the welcome page, {time.monotonic() - opened:.1f} s after starting")
expect(not find("Next") and not find("The key"), "with one thing to do")
pump(0.7)
shot("1-open")
click("Download")
expect(pump(5, lambda: a.hub._jobs and find("What will you use it for?") and find("Next").property("enabled")), "one click starts the download, and it asks what else LibreWispr is wanted for")
shot("1-uses")
click("Next")
expect(pump(3, lambda: find("The key and the microphone")), "and then there's something to try meanwhile")
shot("2-checking")
hold(1.5)
expect(pump(3, lambda: find("It works.") and find("It hasn't heard you yet.") and find("The microphone is silent") and find("Choose a microphone")), "the key arrives, and a silent microphone is noticed, while it downloads")
shot("3-silent")
voice("speech")
key("Control_R", True)
pump(2.5)
shot("4-holding")
key("Control_R", False)
expect(pump(2, lambda: a.engine.state == "idle" and find("It hears you.") and find("While you wait")), "with the right one, both are ticked off")
expect(a.store.history() == [], "and nothing was written down")
shot("5-both")
clicked = time.monotonic()
expect(pump(120, lambda: a.hub._server["ok"]), f"speech is ready {time.monotonic() - clicked:.0f} s later")
expect(pump(40, lambda: find("Next").property("enabled")) and find("The key and the microphone"), "nobody is moved on without a click")
shot("6-ready")
expect(pump(240, lambda: a.hub._server["llm"] and not a.hub._jobs), "and then the clean-up")
came = time.monotonic()
expect(pump(40, lambda: find("Next").property("enabled")), f"which is used once before the first sentence: {time.monotonic() - came:.0f} s")
click("Next")
expect(pump(3, lambda: find("Hold the key and talk")), "then the first try")
shot("7-hold")
for _ in range(3):
    let_go = hold(5.4)
    expect(pump(20, lambda: says("seconds after you let go.")), f"the words land in the box {time.monotonic() - let_go:.1f} s after letting go")
    pump(1.6)
    if not a.hub.tries.last["rough"]:
        break
    expect(says("This one wasn't tidied up in time"), "this computer is so busy that the clean-up wasn't done, and the page says so")
    a.window.activeFocusItem().setProperty("text", "")
said = a.store.history()[0]["text"]
box = next(c for c in [a.window.activeFocusItem()] if c)
expect(box.property("text") == said and "Thursday" in said and "Friday" not in said, f"cleaned up: {box.property('text')!r}")
shot("8-landed")
click("Next")
expect(pump(3, lambda: find("Two taps for hands-free")), "the second try")
tap()
tap()
expect(pump(1, lambda: a.engine.free and find("once when you're done")), "two taps, and it says how to end it")
pump(5.4)
shot("9-free")
tap()
expect(pump(20, lambda: says("seconds after you tapped the key.")), "one more, and the words are there")
click("Next")
expect(pump(3, lambda: find("Just talk")), "the third")
hold(5.4)
expect(pump(20, lambda: says("seconds after you let go.")), "however somebody likes it")
pump(1.6)
shot("10-talk")
click("Next")
expect(pump(3, lambda: find("Your own words") and find("Skip the rest")), "then it asks for the user's own words, and one click skips that")
shot("11-words")
voice("names")
dictated = len(a.store.history())
a.window.activeFocusItem().setProperty("text", "Kubernetes, Priya, Tailscale, Anoushka")
pump(0.3)
key("Control_R", True)
pump(2)
shot("12-saying")
pump(3.2)
key("Control_R", False)
expect(pump(20, lambda: a.hub.teach.rows), "they are said once")
pump(0.3)
rows = {r["word"]: (r["heard"], r["how"]) for r in a.hub.teach.rows}
expect(rows["Kyra"][1] == "sure" and sum(how in ("sure", "right") for _, how in rows.values()) >= 4 and find(f'Heard "{rows["Kyra"][0]}". From now on it writes Kyra.'), f"it says what it heard: {rows}")
expect(len(a.store.history()) == dictated and {w["word"] for w in a.store.words()} == set(rows), "that's in the dictionary, and not in the history")
shot("13-said")
for title in ("How your words are written", "What is kept"):
    click("Next")
    expect(pump(3, lambda: find(title)), f"nothing was ticked, so there's only: {title}")
click("Next")
tries = a.hub.tries
expect(pump(3, lambda: find("words a minute, just now") and find("Notepad")), f"at the end, how fast that was, and where to go on: {tries.words} words in {tries.seconds} s are {tries.speed} a minute")
expect(tries.seconds > 14 and tries.speed == round(tries.words / tries._seconds * 60) and 60 < tries.speed < 220, "which is plausible")
shot("14-end")
click("Notepad")
expect(pump(3, lambda: (a.engine.desktop.focused() or {}).get("class") == "notepad") and not a.window.isVisible(), "one click, and the other program is in front")
expect(a.config["setup_done"] and a.config["updates"] == "yes" and system.starts_at_login() and tmp in system._login_file().parents, "it's set up, and starts at login")
expect(pump(2, lambda: a.engine.notice == "Click where you want to write"), "with a word about what to do there")
voice("speech")
hold(5.4)
typed = tmp / "typed"
expect(pump(20, lambda: "Thursday" in (typed.read_text() if typed.exists() else "")), "the first dictation into a program of their own")
a.show()
expect(pump(2, lambda: find(said) and find(a.hub.greeting)) and a.hub.greeting.endswith(", Kyra"), "from then on it opens on Home, and knows the name")
shot("15-home")
editor.terminate()
print(f"{len(failures)} failures" if failures else "all good", flush=True)
a.engine.shutdown()
a.client.local.stop()
a.client.local_llm.stop()
shutil.rmtree(tmp, ignore_errors=True)
sys.stdout.flush()
os._exit(bool(failures))
