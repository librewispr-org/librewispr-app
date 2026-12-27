"""Text boxes with habits of their own, in a program of their own. usage: boxes.py KIND FILE   What is in it is always in FILE as well."""
import os
import sys
import time

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit, QTextEdit

kind, file = sys.argv[1:]
a = QApplication(sys.argv[:1])
a.setApplicationName(f"box-{kind}")
line = kind in ("line", "password")
e = QLineEdit() if line else QTextEdit() if kind == "formats" else QPlainTextEdit()
read = e.text if line else e.toHtml if kind == "formats" else e.toPlainText


class Told(QObject):
    """With SOTTO_BOX_LOG set, when a key came and when the text changed: for a computer on which something doesn't arrive."""
    def eventFilter(self, _to, event):
        if event.type() in (QEvent.Type.KeyPress, QEvent.Type.ApplicationActivate, QEvent.Type.ApplicationDeactivate):
            self.note(event.type().name + (f" {event.key():#x}" if event.type() == QEvent.Type.KeyPress else ""))
        return False

    def note(self, what):
        with open(os.environ["SOTTO_BOX_LOG"], "a", encoding="utf-8") as f:
            f.write(f"{time.time():.3f} {what}\n")


told = Told() if os.environ.get("SOTTO_BOX_LOG") else None
if told:
    a.installEventFilter(told)


def changed():
    if told:
        told.note(f"now it has {len(read())} letters")
    now = read()
    if kind == "corrects" and "it's" in now:  # like an app that improves what is typed
        c = e.textCursor()
        at = c.position()
        c.setPosition(now.index("it's"))
        c.setPosition(now.index("it's") + 4, c.MoveMode.KeepAnchor)
        c.insertText("it’s")
        c.setPosition(at)
        return e.setTextCursor(c)
    if kind == "adds" and now.endswith("."):
        return QTimer.singleShot(0, lambda: e.insertPlainText(" "))
    with open(file, "w", encoding="utf-8") as f:
        f.write(now)


if kind == "password":
    e.setEchoMode(QLineEdit.EchoMode.Password)
e.textChanged.connect(changed)
e.setWindowTitle(f"A box that {kind}")
e.resize(640, 60 if line else 260)
e.show()
e.activateWindow()
a.exec()
