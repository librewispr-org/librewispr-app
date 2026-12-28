"""What this computer is playing, as sound to write down: the captured app alone where that can be told apart, otherwise everything.

Every system provides the same names:

  available()               can what the computer plays be recorded here?
  package()                 if not: what somebody has to install for that, or "" where nothing is missing
  Playing(pid, name, window)   the sound of that app, or without one, of everything. start(lane), stop(), and `alone`: is it only that app right now?
                            Until the app itself has been heard, everything is recorded: a call whose sound comes from an unexpected
                            place must not end as an empty page.
  mic_in_use()              is another app using a microphone? That is how a call is told from a window that is only open. None: this system can't say, or not for whom
  permission() / ask_permission()   what the user still has to allow, if anything
"""
from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable

import numpy as np

RATE, CHUNK = 16000, 640  # as in audio.py: 20 ms of 16-bit mono
_FADES = 1.5  # dB in 20 ms: how fast a sound dies away in a room
_READY, _MOST = CHUNK * 5, RATE * 2  # start after 100 ms, so that small delays don't tear holes; never lag more than a second

if sys.platform == "darwin":
    from .macos import Playing, ask_permission, available, mic_in_use, package, permission
elif sys.platform == "win32":
    from .windows import Playing, ask_permission, available, mic_in_use, package, permission
else:
    from .linux import Playing, ask_permission, available, mic_in_use, package, permission

__all__ = ["Mixed", "Playing", "WithMicrophone", "ask_permission", "available", "mic_in_use", "own", "package", "permission", "spoken"]


class Lane:
    """Sound that arrives in its own time, waiting to be mixed."""

    def __init__(self):
        self._data, self._lock, self._flowing = bytearray(), threading.Lock(), False
        self.over = False  # nothing more will come

    def put(self, pcm: bytes) -> None:
        with self._lock:
            self._data += pcm
            if len(self._data) > _MOST:
                del self._data[:len(self._data) - _READY]

    def take(self) -> bytes | None:
        with self._lock:
            self._flowing = len(self._data) >= (CHUNK if self._flowing or self.over else _READY)
            if not self._flowing:
                return None
            out = bytes(self._data[:CHUNK])
            del self._data[:CHUNK]
            return out


class Mixed:
    """What the computer plays and the microphone as one source for a Recorder. Either can be switched while it runs.

    It keeps time by itself: a paused video and a muted call send nothing at all, and the times in the transcript have to stay right."""

    def __init__(self, on_trouble: Callable[[str], None] = lambda why: None, aside: Callable[[], bool] = lambda: False):
        self.on_trouble = on_trouble  # the microphone stopped by itself; the rest goes on
        self.aside = aside            # is what the microphone hears right now meant for somebody else? Then there's silence instead
        self.playing = self.mic = None
        self._lanes: dict[str, list[Lane]] = {"playing": [], "mic": []}
        self._lock, self._stopped, self._next = threading.Lock(), threading.Event(), 0.0

    def _lane(self, of: str) -> Lane:
        lane = Lane()
        with self._lock:
            self._lanes[of].append(lane)
        return lane

    def hear_computer(self, playing) -> None:
        """Take this instead of what was heard so far. None: nothing."""
        old, self.playing = self.playing, playing
        if old:
            old.stop()
        with self._lock:
            self._lanes["playing"] = []
        if playing:
            playing.start(lambda: self._lane("playing"))

    def hear_mic(self, source) -> None:
        old, self.mic = self.mic, source
        if old:
            old.stop()
        with self._lock:
            self._lanes["mic"] = []
        if source:
            threading.Thread(target=self._pump, args=(source, self._lane("mic")), name="sotto-voice", daemon=True).start()

    def _pump(self, source, lane: Lane) -> None:
        heard = False
        while chunk := source.read():
            lane.put(bytes(len(chunk)) if self.aside() else chunk)
            heard = True
        source.close()
        if source is self.mic and not self._stopped.is_set():
            self.mic = None
            self.on_trouble("The microphone stopped" if heard else "Can't open the microphone")

    def read(self) -> bytes:
        now = time.monotonic()
        if now - self._next > 2:  # the first time, or the computer slept
            self._next = now
        self._next += CHUNK / 2 / RATE
        if self._stopped.wait(max(0.0, self._next - now)):
            return b""
        heard = []
        with self._lock:
            for lanes in self._lanes.values():
                for lane in list(lanes):
                    if chunk := lane.take():
                        heard.append(np.frombuffer(chunk, "<i2"))
                    elif lane.over:
                        lanes.remove(lane)
        if not heard:
            return bytes(CHUNK)
        return heard[0].tobytes() if len(heard) == 1 else np.clip(np.sum(heard, axis=0, dtype=np.int32), -32768, 32767).astype("<i2").tobytes()

    def stop(self) -> None:
        self._stopped.set()
        for source in (self.playing, self.mic):
            if source:
                source.stop()

    def close(self) -> None:
        pass


class WithMicrophone(Mixed):
    """A long recording that also hears what the computer plays. Without its microphone, it ends."""

    def __init__(self, mic):
        super().__init__(lambda why: self._stopped.set())
        self.hear_mic(mic)
        self.hear_computer(Playing())


def spoken(pcm: bytes) -> bool:
    """Is there more in it than silence or a quiet room? Speech models make up words when there's nothing to hear."""
    x = np.frombuffer(pcm[:len(pcm) // CHUNK * CHUNK], "<i2").astype(np.float32).reshape(-1, CHUNK // 2)
    if not len(x):
        return False
    db = 20 * np.log10(np.sqrt((x * x).mean(1)) / 32768 + 1e-9)
    return bool((db > max(-60.0, float(np.percentile(db, 10)) + 9)).sum() >= 8 or np.percentile(db, 10) > -35)


def own(mic: np.ndarray, call: np.ndarray, before: tuple | None = None) -> tuple[np.ndarray | None, tuple | None]:
    """Without headphones, the microphone hears the call as well. In which moments does somebody talk into it, and in which is it only the call from the speakers? Both as loudness for each 20 ms.
    Returns True for the first kind, or None if there is no echo at all. And how the call arrives in the microphone: (how late, how much quieter, how much louder it gets at times). That is
    `before` for the next piece.

    An echo rises and falls with the call, up to half a second later, and is quieter than it by always about the same. Whoever talks is clearly louder than that, most of all while the others
    are silent. The numbers are from recordings that people made with their own computers and speakers (Microsoft's AEC Challenge), where the call came back within 260 ms, and anything from
    43 dB quieter to 11 dB louder. They were set with half of these computers and checked with the other half."""
    if len(mic) < 50:
        return None, before
    n, top, low = len(mic), max(call.max(initial=-120) - 25, -60), max(np.percentile(mic, 5), -75)
    mic, fading = np.maximum(mic, -75), np.arange(n) * _FADES
    held = np.maximum.accumulate(np.maximum(call, -120) + fading) - fading  # the room holds a sound for a moment
    held = np.maximum.reduce([held, np.append(held[1:], -120), np.append(held[2:], (-120, -120))])

    def later(x: np.ndarray, k: int) -> np.ndarray:
        return np.concatenate([np.full(max(0, k), -120.0), x[max(0, -k):n - max(0, k)], np.full(max(0, -k), -120.0)])

    def measure(k: int) -> tuple | None:
        """What the microphone hears while the others talk, if that comes so late: how much quieter than they are, how much louder than that at times, and how much louder than the room. The
        second is worked out from how much quieter it gets, because somebody who talks only adds to it."""
        talks = later(call, k) > top
        if talks.sum() < 50:
            return None
        least, usual = np.percentile((mic - later(held, k))[talks], [10, 50])
        return usual, max(5.0, 1.4 * (usual - least)), np.median(mic[talks]) - low
    best, found = 0.0, None
    for k in range(-10, min(31, n)):
        if not (now := measure(k)) or now[2] < 4:
            continue
        there = later(held, k)
        echo = (there > top - 15) & (mic <= there + now[0] + min(15, now[1]))
        a, b = mic[echo], np.maximum(there[echo], -75)
        if len(a) > 50 and a.std() > 0.5 and b.std() > 0.5 and (alike := float(np.corrcoef(a, b)[0, 1])) > best:
            best, found = alike, (k, *now[:2])
    if not found or best < 0.45 + 0.03 * max(0, found[2] - 14):  # the second is somebody with headphones who talks all the time: they pause while the others go on
        now, found = before and measure(before[0]), None
        if before and (not now or now[2] > 2):  # the others say little in this piece, but it was like that before. Until they talk and the microphone hears nothing: then there are headphones now
            found = (before[0], *now[:2]) if now else before
    if not found:
        return None, None
    limit = np.maximum(later(held, found[0]) + found[1] + min(15, found[2]), low + 8)
    louder = mic > limit
    sure = np.flatnonzero(louder & (np.convolve(louder, np.ones(15), "same") >= 8))
    mine = np.zeros(n, bool)
    for words in np.split(sure, np.flatnonzero(np.diff(sure) > 50) + 1):
        if (mic - limit)[words].sum() > 60:  # a "yes" has five times as much, and a crackle of the speakers has less
            for i in words:
                mine[max(0, i - 12):i + 15] = True  # with the soft beginnings and ends
    return mine, found
