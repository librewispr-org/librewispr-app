"""Speaks made-up dictations with a computer voice, and has LibreWispr hear and tidy them: try_text.py speak|hear|clean SET PART PARTS [VERSION]. One line of JSON for each, so what is there counts even if the time runs out."""
import hashlib, json, os, sys, tarfile, tempfile, time, urllib.request, wave
from pathlib import Path

do, name, part, parts = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
rows = [r for i, r in enumerate(json.loads(Path(f"sets/{name}.json").read_text(encoding="utf-8"))) if i % parts == part]
Path("out").mkdir(exist_ok=True)
Path("sound").mkdir(exist_ok=True)


def put(kind: str, lines) -> None:
    with open(f"out/{kind}-{name}-{part}.jsonl", "w", encoding="utf-8") as f:
        for line in lines:
            print(json.dumps(line, ensure_ascii=False), file=f, flush=True)
            print(json.dumps(line, ensure_ascii=False), flush=True)


def got(kind: str) -> dict:
    return {r["id"]: r for line in Path(f"out/{kind}-{name}-{part}.jsonl").read_text(encoding="utf-8").splitlines() for r in [json.loads(line)]}


if do == "speak":  # Kokoro, Apache-2.0: eleven American and British voices
    import numpy as np
    import sherpa_onnx as so
    url, sha = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/kokoro-en-v0_19.tar.bz2", "912804855a04745fa77a30be545b3f9a5d15c4d66db00b88cbcd4921df605ac7"
    file, home = Path("voice/kokoro.tar.bz2"), Path("voice/kokoro-en-v0_19")
    file.parent.mkdir(exist_ok=True)
    if not home.exists():
        urllib.request.urlretrieve(url, file)
        with open(file, "rb") as f:
            assert hashlib.file_digest(f, "sha256").hexdigest() == sha, "another file"
        with tarfile.open(file) as t:
            t.extractall("voice", filter="data")
        file.unlink()
    k = so.OfflineTtsKokoroModelConfig(model=str(home / "model.onnx"), voices=str(home / "voices.bin"), tokens=str(home / "tokens.txt"), data_dir=str(home / "espeak-ng-data"))
    tts = so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(kokoro=k, num_threads=os.cpu_count())))
    for r in rows:
        n = int(hashlib.sha256(r["said"].encode()).hexdigest(), 16)  # always the same voice and pace for the same words
        a = tts.generate(r["said"], sid=n % 11, speed=(0.95, 1.05, 1.15, 1.25)[n // 11 % 4])
        with wave.open(f"sound/{r['id']}.wav", "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(a.sample_rate)
            w.writeframes((np.clip(np.array(a.samples), -1, 1) * 32767).astype("<i2").tobytes())
    raise SystemExit

from sotto import client as clients  # noqa: E402
from sotto import audio, localstt, locallm, text  # noqa: E402
from sotto.config import DEFAULTS, Config  # noqa: E402
from sotto.engine import stop_left_out  # noqa: E402
from sotto.learn import Personal  # noqa: E402

SPEECH, TIDY = "cohere-2b", "text-edit-2b"
clients.FIRST_TOKEN_S = 180  # this computer has no graphics chip. What is typed counts here, not how long it takes
for m, by in ((SPEECH, localstt), (TIDY, locallm)):  # the app's own way, with its addresses and checksums
    if not by.installed(m):
        by.download(m, lambda share, what: None)
c = Config(Path(tempfile.mkdtemp()) / "config.json")
c.data |= {"stt_source": "builtin", "stt_local": SPEECH, "llm_source": "builtin", "llm_local": TIDY, "cleanup": True, "language": "en"}
me = clients.Client(c)

if do == "hear":
    def heard():
        me.local.load(SPEECH)
        for r in rows:
            s, pcm = audio.FileSource(f"sound/{r['id']}.wav"), b""
            while more := s.read():
                pcm += more
            t = time.monotonic()
            yield {"id": r["id"], "heard": me.transcribe(bytes(9600) + pcm + bytes(9600)), "sound": round(len(pcm) / 32000, 1), "s": round(time.monotonic() - t, 2)}
    put("heard", heard())
else:
    def cleaned():
        me.local_llm.ensure(TIDY)
        me.wake()
        heard = got("heard") if Path(f"out/heard-{name}-{part}.jsonl").exists() else {}
        for r in rows:
            for source, raw in (("said", r["said"]), *((("heard", heard[r["id"]]["heard"]),) if r["id"] in heard else ())):
                t, done, by = time.monotonic(), [], []
                groups = text.in_groups(raw)  # as the engine does it
                for i, g in enumerate(groups):
                    typed, model = me.clean(g, r["where"], DEFAULTS["styles"][r["where"]], Personal([], {}), " ".join(done))
                    done.append(typed + "." * (i < len(groups) - 1 and stop_left_out(g, typed)))
                    by.append(model)
                yield {"id": r["id"], "from": source, "typed": text.join(done, kind=r["where"]), "model": all(by), "s": round(time.monotonic() - t, 2)}
        me.local_llm.stop()
    put(sys.argv[5], cleaned())
os._exit(0)  # the engines of the models are let go with it
