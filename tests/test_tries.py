"""The first run after the download has begun: the key and the microphone, three tries, how fast somebody talked, and out into other programs."""
import sys
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from types import MethodType, SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt

import fakemac
import fakewindows
from sotto import app, audio, client, faults, locallm, teach, tries
from sotto.engine import DATA_DIR

HERE = Path(__file__).parent
READY = {"ok": True, "llm": True, "message": "", "clean": ""}
NOTHING = {"ok": False, "llm": False, "message": "", "clean": "none"}


@pytest.fixture
def first(window, monkeypatch, tmp_path):
    """The first run on a computer without models, with a voice at the microphone."""
    monkeypatch.setattr(teach, "account_name", lambda: "Kyra Nguyen")
    monkeypatch.setattr(app, "rival", lambda: "")
    w = window(setup_done=False, name="")
    w.voice = lambda file=HERE / "data/speech.wav", loud=1.0: _voice(w, tmp_path, file, loud)
    w.voice()
    w.hub._set_status(dict(NOTHING))
    w.first("check")  # test_welcome.py has what comes before it and after the words
    return w


def _voice(w, tmp_path, file, loud):
    sound = tmp_path / f"said-{loud}.pcm"
    sound.write_bytes((np.frombuffer(file.read_bytes()[44:], "<i2") * loud).astype("<i2").tobytes())
    w.config.data["mic_command"] = f'"{sys.executable}" "{HERE / "tools/fake_mic.py"}" "{sound}"'


def says(w, text):
    return next((c for c in w.items() if text in str(c.property("text"))), None)


def welcome(w):
    return next(c for c in w.items() if c.property("steps") is not None)


def hold(w, seconds=1.5):
    w.engine._on_key("down", 100.0)
    assert w.wait(lambda: w.engine.recorder and w.engine.recorder.seconds > seconds, 8)
    w.engine._on_key("up", 100.0 + seconds)


def twice(w, seconds=1.5):
    """Two taps, and one more at the end."""
    for what, at in (("down", 100.0), ("up", 100.1), ("down", 100.2), ("up", 100.3)):
        w.engine._on_key(what, at)
    assert w.wait(lambda: w.engine.recorder and w.engine.recorder.seconds > seconds, 8)
    w.engine._on_key("down", 100.0 + seconds)
    w.engine._on_key("up", 100.1 + seconds)


def ready(w, monkeypatch, heard="Um, this is me talking.", text="This is me talking."):
    """The models are there. What is typed goes into the box."""
    w.hub._jobs = {}
    w.hub._set_status(dict(READY))
    monkeypatch.setattr(w.client, "transcribe", lambda pcm, *a, **k: heard)
    monkeypatch.setattr(w.client, "clean", lambda *a, **k: (text, True))
    for name, value in (("focused", {"class": "sotto"}), ("clicked", False)):
        monkeypatch.setattr(w.engine.desktop.__class__, name, lambda s, value=value: value, raising=False)
    w.pasted = []

    def paste(words, *a, **k):
        w.pasted.append(words)
        if (box := w.win.activeFocusItem()).property("placeholderText"):
            box.setProperty("text", words)
        w.engine._set("idle")
    monkeypatch.setattr(w.engine, "_paste", paste)
    w.wait()


# --- the key and the microphone ------------------------------------------------------------------------------

def test_one_movement_checks_the_key_and_the_microphone(first, monkeypatch):
    w = first
    monkeypatch.setattr(w.client, "transcribe", lambda *a, **k: pytest.fail("nothing is transcribed here"))
    w.hub._set_progress("x", 0.1, "Downloading")
    w.hub._jobs = {w.config["stt_local"]: {"progress": 0.1, "stage": "", "error": ""}}
    w.hub.modelsChanged.emit()
    w.wait()
    assert says(w, "It turns gold.") and says(w, "The bars move. Nothing you say here is written down.") and not w.find("While you wait")
    w.voice(loud=0.0)  # a microphone that is switched off
    hold(w)
    assert w.wait(lambda: w.find("It works."), 3) and w.wait(lambda: w.find("It hasn't heard you yet."), 3) and w.wait(lambda: w.engine.notice, 3) and w.find(w.engine.notice)
    assert not w.find("While you wait"), "what doesn't work comes first"
    w.voice()
    hold(w, 2.5)
    assert w.wait(lambda: w.find("It hears you."), 3) and w.find("While you wait") and not w.find("Next").property("enabled")
    w.hub._set_status(dict(READY))
    w.wait()
    assert w.find("The key and the microphone") and w.find("Next").property("enabled"), "nobody is moved on without a click"
    assert w.store.history() == [] and w.complaints == []


def test_trying_the_key_keeps_nothing_and_needs_no_model(first, monkeypatch):
    """Also if the model is there: the page says that nothing is written down."""
    w = first
    ready(w, monkeypatch)
    for name in ("transcribe", "peek", "check", "hurry"):
        monkeypatch.setattr(w.client, name, lambda *a, name=name, **k: pytest.fail(name))
    w.engine._on_key("down", 100.0)
    assert w.wait(lambda: w.engine.recorder and w.engine.recorder.seconds > 5.5, 12), "longer than the sentence, so with a pause at the end, at which a dictation would be heard"
    session = w.engine.session
    assert session.trying and session.spool is None and session.ident is None and not list((DATA_DIR / "untranscribed").glob("live-*")) and not w.client._needed
    w.hub.tries.page = ""  # another window came to the front meanwhile
    w.engine._on_key("up", 105.5)
    assert w.wait(lambda: w.find("It hears you."), 3)
    w.wait(seconds=0.4)
    assert w.pasted == [] and w.store.history() == [] and w.engine.state == "idle" and not w.engine.pending
    w.hub.tries.page = "check"
    monkeypatch.setattr(audio, "open_source", lambda *a: (_ for _ in ()).throw(OSError("gone")))
    w.engine._on_key("down", 200.0)
    assert w.wait(lambda: w.engine.state == "notice", 3) and not w.engine.pending, "a microphone that can't be opened"


def test_another_key_than_the_one_for_dictating(first, monkeypatch):
    w = first
    ready(w, monkeypatch)
    w.press(Qt.Key.Key_Control)
    assert w.wait(lambda: says(w, "That was another key, not "), 1)
    w.engine._on_key("down", 100.0)
    assert w.wait(lambda: w.find("It works."), 2) and not says(w, "That was another key")
    w.engine.cancel(silent=True)
    w.hub._set_status({**READY, "permission": "Let LibreWispr notice your dictation key."})
    choice = next(c for c in w.items() if c.property("label") == "Dictation key")
    choice.picked.emit("F9")
    w.wait()
    assert w.config["hotkey"] == "F9" and not w.find("It works."), "the new one has to show that it works, too"
    w.press(Qt.Key.Key_Control)
    w.wait(seconds=0.4)
    assert not says(w, "That was another key"), "without the permission, no key arrives, and that is already said"


def test_a_click_on_the_pill_says_nothing_about_the_key(first, monkeypatch):
    w = first
    ready(w, monkeypatch)
    w.engine.toggle()
    assert w.wait(lambda: w.engine.recorder and w.engine.recorder.seconds > 2.5, 8)
    w.engine.toggle()
    assert w.wait(lambda: w.find("It hears you."), 3) and not w.find("It works.")


def test_looking_at_another_page_meanwhile(first, monkeypatch):
    w = first
    ready(w, monkeypatch)
    w.first("free")
    note(w, "one two three four five six seven eight nine ten eleven twelve", 5.0)
    w.page(2).page(0)
    assert w.find("Two taps for hands-free") and w.hub.tries.words == 12, "it goes on where they were"
    w.first("check")
    w.page(2).page(0)
    assert w.find("The key and the microphone") and w.complaints == []


def test_the_window_notices_a_permission_soon(first, monkeypatch):
    w, needed = first, ["Let LibreWispr notice your dictation key."]
    monkeypatch.setattr(app, "permission_needed", lambda: needed[0])
    w.hub._set_status({**READY, "permission": needed[0]})
    w.wait()
    assert w.find(needed[0])
    asked, needed[0] = needed[0], ""
    assert w.wait(lambda: not w.find(asked), 3)


@pytest.fixture
def pill(first):
    """The real pill, next to the window."""
    from PySide6.QtCore import QUrl
    first.qml.load(QUrl.fromLocalFile(str(app.UI / "Pill.qml")))
    pill = first.qml.rootObjects()[-1]
    return lambda: next(c for c in first.items(pill.contentItem()) if c.property("shown") is not None and c.property("lift") is not None) if any(c.property("lift") is not None for c in first.items(pill.contentItem())) else None


@pytest.mark.parametrize("step", ["check", "hold"])
def test_what_is_in_the_way_stands_on_the_page_and_not_at_the_pill(first, pill, monkeypatch, step):
    """In the same words, with the same button."""
    w, did = first, []
    fault = faults.Fault("Your microphone is muted", "USB headset", "Unmute", lambda: did.append(1), goes_on=True)
    monkeypatch.setattr(w.engine, "_why", lambda rec, silent=True: fault)
    ready(w, monkeypatch)
    w.first(step)
    w.voice(loud=0.0)
    w.engine._on_key("down", 100.0)
    assert w.wait(lambda: w.find("Your microphone is muted") and w.find("USB headset") and w.find("Unmute"), 4) and w.engine.quiet, "while they are still talking"
    w.wait()
    assert pill() is None
    w.find("Unmute").click()
    assert did == [1] and w.engine.recorder, "and the dictation goes on, as with the button at the pill"
    w.engine._on_key("up", 103.0)
    assert w.wait(lambda: w.engine.state == "notice", 4) and w.find("Your microphone is muted"), "and when they have let go"
    w.wait()
    assert pill() is None and not w.engine._clear.isActive(), "it stays until the next one"
    w.find("Unmute").click()
    assert w.wait(lambda: not w.find("Your microphone is muted"), 1) and did == [1, 1] and w.complaints == []


def test_elsewhere_the_pill_says_it(first, pill, monkeypatch):
    w = first
    ready(w, monkeypatch)
    w.engine.tell("Your microphone is muted", "USB headset")
    w.wait()
    assert w.find("Your microphone is muted") and pill() is None
    w.hub.tries.page = ""  # another window came to the front
    w.wait()
    assert not w.find("Your microphone is muted") and pill() is not None


def test_another_microphone_is_chosen_on_the_page(first, monkeypatch):
    w = first
    ready(w, monkeypatch)
    w.engine.offer("Nothing can be heard. Is the microphone on?", "Choose a microphone", w.engine.chooseMicrophone.emit, "Listening to USB headset")
    w.wait()
    w.find("Choose a microphone").click()
    w.wait()
    assert next(c for c in w.items() if c.property("label") == "Microphone").property("down")


# --- the tries -----------------------------------------------------------------------------------------------

def test_three_tries_and_how_fast_that_was(first, monkeypatch):
    w = first
    ready(w, monkeypatch)
    w.find("Next").click()
    w.wait()
    assert w.find("Hold the key and talk") and not w.find("Back").property("checked") and w.win.activeFocusItem().property("placeholderText").startswith('Say: "Um, let\'s meet')
    hold(w)
    assert w.wait(lambda: says(w, "seconds after you let go."), 5) and w.pasted == ["This is me talking."]
    w.find("Next").click()
    w.wait()
    assert w.find("Two taps for hands-free") and not says(w, "seconds after"), "a new page is empty"
    hold(w)
    assert w.wait(lambda: says(w, "That was with the key held down."), 5), "it works all the same"
    twice(w)
    assert w.wait(lambda: says(w, "seconds after you tapped the key."), 5) and not says(w, "That was with the key held down.")
    w.find("Next").click()
    w.wait()
    assert w.find("Just talk")
    twice(w)
    assert w.wait(lambda: w.hub.tries.last, 5)
    seconds = w.store.db.execute("SELECT SUM(speech_s) FROM history").fetchone()[0]
    assert len(w.store.history()) == 4 and w.hub.tries.words == 20 and w.hub.tries.speed == round(20 / seconds * 60)
    for title in ("Your own words", "How your words are written", "What is kept", "That's all there is to it"):  # without words of their own
        w.find("Next").click()
        w.wait()
        assert w.find(title)
    assert w.find(str(w.hub.tries.speed)) and w.find("words a minute, just now") and w.find("words a minute, typing") and w.find(f"20 words in {round(seconds)} seconds")
    assert w.complaints == []


def test_nobody_leaves_before_their_words_are_there(first, monkeypatch):
    """Or they would land in the box of the next page."""
    w = first
    ready(w, monkeypatch)
    monkeypatch.setattr(w.engine, "_paste", lambda *a, **k: None)  # it takes its time
    w.first("hold")
    w.engine._on_key("down", 100.0)
    assert w.wait(lambda: w.engine.recorder and w.engine.recorder.seconds > 1, 8) and not w.find("Next").property("enabled") and w.find("Skip the rest").property("enabled")
    w.engine._on_key("up", 101.0)
    assert w.wait(lambda: w.hub.tries.last, 5) and not says(w, "seconds after you let go.") and not w.find("Next").property("enabled")
    w.win.activeFocusItem().setProperty("text", "This is me talking.")
    w.engine._set("idle")
    w.wait()
    assert says(w, "seconds after you let go.") and w.find("Next").property("enabled")


def test_the_first_sentence_waits_until_everything_was_done_once(first, monkeypatch):
    """A graphics chip takes seconds for what it does for the first time. That goes on while somebody tries the key, and has to be over before the first try."""
    w, done = first, []
    ready(w, monkeypatch)

    def ask(question, patience, over):
        time.sleep(0.05)
        if over():
            raise client.line.TakenBack
        done.append(1)
        yield b""
    monkeypatch.setattr(client.line, "ask", ask)
    monkeypatch.setattr(client.Client, "_built_in", lambda s: "text-edit-2b")
    monkeypatch.setattr(w.client, "_stream", lambda *a, **k: None)
    w.client.local_llm = SimpleNamespace(key="a", url="http://127.0.0.1:1/v1", running=True, on_processor=False, busy=nullcontext, turn=threading.Lock(), fresh=True, ensure=lambda name: True, stuck="", loaded=True, answered=lambda: None, unanswered=lambda *a, **k: None)
    w.client.warm_up()  # it has just arrived
    w.hub.readyChanged.emit()
    w.wait()
    assert not w.find("Next").property("enabled") and w.find("Getting ready, a few seconds")
    begun = time.monotonic()
    hold(w, 0.5)
    assert w.wait(lambda: w.find("Next").property("enabled"), 5) and len(done) >= client.SIZES and time.monotonic() - begun < 3, "the key was tried meanwhile, and nothing had to make way for that"
    assert not w.find("Getting ready, a few seconds")
    w.client._learning, w.client.learned = 1, 0.0  # and if it takes too long, nobody is kept
    w.hub.readyChanged.emit()
    w.wait()
    assert not w.find("Next").property("enabled")
    welcome(w).setProperty("impatient", True)
    w.wait()
    assert w.find("Next").property("enabled") and w.complaints == []


def test_their_own_words_first_while_the_rest_is_coming(first, monkeypatch):
    """They need no clean-up, and the example with a slip does."""
    w = first
    ready(w, monkeypatch)
    w.hub._set_status({**READY, "llm": False, "clean": "none"})
    w.hub._jobs = {locallm.recommended(): {"progress": 0.3, "stage": "Downloading", "error": ""}}
    w.hub.modelsChanged.emit()
    w.wait()
    w.find("Next").click()
    w.wait()
    assert w.find("Your own words") and w.find("Skip the rest")
    w.page(2).page(0)
    assert w.find("Your own words"), "also after a look at another page"
    w.find("Next").click()
    w.wait()
    assert w.find("How your words are written") and w.find("The part that tidies up is still on its way. Until it's here, all three come out the same.")
    w.find("Next").click()
    w.wait()
    assert w.find("Hold the key and talk") and w.find("The part that tidies up is still coming. For now, only the ums go.") and "no wait" not in w.win.activeFocusItem().property("placeholderText")
    w.first("talk")
    assert says(w, "What you take back goes too, once the part that tidies up is here.")
    w.first("hold")
    w.hub._jobs = {}
    w.hub._set_status(dict(READY))
    w.hub.modelsChanged.emit()
    w.wait()
    assert not says(w, "still coming") and "no wait" in w.win.activeFocusItem().property("placeholderText")
    w.first("talk")
    w.find("Next").click()
    w.wait()
    assert w.find("What is kept") and w.complaints == [], "the words and the style were asked before"


def test_whoever_is_elsewhere_hears_of_it_once_all_is_ready(first, monkeypatch):
    w, told, cleaner = first, [], locallm.recommended()
    monkeypatch.setattr(w.engine, "tell", lambda *a: told.append(a[0]))
    monkeypatch.setattr(app.QGuiApplication, "focusWindow", lambda: None)
    w.config.data["llm_local"] = cleaner
    ready(w, monkeypatch)
    assert told == [], "nobody has waited for anything"
    w.hub._next, w.hub._waited = [cleaner], True  # as after a download
    w.hub.prepare()
    assert w.wait(lambda: not w.hub.gettingReady, 2) and told == [], "the part that tidies up is still to come"
    w.hub._next, w.hub._jobs = [], {cleaner: {"progress": 0.5, "stage": "", "error": ""}}
    w.hub.readyChanged.emit()
    w.client._learning = 1
    w.hub._jobs = {}
    w.hub.readyChanged.emit()
    assert told == [], "and has just come"
    w.client._learning = 0
    w.hub.readyChanged.emit()
    w.hub.readyChanged.emit()
    assert told == ["LibreWispr is ready"]


@pytest.fixture
def slow(first, monkeypatch):
    """A clean-up model that has just arrived, and takes three seconds for its first texts."""
    w = first
    ready(w, monkeypatch)
    w.says = lambda heard: monkeypatch.setattr(w.client, "transcribe", lambda pcm, *a, **k: heard)
    w.says("Um the shopping list. New line. Milk and uh bread. New line. Three apples.")  # only a model can put that right, but nothing was taken back
    w.client.clean = MethodType(client.Client.clean, w.client)
    monkeypatch.setattr(client.Client, "_built_in", lambda s: "text-edit-2b")
    w.model = SimpleNamespace(key="a", url="http://127.0.0.1:1/v1", running=True, on_processor=False, busy=nullcontext, turn=threading.Lock(), fresh=False, loaded=True, stuck="",
                              ready=lambda name, wait, enough: True, ensure=lambda name: True, answered=lambda: None, unanswered=lambda error=False: None)
    w.client.local_llm, w.taking, w.client._learning = w.model, 3.0, 1
    w.config.data.update(cleanup=True, llm_source="builtin")

    def ask(question, patience, over):
        end = time.monotonic() + w.taking
        while time.monotonic() < end:
            if over():
                raise client.line.TakenBack
            time.sleep(0.005)
        yield b'data: {"choices": [{"delta": {"content": "' + w.answer.encode() + b'"}}]}'
    monkeypatch.setattr(client.line, "ask", ask)
    w.answer = "The shopping list."
    w.hub.readyChanged.emit()
    return w


def test_nobody_waits_for_a_model_that_is_used_for_the_first_time(slow):
    w = slow
    w.first("hold")
    assert w.find("The part that tidies up is getting ready. For now, only the ums go.") and "no wait" not in w.win.activeFocusItem().property("placeholderText")
    hold(w, 1.0)
    begun = time.monotonic()
    assert w.wait(lambda: w.pasted, 4) and time.monotonic() - begun < 1.6 and w.pasted[0] != w.answer, "quick, and a little untidy"
    w.client._learning, w.taking = 0, 1.2
    w.hub.readyChanged.emit()
    w.wait()
    assert not says(w, "getting ready")


@pytest.mark.parametrize("taking, tidy, least, most", [(1.6, True, 1.4, 3.4), (4.0, False, 2.3, 3.4)])
def test_what_was_taken_back_is_worth_a_longer_wait(slow, taking, tidy, least, most):
    """Without a model, it wouldn't be untidy but wrong. But that has an end, too."""
    w = slow
    w.says("Um can you send it by Friday, no wait, by Thursday?")
    w.answer, w.taking = "Can you send it by Thursday?", taking
    w.first("hold")
    hold(w, 1.0)
    begun = time.monotonic()
    assert w.wait(lambda: w.pasted, 6) and least < time.monotonic() - begun < most and (w.pasted[0] == w.answer) == tidy


def test_nor_for_one_that_is_still_being_loaded(slow):
    """The key goes up in the middle of it."""
    w = slow
    w.model.loaded, w.model.ready = False, MethodType(locallm.LocalServer.ready, w.model)
    w.model._looking, w.model._ready, w.model.name, w.model.ensure = False, threading.Event(), "", lambda name: time.sleep(4)
    w.first("hold")
    hold(w, 1.0)
    begun = time.monotonic()
    assert w.wait(lambda: w.pasted, 4) and time.monotonic() - begun < 1.6


def test_just_talk_waits_for_the_part_that_tidies_up(slow):
    """That's what this page is about."""
    w = slow
    w.first("free")
    assert not w.find("Next").property("enabled") and w.find("The part that tidies up is getting ready") and w.find("Skip the rest").property("enabled")
    w.client._learning = 0
    w.hub.readyChanged.emit()
    w.wait()
    w.find("Next").click()
    w.wait()
    assert w.find("Just talk") and w.complaints == []


def test_without_clean_up_nobody_is_promised_any(first, monkeypatch):
    w = first
    ready(w, monkeypatch)
    w.hub._set_status({**READY, "llm": False, "clean": "none"})
    w.first("hold")
    box = w.win.activeFocusItem()
    assert "no wait" not in box.property("placeholderText") and "Um, this is me talking" in box.property("placeholderText")
    w.hub._set_status(dict(READY))  # it has come meanwhile
    w.wait()
    assert "no wait" in box.property("placeholderText")


def test_nothing_was_understood(first, monkeypatch):
    from sotto.client import ServerError
    w = first
    ready(w, monkeypatch, heard="", text="")
    w.first("hold")
    hold(w)
    assert w.wait(lambda: w.engine.notice and w.find(w.engine.notice), 5) and w.hub.tries.words == 0 and w.find("Next").property("enabled"), "nobody has to get it right"

    def away(*a, **k):
        raise ServerError("Can't reach the speech server")
    monkeypatch.setattr(w.client, "transcribe", away)
    hold(w)
    assert w.wait(lambda: w.find("Can't reach the speech server") and w.find("Try again"), 8) and w.complaints == []


def test_a_single_tap_is_explained(first, monkeypatch):
    w = first
    ready(w, monkeypatch)
    w.faults = faults.Faults(w.engine, w.hub)
    w.faults._soon.setInterval(20)
    w.first("hold")
    w.engine._on_key("down", 100.0)
    w.engine._on_key("up", 100.1)
    assert w.wait(lambda: says(w, "for as long as you talk") and w.find("Or press it twice, and you can let go of it."), 3)


def note(w, raw, seconds, **more):
    s = type("Session", (), {"as_heard": False, "editing": False, "released": time.monotonic(), "seconds": seconds, **more})()
    return w.engine.lesson(s, {"raw": raw, "text": raw})


def test_a_computer_that_is_too_slow_to_tidy_up(first, monkeypatch):
    w = first
    ready(w, monkeypatch, heard="Let's meet on Friday, no wait, Thursday.")
    monkeypatch.setattr(w.client, "clean", lambda *a, **k: ("Let's meet on Friday, no wait, Thursday.", False))
    monkeypatch.setattr(type(w.client), "polisher", property(lambda s: "builtin"))
    monkeypatch.setattr(type(w.client), "cold", False)
    w.first("hold")
    hold(w)
    assert w.wait(lambda: says(w, "This one wasn't tidied up in time"), 5), "or it looks as if LibreWispr couldn't do what the page has just said"
    monkeypatch.setattr(type(w.client), "polisher", property(lambda s: ""))  # there is no such model
    hold(w)
    assert w.wait(lambda: w.hub.tries.last and not w.hub.tries.last["rough"], 5) and w.complaints == []


def test_the_number_is_only_there_if_it_means_something(first):
    t = first.hub.tries
    t.page = "try"
    assert not note(first, "one two three four five six", 2.0) and t.speed == 0, "six words are chance"
    note(first, "one two three four five six", 2.0)
    assert (t.words, t.seconds, t.speed) == (12, 4, 180)
    note(first, "今日は天気がいいですね。散歩に行きましょう。", 5.0)
    assert t.words == 12, "without spaces, nobody can count the words"
    note(first, "make it shorter", 5.0, editing=True)
    t.page = ""  # another window is in front
    note(first, "and something else entirely", 5.0)
    assert (t.words, t.seconds) == (12, 4) and t.last["raw"].startswith("今日")
    t.begin()
    assert (t.words, t.speed, t.last) == (0, 0, {})


def test_without_a_history_it_works_too(first, monkeypatch):
    w = first
    ready(w, monkeypatch)
    w.store.add("something from last year", "Something from last year.", "", 3, 600, True, True)
    w.config.data["history"] = False
    w.first("hold")
    hold(w)
    assert w.wait(lambda: w.hub.tries.last, 5) and w.hub.tries.last["text"] == "This is me talking."


# --- the end -------------------------------------------------------------------------------------------------

def test_only_programs_in_which_people_write():
    here = ["sotto", "Nemo", "firefox", "vlc", "Slack", "firefox", "com.mitchellh.ghostty", "spotify", "WINWORD", "msedge"]
    assert [p["label"] for p in tries.places([{"app": a, "id": n} for n, a in enumerate(here)])] == ["Firefox", "Slack", "Ghostty", "Word"]
    assert tries.places([{"app": "firefox", "id": 7}, {"app": "firefox", "id": 8}]) == [{"label": "Firefox", "id": 7}], "the window that was used last"
    for app_, name in (("Google Chrome", "Chrome"), ("chrome", "Chrome"), ("ms-teams", "Microsoft Teams"), ("olk", "Outlook"), ("Mail", "Mail"), ("org.gnome.TextEditor", "Text Editor"), ("Code", "VS Code"), ("notepad", "Notepad"), ("notepad++", "Notepad++"),
                       ("Gnome-terminal", "Terminal"), ("WindowsTerminal", "Terminal"), ("libreoffice-writer", "LibreOffice Writer"), ("org.telegram.desktop", "Telegram")):
        assert [p["label"] for p in tries.places([{"app": app_, "id": 1}])] == [name]


def test_the_open_programs_of_a_mac(monkeypatch, tmp_path):
    mac = fakemac.load(monkeypatch, tmp_path)
    m, went = mac.start(), []
    mac.quartz.CGWindowListCopyWindowInfo = lambda *a: [{"kCGWindowLayer": layer, "kCGWindowOwnerName": name, "kCGWindowOwnerPID": pid} for layer, name, pid in ((25, "Control Center", 9), (0, "LibreWispr", 1), (0, "Safari", 5), (0, "Mail", 6))]
    slack = type("App", (), {"activateWithOptions_": lambda self, how: went.append("activated")})()
    m.AppKit.NSRunningApplication = type("Running", (), {"runningApplicationWithProcessIdentifier_": staticmethod(lambda pid: slack if pid == 5 else None)})
    m.AppKit.NSApp = type("NSApp", (), {"yieldActivationToApplication_": staticmethod(lambda other: went.append("yielded"))})
    desktop = m.Desktop.__new__(m.Desktop)
    assert tries.places(desktop.programs()) == [{"label": "Safari", "id": 5}, {"label": "Mail", "id": 6}]
    desktop.go_to(5)
    assert went == ["yielded", "activated"]
    desktop.go_to(77)  # it has ended meanwhile
    assert went == ["yielded", "activated"]


def test_the_open_programs_of_windows(monkeypatch):
    m, _ = fakewindows.load(monkeypatch)
    names, went = {10: "LibreWispr", 11: "slack", 12: "explorer", 13: "WINWORD", 14: "notepad"}, []
    for name, do in (("EnumWindows", lambda each, _: all(each(h, None) for h in names)), ("IsWindowVisible", lambda h: h.value != 14), ("GetWindowTextLengthW", lambda h: 5),
                     ("IsIconic", lambda h: h.value == 13), ("ShowWindow", lambda h, how: went.append((h.value, how))), ("SetForegroundWindow", lambda h: went.append(h.value))):
        monkeypatch.setattr(m.user32, name, fakewindows.Any(do), raising=False)
    monkeypatch.setattr(m, "_program", lambda h: (names[h], 1))
    desktop = m.Desktop.__new__(m.Desktop)
    assert tries.places(desktop.programs()) == [{"label": "Slack", "id": 11}, {"label": "Word", "id": 13}]
    desktop.go_to(11)
    desktop.go_to(13)
    assert went == [11, (13, 9), 13], "one that is put away comes back first"


def test_out_into_another_program(first, monkeypatch):
    w, went, told = first, [], []
    monkeypatch.setattr(app, "start_at_login", lambda on: None)
    desktop = w.engine.desktop.__class__
    monkeypatch.setattr(desktop, "programs", lambda s: [{"id": 5, "app": "Slack"}, {"id": 6, "app": "vlc"}], raising=False)
    monkeypatch.setattr(desktop, "go_to", lambda s, program: went.append(program), raising=False)
    monkeypatch.setattr(w.engine, "tell", lambda *a: told.append(a))
    ready(w, monkeypatch)
    w.first("end")
    assert w.find("Try it now in a program that is open") and not w.find("vlc") and not w.find("words a minute, typing"), "nobody has said anything, so there's no number"
    w.find("Slack").click()
    assert w.wait(lambda: told, 2) and went == [5] and w.config["setup_done"] and not w.win.isVisible() and told[0][0] == "Click where you want to write"


def test_words_typed_while_waiting_are_kept(first, monkeypatch):
    w = first
    monkeypatch.setattr(app, "start_at_login", lambda on: None)
    w.hub._jobs = {w.config["stt_local"]: {"progress": 0.1, "stage": "", "error": ""}}
    w.hub.modelsChanged.emit()
    w.engine._set("recording")
    w.engine._set("idle")
    w.engine.rehearsed.emit(True)
    w.wait()
    field = next(c for c in w.items() if c.property("label") == "Words, with commas in between")
    field.setProperty("text", "Kubernetes, Priya")
    ready(w, monkeypatch)
    assert w.find("While you wait"), "it doesn't vanish while somebody types"
    w.first("words")
    assert w.find("Kyra, Nguyen, Kubernetes, Priya") and w.find("Add them without saying them"), "they are there already"
    w.first("check")
    welcome(w).setProperty("asked", False)  # and somebody who skips that step
    w.first("hold")
    w.find("Skip the rest").click()
    w.wait()
    w.find("Start using LibreWispr").click()
    w.wait()
    assert {x["word"] for x in w.store.words()} == {"Kyra", "Nguyen", "Kubernetes", "Priya"} and w.config["name"] == "Kyra" and w.complaints == []


# --- again, and never ----------------------------------------------------------------------------------------

def test_whoever_has_used_it_before_never_sees_it(window):
    w = window()
    assert w.find(w.hub.greeting) and not any(c.property("steps") is not None for c in w.items())


@pytest.mark.parametrize("where", ["home", "settings"])
def test_the_tries_can_be_found_again(window, monkeypatch, where):
    monkeypatch.setattr(app, "start_at_login", lambda on: pytest.fail("that was settled in the first run"))
    w = window(updates="no")
    w.hub._set_status(dict(READY))
    if where == "home":
        w.find("<a href='practise'>Practise the three ways to dictate</a>").followed.emit()
    else:
        w.page("settings").find("Start").click()
    w.wait()
    assert w.find("Hold the key and talk") and w.find("Skip the rest")
    w.find("Next").click()
    w.wait()
    w.press(Qt.Key.Key_Escape)
    assert w.find("Hold the key and talk"), "one step back"
    w.press(Qt.Key.Key_Escape)
    assert w.find(w.hub.greeting) and w.win.isVisible(), "and then to where they came from"
    w.win.practise()
    w.wait()
    w.find("Skip the rest").click()
    w.wait()
    assert not w.find("Tell me about new versions")
    w.find("Done").click()
    w.wait()
    assert w.find(w.hub.greeting) and w.config["updates"] == "no" and w.complaints == []


def test_with_a_server_the_first_run_goes_on(first, monkeypatch):
    w = first
    w.find("<a href='models'>Choose something else</a>") or w.hub.openPage.emit("models")
    w.wait()
    w.hub._set_met({"stt_source": "server", "stt_url": "https://example.com/v1", "server_certs": {}}, "Connected.", "")
    w.wait()
    w.hub._set_status(dict(READY))
    w.wait()
    assert not w.config["setup_done"]
    w.find("Try it out").click()
    w.wait()
    assert w.find("The key and the microphone") and w.find("Next").property("enabled") and not w.find("Download") and not says(w, "Downloading")


# --- for everybody -------------------------------------------------------------------------------------------

def test_with_the_keyboard_alone(first, monkeypatch):
    w = first
    monkeypatch.setattr(app, "start_at_login", lambda on: None)
    ready(w, monkeypatch)

    def tab_to(text):
        for _ in range(20):  # past all pages in the list on the left
            if w.win.activeFocusItem().property("text") == text:
                return w.press(Qt.Key.Key_Return)
            w.press(Qt.Key.Key_Tab)
        raise AssertionError(f"{text} can't be reached")
    tab_to("Next")
    box = w.win.activeFocusItem()
    assert box.property("placeholderText")
    w.press(Qt.Key.Key_Tab)
    assert box.property("text") == "" and w.win.activeFocusItem() is not box, "Tab moves on, and isn't typed"
    tab_to("Skip the rest")
    assert w.win.activeFocusItem().property("text") == "Start using LibreWispr"
    w.press(Qt.Key.Key_Return)
    assert w.config["setup_done"] and w.complaints == []


@pytest.mark.parametrize("width, height", [(1080, 740), (820, 560)])
def test_the_way_on_is_always_in_view(first, monkeypatch, width, height):
    w = first
    ready(w, monkeypatch)
    monkeypatch.setattr(w.engine.desktop.__class__, "programs", lambda s: [{"id": 5, "app": "Slack"}], raising=False)
    w.hub._rival, w.hub._permission = "Wispr Flow", "Let LibreWispr notice your dictation key and type into your other apps."
    w.hub.rivalChanged.emit()
    w.hub.statusChanged.emit()
    w.win.setWidth(width)
    w.win.setHeight(height)
    w.wait()
    titles = {"uses": "What will you use it for?", "check": "The key and the microphone", "hold": "Hold the key and talk", "free": "Two taps for hands-free", "talk": "Just talk", "words": "Your own words",
              "style": "How your words are written", "FirstNotes": "Written notes", "FirstCalls": "When a call begins", "FirstRewrites": "Rewriting a text", "kept": "What is kept", "end": "That's all there is to it"}
    for what in ("notes", "rewrites"):
        welcome(w).tick(what, True)
    for step in titles:
        page = w.first(step)
        if step in ("hold", "free", "talk"):
            note(w, "um " + "and so on and so on " * 30, 20.0)
            w.wait()
        on = w.find("Start using LibreWispr" if step == "end" else "Next")
        at = on.mapToScene(QPointF(on.width(), on.height()))
        assert at.x() < width and at.y() < height and page.width() > 0
        title = w.find(titles[step])
        assert title.property("contentWidth") <= title.width(), step
    asks = w.find("Once a day, LibreWispr asks GitHub which version is the newest. Nothing but that question is sent.")
    assert w.find("words a minute, just now") and asks.mapToScene(QPointF(0, asks.height())).y() < on.mapToScene(QPointF(0, 0)).y(), "nobody leaves without having seen what is on"
    assert w.complaints == []
