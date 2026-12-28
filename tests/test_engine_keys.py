"""What the dictation key, Escape and other programs do while something is recorded or typed out. With stand-ins for the desktop and the microphone."""
import time
from types import SimpleNamespace

import pytest

from sotto import engine, microphones
from tests.test_silence import Mic


@pytest.fixture
def quiet(window, monkeypatch):
    """Somebody who hasn't said anything yet."""
    w = window()
    monkeypatch.setattr(microphones, "shared", lambda: False)
    monkeypatch.setattr(engine.audio, "open_source", lambda *_: Mic(("room", 99)))
    w.engine.asked = lambda: lambda got: None
    return w


def test_escape_ends_a_question_before_a_word_was_said(quiet):
    e, got = quiet.engine, []
    e._on_key("down", time.monotonic())
    e._on_key("ask", time.monotonic())
    e._on_key("up", time.monotonic())
    quiet.wait(seconds=0.3)
    assert e.recorder and e.asking and e.free
    e._on_key("escape", time.monotonic())
    assert not e.recorder
    assert e.listen("", got.append)
    e._on_key("escape", time.monotonic())
    assert not e.recorder and got == [{"error": "Cancelled"}], "and a program that asked is told"


def test_escape_with_the_reply_key_is_still_about_the_card(quiet, monkeypatch):
    e, later = quiet.engine, []
    monkeypatch.setattr(quiet.cards, "later", lambda: later.append(1))
    e._start(free=True, answering=True)
    e._on_key("escape", time.monotonic())
    assert later == [1]
    e.cancel(silent=True)


@pytest.fixture
def typist(quiet, monkeypatch):
    """The last dictation is being typed out, key by key, for as long as nobody stops it."""
    e, desk = quiet.engine, quiet.engine.desktop
    quiet.typed = []

    def type_out(words, stopped):
        quiet.typed.append(words)
        while not stopped():
            time.sleep(0.005)
        return True
    for name, do in (("focused", lambda: {"class": "gedit", "window": 1, "title": ""}), ("modifiers_down", lambda: quiet.held), ("type_out", type_out)):
        monkeypatch.setattr(type(desk), name, staticmethod(do), raising=False)
    quiet.held = False
    e._last_text = "Long text"
    e.typeLast()
    return quiet


def test_the_dictation_key_before_the_first_letter_begins_a_dictation(typist):
    e, typist.held = typist.engine, True  # Right Ctrl is a modifier, so nothing can be typed while it is down
    e._on_key("down", time.monotonic())
    assert typist.wait(lambda: e.recorder, 0.2) and not typist.typed and not e.free
    e.cancel(silent=True)


def test_a_program_that_wants_to_listen_is_told_when_it_cant(typist):
    e = typist.engine
    assert typist.wait(lambda: typist.typed, 2)
    assert e.listen("", lambda got: None) is False
    assert not typist.wait(lambda: e.recorder, 0.3) and e._typing, "and nothing is recorded that nobody asked for"
    e.ask_hands_free()
    assert typist.wait(lambda: e.recorder, 1) and e.asking and e.free, "what a person chooses in the window comes as soon as the typing has stopped"
    e.cancel(silent=True)


def test_0_goes_to_the_card_and_never_to_the_list_of_rewrites(quiet):
    e, did = quiet.engine, []
    e.cards = SimpleNamespace(refuse=lambda: did.append("no"), digit=lambda n: did.append(n), allow=lambda: did.append("yes"))
    e.rewrites = SimpleNamespace(isOpen=True, key=lambda what, *held: did.append(("rewrite", what)))
    e._on_key("0", time.monotonic())
    assert did == ["no"], "there it would be the one before the first"
    e.cards = None
    e._on_key("0", time.monotonic())
    assert did == ["no"]


def test_a_button_of_the_mouse_is_held_like_the_key(quiet, monkeypatch):
    """The key itself isn't down then, which must not be taken for a release that got lost. And a key that is pressed meanwhile makes no shortcut with a button."""
    e = quiet.engine
    held = [True]
    monkeypatch.setattr(e.desktop, "key_down", lambda k: False, raising=False)
    monkeypatch.setattr(e.keys, "mouse_held", lambda: held[0], raising=False)
    e._on_key("down", time.monotonic())
    e._on_key("other", time.monotonic())
    quiet.wait(seconds=1.2)
    assert e.recorder and e.state == "recording"
    held[0] = False
    assert quiet.wait(lambda: not e.recorder, 2)
