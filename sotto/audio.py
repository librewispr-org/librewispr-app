"""Microphone capture: 16 kHz mono PCM kept in memory, plus level bands and pause detection."""
from __future__ import annotations

import io
import queue
import shlex
import shutil
import subprocess
import threading
import time
import wave
from array import array
from collections import deque
from collections.abc import Callable
from contextlib import suppress
from fractions import Fraction
from pathlib import Path

import numpy as np

from . import microphones
from .debug import error
from .system import LINUX, WINDOWS

RATE = 16000
CHUNK = 640  # bytes: 20 ms
BANDS = 7
_NEAR = np.hanning(480)
_EDGES = (np.geomspace(110, 5200, BANDS + 1) * len(_NEAR) / RATE).round().astype(int)  # where each band begins in the spectrum of 30 ms
_TILT = np.linspace(1, 3.2, BANDS) / np.sqrt(np.diff(_EDGES))  # speech tilts down


def slower(pcm: bytes, by: float = 1.5) -> bytes:
    """The same speech at the same pitch, drawn out. For a video that is watched at a higher speed."""
    import av
    graph = av.filter.Graph()
    source, change, sink = graph.add_abuffer(format="s16", sample_rate=RATE, layout="mono", time_base=Fraction(1, RATE)), graph.add("atempo", str(1 / by)), graph.add("abuffersink")
    source.link_to(change)
    change.link_to(sink)
    graph.configure()
    frame = av.AudioFrame.from_ndarray(np.frombuffer(pcm, "<i2")[None], format="s16", layout="mono")
    frame.sample_rate, frame.pts, frame.time_base = RATE, 0, Fraction(1, RATE)
    source.push(frame)
    source.push(None)
    out = []
    with suppress(av.BlockingIOError, av.EOFError):
        while True:
            out.append(sink.pull().to_ndarray().tobytes())
    return b"".join(out)


def wav_bytes(pcm: bytes) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return out.getvalue()


class CommandSource:
    """A program that writes PCM to stdout."""

    def __init__(self, command: list[str] | str):
        self.mic = ""  # which microphone it records with, as in the settings
        self._proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)

    def read(self) -> bytes:
        return self._proc.stdout.read(CHUNK)

    def stop(self) -> None:
        if self._proc.poll() is None:
            self._proc.terminate()

    def close(self) -> None:
        try:
            self._proc.wait(2)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.wait()


class DeviceSource:
    """The system's own audio API, through PortAudio."""

    def __init__(self, wanted: list[str]):
        self._q: queue.Queue[bytes] = queue.Queue()
        self._rest, self._heard = b"", False
        try:
            self._stream, self.name, self.mic = self._mine = microphones.begin(lambda: self._start(wanted))
        except Exception as e:  # PortAudio's own, and what Python says about odd devices
            error(e, "microphone")
            raise RuntimeError("Can't open the microphone") from e

    def _start(self, wanted: list[str]) -> tuple:
        import sounddevice as sd
        device, name, mic = microphones.number(wanted)
        stream = sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=CHUNK // 2, device=device,
                                   callback=lambda data, *_: self._q.put(bytes(data)))
        try:
            stream.start()
        except Exception:
            stream.close()
            raise
        return stream, name, mic

    def read(self) -> bytes:
        while len(self._rest) < CHUNK:
            try:
                block = self._q.get(timeout=_GONE_S if self._heard else 3)
            except queue.Empty:  # unplugged
                return b""
            if not block:
                return b""
            self._heard = True
            self._rest += block
        out, self._rest = self._rest[:CHUNK], self._rest[CHUNK:]
        return out

    def stop(self) -> None:
        self._stream.stop()  # plays out what is buffered first
        self._q.put(b"")

    def close(self) -> None:
        try:
            self._stream.close()
        finally:
            microphones.end(self._mine)


def short(pcm: bytes, most: float = 27, least: float = 15) -> list[bytes]:
    """For models that hear half a minute at a time: pieces of at most `most` seconds, cut at the quietest tenth of a second."""
    out, tenth = [], RATE // 10
    while len(pcm) > most * RATE * 2:
        a = np.frombuffer(pcm, "<i2", int(most * RATE)).astype(np.float32)[int(least * RATE):]
        quiet = int(np.square(a[:len(a) // tenth * tenth].reshape(-1, tenth)).mean(1).argmin())
        cut = (int(least * RATE) + quiet * tenth + tenth // 2) * 2
        out.append(pcm[:cut])
        pcm = pcm[cut:]
    return [*out, pcm]


def split(pcm: bytes) -> list[bytes]:
    """Cut a long stretch of sound at its pauses, the way a live recording is cut. Speech models lose words when given minutes at once."""
    if len(pcm) <= 45 * RATE * 2:
        return [pcm]
    out: list[bytes] = []

    class Whole:
        at = 0

        def read(self) -> bytes:
            self.at += CHUNK
            return pcm[self.at - CHUNK:self.at]

        def stop(self) -> None:
            pass
        close = stop
    r = Recorder(Whole(), out.append, lambda _: None, lambda _: None)
    r.start()
    r._thread.join()
    rest = r.stop() + pcm[len(pcm) // CHUNK * CHUNK:]
    return [*out, rest] if rest else out


# A playlist can call itself talk.mp3 and have the decoder open other files or addresses. So only formats that hold their own sound are read.
_FORMATS = ("wav,w64,mp3,mov,mp4,m4a,3gp,aac,flac,ogg,matroska,webm,asf,aiff,avi,caf,amr,au,mpeg,mpegts,flv,wv,ape,tta,ac3,eac3,dts,rm,gsm,voc")
_CHANNELS = 24


class FileSource:
    """The sound in any audio or video file, as fast as it can be decoded. `path` can also be an open file. `after`: so many bytes of sound have been heard already.

    Windows lets nobody move or delete a file, or eject its drive, as long as somebody has it open. So whoever reads lets go of it as soon as there's nothing more to read. No other thread
    may do that in the middle of decoding: it would crash."""

    def __init__(self, path, after: int = 0):
        import av
        self._file, self._reading = None, threading.Lock()
        try:
            self._file = av.open(path, options={"format_whitelist": _FORMATS, "protocol_whitelist": "file"})
            stream = self._file.streams.audio[0]
            if not stream.codec_context or not 0 < stream.codec_context.channels <= _CHANNELS:  # no decoder knows this kind, or absurd numbers, on which the converter crashes
                raise OSError
        except (av.FFmpegError, IndexError, OSError, ValueError) as e:
            if self._file:  # a video without sound, for example
                self._file.close()
            raise RuntimeError("There's no sound in that file that LibreWispr can read") from e
        self._sound = self._decode(stream)
        self._rest, self._after = b"", after
        self._stopped = False

    def _decode(self, stream):
        """The sound, one packet after the other: a damaged one costs only itself, and not everything after it."""
        import av
        shape, resampler = None, None

        def convert(frame) -> list[bytes]:
            nonlocal shape, resampler
            try:
                return [b.to_ndarray().tobytes() for b in resampler.resample(frame)] if resampler else []
            except (av.FFmpegError, ValueError):
                shape = resampler = None  # one that has failed must not be asked again: that can crash
                return []
        packets = self._file.demux(stream)
        while True:
            try:
                packet = next(packets, None)
            except (av.FFmpegError, EOFError):  # the file ends in the middle of something
                packet = None
            try:
                frames = packet.decode() if packet is not None else []
            except (av.FFmpegError, EOFError, ValueError):
                continue
            for frame in frames:
                if not 0 < frame.layout.nb_channels <= _CHANNELS or not 1000 <= frame.sample_rate <= 800_000:
                    continue
                if shape != (now := (frame.format.name, frame.layout.name, frame.sample_rate)):  # two recordings joined into one file
                    yield from convert(None)
                    shape, resampler = now, av.AudioResampler(format="s16", layout="mono", rate=RATE)
                yield from convert(frame)
            if packet is None:
                yield from convert(None)
                return

    def read(self) -> bytes:
        with self._reading:
            while len(self._rest) < CHUNK and not self._stopped:
                got = next(self._sound, None)
                self._rest += got or b""
                if self._after:
                    self._rest, self._after = self._rest[self._after:], max(0, self._after - len(self._rest))
                self._stopped = self._stopped or got is None  # stop() can come from another thread in between
            if self._stopped:
                self._let_go()
            out, self._rest = self._rest[:CHUNK], self._rest[CHUNK:]
            return out.ljust(CHUNK, b"\0") if out else b""

    def _let_go(self) -> None:
        self._sound.close()
        self._file.close()

    def stop(self) -> None:
        self._stopped, self._rest = True, b""

    def close(self) -> None:
        self.stop()
        if self._reading.acquire(blocking=False):  # otherwise the one who reads does it, with this read or the next
            try:
                self._let_go()
            finally:
                self._reading.release()


def pieces(source):
    """Any length of sound as (seconds from the start, sound), cut at pauses in the same way as while somebody is talking."""
    vad, buf, start = PauseDetector(), bytearray(), 0
    while len(chunk := source.read()) == CHUNK:
        buf += chunk
        x = np.frombuffer(chunk, dtype="<i2").astype(np.float32)
        vad.feed(loudness(x))
        if vad.quiet_ms >= Recorder.pause_needed(len(buf) / (RATE * 2)):
            keep = max(CHUNK, min(vad.quiet_ms, 600) // 40 * CHUNK)
            yield start / (RATE * 2), bytes(buf[:-keep])
            start += len(buf) - keep
            buf = buf[-keep:]
    source.close()
    if len(buf) > RATE // 2:
        yield start / (RATE * 2), bytes(buf)


def _record(mic: str) -> CommandSource:
    if shutil.which("parecord"):  # starts in ~50 ms; pw-record takes ~150 ms and clips the first syllable
        source = CommandSource(["parecord", "--raw", f"--rate={RATE}", "--channels=1", "--format=s16le", "--latency-msec=20",
                                "--client-name=LibreWispr"] + ([f"--device={mic}"] if mic else []))
    else:
        source = CommandSource(["pw-record", "--rate", str(RATE), "--channels", "1", "--format", "s16"] + (["--target", mic] if mic else []) + ["-"])
    source.mic = mic
    return source


def open_source(wanted: list[str] = (), override: str = ""):
    """The first of these microphones that is there, or else the system's default."""
    if override:
        return CommandSource(override if WINDOWS else shlex.split(override))  # Windows takes it as it is, and knows what the quotes in it mean
    if not LINUX or not shutil.which("parecord") and not shutil.which("pw-record"):
        return DeviceSource(list(wanted))
    source = _record(mic := microphones.likely(wanted))  # it takes ten times as long to start as looking which ones are there. So nobody waits for that
    if (there := microphones.pick(wanted)) != mic:
        source.stop()
        source.close()
        source = _record(there)
    return source


_GONE_S = 1     # a microphone that has sent sound, and then none for this long, was unplugged
_GO_ON_S = 4    # for so long, another one is looked for. A sound system that was started again needs a moment, too


class Later:
    """A source that is opened by whoever reads it first: the recorder's own thread. Some devices take a second to start,
    and the pill must not wait for that.

    With `go_on`, the end of a microphone isn't the end of what is said. Somebody pulls its plug, or the battery of a headset is empty: then the next one is opened, and `go_on` is told."""

    def __init__(self, open_: Callable, go_on: Callable[[Later], None] | None = None):
        self._open, self._source, self._go_on = open_, None, go_on
        self._lock, self._stopped, self._closed = threading.Lock(), False, False
        self._heard = False  # there was sound
        self._gone = 0.0     # since when the microphone is gone, until another one sends something

    def now(self) -> Later:
        """Open it at once, and raise what goes wrong."""
        self._begin()
        return self

    def _begin(self) -> None:
        source = self._open()
        with self._lock:
            self._source = source
            if self._stopped:
                source.stop()
            late = self._closed
        if late:  # nobody waited for it. Left open, it would keep every other microphone from being found
            source.close()
            self._source = None

    def read(self) -> bytes:
        while True:
            try:
                self._source or self._begin()
                chunk = self._source.read() if self._source else b""
            except (OSError, RuntimeError):
                chunk = b""
            if len(chunk) == CHUNK:
                self._heard = True
                if self._gone:
                    self._gone = 0.0
                    self._go_on(self)
                return chunk
            self._gone = self._gone or time.monotonic()
            if self._stopped or not self._go_on or not self._heard or time.monotonic() - self._gone > _GO_ON_S:
                return chunk
            with self._lock:
                source, self._source = self._source, None
            if source:
                source.stop()
                source.close()
            time.sleep(0.1)
            if self._stopped:
                return b""
            microphones.look_again()

    @property
    def mic(self) -> str | None:
        """Which one it is, as in the settings. None while nobody knows."""
        return getattr(self._source, "mic", None)

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            if self._source:
                self._source.stop()

    def close(self) -> None:
        with self._lock:
            source, self._closed = None if self._closed else self._source, True
        if source:
            source.close()

    @property
    def name(self) -> str:
        """What the microphone is called, where that's known by now."""
        return getattr(self._source, "name", "")


KEEP_S = 120 if LINUX else 30  # 9 of 10 dictations begin within two minutes of the last one, and 3 of 4 within half a minute. macOS and Windows show all the time that it's in use
BEFORE_S = 0.2   # people begin to talk while they press the key, and some a little earlier
_FRESH_S = 0.3   # a microphone that has sent nothing for this long has gone


class Awake:
    """A microphone that stays open for a while after a dictation, so that the next one has its first sound. Opening one takes a tenth of a second, and somebody who
    talks as they press the key loses the beginning of a word in it: "keep on" becomes "here". Meanwhile only the last second is in memory, and goes nowhere."""

    def __init__(self):
        self._lock = threading.Lock()
        self._source, self._what = None, None
        self._shares: list[_Share] = []
        self._late: deque[tuple[float, bytes]] = deque(maxlen=50)
        self._ended = 0.0  # when the last dictation was over
        self._timer: threading.Timer | None = None

    def take(self, what, open_: Callable, since: float, keep: Callable[[], bool] = lambda: True) -> _Share:
        """The sound of the microphone `what` from `since` on, and a moment before that. `what` can also be a function that finds out which one is wanted, for when one is open already.
        `keep`: whether it may stay open afterwards."""
        share = _Share(self, keep)
        with self._lock:
            if self._timer:
                self._timer.cancel()
            if self._source and self._late and time.monotonic() - self._late[-1][0] < _FRESH_S and self._what == (what() if callable(what) else what):
                begin = since if self._shares or since - self._ended < 0.8 else since - BEFORE_S  # without the sound that ended the last one
                for at, chunk in self._late:
                    if at >= begin:
                        share.put(chunk)
                self._shares.append(share)
                share.name, share.mic = getattr(self._source, "name", ""), getattr(self._source, "mic", None)
                return share
        self.close()
        source = open_()
        with self._lock:
            share.name, share.mic = getattr(source, "name", ""), getattr(source, "mic", None)
            self._source, self._what = source, share.mic if callable(what) else what
            self._shares.append(share)
        threading.Thread(target=self._pump, args=(source,), name="sotto-awake", daemon=True).start()
        return share

    @property
    def resting(self) -> bool:
        """It's open, but nobody is talking."""
        return self._source is not None and not self._shares

    def _pump(self, source) -> None:
        while True:
            chunk = source.read()
            with self._lock:
                if self._source is not source:
                    break
                for share in self._shares:
                    share.put(chunk)
                self._late.append((time.monotonic(), chunk))
                if len(chunk) < CHUNK:  # unplugged
                    self._source, self._shares = None, []
                    self._late.clear()
                    break
        source.stop()
        source.close()

    def give_back(self, share: _Share) -> None:
        with self._lock:
            if share not in self._shares:
                return
            self._shares.remove(share)
            self._ended = time.monotonic()
            if self._shares:
                return
            self._timer = threading.Timer(KEEP_S, self.close, [True])
            self._timer.daemon = True
            self._timer.start()
        if not share.keep():
            self.close(unused=True)

    def close(self, unused: bool = False) -> None:
        """unused: only if nobody is dictating."""
        with self._lock:
            if unused and self._shares:
                return
            if self._timer:
                self._timer.cancel()
            source, self._source, self._timer = self._source, None, None
            for share in self._shares:
                share.put(b"")
            self._shares = []
            self._late.clear()
        if source:
            source.stop()  # its reader sees that nobody wants it any more, and closes it


class _Share:
    """One dictation's part of what a microphone hears."""

    def __init__(self, whole: Awake, keep: Callable[[], bool]):
        self._whole, self.keep, self.name, self.mic = whole, keep, "", None
        self._q: queue.Queue[bytes] = queue.Queue()
        self.put = self._q.put
        self._over = False

    def read(self) -> bytes:
        if self._over:
            return b""
        chunk = self._q.get()
        self._over = len(chunk) < CHUNK
        return chunk

    def stop(self) -> None:
        self._whole.give_back(self)
        self.put(b"")

    def close(self) -> None:
        pass


LOOK_MS = 80   # a pause this long is worth a look: most people let go of the key a little later. A look that was too early is broken off by the next one
OVER_MS = 100  # when it has been as quiet as the room for this long, the last syllable is over
LOOK_S = 3     # and without a pause, look this often
NOTHING_DB = -85  # a microphone that is off or muted. The quietest room is louder
_GATE = 10      # so many 20 ms of digital silence are how some microphones send a pause. Fewer are a block that got lost
_ROOM = 50      # after so many without it, there is a room to be heard after all: the microphone had only just woken up
_DIPS_DB = 12   # if it goes up and down by this much. An even sound may be a long word, and says nothing about the room
_CLICK = 2     # so many 20 ms of noise are a key or a chair, and not a word


def voice(pcm: bytes, own=(), least: int = 5) -> bool:
    """Is there a voice in it, however quiet? A voice has a pitch, which key clicks, typing and breath don't have, and it has it in all its overtones. Whispering has
    just enough of that. Loudness says nothing: a click of the dictation key is louder than many people talk.
    What else has a pitch is left out. The hum of a room, a fan or a power supply is low, so only what is above it counts. `own`: the notes of the sounds that
    LibreWispr makes itself when the key goes down and up. The microphone of a laptop hears them from the speakers next to it, with a trace of everything around them.
    Set with a recording from such a laptop, on which nobody speaks, and with public recordings of single words, quiet and whispered dictations."""
    size, step = RATE // 25, RATE // 100  # 40 ms, every 10 ms
    x = np.frombuffer(pcm[:len(pcm) // 2 * 2], "<i2").astype(np.float32)
    if len(x) < size:
        return False
    window, hz = np.hanning(size), np.fft.rfftfreq(2048, 1 / RATE)
    alone = np.fft.irfft(np.abs(np.fft.rfft(window, 2048)) ** 2)[:size]
    counts = (hz >= 480) & (hz <= 4000)
    for low, high in own:
        counts &= (hz < low) | (hz > high)
    rest, all_, same = [], [], []
    for at in range(0, len(x) - size + 1, RATE * 2):  # two seconds at a time
        w = np.lib.stride_tricks.sliding_window_view(x[at:at + RATE * 2 + size - step], size)[::step]
        power = np.abs(np.fft.rfft((w - w.mean(1, keepdims=True)) * window, 2048)) ** 2
        all_.append(power[:, hz >= 200].sum(1))
        power = power * counts
        rest.append(power.sum(1))
        again = np.fft.irfft(power)[:, RATE // 400:RATE // 80] / np.maximum(rest[-1][:, None] / 1024, 1e-3)  # how alike it is to itself a moment later
        same.append((again * (alone[0] / alone[RATE // 400:RATE // 80])).max(1))
    db = lambda parts: 10 * np.log10(np.concatenate(parts) * 2 / 2048 / (window ** 2).sum() / 32768 ** 2 + 1e-12)  # noqa: E731
    rest, all_ = db(rest), db(all_)
    loud = (rest > max(-72.0, float(np.percentile(rest, 10)) + 6)) & (rest > all_ - 20)
    return int((loud & (np.concatenate(same) > 0.4)).sum()) >= least


def loudness(x: np.ndarray) -> float:
    """In dB, without the constant offset that some cheap microphones have."""
    x = x - x.mean()
    return float(20 * np.log10(np.sqrt(np.mean(x * x)) / 32768 + 1e-9))


def spectrum(x: np.ndarray) -> np.ndarray:
    """Of 30 ms, in steps of 33 Hz."""
    return np.abs(np.fft.rfft((x - x.mean()) * _NEAR)) ** 2


def voice_level(s: np.ndarray) -> float:
    """How loud these 30 ms are where voices are, from 100 Hz to 4 kHz. A fan or a desk hums below that, and swings by several dB from one moment to the next: in such a room
    the end of a sentence couldn't be told from the room, so nearly every dictation was heard twice."""
    return float(10 * np.log10(s[3:120].sum() * 2 / (_NEAR ** 2).sum() / len(_NEAR) / 32768 ** 2 + 1e-18))


def loudest(pcm: bytes) -> float:
    """The loudest 20 ms of the first minute."""
    x = np.frombuffer(pcm[:RATE * 2 * 60], dtype="<i2").astype(np.float32)
    return max((loudness(x[i:i + 320]) for i in range(0, len(x) - 319, 320)), default=-180.0)


class PauseDetector:
    """Decides, chunk by chunk, whether someone is talking, relative to the room's own noise."""

    def __init__(self):
        self.floor = None
        self.quiet_ms = 0
        self.spoke = False
        self.peak = -90.0
        self.gated = False  # the microphone sends nothing at all between the words
        self._nothing = 0
        self._sound, self._low, self._high = 0, 0.0, 0.0  # so many 20 ms of sound since then, the quietest of them, and the loudest

    def feed(self, db: float) -> None:
        self.peak = max(self.peak, db)
        if db < NOTHING_DB:  # not even a room. Some microphones begin like that, or stop for a moment, and that says nothing about how loud the room is
            self.quiet_ms += 20
            self._nothing += 1
            if self.floor is not None and self._nothing >= _GATE:  # one that is silent between the words
                self.floor, self.gated, self._sound = -75.0, True, 0
            return
        self._nothing = 0
        if self.gated:
            self._low, self._high = (min(self._low, db), max(self._high, db)) if self._sound else (db, db)
            self._sound += 1
            if self._sound >= _ROOM and self._high - self._low > _DIPS_DB:  # it isn't. Otherwise this room would count as somebody who never stops talking
                self.floor, self.gated = max(-75.0, self._low), False
        self.floor = db if self.floor is None else max(-75.0, min(db, self.floor + 0.05))
        if db > self.floor + 9 and db > -66:
            self.spoke = True
            self.quiet_ms = 0
        else:
            self.quiet_ms += 20


class Recorder:
    """Runs the capture command. `on_segment(pcm)` receives finished stretches of speech, cut at
    pauses, so long dictations are transcribed while the speaker is still talking."""

    MIN_SEGMENT_S = 12
    MAX_SEGMENT_S = 60

    def __init__(self, source, on_segment: Callable[[bytes], None], on_level: Callable[[list], None],
                 on_error: Callable[[str], None], muted: Callable[[], bool] = lambda: False, spool: Path | None = None, on_look: Callable[[bytes], None] | None = None, soon: bool | str = False):
        self._spool, self._spool_at = None, spool  # a copy on disk, in case the app doesn't live to finish. On a full disk it goes without
        self.source, self.on_segment, self.on_level, self.on_error, self.paused = source, on_segment, on_level, on_error, muted
        self.vad = PauseDetector()
        self.total = 0  # bytes captured
        self.pause = 0.0  # how long it was quiet before the piece that is being recorded, in seconds
        self._begun = 0   # so many 20 ms of it were speech
        self._buf = bytearray()
        self._thread: threading.Thread | None = None
        self._stopping = False
        self.loud = array("f")  # how loud each 20 ms were
        self.on_look = on_look  # gets the piece so far at every short pause, to be listened to in advance
        self._soon = soon
        self._past = np.zeros(160, dtype=np.float32)
        self._room: deque[float] = deque(maxlen=500)  # how loud the last ten seconds were
        self._still = 0   # so many 20 ms were as quiet as the room, up to now
        self._now = False  # look at once, whether it's quiet or not
        self._since, self._new = 0, 0  # how much had been recorded at the last look, and how many 20 ms have sounded like something since then
        self._top = -30.0  # the loudest moment of the last seconds, for the lines in the pill
        self._held: deque[bytes] | None = None  # what is heard while nobody knows whether it belongs in
        self._late: deque[bytes] = deque()      # it did, and comes in now

    @classmethod
    def pause_needed(cls, seconds: float, soon: bool | str = False) -> float:
        """How long a pause (ms) ends a segment. Fussy at first, then less so as the segment grows. `soon`: for a dictation with a model that takes long over
        long pieces (16 seconds of sound take 2 seconds on a graphics chip in a laptop, 8 take 0.7), because somebody waits for the last one. With these pauses, 9 of 10
        times no more than 11 seconds are left when the key goes up; with longer ones it was 19. From 5 seconds on, clearly more words are misheard."""
        if soon == "long":  # a quick model hears a long rest. From 6 seconds on, 5 of 2000 words more are misheard than from 8, and a third less is left at the end
            return float("inf") if seconds < 6 else 320 if seconds < 8 else 220 if seconds < 10 else 140 if seconds < 12 else 80 if seconds < 16 else 0
        if soon:
            return float("inf") if seconds < 8 else 240 if seconds < 10 else 160 if seconds < 13 else 100 if seconds < 17 else 60 if seconds < 24 else 0
        if seconds < cls.MIN_SEGMENT_S:
            return float("inf")
        return 600 if seconds < 15 else 400 if seconds < 25 else 240 if seconds < 40 else 60 if seconds < cls.MAX_SEGMENT_S else 0

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="sotto-mic", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while True:
            if self._late:
                chunk = self._late.popleft()
            else:
                chunk = self.source.read()
                if len(chunk) < CHUNK:
                    if self._late:  # let in at the last moment
                        continue
                    break
                if self.paused():
                    continue
                if (held := self._held) is not None:
                    held.append(chunk)
                    continue
                if self._late:  # let in while this one was being read
                    self._late.append(chunk)
                    chunk = self._late.popleft()
            self._buf += chunk
            self.total += CHUNK
            if self._spool_at:  # here, because a busy disk can take a second for it, and nobody should wait for the microphone
                with suppress(OSError):
                    self._spool = open(self._spool_at, "wb", buffering=0)
                self._spool_at = None
            if self._spool:
                try:
                    self._spool.write(chunk)
                except OSError:
                    self._spool.close()
                    self._spool = None
            x = np.frombuffer(chunk, dtype="<i2").astype(np.float32)
            near, self._past = np.concatenate([self._past, x]), x[-160:]
            sound = spectrum(near)
            db = voice_level(sound) if near[:80].any() and near[-80:].any() else -180.0  # the edge of digital silence isn't a quiet room
            self.loud.append(db)
            if self.total > RATE * 2 * 0.1:  # ignore the microphone's switch-on pop
                self.vad.feed(db)
                if db > NOTHING_DB:  # no room is that quiet
                    self._room.append(db)
                audible = db > self._limit()  # quieter than what counts as speech: no last word may be missed
                self._new += audible
                self._still = 0 if audible else self._still + 1
                if self._begun < 10:  # a click or a breath isn't the next word
                    self.pause = max(self.pause, self.vad.quiet_ms / 1000)
                    self._begun += self.vad.quiet_ms == 0
            self.on_level(self._bands(sound, db))
            if self.vad.quiet_ms >= self.pause_needed(len(self._buf) / (RATE * 2), self._soon):
                # Leave half the pause on each side so no word loses its edge.
                keep = max(CHUNK, min(self.vad.quiet_ms, 600) // 40 * CHUNK)
                seg, self._buf = bytes(self._buf[:-keep]), self._buf[-keep:]
                self.on_segment(seg)
                self.pause, self._begun = 0.0, 0
                self._since, self._new = self.total, 0
            elif self.on_look and self.vad.spoke and self._new > _CLICK and (self._now or self.vad.quiet_ms >= LOOK_MS or not self._soon and self.total - self._since >= LOOK_S * RATE * 2):
                # With `soon`, only in a pause, or as the key goes up: that model always hears everything from the beginning.
                self._since, self._new, self._now = self.total, 0, False
                self.on_look(bytes(self._buf))
        if self._spool:
            self._spool.close()
        if not self._stopping:
            self.on_error("The microphone stopped" if self.total else "Can't open the microphone")

    def _bands(self, sound: np.ndarray, db: float) -> list[float]:
        """How high the lines in the pill are, for low sounds to high ones. The highest says where this moment is between the room and the loudest one of the last seconds,
        so that a room is flat, a whisper can be seen and a shout still fits in."""
        room = max(-75.0, min(-50.0 if len(self._room) < 50 else 0.0, -50.0 if self.vad.floor is None else self.vad.floor))  # in the first second, what sounds like the room may be a voice
        self._top = max(db, self._top - 0.1, room + 25)
        height = min(1.0, max(0.0, (db - room - 5) / (max(self._top / 2 - 2, room + 25) - room - 5))) ** 1.15  # it goes only half the way with how loud somebody is: a whisper stays a small one
        v = np.sqrt(np.add.reduceat(sound[:_EDGES[-1]], _EDGES[:-1])) * _TILT
        return (height * (v / (v.max() + 1e-9)) ** 0.6).tolist()

    def hold(self) -> None:
        """From now on, keep what is heard aside. let_in() puts it in its place, and stop() throws it away."""
        if self._held is None:
            self._held = deque()

    def let_in(self) -> None:
        held, self._held = self._held, None
        if self._late:
            self._late.extend(held or ())
        elif held is not None:
            self._late = held  # the same one, because the other thread may be putting something into it right now

    def stop(self) -> bytes:
        """Stop and return whatever hasn't been handed to on_segment yet."""
        self._stopping = True
        self.source.stop()
        if self._thread:
            self._thread.join(3)
        spool, self._spool = self._spool, None
        if spool:  # closed already, unless that thread has failed or still waits for a microphone that has gone. Windows deletes no file that is open
            spool.close()
        self.source.close()
        return bytes(self._buf)

    @property
    def so_far(self) -> bytes:
        """The piece that is being recorded."""
        return bytes(self._buf)

    def _limit(self) -> float:
        """What is louder than this may be a word. The quietest moment of the last ten seconds was the room, and how far the next ones are from it tells how much the room itself goes
        up and down. The numbers are from public recordings with four kinds of noise: compared with a fixed limit, the end of a last word was cut off half as often, though the
        speech model understood as much as before; and in a room with a fan the text was there 70 ms sooner."""
        if self.vad.gated:
            return -70.0
        room = sorted(self._room)
        low = max(-75.0, room[0]) if room else -75.0
        return max(-70.0, low + min(10.0, max(3.0, 2 + 4 * (room[len(room) // 20] - low if room else 0))))

    def look(self) -> None:
        """The key has just gone up. Most likely this is all, so begin with it, and don't wait for the end of the last syllable: only if there was one, all of it is heard again."""
        self._now = True

    @property
    def over(self) -> bool:
        """Everything was said a while ago, so there's no last syllable to wait for."""
        return self.said_all and self._still * 20 >= OVER_MS

    def around(self, at: int) -> str:
        """How many dB above the quietest moment each 20 ms were, a second before and all after the one with this number. For the log: it tells whether people let go of the key too early."""
        floor = min(self._room, default=0.0)
        return f"{self._limit() - floor:.0f} is a word: " + " ".join(f"{db - floor:.0f}" for db in self.loud[max(0, at - 50):at]) + " | " + " ".join(f"{db - floor:.0f}" for db in self.loud[at:])

    @property
    def said_all(self) -> bool:
        """Nothing has been said since the last look or the last cut, so there's nothing new to hear. A key that clicks doesn't count."""
        return self._new <= _CLICK and self._still >= 2 and self.vad.quiet_ms >= LOOK_MS

    @property
    def seconds(self) -> float:
        return self.total / (RATE * 2)

    @property
    def muted(self) -> bool:
        return self.total > RATE and self.vad.peak <= NOTHING_DB
