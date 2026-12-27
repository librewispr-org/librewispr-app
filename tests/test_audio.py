import gc
import os
import sys
import threading
import time
import types
import wave
from pathlib import Path

import numpy as np
import pytest

from sotto import audio, microphones, sounds


class Mic:
    def __init__(self):
        self.stopped = threading.Event()

    def read(self) -> bytes:
        return b"" if self.stopped.wait(0.005) else b"\1\0" * (audio.CHUNK // 2)

    def stop(self) -> None:
        self.stopped.set()

    def close(self) -> None:
        pass


def record(open_):
    errors = []
    r = audio.Recorder(audio.Later(open_), lambda pcm: None, lambda bands: None, errors.append)
    begun = time.monotonic()
    r.start()
    assert time.monotonic() - begun < 0.1  # whoever starts it never waits for the device
    return r, errors


def slow() -> Mic:
    time.sleep(0.3)
    return Mic()


def test_a_slow_microphone():
    r, errors = record(slow)
    time.sleep(0.5)
    assert len(r.stop()) == r.total > 0 and not errors


def test_let_go_before_the_microphone_was_on():
    r, errors = record(slow)
    r.stop()
    assert r.total <= audio.CHUNK and not errors and not r._thread.is_alive()


def test_a_microphone_that_cant_be_opened():
    def none():
        raise OSError
    r, errors = record(none)
    r._thread.join(1)
    assert errors == ["Can't open the microphone"]
    r.stop()


def test_a_command_for_the_microphone(monkeypatch):
    """Windows breaks it into words itself. Done here, the quotes would become part of the program's name."""
    monkeypatch.setattr(audio, "CommandSource", lambda command: command)
    line = '"/opt/my tools/record" --rate 16000'
    assert audio.open_source("", line) == (line if audio.WINDOWS else ["/opt/my tools/record", "--rate", "16000"])
    monkeypatch.setattr(audio, "WINDOWS", True)
    assert audio.open_source("", line) == line


def test_a_file_with_an_unknown_kind_of_sound_is_refused(tmp_path):
    damaged = bytearray(audio.wav_bytes(b"\1\0" * 4000))
    damaged[20:22] = b"\x34\x12"  # what kind of sound it says that it holds
    (tmp_path / "odd.wav").write_bytes(damaged)
    with pytest.raises(RuntimeError, match="no sound in that file"):
        audio.FileSource(str(tmp_path / "odd.wav"))


def held(path):
    """Has this process a file open? Windows then lets nobody move or delete it, or eject its drive, so there a new name is tried: the one that it has."""
    path = os.path.realpath(path)
    if sys.platform == "win32":
        for _ in range(20):  # a virus scanner has it for a moment, a mistake of ours for good
            try:
                os.rename(path, path)
                return False
            except FileNotFoundError:
                return False
            except PermissionError:
                time.sleep(0.05)
        return True
    names = []
    for fd in os.listdir("/dev/fd"):
        try:
            if sys.platform == "darwin":
                import fcntl
                names.append(fcntl.fcntl(int(fd), fcntl.F_GETPATH, bytes(1024)).rstrip(b"\0").decode())
            else:
                names.append(os.readlink(f"/dev/fd/{fd}"))
        except OSError:  # it was only the listing itself, or isn't a file
            pass
    return path in names


@pytest.fixture
def uncollected():
    """What nobody closes stays open, and isn't closed by chance when Python tidies up."""
    gc.disable()
    yield
    gc.enable()


def without_sound(path):
    import av
    with av.open(str(path), "w") as film:
        stream = film.add_stream("mpeg4", rate=5)
        film_format = stream.codec_context
        film_format.width = film_format.height = 64
        film_format.pix_fmt = "yuv420p"
        for _ in range(5):
            film.mux(stream.encode(av.VideoFrame.from_ndarray(np.zeros((64, 64, 3), "u1"), format="rgb24")))
        film.mux(stream.encode())
    return str(path)


def test_nothing_keeps_a_file_open_that_is_no_longer_read(tmp_path, uncollected):
    path = str(tmp_path / "memo.wav")
    Path(path).write_bytes(audio.wav_bytes(bytes(32000 * 20)))
    s = audio.FileSource(path)
    assert s.read() and held(path)
    s.stop()  # from another thread, and the one that reads comes back for more
    assert s.read() == b"" and not held(path)
    s = audio.FileSource(path)
    while s.read():
        pass
    assert not held(path), "at the end, too"
    s.close()
    s = audio.FileSource(path)
    s.close()
    assert not held(path) and s.read() == b""
    with pytest.raises(RuntimeError, match="no sound in that file"):
        audio.FileSource(film := without_sound(tmp_path / "film.mkv"))
    assert not held(film)


def test_a_file_is_not_closed_in_the_middle_of_decoding(tmp_path, uncollected):
    """A slow drive takes its time, and closing what the decoder works on would crash. It's closed by the one who reads, as soon as the drive has answered."""
    path, asked, answers = str(tmp_path / "memo.wav"), threading.Event(), threading.Event()
    Path(path).write_bytes(audio.wav_bytes(bytes(32000 * 20)))
    s = audio.FileSource(path)
    sound = s._sound

    def slow():
        asked.set()
        answers.wait(5)
        yield from sound
    s._sound = slow()
    reads = threading.Thread(target=lambda: [None for _ in iter(s.read, b"")])
    reads.start()
    assert asked.wait(5)
    begun = time.monotonic()
    s.close()
    assert time.monotonic() - begun < 1 and held(path), "nobody waits for the drive"
    answers.set()
    reads.join(5)
    assert not reads.is_alive() and not held(path)


def room(seconds, clicks=0):
    r = np.random.default_rng(1)
    x = r.normal(size=int(seconds * audio.RATE)) * 30
    for at in np.linspace(0.02, seconds - 0.05, clicks):  # the dictation key, much louder than the room
        i = int(at * audio.RATE)
        x[i:i + 200] += r.normal(size=200) * np.exp(-np.arange(200) / 40) * 9000
    return x


def test_a_key_click_is_not_a_voice():
    assert not audio.voice(b"") and not audio.voice(b"\0\0" * 100)
    assert not audio.voice(np.zeros(audio.RATE, "<i2").tobytes())
    assert not audio.voice(room(3).astype("<i2").tobytes())
    assert not audio.voice(room(3, 12).astype("<i2").tobytes())


def test_a_hum_is_not_a_voice():
    t = np.arange(audio.RATE * 2) / audio.RATE
    for pitch in (100, 120, 180):  # a power supply, a fan
        hum = sum(np.sin(2 * np.pi * pitch * n * t) / n for n in range(1, 9)) * 150
        assert not audio.voice((hum + room(2, 1)).astype("<i2").tobytes())


def test_a_voice_is_found_however_quiet_and_late():
    with wave.open(str(Path(__file__).parent / "data/speech.wav")) as f:
        speech = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype(float)
    assert audio.voice(speech.astype("<i2").tobytes()) and audio.voice((speech / 30).astype("<i2").tobytes())
    first = speech[:audio.RATE]
    assert audio.voice(np.concatenate([room(7), first, room(1)]).astype("<i2").tobytes())


@pytest.mark.parametrize("bends", [1.2, 3])
@pytest.mark.parametrize("style", [s for s in sounds.CHOICES if s != "off"])
def test_its_own_sounds_are_not_a_voice(style, bends):
    """Tapping the key wrote "Okay" and "Mm-hmm" on a laptop, whose microphone hears the start sound from the speakers."""
    def heard(name):  # by a microphone: 16 kHz, from a small speaker that distorts, much louder than the room
        x = sounds.render(style, name)
        x = np.tanh(bends * x[:len(x) // 3 * 3].reshape(-1, 3).mean(1) / np.abs(x).max())
        return x / np.sqrt((x * x).mean()) * 900
    sound = room(1.2, 1)
    for name, at in (("stop", 0), ("start", 0.2), ("stop", 0.8)):
        x = heard(name)[:int((1.2 - at) * audio.RATE)]
        sound[int(at * audio.RATE):][:len(x)] += x
    assert not audio.voice(sound.astype("<i2").tobytes(), sounds.bands(style))
    with wave.open(str(Path(__file__).parent / "data/speech.wav")) as f:
        speech = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype(float)
    sound[4000:16000] += speech[4000:16000]
    assert audio.voice(sound.clip(-32767, 32767).astype("<i2").tobytes(), sounds.bands(style)), "but somebody who talks over it is heard"


def test_a_sound_that_a_full_disk_cut_short_is_made_again(monkeypatch, tmp_path):
    played, real = [], wave.Wave_write.writeframes
    monkeypatch.setattr(sounds, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(sounds, "_play", played.append)

    def full(w, data):
        real(w, data[:4000])
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(wave.Wave_write, "writeframes", full)
    sounds.play("start")
    assert not played and not list(tmp_path.iterdir())
    monkeypatch.setattr(wave.Wave_write, "writeframes", real)
    sounds.play("start")
    with wave.open(str(played[0])) as f:
        assert f.getnframes() == len(sounds.render("felt", "start")) and list(tmp_path.iterdir()) == played


# --- microphones that come and go (macOS and Windows), with a stand-in for PortAudio ---------------------------------------------

class Port:
    """PortAudio, as far as it's needed: it knows the microphones that were there when it was started."""
    class PortAudioError(Exception):
        pass

    def __init__(self, *there):
        self.there, self.default_one = list(there), 0
        self._initialized, self.starts, self.open = 0, 0, []
        self._initialize()
        port = self

        class Stream:
            def __init__(self, device=None, **_):
                name = port.known[port.default_one if device is None else device]["name"]
                if name not in port.there:
                    raise port.PortAudioError("Invalid device")
                self.name = name

            def start(self):
                port.open.append(self)

            def stop(self):
                pass

            def close(self):
                if self in port.open:
                    port.open.remove(self)
        self.RawInputStream = Stream

    def _initialize(self):
        self._initialized += 1
        self.starts += 1
        self.known = [{"name": n[:31], "max_input_channels": 1, "hostapi": 0} for n in self.there]
        self.default = type("default", (), {"hostapi": 0, "device": {"input": self.default_one if self.there else -1}})

    def _terminate(self):
        assert not self.open, "that would have ended a recording"
        self._initialized -= 1

    def query_devices(self):
        return self.known


@pytest.fixture
def port(monkeypatch):
    p = Port("Built-in", "Webcam")
    monkeypatch.setitem(sys.modules, "sounddevice", p)
    monkeypatch.setattr(microphones, "LINUX", False)
    monkeypatch.setattr(microphones, "WINDOWS", False)
    monkeypatch.setattr(microphones, "state", lambda: (tuple(p.there), p.default_one))
    monkeypatch.setattr(microphones, "_open", [])
    monkeypatch.setattr(microphones, "_whole", {})
    p.watch, watches = lambda changed: watches.append(microphones.watch(changed, every=0.02)), []
    yield p
    for w in watches:
        w.set()
    time.sleep(0.05)


def eventually(what, seconds=2.0):
    end = time.monotonic() + seconds
    while not what() and time.monotonic() < end:
        time.sleep(0.005)
    return what()


def test_a_headset_that_is_connected_later_is_there_without_a_restart(port):
    changes = []
    port.watch(lambda: changes.append(microphones.found()))
    assert eventually(lambda: port.starts == 1)
    time.sleep(0.15)
    assert port.starts == 1 and not changes, "nothing has changed, so nothing is started again"
    port.there, port.default_one = ["Built-in", "Webcam", "Headset"], 2
    assert eventually(lambda: changes)
    assert [m["value"] for m in changes[-1]] == ["", "Built-in", "Webcam", "Headset"]
    s = audio.DeviceSource([])
    assert s.name == "Headset" == port.open[0].name, "and it is the one that's used, because the system says so"
    s.close()


def test_never_while_something_is_being_recorded(port):
    port.watch(lambda: None)
    time.sleep(0.1)
    s = audio.DeviceSource(["Webcam"])
    port.there = [*port.there, "Headset"]
    time.sleep(0.2)
    assert port.starts == 1 and port.open and not microphones.renew()
    s.close()
    assert eventually(lambda: port.starts == 2), "but as soon as it's over"


def test_a_recording_that_begins_just_then_waits_for_it(port, monkeypatch):
    slow = port._initialize
    monkeypatch.setattr(port, "_initialize", lambda: (time.sleep(0.2), slow()))
    port.there = ["Headset"]
    t = threading.Thread(target=microphones.renew)
    t.start()
    time.sleep(0.05)
    s = audio.DeviceSource([])
    assert s.name == "Headset"
    s.close()
    t.join()


def test_the_first_one_that_is_wanted_and_there(port, monkeypatch):
    monkeypatch.setattr(microphones, "_now", None)
    port.watch(lambda: None)
    wanted = ["Headset", "Webcam"]
    assert microphones.pick(wanted) == "Webcam"
    s = audio.DeviceSource(wanted)
    assert (s.name, s.mic) == ("Webcam", "Webcam")
    s.close()
    port.there = [*port.there, "Headset"]
    assert eventually(lambda: microphones.pick(wanted) == "Headset")
    port.there = ["Built-in"]
    s = audio.DeviceSource(wanted)  # both have just gone
    assert (s.name, s.mic) == ("Built-in", "")
    s.close()


def test_one_that_is_pulled_out_in_the_middle(port, monkeypatch):
    """PortAudio just sends nothing more, and finds the others only when it's started again."""
    monkeypatch.setattr(audio, "_GONE_S", 0.1)
    port.there, told = ["Built-in", "Headset", "Webcam"], []
    microphones.renew()
    source = audio.Later(lambda: audio.DeviceSource(["Headset", "Webcam"]), lambda s: told.append((s.name, s.mic)))
    source._begin()
    source._source._q.put(b"1" * audio.CHUNK)
    assert source.read() == b"1" * audio.CHUNK
    port.there = ["Built-in", "Webcam"]
    begin = source._begin
    monkeypatch.setattr(source, "_begin", lambda: (begin(), source._source._q.put(b"2" * audio.CHUNK)))
    assert source.read() == b"2" * audio.CHUNK and told == [("Webcam", "Webcam")] and [s.name for s in port.open] == ["Webcam"]
    source.stop()
    source.close()
    assert not port.open and not microphones._open


def test_a_microphone_that_has_just_gone(port):
    port.there = ["Built-in"]
    s = audio.DeviceSource(["Webcam"])  # before anybody has noticed
    assert s.name == "Built-in"
    s.close()
    port.there = []
    with pytest.raises(RuntimeError):
        audio.DeviceSource([])
    assert not microphones._open


@pytest.mark.parametrize("late", [True, False])
def test_every_microphone_is_closed_once(port, late):
    """A headset can take longer to open than anybody waits for it. For as long as one counts as open, no other is found."""
    ready, got = threading.Event(), []
    source = audio.Later(lambda: ready.wait(2) and audio.DeviceSource([]))
    reader = threading.Thread(target=lambda: got.append(source.read()))
    reader.start()
    if not late:
        ready.set()
        assert eventually(lambda: port.open)
    source.stop()
    source.close()
    ready.set()
    reader.join(2)
    assert got == [b""] and not port.open and not microphones._open and microphones.renew()
    source.close()  # and a second time does nothing


def test_names_that_windows_cuts_off(port, monkeypatch):
    long = ["Headset Microphone (Jabra Evolve2 65 Flex)", "Headset Microphone (Jabra Evolve2 65 Mono)", "Microphone (USB)"]
    asked = []
    windows = types.ModuleType("sotto.playing.windows")
    windows.microphone_names = lambda: asked.append(1) or list(port.there)
    monkeypatch.setitem(sys.modules, "sotto.playing.windows", windows)
    monkeypatch.setattr(microphones, "WINDOWS", True)
    port.there = long
    monkeypatch.setattr(port, "RawInputStream", lambda device, **_: types.SimpleNamespace(start=lambda: None, close=lambda: None, device=device))
    microphones.renew()
    assert port.known[0]["name"] == port.known[1]["name"] == "Headset Microphone (Jabra Evolv"
    found = microphones.found()
    assert [m["label"] for m in found[1:]] == long
    assert [m["value"] for m in found[1:]] == long, "two that begin the same can only be told apart by the whole name"
    s = audio.DeviceSource([long[1]])
    assert (s._stream.device, s.name) == (1, long[1])
    s.close()
    port.there = long[1:]
    microphones.renew()
    assert microphones.found()[1] == {"value": "Headset Microphone (Jabra Evolv", "label": long[1]}, "what older versions remembered still fits"
    assert audio.DeviceSource(["Headset Microphone (Jabra Evolv"]).name == long[1]
    assert len(asked) == 2, "Windows is only asked again when something has changed"


def test_the_log_shows_how_loud_it_was_around_the_key():
    r = audio.Recorder(None, lambda pcm: None, lambda bands: None, print)
    r.loud.extend([-60.0] * 60 + [-30.0, -31.0, -58.0])
    r._room.extend(r.loud)
    assert r.around(61) == "3 is a word: " + " ".join(["0"] * 49 + ["30"]) + " | 29 2"
    assert audio.Recorder(None, lambda pcm: None, lambda bands: None, print).around(0).endswith(" | ")  # nothing recorded at all


def test_the_pill_shows_a_whisper_and_a_shout_and_no_empty_room():
    """How high the lines are, from what is heard: rooms that are quiet or have a fan, and a voice of three kinds."""
    rng, hz = np.random.default_rng(1), np.fft.rfftfreq(audio.RATE, 1 / audio.RATE)

    def sound(seconds, db, low, high):
        x = np.fft.irfft(np.fft.rfft(rng.standard_normal(audio.RATE)) * ((hz > low) & (hz < high)))
        return np.tile(x * 32768 * 10 ** (db / 20) / np.sqrt(np.mean(x * x)), 9)[:int(seconds * audio.RATE)]
    for room in (-62, -48):
        words = [sound(2, room, 60, 7000)]
        for db in (-20, -40, -8):  # aloud, whispered, shouted
            for _ in range(5):
                words += [sound(0.3, db, 150, 4000), sound(0.1, room, 60, 7000)]
            words.append(sound(1, room, 60, 7000))
        pcm, told = np.concatenate(words).clip(-32767, 32767).astype("<i2").tobytes(), []
        chunks = iter([pcm[i:i + audio.CHUNK] for i in range(0, len(pcm), audio.CHUNK)])
        audio.Recorder(types.SimpleNamespace(read=lambda c=chunks: next(c, b"")), lambda pcm: None, told.append, lambda why: None)._run()
        assert len(told) == len(pcm) // audio.CHUNK and all(len(b) == audio.BANDS and 0 <= min(b) and max(b) <= 1 for b in told), "one for every 20 ms"
        top = [max(b) for b in told]
        aloud, whispered, shouted = (float(np.median([v for v in top[at:at + 100] if v > 0.05] or [0])) for at in (100, 250, 400))
        assert max(top[:98]) < 0.15 and max(top[215:248]) < 0.15, "an empty room is flat, also in the first second"
        assert 0.6 < aloud < shouted <= 1 and 0.12 < whispered < aloud - 0.2, (room, aloud, whispered, shouted)


@pytest.mark.parametrize("belongs", [True, False])
def test_what_is_kept_aside_comes_in_at_its_place_or_not_at_all(belongs):
    """The call seems to be over, and nobody knows yet whether what is heard now is still a part of it."""
    chunks = [np.full(320, n, "<i2").tobytes() for n in range(1, 13)]

    class Source:
        at = 0

        def read(self):  # while the recorder waits for the next sound, somebody else decides
            self.at += 1
            if self.at == 4:
                r.hold()
            if self.at == 9 and belongs:
                r.let_in()
            return chunks[self.at - 1] if self.at <= len(chunks) else b""
        stop = close = lambda self: None
    r = audio.Recorder(Source(), lambda pcm: None, lambda bands: None, lambda why: None)
    r._run()
    got = np.frombuffer(r.stop(), "<i2")[::320].tolist()
    assert got == (list(range(1, 13)) if belongs else [1, 2, 3]) and r.total == len(got) * audio.CHUNK


def test_what_is_kept_aside_is_not_lost_if_the_microphone_ends_just_then():
    chunks = iter([b"\1\0" * 320] * 5)

    class Source:
        def read(self):
            got = next(chunks, b"")
            r.hold() if got and not r.total else None
            r.let_in() if not got else None
            return got
        stop = close = lambda self: None
    r = audio.Recorder(Source(), lambda pcm: None, lambda bands: None, lambda why: None)
    r._run()
    assert r.total == 5 * audio.CHUNK
