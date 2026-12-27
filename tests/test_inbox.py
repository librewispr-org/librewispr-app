import os
import shutil
import time
from pathlib import Path

import pytest

from sotto.inbox import Inbox, called
from sotto.store import Store

SPEECH = Path(__file__).parent / "data/speech.wav"


def arrive(folder, name, age=60.0):
    shutil.copy(SPEECH, folder / name)
    os.utime(folder / name, (time.time() - age,) * 2)
    return str(folder / name)


def arrive_in(folder, age):
    """What Zoom leaves of a meeting."""
    folder.mkdir()
    arrive(folder, "video1234567890.mp4", age)
    return arrive(folder, "audio1234567890.m4a", age)


def test_only_what_arrives_later_is_given_out_and_only_once(tmp_path):
    store = Store(":memory:")
    arrive(tmp_path, "old.m4a")
    box = Inbox(store)
    box.begin(str(tmp_path))
    first, second = arrive(tmp_path, "b.wav", 90), arrive(tmp_path, "a.MP4", 60)
    (tmp_path / "letter.txt").write_text("x")
    arrive(tmp_path, ".hidden.wav")
    (tmp_path / "empty.wav").write_bytes(b"")
    def look(box):
        return box.take(box.look(str(tmp_path)))
    assert look(box) == "", "it may still be growing"
    assert [look(box) for _ in range(3)] == [first, second, ""], "the oldest first"
    again = Inbox(store)
    assert [look(again) for _ in range(2)] == ["", ""], "not after a restart either"


def test_a_file_that_is_still_arriving_waits(tmp_path):
    box, folder = Inbox(Store(":memory:")), str(tmp_path)
    path = arrive(tmp_path, "zoom.mp4", age=0)
    assert box.look(folder) == [] and box.look(folder) == [], "changed a moment ago"
    with open(path, "ab") as f:
        f.write(b"more")
    os.utime(path, (time.time() - 60,) * 2)
    assert box.look(folder) == [] and [p for p, _ in box.look(folder)] == [path]
    assert box.look(str(tmp_path / "gone")) == []


def test_the_folders_that_zoom_makes(tmp_path):
    """One for each meeting, with the same meeting in it as sound and as a video."""
    store, meeting = Store(":memory:"), tmp_path / "2026-12-26 10.00.00 Weekly stand-up"
    old = tmp_path / "2026-12-01 09.00.00 Planning"
    old.mkdir()
    arrive(old, "audio1111111111.m4a")
    store.mark_seen(arrive(tmp_path, "seen.wav"), os.path.getsize(SPEECH))
    box = Inbox(store)  # the folder was chosen in 0.9, which didn't look into others

    def look():
        return box.take(box.look(str(tmp_path)))
    assert [look() for _ in range(3)] == ["", "", ""], "what is in there has been there all along"
    meeting.mkdir()
    (meeting / "double_click_to_convert_01.zoom").write_bytes(b"x")
    arrive(meeting, "video1234567890.mp4", 90)
    sound = arrive(meeting, "audio1234567890.m4a", 30)
    assert [look() for _ in range(3)] == ["", "", ""], "Zoom may still be at work"
    os.utime(sound, (time.time() - 70,) * 2)
    assert [look() for _ in range(3)] == [sound, "", ""], "the meeting is one recording"
    assert called(sound) == "Weekly stand-up" and called("/x/2026-12-26 10-00-00.mkv") == "2026-12-26 10-00-00" and called("/x/audio.m4a") == "audio"
    deeper = meeting / "Audio Record"
    deeper.mkdir()
    arrive(deeper, "audioAna1.m4a", 90)
    assert [look() for _ in range(3)] == ["", "", ""]


@pytest.mark.parametrize("before", ["empty", "not there"])
def test_the_first_meeting_after_the_update(tmp_path, before):
    """The folder was chosen in 0.9. With nothing in it, the first meeting counted as one that had always been there. And a drive that isn't connected looks empty, too."""
    top, drive = tmp_path / "zoom", tmp_path / "drive"
    drive.mkdir()
    arrive_in(drive / "2026-12-01 09.00.00 Planning", age=5 * 86400)
    if before == "empty":
        top.mkdir()
    box = Inbox(Store(":memory:"))

    def look():
        return box.take(box.look(str(top)))
    assert [look() for _ in range(3)] == ["", "", ""]
    if before == "not there":
        drive.rename(top)
        assert [look() for _ in range(3)] == ["", "", ""], "years of meetings can be on it"
    sound = arrive_in(top / "2026-12-27 10.00.00 First", age=90)
    assert [look() for _ in range(3)] == ["", sound, ""]


def test_nothing_is_read_while_something_is_recorded(window, tmp_path):
    w = window(inbox=str(tmp_path))
    looked = []
    w.notes.inbox.look = lambda folder: looked.append(folder) or []
    w.notes._recorder = object()
    w.notes._look_in()
    w.notes._recorder = None
    assert not w.notes._looking and not looked
    w.notes._look_in()
    assert w.wait(lambda: looked and not w.notes._looking, 5)


def test_it_becomes_a_recording_by_itself(window, tmp_path):
    folder = tmp_path / "memos"
    folder.mkdir()
    w = window(inbox=str(folder))
    arrive(folder, "Boat ideas.wav")
    w.notes._look_in()
    assert w.wait(lambda: not w.notes._looking, 5)
    w.notes._look_in()
    assert w.wait(lambda: not w.notes._looking, 5)
    assert [n["name"] for n in w.store.notes()] == ["Boat ideas"]
    assert w.wait(lambda: not w.notes._files, 5)
