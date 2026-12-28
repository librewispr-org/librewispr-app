"""Reporting a problem: what goes into the report, that nothing personal ever does, and that LibreWispr sends none of it."""
import copy
import re
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtWidgets import QFileDialog
from test_paste import desk  # noqa: F401
from test_silence import Mic

from sotto import config, debug, engine, microphones, redo, report, retouch
from sotto.client import ServerError
from sotto.habits import Habit

UI = Path(report.__file__).parent / "ui"
WORD = "Qvortex"  # in front of a different end for each place, so that a failure says where it came from
FOUND = re.compile(WORD + r"\w*", re.I)


@pytest.fixture(autouse=True)
def fresh():
    debug._lines.clear()


def written(w) -> str:
    """The report, as the page shows it."""
    w.win.setProperty("reporting", True)
    assert w.wait(lambda: w.hub.report.text, 8)
    w.wait()
    return w.hub.report.text


def dictate(w, monkeypatch, words, wait=lambda: True):
    """A real dictation, from the key to the clipboard. Only the microphone and the models are stand-ins."""
    e = w.engine
    monkeypatch.setattr(microphones, "shared", lambda: False)
    monkeypatch.setattr(engine.audio, "open_source", lambda *_: Mic(("room", 0.1), ("voice", 0.9), ("room", 99)))

    def transcribe(pcm, *_, **__):
        if isinstance(words, Exception):
            raise words
        return words
    monkeypatch.setattr(w.client, "transcribe", transcribe)
    monkeypatch.setattr(w.client, "peek", lambda *_, **__: None)
    e._on_key("down", time.monotonic())
    monkeypatch.setattr(w.desk, "key_down", lambda _: True)
    assert w.wait(lambda: e.live, 3)
    w.wait(seconds=0.9)
    e._on_key("up", time.monotonic())
    assert w.wait(lambda: not e.recorder and not e.pending and wait(), 5)
    w.wait(seconds=0.1)


def marked(value, name: str):
    """A setting of the same kind, with something personal in it."""
    if isinstance(value, bool):
        return not value
    if isinstance(value, (int, float)):
        return value + 7
    if isinstance(value, str):
        return f"{WORD}Setting{name}"
    if isinstance(value, list):
        return [{"value": f"{WORD}Setting{name}", "label": f"{WORD}Label{name}"}]
    return {f"{WORD}Key{name}": f"{WORD}Setting{name}", "models": {f"{WORD}Model": {"ms": 5, "processor": True}, "cohere": {"ms": f"{WORD}Ms", "processor": False}}}


def test_nothing_personal_gets_into_a_report(desk, monkeypatch, tmp_path):
    """An unmistakable word is in every place where something personal can be. None of it may come out, neither in the text nor in the address that is opened."""
    w, e = desk, desk.engine
    said, shown = [], []
    e.changed.connect(lambda: shown.append(e.notice) if e.notice and e.notice not in shown else None)
    # The computer: who it belongs to, and what it's called.
    home = tmp_path / f"{WORD}Home"
    home.mkdir()
    for name in ("HOME", "USER", "LOGNAME", "USERNAME", "USERPROFILE", "HOSTNAME", "COMPUTERNAME"):
        monkeypatch.setenv(name, str(home) if name in ("HOME", "USERPROFILE") else f"{WORD}{name.title()}")
    monkeypatch.setattr("socket.gethostname", lambda: f"{WORD}Host")
    monkeypatch.setattr("platform.node", lambda: f"{WORD}Node")
    monkeypatch.setattr("platform.release", lambda: f"7.0.0-{WORD}Kernel")
    # What was said, typed and copied, in which window.
    w.desk.front = {"class": f"{WORD}App", "title": f"{WORD}Title and Anna {WORD}Person", "terminal": True, "window": 1, "pid": 0}
    w.store.add_word(f"{WORD}Word", f"{WORD}Sounds")
    w.store.add_snippet(f"{WORD}Trigger", f"{WORD}Snippet")
    w.store.add(f"{WORD}Raw", f"{WORD}Text", f"{WORD}App", 3, 500, True, True, f"/home/{WORD}/{WORD}Project")
    w.store.add_night([Habit(f"{WORD}said", f"{WORD}typed", ("other",), 4)], [], [], 21, 34, 12, 0)
    note = w.store.new_note()
    w.store.add_part(note, 0, 0, f"{WORD}Part", f"{WORD}Part")
    w.store.set_note(note, title=f"{WORD}Recording", written=f"{WORD}Notes")
    w.desk.read_clipboard = lambda found, until: found.update({"UTF8_STRING": f"{WORD}Clipboard".encode(), f"text/{WORD}": b"x"}) or True
    w.hub._mics = [{"value": "", "label": "System default"}, {"value": f"{WORD}Mic", "label": f"{WORD}'s headphones"}]
    w.config.data.update({"mic": f"{WORD}Mic", "mics": [{"value": f"{WORD}Mic", "label": f"{WORD}'s headphones"}], "learn": True})
    dictate(w, monkeypatch, f"{WORD}Said is what I said to {WORD}Anna", lambda: w.desk.pasted)
    assert WORD in w.desk.pasted[-1]
    w.wait(seconds=0.5)
    # What went wrong, and what LibreWispr or a server said about it.
    dictate(w, monkeypatch, ServerError(f"{WORD}Server at http://{WORD.lower()}.example.com:8080 says no"), lambda: e.notice)
    dictate(w, monkeypatch, ValueError(f"{WORD}Value"), lambda: "ValueError" in e.notice)
    with monkeypatch.context() as m:
        m.setattr(w.desk, "focused", lambda: None)
        dictate(w, monkeypatch, f"{WORD}Left on the clipboard", lambda: e.notice)
    for tell in (f"Sent to {WORD}Agent", f"Can't write to {WORD}File.md: Permission denied. The recording is safe in LibreWispr", f"The microphone went away. LibreWispr goes on with {WORD}'s headphones",
                 f"{WORD}Alone", f"That is {WORD}"):
        e.tell(tell, f"{WORD}Detail")
    e.offer(f"Too long to show here. Answer {WORD}Agent in its terminal", f"{WORD}Button", lambda: None, f"{WORD}Detail")
    monkeypatch.setattr(type(w.client), "can_edit", property(lambda c: True))
    w.desk.front = {**w.desk.front, "terminal": False}
    w.desk.owns_primary, w.desk.copy = lambda: False, lambda target: w.board.setMimeData(engine.plain(f"{WORD}Marked"))
    w.config.data["rewrites"] = [{"id": "own-1", "name": f"{WORD}Name", "order": f"{WORD}Order"}]
    for answer in (f"{WORD}Rewritten", redo.Unsure(f"It had lost {WORD}Link.", f"{WORD}Refused")):  # typed, and refused
        monkeypatch.setattr(w.client, "rewrite", lambda *a, answer=answer, **k: (_ for _ in ()).throw(answer) if isinstance(answer, Exception) else answer)
        w.rewrites.command(f"{WORD}Name")
        assert w.wait(lambda: w.rewrites.card if isinstance(answer, str) else e.notice == "Left as it was", 5)
        w.wait(lambda: not e.working and not e.holding, 5)
    w.rewrites.command(f"{WORD}Unknown")
    assert WORD in e.notice
    e.tell(f"Typed as you said it. It had lost {WORD}Link.")
    w.retouch._waiting.append(retouch.Fix(f"{WORD}Heard", f"{WORD}Typed"))
    e._set("idle")
    w.retouch._show()
    w.retouch._add(retouch.Fix(f"{WORD}Heard", f"{WORD}Typed"))()
    folder = tmp_path / f"{WORD}Folder"
    folder.mkdir()
    code = compile(f"def go():\n    raise OSError(2, '{WORD}Text', '{WORD}Name.txt')\n", str(folder / "engine.py"), "exec")
    names: dict = {}
    exec(code, names)
    monkeypatch.setattr(sys, "excepthook", lambda *a: said.append(a))
    monkeypatch.setattr(sys, "unraisablehook", lambda a: said.append(a))
    monkeypatch.setattr(threading, "excepthook", lambda a: said.append(a))
    debug.catch()
    threading.Thread(target=names["go"]).start()
    try:
        names["go"]()
    except OSError:
        sys.excepthook(*sys.exc_info())
    assert w.wait(lambda: len(said) == 2, 3), "they are printed as before"
    w.hub._server = {"ok": False, "llm": False, "message": f"{WORD}Message", "clean": ""}
    w.hub._set_finished("study", f"Couldn't read that folder: {WORD}Error")
    for what in ("other", "click", "other"):
        e._on_key(what, time.monotonic())
    assert len(shown) >= 9 and sum(WORD in n for n in shown) >= 7, "or this has shown nothing"
    # All settings at once, and also one that a later version may add.
    monkeypatch.setitem(config.DEFAULTS, "added_later", "")
    before = w.config.data
    w.config.data = {k: marked(v, k) for k, v in copy.deepcopy(config.DEFAULTS).items()}
    w.hub._set_status({**w.hub._server, "message": f"{WORD}Other", "permission": f"Let {WORD}Permission"})
    try:
        text = written(w)
    finally:
        w.config.data = before
    debug.log(f"a slip: /home/{WORD}/notes C:\\Users\\{WORD}\\x http://{WORD}.lan me@{WORD}.org")
    for out in (text, "\n".join(map(report._safe, debug.lately())), unquote(report.address("", text))):
        assert not FOUND.findall(out)
        assert "Anna" not in out and "example" not in out and "headphones" not in out
    # And it's not only empty.
    assert "added_later set" in text and "stt_key set" in text and "learn off" in text and "State: …" in text
    assert "key down" in text and "state recording" in text and "state processing" in text and "paste: keys sent" in text and "Sent to …" in text and "error: ValueError at" in text
    assert "error: FileNotFoundError 2 at" in text and "engine.py:2 go" in text and "Microphone:" in text and ("kernel 7.0.0)" in text or not sys.platform.startswith("linux"))


def test_how_somebody_types_is_not_noted(window):
    e = window().engine
    debug._lines.clear()  # opening the window may have noted something, which says nothing about keys
    for _ in range(20):
        e._on_key("other", time.monotonic())
        e._on_key("click", time.monotonic())
        e._on_key("shift", time.monotonic())
    assert not debug.lately()


def test_the_last_lines_are_kept_in_memory_only(monkeypatch, tmp_path):
    monkeypatch.delenv("SOTTO_DEBUG", raising=False)
    monkeypatch.setattr("builtins.open", lambda *a, **k: pytest.fail("nothing is written"))
    begun = time.perf_counter()
    for n in range(20_000):
        debug.log("state", "recording", n)
    took = (time.perf_counter() - begun) / 20_000
    assert took < 0.0002, f"{took * 1e6:.0f} us"
    lines = debug.lately()
    assert len(lines) == debug.KEPT and lines[-1].endswith("recording 19999") and sum(map(sys.getsizeof, lines)) < 60_000
    debug.log("loudness", 1, keep=False)
    assert debug.lately() == lines


def test_only_sentences_of_librewispr_itself_are_noted():
    import sotto.app  # noqa: F401
    assert debug.own("Can't open the microphone") == "Can't open the microphone" and debug.own("") == ""
    assert debug.own("Can't write to letter to Anna.md: No space left. The recording is safe in LibreWispr") == "Can't write to …"
    assert debug.own("Got it. LibreWispr listens for Kyra now.") == "Got it. LibreWispr listens for …"
    assert debug.own("Kyra Nguyen") == debug.own("The Kyra") == "…"


def test_what_a_report_says(window, monkeypatch):
    w = window(hush=True, sound="drop", keep_days=30, notes_folder="/somewhere", hotkey="F9")
    w.hub._server = {"ok": False, "message": "Can't reach the speech server", "llm": False, "clean": ""}
    text = written(w)
    first = text.splitlines()[0]
    assert re.match(r"LibreWispr \d+\.\d+\.\d+ \(from source, Python 3\.\d+\.\d+, Qt 6\.\d+\.\d+\)$", first)
    for part in ("Screens: ", " x ", "threads", "Graphics chip: ", "Speech: a server on", "Clean-up: off", "State: Can't reach the speech server", "hush on", "sound drop", "keep_days 30", "notes_folder set",
                 "Dictation key: F9. ", "What happened last"):
        assert part in text, part
    assert "Not allowed yet" not in text or sys.platform == "darwin"


def test_which_rewrites_there_are_but_not_what_they_say(window):
    c = window().config
    assert "rewrites" not in report._changed(c)
    c.data["rewrites"] = [{"id": "prompt"}, {"id": "tidy", "order": "Say it like Anna"}, {"id": "own-1", "name": "Anna", "order": "Like Anna"}, "Anna", {"id": ["Anna"]}, {"id": "shorter"}]
    assert "rewrites: prompt, shorter and 4 own" in report._changed(c) and "Anna" not in report._changed(c)


def test_every_setting_that_is_shown_by_its_value_is_one_of_a_few_words():
    for key, words in report.KNOWN.items():
        assert key in config.DEFAULTS and isinstance(config.DEFAULTS[key], str) and all(isinstance(x, str) for x in words), key
    assert report.LEFT_OUT <= set(config.DEFAULTS)


def test_the_address_is_short_and_has_only_what_the_text_still_says():
    about = "LibreWispr 0.10.0 (AppImage)\nSystem: GNU/Linux, x11\nScreens: 1 x 1\nSpeech: Cohere, in memory\nClean-up: off\nWhat happened last\n   1.0 key down"
    got = parse_qs(urlsplit(report.address("It did nothing & I'm lost", about)).query)
    assert got == {"template": ["bug.yml"], "what": ["It did nothing & I'm lost"], "version": ["LibreWispr 0.10.0 (AppImage), System: GNU/Linux, x11"], "models": ["Speech: Cohere, in memory. Clean-up: off"]}
    got = parse_qs(urlsplit(report.address("", "LibreWispr 0.10.0\nI took the rest out")).query)
    assert got == {"template": ["bug.yml"], "version": ["LibreWispr 0.10.0"]}
    for what in ("word " * 900, "日本語" * 200):
        url = report.address(what, about)
        assert len(url) <= report.LONGEST and parse_qs(urlsplit(url).query)["what"] == [report.BELOW]
    assert report.address("x", "LibreWispr " + "x" * 3000).endswith("?template=bug.yml")


def test_the_form_on_github_has_the_boxes_that_are_filled_in():
    form = (UI.parent.parent / ".github/ISSUE_TEMPLATE/bug.yml").read_text(encoding="utf-8")
    ids = re.findall(r"^    id: (\w+)$", form, re.M)
    assert set(parse_qs(urlsplit(report.address("x", "LibreWispr 1\nSpeech: y")).query)) - {"template"} <= set(ids)
    assert ids[-1] == "log" and "dropdown" not in form, "the last box is for the report, and an address can't fill in a list"


def test_somebody_reports_a_problem(window, monkeypatch, tmp_path):
    """From Settings with the keyboard alone: read it, change it, and copy it, save it or open GitHub. Nothing happens by itself."""
    opened, copied = [], []
    monkeypatch.setattr(report.QDesktopServices, "openUrl", lambda url: opened.append(bytes(url.toEncoded().data()).decode()) or True)
    w = window()
    monkeypatch.setattr(w.hub, "copy", copied.append)
    w.page("settings")
    button = w.find("Report a problem")
    button.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    w.press(Qt.Key.Key_Return)
    assert w.win.property("reporting") and w.wait(lambda: w.hub.report.text, 8)
    w.type("No text came")
    w.press(Qt.Key.Key_Tab)
    about = w.win.activeFocusItem()
    assert about.objectName() == "about" and about.property("text") == w.hub.report.text != ""
    names = [QAccessible.queryAccessibleInterface(i).text(QAccessible.Text.Name) for i in w.items() if i.metaObject().className().startswith("Area")]
    assert names == ["What went wrong?", "What goes with it"]
    about.setProperty("text", "LibreWispr 0.10.0\nThat's all I want to say")
    assert not opened and not copied, "nothing goes anywhere before a click"
    w.press(Qt.Key.Key_Tab)
    assert w.win.activeFocusItem().property("text") == "Open GitHub"
    w.press(Qt.Key.Key_Return)
    assert copied == ["No text came\n\nLibreWispr 0.10.0\nThat's all I want to say\n"]
    assert len(opened) == 1 and opened[0].startswith("https://github.com/librewispr-org/librewispr-app/issues/new?template=bug.yml&what=No%20text%20came")
    w.press(Qt.Key.Key_Tab)
    w.press(Qt.Key.Key_Return)
    assert copied[1:] == copied[:1] and len(opened) == 1
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "report.txt"), ""))
    w.press(Qt.Key.Key_Tab)
    w.press(Qt.Key.Key_Return)
    assert (tmp_path / "report.txt").read_text(encoding="utf-8") == copied[0]
    w.press(Qt.Key.Key_Escape)
    assert not w.win.property("reporting") and w.find("Report a problem") and w.win.isVisible()
    w.find("Report a problem").click()
    w.wait()
    assert w.win.activeFocusItem().property("text") == "No text came", "what was written is still there"
    assert w.complaints == []


def test_a_failed_dictation_can_be_reported(window):
    w = window()
    w.store.add_failed("gedit", 3, "The speech model stopped working", "/nowhere.wav")
    w.store.add("fine", "Fine.", "", 3, 500, True, True)
    w.hub.dataChanged.emit()
    w.wait()
    flags = [i for i in w.items() if i.property("glyph") == "flag"]
    assert len(flags) == 1 and flags[0].property("text") == "Report a problem"
    flags[0].click()
    w.wait()
    assert w.win.property("reporting") and w.win.property("page") == 0
    w.find("Back").click()
    w.wait()
    assert w.find("Fine."), "and back to where it was"


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_page_opens_in_both_looks(window, theme):
    w = window(theme=theme)
    written(w)
    assert w.complaints == [] and w.find("Report a problem")


@pytest.mark.parametrize("which", ["WINDOWS", "MAC"])
def test_the_other_systems_are_named_too(monkeypatch, which):
    for flag in ("WINDOWS", "MAC", "LINUX"):
        monkeypatch.setattr(report, flag, flag == which)
    monkeypatch.setattr(sys, "getwindowsversion", lambda: SimpleNamespace(build=26100), raising=False)
    monkeypatch.setattr("platform.mac_ver", lambda: ("27.3", ("", "", ""), "arm64"))
    monkeypatch.setattr(report.microphones, "wireless", lambda mic: True)
    sound = SimpleNamespace(query_hostapis=lambda n: {"name": "The usual one"}, default=SimpleNamespace(hostapi=0))
    monkeypatch.setitem(sys.modules, "sounddevice", sound)
    assert report._system() == ("Windows 11 (build 26100)" if which == "WINDOWS" else "macOS 27.3") and report._desktop() == ""
    settings = {"mic": "Anna's headphones", "mics": [], "mic_command": ""}
    assert report._sound(settings, [{"value": ""}, {"value": "Anna's headphones"}]) == "number 1 of the 1 chosen, 1 connected, wireless, The usual one"
    assert report._sound(settings, [{"value": ""}]) == "none of the chosen ones is here, so the system's default, 0 connected, wireless, The usual one"
    for kind, name in (("windows", "installer"), ("mac", "Mac app"), ("deb", ".deb"), ("appimage", "AppImage")):
        monkeypatch.setattr(report.replace, "way", lambda k=kind: SimpleNamespace(kind=k))
        assert report._installed() == name
    assert {"windows", "mac", "deb", "appimage"} == set(report.replace.WAYS)
