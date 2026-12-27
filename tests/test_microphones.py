"""Several microphones, in the order in which somebody wants them: the first one that is there is used, and when it goes away in the middle, the next one goes on."""
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt

from sotto import audio, microphones
from test_silence import CHUNKS
from test_window import labelled

HEADSET, WEBCAM, LAPTOP = ({"value": v, "label": n} for v, n in (("usb", "Headset"), ("cam", "Webcam"), ("pci", "Laptop")))
DEFAULT = {"value": "", "label": "System default"}


@pytest.fixture(autouse=True)
def anew(monkeypatch):
    monkeypatch.setattr(microphones, "_now", None)
    monkeypatch.setattr(microphones, "_last", ([], ""))


@pytest.fixture
def pactl(monkeypatch):
    """Linux, with these microphones. None: no such program."""
    here = SimpleNamespace(there=["usb", "cam", "pci"], asked=0)

    def run(command, **_):
        here.asked += 1
        if here.there is None:
            raise FileNotFoundError("pactl")
        assert command == ["pactl", "list", "short", "sources"]
        return subprocess.CompletedProcess(command, 0, "".join(f"{n}\t{name}\tPipeWire\tfloat32le 2ch 48000Hz\tSUSPENDED\n" for n, name in enumerate(["speakers.monitor", *here.there])))
    monkeypatch.setattr(microphones, "LINUX", True)
    monkeypatch.setattr(microphones.subprocess, "run", run)
    return here


def test_the_first_one_that_is_there(pactl):
    wanted = ["usb", "cam"]
    assert microphones.pick(wanted) == "usb"
    pactl.there = ["cam", "pci"]
    assert microphones.pick(wanted) == "cam"
    pactl.there = ["pci"]
    assert microphones.pick(wanted) == "", "then the system decides"
    pactl.there = ["pci", "usb"]
    assert microphones.pick(wanted) == "usb", "and it's used again as soon as it's back"
    pactl.there = None
    assert microphones.pick(wanted) == "usb", "who can't say may be able to record all the same"
    asked = pactl.asked
    assert microphones.pick([]) == "" and pactl.asked == asked, "whoever hasn't chosen any doesn't wait for that"


def test_what_older_versions_have_remembered():
    assert microphones.saved({"mic": "", "mics": []}) == []
    assert microphones.saved({"mic": "usb", "mics": []}) == ["usb"]
    assert microphones.saved({"mic": "usb", "mics": [HEADSET, WEBCAM]}) == ["usb", "cam"]
    assert microphones.saved({"mic": "pci", "mics": [HEADSET, WEBCAM]}) == ["pci", "usb", "cam"], "an older version, which knows only one, has chosen another"


def test_one_for_now(pactl):
    settings = {"mic": "usb", "mics": [HEADSET, WEBCAM]}
    microphones.use("pci")
    assert microphones.order(settings) == ["pci", "usb", "cam"] and microphones.pick(microphones.order(settings)) == "pci"
    microphones.use("")
    assert microphones.order(settings) == [], "the system's default can be one, too"
    microphones.use("pci")
    pactl.there = ["usb"]
    assert microphones.pick(microphones.order(settings)) == "usb"
    pactl.there = ["usb", "pci"]
    assert microphones.order(settings) == ["usb", "cam"], "when it has gone, that was it"


def test_nobody_waits_for_the_look_at_what_is_there(pactl, monkeypatch):
    """Finding out takes a few milliseconds, and a recorder needs fifty to start. So the likely one is started first."""
    log = []

    class Program:
        def __init__(self, command):
            self.which = next((c.removeprefix("--device=") for c in command if c.startswith("--device=")), "")
            log.append(("on", self.which))

        def stop(self):
            log.append(("off", self.which))

        def close(self):
            pass
    look = microphones.pick
    monkeypatch.setattr(audio, "LINUX", True)
    monkeypatch.setattr(audio.shutil, "which", lambda name: name)
    monkeypatch.setattr(audio, "CommandSource", Program)
    monkeypatch.setattr(microphones, "pick", lambda wanted: (log.append("look"), look(wanted))[1])
    assert audio.open_source(["usb", "cam"]).mic == "usb" and log == [("on", "usb"), "look"]
    log.clear()
    pactl.there = ["cam"]
    assert audio.open_source(["usb", "cam"]).mic == "cam" and log == [("on", "usb"), "look", ("off", "usb"), ("on", "cam")]
    log.clear()
    assert audio.open_source(["usb", "cam"]).mic == "cam" and log == [("on", "cam"), "look"], "the next time it knows"
    log.clear()
    assert audio.open_source([]).mic == "" and log == [("on", ""), "look"]


# --- in the middle ---------------------------------------------------------------------------------------------------

class Mic:
    """Its sound carries its number, and after `chunks` somebody pulls its plug."""

    def __init__(self, n, chunks=10_000, mic="", name=""):
        self.n, self.left, self.mic, self.name, self.off, self.closed = n, chunks, mic, name, threading.Event(), False

    def read(self):
        if self.off.wait(0.002) or not self.left:
            return b""
        self.left -= 1
        return bytes([self.n, 0]) * (audio.CHUNK // 2)

    def stop(self):
        self.off.set()

    def close(self):
        self.closed = True


def recorded(open_, go_on, until):
    heard, errors = bytearray(), []
    source = audio.Later(open_, go_on)
    r = audio.Recorder(source, heard.extend, lambda bands: None, errors.append)
    r.start()
    end = time.monotonic() + 3
    while not until(r, errors) and time.monotonic() < end:
        time.sleep(0.005)
    heard += r.stop()
    return [k for k in dict.fromkeys(heard[::2])], len(heard) // audio.CHUNK, errors


def test_the_next_one_goes_on(monkeypatch):
    mics, told = [Mic(1, 20, "usb", "Headset"), Mic(2, 10_000, "cam", "Webcam")], []
    there = list(mics)
    who, chunks, errors = recorded(lambda: there.pop(0), lambda s: told.append((s.name, s.mic)), lambda r, _: r.total > 40 * audio.CHUNK)
    assert who == [1, 2] and chunks > 40 and not errors, "all of the first one, and then the second"
    assert told == [("Webcam", "cam")] and mics[0].closed


def test_a_sound_system_that_starts_again(monkeypatch):
    """For a moment nothing can be opened."""
    tries = []

    def open_():
        tries.append(1)
        if len(tries) == 1:
            return Mic(1, 20)
        if len(tries) < 4:
            raise RuntimeError("Can't open the microphone")
        return Mic(3)
    who, _, errors = recorded(open_, lambda s: None, lambda r, _: r.total > 30 * audio.CHUNK)
    assert who == [1, 3] and not errors and len(tries) == 4


def test_when_there_is_no_other_one_it_ends_with_what_was_said(monkeypatch):
    monkeypatch.setattr(audio, "_GO_ON_S", 0.25)
    first = [Mic(1, 20)]

    def open_():
        if first:
            return first.pop()
        raise RuntimeError("Can't open the microphone")
    who, chunks, errors = recorded(open_, lambda s: None, lambda r, errors: errors)
    assert (who, chunks, errors) == ([1], 20, ["The microphone stopped"])


def test_letting_go_of_the_key_in_the_gap(monkeypatch):
    """Nobody waits then until another one is found. Here that would take for ever, and how fast the computer is doesn't matter."""
    monkeypatch.setattr(audio, "_GO_ON_S", float("inf"))
    opened, gap, before = [Mic(1, 20)], threading.Event(), set(threading.enumerate())

    def open_():
        if opened:
            return opened.pop()
        gap.set()
        raise RuntimeError("Can't open the microphone")
    who, chunks, errors = recorded(open_, lambda s: None, lambda r, _: gap.is_set())
    assert (who, chunks, errors) == ([1], 20, []) and not [t for t in threading.enumerate() if t not in before and t.name == "sotto-mic"], "and nothing goes on looking"


def test_a_program_of_somebodys_own_just_ends():
    who, chunks, errors = recorded(lambda: Mic(1, 20), None, lambda r, errors: errors)
    assert (who, chunks, errors) == ([1], 20, ["The microphone stopped"])


def test_one_that_never_gave_a_sound_is_an_error_at_once():
    _, _, errors = recorded(lambda: Mic(1, 0), lambda s: None, lambda r, errors: errors)
    assert errors == ["Can't open the microphone"]


def test_one_that_is_kept_ready_makes_way_for_a_better_one():
    """Somebody dictates with the webcam and then plugs in the headset, which comes first."""
    awake, better = audio.Awake(), ["cam"]
    opened = []

    def open_():
        opened.append(Mic(len(opened) + 1, mic=better[0], name=better[0]))
        return opened[-1]
    try:
        for want, many in (("cam", 1), ("cam", 1), ("usb", 2), ("usb", 2)):
            better[0] = want
            share = awake.take(lambda: better[0], open_, time.monotonic())
            assert share.read() and share.mic == share.name == want and len(opened) == many
            share.stop()
            time.sleep(0.05)
    finally:
        awake.close()


def test_a_dictation_goes_on_and_says_so(window, monkeypatch):
    from sotto import engine
    w = window(mic="usb", mics=[HEADSET, WEBCAM])
    monkeypatch.setattr(microphones, "shared", lambda: True)
    monkeypatch.setattr(microphones, "wireless", lambda mic: False)
    monkeypatch.setattr(microphones, "pick", lambda wanted: wanted[0])
    there = [Mic(1, 25, "usb", "Headset"), Mic(2, 10_000, "cam", "Webcam")]
    for m in there:
        monkeypatch.setattr(m, "read", lambda read=m.read: CHUNKS["voice"] if read() else b"")
    wanted = []
    monkeypatch.setattr(engine.audio, "open_source", lambda order, *_: (wanted.append(list(order)), there.pop(0))[1])
    monkeypatch.setattr(engine, "MOVED_MS", 200)
    e = w.engine
    e._on_key("down", time.monotonic())
    assert w.wait(lambda: e.aside == "Now listening to Webcam", 2) and e.state == "recording" and wanted == [["usb", "cam"]] * 2
    assert w.wait(lambda: e.aside == "", 1) and e.recorder.total > 25 * audio.CHUNK
    e.cancel(silent=True)
    e._awake.close()


# --- the window ------------------------------------------------------------------------------------------------------

def shown(w):
    """The titles of the rows about microphones, and what is chosen there."""
    titles = ("Microphone", "When that isn't connected", "And when that isn't either")
    return [labelled(w, t).property("displayText") for t in titles if w.find(t)]


def test_putting_them_in_order(window):
    w = window().page("settings/microphone")
    w.hub._set_mics([DEFAULT, HEADSET])
    w.wait()
    assert shown(w) == ["System default"], "nobody is asked for more than they need"
    w.hub.placeMic(0, "usb")
    w.wait()
    assert shown(w) == ["Headset"], "there is no other one that could take its place"
    w.hub._set_mics([DEFAULT, HEADSET, WEBCAM, LAPTOP])
    w.wait()
    assert shown(w) == ["Headset", "System default"]
    second = labelled(w, "When that isn't connected")
    second.forceActiveFocus()
    w.press(Qt.Key.Key_Down)  # with the keyboard: this opens the list
    w.press(Qt.Key.Key_Down)
    w.press(Qt.Key.Key_Return)
    assert shown(w) == ["Headset", "Webcam", "System default"] and second.property("activeFocus")
    w.hub.placeMic(2, "pci")
    w.wait()
    assert shown(w) == ["Headset", "Webcam", "Laptop"]
    assert (w.config["mic"], w.config["mics"]) == ("usb", [HEADSET, WEBCAM, LAPTOP])
    w.hub.placeMic(0, "cam")
    w.wait()
    assert shown(w) == ["Webcam", "Headset", "Laptop"], "the two change places"
    w.hub.placeMic(1, "")
    w.wait()
    assert shown(w) == ["Webcam", "System default"] and w.config["mics"] == [WEBCAM]
    w.hub.set("mic", "")  # as on the welcome page
    w.wait()
    assert shown(w) == ["System default"] and w.config["mics"] == []
    assert not w.complaints


def test_one_that_is_not_connected_keeps_its_place_and_its_name(window):
    w = window(mic="usb", mics=[HEADSET, WEBCAM]).page("settings/microphone")
    w.hub._set_mics([DEFAULT, WEBCAM, LAPTOP])
    w.wait()
    assert shown(w) == ["Headset (not connected)", "Webcam", "System default"] and w.hub.mic == "cam"
    w.hub._set_mics([DEFAULT, HEADSET, WEBCAM, LAPTOP])
    w.wait()
    assert shown(w)[0] == "Headset" and w.hub.mic == "usb"


def test_the_name_of_one_that_was_chosen_before_there_was_an_order(window):
    w = window(mic="usb").page("settings/microphone")
    w.hub._set_mics([DEFAULT, HEADSET, WEBCAM])
    w.hub._set_mics([DEFAULT, WEBCAM])
    w.wait()
    assert shown(w)[0] == "Headset (not connected)" and w.config["mics"] == [HEADSET]


def test_from_the_pill_it_is_only_for_now(window):
    w = window(mic="usb", mics=[HEADSET, WEBCAM])
    w.hub._set_mics([DEFAULT, HEADSET, WEBCAM, LAPTOP])
    w.hub.useMic("pci")
    assert w.hub.mic == "pci" and w.config["mic"] == "usb" and w.hub.micOrder == ["usb", "cam"]
    w.hub.useMic("usb")
    assert w.hub.mic == "usb" and microphones.for_now() is None, "the one that comes first anyway"
    w.hub.useMic("pci")
    w.hub._set_mics([DEFAULT, HEADSET, WEBCAM])
    w.hub._set_mics([DEFAULT, HEADSET, WEBCAM, LAPTOP])
    assert w.hub.mic == "usb", "it went away, and that was it"
    w = window()
    w.hub._set_mics([DEFAULT, HEADSET, WEBCAM])
    w.hub.useMic("usb")
    assert w.config["mic"] == "usb" and w.hub.mic == "usb", "whoever has no order just chooses, as always"
    w.hub.useMic("cam")
    assert w.config["mics"] == [WEBCAM]
