"""Marked text and a key: it's rewritten the way somebody has saved, without a word being said."""
import time

import pytest
from PySide6.QtCore import Qt

from sotto import engine, locallm
from sotto.client import ServerError
from test_paste import desk  # noqa: F401
from test_window import labelled

SHORTER = "Make it shorter. Keep what matters, and the tone."


@pytest.fixture
def marked(desk, monkeypatch):  # noqa: F811
    """An app in which this text is marked."""
    w = desk
    w.marked = "This is a rather long sentence about nothing."
    w.desk.owns_primary = lambda: False
    w.desk.copy = lambda target: w.board.setMimeData(engine.plain(w.marked)) if w.marked else None
    w.asked = []
    monkeypatch.setattr(type(w.client), "can_edit", property(lambda s: True))
    monkeypatch.setattr(w.client, "edit", lambda order, selection, category, personal: (w.asked.append((order, selection)), "Short.")[1])
    w.config.data["rewrite"] = SHORTER
    return w


def test_the_new_text_takes_its_place(marked):
    e = marked.engine
    e.rewrite()
    assert e.state == "processing" and marked.wait(lambda: marked.desk.pasted, 3) and marked.desk.pasted == ["Short."]
    assert marked.asked == [(SHORTER, marked.marked)]
    assert marked.wait(lambda: marked.board.text() == "OLD", 3), "and what was copied before is there again"
    e.write_down()
    last = marked.store.history()[0]
    assert (last["raw"], last["text"]) == (SHORTER, "Short.") and last["latency_ms"] < 5000


def test_the_key(marked):
    """With the dictation key. What was recorded until then is thrown away."""
    e = marked.engine
    assert e._letters()["r"] == "rewrite"
    cancelled = []
    e.cancel = lambda silent=False: cancelled.append(silent)
    e._on_key("rewrite", time.monotonic())
    assert cancelled == [True] and marked.wait(lambda: marked.desk.pasted, 3)
    marked.config.data["rewrite"] = " "  # chosen, but not said yet what
    assert "r" not in e._letters() and "rewrite" not in e._letters().values(), "a key that does nothing here is left to the other programs"


def test_a_slip_in_the_middle_of_a_sentence_costs_nothing(marked, monkeypatch):
    e, done = marked.engine, []
    monkeypatch.setattr(type(e), "spoke", property(lambda s: True))
    e.cancel, e.rewrite = lambda silent=False: done.append("cancel"), lambda: done.append("rewrite")
    e._pressed_at = time.monotonic() - 3
    e._on_key("rewrite", time.monotonic())
    assert not done
    e._pressed_at = time.monotonic() - 0.4
    e._on_key("rewrite", time.monotonic())
    assert done == ["cancel", "rewrite"], "in a noisy room it sounds as if somebody had spoken already"


def test_it_waits_until_the_key_is_up(marked):
    down, copied = [True], []
    marked.desk.key_down = lambda _: down[0]
    copy = marked.desk.copy
    marked.desk.copy = lambda target: (copied.append(1), copy(target))
    marked.engine.rewrite()
    marked.wait(seconds=0.4)
    assert not copied
    down[0] = False
    assert marked.wait(lambda: marked.desk.pasted, 3) and copied


def test_nothing_is_marked(marked):
    """Editing by voice would write something new then. A key must not."""
    marked.marked = ""
    marked.engine.rewrite()
    assert marked.wait(lambda: marked.engine.state == "notice", 3) and marked.engine.notice == "Mark some text first, then press the key"
    marked.wait(seconds=0.2)
    assert not marked.asked and not marked.desk.pasted and marked.engine.action == ""


def test_try_again_after_the_server_was_away(marked, monkeypatch):
    asks = []

    def edit(order, selection, category, personal):
        asks.append((order, selection))
        if len(asks) == 1:
            raise ServerError("The model for editing isn't available right now")
        return "Short."
    monkeypatch.setattr(marked.client, "edit", edit)
    marked.engine.rewrite()
    assert marked.wait(lambda: marked.engine.action == "Try again", 3) and not marked.desk.pasted
    marked.marked = ""  # it isn't marked any more, but what it was is still known
    marked.engine.act()
    assert marked.wait(lambda: marked.desk.pasted, 3) and asks == [(SHORTER, "This is a rather long sentence about nothing.")] * 2


def test_without_a_model_that_can_do_it(marked, monkeypatch):
    monkeypatch.setattr(type(marked.client), "can_edit", property(lambda s: False))
    asked = []
    marked.engine.wantsModels.connect(lambda: asked.append(1))
    marked.engine.rewrite()
    assert (marked.engine.notice, marked.engine.action) == ("Rewriting needs a larger model", "Open Models") and not marked.engine.pending
    marked.engine.act()
    assert asked


def test_which_models_can(window, monkeypatch):
    w = window(llm_url="", llm_model="")
    monkeypatch.setattr(locallm, "for_notes", lambda chosen="": "")
    assert not w.client.can_edit and not w.hub.canEdit
    w.config.data.update(llm_url="http://127.0.0.1:1/v1", llm_model="text-edit-2b")
    assert not w.client.can_edit, "that one only tidies up"
    w.config.data.update(llm_writer="qwen")
    assert w.client.can_edit
    w.config.data.update(llm_url="", llm_writer="")
    monkeypatch.setattr(locallm, "for_notes", lambda chosen="": "qwen3.5-4b")
    assert w.client.can_edit


def test_settings(window, monkeypatch):
    monkeypatch.setattr(locallm, "for_notes", lambda chosen="": "qwen3.5-4b")
    w = window(fix_key="r").page(6)
    choice = labelled(w, "Rewrite what I've marked")
    assert choice.property("displayText") == "Off" and not w.find("Key for rewriting") and not w.find("What to do with it")
    w.hub.set("rewrite", SHORTER)
    w.wait()
    assert choice.property("displayText") == "Make it shorter" and w.config["rewrite_key"] == "u", "R already does something else"
    assert labelled(w, "Key for rewriting").property("displayText") == "U" and w.engine._letters() == {"u": "rewrite", "h": "hide", "r": "fix", "n": "notes"}
    assert "U" not in [x["label"] for x in labelled(w, "Key for fixing the last one").property("model")]
    choice.forceActiveFocus()
    w.press(Qt.Key.Key_End)  # opens the list
    w.press(Qt.Key.Key_End)
    w.press(Qt.Key.Key_Return)
    own = labelled(w, "What to do with the marked text")
    assert choice.property("displayText") == "Something else" and own.property("activeFocus") and "rewrite" not in w.engine._letters().values()
    w.type("translate it to spanish")
    w.press(Qt.Key.Key_Return)
    assert w.config["rewrite"] == "translate it to spanish" and choice.property("displayText") == "Something else" and "rewrite" in w.engine._letters().values()
    w.hub.set("rewrite", "")
    w.wait()
    assert not w.find("Key for rewriting") and not w.complaints
