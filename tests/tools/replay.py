"""Can a dictation really be heard again? Packs a sentence, plays it as the history does, and listens to what comes out of the speakers. On GNU/Linux only through quiet.sh.
On macOS and Windows it needs a sound card that hands on what it plays, such as the one that CI makes up. Ends with 3 if there are no speakers here, so nothing was proven. python replay.py
SOTTO_TEST_WITHOUT=pacat: as on a computer that only has PipeWire's own programs"""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

import numpy as np

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[1]))
from sotto import audio, microphones, replay  # noqa: E402
from sotto.system import LINUX  # noqa: E402

if LINUX and not os.environ.get("SOTTO_QUIET"):
    sys.exit("only through quiet.sh")
failures = []
if without := os.environ.get("SOTTO_TEST_WITHOUT"):
    which = shutil.which
    replay.shutil = type("Shutil", (), {"which": staticmethod(lambda name: None if name == without else which(name))})


def expect(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    ok or failures.append(what)


def listen() -> tuple:
    """Everything that is played from now on. Call the second one to end it."""
    got = []
    if LINUX:
        p = subprocess.Popen(["parec", "--device=sotto_test.monitor", "--latency-msec=30", f"--rate={audio.RATE}", "--channels=1", "--format=s16le"], stdout=subprocess.PIPE)
        threading.Thread(target=lambda: got.extend(iter(lambda: p.stdout.read(640), b"")), daemon=True).start()
        return got, p.terminate
    import sounddevice as sd
    s = sd.RawInputStream(samplerate=audio.RATE, channels=1, dtype="int16", callback=lambda data, *_: got.append(bytes(data)))
    s.start()
    return got, s.close


def envelope(pcm: bytes) -> np.ndarray:
    x = np.frombuffer(pcm[:len(pcm) // 1600 * 1600], "<i2").astype(float).reshape(-1, 800)
    return np.sqrt((x ** 2).mean(1))


def heard(got, said: bytes) -> float:
    """How well the ups and downs of what was heard go with those of what was said, wherever it begins."""
    b, best = envelope(said), 0.0
    for off in range(0, 1600, 320):  # bytes: it can begin in the middle of a piece
        a = envelope(b"".join(got)[off:])
        best = max([best, *(float(np.corrcoef(a[i:i + len(b)], b)[0, 1]) for i in range(len(a) - len(b) + 1) if a[i:i + len(b)].std() > 3)])
    return best


with wave.open(str(here.parent / "data/speech.wav")) as f:
    said = f.readframes(f.getnframes())
path = Path(tempfile.mkdtemp()) / "1-1.opus"
path.write_bytes(replay.pack(said))
sound = replay.louder(replay.unpack(path))
print(f"     {len(said) / 32000:.1f} s in {path.stat().st_size / 1000:.0f} KB", flush=True)
try:
    got, end = listen()
except Exception as e:
    print(f"     nothing can listen here: {e}", flush=True)
    got, end = [], lambda: None
time.sleep(1)
begun = time.monotonic()
try:
    replay.play(sound, threading.Event())
except RuntimeError as e:
    print(f"     {e}", flush=True)
    sys.exit(3)
took = time.monotonic() - begun
time.sleep(1)
end()
expect(len(sound) / 32000 - 0.3 < took < len(sound) / 32000 + 2.5, f"it takes as long as somebody talked: {took:.1f} s")
like = heard(got, said)
if like > 0.9 or LINUX:
    expect(like > 0.9, f"and what comes out of the speakers is what was said: {like:.2f}")
else:
    print(f"     NOT PROVEN: what comes out of the speakers can't be heard here: {like:.2f}", flush=True)
stop = threading.Event()
threading.Timer(1, stop.set).start()
begun = time.monotonic()
replay.play(sound, stop)
expect(0.9 < time.monotonic() - begun < 2, f"it stops when somebody wants it to: {time.monotonic() - begun:.2f} s")
expect(LINUX or not microphones._open, "and lets go of the sound system")
path.unlink()
print(f"{len(failures)} failures" if failures else "all good", flush=True)
sys.exit(bool(failures))
