import pytest

from sotto import app, computer, locallm, localstt
from sotto.client import Client
from sotto.config import Config


class Hub(app.Hub):
    """Only the downloads, without a window or a keyboard."""

    def __init__(self, tmp_path):
        app.QObject.__init__(self)
        self.config = Config(tmp_path / "config.json")
        self.client = Client(self.config)
        self._jobs, self._stop, self._next, self.asked = {}, set(), [], []

    def configure(self, values):
        self.config.update(values)

    def checkServer(self):
        pass

    def downloadModel(self, name):
        self.asked.append(name)


def test_one_click_downloads_speech_and_then_clean_up(tmp_path, monkeypatch):
    monkeypatch.setenv("SOTTO_MODELS", str(tmp_path))
    monkeypatch.setattr(locallm, "available", lambda name="": True)
    monkeypatch.setattr(locallm, "memory_gb", lambda: 8)
    hub = Hub(tmp_path)
    hub.config.data.update(stt_local="ribbon", setup_done=True, cleanup=False)
    hub.setUp()
    assert hub.asked == ["ribbon"] and hub.config["cleanup"] and hub.config["llm_local"] == "text-edit-0.8b"
    hub._set_finished("ribbon", "")
    assert hub.asked == ["ribbon", "text-edit-0.8b"]


def test_a_failed_or_stopped_download_doesnt_start_the_next(tmp_path, monkeypatch):
    monkeypatch.setenv("SOTTO_MODELS", str(tmp_path))
    monkeypatch.setattr(locallm, "available", lambda name="": True)
    hub = Hub(tmp_path)
    hub.config.data.update(setup_done=True)
    hub.setUp()
    hub._set_finished(hub.asked[0], "Not enough disk space")
    assert len(hub.asked) == 1 and hub._jobs[hub.asked[0]]["error"]
    hub.setUp()
    for m in [*localstt.MODELS, *locallm.MODELS]:  # what the Stop button does
        hub.cancelDownload(m)
    hub._set_finished(hub.asked[-1], "")
    assert len(hub.asked) == 2


@pytest.fixture
def pair(tmp_path, monkeypatch):
    """A computer that gets two speech models, and what has been downloaded so far."""
    here = set()
    monkeypatch.setattr(locallm, "available", lambda name="": True)
    monkeypatch.setattr(locallm, "installed", lambda name: name in here)
    monkeypatch.setattr(localstt, "installed", lambda name: name in here)
    monkeypatch.setattr(locallm, "ROOMY", True)
    monkeypatch.setattr(locallm, "memory_gb", lambda: 16)
    monkeypatch.setattr(computer, "graphics", lambda: computer.Graphics("x", False, 16, True))
    hub = Hub(tmp_path)
    hub.config.data.update(setup_done=True, stt_local="cohere-2b")
    hub.engine, hub.ran = None, []
    hub._run = lambda fn: hub.ran.append(fn.__name__)
    hub.here = here

    def arrives(name):
        here.add(name)
        hub._set_finished(name, "")
    hub.arrives = arrives
    return hub


def test_two_speech_models_the_quick_one_first(pair):
    pair.setUp()
    assert pair.asked == ["cohere-nano"] and (pair.config["stt_local"], pair.config["stt_coming"]) == ("cohere-nano", "cohere-2b")
    pair.arrives("cohere-nano")  # now somebody can dictate, and tidying up is worth more to them than the last bit of accuracy
    pair.arrives("text-edit-2b")
    assert pair.asked == ["cohere-nano", "text-edit-2b", "cohere-2b"] and pair.config["stt_local"] == "cohere-nano" and pair.client.quick == ""
    pair.arrives("cohere-2b")
    assert (pair.config["stt_local"], pair.config["stt_coming"], pair.client.quick) == ("cohere-2b", "", "cohere-nano") and pair.ran[-1] == "get_ready"


def test_the_large_one_goes_on_after_a_restart_unless_it_was_stopped(pair):
    pair.setUp()
    pair.arrives("cohere-nano")
    pair.asked.clear()
    pair._next = []
    pair.goOn()  # the next start
    assert pair.asked == ["text-edit-2b"] and pair._next == ["cohere-2b"]
    pair.stopSetUp()
    assert pair._next == [] and (pair.config["stt_local"], pair.config["stt_coming"]) == ("cohere-nano", "")
    pair.asked.clear()
    pair.goOn()
    assert pair.asked == []


def test_stopping_before_anything_arrived_leaves_the_whole_choice(pair):
    pair.setUp()
    pair.stopSetUp()
    assert (pair.config["stt_local"], pair.config["stt_coming"]) == ("cohere-2b", "")
    pair.setUp()
    assert pair.asked == ["cohere-nano"] * 2 and pair.config["stt_coming"] == "cohere-2b"


@pytest.fixture
def one(pair, monkeypatch):
    """A computer that gets one speech model, such as a Mac with 8 GB, and what the next start of LibreWispr does there."""
    monkeypatch.setattr(locallm, "ROOMY", False)
    monkeypatch.setattr(locallm, "memory_gb", lambda: 8)
    pair.config.data["stt_local"] = "cohere-nano"

    def restart():
        hub = Hub(pair.config.path.parent)  # with the settings as they are on the disk
        hub.engine, hub.checkServer, hub._run = None, lambda: None, lambda fn: None
        hub.goOn()
        return hub.asked
    pair.restart = restart
    return pair


def test_the_next_start_goes_on_with_what_is_still_missing(one):
    """Only a second speech model was remembered. On a smaller computer the clean-up model never came if the line had broken once, and nothing said so."""
    assert one.restart() == [], "nobody has asked for anything yet"
    one.setUp()
    assert one.restart() == ["cohere-nano"], "in the middle of the first one"
    one.arrives("cohere-nano")
    assert one.asked == ["cohere-nano", "text-edit-0.8b"] and one.restart() == ["text-edit-0.8b"]
    one._set_finished("text-edit-0.8b", "The disk is full. Make some room, then try again to carry on")
    assert one.restart() == ["text-edit-0.8b"]
    one.config.set("cleanup", False)
    assert one.restart() == [], "it isn't wanted any more"
    one.config.set("cleanup", True)
    one.arrives("text-edit-0.8b")
    assert one.restart() == [] and one.config["coming"] == []


def test_what_was_stopped_stays_stopped(one):
    one.setUp()
    one.arrives("cohere-nano")
    one.cancelDownload("text-edit-0.8b")
    assert one.restart() == [] and one.config["cleanup"]
    one.useModel("text-edit-0.8b")
    app.Hub.downloadModel(one, "qwen3.5-4b")  # the one for notes takes the longest of all
    assert one.config["coming"] == ["qwen3.5-4b"]
    one.config.set("coming", ["qwen3.5-4b", "a model of a later version"])
    assert one.restart() == ["qwen3.5-4b"]


def test_the_model_for_notes_waits_for_the_ones_that_dictate(pair):
    """Or whoever wants notes too would wait longer for tidy texts."""
    notes = "qwen3.5-4b"
    pair.setUp()
    pair._jobs = {"cohere-nano": {"progress": 0.4, "stage": "Downloading", "error": ""}}
    pair.alsoDownload(notes)
    pair.alsoDownload(notes)
    assert pair.asked == ["cohere-nano"] and pair._jobs[notes]["stage"] == app.IN_LINE and pair._jobs[notes]["waits"] and notes in pair.config["coming"]
    for name in ("cohere-nano", "text-edit-2b", "cohere-2b"):
        pair.arrives(name)
    assert pair.asked == ["cohere-nano", "text-edit-2b", "cohere-2b", notes]


def test_a_download_in_line_is_taken_out_of_it_at_once(pair):
    pair._jobs = {"cohere-nano": {"progress": 0.4, "stage": "Downloading", "error": ""}}
    pair.alsoDownload("qwen3.5-4b")
    pair.cancelDownload("qwen3.5-4b")
    assert "qwen3.5-4b" not in pair._jobs and pair._next == [] and pair.config["coming"] == []


def test_what_waits_in_line_is_not_forgotten_when_the_one_before_it_fails(pair):
    pair.setUp()
    pair._jobs = {"cohere-nano": {"progress": 0.4, "stage": "Downloading", "error": ""}}
    pair.alsoDownload("qwen3.5-4b")
    pair._set_finished("cohere-nano", "The disk is full")
    assert "qwen3.5-4b" not in pair._jobs, "nothing says that it comes, because for now nothing does"
    pair.setUp()  # "Try again"
    assert pair.asked[-2:] == ["cohere-nano", "qwen3.5-4b"]


def test_a_click_on_stop_shows_at_once(one):
    one._jobs = {"cohere-nano": {"progress": 0.4, "stage": "Downloading", "error": ""}}
    one.cancelDownload("cohere-nano")
    assert one._jobs["cohere-nano"]["stage"] == "Stopping" and one._jobs["cohere-nano"]["progress"] == 0.4


def test_the_model_in_use_goes_on_until_the_new_one_is_here(pair):
    pair.here.add("cohere")
    pair.config.data["stt_local"] = "cohere"
    pair.useModel("parakeet-en")
    assert pair.config["stt_local"] == "cohere" and pair.asked == ["parakeet-en"]
    pair._set_finished("parakeet-en", "Not enough disk space")
    assert pair.config["stt_local"] == "cohere"
    pair.arrives("parakeet-en")
    assert pair.config["stt_local"] == "parakeet-en"
    pair.useModel("cohere")
    assert pair.config["stt_local"] == "cohere" and pair.asked == ["parakeet-en"], "it was there already"


def test_whoever_has_the_large_one_adds_the_quick_one_with_one_click(pair):
    pair.here.add("cohere-2b")
    for click in ("cohere-nano", "cohere-2b"):  # in the list, or at the top
        pair.asked.clear()
        pair.useModel(click)
        assert pair.asked == ["cohere-nano"] and (pair.config["stt_local"], pair.config["stt_coming"]) == ("cohere-2b", "")
    pair.arrives("cohere-nano")
    assert pair.config["stt_local"] == "cohere-2b" and pair.client.quick == "cohere-nano" and pair.ran[-1] == "get_ready"
    pair.useModel("cohere-nano")  # and now by itself
    assert pair.config["stt_local"] == "cohere-nano"


def test_the_graphics_chip_is_known_a_moment_later(pair, monkeypatch):
    monkeypatch.setattr(localstt, "available", lambda: list(localstt.MODELS))
    pair._spoken = "en"
    pair.config.data.update(setup_done=False, stt_local="cohere")
    pair.met()
    assert pair.config["stt_local"] == "cohere-2b"
    pair.config.data.update(setup_done=True, stt_local="cohere")
    pair.met()
    assert pair.config["stt_local"] == "cohere", "somebody chose that"


def test_the_first_run_says_what_to_do_next(window, monkeypatch, tmp_path):
    monkeypatch.setenv("SOTTO_MODELS", str(tmp_path / "none"))
    monkeypatch.setattr(locallm, "available", lambda name="": True)
    w = window(setup_done=False, stt_source="builtin", stt_local="ribbon", cleanup=True)
    assert w.find("Welcome to LibreWispr"), "from the first moment on, before anybody has looked whether there are models"
    w.hub._set_status({"ok": False, "llm": False, "message": "The speech model isn't downloaded yet", "clean": "none", "permission": "Let LibreWispr type into your other apps."})
    w.wait()
    assert w.find("Setting up") and w.find("Press Download to start") and not w.find("Not ready") and not w.find("Needs permission")
    assert w.find("Download") and not w.find("Next") and not w.find("The key") and not w.find("Let LibreWispr type into your other apps.")  # one thing at a time

    speech, cleaner = localstt.MODELS["ribbon"]["mb"], locallm.MODELS[locallm.recommended()]["mb"]
    w.hub._set_progress("ribbon", 0.5, "Downloading")
    w.wait()
    assert w.find("What will you use it for?") and not w.find("Let LibreWispr type into your other apps.")
    w.find("Next").click()
    w.wait()
    assert w.find(f"Downloading, {int(speech * 50 / (speech + cleaner))}%") and w.find("Let LibreWispr type into your other apps.") and w.find("The key") and w.find("The microphone")
    assert not w.find("Download") and not w.find("Next").property("enabled") and w.find("Downloading. You can start soon")
    w.hub._jobs = {"ribbon": {"progress": 0, "stage": "", "error": "Not enough disk space"}}
    w.hub.modelsChanged.emit()
    w.wait()
    assert len([c for c in w.items() if c.property("text") == "Not enough disk space"]) == 2 and w.find("Try again")  # on the page, and at the side
    assert w.complaints == []


def test_a_download_that_waits_for_the_network_says_so(window, monkeypatch, tmp_path):
    monkeypatch.setenv("SOTTO_MODELS", str(tmp_path / "none"))
    monkeypatch.setattr(locallm, "available", lambda name="": True)
    w = window(setup_done=False, stt_source="builtin", stt_local="ribbon", cleanup=True)
    w.hub._set_status({"ok": False, "llm": False, "message": "The speech model isn't downloaded yet", "clean": "none"})
    waits = f"Waiting for the network. {localstt.BY_ITSELF}"
    w.hub._set_progress("ribbon", 0.5, waits)
    w.wait()
    assert len([c for c in w.items() if c.property("text") == waits]) == 2, "on the page, and at the side"
    stopped = []
    w.hub.cancelDownload = stopped.append
    w.find("Stop").click()
    assert "ribbon" in stopped
    w.hub._set_progress("ribbon", 0.5, "Downloading")
    w.wait()
    assert not w.find(waits) and w.find("Downloading. You can start soon")
    for name in ("ribbon", localstt.recommended()):
        w.hub._set_progress(name, 0.5, waits)
    w.page("models")
    assert w.find(waits) and w.find("Cancel") and w.complaints == []


def test_the_part_that_tidies_up_is_still_missing(window, monkeypatch, tmp_path):
    """LibreWispr was closed in the middle, or it failed."""
    monkeypatch.setattr(localstt, "installed", lambda name: True)
    monkeypatch.setattr(locallm, "installed", lambda name: False)
    monkeypatch.setattr(locallm, "available", lambda name="": True)
    w = window(setup_done=False, stt_source="builtin", stt_local="ribbon", cleanup=True)
    w.hub._set_status({"ok": True, "llm": False, "message": "", "clean": "none"})
    asked = []
    w.hub.downloadModel = asked.append
    for step in ("check", "hold"):
        w.first(step)
        assert w.find("It takes out the ums and applies your corrections, on this computer.") and not w.find("I speak") and w.find("Next").property("enabled")
    w.find("Download").click()
    assert asked == [locallm.recommended()]
    w.hub._jobs = {asked[0]: {"progress": 0, "stage": "", "error": "Not enough disk space"}}
    w.hub.modelsChanged.emit()
    w.wait()
    assert w.find("Not enough disk space") and w.find("Try again")
    w.first("end")
    assert not w.find("Not enough disk space") and w.complaints == []


def test_a_speech_server_stays_when_the_part_that_tidies_up_is_downloaded(window, monkeypatch):
    monkeypatch.setattr(localstt, "installed", lambda name: False)
    monkeypatch.setattr(locallm, "installed", lambda name: False)
    monkeypatch.setattr(locallm, "available", lambda name="": True)
    w = window(setup_done=False, stt_source="server", stt_url="https://example.com/v1", cleanup=True)
    w.hub._set_status({"ok": True, "llm": False, "message": "", "clean": "none"})
    w.first("check")
    asked, size = [], locallm.MODELS[locallm.recommended()]["mb"] / 1000
    w.hub.downloadModel = asked.append
    assert w.find(f"One more download, {size:.1f} GB")
    w.find("Download").click()
    assert asked == [locallm.recommended()] and w.config["stt_source"] == "server" and w.complaints == []


def test_wispr_flow_is_to_be_quit_while_somebody_tries_this(window, monkeypatch):
    there = ["Wispr Flow"]
    monkeypatch.setattr(app, "rival", lambda: there[0])
    w = window(setup_done=False, stt_source="builtin", stt_local="ribbon")
    assert w.wait(lambda: w.find("Quit Wispr Flow while you try this"), 3)
    there[0] = ""
    w.hub.lookForRival()
    assert w.wait(lambda: not w.find("Quit Wispr Flow while you try this"), 3) and w.complaints == []


@pytest.mark.parametrize("language, mac, gb, cores, model", [
    ("en", False, 16, 16, "cohere"), ("en", False, 8, 4, "parakeet-en"), ("en", True, 16, 8, "cohere-2b"), ("en", True, 8, 8, "cohere-nano"),
    ("de", False, 8, 4, "ribbon"), ("de", True, 16, 8, "cohere-2b"),
    ("sv", False, 16, 16, "ribbon"), ("uk", True, 32, 12, "ribbon"),  # Cohere doesn't know these, however strong the computer is
    ("ja", False, 8, 4, "cohere"), ("vi", True, 8, 8, "cohere-nano"),      # and nothing smaller knows these
])
def test_the_model_suits_the_language_and_the_computer(monkeypatch, language, mac, gb, cores, model):
    monkeypatch.setattr(localstt, "available", lambda: list(localstt.MODELS))
    monkeypatch.setattr(computer, "MAC", mac)
    monkeypatch.setattr(computer.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(computer, "memory_gb", lambda: gb)
    monkeypatch.setattr(computer, "_known", None)
    monkeypatch.setattr(locallm, "ROOMY", gb >= 15.5)
    monkeypatch.setattr(localstt.os, "cpu_count", lambda: cores)
    assert localstt.recommended(language) == model
    monkeypatch.setattr(localstt, "system_language", lambda: language)
    assert localstt.recommended() == model


def test_the_languages_are_the_same_everywhere():
    cohere = pytest.importorskip("sotto.cohere")
    assert set(cohere.LANGUAGES) == set(localstt.COHERE) and set(localstt.LANGUAGES) == {*localstt.COHERE, *localstt.RIBBON} and len(localstt.RIBBON) == 25


def test_choosing_a_language_changes_the_download(window, monkeypatch, tmp_path):
    monkeypatch.setenv("SOTTO_MODELS", str(tmp_path / "none"))
    monkeypatch.setattr(localstt, "available", lambda: list(localstt.MODELS))
    monkeypatch.setattr(localstt, "system_language", lambda: "en")
    monkeypatch.setattr(computer, "MAC", False)
    monkeypatch.setattr(computer, "_known", None)
    monkeypatch.setattr(localstt.os, "cpu_count", lambda: 16)
    monkeypatch.setattr(locallm, "available", lambda name="": False)
    w = window(setup_done=False, stt_source="builtin", stt_local="cohere")
    w.hub._set_status({"ok": False, "llm": False, "message": "", "clean": "none"})
    w.wait()
    assert w.find("One download first, 1.0 GB") and w.hub.spoken == "en" and w.config["language"] == ""  # not chosen, so it isn't set
    choice = next(c for c in w.items() if c.property("displayText") == "English")
    choice.picked.emit("sv")
    w.wait()
    assert w.config["stt_local"] == "ribbon" and w.config["language"] == "" and w.find("One download first, 0.5 GB") and choice.property("displayText") == "Swedish"
    choice.picked.emit("de")
    w.wait()
    assert (w.config["stt_local"], w.config["language"]) == ("cohere", "de")
    choice.picked.emit("")
    w.wait()
    assert any("A server or an API key may know it" in str(c.property("text")) for c in w.items())
    link = next(c for c in w.items() if "Choose something else" in str(c.property("text")))
    link.linkActivated.emit("models")
    w.wait()
    assert w.on_page() == "models" and w.complaints == []


def test_the_models_page_in_plain_words(window, monkeypatch):
    here = {"cohere-2b"}
    monkeypatch.setattr(localstt, "available", lambda: list(localstt.MODELS))
    monkeypatch.setattr(localstt, "installed", lambda name: name in here)
    monkeypatch.setattr(locallm, "ROOMY", True)
    monkeypatch.setattr(computer, "graphics", lambda: computer.Graphics("x", False, 16, True))
    w = window(stt_source="builtin", stt_local="cohere-2b", language="en")
    asked = []
    w.hub.downloadModel = asked.append
    w.page("models")

    def says(text):
        return next((c for c in w.items() if text in str(c.property("text"))), None)
    assert w.find("Best for this computer") and says("Adding the small one makes the end of long dictations instant")
    w.find("Add, 473\u00a0MB").clicked.emit()
    assert asked == ["cohere-nano"] and not w.find("Most accurate"), "the rest is folded away"
    w.find("Choose a speech model yourself").clicked.emit()
    w.wait()
    assert w.find("Makes the end of long dictations instant. Size:\u00a0473\u00a0MB.")
    w.find("Hide the other speech models").clicked.emit()
    here.add("cohere-nano")
    w.hub.best._keep("cohere-2b", {"ms": 560, "processor": False})
    w.hub.best._keep("cohere-nano", {"ms": 204, "processor": False})
    w.wait()
    assert says("so the text is there as soon as you stop. A sentence takes 0.6 seconds on this computer.") and w.find("In use") and not w.find("Fastest here")
    w.find("Choose a speech model yourself").clicked.emit()
    w.wait()
    assert w.find("Fastest here") and w.find("Most accurate") and w.find("Use alone") and w.find("Hide the other speech models")
    assert w.complaints == []


def test_the_first_run_says_how_soon_it_can_be_tried(window, monkeypatch, tmp_path):
    monkeypatch.setenv("SOTTO_MODELS", str(tmp_path / "none"))
    monkeypatch.setattr(localstt, "available", lambda: list(localstt.MODELS))
    monkeypatch.setattr(locallm, "available", lambda name="": True)
    monkeypatch.setattr(locallm, "ROOMY", True)
    monkeypatch.setattr(locallm, "memory_gb", lambda: 16)
    monkeypatch.setattr(computer, "graphics", lambda: computer.Graphics("x", False, 16, True))
    w = window(setup_done=False, stt_source="builtin", stt_local="cohere-2b")
    w.hub._set_status({"ok": False, "llm": False, "message": "", "clean": "none"})
    w.wait()
    assert w.find("One download first, 4.0 GB") and w.find("You can start after the first 0.5 GB. It runs on this computer, so nothing you say leaves it.")
    w.config.data.update(stt_local="cohere-nano", stt_coming="cohere-2b")
    w.hub._set_progress("cohere-nano", 0.5, "Downloading")
    w.wait()
    small, cleaner, large = localstt.MODELS["cohere-nano"]["mb"], locallm.MODELS[locallm.recommended()]["mb"], localstt.MODELS["cohere-2b"]["mb"]
    assert w.hub.setup["start"] == pytest.approx(small / (small + cleaner + large)) and w.hub.setup["tidy"] == pytest.approx((small + cleaner) / (small + cleaner + large))
    root = next(c for c in w.items() if c.property("steps") is not None)
    root.setProperty("since", root.property("since") - 59_000)  # nearly a minute ago
    w.hub._set_progress("cohere-nano", 0.6, "Downloading")
    w.wait()
    assert w.find("Downloading. You can start in about 4 minutes")  # and not when all of it is there
    w.hub._jobs = {}
    w.hub._set_progress("cohere-2b", 0.5, "Downloading")
    w.hub._set_status({"ok": True, "llm": True, "message": "", "clean": ""})
    w.wait()
    assert any(str(c.property("text")).startswith("A more accurate model comes") for c in w.items()) and w.find("Next").property("enabled") and w.complaints == []


def test_more_than_one_language(monkeypatch):
    """Whoever speaks two must get neither a model that knows only English, nor be tied to one of the two."""
    from sotto import computer, localstt
    monkeypatch.setattr(localstt, "available", lambda: [m for m in localstt.MODELS if not m.startswith("cohere")])
    monkeypatch.setattr(computer, "graphics", lambda: None)
    assert localstt.recommended("en") == "parakeet-en" and localstt.recommended(localstt.MORE) == "ribbon"
    assert not localstt.knows("parakeet-en", localstt.MORE) and localstt.knows("cohere-nano", localstt.MORE) and localstt.most_accurate(localstt.MORE) == "ribbon"


def test_choosing_more_than_one_language_on_the_first_page(window):
    from sotto import localstt
    w = window(setup_done=False, language="de").page(0)
    assert [x["label"] for x in w.hub.languages[-2:]] == ["More than one", "Another one"]
    w.hub.speak(localstt.MORE)
    assert (w.config["language"], w.hub.spoken) == ("", "more") and w.config["stt_local"] not in ("parakeet-en", "parakeet-small")
    w.hub.speak("de")
    assert w.config["language"] == "de"
