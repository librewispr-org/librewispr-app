"""Written notes as HTML, for the clipboard: a mail or a document then gets headings and lists, not ** and - [ ].

Only the Markdown that writer.py uses. Qt could turn it into HTML too, but puts a font and a margin on every line, and those would come along.

And the way back, for a text that is to be rewritten: a model gets the links, the lists and what is bold as Markdown, and the mail gets them back."""
from __future__ import annotations

import re
from html import escape
from html.parser import HTMLParser

_ITEM = re.compile(r"(\s*)([-*+]|\d+[.)])\s+(?:\[([ xX])\]\s+)?(.*)")
_ROW = re.compile(r"\s*\|(.*)\|\s*$")


def _inline(text: str) -> str:
    out = []
    for i, part in enumerate(re.split(r"`([^`]+)`", text)):
        if i % 2:
            out.append(f"<code>{escape(part)}</code>")
            continue
        part = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", part)  # a picture would be fetched from wherever the text says
        part = escape(part, quote=False)
        part = re.sub(r"\[([^\]]+)\]\(((?:https?://|mailto:)[^\s)\"]+)\)", r'<a href="\2">\1</a>', part)
        part = re.sub(r"\*\*\*(\S(?:.*?\S)?)\*\*\*", r"<b><i>\1</i></b>", part)
        part = re.sub(r"\*\*(\S(?:.*?\S)?)\*\*", r"<b>\1</b>", part)
        out.append(re.sub(r"(?<![\w*])\*(\S(?:[^*]*\S)?)\*(?![\w*])", r"<i>\1</i>", part))
    return "".join(out)


def html(markdown: str) -> str:
    out: list[str] = []
    lists: list[tuple[int, str]] = []  # the open ones: how far in, and "ul" or "ol"
    said: list[str] = []               # lines of a paragraph
    table: list[str] = []

    def close(to: int = -1) -> None:
        """Ends the paragraph, the table, and the lists that are further in than `to`."""
        if said:
            out.append(f"<p>{'<br>'.join(map(_inline, said))}</p>")
            said.clear()
        if table:
            rows = [[c.strip() for c in _ROW.match(r)[1].split("|")] for r in table]
            head = len(rows) > 1 and all(re.fullmatch(r":?-+:?", c) for c in rows[1])
            body = "".join("<tr>" + "".join(f"<{t}>{_inline(c)}</{t}>" for c in row) + "</tr>" for n, row in enumerate(rows) if not (head and n == 1) for t in ["th" if head and n == 0 else "td"])
            out.append(f'<table border="1">{body}</table>')
            table.clear()
        while lists and lists[-1][0] > to:
            out.append(f"</li></{lists.pop()[1]}>")
    lines = iter(markdown.replace("\r", "").split("\n"))
    for line in lines:
        if line.lstrip().startswith("```"):
            close()
            code = []
            for inside in lines:
                if inside.lstrip().startswith("```"):
                    break
                code.append(inside)
            out.append(f"<pre>{escape(chr(10).join(code))}</pre>")
        elif _ROW.match(line):
            if not table:
                close()
            table.append(line)
        elif m := _ITEM.match(line):
            deep, kind = len(m[1].expandtabs(4)), "ol" if m[2][0].isdigit() else "ul"
            close(deep)
            if lists and lists[-1][0] == deep:
                out.append("</li>")
            else:
                lists.append((deep, kind))
                out.append(f"<{kind}>")
            out.append("<li>" + ({" ": "\u2610 "}.get(m[3], "\u2611 ") if m[3] else "") + _inline(m[4]))
        elif not line.strip():
            close(lists[-1][0] if lists else -1)  # an empty line between two items doesn't end the list
        elif m := re.match(r"(#{1,6})\s+(.*)", line):
            close()
            out.append(f"<h{len(m[1])}>{_inline(m[2])}</h{len(m[1])}>")
        elif m := re.fullmatch(r"\s*\*\*([^*]+)\*\*:?\s*", line):  # the title of a list, as in "Decided"
            close()
            out.append(f"<h3>{_inline(m[1])}</h3>")
        elif re.fullmatch(r"\s*(-{3,}|\*{3,})\s*", line):
            close()
        elif lists and line[:1].isspace():  # goes on with the item above
            out.append("<br>" + _inline(line.strip()))
        else:
            if not said:
                close()
            said.append(line.strip().removeprefix("> "))
    close()
    return "".join(out)


_BLOCKS = {"p", "div", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "br", "tr", "table", "section", "article"}


class _Reader(HTMLParser):
    """What a program copies, as Markdown. Only what makes a difference to somebody who reads it: links, lists, headings, code, and what is bold or in italics."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.said: list[str] = []            # only the words
        self.open: list[tuple[str, str, int]] = []  # tag, what ends it, and where in `out` it began
        self.lists: list[list] = []          # "ul" or "ol", and how many items so far
        self.skip = self.pre = self.cells = 0
        self.found = False                   # is there anything that plain text would lose?
        self.lost = ""                       # what Markdown can't carry over

    def _line(self, blank: bool = False) -> None:
        """What follows is on a line of its own."""
        if self.out and not "".join(self.out[-2:]).endswith("\n"):
            self.out.append("\n")
        if blank and self.out and not "".join(self.out[-3:]).endswith("\n\n"):
            self.out.append("\n")

    def handle_starttag(self, tag: str, attrs: list) -> None:
        got = {k: v or "" for k, v in attrs}
        style, ends = got.get("style", "").replace(" ", "").lower(), ""
        if tag in ("style", "script", "head", "title", "template"):
            self.skip += 1
            return
        if tag == "br":
            return self.out.append("\n")
        if tag == "img":
            alt = got.get("alt", "")
            if 0 < len(alt) <= 4 or re.fullmatch(r":[\w+-]+:", alt):  # an emoji
                self.handle_data(alt)
            elif got.get("width") != "1":
                self.lost = "a picture"
            return
        if tag in ("td", "th"):
            self.cells += 1
            self.lost = "a table" if self.cells > 1 else self.lost
        if tag in ("video", "audio", "iframe", "object", "svg", "math", "input"):
            self.lost = "something that isn't text"
        if self.pre:
            return
        if tag == "pre":
            self._line(True)
            self.pre, ends = 1, "\n```"
            self.out.append("```\n")
            self.found = True
        elif re.fullmatch("h[1-6]", tag):
            self._line(True)
            self.out.append("#" * int(tag[1]) + " ")
            self.found = True
        elif tag in ("ul", "ol"):
            self._line(not self.lists)
            self.lists.append([tag, 0])
            self.found = True
        elif tag == "li":
            self._line()
            kind = self.lists[-1] if self.lists else ["ul", 0]
            kind[1] += 1
            self.out.append("   " * max(0, len(self.lists) - 1) + ("- " if kind[0] == "ul" else f"{kind[1]}. "))
        elif tag in _BLOCKS:
            inside = any(t == "li" for t, _, _ in self.open)
            if not (inside and re.search(r"(?:-|\d\.) $", self.out[-1] if self.out else "")):  # the first paragraph of an item belongs behind its mark
                self._line(tag in ("p", "blockquote") and not inside and bool(self.out))
        elif tag == "a" and re.match(r"https?://|mailto:", got.get("href", "")):
            ends = got["href"]
        elif tag == "code":
            ends = "`"
        heading = any(re.fullmatch("h[1-6]", t) for t, _, _ in self.open)
        weight = re.search(r"font-weight:(\w+)", style)
        bold = weight[1] in ("bold", "bolder", "600", "700", "800", "900") if weight else tag in ("b", "strong")
        if tag in ("b", "strong", "span", "font", "i", "em") and not heading and not ends:
            italic = "font-style:italic" in style or tag in ("i", "em") and "font-style:normal" not in style
            already = "".join(e for _, e, _ in self.open)
            ends = ("**" if bold and "**" not in already else "") + ("*" if italic and not re.search(r"(?<!\*)\*(?!\*)", already) else "")
        if tag not in ("meta", "hr", "col", "link", "wbr"):
            self.open.append((tag, ends, len(self.out)))

    def handle_endtag(self, tag: str) -> None:
        if tag in ("style", "script", "head", "title", "template"):
            self.skip = max(0, self.skip - 1)
            return
        at = next((i for i in range(len(self.open) - 1, -1, -1) if self.open[i][0] == tag), -1)
        if at < 0:
            return
        while len(self.open) > at:
            t, ends, since = self.open.pop()
            self._end(t, ends, since)

    def _end(self, tag: str, ends: str, since: int) -> None:
        if tag == "pre":
            self.pre = 0
            self.out.append(ends)
        elif ends:
            words = "".join(self.out[since:])
            inner = words.strip()
            if inner and "\n" not in inner:  # a mark can't go over the end of a line
                lead, tail = words[:len(words) - len(words.lstrip())], words[len(words.rstrip()):]
                if tag == "a":
                    inner = inner if inner == ends or f"mailto:{inner}" == ends else f"[{inner}]({ends})"
                else:
                    inner = ends + inner + ends[::-1]
                self.found = True
                self.out[since:] = [lead + inner + tail]
        if tag in ("ul", "ol") and self.lists:
            self.lists.pop()
            self._line()
            if not self.lists:
                self.out.append("\n")
        elif tag in _BLOCKS and tag != "br":
            self._line()

    def handle_data(self, words: str) -> None:
        if self.skip:
            return
        self.said.append(words)
        if not self.pre:
            words = re.sub(r"[ \t\r\n]+", " ", words)
            if words == " " and (not self.out or self.out[-1].endswith(("\n", " "))) or not words:
                return
            if not self.out or self.out[-1].endswith("\n"):
                words = words.lstrip(" ")
        self.out.append(words)


def _only_letters(words: str) -> str:
    return re.sub(r"[\W_]+", "", words)


def markdown(html: str, plain: str) -> tuple[str, str]:
    """What was copied, as (Markdown, what that would lose). The first is empty if plain text says it just as well, or if the two don't say the same. plain: what the program gave as text."""
    reader = _Reader()
    try:
        reader.feed(html)
        reader.close()
        while reader.open:  # what nobody has closed
            reader._end(*reader.open.pop())
    except (ValueError, AssertionError, IndexError):
        return "", ""
    text = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", "".join(reader.out).replace("\u00a0", " "))).strip()
    same = _only_letters("".join(reader.said)) == _only_letters(plain)
    return text if reader.found and same else "", reader.lost


def font(html: str) -> str:
    """The font of a document, as CSS. Word and Writer would put what comes without one into a font of their own."""
    out = []
    for name in ("font-family", "font-size"):
        found = re.search(r"p\.MsoNormal[^{]*\{[^}]*?" + name + r"\s*:\s*([^;}]+)", html) or re.search(r"<body.*?style=[\"'][^>]*?" + name + r"\s*:\s*([^;>]+?)\s*(?:;|[\"']\s*[>/ ])", html, re.S | re.I)
        if found and (value := re.sub(r"[^\w\s,.%-]", "", found[1]).strip()):
            out.append(f"{name}:{value}")
    if not any("family" in o for o in out) and (face := re.search(r"<font[^>]*face=\"([^\"]+)\"", html)):
        out.append("font-family:" + re.sub(r"[^\w\s,-]", "", face[1].split(",")[0]))
    return ";".join(out)


def styled(markdown_: str, css: str = "") -> str:
    """For the place of what was marked: a single line stays inside of the paragraph that it's in."""
    out = html(markdown_)
    if out.startswith("<p>") and out.count("<p>") == 1 and out.endswith("</p>"):
        out = out[3:-4]
    return f'<span style="{css}">{out}</span>' if css and not out.startswith("<") else out.replace("<p>", f'<p style="{css}">').replace("<li>", f'<li style="{css}">') if css else out
