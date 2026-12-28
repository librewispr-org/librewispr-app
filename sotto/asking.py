"""Asking about what was said, in the app: by voice from any window, with a card for the answer, and in Home's search box.

Nothing happens here with what is found except showing it. It's typed into another app only when the user presses the button for that."""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication

from . import aloud, chats, jump, locallm, presence, recall
from .chats import Chats, Place
from .recall import Answer, Recall
from .system import free_gb

STAY_MS = 90_000  # how long an answer stays on the screen, unless the mouse is on it
CLOSER_S = 12  # so long a model may take to tell places in a chat apart. By then somebody has read them


@dataclass(eq=False)
class Spot:
    """Where something was said in the chat in front."""
    chat: dict
    ticket: jump.Ticket | None
    places: list[Place]
    state: str = ""  # going | closer (a model reads them) | which (the user has to say) | there, type, old, stayed: jump.py | none


@dataclass(eq=False)
class Asked:
    """One question on its way, and what came of it."""
    stage: str  # listening | looking (nothing yet, or only the passages) | done
    question: str = ""
    answer: Answer | None = None
    again: bool = False  # asked once more by itself, because something in it was corrected
    front: threading.Thread | None = None  # finds out which chat is in front
    chat: dict | None = None
    ticket: jump.Ticket | None = None
    spot: Spot | None = None


SPARE_GB = 2  # what stays free beside the model. Below that, other programs begin to crawl
_SPOT = {"": "", "going": "Found in this chat.", "closer": "It could be one of these. Looking closer\u2026", "which": "It could be one of these. Which one do you mean?",
         jump.THERE: "Found in this chat. Your terminal has gone there.", jump.TYPE: "Found in this chat. Type /there in Claude Code to go to it.",
         jump.OLD: "Found in this chat. It was said before the chat was shortened, so it's no longer on the screen.", jump.STAYED: "Found in this chat. It's no longer in the terminal.",
         "none": "Not found in this chat."}


class Asking(QObject):
    changed = Signal()
    opened = Signal(str, int, int)  # where a source is: its kind of entry, which one, and which part of it
    _first = Signal(object, object)
    _done = Signal(object, object)
    _voiced = Signal(bool)
    _spotted = Signal(object, object, str)

    def __init__(self, engine, recall_: Recall):
        super().__init__()
        self.engine, self.config, self.recall = engine, engine.config, recall_
        self._card: Asked | None = None
        self._home: Asked | None = None
        self._one = threading.Lock()
        self._leave = QTimer(self, interval=STAY_MS, singleShot=True)
        self._leave.timeout.connect(self.close)
        self._first.connect(self._on_first)
        self._done.connect(self._on_done)
        self._voiced.connect(self._on_voiced)
        self._voice = False
        self._notes = None
        self._chats: Chats | None = None  # only there while it's switched on
        self._by_program = False
        self._spotted.connect(self._on_spotted)
        engine.asked, engine.digit = self.listen, self._digit
        engine.changed.connect(self._on_engine)

    def mind(self, notes) -> None:
        """While something is being recorded, nothing is read aloud. It would be in there, and private things would be in something that isn't."""
        self._notes = notes
        notes.changed.connect(lambda: aloud.hush() if notes.active else None)

    # --- by voice ----------------------------------------------------------------------------------------------
    def listen(self) -> Callable[[dict], None]:
        """The user starts to ask. Returns what to call with their words."""
        aloud.hush()
        self._leave.stop()
        self._card = asked = Asked("listening", answer=self._card.answer if self._card else None)
        if self._chats:
            asked.ticket, self._by_program = None if self._by_program else jump.Ticket(), False
            asked.front = threading.Thread(target=self._look_in_front, args=(asked, self._chats, self.engine.desktop.focused() or {}), daemon=True)
            asked.front.start()
        else:
            threading.Thread(target=self.recall.warm, daemon=True).start()  # it can load while they talk
        self.engine.raisePill.emit()
        self.changed.emit()
        return partial(self._heard, asked)

    def _on_engine(self) -> None:
        if self.engine.state == "recording" and not self.engine.asking:
            aloud.hush()

    def _heard(self, asked: Asked, got: dict) -> None:
        if asked is not self._card:
            return
        words = got.get("text", "").strip()
        if not words:
            self.close()
            if got.get("error") != "Cancelled":
                self.engine.tell(got.get("error") or "Didn't catch that")
            return
        self._ask(asked, words)

    def _ask(self, asked: Asked, question: str, whole: str = "") -> None:
        """`whole`: the question as it was understood before, when it leaned on another one."""
        asked.stage, asked.question, asked.answer = "looking", question, None
        personal = self.engine.store.personal()

        def work() -> None:
            if asked.front and self._in_chat(asked, question, personal):
                return self._done.emit(asked, None)
            with self.turn():
                if asked in (self._card, self._home):  # not closed, and no newer question
                    self._done.emit(asked, self.recall.ask(whole or question, personal, first=lambda a: self._first.emit(asked, a)))
        threading.Thread(target=work, name="sotto-recall", daemon=True).start()
        self.changed.emit()

    def _on_first(self, asked: Asked, answer: Answer) -> None:
        if asked.stage == "looking":
            asked.answer = answer
            self.changed.emit()

    # --- in the chat in front -------------------------------------------------------------------------------------
    def _look_in_front(self, asked: Asked, there: Chats, target: dict) -> None:
        """Is a chat in front that LibreWispr follows? If not, everything goes on as it does without that, and the model can load while they talk."""
        try:
            panes, pids = jump.in_front(self.engine.desktop, target)
            asked.chat = there.found_at(*panes, pids=pids) if len(panes) + len(pids) == 1 else None
        except Exception:  # it's only a bonus
            pass
        if not asked.chat:
            self.recall.warm()

    def _in_chat(self, asked: Asked, question: str, personal) -> bool:
        """Look in the chat first. True if that is all that was asked for."""
        asked.front.join(3)
        there, chat = self._chats, asked.chat
        if not there or not chat:
            return False
        try:
            look = there.look(question, chat["id"], personal)
        except Exception:  # the file is damaged or gone. It's only a copy
            return False
        spot = Spot(chat, asked.ticket, look.places)
        place = look.places[0] if look.clear else None
        if not place and look.places and self._can_look_closer():
            self._spotted.emit(asked, spot, "closer")
            place = self._closer(question, look.places)
            if spot.state not in ("", "closer"):  # they have chosen one in the meantime
                return chats.wants_place(question)
        if place:
            spot.places = [place]
            self._go(asked, spot)
        else:
            self._spotted.emit(asked, spot, "which" if look.places else "none")
        return bool(look.places) and chats.wants_place(question)

    def _go(self, asked: Asked, spot: Spot) -> None:
        self._spotted.emit(asked, spot, "going")
        there, p = self._chats, spot.places[0]
        self._spotted.emit(asked, spot, jump.go(spot.chat, p.row, p.text, spot.ticket, there.after(p.id) if there else ""))

    def _can_look_closer(self) -> bool:
        """Is there a model on this computer that may read a few places, and room for it? They never go anywhere else."""
        client = self.recall.client
        if not client.config["memory_write"] or recall.who_reads(client)[0] != "this computer":
            return False
        name = locallm.for_notes(client.config["notes_model"])
        return client.writer != "builtin" or client.local_big.name == name and client.local_big.running or free_gb() > locallm.NOTES_MODELS[name]["mb"] * 1.25 / 1000 + SPARE_GB

    def _closer(self, question: str, places: list[Place]) -> Place | None:
        """Which of these is meant, going by the notes model? It may take a few seconds, and after that the user has to say."""
        got: list[str] = []
        ask = threading.Thread(target=lambda: got.append(self.recall.client.ask(chats.which_messages(question, places), 4, cut=True)), daemon=True)
        ask.start()
        ask.join(CLOSER_S)
        return chats.read_which(got[0], places) if got else None

    def _on_spotted(self, asked: Asked, spot: Spot, state: str) -> None:
        if spot.state in ("", "closer") or state not in ("closer", "which", "none"):
            spot.state = state
        asked.spot = spot
        self.changed.emit()

    @Slot(int)
    def choose(self, i: int) -> None:
        """The user says which of the places it is."""
        asked = self._card
        if asked and asked.spot and asked.spot.state in ("closer", "which") and i < len(asked.spot.places):
            spot = asked.spot
            spot.places, spot.state = [spot.places[i]], "going"
            threading.Thread(target=self._go, args=(asked, spot), daemon=True).start()
            self.changed.emit()

    def _digit(self, n: int) -> bool:
        choosing = bool(self._card and self._card.spot and self._card.spot.state in ("closer", "which"))
        if choosing:
            self.choose(n - 1)
        return choosing

    @Slot()
    def everywhere(self) -> None:
        """The place in the chat wasn't all they wanted to know."""
        if self._card and self._card.stage == "done" and not self._card.answer:
            self._card.front = None
            self._ask(self._card, self._card.question)

    def follow(self) -> None:
        """Start or stop following chats, as the switch says."""
        on = chats.follows(self.config)
        if on and not self._chats:
            self._chats = Chats()
        elif not on and self._chats:
            there, self._chats = self._chats, None
            there.close()
            jump.forget()
        presence.chats(on)

    @Slot()
    def forgetChats(self) -> None:
        """Delete all that is kept of chats."""
        there = self._chats or (Chats() if chats.FILE.exists() else None)
        if there:
            there.forget()
            if there is not self._chats:
                there.close()
        jump.forget()
        for asked in (self._card, self._home):
            if asked:
                asked.spot = None
        self.changed.emit()

    @Slot(result=bool)
    def keepsChats(self) -> bool:
        if not chats.FILE.exists():
            return False
        there = self._chats or Chats()
        try:
            return not there.empty()
        finally:
            if there is not self._chats:
                there.close()

    def _on_done(self, asked: Asked, answer: Answer | None) -> None:
        asked.stage, asked.answer = "done", answer
        if asked is self._card and not answer:  # the place in the chat was all they wanted
            self._leave.start()
        elif asked is self._card:
            self._leave.start()
            if self.config["read_aloud"] and not asked.again and not (self._notes and self._notes.active):
                aloud.say(answer.text if answer.found else answer.trouble or recall.NOT_FOUND)
        self.changed.emit()

    def standing(self) -> tuple[Asked, str] | None:
        """The question on the card, and how far it is."""
        return (self._card, self._card.stage) if self._card else None

    def corrected(self, id_: int) -> None:
        """A dictation says something else now. An answer that comes from it, or is just being written, is worked out again from the words as they are."""
        for place in ("_card", "_home"):
            asked = getattr(self, place)
            if asked and (asked.stage == "looking" or asked.stage == "done" and asked.answer and any((m.source, m.ref) == ("history", id_) for m in asked.answer.sources)):
                once_more = Asked("looking", again=True)
                setattr(self, place, once_more)
                self._ask(once_more, asked.question, asked.answer.question if asked.answer else "")

    @contextmanager
    def turn(self, for_agent: bool = False):
        """One question at a time: there is one model. A person comes before all the agents that wait."""
        if for_agent:
            while any(asked and asked.stage == "looking" for asked in (self._card, self._home)) or not self._one.acquire(blocking=False):
                time.sleep(0.05)
        else:
            self._one.acquire()
        try:
            yield
        finally:
            self._one.release()

    # --- what the card and Home show -----------------------------------------------------------------------------
    def _view(self, asked: Asked | None) -> dict:
        """stage ("" for nothing), question, text (the answer), note (instead of one, or above the passages), sources [{label, words}], by, more (the passages are the answer, because there's no model to write one)"""
        view = {"stage": "", "question": "", "text": "", "note": "", "sources": [], "by": "", "more": False, "spot": "", "spotNote": "", "places": []}
        if not asked:
            return view
        a = asked.answer
        view |= {"stage": asked.stage, "question": asked.question}
        if s := asked.spot:
            view |= {"spot": s.state, "spotNote": _SPOT[s.state], "places": [{"label": chats.stamp(p, s.chat), "words": chats.excerpt(p)} for p in s.places]}
        if not a:
            return view
        by, away = recall.who_reads(self.recall.client)
        view["sources"] = [{"label": recall.stamp(m), "words": recall.excerpt(m)} for m in a.sources[:4]]
        if asked.stage != "done":
            return {**view, "text": a.text, "note": "" if a.text else "This looks close:" if a.sources else ""}
        if a.found:
            view |= {"text": a.text, "by": f"Written by {by} from {a.read} passages" if away else f"Written on {by}" if by == "this computer" else f"Written by {by}" if by else ""}
        elif a.trouble:
            view["note"] = f"{a.trouble}. This fits best:" if a.sources else a.trouble
        elif a.by or not a.sources:
            view["note"] = recall.NOT_FOUND + (" The closest things you said:" if a.sources else "")
        else:
            view |= {"note": "This fits best:", "more": True}
        return view

    card = Property("QVariantMap", lambda s: s._view(s._card), notify=changed)
    home = Property("QVariantMap", lambda s: s._view(s._home), notify=changed)
    canSpeak = Property(bool, lambda s: s._voice, notify=changed)

    @Slot()
    def findVoice(self) -> None:
        """Is there a voice on this system? Asking can take seconds and may start the system's speech service, so only Settings wants to know."""
        threading.Thread(target=lambda: self._voiced.emit(bool(aloud.command())), daemon=True).start()

    def _on_voiced(self, found: bool) -> None:
        self._voice = found
        self.changed.emit()

    def _what(self) -> str:
        """What is searched, and where."""
        if not self.recall.memory.ready:
            return self.recall.memory.trouble + "."
        kinds = [k for k, on in (("dictations", "memory_dictations"), ("recordings", "memory_recordings"), ("work with agents", "memory_agents")) if self.config[on]]
        said = " and ".join([", ".join(kinds[:-1]), kinds[-1]] if len(kinds) > 1 else kinds)
        return f"Searches your {said}, on this computer." if kinds else "Everything is switched off, so there's nothing to search."
    searched = Property(str, _what, notify=changed)

    def _who(self) -> str:
        """Who writes the answers, and what they get to see."""
        by, away = recall.who_reads(self.recall.client)
        if not by:
            return "Needs a larger model, which you can add on the Models page. Without one you see the passages themselves."
        if by == "this computer":
            return "The notes model on this computer writes it. Nothing is sent anywhere."
        return f"{by[:1].upper() + by[1:]} writes it. It gets your question and up to {recall.PASSAGES} passages, never the whole history."
    writer = Property(str, _who, notify=changed)
    canWrite = Property(bool, lambda s: bool(recall.who_reads(s.recall.client)[0]), notify=changed)

    # --- Home ------------------------------------------------------------------------------------------------------
    @Slot(str, result=bool)
    def isQuestion(self, words: str) -> bool:
        return recall.is_question(words)

    @Slot(str)
    def ask(self, question: str) -> None:
        """Asked in the search box. An empty one takes the answer away."""
        if not question.strip():
            self._home = None
            return self.changed.emit()
        if self._home and self._home.question == question.strip() and self._home.stage != "done":
            return
        self._home = Asked("looking")
        self._ask(self._home, question.strip())

    # --- buttons ------------------------------------------------------------------------------------------------------
    def _words(self, asked: Asked | None) -> str:
        a = asked.answer if asked else None
        if asked and asked.spot and asked.spot.places and not (a and a.found):
            return asked.spot.places[0].text
        return a.text or (a.sources[0].text if a.sources else "") if a else ""

    @Slot(bool)
    def copy(self, card: bool) -> None:
        QGuiApplication.clipboard().setText(self._words(self._card if card else self._home))
        if card:
            self.close()
            self.engine.tell("Copied")

    @Slot()
    def typeIt(self) -> None:
        """Into the app in front, like a dictation. On one line: in a terminal, a line break sends it off."""
        words = " ".join(recall.harmless(self._words(self._card)).split())
        front = self.engine.desktop.focused() or {}
        unknown = not front.get("class")  # on Wayland
        if (front.get("terminal") or unknown) and self._card and self._card.answer and self.recall.memory.private(self._card.answer.sources):
            where = "where LibreWispr can't see the app" if unknown else "into a terminal"
            return self.engine.tell(f"That's from a recording you've hidden from agents, so it isn't typed {where}", "An agent may be running there. You can copy it.")
        self.close()
        self.engine.paste_text(words)

    @Slot(bool, int)
    def open(self, card: bool, i: int) -> None:
        asked = self._card if card else self._home
        if asked and asked.answer and i < len(asked.answer.sources):
            m = asked.answer.sources[i]
            if card:
                self.close()
            self.opened.emit(m.source, m.ref, m.n)

    @Slot()
    def talk(self, by_program: bool = False) -> None:
        """Ask by voice without holding a key: the card's button for one more question, and Home's microphone. A program that asks for it gets no key pressed in a terminal."""
        self._by_program = by_program
        self.engine.ask_hands_free()
        self._by_program = False

    @Slot(bool)
    def linger(self, on: bool) -> None:
        if self._card and self._card.stage == "done":
            self._leave.stop() if on else self._leave.start()

    @Slot()
    def close(self) -> None:
        listening = self._card is not None and self._card.stage == "listening"
        self._card = None
        self._leave.stop()
        aloud.hush()
        if listening and self.engine.asking:
            self.engine.cancel(silent=True)
        self.changed.emit()

    def forget(self) -> None:
        """Something was deleted. The answers so far may have come from it."""
        self.recall.forget()
        aloud.hush()
        for asked in (self._home, self._card):
            if asked and asked.stage != "done":  # it goes on, and shows what is still there
                asked.answer = None
        self._home = self._home if self._home and self._home.stage != "done" else None
        self._card = self._card if self._card and self._card.stage != "done" else None
        self.changed.emit()

    def apply_config(self) -> None:
        """A switch was changed: take in or drop that part of the index."""
        self.follow()
        threading.Thread(target=self.recall.memory.refresh, daemon=True).start()
        self.changed.emit()
