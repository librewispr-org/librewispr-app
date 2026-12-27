"""Several microphones on a real sound system (GNU/Linux, only through quiet.sh, with PipeWire or PulseAudio): the first one that is wanted and there is used, one that is pulled
out in the middle of a dictation costs no more than a moment, and one that is plugged in again is used the next time. python mic_order.py"""
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from sotto import audio, microphones  # noqa: E402

if not os.environ.get("SOTTO_QUIET"):
    sys.exit("only through quiet.sh")
failures, players = [], []


def expect(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    ok or failures.append(what)


def pactl(*args):
    return subprocess.run(["pactl", *args], capture_output=True, text=True, check=True).stdout.strip()


def plug(name, title):
    return pactl("load-module", "module-remap-source", f"master=for_{name}.monitor", f"source_name={name}", f"source_properties=device.description={title}")


def tone(name, hz):
    """Each microphone hears a tone of its own, so that the sound says where it came from."""
    pactl("load-module", "module-null-sink", f"sink_name=for_{name}")
    p = subprocess.Popen(["paplay", "--raw", "--rate=16000", "--channels=1", "--format=s16le", f"--device=for_{name}"], stdin=subprocess.PIPE)
    p.stdin.write((np.sin(np.arange(16000 * 40) * 2 * np.pi * hz / 16000) * 8000).astype("<i2").tobytes()[:60_000])
    import threading
    threading.Thread(target=lambda: p.stdin.write((np.sin(np.arange(30_000, 16000 * 60) * 2 * np.pi * hz / 16000) * 8000).astype("<i2").tobytes()), daemon=True).start()
    players.append(p)


HZ = {"headset": 500, "webcam": 1000}


def who(pcm):
    """Which microphone each tenth of a second is from."""
    x, out = np.frombuffer(pcm, "<i2").astype(float), []
    for i in range(0, len(x) - 1600, 1600):
        s = np.abs(np.fft.rfft(x[i:i + 1600] * np.hanning(1600)))
        out.append(next((n for n, hz in HZ.items() if s[hz // 10] > 0.5 * s.max() > 1000), "-"))
    return out


def dictate(awake, wanted, seconds, meanwhile=lambda: None):
    heard, told, since = bytearray(), [], time.monotonic()
    source = audio.Later(lambda: awake.take(lambda: microphones.pick(wanted), lambda: audio.open_source(wanted), since), lambda s: told.append(microphones.called(s.mic)))
    r = audio.Recorder(source, heard.extend, lambda bands: None, lambda why: told.append(why))
    r.start()
    while not r.total and time.monotonic() - since < 3:
        time.sleep(0.001)
    first = time.monotonic() - since
    time.sleep(seconds / 2)
    meanwhile()
    time.sleep(seconds / 2)
    heard += r.stop()
    return who(heard), told, first * 1000


for name, hz in HZ.items():
    tone(name, hz)
modules = {"headset": plug("headset", "Headset"), "webcam": plug("webcam", "Webcam")}
time.sleep(1)
awake, wanted = audio.Awake(), ["headset", "webcam"]
heard, _, first = dictate(awake, wanted, 1.5)
expect(set(heard[1:]) == {"headset"}, f"the first one is used, with sound after {first:.0f} ms: {heard}")
heard, _, first = dictate(awake, wanted, 1)
expect(set(heard[1:]) == {"headset"} and first < 60, f"the next time it's still open: {first:.0f} ms")

heard, told, _ = dictate(awake, wanted, 4, lambda: pactl("unload-module", modules["headset"]))
print("     ", " ".join(h[0] for h in heard), told)
quiet = max((len(run) for run in "".join("-" if h == "-" else "x" for h in heard).split("x")), default=0)
rest = [h for h in heard if h != "-"]
expect("headset" in rest and "The microphone stopped" not in told, "the dictation goes on when its microphone goes away")
expect(told in ([], ["Webcam"]), "and says who listens now, unless the sound system has taken care of it by itself")
print(f"      about {quiet / 10:.1f} s without sound in between, or with what the system chose", flush=True)

heard, _, _ = dictate(awake, wanted, 1)
expect(set(heard[2:]) == {"webcam"}, f"the next dictation uses the second one: {heard}")
plug("headset", "Headset")
time.sleep(0.5)
heard, _, _ = dictate(awake, wanted, 1)
expect(set(heard[2:]) == {"headset"}, f"and as soon as the first one is back, that one again: {heard}")
heard, told, _ = dictate(awake, wanted, 6, lambda: awake._source._proc.kill())  # a slow computer needs a second to open one
expect(set(heard) - {"-"} == {"headset"} and heard.count("-") <= 3 and told == ["Headset"], f"what records may even crash: {told} {heard}")
awake.close()
# Muted with a key of the laptop, and the button that takes it back.
for name in ("headset", ""):
    source = name or pactl("get-default-source")
    pactl("set-source-mute", source, "1")
    expect(microphones.off(name), f"{source} is muted, and that's noticed")
    microphones.switch_on(name)
    expect(not microphones.off(name) and pactl("get-source-mute", source).endswith("no"), "and the button switches it on again")
    pactl("set-source-volume", source, "0")
    expect(microphones.off(name), "turned down to nothing is the same")
    microphones.switch_on(name)
    expect(not microphones.off(name), "and the button turns it up")
expect(not microphones.none_there() and not microphones.shut_in("headset"), "there are microphones, and none of them is under a lid")
for p in players:
    p.kill()
print("ALL GOOD" if not failures else f"{len(failures)} FAILED")
os._exit(bool(failures))
