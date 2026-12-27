"""What keeps somebody from dictating although nothing is broken: that it's noticed, said once, and comes with the way out. Every system is a stand-in here."""
import json
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
from test_paste import desk  # noqa: F401
from test_silence import Mic

from sotto import engine, faults, locallm, localstt, microphones
from sotto.faults import Fault

REAL = faults._microphone  # conftest puts something else in its place
SAID = dict(raw="so this is what was said", text="So this is what was said.", polished=False, enter=False, plain="")


@pytest.fixture
def mic(monkeypatch):
    """What the system knows about the microphone. All is well at first."""
    m = SimpleNamespace(access="yes", none=False, off=False, shut=False, taken=False, on=[], opened=[])
    monkeypatch.setattr(faults, "_microphone", REAL)
    for name, do in (("access", lambda: m.access), ("none_there", lambda: m.none), ("off", lambda mic: m.off), ("shut_in", lambda mic: m.shut), ("taken", lambda: m.taken),
                     ("switch_on", lambda mic: m.on.append(mic)), ("open_settings", lambda: m.opened.append(1)), ("shared", lambda: False)):
        monkeypatch.setattr(microphones, name, do)
    return m


@pytest.fixture
def told(desk, monkeypatch):  # noqa: F811
    """The window with Faults, as in the app. Nothing waits."""
    w = desk
    monkeypatch.setattr(faults, "FIRST_S", 99)
    w.shown = []
    w.faults = faults.Faults(w.engine, w.hub, lambda: False, lambda: w.shown.append("window"), lambda: w.shown.append("quit"))
    w.faults._soon.setInterval(20)
    return w


# --- the microphone ------------------------------------------------------------------------------------------------

def test_each_reason_has_its_own_sentence_and_the_frequent_ones_come_first(mic, monkeypatch):
    why = lambda silent=True: getattr(faults.microphone("usb", "Headset", silent), "said", None)  # noqa: E731
    assert why() is None and why(False) is None
    mic.taken = True
    assert why() == "Another program has the microphone to itself" and why(False) is None
    mic.shut = True
    assert why() == why(False) == "The lid is closed, so the built-in microphone can't hear you"
    mic.off = True
    fault = faults.microphone("usb", "Headset")
    assert fault[:3] == ("Your microphone is muted", "Headset", "Unmute") and fault.goes_on
    mic.none = True
    assert why() == "This computer has no microphone" and why(False) == "Your microphone is muted"
    mic.access = "no"
    for mac, who in ((True, "macOS"), (False, "Windows")):
        monkeypatch.setattr(faults, "MAC", mac)
        fault = faults.microphone("usb")
        assert fault.said == f"{who} keeps the microphone from LibreWispr" and fault.button == "Open settings"
        fault.do()
    assert mic.opened == [1, 1]
    mic.access = ""
    assert why() == "macOS is asking whether LibreWispr may use the microphone" and not faults.microphone("usb").button


def test_unmuting_goes_on_with_what_is_being_said(window, mic, monkeypatch):
    w = window()
    monkeypatch.setattr(engine.audio, "open_source", lambda *_: Mic(("nothing", 1.2), ("voice", 9)))
    mic.off, e = True, w.engine
    e._on_key("down", time.monotonic())
    assert w.wait(lambda: e.quiet, 1.5) and e.trouble == ["Your microphone is muted", "Desk Microphone", "Unmute"]
    e.act()
    assert w.wait(lambda: mic.on, 1) and e.recorder, "the dictation isn't thrown away"
    assert w.wait(lambda: not e.quiet, 2), "and the message goes as soon as there is sound"
    e.cancel(silent=True)


def test_after_letting_go_it_says_the_same(window, mic, monkeypatch):
    w = window()
    monkeypatch.setattr(engine.audio, "open_source", lambda *_: Mic(("nothing", 9)))
    mic.off, e = True, w.engine
    e._on_key("down", time.monotonic())
    w.wait(seconds=0.8)
    e._on_key("up", time.monotonic())
    assert w.wait(lambda: e.notice == "Your microphone is muted", 2) and (e.detail, e.action) == ("Desk Microphone", "Unmute")
    e.act()
    assert w.wait(lambda: mic.on, 1)


def test_one_that_cant_even_be_opened(window, mic, monkeypatch):
    def none(*_):
        raise RuntimeError("Can't open the microphone")
    w, e = (w := window()), w.engine
    monkeypatch.setattr(engine.audio, "open_source", none)
    mic.none = True
    e._on_key("down", time.monotonic())
    assert w.wait(lambda: e.notice == "This computer has no microphone", 2) and e.action == "" and "headset" in e.detail
    mic.none, asked = False, []
    e.chooseMicrophone.connect(lambda: asked.append(1))
    e._on_key("down", time.monotonic())
    assert w.wait(lambda: e.notice == "Can't open the microphone", 2) and e.action == "Choose a microphone"
    e.act()
    assert asked == [1]


def test_nobody_waits_for_the_reason_while_the_microphone_works(window, mic, monkeypatch):
    w, asked = window(), []
    monkeypatch.setattr(faults, "_microphone", lambda *a: asked.append(a))
    monkeypatch.setattr(engine.audio, "open_source", lambda *_: Mic(("room", 0.2), ("voice", 9)))
    w.engine._on_key("down", time.monotonic())
    w.wait(seconds=1)
    w.engine.cancel(silent=True)
    assert not asked


def test_an_own_command_for_recording_is_left_alone(window, mic):
    w = window(mic_command=f"{sys.executable} -c 0")
    mic.off = True
    w.engine._on_key("down", time.monotonic())
    assert w.wait(lambda: w.engine.notice == "Can't open the microphone", 3)


# --- GNU/Linux -------------------------------------------------------------------------------------------------------

@pytest.fixture
def pactl(monkeypatch):
    if not sys.platform.startswith("linux"):
        pytest.skip("GNU/Linux only")
    from sotto.playing import linux
    source = {"name": "alsa_input.pci-1", "mute": False, "volume": {"front-left": {"value": 30000}, "front-right": {"value": 30000}}, "active_port": "analog-input-internal-mic",
              "ports": [{"name": "analog-input-internal-mic", "description": "Internal Microphone"}, {"name": "headset", "description": "Headset Microphone"}]}
    p = SimpleNamespace(source=source, there=[{"name": "speakers.monitor"}, source], did=[], linux=linux)

    def run(command, **_):
        said = "alsa_input.pci-1\n" if command[1] == "get-default-source" else json.dumps(p.there) if "list" in command else p.did.append(command[1:])
        return subprocess.CompletedProcess(command, 0, said or "")
    monkeypatch.setattr(subprocess, "run", run)
    return p


def test_muted_with_a_key_of_the_laptop(pactl):
    assert not microphones.off("") and not microphones.off("alsa_input.pci-1") and not microphones.off("gone")
    pactl.source["mute"] = True
    assert microphones.off("") and microphones.off("alsa_input.pci-1")
    microphones.switch_on("")
    assert pactl.did == [["set-source-mute", "alsa_input.pci-1", "0"]], "how loud it is stays as it was"
    pactl.source.update(mute=False, volume={"mono": {"value": 0}})
    assert microphones.off("")
    microphones.switch_on("")
    assert pactl.did[-1] == ["set-source-volume", "alsa_input.pci-1", "100%"]


def test_no_microphone_at_all(pactl, monkeypatch):
    assert not microphones.none_there()
    pactl.there.pop()
    assert microphones.none_there(), "what the speakers play isn't one"
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: 1 / 0)
    assert not microphones.none_there(), "whoever can't say claims nothing"


def test_a_laptop_with_its_lid_closed(pactl, monkeypatch):
    monkeypatch.setattr(pactl.linux, "lid_closed", lambda: True)
    assert microphones.shut_in("")
    pactl.source["active_port"] = "headset"
    assert not microphones.shut_in(""), "a headset with a plug is in the same sound card"
    pactl.source["active_port"] = "analog-input-internal-mic"
    monkeypatch.setattr(pactl.linux, "lid_closed", lambda: False)
    assert not microphones.shut_in("")


def test_another_program_has_it_to_itself(monkeypatch):
    class PortAudioError(Exception):
        pass

    def fail(*args):
        def open_():
            raise PortAudioError(*args)
        with pytest.raises(PortAudioError):
            microphones.begin(open_)
    monkeypatch.setattr(microphones, "renew", lambda: False)
    monkeypatch.setattr(microphones, "WINDOWS", True)
    fail("Error opening RawInputStream: Device unavailable", -9985)
    assert microphones.taken()
    fail("Error opening RawInputStream: Unanticipated host error", -9999, (0, 1, "Undefined external error"))
    assert not microphones.taken(), "that's how it looks when Windows doesn't allow it"
    fail("Error opening RawInputStream: Unanticipated host error", -9999, (0, 4, "The specified device is already in use"))
    assert microphones.taken()
    source = object()
    assert microphones.begin(lambda: source) is source and not microphones.taken()
    microphones.end(source)


# --- the message at the pill ---------------------------------------------------------------------------------------------

def test_a_fault_is_told_once_and_waits_for_its_turn(told):
    e = told.engine
    e.recorder = object()
    told.faults.tell("x", Fault("Something is in the way", "More about it", "Do it", lambda: told.shown.append("done")))
    told.wait(seconds=0.1)
    assert not e.notice, "never while somebody talks"
    e.recorder = None
    e.tell("Copied. Click a text box, then press Ctrl+V", "words")
    told.wait(seconds=0.1)
    assert e.notice.startswith("Copied"), "nor in the place of another message"
    e.dismiss()
    assert told.wait(lambda: e.notice == "Something is in the way", 1) and (e.detail, e.action) == ("More about it", "Do it")
    e.act()
    assert told.shown == ["done"] and e.state == "idle"
    told.faults.tell("x", Fault("Something is in the way"))
    assert not told.wait(lambda: e.notice, 0.1)


def test_what_is_over_by_then_isnt_told(told):
    e, still = told.engine, [True]
    e.recorder = object()
    told.faults.tell("x", Fault("Something is in the way"), lambda: bool(still))
    still.clear()
    e.recorder = None
    assert not told.wait(lambda: e.notice, 0.1) and not told.faults._waiting


def test_a_tap_and_nothing_happens(told, monkeypatch):
    e = told.engine

    def tap(seconds):
        told.faults._presses.clear()  # ten seconds later
        e._key.emit("down", time.monotonic())
        e._key.emit("up", time.monotonic())
        return told.wait(lambda: e.notice.startswith("Hold "), seconds)
    monkeypatch.setattr(microphones, "shared", lambda: False)
    monkeypatch.setattr(engine.audio, "open_source", lambda *_: Mic(("room", 99)))
    told.faults._wonders.setInterval(50)
    assert tap(5) and e.notice.endswith("for as long as you talk") and "press it twice" in e.detail
    e.dismiss()
    assert not tap(0.8), "once is enough"


def test_whoever_plays_with_the_key_isnt_told_how_it_works(told, monkeypatch):
    e = told.engine
    monkeypatch.setattr(microphones, "shared", lambda: False)
    monkeypatch.setattr(engine.audio, "open_source", lambda *_: Mic(("room", 99)))
    told.faults._wonders.setInterval(600)
    for held, between in ((0.02, 0.02), (0.02, 0.5), (0.02, 0.45), (0.4, 0.1), (0.4, 0.3)):  # as fast as it goes, one tap after the other, and held without a word
        e._key.emit("down", time.monotonic())
        told.wait(seconds=held)
        e._key.emit("up", time.monotonic())
        told.wait(seconds=between)
    if e.recorder:
        e.cancel(silent=True)
    assert not told.wait(lambda: e.notice.startswith("Hold "), 1.2)


@pytest.mark.parametrize("why", ["knows how it works", "first run", "the pill was away"])
def test_whoever_doesnt_wonder_isnt_told(told, why):
    e = told.engine
    if why == "knows how it works":
        told.store.add("word " * 200, "word " * 200, "", 3, 500, True, True)
    told.config.data["setup_done"] = why != "first run"
    told.faults._wonders.setInterval(10)
    e.tapped.emit() if why != "the pill was away" else (e._hidden.start(), e._tapped())
    assert not told.wait(lambda: e.notice.startswith("Hold "), 0.1)


def test_a_key_held_for_a_moment_without_a_word_counts_too(told):
    s = told.engine._new_session(told.desk.front)
    s.talked, s.seconds = False, 0.7
    told.engine.pending.append(s)
    told.faults._wonders.setInterval(10)
    told.engine._done.emit(s, {**SAID, "raw": "", "text": ""})
    assert told.wait(lambda: told.engine.notice.startswith("Hold "), 0.5)


# --- the dictation key on a Mac -------------------------------------------------------------------------------------------

def test_the_permission_is_missing_while_the_window_is_closed(told, monkeypatch):
    monkeypatch.setattr(faults, "MAC", True)
    monkeypatch.setattr(faults, "misplaced", lambda: False)
    e, status = told.engine, {"ok": True, "message": "", "llm": True, "clean": ""}
    told.hub._set_status({**status, "permission": "Let LibreWispr notice your dictation key."})
    assert e.notice == "macOS keeps your dictation key from LibreWispr" and e.action == "Show me"
    e.act()
    assert told.shown == ["window"]
    told.hub._set_status({**status, "permission": "Let LibreWispr notice your dictation key, once more."})
    assert not e.notice
    told.hub._set_status({**status, "permission": ""})
    told.hub._set_status({**status, "permission": "Let LibreWispr notice your dictation key."})
    assert e.notice, "but it was allowed in between, so this is new"
    e.dismiss()
    told.faults._told.clear()
    told.faults._window = lambda: True
    told.hub._set_status({**status, "permission": "Let LibreWispr."})
    assert not told.wait(lambda: e.notice, 0.1), "the open window says it already"


def test_another_program_keeps_the_keyboard(told, monkeypatch):
    e, looks = told.engine, faults.SECURE_S // faults.LOOK_S
    why = ["secure"]
    monkeypatch.setattr(e.keys, "deaf", lambda: why[0], raising=False)
    monkeypatch.setitem(faults.HOTKEYS, "Alt_R", "Right Option")
    told.config.data["hotkey"] = "F5"
    for _ in range(looks - 1):
        told.faults.look()
    why[0] = ""
    told.faults.look()
    why[0] = "secure"
    for _ in range(looks - 1):
        told.faults.look()
    assert not e.notice, "a password that is being typed is no reason to say anything"
    told.desk.front = {**told.desk.front, "class": "Terminal"}
    told.faults.look()
    assert e.notice == "The key F5 doesn't reach LibreWispr" and "Secure Keyboard Entry" in e.detail and "in Terminal" in e.detail and e.action == "Use Right Option"
    e.act()
    assert told.config["hotkey"] == "Alt_R"


def test_opened_from_the_disk_image(told, monkeypatch):
    opened = []
    monkeypatch.setattr(faults, "misplaced", lambda: True)
    monkeypatch.setattr(faults.subprocess, "Popen", lambda command, **_: opened.append(command))
    told.faults._at_first()
    assert told.engine.notice == "LibreWispr has to be in your Applications folder"
    told.engine.act()
    assert opened == [["open", "/Applications"], ["open", "/Volumes/LibreWispr"]] and told.shown == ["quit"]


# --- what came of a dictation --------------------------------------------------------------------------------------------

def write(w, **result):
    s = w.engine._new_session(w.desk.front)
    w.engine.wrote.emit(s, {**SAID, **result})
    return w.engine.notice


def test_the_clean_up_is_away(told, monkeypatch):
    told.config.data.update({"cleanup": True, "llm_source": "server", "llm_url": "http://127.0.0.1:9/v1", "llm_model": "x"})
    monkeypatch.setattr(told.client, "_built_in", lambda: "")
    told.hub._server = {"ok": True, "message": "", "llm": False, "clean": ""}
    assert not write(told), "it isn't known yet"
    told.hub._server["clean"] = "Can't reach it"
    assert not write(told, polished=True) and not write(told, edit=True) and not write(told, raw="")
    assert write(told) == "The clean-up server can't be reached" and "simple rules" in told.engine.detail and told.engine.action == "Open Models"
    asked = []
    told.engine.wantsModels.connect(lambda: asked.append(1))
    told.engine.act()
    assert asked == [1] and not write(told), "not with every dictation"
    told.hub._server["clean"] = "It rejected the API key"
    assert write(told) == "The clean-up service doesn't accept your API key"
    told.engine.dismiss()
    told.config.data["cleanup"] = False
    told.faults._told.clear()
    assert not write(told), "whoever has switched it off knows"


def test_a_model_on_this_computer_that_doesnt_start(told, monkeypatch):
    told.config.data.update({"cleanup": True, "llm_source": "builtin"})
    monkeypatch.setattr(told.client, "_built_in", lambda: "text-edit-2b")
    assert not write(told), "one text that wasn't good enough is no fault"
    told.client.local_llm.stuck = "blocked"
    assert write(told) == "The clean-up model doesn't start" and "virus scanner" in told.engine.detail


@pytest.mark.parametrize("words, language", [
    ("ich habe das noch nicht gesehen aber wir können es morgen mit den anderen besprechen wenn du da bist", "de"),
    ("no sé si es la mejor idea pero podemos hablar de eso con los demás cuando llegue el lunes", "es"),
    ("je ne sais pas si c'est une bonne idée mais nous pouvons en parler avec les autres", "fr"),
    ("I don't know whether that is a good idea but we can talk about it with the others when I am back in the office", ""),
    ("The Stadt is also the starting point of the tour through the old town and we will meet there", ""),
    ("Die Hard is on at the cinema and I want to go with Hans and Maria", ""),
    ("yes", ""), ("", ""),
    ("我觉得这个想法很好我们明天可以和大家一起讨论一下", "zh"), ("We met at 東京 and it was very good for all of us", "")])
def test_which_language_was_spoken(words, language):
    assert faults.foreign(words, "en") == language


def test_english_is_noticed_when_another_language_is_set():
    assert faults.foreign("I don't know whether that is a good idea but we can talk about it with the others", "de") == "en"
    assert faults.foreign("ich weiß nicht ob das eine gute Idee ist aber wir können mit den anderen darüber reden", "de") == ""


def test_the_language_that_is_set_isnt_the_one_that_is_spoken(told):
    german = "ich habe das noch nicht gesehen aber wir können es morgen mit den anderen besprechen wenn du da bist"
    told.config.data.update({"language": "en", "stt_source": "builtin", "stt_local": "cohere"})
    assert not write(told, raw=german), "somebody may have quoted something"
    assert not write(told, raw="genau"), "too short to tell"
    assert write(told, raw=german) == "That sounded like German, and LibreWispr is set to English" and told.engine.action == "Listen for both"
    told.engine.act()
    assert told.config["language"] == ""
    told.faults._told.clear()
    assert not write(told, raw=german) and not write(told, raw=german), "now it's worked out from the sound"
    told.config.data.update({"language": "en", "stt_local": "ribbon"})
    assert not write(told, raw=german) and not write(told, raw=german), "that model doesn't care what is set"


def test_the_words_could_not_go_into_that_program(told, monkeypatch):
    """An app of an administrator on Windows takes no keys from others. "Click a text box" was the wrong advice."""
    e = told.engine
    monkeypatch.setattr(engine, "NOBODY_S", 0.2)
    told.desk.refuses = lambda target: "That program runs as administrator, and Windows lets nobody type into it"
    told.desk.paste = lambda target: None
    e.paste_text("These words.")
    assert told.wait(lambda: e.notice, 3) and e.notice == f"That program runs as administrator, and Windows lets nobody type into it. Copied, so press {engine.PASTE}" and e.detail == "These words."


# --- the models ------------------------------------------------------------------------------------------------------------

def test_a_virus_scanner_took_the_engine_away(told, monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(told.hub, "downloadModel", asked.append)
    monkeypatch.setattr(locallm, "root", lambda: tmp_path)
    monkeypatch.setattr(locallm, "_engine", lambda since=0: None)
    told.faults._at_first()
    assert not told.engine.notice, "nothing was downloaded yet"
    name = next(iter(locallm.MODELS))
    locallm._file(name).write_bytes(b"x")
    told.faults._at_first()
    assert told.engine.notice == "The program that runs the models has disappeared" and told.engine.action == "Download it again"
    told.engine.act()
    assert asked == [name]


def test_a_download_says_when_there_is_no_way_to_the_server(monkeypatch, tmp_path):
    import httpx
    for error, said in ((httpx.ConnectError("no"), "Can't reach huggingface.co. Is this computer online? Some company networks block it"), (httpx.ReadTimeout("no"), "The download was interrupted. Try again to carry on")):
        def stream(*a, error=error, **k):
            raise error
        monkeypatch.setattr(localstt.httpx, "stream", stream)
        with pytest.raises(localstt.DownloadError) as e:
            localstt._fetch("https://huggingface.co/x/model.bin", tmp_path / "model.bin", "", lambda n: None, lambda: False)
        assert str(e.value) == said


# --- a report about a problem ----------------------------------------------------------------------------------------------

def test_a_report_names_what_is_in_the_way(told, mic, monkeypatch):
    from sotto import report
    line = lambda: next((r for r in report.put_together(told.hub, []).splitlines() if r.startswith("In the way")), "")  # noqa: E731
    monkeypatch.setattr(locallm, "robbed", lambda: "")
    assert not line()
    mic.off = True
    monkeypatch.setattr(told.engine.keys, "deaf", lambda: "secure", raising=False)
    monkeypatch.setattr(locallm, "robbed", lambda: "text-edit-2b")
    assert line() == "In the way right now: another program keeps the keyboard to itself; Your microphone is muted; the engine for the models is missing"
