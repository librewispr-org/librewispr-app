"""Does the speech model know by itself which language it hears, also when somebody says only a few words? Cuts recordings into short pieces, and hears each with the right language,
with none, and with a wrong one. Then the right one is what the others are compared with.

python evals/languages.py FOLDER [MODEL]   FOLDER has recordings whose names begin with their language, such as de_de-12.wav: the 28 that come with sherpa-onnx's Cohere models,
in test_wavs. MODEL is cohere-2b, cohere-nano or cohere, if it isn't the one that is recommended for this computer."""
import re
import sys
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sotto import localstt  # noqa: E402
from sotto.audio import RATE  # noqa: E402


def words(t: str) -> list[str]:
    return re.findall(r"\w" if re.search(r"[\u0e00-\u9fff\uac00-\ud7af]", t) else r"\w+", t.lower())


def apart(a: str, b: str) -> bool:
    """Is more than half of it different?"""
    x, y = words(a), words(b)
    row = list(range(len(y) + 1))
    for i, u in enumerate(x, 1):
        last, row[0] = row[0], i
        for j, v in enumerate(y, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (u != v))
    return row[-1] > len(x) / 2


def sound(path: Path) -> np.ndarray:
    with wave.open(str(path)) as f:
        x, rate = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype(np.float32), f.getframerate()
    x = np.interp(np.arange(0, len(x), rate / RATE), np.arange(len(x)), x)
    tenth = RATE // 10
    loud = np.sqrt((x[:len(x) // tenth * tenth].reshape(-1, tenth) ** 2).mean(1))
    return x[int(np.argmax(loud > loud.max() / 4)) * tenth:]


ears, name = localstt.Recognizer(), sys.argv[2] if len(sys.argv) > 2 else localstt.recommended(localstt.MORE)
quiet, begun, all_ = np.zeros(RATE // 5), time.monotonic(), {}
for path in sorted(Path(sys.argv[1]).glob("*.wav")):
    language = {"cmn": "zh"}.get(path.name.split("_")[0], path.name.split("_")[0])
    x = sound(path)
    for seconds in (1.2, 2, 4):
        for k in range(2 if seconds < 4 else 1):
            piece = x[int(k * 2.6 * RATE):][:int(seconds * RATE)]
            if len(piece) < seconds * RATE * 0.95:
                continue
            pcm = np.concatenate([quiet, piece, quiet]).astype("<i2").tobytes()
            right, alone = ears.transcribe(name, pcm, language), ears.transcribe(name, pcm)
            wrong = ears.transcribe(name, pcm, "de" if language == "en" else "en") if k == 0 else None
            all_.setdefault(seconds, []).append((right, alone, wrong))
            if "-v" in sys.argv and words(right) != words(alone):
                print(f"  {seconds} s {language}: {right!r} without being told: {alone!r}")
for seconds, rows in all_.items():
    told = [(r, w) for r, _, w in rows if w is not None]
    print(f"{seconds} s: {len(rows)} pieces, {sum(words(r) == words(a) for r, a, _ in rows)} the same without being told, {sum(apart(r, a) for r, a, _ in rows)} mostly different. "
          f"With a wrong language {sum(apart(r, w) for r, w in told)} of {len(told)}")
print(f"{localstt.MODELS[name]['label']}, {time.monotonic() - begun:.0f} s")
ears.close()
