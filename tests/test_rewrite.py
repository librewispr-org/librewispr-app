"""Marked text and a key: it's rewritten the way somebody has saved, without a word being said. Choosing another way, the look afterwards, and the way back."""
import os
import time
from types import SimpleNamespace

import pytest

from sotto import engine, redo, rich
from sotto.client import ServerError
from sotto.system import LINUX
from test_paste import desk  # noqa: F401

TEXT = "This is a rather long sentence about nothing."


@pytest.fixture
def marked(desk, monkeypatch):  # noqa: F811
    """An app in which this text is marked, and which has an undo."""
    w = desk
    w.marked, w.undone, w.asked, w.answers = TEXT, [], [], ["Short."]
    w.desk.owns_primary = lambda: False
    w.desk.copied_times = 0
    w.desk.copy = lambda target: w.board.setMimeData(engine.plain(w.marked)) if w.marked else None

    def undo(target):
        w.undone.append(target)
        w.marked = TEXT  # as most programs do it
    w.desk.undo = undo
    monkeypatch.setattr(type(w.client), "can_edit", property(lambda s: True))

    def rewrite(kind, order, words, personal, others=(), halt=None):
        w.asked.append((kind, words, list(others)))
        got = w.answers.pop(0) if len(w.answers) > 1 else w.answers[0]
        if isinstance(got, Exception):
            raise got
        return got
    monkeypatch.setattr(w.client, "rewrite", rewrite)
    monkeypatch.setattr(w.client, "wake_editor", lambda: None)
    w.engine.apply_config()
    return w


def recording(w, spoke=False, monkeypatch=None):
    """The dictation key is down, and the microphone open."""
    e = w.engine
    s = e._new_session(w.desk.front)
    e.recorder = SimpleNamespace(seconds=0.4, total=1, stop=lambda: b"", over=True, loud=[], said_all=True, pause=0.0, muted=False, vad=SimpleNamespace(spoke=spoke), so_far=b"", around=lambda n: "", source=SimpleNamespace(name="", mic=None))
    e.session, e._state = s, "recording"
    monkeypatch.setattr(type(e), "spoke", property(lambda _: spoke))
    return s


def press(w, *keys, held=0.3):
    """R with the dictation key held, more keys, and let go."""
    e = w.engine
    e._pressed_at = time.monotonic() - held
    for k in ("rewrite", *keys):
        e._on_key(k, time.monotonic())


def names(w):
    return [r["name"] for r in w.rewrites.rows]


# --- the first one, as before ---------------------------------------------------------------------------------

def test_the_new_text_takes_its_place(marked):
    e = marked.engine
    marked.rewrites.command("")
    assert e.state == "processing" and marked.wait(lambda: marked.desk.pasted, 3) and marked.desk.pasted == ["Short."]
    assert marked.asked == [("tidy", TEXT, [])]
    assert marked.wait(lambda: marked.board.text() == "OLD", 3), "and what was copied before is there again"
    e.write_down()
    last = marked.store.history()[0]
    assert (last["raw"], last["text"]) == ("Tidy up", "Short.") and last["latency_ms"] < 5000


def test_the_key_does_the_first_one_when_it_goes_up(marked, monkeypatch):
    e = marked.engine
    assert e._letters()["r"] == "rewrite"
    s = recording(marked, monkeypatch=monkeypatch)
    press(marked)
    assert marked.rewrites.isOpen and not marked.rewrites.shown and not marked.asked, "nobody who lets go at once sees a list"
    e._on_key("up", time.monotonic())
    assert not e.recorder and s.abandoned and marked.wait(lambda: marked.desk.pasted, 3) and marked.asked == [("tidy", TEXT, [])]


def test_whose_key_it_is(marked, monkeypatch):
    """R belongs to the other programs as long as it could do nothing here."""
    e = marked.engine
    marked.hub.set("rewrite_key", "")
    assert "rewrite" not in e._letters().values()
    marked.hub.set("rewrite_key", "r")
    assert e._letters()["r"] == "rewrite"
    marked.hub.set("rewrites", [])
    assert "rewrite" not in e._letters().values()
    marked.hub.set("rewrites", [{"id": "tidy"}])
    monkeypatch.setattr(type(marked.client), "can_edit", property(lambda s: False))
    told = []
    e.keys.set_letters = told.append
    marked.hub.modelsChanged.emit()
    assert told and "r" not in told[-1], "a model was removed, and the key is free again"


def test_it_waits_until_the_key_is_up(marked):
    down, copied = [True], []
    marked.desk.key_down = lambda _: down[0]
    copy = marked.desk.copy
    marked.desk.copy = lambda target: (copied.append(1), copy(target))
    marked.rewrites.command("")
    marked.wait(seconds=0.4)
    assert not copied
    down[0] = False
    assert marked.wait(lambda: marked.desk.pasted, 3) and copied


def test_nothing_is_marked(marked):
    """Editing by voice would write something new then. A key must not."""
    marked.marked = ""
    marked.rewrites.command("")
    assert marked.wait(lambda: marked.engine.state == "notice", 3) and marked.engine.notice == "Mark some text first, then press the key"
    marked.wait(seconds=0.2)
    assert not marked.asked and not marked.desk.pasted and marked.engine.action == ""


def test_try_again_after_the_server_was_away(marked):
    marked.answers[:] = [ServerError("The model for editing isn't available right now"), "Short."]
    marked.rewrites.command("shorter")
    assert marked.wait(lambda: marked.engine.action == "Try again", 3) and not marked.desk.pasted
    marked.engine.act()
    assert marked.wait(lambda: marked.desk.pasted, 3) and marked.asked == [("shorter", TEXT, [])] * 2


def test_nothing_to_change(marked):
    marked.answers[:] = [TEXT]
    marked.rewrites.command("")
    assert marked.wait(lambda: marked.engine.state == "notice", 3) and marked.engine.notice == "Nothing to change here" and not marked.desk.pasted


# --- choosing another one -------------------------------------------------------------------------------------

def test_the_list_comes_up_while_the_key_is_held(marked, monkeypatch):
    recording(marked, monkeypatch=monkeypatch)
    press(marked)
    assert marked.wait(lambda: marked.rewrites.shown, 1) and names(marked) == ["Tidy up", "Shorter", "Friendlier", "More formal", "Clear prompt"] and marked.rewrites.at == 0
    marked.engine._on_key("escape", time.monotonic())
    assert not marked.rewrites.isOpen and not marked.engine.recorder and not marked.asked
    marked.engine._on_key("up", time.monotonic())
    marked.wait(seconds=0.2)
    assert not marked.asked, "Escape means nothing at all"


@pytest.mark.parametrize("keys, which", [(("2",), "shorter"), (("rewrite",), "shorter"), (("next", "next"), "friendlier"), (("previous",), "prompt"), (("5",), "prompt"), (("9",), "tidy"), (("4", "previous"), "friendlier")])
def test_by_number_arrows_or_the_same_key_again(marked, monkeypatch, keys, which):
    recording(marked, monkeypatch=monkeypatch)
    press(marked, *keys)
    assert marked.rewrites.shown, "after another key there's no waiting for it"
    marked.engine._on_key("up", time.monotonic())
    assert marked.wait(lambda: marked.desk.pasted, 3) and marked.asked[0][0] == which


def test_digits_go_to_the_cards_as_long_as_there_is_no_list(marked):
    got = []
    marked.cards.digit = got.append
    marked.engine._on_key("2", time.monotonic())
    assert got == [2]


@pytest.mark.parametrize("said, which", [("Friendlier.", "friendlier"), ("Make it more formal, please.", "formal"), ("Number five", "prompt"), ("Two.", "shorter"), ("clear prompt", "prompt"), ("Friendly er", "friendlier"),
                                         ("and he scores in the last minute", "tidy"), ("thank you", "tidy"), ("", "tidy")])
def test_it_can_be_called_by_its_name(marked, monkeypatch, said, which):
    """What is no name was the room: somebody else is talking, or a game is on. Then the marked one counts."""
    s = recording(marked, spoke=True, monkeypatch=monkeypatch)
    monkeypatch.setattr(s, "_hear", lambda *a: said)
    monkeypatch.setattr(s, "_made_up", lambda *a: False)
    monkeypatch.setattr(marked.client, "check", lambda *a, **k: {})
    s.start()
    press(marked)
    marked.rewrites._show()
    marked.engine._on_key("up", time.monotonic())
    assert marked.wait(lambda: marked.desk.pasted, 5) and marked.asked == [(which, TEXT, [])]


def test_who_lets_go_at_once_isnt_listened_to(marked, monkeypatch):
    """In a noisy room it sounds as if somebody had said something."""
    s = recording(marked, spoke=True, monkeypatch=monkeypatch)
    press(marked)
    marked.engine._on_key("up", time.monotonic())
    assert s.abandoned and marked.wait(lambda: marked.desk.pasted, 3) and marked.asked == [("tidy", TEXT, [])]


def test_from_the_pill_and_the_command_line(marked):
    marked.rewrites.choose(2)
    assert marked.wait(lambda: marked.desk.pasted, 3)
    marked.rewrites.command("4")
    assert marked.wait(lambda: len(marked.asked) == 2, 3) and [a[0] for a in marked.asked] == ["friendlier", "formal"]
    marked.wait(lambda: not marked.engine.working, 3)
    marked.rewrites.command("bolder")
    assert marked.engine.notice == "Nothing is saved as “bolder”" and len(marked.asked) == 2


def test_by_voice_a_saved_name_is_the_saved_one(marked, monkeypatch):
    """Shift and the dictation key: any instruction at all. If it's one of the names, it's what was saved under it."""
    spoken = []
    monkeypatch.setattr(marked.client, "edit", lambda ask, words, *a: spoken.append(ask) or "Edited.")
    for said in ("shorter", "make this shorter and funnier"):
        s = marked.engine._new_session(marked.desk.front, editing=True)
        s.selection = TEXT
        s.selected.set()
        got = []
        s.done = lambda _, r: got.append(r)
        s._edit(said)
    assert [a[0] for a in marked.asked] == ["shorter"] and spoken == ["make this shorter and funnier"]


def test_an_answer_that_cant_be_meant_is_asked_for_again(marked, monkeypatch):
    """With a gap for a name, or a refusal. By voice as well as with a key."""
    monkeypatch.undo()
    c, asked, answers = marked.client, [], []
    c.config.data["name"] = "Sam"
    c._general = lambda msgs, limit, heat=0: (asked.append((msgs, heat)), answers.pop(0))[1]
    who = marked.store.personal()
    answers[:] = ["Dear [Recipient],\nthank you.", "Thank you all.\n\nBest,\n[Your Name]"]
    assert c.edit("write a thank you note", "", "other", who) == "Thank you all.\n\nBest,\nSam", "the name is put in here, and no model hears of it"
    assert "[Recipient]" in str(asked[1][0]) and "Sam" not in str(asked) and asked[1][1] > asked[0][1]
    answers[:] = ["I'm sorry, but I can't help with that.", "I can't help with that."]
    with pytest.raises(redo.Unsure, match="didn't want to") as e:
        c.edit("make it nicer", "Go away.", "other", who)
    assert e.value.words == "I'm sorry, but I can't help with that."
    asked.clear()
    answers[:] = ["Könntest du mir ein neues schicken?", "Könnten Sie mir bitte ein neues schicken?"]
    assert c.rewrite("friendlier", "Friendlier.", "Bitte schicken Sie mir ein neues.", who) == "Könnten Sie mir bitte ein neues schicken?"
    assert "It addressed somebody in another way" in asked[1][0][0]["content"]
    answers[:] = []
    with pytest.raises(redo.Unsure, match="program code"):
        c.rewrite("tidy", "Tidy.", "x = foo(1)\nreturn x", who)


# --- what was just said ---------------------------------------------------------------------------------------

def test_talk_first_and_only_the_new_text_is_typed(marked, monkeypatch):
    s = recording(marked, spoke=True, monkeypatch=monkeypatch)
    monkeypatch.setattr(marked.client, "check", lambda *a, **k: {})
    monkeypatch.setattr(s, "_hear", lambda *a: "the uh button is broken fix it")
    monkeypatch.setattr(marked.client, "clean", lambda raw, *a, **k: ("The button is broken, fix it.", True))
    s.start()
    press(marked, "5", held=4)
    assert marked.rewrites.title == "Rewrite what you've said"
    marked.answers[:] = ["Fix the broken button."]
    marked.engine._on_key("up", time.monotonic())
    assert marked.wait(lambda: marked.desk.pasted, 5) and marked.desk.pasted == ["Fix the broken button."] and marked.asked == [("prompt", "The button is broken, fix it.", [])]
    marked.engine.write_down()
    last = marked.store.history()[0]
    assert (last["raw"], last["text"], last["plain"]) == ("the uh button is broken fix it", "Fix the broken button.", ""), "and nobody learns from it how the user writes"


def test_escape_types_what_was_said_without_waiting(marked, monkeypatch):
    e, s = marked.engine, recording(marked, spoke=True, monkeypatch=monkeypatch)
    monkeypatch.setattr(marked.client, "check", lambda *a, **k: {})
    monkeypatch.setattr(s, "_hear", lambda *a: "look at index dot ts")
    monkeypatch.setattr(marked.client, "clean", lambda raw, *a, **k: ("Look at index.ts.", True))
    begun = []

    def rewrite(*a, halt=None, **k):
        begun.append(1)
        assert halt.wait(5)
        raise ServerError("The model didn't answer")
    monkeypatch.setattr(marked.client, "rewrite", rewrite)
    taken = []
    e.keys.capture_escape = taken.append
    s.start()
    press(marked, held=4)
    e._on_key("up", time.monotonic())
    assert marked.wait(lambda: begun, 5) and taken[-1] is True
    e._on_key("escape", time.monotonic())
    assert marked.wait(lambda: marked.desk.pasted, 3) and marked.desk.pasted == ["Look at index.ts."] and marked.wait(lambda: e.notice == "Typed as you said it", 2) and taken[-1] is False


def test_a_slip_loads_no_model(marked, monkeypatch):
    """Right Ctrl + R loads a page again in a browser. Whoever does that with a finger on the wrong key shouldn't lose gigabytes of memory."""
    woken = []
    monkeypatch.setattr(marked.client, "wake_editor", lambda: woken.append(1))
    marked.marked = ""
    for held in (False, True):
        recording(marked, monkeypatch=monkeypatch)
        press(marked)
        if held:
            assert marked.wait(lambda: marked.rewrites.shown, 1)
        marked.engine._on_key("up", time.monotonic())
        assert marked.wait(lambda: marked.engine.notice.startswith("Mark some text first"), 3) and marked.wait(lambda: len(woken) == held, 1)


def test_in_a_terminal_it_begins_with_the_prompt(marked, monkeypatch):
    marked.desk.front = {**marked.desk.front, "class": "ghostty", "terminal": True}
    recording(marked, spoke=True, monkeypatch=monkeypatch)
    press(marked, held=4)
    assert marked.rewrites.rows[marked.rewrites.at]["name"] == "Clear prompt"
    marked.engine._on_key("escape", time.monotonic())
    recording(marked, monkeypatch=monkeypatch)
    press(marked)
    assert marked.rewrites.at == 0, "but with a marked text the key does the first one, everywhere"


def test_what_was_said_is_never_lost(marked, monkeypatch):
    s = recording(marked, spoke=True, monkeypatch=monkeypatch)
    monkeypatch.setattr(marked.client, "check", lambda *a, **k: {})
    monkeypatch.setattr(s, "_hear", lambda *a: "look at index dot ts")
    monkeypatch.setattr(marked.client, "clean", lambda raw, *a, **k: ("Look at index.ts.", True))
    marked.answers[:] = [redo.Unsure("It had lost index.ts.", "Look.")]
    s.start()
    press(marked, held=4)
    marked.engine._on_key("up", time.monotonic())
    assert marked.wait(lambda: marked.desk.pasted, 5) and marked.desk.pasted == ["Look at index.ts."]
    assert marked.wait(lambda: marked.engine.notice == "Typed as you said it. It had lost index.ts.", 2)


# --- the wrong text is never replaced -------------------------------------------------------------------------

def slowly(w, monkeypatch, meanwhile):
    """The model takes its time, and something happens in between."""
    real = w.client.rewrite

    def rewrite(*a, **k):
        w.asking = True
        while w.asking:
            time.sleep(0.005)
        return real(*a, **k)
    monkeypatch.setattr(w.client, "rewrite", rewrite)
    w.asking = False
    w.rewrites.command("")
    assert w.wait(lambda: w.asking, 3)
    meanwhile()
    w.asking = False


def test_another_window_is_in_front_by_then(marked, monkeypatch):
    slowly(marked, monkeypatch, lambda: setattr(marked.desk, "front", {**marked.desk.front, "window": 2}))
    assert marked.wait(lambda: marked.engine.notice == "Your text isn't marked any more, so the new one is copied", 3)
    assert not marked.desk.pasted and marked.board.text() == "Short."


def test_something_else_is_marked_by_then(marked, monkeypatch):
    def click():
        marked.engine._on_key("click", time.monotonic())
        marked.marked = "another sentence"
    slowly(marked, monkeypatch, click)
    assert marked.wait(lambda: marked.engine.notice == "Your text isn't marked any more, so the new one is copied", 3)
    assert not marked.desk.pasted and marked.board.text() == "Short."


def test_a_click_that_changed_nothing_does_no_harm(marked, monkeypatch):
    slowly(marked, monkeypatch, lambda: marked.engine._on_key("click", time.monotonic()))
    assert marked.wait(lambda: marked.desk.pasted, 3) and marked.desk.pasted == ["Short."]


@pytest.mark.skipif(not engine.LINUX, reason="Wayland")
@pytest.mark.parametrize("later", [TEXT, "another sentence"])
def test_on_wayland_what_is_highlighted_is_looked_at_twice(marked, monkeypatch, later):
    """Nobody hears there of a click, or of another window. But the desktop tells what is highlighted, and nothing has to be copied for that."""
    marked.desk.prepare = lambda *a: None
    del marked.desk.undo
    marked.desk.front = {"class": "", "title": "", "terminal": False}
    marked.win.hide()  # only our own window is known there, and it isn't in front
    marked.wait()
    marked.desk.copy = lambda target: pytest.fail("Ctrl+C would stop what runs in a terminal")
    marked.desk.copied = lambda primary=False: {"text/plain;charset=utf-8": marked.marked.encode()} if primary else None
    slowly(marked, monkeypatch, lambda: setattr(marked, "marked", later))
    if later == TEXT:
        assert marked.wait(lambda: marked.desk.pasted, 3) and marked.wait(lambda: marked.rewrites.card, 2) and marked.rewrites.view["undo"] == "Copy the old one"
    else:
        assert marked.wait(lambda: marked.engine.notice == "Your text isn't marked any more, so the new one is copied", 3) and not marked.desk.pasted, (marked.engine.notice, marked.engine.state)


def test_an_answer_that_cant_be_trusted_changes_nothing(marked):
    marked.answers[:] = [redo.Unsure("It had lost https://example.com.", "See there.")]
    marked.rewrites.command("")
    assert marked.wait(lambda: marked.engine.notice == "Left as it was", 3) and marked.engine.detail == "It had lost https://example.com." and not marked.desk.pasted
    assert marked.engine.action == "Copy the new one"
    marked.engine.act()
    assert marked.board.text() == "See there."


def test_escape_stops_it(marked, monkeypatch):
    taken = []
    marked.engine.keys.capture_escape = taken.append
    slowly(marked, monkeypatch, lambda: (taken.append("esc"), marked.engine._on_key("escape", time.monotonic())))
    assert marked.engine.notice == "Stopped" and taken[-3:] == [True, "esc", False], "and then the key belongs to the other programs again"
    marked.wait(seconds=0.3)
    assert not marked.desk.pasted


def html(w, words, markup):
    """The program copies this text, and the same with its links and pictures."""
    def copy(target):
        data = engine.plain(words)
        data.setHtml(markup)
        w.board.setMimeData(data)
    w.desk.copy = copy


def test_a_link_in_a_mail_survives(marked):
    html(marked, "Please read the plan.", "<p>Please read <a href='https://example.com/7'>the plan</a>.</p>")
    marked.answers[:] = ["Have a look at [the plan](https://example.com/7)."]
    given, paste = [], marked.desk.paste
    marked.desk.paste = lambda target: (given.append(marked.board.mimeData().html()), paste(target))
    marked.rewrites.command("")
    assert marked.wait(lambda: given, 3) and marked.asked == [("tidy", "Please read [the plan](https://example.com/7).", [])]
    assert given == [rich.page('Have a look at <a href="https://example.com/7">the plan</a>.')]


def test_a_bold_name_under_a_mail_stays_a_name(marked):
    """In written notes, a line that is only bold is the title of a list. The name under a rewritten mail came as a large heading. And without a charset, macOS would make Ã¼ of an ü."""
    html(marked, "Hi Zoë,\n\ncan you send it?\n\nBest,\nSam Rivers", "<div>Hi Zoë,</div><div><br></div><div>can you send it?</div><div><br></div><div>Best,</div><div><b>Sam Rivers</b></div>")
    marked.answers[:] = ["Hi Zoë,\n\ncould you please send it?\n\nBest,\n**Sam Rivers**"]
    given, paste = [], marked.desk.paste
    marked.desk.paste = lambda target: (given.append(marked.board.mimeData().html()), paste(target))
    marked.rewrites.command("")
    assert marked.wait(lambda: given, 3) and marked.asked[0][1].endswith("Best,\n**Sam Rivers**")
    assert given == [rich.page("<p>Hi Zoë,</p><p>could you please send it?</p><p>Best,<br><b>Sam Rivers</b></p>")] and 'charset="utf-8"' in given[0]
    assert rich.html("**Decided**\n- a") == "<h3>Decided</h3><ul><li>a</li></ul>", "in written notes it's still a title"


def test_a_picture_would_be_gone(marked):
    html(marked, "Look at this.", "<p>Look at this.<img src='x' alt='chart of the year'></p>")
    marked.rewrites.command("")
    assert marked.wait(lambda: marked.engine.notice == "Left as it was", 3) and "a picture" in marked.engine.detail and not marked.asked and not marked.desk.pasted


# --- the last dictation ---------------------------------------------------------------------------------------

# Elsewhere nobody can tell whether a terminal runs in the window of another program, so nothing is exchanged there without a mark.
knows_programs = pytest.mark.skipif(not LINUX, reason="what runs in a window is only known on GNU/Linux")


@knows_programs
def test_without_a_mark_it_is_the_last_dictation_if_that_can_surely_be_replaced(marked, monkeypatch):
    e, marked.marked = marked.engine, ""
    marked.desk.front = {**marked.desk.front, "class": "firefox", "pid": os.getppid()}  # not an editor for code, which does as it likes with what is pasted
    swapped = []
    monkeypatch.setattr(e, "correct", lambda old, new, done: lambda: (swapped.append((old, new)), setattr(e, "_caret", e._caret._replace(text=new)), done(True)))
    marked.say("I think that we should go.")
    marked.wait(lambda: not e.working, 3)
    marked.rewrites.command("")
    assert marked.wait(lambda: e.state == "notice", 3) and not marked.asked, "nothing on this desktop can replace it in place"
    marked.desk.swap = object()
    marked.rewrites.command("")
    assert marked.wait(lambda: swapped, 3) and swapped == [("I think that we should go.", "Short.")] and marked.asked == [("tidy", "I think that we should go.", [])]
    assert marked.wait(lambda: marked.rewrites.card, 1)
    marked.rewrites.undo()
    assert swapped[-1] == ("Short.", "I think that we should go.")
    e._on_key("other", time.monotonic())
    marked.rewrites.command("")
    marked.wait(seconds=0.6)
    assert len(marked.asked) == 1, "somebody has typed since, so nobody knows what stands there"


@knows_programs
def test_not_in_a_terminal_and_not_after_a_while(marked):
    e, marked.marked, marked.desk.swap = marked.engine, "", object()
    marked.desk.front = {**marked.desk.front, "class": "firefox", "pid": os.getppid()}
    marked.say("I think that we should go.")
    assert e.latest() == "I think that we should go."
    e._caret = e._caret._replace(at=time.monotonic() - 300)
    assert not e.latest()
    marked.desk.front = {**marked.desk.front, "terminal": True, "class": "ghostty"}
    e._caret = e._caret._replace(at=time.monotonic(), target=marked.desk.front)
    assert not e.latest()


# --- afterwards -----------------------------------------------------------------------------------------------

def test_a_look_at_what_changed(marked):
    r = marked.rewrites
    marked.answers[:] = ["This is a long sentence about something."]
    r.command("")
    assert marked.wait(lambda: r.card, 3)
    assert (r.view["title"], r.view["detail"], r.view["undo"], r.view["again"], r.view["changes"]) == ("Tidy up", "2 places changed", "Undo", True, "")
    r.look()
    assert "<s> rather</s>" in r.view["changes"] and "<u>something</u>" in r.view["changes"] and r.view["read"] == "taken out: rather; taken out: nothing; put in: something"
    marked.engine._on_key("other", time.monotonic())
    assert not r.card, "whoever goes on typing isn't kept from it"


def test_what_is_shown_of_it_is_only_text(marked):
    """The card shows it with colours, so what looks like a tag mustn't be one: a picture in it would ask somebody's server."""
    r = marked.rewrites
    for answer in ("This is a rather long <img src='http://x/y'> sentence about nothing.", "<img src='http://x/y'>"):
        marked.answers[:] = [answer]
        r.command("")
        assert marked.wait(lambda: r.card and not marked.engine.working, 3)
        r.look()
        assert "<img" not in r.view["changes"] and "&lt;img" in r.view["changes"]
        r.close()


def test_undo_presses_the_undo_of_the_program(marked):
    r = marked.rewrites
    r.command("")
    assert marked.wait(lambda: r.card and not marked.engine._pasting, 3)
    r.undo()
    assert len(marked.undone) == 1 and not r.card
    r.undo()
    assert len(marked.undone) == 1 and marked.engine.notice == "There's nothing to undo"


@pytest.mark.parametrize("what", ["typed", "elsewhere", "terminal"])
def test_undo_never_hits_something_else(marked, what):
    e, r = marked.engine, marked.rewrites
    if what == "terminal":
        marked.desk.front = {**marked.desk.front, "class": "gvim"}
    r.command("")
    assert marked.wait(lambda: r.card and not e._pasting, 3)
    if what == "typed":
        e._moved(False)
    if what == "elsewhere":
        marked.desk.front = {**marked.desk.front, "window": 9}
    r.undo()
    assert not marked.undone and marked.wait(lambda: marked.board.text() == TEXT, 1) and e.notice.startswith("Your old text is copied")


def test_somebody_types_while_undo_waits_for_a_key_to_come_up(marked):
    e, r, down = marked.engine, marked.rewrites, [True]
    r.command("")
    assert marked.wait(lambda: r.card and not e._pasting, 3)
    marked.desk.modifiers_down = lambda: down[0]
    r.undo()
    e._moved(False)
    down[0] = False
    assert marked.wait(lambda: e.notice.startswith("Your old text is copied"), 2) and not marked.undone


def test_again_in_other_words(marked):
    e, r = marked.engine, marked.rewrites
    marked.answers[:] = ["Short.", "Brief.", "Terse."]
    r.command("shorter")
    assert marked.wait(lambda: r.card and not e.working, 3)
    marked.marked = ""  # as after a paste
    r.again()
    assert marked.wait(lambda: len(marked.desk.pasted) == 2, 4) and marked.desk.pasted == ["Short.", "Brief."] and len(marked.undone) == 1
    assert marked.asked[1] == ("shorter", TEXT, ["Short."])
    assert marked.wait(lambda: r.card and not e.working, 3)
    marked.marked = ""
    r.again()
    assert marked.wait(lambda: len(marked.desk.pasted) == 3, 4) and marked.asked[2] == ("shorter", TEXT, ["Short.", "Brief."])


def test_again_where_the_undo_doesnt_mark_the_old_text(marked):
    e, r = marked.engine, marked.rewrites
    marked.answers[:] = ["Short.", "Brief."]
    r.command("")
    assert marked.wait(lambda: r.card and not e.working, 3)
    marked.marked, marked.desk.undo = "", lambda target: marked.undone.append(target)
    r.again()
    assert marked.wait(lambda: e.notice == "Your text is as it was. Another version is copied", 4) and marked.desk.pasted == ["Short."] and marked.board.text() == "Brief."


def test_the_way_back_is_in_the_list_too(marked, monkeypatch):
    """For whoever has no hand on the mouse, or can't see the card."""
    e, r = marked.engine, marked.rewrites
    r.command("")
    assert marked.wait(lambda: r.card and not e.working, 3)
    recording(marked, monkeypatch=monkeypatch)
    press(marked)
    assert names(marked)[5:] == ["Undo the last one", "The last one again, in other words"]
    for _ in range(2):
        e._on_key("previous", time.monotonic())
    e._on_key("up", time.monotonic())
    assert len(marked.undone) == 1


def test_a_dictation_ends_the_way_back(marked):
    r = marked.rewrites
    r.command("")
    assert marked.wait(lambda: r.card and not marked.engine.working, 3)
    marked.say("Something else.")
    assert not r.card and r._last is None


# --- the model for it -----------------------------------------------------------------------------------------

def test_without_a_model_one_click_gets_it(marked, monkeypatch):
    monkeypatch.setattr(type(marked.client), "can_edit", property(lambda s: False))
    fetched = []
    monkeypatch.setattr(marked.hub, "downloadModel", fetched.append)
    marked.rewrites.choose(0)
    e = marked.engine
    assert e.notice == "Rewriting needs a model of its own" and e.action.startswith("Download, ") and not e.pending
    e.act()
    assert len(fetched) == 1
    monkeypatch.setattr(type(marked.client), "can_edit", property(lambda s: True))
    marked.hub.modelsChanged.emit()
    assert e.notice == "Rewriting is ready"
    new = []
    marked.rewrites.listChanged.connect(lambda: new.append(1))
    marked.hub._set_progress("qwen3.5-4b", 0.5, "Downloading")
    assert not new and marked.rewrites.model["share"] == 0.5, "the list on the page isn't made anew with every percent"


# --- the page -------------------------------------------------------------------------------------------------

def test_the_page(marked):
    w = marked
    w.page("rewrites")
    r = w.rewrites
    assert [x["name"] for x in r.all] == ["Tidy up", "Shorter", "Friendlier", "More formal", "Clear prompt"] and w.find("Shorter")
    r.move("prompt", -1)
    assert [x["id"] for x in r.all] == ["tidy", "shorter", "friendlier", "prompt", "formal"] and w.config["rewrites"][3] == {"id": "prompt"}
    r.save("", "  In   Spanish ", "Translate it to Spanish.\n")
    own = r.all[-1]
    assert (own["name"], own["order"], own["n"]) == ("In Spanish", "Translate it to Spanish.", 6) and r.called("in spanish") == ("", "In Spanish", "Translate it to Spanish.")
    r.save("shorter", "Shorter", "Half as long.")
    assert r.all[1]["changed"] and r.called("shorter") == ("", "Shorter", "Half as long."), "nobody knows any more what has to be true of the answer"
    r.asBefore("shorter")
    assert not r.all[1]["changed"] and r.called("shorter").kind == "shorter"
    w.hub.deleteRewrite("tidy")
    assert len(r.all) == 5 and r.missing == 1
    w.hub.undoDelete()
    assert len(r.all) == 6 and r.missing == 0
    w.hub.deleteRewrite("tidy")
    w.hub.emptyBin()
    assert [x["id"] for x in w.config["rewrites"]][0] == "shorter" and r.missing == 1
    r.bringBack()
    assert r.all[-1]["id"] == "tidy"
    w.wait()
    assert not w.complaints


def test_adding_one_with_the_keyboard(marked):
    w = marked.page("rewrites")
    w.find("Add your own").click()
    w.wait()
    w.type("In German")
    next(c for c in w.items() if str(c.property("placeholderText")).startswith("What to do")).forceActiveFocus()
    w.type("Translate it to German.")
    w.find("Save").click()
    w.wait()
    assert w.config["rewrites"][-1]["name"] == "In German" and w.config["rewrites"][-1]["order"] == "Translate it to German." and not w.complaints
