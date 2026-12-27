"""A bare text box that mirrors its contents to a file, standing in for "whatever app you're using". textbox.py FILE [what the program is called]"""
import sys

from PySide6.QtWidgets import QApplication, QPlainTextEdit

a = QApplication(sys.argv[:1])
if len(sys.argv) > 2:
    a.setApplicationName(sys.argv[2])
e = QPlainTextEdit()
e.setWindowTitle("Untitled document")
e.textChanged.connect(lambda: open(sys.argv[1], "w").write(e.toPlainText()))
e.resize(700, 400)
e.show()
e.activateWindow()
a.exec()
