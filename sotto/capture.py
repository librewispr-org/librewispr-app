"""Capture: one key press turns what is playing or happening in a window into a transcript and notes.

It is a long recording (notes.py) with other ears and eyes: the computer's sound instead of only the microphone, and the pictures of one
window. This file decides which window, what kind of thing it is and what to take in, follows the window with the outline, and ends when the
window is closed. Nothing starts without a key press or a click, and nothing about the window is remembered for the next time."""
from __future__ import annotations

import re
import threading
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Property, QObject, QRect, QSocketNotifier, QStandardPaths, QTimer, Signal, Slot
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QFileDialog

from . import audio, locallm, microphones, playing, slides
from .calls import OFFER_S, SHORT_S, CallBegins, CallWatch, Others
from .notes import FULL, NO_MB, Notes
from .outline import Outline, real
from .pick import Picker, under
from .system import LINUX, ours, screen_reader

UNDO_S = 5   # Escape throws it all away for this long
ASK_LATER_S = 6  # what is said as the notes end has to be read first
ALONE_S = 15  # nobody has touched the computer for this long: then a page that changes has done it by itself, and not because a click took its time
AGAIN_S = 2  # a question that has to wait for the end of a dictation
GONE_S = 4   # calls sometimes move to a new window: wait this long for it before stopping
ASK_FIRST = "The others aren't told. Ask them first: in many places the law requires it."

_DASH = r"\s+[-–—|]\s+"
_BROWSER = re.compile(r"(chrom|firefox|navigator|edge|brave|vivaldi|opera|safari|zen|librewolf|epiphany|arc$)", re.I)
_BROWSER_END = re.compile(_DASH + r"(Google Chrome|Chromium|Mozilla Firefox|Firefox|Microsoft\W* Edge|Brave|Vivaldi|Opera|Safari|Zen Browser|LibreWolf)\b.*$", re.I)
_CALL_APPS = {"zoom": "Zoom", "teams": "Teams", "webex": "Webex", "ciscocollab": "Webex", "slack": "Slack", "facetime": "FaceTime", "skype": "Skype", "discord": "Discord"}
_CALL_PAGES = [("Meet", r"(Google )?Meet(\s*$|\s*[-–—:]\s)|meet\.google\.com"), ("Teams", r".*\bMicrosoft Teams\b"), ("Zoom", r"(.*" + _DASH + r")?Zoom (Meeting|Webinar)\b|Zoom\s*$"),
               ("Webex", r"(Cisco )?Webex\b"), ("Jitsi", r"(.*" + _DASH + r")?Jitsi Meet\b"), ("Slack", r"Huddle\b")]
_PLAYER = re.compile(r"mpv|vlc|iina|celluloid|totem|smplayer|haruna|kodi|mpc-|quicktime|.*media\W?player", re.I)  # nothing but films
_SERVICES = re.compile(r"\b(zoom|jitsi|webex|(microsoft|ms) teams|google meet|goto ?meeting|bigbluebutton|whereby)\b", re.I)
_VIDEO = re.compile(_DASH + r"(YouTube|Vimeo|Twitch|Panopto|Coursera|Udemy|Netflix)\b", re.I)


def _plain(title: str) -> str:
    """A window's title without the browser's name and the number of messages."""
    return _BROWSER_END.sub("", re.sub(r"^\(\d+\)\s*", "", title)).strip()


def call_app(app: str, title: str) -> str:
    """The name of the call service a window belongs to, or "". A video about Zoom isn't a call."""
    title = _plain(title)
    if _VIDEO.search(title):
        return ""
    if not _BROWSER.search(app):
        name = next((n for k, n in _CALL_APPS.items() if k in re.sub(r"[^a-z]", "", app.lower())), "")
        if name:
            return name
    return next((n for n, page in _CALL_PAGES if re.match(page, title, re.I)), "")


def _watched(app: str, title: str) -> bool:
    """Something that nobody talks into: a film, or a webinar, where nobody hears you."""
    return bool(_PLAYER.match(app) or _VIDEO.search(_plain(title)) or re.search(r"\bwebinar\b", title, re.I))


def kind_of(app: str, title: str) -> str:
    """meeting or lecture, by the title. A page that only mentions a call service counts as a call too ("Weekly sync - Zoom", "Launch Meeting - Zoom"): if that's wrong, a lecture has the user's cough in it.
    The other way round, half of a call is missing."""
    if _watched(app, title):
        return "lecture"
    page = _BROWSER.search(app) or app.lower().startswith("crx")  # Chrome gives the windows of installed pages such names
    return "meeting" if call_app(app, title) or page and _SERVICES.search(_plain(title)) else "lecture"


def in_call(app: str, title: str) -> bool:
    """Is this the window of a call that is going on, rather than the app's home, chat or calendar?"""
    name, title = call_app(app, title), _plain(title)
    if name == "Zoom":
        return bool(re.search(r"\b(meeting|webinar)\b", title, re.I))
    if name == "Teams":
        return not re.match(r"(Chat|Calendar|Activity|Calls|Files|Teams|Apps|OneDrive|Microsoft Teams)\b", title, re.I)
    if name in ("Slack", "Discord"):
        return bool(re.search(r"\bhuddle\b", title, re.I))
    if name == "Meet":
        return bool(re.search(r"Meet\s*[-–—:]\s", title))
    return bool(name)


def _parts(title: str) -> list[str]:
    """What a title is made of: without the number of messages, a sign for "playing" or "muted", the browser and its other tabs."""
    title = re.sub(r"(?: - [^-]+)? - microsoft\W* edge\b.*$", "", title.casefold())  # with the name of the profile
    title = re.sub(r"^(?:\W*[(\[]\d+\+?[)\]])?\W*", "", _BROWSER_END.sub("", title))
    title = re.sub(r"\s+(?:and|und|et|y|e|en) \d+ (?:more pages?|weitere seiten?|autres? pages?|página?s? más|altre pagine|altra pagina|andere pagina.?s?)\b.*$", "", title)
    return [p for p in re.split(r"\s+[-–—|·]\s+|:\s+|：", title.strip()) if p]


def same_page(start: str, now: str) -> bool:
    """Is it certain from the titles that this is still what was there at the start? The same with another number, as for the next slide; the next lecture or chapter; the same with something added.
    Two pages of one site or one course often have some words in common, such as a lecture and its exam results. So that says nothing."""
    a, b = _parts(start), _parts(now)
    x, y = ([re.sub(r"\d+(?:[.:,/]\d+)*", "#", p) for p in one] for one in (a, b))
    if x == y or not x or not y:
        return x == y
    series = any(p == q and r != s for p, r in zip(x, a) for q, s in zip(y, b)) or x[0][:2] == y[0][:2] == "#." and x[-1] == y[-1]  # a part of it is the same but for its number
    return series or {*x} <= {*y} and len(x) > 1 or x[0] == y[0] and {*y} <= {*x}


def still(app: str, start: str, now: str) -> bool:
    """Going by the title, does a window certainly show what it did when it was chosen? The tabs of a browser are all in one window, and nobody wants a picture of their mail among the slides."""
    browser, name = _BROWSER.search(app), call_app(app, start)
    if in_call(app, start):
        if name not in ("Teams", "Slack", "Discord") and (not browser or in_call(app, now) and call_app(app, now) == name):
            return True
        return {*_parts(start)} <= {*_parts(now)}  # "Ana is presenting - Meet - …". Those three have calendars and chats in the same window, and call them something else in each language
    return bool(not browser and _PLAYER.match(app)) or same_page(start, now)


def plays_next(start: str, now: str, heard, since: int) -> bool:
    """Two videos of one site, after a click: is it the second that plays now? Then the sound broke off when its title came, and began anew. Whoever opens another tab still hears the first.
    Some videos have such breaks of their own, between two sentences. If there was one in the minute before, this says nothing. `heard` is how loud each 20 ms were, and `since` how many there
    had been when the title was first seen."""
    sites = [m and m[1].lower() for m in (_VIDEO.search(_plain(t)) for t in (start, now))]
    if not sites[0] or sites[0] != sites[1] or not 0 <= len(heard) - since <= 150:
        return False

    def longest(part) -> int:
        """without any sound at all: a player that stands still, and not somebody who pauses"""
        most = run = 0
        for db in part:
            run = run + 1 if db <= audio.NOTHING_DB else 0
            most = max(most, run)
        return most
    begun = max(0, since - 150)
    before, around = heard[max(50, begun - 3000):begun], heard[begun:since + 50]  # on YouTube, it was silent for 0.3 seconds, and the title came half a second after the click
    return longest(before) < 5 and max(before, default=-180) > -60 and longest(around) >= 8 and max(heard[-10:]) > -60


def label(app: str, title: str, area: str = "") -> str:
    """What to call a window in a short sentence."""
    if area:
        return "This screen" if area == "screen" else "Selection"
    if name := call_app(app, title):
        return name
    title = _VIDEO.sub("", _plain(title)) or app
    return title if len(title) <= 34 else title[:33].rstrip(" -–—,.:") + "…"


def file_name(app: str, title: str, kind: str, when: datetime, area: str = "") -> str:
    name = call_app(app, title)
    title = title or area
    name = f"{name} {'call' if kind == 'meeting' else 'lecture'}" if name else _VIDEO.sub("", _plain(title))
    name = re.sub(r'[\\/:*?"<>|#^\[\]\x00-\x1f]+', " ", name)
    name = " ".join(name.split())[:60].strip(" .") or kind.capitalize()
    return f"{when:%Y-%m-%d %H.%M} {name}.md"


def pick(front: int, windows: list[dict]) -> dict | None:
    """The window that is meant: the one in front. With a call app's home window in front, the call itself. None: better ask."""
    one = next((w for w in windows if w["id"] == front), None)
    if not one:
        return windows[0] if len(windows) == 1 else None
    if call_app(one["app"], one["title"]) and not in_call(one["app"], one["title"]):
        calls = [w for w in windows if w["app"] == one["app"] and in_call(w["app"], w["title"])]
        return calls[0] if calls else one
    return one


def successor(old: dict, windows: list[dict]) -> dict | None:
    """Where a call went when its window closed, as when it goes full screen. Never just any window of the same app: that one wasn't chosen."""
    return next((w for w in windows if w["app"] == old["app"] and (w["title"] == old["title"] or in_call(old["app"], old["title"]) and in_call(w["app"], w["title"]))), None)


def documents() -> str:
    return str(ours(Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or Path.home()), "LibreWispr", "Sotto"))


class Capture(QObject):
    changed = Signal()
    opened = Signal()     # the card should be shown
    closed = Signal()     # and hidden
    needModel = Signal()  # download the model that writes notes
    picking_starts = Signal()     # our own window should make way
    picking_ended = Signal(bool)  # True: something was picked
    _calling = Signal(dict)
    _others = Signal(object)

    def __init__(self, notes: Notes, engine):
        super().__init__()
        self.notes, self.engine, self.config, self.desktop = notes, engine, notes.config, engine.desktop
        self.sees = getattr(self.desktop, "sees_windows", False)
        self.note = 0          # the recording this is, while it runs
        self.last = 0          # and the one before
        self._open = False     # the card is on the screen
        self._windows: list[dict] = []
        self._window: dict = {}
        self._kind, self._folder, self._to = "lecture", "", ""
        self._screen = self._sound = self._voice = True
        self._permission = ""
        self._ears: playing.Mixed | None = None  # the computer's sound
        self._mouth: playing.Mixed | None = None  # the microphone, kept apart: then the transcript can say who is who
        self._everything = False  # the sound of the whole computer, by choice
        self.before: dict = {}    # who had the keyboard before pick mode or the card
        self._talking: bool | None = False  # does another program use a microphone? None: it can't be told, or not yet
        self._question: Others | None = None  # it was asked as pick mode opened
        self._said_kind = ""      # meeting or lecture, if somebody has said which: on the card or with the command
        self._said_to = ""        # and where to write
        self._answers: dict[tuple, str] = {}  # which of the two a page was, where only the user could tell
        self._said_voice: bool | None = None  # the microphone switch in pick mode, once touched
        self._said_all: bool | None = None    # and the one for all sound
        self.picker = Picker(self.desktop, lambda w: self._name(w))
        self.picker.chosen.connect(self._picked)
        self.picker.left.connect(self._left)
        self.picker.changed.connect(self.changed)
        self._heard: tuple | None = None  # what is being heard: the window of that app, and whether everything is
        self._gone = 0.0
        self.outline = Outline(self.desktop, self.change, self.this_page)
        self._look = QTimer(self, interval=getattr(self.desktop, "glance", 1000))
        self._look.timeout.connect(self._follow)
        self._moves = self._notifier = None  # X11 says when the window moves
        self._still = 0
        self._undo = QTimer(self, interval=UNDO_S * 1000, singleShot=True)
        self._undo.timeout.connect(lambda: engine.keys.capture_escape(False))
        self._ask_again = QTimer(self, interval=1000)
        self._ask_again.timeout.connect(self._check_permission)
        self._calls = QTimer(self, interval=5000)
        self._calls.timeout.connect(self._look_for_call)
        self._asked: set[int] = set()
        self._over = CallWatch(notes, engine, in_call, self)
        self._begins = CallBegins(self)
        self._begins.seen.connect(lambda: self._call_began())
        self._offered = False  # the pill has asked whether the user's voice belongs into these notes
        self._quiet = False    # choosing Meeting has switched the microphone on
        self._began = 0.0
        self.configure = self.config.update  # the app has one that also tells the window
        self._dictated = 0.0
        self._calling.connect(self._offer_call)
        self._others.connect(self._hear_others)
        notes.trim = self._without_us
        notes.still = self._same
        self.ours = lambda: []  # where the pill and the card are, set by the app
        notes.changed.connect(self._follow)
        notes.stopped.connect(self._ended)
        engine.takeNotes.connect(lambda choose: self.choose() if choose else self.toggle())
        engine.escaped.connect(self._escape)
        self.apply_config()

    # --- what the interface sees ---------------------------------------------------------------------------
    running = Property(bool, lambda s: s.note > 0, notify=changed)
    isOpen = Property(bool, lambda s: s._open, notify=changed)
    canSee = Property(bool, lambda s: s.sees, constant=True)
    canHear = Property(bool, lambda s: playing.available(), notify=changed)  # it may have been installed just now
    windows = Property(list, lambda s: [{"value": w["id"], "label": label("", "", w["area"]) if w.get("area") else w["title"][:80] or w["app"]} for w in s._windows], notify=changed)
    window = Property(float, lambda s: float(s._window.get("id", 0)), notify=changed)
    kind = Property(str, lambda s: s._kind, notify=changed)
    screen = Property(bool, lambda s: s._screen and s.sees, notify=changed)
    sound = Property(bool, lambda s: s._sound, notify=changed)
    everything = Property(bool, lambda s: s._all(), notify=changed)
    choosesSound = Property(bool, lambda s: s._sound and playing.available() and bool(s._window) and s._window.get("area") != "screen", notify=changed)
    app = Property(str, lambda s: s._app(), notify=changed)
    voice = Property(bool, lambda s: s._voice, notify=changed)
    permission = Property(str, lambda s: s._permission, notify=changed)
    ready = Property(bool, lambda s: bool(s._screen and s.sees or s._sound or s._voice) and bool(s._window or not s.sees) and not s._permission, notify=changed)
    askFirst = Property(str, lambda s: ASK_FIRST if s._kind == "meeting" and "meeting" not in s.config["capture_known"] else "", notify=changed)
    title = Property(str, lambda s: label(s._window.get("app", ""), s._window.get("title", ""), s._window.get("area", "")) if s._window else "", notify=changed)

    def _all(self) -> bool:
        """Whether everything this computer plays is taken in: by choice, for the whole screen, and where no window can be chosen."""
        return self._everything or not self._window or self._window.get("area") == "screen"

    def _app(self) -> str:
        w = self._window
        return (call_app(w["app"], w["title"]) or w["app"].replace("-", " ").capitalize() or "this app") if w else ""

    def _hears(self) -> str:
        """Which sound it is, in words."""
        if not playing.available():
            return f"To hear it, install the package {name}" if (name := playing.package()) else "To hear it, install the program parecord"
        if self._all():
            return "Everything this computer plays"
        if self._ears and self._ears.playing and not self._ears.playing.alone:
            return "Everything this computer plays, until the app itself is heard"
        return f"Only {self._app()}"
    hears = Property(str, _hears, notify=changed)

    def _folders(self) -> list:
        own, folder = documents(), self._folder
        home = str(Path.home())

        def short(f: str) -> str:
            f = f.replace(home, "~", 1) if f.startswith(home) else f
            return f if len(f) < 46 else "…" + f[-44:]
        return [{"value": f, "label": short(f)} for f in dict.fromkeys((own, folder)) if f] + \
            [{"value": "", "label": "Only in LibreWispr"}, {"value": "?", "label": "Another folder…"}]
    folders = Property(list, _folders, notify=changed)
    folder = Property(str, lambda s: s._folder, notify=changed)
    offersModel = Property(bool, lambda s: s.config["notes_write"] and not s.notes.client.writer and locallm.available(), notify=changed)
    model = Property(str, lambda s: locallm.recommended_for_notes(s.config["coming"]), notify=changed)
    modelSize = Property(str, lambda s: f"{locallm.NOTES_MODELS[s.model]['mb'] / 1000:.1f} GB", notify=changed)
    rule = Property(str, lambda s: ASK_FIRST, constant=True)

    @Slot(str, "QVariant")
    def set(self, what: str, value) -> None:
        """A choice on the card."""
        if what == "window":
            self._window = next((w for w in self._windows if w["id"] == int(value)), {})
            self._guess()
        elif what == "kind":
            if self.note and value == "meeting" and self._kind != "meeting":  # the switches are those of the lecture it was taken for
                self._voice, self._quiet = True, not self._voice
            elif self.note and value != "meeting" and self._quiet:  # it was one after all
                self._voice = self._quiet = False
            self._kind = self._said_kind = str(value)
            self._recall()
        elif what == "folder":
            if value == "?":
                value = QFileDialog.getExistingDirectory(None, "Choose where to write your notes", self._folder or str(Path.home())) or self._folder
            self._folder, self._to = str(value), ""
        elif what in ("screen", "sound", "voice", "everything"):
            setattr(self, f"_{what}", bool(value))
        self.changed.emit()

    def _guess(self) -> None:
        if self._window and not self.note:
            self._kind = self._said_kind or self._takes_for(self._window)
            self._recall()

    def _takes_for(self, w: dict) -> str:
        """meeting or lecture: whoever has a microphone open in another program is in a call, whatever the window is called."""
        return "meeting" if self._talking else kind_of(w["app"], w["title"])

    def _recall(self) -> None:
        """The switches as they were the last time for this kind."""
        if not self.note:
            c = self.config["capture"].get(self._kind, {})
            self._screen, self._sound, self._voice = c.get("screen", True), c.get("sound", True) and playing.available(), c.get("voice", self._kind == "meeting")
            self._everything = c.get("everything", False)

    @Slot(result=str)
    def sentence(self) -> str:
        """To paste into the chat of a call."""
        c = self.notes.client
        here = self.config["stt_source"] == "builtin" and c.writer in ("", "builtin") and (not self.config["cleanup"] or self.config["llm_source"] == "builtin")
        return "Is it all right with everyone if I take notes with an app that writes down what we say?" + (" It runs on my own computer, and no sound is kept." if here and not self.config["keep_audio"] else "")

    # --- picking --------------------------------------------------------------------------------------------
    picking = Property(bool, lambda s: s.picker.is_open, notify=changed)
    area = Property(str, lambda s: s.picker.mode, notify=changed)

    def _would_hear(self) -> bool:
        """The microphone switch in pick mode: on for calls, until it is touched."""
        if self._said_voice is not None:
            return self._said_voice
        kind = self._kind_of(self.picker.hot)
        return self.config["capture"].get(kind, {}).get("voice", kind == "meeting")
    pickVoice = Property(bool, _would_hear, notify=changed)

    def _would_hear_all(self) -> bool:
        """The switch for all sound in pick mode: as it was the last time for this kind, until it is touched."""
        return self._said_all if self._said_all is not None else self.config["capture"].get(self._kind_of(self.picker.hot), {}).get("everything", False)
    pickAll = Property(bool, lambda s: s._would_hear_all() or s.picker.mode == "screen", notify=changed)

    def _kind_of(self, w: dict) -> str:
        """For a part of the screen: a call, if one can be seen there."""
        if self._said_kind or self._talking:
            return self._said_kind or "meeting"
        if w.get("area") == "screen":
            w = next((x for x in self.picker.windows if in_call(x["app"], x["title"]) and under(x["rect"][0] + x["rect"][2] / 2, x["rect"][1] + x["rect"][3] / 2, [w])), {})
        elif w.get("area"):
            w = self._below(w)
        return kind_of(w["app"], w["title"]) if w else "lecture"

    def _below(self, area: dict) -> dict:
        """The window under the middle of a selection: its app is the one to listen to."""
        x, y, wide, high = area["rect"]
        return under(x + wide / 2, y + high / 2, self.picker.windows) or {}

    def _name(self, w: dict) -> str:
        """For the label in pick mode: the window's own name, which tells two of one app apart."""
        title = _plain(w.get("title", "")) or w.get("app", "")
        return "This screen" if w.get("area") else title if len(title) <= 60 else title[:59].rstrip() + "…"

    @Slot()
    def choose(self, among: list[int] | None = None, kind: str = "", to: str = "") -> None:
        """Pick mode. Where windows can't be seen, or for somebody who has the screen read to them, the card with its list."""
        if self.note:
            return self.notes.stop()
        if self.notes.active or self._open:
            return self.toggle()
        if self.picker.is_open:
            return self.picker.leave()
        if not self.sees or screen_reader() or playing.permission():
            self.begin(kind=kind, to=to, among=among or [-1])
            return
        self._said_voice = self._said_all = None
        self._said_kind, self._said_to, self._talking, self._question = kind, to, None, None
        self.picking_starts.emit()
        QTimer.singleShot(60, lambda: self._pick(among))  # time for a menu or our own window to go away

    def _pick(self, among: list[int] | None) -> None:
        windows = [{**w, "rect": p["rect"]} for w in self.desktop.windows() if (not among or w["id"] in among) and (p := self.desktop.place(w["id"])) and p["shown"]]
        self.before = self.desktop.focused() or {}
        self.engine.keys.capture_escape(True)
        self.picker.open(windows)
        self.changed.emit()
        self._question = Others(self._others.emit)  # it shows at the switch for the microphone

    def _hear_others(self, talking: bool | None) -> None:
        if self.picker.is_open:
            self._talking = talking
            self.changed.emit()

    def _left(self) -> None:
        self.engine.keys.capture_escape(False)
        self.picking_ended.emit(False)
        self._give_back()

    def _give_back(self) -> None:
        """macOS leaves the keyboard with LibreWispr after it had it."""
        if hasattr(self.desktop, "back_to"):
            self.engine.give_back(self.before)

    def _picked(self, w: dict) -> None:
        self.engine.keys.capture_escape(False)
        if self._question:  # somebody can be quicker with the mouse than the sound system with its answer
            self._talking, self._question = self._question.answer(), None
        kind = self._kind_of(w)
        voice, everything = self._would_hear(), self._would_hear_all()
        if w.get("area"):
            below = self._below(w) if w["area"] == "selection" else {}
            w = {"id": 0, "app": below.get("app", ""), "title": below.get("title", ""), "pid": below.get("pid", 0), "sound": below.get("id", 0), **w}
        self.picking_ended.emit(True)
        before = {"window": w["pid"]} if w.get("pid") else self.before
        known = kind == "meeting" or self._talking is not None or self._said_kind or self._said_voice is not None  # otherwise the card asks
        self.begin(target=w, kind=kind if known else "", to=self._said_to, voice=voice if known else None, everything=everything)
        self.before = before  # also after the card, which has only seen that pick mode was in front
        if not self._open:
            self._give_back()

    @Slot(str)
    def setArea(self, mode: str) -> None:
        self.picker.choose_mode(mode)

    @Slot(bool)
    def setPickVoice(self, on: bool) -> None:
        self._said_voice = on
        self.changed.emit()

    @Slot(bool)
    def setPickAll(self, on: bool) -> None:
        self._said_all = on
        self.changed.emit()

    # --- starting ------------------------------------------------------------------------------------------
    @Slot()
    def toggle(self) -> None:
        """The move, the pill's button, the tray: start with the window in front, or end it."""
        if self.note:
            self.notes.stop()
        elif self.notes.active:
            self.engine.tell(f"Already recording. {self.engine.hotkeyLabel} + Space stops it")
        elif self._open:
            self.close()
        elif self.picker.is_open:
            self.picker.leave()
        elif self.sees and not pick(self.desktop.front(), self.desktop.windows()) and not playing.permission():
            self.choose()  # the desktop or LibreWispr itself is in front
        else:
            self.begin()

    def begin(self, window: int = 0, kind: str = "", to: str = "", among: list[int] | None = None, clear: bool = False, target: dict | None = None, voice: bool | None = None, everything: bool | None = None) -> str:
        """Start at once, or show the card when there is something to ask. `clear`: which window is meant is beyond doubt. Returns what happened."""
        self._windows = self.desktop.windows() if self.sees else []
        if among and among != [-1]:
            self._windows = [w for w in self._windows if w["id"] in among]
        front = 0 if among else window or (self.desktop.front() if self.sees else 0)
        self._window, self._to = target or pick(front, self._windows) or {}, to
        if self._window.get("area"):
            self._windows = [self._window, *self._windows]
        if not target:
            self._said_kind = kind
        self._talking = self._talking if target else None if kind else Others().answer()
        self._kind = kind or (self._takes_for(self._window) if self._window else "meeting" if self._talking or self.config["notes_kind"] == "meeting" else "lecture")
        unsure = not kind and self._talking is None and self._kind == "lecture" and not (self._window and _watched(self._window["app"], self._window["title"]))
        if unsure:  # it may be a call, and then half of it would be missing. So the card asks, once for each page
            self._kind, unsure = self._answers.get(self._page(), "meeting"), self._page() not in self._answers
        self._folder = documents() if self.config["capture_folder"] == "auto" else self.config["capture_folder"]
        self._recall()
        if voice is not None:
            self._voice = voice
        if everything is not None:
            self._everything = everything
        self._permission = playing.permission()
        self.changed.emit()
        if not self.ready or unsure or self._kind not in self.config["capture_known"] and not clear:
            self._show_card()
            return "Choose on the card that just opened"
        first = self.askFirst
        return self.go() + (f"\n{first}" if first else "")

    def _page(self) -> tuple:
        return self._window.get("id", 0), _plain(self._window.get("title", ""))

    def _show_card(self) -> None:
        if not self._open:
            self.before = self.desktop.focused() or {}
        self._open = True
        if self._permission:
            self._ask_again.start()
        self.changed.emit()
        self.opened.emit()
        if self.note:  # the outline makes room for the card
            self._follow()

    @Slot()
    def change(self) -> None:
        """The same card during a capture."""
        if self.note:
            self._windows = [*([self._window] if self._window.get("area") else []), *(self.desktop.windows() if self.sees else [])]
            self._show_card()

    @Slot()
    def close(self) -> None:
        was, self._open = self._open, False
        self._ask_again.stop()
        self.changed.emit()
        self.closed.emit()
        if self.note:
            self._follow()
        if was:
            self._give_back()

    @Slot()
    def allow(self) -> None:
        playing.ask_permission()

    @Slot()
    def lookAtPermission(self) -> None:
        """Somebody may be granting it right now, on a page that waits for it."""
        self._check_permission()

    def _check_permission(self) -> None:
        if (now := playing.permission()) != self._permission:
            self._permission = now
            self.changed.emit()

    def _remember(self) -> None:
        now = {"screen": self._screen, "sound": self._sound or not playing.available(), "voice": self._voice, "everything": self._everything}
        self.config.update({"capture": {**self.config["capture"], self._kind: now}, "capture_folder": "auto" if self._folder == documents() else self._folder,
                            "capture_known": sorted({*self.config["capture_known"], self._kind})})

    def _hear(self, computer: bool = True, voice: bool = True) -> None:
        """Point the ears at what is chosen."""
        if computer:
            w, one = self._window, bool(self._window) and not self._all()
            self._heard = w.get("id"), self._all()
            self._ears.hear_computer((playing.Playing(w.get("pid", 0), w.get("app", ""), w.get("sound", w.get("id", 0))) if one else playing.Playing()) if self._sound else None)
        if voice:
            self._mouth.hear_mic(audio.Later(lambda: audio.open_source(microphones.order(self.config), self.config["mic_command"]), None if self.config["mic_command"] else lambda source: None) if self._voice else None)

    @Slot(result=str)
    def go(self) -> str:
        """Start with what is on the card, or change the capture that is running to it."""
        if not self.ready:
            return ""
        self.close()
        if self.note:
            return self._switch()
        if self.notes.room() < NO_MB:  # before anything listens
            self.engine.tell(FULL)
            return FULL
        self._remember()
        if self._talking is None:
            self._answers[self._page()] = self._kind
        to = self._to or (self._new_file() if self._folder else "")
        self._ears, self._mouth = playing.Mixed(), playing.Mixed(lambda why: self.notes.failed.emit(f"{why}. The rest goes on"), self._dictating)
        self._hear()
        self.notes.start(to, self._kind, self._ears, self._mouth)
        if not self.notes.active:
            self._ears.stop()
            self._mouth.stop()
            return "It couldn't start"
        self.notes.set_voices(self._sound and self._voice, self._kind == "meeting")
        self.note, self._gone, self._began, self._offered, self._quiet = self.notes.current, 0.0, time.monotonic(), False, False
        self._watch_call()
        if self._screen and self.sees:
            self.notes.watch(self._window)
        self.engine.keys.capture_escape(True)
        self._undo.start()
        self._look.start()
        self._follow()
        self.changed.emit()
        w = self._window
        known = "this screen" if w.get("area") == "screen" else "the selection" if w.get("area") else w and call_app(w["app"], w["title"])
        said = f"Taking notes of {known or f'“{self.title}”'}" if w else "Taking notes. Wayland only lets LibreWispr hear, not see"
        heard = ["Your voice is taken in too."] if self._voice else []
        if self.offersModel:
            self.engine.offer(said, "Download", self.needModel.emit, " ".join([*heard, f"Written notes need a {self.modelSize} download."]))
        else:
            self.engine.tell(said, " ".join([*heard, "Esc in the next 5 seconds throws it away.", *filter(None, [self.notes.low()])]))
        info = self.notes.store.note(self.note)
        return said + (", with your voice" if self._voice else "") + (f", into {info['file']}" if info["file"] else "")

    def _new_file(self) -> str:
        w = self._window
        path = Path(self._folder) / file_name(w.get("app", ""), w.get("title", ""), self._kind, datetime.now(), w.get("area", "").capitalize())
        return str(next(p for n in range(1, 1000) if not (p := path.with_name(f"{path.stem} {n}.md") if n > 1 else path).exists()))

    def _switch(self) -> str:
        """The card was changed while it runs."""
        now, was = self._window, self.notes.window or {}
        self._remember()
        if self._screen and self.sees and now != was:  # also the same window with another tab, chosen on the card
            self.notes.watch(now)
        elif not self._screen:
            self.notes.watchWindow(0)
        self._hear(computer=bool(self._ears.playing) != self._sound or self._heard != (now.get("id"), self._all()), voice=bool(self._mouth.mic) != self._voice)
        self.notes.set_kind(self.note, self._kind)
        self.notes.set_voices(self._sound and self._voice, self._kind == "meeting")
        self._gone = 0.0
        self._watch_call()
        self._follow()
        self.changed.emit()
        return "Changed"

    def _watch_call(self) -> None:
        w = self._window
        if self._kind == "lecture" and not self._voice and not self._offered:
            self._begins.begin(self._talking)
        else:
            self._begins.stop()
        if self.sees and w and not w.get("area") and in_call(w["app"], w["title"]):
            self._over.begin(lambda: self._window.get("id", 0))
        elif self._kind == "meeting":  # only the microphone has given it away, or the user
            title, alone = w.get("title", ""), not w or bool(w.get("area"))
            self._over.begin(lambda: 0 if alone else self._window.get("id", 0), lambda now: alone or same_page(title, now) or kind_of(w["app"], now) == "meeting", self._talking is True)
        else:
            self._over.stop()

    def _call_began(self, note: int = 0) -> None:
        """Notes that began as those of a lecture, and now somebody can be heard by others. Asked once: it may also be another program that listens."""
        note = note or self.note
        if not note or note != self.note or self._kind != "lecture" or self._voice:
            return
        if self.engine.recorder:  # not into the middle of a dictation
            QTimer.singleShot(AGAIN_S * 1000, lambda: self._call_began(note))
            return
        self._offered = True
        self.engine.offer("This looks like a call. Take in your voice too?", "Yes", self._take_voice, "The others aren't told. Ask them first.", OFFER_S)

    def _take_voice(self) -> None:
        if self.note and self._kind == "lecture":
            self.set("kind", "meeting")
            if not self._open:
                self._switch()

    def _dictating(self) -> bool:
        """What is dictated during a call isn't said to the others, so it isn't in the notes either. The last syllable comes a moment after the key."""
        now = time.monotonic()
        if self.engine.recorder:
            self._dictated = now
        return now - self._dictated < 0.4

    def _escape(self) -> None:
        """Escape leaves pick mode. In the first seconds of a capture, it's as if it had never been started."""
        if self.picker.is_open:
            QTimer.singleShot(40, self.picker.escape)
            return
        if not self.note or not self._undo.isActive():
            return
        note, info = self.note, self.notes.store.note(self.note)
        self.notes.delete(note)
        if info and info["file"]:
            self.notes.unfile(info)
        self.engine.tell("Thrown away. Nothing was kept")

    def _ended(self) -> None:
        if self.note:
            self.last, self.note = self.note, 0
            if self._over.by_title and time.monotonic() - self._began >= SHORT_S and not self.config["offer_calls"] and not self.config["calls_asked"]:
                QTimer.singleShot(ASK_LATER_S * 1000, self._ask_for_every_call)
            self._over.stop()
            self._begins.stop()
            self._ears = self._mouth = None
            self._window = {}
            self._undo.stop()
            self.engine.keys.capture_escape(False)
            self.close() if self._open else self.changed.emit()
        self._follow()

    # --- following the window --------------------------------------------------------------------------------
    def _follow(self) -> None:
        """Keep the outline around the window that is being looked at, and only then."""
        looked_at = self.notes.window
        window = looked_at or (self._window if self.note else {})
        if not window or not self.sees or not self.notes.active:
            self._look.stop()
            self._watch_moves(0)
            return self.outline.hide()
        if not self._look.isActive():
            self._look.start(self.desktop.glance)
        place = {"rect": window["rect"], "shown": True} if window.get("area") else self.desktop.place(window["id"])
        if place is None:
            self.outline.hide()
            return self._closed(window)
        self._gone = 0.0
        self._watch_moves(0 if window.get("area") else window["id"])
        if looked_at and place["shown"]:
            paused, away, before = self.notes.paused, self.notes.away, self.outline.frame
            p = self._ears and self._ears.playing
            all_ = p and not p.alone and self.note and self.notes.seconds > 8  # by then it's known whether the app can be heard by itself
            doing = "Paused" if paused else "LibreWispr only takes in the sound" if away else "LibreWispr is taking notes"
            self.outline.show(place["rect"], f"{doing}  {self.notes.elapsed}{'  all sound' if all_ else ''}", paused or away, away and not paused)
            if LINUX:
                self.outline.leave_out(self.ours())
            if not self._moves:  # look often while it is being moved, and rarely when it isn't
                self._still = 0 if before != self.outline.frame else self._still + 1
                pace = 16 if self._still < 40 else self.desktop.glance
                if self._look.interval() != pace:
                    self._look.setInterval(pace)
            elif self.sender() is self._look and not self.desktop.composited():
                self.outline.lift()
        else:
            self.outline.hide()

    def _same(self, window: dict, title: str) -> bool:
        """Asked before each picture: does the window still show what was chosen? With a title that doesn't say so for certain, two things tell the next video from somebody's mail. Nobody gets to
        another tab without a click or a key, so a page that changes while nobody touches the computer, or while the window is behind others, has gone on by itself. And if somebody clicked,
        the next video is the one that begins to play."""
        now, front = time.monotonic(), self.desktop.front() == window["id"]
        pages, (when, before, was_front, since) = window.setdefault("pages", [window["title"]]), window.get("last", (0.0, "", True, 0))
        heard = self.notes.heard
        since = since if title == before else len(heard)
        window["last"] = now, title, front, since
        if any(still(window["app"], page, title) for page in pages):
            return True
        by_itself = not self.notes.away and now - when < 2 * slides.EVERY_S + 1 and (not front and not was_front or getattr(self.desktop, "untouched", lambda: 0.0)() > ALONE_S)
        by_itself &= not in_call(window["app"], window["title"])  # Teams goes back to the calendar when somebody else ends the call
        if not by_itself and not plays_next(window["title"], title, heard, since):
            return False
        if not {*_parts(title)} <= {*_parts(window["title"])}:  # on the way to the next one, a page can be called "YouTube" for a moment
            pages.append(title)
        return True

    def this_page(self) -> None:
        """The button at the outline: what the window shows now belongs to it as well."""
        looked_at = self.notes.window
        if title := next((w["title"] for w in self.desktop.windows() if w["id"] == looked_at.get("id")), ""):
            looked_at.setdefault("pages", [looked_at["title"]]).append(title)
            self.notes.set_away(False)
            self._follow()

    def _without_us(self, picture: QImage) -> QImage:
        """Pictures of a window don't have the outline in them. Pictures of the screen do, and those of windows on a desktop without a
        compositor: there, our own windows are painted over with what is beside them."""
        w = self.notes.window
        if not w.get("area") and self.desktop.composited():
            return picture
        place = {"rect": w["rect"]} if w.get("area") else self.desktop.place(w["id"])
        if not place:
            return picture
        x, y, wide, high = place["rect"]
        if not w.get("area"):  # the picture is only the inside of a window, below its title bar
            x, y = x + (wide - picture.width()) // 2, y + high - picture.height() - (wide - picture.width()) // 2
        k = picture.width() / wide if w.get("area") else 1
        out = QImage(picture)
        p = QPainter(out)
        for r in [*(real(o) for o in self.outline.windows if o.isVisible()), *self.ours()]:
            r = QRect(round((r.x() - x) * k), round((r.y() - y) * k), round(r.width() * k), round(r.height() * k)) & out.rect()
            if r.isEmpty():
                continue
            if r.width() >= r.height():  # each column goes on from the pixel above or below
                line = r.y() - 1 if r.y() > 0 else min(r.bottom() + 1, out.height() - 1)
                p.drawImage(r, picture, QRect(r.x(), line, r.width(), 1))
            else:
                line = r.right() + 1 if r.right() + 1 < out.width() else r.x() - 1
                p.drawImage(r, picture, QRect(max(0, line), r.y(), 1, r.height()))
        p.end()
        return out

    def _watch_moves(self, window: int) -> None:
        if self._moves and self._moves[0] == window or not window and not self._moves:
            return
        if self._moves:
            self._notifier.setEnabled(False)
            self._notifier.deleteLater()
            self._moves[1].close()
            self._moves = self._notifier = None
        if window and hasattr(self.desktop, "moves"):
            moves = self.desktop.moves(window)
            self._moves, self._notifier = (window, moves), QSocketNotifier(moves.fileno(), QSocketNotifier.Type.Read, self)
            self._notifier.activated.connect(self._moved)

    def _moved(self, *_) -> None:
        if self._moves:
            self._moves[1].read()
            self._follow()

    def _closed(self, window: dict) -> None:
        self._watch_moves(0)
        self._look.setInterval(500)
        if after := successor(window, self.desktop.windows()):
            if self.notes.window:
                self.notes.watchWindow(after["id"])
            if self.note:
                self._window = after
                self._hear(voice=False)
            self._gone = 0.0
            return
        self._gone = self._gone or time.monotonic()
        if not self.note:
            self.notes.watchWindow(0)  # an ordinary recording goes on without the slides
        elif time.monotonic() - self._gone >= GONE_S:
            self.notes.stop()
            self.engine.tell("The window was closed, so the notes end here")

    # --- a call has started ------------------------------------------------------------------------------------
    def apply_config(self) -> None:
        on = self.config["offer_calls"] and self.sees
        self._calls.start() if on else self._calls.stop()

    def _look_for_call(self) -> None:
        calls = {w["id"]: w for w in self.desktop.windows() if in_call(w["app"], w["title"])}
        self._asked &= set(calls)
        if (new := [w for i, w in calls.items() if i not in self._asked]) and not self.notes.active and not self._open and not self.engine.recorder:
            threading.Thread(target=lambda: self._calling.emit(new[0]) if playing.mic_in_use() is not False else None, daemon=True).start()

    def _offer_call(self, window: dict) -> None:
        if window["id"] not in self._asked and not self.notes.active and not self.engine.recorder:
            self._asked.add(window["id"])  # once for each call
            self.engine.offer("Take notes of this call?", "Take notes", lambda: self.begin(window["id"]), "The others aren't told. Ask them first.", OFFER_S)

    def _ask_for_every_call(self) -> None:
        """Once, after the first call with notes. Nobody would look for it in Settings."""
        if self.engine.recorder or self.notes.active or self._open:
            return
        self.configure({"calls_asked": True})
        self.engine.offer("Offer this for every call?", "Yes", self._offer_every_call, "To notice one, LibreWispr then looks at the titles of your windows, and at whether another program uses the microphone. It never starts by itself.", OFFER_S)

    def _offer_every_call(self) -> None:
        self.configure({"offer_calls": True})
        self.apply_config()

    def shutdown(self) -> None:
        self._calls.stop()
        self._over.stop()
        self._begins.stop()
        self._look.stop()
        self._watch_moves(0)
        self.picker.leave()
        self.outline.close()
