"""The boxes in LibreWispr's own window: a draft, a snippet, the first tries, the search. Words go into them directly, without any keys and without the clipboard. So they arrive on every
system, also where LibreWispr may press no keys, and what stands around the cursor is known without asking anybody."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, Qt
from PySide6.QtGui import QGuiApplication, QInputMethodEvent, QInputMethodQueryEvent, QKeyEvent
from PySide6.QtQuick import QQuickItem, QQuickWindow

_SECRET = Qt.InputMethodHint.ImhHiddenText | Qt.InputMethodHint.ImhSensitiveData


def window(target: dict | None) -> QQuickWindow | None:
    """Our own window, if that's the one in front. target: what the desktop says about it. On Wayland that's nothing at all, and only we know."""
    if target is None or target.get("pid") != os.getpid() and (target.get("pid") is not None or target.get("class")):
        return None
    front = QGuiApplication.focusWindow()
    return front if isinstance(front, QQuickWindow) and front.isVisible() else None


def box(target: dict | None) -> QQuickItem | None:
    """The one with the cursor in it."""
    front = window(target)
    item = front.activeFocusItem() if front else None
    return item if item and item.property("selectionStart") is not None and not item.property("readOnly") else None


def around(item: QQuickItem) -> tuple[str, str, str]:
    """What stands before the cursor, behind it, and what is marked. Nothing of a password."""
    if _hints(item) & _SECRET:
        return "", "", ""
    units, (a, b) = item.property("text").encode("utf-16-le", "surrogatepass"), (2 * item.property(p) for p in ("selectionStart", "selectionEnd"))  # Qt counts an emoji as two
    return tuple(part.decode("utf-16-le", "replace") for part in (units[:a], units[b:], units[a:b]))


def put(item: QQuickItem, words: str) -> None:
    """At the cursor, or in the place of what is marked. One step for undo, as if it had been typed."""
    event = QInputMethodEvent()
    event.setCommitString(words if _hints(item) & Qt.InputMethodHint.ImhMultiLine else " ".join(words.split("\n")))
    QCoreApplication.sendEvent(item, event)


class Typed:
    """Has somebody just typed into one of these boxes? No key is watched for that: whoever wants to know asks now and then, and between two looks something is different or it isn't."""

    def __init__(self, front: QQuickWindow):
        self.front, self._was, self._changed = front, 0, 0.0

    def lately(self, seconds: float) -> bool:
        item = self.front.activeFocusItem() if self.front.isVisible() else None
        if not item or item.property("selectionStart") is None:
            return False
        if (now := hash(tuple(item.property(p) for p in ("text", "preeditText", "cursorPosition")))) != self._was:  # preedit: letters that become one sign, as in Japanese
            self._was, self._changed = now, time.monotonic()
        return time.monotonic() - self._changed < seconds


def enter(item: QQuickItem) -> None:
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QCoreApplication.sendEvent(item, QKeyEvent(kind, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier, "\r"))


def undo(item: QQuickItem) -> None:
    QMetaObject.invokeMethod(item, "undo")


def swap(item: QQuickItem, old: str, new: str) -> bool:
    """Put `new` in the place of `old`, if that stands right before the cursor."""
    before, _, marked = around(item)
    if marked or not old or not before.endswith(old):
        return False
    end = item.property("cursorPosition")
    item.select(end - len(old.encode("utf-16-le", "surrogatepass")) // 2, end)
    put(item, new)
    return True


def _hints(item: QQuickItem) -> Qt.InputMethodHint:
    asked = QInputMethodQueryEvent(Qt.InputMethodQuery.ImHints)
    QCoreApplication.sendEvent(item, asked)
    return Qt.InputMethodHint(asked.value(Qt.InputMethodQuery.ImHints) or 0)
