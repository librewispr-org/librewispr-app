"""The box in which somebody writes a formatted text: the signs of Markdown are there, but faint, and the words between them look the way they will arrive."""
from __future__ import annotations

from PySide6.QtCore import QMimeData
from PySide6.QtGui import QColor, QFont, QSyntaxHighlighter, QTextCharFormat, QTextDocument

from . import rich


def _units(text: str) -> int:
    """How long that is for Qt, which counts an emoji as two."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


class Signs(QSyntaxHighlighter):
    def __init__(self, document: QTextDocument, faint: QColor):
        super().__init__(document)
        self.faint = faint

    @staticmethod
    def on(document: QTextDocument, faint: QColor) -> None:
        """Once for each box, and again when it gets light or dark."""
        mine = next((c for c in document.children() if isinstance(c, Signs)), None)
        if not mine:
            Signs(document, faint)
        elif mine.faint != faint:
            mine.faint = faint
            mine.rehighlight()

    def highlightBlock(self, line: str) -> None:
        inside, fence = self.previousBlockState() == 1, line.lstrip().startswith("```")
        self.setCurrentBlockState(1 if inside != fence else 0)  # between two of these, nothing is a sign
        if not inside and not fence:
            self._show(line, 0, QTextCharFormat())

    def _show(self, text: str, at: int, looks: QTextCharFormat) -> None:
        for m in rich.shapes(text):
            if m["code"]:
                continue
            what = "link" if m["link"] else "words"
            shown, faint = QTextCharFormat(looks), QTextCharFormat()
            faint.setForeground(self.faint)
            if m["link"]:
                shown.setFontUnderline(True)
            elif len(m["stars"]) > 1:
                shown.setFontWeight(QFont.Weight.Bold)
            if len(m["stars"] or "") % 2:
                shown.setFontItalic(True)
            start = at + _units(text[:m.start()])
            self.setFormat(start, _units(m[0]), faint)
            self.setFormat(at + _units(text[:m.start(what)]), _units(m[what]), shown)
            self._show(m[what], at + _units(text[:m.start(what)]), shown)


def pasted(there: QMimeData | None) -> str:
    """What is on the clipboard, for such a box: with its bold words, links and lists, if it has any."""
    if not there:
        return ""
    words = there.text().replace("\r\n", "\n")
    return rich.from_html(there.html(), words) if there.hasHtml() else words
