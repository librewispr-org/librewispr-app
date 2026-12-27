"""The page behind the number on Home: how much somebody said, how quickly, into which programs, and what LibreWispr learned from it.

All of it is worked out from the history that is there, each time the page is open, in a thread of its own. Nothing of it is written down. So what was deleted doesn't count, what got too
old doesn't either, and whoever keeps no history has no numbers. Long recordings are left out, because it's mostly others who speak in them."""
from __future__ import annotations

import re
import sqlite3
import threading
from collections import Counter
from contextlib import closing
from datetime import date, timedelta

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from .learn import letters

DAYS = 91       # as many as the bars go back
TYPING = 52     # words a minute, on average, of 168,000 people who copied sentences. Whoever has to think of them first is slower, so this doesn't flatter LibreWispr
STUDY = "https://doi.org/10.1145/3173574.3174220"  # Dhakal, Feit, Kristensson, Oulasvirta: Observations on Typing from 136 Million Keystrokes, CHI 2018
FEW = 5         # programs, and words that were put right
ONCE = 1000     # dictations are read at a time, so that deleting never has to wait for this
# The words of a dictation, as in store.spoken. Those from before 0.10 also have the words of snippets in them. More than two bytes for a letter: a language without spaces
_SPOKEN = "CASE WHEN length(CAST(text AS BLOB))>2*length(text) THEN min(length(text), length(raw)) ELSE min(words, length(raw)-length(replace(raw,' ',''))+1) END"
_CALLED = {"code": "VS Code", "devenv": "Visual Studio", "google-chrome": "Chrome", "jetbrains-idea": "IntelliJ IDEA", "librewispr": "LibreWispr", "microsoft-edge": "Edge", "msedge": "Edge", "olk": "Outlook",
           "powerpnt": "PowerPoint", "soffice": "LibreOffice", "sotto": "LibreWispr", "windowsterminal": "Windows Terminal", "winword": "Word"}
_BREAKS = str.maketrans(dict.fromkeys("\n\r\t.,;:!?()[]{}<>\"'\u201c\u201d\u2018\u2019*`/\\@#_-\u2013\u2014\u2026", " "))


def program(name: str) -> str:
    """What people call it: "org.gnome.TextEditor" is TextEditor, and "ghostty" is Ghostty."""
    last = name.rsplit(".", 1)[-1] if re.fullmatch(r"[A-Za-z][\w-]*(\.[\w-]+){2,}", name) else name
    last = _CALLED.get(last.lower(), last.replace("-", " ").replace("_", " ").strip())
    return last[:1].upper() + last[1:] if last == last.lower() else last


def took(minutes: float) -> str:
    m = round(minutes)
    return ("less than a minute" if m < 1 else f"{m} min" if m < 60 else f"{m // 60:,} h {m % 60} min" if m % 60 else f"{m // 60:,} h").replace(" ", "\u00a0")  # in one piece


def span(days: int) -> str:
    """What "Keep for" leaves of the history, or "" for all of it."""
    return {0: "", 1: "the last day", 7: "the last week", 365: "the last year"}.get(days, f"the last {days} days")


def _put_right(db: sqlite3.Connection) -> list[dict]:
    """The words that LibreWispr put in the place of what was heard, each with the number of dictations and what it was mostly heard as. What somebody changed afterwards isn't among them,
    nor what an instruction or a snippet brought along."""
    heard: dict[str, set[str]] = {}  # word -> what it's known to be misheard as
    for word, sounds in db.execute("SELECT word, sounds FROM dictionary"):
        heard.setdefault(word, set()).update(s for x in sounds.split(",") if (s := " ".join(x.lower().translate(_BREAKS).split())))
    for was, word in db.execute("SELECT heard, typed FROM confusions WHERE n>0"):
        heard.setdefault(word, set()).add(" ".join(was.translate(_BREAKS).split()))
    words, begins = {}, {}
    for word in heard:
        if parts := word.lower().translate(_BREAKS).split():
            words[word] = f" {' '.join(parts)} "
            begins.setdefault(parts[0], []).append(word)
    first, times, known, after = frozenset(begins), Counter(), {}, 0
    while words and (rows := db.execute("SELECT id, raw, text, edited<>'' OR kind<>'' AND plain='' FROM history WHERE id>? ORDER BY id LIMIT ?", (after, ONCE)).fetchall()):
        after = rows[-1][0]
        for _, raw, text, other in rows:
            wrote = text.lower().translate(_BREAKS).split()
            if other or first.isdisjoint(wrote):
                continue
            was = raw.lower().translate(_BREAKS).split()
            if len(wrote) > 1.5 * len(was) + 3:
                continue
            now, then, whole = f" {' '.join(wrote)} ", f" {' '.join(was)} ", letters(raw)
            for word in {w for b in first.intersection(wrote) for w in begins[b]}:
                if words[word] in now and words[word] not in then and (letters(word) not in whole or any(f" {h} " in then for h in heard[word])):  # "well-known" for "well known" is no other word
                    times[word] += 1
                    known.setdefault(word, Counter()).update(h for h in heard[word] if f" {h} " in then)
    return [{"word": w, "times": n, "heard": known[w].most_common(1)[0][0] if known[w] else ""} for w, n in sorted(times.items(), key=lambda x: (-x[1], x[0].lower()))[:FEW]]


def work_out(path: str, keep_days: int = 0, today: date | None = None) -> dict:
    """Everything the page needs, read from the database at `path`."""
    today = today or date.today()
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA query_only=ON")
        found = db.execute(f"SELECT date(ts,'unixepoch','localtime'), app, COUNT(*), SUM(words), SUM({_SPOKEN}), SUM(speech_s), SUM(latency_ms) FROM history WHERE text<>'' AND speech_s>0 GROUP BY 1, 2").fetchall()
        sources = dict(db.execute("SELECT source, COUNT(*) FROM dictionary GROUP BY source").fetchall())
        right = _put_right(db)
    words, count, places = Counter(), Counter(), Counter()
    for day, app, n, w, *_ in found:
        words[day] += w
        count[day] += n
        places[program(app)] += w
    first = date.fromisoformat(min(words)) if words else today
    since = max(min(first, today - timedelta(13)), today - timedelta(DAYS - 1))  # at least two weeks, or a few bars would look like a lot
    if keep_days:
        since = max(since, today - timedelta(keep_days))  # there is nothing older, but that doesn't mean that nobody said anything
    days = [since + timedelta(i) for i in range((today - since).days + 1)]
    unknown = places.pop("", 0)
    most = [(name, w) for name, w in sorted(places.items(), key=lambda x: (-x[1], x[0])) if w][:FEW]
    return {"dictations": sum(count.values()), "words": sum(words.values()), "since": f"{first:%B} {first.day}" + (f", {first.year}" if first.year != today.year else ""),
            "days": [{"day": "Today" if d == today else f"{d:%A, %B} {d.day}", "words": words[d.isoformat()], "count": count[d.isoformat()], "mark": f"{d:%a}" if len(days) < 16 else f"{d:%B}" if d.day == 1 else ""} for d in days],
            "spoken": sum(f[4] for f in found), "speech": sum(f[5] for f in found) / 60, "waiting": sum(f[6] for f in found) / 60000,
            "places": [{"name": name, "words": w} for name, w in most], "elsewhere": sum(places.values()) + unknown - sum(w for _, w in most),
            "learned": {k: sources.get(k, 0) for k in ("fixed", "used", "notes", "you")}, "right": right}


def compared(spoken: int, speech: float, waiting: float, typing: int) -> dict:
    """Talking next to typing, in words a minute and in time. Too little was said for that: empty."""
    if speech < 1 or not spoken:
        return {"speed": 0}
    typed, said = spoken / typing, speech + waiting
    return {"speed": round(spoken / speech), "typed": took(typed), "said": took(said), "less": took(abs(typed - said)), "sooner": typed > said}


class Tally(QObject):
    """The page "Your numbers"."""
    changed = Signal()
    _done = Signal(object)

    def __init__(self, hub):
        super().__init__(hub)
        self.hub, self._found, self._on, self._busy, self._again = hub, None, False, False, False
        self._soon = QTimer(self, interval=700, singleShot=True)  # several things may change at once
        self._soon.timeout.connect(self._begin)
        self._done.connect(self._show)
        hub.dataChanged.connect(lambda: self._on and self._soon.start())
        hub.configChanged.connect(self.changed)

    typing = Property(int, lambda s: s.hub.config["typing_speed"] or TYPING, notify=changed)
    average = Property(int, lambda s: TYPING, constant=True)
    study = Property(str, lambda s: STUDY, constant=True)
    span = Property(str, lambda s: span(int(s.hub.config["keep_days"])), notify=changed)

    @Slot(bool)
    def look(self, on: bool) -> None:
        """The page was opened or closed."""
        self._on = on
        if on:
            return self._begin()
        self._soon.stop()
        self._found = None

    def _begin(self) -> None:
        if self._busy:
            self._again = True
            return
        path, keep = self.hub.store.db.execute("PRAGMA database_list").fetchone()[2], int(self.hub.config["keep_days"])
        self._busy, self._again = True, False

        def work():
            try:
                found = work_out(path, keep)
            except sqlite3.Error:
                found = None
            self._done.emit(found)
        threading.Thread(target=work, name="sotto-tally", daemon=True).start()

    def _show(self, found: dict | None) -> None:
        self._busy = False
        if not self._on:
            return
        if self._again:
            self._begin()
        self._found = found or self._found or {"trouble": "LibreWispr can't read your history right now"}
        self.changed.emit()

    def _view(self) -> dict:
        f = self._found
        return {**f, **compared(f["spoken"], f["speech"], f["waiting"], self.typing)} if f and "words" in f else f or {}

    view = Property(dict, _view, notify=changed)
