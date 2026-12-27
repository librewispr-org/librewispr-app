"""The first tries: somebody finds out how dictating works, in LibreWispr's own window. What came of the last one, how fast they talked, and where to go on from there.

They are ordinary dictations, typed into the box in the window and kept in the history. Nothing else of them is kept, and the names of the open programs aren't either."""
from __future__ import annotations

import re
import time

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from .text import _DENSE_ONE, needs_sense

ENOUGH, LONG_S = 12, 4  # words and seconds. With less than that, how fast somebody talks is mostly chance
MOST = 4                # programs to choose from
# Programs in which people write, as they are called by those who use them: only these are offered. The names are those of a process on Windows, a program on a Mac, or a class of windows on X11.
WRITING = [(name, re.compile(rx, re.I)) for name, rx in {
    "Slack": r"slack", "Microsoft Teams": r"(ms-?|microsoft )?teams.*", "Outlook": r"(microsoft )?outlook|olk", "Thunderbird": r".*thunderbird.*|betterbird", "Discord": r"discord|vesktop",
    "Telegram": r"telegram.*|org\.telegram.*", "Signal": r"signal", "WhatsApp": r".*whatsapp.*", "Element": r"element", "Mattermost": r"mattermost.*", "Zoom": r"zoom(\.us)?", "Messages": r"messages", "Mail": r"mail", "Evolution": r".*evolution",
    "Geary": r".*geary", "Word": r"winword|microsoft word", "LibreOffice Writer": r"libreoffice-writer|soffice.*|libreoffice", "Pages": r"pages", "Notes": r"notes", "Notion": r"notion.*", "Obsidian": r"obsidian", "OneNote": r"(microsoft )?onenote",
    "Notepad": r"notepad", "Notepad++": r"notepad\+\+", "TextEdit": r"textedit", "Text Editor": r"gedit|org\.gnome\.(gedit|texteditor)|gnome-text-editor|xed|pluma|mousepad", "Kate": r"(org\.kde\.)?kate", "KWrite": r"(org\.kde\.)?kwrite",
    "Chrome": r"(google[ -])?chrome", "Chromium": r"chromium.*", "Firefox": r"(org\.mozilla\.)?firefox.*|navigator", "Safari": r"safari", "Edge": r"msedge|microsoft[ -]edge", "Brave": r"brave.*", "Vivaldi": r"vivaldi.*", "Opera": r"opera", "Arc": r"arc", "Zen": r"zen.*",
    "LibreWolf": r"librewolf", "Claude": r"claude", "ChatGPT": r"chatgpt", "VS Code": r"code|visual studio code", "VSCodium": r"(vs)?codium", "Cursor": r"cursor", "Zed": r"zed|dev\.zed\.zed",
    "Terminal": r"terminal|gnome-terminal.*|windowsterminal|org\.gnome\.(terminal|console|ptyxis)|xfce4-terminal|konsole|org\.kde\.konsole|xterm", "iTerm": r"iterm2?", "Ghostty": r".*ghostty", "Kitty": r"kitty", "Alacritty": r"alacritty", "WezTerm": r".*wezterm.*"}.items()]


def places(programs: list[dict]) -> list[dict]:
    """[{"label", "id"}]: those of the open programs in which people write, each once, in the order in which they were used last."""
    found: dict[str, int] = {}
    for p in programs:
        if name := next((name for name, rx in WRITING if rx.fullmatch(p["app"])), ""):
            found.setdefault(name, p["id"])
    return [{"label": name, "id": id_} for name, id_ in list(found.items())[:MOST]]


class Tries(QObject):
    changed = Signal()

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine, self._on, self._free = engine, False, False
        self._last: dict = {}
        self._words, self._seconds, self._places = 0, 0.0, []
        self._before = engine.lesson
        engine.lesson = self._take
        engine.changed.connect(self._follow)

    def _set_on(self, on: bool) -> None:
        self._on = on

    on = Property(bool, lambda s: s._on, _set_on, notify=changed)
    last = Property(dict, lambda s: s._last, notify=changed)       # {"raw", "text", "seconds" from letting go until it was there, "free": without holding the key, "trouble", "deaf": which may be the microphone's fault,
    # "rough": the model that tidies up wasn't done in time, as on a slow computer that has just loaded it}
    words = Property(int, lambda s: s._words, notify=changed)
    seconds = Property(int, lambda s: round(s._seconds), notify=changed)
    speed = Property(int, lambda s: round(s._words / s._seconds * 60) if s._words >= ENOUGH and s._seconds >= LONG_S else 0, notify=changed)  # words a minute, in all of them together
    places = Property(list, lambda s: s._places, notify=changed)

    @Slot()
    def begin(self) -> None:
        self._words, self._seconds = 0, 0.0
        self.next()

    @Slot()
    def next(self) -> None:
        """Another one. The words of the last one still count."""
        self._last = {}
        self.changed.emit()

    def _follow(self) -> None:
        if self.engine.session:
            self._free = self.engine.free

    def _take(self, session, result: dict) -> bool:
        """Every dictation comes by here before it's typed. True if it's for the step with their own words, and not for typing."""
        if self._before and self._before(session, result):
            return True
        if self._on and not session.editing:
            raw, out = result.get("raw", "").strip(), result.get("text", "").strip()
            self._last = {"raw": raw, "text": out, "seconds": time.monotonic() - session.released, "free": self._free, "trouble": result.get("error", "") or ("" if out else "No words were heard"),
                          "deaf": not out and ("error" not in result or bool(result.get("mic"))),
                          "rough": bool(out) and not result.get("polished", True) and bool(self.engine.client.polisher) and needs_sense(raw)}
            if out and not _DENSE_ONE.search(raw):  # without spaces between the words, nobody can count them
                self._words += len(raw.split())
                self._seconds += session.seconds
            self.changed.emit()
        return False

    # --- and then out into real use ---------------------------------------------------------------------------
    @Slot()
    def look(self) -> None:
        """Which programs are open right now."""
        self._places = places(getattr(self.engine.desktop, "programs", list)())
        self.changed.emit()

    @Slot("QVariant")
    def go(self, program) -> None:
        self.engine.desktop.go_to(int(program))
        QTimer.singleShot(600, lambda: self.engine.recorder or self.engine.tell("Click where you want to write", f"Then hold {self.engine.hotkeyLabel} and talk."))
