import itertools
import re
import statistics
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, QPointF, Qt
from PySide6.QtGui import QAccessible

from sotto import system
from sotto.audio import wav_bytes
from sotto.client import ServerError
from sotto.habits import Habit

UI = Path(system.__file__).parent / "ui"


def test_less_movement_follows_the_system(monkeypatch, tmp_path):
    for flag in ("WINDOWS", "MAC"):
        monkeypatch.setattr(system, flag, False)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "X-Cinnamon")
    asked = []
    monkeypatch.setattr(system, "_ask", lambda *cmd: asked.append(cmd) or "false\n")
    assert system.prefers_still() and asked == [("gsettings", "get", "org.cinnamon.desktop.interface", "enable-animations")]
    monkeypatch.setattr(system, "_ask", lambda *cmd: "true\n")
    assert not system.prefers_still()
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    monkeypatch.setattr(system, "folder", lambda kind: tmp_path / "sotto")
    assert not system.prefers_still()  # no such file
    for factor, still in (("0", True), ("0.5", False), ("1", False)):
        (tmp_path / "kdeglobals").write_text(f"[KDE]\nAnimationDurationFactor={factor}\n")
        assert system.prefers_still() == still


def test_every_movement_obeys_it():
    for f in UI.rglob("*.qml"):
        for line in f.read_text(encoding="utf-8").splitlines():
            for how_long in re.findall(r"(?<!Pause)Animation \{[^}]*?duration: ([^;}]+)", line):
                if "root.v.sending" in how_long:  # a clock running down, which is started only when movement is fine
                    continue
                assert "Theme." in how_long or "Animation.Infinite" in line, f"{f.name}: {line.strip()}"
            assert "Animation.Infinite" not in line or "Theme.still" in line, f"{f.name}: {line.strip()}"


def test_the_window_opens_without_complaints(window):
    w = window()
    theme = w.qml.singletonInstance("Sotto", "Theme")
    assert len(list(w.places())) == 14
    assert w.complaints == []
    assert theme.property("quick") == 140
    w.still = True
    w.hub.lookAtTheme()
    assert w.wait(lambda: theme.property("quick") == 0, 2)


def test_escape_goes_back_one_step_at_a_time(window):
    w = window()
    w.store.add("so lets meet on tuesday", "So let's meet on Tuesday.", "", 3, 500, True, True)
    w.store.add("the plywood is here", "The plywood is here.", "", 3, 500, True, True)
    w.hub.dataChanged.emit()
    page = next(c for c in w.items() if c.property("bySession") is not None)
    search = next(c for c in w.items() if c.property("placeholderText") == "Search, or ask what you've said")

    w.press(Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    w.type("plywood")
    assert w.wait(lambda: w.hub._rows.count == 1, 1)
    row = next(c for c in w.items() if c.property("showRaw") is not None)
    row.edit()
    w.wait()
    words = w.win.activeFocusItem()
    w.type(" not")
    assert words.property("text") == "The plywood is here. not" and page.property("edited")

    w.press(Qt.Key.Key_Escape)  # 1: the correction
    assert words.property("text") == "The plywood is here." and not row.property("editing") and search.property("text") == "plywood" and w.win.isVisible()
    w.press(Qt.Key.Key_Escape)  # 2: the search
    assert search.property("text") == "" and w.hub._rows.count == 2 and w.win.isVisible()
    w.press(Qt.Key.Key_Escape)  # 3: the window
    assert not w.win.isVisible()


def test_escape_leaves_an_open_recording_before_the_window(window):
    w = window()
    note = w.store.new_note()
    w.store.add_part(note, 0, 0, "x", "Notes for the shed.")
    w.hub.dataChanged.emit()
    w.page(1)
    w.win.setProperty("recording", note)
    w.wait()
    title = next(c for c in w.items() if c.property("text") == "Notes for the shed" and c.property("readOnly") is not None)
    title.forceActiveFocus()
    w.type("!")
    w.press(Qt.Key.Key_Escape)
    assert title.property("text") == "Notes for the shed" and w.win.property("recording") == note
    w.press(Qt.Key.Key_Escape)
    assert w.win.property("recording") == 0 and w.win.isVisible()
    w.press(Qt.Key.Key_Escape)
    assert not w.win.isVisible()


def test_escape_closes_an_open_list_first(window):
    w = window().page("settings")
    dropdown = next(c for c in w.items() if c.property("displayText"))
    dropdown.forceActiveFocus()
    w.press(Qt.Key.Key_Space)
    w.wait(seconds=0.3)
    assert dropdown.property("down")
    w.press(Qt.Key.Key_Escape)
    w.wait(seconds=0.3)
    assert not dropdown.property("down") and w.win.isVisible()


def test_everything_the_keyboard_reaches_has_a_name(window):
    QAccessible.setActive(True)  # as when a screen reader is running
    w = window()
    w.store.add("x", "The plywood is here.", "", 3, 500, True, True, "/home/sam/code/importer")
    w.store.add_word("Cloudflare", "cloud flare")
    w.store.add_snippet("my calendar link", "https://cal.example.com")
    w.store.add_part(w.store.new_note(), 0, 0, "x", "Notes for the shed.")
    w.hub.dataChanged.emit()
    seen = set()
    for n in w.places():
        for c in w.items():
            if c.activeFocusOnTab() and c.isEnabled():
                name = QAccessible.queryAccessibleInterface(c).text(QAccessible.Text.Name) or c.property("label")  # Qt keeps the name of a password field to itself
                assert name, f"{n}: {c.metaObject().className()}, {c.property('label')!r}, {c.property('placeholderText')!r}"
                seen.add(name)
    assert {"Say \"press enter\" to send", "Sound: None", "Appearance: Light", "Notes for the shed, Today" } <= {re.sub(r", \d.*", "", s) for s in seen}


def test_the_groups_of_the_settings(window):
    w = window()

    def group():
        return next(c for c in w.items() if c.property("title") and c.property("detail") is not None).parentItem().property("name")
    assert w.page("settings").find("Appearance") and not w.find("Dictation key")
    for link, there in (("keys", "Dictation key"), ("Learn overnight", "Learn overnight"), ("Delete history", "Delete history"), ("no such thing", "Delete history"), ("devices", "Join my other devices")):
        assert w.page("home").page(f"settings/{link}").find(there), "from another page"
    assert w.page("settings/When that isn't connected").find("Language"), "also one that isn't there just now"
    assert w.page("home").page("settings").find("Language"), "where they were last"
    w.press(Qt.Key.Key_Tab)
    while "PageTab" not in str(QAccessible.queryAccessibleInterface(w.win.activeFocusItem()).role()):
        w.press(Qt.Key.Key_Tab)
    assert w.win.activeFocusItem().property("text") is not None
    for key, name in ((Qt.Key.Key_Right, "Writing"), (Qt.Key.Key_Left, "Microphone"), (Qt.Key.Key_Home, "General"), (Qt.Key.Key_Left, "General"), (Qt.Key.Key_End, "Devices"), (Qt.Key.Key_Right, "Devices"), (Qt.Key.Key_Home, "General")):
        w.press(key)
        assert w.win.property("settingsGroup") == name and QAccessible.queryAccessibleInterface(w.win.activeFocusItem()).text(QAccessible.Text.Name) == name
    w.press(Qt.Key.Key_Tab)
    assert w.win.activeFocusItem().property("text") == "Open" and group() == "General", "Tab goes past the others, into the page"
    for place in w.places():
        rows = [c for c in w.items() if c.metaObject().className().startswith(("SettingRow", "Mic_"))]
        assert [r.property("last") for r in rows] == [False] * (len(rows) - 1) + [True] * bool(rows), f"{place}: a line between all of them, and none below"
    assert w.complaints == []


def test_the_guides_name_settings_that_are_there():
    ui, repo = Path(__file__).parents[1] / "sotto/ui", Path(__file__).parents[1]
    title = r'title: "((?:[^"\\]|\\.)+)"'
    groups = {name: re.findall(title, rows) for name, rows in re.findall(r'\n    Group \{\n +id: \w+; name: "(\w+)"\n(.*?)\n    \}', (ui / "SettingsPage.qml").read_text(encoding="utf-8"), re.S)}
    groups["Privacy"] += re.findall(title, (ui / "Keeping.qml").read_text(encoding="utf-8"))
    assert len(groups) == 7 and all(groups[g] for g in groups if g != "Devices")
    elsewhere = {"Report a problem", "Privacy & security", "Apps", "Data and Privacy"}  # above the groups, in Windows and in Wispr Flow
    named = 0
    for f in [*(repo / "docs").glob("*.md"), repo / "README.md"]:
        for path in re.findall(r"\*\*Settings > (.+?)\*\*", f.read_text(encoding="utf-8")):
            group, *row = path.rstrip(".").split(" > ")
            if group in elsewhere:
                continue
            assert group in groups and (not row or group == "Devices" or row[0].replace('"', '\\"') in groups[group]), f"{f.name}: Settings > {path}"
            named += 1
    assert named > 30


def test_home_leads_to_where_the_history_is_turned_on(window):
    w = window(history=False)
    w.find("Open Settings").click()
    w.wait()
    assert w.on_page() == "settings" and w.find("Save what I dictate")
    w.hub.set("history", True)
    assert not w.page("home").find("Open Settings") and w.complaints == []


def test_the_keyboard_brings_what_it_reaches_into_view(window):
    w = window().page("settings/writing")
    w.win.setHeight(560)
    page = next(c for c in w.items() if c.property("contentY") is not None and c.property("subtitle") is not None)
    assert page.property("contentY") == 0
    for _ in range(60):
        w.press(Qt.Key.Key_Tab)
        at = w.win.activeFocusItem()
        if at.property("text") == "Forget":
            break
    top = at.mapToItem(page, QPointF(0, 0)).y()
    assert page.property("contentY") > 100 and 0 <= top <= page.height() - at.height()


def test_spoken_words_have_their_line_height(window):
    w = window()
    w.store.add("x", "One.\nTwo " + "words " * 60 + ".", "", 3, 500, True, True)
    w.hub.dataChanged.emit()
    w.wait()
    words = next(c for c in w.items() if str(c.property("text")).startswith("One."))
    assert words.implicitHeight() % 22 == 0 and words.implicitHeight() >= 66
    row = next(c for c in w.items() if c.property("showRaw") is not None)
    row.edit()
    w.type("!")
    assert words.implicitHeight() % 22 == 0 and words.property("canUndo")
    w.press(Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert not words.property("text").endswith("!") and not words.property("canUndo")  # the line height isn't something to undo


def test_home_counts_words_and_the_banner_steps_back(window):
    w = window()
    assert not any("said, not typed" in str(c.property("text")) for c in w.items())  # nothing said yet, nothing to count
    banner = next(c for c in w.items() if c.property("known") is not None)
    w.store.add("word " * 499, "word " * 499, "", 3, 500, True, True)
    w.hub.dataChanged.emit()
    w.wait()
    assert w.find("499 words said, not typed") and banner.height() > 170 and w.find("<a href='practise'>Practise the three ways to dictate</a>")
    w.store.add("hello there", "Hello there", "", 3, 500, True, True)
    w.hub.dataChanged.emit()
    w.wait()
    line, hello = w.find("501 words said, not typed"), w.find(w.hub.greeting)
    assert banner.height() == 112 and line.x() > hello.x() and line.y() > hello.y()  # beside it, on its baseline
    w.win.setWidth(820)
    w.wait()
    assert line.x() == hello.x() and line.y() >= hello.y() + hello.height()


def test_search_works_by_project_too(window):
    w = window()
    for words, folder in (("Fix the import.", "importer"), ("Order plywood.", "shed"), ("And a hinge.", "shed")):
        w.store.add(words, words, "", 3, 500, True, True, f"/home/sam/code/{folder}")
    w.hub.dataChanged.emit()
    w.wait()
    assert [c.property("text") for c in w.items() if c.property("text") in ("importer", "shed")] == ["shed", "shed", "importer"]
    next(c for c in w.items() if c.property("bySession") is not None).setProperty("bySession", True)
    w.hub.search("hinge")
    w.wait()
    assert w.find("shed") and w.find("And a hinge.") and not w.find("importer")


def test_the_history_shows_what_was_dropped_below_the_clean_sentence(window):
    w = window()
    w.store.add("um can you send me the draft by friday no wait thursday", "Can you send me the draft by Thursday?", "", 3, 500, True, True)
    w.hub.dataChanged.emit()
    w.wait()
    row = next(c for c in w.items() if c.property("showRaw") is not None)
    before = row.height()
    row.setProperty("showRaw", True)
    w.wait()
    clean, heard = w.find("Can you send me the draft by Thursday?"), next(c for c in w.items() if c.property("groups") is not None)
    assert heard.parentItem().y() >= clean.y() + clean.height() and row.height() > before
    lines = [c for c in heard.childItems() if c.height() == 1 and c.width() > 0]
    start, end = (heard.positionToRectangle(heard.property("text").index(t)).x() for t in ("friday", " thursday"))
    assert len(lines) == 2 and abs(lines[1].x() - start) < 1 and abs(lines[1].x() + lines[1].width() - end) < 1
    assert all(c.z() < 0 for c in lines)
    name = QAccessible.queryAccessibleInterface(heard).text(QAccessible.Text.Name)
    assert name.startswith("You said: um can you") and name.endswith("LibreWispr wrote: Can you send me the draft by Thursday?")
    assert w.complaints == []


@pytest.mark.parametrize("still", [False, True])
def test_the_first_run_crosses_out_once_the_text_has_landed(window, still):
    w = window(setup_done=False)
    w.still = still
    w.hub.lookAtTheme()
    w.wait(lambda: w.hub.still == still, 2)
    w.first("hold")
    said = type("Session", (), {"as_heard": False, "editing": False, "released": time.monotonic() - 0.6, "seconds": 3.0})()
    assert not w.engine.lesson(said, {"raw": "um can you send me the draft by friday no wait thursday", "text": "Can you send me the draft by Thursday?"})
    w.wait()
    assert not any(c.property("groups") is not None for c in w.items())
    next(c for c in w.items() if c.property("placeholderText")).setProperty("text", "Can you send me the draft by Thursday?")
    w.wait(seconds=0.25)
    heard = next(c for c in w.items() if c.property("groups") is not None)
    assert heard.property("done") == (2 if still else 0)  # a moment to read it first, and no movement for somebody who wants none
    assert w.wait(lambda: heard.property("done") == 2, 1.2)
    assert w.find("Typed 0.6 seconds after you let go.") and w.complaints == []


def test_the_three_styles_differ_and_stand_level(window):
    w = window().page("style")
    page = next(c for c in w.items() if c.property("kinds") is not None)
    for tab in range(5):
        page.setProperty("tab", tab)
        w.wait()
        shown = page.property("kind").toVariant()["samples"] if hasattr(page.property("kind"), "toVariant") else page.property("kind")["samples"]
        assert len({re.sub(r"[.\s]+$", "", s) for s in shown}) == 3  # by more than a full stop
        boxes = [w.find(s).parentItem() for s in shown]
        assert len({b.height() for b in boxes}) == 1 and len({b.mapToScene(QPointF(0, 0)).y() for b in boxes}) == 1
    assert w.complaints == []


def test_controls_are_40_high_and_titles_come_in_three_sizes(window):
    w = window()
    w.store.add("x", "The plywood is here.", "", 3, 500, True, True, "/home/sam/code/importer")
    w.store.add_part(w.store.new_note(), 0, 0, "x", "Notes for the shed.")
    w.hub.dataChanged.emit()
    serif = set()
    for n in w.places():
        for c in w.items():
            kind = c.metaObject().className().split("_")[0]
            if kind in ("Btn", "Field", "Segments", "Dropdown", "ModelField"):
                assert c.height() == 40, f"{n}: {kind} {c.property('text')!r}"
            if (font := c.property("font")) and font.family() == "EB Garamond":
                serif.add(font.pixelSize())
    assert serif == {40, 34, 29, 27}


def test_words_learned_since_the_last_visit_are_new_once(window):
    w = window()
    w.store.add_word("Cloudflare", "cloud flare")
    w.store._learn_word("Anoushka", "used", 5)
    w.page(2)
    assert w.find("also heard as cloud flare") and not w.find("new")  # nobody has been here before, so nothing is new
    w.page(0)
    w.store._learn_word("Tailscale", "fixed", 1)
    w.store.add_word("Qwen")
    w.page(2)
    assert len([c for c in w.items() if c.property("text") == "new"]) == 1 and w.find("new").mapToScene(QPointF(0, 0)).y() - w.find("Tailscale").mapToScene(QPointF(0, 0)).y() < 10
    w.page(0).page(2)
    assert not w.find("new")


def test_the_key_on_home_lights_up_while_it_is_held(window):
    w = window()
    banner = next(c for c in w.items() if c.property("known") is not None)
    assert banner.property("key").name() == "#fdfcf0"
    w.engine._set("recording")
    w.wait(seconds=0.2)
    assert banner.property("key").name() == "#ffdb80" and any("#ffdb80" in str(c.property("text")) and "</font></i> and say it" in str(c.property("text")) for c in w.items())
    w.engine._set("idle")


def test_empty_pages_say_something_kind(window):
    w = window()
    assert w.find("Nothing here yet")
    assert w.page(1).find("Quiet so far. Press Record before the next lecture.") and w.find("Options") and not w.find("Show the time of day"), "and not with eight settings for somebody who has no recording yet"
    assert w.page(2).find("Add your first word above") and w.page(3).find("What do you type every week?")
    w.store.add("x", "The hinge is here.", "", 3, 500, True, True)
    w.hub.dataChanged.emit()
    w.page(0).press(Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    w.type("plywood")
    assert w.wait(lambda: w.find("You haven't said 'plywood' yet."), 1) and w.complaints == []


def test_the_kind_is_chosen_for_the_recording_that_begins(window, monkeypatch):
    """It stood above the list and looked like a filter for it."""
    w = window()
    n = w.store.new_note("meeting")
    w.store.add_part(n, 0, 0, "x", "It costs twelve dollars.")
    w.store.set_note(n, title="Pricing")
    w.hub.dataChanged.emit()
    w.page("recordings")
    kinds = next(c for c in w.items() if c.property("label") == "The next recording is a")
    assert [c.property("text") for c in w.items(kinds) if c.property("text")] == ["Lecture", "Meeting", "Voice memo"]
    assert kinds.mapToScene(QPointF(0, 0)).y() < w.find("Options").mapToScene(QPointF(0, 0)).y() < w.find("Pricing").mapToScene(QPointF(0, 0)).y()
    began = []
    monkeypatch.setattr(type(w.hub), "startDraft", lambda s: began.append("draft"), raising=False)
    draft = next(c for c in w.items() if c.property("label") == "New draft")
    assert draft.activeFocusOnTab() and next(c for c in w.items() if c.property("label") == "Transcribe a file").activeFocusOnTab(), "with the keyboard, too"
    kinds.picked.emit("meeting")
    w.wait()
    assert w.config["notes_kind"] == "meeting" and w.find("Pricing"), "and the list stays as it is"
    assert w.complaints == []


def test_a_recording_is_offered_to_agents_only_where_there_are_any(window, monkeypatch):
    from sotto import app
    monkeypatch.setattr(app.route, "agents", lambda: [])
    w = window()
    n = w.store.new_note("meeting")
    w.store.add_part(n, 0, 0, "x", "It costs twelve dollars.")
    w.hub.dataChanged.emit()
    w.win.setProperty("recording", n)
    w.page("recordings")
    w.wait(seconds=0.3)
    assert not w.find("Give to an agent") and w.find("Hide from agents"), "who has none doesn't need the button. The switch is there before one comes"
    monkeypatch.setattr(type(w.engine.cards), "heard", property(lambda s: True))
    w.hub.agentsChanged.emit()
    w.wait()
    assert w.find("Give to an agent") and w.complaints == []
    w.page("settings/privacy")
    says = lambda: any("deleted automatically" in str(c.property("text")) for c in w.items())
    assert not says(), "with Forever, it would contradict itself"
    w.hub.set("keep_days", 30)
    w.wait()
    assert says()


def test_what_would_do_nothing_isnt_there(window, monkeypatch):
    w = window(stt_source="builtin", stt_local="ribbon", llm_source="builtin")
    w.page("settings/microphone")
    assert not w.find("Language"), "that model works it out in any case"
    w.hub.set("stt_local", "cohere-nano")
    w.wait()
    assert w.find("Language")
    wish = lambda: w.find("Anything else to keep in mind?")
    w.page("style")
    assert not wish() and any("follow wishes" in str(c.property("text")) for c in w.items()), "what it takes is said, and there is no box that nobody reads"
    w.hub.configure({"cleanup": True, "llm_source": "server", "llm_url": "http://localhost:11434/v1", "llm_model": "text-edit-2b"})
    w.wait()
    assert not wish(), "trained for clean-up alone"
    w.hub.configure({"llm_model": "qwen3.5:4b"})
    w.wait()
    assert wish() and w.complaints == []


def test_one_large_model_is_offered_as_one(window, monkeypatch):
    """Notes, rewriting and answers use the same, and each page offered it as if it were another."""
    from sotto import locallm
    monkeypatch.setattr(locallm, "available", lambda name="": True)
    monkeypatch.setattr(locallm, "installed", lambda name: False)
    w = window(stt_source="builtin", llm_source="builtin")
    fetched = []
    monkeypatch.setattr(type(w.hub), "alsoDownload", lambda s, name: fetched.append(name), raising=False)

    def offered():
        w.wait()
        return [c for c in w.items() if str(c.property("text")).startswith("Download, ") and hasattr(c, "click")]
    for place, words in (("rewrites", "Rewriting needs one more download"), ("settings/memory", "one more download, the same one for notes, rewriting and answers"), ("recordings", "one more download, the same one for notes, rewriting and answers")):
        w.page(place)
        if place == "recordings":
            w.find("Options").click()
        assert len(offered()) == 1 and any(words in str(c.property("text")) for c in w.items()), place
    offered()[0].click()
    assert len(fetched) == 1
    w.hub._jobs = {fetched[0]: {"stage": "Downloading", "progress": 0.38, "error": "", "waits": False}}
    w.rewrites.modelChanged.emit()
    for place in ("recordings", "settings/memory", "rewrites"):
        w.page(place)
        assert offered() == [] and any("on its way" in str(c.property("text")) for c in w.items()) and w.find("38%"), place
    assert w.complaints == []


def test_finished_notes_are_a_page(window, tmp_path):
    from PySide6.QtGui import QImage
    w = window()
    n = w.store.new_note("meeting")
    w.store.add_part(n, 0, 0.0, "x", "Launch is on the 10th.", who="call")
    w.store.add_part(n, 1, 9.0, "x", "I'll tell them.", who="you")
    w.store.set_note(n, title="Launch date", written="It moves by a week.\n\n**Decided**\n\n- Launch is on March 10\n\n**To do**\n\n- [ ] You: tell the newsletter people <today>\n\n### The date (0:00)\n\n- The bank is **slow**")
    QImage(320, 180, QImage.Format.Format_RGB32).save(str(tmp_path / "s.png"))
    w.store.set_slide(n, 1, 4.0, str(tmp_path / "s.png"), "# Dates")
    w.hub.dataChanged.emit()
    w.win.setProperty("recording", n)
    w.page(1)
    w.wait(seconds=0.4)
    names = [str(i.property("text")) for i in w.items() if i.property("text")]
    assert all(any(t in x for x in names) for t in ("It moves by a week.", "Decided", "Launch is on March 10", "You: tell the newsletter people <today>", "The date")), names
    shot = next(i for i in w.items() if i.property("modelData") and "picture" in str(i.property("modelData").toVariant() if hasattr(i.property("modelData"), "toVariant") else i.property("modelData")) and i.width() == 196)
    assert shot.height() > 100 and w.complaints == []


@pytest.mark.parametrize("tag", ["<br>", "List<int>", "a <div> for boxes", "<b>"])
def test_a_tag_in_the_notes_hides_nothing(window, tag):
    page = window().hub.laidOut(f"- one {tag} two\n\nthree\n\n| a |\n|---|\n| four {tag} |\n\nfive", "#000000")
    assert all(w in page for w in ("one", "two", "three", "four", "five")) and tag.replace("<", "&lt;").replace(">", "&gt;") in page


def test_what_others_said_or_wrote_cannot_make_the_window_ask_the_network(window):
    """Notes are written by a model that has read what was said and shown in a call. A picture in them could carry all of it to somebody else's server, as soon as the page is opened."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from PySide6.QtQml import QQmlExpression
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_error(404)

        def log_message(self, *a):
            pass
    there = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=there.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{there.server_port}/leak"
    img = f'<img src="{url}">'
    w = window()
    s, n = w.store, w.store.new_note("meeting")
    s.add_part(n, 0, 0, "", f"Hello {img}")
    s.set_note(n, title=f"Call {img}", seconds=60, written=f"Short {img}\n\n**Decided {img}**\n\n- yes {img} ![x]({url}?1)\n\n**Key terms**\n\n- **Term {img}**: is {img}\n\n### Topic {img} (0:00)\n\n"
               f"- the budget ![logo]({url}?2)\n\n![][ref]\n\n{img}\n\n<div>{img}</div>\n\n| a ![x]({url}?3) | b |\n|---|---|\n| ![x]({url}?4) | 2 |\n\n[ref]: {url}?5\n")
    s.add(f"raw {img}", f"Said {img}", "", 1, 1, True, True, f"/home/me/{img.replace('/', '_')}")
    s.add_failed("", 1, f"Failed {img}", "/x.wav")
    s.add_word(f"Word {img}", img)
    s.add_snippet(f"Say {img}", img)
    s.add_night([Habit(f"Habit {img}", f"Done {img}", ("other",), 3)], [], [], 5, 9, 1, 0)
    w.hub.configure({"overnight": True})
    w.rewrites.save("", f"Name {img}", f"Order {img}")
    s.db.execute("INSERT INTO devices VALUES('d', ?)", (f"Laptop {img}",))
    s.db.execute("UPDATE notes SET device='d'")
    w.devices._state = {**w.devices._state, "on": True, "error": f"Trouble {img}", "notices": [f"Notice {img}"], "warnings": [f"Warning {img}"], "server": img, "code": img,
                        "devices": [{"id": "d", "name": f"Laptop {img}", "here": False, "seen": ""}]}
    w.devices.changed.emit()
    w.hub._lists = {**w.hub._lists, "stt_error": f"Models {img}"}
    w.hub.modelsChanged.emit()
    w.hub.dataChanged.emit()
    seen, rich = set(), []
    for recording in (0, n):
        w.win.setProperty("recording", recording)
        for _ in w.places():
            w.hub.toast.emit(f"Learned {img}")
            w.wait(lambda: asked, 0.1)
            for i in w.items():
                if "<img" in str(i.property("text")) and "/leak" in str(i.property("text")):
                    seen.add(str(i.property("text")).split(" ")[0])
                    how = QQmlExpression(w.qml.rootContext(), i, "textFormat").evaluate()
                    if (how[0] if isinstance(how, tuple) else how) not in (None, 0):  # 0: plain
                        rich.append(i.property("text"))
    there.shutdown()
    assert rich == [] and {"Call", "Short", "Decided", "yes", "Topic", "Word", "Say", "Failed", "Trouble", "Notice", "Learned", "Habit", "Done", "Name", "Order"} <= seen, (rich, seen)
    w.page(1)
    assert w.find("Topic " + img) and asked == [] and w.complaints == []


def test_the_windows_have_no_internet(window, tmp_path):
    """Whatever slips through."""
    from PySide6.QtCore import QUrl
    from PySide6.QtNetwork import QNetworkReply, QNetworkRequest
    w = window()
    (tmp_path / "a.txt").write_text("here")
    net = w.qml.networkAccessManager()
    for url, error in ((QUrl.fromLocalFile(str(tmp_path / "a.txt")), "NoError"), (QUrl("data:,here"), "NoError"), (QUrl("http://192.0.2.1/x"), "ProxyNotFoundError"), (QUrl("https://sotto.invalid/x"), "ProxyNotFoundError")):
        r = net.get(QNetworkRequest(url))
        assert w.wait(r.isFinished, 3) and r.error() == QNetworkReply.NetworkError[error], url


def test_no_program_gets_a_private_recording(window, tmp_path):
    """Everything that can be asked for through the socket. And what was handed over before is taken back."""
    import itertools
    import json
    from pathlib import Path
    from types import SimpleNamespace as Some

    from sotto import app
    w = window()
    s, answers = w.store, []
    me = Some(hub=w.hub, store=s, notes=w.notes, engine=w.engine, devices=w.devices, _asking={}, _serial=itertools.count(1))
    w.hub.answered.connect(lambda key, answer: answers.append(answer))

    def ask(**q):
        answers.clear()
        app.App._request(me, Some(disconnected=Some(connect=lambda do: None)), json.dumps(q))
        assert w.wait(lambda: answers, 3)
        return answers[0]
    n = s.new_note("meeting")
    s.add_part(n, 0, 0, "", "SECRET words")
    s.set_note(n, title="SECRET", written="SECRET notes", seconds=60)
    everything = [dict(do="list_recordings"), dict(do="read_recording", id=n), dict(do="handoff"), dict(do="search_dictations", query="SECRET"), dict(do="recap", folder="/"), dict(do="sync")]
    assert ["SECRET" in ask(**q) for q in everything] == [True, True, True, False, False, False]
    copy = next(Path(tmp_path / "recordings" / str(n)).glob("*.md"))
    w.hub.setPrivate(n, True)
    assert not any("SECRET" in ask(**q) for q in everything) and not copy.exists()
    w.hub.setPrivate(n, False)
    ask(do="handoff")
    s.set_note(n, private=1)  # on another device
    w.devices._show(["note"], [])
    assert not copy.exists()
    # and while it's running
    w.notes.current, w.notes._recorder = n, Some(seconds=5, stop=lambda: b"")
    assert "hidden from agents" in ask(do="record", to=str(tmp_path / "agent.md")) and not (tmp_path / "agent.md").exists()
    w.notes._recorder = None


def test_a_recording_is_handed_to_a_running_agent(window, monkeypatch):
    from sotto import app
    sent = []
    herdr = app.route.Agent("importer", "claude", "/home/sam/code/importer", "herdr:w1:p2", False, "Herdr")
    monkeypatch.setattr(app.route, "agents", lambda: [herdr])
    monkeypatch.setattr(app.route, "send", lambda to, words: sent.append((to.name, words)) or "")
    w = window()
    note = w.store.new_note("meeting")
    w.store.add_part(note, 0, 0, "x", "Dana sends the logo by Friday.")
    w.store.set_note(note, title="Bike shop", written="Dana sends the logo.\n\n**To do**\n\n- [ ] Dana: send the logo, Friday")
    w.hub.dataChanged.emit()
    w.win.setProperty("recording", note)
    w.page(1)
    assert w.wait(lambda: w.find("Give to an agent"), 3), "as soon as one was found"
    w.find("Give to an agent").click()
    assert w.wait(lambda: any(a["label"] == "importer" for a in w.hub.agents), 3)
    w.hub.handOver(note, "herdr:w1:p2")
    assert w.wait(lambda: sent, 3) and sent[0][0] == "importer" and "Bike shop.md" in sent[0][1]
    w.hub.setPrivate(note, True)
    w.wait()
    assert w.find("Give to an agent") is None and w.find("Hide from agents")
    assert w.notes.hand_over(note) == "" and w.complaints == []


def test_speakers_are_named_where_they_start_and_with_one_click(window):
    w = window()
    one, two = w.store.new_note("lecture"), w.store.new_note("meeting")
    for i in range(3):
        w.store.add_part(one, i, i * 20.0, "x", "All of this was said by one and the same person.", who="s1")
    for i, (who, words) in enumerate((("s1", "Priya, could you send the budget by Thursday?"), ("s1", "And the plan for the new shop as well."), ("s2", "Yes, I will do that first thing in the morning."))):
        w.store.add_part(two, i, i * 20.0, words, words, who=who)
    w.store.suggest_names(two, {"s2": "Priya"})
    w.page(1).win.setProperty("recording", one)
    w.wait()
    assert w.find("All of this was said by one and the same person.") and not any("Speaker" in str(c.property("text")) for c in w.items())
    w.win.setProperty("recording", two)
    w.wait()
    shown = [c.property("text") for c in w.items() if c.metaObject().className().startswith("QQuickText") and c.property("text") in ("Speaker 1", "Speaker 2")]
    assert shown == ["Speaker 1", "Speaker 2"], "once where each starts, not with every paragraph"
    assert w.find("Is Speaker 2 Priya?")
    next(c for c in w.items() if c.property("text") == "Yes").click()
    w.wait()
    assert w.store.speakers(two) == {"s1": "Speaker 1", "s2": "Priya"} and w.find("Priya") and not w.find("Speaker 2") and not w.find("Is Speaker 2 Priya?")
    w.find("Speaker 1").click()
    w.wait()
    w.type("Ann")
    w.notes.dataChanged.emit()  # another piece of text arrives meanwhile
    w.type("a")
    w.press(Qt.Key.Key_Return)
    assert w.store.speakers(two) == {"s1": "Anna", "s2": "Priya"} and w.find("Anna") and not w.find("Anna and Priya")
    w.store.set_note(two, written="All about the budget.\n\n### Budget (0:00)\n\n- Speaker 2 sends it")
    w.notes.dataChanged.emit()
    w.wait()
    assert w.find("Anna and Priya") and any("Priya sends it" in str(c.property("text")) for c in w.items()) and not w.complaints


def test_the_last_dictation_again(window, tmp_path, monkeypatch):
    w, pasted = window(), []
    monkeypatch.setattr(w.engine.desktop.__class__, "focused", lambda s: {"class": "notes"}, raising=False)
    monkeypatch.setattr(w.engine, "_paste", lambda words, target, **_: pasted.append(words))
    w.store.add("the plywood is here", "The plywood is here.", "", 3, 500, True, True)
    w.engine._on_key("last", 0)
    assert pasted == ["The plywood is here."]

    sound = tmp_path / "failed.wav"
    sound.write_bytes(wav_bytes(bytes(32000)))
    failed = w.store.add_failed("", 1, "The server didn't answer", str(sound))
    monkeypatch.setattr(w.client, "transcribe", lambda pcm, *a, **k: "and the paint")
    monkeypatch.setattr(w.client, "clean", lambda raw, *a, **k: ("And the paint.", False))
    w.engine._on_key("last", 0)
    assert w.wait(lambda: len(pasted) == 2, 3) and pasted[1] == "And the paint."
    assert not sound.exists() and w.store.entry(failed)["text"] == "And the paint."

    sound.write_bytes(wav_bytes(bytes(32000)))  # it fails once more: say so, and lose nothing
    failed = w.store.add_failed("", 1, "The server didn't answer", str(sound))

    def no(pcm):
        raise ServerError("The server still doesn't answer")
    monkeypatch.setattr(w.client, "transcribe", no)
    w.engine._on_key("last", 0)
    assert w.wait(lambda: w.engine.notice == "The server still doesn't answer", 3) and len(pasted) == 2 and sound.exists()


def test_a_press_that_comes_twice_is_still_a_click():
    """KDE's XWayland can report every press two times. The second one then went to what lies behind the button, and took the click with it."""
    from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QUrl
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtQuick import QQuickView
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    v = QQuickView()
    v.engine().addImportPath(str(UI))
    v.setSource(QUrl.fromLocalFile(str(UI / "PillCard.qml")))
    card, acted = v.rootObject(), []
    assert card, [e.toString() for e in v.errors()]
    card.acted.connect(lambda: acted.append(1))
    for name, value in (("text", "Copied"), ("action", "Paste for me"), ("on", True)):
        card.setProperty(name, value)
    v.show()
    for _ in range(30):
        app.processEvents()
        time.sleep(0.01)
    button = next(c for c in card.childItems() if c.childItems() and any(t.property("text") == "Paste for me" for t in c.childItems()))
    at = button.mapToScene(QPointF(button.width() / 2, button.height() / 2))
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    for kind, held in ((QEvent.Type.MouseButtonPress, left), (QEvent.Type.MouseButtonPress, left), (QEvent.Type.MouseButtonRelease, none), (QEvent.Type.MouseButtonRelease, none)):
        QCoreApplication.sendEvent(v, QMouseEvent(kind, at, QPointF(v.mapToGlobal(QPoint(int(at.x()), int(at.y())))), left, held, Qt.KeyboardModifier.NoModifier))
    assert acted == [1]


def test_nothing_sticks_out_in_the_smallest_window(window):
    w = window()
    w.store.add("x", "The plywood is here.", "", 3, 500, True, True, "/home/sam/code/importer")
    w.store.add_word("Cloudflare", "cloud flare")
    w.store.add_snippet("my calendar link", "https://cal.example.com")
    w.hub.dataChanged.emit()
    w.win.setWidth(820)
    for n in w.places():
        for c in w.items():
            if c.metaObject().className().split("_")[0] in ("Btn", "Field", "Dropdown", "Segments", "Toggle"):
                right = c.mapToScene(QPointF(c.width(), 0)).x()
                assert right <= 820 - 12 - 40 + 1, f"{n}: {c.property('text') or c.property('label')!r} ends at {right:.0f}"


def test_nothing_long_pushes_a_page_out_of_the_window(window):
    """One line that doesn't wrap makes the whole page as wide as itself, with every button on it."""
    name, long = "Bartholomew-Maximilian von Hohenstein-Fitzgerald the Younger", "You exceeded your current quota, please check your plan and billing details. For more information on this error, read the docs: https://platform.openai.com/docs/guides/error-codes/api-errors."
    w = window()
    w.win.setWidth(820)
    w.win.setHeight(560)

    def fits(what):
        w.wait(seconds=0.2)
        page = next(c for c in w.items() if c.property("contentY") is not None and c.property("subtitle") is not None)
        column = page.property("contentItem").childItems()[0]
        for c in column.childItems():
            assert not c.isVisible() or c.x() + c.width() <= column.width() + 14, f"{what}: {c.metaObject().className()} is {c.width():.0f} wide, and there are {column.width():.0f}"  # rows light up a little beyond it
        for c in w.items(page):
            assert not c.property("text") or (c.property("contentWidth") or 0) <= c.width() + 1, f"{what}: {c.property('text')!r}"
        side = w.find("Ready") or w.find("Not ready")
        box = side.parentItem().parentItem().parentItem()
        assert box.mapToScene(QPointF(0, box.height())).y() <= w.win.height(), f"{what}: {box.height()}"
    w.store.add("x", "The plywood is here.", "", 3, 500, True, True, "/home/sam/code/importer")
    n = w.store.new_note("meeting")
    for at, who in enumerate(("call", "you")):
        w.store.add_part(n, at, 9.0 * at, "x", "It costs twelve dollars.", who=who)
    w.store.set_note(n, title="Pricing", written="Twelve.\n\n**Decided**\n\n- Twelve")
    w.store._set_speakers(n, maybe={"call": name})
    w.hub.dataChanged.emit()
    next(c for c in w.items() if c.objectName() == "search").setProperty("text", "What did we decide about the price?")
    assert any(str(c.property("text")).startswith("Press Enter to ask") for c in w.items())
    fits("a question")
    type(w.client).writer, had = property(lambda c: "builtin"), type(w.client).writer
    try:
        w.win.setProperty("recording", n)
        w.page("recordings")
        assert w.find("Write again") and w.find(f"Is Call {name}?") and w.find("Hide from agents")
        fits("a recording")
        w.hub.setPrivate(n, True)
        fits("a private one")
    finally:
        type(w.client).writer = had
    w.hub._set_status({"ok": False, "message": long, "llm": False, "clean": "", "permission": ""})
    w.devices._state = {**w.devices._state, "on": True, "devices": [{"id": "a", "name": f"{name}'s ThinkPad X1 Carbon in the office", "here": False, "seen": ""}]}
    w.devices.changed.emit()
    for place in ("models", "settings/devices"):
        w.page(place)
        fits(place)
    w.win.setMinimumHeight(400)
    w.win.setHeight(472)  # what is left on 1366 x 768 at 150 %
    fits("a low screen")
    assert w.complaints == []


def click(w, item, times=1):
    """With the mouse, in the middle of it."""
    from PySide6.QtTest import QTest
    assert 0 < item.mapToScene(QPointF(0, item.height())).y() <= w.win.height(), "it isn't in view"
    for _ in range(times):
        QTest.mouseClick(w.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint())
    w.wait()


def old_and_new(w):
    for days in (400, 40, 0):
        w.store.add("x", f"Said {days} days ago.", "", 3, 500, True, True)
        w.store.db.execute("UPDATE history SET ts=ts-? WHERE id=last_insert_rowid()", (days * 86400,))
    w.store.db.commit()
    w.hub.dataChanged.emit()


def labelled(w, name):
    return next(c for c in w.items() if c.property("label") == name)


def test_keeping_things_for_a_shorter_time_asks_first(window):
    w = window()
    old_and_new(w)
    w.page("settings/privacy")
    keep = labelled(w, "Keep for")
    keep.forceActiveFocus()
    w.press(Qt.Key.Key_Down)  # to scroll on, perhaps: this opens the list and chooses nothing
    assert keep.property("down") and w.config["keep_days"] == 0
    w.press(Qt.Key.Key_Down)
    w.press(Qt.Key.Key_Return)
    assert keep.property("displayText") == "1 day" and w.config["keep_days"] == 0 and len(w.store.history()) == 3
    assert w.find("Delete 2 dictations now?")
    w.hub.prune()  # as it does every hour
    assert not w.find("Delete").isEnabled()  # the rest of a double click on the list may land on it
    assert w.wait(lambda: w.find("Delete").isEnabled(), 2)
    w.wait()
    click(w, w.find("Cancel"))
    assert keep.property("displayText") == "Forever" and not w.find("Cancel")

    keep.picked.emit(90)
    w.wait(seconds=0.8)
    assert w.find("Delete 1 dictation now?")
    click(w, w.find("Delete"))
    assert w.config["keep_days"] == 90 and len(w.store.history()) == 2 and not w.find("Cancel")
    keep.picked.emit(365)  # longer: nothing can go, so there's nothing to ask
    w.wait()
    assert w.config["keep_days"] == 365 and not w.find("Cancel")
    keep.picked.emit(7)
    w.press(Qt.Key.Key_Escape)
    assert keep.property("displayText") == "1 year" and w.win.isVisible() and w.complaints == []


def test_a_closed_list_chooses_nothing_by_itself(window):
    w = window().page("settings/keys")
    key = labelled(w, "Dictation key")
    key.forceActiveFocus()
    before, w.config.data["keep_days"] = w.config["hotkey"], 30
    for pressed in (Qt.Key.Key_Up, Qt.Key.Key_End, Qt.Key.Key_S):
        w.press(pressed)
        assert key.property("down") and w.config["hotkey"] == before
        w.press(Qt.Key.Key_Escape)
        assert w.wait(lambda: not key.property("down"), 1) and w.win.isVisible()


def test_a_double_click_is_no_yes(window):
    w = window()
    old_and_new(w)
    w.page("settings/privacy")
    button = next(c for c in w.items() if c.property("what") == "Delete history")
    button.forceActiveFocus(Qt.FocusReason.TabFocusReason)  # which scrolls to it
    w.wait()
    click(w, button, 3)
    assert button.property("text") == "Really delete everything" and len(w.store.history()) == 3
    w.wait(seconds=0.7)
    click(w, button)
    assert len(w.store.history()) == 0 and button.property("text") == "Delete history" and w.complaints == []


def test_the_question_is_about_one_recording(window):
    w = window()
    for i in (1, 2):
        w.store.add_part(w.store.new_note(), 0, 0, "x", f"Notes {i}.")
    w.hub.dataChanged.emit()
    w.page(1)
    w.win.setProperty("recording", 1)
    w.wait(seconds=0.7)
    click(w, w.find("Delete"))
    assert w.find("Really delete")
    w.win.setProperty("recording", 2)
    w.wait(seconds=0.7)
    assert not w.find("Really delete")
    click(w, w.find("Delete"), 2)
    assert w.find("Really delete") and len(w.store.notes()) == 2


def test_a_double_click_on_a_bin_deletes_one(window):
    w = window()
    for i in range(3):
        w.store.add("x", f"Said {i}.", "", 3, 500, True, True)
    w.hub.dataChanged.emit()
    w.wait()
    click(w, next(c for c in w.items() if c.property("glyph") == "trash"), 1)
    click(w, next(c for c in w.items() if c.property("glyph") == "trash"), 1)
    assert len(w.hub._gone["history"]) == 1
    w.wait(seconds=0.5)
    click(w, next(c for c in w.items() if c.property("glyph") == "trash"), 1)
    assert len(w.hub._gone["history"]) == 2


def test_a_wrong_clock_deletes_nothing(window, monkeypatch):
    from sotto import app, store
    w, day, now = window(), 86400, [time.time()]
    for module in (app, store):
        monkeypatch.setattr(module, "time", type("Clock", (), {"time": staticmethod(lambda: now[0]), "monotonic": time.monotonic}))
    begun = now[0]
    w.store.add("x", "Said today.", "", 3, 500, True, True)
    w.hub.configure({"keep_days": 30})

    def after(days):
        now[0] = begun + days * day
        w.hub.prune()
        return len(w.store.history())
    assert after(1) == after(1.1) == 1
    assert after(27000) == after(27000.5) == 1  # the year 2100, at the start and for some hours
    assert after(1.2) == after(1.3) == 1        # put right
    assert after(-400) == after(1.5) == 1       # an empty battery, until the network says what time it is
    for d in range(3, 30, 5):
        assert after(d) == 1
    assert after(45) == 1 and after(46.1) == 0  # two weeks away: a day later than otherwise, but it does go


@pytest.mark.parametrize("how", ["Ctrl+1", "Ctrl+W", "Escape", "close", "list"])
def test_what_was_typed_is_kept_however_the_page_is_left(window, how):
    w = window(cleanup=True, llm_source="server", llm_url="http://old:1/v1", llm_model="qwen3.5:4b")

    def leave():
        if how == "Escape":
            w.press(Qt.Key.Key_Escape)
        elif how == "close":
            w.win.close()
        elif how == "list":
            click(w, next(c for c in w.items() if c.property("here") is not None and c.property("index") == 0))
        else:
            w.press(Qt.Key.Key_1 if how == "Ctrl+1" else Qt.Key.Key_W, Qt.KeyboardModifier.ControlModifier)
        w.wait()
        w.win.show()
        w.win.requestActivate()
        assert w.wait(w.win.isActive, 2)
    w.page("style")
    next(c for c in w.items() if str(c.property("placeholderText")).startswith("For example")).forceActiveFocus()
    w.type("use British spelling")
    leave()
    assert w.config["style_notes"] == {"chat": "use British spelling"}
    w.page("models")
    next(c for c in w.items() if c.property("label") == "Address" and c.property("text") == "http://old:1/v1").forceActiveFocus()
    w.press(Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    w.type("http://new:2/v1")
    leave()
    assert w.config["llm_url"] == "http://new:2/v1"
    note = w.store.new_note()
    w.store.add_part(note, 0, 0, "x", "Notes for the shed.")
    w.page(1).win.setProperty("recording", note)
    w.hub.dataChanged.emit()
    w.wait()
    next(c for c in w.items() if c.property("text") == "Notes for the shed" and c.property("readOnly") is not None).forceActiveFocus()
    w.type("My shed. ")
    if how != "Escape":  # which takes back what was typed there
        leave()
        assert "My shed." in w.store.note(note)["title"]


def test_escape_forgets_half_a_key(window):
    w = window(cleanup=True, llm_source="server", llm_url="http://old:1/v1", llm_key="whole").page("models")
    key = [c for c in w.items() if c.property("label") == "API key"][-1]  # the one for the clean-up
    key.forceActiveFocus()
    w.type("ha")
    w.press(Qt.Key.Key_Escape)
    assert key.property("text") == "" and w.win.isVisible()
    w.press(Qt.Key.Key_Escape)
    assert not w.win.isVisible() and w.config["llm_key"] == "whole"


def test_what_is_being_typed_stays_when_something_new_arrives(window):
    w = window()
    w.store.add("x", "The plywood is hear.", "", 3, 500, True, True)
    note = w.store.new_note()
    w.store.add_part(note, 0, 0, "x", "Notes for the shed.")
    w.hub.dataChanged.emit()
    w.wait()
    next(c for c in w.items() if c.property("showRaw") is not None).edit()
    words = w.win.activeFocusItem()
    w.type(" Tomorrow")
    w.store.add("x", "Something new.", "", 3, 500, True, True)
    w.hub.dataChanged.emit()
    w.wait()
    assert words.property("text") == "The plywood is hear. Tomorrow" and w.win.activeFocusItem() is words
    w.press(Qt.Key.Key_Return)
    assert [h["text"] for h in w.store.history()] == ["Something new.", "The plywood is hear. Tomorrow"]
    w.page(1).win.setProperty("recording", note)
    w.wait()
    title = next(c for c in w.items() if c.property("text") == "Notes for the shed" and c.property("readOnly") is not None)
    title.forceActiveFocus()
    w.type("My ")
    typed = title.property("text")
    w.notes.dataChanged.emit()
    w.wait()
    assert "My" in typed and title.property("text") == typed
    w.press(Qt.Key.Key_Escape)
    assert title.property("text") == "Notes for the shed" and w.store.note(note)["title"] == ""


def test_lists_show_what_is_chosen_after_their_choices_change(window):
    w = window(mic="usb").page("settings/microphone")
    mics = labelled(w, "Microphone")
    w.hub._set_mics([{"value": "", "label": "System default"}, {"value": "usb", "label": "Headset"}])
    w.wait()
    assert mics.property("displayText") == "Headset"
    w.hub._set_mics([{"value": "", "label": "System default"}, {"value": "hdmi", "label": "Monitor"}, {"value": "usb", "label": "Headset"}])
    w.wait()
    assert mics.property("displayText") == "Headset"
    away = labelled(w.page("settings/keys"), "Key for putting the pill away")
    w.hub.set("notes_key", "b")
    w.wait()
    assert away.property("displayText") == "H"


def test_the_history_comes_back_when_an_answers_source_is_deleted(window):
    w = window()
    old_and_new(w)
    w.hub.showMoment("history", 2, 0)
    w.wait()
    assert w.hub._rows.count == 1 and w.find("Show everything")
    w.hub.deleteEntry(2)
    w.hub.emptyBin()
    w.wait()
    assert w.hub._rows.count == 2 and not w.find("Show everything") and not w.find("Nothing here yet")


def test_a_late_answer_for_a_deleted_dictation_changes_no_other(window, tmp_path, monkeypatch):
    w, go = window(), __import__("threading").Event()
    sound = tmp_path / "failed.wav"
    sound.write_bytes(wav_bytes(bytes(32000)))
    monkeypatch.setattr(w.client, "transcribe", lambda pcm: go.wait(5) and "the old words")
    monkeypatch.setattr(w.client, "clean", lambda raw, *a, **k: ("The old words.", False))
    n = w.store.add_failed("", 1, "The server didn't answer", str(sound))
    w.hub.retryEntry(n)
    w.hub.deleteEntry(n)
    w.hub.emptyBin()
    assert w.store.add("something new", "Something new.", "", 1, 1, True, True) == n  # SQLite gives out the same number again
    go.set()
    assert w.wait(lambda: not w.hub._retrying, 3)
    assert w.store.entry(n)["text"] == "Something new."


def test_an_older_session_that_was_searched_for_is_copied(window):
    w = window()
    for i in range(45):
        w.store.add("x", f"Fix number {i} of the import.", "", 3, 500, True, True, f"/home/sam/code/p{i}")
        w.store.db.execute("UPDATE history SET ts=ts-? WHERE id=?", ((45 - i) * 7200, i + 1))
    w.store.db.commit()
    next(c for c in w.items() if c.property("bySession") is not None).setProperty("bySession", True)
    w.hub.search("number 2 of")
    w.wait()
    w.find("Copy for a new session").click()
    assert "Fix number 2 of the import." in w.qt.clipboard().text()
    w.hub.copySession(5.0)
    w.wait()
    assert w.find("That session isn't there any more")


def test_what_is_being_read_stays_in_its_place(window):
    w = window()
    for i in range(30):
        w.store.add("x", f"Entry {i}. " + "The hinge is on the bench. " * 9, "", 3, 500, True, True, "/home/sam/code/shed" if i % 2 else "/home/sam/code/importer")
    w.hub.dataChanged.emit()
    w.wait()
    page = next(c for c in w.items() if c.property("bySession") is not None)
    page.setProperty("contentY", 1200)
    w.wait()
    reading = next(c for c in w.items() if str(c.property("text")).startswith("Entry 1") and 100 < c.mapToScene(QPointF(0, 0)).y() < 600)
    before = reading.mapToScene(QPointF(0, 0)).y()
    for i in range(3):
        w.store.add("x", f"New {i}. " + "Two lines of it, or three. " * 12, "", 3, 500, True, True, "/home/sam/code/shed")
        w.hub.dataChanged.emit()
        w.wait()
    assert abs(reading.mapToScene(QPointF(0, 0)).y() - before) < 2
    page.setProperty("contentY", 0)
    w.wait(seconds=0.5)
    w.store.add("x", "The newest.", "", 3, 500, True, True, "/home/sam/code/importer")
    w.hub.dataChanged.emit()
    w.wait()
    assert page.property("contentY") == 0  # somebody at the top sees what comes in

    page.setProperty("bySession", True)
    w.wait()
    session = next(c for c in w.items() if c.property("shown") is not None and c.property("modelData")["name"] == "shed")
    session.click()
    w.store.add("x", "And one more.", "", 3, 500, True, True, "/home/sam/code/shed")
    w.hub.dataChanged.emit()
    w.wait()
    assert session.property("shown") and session.property("modelData")["count"] == 19 and w.find("And one more.") and w.complaints == []


def test_nothing_is_looked_up_for_a_closed_window(window, monkeypatch):
    w = window()
    for i in range(100):
        w.store.add("x", f"Entry {i}.", "", 3, 500, True, True)
    w.hub.dataChanged.emit()
    w.hub.moreHistory()
    assert w.hub._rows.count == 80
    w.win.close()
    w.wait()
    assert w.hub._rows.count == 40
    asked, changed = [], []
    for name in ("history", "sessions", "words", "snippets", "notes", "words_said", "has_sessions"):
        monkeypatch.setattr(w.store, name, lambda *a, _was=getattr(w.store, name), _name=name, **k: asked.append(_name) or _was(*a, **k))
    w.hub.dataChanged.connect(lambda: changed.append(1))
    w.store.add("x", "The newest.", "", 3, 500, True, True)
    w.hub.dataChanged.emit()
    w.wait()
    assert asked == [] and changed  # sync still hears of it
    w.win.show()
    w.wait()
    assert w.find("The newest.") and w.find("102 words said, not typed") is None and "history" in asked


def test_the_switch_for_cards_is_there_for_those_who_have_agents(window, tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace as Some

    from sotto import app, connect
    monkeypatch.setattr(connect, "FOLDER", tmp_path / "connect")
    w = window()

    def shown():
        for _ in w.places():
            if (row := w.find("Show what agents ask as a card")) and row.isVisible():
                return True
        return False
    assert not shown(), "nobody without an agent has to read about them"
    record = connect.Record()
    record.agents["claude"] = {"home": str(tmp_path), "files": {}, "folders": []}
    record.save()
    assert shown() and w.complaints == []
    answers = []
    w.hub.answered.connect(lambda key, answer: answers.append(json.loads(answer)))
    me = Some(hub=w.hub, store=w.store, notes=w.notes, engine=w.engine, cards=w.cards, _asking={}, _serial=itertools.count(1))

    def ask(**q):
        answers.clear()
        app.App._request(me, Some(disconnected=Some(connect=lambda do: None), write=lambda b: answers.append(json.loads(b)), flush=lambda: None), json.dumps(q))
        w.wait(lambda: answers, 1)
        return answers[:1]
    permission = dict(do="hook", event="permission", does="run", text="npm test", name="api", session="1", ask="1", pane="p")
    assert ask(**permission) == [{"card": True}] and w.cards._cards
    w.cards.later()
    w.hub.set("agent_cards", False)
    assert ask(**permission) == [{}] and not w.cards._cards, "it goes on at once, and shows its own prompt"
    assert "conversation" in ask(do="ask_by_voice", question="Which one?")[0]["error"] and not w.cards._cards


def test_long_names_fit(window, monkeypatch):
    from PySide6.QtCore import QObject, QUrl

    from sotto import cards
    monkeypatch.setattr(cards.route, "agents", lambda: [])
    w = window()

    def ask(name, does):
        w.cards.news({"event": "permission", "does": does, "text": "npm publish", "name": name, "session": name, "ask": name, "pane": name}, lambda got: None)
    w.qml.load(QUrl.fromLocalFile(str(UI / "Cards.qml")))
    card = w.qml.rootObjects()[-1]
    ask("librewispr-app", "mcp__github__create_issue")
    ask("a-project-with-quite-a-long-name-of-its-own", "run")
    ask("docs", "run")
    assert w.wait(lambda: card.property("up") and card.isVisible(), 3), (w.cards.view, w.deck.top)
    w.wait()
    who, verb, after = (card.findChild(QObject, name) for name in ("who", "verb", "next"))
    left = [c.mapToScene(QPointF(0, 0)).x() for c in (who, verb, after)]
    right = [c.mapToScene(QPointF(c.width(), 0)).x() for c in (who, verb, after)]
    assert who.property("text") == "librewispr-app" and who.width() >= who.implicitWidth() and "mcp__github__create_issue" in verb.property("text") and not verb.property("truncated")
    assert 0 < left[0] < right[0] <= left[1] < right[1] <= left[2] < right[2] <= card.width()

    w.hub.toast.emit("Learned " + ", ".join(f"Halloranov{i}" for i in range(40)))
    w.wait(seconds=0.3)
    toast = next(c for c in w.items() if str(c.property("message") or "").startswith("Learned"))
    assert toast.mapToScene(QPointF(0, 0)).x() > 230 and toast.mapToScene(QPointF(toast.width(), 0)).x() < 1080 and toast.height() > 40

    for _ in range(2):
        w.cards.later()
        w.wait()
    assert "librewispr-app and a-project-with" in w.cards.aside
    w.qml.load(QUrl.fromLocalFile(str(UI / "Pill.qml")))
    pill = w.qml.rootObjects()[-1]
    pill.setProperty("near", True)
    w.wait()
    hot = pill.property("hot")
    assert hot.x() >= 0 and hot.x() + hot.width() <= pill.width()


def test_a_damaged_database_that_was_kept_goes_with_the_history(window, tmp_path, monkeypatch):
    from sotto import app, memory
    monkeypatch.setattr(app, "DATA_DIR", tmp_path)
    w, aside = window(), tmp_path / "sotto.damaged-20260101-120000.db"
    monkeypatch.setattr(memory, "wiped", False)  # somebody was reading the last time something was deleted
    aside.write_bytes(b"The spare key is with Mrs. Halloran")
    w.hub.prune()
    assert aside.exists() and memory.wiped
    w.hub.configure({"keep_days": 30})
    assert aside.exists()
    __import__("os").utime(aside, (1, 1))
    w.hub.prune()
    assert not aside.exists()
    aside.write_bytes(b"The spare key is with Mrs. Halloran")
    w.hub.clearHistory()
    assert not aside.exists() and w.complaints == []


def named(w, name):
    return next(c for c in w.items() if c.objectName() == name)


def recorded(store, *said, title="", written="", private=False):
    note = store.new_note()
    for n, words in enumerate(said):
        store.add_part(note, n, n * 10.0, words, words)
    store.set_note(note, **{k: v for k, v in {"title": title, "written": written, "private": int(private)}.items() if v}) if title or written or private else None
    return note


def test_words_from_recordings_are_found_on_home(window):
    w = window()
    w.store.add("The budget is fine.", "The budget is fine.", "gedit", 2, 100, True, True)
    one = recorded(w.store, "Welcome everybody.", "Now the budget for next year.", "The budget again.", title="Board meeting")
    recorded(w.store, "Our secret budget.", title="Alone", private=True)
    recorded(w.store, "Something else.", title="Other")
    w.hub.dataChanged.emit()
    w.wait()
    box = named(w, "search")
    box.setProperty("text", "budget")
    w.hub.search("budget")
    w.wait()
    assert w.find("In recordings: 2") and w.find("The budget is fine.") and not w.find("Board meeting"), "one line, until somebody wants to see them"
    named(w, "recorded").setProperty("shown", True)
    w.wait()
    assert w.find("Board meeting") and [c for c in w.items() if "2 times" in str(c.property("text"))] and [c for c in w.items() if str(c.property("text")).endswith(", hidden from agents")]
    opened = []
    w.hub.openMoment.connect(lambda *a: opened.append(a))
    hit = next(h for h in w.hub.inRecordings if h["note"] == one)
    w.hub.showMoment(hit["source"], hit["note"], hit["n"])
    assert opened == [("parts", one, 1)], "at the place where it was said first"
    assert w.complaints == []


def test_you_havent_said_only_when_that_is_true(window):
    w = window()
    recorded(w.store, "Only the zebra crossing here.", title="Traffic")
    w.hub.dataChanged.emit()
    box = named(w, "search")
    for words, there in (("zebra", True), ("giraffe", False)):
        box.setProperty("text", words)
        w.hub.search(words)
        w.wait()
        assert bool(w.find(f"You haven't said '{words}' yet.")) is not there and bool(w.find("Traffic")) is there, "with nothing else to show, they are there at once"
    w.hub.search("")
    w.wait()
    assert w.hub.recordingsFound == 0 and w.complaints == []


def test_what_is_found_in_recordings(window):
    store = window().store
    long = "word " * 60 + "here is the needle in it " + "word " * 60
    a = recorded(store, long, title="Long")
    b = recorded(store, "Nothing.", title="Notes", written="# Notes\n\n## First\n\nHay.\n\n## Second\n\nA NEEDLE at last.\n")
    many, hits = store.in_recordings("needle")
    assert many == 2 and {h["note"]: h["source"] for h in hits} == {a: "parts", b: "notes"}
    text = next(h["text"] for h in hits if h["note"] == a)
    assert "the needle in" in text and text.startswith("… ") and text.endswith(" …") and len(text) < 170
    assert store.in_recordings("100%") == (0, []) and store.in_recordings("needles") == (0, [])
    assert store.in_recordings("needle", limit=1)[0] == 2


def test_servers_on_this_computer_are_found_and_shown(window, monkeypatch):
    """For an hour, the search in recordings had taken the name of the signal that brings them."""
    from sotto import providers
    monkeypatch.setattr(providers, "find_local", lambda: {"http://127.0.0.1:11434/v1": ["a-model"]})
    w = window()
    w.hub.search("something")
    w.hub._run(lambda: w.hub._found.emit(providers.find_local()))
    assert w.wait(lambda: w.hub._local == {"http://127.0.0.1:11434/v1": ["a-model"]}, 2)


def test_nothing_hides_a_signal(window):
    """An attribute of the same name takes its place, and whoever sends it fails in a thread, where nobody sees that."""
    from PySide6.QtCore import QObject, SignalInstance
    w = window()
    for thing in [w.hub, w.engine, *(v for o in (w.hub, w.engine) for v in vars(o).values() if isinstance(v, QObject))]:
        for name in dir(type(thing)):
            if type(getattr(type(thing), name, None)).__name__ == "Signal":
                assert isinstance(getattr(thing, name), SignalInstance), f"{type(thing).__name__}.{name}"


def test_home_asks_one_thing_at_a_time(window):
    """Somebody could open it to four cards at once, and to none of their own words."""
    from sotto.habits import Habit
    w = window(updates="yes", updates_seen={"at": time.time(), "version": "v99.0", "news": [], "files": []}, overnight=True, setup_seen=False)
    w.store.add_night([Habit(f"pull request {n}", f"PR{n}", ("work",), 7) for n in "abcdef"], [], [], 21, 34, 12, 0)
    w.devices._state = {**w.devices._state, "on": True, "warnings": ["Another device was let in"]}
    w.hub._set_status({"ok": True, "llm": True, "message": "", "clean": "", "permission": "Let LibreWispr type into your other apps."})
    w.devices.changed.emit()
    w.hub.dataChanged.emit()
    w.page(0)
    titles = ["Let LibreWispr type into your other apps.", "Something changed in who can open your synced things", "Update available", "LibreWispr learned 6 things from your corrections", "There is more to set up, if you like"]

    def next_card(done):
        done()
        w.wait()
        return [titles.index(t) for t in titles if w.find(t)]
    assert next_card(lambda: None) == [0, 2], "what doesn't work comes first, and an update that may repair it is never hidden by it"
    assert next_card(lambda: w.hub._set_permission("")) == [1, 2]
    assert next_card(lambda: (setattr(w.devices, "_state", {**w.devices._state, "warnings": []}), w.devices.changed.emit())) == [2]
    assert next_card(lambda: w.find("Not now").click()) == [3]

    def learned():
        w.wait()
        return len([c for c in w.items() if str(c.property("text")).startswith("PR")])
    assert learned() == 0 and w.find("Undo all") and not any("21 dictations" in str(c.property("text")) for c in w.items()), "one line, and the rest for whoever wants to see it"
    w.find("Show").click()
    assert learned() == 5 and any("21 dictations" in str(c.property("text")) for c in w.items())
    w.find("<a href='all'>Show all 6</a>").followed.emit()
    assert learned() == 6
    assert next_card(lambda: w.find("Good").click()) == [4]
    assert next_card(lambda: w.find("No").click()) == [] and w.complaints == []


def test_home_shows_who_was_let_in_until_it_is_confirmed(window):
    """A warning about who can open the user's things. In the settings alone, nobody would see it for months."""
    w = window()
    w.devices._state = {**w.devices._state, "on": True, "warnings": ["Another device was let in"], "notices": ["Another device was let in", "Something small"]}
    w.devices.changed.emit()
    w.page(0)
    assert w.find("Another device was let in") and not w.find("Something small") and not w.complaints
    w.devices._state = {**w.devices._state, "warnings": []}
    w.devices.changed.emit()
    w.wait()
    assert not w.find("Another device was let in")


def test_a_button_of_the_mouse_is_chosen_in_settings(window, monkeypatch):
    """Only one that nobody needs all the time, and not at all where the app in front would get it too."""
    from sotto import app, desktop
    assert set(desktop.BUTTONS) in ({"back", "forward", "middle"}, set())
    monkeypatch.setattr(app, "BUTTONS", {"back": 8, "forward": 9, "middle": 2})
    w, told = window(), []
    monkeypatch.setattr(w.engine.keys, "set_mouse", told.append, raising=False)
    w.page("settings/keys")
    title = w.find("Mouse button")
    box = next(i for i in w.items() if i.property("label") == "Mouse button" and i.property("value") is not None)
    assert title and [m["label"] for m in box.property("model")] == ["None", "Back", "Forward", "Middle"]
    box.picked.emit("back")
    assert w.config["mouse"] == "back" and told == ["back"]


def test_no_button_is_offered_where_the_app_in_front_would_get_it_too(window, monkeypatch):
    from sotto import app
    monkeypatch.setattr(app, "BUTTONS", {})
    w = window().page("settings/keys")
    assert w.find("Dictation key") and not w.find("Mouse button")


@pytest.fixture
def voice():
    """The lines in the pill by themselves. The test turns the clock."""
    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlComponent
    from PySide6.QtWidgets import QApplication

    from sotto.app import interface
    app, q = QApplication.instance() or QApplication([]), interface()
    theme, made = q.singletonInstance("Sotto", "Theme"), []

    def make(still=False):
        theme.setProperty("still", still)
        c = QQmlComponent(q)
        c.setData(f"import QtQuick; import Sotto; Item {{ width: 77; height: 30; Voice {{ x: 8; y: 5; on: false; live: false }} }}".encode(), QUrl("file:///voice.qml"))
        root = c.create()
        assert root, c.errorString()
        made.append((c, root))
        it = root.childItems()[0]

        def go(ms=0, **now):
            for name, value in now.items():
                it.setProperty(name, value)
            for _ in range(ms // 10):
                it.step(10)
            app.processEvents()
            return [(c.x(), c.y(), c.width(), c.height(), c.opacity()) for c in it.childItems() if c.property("radius") is not None and c.opacity() > 0.02]
        return it, go
    yield make
    theme.setProperty("still", False)


def test_the_voice_in_the_pill(voice):
    it, go = voice()
    quiet, whisper, loud = [0.0] * 7, [0.1, 0.15, 0.2, 0.2, 0.3, 0.3, 0.2], [0.8, 1.0, 0.7, 0.5, 0.4, 0.3, 0.2]
    high = lambda lines: max(h for _, _, _, h, _ in lines)  # noqa: E731
    assert not go() and not it.property("moving"), "at rest there is nothing, and nothing moves"
    lines = go(on=True)
    assert len(lines) >= 13 and max(a for *_, a in lines) < 0.5, "it's there at once, and dim, because the microphone isn't on yet"
    assert go(600) and not it.property("moving"), "nothing moves for a microphone that takes its time"
    assert min(a for *_, a in go(400, live=True, bands=quiet)) > 0.98
    seen = [go(100) for _ in range(20)]
    pause, moved = [high(lines) for lines in seen], [max(max(v) - min(v) for v in zip(*line)) for line in zip(*seen)]
    assert 0.3 < max(moved) < 4 and it.property("quiet"), "a pause is alive, but calm, and is drawn less often"
    assert high(go(60, bands=whisper)) > max(pause) + 0.4 and not it.property("quiet")
    whispered, shouted = high(go(400)), high(go(400, bands=[1.0] * 7))
    assert max(pause) + 1.2 < whispered < high(go(400, bands=loud)) - 3 and shouted > 12
    for bands in (loud, [1.0] * 7, quiet, [0, 0, 0, 0, 0, 0, 1.0]):
        for x, y, w, h, _ in go(150, bands=bands) + go(150):
            assert -0.5 <= x and x + w <= 61.5 and y > -1 and y + h < 21.5, "it stays in the pill"
    for wide in range(24, 70):
        lines = go(20, wide=wide)
        assert lines[0][0] >= -0.5 and lines[-1][0] + lines[-1][2] <= wide + 0.5 and len(lines) % 2, "and in its place there, however wide that is"
    before = go(300, wide=61, bands=loud)
    lines = go(700, on=True, thinking=True)
    assert it.property("gold") > 0.98 and max(x for x, *_ in lines) - min(x for x, *_ in lines) < 0.8 * (before[-1][0] - before[0][0]), "tidying up, they gather"
    assert len(lines) == 5
    go(20, on=False, thinking=False, live=False)
    assert it.property("gold") > 0.98, "and go back into the pill as they are"
    assert not go(400) and not it.property("shown") and not it.property("moving"), "and then there is nothing again"
    go(400, on=True, live=True, bands=loud)
    assert high(go(60, on=False, live=False)) < 8 and it.property("gold") == 0 and not go(300) and not it.property("moving"), "cancelled, they fall down"


def test_the_pill_opens_at_once_and_closes_calmly(window):
    """How long both take is worked out from how far they are at each moment, so that it doesn't matter how busy this computer is. A slow one sees only two or three moments of each movement, and not
    exactly when they were, so the middle of several counts, and as many movements are looked at as that takes."""
    from PySide6.QtCore import QUrl
    w = window()
    w.qml.load(QUrl.fromLocalFile(str(UI / "Pill.qml")))
    pill = w.qml.rootObjects()[-1]
    pill.show()
    shape = next(c for c in pill.contentItem().childItems() if c.property("goalWidth") is not None)
    w.wait(seconds=0.4)
    took, end = {(state, side): [] for state in ("recording", "idle") for side in ("width", "height")}, time.perf_counter() + 30
    while min(map(len, took.values())) < 3 and time.perf_counter() < end:
        for state in ("recording", "idle"):
            begin, moments = (shape.width(), shape.height()), []
            w.engine._set(state)
            goal, since = (shape.property("goalWidth"), shape.property("goalHeight")), time.perf_counter()
            while time.perf_counter() - since < 3 and (shape.width(), shape.height()) != goal:
                w.qt.processEvents()
                moments.append((time.perf_counter(), shape.width(), shape.height()))
                time.sleep(0.004)
            for i, side in enumerate(("width", "height")):
                way_there = [(t, 1 - (1 - (m[i] - begin[i]) / (goal[i] - begin[i])) ** (1 / 3)) for t, *m in moments]  # an OutCubic, straightened
                some = [(t, x) for t, x in way_there if 0.02 < x < 0.9]
                if len(some) > 1 and some[-1][1] - some[0][1] > 0.2:
                    took[state, side].append((some[-1][0] - some[0][0]) / (some[-1][1] - some[0][1]) * 1000)
    for (state, side), each in took.items():
        least, most = (80, 145) if state == "recording" else (145, 300)
        assert len(each) >= 3 and least < statistics.median(each) < most, (state, side, [round(ms) for ms in each])


def test_for_somebody_who_wants_less_movement_the_voice_in_the_pill_stands_still(voice):
    it, go = voice(still=True)
    first = go(on=True)
    assert len(first) >= 15 and max(a for *_, a in first) < 0.5 and not it.property("moving")
    heard, nothing = go(live=True, bands=[0.9] * 7), go(live=True, bands=[0.0] * 7)
    assert nothing[0][4] == 1, "not between two words"
    end = time.monotonic() + 5
    while nothing[0][4] == 1 and time.monotonic() < end:  # nobody says anything more: the engine only tells what has changed
        nothing = go()
    assert [line[:4] for line in first] == [line[:4] for line in heard] == [line[:4] for line in nothing], "the lines stay where they are"
    assert heard[0][4] == 1 and 0.5 < nothing[0][4] < 0.7, "how bright they are says whether a voice is heard"
    fades = next(t for t in it.findChildren(QObject) if t.property("interval") == 100)
    end = time.monotonic() + 5
    while fades.property("running") and time.monotonic() < end:
        go()
    assert not fades.property("running"), "in a long pause nothing has to be done"
    assert go(bands=[0.9] * 7)[0][4] == 1, "and the next word is seen at once"
    go(thinking=True, live=False)
    assert it.property("gold") == 1 and not it.property("moving")
    assert not go(on=False, thinking=False) and not fades.property("running"), "nor at rest, although the last sound was a loud one"
    assert 0.5 < go(on=True, live=True)[0][4] < 0.7, "the next dictation doesn't begin with that"
