"""The Devices section in Settings, and `librewispr sync`: runs sync.py on a thread of its own, so that nothing here ever waits for the network."""
from __future__ import annotations

import json
import queue
import secrets
import sqlite3
import threading
import time
from contextlib import suppress
from datetime import date, datetime

import segno
from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from . import aside, sealed
from .aside import in_numbers
from .config import DATA_DIR, Config
from .kept import Styles
from .sealed import Broken
from .store import Store, day_name
from .sync import ComeIn, LetIn, Sync, Trouble, device_name, read_link

EVERY_S = 60             # look for news this often
AT_MOST_S = 900          # and this often when the server can't be reached
SOON_MS = 3000           # after a change here, wait for more of them before sending
LOOK_S = 1.5             # while another device is being let in
KEEN_S, KEEN_FOR_S = 3, 45  # and when it's in, until it shows up in the list
NOTHING = {"on": False, "stage": "", "busy": False, "error": "", "notices": [], "warnings": [], "server": "", "name": "", "devices": [], "history": False, "recordings": False,
           "last": "", "link": "", "qr": "", "code": "", "number": "", "words": "", "replaces": False, "unwritten": False, "back": False, "guest": False, "agreed": False, "lost": "", "invite": False, "before": False, "without": False, "aside": [], "deleted": "", "lot": False, "differ": []}
STALE_S = 7 * 86400      # so long may it fail before Home says so
LEFT_FOR_S = 30 * 86400  # so long does the server keep an account that was left behind
HOME = {  # what somebody has to know who doesn't look into the settings, see HomePage.qml
    "ended": "This account has ended, because one of your devices has started over or deleted it. Until you join that one again, nothing syncs here.",
    "unknown": "The server doesn't know this computer any more, so nothing syncs.",
    "old": "Sync works in a new way since version 0.10, and your account from before has to begin once more. Until then, nothing syncs. What is on this computer stays.",
    "back": "The server went back to a backup, and with it your earlier 12 words count again. Make new ones, or whoever has the old paper can read everything.",
    "stale": "Nothing has synced for more than a week, so what is new on this computer isn't on your others, and the other way round. Settings says why.",
    "lot": "Another of your devices has deleted a lot at once. This computer still has it, for up to 30 days. If it wasn't you, bring it back in the settings.",
    "differ": "When this computer joined your other devices, some things were different here. Both versions are kept until you choose."}


def when(at: float) -> str:
    if not at:
        return ""
    if abs(time.time() - at) < 90:  # a clock that is far ahead shows as what it is
        return "just now"
    d = datetime.fromtimestamp(at)
    return f"{day_name(d.date(), date.today())}, " + d.strftime("%I:%M %p").lstrip("0")


class Devices(QObject):
    """`state` is all that the interface and the command line see. stage: empty, "phrase" (show the words), "waiting" (for the other device), "check" (compare the number) or "finishing". replaces: the words that are shown
    don't count until the user has them. unwritten: nobody has said that the words are on paper. back: earlier ones count again, because the server was restored. busy: something was asked for and isn't done. lost: the account can't be used any more, because it has "ended", is "unknown" to the
    server, or from an "old" version. invite: starting over needs an invitation. before: the account that was left behind is still there. without: not everything could be fetched, and the next try starts over without it. aside: what others have deleted, by day, see aside.py. deleted: all of it in numbers. lot: a lot of it at once. differ: what was different when this device joined."""
    changed = Signal()
    _told = Signal(dict)
    _put = Signal(object, object)
    _came = Signal(list, list)

    def __init__(self, config: Config, store: Store, notes, hub):
        super().__init__()
        self.config, self.store, self.notes, self.hub = config, store, notes, hub
        self._state = {**NOTHING, "name": device_name()}
        self._jobs: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._after: list = []
        self._asked = self._done = 0  # so that an answer to an earlier wish isn't taken for the latest one
        self._told.connect(self._tell)
        self._put.connect(self._set_config)
        self._came.connect(self._show)
        self._soon = QTimer(self, interval=SOON_MS, singleShot=True)
        self._soon.timeout.connect(lambda: self._jobs.put(self._look_here))
        if (DATA_DIR / "sync.json").exists() or store.has_aside():
            self._begin()

    state = Property(dict, lambda s: s._state, notify=changed)
    ownName = Property(str, lambda s: device_name(), constant=True)

    # --- on the interface's thread ------------------------------------------------------------------------
    def _begin(self) -> None:
        if not self._thread:
            self._thread = threading.Thread(target=self._work, name="sotto-sync", daemon=True)
            self._thread.start()
            self.hub.dataChanged.connect(self._nudge)
            self.hub.configChanged.connect(self._nudge)

    def _nudge(self) -> None:
        if self._state["on"]:
            self._soon.start()

    def _ask(self, job) -> None:
        """Something the user wants now."""
        self._begin()
        self._asked += 1
        self._state = {**self._state, "busy": True, "error": ""}
        self.changed.emit()

        def asked():
            try:
                job()
            finally:
                self._done += 1
        self._jobs.put(asked)

    def _tell(self, state: dict) -> None:
        done, before = state.pop("done"), self._state
        self._state = {**self._state, **state, "busy": done < self._asked}
        if self._state != before:
            self.changed.emit()
        if not self._state["busy"]:
            after, self._after = self._after, []
            for do in after:
                do()

    def _set_config(self, values: dict, done: threading.Event) -> None:
        self.hub.configure(values)
        done.unsaved = self.hub.config.unsaved
        done.set()

    def _show(self, kinds: list, recordings: list) -> None:
        """Things came in from another device."""
        self.store.reread()
        self.notes.take_back(recordings)
        if "gone" in kinds:
            self.hub.deleted.emit()
        self.hub.dataChanged.emit()

    def then(self, do) -> None:
        """Runs `do` after a look for news on the server, or after two seconds without it."""
        if not self._state["on"]:
            return do()
        waiting = [do]

        def go():
            if waiting:
                waiting.pop()()
        self._after.append(go)
        self._ask(lambda: self._round())
        QTimer.singleShot(2000, go)

    @Slot(str, str, str)
    def setUp(self, address: str, invitation: str, name: str) -> None:
        def job():
            to = read_link(address) if address.strip().startswith("sotto:") else {"do": "setup", "server": address, "invite": invitation}
            if to["do"] != "setup":
                raise Trouble("That link is for joining devices that already sync. Choose \"Join my other devices\"")
            self._not_yet()
            self._begin_anew(name, to["server"], to["invite"])
        self._ask(job)

    @Slot(str)
    def startOver(self, invitation: str, anyway: bool = False) -> None:
        """Leaves this account behind, and whoever else is in it. If not everything could be fetched, the next try goes on without that."""
        def job():
            to = read_link(invitation) if invitation.strip().startswith("sotto:") else {"do": "setup", "server": "", "invite": invitation}
            if to["do"] != "setup":
                raise Trouble("That link is for joining a device. An invitation comes from the server")
            self._break_off()
            self._begin_anew("", to["server"], to["invite"], anyway or self._without)
        self._ask(job)

    @Slot(str, str, str)
    def join(self, address: str, code: str, name: str) -> None:
        def job():
            to = read_link(address) if address.strip().startswith("sotto:") else {"do": "join", "server": address, "room": code}
            if to["do"] != "join":
                raise Trouble("That link is an invitation for a new account. Choose \"Set up\"")
            self._break_off()
            self._meeting = ComeIn(self.sync, to["server"], to["room"], name, to.get("key", ""))
        self._ask(job)

    @Slot(str, str, str)
    def recover(self, address: str, words: str, name: str) -> None:
        def job():
            self._not_yet()
            self.sync.recover(address, words, name)
            self._lost = ""
            self._go_on()
        self._ask(job)

    @Slot(bool)
    def connectDevice(self, byLink: bool) -> None:
        def job():
            self._break_off()
            self._meeting = m = LetIn(self.sync, byLink)
            self._qr = segno.make(m.link, error="m").png_data_uri(scale=6, border=3, dark="#1a1a1a", light="#ffffff") if m.link else ""
        self._ask(job)

    @Slot(bool)
    def answer(self, yes: bool) -> None:
        """Do both screens show the same number?"""
        def job():
            if self._meeting and yes:
                self._meeting.yes()
            elif self._meeting:
                self._meeting.no()
                self._meeting = None
        self._ask(job)

    @Slot()
    def wordsWritten(self) -> None:
        def job():
            if self._replaces:
                self.sync.new_words(self._words)
            elif self._words:
                self.sync.written()
            self._no_words()
        self._ask(job)

    @Slot()
    def dropWords(self) -> None:
        """Not written down. After the set-up a reminder stays, and otherwise the old words go on working."""
        self._ask(self._no_words)

    @Slot()
    def allJoined(self) -> None:
        """Nobody needs the account any more that was left behind."""
        self._ask(lambda: self.sync.delete_before())

    @Slot(int, bool)
    def choose(self, n: int, mine: bool) -> None:
        """n: which of the things that differ. 0: all that are left."""
        def job():
            self.sync.items.choose(n, mine)
            self._show_news()
            self._go_on()
        self._ask(job)

    @Slot(float, float)
    def bringBack(self, first: float, last: float) -> None:
        """What other devices have deleted, and was put aside here between these two moments."""
        def job():
            self.sync.items.bring_back(first, last)
            self._show_news()
            self._go_on()
        self._ask(job)

    @Slot()
    def forgetAside(self) -> None:
        """For good, without waiting for 30 days."""
        def job():
            self.notes.forget_audio(self.sync.items.forget_aside())
            self._show_news()  # so that the sound of dictations goes as well
        self._ask(job)

    @Slot()
    def lotSeen(self) -> None:
        self._ask(lambda: self.sync.items.set("lot", 0))

    @Slot()
    def newPhrase(self) -> None:
        def job():
            self._words, self._stage, self._replaces = sealed.phrase_of(secrets.token_bytes(16)), "phrase", True
        self._ask(job)

    @Slot(str, bool)
    def switch(self, group: str, on: bool) -> None:
        def job():
            self.sync.switch(group, on)
            self._round()
        self._ask(job)

    @Slot()
    def syncNow(self) -> None:
        self._ask(lambda: self._round())

    @Slot()
    def noticed(self) -> None:
        seen = list(self._state["notices"])

        def job():
            self._notices = [n for n in self._notices if n not in seen]
        self._ask(job)

    @Slot(str)
    def move(self, address: str) -> None:
        def job():
            self.sync.move(address)
            self._round()
        self._ask(job)

    @Slot(bool)
    def stop(self, delete: bool) -> None:
        def job():
            self.sync.stop(delete)
            self._meeting, self._last, self._notices, self._failed, self._lost = None, 0, [], "", ""
            self._no_words()
        self._ask(job)

    def request(self, q: dict) -> dict:
        """`librewispr sync`: does what is asked and returns the state. Whether it worked shows in a later one, once it isn't busy any more."""
        act, on = str(q.get("act", "")), self._state["on"]
        text = {k: str(q.get(k, "")) for k in ("address", "code", "name", "words")}
        if act and self._state["busy"]:
            return {**self._state, "refused": "LibreWispr is still busy with the last thing you asked for"}
        if act and act not in ("setup", "join", "recover", "yes", "no", "written") and not on and act not in ("back", "forget") and not (self._state["lost"] and act in ("startover", "stop")):
            return {**self._state, "refused": "Sync isn't set up on this device"}
        {"setup": lambda: self.setUp(text["address"], text["code"], text["name"]), "join": lambda: self.join(text["address"], text["code"], text["name"]),
         "recover": lambda: self.recover(text["address"], text["words"], text["name"]), "connect": lambda: self.connectDevice(not q.get("typed")), "yes": lambda: self.answer(True),
         "no": lambda: self.answer(False), "written": self.wordsWritten, "keep": self.dropWords, "startover": lambda: self.startOver(text["code"], bool(q.get("anyway"))), "joined": self.allJoined, "back": lambda: self.bringBack(float(q.get("first", 0)), float(q.get("last", 0))), "forget": self.forgetAside, "choose": lambda: self.choose(int(q.get("n", 0)), bool(q.get("mine"))), "phrase": self.newPhrase, "now": self.syncNow, "noticed": self.noticed,
         "history": lambda: self.switch("history", bool(q.get("on"))), "recordings": lambda: self.switch("recordings", bool(q.get("on"))),
         "address": lambda: self.move(text["address"]), "stop": lambda: self.stop(bool(q.get("delete")))}.get(act, lambda: None)()
        return {**self._state, "differ": [{**d, **({"mine": "A private recording. Look at it under Settings > Devices", "theirs": ""} if d["private"] else {})} for d in self._state["differ"]]}  # an agent may be asking

    def shutdown(self) -> None:
        if self._thread:
            self._jobs.put(None)
            self._thread.join(1)

    # --- on the thread for sync -----------------------------------------------------------------------------
    def _no_words(self) -> None:
        self._words, self._stage, self._replaces = "", "", False

    def _break_off(self) -> None:
        if self._meeting:
            self._meeting.no()
            self._meeting = None

    def _not_yet(self) -> None:
        if self.sync.on and not self._lost:
            raise Trouble("This device already syncs. Stop that first")
        self._break_off()

    def _begin_anew(self, name: str, address: str, invitation: str, without: bool = False) -> None:
        try:
            self._words = self.sync.begin(name, address, invitation, without)
        except Trouble as e:
            self._invite = self._invite or e.why == "invitation" and bool(self.sync.data)
            self._without = self._without or e.why == "incomplete"
            raise
        self._stage, self._replaces, self._lost, self._invite, self._without = "phrase", False, "", False, False
        self._go_on()

    def _work(self) -> None:
        self._meeting: LetIn | ComeIn | None = None
        self._error = self._failed = self._lost = ""  # what went wrong with the last thing that was asked for, and with syncing itself
        self._no_words()
        self._notices: list[str] = []
        self._last = self._looked = self._wait = self._keen = 0.0  # when it last worked, when it was last tried, how much longer to wait after trouble, until when to look more often
        self._invite = self._without = False
        job = None
        while why := self._start():  # everything else in LibreWispr still works
            self._done = self._asked  # it can't be done, and nobody should wait for it. The next wish tries again, and so does a minute
            self._told.emit({"done": self._done, "error": why})
            try:
                if (job := self._jobs.get(timeout=EVERY_S)) is None:
                    return
            except queue.Empty:
                job = None
        if job:
            self._jobs.put(job)
        self.sync.items.kept.busy = self.notes.unfinished
        while True:
            with suppress(sqlite3.Error):  # somebody else holds on to the database. The next one will do
                self._report()
            due = self._looked + (KEEN_S if time.monotonic() < self._keen and not self._wait else max(EVERY_S, self._wait)) if self._looked else 0
            pause = LOOK_S if self._meeting else max(0.0, due - time.monotonic()) if self.sync.on else None
            try:
                job = self._jobs.get(timeout=pause)
            except queue.Empty:
                job = self._look_there if self._meeting else self._round
            if job is None:
                return self.sync.items.db.close()
            asked = job not in (self._round, self._look_here, self._look_there)
            try:
                if asked:
                    self._error = ""
                if asked or self.sync.on or self._meeting:
                    job()
            except Exception as e:  # never leave the interface waiting
                self._error = "" if not asked and job != self._look_there or getattr(e, "why", "") == self._lost != "" else self._says(e)
                self._wait = min(AT_MOST_S, max(EVERY_S, self._wait * 2)) if isinstance(e, Trouble) else AT_MOST_S
                if job == self._look_there:
                    self._meeting = None

    def _start(self) -> str:
        """Returns why it doesn't work."""
        try:
            self.sync = Sync(DATA_DIR, Styles(self.config, self._config_from_here), self._notice)
        except Exception as e:
            damaged = isinstance(e, (Broken, KeyError, TypeError, json.JSONDecodeError, UnicodeDecodeError))
            return f"The keys for sync are damaged. Remove {DATA_DIR / 'sync.json'}, and join your other devices again. Nothing else is lost" if damaged else f"Sync couldn't start. {self._says(e)}"
        return ""

    @staticmethod
    def _says(e: Exception) -> str:
        if isinstance(e, Trouble) and e.why in ("slow down", "busy"):  # a round is tried again by itself, but not what somebody has asked for
            return "The server is busy. Try again in a minute"
        if isinstance(e, (OSError, sqlite3.OperationalError)):
            return "Nothing can be saved on this computer at the moment. Its disk may be full, or another program has LibreWispr's database open"
        return str(e) if isinstance(e, Trouble) else f"Something went wrong: {type(e).__name__}"

    def _go_on(self) -> None:
        """What was asked for is done. If a round doesn't work now, that isn't a failure of it, and it's tried again."""
        with suppress(Trouble):
            self._round()

    def _round(self) -> None:
        self._looked = time.monotonic()
        if not self.sync.on:
            return
        try:
            self.sync.round()
            self._last, self._wait, self._error, self._failed, self._lost = time.time(), 0.0, "", "", ""
        except Exception as e:  # this stays until it works again, whatever else is done in the meantime
            self._lost = e.why if isinstance(e, Trouble) and e.why in ("ended", "unknown") else self._lost
            self._failed = "" if isinstance(e, Trouble) and e.why in ("slow down", "busy") else self._says(e)  # then it just tries again later, and there's nothing that anybody could do
            raise
        finally:
            self._show_news()

    def _show_news(self) -> None:
        kept, clashes = self.sync.items.kept, self.sync.items.clashes
        for c in clashes:
            self._notice(c)
        if kept.touched:
            self._came.emit(sorted(kept.touched), list(kept.notes_gone))
        kept.touched, kept.notes_gone, self.sync.items.clashes = set(), [], []

    def _look_here(self) -> None:
        """Something changed on this device. This comes a moment later, and sync may have been stopped by then."""
        if self.sync.on and not self._wait and self.sync.items.waiting():
            self._round()

    def _look_there(self) -> None:
        try:
            self._meeting.look()
        except Trouble as e:
            if e.why not in ("slow down", "busy"):
                raise
        if self._meeting.stage == "done":
            self._meeting, self._lost, self._keen = None, "", time.monotonic() + KEEN_FOR_S
            self._round()

    def _notice(self, text: str) -> None:
        if text not in self._notices:
            self._notices = [*self._notices, text][-5:]

    def _config_from_here(self, values: dict) -> None:
        """The settings belong to the interface's thread."""
        done = threading.Event()
        self._put.emit(values, done)
        if not done.wait(10):
            raise Trouble("LibreWispr is closing", "offline")
        if done.unsaved:  # or it would count as here, and the old style go out again after the next start
            raise Trouble(done.unsaved)

    def _report(self) -> None:
        s, m, put = self.sync, self._meeting, aside.days(self.sync.items.db)
        now = {**NOTHING, "done": self._done, "error": self._error or (self._failed if s.on and not self._lost else ""), "notices": self._notices, "stage": m.stage if m else self._stage, "words": self._words, "replaces": self._replaces,
               "name": device_name(), "lost": "old" if s.old else self._lost, "invite": self._invite, "without": self._without,
               "aside": [{"day": day_name(date.fromisoformat(d["day"]), date.today()), "what": in_numbers(d["kinds"]), "first": d["first"], "last": d["last"]} for d in put], "deleted": in_numbers(aside.in_all(put))}
        if s.data:
            now |= {"server": s.data["server"], "name": s.data["name"], "history": bool(s.data["on"].get("history")), "recordings": bool(s.data["on"].get("recordings"))}
        last = 0.0
        if s.on:
            last = self._last or s.items.last()
            now |= {"on": True, "unwritten": bool(s.data.get("unwritten")), "back": s.data.get("unwritten") == "back", "last": when(last), "devices": [{**d, "seen": when(d["seen"])} for d in s.devices()],
                    "before": time.time() - s.data.get("before", {"at": 0})["at"] < LEFT_FOR_S, "lot": bool(int(s.items.get("lot", 0))), "differ": s.items.differ()}
        now["warnings"] = [HOME[k] for k in (now["lost"], "back" if now["back"] else "", "stale" if now["on"] and not now["lost"] and self._failed and last and time.time() - last > STALE_S else "", "lot" if now["lot"] and now["aside"] else "", "differ" if now["differ"] else "") if k]
        if m:
            now |= {"guest": isinstance(m, ComeIn), "number": f"{m.number[:3]} {m.number[3:]}" if m.stage == "check" else "", "stage": "waiting" if m.stage == "meeting" else m.stage,
                    "agreed": m.agreed}
            if isinstance(m, LetIn):
                now |= {"link": m.link, "code": "" if m.link else m.code, "qr": self._qr}
        self._told.emit(now)
