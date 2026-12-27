"""What somebody said is kept, also when nothing was understood, and nobody is cut off without a word."""
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from test_paste import desk  # noqa: F401

from sotto import audio, engine


def heard(desk, raw, seconds, voice=True, session=None):
    e = desk.engine
    s = session or e._new_session(desk.desk.front)
    s.talked, s.seconds, s.pcm = voice, seconds, [b"\0\0" * 1600]
    if s not in e.pending:
        e.pending.append(s)
    e._on_done(s, {"raw": raw, "text": raw, "polished": False})
    return s


def test_a_long_dictation_that_was_not_understood_waits_in_the_history(desk):
    s = heard(desk, "", 12)
    e = desk.engine
    assert (e.notice, e.action) == ("Didn't catch that", "Try again") and "history" in e.detail
    row = next(iter(e.store.history(limit=1)))
    assert row["failed"] and row["id"] == s.kept and engine.Path(row["audio"]).exists()


def test_trying_again_in_vain_does_not_keep_it_for_ever(desk, monkeypatch):
    s = heard(desk, "", 12)
    path = engine.Path(next(iter(desk.engine.store.history(limit=1)))["audio"])
    again = desk.engine._new_session(desk.desk.front)
    again.kept = s.kept
    heard(desk, "", 12, voice=False, session=again)
    assert desk.engine.notice == "Didn't catch that" and not desk.engine.action and not path.exists()


def test_a_cough_and_silence_are_not_kept(desk):
    heard(desk, "", 2)
    assert not desk.engine.action
    heard(desk, "", 60, voice=False)
    assert not desk.engine.action and not list(desk.engine.store.history(limit=5))


def test_what_was_taken_back_on_purpose_is_gone(desk):
    e, s = desk.engine, desk.engine._new_session(desk.desk.front)
    s.talked, s.seconds = True, 12
    e.pending.append(s)
    e._on_done(s, {"raw": "Send it. Scratch that.", "text": "", "polished": False})
    assert not e.action


def test_the_last_of_twenty_minutes_is_announced(desk, monkeypatch):
    e, stopped = desk.engine, []
    e.recorder = SimpleNamespace(seconds=1140, muted=False, source=SimpleNamespace(name=""), vad=SimpleNamespace(spoke=True, quiet_ms=0))
    e.session, e._state, e._free = SimpleNamespace(asking=False, remark="", reply=None), "recording", True
    monkeypatch.setattr(e, "stop", lambda: stopped.append(1))
    e._started = time.monotonic() - 18 * 60
    e._watchdog()
    assert not e.ending
    e._started = time.monotonic() - 19 * 60 - 1
    e._watchdog()
    assert e.ending and not stopped
    e._started = time.monotonic() - 20 * 60 - 1
    e._watchdog()
    assert stopped and "20 minutes" in e.session.remark
    e.recorder = None


def test_playing_with_the_key_is_no_dictation(desk, monkeypatch):
    """Tap, tap, tap: hands-free goes on and off again before anybody could say a word. All the microphone hears is the key and our own sounds."""
    e, asked = desk.engine, []
    monkeypatch.setattr(e, "_start", lambda free, **more: setattr(e, "recorder", object()))
    monkeypatch.setattr(e, "_settle", lambda: None)
    monkeypatch.setattr(e, "stop", lambda: asked.append("stop"))
    monkeypatch.setattr(e, "cancel", lambda silent=False: asked.append(("cancel", silent)))
    e.session = SimpleNamespace(reply=None, asking=False, trying=False)
    for gap, what in ((0.15, ("cancel", True)), (0.49, ("cancel", True)), (0.6, "stop"), (5, "stop")):
        asked.clear()
        e.recorder, e._free = object(), False
        e._tap.start()
        e._on_key("down", 100.0)  # the second tap
        assert e._free and not asked
        e._on_key("down", 100.0 + gap)
        assert asked == [what], gap
    e.recorder, e._free = None, False


def cancelled(desk, words, seconds=5):
    """A dictation that Escape has ended. Its sound says these words, if somebody listens to it after all."""
    e = desk.engine
    e.session = e._new_session(desk.desk.front)
    e.session.spool = e._untranscribed() / "live-1.pcm"
    e.session.spool.write_bytes(b"\0\0")
    e.recorder = SimpleNamespace(seconds=seconds, stop=lambda: words.encode(), source=SimpleNamespace(name=""))
    path = e.session.spool
    e.cancel()
    assert desk.wait(lambda: not path.exists(), 2), "it isn't on the disk"


def listens(monkeypatch):
    monkeypatch.setattr(engine.Session, "run", lambda s: None)
    monkeypatch.setattr(engine.Session, "finish", lambda s, pcm, *a: s.done(s, {"raw": pcm.decode(), "text": pcm.decode(), "polished": False}))


def test_a_cancelled_dictation_comes_back_with_the_key(desk, monkeypatch):
    """The button to undo it is gone after eight seconds. Who notices later pressed the key for the last one, and got the one before."""
    listens(monkeypatch)
    desk.say("Before.")
    cancelled(desk, "It is needed after all.")
    e = desk.engine
    e._dismiss()
    e.pasteLast()
    assert desk.wait(lambda: desk.desk.pasted[-1].strip() == "It is needed after all.", 2)
    desk.wait(lambda: not e.working, 3)
    e.pasteLast()
    assert desk.wait(lambda: len(desk.desk.pasted) == 3, 2) and "after all" in desk.desk.pasted[-1], "from then on it is the last one"


def test_the_next_dictation_drops_it(desk, monkeypatch):
    listens(monkeypatch)
    cancelled(desk, "Not this.")
    desk.engine._dismiss()
    desk.say("The next one.")
    desk.wait(lambda: not desk.engine.working, 3)
    desk.engine.pasteLast()
    assert desk.wait(lambda: len(desk.desk.pasted) == 2, 2) and "Not this" not in "".join(desk.desk.pasted) and desk.engine._cancelled is None


def test_undo_and_the_key_do_not_bring_it_twice(desk, monkeypatch):
    listens(monkeypatch)
    cancelled(desk, "Once.")
    desk.engine.act()
    assert desk.wait(lambda: desk.desk.pasted == ["Once."], 2) and desk.engine._cancelled is None


def test_a_tap_on_the_key_leaves_it_there(desk, monkeypatch):
    """Less than a second isn't kept, and doesn't take the place of what was."""
    listens(monkeypatch)
    cancelled(desk, "Still here.")
    cancelled(desk, "", 0.2)
    desk.engine.pasteLast()
    assert desk.wait(lambda: desk.desk.pasted == ["Still here."], 2)


# --- a dictation that never ends -------------------------------------------------------------------------------------

@pytest.fixture
def stuck(desk, monkeypatch):  # noqa: F811
    """The speech model hangs until somebody ends it. After that it's started anew, and hears."""
    monkeypatch.setattr(engine, "HANGS_S", 1)
    c, ended = desk.client, threading.Event()
    desk.config.data.update(stt_source="builtin", project_names=False)
    c.calls = []

    def transcribe(pcm, talk="", over=None):
        c.calls.append(len(pcm))
        if not ended.is_set():
            ended.wait(30)
            raise engine.ServerError("The speech model stopped working")
        return "These words are typed after all."
    monkeypatch.setattr(c, "transcribe", transcribe)
    monkeypatch.setattr(c, "unblock", ended.set)
    monkeypatch.setattr(audio, "voice", lambda *a, **k: True)
    c.ended = ended

    def begin(seconds=0.5):
        s = desk.engine._new_session(desk.desk.front)
        desk.engine.pending.append(s)
        s.start()
        s.finish(b"\1\0" * int(audio.RATE * seconds), time.monotonic())
        desk.engine._set("processing")
        return s
    desk.begin = begin
    yield desk
    ended.set()


def test_a_dictation_that_never_ends_is_given_up_and_can_be_tried_again(stuck):
    """It held up every later one for six seconds, and the pill said that it's working until LibreWispr was started anew."""
    e = stuck.engine
    first = stuck.begin()
    assert not stuck.wait(lambda: e.state != "processing", 1), "it has all the time that it may need"
    assert stuck.wait(lambda: e.notice == "That took too long", 10) and e.action == "Try again" and "history" in e.detail
    row = next(iter(e.store.history(limit=1)))
    assert row["failed"] and engine.Path(row["audio"]).stat().st_size > audio.RATE * 0.9 and e.pending == [] and not stuck.desk.pasted
    assert stuck.wait(stuck.client.ended.is_set, 2), "whoever listened to it is started anew"
    e.act()
    assert stuck.wait(lambda: stuck.desk.pasted, 3) and stuck.desk.pasted == ["These words are typed after all."]
    assert stuck.wait(lambda: not e.store.history(limit=1)[0]["failed"], 2) and first not in e.pending and stuck.wait(lambda: not e._patient.isActive(), 2)


def test_those_behind_it_have_their_time_again(stuck):
    e = stuck.engine
    stuck.begin()
    second = stuck.begin(1)
    assert stuck.wait(lambda: e.notice == "That took too long", 10) and e.pending == [second]


def test_a_model_that_is_being_loaded_is_waited_for(stuck, monkeypatch):
    monkeypatch.setattr(type(stuck.client), "loading", True)
    stuck.begin()
    assert not stuck.wait(lambda: stuck.engine.state != "processing", 3), "it wouldn't be there any sooner for the next try"
    monkeypatch.setattr(type(stuck.client), "loading", False)
    assert stuck.wait(lambda: stuck.engine.notice == "That took too long", 10)


def test_nor_is_the_last_piece_lost_if_the_microphone_hangs(stuck):
    e = stuck.engine
    s = e._new_session(stuck.desk.front)
    s.spool = e._untranscribed() / "live-2.pcm"
    s.spool.write_bytes(b"\1\0" * audio.RATE * 2)
    s.pcm = [b"\1\0" * audio.RATE]
    e.pending.append(s)
    e._set("processing")
    assert stuck.wait(lambda: e.notice == "That took too long", 10)
    assert engine.Path(next(iter(e.store.history(limit=1)))["audio"]).stat().st_size > audio.RATE * 4, "all that was on the disk"


def test_ten_minutes_on_a_slow_computer_are_not_given_up(stuck, monkeypatch):
    """After Undo or "Try again", all of it was one part, and it was given up while one half after the other was being heard. Each try ended like that."""
    monkeypatch.setattr(engine, "PART_S", 1)
    monkeypatch.setattr(engine, "HANGS_S", 4)  # a computer that is busy with other tests takes its time, too
    e, c, rng = stuck.engine, stuck.client, np.random.default_rng(1)
    n = audio.RATE * 240
    loud = np.sin(2 * np.pi * 0.05 * np.arange(n) / audio.RATE) > -0.95  # a pause every 20 seconds
    pcm = ((np.sin(2 * np.pi * 220 * np.arange(n) / audio.RATE) * loud * 6000) + rng.normal(size=n) * 20).astype("<i2").tobytes()

    def slowly(part, talk="", over=None):
        c.calls.append(len(part))
        time.sleep(len(part) / (audio.RATE * 2) * 0.05)  # the more sound, the longer
        return f"This is part {len(c.calls)}."
    monkeypatch.setattr(c, "transcribe", slowly)
    e.last = old = e._new_session(stuck.desk.front)
    old.pcm = [pcm]
    old.selected.set()
    e.act()
    assert stuck.wait(lambda: stuck.desk.pasted or e.notice, 60) and not e.notice, "five seconds without a step are the limit here, and it takes more than twice as long"
    assert len(c.calls) > 6 and sum(c.calls) == len(pcm) and stuck.desk.pasted[0].startswith("This is part 1. This is part 2.") and f"part {len(c.calls)}." in stuck.desk.pasted[-1]


def test_with_the_history_off_nothing_is_lost_when_the_message_has_gone(stuck):
    """The button at the pill was the only way back to it, for eight seconds."""
    e = stuck.engine
    stuck.config.data["history"] = False
    stuck.begin()
    assert stuck.wait(lambda: e.notice == "That took too long", 10) and e.detail == "Until you say something else, Alt + Shift + Z tries it again, too."
    assert not e.store.history(limit=1) and not list(e._untranscribed().iterdir()), "only in memory"
    e._dismiss()
    assert stuck.wait(stuck.client.ended.is_set, 2)
    e.pasteLast()
    assert stuck.wait(lambda: stuck.desk.pasted, 3) and stuck.desk.pasted == ["These words are typed after all."] and e._cancelled is None


def test_editing_has_more_time(stuck):
    e = stuck.engine
    s = e._new_session(stuck.desk.front, editing=True)
    e.pending.append(s)
    e._set("processing")
    assert not stuck.wait(lambda: e.state != "processing", 3)
    e.pending.clear()


# --- what nobody is waiting for takes its turn ------------------------------------------------------------------

def test_news_takes_nobodys_undo_away(desk):  # noqa: F811
    """Notes that were ready while "Cancelled" was up took its place, and with it the button that brings the words back."""
    e, did = desk.engine, []
    e.offer("Cancelled", "Undo", lambda: did.append("undo"))
    e.mention("Your notes are ready", "", "Open", lambda: did.append("open"))
    desk.wait(seconds=0.7)
    assert e.notice == "Cancelled" and e.action == "Undo"
    e.act()
    assert did == ["undo"] and desk.wait(lambda: e.state == "notice" and e.notice == "Your notes are ready", 2)
    e.act()
    assert did == ["undo", "open"] and not e._saying.isActive()


def test_news_during_a_dictation_comes_after_it(desk):  # noqa: F811
    """It was dropped without a word."""
    e = desk.engine
    e.recorder = object()
    e._set("recording")
    e.mention("Your notes are ready", "", "Open", lambda: None)
    e.mention("No notes this time. The disk is full")
    e.recorder = None
    e._set("processing")
    desk.wait(seconds=0.7)
    assert e.state == "processing", "nor does it hide that the words are on their way"
    e._set("idle")
    assert desk.wait(lambda: e.notice == "Your notes are ready" and e.state == "notice", 2)
    e.dismiss()
    assert desk.wait(lambda: e.notice == "No notes this time. The disk is full", 2), "one after the other"


def test_a_fault_is_said_at_once_where_there_is_nothing_to_press(desk):  # noqa: F811
    e = desk.engine
    e.tell("Taking notes of Zoom", "Esc in the next 5 seconds throws it away.")
    e.mention("Can't open the microphone")
    assert e.notice == "Can't open the microphone"
