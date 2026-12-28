"""The dictation state machine: hotkey -> microphone -> transcript -> clean text -> paste."""
from __future__ import annotations

import itertools
import math
import queue
import re
import sqlite3
import threading
import time
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from typing import NamedTuple

from PySide6.QtCore import Property, QMimeData, QObject, QTimer, Signal, Slot
from PySide6.QtGui import QClipboard, QGuiApplication, QImage

from . import audio, faults, learn, localstt, microphones, ours, project, providers, redo, rich, route, sounds, text
from .client import Client, ServerError
from .config import DATA_DIR, Config
from .debug import error, log, own
from .desktop import HOTKEYS, Desktop, KeyWatcher
from .desktop.datacontrol import OURS
from .fix import can_reach, changed_end, fitting, has_undo, without_spaces
from .habits import Earlier, Habits
from .hush import Hush
from .learn import Personal
from .picture import Picture
from .store import Store
from .system import LINUX, MAC, WINDOWS

THINKS_S = 1800       # between two dictations, somebody may think for this long. Any key they press meanwhile ends it
COLD_S = 0.7          # so long while the clean-up model is still being loaded or used for the first time, which takes seconds. Quick and a little untidy is better than that
BACK_S = 2.5          # and so long if they took something back, because without a model that isn't untidy but wrong: "on Friday, no wait, on Thursday"
COMMA_S = 0.55        # the same, once the words were heard, if there's little to gain
TIDY_S = 5            # so long somebody may wait for the clean-up of everything they said. After that, basic rules are the better answer
TAP_S = 0.28          # shorter than this is a tap, not a hold
SHORTCUT_S = 1.0      # another key this soon means a shortcut; later it's a slip, and what was said must not be lost
QUIET_S = 6           # recording this long without hearing anyone is worth a warning
GONE_S = 3            # a microphone that has sent nothing for this long has gone, or the sound system hangs
BEGINS_S = 5          # before its first sound it gets this much longer: a headset may have to switch over
LATE_S = 2.5          # some microphones, mostly wireless ones, give nothing at all until they have woken up
DOUBLE_TAP_MS = 380   # wait this long for the second tap
SURE_MS = 140         # held this long, it's no tap: play the sound and let Escape cancel
TAIL_MS = 130         # people let go during their last syllable
MOVED_MS = 4000       # so long it says that another microphone is listening now
HUSH_S = 0.3          # the sound at the start may be heard before the others are off
ASKED_MS = 1800       # a question asked hands-free is over after a pause this long
MAX_MINUTES = 20
LATEST_S = 120        # so long the last dictation is what somebody means who wants something rewritten and hasn't marked anything
PATIENT_S = 8        # how long a busy program may take before it even notices the keys
PENDING_S = 60       # and how long the words stay there for it once the keys have been pressed
ANSWERS_S = 0.4      # one that has never answered may not be able to, so don't wait for that
COMES_S = 3          # and how long after them until it fetches the words. Until then, nothing else may go on the clipboard: it would get that instead. Twice that where it can't be asked whether it's awake
CALM_S = 0.3         # Chrome fetches the words in 0.1 s and puts them in 0.2 s later. If the clipboard changes in between, it drops them. Terminals are done at once
WORD_S = 0.5         # nobody says anything between two taps that are closer together than this
SLIP_S = 2           # a key held no longer than this, without a word, was held by mistake
NOBODY_S = 1.5       # when no program has come for the words by then, there was no text box. Slow ones may still come
LONG_S = 3           # somebody who talked for this long said something, even if nothing was recognised
PASTE = "Cmd+V" if MAC else "Ctrl+V"
LEFT = f"Copied. Click a text box, then press {PASTE}"
CLIPBOARD_S = 2       # how long an app may take to hand over what was copied in it
TALKING_S = 10        # and how long while somebody talks, because then nobody waits for it
PART_MS = 120         # between two parts of a long text for a terminal. Claude Code takes what comes within 100 ms for one paste, and hides it
SURELY_MS = 12        # the same for a program that has just answered
SETTLE_MS = 50        # apps ask what a new clipboard holds. That has to be over before the keys are pressed
SILENT_END_S = 3     # what is left after the last cut, if nothing was said in it
TURN_S = 6           # so long a text waits for the one that was said before it
LARGE_S = 0.5        # so long after the key went up, the large model has to be done, or the quick one hears it. Usually it is, except when the computer is busy
WRITES_S = 0.4       # and so much longer if its first words are there: the rest takes it less time than the quick one needs for all of it
SLOW_S = 0.7         # if the large model takes longer than this at the moment, it would only be in the way of the quick one
GRACE_S = 0.1        # it may be about to finish when the key goes up
HANGS_S = 30         # a dictation that gets no further for this long and the time that it took to say it is given up. Its sound stays, and can be tried again
PART_S = 60          # no part of a dictation is longer than this, and each one that was heard is a step on
WRITES_ANEW_S = 900  # the same for editing and rewriting, where a large model can take minutes
EARLY = 200           # so many characters are worth typing while the last sentence is still being heard
BLOCK_LETTERS = 240   # the same for languages that don't put spaces between words
BLOCK_WORDS = 30      # long dictations are cleaned up in blocks while the speaker is still talking


class Caret(NamedTuple):
    """What we typed last, for as long as nobody has typed or clicked anything since: it ends where the cursor is."""
    app: str
    at: float
    text: str
    target: dict
    stop: bool = False  # it ends a sentence, but without its full stop, as in a chat
    broke_off: bool = False  # it ends in the middle of one, as far as was heard


class Place(NamedTuple):
    """What stands around the cursor, if the program in front tells. It's looked at while the last words are still being recognised, and forgotten right after that."""
    before: str
    after: str
    marked: str
    at: float   # when it was looked at
    window: object


_NO_SENTENCE = re.compile(r"[/\\@_~=<>{}|]|\w[.:]\w|^[-.]")  # a path, an address or a piece of code at the end: a full stop would become part of it


def stop_left_out(heard: str, typed: str) -> bool:
    """Casual texts end without a full stop. If more follows, it's missing."""
    last = (typed.split() or [""])[-1]
    return bool(last) and heard.rstrip()[-1:] == "." and (last[-1:].isalnum() or last[-1:] in ")\"'\u201d\u2019") and not _NO_SENTENCE.search(last)


_TICKETS = itertools.count(1)


class Ahead(threading.Thread):
    """The clean-up of what was said so far, begun in a short pause. Most people let go of the key in one of those, and then the text is there already."""

    def __init__(self, do, raw: str, before: str, project=None):
        super().__init__(name="sotto-ahead", daemon=True)
        self.do, self.about, self.out, self.halt = do, (raw, before), None, threading.Event()
        self.project = project
        self.start()

    def run(self) -> None:
        with suppress(Exception):  # then it's done as usual, when the time comes
            self.out = self.do(*self.about, self.halt)

    def get(self, raw: str, before: str) -> tuple | None:
        """What came out, if it was about exactly this. Waits for it if it isn't done yet: that's sooner than beginning anew."""
        if self.about != (raw, before):
            return self.halt.set()
        self.join()
        return self.out


class Session(threading.Thread):
    """Transcribes and cleans one dictation, starting while it is still being spoken."""

    def __init__(self, client: Client, target: dict | None, personal: Personal, snippets: list[dict], done, editing: bool = False, habits: Habits | None = None, earlier: Earlier | None = None):
        super().__init__(name="sotto-session", daemon=True)
        cfg = client.config
        self.client, self.done = client, done
        self.ticket = next(_TICKETS)  # names its pieces for the speech model. Not id(self): the next session may get the same one, and with it these words
        self.personal, self.snippets, self.habits, self.earlier = personal, snippets, habits or Habits(), earlier
        self.target = target or {}
        self.category = text.categorize(self.target.get("class", ""), self.target.get("title", ""))
        self.style = cfg["styles"].get(self.category, "formal")
        self.editing = editing
        self.names: Personal | None = None  # the user's words, and the names in the title of the window: only for this one dictation
        self.press_enter = cfg["press_enter"] and not editing
        self.selection = ""  # what the instruction is about; filled in once `selected` is set
        self.html = ""       # the same with its links, lists and bold words, if the program has that
        self.selected = threading.Event()
        self.marked_in, self.marked_at = None, 0.0  # the window it was read in, and when
        self.order: redo.Saved | None = None  # do this with the text that is marked: one of those that are saved, for the key that rewrites
        self.then: redo.Saved | None = None   # do this with what is said, before it's typed
        self.halt = threading.Event()  # it isn't wanted any more
        self.latest = ""   # what was typed last, if that can be replaced where it stands: that's what is meant when nothing is marked
        self.others: list[str] = []  # versions that were seen already, when somebody wants another one
        self.called = lambda words: None  # is that the name of a saved one?
        self.project: project.Project | None = None  # the code project open in the terminal being dictated into
        self.guess = False  # the project may not be what the words are for
        self.takes_files = lambda: None  # does whoever gets the words know what @index.ts is? The folder that they're in, or None. See route.py
        self.reply = None  # called with the text instead of pasting it, for `librewispr listen` and agents
        self.about = ""  # the question of an agent that this answers
        self.trying = False  # only the key and the microphone are being tried: nothing is transcribed or put on the disk, and no model has to wait for it
        self.asking = False  # it's a question about what was said earlier: not something to keep
        self.as_heard = False  # without any clean-up, to see what the speech model makes of it: teach.py
        self.folder = ""  # the project the text is about, when that isn't the one in the focused terminal
        self.spool: Path | None = None  # the sound so far, on disk while recording
        self.remark = ""  # shown after the text arrives
        self.kept = 0  # history entry holding this dictation's sound after a failure
        self.entry = 0  # the one with its words, once they are there
        self.fault: faults.Fault | None = None  # why the microphone gave nothing
        self.talked: bool | None = None  # if nothing was understood: was there a voice at all?
        self.pcm: list[bytes] = []
        self.seconds = 0.0
        self.released = 0.0
        self.ready = 0.0  # when the text was there
        self.doing, self.moved = "", 0.0  # what it's waiting for, and when something was last done
        self.since = 0.0  # when somebody began to wait for it
        self.closing = False  # the key has just gone up, and what is looked at now is most likely all
        self.abandoned = False
        self.place: Place | None = None  # what stands around the cursor
        self._q: queue.Queue = queue.Queue()
        # A piece is what lies between two longer pauses. While one is being spoken, it's listened to in advance at every short pause.
        self._finished = 0                    # how many pieces are complete
        self._up = threading.Event()  # the key was let go
        self._pending, self._pause = "", 0.0  # what was heard and belongs to no block yet, and how long it was quiet before that
        self._early: dict[tuple[str, str], Ahead] = {}
        self._set_up: threading.Thread | None = None
        self._pauses: list[float] = []        # how long it was quiet before each of them, in seconds
        self._newest: tuple[int, bytes] | None = None     # the latest look: the number of its piece, and that piece so far
        self._blocks: list[tuple[str, str, bool, str, float]] = []  # what is finished: raw, clean, polished, clean without habits, the pause before it
        self.may_begin = False  # with what is finished when the key is let go
        self.sent = ""     # that text, once it has been typed
        self.sent_to = 0   # and the window
        self._hearing: tuple[int, int] | None = None      # the one that is being listened to right now
        self._ahead: tuple[int, int, str] | None = None   # the last one that was listened to: its piece, how long it was, and the words

    def know(self, names: list[str], elsewhere: bool) -> None:
        """`elsewhere`: a server on the internet cleans up. It doesn't get to see them, so they are only put right afterwards."""
        if names and not self.editing:
            self.names = self.personal.with_names(names)
            self.personal = self.personal if elsewhere else self.names

    def look(self, pcm: bytes) -> None:
        """The piece so far, while it's still being spoken. What it was busy with until now is out of date."""
        older, self._newest = self._hearing, (self._finished, pcm)
        self._q.put((None, False, None))
        if older and older[0] == self._finished and self.client.short_pieces:  # the others go on from what they have heard so far
            self.client.hurry()

    def feed(self, pcm: bytes, said_all: bool = False, pause: float = 0.0) -> None:
        self.pcm.append(pcm)
        self._pauses.append(pause)
        self._next(pcm, False, said_all)

    def finish(self, pcm: bytes, released: float, said_all: bool = False, pause: float = 0.0) -> None:
        """`said_all`: nobody has spoken since the latest look. `pause`: how long it was quiet before this piece."""
        self.pcm.append(pcm)
        self._pauses.append(pause)
        self.seconds = sum(map(len, self.pcm)) / (audio.RATE * 2)
        self.released = released
        self._up.set()
        self._next(pcm, True, said_all)

    def so_far(self) -> str:
        """What is finished while the last sentence is still being heard, if that's worth typing already. The last block may still change: "scratch that"."""
        done = self._joined(1, len(self._blocks) - 1) if self.may_begin else ""
        return done if len(done) >= EARLY else ""

    def _joined(self, which: int, first: int | None = None) -> str:
        """The finished blocks as one text: 1 for the clean ones, 3 for those without habits. Each was cleaned as if it were a message of its own, which in a
        casual style has no full stop at the end. In the middle it needs one."""
        n, some = len(self._blocks), self._blocks[:first]
        return text.join([b[which] + "." * (i < n - 1 and stop_left_out(b[0], b[which])) for i, b in enumerate(some)], [b[4] for b in some], self.category)

    def _next(self, pcm: bytes, last: bool, said_all: bool) -> None:
        number, newest = self._finished, self._newest
        looked = len(newest[1]) if newest and newest[0] == number else 0
        self._q.put((pcm, last, looked if said_all else None))  # how much of it there was at the look after which nothing was said, or 0 if nothing was said at all
        self._finished += 1  # from here on, no look at this piece begins
        hearing = self._hearing
        if not hearing or hearing[0] == number and not (said_all and hearing[1] == looked):  # else it's hearing all of it right now, or the piece before this one, which is still needed
            self.client.hurry()

    def abandon(self) -> None:
        self.abandoned = True
        self._up.set()
        self._drop()
        self._finished = -1
        self._q.put((b"", True, None))
        self.client.hurry()

    def _peek(self, piece: int) -> None:
        look = self._newest
        if not look or look[0] != piece or self._ahead and self._ahead[:2] == (piece, len(look[1])):
            return
        self._hearing, self.doing = (piece, len(look[1])), "hearing"
        seconds = len(look[1]) / (audio.RATE * 2)
        most = LARGE_S - TAIL_MS / 1000 if self.closing else SLOW_S  # with the key up, the last syllable may still have to be added
        if self.client.quick and (seconds > self.client.short_s or self.client.quick_is_ready and (not self.client.large_is_ready or self.client.pace.expects(seconds) > most)):
            words = self.client.peek_quickly(look[1], lambda: self._finished == piece)
        else:
            words = self._large(lambda over: self.client.peek(look[1], f"{self.ticket}-{piece}", lambda: self._finished == piece), LARGE_S, look[1])
        self._hearing, self.doing, self.moved = None, "", time.monotonic()
        if words is not None:
            self._ahead = piece, len(look[1]), words
            self._think(words, self._pauses_before(piece))

    def _hear(self, piece: int, pcm: bytes, looked: int | None) -> str:
        begun, self.doing = time.monotonic(), "hearing"
        try:
            return self._listen(piece, pcm, looked)
        finally:
            self.doing, self.moved = "", time.monotonic()
            if self._up.is_set():
                log(f"heard {len(pcm) / (audio.RATE * 2):.1f} s of sound in {(time.monotonic() - begun) * 1000:.0f} ms")

    def _listen(self, piece: int, pcm: bytes, looked: int | None) -> str:
        if looked and self._ahead and self._ahead[:2] == (piece, looked):
            return self._ahead[2]
        # A silent end: a model would only make something up, and somebody would wait for it. But never all of a dictation, or much of it: a very quiet voice isn't always found.
        if looked == 0 and piece and len(pcm) < SILENT_END_S * audio.RATE * 2 and not self.voice(pcm):
            return ""
        known = (f"{self.ticket}-{piece}",) if self._ahead and self._ahead[0] == piece else ()
        long = len(pcm) > self.client.short_s * audio.RATE * 2
        words = self._large(lambda over: self.client.transcribe(pcm, *known, over=over), GRACE_S if long else LARGE_S, pcm)
        return words if words is not None else "" if self.abandoned else self.client.transcribe_quickly(pcm)

    def _large(self, listen, patience: float, pcm: bytes) -> str | None:
        """The large model is the most accurate, and has all the time while somebody goes on talking. Once the key is up, nobody should wait long for it, such as when the
        computer is busy: None, and the quick one hears it. That's decided as soon as it can be foreseen, or somebody would wait for both."""
        if not self.client.quick:
            return listen(lambda: self.abandoned)

        begun, seconds = time.monotonic(), len(pcm) / (audio.RATE * 2)

        def late(writing: bool = False) -> bool:
            if self._up.is_set() and self.client.quick_is_ready and not self.client.large_is_ready:
                return True  # it's still being loaded, and that takes seconds
            ready = time.monotonic() if writing else max(time.monotonic(), begun + self.client.pace.expects(seconds))  # at the earliest
            return self._up.is_set() and ready - self.released > patience + WRITES_S * writing and self.client.quick_is_ready
        if late():
            return None
        got: dict = {}
        done, enough = threading.Event(), threading.Event()

        def large() -> None:
            try:
                got["words"] = words = listen(lambda: enough.is_set() or self.abandoned)
                if words:  # else it was told to stop
                    self.client.pace.took(seconds, time.monotonic() - begun)
            except Exception as e:  # whatever it was: whoever waits has to hear about it
                got["error"] = e
            finally:
                done.set()
        threading.Thread(target=large, name="sotto-large", daemon=True).start()
        while not done.wait(0.01):
            if late(self.client.is_writing):
                log("the large model is late")
                enough.set()  # it makes room for the quick one
                self.client.hurry()
                return None
        if "error" in got:
            raise got["error"]
        return got.get("words")

    def _pauses_before(self, piece: int) -> float:
        return self._pauses[piece] if piece < len(self._pauses) else 0.0

    def _goes_with(self, heard: str, before: float) -> str:
        """How the next words go on from what is there: "redo" (with the last block, as in "scratch that"), "new" (a paragraph may begin here) or ""."""
        if heard and not self._pending and self._blocks and text.depends_on_previous(heard, self._blocks[-1][0]):
            return "redo"
        return "new" if heard and self._pending and before >= text.PAUSE_S and self.category in text.PROSE and not text.depends_on_previous(heard) else ""

    def _think(self, words: str, before: float) -> None:
        """If that was all, this is what will be asked for in a moment."""
        if self.press_enter:
            words = text.split_enter(words)[0]
        raw = f"{self._pending} {words}".strip()
        if not raw or self.editing or self.as_heard or self.abandoned or self._goes_with(words, before) or not self.client.thinks_ahead:
            return
        jobs = {}
        for about in self._parts(raw):
            jobs[about] = self._early.pop(about, None) or Ahead(self._clean, *about, self.project)
        self._drop()
        self._early = jobs

    def _parts(self, raw: str) -> list[tuple[str, str]]:
        """What is cleaned up by itself, and what comes before each."""
        parts, said = [], self._said()
        for group in text.in_groups(raw):
            parts.append((group, said))
            said = f"{said} {group}".strip()
        return parts

    def _drop(self) -> None:
        """What was begun for a text that has changed since."""
        for job in self._early.values():
            job.halt.set()
        self._early = {}

    def _said(self) -> str:
        return " ".join(b[1] for b in self._blocks)

    def _check(self) -> None:
        about = None if self.editing or self.as_heard else (self.category, self.style, self.personal.relevant(""))
        with suppress(Exception):
            self.client.check(warm=True, about=about)

    def _prepare(self) -> None:
        """What a text needs besides the words. On a busy disk this can take a while, and nobody should have to wait for it."""
        with suppress(Exception):
            if self.client.config["project_names"] and not self.project:
                window, found, guess = self.target.get("class", ""), None, False
                if self.folder:  # an agent told us
                    found = project.of_folder(Path(self.folder))
                elif self.reply:
                    pass  # it goes to an agent whose folder isn't known
                elif self.category == "prompts":
                    found = project.of_terminal(self.target.get("pid", 0), told=text.categorize(window, "") == "prompts")
                elif not window:  # Wayland doesn't say what is in front. Names can only help, but this may be an email: don't keep it with the project
                    found, guess = project.of_session(), True
                if self.category == "prompts" and not guess and not self.reply and not self.folder and (folder := self.takes_files()) is not None:
                    found = project.of_folder(Path(folder)) if folder else found  # in tmux, say, the agent in front may not be the one that was used last
                    found = found and replace(found, tags=True)
                self.guess, self.project = guess, found

    _heard = 0.0  # when the last words were

    def _limit(self, raw: str):
        """What only a model can put right is worth waiting for: a change of mind, a list. For a comma nobody waits longer than a second."""
        if self.category == "email" or self.style not in ("casual", "formal") or text.needs_sense(raw):
            most = BACK_S if text.takes_back(raw) else COLD_S

            def patient() -> float:
                return self._until() - (TIDY_S - most if self.client.cold else 0)
            patient.strict = self.client.cold  # the first word of a cold model says nothing about when the last one comes
            return patient

        def soon() -> float:
            return self._until() - TIDY_S + COMMA_S
        soon.strict = True
        return soon

    def _until(self) -> float:
        """By when the text should be there. Nobody waits while the key is down, and before the last words were heard, waiting for the clean-up costs nothing."""
        if not self._up.is_set():
            return math.inf
        return max(self.released, self._heard or time.monotonic()) + TIDY_S

    def _clean(self, raw: str, before: str, halt: threading.Event | None = None) -> tuple[str, bool, str] | None:
        """The text, whether a model tidied it, and how it would have been without this person's habits, which is what new ones are learned from."""
        if self.as_heard:
            return raw, False, raw
        if not halt and self._up.is_set() and self._q.empty():
            self._heard = self._heard or time.monotonic()
        about = raw, self.category, self.style, self.personal, before, self.project, self.earlier, self._limit(raw)
        got = self.client.clean_ahead(halt, *about) if halt else self.client.clean(*about)
        if got is None:
            return None
        out, polished = got
        out = self.names.fix(out)[0] if self.names else out
        return text.expand_snippets(self.habits.apply(out, self.category), self.snippets), polished, text.expand_snippets(out, self.snippets)

    def voice(self, piece: bytes | None = None) -> bool:
        """Did anybody say anything, or anything in this piece?"""
        pcm = b"".join(self.pcm) if piece is None else piece
        try:
            return audio.voice(pcm, sounds.bands(self.client.config["sound"]), 7 if len(pcm) < audio.RATE * 2 else 5)  # there's more clicking than talking in a short one
        except Exception:  # in doubt, what was heard is written
            log("voice: the check failed")
            return True

    def _made_up(self, words: str, piece: bytes | None = None) -> bool:
        """Speech models write "Oh" or "Thank you" when there is nothing to hear. Only a few words, so more than that are believed even without a voice."""
        if not 0 < len(words.split()) <= 3 or len(words) > 30 or self.voice(piece):
            return False
        if piece is None:
            self.talked = False
        return True

    def _edit(self, instruction: str) -> None:
        self.selected.wait(5)
        words, lost = rich.markdown(self.html, self.selection) if self.html else ("", "")
        styled, words = bool(words), words or self.selection

        def look(out: str) -> str:
            """For a mail or a document. Word and Writer would give it a font of their own."""
            return rich.page(rich.styled(out, rich.font(self.html) if re.search(r"word|office|writer|pages", self.target.get("class", ""), re.I) else "")) if styled else ""
        self.order = saved = self.called(instruction) or self.order  # also for the next try, should this one fail
        if not saved:
            try:
                out = self.client.edit(instruction, words, self.category, self.personal) if instruction else ""
            except redo.Unsure as e:
                return self.done(self, {"error": "Left as it was" if words.strip() else "That didn't work out", "final": True, "why": str(e), "words": e.words})
            return self.done(self, {"raw": instruction, "text": out, "polished": True, "edit": True, "before": words, "html": look(out)})
        words = words if words.strip() else self.latest
        if not words:
            return self.done(self, {"error": "Mark some text first, then press the key", "final": True, "unmarked": True})
        if lost:
            return self.done(self, {"error": "Left as it was", "final": True, "why": f"There's {lost} in it, which would be gone. Mark only the text."})
        try:
            out = self.client.rewrite(saved.kind, saved.order, words, self.personal, self.others, self.halt)
        except redo.Unsure as e:
            return self.done(self, {"error": "Left as it was", "final": True, "why": str(e), "words": e.words})
        return self.done(self, {"raw": saved.name, "text": out, "polished": True, "edit": True, "saved": saved, "before": words, "latest": not self.selection.strip(), "html": look(out)})

    def _rewritten(self, result: dict) -> dict:
        """What was said, after what somebody chose for it while they were still holding the key. If nothing good comes of that, it's typed as they said it."""
        try:
            return {**result, "text": self.client.rewrite(self.then.kind, self.then.order, result["text"], self.personal, halt=self.halt), "plain": "", "saved": self.then, "before": result["text"]}
        except (redo.Unsure, ServerError) as e:
            self.remark = "Typed as you said it" + ("" if self.halt.is_set() else f". {e}")
            return result

    def run(self) -> None:
        blocks = self._blocks
        enter, last = False, bool(self.order)  # that needs no words: nobody says anything

        def tidied() -> None:
            raw, before = self._pending, self._said()
            if last and self._set_up:
                self._set_up.join(0.3)  # the names of the open project are worth that much, but no more
            parts = self._parts(raw)
            if not any(p in self._early for p in parts) and all(text.needs_llm(p[0], self.style, self.category) for p in parts):
                parts = [(raw, before)]  # nothing was begun, and one question is answered sooner than two
            for about, job in self._early.items():
                if about not in parts:
                    job.halt.set()  # at once: the model answers one after the other
            pause = self._pause
            for about in parts:
                begun = time.monotonic()
                early = self._early.pop(about, None)
                if early and early.project is not self.project:  # begun before it was known which project is open: anew, and not behind it
                    early.halt.set()
                    early = None
                got = early.get(*about) if early else None
                blocks.append((about[0], *(got or self._clean(*about)), pause))
                self.moved = time.monotonic()
                pause = 0.0
                if self._up.is_set():
                    log(f"cleaned {len(about[0].split())} words in {(time.monotonic() - begun) * 1000:.0f} ms", "begun early" if got else "", self.client.polisher)
            self._drop()
            self._pending = ""
        try:
            if self.order:
                if self.client.server_writer:
                    self.client.check()  # is it there at the moment?
                return self._edit("")
            checking = threading.Thread(target=self._check, name="sotto-check", daemon=True)
            checking.start()
            self._set_up = threading.Thread(target=self._prepare, name="sotto-prepare", daemon=True)
            self._set_up.start()
            if self.client.config["stt_source"] != "builtin":
                checking.join()  # whether the speech server can be reached has to be known first
            piece = 0
            while not last:
                pcm, last, looked = self._q.get()
                if self.abandoned:
                    return
                if pcm is None:
                    self._peek(piece)
                    continue
                heard = self._hear(piece, pcm, looked)
                if last:
                    self._heard = time.monotonic()  # the time for the clean-up begins
                if len(self.pcm) > 1 and self._made_up(heard, pcm):
                    log("voice: none in this piece, so what the model wrote doesn't count")
                    heard = ""
                before = self._pauses[piece]
                piece += 1
                if self.editing:
                    self._pending = f"{self._pending} {heard}".strip()
                    if last:
                        return self._edit("" if self._made_up(self._pending) else self._pending)
                    continue
                if last and self.press_enter:
                    heard, enter = text.split_enter(heard)
                how = self._goes_with(heard, before)
                if how == "redo":
                    self._pending, *_, self._pause = blocks.pop()  # "scratch that..." or "third, ...": redo them together
                elif how == "new":
                    tidied()  # a paragraph may begin here
                self._pause = self._pause if self._pending else before
                self._pending = f"{self._pending} {heard}".strip()
                if self._pending and (last or len(self._pending.split()) >= BLOCK_WORDS or len(self._pending) >= BLOCK_LETTERS):
                    tidied()
            if self._made_up(" ".join(b[0] for b in blocks)):
                blocks.clear()
                log("voice: none, so what the model wrote doesn't count")
                enter = False
            if not blocks and self.talked is None:
                self.talked = self.voice()  # here, because it takes a while for a long one
                log(f"nothing understood in {self.seconds:.1f} s, voice: {self.talked}, loudest {audio.loudest(b"".join(self.pcm)):.0f} dB")
            log("session: blocks", len(blocks))
            result = {"raw": " ".join(b[0] for b in blocks), "text": self._joined(1), "polished": all(b[2] for b in blocks), "enter": enter, "plain": self._joined(3)}
            self.done(self, self._rewritten(result) if self.then and result["text"].strip() else result)
            return None
        except ServerError as e:
            trouble = str(e)
        except Exception as e:  # never leave the pill spinning
            error(e)
            trouble = f"Something went wrong: {type(e).__name__}"
        while not last:  # somebody is still talking. All of it has to be there before it can be tried again, and nobody is waiting for the answer yet
            _, last, _ = self._q.get()
        return None if self.abandoned else self.done(self, {"error": trouble})


def marked(data: QMimeData) -> QMimeData:
    """Recognisable as put on the clipboard by LibreWispr, which matters on KDE."""
    if LINUX:
        data.setData(OURS, b"1")
    return data


def plain(value: str) -> QMimeData:
    data = QMimeData()
    data.setText(value)
    return marked(data)


def copy_of(data: QMimeData) -> QMimeData:
    copy = QMimeData()
    for f in data.formats():
        if f != _IMAGE:
            copy.setData(f, data.data(f))
    if data.hasImage():
        copy.setImageData(data.imageData())
    return copy


def from_formats(seen: dict[str, bytes]) -> QMimeData:
    """What another app had copied, to put back later. Names without a slash are X11's own for the same text."""
    data = QMimeData()
    for kind, value in seen.items():
        if ("/" in kind or kind == "x-kde-passwordManagerHint") and not kind.startswith("text/plain"):
            data.setData(kind, value)
    text = next((seen[k] for k in ("text/plain;charset=utf-8", "UTF8_STRING", "text/plain", "STRING") if k in seen), None)
    if text is not None:
        data.setText(text.decode("utf-8", "replace"))
    return data


_IMAGE = "application/x-qt-image"
PASSING = 'application/x-qt-windows-mime;value="ExcludeClipboardContentFromMonitorProcessing"' if WINDOWS else "x-kde-passwordManagerHint"


def same(words: str, there: str) -> bool:
    """Some clipboard managers tidy up what they keep."""
    return bool(words) and "".join(words.split()) == "".join(there.split())


class ClipboardText(QMimeData):
    """Remembers when apps asked what is on the clipboard, and when one actually fetched the text."""

    def __init__(self, value: str, html: str = ""):
        super().__init__()
        self.asked = self.served = 0.0
        self.reads: list[float] = []
        self.serial = 0
        self.taken = False  # a clipboard manager holds the words now, in our place
        self.words = value  # for ourselves: asking for text() would count as an app that fetched it
        self.setText(value)
        if html:
            self.setHtml(html)
        # Clipboard managers and Windows' clipboard history skip entries marked like this.
        self.setData(PASSING, b"secret")
        marked(self)

    def add(self, more: str) -> None:
        """The clipboard stays as it is, so whoever comes for what was there gets this."""
        self.words += more
        self.setText(self.words)

    def formats(self):
        self.asked = time.monotonic()
        return super().formats()

    def retrieveData(self, mime, type_):
        self.served = time.monotonic()
        if mime not in (PASSING, OURS):  # only clipboard managers look at these, and then they leave the words alone
            self.reads.append(self.served)
        return super().retrieveData(mime, type_)

    def fetched(self) -> str:
        """The text, for an app that has come for it by another way than through Qt."""
        return self.text()


class Copied(threading.Thread):
    """What the user had on the clipboard, collected while the words are being worked out."""

    def __init__(self, read, longest: float = 0.0):
        super().__init__(name="sotto-clipboard", daemon=True)
        self.found: dict[str, bytes] = {}
        self.until = time.monotonic() + CLIPBOARD_S  # nobody waits for it any longer than this
        self.end = max(self.until, time.monotonic() + longest)
        self.read, self.complete, self.late = read, False, False
        self.start()

    def run(self) -> None:
        self.complete = self.read(self.found, self.end)
        self.late = not self.complete and time.monotonic() >= self.end

    @property
    def done(self) -> bool:
        return not self.is_alive() or time.monotonic() > self.until

    def data(self) -> QMimeData:
        return from_formats(dict(self.found))


class Engine(QObject):
    changed = Signal()
    bandsChanged = Signal()
    delivered = Signal()
    wrote = Signal(object, dict)  # the same with the session and what came of it. For what may have gone wrong around it: faults.py
    tapped = Signal()  # the key was only pressed for a moment, and nothing came of it
    raisePill = Signal()
    pressed = Signal(str)  # a key or mouse button went down somewhere while the pill's menu was open
    chooseMicrophone = Signal()  # open that menu at the list of microphones
    tryAgain = Signal(int)  # a dictation in the history that failed: transcribe it now, and paste it
    longRecording = Signal()  # the dictation key plus Space
    takeNotes = Signal(bool)  # the dictation key plus N: write down the window in front. With Shift as well: choose one
    fixLast = Signal()        # the dictation key plus J: put the last text right
    pillMoved = Signal()      # the pill was put away or got back with a key
    escaped = Signal()        # Escape, with no dictation to cancel
    rehearsed = Signal(bool)  # the key was tried before there is a model: was there a voice?
    unready = Signal()  # someone dictated without a model
    wantsModels = Signal()  # to the Models page
    guarded = Signal()  # macOS doesn't let us read what was copied, so the words are typed key by key
    goesOn = Signal(str)  # there was no text box for these words, and somebody wants to go on writing
    _key = Signal(str, float)
    stroke = Signal(str)         # what was pressed while a text is being put right: see retouch.py
    typed = Signal(str, bool)    # our own words have been typed, and whether they stand right after the ones before
    lookedAway = Signal()        # a click, or the next dictation
    closed = Signal()            # somebody closed a message, rather than let it go by itself
    wordsLearned = Signal()
    PASSING = PASSING
    _done = Signal(object, dict)
    _told = Signal(str)
    _not_heard = Signal(list)  # the same, after the key was only tried
    _unheard = Signal(object, list)  # why nobody can be heard, once it's known which microphone that is
    _typed = Signal(bool)  # the last dictation was typed out, key by key
    _by_keys = Signal(object, str, bool)  # the same with one that couldn't be pasted: where, which words, and all of them?
    _swapped = Signal(float)  # the last text was put right where it stands, and when, or 0
    _level = Signal(object, list)
    _micError = Signal(object, str)
    _gone_on = Signal(object)  # a microphone went away, and this source goes on with another
    _now_heard = Signal(object, str)
    _allowed = Signal()  # the desktop lets us press the paste keys from now on

    def __init__(self, config: Config, store: Store, client: Client):
        super().__init__()
        self.config, self.store, self.client = config, store, client
        self.desktop = Desktop()
        self._state = "idle"  # idle | recording | processing | notice
        self._live = self._sure = False  # sound is coming in; it's more than a tap
        self._free = self._editing = self._quiet = self._ending = False
        self._deaf = ""  # why nobody can be heard: "silent" for nothing at all, "quiet" for no voice
        self._trouble = ["Nothing can be heard. Is the microphone on?", "", "Choose a microphone", None]  # what the warning says, more about it, its button, and why it's so, if that's known
        self._mic = ""  # what the last microphone is called
        self._elsewhere = ""  # that another microphone is listening now
        self._late: set[str] = set()  # those that woke up late before
        self._notice = self._action = self._detail = ""
        self._bands = [0.0] * audio.BANDS
        self.recorder: audio.Recorder | None = None
        self.session: Session | None = None
        self.last: Session | None = None  # kept in memory for Undo and Try again
        self.pending: list[Session] = []
        self.outbox: list[tuple[Session, dict]] = []
        self._books: list = []  # what has to be written down about texts that are typed already, or on their way
        self._turn = self._timer(1000, self._flush)
        self._again = self._timer(250, self._flush)
        self._patient, self._patient_at = self._timer(1000, self._look_after, single=False), 0.0
        self._pressed_at = self._started = self._freed = 0.0
        self._caret: Caret | None = None
        self._awake = audio.Awake()
        self._hush = Hush()
        self.records = lambda: False  # is a call or a lecture being recorded?
        self._looking: threading.Thread | None = None
        self._touched = 0.0  # when something was last typed or clicked, by anybody
        microphones.kept_by(self._awake)
        self._pasted_to: dict = {}        # the window that our words went to last
        self._ended: Caret | None = None  # the same, but a click in a terminal doesn't end it: that moves no cursor there
        self._last_id = -1  # of the last dictation in the history, 0 when it isn't kept there, -1 when there is none
        self._last_raw = ""
        self._stop = False  # does what was typed last end a sentence without its full stop?
        self._broke_off = False  # or in the middle of one?
        self.card = None  # to put the last text right: fix.py
        self.rewrites = None  # the list of what can be done with a text, and what is shown afterwards: rewrites.py
        self.on_us = lambda: False  # is the mouse on the pill or a card of ours?
        self._saved: QMimeData | None = None
        self._copied: Copied | None = None
        self.drafting = lambda: False  # is a draft open in the window?
        self._unsaid: tuple[str, str, str] | None = None  # why words were left on the clipboard, and which, without and with the signs of a formatted snippet, for as long as somebody talks
        self._ours: ClipboardText | None = None
        self._also: ClipboardText | None = None  # the same words, as highlighted text
        self._pasting = self._enter_after = self._typing = False
        self._stop_typing = threading.Event()
        self._after_typing = None  # what stopped it, done as soon as it has stopped
        self._heard_at = float("inf")  # when sound last came in
        self._silence = 0     # how long nobody had spoken at the last look, in ms
        self._told.connect(self.tell)
        self._unheard.connect(self._warn)
        self._not_heard.connect(lambda t: self._state == "idle" and self.offer(t[0], t[2], t[3] and t[3].do or self.chooseMicrophone.emit, t[1]))
        self._typed.connect(self._on_typed)
        self._by_keys.connect(self._on_by_keys)
        self._swapped.connect(self._on_swapped)
        self._swap = None  # what to do when that has ended
        self._last_text = ""
        self._styled = "", ""   # a text that is on its way in, and the same as HTML
        self._marked_html = ""  # what was marked when that was last looked at
        self._menu = False  # the pill's menu is open
        self._rehearsing = False
        self._begun: Session | None = None  # the beginning of its text is being typed already
        self._parts: list[str] = []  # what is left of a long text being pasted in pieces
        self.cards = None  # what agents are waiting for: cards.py
        self.asked = None  # called with what is said after the key for asking: asking.py
        self.choosing, self.choose = lambda: False, None  # is a list of places in a chat open there, and what to call with the number of one
        self.lesson = None  # gets each dictation first, and says whether it was for the window: teach.py
        self._offer = None  # what the notice's button does, when it isn't Undo or Try again
        self._spelled = "", "", ""  # a text with a formatted snippet that is on its way in, the same with the signs of Markdown, and what is seen of it where it's formatted
        self._cancelled: Session | None = None  # the last one that was cancelled, until the next one is typed. Never on disk: somebody cancelled it on purpose
        self._recover()

        self._certain = self._timer(SURE_MS, self._settle)
        self._tap = self._timer(DOUBLE_TAP_MS, self._tapped)
        self._clear = self._timer(3500, self._dismiss)
        self._mentions: list[tuple] = []  # what is to be said once the pill is free
        self._mentioned = ""              # and what was said in that way last
        self._saying = self._timer(500, self._next_mention, single=False)
        self._hidden = self._timer(3600_000, self.changed.emit)  # "Hide for an hour" is on while this runs
        self._watch = self._timer(500, self._watchdog, single=False)
        self.giving = self._timer(50, lambda: self.desktop.back_to(self._behind))
        self._behind = 0  # the program that gets the keyboard back then
        self._key.connect(self._on_key)
        self._done.connect(self._on_done)
        self._level.connect(self._on_sound)
        self._micError.connect(self._on_mic_error)
        self._gone_on.connect(self._on_moved)
        self._now_heard.connect(self._say_moved)
        self._allowed.connect(lambda: QTimer.singleShot(600, self.pasteLast))  # once the permission window has gone
        self.last_input = time.monotonic()  # when someone was last here
        QGuiApplication.clipboard().dataChanged.connect(lambda: setattr(self, "_copied", None))
        self.picture = Picture(self)
        self.keys = KeyWatcher(config["hotkey"], self._key.emit)
        self.keys.on_edit = self.stroke.emit
        self.keys.set_ask(config["ask_key"])
        self.keys.set_letters(self._letters())
        self.keys.set_last(config["paste_key"])
        self.keys.set_mouse(config["mouse"])
        self.keys.start()
        self._globe = self._timer(3000, self._quiet_globe)
        if MAC:
            self._globe.start()  # for whoever had chosen Fn before there was this
        if hasattr(self.desktop, "prepare"):
            self.desktop.prepare(config["paste_token"], lambda t: config.set("paste_token", t))

    def _timer(self, ms, fn, single=True) -> QTimer:
        t = QTimer(self, interval=ms, singleShot=single)
        t.timeout.connect(fn)
        return t

    # --- what the UI sees ---------------------------------------------------------------------------
    state = Property(str, lambda s: s._state, notify=changed)
    live = Property(bool, lambda s: s._live, notify=changed)
    quiet = Property(bool, lambda s: s._quiet, notify=changed)
    ending = Property(bool, lambda s: s._ending, notify=changed)  # the last minute has begun
    aside = Property(str, lambda s: "One minute left" if s._ending else s._elsewhere, notify=changed)  # what the card says for a moment while somebody talks
    trouble = Property(list, lambda s: s._trouble[:3], notify=changed)
    editing = Property(bool, lambda s: s._editing, notify=changed)
    asking = Property(bool, lambda s: bool(s.session and s.session.asking), notify=changed)
    free = Property(bool, lambda s: s._free, notify=changed)
    notice = Property(str, lambda s: s._notice, notify=changed)
    detail = Property(str, lambda s: s._detail, notify=changed)
    action = Property(str, lambda s: s._action, notify=changed)
    buttons = Property(bool, lambda s: s._free or bool(getattr(s.keys, "label", "")), notify=changed)  # the pill's own cancel and stop
    hotkeyLabel = Property(str, lambda s: getattr(s.keys, "label", "") or HOTKEYS.get(s.config["hotkey"], s.config["hotkey"]), notify=changed)
    hideLabel = Property(str, lambda s: s._with("hide"), notify=changed)
    fixLabel = Property(str, lambda s: s._with("fix"), notify=changed)  # "" where a letter can't be kept from other apps
    lastLabel = Property(str, lambda s: s.keys.LAST, notify=changed)  # the keys that paste the last dictation again, "" where that isn't possible
    keepsMicrophone = Property(bool, lambda s: microphones.shared(), constant=True)  # can it stay open between dictations?
    keptFor = Property(str, lambda s: "two minutes" if audio.KEEP_S >= 120 else "half a minute", constant=True)
    handsPictures = Property(bool, lambda s: s.picture.possible, constant=True)  # can a new picture go in before the words?
    looksAround = Property(bool, lambda s: hasattr(s.desktop, "around"), constant=True)  # can it see what stands at the cursor?
    replyLabel = Property(str, lambda s: f"{s.keys.REPLY} + {s.hotkeyLabel}" if s.keys.REPLY else "", notify=changed)  # "" where there is no such key
    askLabel = Property(str, lambda s: s.keys.ask_label if hasattr(s.keys, "ask_label") else f"{s.hotkeyLabel} + {s.config['ask_key'].upper()}" if s.config["ask_key"] and s.config["ask_key"] not in s.typedInstead else "", notify=changed)  # "" where there is none
    typedInstead = Property("QVariantMap", lambda s: {letter: f" With {s.hotkeyLabel}, this key writes {sign} on your keyboard, so choose another one here or another dictation key." for letter, sign in s._by_option()[0].items()}, notify=changed)
    optionSigns = Property(str, lambda s: " and ".join(s._by_option()[1][:2]), notify=changed)  # what somebody can only type with the dictation key, because that's Option on a Mac
    idlePill = Property(bool, lambda s: s.config["idle_pill"] and not s._hidden.isActive(), notify=changed)
    hiddenUntil = Property(str, lambda s: time.strftime("%I:%M %p", time.localtime(time.time() + s._hidden.remainingTime() / 1000)).lstrip("0") if s._hidden.isActive() else "", notify=changed)
    bands = Property(list, lambda s: s._bands, notify=bandsChanged)
    rehearsing = Property(bool, lambda s: s._rehearsing, lambda s, on: setattr(s, "_rehearsing", on), notify=changed)  # only the key and microphone

    def _set(self, state: str, notice: str = "", action: str = "", detail: str = "") -> None:
        self._state, self._notice, self._action, self._detail = state, notice, action, detail
        self._offer = None  # offer() sets it right after this
        if state == "idle" and self._unsaid:
            QTimer.singleShot(0, self._overdue)
        log("state", state, own(notice))
        self._clear.stop()
        if state == "notice":
            self._clear.start(8000 if action or detail else 2200 + 45 * len(notice))  # long enough to read
        if state != "idle":
            self.raisePill.emit()
        if state == "processing" and not self._patient.isActive():
            self._patient_at = time.monotonic()
            self._patient.start()
        self.changed.emit()

    def _dismiss(self) -> None:
        self._set("processing" if self.pending else "idle")

    @Slot()
    def dismiss(self) -> None:
        """A message was closed."""
        if self._quiet:  # the one about the microphone. It doesn't come back in this dictation
            self._quiet = False
            return self.changed.emit()
        if self._state == "notice":
            self.last = None
            self.closed.emit()
            self._dismiss()
        return None

    @Slot(bool)
    def menuShown(self, on: bool) -> None:
        self._menu = on
        if not self.recorder:
            self.keys.capture_escape(on)

    @Slot()
    def hideForAnHour(self) -> None:
        self._hidden.start()
        self.offer("Hidden for an hour", "Undo", self.unhide, "You'll still see it while you dictate.")

    @Slot()
    def togglePill(self) -> None:
        """Put the pill away, or get it back. While it's away, it only comes up for as long as you dictate."""
        away = self.idlePill
        self._hidden.stop()
        self.config.update({"idle_pill": not away})
        self.changed.emit()
        self.pillMoved.emit()
        if away and not self.config["hide_told"]:
            self.config.update({"hide_told": True})
            QTimer.singleShot(500, lambda: self.idlePill or self.recorder or self.tell("The pill is out of the way", f"Tap {self.hotkeyLabel} once, and it's back."))  # once it has dropped

    def _tapped(self) -> None:
        """The key was tapped once, and nothing came after it."""
        self.cancel(silent=True)
        self.tapped.emit() if self.idlePill else self.togglePill()

    @Slot()
    def unhide(self) -> None:
        self._hidden.stop()
        self.changed.emit()

    @Slot(bool)
    def linger(self, on: bool) -> None:
        """A message stays for as long as the mouse is on it."""
        if self._state == "notice":
            self._clear.stop() if on else self._clear.start(1500)

    def _on_level(self, bands: list) -> None:
        if bands != self._bands:  # a pause is all zeros, and nothing has to be drawn again for that
            self._bands = bands
            self.bandsChanged.emit()

    def _on_sound(self, session: Session, bands: list) -> None:
        if session is not self.session:
            return  # the end of the one before
        self._on_level(bands)
        self._heard_at = time.monotonic()
        if not self._live and not self._asleep():
            self._live = True
            log("live", round((time.monotonic() - self._started) * 1000), "ms after the key")
            self.changed.emit()
            self._chime()
        self._check_sound()

    def _asleep(self) -> bool:
        """Is it a microphone that is known to wake up late, and hasn't yet? Then the sound that says "go" waits. Others are silent too until somebody speaks, because
        they filter out the noise, so this goes for the known ones only."""
        rec = self.recorder
        return self._which(rec) in self._late and rec.seconds < LATE_S and max(rec.loud, default=-99) <= -85

    # --- keys -----------------------------------------------------------------------------------------
    def _on_key(self, what: str, at: float) -> None:
        self.last_input = at
        active = self.recorder is not None
        if what not in ("other", "click", "shift"):  # how somebody types is nobody's business either
            log("key", what, "recording" if active else "")
        if self._menu:
            self.pressed.emit(what)
        if self._typing and what in ("down", "edit", "reply", "record", "space"):  # held, that key would turn the letters into shortcuts
            self._after_typing = lambda: self._on_key(what, at) if self._held() else None  # it was meant for talking
            return self._stop_typing.set()
        if what == "reply" and active and (self._free or self._tap.isActive()):
            what = "down"
        if what == "reply":
            if not self.cards or self._choosing():  # with a list of places in view, the two keys only wait for its number
                pass
            elif not active:
                self._pressed_at = at
                self._start(free=False, answering=True)
            elif at - self._pressed_at < SHORTCUT_S and not self.session.reply:  # the two keys, in the other order
                self._editing = self.session.editing = False
                self._to_agent(self.session)
                self.changed.emit()
        elif what == "enter":
            if self.cards:
                self.cards.allow()
        elif what == "0":
            if self.cards:
                self.cards.refuse()
        elif what.isdigit() or what in ("next", "previous"):
            if self.rewrites and self.rewrites.isOpen:
                self.rewrites.key(what)
            elif what.isdigit() and self._choosing():
                self.choose(int(what))
            elif self.cards and what.isdigit():
                self.cards.digit(int(what))
        elif what == "down":
            if not active:
                self._pressed_at = at
                self._start(free=False)
            elif self._tap.isActive():  # second tap
                self._tap.stop()
                self._free, self._freed = True, at
                self._settle()
            elif self._free and at - self._freed < WORD_S and not self.session.reply and not self.session.trying:
                self.cancel(silent=True)  # somebody only plays with the key. What the microphone heard of that is its click and our own sounds
            elif self._free or at - self._pressed_at > SHORTCUT_S:  # the second: a release that never came
                self.stop()
        elif what == "edit" and not active:
            self._pressed_at = at
            self._start(free=False, editing=True)
        elif what == "ask":
            if not self.asked:
                pass
            elif not active:
                self._pressed_at = at
                self._start(free=False, prepare=self._to_memory)
            elif not self._free and not self.session.reply and (at - self._pressed_at < SHORTCUT_S or not self.spoke):  # later it's a slip
                self._to_memory(self.session)
                self._certain.stop()
                self._settle()
        elif what == "record":
            self.longRecording.emit()
        elif what == "up":
            if self.rewrites and self.rewrites.isOpen:
                self.rewrites.go()
            elif active and not self._free and not self._tap.isActive():
                if self.session.asking and at - self._pressed_at < SHORTCUT_S and not self.spoke:  # both keys were only tapped: listen without them
                    self._free = True
                    self._settle()
                elif at - self._pressed_at < TAP_S:
                    self._certain.stop()
                    self._tap.start()
                else:
                    self.stop()
        elif what == "pasted":
            self.picture.pasted()
        elif what == "shift":
            if active and not self._free and not self._tap.isActive() and at - self._pressed_at < 0.6 and not self.session.asking:  # Shift may be on the way to the ?
                self._editing = self.session.editing = True
                log("with Shift, so it's an edit")
                self.changed.emit()
        elif what == "escape" and self._typing:
            self._stop_typing.set()
        elif what == "escape" and self.rewrites and self.rewrites.stop():
            pass
        elif what == "escape":
            if active and self.cards and self.cards._talking and not self.spoke:
                self.cards.later()  # nothing was said yet, so this is about the card
            elif active or self.cards and self.cards.sending:  # a dictation, or a message that is about to go to an agent
                self.cancel()
            else:
                self.escaped.emit()
        elif what == "last":
            if active and not self._free and at - self._pressed_at < SHORTCUT_S:  # the dictation key was one of the keys for it
                self.cancel(silent=True)
            self.pasteLast()
        elif what == "space":
            self.cancel(silent=True)
            self.longRecording.emit()
        elif what in ("notes", "choose"):
            self.cancel(silent=True)
            self.takeNotes.emit(what == "choose")
        elif what == "fix":
            self.cancel(silent=True)
            self.fixLast.emit()
        elif what == "hide":
            if not self.spoke:  # in the middle of a sentence, that goes on
                self.cancel(silent=True)
            self.togglePill()
        elif what == "rewrite":
            if self.rewrites:
                self.rewrites.key(what, at - self._pressed_at)
        else:
            if not (self.on_us() if what == "click" else self.card and self.card.active):  # on the card, nothing happens to the text
                self._moved(what == "click")
            # Hotkey plus another key is an ordinary shortcut, not dictation.
            if what == "other" and active and not self._free and at - self._pressed_at < SHORTCUT_S and (self.config["hotkey"].endswith("_R") or self.config["hotkey"] in ("Fn", "Caps_Lock", "Control_Super")) \
                    and not self.keys.mouse_held():
                log("another key, so it's a shortcut")
                self.cancel(silent=True)

    def _held(self) -> bool:
        """Is the dictation key down, or the mouse button that does the same?"""
        return bool(self.keys.mouse_held() or self.desktop.key_down(self.config["hotkey"]))

    @property
    def spoke(self) -> bool:
        """Has somebody said something into this recording? The click of the key and our own sound are loud enough to look like it, so somebody who took their time
        with the second key of a shortcut was taken for talking."""
        rec, session = self.recorder, self.session
        if not rec or not rec.vad.spoke:
            return False
        if session.pcm and not session.reply:  # a whole piece is finished already. Somebody who thinks about a question may have been silent for as long as that
            return True
        with suppress(Exception):
            return any(audio.voice(pcm, sounds.bands(self.config["sound"])) for pcm in (*session.pcm, rec.so_far))
        return True

    def _asked(self) -> bool:
        """Is a question asked hands-free over? After a pause, if there was a voice before it: a click or our own sound isn't one. Looked at once in each pause, because that takes a moment."""
        vad, before = self.recorder.vad, self._silence
        self._silence = vad.quiet_ms
        return vad.spoke and self._silence > ASKED_MS and not ASKED_MS < before <= self._silence and self.spoke

    def _watchdog(self) -> None:
        if not self.recorder:
            return
        self._check_sound()
        talking = time.monotonic() - self._started
        if talking > (MAX_MINUTES - 1) * 60 and not self._ending:
            self._ending = True
            sounds.play("start", self.config["sound"])
            self.changed.emit()
        if talking > MAX_MINUTES * 60:
            self.session.remark = f"That was {MAX_MINUTES} minutes, the most in one go. Just go on in a new one"
            self.stop()
        elif self._free and self.session.asking and self._asked():
            self.stop()
        elif not self._free and not self._tap.isActive() and not self._held():
            self.stop()  # the release was missed
            self.keys.set_hotkey(self.config["hotkey"])  # and the watcher must not think it's still held

    def _check_sound(self) -> None:
        """A microphone that gives nothing at all is noticed at once, and one that hears nobody after a while. Either way the warning goes as soon as that's over."""
        rec, session = self.recorder, self.session
        if not rec or self._state != "recording":
            return
        which = self._which(rec)
        silent = rec.muted and (rec.seconds > LATE_S or which not in self._late)
        deaf = "gone" if time.monotonic() - self._heard_at > GONE_S else "silent" if silent else "quiet" if rec.seconds > QUIET_S and not rec.vad.spoke else ""
        if deaf == self._deaf:
            return
        if self._deaf == "silent" and not rec.muted and rec.seconds < LATE_S + 0.5:
            self._late.add(which)  # next time, give it that long
        self._deaf = deaf
        log("deaf", deaf)
        if deaf:  # finding out what it's called can take a moment
            threading.Thread(target=lambda: self._unheard.emit(session, self._explain(rec, deaf)), daemon=True).start()
        elif self._quiet:
            self._quiet = False
            self.changed.emit()

    def _which(self, rec: audio.Recorder) -> str:
        return (getattr(rec.source, "mic", "") or "") + rec.source.name

    def _name(self, source: audio.Later) -> str:
        if source.name or not LINUX or self.config["mic_command"]:
            return source.name
        return microphones.called(next(iter(microphones.order(self.config)), "") if source.mic is None else source.mic)

    def _why(self, rec: audio.Recorder, silent: bool = True) -> faults.Fault | None:
        """Not in this thread: the sound system is asked."""
        mic = getattr(rec.source, "mic", None)
        return None if self.config["mic_command"] else faults.microphone(microphones.likely(microphones.order(self.config)) if mic is None else mic, rec.source.name, silent)

    def _explain(self, rec: audio.Recorder, deaf: str) -> list:
        if deaf != "gone" and (fault := self._why(rec, deaf == "silent")):
            return [*fault[:3], fault]
        name = rec.source.name if deaf == "gone" else self._name(rec.source)  # a sound system that hangs wouldn't answer that either, and nobody should wait for it
        detail = f"Listening to {name}" if name else ""
        if deaf == "gone" and rec.total:  # without the button, which would throw away what was said until then
            return ["No more sound comes from the microphone", detail, "", None]
        return [{"silent": "The microphone is silent", "gone": "The microphone isn't ready yet"}.get(deaf, "Nothing can be heard. Is the microphone on?"), detail, "Choose a microphone", None]

    def _warn(self, session: Session, trouble: list) -> None:
        if session is self.session and self._deaf:
            self._trouble, self._quiet = trouble, True
            self.changed.emit()

    # --- recording --------------------------------------------------------------------------------------
    def listen(self, folder: str, reply, asking: bool = False) -> bool:
        """Hands-free dictation whose text goes to `reply` rather than to the focused app. False if the microphone is in use.
        With `asking`, it's a question about what was said before."""
        if self.recorder or self._typing:
            return False

        def prepare(s: Session) -> None:
            self._to_agent(s, (reply, folder))
            if asking:
                s.asking, s.category, s.style = True, "other", "formal"
        self._start(free=True, prepare=prepare)
        return self.recorder is not None

    def answer_hands_free(self) -> None:
        """Answer the card in front without holding a key."""
        if not self.recorder:
            self._start(free=True, answering=True)

    def _to_agent(self, session: Session, to: tuple | None = None) -> None:
        """What is said goes to an agent or a program, never to the focused app."""
        session.reply, session.folder = to or self.cards.begin()
        session.about = "" if to else self.cards.question
        session.category, session.style, session.press_enter = "prompts", self.config["styles"]["prompts"], False

    def _choosing(self) -> bool:
        return bool(self.cards and self.cards.covered() and self.choosing())

    def ask_hands_free(self) -> None:
        """Ask about what was said, without holding a key."""
        if not self.recorder:
            self._start(free=True, prepare=self._to_memory)

    def _to_memory(self, session: Session) -> None:
        """What is said is a question about what was said before."""
        self._editing = session.editing = session.press_enter = False
        session.reply, session.asking, session.category, session.style = self.asked(), True, "other", "formal"

    def _new_session(self, target: dict | None, editing: bool = False) -> Session:
        learned = (self.store.habits(), self.store.earlier()) if self.config["overnight"] else ()
        session = Session(self.client, target, self.store.personal(), self.store.snippets(), self._done.emit, editing, *learned)
        if session.category in ("chat", "work", "email"):
            elsewhere = self.config["llm_source"] == "server" and not providers.is_local(self.config["llm_url"])
            session.know(learn.names_in(session.target.get("title", ""), self.config["name"], session.target["class"]), elsewhere)
        session.may_begin = bool((target or {}).get("terminal")) and not editing
        session.called = self.rewrites.called if self.rewrites else session.called
        session.takes_files = lambda: route.takes_files(self.desktop, session.target)
        return session

    def _start(self, free: bool, editing: bool = False, answering: bool = False, prepare=lambda session: None) -> None:
        if self._typing:  # from the pill or a command
            self._after_typing = (lambda: self._start(free, editing, answering, prepare)) if free else None
            return self._stop_typing.set()
        self._free = free
        self._started = time.monotonic()
        self._heard_at, self._silence = self._started + BEGINS_S, 0
        self._editing = editing or not free and not answering and self.config["hotkey"] != "Shift_R" and self.desktop.shift_down()
        self._live = self._sure = False
        self._on_level([0.0] * audio.BANDS)
        self._set("recording")  # at once, with dim dots until sound comes in
        self.lookedAway.emit()
        session = self._new_session(self.card.target if self.card and self.card.active else self.desktop.focused(), self._editing)
        if session.target and hasattr(self.desktop, "ping") and (awake := self.desktop.ping(session.target)):  # does it answer? Good to know when it's busy later
            QTimer.singleShot(500, lambda: awake(last=True))
        (self._to_agent if answering else prepare)(session)
        session.trying = trying = self._rehearsing
        if self.config["history"] and not self._editing and not trying:
            session.spool = self._untranscribed() / f"live-{time.time_ns()}.pcm"
        rec = audio.Recorder(self._microphone(self._started), lambda pcm: session.pcm.append(pcm) if trying else session.feed(pcm, rec.said_all, rec.pause),
                             lambda bands: self._level.emit(session, bands), lambda why: self._mic_gone(rec, session, why), spool=session.spool, on_look=session.look if self.client.peeks and not trying else None, soon=self.client.short_pieces)
        self.recorder, self.session, self.last = rec, session, None
        rec.start()
        if not trying:
            session.start()
        self._watch.start()
        self._settle() if free else self._certain.start()

    def _microphone(self, since: float) -> audio.Later:
        wanted, command = microphones.order(self.config), self.config["mic_command"]
        if command:
            return audio.Later(lambda: audio.open_source([], command))
        if not microphones.shared():
            return audio.Later(lambda: audio.open_source(wanted), self._gone_on.emit)

        def keep() -> bool:
            return self.config["mic_ready"] and not microphones.wireless(source.mic or "")
        source = audio.Later(lambda: self._awake.take(lambda: microphones.pick(wanted), lambda: audio.open_source(wanted), since, keep), self._gone_on.emit)
        return source

    def _on_moved(self, source: audio.Later) -> None:
        """The microphone went away while somebody was talking, and the next one listens now."""
        if self.recorder and self.recorder.source is source:
            session = self.session
            threading.Thread(target=lambda: self._now_heard.emit(session, self._name(source)), daemon=True).start()

    def _say_moved(self, session: Session, name: str) -> None:
        if session is self.session and name:
            self._elsewhere = f"Now listening to {name}"
            self.changed.emit()
            QTimer.singleShot(MOVED_MS, self._moved_said)

    def _moved_said(self) -> None:
        if self._elsewhere:
            self._elsewhere = ""
            self.changed.emit()

    def _settle(self) -> None:
        """This is a dictation, not a tap or a shortcut."""
        if self.recorder and not self._sure:
            if self.config["stt_source"] == "builtin" and not self.session.trying and not localstt.installed(self.config["stt_local"]):
                self.cancel(silent=True)
                return self.unready.emit()
            self._sure = True
            self.keys.capture_escape(True)
            self._chime()
            self._look_at_clipboard()  # a big picture takes a while, and now there's time for it
        self.changed.emit()
        self._flush()  # with the key up, what was said before this can be typed

    def _chime(self) -> None:
        if self._live and self._sure:  # whichever comes last. By then it's safe to talk
            sounds.play("start", self.config["sound"])
            if self.config["hush"] and not self.records():  # what is recorded of the computer would be silent, too
                self._hush.begin(self.session, HUSH_S if self.config["sound"] != "off" else 0)

    def _end_recording(self, sound: str = "off") -> tuple[audio.Recorder, Session]:
        """`sound`: the one to play."""
        rec, session = self.recorder, self.session
        if self._hush.wanted_by(session):  # the last syllable is still being recorded
            QTimer.singleShot(TAIL_MS + 40, lambda: self._hush.end(session, lambda: sounds.play("stop", sound)))
        else:
            sounds.play("stop", sound)
        self.recorder = self.session = None
        self._free = self._editing = self._quiet = self._live = self._ending = False
        self._deaf = self._elsewhere = ""
        for t in (self._certain, self._tap, self._watch):
            t.stop()
        self.keys.capture_escape(bool(self.cards and self.cards.sending))
        if self.rewrites:
            self.rewrites.shut()
        return rec, session

    @Slot()
    def toggle(self) -> None:
        """The pill was clicked, or `librewispr toggle` was run."""
        self.stop() if self.recorder else self._start(free=True)

    @Slot()
    def stop(self) -> None:
        if not self.recorder:
            return
        if self.session.trying:
            heard, rec = self.spoke, self.recorder
            self.cancel(silent=True)
            if not heard:
                threading.Thread(target=lambda: self._not_heard.emit(self._explain(rec, "quiet" if rec.total and not rec.muted else "silent")), daemon=True).start()
            return self.rehearsed.emit(heard)
        released = time.monotonic()
        rec, session = self._end_recording(self.config["sound"])
        self.pending.append(session)
        self._set("processing")
        self._look_around(session)
        self._look_at_clipboard()
        if session.editing:
            self._read_selection(session)
        self._flush()  # what was said before this and had to wait for the key
        self._begin(session)

        def finish():
            tail = rec.stop()
            log(f"loudness before and after the key: {rec.around(up)}", keep=False)
            if rec.muted or not rec.total:
                self._mic = self._name(rec.source)
                session.abandon()
                session.fault = self._why(rec) if rec.total else None
                self._done.emit(session, {"error": session.fault.said if session.fault else "Your microphone is muted" if rec.total else "The microphone wasn't ready yet", "final": True, "mic": rec.total > 0})
            else:
                session.finish(tail, released, rec.said_all, rec.pause)
        over, up = rec.over, len(rec.loud)
        if not over:
            session.closing = True
            rec.look()
        QTimer.singleShot(0 if over else TAIL_MS, lambda: threading.Thread(target=finish, daemon=True).start())

    @Slot()
    def cancel(self, silent: bool = False) -> None:
        if not self.recorder:
            return self.cards.stop() if self.cards else None
        rec, session = self._end_recording()
        if not session.trying:
            session.abandon()
        if session.reply:
            session.reply({"error": "Cancelled"})
            silent = True
        seconds = rec.seconds

        def finish():
            session.pcm.append(rec.stop())
            self._drop_spool(session)
        threading.Thread(target=finish, daemon=True).start()
        if silent or seconds < 1 or session.trying:
            self._dismiss()
        else:
            self.last = self._cancelled = session
            self._set("notice", "Cancelled", "Undo")
            if seconds > 30:  # a slip of the finger would cost more here
                self._clear.start(20_000)
        self._flush()

    @Slot()
    def act(self) -> None:
        """The notice's button: Undo a cancel, or Try again after a failure. Both reprocess the audio. Or the one of the warning while recording."""
        if self._quiet:
            fault = self._trouble[3]
            if not fault or not fault.goes_on:
                self.cancel(silent=True)
            return (fault and fault.do or self.chooseMicrophone.emit)()
        if self._offer:
            offer, self._offer = self._offer, None
            self._dismiss()
            return offer()
        old, self.last = self.last, None
        if not old:
            return self._dismiss()
        self._cancelled = None
        session = self._new_session(old.target, old.editing)
        session.kept, session.spool, session.sent, session.sent_to, session.may_begin, session.order = old.kept, old.spool, old.sent, old.sent_to, False, old.order
        session.then, session.latest, session.others, session.marked_in, session.marked_at, session.called = old.then, old.latest, old.others, old.marked_in, old.marked_at, old.called
        if old.editing and not old.selected.is_set():  # it was cancelled before anybody had looked at what is highlighted
            self._read_selection(session)
        else:
            session.selection, session.html = old.selection, old.html
            session.selected.set()
        self.pending.append(session)
        session.start()
        pcm, begun = b"".join(old.pcm), time.monotonic()

        def once_more() -> None:
            """In parts, as while it was being said. As a whole, ten minutes looked like one that hangs on a slow computer, because nothing was done until all of it was heard."""
            *parts, last = audio.split(pcm)
            for part in parts:
                session.feed(part)
            session.finish(last, begun)
        threading.Thread(target=once_more, daemon=True).start() if len(pcm) > 45 * audio.RATE * 2 else once_more()  # cutting takes a moment, and shorter ones stay whole
        self._set("processing")

    def rewrite(self, saved: redo.Saved, last=None) -> Session | None:
        """Do with the text that is marked what somebody has saved for it, such as "Shorter". Like editing by voice, only that nobody has to say it.
        last: what was rewritten just now (rewrites.Last), and is wanted in other words."""
        if self.recorder:
            return None
        session = self._new_session(self.desktop.focused(), editing=True)
        session.order, session.latest, session.released = saved, self.latest(), time.monotonic()
        self.pending.append(session)
        self._set("processing")
        if last:
            old = last.session
            session.selection, session.html, session.marked_in, session.marked_at = old.selection, old.html, old.marked_in, old.marked_at
            session.latest, session.others = last.before if last.ours else "", [*last.others, last.after][-3:]
            session.selected.set()
        session.start()

        def read(waited: int = 0) -> None:  # with the dictation key still down, copying would be another shortcut
            if waited < 3000 and self._held():
                return QTimer.singleShot(15, lambda: read(waited + 15))
            self._read_selection(session)
        if not last:
            read()
        return session

    def latest(self) -> str:
        """What was typed last, if it can surely be replaced where it stands: nobody has typed or clicked since, and it isn't long ago."""
        c = self._caret
        if not c or time.monotonic() - c.at > LATEST_S or not self.in_front(c.target):
            return ""
        words = c.text.strip().removeprefix(". ")
        return words if ours.box(c.target) or getattr(self.desktop, "swap", None) and can_reach(c.target, words) else ""

    def can_take_back(self, target: dict) -> bool:
        return bool(ours.box(target)) or hasattr(self.desktop, "undo") and has_undo(target)

    def take_back(self, caret: Caret) -> bool:
        """Press the undo of the program in front, once. Only if our words were the last thing that happened there, and only in one where these keys mean that."""
        if self._caret is not caret or self._pasting or self._typing or self.recorder or not self.can_take_back(caret.target) or not self.in_front(caret.target):
            return False
        if box := ours.box(caret.target):
            ours.undo(box)
        else:
            self.keys.ignore_for(0.25)
            self.desktop.undo(caret.target)
        self._caret = self._ended = None
        return True

    def _mic_gone(self, rec: audio.Recorder, session: Session, message: str) -> None:
        """In the recorder's thread, so finding out why keeps nobody waiting."""
        session.fault = self._why(rec) if rec.seconds < 1 else None
        self._micError.emit(session, message)

    def _on_mic_error(self, session: Session, message: str) -> None:
        if session is not self.session:
            return
        rec, session = self._end_recording()
        if short := rec.seconds < 1 or session.trying:
            if not session.trying:
                session.abandon()
            if session.reply:
                session.reply({"error": message})
            self._flush()  # what was said before this may have been waiting for it to end
            self._mic = rec.source.name
            self._ask_for_mic(message, session.fault)
        else:
            session.remark = f"{message}. This is what it heard"  # keep what was said up to then
            self.pending.append(session)
            self._set("processing")
            if session.editing:
                self._read_selection(session)
            self._flush()

        def finish():  # letting go of a device that has vanished can take a while
            tail = rec.stop()
            self._drop_spool(session) if short else session.finish(tail, time.monotonic())
        threading.Thread(target=finish, daemon=True).start()

    def _ask_for_mic(self, message: str, fault: faults.Fault | None = None) -> None:
        if fault:
            return self.offer(fault.said, fault.button, fault.do or self.chooseMicrophone.emit, fault.detail)
        return self.offer(message, "Choose a microphone", self.chooseMicrophone.emit, self._mic)

    # --- results ------------------------------------------------------------------------------------------
    def _begin(self, session: Session) -> None:
        """The key was let go after a long dictation: nearly all of it is ready, so it goes into the terminal at once, and the last sentence
        follows. Only into the window it began in, and only if nothing else is going on."""
        target, done = self.desktop.focused(), session.so_far()
        if not done or self.pending != [session] or self.outbox or self._pasting or self._typing or self.recorder or self.card and self.card.active or session.reply \
                or not target or not target.get("terminal") or target.get("window") != session.target.get("window"):
            return
        if self.desktop.clicked():
            self._moved(True)
        session.sent, session.sent_to, self._begun, self._stop, self._broke_off, self._enter_after = done, target.get("window"), session, False, False, False
        self._paste(self._spaced(done, target), target, picture=self.picture.waiting())

    def _not_begun(self, left: str) -> None:
        """The beginning couldn't be typed to its end, so what is left of it is still to come."""
        if self._begun:
            sent = self._begun.sent
            self._begun.sent, self._begun = sent[:max(0, len(sent) - len(left))], None

    def _gap(self) -> int:
        """How long to wait before the next part goes on the clipboard, counted from the last key press. Apps then get SETTLE_MS more to notice it."""
        since = time.monotonic() - self._caret.at if self._caret else 1
        return max(0, round(PART_MS - SETTLE_MS - since * 1000))

    def _look_around(self, session: Session) -> None:
        """What stands before and after the cursor. In another thread, because the program may be busy: then nobody waits for it, and the words are typed as they are."""
        look, target = getattr(self.desktop, "around", None), session.target
        if not look or not self.config["fit"] or session.editing or session.reply or not target.get("window") or ours.window(target) or target.get("terminal") or target.get("parts") or self._looking and self._looking.is_alive():
            return

        def work() -> None:
            begun = time.monotonic()
            with suppress(Exception):  # the programs of others answer in every possible way
                if there := look():
                    session.place = Place(*there, begun, target["window"])
            log(f"looked around the cursor: {'an answer' if session.place else 'nothing'} after {(time.monotonic() - begun) * 1000:.0f} ms")
        self._looking = threading.Thread(target=work, name="sotto-look", daemon=True)
        self._looking.start()

    def _placed(self, session: Session, result: dict, target: dict) -> str:
        """The words as they fit into the text at the cursor. What that is, is known from the program in front, if nothing was typed or clicked since it was asked, or else
        from our own last words, if the cursor is still behind them."""
        out, place, last = result["text"], session.place, self._ended
        alone = self._spaced(out, target)
        if box := ours.box(target):
            place = Place(*ours.around(box), math.inf, target.get("window"))  # it's what is there now. The clock of Windows only ticks 64 times a second, and may not have moved since the last words
            if not self.config["fit"]:  # only a space, if one is needed
                return alone if alone != out or fitting(out, *place[:3])[:1] != " " else f" {out}"
        start, end = out[:len(out) - len(out.lstrip())], out[len(out.rstrip()):]
        lead, before, after, marked = alone[:len(alone) - len(out)], "", "", ""
        if place and place.at > self._touched and place.window == target.get("window"):
            before, after, marked = place[:3]
            typed, there = (re.sub(r"\W", "", x)[-12:] for x in (last.text if last else "", before))
            if not typed or not there.endswith(typed):
                lead = ""  # they are gone, such as after sending them with the mouse
            if after.partition("\n")[0].strip():
                self._stop = False  # it goes on behind these words
        elif lead and last.broke_off:
            before = last.text
        else:
            return alone
        own = {t.word.lower() for t in session.personal.terms if t.word[:1].isupper()}
        fits = fitting(out, "" if "\n" in start else before, "" if "\n" in end else after, marked, own, follows=bool(lead) and not last.broke_off)
        if fits.strip() != out.strip():
            result["text"] = self._last_text = fits.strip()  # what is there now. Whoever puts it right has to know
        return (start or lead) + (fits.lstrip() if start or lead else fits) + end

    def _spaced(self, out: str, target: dict) -> str:
        """Straight after our own text, a space is needed. Where the app can't be known (Wayland), only trust that for a moment."""
        end = self._ended
        if end and (end.app, end.target.get("window")) == (target["class"], target.get("window")) and time.monotonic() - end.at < (THINKS_S if target["class"] else 12):
            if end.text[-1:].isspace() or out[:1].isspace() or without_spaces(end.text[-1:] + out[:1]):
                return out
            return (". " if end.stop and end.text[-1:] not in ".,;:!?\u2026" and (out[:1].isalnum() or out[:1] in "\"'(\u201c\u2018") else " ") + out
        return out

    def still_there(self, text: str, whole: bool = False) -> None:
        """A word was put right, and the cursor is at the end of our own words again. If none of them are left, the next ones begin anew. whole: their end is as it was,
        so the full stop that may be missing there still is."""
        if last := self._pasted_to:
            self._ended = Caret(last["class"], time.monotonic(), text, last, self._stop and whole, self._broke_off and whole) if text.strip() else None

    def _moved(self, by_click: bool) -> None:
        """Somebody typed or clicked, so the cursor may be somewhere else now."""
        if by_click and self.on_us():  # on Windows, clicks on the pill are among those that are asked for
            return
        self._caret, self._touched = None, time.monotonic()
        if self.rewrites:
            self.rewrites.close()  # what it offers can't be done any more
        if not (by_click and self._ended and (self._ended.target.get("terminal") or self._ended.target.get("parts"))):  # Windows Terminal and those on a Mac are only known by the second
            self._ended = None
            if by_click:
                self.lookedAway.emit()

    def _follow_up(self, session: Session, out: str, target: dict) -> bool:
        """The end of a text whose beginning is there already. False if that can't be."""
        if not out.startswith(session.sent) or target.get("window") != session.sent_to:
            self._leave(out, "The window changed, so the end is missing there. All of it is copied" if out.startswith(session.sent) else "The end is missing. All of it is copied")
            return False
        rest = out[len(session.sent):]
        self._pasting = True
        QTimer.singleShot(self._gap(), lambda: self._paste(rest, target) if rest.strip() else self._finish(target, self._over))  # nothing is left if the last sentence was taken back
        return True

    def _on_done(self, session: Session, result: dict) -> None:
        if session not in self.pending:
            return
        self.pending.remove(session)
        session.ready = time.monotonic()
        self.outbox.append((session, result))
        self._flush()

    def _look_after(self) -> None:
        """Nothing may hang for good: a dictation that doesn't get any further is given up, and those behind it have all their time again."""
        now, before = time.monotonic(), self._patient_at
        self._patient_at = now
        if not self.pending:
            return self._patient.stop()
        for s in self.pending:
            if not s.since or now - before > 10 or self.client.loading:  # the computer was asleep, or a model is being loaded, which has limits of its own
                s.since = now
        for s in list(self.pending):
            patience = WRITES_ANEW_S if s.editing or s.then else HANGS_S + min(PART_S, s.seconds) + (60 if self.config["stt_source"] != "builtin" else 0)
            if now - max(s.since, s.moved, s.released) > patience:
                self._give_up(s)
                for other in self.pending:
                    other.since = now
        return None

    def _give_up(self, session: Session) -> None:
        log("a dictation gets no further, while", session.doing or "something else")
        hearing, session.abandoned = session.doing == "hearing", True
        session.halt.set()

        def let_go() -> None:  # not here, because whoever hangs may hold what this needs
            if hearing:
                self.client.unblock()
            session.abandon()
        threading.Thread(target=let_go, daemon=True).start()
        if not session.released and session.spool:  # the microphone hasn't come to an end either, so the last piece is only on the disk
            with suppress(OSError):
                sound = session.spool.read_bytes()
                if len(sound) > sum(map(len, session.pcm)):
                    session.pcm, session.seconds = [sound[:len(sound) & ~1]], len(sound) / (audio.RATE * 2)
        self._on_done(session, {"error": "That took too long"})

    def _flush(self) -> None:
        """The one place that hands texts out. To be called whenever something ends that they may have been waiting for."""
        # Don't paste into the middle of the next dictation while its key is held down.
        if self.recorder and not self._free:
            return
        while not self._pasting and not self._typing and (ready := self._next()):  # one paste at a time: they share the clipboard
            self._deliver(*ready)
        if not self._pasting and not self._typing:
            self.write_down()

    def _next(self) -> tuple[Session, dict] | None:
        """Whose turn it is: texts are typed in the order in which they were said, also if a later one is ready first. But not for ever, because the one before it may hang."""
        self._turn.stop()
        if not self.outbox:
            return None
        first = min(self.outbox, key=lambda o: (not o[0].reply, o[0].ticket))  # an agent that waits for an answer has nothing to do with the others
        before = [] if first[0].reply else [s for s in self.pending if not s.reply and s.ticket < first[0].ticket]
        left = TURN_S - (time.monotonic() - first[0].ready)
        if before and (left > 0 or any(s.sent for s in before)):  # with its beginning in the window already, nothing else may come in between
            self._turn.start(max(50, round(left * 1000)))
            return None
        self.outbox.remove(first)
        return first

    def _deliver(self, session: Session, result: dict) -> None:
        """Type it, or say why not. What has to be written down about it comes afterwards: a disk can be busy for a second, and nobody should wait for that."""
        def show(state, *a):
            if not self.recorder:
                self._set("processing" if state == "idle" and self.pending else state, *a)

        if (waited := time.monotonic() - session.ready) > 0.05:
            log(f"its turn after {waited * 1000:.0f} ms")
        only_sound = session, None, "", 0
        if session.reply:
            if session.asking:
                self._books.append(only_sound)  # or the next search would find the question
            elif "error" in result and not result.get("final"):
                self._keep_failed(session, result["error"])
            else:
                self._books.append((session, result, "", 0) if result.get("text", "").strip() else only_sound)
            show("notice", session.remark) if session.remark else show("idle")  # first, because the answer may have something to show
            return session.reply({"error": result["error"]} if "error" in result else {"text": result["text"].strip()})
        if self.lesson and self.lesson(session, result):
            self._books.append(only_sound)
            return show("idle")
        if "error" in result:
            if result.get("final"):
                self._books.append(only_sound)
                if self.rewrites and (session.order or result.get("why")):
                    return self.rewrites.failed(session, result)
                return self._ask_for_mic(result["error"], session.fault) if result.get("mic") else show("notice", result["error"])
            self.last = session
            self._keep_failed(session, result["error"])
            return show("notice", result["error"], "Try again", self._where_it_is(session))
        out = result["text"]
        if not out.strip():
            if session.talked and session.seconds >= LONG_S and not result["raw"].strip() and not result.get("enter"):
                self.last = session
                self._keep_failed(session, "Nothing was recognized")
                return show("notice", "Didn't catch that", "Try again", self._where_it_is(session))
            self._books.append(only_sound)
            if result.get("enter"):
                self.keys.ignore_for(0.25)
                self.desktop.press_enter()
                return show("idle")
            if session.talked is False and session.seconds < SLIP_S:
                show("idle")  # nobody said anything, so there's nothing to say about it
                return self.tapped.emit()
            return show("notice", "Didn't catch that")
        if self.card and self.card.say(out):  # it's part of a correction, not a text of its own
            self._books.append(only_sound)
            if result.get("enter"):
                self.desktop.press_enter()
            return show("idle")
        target, self._cancelled = self.desktop.focused(), None
        edit = result.get("edit", False)
        if edit and out.strip() == result.get("before", "").strip():
            self._books.append(only_sound)
            return show("notice", "Nothing to change here")
        if session.others and self.rewrites and not result.get("there"):
            return self.rewrites.replace(session, result)
        if edit and target and session.marked_at and session.selection.strip() and not result.get("there") and self._disturbed(session, target):
            return self._look_again(session, result)
        self._last_text, self._last_id, self._last_raw = out, 0, "" if edit else result["raw"]
        self._books.append((session, result, (target or {}).get("class", ""), round((time.monotonic() - session.released) * 1000)))
        if target is None:
            return self._leave(out)
        if self.desktop.clicked():
            self._moved(True)
        same = not edit and "saved" not in result
        self._stop, self._enter_after = same and stop_left_out(result["raw"], out), result.get("enter", False)
        self._broke_off = same and bool(re.search(r"[\w,;][\"')\u2019\u201d]*$", result["raw"].rstrip()))
        self._styled = out, result.get("html", "")
        if self.rewrites and result.get("before"):
            self.rewrites.typing(session, result)
        if session.sent:
            if not self._follow_up(session, out, target):
                return
        elif result.get("latest"):
            self.correct(result.get("was", result["before"]).strip(), out.strip(), lambda ok: self.rewrites.typed(out) if ok else self._leave(out, "Your text isn't where it was any more, so the new one is copied"))()
        else:
            self._paste(out if edit else self._placed(session, result, target), target, picture=not edit and self.picture.waiting())
        if session.remark:
            show("notice", session.remark)
        elif self._ours:  # otherwise it's still to come
            show("idle")

    def _disturbed(self, session: Session, target: dict) -> bool:
        """May something else be marked now than what was read, or nothing? Somebody may have clicked, typed, or gone to another window. On Wayland nobody knows, and in a terminal
        it doesn't matter, because there the new text is typed at the prompt."""
        return not self.in_front({"window": session.marked_in}) or not target.get("terminal") and (self._touched > session.marked_at or hasattr(self.desktop, "prepare"))

    def _look_again(self, session: Session, result: dict) -> None:
        """Only what was read may be replaced. In doubt the new text is on the clipboard."""
        def seen(value: str) -> None:
            if value == session.selection:
                result["there"] = True
                self.outbox.insert(0, (session, result))
                QTimer.singleShot(0, self._flush)
            else:
                self._books.append((session, result, "", round((time.monotonic() - session.released) * 1000)))
                self._last_text, self._last_id, self._last_raw = result["text"], 0, ""
                self._leave(result["text"], "Your text isn't marked any more, so the new one is copied")
        self._look_at_marked(seen) if self.in_front({"window": session.marked_in}) else seen("")

    def write_down(self) -> None:
        """What was said, into the history."""
        while self._books:
            entry = self._books.pop(0)
            if not self._remember(*entry):
                self._books.insert(0, entry)
                return self._again.start()  # something else is writing there at this moment

    def _remember(self, session: Session, result: dict | None, app: str, latency: int) -> bool:
        """The sound on the disk is only deleted once the words are safe. Without a result there are none. False: try again later."""
        if result:
            edit, kept = result.get("edit", False), 0
            try:
                with self.store.in_a_hurry():
                    kept = self.store.add(result["raw"], result["text"], app, session.seconds, latency, result["polished"], self.config["history"],
                                          session.project.folder if session.project and not session.guess else "", session.category, "" if edit else result.get("plain", ""), session.about)
            except sqlite3.Error as e:
                why = getattr(e, "sqlite_errorname", "")
                if why.startswith(("SQLITE_BUSY", "SQLITE_LOCKED")):
                    return False
                log("history:", why or type(e).__name__)
                if self.config["history"] and self._state != "notice":
                    self.tell("The disk is full, so this isn't in your history" if "FULL" in why or "IOERR" in why else "This couldn't be put into your history")
            session.entry = kept
            if self._last_text is result["text"]:
                self._last_id = kept
            if self.config["learn"] and not edit and not session.reply:
                with suppress(sqlite3.Error):
                    self.store.learn_use(result["text"])
        self._drop_failed(session)
        self._drop_spool(session)
        if result:
            self.last_input = time.monotonic()
            self.delivered.emit()
            self.wrote.emit(session, result)
        return True

    def _keep_failed(self, session: Session, why: str) -> None:
        """Nothing said should get lost: keep the sound, so it can be tried again from the history, even tomorrow."""
        if not session.kept and not session.editing and self.config["history"]:
            path = self._untranscribed() / f"{time.time_ns()}.wav"
            try:
                path.write_bytes(audio.wav_bytes(b"".join(session.pcm)))
                session.kept = self.store.add_failed(session.target.get("class", ""), session.seconds, why, str(path))
            except (OSError, sqlite3.Error):  # the disk is full. It can still be tried again from the pill, and after the next start
                path.unlink(missing_ok=True)
            self.delivered.emit()
        if session.kept:
            self._drop_spool(session)

    def _where_it_is(self, session: Session) -> str:
        """What was said and couldn't be typed. If it isn't in the history, it stays in memory after the message has gone, too, for the keys that also bring back a cancelled one."""
        if session.kept:
            return "What you said is in your history."
        if session.editing:
            return ""
        self._cancelled = session
        return f"Until you say something else, {self.keys.LAST} tries it again, too." if self.keys.LAST and self.config["paste_key"] else ""

    @staticmethod
    def _untranscribed() -> Path:
        folder = DATA_DIR / "untranscribed"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        return folder

    @staticmethod
    def _drop_spool(session: Session, tries: int = 5) -> None:
        if session.spool:
            try:
                session.spool.unlink(missing_ok=True)
            except PermissionError:  # on Windows, while something else is looking at it, such as a virus scanner. The words are safe and mustn't wait for that
                if tries:
                    again = threading.Timer(2, Engine._drop_spool, [session, tries - 1])
                    again.daemon = True
                    again.start()

    def _recover(self) -> None:
        """A dictation that was under way when LibreWispr or the computer stopped: put it in the history, ready to try again."""
        for f in self._untranscribed().glob("live-*.pcm"):
            pcm = f.read_bytes()
            if len(pcm) > audio.RATE * 2 and self.config["history"]:
                wav = f.with_name(f.stem.removeprefix("live-") + ".wav")
                try:
                    wav.write_bytes(audio.wav_bytes(pcm[:len(pcm) & ~1]))
                    self.store.add_failed("", len(pcm) / (audio.RATE * 2), "LibreWispr stopped while you were talking", str(wav))
                except (OSError, sqlite3.Error):  # the disk is full: next time
                    wav.unlink(missing_ok=True)
                    continue
            f.unlink(missing_ok=True)

    @Slot()
    def pasteLast(self) -> None:
        """Type the last dictation again, for when it landed in the wrong place. If it failed or was cancelled, try it again first."""
        if self._pasting or self._typing:  # the text before this is still on its way in
            return QTimer.singleShot(50, self.pasteLast)
        if self._cancelled and not self.recorder and not self.pending:  # the button to undo it has gone, but the sound is still in memory
            self.last, self._offer, self._quiet = self._cancelled, None, False
            return self.act()
        newest = next(iter(self.store.history(limit=1)), None)
        if newest and newest["failed"] and newest["audio"] and Path(newest["audio"]).exists() and not self.recorder and not self.pending:
            self._set("processing")
            return self.tryAgain.emit(newest["id"])
        if not self._last_text and (row := next((h for h in self.store.history(limit=20) if h["text"]), None)):
            self._last_text, self._last_id, self._last_raw = row["text"], row["id"], row["raw"]
        last, target = self._last_text, self.desktop.focused()
        if not last:
            self.tell("There's nothing to paste yet")
        elif target is None:
            self._leave(last)
        else:
            self._paste(last.strip(), target)

    @Slot()
    def typeLast(self) -> None:
        """The last dictation again, but as if somebody typed it: some windows take no paste. Escape stops it."""
        if self._pasting or self.pending or self.outbox:
            return QTimer.singleShot(50, self.typeLast)
        if self._typing or self.recorder:
            return None
        last = self._last_text or next((h["text"] for h in self.store.history(limit=20) if h["text"]), "")
        if not last:
            return self.tell("There's nothing to type yet")
        self._typing = True
        self._stop_typing.clear()
        self._set("processing")
        return self._type(last.strip(), time.monotonic())

    def _type(self, words: str, since: float) -> None:
        if self._stop_typing.is_set():  # the dictation key, or Escape, before the first letter
            return self._on_typed(True)
        if time.monotonic() - since < 0.25:  # after whatever was clicked or pressed to get here
            return QTimer.singleShot(20, lambda: self._type(words, since))
        target = self.desktop.focused()
        if target is None:
            self._typing = False
            return self.tell("Click where the text should go first")
        if ours.window(target):
            self._into_ours(words, target)
            return self._on_typed(True)
        if self.desktop.modifiers_down():  # with Ctrl held, every letter would be a shortcut
            if time.monotonic() - since > 5:
                self._typing = False
                return self.tell("A key is held down, so nothing was typed")
            return QTimer.singleShot(30, lambda: self._type(words, since))
        if getattr(self.desktop, "may_ask", False):  # a question from the desktop would take the focus away, so not in the middle of it
            self._typing = False
            return self.offer("Your desktop has to allow this first", "Ask it", lambda: self.desktop.ask_soon(lambda: self._told.emit("Now choose it once more")))
        words = self._fit_for(words, target)
        stop = self._stop_typing
        self.keys.ignore_for(len(words) * 0.05 + 2)  # ours, not the user's
        self.keys.capture_escape(True)

        def work():
            ok = False
            try:
                ok = self.desktop.type_out(words, stop.is_set)
            finally:
                self._typed.emit(bool(ok))
        threading.Thread(target=work, daemon=True).start()

        def look():  # the rest of it isn't meant for another window
            if self._typing and not stop.is_set():
                now = self.desktop.focused() or {}
                stop.set() if now.get("window") != target.get("window") else QTimer.singleShot(120, look)
        return QTimer.singleShot(120, look)

    def _on_typed(self, ok: bool) -> None:
        self._typing = False
        self.keys.ignore_for(0.2)
        self.keys.capture_escape(bool(self.cards and self.cards.sending))
        self._set("idle") if ok else self._set("notice", "This window takes no typing either")
        again, self._after_typing = self._after_typing, None
        if again:
            again()
        self._flush()  # what came in meanwhile

    def _drop_failed(self, session: Session) -> None:
        if session.kept and (row := self.store.entry(session.kept)):
            Path(row["audio"]).unlink(missing_ok=True) if row["audio"] else None
            with suppress(sqlite3.Error):  # the disk is full
                self.store.delete_history(session.kept)

    def look_at_clipboard(self) -> Copied | None:
        """What is on the clipboard now, read in a thread of its own."""
        self._look_at_clipboard()
        return self._copied

    def _look_at_clipboard(self) -> None:
        c = self._copied  # one that took too long isn't asked again: it would take just as long
        known = c and (c.is_alive() or (c.complete or c.late) and not hasattr(self.desktop, "copied"))  # KDE doesn't say when it changes
        if self._ours is None and not known and hasattr(self.desktop, "read_clipboard"):
            self._copied = Copied(self.desktop.read_clipboard, longest=TALKING_S if self.recorder else 0)

    def _there(self, mine) -> bool:
        """Is what we put on the clipboard still on it? Asked in a way that doesn't look like a program that comes for the words."""
        return self.desktop.clipboard_serial() == mine.serial if mine.serial else QGuiApplication.clipboard().mimeData() is mine

    def _taken(self, mine) -> bool | None:
        """Somebody else has the clipboard now. Is it a clipboard manager, with our own words? None: that's still being found out."""
        if not hasattr(self.desktop, "read_clipboard"):
            return same(getattr(mine, "words", ""), QGuiApplication.clipboard().text())
        if not self._copied:
            self._copied = Copied(self.desktop.read_clipboard)
        return same(getattr(mine, "words", ""), self._copied.data().text()) if self._copied.done else None

    def _keep_clipboard(self, then) -> None:
        """Remember what the user had copied, unless one of our own entries is on the clipboard now. Then go on."""
        if self._ours is not None:
            if self._there(self._ours) or (taken := self._taken(self._ours)):
                return then()
            if taken is None:
                return QTimer.singleShot(8, lambda: self._keep_clipboard(then))
            self._ours = None  # somebody copied something else since
        if not hasattr(self.desktop, "read_clipboard"):
            self._saved = QMimeData()
            current, end = QGuiApplication.clipboard().mimeData(), time.monotonic() + CLIPBOARD_S
            for f in sorted(current.formats() if current else [], key=lambda f: not f.startswith("text/")):
                if time.monotonic() < end and f != _IMAGE:
                    self._saved.setData(f, current.data(f))
            # Windows and macOS have forms of their own for a picture, which aren't among the formats. Without this, only a few programs could paste it again.
            if current and current.hasImage() and not current.hasText() and isinstance(image := current.imageData(), QImage) and not image.isNull():
                self._saved.setImageData(image)
            if hasattr(self.desktop, "kept"):  # macOS: in every form, also those that Qt doesn't know
                self._saved.kept = self.desktop.kept(CLIPBOARD_S)
            return then()
        if not self._copied:
            self._look_at_clipboard()
        if not self._copied.done:
            return QTimer.singleShot(8, lambda: self._keep_clipboard(then))
        self._saved = self._copied.data()
        self._saved.whole = self._copied.complete
        log("clipboard: kept", len(self._copied.found), "kinds")
        self._copied = None
        then()

    def _read_selection(self, session: Session) -> None:
        """What the instruction is about."""
        session.marked_in, session.marked_at = (self.desktop.focused() or {}).get("window"), time.monotonic()

        def found(value: str) -> None:
            session.selection, session.html = value, self._marked_html
            session.selected.set()
        self._look_at_marked(found)

    def _look_at_marked(self, found, waited: int = 0) -> None:
        """What is highlighted in the focused app. On X11, that can usually be read without copying. For terminals it is the only safe way."""
        target, busy = self.desktop.focused(), self._pasting or self._typing
        if box := ours.box(target):
            self._marked_html = ""
            return found(ours.around(box)[2])
        # On Wayland the app in front is unknown, and Ctrl+C in a terminal stops what is running there.
        no_copy = target is None or LINUX and (target["terminal"] or hasattr(self.desktop, "prepare")) or not busy and self._guarded()
        if busy and not no_copy and waited < 5000:  # the text before this hasn't been fetched yet
            return QTimer.singleShot(15, lambda: self._look_at_marked(found, waited + 15))
        self._marked_html = ""
        if not busy and not no_copy:
            self._pasting = True

        def finish(value: str) -> None:
            log("selection:", len(value), "characters")
            found(value)

        def go_on(primary: str | None) -> None:
            finish(primary or "") if no_copy or busy else self._copy_selection(target, primary, finish)
        if not LINUX:
            return go_on(None)
        seen = self.desktop.copied(primary=True) if hasattr(self.desktop, "copied") else None
        if seen is not None or not self.desktop.owns_primary():
            return go_on(from_formats(seen or {}).text())
        if hasattr(self.desktop, "prepare"):
            return go_on(QGuiApplication.clipboard().text(QClipboard.Mode.Selection))
        there = Copied(lambda found, until: self.desktop.read_clipboard(found, until, "PRIMARY"))

        def look() -> None:  # the program may be busy, and with Qt everything here would wait for it
            go_on(there.data().text()) if there.done else QTimer.singleShot(5, look)
        return look()

    def _copy_selection(self, target: dict, primary: str | None, finish) -> None:
        """Copy what is highlighted, then put the clipboard back."""
        board = QGuiApplication.clipboard()
        begun = sent = 0.0
        serial = 0

        def copy() -> None:
            nonlocal begun
            begun = time.monotonic()
            self._ours = ClipboardText("sotto")
            self._show(self._ours)
            step()

        def step() -> None:
            nonlocal sent, serial
            now = time.monotonic()
            if not sent:
                if (self.desktop.modifiers_down() or now - begun < 0.06) and now - begun < 0.8:
                    return QTimer.singleShot(15, step)
                if not self.in_front(target):  # Ctrl+C in a terminal, say, stops what is running there
                    return end("")
                serial, sent = self.desktop.clipboard_serial(), now
                self.keys.ignore_for(0.25)
                self.desktop.copy(target)
                return QTimer.singleShot(15, step)
            copied = self.desktop.clipboard_serial() != serial if serial else not board.ownsClipboard() or board.text() != "sotto"
            if not copied and now - sent < 0.4:
                return QTimer.singleShot(15, step)
            value = board.text() if copied else ""
            # Code editors copy the whole line when nothing is selected.
            if value.endswith("\n") and value.count("\n") == 1 and (primary is None or primary.strip() != value.strip()):
                value = ""
            self._marked_html = board.mimeData().html() if value and board.mimeData().hasHtml() else ""
            return end(value)

        def end(value: str) -> None:
            saved, self._ours, self._saved = self._saved, None, None
            self._give_back(saved)
            finish(value)
            self._over()
        self._keep_clipboard(copy)

    def dressed(self, words: str) -> tuple[str, str, str] | None:
        """If a formatted snippet stands in it: the letters alone, the same as HTML, and what is seen of that."""
        with suppress(sqlite3.Error):
            return rich.dressed(words, [s["text"] for s in self.store.snippets() if s["formatted"]])
        return None

    def ready(self, words: str) -> QMimeData:
        """For somebody who pastes it by hand, wherever that will be."""
        letters, page, _ = self.dressed(words) or (words, "", "")
        data = plain(letters)
        if page:
            data.setHtml(page)
        return data

    def _fit_for(self, words: str, target: dict) -> str:
        """The signs of a formatted snippet are only for programs that know them. All others get the letters, and next to them the HTML, if they want it."""
        if target.get("terminal") or target.get("parts") or text.knows_markdown(target.get("class", ""), target.get("title", "")) or not (found := self.dressed(words)):
            return words
        self._styled, self._spelled = found[:2], (found[0], words, found[2])
        return found[0]

    def _paste(self, out: str, target: dict, waited: int = 0, picture: bool = False) -> None:
        if ours.window(target):
            return self._into_ours(out, target)
        self._pasting = True
        if self._styled[0] != out or not self._styled[1]:
            out = self._fit_for(out, target)
        if (target.get("terminal") or target.get("parts")) and not self._parts:
            out, *self._parts = text.in_parts(out) or [out]
        if self.desktop.modifiers_down():  # held keys would turn the paste into some other shortcut
            # The dictation key gets longer: someone may still be holding it after the microphone dropped out, or be talking again.
            talking = self.recorder and not self._free or waited < 60_000 and self._held()
            if waited < 1500 or talking:
                QTimer.singleShot(15, lambda: self._paste(out, target, waited + 15, picture))
                return
            return self._unanswered(out, "A key was held down")
        if self._guarded():
            return self._type_instead(out, target)
        if not picture:
            return self._keep_clipboard(lambda: self._put(out, target))
        return self._keep_clipboard(lambda: self.picture.first(self._saved, target, out, lambda _done, rest: self._paste(rest, target)))

    def _guarded(self) -> bool:
        """Is something on the clipboard that we couldn't put back?"""
        return self._ours is None and getattr(self.desktop, "guarded", bool)() is True

    def _type_instead(self, out: str, target: dict) -> None:
        """What the user has copied stays where it is. In one line, because in chats and terminals the key for a new line sends what is there."""
        words, self._parts = " ".join((out + "".join(self._parts)).split("\n")), []
        log("paste: typed instead, because the clipboard can't be read")
        self.guarded.emit()

        left = threading.Event()

        def work() -> None:
            ok = False
            try:
                ok = self.desktop.type_out(words, left.is_set) and not left.is_set()
            finally:
                self._by_keys.emit(target, words, bool(ok))

        def look() -> None:  # the rest of it isn't meant for another window
            if there.is_alive():
                left.set() if not self.in_front(target) else QTimer.singleShot(120, look)
        there = threading.Thread(target=work, daemon=True)
        there.start()
        look()

    def _on_by_keys(self, target: dict, words: str, ok: bool) -> None:
        if self._state == "processing" and not self.pending:
            self._set("idle")
        if not ok:
            self.tell("The window changed, so the end is missing there", "All of it is in your history." if self.config["history"] else words.strip())
            return self._over()
        self._stands(words, target, time.monotonic())
        return self._finish(target, self._over)

    def _put(self, out: str, target: dict, since: float = 0.0, again: int = 0) -> None:
        log("paste: start", "terminal" if target.get("terminal") else "")
        board, now, number = QGuiApplication.clipboard(), time.monotonic(), self.desktop.clipboard_serial()
        self._ours = mine = ClipboardText(out, self._styled[1] if self._styled[0] == out else "")
        self._show(mine)

        def once_more() -> None:
            if self.desktop.clipboard_serial() == number:
                return self._put(out, target, since or now, again)
            self._ours = None  # something has been copied meanwhile, so look at it first
            return self._keep_clipboard(lambda: self._put(out, target, since or now, again))
        if self._gave_up(mine, number):  # keys pressed now would paste what was on it before
            return QTimer.singleShot(50, once_more) if not since or now - since < CLIPBOARD_S else self._unanswered(out, "Another program was using the clipboard")
        self._also = None
        if hasattr(self.desktop, "prepare") or target.get("insert"):  # Shift+Insert, which terminals take from here
            self._also = ClipboardText(self._spelled[1] if self._spelled[0] == out else out)  # these can do more with the signs
            board.setMimeData(self._also, board.Mode.Selection)
        self._send_keys(mine, target, time.monotonic(), self._ask(target), again)
        if self._state == "processing" and not self.pending:
            self._set("idle")

    def _ask(self, target: dict):
        """Is the program in front awake? Returns what tells when it answered, or None if it can't."""
        return self.desktop.ping(target) if hasattr(self.desktop, "ping") and not self.desktop.silent(target) else None

    def _show(self, mine: ClipboardText) -> None:
        """Our own words on the clipboard, for as long as it takes to paste them."""
        if not (hasattr(self.desktop, "put") and self.desktop.put(mine)):
            QGuiApplication.clipboard().setMimeData(mine)
        self._number(mine)

    def _number(self, mine) -> None:
        """On macOS, only the clipboard's number tells whether it's still ours. On Windows Qt knows, and there the number may go up when somebody fetches the words."""
        mine.serial = self.desktop.clipboard_serial() if hasattr(self.desktop, "put") else 0

    def _give_back(self, saved: QMimeData) -> None:
        """What the user had copied, as it was."""
        if (kept := getattr(saved, "kept", None)) and self.desktop.put_back(kept):
            return
        if not saved.formats():
            return QGuiApplication.clipboard().clear()
        self._copy(lambda: marked(copy_of(saved) if WINDOWS else saved))  # when that fails there, Qt has thrown it away

    def _gave_up(self, data, number: int) -> bool:
        """On Windows, Qt gives up without a word if another program has the clipboard open. Its number hasn't gone up then. If it has, somebody took over from us."""
        return not hasattr(self.desktop, "read_clipboard") and not hasattr(self.desktop, "put") and QGuiApplication.clipboard().mimeData() is not data \
            and self.desktop.clipboard_serial() == number

    def _copy(self, make, since: float = 0.0) -> None:
        """Put something on the clipboard. If that can't be done just now, it's tried again for a while."""
        data, now, number = make(), time.monotonic(), self.desktop.clipboard_serial()
        QGuiApplication.clipboard().setMimeData(data)
        if self._gave_up(data, number) and now - (since or now) < CLIPBOARD_S:
            QTimer.singleShot(50, lambda: self._ours is None and self.desktop.clipboard_serial() == number and self._copy(make, since or now))

    @staticmethod
    def settling(mine, since: float, sure: bool = False) -> int:
        """How many ms it takes until everybody has had a look at what was put on the clipboard at that moment. sure: the program has answered since then, so its questions
        about it came before that, and our answers reach it before the keys do."""
        return max(0, math.ceil(1000 * (min(max(since, mine.asked) + (SURELY_MS if sure else SETTLE_MS) / 1000, since + 0.25) - time.monotonic())))

    def own(self, data):
        """This goes on the clipboard and is ours, so it must not be kept as what the user had copied."""
        self._ours = marked(data)
        QGuiApplication.clipboard().setMimeData(data)
        self._number(data)
        return data

    def in_front(self, target: dict) -> bool:
        """Is it still the same window that keys go to?"""
        return (self.desktop.focused() or {}).get("window") == target.get("window")

    def in_the_way(self, target: dict) -> bool:
        """Is a key held that would make another shortcut of the paste? If the next dictation has begun with it, this waits for that to end, as in _flush.
        Ctrl does no harm then, except to Shift+Insert, which xterm takes all the same. And macOS is told which keys count."""
        if MAC or not self.desktop.modifiers_down():
            return False
        return not self.recorder or self._free or self.config["hotkey"] in ("Control_Super", "Super_R", "Alt_R", "Shift_R") or bool(target.get("insert")) and not target.get("xterm")

    def _send_keys(self, mine: ClipboardText, target: dict, since: float, awake=None, again: int = 0) -> None:
        if self._ours is not mine:
            return
        # A program that is busy hasn't noticed the new clipboard yet. Keys that are pressed now would wait in its queue, and whatever is on the clipboard when
        # their turn comes would be pasted: the next text twice, for example, and this one never.
        now = time.monotonic()
        answered = awake() if awake else since
        if not answered and now - since > (PATIENT_S if self.desktop.answers(target) else ANSWERS_S):
            awake(last=True)
            if self.desktop.answers(target):
                return self._unanswered(mine.words)
            awake, answered = None, since
        # GTK apps ask what a new clipboard holds as soon as it changes. Until they have the answer they
        # believe it is empty, and Ghostty then passes Ctrl+Shift+V to the program instead of pasting.
        # So let those questions come in and be answered before pressing the keys.
        if wait := self.settling(mine, answered, bool(awake)) if answered else 3 if now - since < 0.1 else 10:
            return QTimer.singleShot(min(wait, 10), lambda: self._send_keys(mine, target, since, awake, again))
        # Somebody may have done something else meanwhile. This has to be looked at now, and not earlier.
        if self.in_the_way(target) or now - since > 0.4 and self.desktop.modifiers_down():
            return self._paste(mine.words, target)  # that waits for the key
        if not self.in_front(target):
            return self._unanswered(mine.words, "The window changed")
        if not mine.taken and not self._there(mine):
            def look() -> None:
                if self._ours is mine:  # a clipboard manager has the same words, so they can be pasted from there
                    mine.taken = True
                    return self._send_keys(mine, target, since, awake, again)
                return self._put(mine.words, target, again=again + 1) if again < 2 else self._unanswered(mine.words, "Another program keeps changing the clipboard")
            return self._keep_clipboard(look)
        self.keys.ignore_for(0.25)
        now = time.monotonic()  # before the keys: on Windows, apps come for the words within the same tick of the clock
        if self.desktop.paste({**target, "text": mine.words}) is False:  # not allowed to press keys: leave it ready to paste by hand
            if self._begun:  # all of it will say so
                return self._unanswered(mine.words)
            self._ours = self._saved = None
            QGuiApplication.clipboard().setMimeData(self.ready(self._last_text or mine.words))
            if getattr(self.desktop, "may_ask", False):
                self.offer(f"Copied. Press {PASTE} to paste it", "Paste for me", lambda: self.desktop.ask_soon(self._allowed.emit))
            else:
                self.tell(f"Copied. Press {PASTE} to paste it")
            return self._over()
        log("paste: keys sent")
        self._stands(self._spelled[2] if self._spelled[0] == mine.words else mine.words, target, now)
        self._restore(mine, now, target, self._ask(target))

    def _stands(self, words: str, target: dict, now: float) -> None:
        """These words of ours stand there now, with the cursor behind them."""
        before = self._ended
        self._caret = self._ended = Caret(target["class"], now, words, target, self._stop, self._broke_off)
        self._pasted_to, self._touched = target, time.monotonic()
        self.typed.emit(words, bool(before and (before.app, before.target.get("window")) == (target["class"], target.get("window"))))

    def _into_ours(self, words: str, target: dict) -> None:
        """Our own window is in front. If one of its boxes has the cursor, that's where they go, and otherwise nobody would take them."""
        box, busy, self._styled = ours.box(target), self._pasting, ("", "")
        if self._state == "processing" and not self.pending:
            self._set("idle")
        if box:
            log("typed into our own window")
            ours.put(box, words)
            self._stands(words, target, time.monotonic())
            if self._enter_after:
                ours.enter(box)
                self._caret = self._ended = None
        else:
            self._ours = self._saved = None
            self._leave(self._last_text.strip() or words)
        self._enter_after = False
        if busy:
            self._over()

    def _over(self) -> None:
        """A paste has ended, whatever came of it. What has waited for that goes on."""
        self._pasting, self._enter_after, self._begun, self._parts, self._styled = False, False, None, [], ("", "")
        self._flush()

    def _finish(self, target: dict, then, since: float = 0.0) -> None:
        """The words are there. If Enter was said, it belongs to them: only in the same window, never together with a key that is held, and before the next text."""
        if self._enter_after:
            since, held = since or time.monotonic(), self.desktop.modifiers_down()
            if held and (self.recorder and not self._free or time.monotonic() - since < 1.5):
                return QTimer.singleShot(15, lambda: self._finish(target, then, since))
            if held or not self.in_front(target):
                self.tell("A key was held down, so Enter wasn't pressed" if held else "The window changed, so Enter wasn't pressed")
            else:
                self.keys.ignore_for(0.25)
                self.desktop.press_enter()
                self._caret = self._ended = None  # most likely sent
        then()

    def _unanswered(self, left: str, why: str = "That program isn't answering", there: bool = False) -> None:
        """The words can't be pasted now. All of them stay on the clipboard. `left`: those that haven't been typed yet, without the parts that follow.
        `there`: they have to stay as they are, because the keys for them have been pressed."""
        saved, self._ours, self._saved = self._saved, None, None
        left += "".join(self._parts)
        if self._begun:  # all that is left is still to come
            self._not_begun(left)
            if saved and not there:
                self._give_back(saved)
        elif there:
            self.tell(f"{why}. Copied, so press {PASTE}", left.strip())
        else:
            whole = self._last_text.strip() or left
            self._leave(whole, f"{why}, so the end is missing there. All of it is copied" if len(left.strip()) < len(whole) and left != self._spelled[0] else f"{why}. Copied, so press {PASTE}")
        self._over()

    def _fetched(self, mine: ClipboardText, since: float) -> float:
        """When a program came for the words after the keys were pressed. 0.0: not yet."""
        return next((t for t in sorted([*mine.reads, *(self._also.reads if self._also else [])]) if t >= since), 0.0)

    def _restore(self, mine: ClipboardText, since: float, target: dict, awake=None) -> None:
        """The next text may follow as soon as a program has come for this one, and what the user had copied goes back on the clipboard a moment later.
        `awake`: asked after the keys, so until it answers, the program stands still. The keys wait in its queue then, and when it gets to them, it comes for whatever is
        on the clipboard. If we have put something else there meanwhile, Qt refuses it, and Ghostty crashes with the next paste, with everything that is open in it."""
        begun, unseen, touched = self._begun is not None, hasattr(self.desktop, "prepare"), self._touched  # on Wayland nobody can be seen coming
        told = stuck = ending = over = False
        heard, asked, lost = 0.0 if awake else since, since, 0.0

        def end() -> None:
            nonlocal over
            over = True
            self._over()

        def step():
            nonlocal told, stuck, ending, over, awake, heard, asked, lost
            over = over or not self._pasting  # correct() has given up on it
            if self._ours is not mine or over and self._pasting:  # a newer paste took over
                return awake and awake(last=True)
            now, came = time.monotonic(), self._fetched(mine, since)
            answer = awake() if awake else since
            if answer and (not heard or answer - asked > 0.3):
                heard = answer
            deaf = not answer and self.desktop.answers(target) and now - asked > (0.3 if heard else 0)
            if awake and answer and not came and now - asked > 1:  # is it still there? It may have stopped halfway
                awake, asked = self._ask(target), now
            words = mine.words.strip() if self._spelled[0] == mine.words else self._last_text.strip() or mine.words.strip()
            if deaf and not came:
                if now - since > PATIENT_S and not stuck:
                    stuck = True
                    mine.add("".join(self._parts))  # all at once then
                    if self._parts and self._caret:
                        self._ended = self._caret = self._caret._replace(text=mine.words)
                    self._parts = []
                    self.tell("That program isn't answering. Your words go in as soon as it does", words)
                if now - since < PATIENT_S or now - since < PENDING_S and (not self.outbox or self.in_front(target)):
                    return QTimer.singleShot(60, step)
                awake(last=True)
                return self._unanswered(mine.words, there=True)
            gone = False
            if not mine.taken and not self._there(mine):
                lost = lost or now
                taken = self._taken(mine) if hasattr(self.desktop, "read_clipboard") or not came else False  # elsewhere that can only be asked for right here, so not without need
                if taken is None:
                    return QTimer.singleShot(8, step)
                mine.taken = taken and lost - (came or since) < 0.6  # later, somebody may have copied just what we typed
                gone = not mine.taken  # the user copied something meanwhile
            if gone:
                self._ours = self._saved = None
            blind = not came and (mine.taken or MAC and bool(mine.reads))  # macOS keeps the words after the first program has fetched them, and nobody can be seen after that
            nobody = not came and not blind and not unseen
            calm = 0 if target.get("terminal") or self._parts else max(CALM_S, 1.5 * (came - since))  # whoever was slow to come is slow with the rest as well
            done = gone or came and (now - max(came, mine.asked) >= calm or now - came > 1.5)
            # On an Intel Mac, programs made with Qt came 3.2 s after the first paste. The next words were on the clipboard by then. Whoever has clicked or typed since has gone on.
            comes = COMES_S if awake or self._touched != touched else 2 * COMES_S
            late = not came and now - max(heard, since) > (0.4 if unseen else 0.8 if blind else comes)
            if not over and not ending and (gone or late or done and (not deaf or now - since > COMES_S)):
                if awake and not answer:
                    awake(last=True)
                if nobody:
                    self._ended = self._caret = None
                if nobody and begun:
                    self._not_begun(mine.words + "".join(self._parts))
                elif nobody and gone:
                    self.tell("Something else was copied at that moment, so your words may be missing", words)
                elif nobody and self._parts:
                    return self._unanswered(mine.words)
                elif self._parts:  # the rest of a long text
                    wait = max(self._gap(), round(PART_MS - SETTLE_MS - (now - came) * 1000))
                    return QTimer.singleShot(wait, lambda: self._paste(self._parts.pop(0), target))
                ending = True
                if nobody and gone:
                    QTimer.singleShot(1000, end)  # it may be on its way to the clipboard just now, and must not take the next text for this one
                elif self._enter_after and not nobody:
                    QTimer.singleShot(60, lambda: self._finish(target, end))
                else:
                    end()
                    if self._pasting:
                        return None  # the next one takes over. If nothing came of it, there is none, and this one goes on to give back what was copied
            if gone:
                return None
            # Slow apps can take seconds to ask for the text. Restoring too soon would paste the old clipboard.
            # Count from the first read after the keys were pressed: earlier ones are clipboard managers having a look,
            # and one that keeps looking must not hold things up.
            if nobody and not begun and not told and now - max(heard, since) > NOBODY_S and self._state == "idle":
                told = True
                self._say_left(self._left(target), words, self._last_text.strip())
            elif (told or stuck) and came and self._detail == words:
                self._dismiss()  # it only took its time
            if nobody and not begun and over and now - since > 7:  # what had been copied before would be of less use now
                self._ours = self._saved = None
                self._copy(lambda: self.ready(self._last_text.strip() or words))
                if not told:
                    self._unsaid = self._left(target), words, self._last_text.strip()
                    self._overdue()
            elif over and (came and now - came > 0.8 or now - since > (2.5 if blind else 7)):
                if mine.taken and (still := self._taken(mine)) is None:
                    return QTimer.singleShot(8, step)
                saved, self._ours, self._saved = self._saved, None, None
                if mine.taken and not still or hasattr(self.desktop, "copied_since") and self.desktop.copied_since():  # something new
                    return None
                log("clipboard: restoring, was read:", bool(mine.served))
                self._give_back(saved)
                self.picture.ours()
                if not getattr(saved, "whole", True):
                    self.tell("What you had copied couldn't be kept", "The program it came from took too long to hand it over. Copy it again if you need it.")
                self._overdue()
            else:
                QTimer.singleShot(60, step)
            return None
        QTimer.singleShot(60, step)

    def _left(self, target: dict) -> str:
        """Why nobody has come for the words."""
        why = getattr(self.desktop, "refuses", lambda _: "")(target)
        return f"{why}. Copied, so press {PASTE}" if why else LEFT

    def _leave(self, words: str, why: str = LEFT) -> None:
        """The words can't be typed now: leave them on the clipboard, and show that they aren't lost."""
        self._copy(lambda: self.ready(words))
        self._unsaid = why, self.ready(words).text(), words
        self._overdue(at_once=True)

    def _overdue(self, at_once: bool = False) -> None:
        """Say why words were left on the clipboard. If somebody is talking just now, it's said once that is over, unless something else is on the clipboard by then."""
        if not self._unsaid or self.recorder or not at_once and (self._state != "idle" or self.working or self.holding):
            return
        (why, words, whole), self._unsaid = self._unsaid, None
        board = QGuiApplication.clipboard()
        if at_once or (MAC or board.ownsClipboard()) and same(words, board.text()):
            self._say_left(why, words.strip(), whole.strip())

    def _say_left(self, why: str, words: str, whole: str) -> None:
        """whole: with the signs of a formatted snippet. If there was no text box, there's one in the window."""
        if why == LEFT:
            self.offer(why, "Add to your draft" if self.drafting() else "Start a draft", lambda: self.goesOn.emit(whole or words), words)
        else:
            self.tell(why, words)

    @Slot(str)
    def tell(self, message: str, detail: str = "") -> None:
        """Show a short message above the pill."""
        if not self.recorder:
            self._set("notice", message, detail=detail)

    def offer(self, message: str, button: str, do, detail: str = "", seconds: float = 0) -> None:
        """A message with a button of its own."""
        if not self.recorder:
            self._set("notice", message, button, detail)
            if seconds:
                self._clear.start(round(seconds * 1000))
            self._offer = do

    def mention(self, message: str, detail: str = "", button: str = "", do=None) -> None:
        """Something that nobody is waiting for at this moment, such as notes that are ready. It takes its turn: not in the middle of a dictation, where it would be lost, and not in the
        place of a message with a button, because somebody may be about to press Undo or Try again."""
        later = self._mentions or self.recorder or self.working or self._state == "processing" or self._state == "notice" and (self._action or self._notice == self._mentioned)
        self._mentions.append((message, detail, button, do))
        self._saying.start() if later else self._next_mention(True)

    def _next_mention(self, now: bool = False) -> None:
        if self._mentions and (now or self._state == "idle" and not self.recorder and not self.working):
            self._mentioned, detail, button, do = self._mentions.pop(0)
            self.offer(self._mentioned, button, do, detail) if button else self.tell(self._mentioned, detail)
        self._saying.start() if self._mentions else self._saying.stop()

    def paste_text(self, words: str) -> None:
        if self._pasting or self._typing or self.recorder and not self._free:  # not into the middle of the next dictation
            return QTimer.singleShot(50, lambda: self.paste_text(words))
        target = self.desktop.focused()
        if target is None:
            self._leave(words)
        elif words:
            self._last_text, self._last_id, self._stop, self._broke_off = words, -1, False, False
            self._paste(words, target)

    # --- putting the last text right --------------------------------------------------------------------------
    def _by_option(self) -> tuple[dict[str, str], list[str]]:
        return getattr(self.keys, "typed", lambda: None)() or ({}, [])

    def _with(self, what: str) -> str:
        """The keys that do this, "" where a letter can't be kept from other apps, or mustn't be."""
        letter = self.config[f"{what}_key"]
        return f"{self.hotkeyLabel} + {letter.upper()}" if self.keys.LAST and what in self._letters().values() and letter not in self._by_option()[0] else ""

    def _letters(self) -> dict[str, str]:
        """The keys that do something together with the dictation key."""
        rewrite = {self.config["rewrite_key"]: "rewrite"} if self.config["rewrite_key"] and self.config["rewrites"] and self.client.can_edit else {}  # else the key belongs to the other apps
        return {**rewrite, self.config["hide_key"]: "hide", self.config["fix_key"]: "fix", self.config["notes_key"]: "notes"}  # the older one wins, should they ever be the same

    @property
    def began(self) -> float:
        """When somebody last began to talk."""
        return self._started

    @property
    def working(self) -> bool:
        return bool(self.pending or self.outbox or self._pasting or self._typing)

    @property
    def holding(self) -> bool:
        """Is something of ours on the clipboard, with what the user had copied still to be put back?"""
        return self._ours is not None

    def last_text(self) -> tuple[int, str, str] | None:
        """The last dictation, wherever it went: its number in the history or 0, the text as it is now, and what was heard."""
        self.write_down()
        if self._last_id == 0 and self._last_text.strip():
            return 0, self._last_text.strip(), self._last_raw
        rows = [self.store.entry(self._last_id)] if self._last_id > 0 else []
        row = next((r for r in (*rows, *self.store.history(limit=20)) if r and r["text"].strip()), None)
        return row and (row["id"], row["text"].strip(), row["raw"])

    def where(self, words: str) -> dict:
        """The window in which these words still stand just before the cursor, if there is one."""
        return self._caret.target if self._caret and self._caret.text.strip().removeprefix(". ") == words else {}

    def corrected(self, id_: int, before: str, after: str) -> None:
        """What "Paste the last dictation again" pastes is right from now on, too."""
        if id_ == self._last_id and (id_ or self._last_text.strip() == before) and after:
            self._last_text = after

    def correct(self, old: str, new: str, done):
        """Put the last text right where it was typed. Only if nothing at all can have happened to it since: then done(True).

        Everything that takes time is done now. The rest waits for what is returned to be called, when the card has gone. It's over in a
        hundredth of a second or two, before anybody can have typed something else."""
        caret, desktop = self._caret, self.desktop
        full = caret.text.replace(old, new) if caret else ""  # with the space that may have been put before it
        now, then = changed_end(caret.text, full) if caret else ("", "")
        if self.where(old) and (box := ours.box(caret.target)):
            def ours_too() -> None:
                ok = self._caret is caret and ours.swap(box, now, then)
                self._caret = self._ended = caret._replace(at=time.monotonic(), text=full) if ok else None
                done(ok)
            return ours_too
        if not getattr(desktop, "swap", None) or self._pasting or self._typing or not self.where(old) or not can_reach(caret.target, now):
            return lambda: done(False)
        self._pasting, gone = True, 0.0
        mine: ClipboardText | None = None

        def end(when: float = 0.0) -> None:
            if when:
                self._caret = caret._replace(at=when, text=full)
                self.keys.ignore_for(0.25)
                self._restore(mine, when, caret.target)
                return arrived(when)
            log("swap: not possible")
            self._ours = self._saved = self._caret = self._ended = None
            done(False)
            return self._over()

        def arrived(when: float) -> None:
            """A box that has been locked meanwhile lets text be highlighted, but may never come to fetch the new one."""
            came = self._fetched(mine, when)
            if not came and time.monotonic() - when < 1:
                return QTimer.singleShot(20, lambda: arrived(when))
            self._caret = self._ended = self._caret if came else None
            done(bool(came))
            return None if came else self._over()

        def ready() -> None:
            nonlocal mine
            self._ours = mine = ClipboardText(then)
            QGuiApplication.clipboard().setMimeData(mine)
            settle(time.monotonic())

        def settle(since: float) -> None:  # as in _send_keys
            now_ = time.monotonic()
            if now_ - max(since, mine.asked) < 0.05 and now_ - since < 0.25 or not gone:
                return QTimer.singleShot(5, lambda: settle(since))
            here = (desktop.focused() or {}).get("window") == caret.target["window"]
            if self._caret is not caret or now_ - gone > 1.5 or not self._there(mine):
                return end()
            if not here or desktop.modifiers_down():
                return QTimer.singleShot(3, lambda: settle(since))
            self._swap = end
            self.keys.ignore_for(4)  # ours. What is pressed by hand still counts
            threading.Thread(target=desktop.swap, args=(now, caret.target, lambda: getattr(self.keys, "touched", 0) > gone, self._swapped.emit), daemon=True).start()

        def go() -> None:
            nonlocal gone
            gone = time.monotonic()
        self._keep_clipboard(ready)
        return go

    def _on_swapped(self, when: float) -> None:
        self.keys.ignore_for(0.1)
        end, self._swap = self._swap, None
        if end:
            end(when)

    def leave(self, words: str, line: str, front: dict) -> None:
        """The right version is ready to be pasted by hand."""
        keys = "Ctrl+Shift+V" if front.get("terminal") and not MAC else PASTE
        QGuiApplication.clipboard().setMimeData(self.ready(words))
        self.tell(line or f"Copied. Select the old text and press {keys}", f"The right version is copied. Select the old text and press {keys}." if line else "")

    def give_back(self, front: dict) -> None:
        """The keyboard goes back to the window that had it before our card."""
        if front.get("window") and MAC:  # there, once the card has really gone, and unless another one takes its place
            self._behind = front["window"]
            self.giving.start()
        elif front.get("window") and hasattr(self.desktop, "to_front"):
            self.desktop.to_front(front["window"])

    def busy(self, on: bool) -> None:
        """Show that something is being worked on, such as the end of a long recording."""
        if not self.recorder and (self._state in ("idle", "notice") if on else self._state == "processing" and not self.pending):
            self._set("processing" if on else "idle")

    def _quiet_globe(self) -> None:
        """On a Mac, Fn is also the globe key, which opens a window with emoji."""
        if self.recorder:
            return self._globe.start()  # later, or nobody would be told
        if hasattr(self.keys, "quiet_globe") and (did := self.keys.quiet_globe()):
            self.offer(did[0], "Undo", did[1], "It's your dictation key now. Choose another one, and it does again what it did before.")
        return None

    def apply_config(self) -> None:
        self.keys.set_hotkey(self.config["hotkey"])
        self._quiet_globe()
        self.keys.set_ask(self.config["ask_key"])
        self.keys.set_letters(self._letters())
        self.keys.set_last(self.config["paste_key"])
        self.keys.set_mouse(self.config["mouse"])
        if not self.config["mic_ready"]:
            self._awake.close(unused=True)
        self.changed.emit()

    def shutdown(self) -> None:
        if self.recorder:
            self.recorder.stop()
        self._awake.close()
        self._hush.close()
        self.write_down()
        self.keys.stop()
