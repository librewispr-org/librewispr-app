"""Do the words arrive in programs of others, and is the keyboard theirs whenever it should be? On macOS: Apple's Terminal and TextEdit, with the usual keyboard layout and with Dvorak. python words.py
Our own windows prove nothing here: Qt hands a paste to itself, and takes shortcuts that Apple's menus don't. And if they're in front, nobody sees when LibreWispr takes the keyboard."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[n]) for n in (2, 0)]
tmp = Path(tempfile.mkdtemp(prefix="sotto-words-"))
for v in ("CONFIG", "DATA", "CACHE"):
    os.environ[f"XDG_{v}_HOME"] = str(tmp)
import AppKit  # noqa: E402
import ApplicationServices as AX  # noqa: E402
import Quartz as Q  # noqa: E402
from PySide6.QtCore import QObject  # noqa: E402

from both_models import ANSWER, serve  # noqa: E402
from layouts import choose  # noqa: E402

from sotto import app, config, debug  # noqa: E402
from sotto.desktop import macos  # noqa: E402

config.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
here, url = Path(__file__).resolve().parent, serve()
(tmp / "speech.pcm").write_bytes((here.parent / "data/speech.wav").read_bytes()[44:])
(config.CONFIG_DIR / "config.json").write_text(json.dumps({"setup_done": True, "setup_seen": True, "sound": "off", "cleanup": False, "stt_source": "server", "stt_url": url, "stt_model": "x", "llm_source": "server", "llm_url": url, "llm_model": "x",
                                                           "mic_command": f"{sys.executable} {here / 'fake_mic.py'} {tmp / 'speech.pcm'}", "capture_folder": str(tmp / "notes")}))
a, failures = app.App(sys.argv[:1], hidden=True), []
a.hub.poll.stop()
e = a.engine


def pump(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        a.qt.processEvents()
        if until():
            return True
        time.sleep(0.005)
    return bool(until())


def expect(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    ok or failures.append(what)


def bring(name, *what):
    subprocess.run(["open", "-a", name, *map(str, what)], check=True)
    pump(4)
    subprocess.run(["open", "-a", name], check=True)
    pump(2, lambda: (e.desktop.focused() or {}).get("class") == name)
    expect((e.desktop.focused() or {}).get("class") == name, f"{name} is in front")


def shoot(name):
    if out := os.environ.get("SOTTO_SHOTS"):
        Path(out).mkdir(exist_ok=True)
        subprocess.run(["screencapture", "-x", f"{out}/words-{name}.png"])


def box():
    """The one in TextEdit with the cursor in it, whoever is in front."""
    found = AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.apple.TextEdit")
    return AX.AXUIElementCopyAttributeValue(AX.AXUIElementCreateApplication(found[0].processIdentifier()), "AXFocusedUIElement", None)[1] if found else None


def text():
    return str(AX.AXUIElementCopyAttributeValue(it, "AXValue", None)[1] or "") if (it := box()) else ""


def fill(before, marked=""):
    at, long = (len(words.encode("utf-16-le")) // 2 for words in (before, marked))
    if it := box():
        AX.AXUIElementSetAttributeValue(it, "AXValue", before + marked)
        AX.AXUIElementSetAttributeValue(it, "AXSelectedTextRange", AX.AXValueCreate(AX.kAXValueCFRangeType, (at, long)))
    e._moved(False)
    pump(0.4)


def front():
    who = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
    return "nobody" if who is None else "LibreWispr" if who.processIdentifier() == os.getpid() else str(who.localizedName())


CODES = {"hot": 61, "shift": 56, "reply": 55, "escape": 53, "enter": 36, "n": 45, "j": 38, "r": 15, "x": 7, "two": 19, "ask": 44}
FLAGS = {"hot": Q.kCGEventFlagMaskAlternate | 0x40, "shift": Q.kCGEventFlagMaskShift | 0x2, "reply": Q.kCGEventFlagMaskCommand | 0x8}
held = set()


def key(name, down):
    event = Q.CGEventCreateKeyboardEvent(None, CODES[name], down)
    if name in FLAGS:
        (held.add if down else held.discard)(name)
        Q.CGEventSetType(event, Q.kCGEventFlagsChanged)
    Q.CGEventSetFlags(event, sum(FLAGS[h] for h in held))
    Q.CGEventPost(Q.kCGHIDEventTap, event)


def point(x, y, *buttons):
    """The mouse goes there, and does this."""
    for kind in (Q.kCGEventMouseMoved, *buttons):
        Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateMouseEvent(None, kind, (x, y), 1 if kind in RIGHT else 0))
        during(0.1)


LEFT, RIGHT = (Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp), (Q.kCGEventRightMouseDown, Q.kCGEventRightMouseUp)


def dictate(words):
    s = e._new_session(e.desktop.focused())
    e._started = time.monotonic()
    e.pending.append(s)
    e._on_done(s, {"raw": words, "text": words, "polished": False})
    pump(3, lambda: not e._pasting)
    pump(0.8)


def layout(name):
    ok = choose(name)
    pump(1)
    return ok


print("Command+V is key", macos.key_for("v"), "and Command+C is key", macos.key_for("c"), flush=True)
panel = e.desktop._window(int(a.pill.winId()))
print(f"macOS {macos.version()}, the pill is a {type(panel).__name__} with style {panel.styleMask():#x}, can have the keyboard: {panel.canBecomeKeyWindow()}, knows the other switch: {panel.respondsToSelector_('_setPreventsActivation:')}", flush=True)
typed, script, doc = tmp / "typed", tmp / "cat.command", tmp / "doc.txt"
script.write_text(f"#!/bin/bash\nexec cat > {typed}\n")
script.chmod(0o755)
doc.write_text("")
bring("Terminal", script)
for n in range(3):
    dictate(f"Sentence number {n}.")
shoot("terminal")
e.desktop.press_enter()
pump(1)
expect(typed.read_text() == "Sentence number 0. Sentence number 1. Sentence number 2.\n", f"three dictations in Terminal: {typed.read_text()!r}")
bring("TextEdit", doc)
dictate("Words for TextEdit.")
shoot("textedit")
expect(text() == "Words for TextEdit.", f"a dictation in TextEdit: {text()!r}")
e.desktop.type_out(" Typed.")
pump(1)
expect(text() == "Words for TextEdit. Typed.", f"and typed out: {text()!r}")
for state, message in (("recording", ""), ("processing", ""), ("notice", "Something that the pill says")):  # with each of them the pill comes up
    e._set(state, message)
    pump(1)
    expect(front() == "TextEdit", f"the keyboard stays with the program in front, whatever the pill shows ({state}): {front()!r}")
e._set("idle")
pump(0.3)
letter = tmp / "letter.rtf"  # the same program, with a text that can be formatted
letter.write_text(r"{\rtf1\ansi\deff0{\fonttbl{\f0 Helvetica;}}\f0\fs24 }")
signature = "Best,\n**Zoë Müller**\n[our page](https://acme.com/zoe)\n- weekdays\n- mornings"
e.store.add_snippet("my signature", signature)
dictate(" " + signature)
expect(text().endswith(" Best,\nZoë Müller\nour page (https://acme.com/zoe)\n- weekdays\n- mornings"), f"a formatted snippet as plain text: {text()!r}")
bring("TextEdit", letter)
dictate(signature)
shoot("textedit-formatted")
e.desktop._press(macos.key_for("s"))
pump(4, lambda: "acme" in letter.read_text(errors="replace"))
kept = letter.read_text(errors="replace")
bold = kept.partition("Zo")[0][-60:]
expect(r"\b" in bold and "**" not in kept and "acme.com/zoe" in kept and "](" not in kept and text().split()[:3] == ["Best,", "Zoë", "Müller"], f"and in a text that can show it, bold and with its link: {text()!r}, {kept!r}")
bring("TextEdit", doc)


# --- whose keyboard is it? ------------------------------------------------------------------------------------------
fronts = set()


def during(seconds, until=lambda: False):
    """Time passes, and who is in front meanwhile is kept."""
    return pump(seconds, lambda: fronts.add(front()) or until())


def kept(what):
    expect(fronts == {"TextEdit"}, f"{what}, and TextEdit keeps the keyboard all the time: {sorted(fronts)}")
    fronts.clear()


def tap(name):
    key(name, True)
    during(0.06)
    key(name, False)
    during(0.1)


def with_hot(*names, also=()):
    """The dictation key is held, and these are pressed one after the other."""
    key("hot", True)
    during(0.35)
    for name in also:
        key(name, True)
        during(0.1)
    for name in names:
        tap(name)
        during(0.3 if len(names) > 1 else 0)
    for name in also:
        key(name, False)
    key("hot", False)


def ours(what, window):
    if not (there := pump(4, lambda: window() and window().isActive() and front() == "LibreWispr")):
        print("     LibreWispr's windows, with their level, and whether each is seen, has the keyboard and can have it:", [(type(w).__name__, w.level(), w.isVisible(), w.isKeyWindow(), w.canBecomeKeyWindow()) for w in AppKit.NSApp.windows()], flush=True)
    expect(there, f"{what} has the keyboard: in front {front()!r}, active {bool(window()) and window().isActive()}")


def back(after):
    """It's TextEdit's again, and the next words arrive there."""
    there, who = pump(3, lambda: front() == "TextEdit"), front()
    pump(9, lambda: not e.holding and not e.working)
    fill("")
    dictate("The next words.")
    expect(there and text() == "The next words.", f"{after} the keyboard is TextEdit's again, and the next words arrive there: in front {who!r}, {text()!r}, {e.notice!r}")
    if not there:
        bring("TextEdit", doc)
    fronts.clear()


def middle(item):
    if not item:
        return 5, 5
    p = item.mapToGlobal(item.width() / 2, item.height() / 2)
    return p.x(), p.y()


def line(window, words):
    """What says this in one of our windows, or is called this."""
    return next((c for c in window.findChildren(QObject) if words in (c.property("text"), c.property("label"), c.objectName()) and c.property("visible")), None)


def click(item, what, buttons=LEFT):
    """With the mouse, if it's there."""
    expect(item, f"{what} is there") if not item else point(*middle(item), *buttons)


def at_the_pill():
    r = a.pill.property("hot")
    return a.pill.x() + r.x() + r.width() / 2, a.pill.y() + r.y() + r.height() / 2


def calm():
    pump(12, lambda: not e.holding and not e.working and e.state == "idle")
    fronts.clear()


menu = a.pill.findChild(QObject, "menu")
calm()
fill("")
point(*at_the_pill())
expect(during(2, lambda: a.pill.property("open")), "the pill opens under the mouse while another program is in front")
kept("the mouse is on the pill")
point(*at_the_pill(), *LEFT)
expect(during(2, lambda: e.state == "recording"), "a click on the pill begins a dictation")
kept("the pill is clicked")
during(5.4)
click(line(a.pill, "Stop and insert"), "the button that ends it")
expect(during(10, lambda: "report" in text()), f"and the words arrive: {text()!r}, {e.notice!r}")
kept("a dictation by mouse")
calm()
point(*at_the_pill(), *RIGHT)
expect(during(1, lambda: menu.property("on")), "a right click opens its menu")
entry = line(a.pill, "Paste the last dictation again")
point(*middle(entry))
during(3)
expect(menu.property("on"), "which stays for as long as the mouse is on it")
shoot("menu")
point(*middle(entry), *LEFT)
expect(during(6, lambda: text().count("report") == 2), f"and what is chosen there happens in TextEdit: {text()!r}, {e.notice!r}")
kept("the pill's menu")
point(300, 300)
calm()

fill("")
dictate("Ask Kowalsky about it.")
calm()
with_hot("j")
ours("the card for putting a word right", lambda: a.right)
edit = a.right.findChild(object, "edit")
tap("x")
expect(edit.property("text") == "Ask Kowalsky about it.x" and text() == "Ask Kowalsky about it.", f"a key that is pressed now goes there: {edit.property('text')!r}, {text()!r}")
edit.setProperty("text", "Ask Kowalski about it.")
shoot("fix")
tap("enter")
expect(pump(3, lambda: not a.fix.isOpen) and pump(3, lambda: a.qt.clipboard().text() == "Ask Kowalski about it."), f"the right version is copied: {a.qt.clipboard().text()!r}, {e.notice!r}")
back("after Enter in that card")
with_hot("j")
ours("the same card once more", lambda: a.right)
tap("escape")
back("after Escape in it")

fill("Keep this. ", "change this")
for name in ("shift", "hot"):
    key(name, True)
    during(0.1)
during(1.7)
for name in ("hot", "shift"):
    key(name, False)
expect(during(10, lambda: "EDITED" in text()) and text() == "Keep this. EDITED CHANGE THIS", f"marked text is changed by voice: {text()!r}, {e.notice!r}")
kept("a change by voice")
calm()
fill("Keep this. ", "change this")
with_hot("r")
expect(during(10, lambda: "EDITED" in text()) and text() == "Keep this. EDITED CHANGE THIS", f"marked text is rewritten: {text()!r}, {e.notice!r}")
expect(during(3, lambda: a.rewrites.card and not e.working), "with a card about it")
during(0.5)
shoot("rewritten")
click(line(a.pill, "Undo"), "its Undo")
expect(during(3, lambda: text() == "Keep this. change this"), f"which brings the old text back: {text()!r}, {e.notice!r}")
kept("a rewrite, its card and a click on that")
calm()
fill("Keep this. ", "change this")
with_hot("r", "two")
expect(during(10, lambda: "SHORT" in text()) and text() == "Keep this. SHORT", f"another one from the list, by its number, which isn't typed: {text()!r}, {e.notice!r}")
kept("the list of rewrites")
calm()
fill("")
key("hot", True)
during(5.4)
tap("r")
during(0.4)
key("hot", False)
expect(during(12, lambda: "EDITED" in text()) and text().count("REPORT") == 1 and "report" not in text(), f"what was just said is rewritten before it's typed: {text()!r}, {e.notice!r}")
kept("a dictation that is rewritten")
calm()

fill("")
dictate(ANSWER)
e.write_down()
calm()
fill("")
key("hot", True)
during(0.35)
tap("ask")
expect(during(1, lambda: a.asking.card["stage"] == "listening") and a.answer_card.isVisible(), "a question is asked by voice")
during(5.2)
key("hot", False)
expect(during(30, lambda: a.asking.card["stage"] == "done") and a.asking.card["text"] == ANSWER, f"and a card has the answer: {a.asking.card['text'] or a.asking.card['note']!r}")
during(0.5)
shoot("answer")
click(line(a.answer_card, "typeIt"), "the button that types it")
expect(during(5, lambda: text() == ANSWER), f"which types it into TextEdit: {text()!r}, {e.notice!r}")
kept("a question, and a click on its card")
a.asking.close()
calm()

fill("Mine.")
got = []
a.cards.news({"event": "permission", "name": "api", "does": "run", "text": "git push"}, got.append)
during(1.2)
with_hot("enter", also=["reply"])
expect(during(2, lambda: got == [{"allow": True}]) and text() == "Mine.", f"the key for answering and Enter allow what an agent asks for, and TextEdit gets none of it: {got}, {text()!r}")
kept("an agent's question")
calm()

with_hot("n")
ours("the card for taking notes", lambda: a.choices)
tap("escape")
expect(pump(2, lambda: not a.capture.isOpen), "Escape closes it")
back("after that")
a.show()  # it stays open behind TextEdit, and mustn't come up in its place
bring("TextEdit", doc)
with_hot("n")
ours("the card for taking notes", lambda: a.choices)
with_hot("j")
ours("the card for putting a word right, in its place,", lambda: a.right)
tap("escape")
back("after both cards, with LibreWispr's window behind TextEdit,")
a.window.close()
calm()
if not a.capture._permission:
    with_hot("n")
    ours("the same card once more", lambda: a.choices)
    tap("enter")
    expect(pump(4, lambda: a.capture.running), "Enter begins the notes")
    back("while they are taken")
    a.notes.stop()
    pump(3)
calm()
with_hot("n", also=["shift"])
expect(pump(4, lambda: a.capture.picker.is_open), "pick mode opens")
ours("it", lambda: a.capture.picker.is_open and a.capture.picker._here())
tap("escape")
expect(pump(2, lambda: not a.capture.picker.is_open), "Escape leaves it")
back("after pick mode")

a.show()
ours("LibreWispr's own window", lambda: a.window)
a.window.close()
back("after it was closed")
a.show()
ours("the same window", lambda: a.window)
with_hot("j")
ours("the card for putting a word right, over our own window,", lambda: a.right)
tap("escape")
ours("after that, our window", lambda: a.window)
a.hub.tries.go(next(p["id"] for p in e.desktop.programs() if p["app"] == "TextEdit"))  # the end of the first run
a.window.close()
back("when somebody chooses TextEdit at the end of the first run")

# something makes LibreWispr the active program, and it has no window. As macOS did by itself on some starts. With the installed app: again.py
push = """import sys, AppKit, ApplicationServices as AX
AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(int(sys.argv[1])).activateWithOptions_(2)
AX.AXUIElementSetAttributeValue(AX.AXUIElementCreateApplication(int(sys.argv[1])), "AXFrontmost", True)"""
gave = lambda: [line for line in debug.lately() if "in front without a window" in line]  # noqa: E731
who, before = [("TextEdit", time.monotonic())], len(gave())
subprocess.Popen([sys.executable, "-c", push, str(os.getpid())])
pump(6, lambda: front() != who[-1][0] and who.append((front(), time.monotonic())) or len(who) > 2)
expect([name for name, _ in who] == ["TextEdit", "LibreWispr", "TextEdit"] and who[2][1] - who[1][1] < 0.5 and len(gave()) == before + 1 and "so the keyboard goes back" in gave()[-1],
       f"made active without a window, LibreWispr gives the keyboard back within half a second: {[(name, round(at - who[0][1], 2)) for name, at in who]}")
print("     what it said until then, and about this:", *gave()[:before], "---", *gave()[before:], sep="\n       ", flush=True)
back("after that")

# as after an update: another copy starts in the background, while somebody writes
code = "import sys; from sotto import app, start; app.SOCKET = 'sotto-words'; sys.exit(start.run(['librewispr'], hidden=True))"
(tmp / "second/sotto").mkdir(parents=True)
(tmp / "second/sotto/config.json").write_text((config.CONFIG_DIR / "config.json").read_text())
second = subprocess.Popen([sys.executable, "-c", code], cwd=here.parents[1], env=os.environ | {f"XDG_{v}_HOME": str(tmp / "second") for v in ("CONFIG", "DATA", "CACHE")})


def pill_of(program):
    seen = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly, Q.kCGNullWindowID) or []
    return any(w.get("kCGWindowOwnerPID") == program.pid and w["kCGWindowBounds"]["Width"] > 400 for w in seen)


expect(during(40, lambda: pill_of(second)) and not during(4), "LibreWispr has started in the background, and its pill is there")
kept("that start")
second.kill()
back("after that")
bring("TextEdit", doc)
if layout("Dvorak"):
    print("Dvorak: Command+V is key", macos.key_for("v"), flush=True)
    expect(macos.key_for("v") == 47, "on Dvorak, V is where the full stop is on a US keyboard")
    before = text()
    dictate("And with Dvorak.")
    shoot("dvorak")
    expect(text() == before + " And with Dvorak.", f"a dictation with Dvorak, once: {text()!r}")
    layout("US")
else:
    print("     this Mac can't change to Dvorak")
subprocess.run(["pkill", "-x", "cat"])
print(f"{len(failures)} failures" if failures else "all good", flush=True)
os._exit(bool(failures))
