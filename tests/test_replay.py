"""Hearing a dictation again: only if somebody wants that, only here, and not for longer than they said."""
import os
import re
import threading
import time
import wave
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from test_paste import desk  # noqa: F401
from test_report import dictate

from sotto import audio, kept, localstt, replay, report
from sotto.client import ServerError

DAY = 86400
with wave.open(str(Path(__file__).parent / "data/speech.wav")) as f:
    SPEECH = f.readframes(f.getnframes())


@pytest.fixture(autouse=True)
def nothing_is_played(monkeypatch):
    """Not through the speakers of whoever runs the tests."""
    done = []

    def play(pcm, stop):
        done.append(pcm)
        stop.wait(3)
    monkeypatch.setattr(replay, "play", play)
    return done


def files(w) -> list[str]:
    return sorted(w.hub.replay.there())


def say(w, words="So this is what somebody says.", ago=0, sound=SPEECH):
    """One dictation, with its sound if that is kept."""
    n = w.store.add(words.lower(), words, "Slack", 5, 500, True, True, kind="work", plain=words)
    if ago:
        with w.store.db:
            w.store.db.execute("UPDATE history SET ts=ts-? WHERE id=?", (ago * DAY, n))
    w.hub.replay.keep(n, sound)
    assert w.wait(lambda: not any(t.name == "sotto-keep" for t in threading.enumerate()), 5)
    w.hub.dataChanged.emit()
    w.wait()
    return n


def test_the_format_is_small_and_nothing_is_missing(tmp_path):
    packed = replay.pack(SPEECH)
    assert len(packed) < len(SPEECH) / 10
    (tmp_path / "x.opus").write_bytes(packed)
    again = replay.unpack(tmp_path / "x.opus")
    assert abs(len(again) - len(SPEECH)) < audio.RATE * 2 * 0.1
    loud = [[np.sqrt(np.mean(np.frombuffer(p[i:i + 6400], "<i2").astype(float) ** 2)) for i in range(0, len(SPEECH) - 12800, 6400)] for p in (SPEECH, again)]
    assert np.corrcoef(*loud)[0, 1] > 0.98
    (tmp_path / "bad.opus").write_bytes(packed[:20])
    with pytest.raises(RuntimeError):
        replay.unpack(tmp_path / "bad.opus")
    with pytest.raises(RuntimeError):
        replay.unpack(tmp_path / "missing.wav")


def test_nothing_is_kept_unless_somebody_wants_it(desk, monkeypatch):
    dictate(desk, monkeypatch, "This is what I said to Anna about it", lambda: desk.store.history())
    settled(desk)
    assert desk.config["keep_said"] == 0 and len(desk.store.history()) == 1 and files(desk) == []


def test_a_real_dictation_can_be_heard_again(desk, monkeypatch, nothing_is_played):
    desk.hub.set("keep_said", 7)
    dictate(desk, monkeypatch, "This is what I said to Anna about it", lambda: desk.desk.pasted)
    assert desk.wait(lambda: files(desk) and not files(desk)[0].endswith(".part"), 3)
    row = desk.store.history()[0]
    path = desk.hub.replay.of(row)
    assert path.name in files(desk) and abs(len(replay.unpack(path)) / 32000 - row["speech_s"]) < 0.1
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600 and path.parent.stat().st_mode & 0o777 == 0o700
    desk.hub.replay.play(row["id"])
    assert desk.wait(lambda: nothing_is_played, 3) and desk.hub.replay.playing == row["id"]
    dictate(desk, monkeypatch, "And this is what I said to her after that", lambda: len(desk.desk.pasted) > 1)
    assert desk.hub.replay.playing == 0, "the microphone would hear it"


def settled(w):
    """Whatever was going to be kept is there."""
    w.wait(seconds=0.3)
    assert w.wait(lambda: not w.engine._books and not any(t.name == "sotto-keep" for t in threading.enumerate()), 5)


def test_not_from_a_private_window(desk, monkeypatch):
    desk.hub.set("keep_said", 7)
    desk.desk.front = {**desk.desk.front, "title": "Bank \u2014 Mozilla Firefox Private Browsing"}
    dictate(desk, monkeypatch, "This is what I said to Anna about it", lambda: desk.store.history())
    settled(desk)
    assert files(desk) == [] and len(desk.store.history()) == 1
    desk.desk.front = {**desk.desk.front, "title": "Bank \u2014 Mozilla Firefox"}
    dictate(desk, monkeypatch, "And this is what I said to her after that", lambda: len(desk.store.history()) == 2)
    settled(desk)
    assert files(desk) == [desk.hub.replay.name(desk.store.history()[0])], "and from any other it is"


def test_not_without_a_history(desk, monkeypatch):
    desk.hub.set("keep_said", 7)
    desk.hub.set("history", False)
    dictate(desk, monkeypatch, "This is what I said to Anna about it", lambda: desk.desk.pasted)
    settled(desk)
    assert files(desk) == [] and desk.store.history() == []


@pytest.mark.parametrize("title, private", [("New Incognito Tab - Google Chrome", True), ("Start - [InPrivate] - Microsoft Edge", True), ("Bank \u2013 Mozilla Firefox Privater Modus", True), ("Banque \u2014 Navigation privée de Mozilla Firefox", True),
                                            ("Private Internet Access - Chrome", False), ("Re: private matters - Outlook", False), ("Cognito docs - Safari", False), ("", False)])
def test_private_windows_by_their_titles(title, private):
    assert bool(replay.PRIVATE.search(title)) == private


def test_the_sound_goes_with_the_dictation(window):
    w = window(keep_said=30)
    first, second = say(w), say(w)
    assert len(files(w)) == 2
    w.hub.deleteEntry(second)
    w.wait()
    assert len(files(w)) == 2, "it can still be got back"
    w.hub.emptyBin()
    assert files(w) == [w.hub.replay.name(w.store.entry(first))]
    third = w.store.add("x", "Another one.", "", 1, 1, True, True)
    assert third == second and not w.hub.replay.of(w.store.entry(third)), "it has the number of the deleted one, and not its sound"
    with w.store.db:
        w.store.db.execute("DELETE FROM history")  # as when another device has deleted it
    w.hub.deleted.emit()
    assert files(w) == []


def test_files_from_before_have_another_name(window):
    w = window(keep_said=30)
    n = say(w)
    file = w.hub.replay.of(w.store.entry(n))
    file.rename(file.with_name(f"{n}-{file.name}"))
    w.hub.replay.sweep()
    assert w.hub.replay.of(w.store.entry(n)) == file


def test_it_goes_after_as_many_days_as_somebody_chose(window):
    w = window(keep_said=30)
    say(w, ago=29), say(w, ago=5), say(w)
    old = say(w, ago=31)
    w.hub.prune()
    assert len(files(w)) == 3 and w.store.entry(old), "the text stays"
    w.hub.set("keep_said", 1)
    assert len(files(w)) == 1
    w.hub.set("keep_said", 0)
    assert files(w) == [] and len(w.store.history()) == 4


def test_clearing_the_history_and_keep_for_take_it_along(window):
    w = window(keep_said=30)
    say(w, ago=9), say(w)
    w.hub.set("keep_days", 7)
    assert len(files(w)) == 1
    w.hub.clearHistory()
    assert files(w) == []


def test_it_goes_nowhere_else(window, tmp_path):
    w = window(keep_said=30)
    n = say(w)
    me = kept.Kept(w.store.db, kept.Styles(w.config))
    me.me = "A"
    assert set(me.read("history", str(n))) == {"ts", "raw", "text", "app", "words", "speech_s", "latency_ms", "polished", "folder", "device"}, "what syncs says nothing of it"
    assert w.store.entry(n)["audio"] == "" and w.store.kept_audio() == set()
    about = report.put_together(w.hub, ["1 x 1 at 100 %"])
    assert files(w)[0] not in about and not re.search(r"[\\/]said\b|\bsaid[\\/]", str(about)) and "keep_said" in about  # our own messages may be in there: "Typed as you said it"


def test_a_full_disk_costs_only_the_sound(window, monkeypatch):
    w = window(keep_said=30)
    monkeypatch.setattr(replay.os, "open", lambda *a: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    n = say(w)
    assert files(w) == [] and w.store.entry(n)["text"] and not w.hub.replay.of(w.store.entry(n))


def entry(w):
    return next(c for c in w.items() if c.property("showRaw") is not None)


def button(w, text):
    return next((c for c in w.items(entry(w)) if c.property("text") == text and c.metaObject().className().startswith(("IconBtn", "Btn"))), None)


def test_the_button_in_the_history(window, nothing_is_played):
    QAccessible.setActive(True)
    w = window()
    say(w)
    assert not button(w, "Play what you said"), "there is nothing to play"
    w.hub.set("keep_said", 30)
    say(w, "Another one.")
    play = button(w, "Play what you said")
    assert QAccessible.queryAccessibleInterface(play).text(QAccessible.Text.Name) == "Play what you said"
    play.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    w.press(Qt.Key.Key_Return)
    assert w.wait(lambda: nothing_is_played, 3) and button(w, "Stop") and w.win.activeFocusItem() == play
    w.press(Qt.Key.Key_Space)
    assert w.hub.replay.playing == 0 and button(w, "Play what you said")
    w.press(Qt.Key.Key_Return)
    w.win.close()
    w.wait()
    assert w.hub.replay.playing == 0 and w.complaints == []


def test_a_failed_one_can_be_heard_before_its_tried_again(window, tmp_path, nothing_is_played):
    w = window()
    sound = tmp_path / "failed.wav"
    sound.write_bytes(audio.wav_bytes(SPEECH))
    n = w.store.add_failed("Slack", 5, "The server was away", str(sound))
    w.hub.dataChanged.emit()
    w.wait()
    button(w, "Play what you said").click()
    assert w.wait(lambda: nothing_is_played, 3)
    w.hub.replay.stop()
    w.config.data["keep_said"] = 7
    w.client.check = lambda warm=False, about=None: {"ok": True}
    w.client.transcribe = lambda pcm: "here it is"
    w.hub.retryEntry(n)
    assert w.wait(lambda: files(w) and not files(w)[0].endswith(".part"), 4) and not sound.exists()
    assert w.hub.replay.of(w.store.entry(n)), "from then on it's like any other"


def test_what_cant_be_played_says_why(window, monkeypatch):
    w, told = window(keep_said=30), []
    n = say(w)
    w.hub.toast.connect(told.append)

    def broken(*_):
        raise RuntimeError("The sound can't be played right now")
    monkeypatch.setattr(replay, "play", broken)
    w.hub.replay.play(n)
    assert w.wait(lambda: told, 3) and told == ["The sound can't be played right now"] and w.hub.replay.playing == 0
    w.hub.replay.of(w.store.entry(n)).unlink()
    w.hub.replay.play(n)
    assert told[-1] == "The recording is gone"


class Ear:
    """Stands in for a speech model."""
    made: list = []

    def __init__(self, *_):
        self.asked, self.closed = [], False
        Ear.made.append(self)

    def transcribe(self, name, pcm, language="", clean=False, talk="", over=None):
        self.asked.append((name, language, len(pcm)))
        return f"das ist {name} in {language or 'no language'}"

    def close(self):
        self.closed = True

    stop = hurry = close

    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.fixture
def ears(window, monkeypatch):
    monkeypatch.setattr(localstt, "installed", lambda m: m in ("cohere", "parakeet-small"))
    monkeypatch.setattr(replay, "memory_gb", lambda: 32)
    w = window(keep_said=30, stt_source="builtin", stt_local="cohere")
    w.client.local = Ear()
    Ear.made = []
    monkeypatch.setattr(localstt, "Recognizer", Ear)
    w.n = w.engine._last_id = say(w)
    w.engine._last_text = "So this is what somebody says."
    return w


def opened(w):
    entry(w).setProperty("showRaw", True)
    w.wait()


def test_recognizing_it_again_replaces_nothing_by_itself(ears):
    w = ears
    opened(w)
    w.find("Recognize it again").click()
    assert w.wait(lambda: w.hub.replay.view.get("busy") is False, 4)
    w.wait()
    assert [a[:2] for a in w.client.local.asked] == [("cohere", "")] and not any(e.asked for e in Ear.made), "the model that is in memory anyway, and no other"
    assert w.store.entry(w.n)["text"] == "So this is what somebody says." and w.find("Das ist cohere in no language")
    w.find("Leave it as it was").click()
    w.wait()
    assert w.store.entry(w.n)["text"] == "So this is what somebody says." and not w.find("Use this instead")
    w.find("Recognize it again").click()
    assert w.wait(lambda: w.hub.replay.view.get("busy") is False, 4)
    w.wait()
    w.find("Use this instead").click()
    w.wait()
    row = w.store.entry(w.n)
    assert w.engine._last_text == row["text"], "pasting the last one again pastes this"
    assert row["text"] == "Das ist cohere in no language" and row["raw"] == "das ist cohere in no language" and row["words"] == 6 and w.hub.replay.view == {} and w.complaints == []


def test_with_another_model_and_in_another_language(ears):
    w = ears
    opened(w)
    model, language = (next(c for c in w.items() if c.objectName() == n) for n in ("againModel", "againLanguage"))
    assert [m["value"] for m in w.hub.replay.models] == ["cohere", "parakeet-small"]
    language.picked.emit("de")
    w.wait()
    w.find("Recognize it again").click()
    assert w.wait(lambda: w.hub.replay.view.get("busy") is False, 4)
    assert w.client.local.asked[-1][:2] == ("cohere", "de") and w.config["language"] == "" and w.config["stt_local"] == "cohere", "only this once"
    w.hub.replay.leave()
    model.picked.emit("parakeet-small")
    w.wait()
    assert not language.isVisible(), "that one can't be told"
    before = len(w.client.local.asked)
    w.find("Recognize it again").click()
    assert w.wait(lambda: w.hub.replay.view.get("busy") is False, 4)
    assert len(w.client.local.asked) == before and any(e.asked and e.asked[0][:2] == ("parakeet-small", "") and e.closed for e in Ear.made), "it's loaded for this, and goes again"


def test_with_little_memory_there_is_only_the_model_in_use(ears, monkeypatch):
    monkeypatch.setattr(replay, "memory_gb", lambda: 8)
    assert [m["value"] for m in ears.hub.replay.models] == ["cohere"]


def test_the_same_again_and_a_server_that_is_away(ears, monkeypatch):
    w = ears
    opened(w)
    monkeypatch.setattr(replay, "recognize", lambda *a: ("so this is what somebody says", "So this is what somebody says."))
    w.find("Recognize it again").click()
    assert w.wait(lambda: w.find("It comes out the same."), 3) and not w.find("Use this instead")

    def away(*a):
        raise ServerError("Can't reach the speech server")
    monkeypatch.setattr(replay, "recognize", away)
    w.find("Recognize it again").click()
    assert w.wait(lambda: w.find("Can't reach the speech server"), 3) and not w.find("Use this instead")
    assert w.store.entry(w.n)["text"] == "So this is what somebody says."


def test_the_setting_is_where_the_history_is(window):
    w = window().page("settings")
    row = next(c for c in w.items() if c.property("title") == "Keep the sound of dictations")
    assert row.opacity() == 1 and "deleted with the dictation or after this time" in row.property("detail")
    w.hub.set("history", False)
    w.wait()
    assert row.opacity() < 1
    begun = time.monotonic()
    w.hub.replay.sweep()
    assert time.monotonic() - begun < 0.5


def test_the_tool_that_listens_allows_for_silence_and_for_nothing_else(monkeypatch):
    """tests/tools/replay.py says whether a dictation was really heard. A slow computer leaves gaps in what it plays, but another sound, or a spoiled one, must never pass."""
    folder = Path(__file__).parent
    monkeypatch.syspath_prepend(str(folder / "tools"))
    from alike import heard

    def sound(name):
        with wave.open(str(folder / f"data/{name}.wav")) as f:
            return f.readframes(f.getnframes())
    said, rng = sound("speech"), np.random.default_rng(3)
    x = np.frombuffer(said, "<i2")

    def played(*parts, before=1.0):
        """With silence around it, nearly: the sound card hums a little."""
        whole = np.concatenate([np.zeros(int(16000 * before)), *parts, np.zeros(16000)]) * 0.6
        return (whole + rng.normal(0, 4, len(whole))).astype("<i2").tobytes()

    def silence(seconds):
        return np.zeros(int(16000 * seconds))
    like, gaps = heard(played(x, before=1.013), said)
    assert like > 0.98 and not gaps
    for parts, longest in (((x[:16000], silence(0.3), x[16000:]), 0.35), ((x[:9000], silence(0.12), x[9000:41000], silence(0.45), x[41000:]), 0.5)):
        like, gaps = heard(played(*parts), said)
        assert like > 0.9 and gaps and max(gaps) <= longest, (like, gaps)
    n = len(x)
    wrong = {"nothing": silence(5), "another sentence": np.frombuffer(sound("names"), "<i2"), "a third one": np.frombuffer(sound("code"), "<i2"), "backwards": x[::-1], "too fast": x[np.arange(0, n, 1.12).astype(int)],
             "without its end": x[:n * 3 // 4], "without its middle": np.concatenate([x[:n // 3], x[n // 2:]]), "a second of it lost in silence": np.concatenate([x[:24000], silence(1), x[40000:]]),
             "only noise": rng.normal(0, 900, n), "much too loud": np.clip(x * 60.0, -9000, 9000), "in the wrong order": np.concatenate([x[n // 2:], x[:n // 2]])}
    for name, y in wrong.items():
        assert heard(played(y), said)[0] < 0.9, (name, heard(played(y), said))
