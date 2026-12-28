"""Asking about what was said, in the app: by voice from any window, with a card for the answer, and in Home's search box.

Nothing happens here with what is found except showing it. It's typed into another app only when the user presses the button for that."""
from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from functools import partial

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication

from . import aloud, chats, connect, jump, presence, recall, route
from .chats import Chats, Place
from .recall import Answer, Recall

STAY_MS = 90_000  # how long an answer stays on the screen, unless the mouse is on it


@dataclass(eq=False)
class Spot:
    """Where something was said in the chat in front."""
    chat: dict
    places: list[Place]
    state: str = ""  # none | which (the user has to say) | going | there, type, old, stayed: jump.py | apart, behind, new: it can't be looked into
    at: int = -1     # which of them that is about
    turn: int = -1   # and the one that the user took last
    weak: bool = False  # none of them fits well


@dataclass(eq=False)
class Asked:
    """One question on its way, and what came of it."""
    stage: str  # listening | looking (nothing yet, or only the passages) | done
    question: str = ""
    answer: Answer | None = None
    again: bool = False  # asked once more by itself, because something in it was corrected
    front: threading.Thread | None = None  # finds out which chat is in front
    chat: dict | None = None
    where: tuple[list[str], list[int]] | None = None  # the pane or the process that it is in
    claude: bool = False  # Claude Code is in front, and LibreWispr doesn't know the chat
    ticket: jump.Ticket | None = None
    spot: Spot | None = None


NOWHERE = "Not found, neither in this chat nor in anything else you've said."
_SPOT = {"": "", "going": "Found in this chat.", "none": "Not found in this chat.", jump.THERE: "Found in this chat. Your terminal has gone there.", jump.TYPE: "Found in this chat. Type /there in Claude Code to go to it.",
         jump.OLD: "Found in this chat. It was said before the chat was shortened, so it's no longer on the screen.", jump.STAYED: "Found in this chat. It's no longer in the terminal.",
         "apart": "LibreWispr can't look into this chat, because Claude Code isn't connected.", "behind": "LibreWispr can't look into this chat, because its plugin in Claude Code is too old.",
         "new": "LibreWispr doesn't know this chat yet. If it was open before you connected Claude Code, type /reload-plugins there."}


class Asking(QObject):
    changed = Signal()
    connects = Signal()  # they want to connect Claude Code
    opened = Signal(str, int, int)  # where a source is: its kind of entry, which one, and which part of it
    _first = Signal(object, object)
    _done = Signal(object, object)
    _voiced = Signal(bool)
    _spotted = Signal(object, object, int, str)
    forgot = Signal(bool)  # all chats, or it didn't work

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
        engine.asked, engine.choosing, engine.choose = self.listen, self._choosing, lambda n: self.choose(n - 1)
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
            presence.chats(True, asked=True)  # while they talk, what has been said in the last minutes comes in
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
            asked.where = (panes, pids) if len(panes) + len(pids) == 1 else None
            asked.chat = there.found_at(*panes, pids=pids) if asked.where else None
            asked.claude = bool(asked.where and not asked.chat) and route.shown(route.tabs_in_front(self.engine.desktop, target), target.get("title", ""))[0] == "claude"
        except Exception:  # it's only a bonus
            pass
        if not asked.chat:
            self.recall.warm()

    def _in_chat(self, asked: Asked, question: str, personal) -> bool:
        """Look in the chat first. True if that is all that was asked for."""
        asked.front.join(3)
        there, chat = self._chats, asked.chat
        if there and not chat and asked.where:
            with suppress(Exception):
                chat = asked.chat = there.found_at(*asked.where[0], pids=asked.where[1])  # one that has just begun came in while they talked
                if not chat and asked.claude:
                    self._spotted.emit(asked, Spot({}, []), -1, {"": "new", "old": "behind"}.get(connect.lacks(), "apart"))
        if not there or not chat:
            return False
        try:
            look = there.look(question, chat["id"], personal)
        except Exception:  # the file is damaged or gone. It's only a copy
            return False
        spot = Spot(chat, look.places, weak=look.weak)
        if look.clear:
            self._spotted.emit(asked, spot, 0, "going")
            self._go(asked, spot, 0, asked.ticket)
        else:
            self._spotted.emit(asked, spot, -1, "which" if look.places else "none")
        return bool(look.places) and chats.wants_place(question)

    def _go(self, asked: Asked, spot: Spot, i: int, ticket: jump.Ticket | None) -> None:
        there, p = self._chats, spot.places[i]
        self._spotted.emit(asked, spot, i, jump.go(spot.chat, p.row, p.text, ticket, there.after(p.id) if there else ""))

    def _on_spotted(self, asked: Asked, spot: Spot, at: int, state: str) -> None:
        if spot.turn not in (-1, at) and at >= 0:  # they have taken another one since
            return
        spot.at, spot.state, asked.spot = at, state, spot
        self.changed.emit()

    @Slot(int)
    def choose(self, i: int) -> None:
        """The user takes one of the places, also after having been taken to another one. That is as good a reason for one key as the question was."""
        spot = self._card.spot if self._card else None
        if spot and 0 <= i < len(spot.places) and i != spot.at:
            spot.turn = spot.at = i
            spot.state = "going"
            if self._card.stage == "done":
                self._leave.start()
            threading.Thread(target=self._go, args=(self._card, spot, i, jump.Ticket()), daemon=True).start()
            self.changed.emit()

    def _choosing(self) -> bool:
        """Is there a list of places that the user can take one from?"""
        spot = self._card.spot if self._card else None
        return bool(spot and spot.places and (len(spot.places) > 1 or spot.at < 0))

    @Slot()
    def showConnect(self) -> None:
        """Where Claude Code can be connected, and what that would change."""
        self.close()
        self.connects.emit()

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
        def work() -> None:  # many of them take a moment, and somebody else may just be writing
            done = True
            try:
                if chats.FILE.exists():
                    there = Chats()
                    try:
                        there.forget()
                    finally:
                        there.close()
            except sqlite3.Error:
                done = False
            self.forgot.emit(done)
        threading.Thread(target=work, daemon=True).start()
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
        view = {"stage": "", "question": "", "text": "", "note": "", "sources": [], "by": "", "more": False, "spot": "", "at": -1, "spotNote": "", "places": [], "apart": False}
        if not asked:
            return view
        a = asked.answer
        view |= {"stage": asked.stage, "question": asked.question}
        if s := asked.spot:
            many = len(s.places) > 1
            note = _SPOT.get(s.state) or ("Nothing fits well. " + ("These come closest." if many else "This comes closest.") if s.weak else "It could be one of these." if many else "It could be this one.")
            view |= {"spot": s.state, "apart": s.state in ("apart", "behind"), "at": s.at, "spotNote": note, "places": [{"label": chats.stamp(p, s.chat), "words": p.short or chats.excerpt(p)} for p in s.places]}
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
        elif not a.sources and view["spot"] == "none":  # once is enough
            view["spotNote"] = NOWHERE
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
            return chats.whole(asked.spot.places[max(0, asked.spot.at)].text)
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
