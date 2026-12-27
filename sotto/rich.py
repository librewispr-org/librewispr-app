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


# --- formatted snippets ---------------------------------------------------------------------------------------
# Whoever types or pastes a snippet may never have heard of Markdown, and had snippets before it meant anything here. So only what can't be anything else counts: *.py, 2 * 3 and a lonely "- Sam" stay what they are.
_SHAPE = re.compile(r"""(?P<code>^[ \t]*```.*?^[ \t]*```[ \t]*$|`[^`\n]+`)|(?<!!)\[(?P<link>[^\]\n]{1,500})\]\((?P<to>(?:https?://|mailto:)[^\s)"]+)\)
    |(?<![\w*])(?P<stars>\*\*\*|\*\*|\*(?![.,/;:)\]}|&=<>-]))(?=[^\s*])(?P<words>[^\n]{1,1000}?)(?<=\S)(?P=stars)(?!\*)(?:(?![\w/])|(?<=\w\*\*))""", re.M | re.S | re.X)
_LISTED = re.compile(r"^[ \t]*(?:[-*+]|\d{1,3}[.)])[ \t]+\S.*\n(?:[ \t]*\n|[ \t]+\S.*\n)*[ \t]*(?:[-*+]|\d{1,3}[.)])[ \t]+\S", re.M)
_STARTS_LIST = re.compile(r"[ \t]*(?:[-*+]|\d{1,3}[.)])[ \t]+\S")
_AS_IS = {ord(c): 0xF0000 + ord(c) for c in "*`[]#-+.)|>!"}  # signs that mean nothing here, on their way through html()
_AS_THEY_WERE = {to: escape(chr(of)) for of, to in _AS_IS.items()} | {0xF0009: '<span style="white-space:pre;mso-tab-count:1">\t</span>', 0xF00A0: "&nbsp;", 0xF0101: "<i>", 0xF0201: "</i>", 0xF0102: "<b>", 0xF0202: "</b>", 0xF0103: "<b><i>", 0xF0203: "</i></b>"}


def page(html: str) -> str:
    """A piece of HTML as it goes on the clipboard. Without the charset, macOS makes Ã© of é. On Windows, Chrome and everything built like it take no HTML at all that has no <html> in it, and
    go by the two marks, which is how Microsoft describes it (ui/base/clipboard/clipboard_win.cc in Chromium, "HTML Clipboard Format" at Microsoft)."""
    return f'<html><head><meta charset="utf-8"></head><body><!--StartFragment-->{html}<!--EndFragment--></body></html>'


def shapes(text: str):
    return _SHAPE.finditer(text)


def shaped(text: str) -> bool:
    """Is there anything in it that a mail would show in another way: bold or slanted words, a link, a list?"""
    return any(not m["code"] for m in _SHAPE.finditer(text)) or _has_list(text)


def _has_list(text: str) -> bool:
    return bool(_LISTED.search(_SHAPE.sub(lambda m: "" if m["code"] else m[0], text)))


def bare(text: str, addresses: bool = True) -> str:
    """The same for programs that only know letters: without the two stars of bold words, and with the address behind the words of a link. Single stars stay: they are bold in WhatsApp and Slack,
    and files in a command. Without `addresses`, it's what is seen in the others."""
    def put(m: re.Match) -> str:
        if m["code"]:
            return m[0]
        if m["link"]:
            words, to = bare(m["link"]), m["to"].removeprefix("mailto:")
            return words if not addresses or words.strip().rstrip("/") in (to.rstrip("/"), re.sub(r"^https?://(?:www\.)?", "", to).rstrip("/")) else f"{words} ({to})"
        words = bare(m["words"], addresses)
        return f"*{words}*" if m["stars"] == "*" and addresses else words
    return _SHAPE.sub(put, text)


def _certain(text: str) -> str:
    """A snippet for html(), in which only those signs are left that shape it."""
    out, at, signs = [], 0, {k: _AS_IS[k] for k in map(ord, "*[`")}
    for m in _SHAPE.finditer(text):
        n = len(m["stars"] or "")
        out += [text[at:m.start()].translate(signs), f"{chr(0xF0100 + n)}{_certain(m['words'])}{chr(0xF0200 + n)}" if n else f"[{_certain(m['link'])}]({m['to']})" if m["link"] else m[0]]
        at = m.end()
    lines = "".join([*out, text[at:].translate(signs)])
    if not _has_list(text):  # a lonely "- Sam", and "1. January"
        lines = re.sub(r"^([ \t]*)([-+\U000f002a]|\d{1,3}[.)])(?=[ \t]+\S)", lambda m: m[1] + m[2].translate(_AS_IS), lines, flags=re.M)
    lines = re.sub(r"^#", "\U000f0023", lines, flags=re.M)
    return re.sub(r"^>", "\U000f003e", re.sub(r"^([ \t]*)\U000f002a(?=[ \t]+\S)", r"\1*", lines, flags=re.M), flags=re.M)  # "* one" is an item of a list


def _spaced(page: str, lists: bool) -> str:
    """Tabs and several spaces, which HTML would make one of. lists: at the beginning of a line they say how far in an item is."""
    def keep(m: re.Match) -> str:
        return m[0].translate({9: 0xF0009, 32: 0xF00A0})
    page = re.sub(r"(?<=\S)(?: *\t[ \t]*| +(?= \S))", keep, page)
    return re.sub(r"\A[ \t]+(?=\S)" if lists else r"(?m)^[ \t]+(?=\S)", keep, page)


def dressed(words: str, snippets: list[str]) -> tuple[str, str, str] | None:
    """A text in which some of these snippets stand, as (what programs get that only know letters, the same as HTML, what is seen where that is shown). None if none of them is formatted.
    Whatever else was said stays letter by letter as it is, also if there are stars in it."""
    there = sorted({s for s in snippets if s.strip()[1:-1] in words and shaped(s)}, key=len, reverse=True)
    if not there:
        return None
    # Its first letter may have become a small one, and its full stop may have gone, if it stands in the middle of a sentence.
    one = re.compile("|".join(f"(?i:{re.escape(s[0])}){re.escape(s[1:].rstrip('.'))}" + r"\.?" * s.endswith(".") for s in map(str.strip, there)))
    pieces, at = [], 0  # what was said and a snippet, in turn
    for m in one.finditer(words):
        pieces += [words[at:m.start()], m[0]]
        at = m.end()
    if not pieces:
        return None
    pieces.append(words[at:])
    for i in range(1, len(pieces), 2):  # a list needs lines of its own
        if _STARTS_LIST.match(pieces[i]) and (before := "".join(pieces[:i])) and before[-1] != "\n":
            pieces[i - 1] = pieces[i - 1].rstrip(" ") + "\n"
        if _STARTS_LIST.match(pieces[i].rpartition("\n")[2]) and (after := pieces[i + 1]) and after[0] != "\n":
            pieces[i + 1] = "\n" + after.lstrip(" ") if re.search(r"\w", after) else ""
    signs = "".join(_certain(x) if i % 2 else x.translate(_AS_IS) for i, x in enumerate(pieces))
    plain, seen = ("".join(bare(x, addresses) if i % 2 else x for i, x in enumerate(pieces)) for addresses in (True, False))
    return plain, page(letter(_spaced(signs, any(map(_has_list, pieces[1::2]))))), seen


def glimpse(text: str) -> str:
    """The beginning of a formatted snippet, for a list in the window, which knows only a few tags."""
    page = re.sub(r"\[([^\]\n]+)\]\(([^)\s]+)\)", lambda m: f'\U000f0104{m[2]}\U000f0105{m[1]}\U000f0204', _certain(text))
    tags = {**_AS_THEY_WERE, 0xF0104: '<a href="', 0xF0105: '">', 0xF0204: "</a>"}
    return escape(re.sub(r"^([ \t]*)[-*+](?=[ \t]+\S)", "\\1\u2022", page, flags=re.M) if _has_list(text) else page).translate(tags).replace("\n", "<br>")


def from_html(page: str, words: str = "") -> str:
    """What was copied in another program, or comes out of a file, for a snippet or a text: with bold words, links and lists, if it has any. words: the same as plain text."""
    page = re.sub(r'(?i)(\bhref=")([^"]*)', lambda m: m[1] + m[2].replace("(", "%28").replace(")", "%29"), page)  # these would end the link
    if not words.strip():
        reader = _Reader()
        reader.feed(page)
        words = "".join(reader.said)
        loose = re.sub(r"[ \t]+\n", "\n", "".join(reader.out)).strip()
    else:
        loose = words
    found, _ = markdown(page, words)
    if not found:
        return loose
    if words is loose and not re.search(r"\n\s*\n", words.strip()):  # Word and Outlook make a paragraph of every line
        found = re.sub(r"\n{2,}", "\n", found)
    return re.sub(r"(?m)^#{1,6} (.+)$", lambda m: m[0] if "**" in m[1] else f"**{m[1]}**", found)


def letter(markdown: str) -> str:
    """As somebody would write it into a mail: line by line, and a single one goes on in the line that is there."""
    out = html(markdown, letter=True)
    if out.startswith("<div>") and out.count("<div>") == 1 and out.endswith("</div>"):
        out = out[5:-6]
    return out.translate(_AS_THEY_WERE)


def html(markdown: str, letter: bool = False, titles: bool = True) -> str:
    """letter: every line counts, the empty ones too. titles: a line that is only bold is the title of a list, as in written notes. In a mail it's more likely a name."""
    out: list[str] = []
    lists: list[tuple[int, str]] = []  # the open ones: how far in, and "ul" or "ol"
    said: list[str] = []               # lines of a paragraph
    table: list[str] = []
    empty = 0                          # lines after a list that may still go on

    def close(to: int = -1) -> None:
        """Ends the paragraph, the table, and the lists that are further in than `to`."""
        if said and letter:
            out.extend(f"<div>{_inline(x)}</div>" for x in said)
            said.clear()
        elif said:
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
        if empty and line.strip():
            if not _ITEM.match(line) and not line[:1].isspace():
                close()
                out.extend(["<div><br></div>"] * empty)
            empty = 0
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
                first = f' start="{int(m[2][:-1])}"' if kind == "ol" and int(m[2][:-1]) != 1 else ""
                out.append(f"<{kind}{first}" + ' style="margin-top:0;margin-bottom:0"' * letter + ">")
            out.append("<li>" + ({" ": "\u2610 "}.get(m[3], "\u2611 ") if m[3] else "") + _inline(m[4]))
        elif not line.strip():
            close(lists[-1][0] if lists else -1)  # an empty line between two items doesn't end the list
            if letter and lists:
                empty += 1
            elif letter:
                out.append("<div><br></div>")
        elif m := re.match(r"(#{1,6})\s+(.*)", line):
            close()
            out.append(f"<h{len(m[1])}>{_inline(m[2])}</h{len(m[1])}>")
        elif titles and (m := re.fullmatch(r"\s*\*\*([^*]+)\*\*:?\s*", line)):  # the title of a list, as in "Decided"
            close()
            out.append(f"<h3>{_inline(m[1])}</h3>")
        elif re.fullmatch(r"\s*(-{3,}|\*{3,})\s*", line):
            close()
            out.extend(["<hr>"] * letter)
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
    out = html(markdown_, titles=False)
    if out.startswith("<p>") and out.count("<p>") == 1 and out.endswith("</p>"):
        out = out[3:-4]
    return f'<span style="{css}">{out}</span>' if css and not out.startswith("<") else out.replace("<p>", f'<p style="{css}">').replace("<li>", f'<li style="{css}">') if css else out
