"""When a call begins and when it is over, going by who uses a microphone. Half of a call is what the user says. If its notes began like those of a lecture, because its window is called
something that LibreWispr doesn't know, that half would be missing, and nobody would notice before it's too late.

When a call is over, its notes end, also in a browser, where the window stays and shows something else. Otherwise whatever is opened next would be recorded, too.

Neither sign is enough by itself. Somebody who looks at another tab changes the title of the window, and somebody who is muted may give back the microphone. So both have to be
gone for a while, and even then the notes only pause at first, and somebody who is still in the call can go on with one click."""
from __future__ import annotations

import threading
import time
from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer, Signal

from . import playing

LOOK_S = 2     # how often to look
OVER_S = 20    # no call in the title, and no microphone in use, for this long
ENDS_S = 15    # so long there is to say that it goes on
OFFER_S = 30   # and to answer a question that nothing hangs on
SHORT_S = 60   # notes of less than this were a try, and no reason to ask whether to offer them for every call
ASK_S = 0.5    # so long the beginning of notes waits for the system to say who uses a microphone
SURE_S = 60    # a microphone that was in use for less than this in all may have been a voice message
QUIET_S = 120  # so long nobody else has used one, though the window hasn't changed. Somebody who is muted may give it back
CALM_S = 6     # how often to ask during a lecture, and during a call that only the microphone gave away


class Others:
    """The question whether another program uses a microphone. Then it's a call, whatever its window is called and in whatever language. It is asked in a thread, because a sound system can hang."""

    def __init__(self, then: Callable[[bool | None], None] = lambda used: None):
        self._said: list[bool | None] = []
        self._until = time.monotonic() + ASK_S

        def ask() -> None:
            self._said.append(playing.mic_in_use())
            then(self._said[0])
        self._asking = threading.Thread(target=ask, name="sotto-call", daemon=True)
        self._asking.start()

    def answer(self) -> bool | None:
        """Waits for it, but not for longer than ASK_S after it was asked. None: the system can't say, or hasn't yet."""
        self._asking.join(max(0.0, self._until - time.monotonic()))
        return self._said[0] if self._said else None


class CallBegins(QObject):
    """During notes without the user's voice, as of a lecture: does another program begin to use a microphone? Then it probably was no lecture, or somebody has only now joined the call."""
    seen = Signal()
    _told = Signal(int, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._number, self._before, self._asking = 0, None, None
        self._look = QTimer(self, interval=CALM_S * 1000)
        self._look.timeout.connect(self.look)
        self._told.connect(self._heard)

    def begin(self, before: bool | None) -> None:
        """`before`: what was known when the notes began."""
        self._number += 1
        self._before = before
        self._look.start()

    def stop(self) -> None:
        self._number += 1
        self._look.stop()

    def look(self) -> None:
        if self._asking and self._asking.is_alive():  # a sound system that hangs
            return
        number = self._number
        self._asking = threading.Thread(target=lambda: self._told.emit(number, playing.mic_in_use()), name="sotto-call", daemon=True)
        self._asking.start()

    def _heard(self, number: int, used: bool | None) -> None:
        if number != self._number or used is None:
            return
        before, self._before = self._before, used
        if used and before is False:
            self.stop()
            self.seen.emit()


class CallWatch(QObject):
    _told = Signal(int, object)

    def __init__(self, notes, engine, in_call: Callable[[str, str], bool], parent=None):
        super().__init__(parent)
        self.notes, self.engine, self.desktop, self.in_call = notes, engine, engine.desktop, in_call
        self._number = 0        # counts the calls, so that an answer about the last one is no answer about this one
        self._window: Callable[[], int] = lambda: 0
        self._same: Callable[[str], bool] | None = None
        self._clear()
        self._look = QTimer(self, interval=LOOK_S * 1000)
        self._look.timeout.connect(self.look)
        self._ends = QTimer(self, singleShot=True)
        self._ends.timeout.connect(self._end)
        self._told.connect(self._heard)

    def _clear(self) -> None:
        self._there = True      # does the title look like a call?
        self._used = False      # did anybody use a microphone in it? If not, that nobody does says nothing
        self._since = 0.0       # when both signs were gone
        self._asked = False     # and it was said, so not once more until the call is back
        self._doubted = False   # it was asked although the window hadn't changed
        self._sure = False      # it was a call, and not only another program that listened for a moment
        self._total, self._using = 0.0, 0.0  # for how long a microphone was in use, and when that was last seen
        self._blind = False     # the system can't say who uses a microphone
        self._looked = 0.0
        self._paused = False    # by us
        self._asking: threading.Thread | None = None

    def begin(self, window: Callable[[], int], same: Callable[[str], bool] | None = None, talking: bool = False) -> None:
        """`window`: the number of the one with the call, which can change. 0: there is none, as for the whole screen. `same`, for a call that isn't known by its title: does a title
        say that the window still shows what it did? `talking`: another program used a microphone when the notes began."""
        self._number += 1
        self._clear()
        self._sure = talking or not same
        self._used = talking  # from then on the system may never say anything again
        self._window, self._same = window, same
        self._look.start()

    def stop(self) -> None:
        self._number += 1
        self._look.stop()
        self._ends.stop()

    @property
    def running(self) -> bool:
        return self._look.isActive()

    @property
    def by_title(self) -> bool:
        """Is it a call that is known by its title?"""
        return self.running and not self._same

    def look(self) -> None:
        window = self._window()
        here = next((w for w in self.desktop.windows() if w["id"] == window), None) if window else {"app": "", "title": ""}
        if here is None:  # it's gone, and the notes end with it anyway
            return
        there, before = self.in_call(here["app"], here["title"]) or bool(self._same and self._same(here["title"])), self._there
        self._there = there
        if there != before:
            self._since, self._asked = 0.0, False
        if there and (not self._same or not before):
            self._back()
        if there and self._used and (not self._same or time.monotonic() - self._looked < CALM_S):
            return
        self._looked = time.monotonic()
        if self._asking and self._asking.is_alive():  # a sound system that hangs
            return
        number = self._number
        self._asking = threading.Thread(target=lambda: self._told.emit(number, playing.mic_in_use()), name="sotto-call", daemon=True)
        self._asking.start()

    def _heard(self, number: int, used: bool | None) -> None:
        if number != self._number:
            return
        if self._there or self._same:
            self._used = self._used or bool(used)
        now = time.monotonic()
        if used and self._using:
            self._total += now - self._using
            self._sure = self._sure or self._total >= SURE_S
        self._using = now if used else 0.0
        if self._there and not self._same:
            return
        if used:
            return self._back()
        self._blind = used is None
        if self._same and not self._used:  # nobody has used one from the beginning, so it isn't a sign for anything
            return
        self._since = self._since or now
        if now - self._since >= (QUIET_S if self._there else OVER_S) and not self._asked and not self.engine.recorder:  # not into the middle of a dictation
            self._seems_over()
        return None

    def _back(self) -> None:
        """The call goes on. If it seemed to be over, that was wrong."""
        self._since, self._asked = 0.0, False
        if self._ends.isActive():
            self.go_on()

    def _seems_over(self) -> None:
        self._asked = True
        if self._there and self._doubted:
            return
        self._doubted = self._doubted or self._there
        if not self._used or not self._sure or self._there or self._blind:  # somebody only listened, is muted, has recorded something else, or it can't be seen: then nothing is certain
            self.engine.offer("Is the call over?", "End the notes", self.notes.stop, "Otherwise they go on until you end them.", OFFER_S)
            return
        if not self.notes.paused:
            self._paused = True
            self.notes.hold()
        self._ends.start(ENDS_S * 1000)
        self.engine.offer("The call seems to be over", "Keep going", self.go_on, f"The notes end in {ENDS_S} seconds. If you go on, nothing is missing.", ENDS_S)

    def go_on(self) -> None:
        self._ends.stop()
        if self._paused and self.notes.paused:
            self.notes.pause()
        self._paused = False

    def _end(self) -> None:
        if self._paused and not self.notes.paused:  # somebody has gone on with them by hand
            self._paused = False
            return
        self.notes.stop()
        self.engine.tell("The call is over, so the notes end here")
