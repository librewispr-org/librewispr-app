"""The first run around its tries: what somebody wants to use LibreWispr for, a page for each thing they have ticked, their style, what is kept, and the same once more from the settings."""
import copy

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QAccessible

from sotto import app, capture, connect, locallm
from sotto.config import Config

READY = {"ok": True, "llm": True, "message": "", "clean": ""}
NOTHING = {"ok": False, "llm": False, "message": "", "clean": "none"}
CODEX = {"id": "codex", "name": "OpenAI Codex", "connected": False, "changes": ["Changes ~/.codex/config.toml: its tools", "New file ~/.codex/hooks.json: tells LibreWispr which project a session is in"], "trouble": ""}
PI = {"id": "pi", "name": "Pi", "connected": False, "changes": ["New file ~/.pi/agent/extensions/sotto/index.ts: LibreWispr as a plugin"], "trouble": ""}
OLD = {"id": "gemini", "name": "Gemini CLI", "connected": False, "changes": [], "trouble": "It's too old: LibreWispr needs 0.26 or later."}


@pytest.fixture
def agents(monkeypatch):
    """The coding agents of this computer. Returns what was done to them."""
    there, did = [copy.deepcopy(a) for a in (CODEX, PI, OLD)], []

    def change(keys, on):
        did.append(("connect" if on else "disconnect", list(keys)))
        for a in there:
            if a["id"] in keys:
                a.update(connected=on, changes=[] if on else ["Changes a file: again"])
        return {k: {"ok": True, "text": f"Restart {k}." if on else "Everything is back as it was."} for k in keys}
    monkeypatch.setattr(connect, "here", lambda: there)
    monkeypatch.setattr(connect, "offers", lambda: copy.deepcopy(there))
    monkeypatch.setattr(connect, "plug", lambda keys: change(keys, True))
    monkeypatch.setattr(connect, "unplug", lambda key: change([key], False))
    return did


@pytest.fixture
def models(monkeypatch, tmp_path):
    """The models of llama.cpp that are on this computer: none at first."""
    here = set()
    monkeypatch.setenv("SOTTO_MODELS", str(tmp_path / "none"))
    monkeypatch.setattr(app, "rival", lambda: "")
    monkeypatch.setattr(locallm, "available", lambda name="": True)
    monkeypatch.setattr(locallm, "installed", lambda name: name in here)
    monkeypatch.setattr(locallm, "no_room", lambda name: "")
    monkeypatch.setattr(locallm, "_fits_beside", lambda: False)
    return here


@pytest.fixture
def first(window, monkeypatch, agents, models):
    """The first run, on a computer that can dictate already."""
    monkeypatch.setattr(app, "start_at_login", lambda on: None)
    w = window(setup_done=False)
    w.hub._set_status(dict(READY))
    w.wait()
    return w


def kind(c):
    return c.metaObject().className().split("_")[0]


def ticks(w):
    return [c for c in w.items() if kind(c) == "Tick"]


def tick(w, *what):
    page = next(c for c in w.items() if c.property("steps") is not None)
    for one in what:
        page.tick(one, True)
    w.wait()


def says(w, text):
    return next((c for c in w.items() if text in str(c.property("text"))), None)


def on(w, title):
    w.find("Next").click()
    w.wait()
    assert w.find(title), title


def labelled(w, name):
    return next(c for c in w.items() if c.property("label") == name)


# --- what somebody wants to use it for -----------------------------------------------------------------------

def test_the_question_holds_nothing_up(window, models):
    """The download begins before it's asked, and it's passed with one click."""
    w, asked = window(setup_done=False, stt_source="builtin", stt_local="ribbon", cleanup=True), []
    w.hub._set_status(dict(NOTHING))
    w.wait()
    w.hub.downloadModel = lambda name: (asked.append(name), w.hub._set_progress(name, 0.1, "Downloading"))
    assert w.find("Welcome to LibreWispr") and not w.find("Next") and ticks(w) == [], "one thing at a time"
    w.find("Download").click()
    w.wait()
    assert asked == ["ribbon"] and w.find("What will you use it for?") and w.find("Next").property("enabled"), "nobody has to wait, or to tick anything"
    on(w, "The key and the microphone")
    assert not w.find("Next").property("enabled"), "here they wait for the model, as ever"
    w.hub._jobs = {}
    w.hub._set_status(dict(READY))
    w.hub.modelsChanged.emit()
    w.wait()
    on(w, "Hold the key and talk")
    assert w.complaints == []


def test_whoever_only_dictates_is_asked_nothing_more(first):
    w = first
    assert len(ticks(w)) == 3 and not any(t.property("checked") for t in ticks(w))
    w.first("words")
    for title in ("How your words are written", "What is kept", "That's all there is to it"):
        on(w, title)
    assert w.complaints == []


def test_there_is_a_page_only_for_what_was_ticked(first):
    w = first
    for t in ticks(w):
        if t.property("text") != "Coding agents":
            t.click()
    w.wait()
    w.first("style")
    for title in ("Written notes", "When a call begins", "Rewriting a text", "What is kept"):
        on(w, title)
    w.find("Back").click()
    w.wait()
    assert w.find("Rewriting a text"), "there's a way back"
    w.first("uses")
    ticks(w)[0].click()
    w.first("style")
    on(w, "Rewriting a text")
    assert w.complaints == []


def test_coding_agents_are_only_asked_about_where_there_are_some(window, monkeypatch, models):
    monkeypatch.setattr(connect, "here", list)
    w = window(setup_done=False)
    w.hub._set_status(dict(READY))
    w.wait()
    assert w.find("Rewriting texts") and not w.find("Coding agents") and w.complaints == []


def test_skipping_says_where_the_rest_is(first):
    w = first
    w.first("hold")
    w.find("Skip the rest").click()
    w.wait()
    assert w.find("That's all there is to it") and says(w, "What you've skipped is in Settings, under Set up more.")


# --- how far they are ----------------------------------------------------------------------------------------

def test_the_parts_have_names_for_the_eye_and_the_ear(first):
    QAccessible.setActive(True)
    w = first
    tick(w, "notes")

    def line():
        return next(n for c in w.items() if (i := QAccessible.queryAccessibleInterface(c)) and (n := i.text(QAccessible.Text.Name)).startswith("Step "))
    assert line() == "Step 1 of 5, Start"
    for step, name in (("check", "Step 2 of 5, Check"), ("free", "Step 3 of 5, Try, page 2 of 3"), ("FirstCalls", "Step 5 of 5, More, page 2 of 4")):
        w.first(step)
        assert line() == name
    names = [w.find(n) for n in ("Start", "Check", "Try", "Your words", "More, 2 of 4")]
    assert [n.property("font").bold() for n in names] == [False] * 4 + [True], "not by the colour alone"
    assert [any(s.property("name") == "check" and s.isVisible() for s in n.parentItem().childItems()) for n in names] == [True] * 4 + [False] and w.complaints == []
    w.first("free")
    assert w.find("Try, 2 of 3") and w.find("Your words") and w.find("More, 4 pages"), "how much there is to come"


def test_it_goes_on_where_it_was(first):
    w = first
    tick(w, "notes")
    w.first("FirstCalls")
    w.page("models").page("home")
    assert w.find("When a call begins"), "after a look at another page"
    assert Config(w.config.path)["setup_at"] == {"step": "FirstCalls", "uses": ["notes"], "words_first": False}
    w.first("end")
    w.find("Start using LibreWispr").click()
    w.wait()
    c = Config(w.config.path)
    assert c["setup_done"] and c["setup_seen"] and c["setup_at"] == {} and w.complaints == []


def test_it_goes_on_after_a_restart(window, models):
    """macOS wants LibreWispr to be opened again once it may hear a call. That's in the middle of the first run."""
    w = window(setup_done=False, setup_at={"step": "FirstCalls", "uses": ["notes"], "words_first": False})
    assert w.find("When a call begins") and w.complaints == [], "at once: it can hear already"


def test_it_goes_on_after_a_restart_during_the_download(window, models):
    w = window(setup_done=False, stt_source="builtin", stt_local="ribbon", cleanup=True, setup_at={"step": "check", "uses": ["notes"], "words_first": False})
    w.hub._set_status(dict(NOTHING))
    w.wait()
    assert w.find("Welcome to LibreWispr") and w.find("Download"), "nothing is being downloaded yet"
    w.hub._set_progress("ribbon", 0.5, "Downloading")  # by itself, some seconds after the start, or by a click
    w.wait()
    assert w.find("The key and the microphone") and w.complaints == []
    w.first("uses")
    assert [t.property("checked") for t in ticks(w) if t.property("text").startswith("Notes")] == [True], "and it knows what was ticked"


def test_a_server_that_is_away_for_a_moment_keeps_nobody(first):
    """Only the key and the tries need somebody to hear. The other pages were a dead end until it was back, without any button."""
    w = first
    w.first("style")
    w.hub._set_status(dict(NOTHING))
    w.wait()
    on(w, "What is kept")
    on(w, "That's all there is to it")
    w.first("hold")
    assert not w.find("Next").property("enabled") and w.find("Back") and w.complaints == []


def test_a_page_that_is_gone_leads_to_the_start(window, models):
    w = window(setup_done=False, setup_at={"step": "of another version", "uses": ["something"], "words_first": True})
    w.hub._set_status(dict(READY))
    w.wait()
    assert w.find("What will you use it for?") and w.complaints == []


# --- the model for notes -------------------------------------------------------------------------------------

def test_the_model_for_notes(first, monkeypatch, models):
    w, asked = first, []
    monkeypatch.setattr(w.hub, "downloadModel", asked.append)
    tick(w, "notes")
    w.first("FirstNotes")
    small, best, large = (w.find(t).mapToScene(QPointF(0, 0)).y() for t in ("Smaller, 3.4 GB", "Best for this computer", "Better notes, 6.6 GB"))
    assert small == best < large, "the one that fits comes first, and the other one is offered too"
    assert says(w, "is written down in any case") and says(w, "It's called Qwen 3.5 4B.") and says(w, "It's called Qwen 3.5 9B.") and w.find("Next").property("enabled")
    w.find("Download").click()
    assert asked == ["qwen3.5-4b"]
    w.hub._set_progress("qwen3.5-4b", 0.25, "Downloading")
    w.wait()
    assert says(w, "Downloading, 25%. You can go on meanwhile.") and w.find("Cancel")
    w.first("end")
    assert says(w, "The model for notes is still on its way, 25%."), "it goes on, whatever page is open"
    w.first("FirstNotes")
    models.add("qwen3.5-4b")
    w.hub._set_finished("qwen3.5-4b", "")
    w.wait()
    assert w.find("Downloaded") and not w.find("Cancel") and w.complaints == []


def test_a_disk_that_is_too_full_is_said_before_the_download(first, monkeypatch):
    w = first
    monkeypatch.setattr(locallm, "no_room", lambda name: "Not enough disk space. This needs about 10 GB free" if name == "qwen3.5-9b" else "")
    tick(w, "notes")
    w.first("FirstNotes")
    assert w.find("Not enough disk space. This needs about 10 GB free")
    assert [c.isEnabled() for c in w.items() if kind(c) == "Btn" and c.property("text") == "Download"] == [True, False] and w.complaints == []


def test_the_page_and_the_card_offer_the_same_model(window, monkeypatch, models):
    w = window()
    for fits, best in ((True, "qwen3.5-9b"), (False, "qwen3.5-4b")):
        monkeypatch.setattr(locallm, "_fits_beside", lambda fits=fits: fits)
        assert [m["id"] for m in w.hub.notesModels if m["best"]] == [w.capture.model] == [best]
    w.config.data["coming"] = ["qwen3.5-9b"]
    assert (w.capture.model, w.capture.modelSize) == ("qwen3.5-9b", "6.6 GB"), "the one that somebody has chosen, and not a second one"


# --- calls ---------------------------------------------------------------------------------------------------

def test_calls(first):
    w = first
    w.capture.sees = True
    tick(w, "notes")
    w.first("FirstCalls")
    assert w.find("Ask the others first") and w.find(capture.ASK_FIRST) and not w.config["offer_calls"]
    switch = labelled(w, "Offer to take notes when a call starts")
    assert switch.property("checked") is False
    switch.click()
    assert w.config["offer_calls"] and w.complaints == []


def test_a_mac_is_asked_here_and_not_in_the_middle_of_a_call(first, monkeypatch):
    w, needed, asked = first, ["macOS keeps what other apps show and play to itself until you allow it."], []
    text = needed[0]
    monkeypatch.setattr(capture.playing, "permission", lambda: needed[0])
    monkeypatch.setattr(capture.playing, "ask_permission", lambda: asked.append(1))
    monkeypatch.setattr(capture.playing, "available", lambda: True)
    tick(w, "notes")
    w.first("FirstCalls")
    assert w.wait(lambda: says(w, text), 2) and says(w, "let it reopen LibreWispr: it goes on here.")
    w.find("Allow").click()
    needed[0] = ""
    assert asked == [1] and w.wait(lambda: not says(w, text), 3) and w.complaints == []


# --- coding agents -------------------------------------------------------------------------------------------

def test_agents_are_connected_by_a_click_and_not_before(first, agents):
    w = first
    tick(w, "agents")
    w.first("FirstAgents")
    assert w.wait(lambda: w.find("OpenAI Codex"), 3) and w.find("\n".join(CODEX["changes"])), "which files change is said before"
    assert says(w, "It's too old") and not w.find("Connect").property("enabled") and agents == []
    assert [(t.property("text"), t.property("checked"), t.isEnabled()) for t in ticks(w)] == [("OpenAI Codex", False, True), ("Pi", False, True), ("Gemini CLI", False, False)]
    ticks(w)[0].click()
    w.wait()
    assert agents == [], "a tick alone does nothing"
    w.find("Connect").click()
    assert w.wait(lambda: w.find("Connected") and w.find("Restart codex."), 3) and agents == [("connect", ["codex"])] and not w.find("Connect").property("enabled")
    w.first("style")
    w.first("FirstAgents")
    assert w.wait(lambda: not w.hub.plugs["busy"] and w.find("Disconnect"), 3), "it's still known"
    w.find("Disconnect").click()
    assert w.wait(lambda: w.find("Everything is back as it was."), 3) and agents[-1] == ("disconnect", ["codex"]) and w.complaints == []


def test_an_agent_that_cant_be_asked_leaves_the_page_usable(first, monkeypatch):
    w, said = first, []
    w.hub.toast.connect(said.append)
    monkeypatch.setattr(connect, "offers", lambda: 1 / 0)
    tick(w, "agents")
    w.first("FirstAgents")
    assert w.wait(lambda: said, 3) and said == ["That didn't work: ZeroDivisionError"] and w.hub.plugs["busy"] == "" and w.find("Next").property("enabled")


# --- rewriting, style, and what is kept ----------------------------------------------------------------------

def test_rewriting_takes_the_model_for_notes_that_is_on_its_way(first, monkeypatch):
    w, asked = first, []
    monkeypatch.setattr(w.hub, "downloadModel", asked.append)
    monkeypatch.setattr(type(w.client), "can_edit", property(lambda s: False))
    tick(w, "rewrites")
    w.first("FirstRewrites")
    assert w.find("Download, 3.4 GB") and w.find("What it can do")
    w.config.data["coming"] = ["qwen3.5-9b"]
    w.hub._set_progress("qwen3.5-9b", 0.4, "Downloading")
    w.wait()
    assert w.find("40%") and not w.find("Download, 3.4 GB"), "one of them is enough"
    monkeypatch.setattr(type(w.client), "can_edit", property(lambda s: True))
    w.hub.modelsChanged.emit()
    w.wait()
    assert w.find("It's ready") and asked == [] and w.complaints == []


def test_the_style_is_chosen_from_what_the_clean_up_writes(first):
    """The same samples and the same setting as on the Style page. evals/style.py checks the samples."""
    w = first
    w.first("style")
    chat = next(c for c in w.items() if c.property("kinds") is not None).property("kind")
    chat = chat.toVariant() if hasattr(chat, "toVariant") else chat
    assert w.find(f"You say: {chat['said']}") and all(w.find(s) for s in chat["samples"])
    cards = [c for c in w.items() if c.property("needs") is not None]
    assert [c.property("on") for c in cards] == [False, True, False], "how it's written today"
    cards[2].click()
    assert w.config["styles"]["chat"] == "very_casual" and w.config["styles"]["email"] == "formal"
    w.page("style")
    assert not says(w, "You say: ") and all(w.find(s) for s in chat["samples"]) and w.complaints == []


def test_what_is_kept_begins_with_what_holds_today(first):
    w = first
    w.first("kept")
    before = copy.deepcopy(w.config.data)
    assert labelled(w, "Keep for").property("displayText") == "Forever" and labelled(w, "Keep the sound of dictations").property("displayText") == "Don't keep it"
    assert {c.property("label"): c.property("checked") for c in w.items() if kind(c) == "Toggle"} == {"Save what I dictate": True, "Keep the sound of long recordings": False}
    labelled(w, "Keep for").picked.emit(30)
    w.wait(seconds=0.8)
    assert w.find("Delete what gets older than that?") and not w.find("Next").property("enabled") and w.config["keep_days"] == 0
    w.press(Qt.Key.Key_Escape)
    assert w.find("What is kept") and w.find("Next").property("enabled") and w.config.data == before, "Escape answers the question, and doesn't leave the page"
    labelled(w, "Keep for").picked.emit(30)
    w.wait(seconds=0.8)
    w.find("Yes").click()
    assert w.config["keep_days"] == 30 and w.complaints == []


# --- once more, and for everybody ----------------------------------------------------------------------------

def test_from_the_settings_it_changes_nothing_by_itself(window, monkeypatch, agents, models):
    monkeypatch.setattr(app, "start_at_login", lambda on: pytest.fail("that was settled in the first run"))
    models.add("qwen3.5-4b")
    w = window(updates="no", keep_days=30, offer_calls=True)
    w.hub._set_status(dict(READY))
    before = copy.deepcopy(w.config.data)
    w.page("settings").find("Open").click()
    w.wait()
    assert w.find("What will you use it for?") and w.find("Set up"), "it says what is there already"
    tick(w, "notes", "agents", "rewrites")
    for title in ("The key and the microphone", "How your words are written", "Written notes", "When a call begins", "Your coding agents", "Rewriting a text", "What is kept", "That's all there is to it"):
        on(w, title)
        assert title != "Written notes" or w.find("Downloaded")
        assert title != "What is kept" or labelled(w, "Keep for").property("displayText") == "30 days"
    assert not w.find("Tell me about new versions")
    w.find("Done").click()
    w.wait()
    assert w.find(w.hub.greeting) and w.config.data == before and agents == [] and w.complaints == []
    w.win.practise()
    w.wait()
    assert w.find("Hold the key and talk") and not w.find("Your words"), "the tries alone have no parts"


def test_whoever_had_it_before_is_told_once(window, models):
    w = window(setup_seen=False, updates="no")
    w.hub._set_status(dict(READY))
    w.wait()
    assert w.find("There is more to set up, if you like")
    w.find("Have a look").click()
    w.wait()
    assert w.find("What will you use it for?") and Config(w.config.path)["setup_seen"]
    w.press(Qt.Key.Key_Escape)
    assert w.find(w.hub.greeting) and not w.find("There is more to set up, if you like") and w.complaints == []


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_every_page_with_the_keyboard_and_in_the_smallest_window(first, theme):
    QAccessible.setActive(True)
    w = first
    w.hub.set("theme", theme)
    w.win.setWidth(820)
    w.win.setHeight(560)
    tick(w, "notes", "agents", "rewrites")
    for step in ("uses", "style", "FirstNotes", "FirstCalls", "FirstAgents", "FirstRewrites", "kept"):
        w.first(step)
        w.wait(lambda: not w.hub.plugs["busy"], 3 if step == "FirstAgents" else 0)
        assert w.win.activeFocusItem().property("text") == "Next", f"{step}: Enter goes on"
        for c in w.items():
            if c.activeFocusOnTab() and c.isEnabled():
                assert QAccessible.queryAccessibleInterface(c).text(QAccessible.Text.Name), f"{step}: {c.metaObject().className()}"
            if kind(c) in ("Btn", "Dropdown", "Toggle", "Tick"):
                assert c.mapToScene(QPointF(c.width(), 0)).x() <= 820 - 12 - 40 + 1, f"{step}: {c.property('text') or c.property('label')!r}"
    w.first("uses")
    ticks(w)[0].forceActiveFocus()
    w.press(Qt.Key.Key_Return)
    assert not ticks(w)[0].property("checked") and w.complaints == []
