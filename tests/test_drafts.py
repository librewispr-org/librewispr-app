"""A text without a recording: written and dictated in the window, kept with the recordings."""
import pytest
from PySide6.QtCore import Qt
from test_paste import desk  # noqa: F401
from test_paste_turns import ready
from syncing import settle
from test_sync import server, three  # noqa: F401

from sotto import app, engine, memory, tally


@pytest.fixture
def w(window):
    w = window()
    w.hub.startDraft()
    w.wait()
    w.id = w.store.notes()[0]["id"]
    w.area = area(w)
    return w


def area(w):
    return next(c for c in w.items() if c.property("placeholderText") and c.property("lineCount") is not None)


def click(w, text):
    next(c for c in w.items() if c.property("text") == text and hasattr(c, "click")).click()
    w.wait()


def test_a_draft_is_saved_while_it_is_written(w):
    assert w.on_page() == "recordings" and w.area.hasActiveFocus() and w.find("Draft")
    w.type("two sheets of plywood")
    assert w.wait(lambda: w.store.note(w.id)["written"] == "two sheets of plywood", 2)
    w.type(" and a hinge")
    w.page("home")
    w.wait()
    assert w.store.note(w.id)["written"] == "two sheets of plywood and a hinge", "also right after the last letter"
    w.page("recordings")
    assert area(w).property("text") == "two sheets of plywood and a hinge" and w.complaints == []


def test_an_empty_one_leaves_nothing_behind(w):
    click(w, "All recordings")
    assert w.store.notes() == [] and w.hub.recordings == []
    w.hub.startDraft()
    w.wait()
    w.type("x")
    w.page("home")
    assert len(w.store.notes()) == 1


def test_it_stands_among_the_recordings_and_can_be_deleted_and_got_back(w):
    w.type("Plywood for the shed. Two sheets.")
    click(w, "All recordings")
    row = w.hub.recordings[0]
    assert (row["name"], row["length"], row["preview"]) == ("Plywood for the shed", "Draft", "Two sheets.")
    assert w.find("Plywood for the shed") and not w.find("Private")
    w.win.setProperty("recording", w.id)
    w.wait()
    assert not w.find("No speech was found in this recording.") and not w.find("Write notes") and not w.find("Really delete")
    click(w, "Delete")
    assert w.hub.recordings == [] and w.find("Deleted")
    w.hub.undoDelete()
    assert len(w.hub.recordings) == 1
    w.hub.deleteDraft(w.id)
    w.hub.emptyBin()
    assert w.store.notes() == [] and w.complaints == []


def test_it_can_be_called_something(w):
    w.type("Two sheets.")
    title = w.find("Draft")
    title.forceActiveFocus()
    title.setProperty("text", "The shed")
    w.area.forceActiveFocus()
    w.wait()
    assert w.store.note(w.id)["title"] == "The shed" and w.find("The shed")


def test_copying_with_and_without_formatting(w):
    w.area.setProperty("text", "**Agenda**\n1. Money\n2. [Lunch](https://example.com)")
    w.wait()
    click(w, "Copy")
    there = w.qt.clipboard().mimeData()
    assert there.text() == "Agenda\n1. Money\n2. Lunch (https://example.com)" and "<b>Agenda</b>" in there.html() and "<li>Money</li>" in there.html()
    click(w, "Copy without formatting")
    assert w.qt.clipboard().text() == "Agenda\n1. Money\n2. Lunch (https://example.com)" and not w.qt.clipboard().mimeData().hasHtml()
    w.area.setProperty("text", "Only words")
    w.wait()
    assert not w.find("Copy without formatting")


def test_agents_never_get_one_and_it_is_not_sent_anywhere(w, tmp_path):
    from sotto.config import Config
    from sotto.items import Items
    from sotto.kept import Styles
    w.type("Sam's secret plan")
    w.page("home")
    note = w.store.note(w.id)
    assert note["private"] == 1 and w.notes.hand_over(w.id) == ""
    items = Items(tmp_path / "sotto.db", Styles(Config(tmp_path / "other.json")))
    assert items.kept.read("note", str(w.id)) is None, "without a word that was recorded, sync has nothing to send"
    items.db.close()


def test_the_search_finds_it(w):
    w.type("Ask Halloran about the spare key")
    w.page("home")
    n, found = w.store.in_recordings("halloran")
    assert n == 1 and found[0]["title"].startswith("Ask Halloran") and "spare key" in found[0]["text"]
    w.hub.showMoment(found[0]["source"], found[0]["note"], found[0]["n"])
    w.wait()
    assert area(w).property("text") == "Ask Halloran about the spare key" and w.complaints == []


def test_only_what_was_dictated_into_it_counts_as_said(w, tmp_path):
    """Typed or pasted words aren't said, and those that were are in the history already: an answer would lean on them twice."""
    w.store.add("ask halloran about the hinge", "Ask Halloran about the hinge.", "librewispr", 3.0, 500, True, True)
    w.type("Ask Halloran about the hinge. Ask Pemberton about the plywood.")
    w.page("home")
    assert "Pemberton" in w.store.note(w.id)["written"]
    m = memory.Memory(tmp_path / "sotto.db")
    m.refresh()
    assert [r[0] for r in m.db.execute("SELECT source FROM moments")] == ["history"] and not m.db.execute("SELECT 1 FROM said WHERE said MATCH 'pemberton'").fetchone()
    m.close() if hasattr(m, "close") else m.db.close()
    numbers = tally.work_out(str(tmp_path / "sotto.db"))
    assert (numbers["dictations"], numbers["words"], numbers["places"]) == (1, 5, [{"name": "LibreWispr", "words": 5}])


def test_it_is_as_old_as_its_last_change(w):
    w.store.set_note(w.id, started=1000.0, written="old")
    w.store.db.execute("INSERT INTO notes(started, kind, written) VALUES(2000, 'draft', 'older than 30 days, and nobody has touched it')")
    w.hub.saveDraft(w.id, "new words")
    assert [n["written"] for n in w.store.notes()] == ["new words", "older than 30 days, and nobody has touched it"]
    w.store.prune(30)
    assert [n["written"] for n in w.store.notes()] == ["new words"]


def test_words_without_a_text_box_become_one(desk):  # noqa: F811
    w, e = desk, desk.engine
    w.win.hide()
    w.wait()
    w.desk.focused = lambda: None
    ready(w, "Two sheets of plywood.")
    assert w.wait(lambda: e.notice == engine.LEFT, 2) and e.action == "Start a draft"
    e.act()
    w.wait()
    assert [n["written"] for n in w.store.notes()] == ["Two sheets of plywood."]
    w.win.show()
    w.wait()
    assert area(w).property("text") == "Two sheets of plywood." and area(w).property("cursorPosition") == 22
    ready(w, "And a hinge.")
    assert w.wait(lambda: e.notice == engine.LEFT, 2) and e.action == "Add to your draft"
    e.act()
    w.wait()
    assert area(w).property("text") == "Two sheets of plywood. And a hinge." and len(w.store.notes()) == 1
    w.page("home")
    ready(w, "Something else.")
    assert w.wait(lambda: e.notice == engine.LEFT, 2) and e.action == "Start a draft"


def test_what_is_dictated_into_it_goes_in_like_anywhere_else(w):
    """The paste keys are the same as in other programs, and the box reads the clipboard by itself."""
    w.type("First.")
    w.qt.clipboard().setMimeData(engine.ClipboardText(" Second."))
    w.press(Qt.Key.Key_Insert, Qt.KeyboardModifier.ShiftModifier)
    assert w.area.property("text") == "First. Second."


def test_words_from_the_clipboard_get_no_space_of_ours(w):
    w.type("(")
    w.qt.clipboard().setText("one")
    w.area.paste()
    w.press(Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert w.area.property("text") == "(oneone", "what somebody pastes goes in as it is"


def test_the_command_opens_one(w):
    from types import SimpleNamespace

    from sotto.__main__ import COMMANDS, USAGE
    assert "draft" in COMMANDS and "\n  draft " in USAGE
    w.type("One.")
    outside = SimpleNamespace(hub=w.hub, engine=w.engine, notes=w.notes, fix=w.fix, _words_changed=None, qt=w.qt)
    app.App._obey(outside, SimpleNamespace(disconnectFromServer=lambda: None), "draft")
    w.wait()
    assert len(w.store.notes()) == 2 and area(w).property("text") == ""

def test_a_draft_takes_words_where_librewispr_may_press_no_keys(desk):  # noqa: F811
    """As on Wayland before anybody has allowed it. The box is ours, so nobody has to."""
    desk.hub.startDraft("One.")
    desk.wait()
    desk.desk.front = {**desk.desk.front, "class": "librewispr"}
    desk.desk.paste = lambda target: False
    box = area(desk)
    engine.QGuiApplication.focusObject = staticmethod(lambda: box)
    ready(desk, "Two.")
    assert desk.wait(lambda: "Two." in box.property("text"), 3) and box.property("text") == "One. Two." and not desk.engine.notice.startswith("Copied")


def test_a_formatted_snippet_reaches_every_device_as_it_stands_and_a_draft_none(three):  # noqa: F811
    """Its signs are in its text. So an earlier version, which knows nothing of formatting, keeps all of it, also when somebody changes it there."""
    laptop, _, phone, _ = three
    for d in (laptop, phone):
        d.sync.switch("recordings", True)
    signature = "Best,\n**Zoë Müller**\n[acme.com](https://acme.com/zoe)\nPhone:\t555 0123\n- weekdays\n- mornings"
    laptop.store.add_snippet("signature", signature)
    recorded, draft = laptop.store.new_note("talk"), laptop.store.new_note("draft")
    laptop.store.add_part(recorded, 0, 0, "said", "Said.")
    laptop.store.set_note(draft, written="Nobody has read this yet", private=1)
    settle(laptop, phone)
    assert phone.snippets() == {"signature": signature} and laptop.sync.items.kept.read("snippet", "1") == {"trigger": "signature", "text": signature}
    assert [n["kind"] for n in phone.store.notes()] == ["talk"] and len(laptop.store.notes()) == 2
    laptop.store.set_note(draft, written="Nobody has read this yet, and it grows")
    settle(laptop, phone)
    laptop.store.delete_note(draft)
    settle(laptop, phone)
    assert [n["kind"] for n in phone.store.notes()] == ["talk"] == [n["kind"] for n in laptop.store.notes()] and not phone.notices
