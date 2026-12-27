"""Rewriting the text that is marked: choosing how, and a look at what came of it.

The dictation key and R do the first of the saved ones. Whoever keeps the key down a little longer sees all of them at the pill, and chooses by number, with the arrows, by pressing R again or by
saying its name. Whoever talks first and then presses R gets their own words rewritten before they are typed.

Afterwards a small card shows for a few seconds what was done, with a way back. Neither ever gets the keyboard, and both are gone as soon as somebody goes on typing."""
from __future__ import annotations

import re
import secrets
import threading
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from html import escape

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from . import engine as engines
from . import locallm, ours, redo, text
from .redo import Saved

SHOW_MS = 260     # held for longer than this, the list comes up. Whoever only wants the first one never sees it
AFTER_MS = 7000   # so long the card stays afterwards
LOOK_MS = 25_000  # and once somebody has asked what changed
_POLITE = set("please thanks thank you can could would now just make do it this that the a one number text into to be use take rewrite bitte mach es das den die nummer por favor hazlo".split())
_COUNT = {w: n for n, row in enumerate(("one first eins erste uno", "two second zwei zweite dos", "three third drei dritte tres", "four fourth vier vierte cuatro", "five fifth fünf fünfte cinco", "six sixth sechs sechste seis",
                                        "seven seventh sieben siebte siete", "eight eighth acht achte ocho", "nine ninth neun neunte nueve"), 1) for w in row.split()} | {str(n): n for n in range(1, 10)}


def saved(entry: dict) -> Saved:
    """An entry in the settings. A ready one that nobody has changed is only its key there, and gets better when it does here. With an order of its own, nobody knows any more what has to be true of the answer."""
    kind = next((k for k in redo.READY if k == entry.get("id")), "")
    name, order = redo.READY.get(kind, ("", ""))
    mine = str(entry.get("order") or "").strip()
    return Saved(kind if not mine or mine == order else "", str(entry.get("name") or name).strip(), mine or order)


@dataclass
class Last:
    """What was rewritten last, only in memory, and only until the next one."""
    saved: Saved | None  # None if it was said and not one of the saved ones
    name: str
    before: str
    after: str
    caret: engines.Caret | None
    ours: bool           # the text before was typed by LibreWispr as well, rather than marked
    session: object      # with what was marked, letter by letter
    others: list[str] = field(default_factory=list)  # the versions before this one


class Rewrites(QObject):
    changed = Signal()
    listChanged = Signal()
    modelChanged = Signal()

    def __init__(self, hub):
        super().__init__(hub)
        self.hub, self.engine, self.config, self.client = hub, hub.engine, hub.config, hub.client
        self._open = self._shown = False
        self._about, self._at = "marked", 0
        self._last: Last | None = None
        self._due: tuple | None = None   # what is being typed just now
        self._card = self._looking = False
        self._working = None             # the session that is at it
        self._fetching = ""              # the model that was asked for from the pill
        self._soon = QTimer(self, interval=SHOW_MS, singleShot=True)
        self._soon.timeout.connect(self._show)
        self._gone = QTimer(self, interval=AFTER_MS, singleShot=True)
        self._gone.timeout.connect(self.close)
        self.engine.rewrites = self
        self.engine.typed.connect(lambda words, _follows: self.typed(words))
        self.engine.lookedAway.connect(self.close)
        self.engine.changed.connect(self._look_over)
        hub.configChanged.connect(self.listChanged)
        hub.listsChanged.connect(self.listChanged)
        hub.modelsChanged.connect(self._models)
        self.engine.keys.set_letters(self.engine._letters())

    # --- the saved ones ---------------------------------------------------------------------------------------
    def _entries(self) -> list[dict]:
        gone = self.hub._gone["rewrite"]
        return [r for r in self.config["rewrites"] if isinstance(r, dict) and r.get("id") not in gone and saved(r).order]

    def _all(self) -> list[dict]:
        return [{"id": r.get("id", ""), "n": n, "name": s.name, "order": s.order, "what": redo.WHAT.get(s.kind, s.order), "changed": r.get("id") in redo.READY and (s.kind == "" or s.name != redo.READY[r["id"]][0])} for n, r in enumerate(self._entries(), 1) for s in [saved(r)]]

    all = Property(list, _all, notify=listChanged)
    missing = Property(int, lambda s: len(set(redo.READY) - {r.get("id") for r in s._entries()}), notify=listChanged)  # how many of the ready ones were taken away

    def _store(self, entries: list[dict]) -> None:
        self.hub.configure({"rewrites": entries})

    @Slot(str, str, str)
    def save(self, id_: str, name: str, order: str) -> None:
        """A new one, or another wording for one that is there."""
        self.hub.emptyBin()
        name, order = " ".join(name.split()), order.strip()
        ready = redo.READY.get(id_, ("", ""))
        entry = {"id": id_ or f"own-{secrets.token_hex(4)}", **({"name": name} if name != ready[0] else {}), **({"order": order} if order != ready[1] else {})}
        entries = self._entries()
        self._store([entry if r["id"] == id_ else r for r in entries] if any(r.get("id") == id_ for r in entries) else [*entries, entry])

    @Slot(str)
    def asBefore(self, id_: str) -> None:
        """A ready one, the way it was at the start."""
        self._store([{"id": id_} if r.get("id") == id_ else r for r in self._entries()])

    @Slot(str, int)
    def move(self, id_: str, by: int) -> None:
        self.hub.emptyBin()
        entries = self._entries()
        at = next((i for i, r in enumerate(entries) if r.get("id") == id_), -1)
        if at >= 0 and 0 <= at + by < len(entries):
            entries.insert(at + by, entries.pop(at))
            self._store(entries)

    @Slot()
    def bringBack(self) -> None:
        """The ready ones that were taken away, at the end."""
        self.hub.emptyBin()
        entries = self._entries()
        self._store([*entries, *({"id": k} for k in redo.READY if k not in {r.get("id") for r in entries})])

    def drop(self, id_: str) -> None:
        self._store([r for r in self.config["rewrites"] if not (isinstance(r, dict) and r.get("id") == id_)])

    def called(self, words: str, by_number: bool = False) -> Saved | None:
        """The one that was called by its name: "shorter", or "make it more formal, please"."""
        said = re.findall(r"\w+", words.lower())
        if not said or len(said) > 12:
            return None
        ours = [saved(r) for r in self._entries()]
        if by_number and (n := [_COUNT[w] for w in said if w in _COUNT]) and all(w in _POLITE or w in _COUNT for w in said) and n[0] <= len(ours):
            return ours[n[0] - 1]
        named = [(re.findall(r"\w+", s.name.lower()), s) for s in ours]
        short = [w for w in said if w not in _POLITE]
        for name, s in named:
            if name in (said, short) or [w for w in name if w not in _POLITE] == short and short:
                return s
        # Speech models write a word that stands alone in many ways: "friendly er".
        close = [s for name, s in named if SequenceMatcher(None, "".join(name), "".join(short)).ratio() > 0.86] if by_number and short else []
        return close[0] if len(close) == 1 else None

    # --- the list at the pill ---------------------------------------------------------------------------------
    def _rows(self) -> list[dict]:
        if not self._open:
            return []
        out = [{"n": str(n) if n < 10 else "", "name": s.name, "what": "do"} for n, s in enumerate(map(saved, self._entries()), 1)]
        if self._last and self._about == "marked" and self._can_undo():
            out += [{"n": "", "name": "Undo the last one", "what": "undo"}, *([{"n": "", "name": "The last one again, in other words", "what": "again"}] if self._last.saved else [])]
        return out

    isOpen = Property(bool, lambda s: s._open, notify=changed)
    shown = Property(bool, lambda s: s._open and s._shown, notify=changed)
    rows = Property(list, _rows, notify=changed)
    at = Property(int, lambda s: s._at, notify=changed)
    title = Property(str, lambda s: "Rewrite what you've said" if s._about == "said" else "Rewrite what's marked", notify=changed)
    hint = Property(str, lambda s: "Let go to start." if s._about == "said" else "Let go to start. You can also say the name.", notify=changed)

    def key(self, what: str, held: float = 0.0) -> None:
        """R was pressed together with the dictation key, or something else after it."""
        if not self._open:
            return self._begin(held) if what == "rewrite" else None
        count = len(self._rows())
        if what in ("rewrite", "next", "previous"):
            self._at = (self._at + (-1 if what == "previous" else 1)) % count
        elif int(what) <= len(self._entries()):
            self._at = int(what) - 1
        return self._show()

    def _begin(self, held: float) -> None:
        e = self.engine
        s = e.session
        if s and (s.reply or s.asking or e.free) or not self._entries():
            return
        # Somebody who has talked already means what they've said. In the first second that can't be: what sounds like a voice is the room.
        self._open, self._shown, self._at, self._about = True, False, 0, "said" if s and held >= engines.SHORTCUT_S and e.spoke else "marked"
        if self._about == "said" and s.category == "prompts":  # whoever talks to an agent most likely wants this one
            self._at = next((i for i, r in enumerate(self._entries()) if saved(r).kind == "prompt"), 0)
        if s and self._about == "marked":
            e._editing = s.editing = True
            s.press_enter = False
        if self._about == "marked":
            e._certain.stop()  # no sound any more: it may be over at once
        e.keys.capture_escape(True)
        self._soon.start()
        e.changed.emit()
        self.changed.emit()

    def _show(self) -> None:
        self._soon.stop()
        if self._open:
            if not self._shown:  # not for a slip of the finger, because it takes gigabytes
                threading.Thread(target=self.client.wake_editor, name="sotto-editor", daemon=True).start()
            self._shown = True
            self.changed.emit()

    def shut(self) -> None:
        """The recording is over, or was thrown away."""
        self._soon.stop()
        if self._open:
            self._open = self._shown = False
            self.changed.emit()

    def stop(self) -> bool:
        """Escape. True if it was about this."""
        if self._open:
            self.shut()
            if self.engine.recorder:
                self.engine.cancel(silent=True)
            else:
                self._free_escape()
            return True
        session = self._working
        if not session or session not in self.engine.pending or self.engine.recorder:
            return False
        session.halt.set()
        if session.then:  # what was said is typed all the same
            return True
        session.abandon()
        self.engine.pending.remove(session)
        self._look_over()
        self.engine.tell("Stopped", "Your text is as it was.")
        return True

    @Slot()
    def go(self) -> None:
        """The dictation key went up."""
        e, rows, seen, about = self.engine, self._rows(), self._shown, self._about
        row, entries = rows[self._at], self._entries()
        chosen = saved(entries[self._at]) if row["what"] == "do" else None
        self.shut()
        self._free_escape()
        session = e.session
        if about == "said" and session:
            session.then, session.may_begin = chosen, False
            e.stop()
            return self._work(session)
        if chosen and session and seen and self.client.can_edit and e.spoke:  # they may have said which one. If it's no name, it was the room, and the marked one counts
            session.order, session.latest, session.called = chosen, e.latest(), lambda words: self.called(words, by_number=True)
            e.stop()
            return self._work(session)
        if e.recorder:
            e.cancel(silent=True)
        return self.do(chosen) if chosen else self.undo() if row["what"] == "undo" else self.again()

    def do(self, which: Saved) -> None:
        if not self.client.can_edit:
            return self.fetch_first()
        self.close()
        return self._work(self.engine.rewrite(which))

    @Slot(int)
    def choose(self, at: int) -> None:
        """A row was clicked, in the list or in the pill's menu."""
        if self._open:
            self._at = at
            return self.changed.emit()
        entries = self._entries()
        return self.do(saved(entries[at])) if at in range(len(entries)) else None

    def command(self, which: str) -> None:
        """`librewispr rewrite`, with a name, a number, "undo" or "again" behind it if it isn't the first one. While somebody dictates hands-free, it ends that and is about their words."""
        e, entries = self.engine, self._entries()
        if which in ("undo", "again"):
            return self.undo() if which == "undo" else self.again()
        chosen = self.called(which, by_number=True) if which else saved(entries[0]) if entries else None
        if not chosen:
            return e.tell(f"Nothing is saved as “{which[:40]}”" if which else "Nothing is saved for this yet", "Rewrites in LibreWispr's window has the list.")
        if (session := e.session) and e.recorder and e.spoke and self.client.can_edit:
            session.then, session.may_begin = chosen, False
            e.stop()
            return self._work(session)
        if e.recorder:
            e.cancel(silent=True)
        return self.do(chosen)

    def _work(self, session) -> None:
        self._working = session
        if session and not self.engine.recorder:
            self.engine.keys.capture_escape(True)  # for as long as it takes, Escape stops it

    def _look_over(self) -> None:
        """Is it still at it?"""
        if self._working and self._working not in self.engine.pending and self._working is not self.engine.session:
            self._working = None
            self._free_escape()

    def _free_escape(self) -> None:
        e = self.engine
        if not e.recorder and not (self._working and self._working in e.pending):
            e.keys.capture_escape(bool(e.cards and e.cards.sending))

    def failed(self, session, result: dict) -> None:
        """Nothing was changed. Say why, and give away what came back, for whoever wants to read it."""
        e, why = self.engine, result.get("why", "")
        if result.get("unmarked"):
            return e.tell(result["error"], "Or talk first: press the key for rewriting before you let go, and what you've just said is rewritten." if e.keys.LAST and e._ended else "")
        if words := result.get("words", ""):
            return e.offer(result["error"], "Copy the new one", lambda: self.hub.copy(words.strip()), why)
        return e.tell(result["error"], why)

    # --- the model for it -------------------------------------------------------------------------------------
    def _wanted(self) -> str:
        """Any of those that write notes can do it, so one that is on its way already will do."""
        return next((n for n in self.config["coming"] if n in locallm.NOTES_MODELS), locallm.recommended_for_rewriting())

    def _model(self) -> dict:
        name = self._wanted()
        m, job = locallm.NOTES_MODELS[name], self.hub._jobs.get(name, {})
        return {"there": self.client.can_edit, "name": m["label"], "size": f"{m['mb'] / 1000:.1f} GB", "possible": locallm.available(name), "busy": bool(job) and not job["error"], "share": job.get("progress", 0), "waits": job["stage"] if job.get("waits") else "", "trouble": job.get("error", "")}

    model = Property(dict, _model, notify=modelChanged)

    def fetch_first(self) -> None:
        m = self._model()
        if m["busy"]:
            return self.engine.tell("The model for rewriting is on its way", f"{m['share'] * 100:.0f}% of {m['size']}. You'll be told when it's there.")
        if not m["possible"]:
            return self.engine.offer("Rewriting needs a larger model", "Open Models", self.engine.wantsModels.emit, "One on a server or behind an API key")
        return self.engine.offer("Rewriting needs a model of its own", f"Download, {m['size']}", self.fetch, "The one for clean-up can only tidy up. This one runs on your computer too.", seconds=15)

    @Slot()
    def fetch(self) -> None:
        self._fetching = self._wanted()
        self.hub.alsoDownload(self._fetching)

    def _models(self) -> None:
        """A model came or went. Whether the key is ours depends on that."""
        self.engine.keys.set_letters(self.engine._letters())
        if self._fetching and self.client.can_edit:
            self._fetching = ""
            self.engine.mention("Rewriting is ready", f"Mark some text, hold {self.engine.hotkeyLabel} and press {self.config['rewrite_key'].upper()}." if "rewrite" in self.engine._letters().values() and self.engine.keys.LAST
                             else "Mark some text, then right-click the pill.")
        self.modelChanged.emit()

    # --- afterwards -------------------------------------------------------------------------------------------
    def typing(self, session, result: dict) -> None:
        """This is about to be typed."""
        ours = "edit" not in result or bool(result.get("latest"))
        kept = [*session.others, *([self._last.after] if session.others and self._last and self._last.after not in session.others else [])]
        self._due = Last(result.get("saved"), result["raw"] if "saved" not in result else result["saved"].name, result["before"], result["text"], None, ours, session, kept)

    def typed(self, words: str) -> None:
        """Some words of ours were typed."""
        due = self._due
        if not due or words.strip() not in due.after:
            self._last, self._due = None if not due else self._last, None  # the way back is only for the last thing that was typed
            return self._drop()
        self._due, due.caret = None, self.engine._caret
        self._last, self._card, self._looking = due, True, False
        self._gone.start(AFTER_MS)
        self.engine.raisePill.emit()
        self.changed.emit()

    def _can_undo(self) -> bool:
        last, e = self._last, self.engine
        if not last or not last.caret or e._caret is not last.caret:
            return False
        return self._can_reach(last.after.strip()) if last.ours else e.can_take_back(last.caret.target)

    def _can_reach(self, words: str) -> bool:
        """Can they be exchanged where they stand, without being marked?"""
        target, desktop = self._last.caret.target, self.engine.desktop
        return bool(ours.box(target)) or bool(getattr(desktop, "swap", None)) and engines.can_reach(target, words)

    def _view(self) -> dict:
        last = self._last
        if not last:
            return {"title": "", "detail": "", "undo": "", "again": False, "changes": "", "read": ""}
        parts = redo.changes(last.before, last.after)
        before, after = text.length(last.before), text.length(last.after)
        n = sum(how != "same" and bool(words.strip()) and not (how == "new" and i and parts[i - 1][0] == "gone") for i, (how, words) in enumerate(parts))
        lost = redo.gone(last.before, last.after)
        return {"title": last.name if len(last.name) < 34 else last.name[:32].rstrip() + "…",
                "detail": f"Without {redo.some(lost)} now" if lost else f"{before} words, now {after}" if after < before * 0.8 or not parts else f"{n} {'place' if n == 1 else 'places'} changed",
                "undo": "Undo" if self._can_undo() else "Copy the old one", "again": last.saved is not None and self._can_undo(), "changes": self._marked_up(parts) if self._looking else "",
                "read": "; ".join(f"{'taken out' if how == 'gone' else 'put in'}: {words.strip()}" for how, words in parts if how != "same" and words.strip()) or f"Before: {last.before.strip()} Now: {last.after.strip()}"}

    def _marked_up(self, parts: list[tuple[str, str]]) -> str:
        """For the card. Struck out and underlined, so that nobody depends on the colours."""
        def html(words: str) -> str:
            return escape(words).replace("\n", "<br>")
        if not parts:
            return f"<font color='#8F8D80'>Before</font><br>{html(self._last.before.strip())}<br><br><font color='#8F8D80'>Now</font><br>{html(self._last.after.strip())}"
        looks = {"same": "{}", "gone": "<font color='#F08A72'><s>{}</s></font>", "new": "<font color='#8FD6B5'><u>{}</u></font>"}
        return "".join(looks[how].format(html(words)) + (" " if how == "gone" and after and after[0] == "new" and not words[-1].isspace() and not after[1][0].isspace() else "") for (how, words), after in zip(parts, [*parts[1:], None]))

    card = Property(bool, lambda s: s._card, notify=changed)
    looking = Property(bool, lambda s: s._card and s._looking, notify=changed)
    view = Property(dict, _view, notify=changed)

    @Slot()
    def look(self) -> None:
        """What changed?"""
        self._looking = not self._looking
        self._gone.start(LOOK_MS if self._looking else AFTER_MS)
        self.changed.emit()

    @Slot(bool)
    def linger(self, on: bool) -> None:
        """It stays for as long as the mouse is on it."""
        if self._card:
            self._gone.stop() if on else self._gone.start(LOOK_MS if self._looking else 2500)

    @Slot()
    def close(self) -> None:
        self._drop()

    def _drop(self) -> None:
        self._gone.stop()
        if self._card:
            self._card = self._looking = False
            self.changed.emit()

    @Slot()
    def undo(self) -> None:
        """The text as it was. Where it stands if that is certain to hit the right words, or else on the clipboard."""
        last, e = self._last, self.engine
        if not last:
            return e.tell("There's nothing to undo")

        def otherwise() -> None:
            def old():
                data = engines.plain((last.session.selection or last.before).strip())
                if last.session.html:
                    data.setHtml(last.session.html)
                return data
            e._copy(old)
            e.tell(f"Your old text is copied. Press {engines.PASTE} to paste it")
        can = self._can_undo()
        self._drop()
        self._last = None
        if not can:
            return otherwise()
        if last.ours:
            return e.correct(last.after.strip(), last.before.strip(), lambda ok: ok or otherwise())()
        return self._once_up(lambda: e.take_back(last.caret) or otherwise())

    def _once_up(self, then, waited: int = 0) -> None:
        """With a key held down, ours would be another shortcut."""
        if self.engine.desktop.modifiers_down() and waited < 1500:
            return QTimer.singleShot(15, lambda: self._once_up(then, waited + 15))
        return then()

    @Slot()
    def again(self) -> None:
        """Another version of it, from the text as it was at the beginning."""
        last = self._last
        if not last or not last.saved:
            return self.engine.tell("There's nothing to do again")
        self._drop()
        return self._work(self.engine.rewrite(last.saved, last))

    def replace(self, session, result: dict) -> None:
        """Another version is there, and takes the place of the one before. For that, the program first gets back the text it had, by its own undo, and only if that is marked then
        is it replaced."""
        last, e, new = self._last, self.engine, result["text"]

        def leave(why: str) -> None:
            e._books.append((session, result, "", 0))
            e._last_text, e._last_id, e._last_raw = new, 0, ""
            e._leave(new, why)

        def seen(value: str) -> None:
            if value != last.session.selection:
                return beside()
            result["there"] = True
            e.outbox.insert(0, (session, result))
            return QTimer.singleShot(0, e._flush)

        def beside() -> None:
            """The old text is back, but isn't marked, as in Qt's programs. The cursor may well be behind it."""
            words = last.session.selection.strip()
            if last.session.html or not self._can_reach(words):
                return leave(LEFT)
            e._caret = last.caret._replace(text=words)
            return e.correct(words, new.strip(), lambda ok: done() if ok else leave(LEFT))()

        def done() -> None:
            e._books.append((session, result, last.caret.target.get("class", ""), 0))
            self.typed(new)

        def back() -> None:
            if not e.take_back(last.caret):
                return leave("Another version is copied")
            e._pasting = True  # nothing else may come in between
            QTimer.singleShot(150, look)

        def look() -> None:
            e._pasting = False
            e._look_at_marked(seen)
        LEFT = "Your text is as it was. Another version is copied"
        if not last or not self._can_undo():
            return leave("Another version is copied")
        self.typing(session, result)
        if last.ours:
            result["latest"], result["there"], result["was"] = True, True, last.after
            e.outbox.insert(0, (session, result))
            return QTimer.singleShot(0, e._flush)
        return self._once_up(back)
