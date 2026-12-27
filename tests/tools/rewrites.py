"""Rewriting marked text in real programs, with real keys: the first one, another one from the list, the way back, another version, and the last dictation. Only what was marked is ever replaced.
The model is a stand-in that writes everything in capitals, because this is about the programs.

usage: nested.sh quiet.sh python rewrites.py [NAME…]      on a hidden X11 display. Programs that aren't installed are left out. SOTTO_SHOTS=folder keeps pictures."""
import faulthandler
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

assert os.environ.get("DISPLAY", ":0") != ":0" or os.environ.get("CI"), "only on a hidden display"
assert os.environ.get("SOTTO_QUIET"), "only inside quiet.sh: on the real message bus, programs that are already open would show the new window on the real screen"
here = Path(__file__).resolve().parent
tmp = Path(tempfile.mkdtemp(prefix="sotto-rewrites-"))
for v in ("CONFIG", "DATA", "CACHE"):
    os.environ[f"XDG_{v}_HOME"] = str(tmp)
sys.path.insert(0, str(here.parents[1]))
(tmp / "sotto").mkdir()
(tmp / "silence.pcm").write_bytes(bytes(320000))
(tmp / "speech.pcm").write_bytes((here.parent / "data/speech.wav").read_bytes()[44:])
MIC = f"{sys.executable} {here / 'fake_mic.py'} {tmp}/%s.pcm"
(tmp / "sotto/config.json").write_text(json.dumps({"setup_done": True, "setup_seen": True, "sound": "off", "stt_source": "server", "stt_url": "http://127.0.0.1:9/v1", "cleanup": False, "mic_ready": False, "mic_command": MIC % "silence"}))

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from Xlib import XK, X, display  # noqa: E402
from Xlib.ext import xtest  # noqa: E402

from sotto import app  # noqa: E402

app.Client.can_edit = property(lambda s: True)
app.Client.wake_editor = lambda s: None
app.Client.check = lambda s, warm=False, about=None: {"ok": True, "message": "", "llm": False, "clean": ""}
asked, SLOW = [], [0.15]


def rewrite(self, kind, order, words, personal, others=(), halt=None):
    asked.append((kind, words, list(others)))
    time.sleep(SLOW[0])
    if "](" in words or "**" in words:
        return words.replace("Please read", "Have a look at")
    return words.upper() if not others else words.title() + "!" * len(others)


app.Client.rewrite = rewrite
faulthandler.dump_traceback_later(int(os.environ.get("AT_MOST", 570)), exit=True)  # if it ever hangs, say where
a = app.App(sys.argv[:1], hidden=True)
a.hub.poll.stop()
d = display.Display()
failures, running, only = [], [], sys.argv[1:]
NAMES = {" ": "space", ".": "period", ",": "comma"}


def pump(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        a.qt.processEvents()
        if until():
            return True
        time.sleep(0.002)
    return until()


def press(name, down):
    xtest.fake_input(d, X.KeyPress if down else X.KeyRelease, d.keysym_to_keycode(XK.string_to_keysym(name)))
    d.sync()


def key(name, *held):
    for n in (*held, name):
        press(n, True)
    for n in (name, *reversed(held)):
        press(n, False)


def typed(words):
    for ch in words:
        key(NAMES.get(ch, ch), *(["Shift_L"] if ch.isupper() else []))
        pump(0.012)


def expect(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    ok or failures.append(what)
    return ok


def start(cmd, wait):
    home = tempfile.mkdtemp(prefix="home-", dir=tmp)
    p = subprocess.Popen([str(c) for c in cmd], env={**os.environ, "HOME": home, **{f"XDG_{v}_HOME": home for v in ("CONFIG", "DATA", "CACHE")}}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    running.append(p)
    pump(wait)
    return p


def stop(p):
    running.remove(p)
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    pump(0.4)


def primary():
    p = subprocess.Popen(["xclip", "-o", "-selection", "primary"], stdout=subprocess.PIPE, text=True)
    pump(8, lambda: p.poll() is not None)
    p.poll() is None and p.kill()
    return p.communicate()[0]


def everything():
    """All that is in the box in front, as the program itself gives it. It's marked afterwards."""
    key("a", "Control_L")
    pump(0.3)
    return primary()


def rewrite_key(*more, hold=0.05):
    """The dictation key and R, more keys, and let go."""
    press("Control_R", True)
    pump(0.12)
    key("r")
    pump(hold)
    for k in more:
        key(k)
        pump(0.06)
    press("Control_R", False)


def done(seconds=5):
    pump(0.15)
    ok = pump(seconds, lambda: not a.engine.working and not a.engine.pending)
    pump(0.3)
    return ok


def shot(name):
    if folder := os.environ.get("SOTTO_SHOTS"):
        pump(0.35)
        Path(folder).mkdir(parents=True, exist_ok=True)
        QGuiApplication.primaryScreen().grabWindow(0).save(f"{folder}/{name}.png")


def click_on(name):
    """A real click on one of the card's buttons."""
    def items(at):
        for c in at.childItems():
            if c.isVisible():
                yield c
                yield from items(c)
    b = next(c for c in items(a.pill.contentItem()) if c.property("label") == name and c.property("strong") is not None)
    at = b.mapToGlobal(QPointF(b.width() / 2, b.height() / 2))
    xtest.fake_input(d, X.MotionNotify, x=int(at.x()), y=int(at.y()))
    d.sync()
    pump(0.2)
    for kind in (X.ButtonPress, X.ButtonRelease):
        xtest.fake_input(d, kind, 1)
        d.sync()
        pump(0.04)


def dictate(words):
    e = a.engine
    s = e._new_session(e.desktop.focused())
    e.pending.append(s)
    e._done.emit(s, {"raw": words, "text": words, "polished": False, "plain": words, "enter": False})
    pump(3, lambda: not e.working)
    pump(0.3)


def round_trip(name, cmd, wait, marks=True):
    """`marks`: its undo marks the old text again, so another version can take its place."""
    if only and name not in only or not shutil.which(str(cmd[0])):
        return print(f"     {name}: isn't here", flush=True)
    p = start(cmd, wait)
    r = a.rewrites
    try:
        for _ in range(8):  # a browser may still be loading, and swallow the first letters
            typed("keep this and change that")
            pump(0.4)
            if everything().strip() == "keep this and change that":
                break
            pump(1)
            key("a", "Control_L"), key("BackSpace")
        QGuiApplication.clipboard().setText("COPIED")
        front = a.engine.desktop.focused()

        def mark():
            """The last eleven letters."""
            key("End")
            for _ in range(11):
                key("Left", "Shift_L")
            pump(0.3)
        mark()
        begun = time.monotonic()
        rewrite_key()
        pump(5, lambda: r.card)
        took = time.monotonic() - begun - SLOW[0]
        shot(f"{name}-card")
        expect(asked[-1] == ("tidy", "change that", []) and r.card and a.engine.desktop.focused()["window"] == front["window"], f"{name}: the first one is done with what is marked, {took * 1000:.0f} ms without the model, and the keyboard stays where it was")
        done()
        expect(everything().strip() == "keep this and CHANGE THAT", f"{name}: nothing else has changed: {primary().strip()!r}")
        expect(pump(3, lambda: QGuiApplication.clipboard().text() == "COPIED"), f"{name}: what was copied is there again")
        key("a", "Control_L"), key("BackSpace"), typed("keep this and change that")
        mark()
        rewrite_key("3", hold=0.4)
        done()
        expect(asked[-1][0] == "friendlier" and r.card, f"{name}: the third one, by its number")
        click_on("Undo")
        done()
        expect(everything().strip() == "keep this and change that", f"{name}: a click on Undo brings the old text back, and no 3 was typed: {primary().strip()!r}")
        mark()
        rewrite_key("Down", "Down", "Down", "Up")
        done()
        expect(asked[-1][0] == "friendlier" and pump(2, lambda: r.card), f"{name}: with the arrows, which the program doesn't get: {asked[-1]}, {a.engine.notice!r}")
        click_on("Again")
        pump(5, lambda: len(asked[-1][2]) == 1)
        done()
        now = everything().strip()
        if marks:
            expect(now == "keep this and Change That!", f"{name}: another version takes the place of the one before: {now!r}, {a.engine.notice!r}")
        else:
            expect(now == "keep this and change that" and a.engine.notice.startswith("Your text is as it was") and QGuiApplication.clipboard().text() == "Change That!", f"{name}: another version is copied, and the old text is back: {now!r}, {a.engine.notice!r}")
        key("a", "Control_L"), key("BackSpace")
        pump(0.3)
        typed("before ")
        pump(0.3)
        dictate("And this was said.")
        n = len(asked)
        rewrite_key()
        done()
        pump(1, lambda: r.card)
        now = everything().strip()
        if len(asked) > n:
            expect(now == "before AND THIS WAS SAID.", f"{name}: nothing marked, so it's the last dictation: {now!r}")
        else:
            expect(now == "before And this was said." and a.engine.notice.startswith("Mark some text first"), f"{name}: the last dictation can't be replaced here, and is left alone: {now!r}")
        key("End")
        pump(0.3)
        n = len(asked)
        rewrite_key()
        done()
        expect(len(asked) == n, f"{name}: with nothing marked and the cursor moved, nothing happens")
    finally:
        stop(p)


def terminal():
    """Nothing can be replaced there. But whoever talks first and then presses R gets only the new text typed."""
    if only and "terminal" not in only or not shutil.which("xterm"):
        return
    out = tmp / "terminal.txt"
    p = start(["xterm", "-e", "sh", "-c", f"stty -echo; cat > {out}"], 2)
    a.config.data["mic_command"] = MIC % "speech"
    a.client.transcribe = lambda pcm, *x, **k: "fix the broken button" if len(pcm) > 40000 else ""
    a.client.clean = lambda raw, *x, **k: ("Fix the broken button.", True)
    press("Control_R", True)
    pump(4)
    key("r")
    pump(0.5)
    title = a.rewrites.title
    shot("list-said")
    key("5")
    pump(0.1)
    press("Control_R", False)
    done(10)
    key("Return")
    pump(0.5)
    now = out.read_text().strip()
    expect(title == "Rewrite what you've said" and now == "FIX THE BROKEN BUTTON." and asked[-1][0] == "prompt", f"terminal: talk, press R and 5, and only the new text is typed: {now!r}")
    a.config.data["mic_command"] = MIC % "silence"
    stop(p)


def formatted():
    """A link, a list and a bold word in a mail. The program copies them as HTML, the model gets Markdown, and the mail gets them back. A picture would be gone, so there the text is left alone."""
    if only and "formatted" not in only or not Path(CHROME).exists():
        return
    rich = tmp / "rich.html"
    rich.write_text("<title>-</title><body style='margin:0'><div contenteditable id=e style='height:60vh;font:20px sans-serif'><p>Please read <a href='https://example.com/plan?id=7'>the plan</a> <b>today</b>:</p><ul><li>the costs</li><li>who does what</li></ul></div>"
                    "<script>const e=document.getElementById('e'); e.focus(); const tell=()=>document.title=e.innerHTML; e.oninput=tell; tell()\nonkeydown=k=>{if(k.key==='F4'){e.innerHTML='<p>Look at this: <img src=x alt=\"the chart of the year\"></p>'; tell()}}</script>")
    p = start([CHROME, "--no-sandbox", "--no-first-run", "--password-store=basic", "--disable-gpu", f"--user-data-dir={tmp / 'rich'}", f"--app=file://{rich}"], 5)

    def now():
        return a.engine.desktop.focused()["title"]
    before = now()
    key("a", "Control_L")
    pump(0.3)
    rewrite_key()
    done()
    got = now()
    shot("formatted")
    expect('Have a look at' in got and '<a href="https://example.com/plan?id=7">the plan</a>' in got and "<b>today</b>" in got.replace("<b style", "<b").replace("strong>", "b>") and got.count("<li") == 2, f"formatted: the link, the bold word and the list are still there: {got}")
    a.rewrites.undo()
    done()
    expect(now() == before, f"formatted: and Undo brings back exactly what was there: {now()}")
    n = len(asked)
    key("F4")
    pump(0.3)
    key("a", "Control_L")
    pump(0.3)
    rewrite_key()
    done()
    expect(len(asked) == n and a.engine.notice == "Left as it was" and "<img" in now(), f"formatted: with a picture in it, it's left alone: {a.engine.detail!r}")
    stop(p)


def slip():
    """The program goes away in the middle of it."""
    if only and "slip" not in only:
        return
    p = start([sys.executable, here / "boxes.py", "plain", tmp / "one.txt"], 1.5)
    typed("change that")
    key("a", "Control_L")
    pump(0.3)
    SLOW[0] = 2.5
    rewrite_key()
    pump(1)
    q = start([sys.executable, here / "boxes.py", "plain", tmp / "two.txt"], 1)
    done()
    SLOW[0] = 0.15
    expect(not (tmp / "two.txt").exists() and (tmp / "one.txt").read_text() == "change that" and QGuiApplication.clipboard().text() == "CHANGE THAT", f"another window came to the front: neither is touched, and the new text is copied. {a.engine.notice!r}")
    stop(q)
    key("a", "Control_L")
    pump(0.3)
    SLOW[0] = 2.5
    rewrite_key()
    pump(1)
    key("Escape")
    pump(0.3)
    expect(a.engine.notice == "Stopped" and not a.engine.pending, "Escape stops it")
    pump(2.5)
    SLOW[0] = 0.15
    expect((tmp / "one.txt").read_text() == "change that", "and nothing comes of it later")
    stop(p)


CHROME = next(filter(None, (os.environ.get("SOTTO_CHROME"), *(shutil.which(n) for n in ("google-chrome", "chromium", "chromium-browser")), *map(str, Path.home().glob(".cache/ms-playwright/chromium-*/*/chrome")))), "no-chrome")
page = tmp / "page.html"
page.write_text("<title>Notes</title><body style='margin:0'><div contenteditable id=e style='height:90vh;font:20px sans-serif'></div><script>e.focus()</script>")
area = tmp / "area.html"
area.write_text("<title>Form</title><textarea id=e style='width:95vw;height:90vh;font:20px sans-serif'></textarea><script>e.focus()</script>")
round_trip("qt", [sys.executable, here / "boxes.py", "plain", tmp / "box.txt"], 1.5, marks=False)
round_trip("xed", ["xed", "--new-window"], 3)
for kind, file in (("textarea", area), ("editable", page)):
    round_trip(kind, [CHROME, "--no-sandbox", "--no-first-run", "--password-store=basic", "--disable-gpu", f"--user-data-dir={tmp / kind}", f"--app=file://{file}"], 5)
terminal()
formatted()
slip()
for p in list(running):
    stop(p)
a.engine.shutdown()
print("FAILED: " + "; ".join(failures) if failures else "all good", flush=True)
shutil.rmtree(tmp, ignore_errors=True)
os._exit(bool(failures))
