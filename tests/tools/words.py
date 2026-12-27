"""Do the words arrive in programs of others? On macOS: Apple's Terminal and TextEdit, with the usual keyboard layout and with Dvorak. python words.py
Our own windows prove nothing here: Qt hands a paste to itself, and takes shortcuts that Apple's menus don't."""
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
import ApplicationServices as AX  # noqa: E402

from layouts import choose  # noqa: E402

from sotto import app, config  # noqa: E402
from sotto.desktop import macos  # noqa: E402

config.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
(config.CONFIG_DIR / "config.json").write_text(json.dumps({"setup_done": True, "sound": "off", "cleanup": False, "stt_source": "server"}))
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


def text():
    """What the box with the cursor in it says."""
    _, box = AX.AXUIElementCopyAttributeValue(AX.AXUIElementCreateSystemWide(), "AXFocusedUIElement", None)
    return str(AX.AXUIElementCopyAttributeValue(box, "AXValue", None)[1] or "") if box else ""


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
    front = (e.desktop.focused() or {}).get("class")
    expect(front == "TextEdit", f"the keyboard stays with the program in front, whatever the pill shows ({state}): {front!r}")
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
if layout("Dvorak"):
    print("Dvorak: Command+V is key", macos.key_for("v"), flush=True)
    expect(macos.key_for("v") == 47, "on Dvorak, V is where the full stop is on a US keyboard")
    before = text()
    dictate("And with Dvorak.")
    shoot("dvorak")
    expect(text() == before + " and with Dvorak.", f"a dictation with Dvorak, once, and with a small letter behind a line without a full stop: {text()!r}")
    layout("US")
else:
    print("     this Mac can't change to Dvorak")
subprocess.run(["pkill", "-x", "cat"])
print(f"{len(failures)} failures" if failures else "all good", flush=True)
os._exit(bool(failures))
