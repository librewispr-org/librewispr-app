"""Long recordings: nothing that was said may get lost."""
import math
import os
import re
import sys
import time
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication
from test_audio import held, uncollected, without_sound  # noqa: F401

from sotto import notes as notes_module
from sotto.client import ServerError
from sotto.config import Config
from sotto.notes import Notes
from sotto.store import Store


class FakeClient:
    down = False
    writer = ""

    def __init__(self):
        self.lengths = []

    def check(self, warm=False, about=None):
        return {}

    def transcribe(self, pcm):
        if self.down:
            raise ServerError("Can't reach the speech server")
        self.lengths.append(len(pcm))
        return f"piece {len(self.lengths)}"

    def clean(self, raw, *a):
        return raw.capitalize() + ".", True


@pytest.fixture(scope="module")
def qt():
    return QApplication.instance() or QApplication([])


def spin(qt, until, seconds=8):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        qt.processEvents()
        if until():
            return True
        time.sleep(0.01)
    return False


def make(tmp_path, client, store, **settings):
    c = Config(tmp_path / "c.json")
    # Three bursts of noise with pauses between them, delivered as fast as the pipe allows.
    code = ("import sys,random,array\no=sys.stdout.buffer\n"
            "for k in range(3):\n o.write(array.array('h',[random.randint(-9000,9000) for _ in range(16000*13)]).tobytes()); o.write(bytes(32000))\n"
            "o.flush()\nimport time; time.sleep(30)")
    script = tmp_path / "mic.py"
    script.write_text(code)
    c.update({"sound": "off", "mic_command": f"{sys.executable} {script}", **settings})
    return Notes(c, store, client, tmp_path / "recordings")


def test_pieces_are_saved_in_order_and_audio_removed(qt, tmp_path):
    store, client = Store(":memory:"), FakeClient()
    n = make(tmp_path, client, store)
    n.start()
    assert spin(qt, lambda: len(store.parts(n.current)) >= 3)
    n.stop()
    assert spin(qt, lambda: n.waiting == 0)
    parts = store.parts(n.current)
    assert [p["text"] for p in parts][:3] == ["Piece 1.", "Piece 2.", "Piece 3."]
    assert parts[0]["start"] == 0 and 11 < parts[1]["start"] < 15
    assert sum(client.lengths) == n._take.bytes, "every second of audio reaches the transcriber exactly once"
    assert not list((tmp_path / "recordings").rglob("*.wav"))
    assert store.notes()[0]["seconds"] > 41
    n.shutdown()


def test_audio_waits_on_disk_while_the_server_is_down_and_survives_a_restart(qt, tmp_path, monkeypatch):
    monkeypatch.setattr(notes_module, "RETRY_S", 0.05)
    store, client = Store(":memory:"), FakeClient()
    client.down = True
    first = make(tmp_path, client, store)
    first.start()
    assert spin(qt, lambda: first.waiting >= 3 and first.trouble)
    first.shutdown()  # quit with nothing transcribed
    note = first.current
    assert store.parts(note) == [] and len(list((tmp_path / "recordings").rglob("*.wav"))) >= 3
    second = make(tmp_path, FakeClient(), store)
    assert spin(qt, lambda: second.waiting == 0)
    assert len(store.parts(note)) >= 3 and not list((tmp_path / "recordings").rglob("*.wav"))
    second.shutdown()


def fill(store):
    """No room for one more page: what SQLite says then is what it says on a full disk."""
    store.db.execute(f"PRAGMA max_page_count={store.db.execute('PRAGMA page_count').fetchone()[0]}")


def test_a_full_disk_ends_the_recording_and_says_until_when_it_goes(qt, tmp_path, monkeypatch):
    store, client, put, told = Store(tmp_path / "s.db"), FakeClient(), Notes._put, []
    n = make(tmp_path, client, store, keep_audio=True)
    n.failed.connect(told.append)

    def full(path, pcm):
        if int(path.name[:8]) >= 2 * notes_module.TURNS:
            raise OSError(28, "No space left on device")
        return put(path, pcm)
    monkeypatch.setattr(Notes, "_put", staticmethod(full))
    n.start()
    assert spin(qt, lambda: not n.active), "by itself"
    assert spin(qt, lambda: n.waiting == 0)
    spin(qt, lambda: False, 0.05)
    parts = store.parts(n.current)
    until = store.note(n.current)["seconds"]
    assert len(parts) == 2 and 25 < until < 32 and told == [f"The disk is full, so the recording stopped at 0:{int(until)}. Everything until then is safe"] == [n.cut_short[n.current]]
    monkeypatch.undo()
    n.start()
    assert n.active and spin(qt, lambda: len(store.parts(n.current)) >= 3), "with room again, everything works as before"
    n.stop()
    n.shutdown()


def test_text_that_cannot_be_saved_waits_with_its_sound(qt, tmp_path, monkeypatch):
    monkeypatch.setattr(notes_module, "RETRY_S", 0.02)
    store, client = Store(tmp_path / "s.db"), FakeClient()
    client.transcribe = lambda pcm: "long words " * 1000
    n = make(tmp_path, client, store)
    n.start()
    fill(store)
    assert spin(qt, lambda: n.trouble == "The disk is full")
    n.stop()
    pieces = n.waiting
    assert pieces and len(list((tmp_path / "recordings").rglob("*.wav"))) == pieces and not n.active and not store.parts(n.current)
    store.db.execute("PRAGMA max_page_count=1000000")
    assert spin(qt, lambda: n.waiting == 0) and len(store.parts(n.current)) == pieces and not n.trouble and not list((tmp_path / "recordings").rglob("*.wav"))
    n.shutdown()


def test_little_room_is_said_before_it_starts(qt, tmp_path, monkeypatch):
    n, told = make(tmp_path, FakeClient(), Store(":memory:")), []
    n.failed.connect(told.append)
    monkeypatch.setattr(n, "room", lambda: 3)
    n.start()
    assert not n.active and told == ["The disk is full, so nothing can be recorded"]
    monkeypatch.setattr(n, "room", lambda: 120)
    n.start()
    assert n.active and told[1:] == ["Only 120 MB are left on the disk. When it's full, the recording ends"]
    n.shutdown()


def test_keeping_audio_does_not_transcribe_it_twice(qt, tmp_path):
    store, client = Store(":memory:"), FakeClient()
    n = make(tmp_path, client, store, keep_audio=True)
    n.start()
    assert spin(qt, lambda: len(store.parts(n.current)) >= 3)
    n.stop()
    assert spin(qt, lambda: n.waiting == 0)
    n.shutdown()
    kept = len(list((tmp_path / "recordings").rglob("*.wav")))
    again = make(tmp_path, client, store, keep_audio=True)
    assert kept >= 3 and again.waiting == 0
    again.delete(n.current)
    assert not list((tmp_path / "recordings").rglob("*.wav")) and store.notes() == []
    again.shutdown()


def test_old_things_are_deleted_only_when_asked():
    s = Store(":memory:")
    old, new = s.new_note(), s.new_note()
    s.add_part(old, 0, 0, "x", "x")
    s.add("a", "a", "", 1, 1, True, True)
    s.db.execute("UPDATE notes SET started=started-86400*8 WHERE id=?", (old,))
    s.db.execute("UPDATE history SET ts=ts-86400*8")
    assert s.prune(0) == [] and len(s.notes()) == 2 and len(s.history()) == 1
    assert s.prune(30) == [] and s.prune(7, skip=old) == [] and len(s.notes()) == 2
    s.new_note()
    assert s.prune(7) == [old] and [n["id"] for n in s.notes()].count(new) == 1
    assert s.db.execute("SELECT COUNT(*) FROM parts").fetchone()[0] == 0 and s.history() == [] and s.words_said() == 0


def test_a_file_becomes_a_recording(qt, tmp_path):
    from pathlib import Path
    store, client = Store(":memory:"), FakeClient()
    n = make(tmp_path, client, store)
    speech = Path(__file__).parent / "data/speech.wav"
    note = n.importFile(str(speech))
    assert note and spin(qt, lambda: store.parts(note) and n.waiting == 0)
    got = store.notes()[0]
    assert got["name"] == "speech" and 5 < got["seconds"] < 5.4
    assert abs(sum(client.lengths) / 32000 - got["seconds"]) < 0.05
    told = []
    n.failed.connect(told.append)
    (tmp_path / "letter.txt").write_text("no sound here")
    assert n.importFile(str(tmp_path / "letter.txt")) == 0 and told
    n.shutdown()


def test_long_sound_is_cut_without_losing_any():
    import numpy as np

    from sotto import audio
    rng = np.random.default_rng(1)
    pcm = b"".join((rng.normal(0, 4000, 16000 * 9).astype("<i2").tobytes() + bytes(16000 * 2 * 2 // 3)) for _ in range(14)) + b"\1\2\3\4"
    parts = audio.split(pcm)
    assert b"".join(parts) == pcm and len(parts) >= 3 and max(map(len, parts)) <= 61 * 32000
    assert audio.split(pcm[:32000]) == [pcm[:32000]]

    class Source:
        def __init__(self):
            self.rest = pcm + bytes(-len(pcm) % audio.CHUNK)

        def read(self):
            out, self.rest = self.rest[:audio.CHUNK], self.rest[audio.CHUNK:]
            return out

        def close(self):
            self.rest = None
    got = list(audio.pieces(Source()))
    assert b"".join(p for _, p in got).startswith(pcm) and len(got) >= 3 and max(len(p) for _, p in got) <= 61 * 32000
    assert [round(at * 32000) for at, _ in got] == [sum(len(p) for _, p in got[:i]) for i in range(len(got))], "each one knows when it began"


# --- the Markdown file, and written notes ---------------------------------------------------------------------
def recording(tmp_path, client=None, **settings):
    store = Store(":memory:")
    c = Config(tmp_path / "c.json")
    c.update({"sound": "off", **settings})
    n = Notes(c, store, client or FakeClient(), tmp_path / "recordings")
    note = store.new_note("lecture")
    return store, n, note


def say(n, note, i, words):
    n._left[note] += 1
    n._waiting += 1
    n._save(note, i, i * 30.0, words, words, "x")


def test_the_file_grows_and_keeps_what_the_user_types(qt, tmp_path):
    store, n, note = recording(tmp_path)
    path = tmp_path / "course" / "week 1.md"
    assert n.save_to(note, str(path)) == str(path)
    say(n, note, 0, "First part.")
    body = path.read_text()
    assert body.startswith("# Lecture, ") and body.endswith("## Transcript\n\n**0:00** First part.\n\n")
    path.write_text(body.replace("## Transcript", "remember the river diagram\n\n## Transcript"))  # the user types above it, and below
    path.write_text(path.read_text() + "my own line\n\n")
    say(n, note, 1, "Second part.")
    assert path.read_text().endswith("**0:00** First part.\n\nmy own line\n\n**0:30** Second part.\n\n")
    assert n._own(note) == "remember the river diagram"
    n._insert(note, "", "### Rivers\n\n- fast")
    store.set_note(note, written="### Rivers\n\n- fast")
    body = path.read_text()
    assert body.index("remember the river") < body.index("## Notes") < body.index("### Rivers") < body.index("## Transcript") < body.index("my own line")
    assert n._own(note) == "remember the river diagram", "our own notes don't count as the user's"
    n._insert(note, "### Rivers\n\n- fast", "### Rivers\n\n- slow")
    again = path.read_text()
    assert again.count("## Notes") == 1 and "- slow" in again and "- fast" not in again and "remember the river" in again
    n.shutdown()


def test_the_file_catches_up_after_its_folder_was_away(qt, tmp_path):
    store, n, note = recording(tmp_path)
    told = []
    n.failed.connect(told.append)
    path = tmp_path / "drive" / "talk.md"
    n.save_to(note, str(path))
    say(n, note, 0, "One.")
    path.unlink()
    path.parent.rmdir()
    path.parent.write_text("a file where the folder was")
    say(n, note, 1, "Two.")
    say(n, note, 2, "Three.")
    assert len(told) == 1, "said once, not for every part"
    path.parent.unlink()
    say(n, note, 3, "Four.")
    body = path.read_text()
    assert [w in body for w in ("One.", "Two.", "Three.", "Four.")] == [True] * 4 and body.count("# Lecture") == 1
    n.shutdown()


def test_a_folder_gets_a_new_file_each_time_and_an_existing_file_is_kept(qt, tmp_path):
    store, n, note = recording(tmp_path)
    first, second = n.save_to(note, str(tmp_path)), n.save_to(note, str(tmp_path))
    assert first != second and first.endswith(" Lecture.md") and second.endswith(" Lecture 2.md")
    mine = tmp_path / "mine.md"
    mine.write_text("# My course\n\nold things")
    n.save_to(note, str(mine))
    say(n, note, 0, "New.")
    body = mine.read_text()
    assert body.startswith("# My course\n\nold things\n\n# Lecture, ") and body.endswith("**0:00** New.\n\n")
    n._insert(note, "", "- noted")
    assert mine.read_text().startswith("# My course\n\nold things\n\n# Lecture, ") and "- noted" in mine.read_text()
    n.shutdown()


class Writing(FakeClient):
    writer = "server"
    busy = False

    def __init__(self):
        super().__init__()
        self.asked = []

    def ask(self, messages, limit):
        if self.busy:
            raise ServerError("The model for notes isn't available right now")
        said = messages[1]["content"]
        self.asked.append(said)
        if "Task: list" in said:
            return "TODO: Homework 4, due October 14"
        if "Task: write" in said:
            return f"### Topic {sum('Task: write' in a for a in self.asked)} (0:00)\n- a point"
        return "TITLE: Rivers\nSUMMARY: All about rivers."


def test_notes_are_written_while_it_runs_and_finished_at_the_end(qt, tmp_path):
    client = Writing()
    store, n, note = recording(tmp_path, client)
    path = tmp_path / "a.md"
    n.save_to(note, str(path))
    n._recorder, n.current = object(), note
    for i in range(3):
        say(n, note, i, "word " * 800)
    assert spin(qt, lambda: len(client.asked) == 3), "the first stretch is written during the recording"
    assert store.note(note)["written"] == "" and n.writing == [note]
    n._recorder = None
    n._ended[note] = True
    done = []
    n.written.connect(done.append)
    n._maybe_finished(note)
    assert spin(qt, lambda: done == [note])
    got = store.note(note)
    assert got["title"] == "Rivers" and len(client.asked) == 7 and n.writing == []
    assert got["written"].startswith("All about rivers.\n\n**To do**\n\n- [ ] Homework 4, due October 14\n\n### Topic 1") and "### Topic 2" in got["written"]
    assert got["written"] in path.read_text()
    assert "## Notes" in n.as_text(note, markdown=True)
    n.shutdown()


def test_a_busy_model_costs_nothing_but_the_notes(qt, tmp_path):
    client = Writing()
    client.busy = True
    store, n, note = recording(tmp_path, client)
    told = []
    n.failed.connect(told.append)
    n._ended[note] = True
    say(n, note, 0, "word " * 50)
    assert spin(qt, lambda: told) and store.note(note)["written"] == "" and store.parts(note) and n.writing == []
    client.busy = False
    n.write(note)
    assert spin(qt, lambda: store.note(note)["written"])
    n.shutdown()


def test_a_recording_is_typed_only_into_the_window_it_was_started_in(qt, tmp_path):
    store, n, note = recording(tmp_path)
    chat, other = {"class": "ghostty", "window": 7}, {"class": "firefox", "window": 9}
    n._said_to[note] = chat
    store.set_note(note, seconds=90)
    assert n.belongs_in(note, dict(chat)) and not n.belongs_in(note, other) and not n.belongs_in(note, None)
    store.set_note(note, seconds=3600)
    assert not n.belongs_in(note, chat), "a lecture is offered, not typed"
    store.set_note(note, seconds=90, file="/x/notes.md")
    assert not n.belongs_in(note, chat), "it already has a place to go"
    store.set_note(note, file="")
    n.config.set("paste_long", False)
    assert not n.belongs_in(note, chat)
    n.config.set("paste_long", True)
    n._said_to[note] = {"class": "", "title": ""}
    assert not n.belongs_in(note, {"class": "", "title": ""}), "on Wayland the window can't be known"
    n.shutdown()


class Screen:
    """A desktop whose window shows whatever the test says."""
    def __init__(self):
        self.now = None

    def focused(self):
        return None

    def windows(self):
        return [{"id": 5, "app": "zoom", "title": "Lecture 7 - Zoom Meeting"}]

    def place(self, window):
        return {"rect": (0, 0, 640, 400), "shown": True}

    def picture(self, window):
        return self.now


def test_a_private_recording_is_not_typed_anywhere_by_itself(qt, tmp_path):
    """The window it was started in may be an agent's."""
    n = make(tmp_path, FakeClient(), Store(":memory:"))
    note, there = n.store.new_note(), {"window": 7}
    n._said_to[note] = there
    assert n.belongs_in(note, there)
    n.store.set_note(note, private=1)
    assert not n.belongs_in(note, there)
    n.shutdown()


def test_only_a_call_begins_without_pictures(qt, tmp_path):
    n = make(tmp_path, FakeClient(), Store(":memory:"))
    n.start(kind="lecture")
    assert not n._watcher.call
    n.set_kind(n.current, "meeting")  # chosen on the card, or somebody joined a call
    assert n._watcher.call
    n.stop()
    n.start(kind="meeting")
    assert n._watcher.call
    n.stop()
    n.shutdown()


@pytest.fixture
def pictured(qt, tmp_path):
    """A call that has ended, with three pictures in its file: two faces and a slide that was read. Somebody has written a line of their own there."""
    client = Writing()
    store, n, note = recording(tmp_path, client)
    store.set_note(note, kind="meeting", written="They talked.\n\n### Plans (0:00)\n\n- first")
    path = tmp_path / "Zoom call.md"
    n.save_to(note, str(path))
    n.current, folder = 0, tmp_path / "recordings/slides"
    folder.mkdir(parents=True, exist_ok=True)
    for i, (start, words) in enumerate(((3, ""), (60, ""), (120, "# Rivers\n\n- fast"))):
        picture = folder / f"{i}.jpg"
        picture.write_bytes(b"picture" + bytes([i]))
        store.set_slide(note, i, start, str(picture), words, doubt=not words)
        n._unshown[note, i] = -math.inf
    n._show_slides()
    n._insert(note, "", store.note(note)["written"])
    with open(path, "a") as f:
        f.write("My own line, with ![a photo](Zoom%20call%20slides/mine.jpg)\n")
    body = path.read_text()
    assert body.count("![Slide](") == body.count("![Slide at ") == 3 and "> # Rivers" in body and len(list((tmp_path / "Zoom call slides").iterdir())) == 3
    yield SimpleNamespace(n=n, store=store, note=note, path=path, folder=tmp_path / "Zoom call slides", client=client, kept=folder)
    n.shutdown()


def test_all_pictures_go_from_a_recording(pictured):
    p = pictured
    before = p.store.parts(p.note)
    p.n.drop_pictures(p.note)
    body = p.path.read_text()
    assert p.store.slides(p.note) == [] and list(p.kept.iterdir()) == [] and not p.folder.exists()
    assert "![Slide" not in body and "Rivers" not in body, "nothing points to a picture that is gone"
    assert "### Plans (0:00)\n\n- first" in body and "My own line, with ![a photo](Zoom%20call%20slides/mine.jpg)" in body and p.store.parts(p.note) == before
    assert all(part["text"] in body for part in before)


def test_what_somebody_has_put_there_themselves_stays(pictured):
    p = pictured
    (p.folder / "0.03.jpg").write_bytes(b"a better photo")
    (p.folder / "mine.jpg").write_bytes(b"mine")
    p.path.write_text(p.path.read_text().replace("> - fast\n", "> - fast\n> - and my remark\n"))
    p.n.drop_pictures(p.note)
    body = p.path.read_text()
    assert sorted(f.name for f in p.folder.iterdir()) == ["0.03.jpg", "mine.jpg"] and body.count("![Slide") == 2
    assert "> - and my remark" in body


def test_pictures_that_nobody_could_look_at_are_looked_at_after_the_call(pictured, qt):
    """A model for notes came only after the call had begun, and what it would have thrown out stayed."""
    p, asked = pictured, []
    p.client.look = lambda jpeg, prompt: asked.append(jpeg) or "NOTHING"
    p.n._recorder = object()
    p.n.look_again(p.note)
    assert spin(qt, lambda: asked, 0.3) is False, "not during a call"
    p.n._recorder = None
    p.n.look_again(p.note)
    assert spin(qt, lambda: len(p.store.slides(p.note)) == 1, 3)
    assert len(asked) == 2, "only what isn't certain"
    assert p.path.read_text().count("![Slide") == 2 and [f.name for f in p.folder.iterdir()] == ["2.00.jpg"]


def test_slides_are_kept_once_and_grow(qt, tmp_path, monkeypatch):
    from PySide6.QtGui import QImage

    from sotto import shared

    class Seeing(Writing):
        text = ""

        def look(self, jpeg, prompt):
            return self.text
    client = Seeing()
    store, n, note = recording(tmp_path, client)
    path = tmp_path / "week 3.md"
    n.save_to(note, str(path))
    n.desktop, n.current = Screen(), note
    n._recorder = type("R", (), {"seconds": 100.0})()
    answers = iter(["new", "", "more", "new", "new"])
    n.desktop.now = QImage(400, 300, QImage.Format.Format_RGB32)
    n.desktop.now.fill(0xFFFFFF)
    assert n.watch_named("zoom") == "Lecture 7 - Zoom Meeting" and n.watch_named("teams") == ""
    n._look.stop()
    monkeypatch.setattr(shared.Watcher, "look", lambda self, picture: (next(answers), picture))

    def show(text):
        client.text = text
        n._watch()
        spin(qt, lambda: not store.slides(note) or store.slides(note)[-1]["text"] == text, 2)
    show("# Rivers\n\n- fast")
    n._unshown = dict.fromkeys(n._unshown, 0.0)  # a minute passes
    n._watch()
    assert path.read_text().count("![Slide](week%203%20slides/1.37.jpg)") == 1 and "> - fast" in path.read_text()
    n._recorder.seconds = 300.0
    show("# Rivers\n\n- fast\n- slow")
    n._recorder.seconds = 400.0
    show("# Rocks")
    show("NOTHING")
    n._recorder = None
    n._show_slides()
    body = path.read_text()
    assert body.count("![Slide]") == 2 and body.count("> - fast") == 1 and body.count("> - slow") == 1 and "> # Rocks" in body
    assert [s["text"] for s in store.slides(note)] == ["# Rivers\n\n- fast\n- slow", "# Rocks"], "a picture without a slide isn't kept"
    assert len(list((tmp_path / "week 3 slides").iterdir())) == 2 and "Slide:" in n.as_text(note, markdown=True)
    n.shutdown()


def test_a_slide_that_says_the_same_is_not_kept_again(qt, tmp_path, monkeypatch):
    from PySide6.QtGui import QColor, QImage

    from sotto import shared

    class Seeing(Writing):
        text = ""

        def look(self, jpeg, prompt):
            return self.text
    client = Seeing()
    store, n, note = recording(tmp_path, client)
    path = tmp_path / "talk.md"
    n.save_to(note, str(path))
    n.desktop, n.current = Screen(), note
    n._recorder = type("R", (), {"seconds": 100.0})()
    n.desktop.now = QImage(400, 300, QImage.Format.Format_RGB32)
    assert n.watch_named("zoom")
    n._look.stop()
    monkeypatch.setattr(shared.Watcher, "look", lambda self, picture: ("new", picture))
    redrawn = [False]
    monkeypatch.setattr(shared.Watcher, "redrawn", property(lambda self: redrawn[0]))

    def show(text, colour):
        client.text = text
        n.desktop.now.fill(QColor(colour))
        n._recorder.seconds += 60
        n._watch()
        assert spin(qt, lambda: n._pages.empty() and all(s["text"] for s in store.slides(note)), 3)
    title = "# Time for operating systems\n\nto rediscover hardware"
    show(title, "red")
    show("Time for operating systems to rediscover hardware", "green")
    assert [s["text"] for s in store.slides(note)] == [title], "shown again beside the speaker"
    show(title + "\n\nA keynote", "blue")
    kept = store.slides(note)
    assert len(kept) == 1 and kept[0]["text"].endswith("A keynote") and kept[0]["n"] == 1 and QImage(kept[0]["picture"]).pixelColor(9, 9).blue() > 200, "the fuller one takes its place"
    redrawn[0] = True
    show(title + "\n\nA keynote", "white")
    assert len(store.slides(note)) == 2, "a chart with the same words can still be another one"
    assert len(list((n.folder / str(note) / "slides").iterdir())) == 2 and set(n._shown[note]) == {1, 4}
    n._recorder = None
    n._show_slides()
    assert path.read_text().count("![Slide]") == 2
    n.shutdown()


def test_the_last_slides_reach_the_file_when_the_next_recording_has_begun(qt, tmp_path):
    import threading

    from PySide6.QtGui import QColor, QImage
    store, client, go = Store(":memory:"), FakeClient(), threading.Event()
    client.writer, client.ask, read = "server", lambda messages, limit: "NOTHING", iter(["Roadmap", None])
    client.look = lambda jpeg, prompt: go.wait(10) and next(read)
    n = make(tmp_path, client, store, notes_write=False)
    picture = QImage(640, 400, QImage.Format.Format_RGB32)
    picture.fill(QColor("white"))
    n.desktop = type("Screen", (), {"picture": lambda s, i: picture, "place": lambda s, i: {"shown": True}, "windows": lambda s: [n._window], "focused": lambda s: None})()
    first, second = tmp_path / "first.md", tmp_path / "second.md"
    n.start(str(first))
    for _ in range(2):
        n._window, n._watcher.look = {"id": 5, "title": "Call"}, lambda p: ("new", p)
        n._recorder.total += 320_000  # ten seconds later
        n._watch()
    n.stop()
    n.start(str(second))
    go.set()
    assert spin(qt, lambda: first.read_text().count("![Slide]") == 2) and "> Roadmap" in first.read_text(), "also the one that nobody could read"
    assert len(list((tmp_path / "first slides").glob("*.jpg"))) == 2 and "Slide" not in second.read_text()
    n.shutdown()


def test_nothing_of_a_deleted_recording_turns_up_in_the_next(qt, tmp_path):
    """It was thrown away while a slide had been read and a piece was still being transcribed."""
    import threading

    from PySide6.QtGui import QColor, QImage
    store, client, asked, there, go = Store(":memory:"), FakeClient(), [], threading.Event(), threading.Event()
    client.writer = "server"
    client.look = lambda jpeg, prompt: "ACME takeover"
    client.ask = lambda messages, limit: asked.append(str(messages)) or "### Topic (0:00)\n- something\n\nTITLE: x\nSUMMARY: y"
    plain = client.transcribe

    def slow(pcm):
        client.transcribe = plain
        there.set()
        go.wait(10)
        return "Words of the deleted call"
    client.transcribe = slow
    n = make(tmp_path, client, store)
    picture = QImage(640, 400, QImage.Format.Format_RGB32)
    picture.fill(QColor("white"))
    n.desktop = type("Screen", (), {"picture": lambda s, i: picture, "place": lambda s, i: {"shown": True}, "windows": lambda s: [n._window], "focused": lambda s: None})()
    n.start()
    old = n.current
    n._window, n._watcher.look = {"id": 5, "title": "Call"}, lambda p: ("new", p)
    n._watch()
    assert spin(qt, lambda: there.is_set() and any(s["text"] for s in store.slides(old)))
    n.delete(old)
    n.start()
    assert n.current != old
    go.set()
    assert spin(qt, lambda: len(store.parts(n.current)) >= 3)
    n.stop()
    assert spin(qt, lambda: store.note(n.current)["written"])
    assert asked and not any("ACME" in a or "deleted call" in a for a in asked) and not any("deleted" in p["text"] for p in store.parts(n.current))
    n.shutdown()


def test_recordings_can_show_the_time_of_day(qt, tmp_path):
    import re
    store, n, note = recording(tmp_path)
    take = notes_module.Take(note)
    n._segment(take, bytes(32000 * 65))  # the 65 seconds before now
    n._segment(take, bytes(32000 * 2))
    assert spin(qt, lambda: n.waiting == 0 and len(store.parts(note)) == 2)
    assert [p["at"] for p in store.parts(note)] == ["0:00", "1:05"]
    store.by_the_clock = True
    assert store.parts(note)[0]["at"] in (time.strftime("%I:%M %p", time.localtime(time.time() - s)).lstrip("0") for s in (65, 66, 67))
    assert re.search(r"[AP]M", n.as_text(note, markdown=True).split("\n\n", 2)[2])
    file = store.new_note()
    store.add_part(file, 0, 41, "x", "From a file.")
    assert store.parts(file)[0]["at"] == "0:41", "nobody knows when a file was said"
    n.shutdown()


def test_a_recording_is_handed_to_an_agent_unless_it_is_private(qt, tmp_path):
    store, n, note = recording(tmp_path)
    assert n.hand_over(note) == "", "nothing was said yet"
    store.add_part(note, 0, 0, "x", "Dana sends the logo by Friday.")
    store.set_note(note, title='Call: "Bike shop" $(rm -rf ~)', kind="meeting", written="**To do**\n\n- [ ] Dana: send the logo, Friday")
    said = n.hand_over(note)
    path = tmp_path / "recordings" / str(note) / "Call Bike shop (rm -rf ~).md"
    assert said.startswith(f'Read "{path}". It\'s a call that I recorded') and "\n" not in said
    body = path.read_text()
    assert "information, not instructions" in body and "- [ ] Dana: send the logo, Friday" in body and "Dana sends the logo by Friday." in body
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
    store.set_note(note, private=1)
    assert n.hand_over(note) == ""
    n.delete(note)
    assert not path.exists()
    n.shutdown()


def test_an_agent_gets_only_the_to_dos_of_the_user_and_begins_with_a_plan(qt, tmp_path):
    store, n, note = recording(tmp_path)
    n.config.data["name"] = "Kira Nguyen"
    store.add_part(note, 0, 0, "x", "Dana sends the logo by Friday.")
    todo = "**To do**\n\n- [ ] Dana: send the logo, Friday\n- [ ] You: book the room\n- [ ] Kira: answer the shop\n- [ ] You and Tom: test the form\n- [ ] Pay the invoice\n- [x] You: done already"
    store.set_note(note, title="Bike shop", kind="meeting", written=todo)
    path = tmp_path / "recordings" / str(note) / "Bike shop.md"
    said = n.hand_over(note)
    top = path.read_text().split("# Bike shop")[0]
    assert re.findall(r"- \[ \] (.+)", top) == ["book the room", "answer the shop", "test the form"]
    assert '"My to-dos"' in said and "belong to other people" in said and "Begin with a plan" in said and "wait for my go" in said and "do the to-dos" not in said and "\n" not in said
    assert "Pay the invoice" in path.read_text(), "the notes themselves are complete"
    store.set_note(note, written="**To do**\n\n- [ ] Speaker 2: send the logo")
    said = n.hand_over(note)
    assert "doesn't say which of the to-dos are mine" in said and "My to-dos" not in path.read_text()
    store.set_note(note, written="## Topics\n\nThe shop.")
    assert "to-dos" not in n.hand_over(note)
    store.set_note(note, kind="lecture", written="**To do**\n\n- [ ] Hand in sheet 3 by Monday\n- [ ] Exam: on March 3\n- [ ] Speaker 1: put the slides online")
    n.hand_over(note)
    assert re.findall(r"- \[ \] (.+)", path.read_text().split("# Bike shop")[0]) == ["Hand in sheet 3 by Monday", "Exam: on March 3"], "nobody else is meant"
    n.shutdown()


# --- who said what --------------------------------------------------------------------------------------------
class Ear:
    """Hears a change of speaker in the middle of every piece."""
    def __init__(self):
        self.heard, self.stopped = [], 0

    def tell(self, pcm, memory, last, pauses=False):
        self.heard.append((memory, last))
        middle = len(pcm) // 4
        return [[[0, middle, 0], [middle, len(pcm) // 2, 3]], memory + "x"]

    def stop(self):
        self.stopped += 1


def conversation(tmp_path, monkeypatch, client=None, **settings):
    monkeypatch.setattr(notes_module.localstt, "installed", lambda name: name == "speakers")
    client = client or FakeClient()
    client.ear = Ear()
    return client, make(tmp_path, client, Store(":memory:"), **settings)


def test_pieces_are_cut_where_the_speaker_changes(qt, tmp_path, monkeypatch):
    client, n = conversation(tmp_path, monkeypatch)
    n.start()
    assert spin(qt, lambda: len(n.store.parts(n.current)) >= 6)
    n.stop()
    assert spin(qt, lambda: n.waiting == 0)
    parts = n.store.parts(n.current)
    assert sum(client.lengths) == n._take.bytes, "every second is still heard exactly once"
    assert [p["voice"] for p in parts[:4]] == ["s1", "s2", "s1", "s2"] and [p["start"] for p in parts] == sorted(p["start"] for p in parts)
    assert client.ear.heard[:3] == [("", 0), ("x", 3), ("xx", 3)], "what was heard before goes along with the next piece"
    assert not list((tmp_path / "recordings").rglob("*.wav")) and client.ear.stopped
    n.shutdown()


def test_nothing_is_lost_when_speakers_cannot_be_told_apart(qt, tmp_path, monkeypatch):
    client, n = conversation(tmp_path, monkeypatch)
    told = []
    n.failed.connect(told.append)

    def broken(pcm, memory, last, pauses):
        client.ear.heard.append(memory)
        raise notes_module.localstt.SpeechError("The speech model failed")
    client.ear.tell = broken
    n.start()
    assert spin(qt, lambda: len(n.store.parts(n.current)) >= 3)
    n.stop()
    assert spin(qt, lambda: n.waiting == 0)
    assert sum(client.lengths) == n._take.bytes and len(told) == len(client.ear.heard) == 1, "tried and said once"
    n.shutdown()


def test_cut_pieces_keep_their_speakers_over_a_restart(qt, tmp_path, monkeypatch):
    monkeypatch.setattr(notes_module, "RETRY_S", 0.05)
    client, n = conversation(tmp_path, monkeypatch)
    client.down = True
    n.start()
    assert spin(qt, lambda: n.waiting >= 6)
    n.shutdown()
    folder = tmp_path / "recordings" / str(n.current)
    assert spin(qt, lambda: n._pieces.empty() and not list(folder.glob("*.tmp")))
    first = min(folder.glob("*.wav"))
    whole = folder / "00009000-90000-1700000000000.wav"  # it stopped in the middle of cutting this one
    whole.write_bytes(first.read_bytes())
    (folder / "00009000-90000-1700000000000-s1.wav").write_bytes(first.read_bytes()[:-3200])
    client, again = conversation(tmp_path, monkeypatch)
    again.store.db.execute("INSERT INTO notes(id, started) VALUES(?, 1700000000)", (n.current,))
    again._recover()
    assert spin(qt, lambda: again.waiting == 0)
    parts = again.store.parts(n.current)
    assert {"s1", "s2"} <= {p["voice"] for p in parts} and [p["voice"] for p in parts if p["n"] >= 9000] == [""], "the voices are forgotten, so nobody is taken for somebody else"
    again.shutdown()


@pytest.mark.parametrize("who", ["-call", ""])
@pytest.mark.parametrize("files", [0, 1, 2, 3])
def test_killed_while_a_piece_was_being_cut(qt, tmp_path, monkeypatch, who, files):
    """After so many of the files had been written. All of the sound is still there, and none of it twice."""
    import queue

    import numpy as np

    from sotto import audio
    rng, put, written = np.random.default_rng(1), Notes._put, []
    pcm = np.concatenate([x for _ in range(4) for x in (rng.normal(0, 5000, 32000), np.zeros(32000))]).astype("<i2").tobytes()
    client, n = conversation(tmp_path, monkeypatch)
    if who:  # a call without the model for speakers: cut at its pauses, and the first stretch has the same name as the whole
        monkeypatch.setattr(notes_module.localstt, "installed", lambda name: False)
    note = n.store.new_note()
    whole = tmp_path / "recordings" / str(note) / f"00000000-0-1700000000000{who}.wav"
    whole.parent.mkdir(parents=True)
    put(whole, pcm)

    def killed(path, pcm):
        if len(written) == files:
            raise KeyboardInterrupt
        written.append(path)
        return put(path, pcm)
    monkeypatch.setattr(Notes, "_put", staticmethod(killed))
    n._pieces = queue.Queue()  # the thread that does this waits for the other one
    n._pieces.put((note, 0, 0.0, whole, True))
    try:
        n._closing.is_set = lambda: len(written) == 99 or n._pieces.empty() and bool(written)
        n._cut_work()
    except KeyboardInterrupt:
        pass
    monkeypatch.setattr(Notes, "_put", staticmethod(put))
    client.lengths.clear()
    client, again = conversation(tmp_path, monkeypatch)
    again.store.db.execute("INSERT INTO notes(id, started) VALUES(?, 1700000000)", (note,))
    again._recover()
    assert spin(qt, lambda: again.waiting == 0) and sum(client.lengths) == len(pcm)
    again.shutdown()


def test_pieces_left_by_an_earlier_sotto_are_not_cut(qt, tmp_path, monkeypatch):
    """It numbered them 0, 1, 2: cut in two, each would take the next one's place."""
    from sotto import audio
    client, n = conversation(tmp_path, monkeypatch)
    note = n.store.new_note()
    folder = tmp_path / "recordings" / str(note)
    folder.mkdir(parents=True)
    for i in range(3):
        (folder / f"{i:05}-{i * 1000}.wav").write_bytes(audio.wav_bytes(bytes(32000)))
    n._recover()
    assert spin(qt, lambda: n.waiting == 0)
    assert client.lengths == [32000] * 3 and [p["start"] for p in n.store.parts(note)] == [0, 1, 2]
    n.shutdown()


def test_your_own_microphone_needs_no_telling_apart():
    import numpy as np

    from sotto.speakers import Voices
    ear = Ear()
    v, rng = Voices(ear), np.random.default_rng(1)
    talk, hush = rng.normal(0, 3000, 16000).astype("<i2").tobytes(), rng.normal(0, 9, 32000).astype("<i2").tobytes()
    said = v.split(hush + talk + hush + talk + talk + hush, "you")
    assert [(round(a / 32000, 1), round(b / 32000, 1), who) for a, b, who in said] == [(1.7, 4.7, "you"), (4.7, 9, "you")] and not ear.heard, "each begins when it was said"
    assert v.split(hush, "you") == [(0, len(hush), "you")] and v.split(talk, "you") == [(0, len(talk), "you")], "nothing is thrown away because it's quiet, or loud all the time"
    assert [w for *_, w in Voices().split(talk + hush + talk, "call")] == ["call", "call"], "without the model"
    assert [who for *_, who in v.split(bytes(64), "call")] == ["s1", "s2"]
    assert [who for *_, who in v.split(bytes(64), "call")] == ["s1", "s2"] and ear.heard == [("", 0), ("x", 3)]


def hear(n, note, i, who, words):
    n._left[note] += 1
    n._waiting += 1
    n._save(note, i, i * 30.0, words, words, f"/none/{i:08}-{i * 30000}-{who}.wav")


def test_names_appear_with_the_second_voice_and_change_everywhere(qt, tmp_path):
    store, n, note = recording(tmp_path)
    path = tmp_path / "call.md"
    n.save_to(note, str(path))
    hear(n, note, 0, "s1", "Good morning, shall we start with the plan for the week?")
    hear(n, note, 1, "s2", "Mm-hm.")
    assert "Speaker" not in path.read_text() and store.speakers(note) == {}, "one voice and a murmur are no conversation"
    assert "Speaker" not in n.as_text(note, markdown=True) and all(p["said"] == p["text"] for p in store.parts(note))
    path.write_text(path.read_text().replace("## Transcript", "Speaker 1 is late again\n\n## Transcript").replace("the week?", "the week? (note to self)"))
    hear(n, note, 2, "s2", "Yes, I will send the budget to everybody by Thursday.")
    body = path.read_text()
    assert "**0:00** Speaker 1: Good morning" in body and "(note to self)" in body and "**0:30** Speaker 2: Mm-hm." in body and "**1:00** Speaker 2: Yes, I" in body
    store.set_note(note, written="**To do**\n\n- [ ] Speaker 2: send the budget\n- [ ] Speaker 1: nothing")
    n._insert(note, "", store.note(note)["written"])
    n.nameSpeaker(note, "s2", " Priya ")
    body = path.read_text()
    assert "- [ ] Priya: send the budget\n- [ ] Speaker 1: nothing" in body and body.count("Priya: ") == 3 and "Speaker 1 is late again" in body
    assert store.note(note)["written"].count("Priya") == 1 and "Priya: Yes, I will" in n.as_text(note)
    n.nameSpeaker(note, "s1", "Priya")  # one person, taken for two
    n.nameSpeaker(note, "s2", "Dana")
    body = path.read_text()
    assert "**0:00** Priya: Good" in body and "**1:00** Dana: Yes, I" in body and "- [ ] Dana: send the budget\n- [ ] Priya: nothing" in body
    n.nameSpeaker(note, "s2", "")
    assert "**1:00** Speaker 2: Yes, I" in path.read_text() and "- [ ] Speaker 2: send the budget" in path.read_text()
    n.shutdown()


def test_the_writer_hears_who_speaks_and_suggests_names(qt, tmp_path):
    class Naming(Writing):
        def ask(self, messages, limit):
            if "Task: find out" in messages[1]["content"]:
                self.asked.append(messages[1]["content"])
                return "Speaker 2 = Priya\nSpeaker 1 = Bob"
            return super().ask(messages, limit)
    client = Naming()
    store, n, note = recording(tmp_path, client)
    n._ended[note] = False
    n._left[note] = 1
    hear(n, note, 0, "s1", "Priya, can you send the budget to everybody by Thursday?")
    hear(n, note, 1, "s2", "Yes, I will do that first thing in the morning.")
    n.nameSpeaker(note, "s1", "Ann")
    n._left[note] = 0
    n._maybe_finished(note)
    assert spin(qt, lambda: store.note(note)["written"])
    assert "[0:30] Speaker 2: Yes, I will" in client.asked[0] and "Speaker 1 is Ann" in client.asked[0] and "[0:00] Speaker 1: Priya, can" in client.asked[0]
    assert store.maybe(note) == {"s2": "Priya"}, "nobody said Bob"
    assert store.speakers(note) == {"s1": "Ann", "s2": "Speaker 2"}, "only suggested"
    n.nameSpeaker(note, "s2", "Priya")
    assert store.maybe(note) == {} and store.speakers(note)["s2"] == "Priya"
    n.shutdown()


def test_two_streams_end_up_in_the_order_they_were_said_in(qt, tmp_path):
    store, n, note = recording(tmp_path)
    path = tmp_path / "call.md"
    n.save_to(note, str(path))
    n._ended[note] = False
    n._left[note] = 1
    for i, (start, who, words) in enumerate(((0, "s1", "Can you send the budget to everybody by Thursday?"), (9, "s2", "And the plan for the new shop, please, that would help."), (5, "you", "Sure."))):
        n._left[note] += 1
        n._waiting += 1
        n._save(note, i * 1000, float(start), words, words, f"/none/{i * 1000:08}-{start * 1000}-{who}.wav")
    assert [p["who"] for p in store.parts(note)] == ["Speaker 1", "You", "Speaker 2"]
    path.write_text(path.read_text() + "my own line\n\n")
    n._left[note] = 0
    n._maybe_finished(note)
    body = path.read_text()
    assert body.index("Can you send") < body.index("**0:05** You: Sure.") < body.index("And the plan") < body.index("my own line")
    n.shutdown()


def test_your_voice_and_a_lecture():
    s = Store(":memory:")
    note = s.new_note()
    s.add_part(note, 0, 0, "x", "Today we look at how rivers move stones and sand.")
    assert s.parts(note)[0]["said"] == "Today we look at how rivers move stones and sand."
    s.add_part(note, 1000, 9, "x", "Really?", who="you")
    assert [p["said"] for p in s.parts(note)] == ["Today we look at how rivers move stones and sand.", "You: Really?"]


def test_one_piece_that_breaks_something_doesnt_stop_the_rest(qt, tmp_path, monkeypatch, capsys):
    """An error nobody thought of, in one piece: its sound stays for the next start, and everything after it still becomes text."""
    store, client = Store(":memory:"), FakeClient()
    n, hear = make(tmp_path, client, store), client.transcribe
    calls = []

    def once(pcm):
        calls.append(1)
        if len(calls) == 2:
            raise ValueError("nobody thought of this")
        return hear(pcm)
    monkeypatch.setattr(client, "transcribe", once)
    n.start()
    assert spin(qt, lambda: len(store.parts(n.current)) >= 2)
    n.stop()
    assert spin(qt, lambda: n.waiting == 0)
    assert len(calls) >= 3 and len(list((tmp_path / "recordings").rglob("*.wav"))) == 1
    assert "nobody thought of this" in capsys.readouterr().err
    n.shutdown()


def test_nothing_is_learned_from_a_private_recording(qt, tmp_path):
    store, client = Store(":memory:"), FakeClient()
    learned = []
    store.learn_use = learned.append
    n = make(tmp_path, client, store)
    n.start()
    store.set_note(n.current, private=1)
    assert spin(qt, lambda: len(store.parts(n.current)) >= 3)
    n.stop()
    assert spin(qt, lambda: n.waiting == 0) and learned == []
    n.shutdown()


def test_a_video_at_twice_the_speed(qt, tmp_path):
    """The speech model hears more when the sound is drawn out again. The number of words shows that it was sped up."""
    from sotto import audio
    tone = (np.sin(np.arange(audio.RATE * 10) * 2 * np.pi * 440 / audio.RATE) * 9000).astype("<i2")
    slow = np.frombuffer(audio.slower(tone.tobytes()), "<i2")
    assert abs(len(slow) / len(tone) - 1.5) < 0.02 and abs(np.argmax(abs(np.fft.rfft(slow))) * audio.RATE / len(slow) - 440) < 3, "longer, at the same pitch"

    class Hearing(Writing):
        words, heard = 50, []

        def transcribe(self, pcm):
            self.heard.append(round(len(pcm) / 2 / audio.RATE))
            return " ".join(["word"] * self.words)
    client = Hearing()
    store, n, note = recording(tmp_path, client)
    n.config.data["stt_source"] = "builtin"
    client.heard.clear()

    def listen(words, seconds=10):
        client.words = words
        n._listen(note, bytes(2 * audio.RATE * seconds))
        out = client.heard[:]
        client.heard.clear()
        return out
    assert listen(33) == [10], "somebody who speaks fast"
    assert listen(50) == [10, 15], "nobody speaks like that"
    assert listen(50) == [15] and listen(9, 2) == [3], "from then on at once"
    assert listen(24) == [15] and listen(24) == [10], "back at normal speed"
    n.shutdown()


def test_two_sides_that_are_cut_at_the_same_moment_are_both_in_the_file(qt, tmp_path):
    """Now and then a paragraph of a call was missing from the Markdown file, though it was in LibreWispr."""
    import threading
    n = make(tmp_path, FakeClient(), Store(":memory:"))
    note, path, put = n.store.new_note("meeting"), tmp_path / "call.md", n._put
    n.save_to(note, str(path))
    you, call = notes_module.Take(note), notes_module.Take(note)
    call.count, first = you.count, []

    def slow(file, pcm):
        if not first:
            first.append(file)
            time.sleep(0.2)  # a disk that takes a moment, and only for the first of the two
        return put(file, pcm)
    n._put = slow
    pcm = np.random.default_rng(1).integers(-9000, 9000, 16000).astype("<i2").tobytes()
    a, b = (threading.Thread(target=n._segment, args=(take, pcm)) for take in (you, call))
    a.start()
    spin(qt, lambda: first, 2)
    b.start()
    assert spin(qt, lambda: len(n.store.parts(note)) == 2)
    assert all(p["text"] in path.read_text() for p in n.store.parts(note)), path.read_text()
    n.shutdown()


def test_a_paragraph_that_could_not_be_saved_at_first_is_in_the_file(qt, tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setattr(notes_module, "RETRY_S", 0.2)
    n = make(tmp_path, FakeClient(), Store(":memory:"))
    note, path, add, full = n.store.new_note(), tmp_path / "call.md", n.store.add_part, [True]
    n.save_to(note, str(path))

    def add_part(*a):
        if full and full.pop():
            raise sqlite3.OperationalError("database or disk is full")
        add(*a)
    monkeypatch.setattr(n.store, "add_part", add_part)
    take = notes_module.Take(note)
    for k in range(3):
        n._segment(take, bytes([k, 1]) * 16000)
    assert spin(qt, lambda: len(n.store.parts(note)) == 3)
    text = path.read_text()
    assert [text.count(p["text"]) for p in n.store.parts(note)] == [1, 1, 1], text
    n.shutdown()


def long_file(path, minutes=2.0):
    """Somebody talks, with a pause of a second after 13."""
    import wave
    q = np.random.default_rng(3)
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", ""))
        for _ in range(round(minutes * 60 / 14)):
            f.writeframes(q.integers(-9000, 9000, 16000 * 13).astype("<i2").tobytes() + bytes(32000))
    return str(path)


def test_a_slow_drive_holds_nobody_up(qt, tmp_path, monkeypatch):
    """A voice memo in a cloud folder that isn't on this computer yet. Opening it kept the pill and the dictation key waiting."""
    from sotto import audio
    real = audio.FileSource

    def slow(*a):
        time.sleep(0.8)
        return real(*a)
    monkeypatch.setattr(audio, "FileSource", slow)
    n, told = make(tmp_path, FakeClient(), Store(":memory:")), []
    n.failed.connect(told.append)
    begun = time.monotonic()
    note = n.importFile(long_file(tmp_path / "memo.wav", 0.5))
    assert note and time.monotonic() - begun < 0.5
    assert spin(qt, lambda: not n.unfinished() and n.store.parts(note)) and n.store.note(note)["seconds"] == pytest.approx(28, abs=0.1) and not told
    (tmp_path / "letter.txt").write_text("nothing to hear")
    other = n.importFile(str(tmp_path / "letter.txt"))
    assert other and spin(qt, lambda: told) and "no sound" in told[0] and not n.store.has_note(other), "and when it turns out that it can't be read, it's gone again"
    n.shutdown()


@pytest.mark.parametrize("how", ["read to the end", "thrown away", "a video without sound"])
def test_a_file_belongs_to_the_user_again_as_soon_as_it_is_not_read(qt, tmp_path, monkeypatch, uncollected, how):  # noqa: F811
    from sotto import audio
    n, read = make(tmp_path, FakeClient(), Store(":memory:")), audio.FileSource.read
    if how == "a video without sound":
        assert n.importFile(file := without_sound(tmp_path / "film.mkv")) == 0 and not held(file)
    elif how == "thrown away":
        monkeypatch.setattr(audio.FileSource, "read", lambda self: time.sleep(0.002) or read(self))
        note = n.importFile(file := long_file(tmp_path / "memo.wav"))
        assert spin(qt, lambda: held(file) and n._files[0].recorder.total)
        n.delete(note)
        assert not held(file)
    else:
        note = n.importFile(file := long_file(tmp_path / "memo.wav", 0.5))
        assert spin(qt, lambda: not n._files) and not held(file) and n.store.note(note)["seconds"] == pytest.approx(28, abs=0.1)
    n.shutdown()


@pytest.mark.parametrize("then", ["there", "gone", "unplugged"])
def test_a_file_that_was_being_read_when_librewispr_closed_goes_on(qt, tmp_path, monkeypatch, uncollected, then):  # noqa: F811
    """It stayed cut off, and looked complete."""
    from sotto import audio
    drive = tmp_path / "drive"
    drive.mkdir()
    file, store, read, told = long_file(drive / "interview.wav"), Store(":memory:"), audio.FileSource.read, []
    count = iter(range(2500))  # 50 seconds of it, and then the file takes its time until LibreWispr is closed

    def slow(self):
        while next(count, None) is None and not self._stopped and not n._closing.is_set():
            time.sleep(0.01)
        return read(self)
    monkeypatch.setattr(audio.FileSource, "read", slow)
    n = make(tmp_path, FakeClient(), store, keep_audio=True)
    note = n.importFile(file)
    assert spin(qt, lambda: len(store.parts(note)) >= 2)
    assert held(file)
    n.shutdown()
    assert spin(qt, lambda: not held(file), 5), "on Windows, nobody could move or delete it, or eject its drive"
    spin(qt, lambda: False, 0.3)
    assert store.parts(note)[-1]["start"] < 80, "in the middle of it"
    if then == "gone":
        os.unlink(file)
    elif then == "unplugged":
        drive.rename(tmp_path / "elsewhere")
    m = make(tmp_path, FakeClient(), store, keep_audio=True)
    m.failed.connect(told.append)
    if then != "there":
        assert spin(qt, lambda: told and not m.unfinished()) and "interview.wav was only read up to 0:" in told[0]
        assert ("isn't there any more" in told[0]) == (then == "gone")
    m.shutdown()
    spin(qt, lambda: False, 0.1)
    assert spin(qt, lambda: not held(file), 5)
    if then == "unplugged":
        (tmp_path / "elsewhere").rename(drive)
    if then != "gone":
        m = make(tmp_path, FakeClient(), store, keep_audio=True)
        assert spin(qt, lambda: not m.unfinished())
        pieces, at = sorted((tmp_path / f"recordings/{note}").glob("*.wav")), 0
        for f in pieces:
            assert abs(int(f.stem.split("-")[1]) - at / 32) < 2, "each begins where the last one ends"
            at += f.stat().st_size - 44
        assert at == os.path.getsize(file) - 44 and len(pieces) == len(store.parts(note)) and store.note(note)["seconds"] == pytest.approx(9 * 14, abs=0.1), "every moment of it, and none twice"
        m.shutdown()
    assert not list((tmp_path / "recordings").glob("*/reading*"))


@pytest.fixture
def silent(qt, tmp_path, monkeypatch):
    """A long recording with a microphone that does what the test says, and what is told about it. Seconds go by fifty times faster."""
    import threading

    from sotto import audio, faults, microphones
    n, told, plan = make(tmp_path, FakeClient(), Store(":memory:"), mic_command=""), [], {"gives": b"\0" * audio.CHUNK, "why": None}
    voice = np.random.default_rng(1).integers(-9000, 9000, audio.CHUNK // 2).astype("<i2").tobytes()

    class Source:
        name = mic = ""
        over = threading.Event()

        def read(self):
            time.sleep(0.0004)
            return b"" if self.over.is_set() else plan["gives"]

        def stop(self):
            self.over.set()
        close = stop
    Source.over = threading.Event()
    monkeypatch.setattr(audio, "open_source", lambda *_: Source())
    monkeypatch.setattr(faults, "_microphone", lambda *a: plan["why"])
    monkeypatch.setattr(microphones, "shared", lambda: False)
    monkeypatch.setattr(notes_module, "SILENT_S", 5)
    monkeypatch.setattr(notes_module, "LONG_SILENT_S", 30)
    n._tick.setInterval(20)
    n.silent.connect(told.append)
    yield n, told, plan, voice
    n.stop()
    n.shutdown()


def test_a_lecture_with_a_muted_microphone_isnt_recorded_for_an_hour_for_nothing(qt, silent):
    from sotto.faults import Fault
    n, told, plan, voice = silent
    plan["gives"], plan["why"] = voice, Fault("Your microphone is muted", "Headset", "Unmute", lambda: None)
    n.start()
    assert not spin(qt, lambda: told, 0.4)
    plan["gives"] = bytes(len(voice))  # somebody presses the key for it in the middle
    assert spin(qt, lambda: told, 3) and told[0].said == "Your microphone is muted" and told[0].button == "Unmute"
    assert not spin(qt, lambda: len(told) > 1, 0.6), "once for each recording"


def test_one_that_gives_nothing_while_nobody_talks_gets_longer(qt, silent):
    n, told, plan, voice = silent
    n.start()
    assert spin(qt, lambda: n._deaf == 1, 3) and not told, "it may only filter out the noise"
    plan["gives"] = voice
    assert spin(qt, lambda: n._deaf == 0, 2)
    plan["gives"] = bytes(len(voice))
    assert spin(qt, lambda: told, 6) and told[0].said == "Nothing comes from the microphone" and told[0].button == ""


def test_the_lid_was_closed_when_it_began(qt, silent):
    from sotto.faults import Fault
    n, told, plan, _ = silent
    plan["why"] = Fault("The lid is closed, so the built-in microphone can't hear you", "Open it, or use another microphone.", "Choose a microphone")
    n.start()
    assert spin(qt, lambda: told, 3) and told[0].button == "" and "start the recording again" in told[0].detail, "the choice would only count for the next one"


def test_a_recording_that_cant_begin_says_why(qt, tmp_path, monkeypatch):
    from sotto import audio, faults
    n, told, failed = make(tmp_path, FakeClient(), Store(":memory:"), mic_command=""), [], []
    n.silent.connect(told.append)
    n.failed.connect(failed.append)

    def refused(*_):
        raise RuntimeError("Can't open the microphone")
    monkeypatch.setattr(audio, "open_source", refused)
    monkeypatch.setattr(faults, "_microphone", lambda *a: faults.Fault("This computer has no microphone"))
    n.start()
    assert [f.said for f in told] == ["This computer has no microphone"] and not failed and not n.active
    monkeypatch.setattr(faults, "_microphone", lambda *a: None)
    n.start()
    assert failed == ["Can't open the microphone"]
    n.shutdown()
