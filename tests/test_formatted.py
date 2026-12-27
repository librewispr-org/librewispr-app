"""Snippets with bold words, links and lists: what is one, what each kind of program gets, and writing them."""
import json

import pytest
from PySide6.QtCore import QMetaObject, QMimeData, QObject, QPointF, Qt
from PySide6.QtGui import QFont, QImage
from PySide6.QtTest import QTest
from test_paste import desk  # noqa: F401
from test_paste_turns import ready

from sotto import bring, rich, text

SIGNATURE = "Best,\n**Zoë Müller**\n[acme.com](https://acme.com/zoe) · *Berlin*\nPhone:\t555 0123"
PACKING = "- Passport\n- **Charger**\n- Keys"


@pytest.mark.parametrize("words", [
    "https://cal.example.com/zoe", "Best,\nZoë", "*.py and *.js", "rm *.py,*.js", "**/*.py,**/*.js", "f(*args, **kwargs)", "f(**a,**b)", "2 * 3 * 4", "2**3**4", "/* x */", "SELECT *, count(*) FROM t",
    "int *p=*q;", "- Sam", "-- \nSam", "# install\napt install", "Reply to <name>", "__init__", "Use `**x**`", "```\n**x**\n- a\n- b\n```", "![x](https://example.com/i.png)", "a [b] (c)", "1. Januar", "** nothing **", "***"])
def test_what_only_looks_like_a_sign_stays_letter_by_letter(words):
    """Whoever had a snippet before there was any formatting gets what they always got."""
    assert not rich.shaped(words) and rich.bare(words) == words and rich.dressed(f"Here: {words}", [words]) is None


@pytest.mark.parametrize(("words", "letters", "page"), [
    ("**b**", "b", "<b>b</b>"), ("a *slanted* word", "a slanted word", "a <i>slanted</i> word"), ("***both***", "both", "<b><i>both</i></b>"), ("**a** and **b**", "a and b", "<b>a</b> and <b>b</b>"),
    ("**\U0001f680 Go**", "\U0001f680 Go", "<b>\U0001f680 Go</b>"), ("**Sam *the man***", "Sam the man", "<b>Sam <i>the man</i></b>"), ("**Ter**min", "Termin", "<b>Ter</b>min"), ("**日本**語", "日本語", "<b>日本</b>語"),
    ("**x** in *.py,*.js <br>", "x in *.py,*.js <br>", "<b>x</b> in *.py,*.js &lt;br&gt;"), ("[write](mailto:zoe@acme.com)", "write (zoe@acme.com)", '<a href="mailto:zoe@acme.com">write</a>'),
    ("[acme.com](https://www.acme.com/)", "acme.com", '<a href="https://www.acme.com/">acme.com</a>'), ("[**now**](https://x.y/z)", "now (https://x.y/z)", '<a href="https://x.y/z"><b>now</b></a>'),
    ("3. three\n4. four", "3. three\n4. four", '<ol start="3" style="margin-top:0;margin-bottom:0"><li>three</li><li>four</li></ol>'),
    ("**A**\n\nB", "A\n\nB", "<div><b>A</b></div><div><br></div><div>B</div>")])
def test_letters_and_html(words, letters, page):
    assert rich.shaped(words)
    plain, html, _ = rich.dressed(words, [words])
    assert plain == letters and html == rich.page(page)


def test_browsers_on_windows_take_it():
    """Qt puts a header in front of it there. This is how Chromium reads that: clipboard_util::CFHtmlExtractMetadata and ClipboardWin::ReadHTML. Without <html> it took nothing, and the mail got the bare words."""
    _, html, _ = rich.dressed("Best, **Zoë**", ["Best, **Zoë**"])
    header, data = b"Version:1.0\r\nStartHTML:0000000107\r\nEndHTML:0000000000\r\nStartFragment:0000000000\r\nEndFragment:0000000000\r\n\r\n", html.encode()
    cf = header + (b"" if b"<!--StartFragment-->" in data else b"<!--StartFragment-->") + data
    begins, tag = cf.lower().find(b"<html"), cf.find(b"<!--StartFragment", cf.lower().find(b"<html"))
    assert begins > 0 and tag > begins, "nothing is taken otherwise"
    start, end = cf.index(b">", tag) + 1, cf.rindex(b"<!--EndFragment")
    assert cf[start:end].decode() == "Best, <b>Zoë</b>" and rich.page(rich.html("a")).count("<html") == 1


def test_only_the_snippet_is_formatted_and_not_what_was_said_around_it():
    said = f"Take **both** and *.py, [x](https://y.z) and <b>. {SIGNATURE}"
    plain, html, seen = rich.dressed(said, [SIGNATURE, "something **else**"])
    assert plain == "Take **both** and *.py, [x](https://y.z) and <b>. Best,\nZoë Müller\nacme.com (https://acme.com/zoe) · Berlin\nPhone:\t555 0123"
    assert "<div>Take **both** and *.py, [x](https://y.z) and &lt;b&gt;. Best,</div><div><b>Zoë Müller</b></div>" in html
    assert '<a href="https://acme.com/zoe">acme.com</a> · <i>Berlin</i>' in html and "\t</span>555 0123" in html, "HTML makes one space of a tab"
    assert seen.splitlines()[2] == "acme.com · Berlin", "with a link, nobody sees its address"


def test_a_list_gets_lines_of_its_own_and_a_changed_first_letter_does_no_harm():
    plain, html, _ = rich.dressed(f"This is {PACKING}. See you!".replace(". See", " See"), [PACKING])
    assert plain == "This is\n- Passport\n- Charger\n- Keys\nSee you!"
    assert "<li>Passport</li><li><b>Charger</b></li><li>Keys</li></ul><div>See you!</div><!--EndFragment-->" in html
    assert rich.dressed(f"This is {PACKING}.", [PACKING])[0] == "This is\n- Passport\n- Charger\n- Keys", "and no line with only a full stop"
    assert rich.dressed("so call **me** now", ["Call **me** now."])[0] == "so call me now", "in the middle of a sentence it loses its capital and its full stop"


# --- what each kind of program gets -----------------------------------------------------------------------------

def paste(desk, words, snippet, **front):  # noqa: F811
    desk.store.add_snippet("mine", snippet)
    desk.desk.front = {**desk.desk.front, **front}
    got = []

    def fetch(target):
        there = desk.board.mimeData()
        got.append((there.text(), there.html() if there.hasHtml() else ""))
        desk.desk.pasted.append(there.text())
    desk.desk.paste = fetch
    ready(desk, text.expand_snippets(words, desk.store.snippets()))
    assert desk.wait(lambda: got, 3)
    return got[0]


@pytest.mark.parametrize("front", [{"class": "thunderbird"}, {"class": "firefox", "title": "Compose: Lunch - Gmail"}, {"class": "Slack"}, {"class": "libreoffice-writer"}, {"class": ""}])
def test_mail_and_documents_get_both(desk, front):  # noqa: F811
    words, page = paste(desk, "mine", SIGNATURE, **front)
    assert words == rich.bare(SIGNATURE) and "<b>Zoë Müller</b>" in page and 'charset="utf-8"' in page


@pytest.mark.parametrize("front", [{"class": "ghostty", "terminal": True}, {"class": "code"}, {"class": "firefox", "title": "New issue · GitHub"}, {"class": "discord"}, {"class": "chromium", "title": "r/python - Reddit"}, {"class": "librewispr"}])
def test_programs_that_know_the_signs_get_them(desk, front):  # noqa: F811
    assert paste(desk, "mine", SIGNATURE.replace("\n", " "), **front) == (SIGNATURE.replace("\n", " "), "")


def test_a_snippet_without_formatting_goes_as_before(desk):  # noqa: F811
    assert paste(desk, "Use mine now.", "*.py and *.js", **{"class": "thunderbird"}) == ("Use *.py and *.js now.", "")


def test_the_next_words_follow_with_a_space_and_the_last_ones_can_be_pasted_again(desk):  # noqa: F811
    paste(desk, "mine", SIGNATURE, **{"class": "thunderbird"})
    assert desk.engine._caret.text.endswith("acme.com · Berlin\nPhone:\t555 0123"), "what is seen there, without the address"
    assert desk.wait(lambda: not desk.engine.working, 3)
    seen = []
    desk.desk.paste = lambda target: seen.append((desk.board.text(), desk.board.mimeData().html()))
    ready(desk, "Thanks.")
    assert desk.wait(lambda: seen, 3) and seen[0] == (" thanks.", ""), "the signature had no full stop"
    assert desk.wait(lambda: not desk.engine.working, 3)
    desk.engine._last_text = SIGNATURE
    desk.engine.pasteLast()
    assert desk.wait(lambda: len(seen) > 1, 3) and seen[1][0] == rich.bare(SIGNATURE) and "<b>Zoë" in seen[1][1]


def test_without_a_text_box_it_waits_on_the_clipboard_formatted(desk):  # noqa: F811
    desk.store.add_snippet("mine", SIGNATURE)
    desk.desk.focused = lambda: None
    ready(desk, SIGNATURE)
    assert desk.wait(lambda: desk.engine.notice, 3) and desk.engine.detail == rich.bare(SIGNATURE), "the message has no signs in it"
    assert desk.board.text() == rich.bare(SIGNATURE) and "<b>Zoë Müller</b>" in desk.board.mimeData().html()


def test_terminals_on_wayland_still_get_the_signs(desk):  # noqa: F811
    """Nobody knows there what is in front. Terminals take what is highlighted, and everything else the clipboard."""
    desk.desk.prepare = lambda: None
    words, page = paste(desk, "mine", SIGNATURE, **{"class": ""})
    assert words == rich.bare(SIGNATURE) and page and desk.board.text(desk.board.Mode.Selection) == SIGNATURE


def test_copying_from_the_history_keeps_it(window):
    w = window()
    w.store.add_snippet("mine", SIGNATURE)
    w.hub.copy(f"See you. {SIGNATURE}")
    there = w.qt.clipboard().mimeData()
    assert there.text() == f"See you. {rich.bare(SIGNATURE)}" and "<b>Zoë Müller</b>" in there.html()
    w.hub.copy("**bold** without a snippet")
    assert w.qt.clipboard().text() == "**bold** without a snippet" and not w.qt.clipboard().mimeData().hasHtml()


# --- from somewhere else ----------------------------------------------------------------------------------------

GMAIL = '<div dir="ltr"><div>Best,</div><div><b>Sam Rivers</b></div><div><a href="https://en.wikipedia.org/wiki/Foo_(bar)" target="_blank">acme.com</a> · <i>Berlin</i></div><ul><li>one</li><li>two</li></ul></div>'
WORD = """<html xmlns:o="urn:schemas-microsoft-com:office:office"><head><style><!-- p.MsoNormal {margin:0cm; font-family:"Calibri"} --></style></head><body lang=EN><!--StartFragment--><p class=MsoNormal><span lang=EN>Best,
<o:p></o:p></span></p><p class=MsoNormal><b><span lang=EN>Sam Rivers<o:p></o:p></span></b></p><p class=MsoNormal><a href="https://acme.com/"><span lang=EN>acme.com</span></a><o:p></o:p></p><!--EndFragment--></body></html>"""


def test_what_is_copied_elsewhere_keeps_its_formatting():
    assert rich.from_html(GMAIL, "Best,\nSam Rivers\nacme.com · Berlin\n\n   - one\n   - two") == "Best,\n**Sam Rivers**\n[acme.com](https://en.wikipedia.org/wiki/Foo_%28bar%29) · *Berlin*\n\n- one\n- two"
    assert rich.from_html(WORD, "Best,\r\nSam Rivers\r\nacme.com\r\n".replace("\r", "")) == "Best,\n**Sam Rivers**\n[acme.com](https://acme.com/)", "Word makes a paragraph of each line, which is no empty line"
    assert rich.from_html("<h2>Agenda</h2><p>All of us</p>", "Agenda\n\nAll of us") == "**Agenda**\n\nAll of us"
    assert rich.from_html("<p>only text</p>", "only\ttext") == "only\ttext" and rich.from_html("<p>a</p><p>b</p>") == "a\n\nb"


def test_snippets_of_other_programs_stay_formatted():
    blaze = {"version": 7, "folders": [{"name": "Mail", "snippets": [{"name": "signature", "shortcut": "/sig", "type": "html", "text": "Best,\nSam", "html": "<div>Best,</div><div><b>Sam</b></div>"},
                                                                    {"name": "address", "shortcut": "/a", "type": "text", "text": "12 Elm Street\nSpringfield"}]}]}
    assert bring.read(json.dumps(blaze)).snippets == [("signature", "Best,\n**Sam**"), ("address", "12 Elm Street\nSpringfield")]
    bees = {"combos": [{"name": "", "keyword": "sig", "snippet": "<p>Best,<br/><b>Sam</b></p>", "useHtml": True}, {"name": "tag", "keyword": "t", "snippet": "<div></div>", "useHtml": False}], "fileFormatVersion": 10}
    assert bring.read(json.dumps(bees)).snippets == [("sig", "Best,\n**Sam**"), ("tag", "<div></div>")], "HTML that somebody types as such stays HTML"
    assert bring.read('{"a": "b", "c": [1, null]}').snippets == [] and bring.read('["Kubernetes", {"name": "x"}, {"name": "sig", "text": "<Name>"}]') == ([("Kubernetes", "")], [("sig", "<Name>")])
    ours = [{"trigger": "signature", "text": SIGNATURE}, {"trigger": "packing", "text": PACKING}]
    assert dict(bring.read(bring.write([], ours)).snippets) == {s["trigger"]: s["text"] for s in ours}


# --- writing one ------------------------------------------------------------------------------------------------

@pytest.fixture
def form(window):
    w = window()
    w.page("snippets")
    w.box = next(c for c in w.items() if c.property("least") is not None)
    w.area = next(c for c in w.items(w.box) if c.property("placeholderText") and c.property("lineCount") is not None)
    w.area.forceActiveFocus()
    return w


def press(w, name):
    button = next(c for c in w.items(w.box) if c.property("text") == name and c.property("glyph"))
    button.click()
    w.wait()


def write(w, words, a=None, b=None):
    w.area.setProperty("text", words)
    w.area.select(*((a, b) if b is not None else (len(words) if a is None else a,) * 2))
    if b is None:
        w.area.setProperty("cursorPosition", len(words) if a is None else a)


def test_the_buttons(form):
    w = form
    write(w, "Best, Sam Rivers now", 5, 17)
    press(w, "Bold")
    assert w.area.property("text") == "Best, **Sam Rivers** now", "without the spaces around it"
    press(w, "Bold")
    assert w.area.property("text") == "Best, Sam Rivers now"
    write(w, "- one\n\ntwo", 0, 10)
    press(w, "Bold")
    assert w.area.property("text") == "- **one**\n\n**two**", "a sign can't go over the end of a line"
    write(w, "one\ntwo\n\nthree", 0, 14)
    press(w, "List")
    assert w.area.property("text") == "- one\n- two\n\n- three"
    press(w, "List")
    assert w.area.property("text") == "one\ntwo\n\nthree"
    w.qt.clipboard().setText("https://acme.com/a_(b)")
    write(w, "see acme now", 5)
    press(w, "Link")
    assert w.area.property("text") == "see [acme](https://acme.com/a_%28b%29) now" and w.area.property("selectedText") == "https://acme.com/a_%28b%29"
    write(w, "a", 1)
    press(w, "Insert a tab")
    assert w.area.property("text") == "a\t" and w.complaints == []


def test_enter_goes_on_with_a_list(form):
    w = form
    write(w, "- one")
    w.press(Qt.Key.Key_Return)
    w.type("two")
    w.press(Qt.Key.Key_Return)
    w.press(Qt.Key.Key_Return)
    w.type("x")
    assert w.area.property("text") == "- one\n- two\nx"
    write(w, "9. nine")
    w.press(Qt.Key.Key_Return)
    assert w.area.property("text") == "9. nine\n10. "


def test_what_is_pasted_keeps_its_formatting(form):
    w = form
    there = QMimeData()
    there.setHtml(GMAIL)
    there.setText("Best,\nSam Rivers\nacme.com · Berlin\n\n   - one\n   - two")
    w.qt.clipboard().setMimeData(there)
    write(w, "Hi. ")
    w.press(Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert w.area.property("text").startswith("Hi. Best,\n**Sam Rivers**\n[acme.com](") and w.area.property("text").endswith("- one\n- two")
    w.qt.clipboard().setText("https://acme.com")
    write(w, "see us", 4, 6)
    QTest.mouseClick(w.win, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, w.area.mapToScene(QPointF(20, 20)).toPoint())
    w.wait()
    paste = [o for top in w.qt.topLevelWindows() for o in top.findChildren(QObject) if o.property("text") == "Paste" and "Action" in o.metaObject().className()]
    QMetaObject.invokeMethod(paste[0], "trigger")
    assert w.area.property("text") == "see [us](https://acme.com)" and w.complaints == []


@pytest.mark.parametrize("html", ["", '<meta charset="utf-8"><img src="https://example.com/cat.png" alt="A cat"/>'])
def test_a_picture_on_the_clipboard_doesnt_delete_what_is_marked(form, html):
    """A file or a screenshot, and one that was copied in a browser."""
    w, there, picture = form, QMimeData(), QImage(8, 8, QImage.Format.Format_RGB32)
    picture.fill(0)
    there.setImageData(picture)
    if html:
        there.setHtml(html)
    w.qt.clipboard().setMimeData(there)
    write(w, "keep these words", 5, 10)
    w.press(Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert w.area.property("text") == "keep these words" and w.area.property("selectedText") == "these"
    w.qt.clipboard().setText("those")
    w.press(Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert w.area.property("text") == "keep those words" and w.complaints == []


def test_the_words_look_as_they_will_arrive_and_the_list_shows_them_so(form):
    w = form
    write(w, "\U0001f680 **Sam** [us](https://acme.com)\n```\n**not here**\n```")
    w.wait()
    lines = []
    held = w.area.property("textDocument")
    document = held.textDocument()
    block = document.begin()
    while block.isValid():
        lines.append([(r.start, r.length, r.format.fontWeight() == QFont.Weight.Bold, r.format.fontUnderline()) for r in block.layout().formats()])
        block = block.next()
    assert (5, 3, True, False) in lines[0] and (12, 2, False, True) in lines[0] and not any(lines[1:]), "an emoji counts as two for Qt"
    assert w.find("Save snippet") and next(c for c in w.items() if str(c.property("text")).startswith("Mail and documents"))
    w.hub.addSnippet("mine", "**Sam** <img src=x>")
    w.wait()
    assert w.find("<b>Sam</b> &lt;img src=x&gt;") and w.complaints == []


def test_tab_leaves_the_box(form):
    w = form
    write(w, "a")
    w.press(Qt.Key.Key_Tab)
    assert w.area.property("text") == "a" and w.win.activeFocusItem().property("text") == "Bold"
    w.press(Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
    assert w.win.activeFocusItem() is w.area
    w.press(Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier)
    assert w.area.property("text") == "a\t"
