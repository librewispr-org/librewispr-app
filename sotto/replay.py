"""Hearing in the history what was said, and having it recognized once more.

A dictation that failed has its sound anyway, until it has become text. That of the others is deleted at once, unless somebody chose otherwise in the settings ("keep_said", in days). Then it's
in the folder "said" next to the database: one small file for each, named after the moment it was said, and known nowhere else. So nothing can sync it, hand it to an agent or put it into a report.
A file whose dictation is gone, or that is older than was chosen, is deleted by `sweep`. If another device has deleted the dictation, it's put aside here (aside.py), and so is its sound."""
from __future__ import annotations

import copy
import io
import os
import re
import shutil
import subprocess
import threading
import time
import wave
from contextlib import suppress
from pathlib import Path

import numpy as np
from PySide6.QtCore import Property, QObject, Signal, Slot

from . import audio, localstt, microphones, text
from .client import Client, ServerError
from .config import DATA_DIR
from .debug import error, log
from .system import LINUX, memory_gb

BITS = 24_000  # a second. Opus is made for speech, and this is 11 MB for an hour
# What browsers write into the title of a private window. Not all do, and there's no other way to tell.
PRIVATE = re.compile(r"\bin-?private\b|\bin[ck]ogni?to\b|\bincógnito\b|\banônima?\b|\bprivate (?:browsing|window|tab)|\bprivater? (?:modus|fenster)|navigation privée|navegaci[oó]n privada|navegação (?:privada|privativa|anónima)"
                     r"|navigazione (?:anonima|privata)|privénavigatie|privévenster|tryb prywatny|частн|приватн|プライベート|隐私|无痕|시크릿", re.I)


def pack(pcm: bytes) -> bytes:
    import av
    out = io.BytesIO()
    with av.open(out, "w", format="ogg") as f:
        stream = f.add_stream("libopus", rate=audio.RATE, layout="mono", options={"application": "voip"})
        stream.codec_context.bit_rate = BITS
        frame = av.AudioFrame.from_ndarray(np.frombuffer(pcm[:len(pcm) & ~1], "<i2")[None], format="s16", layout="mono")
        frame.sample_rate, frame.pts = audio.RATE, 0
        for packet in (*stream.encode(frame), *stream.encode(None)):
            f.mux(packet)
    return out.getvalue()


def unpack(path: Path) -> bytes:
    """The sound in a file, as 16 kHz mono. RuntimeError if there's none that can be read."""
    if path.suffix == ".wav":
        try:
            with wave.open(str(path)) as f:
                return f.readframes(f.getnframes())
        except (OSError, EOFError, wave.Error):
            raise RuntimeError("The recording is gone") from None
    source, out = audio.FileSource(str(path)), []
    try:
        while got := source.read():
            out.append(got)
    finally:
        source.close()
    return b"".join(out)


def louder(pcm: bytes) -> bytes:
    """Some microphones are quiet, and nobody should have to turn up the speakers for them."""
    x = np.frombuffer(pcm, "<i2").astype(np.float32)
    peak = float(np.percentile(abs(x), 99.9)) if len(x) else 0
    return (np.clip(x * min(8, max(1, 16000 / max(1, peak))), -32768, 32767)).astype("<i2").tobytes()


def play(pcm: bytes, stop: threading.Event) -> None:
    """Plays it, and comes back when it's over or `stop` is set. RuntimeError if it can't be heard. Nothing of it touches the disk."""
    if LINUX:
        if shutil.which("pacat"):
            command = ["pacat", "--playback", "--raw", f"--rate={audio.RATE}", "--channels=1", "--format=s16le", "--client-name=LibreWispr", "--stream-name=What you said"]
        else:  # its newer versions want to be told what it is. The older ones take the 44 bytes in front for sound, which is over in a thousandth of a second
            command, pcm = ["pw-cat", "--playback", f"--rate={audio.RATE}", "--channels=1", "--format=s16", "-"], audio.wav_bytes(pcm)
        try:
            p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            raise RuntimeError("To play sound, LibreWispr needs `pacat`, from the package pulseaudio-utils") from None

        def feed():
            with suppress(OSError, ValueError):  # it was stopped
                p.stdin.write(pcm)
                p.stdin.close()
        threading.Thread(target=feed, name="sotto-replay-feed", daemon=True).start()
        try:
            while p.poll() is None and not stop.wait(0.05):
                pass
            if p.poll():
                raise RuntimeError("The sound can't be played right now")
        finally:
            if p.poll() is None:
                p.terminate()
            p.wait()
        return
    import sounddevice as sd
    at, over = 0, threading.Event()

    def more(out, frames, *_):
        nonlocal at
        piece = pcm[at:at + len(out)]
        at += len(out)
        out[:] = piece.ljust(len(out), b"\0")
        if at >= len(pcm):
            raise sd.CallbackStop

    def begin():
        stream = sd.RawOutputStream(samplerate=audio.RATE, channels=1, dtype="int16", callback=more, finished_callback=over.set)
        try:
            stream.start()
        except Exception:
            stream.close()
            raise
        return stream
    try:
        stream = microphones.begin(begin)  # so that nobody starts PortAudio anew meanwhile
    except Exception as e:  # PortAudio's own, and what Python says about odd devices
        error(e, "speakers")
        raise RuntimeError("The sound can't be played right now") from None
    try:
        while not over.is_set() and not stop.wait(0.05):
            pass
    finally:
        with suppress(sd.PortAudioError):
            stream.abort() if stop.is_set() else stream.stop()
            stream.close()
        microphones.end(stream)


def recognize(client: Client, pcm: bytes, model: str, language: str, row: dict, snippets: list[dict], personal) -> tuple[str, str]:
    """What another model makes of it, or the same one if it's told the language: as heard, and as it would have been typed. The one that is in memory stays there."""
    config = copy.copy(client.config)
    config.data = {**config.data, "stt_local": model or config["stt_local"], "language": language}
    other, same = Client(config), config["stt_local"] == client.config["stt_local"]
    own = other.local
    if same:
        other.local = client.local
    try:
        other.away, other.servers = client.away, client.servers
        raw = other.transcribe(pcm)
    finally:
        own.close()
        other.local_quick.close()  # it may have stood in for a server
        if other._http:
            other._http.close()
    kind = row.get("kind") or text.categorize(row["app"], "")
    out = client.clean(raw, kind, client.config["styles"].get(kind, "formal"), personal)[0] if raw else ""
    return raw, text.expand_snippets(out, snippets)


class Replay(QObject):
    """What the history does with sound."""
    changed = Signal()
    _over = Signal(int, str)
    _heard = Signal(int, str, str, str)

    def __init__(self, hub, folder: Path | None = None):
        super().__init__(hub)
        self.hub, self.folder = hub, folder or DATA_DIR / "said"
        self._playing, self._stop, self._view = 0, threading.Event(), {}
        self._over.connect(self._ended)
        self._heard.connect(self._show)
        hub.engine.wrote.connect(self._wrote)
        hub.engine.changed.connect(lambda: self._playing and self.hub.engine.recorder and self.stop())  # or the microphone would hear it
        hub.deleted.connect(lambda: (self.stop(), self.sweep()))  # and once an hour, see Hub.prune

    # --- the files ----------------------------------------------------------------------------------------------
    @staticmethod
    def name(row: dict) -> str:
        return f"{round(row['ts'] * 1000)}.opus"  # not its number: that may be another one when it comes back from where it was put aside

    def of(self, row: dict) -> Path | None:
        """The sound of this dictation, if it's there."""
        path = Path(row["audio"]) if row["audio"] else self.folder / self.name(row)
        return path if path.is_file() else None

    def there(self) -> set[str]:
        """The names of all files, to look once and not for each row."""
        try:
            return set(os.listdir(self.folder))
        except OSError:
            return set()

    def _wrote(self, session, result: dict) -> None:
        if session.entry and self.hub.config["keep_said"] and not PRIVATE.search(session.target.get("title", "")):
            self.keep(session.entry, b"".join(session.pcm))

    def keep(self, id_: int, pcm: bytes) -> None:
        """If somebody wants that. In the background: packing takes a moment, and the next dictation comes first."""
        row = self.hub.store.entry(id_) if self.hub.config["keep_said"] and self.hub.config["history"] else None
        if not row or not pcm:
            return
        path = self.folder / self.name(row)

        def work():
            part = path.with_suffix(".part")
            try:
                self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
                with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                    f.write(pack(pcm))
                part.replace(path)
            except OSError as e:  # the disk is full, for example. The text is what matters
                log("the sound couldn't be kept:", type(e).__name__)
                with suppress(OSError):
                    part.unlink(missing_ok=True)
            self._over.emit(0, "")
        threading.Thread(target=work, name="sotto-keep", daemon=True).start()

    @Slot()
    def sweep(self) -> None:
        """Deletes the sound of what is no longer in the history, and what has been there for longer than was chosen."""
        names, days = self.there(), self.hub.config["keep_said"]
        if not names:
            return
        before = time.time() - days * 86400
        there = {self.name(r) for r in self.hub.store._all("SELECT ts FROM history WHERE ts>=? UNION SELECT said FROM aside WHERE kind='history' AND said>=?", before, before)} if days else set()
        for name in names - there:
            if "-" in name and days:  # as they were called before 0.10 was out
                with suppress(OSError):
                    (self.folder / name).rename(self.folder / name.split("-")[1])
                continue
            if name.endswith(".part") and days and name.replace(".part", ".opus") in there:
                continue  # it's just being written
            with suppress(OSError):  # on Windows, while something else is looking at it. In an hour there's another try
                (self.folder / name).unlink(missing_ok=True)

    # --- hearing it ------------------------------------------------------------------------------------------------
    playing = Property(int, lambda s: s._playing, notify=changed)

    @Slot(int)
    def play(self, id_: int) -> None:
        """Play this one, or stop it if that is what is playing."""
        again = self._playing == id_
        self.stop()
        row = self.hub.store.entry(id_)
        if again or self.hub.engine.recorder:
            return
        if not row or not (path := self.of(row)):
            return self.hub.toast.emit("The recording is gone")
        self._playing, self._stop = id_, (stop := threading.Event())

        def work():
            why = ""
            try:
                play(louder(unpack(path)), stop)
            except RuntimeError as e:
                why = str(e)
            if not stop.is_set():
                self._over.emit(id_, why)
        threading.Thread(target=work, name="sotto-replay", daemon=True).start()
        self.changed.emit()

    @Slot()
    def stop(self) -> None:
        self._stop.set()
        if self._playing:
            self._playing = 0
            self.changed.emit()

    def _ended(self, id_: int, why: str) -> None:
        if why:
            self.hub.toast.emit(why)
        if not id_:  # a file has just been written
            return self.hub._show_lists()
        if self._playing == id_:
            self._playing = 0
            self.changed.emit()

    # --- having it recognized again ----------------------------------------------------------------------------------
    view = Property(dict, lambda s: s._view, notify=changed)  # {id, busy, raw, text, error}

    @Property(list, notify=changed)
    def models(self) -> list:
        """The speech models that are on this computer, the one in use first. Empty if a server listens. With little memory it's only that one, because two of them don't fit."""
        c = self.hub.config
        if c["stt_source"] != "builtin":
            return []
        return [{"value": m, "label": localstt.MODELS[m]["label"]} for m in sorted(localstt.MODELS, key=lambda m: m != c["stt_local"]) if localstt.installed(m) and (m == c["stt_local"] or memory_gb() >= 15.5)]

    @Slot(str, result=list)
    def languages(self, model: str) -> list:
        """Those that this model can be told. The others find out by themselves."""
        if model and not model.startswith("cohere"):
            return []
        names = localstt.LANGUAGES.items() if not model else [(k, localstt.LANGUAGES[k]) for k in localstt.COHERE]
        return [{"value": "", "label": "Work it out"}, *({"value": k, "label": v} for k, v in sorted(names, key=lambda x: x[1]))]

    @Slot(int, str, str)
    def again(self, id_: int, model: str, language: str) -> None:
        row = self.hub.store.entry(id_)
        if self._view.get("busy"):
            return
        if not row or not (path := self.of(row)):
            return self.hub.toast.emit("The recording is gone")
        self._view = {"id": id_, "busy": True, "raw": "", "text": "", "error": ""}
        self.changed.emit()
        client, snippets, personal = self.hub.client, self.hub.store.snippets(), self.hub.store.personal()

        def work():
            try:
                self._heard.emit(id_, *recognize(client, unpack(path), model, language, row, snippets, personal), "")
            except (ServerError, RuntimeError) as e:
                self._heard.emit(id_, "", "", str(e))
        threading.Thread(target=work, name="sotto-again", daemon=True).start()

    def _show(self, id_: int, raw: str, words: str, why: str) -> None:
        if self._view.get("id") != id_:  # it was put away meanwhile
            return
        self._view = {"id": id_, "busy": False, "raw": raw, "text": words, "error": why or ("" if words.strip() else "Nothing was recognized")}
        self.changed.emit()

    @Slot()
    def use(self) -> None:
        """They looked at it, and want it instead of what is there."""
        v = self._view
        if v.get("text"):
            self.hub.emptyBin()
            row = self.hub.store.entry(v["id"])
            self.hub.store.recognized_again(v["id"], v["raw"], v["text"])
            self.hub.engine.corrected(v["id"], row["text"] if row else "", v["text"])
            self.hub.corrected.emit(v["id"])
            self.hub.toast.emit("Replaced")
        self.leave()
        self.hub.dataChanged.emit()

    @Slot()
    def leave(self) -> None:
        self._view = {}
        self.changed.emit()
