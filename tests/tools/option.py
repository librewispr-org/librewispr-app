"""macOS: characters that people type with the right Option key, which is the dictation key as well, on the keyboard layouts of several countries. With real keys, into a real box. python option.py"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[n]) for n in (2, 0)]
for v in ("CONFIG", "DATA", "CACHE"):
    os.environ[f"XDG_{v}_HOME"] = tempfile.gettempdir() + "/sotto-option"
import Quartz as Q  # noqa: E402
from layouts import choose  # noqa: E402
from PySide6.QtWidgets import QApplication, QPlainTextEdit  # noqa: E402

from sotto.desktop import macos  # noqa: E402

qt, said, failures = QApplication([]), [], []
box = QPlainTextEdit()
box.resize(600, 300)
box.show()
box.raise_()
box.activateWindow()


def pump(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        qt.processEvents()
        time.sleep(0.005)


def key(code, down, flags):
    e = Q.CGEventCreateKeyboardEvent(None, code, down)
    if code == 61:
        Q.CGEventSetType(e, Q.kCGEventFlagsChanged)
    Q.CGEventSetFlags(e, flags)
    Q.CGEventPost(Q.kCGHIDEventTap, e)


def types(codes, wait, after=()):
    """Hold Option, wait, and press these keys one after the other. What stands in the box then, and what the dictation key did. after: keys that come once Option is up."""
    box.clear()
    said.clear()
    held = Q.kCGEventFlagMaskAlternate | 0x40
    key(61, True, held)
    pump(wait)
    for code in codes:
        for down in (True, False):
            key(code, down, held)
            pump(0.05)
    key(61, False, 0)
    pump(0.1)
    for code in after:
        key(code, True, 0)
        key(code, False, 0)
    pump(0.4)
    return box.toPlainText().replace("\xa0", " "), [w for w in said if w not in ("down", "up", "other", "click", "shift")]


def expect(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    ok or failures.append(what)


def whole(press):
    """All that a layout writes, for the stand-in in tests/test_mac.py: {"state,key": sign}, and for each accent what becomes of it with a space and with the letters."""
    writes, waits, letters = {}, {}, [(code, press(code, 0)[0]) for code in range(51)]
    for state in (0, 2, 8, 10):
        for code in range(51):
            sign, waiting = press(code, state)
            if waiting:
                waits[f"{state},{code}"] = {plain: became for then, plain in letters if plain and (became := press(then, 0, waiting)[0])}
            elif sign and sign >= " ":
                writes[f"{state},{code}"] = sign
    return {"writes": writes, "waits": waits}


keys = macos.KeyWatcher("Alt_R", lambda what, at: said.append(what))
keys.start()
pump(2)
print("permission:", macos.permission() or "there", "| the box has the keyboard:", box.isActiveWindow(), flush=True)
letters, space = {"h": "hide", "j": "fix", "n": "notes", "r": "rewrite"}, 49
known = {"US": {}, "ABC": {}, "British": {}, "PolishPro": {"n": "ń"}, "German": {"n": "~"}, "Austrian": {"n": "~"}, "SwissGerman": {"n": "~"}, "French": {"n": "~"}, "Ukrainian": {"h": "}"}, "Croatian-PC": {"n": "}"}, "Czech": {"r": "€"}, "Spanish": {}, "Spanish-ISO": {}, "Italian-Pro": {}, "Portuguese": {}}
for name in ("US", "British", "ABC", "ABC-QWERTZ", "USExtended", "Polish", "PolishPro", "German", "SwissGerman", "Austrian", "French", "French-PC", "SwissFrench", "Spanish", "Spanish-ISO", "Italian-Pro", "Portuguese", "Brazilian-Pro", "Swedish-Pro",
             "Norwegian", "Danish", "Finnish", "Dutch", "Czech", "Czech-QWERTY", "Slovak-QWERTY", "Hungarian", "Croatian-PC", "Slovenian", "Romanian-Standard", "Turkish-QWERTY-PC", "Lithuanian", "Latvian", "Estonian", "Russian", "Ukrainian", "Greek", "Hebrew"):
    if not choose(name):
        print(f"     {name}: not on this Mac", flush=True)
        continue
    pump(0.4)
    keys.set_letters(letters)
    keys.set_ask("?")
    lost, signs = keys.typed()
    print(f"     {name}, {macos._layout()}: only with Option, and on which keys: {dict(keys._needed) or 'nothing'}. Letters on their own key: {dict(keys._own) or 'none'}. Letters that can do nothing else: {lost or 'none'}", flush=True)
    print(f"     LAYOUT {json.dumps({'name': name, 'language': macos._layout()[1], **macos._ask_layout(whole, {})}, ensure_ascii=False)}", flush=True)
    if name in ("US", "ABC", "British"):
        expect(not lost and not set(signs) - {"#"}, f"{name}: Option is free for dictating")
    if name in known:
        expect(lost == known[name], f"{name}: these letters write what people need: {lost}, and {known[name]} is known")
    for code, what in dict(keys._letters).items():  # whatever it thinks of a layout has to be so
        letter = next(k for k, w in letters.items() if w == what)
        got = types([code], 0.45) if letter not in lost else types([code], 0.45, after=[space])
        ok = got == ("", [what]) if letter not in lost else got[0].strip() == lost[letter] and not got[1]
        ok and letter not in lost or expect(ok, f"{name}: Option held for a moment, then {letter.upper()}: {got}")
    wanted = {"PolishPro": ([45], "ń", [45, space], "ń "), "German": ([23], "[", [23, space], "[ ", [37], "@", [14], "€", [28, space], "{ ")}.get(name, ())
    for codes, text in zip(wanted[::2], wanted[1::2]):
        for wait in (0.03, 0.15, 0.6, 1.5):
            got = types(codes, wait)
            expect(got == (text, []), f"{name}: {text!r}, {wait} s after Option: {got}")
    if name in ("German", "French"):  # N waits there, for a letter or for a space
        for wait in (0.03, 1.5):
            got = types([45], wait, after=[space])
            expect(got == ("~", []), f"{name}: '~' with N and then a space, {wait} s after Option: {got}")
    if name in ("US", "PolishPro", "German"):
        got = types([38], 0.5)
        expect(got == ("", ["fix"]), f"{name}: Option held for a moment, then J: {got}")
        got = types([38], 0.05)
        expect(got[0] and not got[1], f"{name}: pressed at once, it's the program's: {got}")
        got = types([space], 0.1)
        expect(got == ("", ["space"]), f"{name}: Option and Space: {got}")
choose("US")
pump(0.5)
keys.stop()
print(f"{len(failures)} failures" if failures else "all good", flush=True)
sys.stdout.flush()
os._exit(bool(failures))
