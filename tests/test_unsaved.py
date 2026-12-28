"""What somebody has typed in the window and not saved yet. No update closes LibreWispr as long as there is any, and looking at another page doesn't throw it away."""
import re
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt
from test_updates import github, one  # noqa: F401

from sotto import app

UI = Path(app.UI)
# Every place where something can be typed. A new one makes a test fail until it's here: does what is in it count, and what does the update card call it (Page.qml, `unsaved`)?
BOXES = {
    "DictionaryPage.qml": 4,       # the word and how it's misheard, a list from elsewhere, and the search, which doesn't count
    "DraftView.qml": 1,            # saved while it's written
    "FixCard.qml": 1,              # a card of its own. The update asks for that too
    "HomePage.qml": 4,             # the row being corrected. The search, a line to copy and what is only read don't count
    "ModelsPage.qml": 3, "Sotto/ProviderForm.qml": 3, "Sotto/ModelField.qml": 1,
    "NumbersPage.qml": 1,
    "RecordingsPage.qml": 2,       # the title, and what is only read
    "ReportPage.qml": 3,           # the two boxes, and what they are made of
    "RewritesPage.qml": 3,         # the name and the order. The third is a sample to try it with
    "SayWords.qml": 1, "WelcomePage.qml": 1, "WordFields.qml": 2,
    "SnippetsPage.qml": 2, "SpeakerNames.qml": 1, "StylePage.qml": 1, "SyncSection.qml": 4,
    "Try.qml": 1,                  # to try dictation with
    "NotesView.qml": 1, "Sotto/Again.qml": 1, "Sotto/Answer.qml": 1, "Sotto/Heard.qml": 1, "Sotto/Said.qml": 1,  # only read
    "Sotto/Field.qml": 1, "Sotto/Write.qml": 1}  # what the others are made of


def test_no_box_is_forgotten():
    box = re.compile(r"\b(?:Field|TextArea|TextField|TextEdit|TextInput|Write|ModelField|Area|Said|WordFields) \{")
    there = {f.relative_to(UI).as_posix(): n for f in UI.rglob("*.qml") if (n := sum(len(box.findall(line.split("//")[0])) for line in f.read_text(encoding="utf-8").splitlines()))}
    assert there == BOXES


def field(w, said, n=0):
    """The box that is called this."""
    return [c for c in w.items() if c.property("selectionStart") is not None and not c.property("readOnly") and any(str(c.property(p) or "").startswith(said) for p in ("label", "placeholderText", "objectName"))][n]


def click(w, text):
    w.wait()
    next(c for c in w.items() if text in (c.property("text"), c.property("label")) and hasattr(c, "click")).click()
    w.wait()


def write(w, said, words="x", n=0):
    box = field(w, said, n)
    box.forceActiveFocus()
    box.setProperty("cursorPosition", box.property("length"))
    w.type(words)
    return box


def edit_row(w):
    w.store.add("ask kowalsky", "Ask Kowalsky", "Slack", 1, 1, True, keep=True)
    w.hub.dataChanged.emit()
    click(w, "Fix a word")
    w.type("x")


def words_said(w):
    w.page("dictionary")
    next(c for c in w.items() if c.property("label") == "Say your words once").followed.emit()
    w.wait()
    write(w, "Words, with")


def name_a_speaker(w):
    n = w.store.new_note("meeting")
    for k, who in enumerate(("s1", "s2")):
        w.store.add_part(n, k, k * 9, "", "Some words, long enough to count as the voice of somebody.", who=who)
    w.hub.dataChanged.emit()
    w.hub.openRecording.emit(n)
    w.wait()
    names = next(o for o in w.win.findChildren(QObject) if o.property("speakers") is not None and o.property("unsaved") is not None)
    names.change("s1", next(c for c in w.items() if c.property("text") == "All recordings"))
    w.wait()
    w.type("x")
    return lambda: w.press(Qt.Key.Key_Escape)


def title(w):
    n = w.store.new_note("talk")
    w.store.add_part(n, 0, 0, "Some words.", "Some words.")
    w.hub.dataChanged.emit()
    w.hub.openRecording.emit(n)
    w.wait()
    box = next(c for c in w.items() if c.property("selectionStart") is not None and not c.property("readOnly") and c.property("text") and c.isEnabled())
    box.forceActiveFocus()
    w.type("x")


def back(w):
    w.press(Qt.Key.Key_Escape)


FOLLOWS = {"cleanup": True, "llm_source": "server", "llm_url": "http://old:1/v1", "llm_model": "qwen3.5:4b"}  # only such a model does what is written on the Style page
FORMS = {
    "snippet": (lambda w: (w.page("snippets"), write(w, "When I say")), "your snippet", lambda w: (write(w, "Type this"), click(w, "Save snippet"))),
    "only its text": (lambda w: (w.page("snippets"), write(w, "Type this")), "your snippet", lambda w: field(w, "Type this").clear()),
    "a snippet that is there": (lambda w: (w.store.add_snippet("sig", "Best"), w.hub.dataChanged.emit(), w.page("snippets"), click(w, "Edit"), w.type("x")), "your snippet", lambda w: click(w, "Save changes")),
    "the same, given up": (lambda w: (w.store.add_snippet("sig", "Best"), w.hub.dataChanged.emit(), w.page("snippets"), click(w, "Edit"), w.type("x")), "your snippet", lambda w: click(w, "Cancel")),
    "word": (lambda w: (w.page("dictionary"), write(w, "Word or name")), "your word", lambda w: click(w, "Add word")),
    "how it's misheard": (lambda w: (w.page("dictionary"), write(w, "Misheard as")), "your word", lambda w: field(w, "Misheard as").clear()),
    "a word that is there": (lambda w: (w.hub.addWord("Qwen", ""), w.page("dictionary"), click(w, "Edit"), w.type("x")), "your word", back),
    "a list": (lambda w: (w.page("dictionary"), click(w, "Bring a list"), write(w, "Priya")), "your list", lambda w: click(w, "Add them")),
    "words to say": (words_said, "your words", lambda w: click(w, "Add them without saying them")),
    "rewrite": (lambda w: (w.page("rewrites"), click(w, "Add your own"), write(w, "Name")), "your rewrite", lambda w: click(w, "Cancel")),
    "what it does": (lambda w: (w.page("rewrites"), click(w, "Edit"), w.type("x")), "your rewrite", lambda w: click(w, "Save")),
    "wish": (lambda w: (w.hub.configure(FOLLOWS), w.page("style"), write(w, "For example")), "your wish", lambda w: w.press(Qt.Key.Key_Return)),
    "address": (lambda w: (w.hub.configure({"stt_source": "server", "stt_url": "http://old:1/v1"}), w.page("models"), write(w, "Address")), "what you typed under Models", lambda w: w.press(Qt.Key.Key_Return)),
    "key": (lambda w: (w.hub.configure({"stt_source": "server", "stt_url": "http://old:1/v1"}), w.page("models"), write(w, "API key")), "what you typed under Models", lambda w: w.press(Qt.Key.Key_Return)),
    "model": (lambda w: (w.hub.configure({"stt_source": "server", "stt_url": "http://old:1/v1"}), w.page("models"), write(w, "Model")), "what you typed under Models", lambda w: w.press(Qt.Key.Key_Return)),
    "voice server": (lambda w: (w.hub.configure({"stt_source": "server", "stt_url": "http://old:1/v1", "server_certs": {"old": "x"}}), w.page("models"), write(w, "Link of the")), "what you typed under Models", lambda w: field(w, "Link of the").clear()),
    "devices": (lambda w: (w.page("settings/devices"), click(w, "Join my other devices"), write(w, "Link or address")), "what you typed under Devices", lambda w: click(w, "Join my other devices")),
    "correction": (lambda w: edit_row(w), "your correction", lambda w: w.press(Qt.Key.Key_Return)),
    "title": (title, "the title", lambda w: w.press(Qt.Key.Key_Return)),
    "speaker": (name_a_speaker, "the name you typed", back),
    "report": (lambda w: (w.win.report(), w.wait(lambda: w.hub.report.text, 8), write(w, "For example")), "your report", lambda w: click(w, "Copy")),
    "the lower half of a report": (lambda w: (w.win.report(), w.wait(lambda: w.hub.report.text, 8), write(w, "about")), "your report", lambda w: click(w, "Copy")),
}


@pytest.mark.parametrize("form", FORMS)
def test_every_form_says_what_isnt_saved(window, form):
    fill, called, done = FORMS[form]
    w = window(name="Sam", learn=False)
    w.engine.keys.LAST = "x"
    assert w.hub.updates.unsaved == ""
    fill(w)
    assert w.hub.updates.unsaved == called
    done(w)
    w.wait()
    assert w.hub.updates.unsaved == "" and w.complaints == []


def test_the_words_in_the_first_run(window):
    w = window(setup_done=False)
    w.hub._set_status({"ok": True, "message": "", "llm": True, "clean": "", "permission": ""})
    w.first("words")
    write(w, "Words, with", "Priya")
    assert w.hub.updates.unsaved == "your words"
    w.page("models")
    assert w.hub.updates.unsaved == "your words" and w.hub.tries.page == ""
    w.page("home")
    assert field(w, "Words, with").property("text") == "Priya"
    click(w, "Add them without saying them")
    assert w.hub.updates.unsaved == "" and "Priya" in [x["word"] for x in w.store.words()] and w.complaints == []


# --- what the update does with it ---------------------------------------------------------------------------------

def half_a_snippet(w):
    w.page("snippets")
    write(w, "When I say", "sig")
    write(w, "Type this", "Best, Sam")


def test_it_leads_back_to_the_group_that_it_is_in(window):
    w = window()
    FORMS["devices"][0](w)
    w.page("settings/keys").page("home")
    assert w.hub.updates.unsaved == "what you typed under Devices"
    w.win.showUnsaved()
    w.wait()
    assert field(w, "Link or address").property("text") and w.complaints == []


def test_looking_at_another_page_throws_nothing_away(window):
    w = window()
    half_a_snippet(w)
    for name in ("home", "settings", "rewrites"):
        w.page(name)
        assert not [c for c in w.items() if str(c.property("placeholderText")).startswith("When I say")] and w.hub.updates.unsaved == "your snippet"
    w.win.close()
    w.wait()
    w.win.show()
    w.page("snippets")
    assert (field(w, "When I say").property("text"), field(w, "Type this").property("text")) == ("sig", "Best, Sam")
    click(w, "Save snippet")
    assert w.hub.updates.unsaved == "" and [s["text"] for s in w.store.snippets()] == ["Best, Sam"]
    w.page("home")

    def pages():
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)  # which otherwise only the app's own loop does
        return [o for o in w.win.findChildren(QObject) if "Page_QML" in o.metaObject().className()]
    assert len(pages()) == 1, "a page with nothing half-written goes, as before"
    half_a_snippet(w)
    w.page("dictionary")
    write(w, "Word or name", "Qwen")
    w.page("home")
    assert len(pages()) == 3 and w.hub.updates.unsaved == "your word"
    w.page("dictionary")
    click(w, "Add word")
    assert w.hub.updates.unsaved == "your snippet" and w.complaints == []


def detail(w):
    return next(c.property("text") for c in w.items() if "LibreWispr closes for a moment" in str(c.property("text")) or "LibreWispr has to close" in str(c.property("text")))


def test_no_update_closes_it_however_long_that_takes(one):  # noqa: F811
    w, talking = one(), [True]
    w.updates.occupied = lambda: talking[0]
    w.find("Update now").click()
    assert w.wait(lambda: w.updates.step == "waiting", 10)
    half_a_snippet(w)
    talking[0] = False
    w.wait(seconds=1.5)  # that's more than 70 looks
    assert w.updates.step == "waiting" and w.updates._helper is None and not w.left
    w.page("home")
    assert detail(w).startswith("It goes in as soon as you've saved your snippet or cancelled it.")
    click(w, "Show me")
    assert w.on_page() == "snippets" and field(w, "Type this").property("text") == "Best, Sam"
    click(w, "Save snippet")
    assert w.wait(lambda: w.updates.step == "installing", 5)
    write(w, "When I say", "x")  # and again, just before it would have closed
    w.wait(lambda: w.updates._quiet.isActive(), 20)
    w.wait(seconds=0.5)
    assert w.left == []
    w.page("home")
    assert "as soon as you've saved your snippet" in detail(w)
    click(w, "Update without it")
    assert w.wait(lambda: w.left, 5) and w.end() == 0 and w.complaints == []


def test_whoever_presses_the_button_is_asked(one):  # noqa: F811
    w = one()
    half_a_snippet(w)
    w.page("home")
    assert w.find("Update now")
    click(w, "Update now")
    assert w.updates.step == "" and not w.find("Update now")
    assert detail(w) == "You haven't saved your snippet yet. LibreWispr has to close for a moment, and it would be gone."
    click(w, "Not now")
    assert w.find("Update now") and w.updates.step == "" and w.updates.unsaved == "your snippet"
    click(w, "Update now")
    click(w, "Show me")
    assert w.on_page() == "snippets"
    click(w, "Save snippet")
    w.page("home")
    assert w.find("Update now") and w.store.snippets()
    half_a_snippet(w)
    w.win.setProperty("reporting", True)
    w.wait(lambda: w.hub.report.text, 8)
    write(w, "For example", "No sound")
    w.page("home")
    click(w, "Update now")
    click(w, "Update without it")
    assert w.updates.unsaved == "" and w.hub.report.what == "" and w.wait(lambda: w.left, 20) and w.end() == 0 and w.complaints == []


def test_what_saves_itself_is_saved_by_going_to_the_button(one):  # noqa: F811
    w = one()
    w.hub.configure(FOLLOWS)
    w.page("style")
    write(w, "For example", "British spelling")
    assert w.updates.unsaved == "your wish"
    w.page("home")
    click(w, "Update now")
    assert w.config["style_notes"] == {"chat": "British spelling"} and w.wait(lambda: w.left, 20) and w.end() == 0


def test_a_correction_on_home_itself(one):  # noqa: F811
    w = one()
    edit_row(w)
    click(w, "Update now")
    assert "You haven't saved your correction yet" in detail(w)
    click(w, "Show me")
    w.press(Qt.Key.Key_Return)
    assert w.updates.unsaved == "" and w.store.history()[0]["text"] == "Ask Kowalskyx" and w.find("Update now")
    click(w, "Fix a word")
    w.type("z")
    click(w, "Update now")
    click(w, "Update without it")
    assert w.wait(lambda: w.left, 20) and w.store.history()[0]["text"] == "Ask Kowalskyx" and w.end() == 0 and w.complaints == []


def test_a_new_version_is_mentioned_all_the_same(window):
    """That closes nothing."""
    w, told = window(updates="yes"), []
    u = w.hub.updates
    u._quiet.setInterval(5)
    half_a_snippet(w)
    u.found.connect(told.append)
    u._set({"version": "v99.0", "news": [], "files": []})
    assert w.wait(lambda: told, 2) and u.unsaved == "your snippet"


def test_a_report_is_kept_until_it_was_given_to_somebody(window):
    w = window()
    w.win.report()
    w.wait(lambda: w.hub.report.text, 8)
    write(w, "For example", "No sound")
    click(w, "Back")
    assert w.hub.updates.unsaved == "your report"
    w.win.showUnsaved()
    w.wait(lambda: w.hub.report.text, 8)
    assert w.win.property("reporting") and field(w, "For example").property("text") == "No sound"
    click(w, "Copy")
    assert w.hub.updates.unsaved == ""
    write(w, "For example", " at all")
    assert w.hub.updates.unsaved == "your report" and w.complaints == []
