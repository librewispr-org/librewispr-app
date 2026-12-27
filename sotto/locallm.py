"""Clean-up on this computer: a small model trained for dictation, run by llama.cpp's own server.

Both are downloaded when the user asks for them, checked against the checksums below, and kept next to the speech
models. The server listens on this computer only, behind a random key, and ends after a while without use."""
from __future__ import annotations

import math
import os
import platform
import secrets
import shutil
import socket
import subprocess
import tarfile
import threading
import time
import zipfile
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from functools import cache
from pathlib import Path

import httpx

from . import children, computer
from .debug import error, log
from .localstt import DownloadError, _fetch, _patiently, _put, _Stopped, root
from .system import LINUX, MAC, WINDOWS, free_gb, memory_gb

_HF = "https://huggingface.co/OpenWhispr/"
MODELS = {
    "text-edit-2b": {
        "label": "Text Edit 2B", "detail": "The best balance of quality and speed.", "mb": 1274,
        "url": _HF + "openwhispr-text-edit-2b-GGUF/resolve/c4bd05d030210d4da0389a15e17e991e0d932c1b/openwhispr-text-edit-2b-v1-Q4_K_M.gguf",
        "sha256": "2e5df29a27a68d005b2fc32cc65c879f36b0f3cedf1d38f2e82bc838b6723f98"},
    "text-edit-0.8b": {
        "label": "Text Edit 0.8B", "detail": "Smaller and faster, for computers with 8 GB of memory or less.", "mb": 529,
        "url": _HF + "openwhispr-text-edit-0.8b-GGUF/resolve/10d3c105d746f24f3ea7e18b151fef77ef62a39b/openwhispr-text-edit-0.8b-v1-Q4_K_M.gguf",
        "sha256": "ff8c0e370a6be9cc4e0cc7937fe2cc14a3257a657d73e72c688e6de5248733a2"},
}
# General models that follow instructions and can look at pictures. Too slow for dictation, right for writing up a recording. The best one last.
NOTES, LARGE = "qwen3.5-4b", "qwen3.5-9b"
_QWEN = "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/e87f176479d0855a907a41277aca2f8ee7a09523/"
_QWEN9 = "https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/resolve/3885219b6810b007914f3a7950a8d1b469d598a5/"
NOTES_MODELS = {
    NOTES: {
        "label": "Qwen 3.5 4B", "what": "Smaller", "detail": "Writes notes, rewrites and edits texts, and reads slides. Needs 8 GB of memory, better 16.", "mb": 3413,
        "url": _QWEN + "Qwen3.5-4B-Q4_K_M.gguf", "sha256": "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4",
        "eyes": (_QWEN + "mmproj-F16.gguf", "Qwen3.5-4B-mmproj-F16.gguf", "cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864")},
    LARGE: {
        "label": "Qwen 3.5 9B", "what": "Better notes", "detail": "Its notes leave out less, and more often say who does what. Needs 16 GB of memory, better 24.", "mb": 6599,
        "url": _QWEN9 + "Qwen3.5-9B-Q4_K_M.gguf", "sha256": "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8",
        "eyes": (_QWEN9 + "mmproj-F16.gguf", "Qwen3.5-9B-mmproj-F16.gguf", "f70dc3509053962b0d0d3ee8a7eacebf5d60aa560cad78254ae8698516ae029f")},
}
# The full-size Cohere Transcribe. It listens instead of reading, but runs on the same engine. localstt.py offers it.
SPEECH, QUICK = "cohere-2b", "cohere-nano"
_COHERE = "https://huggingface.co/ggml-org/cohere-transcribe-2.0-GGUF/resolve/b26fe47af11efd31155c56ae45299a56840fcfb8/"
_NANO = "https://huggingface.co/ggml-org/cohere-transcribe-2.0-nano-GGUF/resolve/b136349f147af4160b079e667e00601eda37a4a8/"
_SPEECH = {QUICK: {
    "mb": 473, "since": 13683, "url": _NANO + "cohere-transcribe-2.0-nano-Q8_0.gguf", "sha256": "f74c2d3aad7fd4d21a35d4f073c52f773174f23f08e45714310defbc5ca711b7",
    "eyes": (_NANO + "mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf", "mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf", "8d63b09ac86cea21f190e35a3e7dabd0a1357499590fa9c7984c6e72c51ef90c")}, SPEECH: {
    "mb": 2266, "since": 13683, "url": _COHERE + "cohere-transcribe-2.0-Q8_0.gguf", "sha256": "5f116bff673ecc27741874ee67d1a21e81afac19ea6bdf0444a49d91dbf1077b",
    "eyes": (_COHERE + "mmproj-cohere-transcribe-2.0-Q8_0.gguf", "mmproj-cohere-transcribe-2.0-Q8_0.gguf", "0e454afa0be67a1bd0b9bd9ee04ddd3edaec613a0ba709d0ef9b067000b94a7a")}}
_ALL = {**MODELS, **NOTES_MODELS, **_SPEECH}
_RUNTIMES = {  # build, file, checksum, MB. Each can use the graphics chip and falls back to the processor. There are no newer builds for Intel Macs
    "linux-x86_64": (13683, "ubuntu-vulkan-x64.tar.gz", "73d78f3a5e5808b915a7e66f33e19a928196e54f0a74067049f5a9d4e27aaacc", 30),
    "mac-arm64": (13683, "macos-arm64.tar.gz", "6883f442716abeedd0aedb4cf896a27d2ac20d01a5c0b2acd3bfa02104e240c7", 18),
    "mac-x86_64": (12110, "macos-x64.tar.gz", "c8094268b6bf62f4998f0e45656fd9f5e2d4afb6b1cd0044d761db64be1dd47d", 12),
    "windows-x86_64": (13683, "win-vulkan-x64.zip", "1ead5466700663b7229ec90b5634e68352a88eb206726462352778610ce95f3a", 31),
}
_EARLIER = (12110,)  # still good for the models that came with them, so that nobody has to download again
ROOMY = memory_gb() >= 15.5  # enough to keep the models of a dictation at hand
ON_PROCESSOR: set[str] = set()  # models that run better without the graphics chip of this computer. best.py has measured it
IDLE_S = 12 * 3600 if ROOMY else 1800  # how long they stay without being used. Loading a large one again takes ten seconds, and somebody would be waiting for it
LOAD_S = 300   # a large model may take this long to load while the computer is busy
SILENT_S = 60  # as long as the engine says at least this often that it's still at it
AGAIN_S = 300  # after the graphics chip had no room, or its driver wasn't back yet: when to try it again
BLOCKED = (225, 226, 1260, 4551)  # what Windows says when a virus scanner, a rule of the company or Smart App Control keeps a program from running
TRIES = 3      # a driver that crashes each time isn't tried more often than this
ANSWERS_S = 15  # one word takes no longer than this, however busy the computer is


def _runtime() -> tuple[int, str, str, int] | None:
    machine = {"amd64": "x86_64", "aarch64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())
    return _RUNTIMES.get(f"{'mac' if MAC else 'windows' if WINDOWS else 'linux'}-{machine}")


def available(name: str = "") -> bool:
    """Can this computer run the engine, and the model `name` with it?"""
    r = _runtime()
    return r is not None and r[0] >= _ALL.get(name, {}).get("since", 0)


def _engine(since: int = 0) -> Path | None:
    """The newest engine there is, of build `since` or later."""
    name, r = "llama-server.exe" if WINDOWS else "llama-server", _runtime()
    builds = [b for b in ((r[0] if r else 0), *_EARLIER) if b >= since]
    return next((f for b in builds for f in (root() / f"llama-b{b}").glob(f"**/{name}")), None)


def _file(name: str) -> Path:
    return root() / _ALL[name]["url"].rsplit("/", 1)[1]


def _eyes(name: str) -> Path | None:
    """The second file of a model that can see."""
    return root() / _ALL[name]["eyes"][1] if "eyes" in _ALL[name] else None


def installed(name: str) -> bool:
    return name in _ALL and _file(name).exists() and (not _eyes(name) or _eyes(name).exists()) and _engine(_ALL[name].get("since", 0)) is not None


def robbed() -> str:
    """A model that is here although the engine that runs it is gone, "" if there is none. Virus scanners do that."""
    return "" if _engine() else next((m for m in _ALL if _file(m).exists()), "")


def recommended(times: dict[str, int] | None = None) -> str:
    """By memory, and by what does the work. Once it has been measured here, by the time it takes: on hard dictations the small one does as well."""
    large, small = MODELS
    chip, took = computer.graphics(), (times or {}).get(large, 0)
    if memory_gb() <= 9 or not (chip and chip.good) and (os.cpu_count() or 0) < 8:
        return small
    return small if took > computer.SLOW_MS and guess(small, times) < took * computer.CLEARLY else large


def guess(name: str, times: dict[str, int]) -> float:
    """How long a clean-up model would take here, going by the other one."""
    other = next(m for m in MODELS if m != name)
    return times.get(name) or computer.usual(name) * times.get(other, 0) / computer.usual(other)


def for_notes(chosen: str = "") -> str:
    """The notes model on this computer: the chosen one, or the best that was downloaded, or ""."""
    return next((m for m in (chosen, *reversed(NOTES_MODELS)) if m in NOTES_MODELS and installed(m)), "")


@cache
def _fits_beside() -> bool:
    """Is there room for the large notes model next to those that hear and tidy up, in the memory that is really free? Other programs have the rest.
    Worked out once for as long as LibreWispr runs: what is free changes by the minute, and one page would recommend this model and the next one that."""
    need = (NOTES_MODELS[LARGE]["mb"] + _SPEECH[SPEECH]["mb"] + MODELS["text-edit-2b"]["mb"]) * 1.2 / 1000
    return memory_gb() > 23 and free_gb() > need


def recommended_for_notes(coming: Iterable[str] = ()) -> str:
    """The one to offer, on every page that does. coming: what somebody has already asked for, which settles it."""
    return next((m for m in coming if m in NOTES_MODELS), LARGE if _fits_beside() else NOTES)


def recommended_for_rewriting() -> str:
    """The smallest one that is good enough. Smaller ones mixed up who asks whom: evals/editing.py."""
    return NOTES


def remove(name: str) -> None:
    for f in filter(None, (_file(name), _eyes(name))):
        f.unlink(missing_ok=True)


_unpacking = threading.Lock()


def _fetch_engine(build: int, asset: str, sha: str, step: Callable[..., None], stopped: Callable[[], bool]) -> None:
    packed = root() / f"llama-b{build}-bin-{asset}"
    _fetch(f"https://github.com/ggml-org/llama.cpp/releases/download/b{build}/{packed.name}", packed, sha, step, stopped)
    tmp = root() / f"llama-b{build}.new"

    def unpack() -> None:
        shutil.rmtree(tmp, ignore_errors=True)
        if asset.endswith(".zip"):
            with zipfile.ZipFile(packed) as z:
                z.extractall(tmp)
        else:
            with tarfile.open(packed) as t:
                t.extractall(tmp, filter="data")
    _patiently(unpack, stopped)
    _put(tmp, root() / f"llama-b{build}", stopped)
    with suppress(OSError):  # it's in the way of nobody
        packed.unlink()


def no_room(name: str) -> str:
    """What to say if the disk is too full to download it, and "" if it isn't."""
    mb = _ALL[name]["mb"] + (_runtime() or (0, "", "", 0))[3]
    there = next(p for p in (root(), *root().parents) if p.exists())
    return f"Not enough disk space. This needs about {mb * 3 // 2000 + 1} GB free" if shutil.disk_usage(there).free < mb * 1_500_000 else ""


def download(name: str, progress: Callable[[float, str], None], stopped: Callable[[], bool] = lambda: False) -> None:
    m, runtime = _ALL[name], _runtime()
    if not runtime or not available(name):
        raise DownloadError("There's no version for this kind of computer yet")
    build, asset, sha, mb = runtime
    root().mkdir(parents=True, exist_ok=True)
    if full := no_room(name):
        raise DownloadError(full)
    done = 0

    def step(n: int, stage: str = "Downloading") -> None:
        nonlocal done
        done += n
        progress(min(0.99, done / ((m["mb"] + mb) * 1_000_000)), stage)

    try:
        while not _engine(build):
            if not _unpacking.acquire(timeout=0.2):  # another model is fetching it, for both of them
                if stopped():
                    return
                continue
            try:
                if not _engine(build):
                    _fetch_engine(build, asset, sha, step, stopped)
            finally:
                _unpacking.release()
        if not _file(name).exists():
            _fetch(m["url"], _file(name), m["sha256"], step, stopped)
        if _eyes(name) and not _eyes(name).exists():
            _fetch(m["eyes"][0], _eyes(name), m["eyes"][2], step, stopped)
    except _Stopped:
        return
    progress(1.0, "Ready")


class LocalServer:
    """llama-server, started when it's needed. Safe to call from several threads."""

    def __init__(self, idle: float = IDLE_S, processor: bool | None = None):
        """processor: without the graphics chip, or with it whatever was found out. Otherwise as is best for the model."""
        self._idle_s, self._processor = idle, processor
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._clock = threading.Lock()  # for the next three
        self._idle: threading.Timer | None = None
        self._asked, self._used = 0, 0.0  # how many wait for an answer right now, and when the last one had it
        self._failed, self._failures = 0.0, 0  # when it last didn't start with the graphics chip, and how often in a row
        self.turn = threading.Lock()  # it answers one after the other. Who waits here and not there can still change their mind
        self.on_processor = False  # the one that is running
        self.fresh = False         # it has just been started, and hasn't been given anything yet
        self._closed = False
        self.stuck = ""  # it doesn't start at all, also not on the processor: "blocked" by the system, or "broken". Or it's "silent": it starts, but answers nothing
        self._bad, self._looking = 0, False  # how many questions in a row came to nothing, and whether that is being looked into
        self._useless = 0  # how often the graphics chip gave nothing but errors
        self._off, self._rounds = 0.0, 0  # until when it's left alone, because starting it anew didn't help, and how often it didn't
        self._ready = threading.Event()
        self.first: Callable[[], None] | None = None  # what a model does once it's loaded, before anybody needs it
        self.name = ""
        self.url = ""
        self.key = ""
        self.extra: list[str] = []  # more options for the engine, for experiments

    def _launch(self, name: str, on_processor: bool = False) -> bool:
        with suppress(OSError):
            (root() / "running.json").unlink(missing_ok=True)  # 0.9.3 kept a list of its servers there
        engine = _engine(_ALL[name].get("since", 0))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.key, self.url, self.name = secrets.token_urlsafe(24), f"http://127.0.0.1:{port}/v1", name
        cmd = [str(engine), "--model", str(_file(name)), "--host", "127.0.0.1", "--port", str(port), "--parallel", "1",
               "--jinja", "--threads", str(max(2, min(8, (os.cpu_count() or 4) // 2))),
               "--cache-ram", "256"]  # MB. By itself the engine keeps earlier prompts, up to 8 GB of them: 5 GB after 150 dictations
        big = name in NOTES_MODELS
        if name in _SPEECH:
            # What was heard in a pause comes again with the next one, only longer. Guessed from there, and checked, it's written in a fifth of the time. In new words a longer guess is no better
            cmd += ["--ctx-size", "4096", "--mmproj", str(_eyes(name)), "--spec-type", "ngram-cache", "--spec-draft-n-max", "8"]
        elif big:
            cmd += ["--ctx-size", "16384", *(["--mmproj", str(_eyes(name))] if _eyes(name) else [])]
        else:
            cmd += ["--ctx-size", "8192", "--spec-type", "ngram-cache", "--spec-draft-n-max", "32"]  # clean-up mostly copies, so guess ahead from the input
        self.on_processor = on_processor or self._without_graphics(name)
        cmd += ["--device", "none"] if self.on_processor else ["--n-gpu-layers", "99"]
        cmd += self.extra
        env = {**os.environ, "LLAMA_API_KEY": self.key}
        if LINUX:
            env["LD_LIBRARY_PATH"] = str(engine.parent)
        quiet = {"creationflags": 0x08000000 | (0x4000 if big else 0)} if WINDOWS else {}  # no window; and below normal priority
        if big and not WINDOWS:
            cmd = ["nice", "-n", "10", *cmd]  # it may be writing while the lecture is still being transcribed
        self._proc = children.start(cmd, env=env, cwd=engine.parent, **quiet)
        begun = heard = time.monotonic()
        while time.monotonic() < min(heard + SILENT_S, begun + LOAD_S) and self._proc.poll() is None and not self._closed:
            try:
                if httpx.get(f"http://127.0.0.1:{port}/health", timeout=1, trust_env=False).is_success:
                    if self.first and not self._asked:
                        with suppress(Exception):  # it's there, whatever comes of its first try
                            self.first()
                    if self._proc.poll() is None:
                        self._ready.set()
                        self.fresh = True
                        return True
                heard = time.monotonic()  # still loading, it says
            except httpx.HTTPError:
                pass
            time.sleep(0.05)
        log("didn't start:", name, "on the processor" if self.on_processor else "on the graphics chip", f"after {time.monotonic() - begun:.1f} s, ended with {self._proc.poll()}")
        self._end()
        return False

    def _without_graphics(self, name: str) -> bool:
        if self._useless >= TRIES or self._failures and (self._failures >= TRIES or time.monotonic() < self._failed + AGAIN_S):
            return True
        return name in ON_PROCESSOR if self._processor is None else self._processor

    def _chip_failed(self) -> None:
        """On the processor, then, and later once more."""
        self._failed, self._failures = time.monotonic(), self._failures + 1
        if self._failures < TRIES:
            later = threading.Timer(AGAIN_S + 1, self._try_again)
            later.daemon = True
            later.start()

    def answered(self) -> None:
        self._bad = 0

    def unanswered(self, error: bool = False) -> None:
        """A question had an error for an answer, or none in time. After a graphics driver was reset, an engine can go on like that for ever: it's running, but it's no good."""
        self._bad += 2 if error else 1
        if self._bad > 1 and not self._looking:
            self._looking = True
            threading.Thread(target=self._look_into_it, name="sotto-anew", daemon=True).start()

    def _look_into_it(self) -> None:
        """Is it only busy? Otherwise it's started anew, then once without the graphics chip, and after that it's left alone for a while and people are told."""
        try:
            name, key = self.name, self.key
            if self._answers() or not self._bad or key != self.key:
                return
            for on_processor in (False, True):
                log("only errors or nothing from:", name, "so it starts anew")
                self.stop()
                if on_processor:
                    self._useless += 1
                    self._chip_failed()
                if not self.ensure(name):  # and `stuck` says why
                    return
                if self._answers():
                    self._rounds = 0
                    return
            self._rounds += 1
            self._off = time.monotonic() + AGAIN_S if self._rounds < TRIES else math.inf
            self.stop()
            self.stuck = "silent"
        finally:
            self._bad, self._looking = 0, False

    def _answers(self) -> bool:
        """One word, whatever it is."""
        with suppress(httpx.HTTPError):
            return httpx.post(self.url.removesuffix("/v1") + "/completion", headers={"Authorization": f"Bearer {self.key}"}, json={"prompt": [1000], "n_predict": 1},
                              timeout=httpx.Timeout(ANSWERS_S, connect=2), trust_env=False).is_success
        return False

    def _end(self) -> None:
        if self._proc:
            children.end(self._proc)
        self._proc = None
        self._ready.clear()

    @contextmanager
    def busy(self) -> Iterator[None]:
        """Around a question: somebody waits for the answer. Until it's there the model stays as it is, however long that takes."""
        with self._clock:
            self._asked += 1
        try:
            yield
        finally:
            with self._clock:
                self._asked -= 1
            self._rest()

    def _rest(self) -> None:
        """The time without use begins now."""
        with self._clock:
            if self._idle:
                self._idle.cancel()
            self._used, self._idle = time.monotonic(), threading.Timer(self._idle_s, self._leave)
            self._idle.daemon = True
            self._idle.start()

    def _leave(self) -> None:
        with self._lock:
            if not self._asked and time.monotonic() - self._used > self._idle_s * 0.9:  # else somebody has come in the meantime
                self._end()

    def _try_again(self) -> None:
        """With the graphics chip, while nobody waits. Otherwise the next dictation does it, and takes as long as loading does."""
        if self.running and not self._asked:
            self.ensure(self.name)

    def ready(self, name: str, wait: float, enough: Callable[[], bool] = lambda: False) -> bool:
        """Like ensure(), but gives up waiting after a while, or once it's `enough`. The start-up carries on, so the next try finds it ready."""
        if self._looking:  # it had no answer twice in a row
            return False
        if self._ready.is_set() and self.name == name and self.running:
            return self.ensure(name)
        over = threading.Event()

        def start() -> None:
            self.ensure(name)
            over.set()  # also if it didn't start: waiting any longer is no use then
        threading.Thread(target=start, daemon=True).start()
        end = time.monotonic() + wait
        while not over.wait(min(0.02, max(0.0, end - time.monotonic()))) and time.monotonic() < end and not enough():
            pass
        return self._ready.is_set() and self.name == name

    def ensure(self, name: str) -> bool:
        """Have `name` running and ready. False if it can't be."""
        with self._lock:
            try:
                if self._proc and self._proc.poll() is None and self.name == name and (self._asked or self.on_processor == self._without_graphics(name)):
                    return True
                self._end()
                if self._closed or not installed(name) or name == self.name and time.monotonic() < self._off:
                    return False
                if self._launch(name):
                    self._failures, self.stuck = self._failures if self.on_processor else 0, ""
                    return True
                if self.on_processor or self._closed:
                    self.stuck = "" if self._closed else "broken"
                    return False
                self._chip_failed()  # some graphics drivers crash it
                self.stuck = "" if self._launch(name, on_processor=True) else "broken"
                return not self.stuck
            except Exception as e:  # whatever it was: nothing may stay behind that is running, but that nobody can use
                self._end()
                self.stuck = "blocked" if getattr(e, "winerror", 0) in BLOCKED or isinstance(e, PermissionError) else "broken"
                log("didn't start:", name, self.stuck, getattr(e, "winerror", 0) or getattr(e, "errno", None) or "")
                error(e)
                return False
            finally:
                self._rest()

    @property
    def loaded(self) -> bool:
        return self._ready.is_set() and self.running

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def stop(self) -> None:
        with self._lock:
            self._end()

    def close(self) -> None:
        """LibreWispr is quitting: end it now, also in the middle of loading a large model, and start nothing any more."""
        self._closed = True
        if proc := self._proc:
            proc.kill()
        self.stop()
