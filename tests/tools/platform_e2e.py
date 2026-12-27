"""The whole app on this operating system: a real key press, a recorded sentence, a real paste.
Runs on CI for macOS, Windows and Linux. Takes over the keyboard for about 20 seconds.

usage: platform_e2e.py [model folder]   with a folder, speech recognition is the real built-in model
SOTTO_TEST_KEY: another dictation key than the usual one: Caps_Lock or Control_Super (not on macOS), F13 (only on Windows), F5, Menu or Insert (only on Linux), or Fn (only on macOS)"""
import faulthandler
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

faulthandler.enable(all_threads=True)  # if it crashes, it says where, in all threads
here = Path(__file__).resolve().parent
tmp = Path(tempfile.mkdtemp(prefix="sotto-platform-"))
for v in ("CONFIG", "DATA", "CACHE"):
    os.environ[f"XDG_{v}_HOME"] = str(tmp)
os.environ["SOTTO_DEBUG"] = "1"
if len(sys.argv) > 1:
    os.environ["SOTTO_MODELS"] = sys.argv[1]
sys.path[:0] = [str(here.parents[1]), str(here)]

KEY = os.environ.get("SOTTO_TEST_KEY", "")
SAID = "um can you send me the report by friday no wait thursday end of day"
CLEAN = "Can you send me the report by Thursday end of day?"


class Server(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, kind="application/json"):
        self.send_response(200)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(b'{"data": []}')

    def do_POST(self):
        asked = self.rfile.read(int(self.headers["content-length"]))
        if self.path.endswith("transcriptions"):
            return self._send(json.dumps({"text": SAID}).encode())
        told, said = (json.loads(asked)["messages"][n]["content"] for n in (0, -1))
        reply = CLEAN
        if said.startswith("<text>"):  # a saved rewrite
            reply = "SHORT" if "make it shorter" in told.lower() else "EDITED " + said.removeprefix("<text>\n").removesuffix("\n</text>").upper()
        if "<instruction>" in said:  # editing by voice: answer with proof of what arrived
            reply = "EDITED " + said.split("<selected_text>\n")[1].split("\n</selected_text>")[0].upper() if "<selected_text>" in said else "WRITTEN"
        self._send(b"data: " + json.dumps({"choices": [{"delta": {"content": reply}}]}).encode() + b"\n\ndata: [DONE]\n\n", "text/event-stream")


srv = ThreadingHTTPServer(("127.0.0.1", 0), Server)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_port}/v1"

pcm = tmp / "speech.pcm"
pcm.write_bytes((here.parent / "data/speech.wav").read_bytes()[44:])
mic = f"{sys.executable} {here / 'fake_mic.py'} {pcm}"
(tmp / "sotto").mkdir()
(tmp / "sotto/config.json").write_text(json.dumps({
    **({"hotkey": KEY} if KEY else {}),
    "setup_done": True, "sound": "off", "mic_command": mic, "stt_source": "builtin" if len(sys.argv) > 1 else "server", "stt_local": os.environ.get("SOTTO_TEST_MODEL", "parakeet-small"),
    "keep_said": 1, "capture_known": ["lecture", "meeting"], "capture_folder": str(tmp / "notes"), "stt_url": url, "stt_model": "x", "llm_source": "server", "llm_url": url, "llm_model": "x"}))

from PySide6.QtGui import QGuiApplication, QTextCursor  # noqa: E402
from PySide6.QtWidgets import QPlainTextEdit  # noqa: E402

from forward import bring  # noqa: E402
from sotto import app, desktop  # noqa: E402

if sys.platform == "win32":
    from sotto.desktop import windows as W
    CODES = {"hot": 0xA3, "space": 0x20, "escape": 0x1B, "shift": 0xA0, "reply": 0xA4, "enter": 0x0D, "two": 0x32, "z": 0x5A, "n": 0x4E, "j": 0x4A, "r": 0x52, "tab": 0x09, "ask": W.user32.VkKeyScanW(ord("?")) & 0xFF}
    LAST = ("reply", "shift", "z")
    HOT = {"Caps_Lock": [0x14], "Control_Super": [0xA2, 0x5B], "F13": [0x7C]}.get(KEY, [CODES["hot"]])

    def key(name, down):
        W.send_keys([(k, down) for k in (HOT if name == "hot" else [CODES[name]])], tag=0)

    def capitals():
        return bool(W.user32.GetKeyState(0x14) & 1)

    def button(down, number=1):
        """The back button of a mouse, or another movement of it."""
        event = W.INPUT(0)
        event.u.mi = W._MouseInput(number == 0, 0, number, 0x0001 if number == 0 else 0x0080 if down else 0x0100, 0, 0)  # MOVE, XDOWN, XUP
        W.user32.SendInput(1, W.ctypes.byref(event), W.ctypes.sizeof(W.INPUT))
elif sys.platform == "darwin":
    import Quartz as Q
    CODES = {"hot": 61, "space": 49, "escape": 53, "shift": 56, "reply": 55, "enter": 36, "two": 19, "control": 59, "v": 9, "n": 45, "j": 38, "r": 15, "tab": 48, "ask": 44}
    LAST = ("control", "reply", "v")
    FLAGS = {"hot": Q.kCGEventFlagMaskAlternate | 0x40, "shift": Q.kCGEventFlagMaskShift | 0x2, "reply": Q.kCGEventFlagMaskCommand | 0x8, "control": Q.kCGEventFlagMaskControl | 0x1}
    if KEY == "Fn":
        CODES["hot"], FLAGS["hot"] = 63, Q.kCGEventFlagMaskSecondaryFn
    held = set()

    def key(name, down):
        e = Q.CGEventCreateKeyboardEvent(None, CODES[name], down)
        if name in FLAGS:
            (held.add if down else held.discard)(name)
            Q.CGEventSetType(e, Q.kCGEventFlagsChanged)
        Q.CGEventSetFlags(e, sum(FLAGS[h] for h in held))
        Q.CGEventPost(Q.kCGHIDEventTap, e)

    def button(down):
        """The back button of a mouse, where the pointer is."""
        at = Q.CGEventGetLocation(Q.CGEventCreate(None))
        Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateMouseEvent(None, Q.kCGEventOtherMouseDown if down else Q.kCGEventOtherMouseUp, at, 3))
else:
    from Xlib import XK, X, display
    from Xlib.ext import xtest
    _d = display.Display()
    CODES = {"hot": "Control_R", "space": "space", "escape": "Escape", "shift": "Shift_L", "reply": "Alt_L", "enter": "Return", "two": "2", "z": "z", "n": "n", "j": "j", "r": "r", "tab": "Tab", "ask": "question"}
    LAST = ("reply", "shift", "z")
    HOT = {"": [CODES["hot"]], "Control_Super": ["Control_L", "Super_L"]}.get(KEY, [KEY])

    def key(name, down):
        for k in HOT if name == "hot" else [CODES[name]]:
            xtest.fake_input(_d, X.KeyPress if down else X.KeyRelease, _d.keysym_to_keycode(XK.string_to_keysym(k)))
        _d.sync()

    def capitals():
        return bool(_d.screen().root.query_pointer().mask & X.LockMask)

    def button(down):
        """The back button of a mouse."""
        xtest.fake_input(_d, X.ButtonPress if down else X.ButtonRelease, 8)
        _d.sync()

if KEY == "Fn":
    from sotto.desktop import macos
    globe_before = macos.globe()
    macos.globe(2)  # it opens the emoji window, as on a new Mac
print("permission:", desktop.permission() or "none needed", flush=True)
a = app.App(sys.argv[:1], hidden=True)
box = QPlainTextEdit()
box.setWindowTitle("Text box")
box.resize(640, 320)
box.show()
box.raise_()
box.activateWindow()
failures = []
reached = []  # what comes through to the app in front of a dictation key that does something by itself
box.keyPressEvent = lambda e, usual=box.keyPressEvent: (reached.append(e.key()), usual(e))


def pump(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        a.qt.processEvents()
        if until():
            return True
        time.sleep(0.005)
    return until()


def expect(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    ok or failures.append(what)


def tap(name):
    key(name, True)
    pump(0.06)
    key(name, False)


pump(2.5)
expect(a.pill.isVisible(), "the pill is on screen")
print("focused:", {k: v for k, v in (a.engine.desktop.focused() or {}).items()}, flush=True)
QGuiApplication.clipboard().setText("ORIGINAL")
pump(0.3)

key("hot", True)
expect(pump(2, lambda: a.engine.state == "recording"), "holding the key starts recording")
pump(5.4)
key("hot", False)
begun = time.monotonic()
expect(pump(10, lambda: "report" in box.toPlainText()), "the text is pasted into the focused app")
print(f"     {round((time.monotonic() - begun) * 1000)} ms after letting go: {box.toPlainText()!r}", flush=True)
expect(box.toPlainText() == CLEAN, "and it is the cleaned-up text")
if h := a.store.history():
    print(f"     heard: {h[0]['raw']!r}", flush=True)
    expect("report by" in h[0]["raw"].lower(), "speech was recognised")

    def kept():
        return a.hub.replay.of(h[0])
    expect(pump(5, kept) and abs(len(app.replay.unpack(kept())) / 32000 - h[0]["speech_s"]) < 0.3, "its sound is kept, because that is what was chosen, from the first word to the last")
expect(pump(9, lambda: QGuiApplication.clipboard().text() == "ORIGINAL"), "the clipboard is put back")


def last():
    """The shortcut for the last dictation, pressed and let go by hand."""
    for k in LAST:
        key(k, True)
        pump(0.05)
    pump(0.8)  # long enough for the keyboard to repeat it
    for k in reversed(LAST):
        key(k, False)
        pump(0.05)


last()
expect(pump(3, lambda: box.toPlainText().count(CLEAN) == 2), f"{a.engine.lastLabel} pastes it again: {box.toPlainText()!r}")
pump(0.5)
expect(box.toPlainText().replace(CLEAN, "").strip() == "" and a.engine.recorder is None and box.isActiveWindow(), "and does nothing else")
a.hub.copy("COPIED")  # in LibreWispr's own window, before the clipboard has been put back
pump(2.5)
expect(QGuiApplication.clipboard().text() == "COPIED", f"what is copied soon after a paste stays on the clipboard: {QGuiApplication.clipboard().text()!r}")
QGuiApplication.clipboard().setText("ORIGINAL")
box.setPlainText("")
sound = tmp / "failed.wav"
sound.write_bytes((here.parent / "data/speech.wav").read_bytes())
failed = a.store.add_failed("", 5.5, "The server didn't answer", str(sound))
last()
expect(pump(15, lambda: "report" in box.toPlainText()), f"when the last dictation failed, the same keys try it again and paste it: {box.toPlainText()!r}")
expect(not a.store.entry(failed)["failed"] and not sound.exists(), "and it's in the history like any other")
pump(9, lambda: QGuiApplication.clipboard().text() == "ORIGINAL")
box.setPlainText(CLEAN)
box.moveCursor(QTextCursor.MoveOperation.End)

tap("hot")
pump(0.12)
tap("hot")
expect(pump(1, lambda: a.engine.free), "double-tap goes hands-free")
pump(1.3)
tap("escape")
expect(pump(1, lambda: a.engine.state == "notice"), "Escape cancels")
a.engine._dismiss()
a.engine.last = None

before = box.toPlainText()
key("hot", True)
pump(0.1)
tap("space")
key("hot", False)
expect(pump(1.5, lambda: a.notes.active), "the key plus Space starts a long recording")
expect(box.toPlainText() == before, "and the space isn't typed")
pump(5.6)
key("hot", True)
pump(0.1)
tap("space")
key("hot", False)
expect(pump(2, lambda: not a.notes.active), "the same again stops it")
expect(pump(10, lambda: a.notes.waiting == 0 and a.store.notes()[0]["parts"] > 0), "and its text is saved")
expect(pump(5, lambda: len(box.toPlainText()) > len(before) + 15), f"and typed where it was started: {box.toPlainText()[len(before):]!r}")


# one other window's picture, for slides
import subprocess  # noqa: E402

from sotto import slides  # noqa: E402

show = subprocess.Popen([sys.executable, here / "slideshow.py", "60"])
pump(4)
found = a.engine.desktop.windows() if hasattr(a.engine.desktop, "windows") else []
print("     windows:", [(w["app"], w["title"]) for w in found], flush=True)
other = next((w for w in found if "Zoom" in w["title"]), None) or next((w for w in found if "python" in w["app"].lower() and w["title"] != "Text box"), None)
picture = other and a.engine.desktop.picture(other["id"])
if picture is None and sys.platform == "darwin":
    print("     macOS doesn't let this test see other windows (Screen Recording permission)", flush=True)
else:
    expect(picture is not None and picture.width() > 500 and slides.small(picture).std() > 6, f"another window's picture can be taken: {picture and (picture.width(), picture.height(), round(float(slides.small(picture).std())))}")
    if picture and os.environ.get("SOTTO_SHOTS"):
        Path(os.environ["SOTTO_SHOTS"]).mkdir(exist_ok=True)
        picture.save(os.environ["SOTTO_SHOTS"] + "/other-window.png")

# capture: the outline, in the right place, on every system
import numpy as np  # noqa: E402
from PySide6.QtCore import QRect  # noqa: E402

from sotto import outline, playing, shared  # noqa: E402

shots = Path(os.environ.get("SOTTO_SHOTS", tmp))
shots.mkdir(exist_ok=True)


def screen(name):
    if sys.platform == "darwin":
        subprocess.run(["screencapture", "-x", str(shots / f"{name}.png")])
    else:
        QGuiApplication.primaryScreen().grabWindow(0).save(str(shots / f"{name}.png"))


def framed(window):
    """Is the outline just around this window?"""
    place = a.engine.desktop.place(window)
    where, room = outline.on_screen(place["rect"]) if place else (QRect(), QRect())
    sides = a.capture.outline.windows[:4]
    union = QRect()
    for w in sides:
        union |= w.geometry()
    want = where.adjusted(-3, -3, 3, 3) & room
    print(f"     window {place}, outline {union.getRect()}, expected {want.getRect()}", flush=True)
    return len(sides) == 4 and all(w.isVisible() for w in sides) and union == want


print("     sound:", playing.available(), "| permission:", playing.permission() or "none needed", "| front:", a.engine.desktop.front(), flush=True)
box.raise_()
box.activateWindow()
pump(0.5)
before = box.toPlainText()
key("hot", True)
pump(0.35)  # quicker than a quarter of a second, Option and N are a sign on a Mac
tap("n")
pump(0.05)
key("hot", False)
expect(pump(4, lambda: a.capture.running), "the key plus N takes notes of the window in front")
if a.capture.running:
    pump(0.8)
    front = a.notes.window.get("id", 0)
    expect(framed(front), "with an outline around it")
    screen(f"{sys.platform}-outline")
    expect(box.toPlainText() == before, "and the N isn't typed")
    box.move(box.x() + 60, box.y() + 40)
    expect(pump(2, lambda: framed(front)), "the outline follows the window")
    tap("escape")
    expect(pump(3, lambda: not a.capture.running and not a.capture.outline.visible), "Escape throws it away, outline and all")
    expect(not list((tmp / "notes").glob("*.md")), "without a file left behind")
if other:
    begun = time.perf_counter()
    for _ in range(200):
        a.engine.desktop.place(other["id"])
    one = (time.perf_counter() - begun) / 200
    print(f"     looking where a window is takes {one * 1e6:.0f} µs, {1000 / a.engine.desktop.glance:.0f} times a second at rest: {one * 1000 / a.engine.desktop.glance * 100:.2f} % of one processor", flush=True)
    a.capture.begin(other["id"])
    pump(1)
    expect(a.capture.running and framed(other["id"]), "another app's window has its outline too")
    seen = a.engine.desktop.picture(other["id"])
    if seen is not None:
        p = shared.pixels(seen, 1)
        edge = np.concatenate([x.reshape(-1, 3) for x in (p[:26], p[-4:], p[:, :4], p[:, -4:])])  # where the frame and its label would be
        gold = int((np.abs(edge - np.array([0x3B, 0xB9, 0xF2])).sum(1) < 40).sum())
        expect(gold < 50, f"which isn't in the picture of the window: {gold}")  # macOS puts a small purple sign of its own in the title bar
    screen(f"{sys.platform}-capture")
    a.notes.stop()
    expect(not a.capture.outline.visible, "and it's gone at the end")
pump(1)
key("hot", True)
pump(0.25)
key("shift", True)
pump(0.1)
tap("n")
key("shift", False)
key("hot", False)
expect(pump(4, lambda: a.capture.picker.is_open), "with Shift, pick mode opens")
pump(0.5)
tap("tab")
pump(0.4)
screen(f"{sys.platform}-pick")
expect(bool(a.capture.picker.hot), f"Tab goes to a window: {a.capture.picker.words!r}")
tap("escape")
expect(pump(3, lambda: not a.capture.picker.is_open), "Escape leaves it")
pump(0.5)
show.kill()
box.raise_()
box.activateWindow()
pump(0.8)


# putting the last text right
box.setPlainText("Hello. ")
box.moveCursor(QTextCursor.MoveOperation.End)
box.setFocus()
pump(0.5)
session = a.engine._new_session(a.engine.desktop.focused())
a.engine.pending.append(session)
a.engine._done.emit(session, {"raw": "ask kowalsky about it", "text": "Ask Kowalsky about it.", "polished": False, "plain": "", "enter": False})
expect(pump(4, lambda: "Kowalsky" in box.toPlainText()), "a text with a wrong name in it")
pump(1)
key("hot", True)
pump(0.35)
tap("j")
pump(0.05)
key("hot", False)
expect(pump(4, lambda: a.fix.active), "the key plus J opens a card with it, which has the keyboard")
expect("j" not in box.toPlainText().lower() and a.right and a.right.findChild(object, "edit").property("text") == "Ask Kowalsky about it.", "and the J isn't typed")
if a.right:
    screen(f"{sys.platform}-fix")
    tap("tab")
    pump(0.2)
    a.right.findChild(object, "edit").setProperty("text", "Ask Kowalski about it.")
    tap("enter")
    expect(pump(3, lambda: not a.fix.isOpen), "Enter closes it")
    pump(1.5)
    if sys.platform == "linux":
        expect(box.toPlainText() == "Hello. Ask Kowalski about it.", f"the text is right where it was typed: {box.toPlainText()!r}")
    else:
        expect(box.toPlainText() == "Hello. Ask Kowalsky about it." and QGuiApplication.clipboard().text() == "Ask Kowalski about it.", f"the right version is on the clipboard, and the text is left alone: {box.toPlainText()!r}, {a.engine._notice!r}, {a.engine._detail!r}")
    expect("Kowalski" in [w["word"] for w in a.store.words()] and a.store.history()[0]["text"] == "Ask Kowalski about it.", "and it's learned")
    # The keyboard has to go back to another program, and there it matters.
    mirror = tmp / "other.txt"
    program = subprocess.Popen([sys.executable, here / "boxes.py", "plain", mirror])
    pump(5)
    front = lambda: (a.engine.desktop.focused() or {}).get("window")  # noqa: E731
    ours = os.getpid() if sys.platform == "darwin" else int(box.winId())
    if sys.platform == "win32":  # a program that was started by another doesn't come to the front by itself
        found = next((w["id"] for w in a.engine.desktop.windows() if w["title"] == "A box that plain"), 0)
        a.engine.desktop.to_front(found) if found else None
        pump(1)
    there = front()
    if there and there != ours:
        a.fix.open()
        expect(pump(4, lambda: a.fix.active), "the card opens over another program, and has the keyboard")
        tap("escape")
        expect(pump(3, lambda: not a.fix.isOpen) and pump(3, lambda: front() == there), "Escape closes it, and that program has the keyboard again")
    else:
        print("     another program didn't come to the front here", flush=True)
    if sys.platform == "win32" and there == found:  # what the menu of the tray does: a window that nobody sees takes the keyboard, and keeps it
        unseen = []

        @W.ctypes.WINFUNCTYPE(W.ctypes.c_bool, W.ctypes.c_void_p, W.ctypes.c_void_p)
        def each(hwnd, _):
            name = W.ctypes.create_unicode_buffer(200)
            W.user32.GetClassNameW(W.ctypes.c_void_p(hwnd), name, 200)
            unseen.extend([hwnd] if "Tray" in name.value and W._program(W.ctypes.c_void_p(hwnd))[1] == os.getpid() else [])
            return True
        W.user32.EnumWindows(each, None)
        if unseen:
            a.engine.desktop.to_front(unseen[0])
            pump(0.5)
            print("     after the menu, in front:", a.engine.desktop.focused(), flush=True)
            next(x for x in a.menu.actions() if x.text().startswith("Paste my last")).trigger()
            expect(pump(5, lambda: mirror.exists() and "Kowalski" in mirror.read_text(encoding="utf-8")), f"what is chosen in the menu of the tray is about the program used before it: {mirror.exists() and mirror.read_text(encoding='utf-8')!r}")
        else:
            print("     NOT PROVEN: the tray's own window isn't to be found", flush=True)
    program.kill()
    box.raise_()
    box.activateWindow()
    pump(1)


def edit(select, first, second):
    """Hold two keys, in either order, and speak an instruction."""
    box.setPlainText("keep this. change this")
    cursor = box.textCursor()
    if select:
        cursor.setPosition(11)
        cursor.setPosition(22, cursor.MoveMode.KeepAnchor)
    else:
        cursor.movePosition(cursor.MoveOperation.End)
    box.setTextCursor(cursor)
    box.activateWindow()
    box.setFocus()
    pump(0.5)
    QGuiApplication.clipboard().setText("ORIGINAL")
    pump(0.3)
    key(first, True)
    pump(0.1)
    key(second, True)
    editing = pump(1, lambda: a.engine.state == "recording" and a.engine.editing)
    pump(1.6)
    key(second, False)
    key(first, False)
    return editing


for order in (*([("shift", "hot")] if KEY != "Caps_Lock" else []), ("hot", "shift")):  # Shift first, then Caps Lock, is for capitals
    expect(edit(True, *order), f"{order[0]} then {order[1]} starts editing by voice")
    expect(pump(10, lambda: "EDITED" in box.toPlainText()), "the edit is pasted")
    expect(box.toPlainText() == "keep this. EDITED CHANGE THIS", f"only the selection changed: {box.toPlainText()!r}")
    expect(pump(9, lambda: QGuiApplication.clipboard().text() == "ORIGINAL"), "the clipboard is put back")
edit(False, *order)
expect(pump(10, lambda: "WRITTEN" in box.toPlainText()) and box.toPlainText() == "keep this. change thisWRITTEN", f"with nothing selected it writes at the cursor: {box.toPlainText()!r}")


def rewrite(select, *then):
    """Mark the end of the text, hold the dictation key for a moment and press R, and perhaps something else."""
    box.setPlainText("keep this. change this")
    c = box.textCursor()
    c.movePosition(QTextCursor.MoveOperation.End)
    if select:
        c.setPosition(len("keep this. "), QTextCursor.MoveMode.KeepAnchor)
    box.setTextCursor(c)
    QGuiApplication.clipboard().setText("ORIGINAL")
    pump(0.5)
    key("hot", True)
    pump(0.3)
    for k in ("r", *then):
        key(k, True)
        pump(0.1)
        key(k, False)
        pump(0.3)  # nobody lets go at once
    key("hot", False)


rewrite(True)
expect(pump(10, lambda: "EDITED" in box.toPlainText()) and box.toPlainText() == "keep this. EDITED CHANGE THIS", f"with one, what is marked is rewritten without a word: {box.toPlainText()!r}")
expect(pump(9, lambda: QGuiApplication.clipboard().text() == "ORIGINAL"), "the clipboard is put back")
a.engine._moved(False)  # as if somebody had typed since. Otherwise it would be about the last text of ours
rewrite(False)
expect(pump(6, lambda: a.engine.notice.startswith("Mark some text first")) and box.toPlainText() == "keep this. change this", f"with nothing marked it says so and writes nothing: {box.toPlainText()!r}")
rewrite(True, "two")
expect(pump(10, lambda: "SHORT" in box.toPlainText()) and box.toPlainText() == "keep this. SHORT", f"another one from the list, by its number, which isn't typed: {box.toPlainText()!r}")
expect(pump(3, lambda: a.rewrites.card and not a.engine.working) and box.isActiveWindow(), "a card says what was done, and the keyboard stays where it was")
a.rewrites.undo()
expect(pump(3, lambda: box.toPlainText() == "keep this. change this"), f"its Undo brings the old text back: {box.toPlainText()!r}")
rewrite(True)
pump(10, lambda: a.rewrites.card and not a.engine.working)
a.rewrites.again()
pump(10, lambda: not a.engine.pending and not a.engine.working)
pump(1)
now = box.toPlainText()
expect(now == "keep this. EDITED CHANGE THIS" or now == "keep this. change this" and QGuiApplication.clipboard().text() == "EDITED CHANGE THIS", f"another version takes its place, or the old text is back and the new one is copied: {now!r}, {a.engine.notice!r}")
pump(3)
box.setPlainText("")
key("hot", True)
pump(5.4)
tap("r")
pump(0.4)
expect(a.rewrites.title == "Rewrite what you've said" and a.rewrites.shown, "after some words, the list is about those")
key("hot", False)
expect(pump(12, lambda: box.toPlainText()) and box.toPlainText().strip() == "EDITED " + CLEAN.upper(), f"and only the rewritten ones are typed: {box.toPlainText()!r}")
pump(9, lambda: not a.engine.holding)
from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QObject, Qt  # noqa: E402

from sotto import agent, consent  # noqa: E402

shots = Path(os.environ.get("SOTTO_SHOTS", tmp))
shots.mkdir(exist_ok=True)
answers = []
threading.Thread(target=lambda: answers.append(agent.ask({"do": "search_dictations", "query": "report"})), daemon=True).start()
expect(pump(5, lambda: answers) and "report" in json.dumps(answers), "agents can reach the app and search what was dictated")
answers.clear()
threading.Thread(target=lambda: answers.append(agent.ask({"do": "ask_by_voice", "question": "Which report?"})), daemon=True).start()
expect(pump(3, lambda: a.cards.view["text"] == "Which report?") and a.card.isVisible(), "a question from an agent is shown")
pump(1)
expect(a.engine.recorder is None, "and opens no microphone")
a._place()  # as happens with every dictation
pump(0.3)
seen = QGuiApplication.primaryScreen().grabWindow(0)
seen.save(str(shots / f"{sys.platform}-card.png"))
k = seen.width() / QGuiApplication.primaryScreen().geometry().width()
spot = seen.toImage().pixelColor(round((a.card.x() + 60) * k), round((a.card.y() + a.card.height() - 14) * k))
expect(8 < min(spot.red(), spot.green(), spot.blue()) and max(spot.red(), spot.green(), spot.blue()) < 60, f"nothing covers it: {spot.name()}")
before = box.toPlainText()
key("reply", True)
pump(0.05)
key("hot", True)
pump(5.4)
key("hot", False)
key("reply", False)
expect(pump(10, lambda: answers) and "text" in answers[0] and answers[0]["text"], f"the reply key answers it: {answers}")
got = []
a.cards.news({"event": "asks", "name": "api", "questions": [{"text": "And this one?"}]}, got.append)
pump(1)
a.cards.talk()  # the card's button, for desktops without a reply key
expect(pump(2, lambda: a.engine.state == "recording") and a.engine.free, "the button on a card starts recording")
pump(5.4)
a.engine.stop()
expect(pump(10, lambda: got) and got[0]["answers"][0], f"and answers that card: {got}")
got = []
a.cards.news({"event": "asks", "name": "api", "questions": [{"text": "Which one?", "options": ["This", "That"]}]}, got.append)
pump(1)
key("reply", True)
pump(0.05)
key("hot", True)
pump(0.4)
tap("two")
pump(0.2)
key("hot", False)
key("reply", False)
expect(got == [{"answers": ["That"]}] and box.toPlainText() == before, f"a digit with the reply key picks an answer: {got}")



class Heard(QObject):
    """The keys that reach the app in front, and the back button of the mouse."""
    def __init__(self):
        super().__init__()
        self.keys, self.backs = [], 0

    def eventFilter(self, _, e):
        if e.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.MouseButtonRelease) and e.button() == Qt.MouseButton.BackButton:
            self.backs += 1
        if e.type() == QEvent.Type.KeyPress:
            self.keys.append(e.key())
        return False


heard = Heard()
box.installEventFilter(heard)
SLASH = {Qt.Key.Key_Slash, Qt.Key.Key_Question, Qt.Key.Key_division}
for wait, name in ((0.05, "pressed quickly, the two keys are the app's own shortcut"), (0.12, "and a little slower too")):
    key("hot", True)
    pump(wait)
    tap("ask")
    pump(0.4)  # and from then on it stays that, however long they are held
    tap("ask")
    key("hot", False)
    pump(0.6)
    alone = KEY in ("F13", "F5", "Menu", "Insert")  # no program has shortcuts with that one held, so the dictation goes on
    expect(len(SLASH & set(heard.keys)) == 1 and sum(k in SLASH for k in heard.keys) == 2 and a.asking.card["stage"] == "" and (alone or a.engine.state == "idle"), f"{name}: {[hex(k) for k in heard.keys]}, {a.engine.state}")
    pump(3 if alone else 0)  # until it has said that it heard nothing
    heard.keys.clear()
# a formatted snippet, into programs of their own: Qt hands a paste within this one to itself
a.store.add_snippet("my signature", "Best,\n**Zoë Müller**\n[our page](https://example.com/zoe)\n- weekdays\n- mornings")
for kind in ("formats", "plain"):
    mirror = tmp / f"{kind}.txt"
    program = subprocess.Popen([sys.executable, here / "boxes.py", kind, mirror])
    expect(front := bring(a.engine.desktop, program, f"A box that {kind}", pump), f"another program is in front, with a box that {kind}")
    if front:
        pump(1)
        was = (a.engine.desktop.focused() or {}).get("pid")
        key("hot", True)
        pump(1)
        still = (a.engine.desktop.focused() or {}).get("pid")
        expect(a.engine.recorder is not None and still == was != os.getpid(), f"holding the key leaves the keyboard with that program: it was {was}, now it is {still}, and we are {os.getpid()}")
        a.engine.cancel(silent=True)
        key("hot", False)
        pump(0.5)
        a.engine._moved(False)
        session = a.engine._new_session(a.engine.desktop.focused())
        a.engine.pending.append(session)
        a.engine._done.emit(session, {"raw": "my signature", "text": a.store.snippets()[0]["text"], "polished": False, "plain": "", "enter": False})
        pump(5, lambda: mirror.exists() and "mornings" in mirror.read_text("utf-8"))
        got = mirror.read_text("utf-8") if mirror.exists() else ""
        if kind == "plain":
            expect(got == "Best,\nZoë Müller\nour page (https://example.com/zoe)\n- weekdays\n- mornings", f"a formatted snippet arrives without its signs where only letters go: {got!r}")
        else:
            expect('href="https://example.com/zoe"' in got and "<li" in got and "Zoë Müller" in got and "font-weight:700" in got.partition("Zoë")[0][-60:] and "**" not in got, f"and with a bold name, a link and a list where they can be shown: {got[-900:]!r}")
        pump(2, lambda: not a.engine.holding)
    program.kill()
    box.raise_()
    box.activateWindow()
    pump(1)


def keyboard():
    """Whose it is, as the system sees it and as Qt does."""
    f, item = a.engine.desktop.focused() or {}, a.window.activeFocusItem()
    said = f"in front {f.get('class')!r} {f.get('title')!r}, ours: {f.get('pid') == os.getpid()}, window {f.get('window')} of {int(a.window.winId())}, active: {a.window.isActive()}, a box: {bool(item) and item.property('selectionStart') is not None}"
    if sys.platform == "win32":
        class Info(W.ctypes.Structure):
            _fields_ = [("size", W.w.DWORD), ("flags", W.w.DWORD), *((n, W.ctypes.c_void_p) for n in ("active", "focus", "capture", "menu", "moving", "caret")), ("box", W.w.RECT)]
        info = Info(W.ctypes.sizeof(Info))
        W.user32.GetGUIThreadInfo(0, W.ctypes.byref(info))
        said += f", Windows: active {info.active}, focus {info.focus}, flags {info.flags}"
    return said


class Everywhere(QObject):
    """Which of our objects gets a key."""
    def __init__(self):
        super().__init__()
        self.got = []

    def eventFilter(self, to, e):
        if e.type() == QEvent.Type.KeyPress or e.type() == QEvent.Type.ShortcutOverride and to.isWindowType():
            self.got.append(f"{to.objectName() or type(to).__name__} {hex(e.key())}{'' if e.type() == QEvent.Type.KeyPress else ' (a shortcut?)'}")
        return False


class Native(QAbstractNativeEventFilter):
    """What Windows itself hands to our windows: keys, letters, and who gets the keyboard."""
    NAMES = {0x6: "activate", 0x7: "focus", 0x8: "no focus", 0x100: "down", 0x101: "up", 0x102: "letter", 0x10F: "ime"}

    def __init__(self, got):
        super().__init__()
        self.got = got

    def nativeEventFilter(self, _kind, message):
        if sys.platform == "win32":
            m = W.w.MSG.from_address(int(message))
            if m.message in self.NAMES:
                self.got.append(f"Windows: {self.NAMES[m.message]} {m.wParam or 0:#x} for {m.hWnd}")
        return False, 0


class Trace:
    """Where a key goes: what our hook is told and answers (on Windows), what the system hands to our windows, and what Qt makes of it."""
    def __enter__(self):
        self.qt = Everywhere()
        self.got = self.qt.got
        self.native, keys = Native(self.got), a.engine.keys
        a.qt.installEventFilter(self.qt)
        a.qt.installNativeEventFilter(self.native)
        if sys.platform == "win32":
            handle = keys._handle

            def told(message, k):
                answer = handle(message, k)
                self.got.append(f"hook: {message:#x} {k.vk:#x}{' KEPT' if answer else ''}")
                return answer
            keys._handle = told
        return self

    def __exit__(self, *_):
        a.qt.removeEventFilter(self.qt)
        a.qt.removeNativeEventFilter(self.native)
        a.engine.keys.__dict__.pop("_handle", None)


# a draft in LibreWispr's own window: dictated into twice, and changed by voice
def inside(at):
    for c in at.childItems():
        if c.isVisible():
            yield c
            yield from inside(c)


def draft():
    return next((n["written"] for n in a.store.notes() if n["kind"] == "draft"), "")


with Trace() as way:
    a.hub.startDraft()
    expect(pump(6, a.window.isActive), "a new draft opens in the window, which has the keyboard")
    way.got.append(f"--- active. {keyboard()}")
    tap("n")  # somebody types at once
    pump(1)
    way.got.append(f"--- a second later. {keyboard()}")
    page = next((c for c in inside(a.window.contentItem()) if c.property("placeholderText") and c.property("lineCount") is not None), None)
    tap("n")
    typed = bool(page) and pump(2, lambda: page.property("text") == "nn")
    expect(typed, f"somebody can type in it, from the first moment: {page and page.property('text')!r}")
    if not typed:
        for n in range(8):  # when does it begin to work?
            pump(1)
            way.got.append(f"--- {n + 3} seconds. {keyboard()}, in the box: {page and page.property('text')!r}")
            tap("n")
        pump(0.5)
        print("     where the letters went:", *way.got[:200], sep="\n       ", flush=True)
if page:
    page.setProperty("text", "")
for n in (1, 2):
    key("hot", True)
    pump(5.4)
    key("hot", False)
    expect(pump(12, lambda n=n: draft().count(CLEAN) == n), f"dictation {n} goes into the draft and is saved: {draft()!r}")
    pump(1.5)
expect(draft() == f"{CLEAN} {CLEAN}", "one after the other, with a space between them")
if page:
    page.select(len(CLEAN) + 1, len(draft()))
    pump(0.3)
    key("hot", True)  # this one first: Shift and then Caps Lock is for capitals
    pump(0.1)
    key("shift", True)
    pump(1.8)
    key("shift", False)
    key("hot", False)
    expect(pump(12, lambda: draft() == f"{CLEAN} EDITED {CLEAN.upper()}"), f"what is marked in it can be changed by voice: {draft()!r}")
    screen(f"{sys.platform}-draft")
    pump(2, lambda: not a.engine.holding)
a.window.close()
pump(1)
# a button of the mouse, which does the same as the key
from PySide6.QtGui import QCursor  # noqa: E402

other = QPlainTextEdit()  # another window next to it, which the pointer can be on while somebody types in the first one
other.setWindowTitle("The other box")
box.viewport().installEventFilter(heard)
box.setPlainText("")
room = QGuiApplication.primaryScreen().availableGeometry()
half = room.width() // 2 - 30
for w, x in ((other, room.x() + half + 40), (box, room.x() + 20)):
    w.resize(half, 260)
    w.move(x, room.y() + 50)
    w.show()


def to_front():
    """In front, and not only with the keyboard: windows that an earlier test has left open can lie on top of it, and a click then puts them in front."""
    if hasattr(a.engine.desktop, "to_front"):
        a.engine.desktop.to_front(int(box.winId()))
        pump(0.2)
    box.raise_()
    box.activateWindow()
    box.setFocus()
    pump(0.5)


def point_at(window):
    QCursor.setPos(window.mapToGlobal(window.rect().center()))
    pump(0.3)


def tell(when):
    """Whose keyboard it is, what lies under the pointer, and where a text went: for whoever reads the log of a computer that isn't there."""
    under = ""
    if sys.platform == "win32":
        at, name = W.w.POINT(), W.ctypes.create_unicode_buffer(100)
        W.user32.GetCursorPos(W.ctypes.byref(at))
        W.user32.WindowFromPoint.argtypes, W.user32.WindowFromPoint.restype = [W.w.POINT], W.ctypes.c_void_p
        W.user32.GetWindowTextW(W.user32.WindowFromPoint(at), name, 100)
        under = f", under the pointer {name.value!r}"
    f = a.engine.desktop.focused() or {}
    print(f"     {when}: in front {f.get('class')!r} {f.get('title')!r}, the box has the keyboard: {box.isActiveWindow()}{under}, clipboard {QGuiApplication.clipboard().text()!r}, "
          f"box {box.toPlainText()!r}, other {other.toPlainText()!r}, pill at {a.pill.geometry().getRect()}, state {a.engine.state} {a.engine.notice!r}", flush=True)


to_front()
point_at(box)
tell("before")
button(True)
pump(0.1)
button(False)
reaches = pump(1, lambda: heard.backs >= 2) and a.engine.recorder is None
(expect if sys.platform != "darwin" else lambda ok, what: print(f"     {ok}: {what}", flush=True))(reaches, f"without a choice in Settings, the back button is the app's: {heard.backs}")  # what a made-up press does on a Mac isn't known yet
to_front()
if sys.platform == "win32":
    def crossing():
        begun = time.perf_counter()
        for _ in range(2000):
            button(True, 0)
        return (time.perf_counter() - begun) / 2000 * 1e6
    quick = crossing()
a.hub.set("mouse", "back")
pump(0.5)
if sys.platform == "win32":
    print(f"     one movement of the mouse: {quick:.0f} µs, and {crossing():.0f} µs while a button of it dictates", flush=True)
for window, where in ((box, "the pointer on it"), (other, "the pointer on another window")):  # the second is how it's used: typing here, and the mouse somewhere else. The press mustn't bring that to the front
    box.setPlainText("")
    other.setPlainText("")
    to_front()
    point_at(window)
    heard.backs = 0
    tell("before the button")
    button(True)
    expect(pump(2, lambda: a.engine.state == "recording"), f"holding the back button of the mouse starts recording, {where}")
    pump(1)
    tell("while it's held")
    expect(box.isActiveWindow() and not other.isActiveWindow(), "and leaves the keyboard where it was")
    pump(4.4)
    expect(a.engine.recorder is not None, "for as long as it's held")
    button(False)
    arrived = pump(10, lambda: "report" in box.toPlainText())
    tell("afterwards")
    expect(arrived and not other.toPlainText(), f"and letting go types the text: {box.toPlainText()!r}")
    expect(heard.backs == 0, f"the app in front hears nothing of the button: {heard.backs}")
    pump(3, lambda: not a.engine.working)
for _ in range(2):
    button(True)
    pump(0.06)
    button(False)
    pump(0.12)
expect(pump(1, lambda: a.engine.free), "pressing it twice goes hands-free")
a.engine.cancel(silent=True)
key("hot", True)
expect(pump(2, lambda: a.engine.state == "recording"), "and the key still works")
key("hot", False)
a.engine.cancel(silent=True)
a.hub.set("mouse", "")
pump(9, lambda: QGuiApplication.clipboard().text() == "ORIGINAL")
other.close()
to_front()


# the pill, dragged to another place with the left button
def left(down):
    if sys.platform == "win32":
        event = W.INPUT(0)
        event.u.mi = W._MouseInput(0, 0, 0, 0x0002 if down else 0x0004, 0, 0)
        W.user32.SendInput(1, W.ctypes.byref(event), W.ctypes.sizeof(W.INPUT))
    elif sys.platform == "darwin":
        Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateMouseEvent(None, Q.kCGEventLeftMouseDown if down else Q.kCGEventLeftMouseUp, Q.CGEventGetLocation(Q.CGEventCreate(None)), 0))
    else:
        xtest.fake_input(_d, X.ButtonPress if down else X.ButtonRelease, 1)
        _d.sync()


def glide(x, y, held):
    if sys.platform == "darwin":
        Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateMouseEvent(None, Q.kCGEventLeftMouseDragged if held else Q.kCGEventMouseMoved, (x, y), 0))
    else:
        QCursor.setPos(round(x), round(y))


def pill_at():
    r = a.pill.property("hot")
    return a.pill.x() + r.x() + r.width() / 2, a.pill.y() + r.y() + r.height() / 2


front, words = a.engine.desktop.focused(), box.toPlainText()
(fx, fy), room = pill_at(), QGuiApplication.primaryScreen().availableGeometry()
tx, ty = room.x() + 200, room.y() + 120
glide(fx, fy, False)
pump(0.6)
left(True)
pump(0.1)
for i in range(1, 21):
    glide(fx + (tx - fx) * i / 20, fy + (ty - fy) * i / 20, True)
    pump(0.03)
left(False)
pump(0.3)
glide(room.center().x(), room.bottom() - 200, False)
pump(0.8)
px, py = pill_at()
expect(abs(px - tx) < 24 and abs(py - ty) < 24 and len(a.config["pill_at"]) == 1, f"the pill stays where it was dragged to: {px:.0f}, {py:.0f}, and {tx}, {ty} was wanted")
expect(a.engine.recorder is None and a.engine.desktop.focused() == front and box.toPlainText() == words, "without a dictation, and the app in front keeps the keyboard")
a.engine.tell("Copied. Click a text box, then press Ctrl+V", "So I looked at the table saw and the blade was completely dull.")
pump(0.5)
expect(room.contains(a.pill.property("hotAbove").toRect().translated(a.pill.position())), "what it says is on the screen as a whole")
screen(f"{sys.platform}-pill-moved")
a.engine._dismiss()
pump(0.4)
clicked = Heard()
clicked.presses = 0
clicked.eventFilter = lambda o, e: setattr(clicked, "presses", clicked.presses + (e.type() == QEvent.Type.MouseButtonPress)) or False
box.move(room.x() + 20, room.y() + 90)  # below the pill, inside of the window that the pill is drawn in
to_front()
box.viewport().installEventFilter(clicked)
glide(px + 60, py + 60, False)
pump(0.3)
tell("next to the pill")
left(True)
left(False)
expect(pump(1, lambda: clicked.presses > 0) and a.engine.recorder is None, f"a click next to the pill still reaches the app below: {clicked.presses}")
box.viewport().removeEventFilter(clicked)
glide(px, py, False)
pump(0.6)
tell("on the pill")  # another window that is always on top, and was clicked, would cover it
left(True)
pump(0.05)
left(False)
expect(pump(2, lambda: a.engine.state == "recording"), "a click on it begins a dictation there")
a.engine.cancel(silent=True)
a._keep_at(None)
pump(0.3)
expect(a.config["pill_at"] == {} and abs(pill_at()[0] - fx) < 2, "and it goes back to its usual place")
glide(box.mapToGlobal(box.rect().center()).x(), box.mapToGlobal(box.rect().center()).y(), False)
heard.keys.clear()
box.setPlainText(before)  # on a Mac, Option and / write a sign
kept = len(a.store.history(limit=999))
key("hot", True)
pump(0.35)
tap("ask")
expect(pump(1, lambda: a.asking.card["stage"] == "listening") and a.answer_card.isVisible(), "the key plus ? asks about what was said")
pump(5.2)
key("hot", False)
expect(pump(30, lambda: a.asking.card["stage"] == "done") and "report" in a.asking.card["question"], f"and a card has the answer: {a.asking.card['note'] or a.asking.card['text']!r}")
expect(box.toPlainText() == before and len(a.store.history(limit=999)) == kept, "nothing is typed, and the question isn't kept")
expect(not SLASH & set(heard.keys), "and the app in front didn't get the key")
box.removeEventFilter(heard)
a.asking.close()
code = a.card.findChild(QObject, "command")
for text in ("x" * consent.ACROSS * consent.LINES, ("y" * 30 + " ") * consent.LINES):
    a.cards.news({"event": "permission", "name": "api", "does": "run", "text": text.strip()}, lambda got: None)
    pump(0.5)
    expect(consent.fits(text.strip()) and code.property("text") == "\n".join(consent.rows(text.strip())) and code.property("lineCount") <= consent.LINES and not code.property("truncated") and a.cards.shown,
           f"the longest command that can be allowed is all there: {code.property('lineCount')} lines")
    a.cards.later()
got = []
a.cards.news({"event": "permission", "name": "api", "does": "run", "text": "git push"}, got.append)
pump(1)
key("hot", True)  # in the other order
pump(0.05)
key("reply", True)
pump(0.5)
tap("enter")
pump(0.2)
key("reply", False)
key("hot", False)
expect(got == [{"allow": True}], f"Enter with the reply key allows what is on a card: {got}")
pump(1)
expect(box.toPlainText() == before, "and none of it reaches the focused app")
print(f"     {a.store.notes()[0]['name']!r}, {a.store.notes()[0]['length']}", flush=True)
if KEY == "Fn":
    kept = lambda: subprocess.run(["defaults", "read", "com.apple.HIToolbox", "AppleFnUsageType"], capture_output=True, text=True).stdout.strip()  # noqa: E731
    expect((macos.globe(), kept()) == (0, "0"), f"the globe key does nothing else while it's the dictation key: {macos.globe()}, {kept()!r}")
    a.hub.set("hotkey", "Alt_R")
    pump(0.5)
    expect((macos.globe(), kept()) == (2, "2"), f"and what it did before when it isn't: {macos.globe()}, {kept()!r}")
    macos.globe(globe_before)
if KEY in ("F13", "F5", "Menu", "Insert"):
    own = {"F13": Qt.Key.Key_F13, "F5": Qt.Key.Key_F5, "Menu": Qt.Key.Key_Menu, "Insert": Qt.Key.Key_Insert}[KEY]
    expect(own not in reached and reached, f"the app in front never heard of {KEY}, and of {len(reached)} other keys")
    if sys.platform == "linux":
        key("hot", True)
        pump(1.2)
        expect(a.engine.state == "recording" and own not in reached, "also when it's held long enough to repeat itself")
        box.setPlainText("")
        a.engine._free = True  # hands-free, so that the next text doesn't wait for this one
        a.engine.paste_text("Meanwhile.")
        expect(pump(2, lambda: box.toPlainText() == "Meanwhile."), f"and a text that is pasted while it's down arrives: {box.toPlainText()!r}")
        a.engine.cancel(silent=True)
        key("hot", False)
        pump(0.5)
        a.hub.set("hotkey", "Control_R")
        pump(0.5)
        again, code = _d.get_keyboard_control().auto_repeats, _d.keysym_to_keycode(XK.string_to_keysym(KEY))
        expect(again[code // 8] >> code % 8 & 1, "when another key is chosen, this one repeats itself as before")
        key("hot", True)
        key("hot", False)
        expect(pump(1, lambda: own in reached) and a.engine.recorder is None, "and it's the app's again")
        a.hub.set("hotkey", KEY)
        pump(0.5)
if KEY in ("Caps_Lock", "Control_Super"):
    expect(not capitals(), "capitals are off after all of this")
    for n in range(30):  # quick presses in a row. Two of them together are a double tap, so some start a dictation, and some end one
        key("hot", True)
        pump(0.12 if n % 3 else 0.05)
        key("hot", False)
        pump(0.05)
    pump(1)
    a.engine.cancel(silent=True)
    pump(15, lambda: not a.engine.working)
    expect(not capitals() and not a.engine.desktop.key_down(KEY) and a.engine.recorder is None, f"nor after 30 quick presses, and no key is left down: {capitals()}, {a.engine.desktop.key_down(KEY)}, {a.engine.state}")
if KEY == "Caps_Lock":
    for on in (True, False):
        key("shift", True)
        tap("hot")
        key("shift", False)
        pump(0.3)
        expect(capitals() == on and a.engine.recorder is None, f"Shift + Caps Lock switches capitals {'on' if on else 'off'}, and nothing else")
if sys.platform == "win32":  # Windows can take the hook away without a word. Nothing else brings the key back then
    gone = W.user32.UnhookWindowsHookEx(a.engine.keys._hook)
    key("hot", True)
    dead = not pump(0.6, lambda: a.engine.state == "recording")
    key("hot", False)
    if gone and dead:
        pump(20)
        key("hot", True)
        expect(pump(1, lambda: a.engine.state == "recording"), "the key works again some seconds after Windows took the keyboard hook away")
        a.engine.cancel(silent=True)
        key("hot", False)
    else:
        print("     NOT PROVEN: the hook can't be taken away from here", flush=True)
    front = a.engine.desktop.focused()
    print(f"     this test runs as administrator: {W._as_administrator(os.getpid())}, so the program in front refuses its keys: {a.engine.desktop.refuses(front)!r}. Watched: {a.engine.keys.deaf()!r}", flush=True)
    expect(a.engine.desktop.refuses(front) == "", "no program in front of us is above us here")
if sys.platform == "darwin":  # what others can do to the dictation key, and whether it comes back
    import objc
    from sotto import faults
    from sotto.desktop import macos as M
    a.window.hide()
    if KEY == "Fn":  # the test before this has gone back to the usual key
        CODES["hot"], FLAGS["hot"] = 61, Q.kCGEventFlagMaskAlternate | 0x40
    pump(1)
    print(f"     in the list: {bool(M.AX.AXIsProcessTrusted())}, and really: {M._trusted()}. Lid closed: {M.lid_closed()}. Paste refused: {a.engine.desktop.refuses({})!r}", flush=True)
    pasteboard = M.AppKit.NSPasteboard.generalPasteboard()
    print(f"     reading the clipboard: {pasteboard.accessBehavior() if hasattr(pasteboard, 'accessBehavior') else 'nobody can forbid it here'} (0: nobody was asked yet, 1: ask, 2: allowed, 3: not). Guarded: {a.engine.desktop.guarded()}", flush=True)
    M.microphone_access()
    print(f"     the microphone: {M.microphone_access()!r}, which macOS says as {objc.lookUpClass('AVCaptureDevice').authorizationStatusForMediaType_('soun')}", flush=True)
    keys, trusted, M._PAUSE_S, M._LOOK_S = a.engine.keys, M._trusted, 0.2, 1.0

    def starts(seconds=2):
        key("hot", True)
        ok = pump(seconds, lambda: a.engine.state == "recording")
        a.engine.cancel(silent=True)
        key("hot", False)
        pump(0.6)
        return ok

    decide, taps = keys._may_go_on, {"now": None, "off": False, "on": 0.0}

    def between(tap, was):
        """Between two turns, in the watcher's own thread, which alone may do anything with its tap."""
        taps["now"] = tap
        if taps["off"]:  # as macOS does it when an answer took too long. It says so in the next turn
            taps["off"], taps["on"] = False, 0.0
            Q.CGEventTapEnable(tap, False)
            return True
        ok = decide(tap, was)
        taps["on"] = time.monotonic() if ok and Q.CGEventTapIsEnabled(tap) else 0.0
        return ok
    keys._may_go_on = between

    def switch_off():
        """Ask for it, and don't wait: what comes in meanwhile is part of the test."""
        taps["off"] = True
        Q.CFRunLoopStop(keys._loop)
    expect(starts(), "the key works")
    switch_off()
    expect(pump(4, lambda: not taps["off"]) and pump(4, lambda: taps["on"]) and starts(), "and again after macOS has switched the event tap off")
    M._trusted = lambda: False  # from here on, it's as if somebody had taken LibreWispr out of the list
    switch_off()
    expect(pump(4, lambda: keys.deaf() == "taken") and not Q.CFMachPortIsValid(taps["now"]), "without the permission, LibreWispr holds up no keys")
    box.raise_()
    box.activateWindow()
    box.setFocus()
    box.setPlainText("")
    pump(1)
    tap("n")
    expect(pump(2, lambda: box.toPlainText() == "n"), f"and they reach the app in front: {box.toPlainText()!r}")
    M._trusted = trusted
    expect(pump(4, lambda: keys.deaf() == "") and starts(), "and when it's allowed again, it goes on without a restart")
    made = 0
    for n in range(12):  # over and over, with keys coming in at that very moment
        M._trusted = lambda: False
        key("hot", True)
        switch_off()
        key("hot", False)
        for _ in range(4):
            tap("shift")
        gone = pump(4, lambda: keys.deaf() == "taken")
        M._trusted = trusted
        made += gone and pump(4, lambda: keys.deaf() == "")
    a.engine.cancel(silent=True)
    pump(1)
    expect(made == 12 and starts(), f"also after {made} of 12 times")
    M._PAUSE_S, M._LOOK_S = 1.5, 2.0
    holds = subprocess.Popen([sys.executable, "-c", "import ctypes, time; c = ctypes.CDLL('/System/Library/Frameworks/Carbon.framework/Carbon'); print(c.EnableSecureEventInput(), flush=True); time.sleep(60)"], stdout=subprocess.PIPE, text=True)
    print("     another program keeps the keyboard to itself:", holds.stdout.readline().strip(), flush=True)
    pump(1)
    if M.secure():
        expect(starts(), "the usual dictation key works also while another program keeps the keyboard to itself")
        usual, flags = CODES["hot"], FLAGS.pop("hot", 0)
        a.hub.set("hotkey", "F5")
        CODES["hot"] = 96
        print(f"     F5 comes through: {starts()}", flush=True)
        expect(a.engine.keys.deaf() == "secure" and pump(faults.SECURE_S + 6, lambda: a.engine.notice == "The key F5 doesn't reach LibreWispr"), f"and when an F-key is chosen, it's said: {a.engine.notice!r}, {a.engine.detail!r}")
        a.window.hide()
        QGuiApplication.primaryScreen().grabWindow(0).save(str(shots / f"{sys.platform}-secure.png"))
        a.engine.act()
        expect(a.config["hotkey"] == "Alt_R", "with a key that works all the same")
        CODES["hot"] = usual
        if flags:
            FLAGS["hot"] = flags
    else:
        print("     NOT PROVEN: it can't be done from here", flush=True)
    holds.kill()
    expect(pump(3, lambda: not M.secure()), "and that ends with the program")
a.window.show()
pump(0.6)
a.window.grabWindow().save(str(shots / f"{sys.platform}-window.png"))
a.window.setProperty("reporting", True)  # what somebody would send us from this system. Of all that was said, typed and copied above, nothing may be in it
expect(pump(15, lambda: a.hub.report.text), "the report about a problem is there")
print(a.hub.report.text, flush=True)
words = {w.strip(".,?\"") for t in (SAID, CLEAN) for w in t.lower().split() if len(w) > 5} | {"original", "kowalsky", "kowalski", "edited", str(Path.home()).lower(), str(tmp).lower()}
expect(not [w for w in words if w in a.hub.report.text.lower()] and "paste: keys sent" in a.hub.report.text, "with what LibreWispr did, and without a word of what was said")
pump(0.4)
a.window.grabWindow().save(str(shots / f"{sys.platform}-report.png"))
a.window.setProperty("reporting", False)
said = a.store.words_said()
a.window.setProperty("counting", True)
expect(pump(8, lambda: "words" in a.hub.tally.view) and a.hub.tally.view["words"] == said > 0 and a.hub.tally.view["days"][-1]["words"] == said, f"the numbers behind the one on Home are there: {said} words today, into {[p['name'] for p in a.hub.tally.view['places']]}")
pump(0.4)
a.window.grabWindow().save(str(shots / f"{sys.platform}-numbers.png"))
a.window.setProperty("counting", False)
expect(list((app.DATA_DIR / "said").glob("*.opus")), "there is sound of dictations")
a.hub.clearHistory()
expect(a.store.words_said() == 0 and not list((app.DATA_DIR / "said").glob("*")), "and deleting the history takes all of it along, and the numbers")


# the first run, once the models are there: the key and the microphone, two tries, and on into another program
def shown(text, at=None, whole=True):
    for c in (at or a.window.contentItem()).childItems():
        if c.isVisible():
            has = str(c.property("text") or "")
            if has == text if whole else text in has:
                return c
            if got := shown(text, c, whole):
                return got


def by_keys():
    """Dictated words go into our own window without a key. On Windows they don't arrive there with keys, and nobody knows why. So: what happens to which keys, and can somebody type there?"""
    item, seen = a.window.activeFocusItem(), Everywhere()
    before = item.property("text")
    QGuiApplication.clipboard().setText("KEYS")
    pump(0.1)
    print("    ", keyboard(), "windows:", [(w.title() or type(w).__name__, w.type().name) for w in QGuiApplication.topLevelWindows() if w.isVisible()], flush=True)
    a.qt.installEventFilter(seen)
    ways = [("a letter", "n", lambda: tap("n")), ("the paste keys", "KEYS", lambda: a.engine.desktop.paste(a.engine.desktop.focused() or {}))]
    if sys.platform == "win32":
        ways += [("a letter with our mark", "n", lambda: W.send_keys([(0x4E, True), (0x4E, False)])), ("the paste keys without it", "KEYS", lambda: W.send_keys([(0x11, True), (0x56, True), (0x56, False), (0x11, False)], tag=0))]
    for name, want, go in ways:
        item.setProperty("text", "")
        seen.got.clear()
        a.engine.keys.ignore_for(0.25)
        go()
        there = pump(1.5, lambda w=want: w in item.property("text"))
        pump(0.2)
        print(f"     {name}: {'arrives' if there else 'DOES NOT ARRIVE'}: {seen.got}, {keyboard() if not there else ''}", flush=True)
    a.qt.removeEventFilter(seen)
    item.setProperty("text", before)
    QGuiApplication.clipboard().setText("ORIGINAL")


def to_us():
    a.show()
    if hasattr(a.engine.desktop, "to_front"):
        a.engine.desktop.to_front(int(a.window.winId()))
    return pump(4, a.window.isActive)


# somebody closes the window, goes on in another program, and opens LibreWispr once more. With the installed app: again.py
def opened():
    """What the Start menu does: another copy. macOS starts none and sends an event, here to ourselves, because only an app can be opened."""
    if sys.platform != "darwin":
        return subprocess.Popen([sys.executable, "-m", "sotto"], cwd=here.parents[1])
    from AppKit import NSAppleEventDescriptor as D
    D.appleEventWithEventClass_eventID_targetDescriptor_returnID_transactionID_(0x61657674, 0x72617070, D.currentProcessDescriptor(), -1, 0).sendEventWithOptions_timeout_error_(1, 5, None)  # 1: no answer needed


a.window.show()
for closed, large in ((True, False), (False, False), (True, True)):
    if large:
        a.window.showMaximized()
        pump(1)
    size = a.window.size()
    a.window.close() if closed else None
    to_front()
    expect(pump(2, lambda: a.window.isVisible() != closed and not a.window.isActive()), f"LibreWispr's window is {'closed' if closed else 'behind another one'}")
    opened()
    expect(pump(15, lambda: a.window.isVisible() and a.window.isActive()), f"opening it shows the window: {a.window.isVisible()}, with the keyboard: {a.window.isActive()}, in front: {(a.engine.desktop.focused() or {}).get('title')!r}")
    pump(0.5)
    expect((a.window.size() - size).width() == 0 and bool(a.window.windowStates() & Qt.WindowState.WindowMaximized) == large, f"as {'large' if large else 'small'} as it was: {size.toTuple()}, now {a.window.size().toTuple()}")
a.window.showNormal()
pump(0.5)
app.start_at_login, app.rival = lambda on: None, lambda: ""
if KEY == "Fn":
    a.hub.set("hotkey", "Fn")
    CODES["hot"], FLAGS["hot"] = 63, Q.kCGEventFlagMaskSecondaryFn
if sys.platform == "darwin":
    (tmp / "letter.txt").write_text("")
    subprocess.run(["open", "-g", "-a", "TextEdit", str(tmp / "letter.txt")], check=True)
    other, name = None, "TextEdit"
else:
    other, name = subprocess.Popen(["notepad.exe"] if sys.platform == "win32" else [sys.executable, here / "textbox.py", tmp / "letter.txt", "notepad"]), "Notepad"
pump(4)
box.hide()
a.config.data.update(setup_done=False, cleanup=True)
a.hub.configChanged.emit()
a.window.setProperty("page", 0)
front = to_us()
expect(front and pump(20, lambda: shown("The key and the microphone") and shown("Next").property("enabled")), "the first run begins with the key and the microphone")
key("hot", True)
pump(3)
a.window.grabWindow().save(str(shots / f"{sys.platform}-first-check.png"))
key("hot", False)
expect(pump(3, lambda: shown("It works.") and shown("It hears you.")), "one movement ticks off both")
shown("Next").click()
expect(pump(2, lambda: shown("Hold the key and talk")), "then the first try")
print("    ", keyboard(), flush=True)
QGuiApplication.clipboard().setText("ORIGINAL")
pump(0.3)
key("hot", True)
pump(5.4)
key("hot", False)
expect(pump(15, lambda: shown("seconds after you", whole=False)) and "report" in a.window.activeFocusItem().property("text"), f"the words land in LibreWispr's own window: {a.window.activeFocusItem().property('text')!r}")
expect(QGuiApplication.clipboard().text() == "ORIGINAL" and not a.engine.holding, "and the clipboard wasn't needed for that")
by_keys()
pump(2)
a.window.grabWindow().save(str(shots / f"{sys.platform}-first-try.png"))
expect(pump(5, lambda: shown("Next").property("enabled")), "and it goes on")
shown("Next").click()
expect(pump(2, lambda: shown("Two taps for hands-free")), "the second try")
tap("hot")
pump(0.12)
tap("hot")
expect(pump(1, lambda: a.engine.free and shown("once when you're done")), "two taps, and it says how to end it")
pump(5.4)
tap("hot")
expect(pump(15, lambda: shown("seconds after you tapped the key.", whole=False)), "one more tap, and the words are there")
shown("Skip the rest").click()
tries = a.hub.tries
print("     open programs:", [p["app"] for p in a.engine.desktop.programs()], flush=True)
expect(pump(3, lambda: shown("words a minute, just now")) and 60 < tries.speed < 250, f"how fast that was: {tries.words} words in {tries.seconds} s are {tries.speed} a minute")
pump(0.4)
a.window.grabWindow().save(str(shots / f"{sys.platform}-first-end.png"))
expect(bool(shown(name)), f"{name} is among the programs to go on with: {[p['label'] for p in tries.places]}")
if shown(name):
    shown(name).click()
    expect(pump(5, lambda: name.lower() in str((a.engine.desktop.focused() or {}).get("class", "")).lower()) and not a.window.isVisible(), f"and one click brings it to the front: {(a.engine.desktop.focused() or {}).get('class')!r}")
    expect(a.config["setup_done"], "that was the first run")
    pump(1)
if other:
    other.terminate()
else:
    subprocess.run(["killall", "TextEdit"])
if KEY == "Fn":
    a.hub.set("hotkey", "Alt_R")
    pump(0.5)
    macos.globe(globe_before)
box.show()
QGuiApplication.primaryScreen().grabWindow(0).save(str(shots / f"{sys.platform}-screen.png"))
a.notes.shutdown()
a.engine.shutdown()
if sys.platform == "darwin":
    expect(not a.engine.keys.is_alive() and not Q.CFMachPortIsValid(taps["now"]), "LibreWispr has given the keyboard back before it ends")
print(f"{len(failures)} failures" if failures else "all good", flush=True)
sys.stdout.flush()
os._exit(bool(failures))
