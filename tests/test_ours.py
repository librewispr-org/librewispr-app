"""Dictating into the boxes of LibreWispr's own window: the same on every system, without a key and without the clipboard."""
import os
import time

import pytest
from PySide6.QtCore import Qt
from test_paste import desk  # noqa: F401
from test_paste_turns import ready
from test_rewrite import marked  # noqa: F401

from sotto import engine, ours

HERE = [{"class": "librewispr", "title": "LibreWispr", "terminal": False, "window": 7, "pid": os.getpid()}, {"class": "", "title": "", "terminal": False}]  # as on X11, Windows and a Mac, and on Wayland, which says nothing


def at_home(w, front):
    w.desk.front = front
    w.desk.paste = w.desk.copy = w.desk.undo = lambda *_: pytest.fail("no key is pressed")
    w.board.setMimeData(engine.plain("OLD"))
    return w


@pytest.fixture(params=HERE, ids=["known", "wayland"])
def w(desk, request):  # noqa: F811
    return at_home(desk, request.param)


def boxes(w):
    return [c for c in w.items() if c.property("placeholderText") and not c.property("readOnly")]


def draft(w, words=""):
    w.hub.startDraft(words)
    w.wait()
    return next(c for c in boxes(w) if c.property("lineCount") is not None)


def say(w, words, **more):
    s = ready(w, words, **more)
    w.wait(lambda: not w.engine.working, 1)
    return s


def test_the_words_go_into_the_box_with_the_cursor(w):
    box = draft(w)
    say(w, "Two sheets of plywood.")
    say(w, "And a hinge.")
    assert box.property("text") == "Two sheets of plywood. And a hinge." and w.engine.state == "idle"
    assert w.board.text() == "OLD" and not w.engine.holding, "what somebody had copied was never touched"
    w.press(Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert box.property("text") == "Two sheets of plywood.", "one step back for one dictation"
    assert w.wait(lambda: w.store.notes()[0]["written"] == "Two sheets of plywood.", 2)


@pytest.mark.parametrize("page", ["dictionary", "snippets", "style", "home"])
def test_in_every_box(w, page):
    w.store.add("Hello there.", "Hello there.", "Slack", 3, 500, True, True)
    w.hub.looking(True, False)
    if page == "style":  # the box is only there with a model that does what is written in it
        w.config.data.update(cleanup=True, llm_source="server", llm_url="http://old:1/v1", llm_model="qwen3.5:4b")
        w.hub.configChanged.emit()
    w.page(page)
    found = boxes(w)
    assert found
    for box in found:
        box.forceActiveFocus()
        say(w, "Kowalski")
        assert "Kowalski" in box.property("text"), box.property("placeholderText")
    if page == "home":
        assert w.hub._query == "Kowalski", "the search has searched"
    assert w.board.text() == "OLD" and not w.engine.notice and w.complaints == []


def test_they_fit_into_what_is_there(w):
    box = draft(w, "\U0001f680 We meet at the office on Friday.")
    box.setProperty("cursorPosition", 13)
    say(w, "In the old part of the.")
    assert box.property("text") == "\U0001f680 We meet at in the old part of the the office on Friday.", "no capital and no full stop in the middle of a sentence, and an emoji counts as two"
    box.select(3, 5)
    say(w, "They")
    assert box.property("text").startswith("\U0001f680 They meet"), "in the place of what is marked"
    w.config.data["fit"] = False
    box.setProperty("cursorPosition", box.property("length"))
    w.engine._moved(False)
    say(w, "See you there.")
    assert box.property("text").endswith("on Friday. See you there."), "a space is always needed"


def test_the_cursor_counts_and_not_the_clock(w, monkeypatch):
    """On Windows, the clock can stand still for 16 ms. What was marked since the last words then wasn't seen, and a second space was typed."""
    box, now = draft(w), time.monotonic()
    monkeypatch.setattr(engine.time, "monotonic", lambda: now)
    for words in ("We meet on", "Friday"):
        s = w.engine._new_session(w.desk.front)
        s.ready = now
        w.engine._deliver(s, {"raw": words, "text": words, "polished": False})
    box.select(0, 2)
    w.engine._deliver(s, {"raw": "they", "text": "They", "polished": False})
    monkeypatch.undo()
    assert box.property("text") == "They meet on Friday"


def test_with_no_cursor_in_any_box_it_says_so_at_once(w):
    w.page("models")
    w.win.contentItem().forceActiveFocus()
    begun = time.monotonic()
    ready(w, "A thought.")
    assert w.wait(lambda: w.engine.notice == engine.LEFT, 1) and time.monotonic() - begun < 0.5 and w.engine.action == "Start a draft"
    assert w.board.text() == "A thought."


def test_enter_and_a_box_with_one_line(w):
    box = draft(w)
    say(w, "One", enter=True)
    say(w, "Two")
    assert box.property("text") == "One\nTwo"
    w.page("dictionary")
    line = next(c for c in boxes(w) if c.property("lineCount") is None)
    line.forceActiveFocus()
    say(w, "Kira\nNguyen")
    assert line.property("text") == "Kira Nguyen"


def test_another_program_in_front_gets_them_even_if_our_window_thinks_it_has_the_keyboard(desk):  # noqa: F811
    box = draft(desk)
    desk.desk.front = {**desk.desk.front, "pid": os.getppid()}
    assert desk.say("For the other one.") == "For the other one." and box.property("text") == ""
    desk.desk.front = {**desk.desk.front, "class": "gedit", "pid": 0}
    assert desk.say("And this.").strip() == "And this." and box.property("text") == ""


def test_nothing_of_a_password_is_read(w):
    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlComponent
    c = QQmlComponent(w.qml)
    c.setData(b'import QtQuick\nTextInput { text: "hunter2"; echoMode: TextInput.Password; focus: true }', QUrl())
    secret = c.create()
    secret.setParentItem(w.win.contentItem())
    secret.forceActiveFocus()
    secret.selectAll()
    assert ours.box(w.desk.front) == secret and ours.around(secret) == ("", "", "")
    read = []
    w.engine._look_at_marked(read.append)
    assert read == [""]
    secret.setParentItem(None)
    secret.deleteLater()


# --- changing what stands there ---------------------------------------------------------------------------------

def test_an_instruction_changes_what_is_marked(w):
    box = draft(w, "Keep this. Change that.")
    box.select(11, 23)
    s = w.engine._new_session(w.desk.front, True)
    w.engine._read_selection(s)
    assert s.selected.is_set() and s.selection == "Change that."
    w.engine.pending.append(s)
    w.engine._on_done(s, {"raw": "shorter", "text": "Changed.", "polished": True, "edit": True, "before": s.selection})
    w.wait(lambda: "Changed." in box.property("text"), 2)
    assert box.property("text") == "Keep this. Changed." and w.board.text() == "OLD"


@pytest.fixture(params=HERE, ids=["known", "wayland"])
def rewriting(marked, request):  # noqa: F811
    w = at_home(marked, request.param)
    w.box = draft(w, "Hi. I think that we should go now.")
    return w


def test_rewriting_taking_it_back_and_another_version(rewriting):
    w = rewriting
    w.box.select(4, 34)
    w.answers[:] = ["Let's go.", "Off we go."]
    w.rewrites.command("")
    assert w.wait(lambda: w.box.property("text") == "Hi. Let's go.", 3) and w.asked == [("tidy", "I think that we should go now.", [])]
    assert w.wait(lambda: w.rewrites.card, 1) and w.rewrites.view["undo"] == "Undo"
    w.rewrites.again()
    assert w.wait(lambda: w.box.property("text") == "Hi. Off we go.", 3) and w.asked[1] == ("tidy", "I think that we should go now.", ["Let's go."])
    assert w.wait(lambda: w.rewrites.card and w.rewrites.view["undo"] == "Undo", 1)
    w.rewrites.undo()
    assert w.wait(lambda: w.box.property("text") == "Hi. I think that we should go now.", 1), w.box.property("text")
    assert w.board.text() == "OLD"


def test_rewriting_the_last_dictation_there(rewriting):
    w = rewriting
    say(w, "It is getting quite late.")
    w.answers[:] = ["It's late."]
    w.rewrites.command("")
    assert w.wait(lambda: w.box.property("text") == "Hi. I think that we should go now. It's late.", 3), "nothing is marked, so it's about what was typed last"
    assert w.wait(lambda: w.rewrites.card, 1)
    w.rewrites.undo()
    assert w.wait(lambda: w.box.property("text").endswith("go now. It is getting quite late."), 1)
