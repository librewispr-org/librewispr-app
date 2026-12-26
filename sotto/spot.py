"""Where the pill is. Usually that is the middle of the screen's lower edge. Somebody can drag it to another place, and there it stays: on each screen its own, also after a restart.
What the pill has to say stands above it, or below it where there is no room, and is always on the screen as a whole.

Nothing in here knows of windows, so a test can try every corner of any screen."""
from __future__ import annotations

import hashlib
from typing import NamedTuple

from PySide6.QtCore import QPoint, QRect

GAP = 12     # from the edge of the screen, as in Pill.qml
HALF = 4     # of the pill's height at rest
HOME = 24    # let go of this close to its usual place, it goes back there
AIR = 6      # between a card and the edge of the screen


class Stand(NamedTuple):
    x: int        # of the pill's window
    y: int
    at: float     # the middle of the pill in it
    under: bool   # what it says goes below it


def _most(low: int, value: int, high: int) -> int:
    return max(low, min(value, high))


def usual(area: QRect) -> QPoint:
    """The middle of the pill at rest."""
    return QPoint(area.x() + (area.width() + 1) // 2, area.y() + area.height() - GAP - HALF)


def within(at: QPoint, area: QRect) -> QPoint:
    """The nearest place that is wholly on the screen."""
    side = 21 + GAP
    return QPoint(_most(area.x() + side, at.x(), area.x() + area.width() - side), _most(area.y() + GAP + HALF, at.y(), area.y() + area.height() - GAP - HALF))


def name(screen) -> str:
    """Which screen it is, also when it's plugged in somewhere else. Screens tell their serial number, and that needn't be in the settings, so this is only a mark that is made from it."""
    known = [screen.manufacturer(), screen.model(), screen.serialNumber()]
    return hashlib.blake2b("\n".join(known if known[2] else [*known, screen.name()]).encode(), digest_size=6).hexdigest()


def share(at: QPoint, area: QRect) -> list[float]:
    """For the settings: how far to the right and how far down, so that it still fits when the screen gets another size."""
    return [round((at.x() - area.x()) / area.width(), 4), round((at.y() - area.y()) / area.height(), 4)]


def kept(what, area: QRect) -> QPoint | None:
    """The way back from there. None if it's in its usual place, or if the settings were edited and make no sense."""
    if not isinstance(what, list) or len(what) != 2 or not all(isinstance(n, (int, float)) and 0 <= n <= 1 for n in what):
        return None
    return within(QPoint(area.x() + round(what[0] * area.width()), area.y() + round(what[1] * area.height())), area)


def dropped(at: QPoint, area: QRect) -> QPoint | None:
    """Where it stays when it's let go of. None for its usual place."""
    at, home = within(at, area), usual(area)
    return None if abs(at.x() - home.x()) <= HOME and abs(at.y() - home.y()) <= HOME else at


def stand(at: QPoint, area: QRect, wide: int, high: int, under: bool | None = None) -> Stand:
    """The pill's window, which has room for what it says. From side to side all of it is on the screen, so near an edge the pill isn't in its middle. `under`: as it is now, while it's being dragged."""
    if under is None:
        above, below = at.y() + HALF + GAP - area.y(), area.y() + area.height() - at.y() + HALF + GAP
        under = above < high and below > above
    x = _most(area.x(), at.x() - (wide + 1) // 2, max(area.x(), area.x() + area.width() - wide))
    return Stand(x, at.y() - HALF - GAP if under else at.y() + HALF + GAP - high, at.x() - x - 0.5, under)


def card(at: QPoint, line: int, under: bool, area: QRect, wide: int, high: int) -> QPoint:
    """For a card that begins or ends at this line. On a small screen it may have to cover the pill, because all of the card has to be there."""
    return QPoint(_most(area.x() + AIR, at.x() - wide // 2, area.x() + area.width() - AIR - wide), _most(area.y() + AIR, line if under else line - high, area.y() + area.height() - AIR - high))
