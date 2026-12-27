"""What keeps somebody from dictating although nothing is broken: a permission, a microphone, another program. Each is said once, when it matters, in one sentence and with the way out.

A message comes only if somebody can do something about it. Why a microphone gives nothing is looked up once it does, and not before, so a dictation that works never waits for any of this."""
from __future__ import annotations

import subprocess
import threading
from collections.abc import Callable
from typing import NamedTuple

from PySide6.QtCore import QObject, QTimer

from . import locallm, localstt, microphones
from .debug import log
from .desktop import HOTKEYS
from .memory import COMMON, language, plain
from .system import MAC

LOOK_S = 2        # between two looks at whether the dictation key still gets through. Only on a Mac, where others can take it
SECURE_S = 10     # a password is typed sooner than that
FIRST_S = 3       # after the start: the window comes first
STAYS_S = 20      # it's said only once, so there has to be time to see it
NEW_WORDS = 100   # whoever has said this many knows how the key works
ALONE_S, WONDERS_S = 10, 1  # somebody who has pressed it once in so long, and hasn't again after that, wonders. Whoever presses it again and again is only playing with it
FOREIGN = 6       # little words that a text in another language has to have, three times as many as of the one that is set
BASIC = "For now, your words are only tidied by simple rules."


class Fault(NamedTuple):
    said: str
    detail: str = ""
    button: str = ""
    do: Callable[[], None] | None = None  # None: choose another microphone
    goes_on: bool = False  # with the button, the dictation that is under way is saved


def microphone(mic: str, name: str = "", silent: bool = True) -> Fault | None:
    """Why this microphone gives nothing, or (not `silent`) nobody can be heard with it. None if the system doesn't say. This can take a moment, so not in the interface's own thread."""
    if fault := _microphone(mic, name, silent):
        log("microphone:", fault.said)
    return fault


def _microphone(mic: str, name: str, silent: bool) -> Fault | None:
    allowed, choose = microphones.access(), "Choose a microphone"
    if not allowed:
        return Fault("macOS is asking whether LibreWispr may use the microphone", "Allow it, then dictate once more.")
    if allowed == "no":
        return Fault("macOS keeps the microphone from LibreWispr", "Switch LibreWispr on in the list there.", "Open settings", microphones.open_settings) if MAC else \
            Fault("Windows keeps the microphone from LibreWispr", "Turn on \u201cLet desktop apps access your microphone\u201d there, and what is above it.", "Open settings", microphones.open_settings)
    if silent and microphones.none_there():
        return Fault("This computer has no microphone", "Connect one, such as a headset. LibreWispr finds it by itself.")
    if microphones.off(mic):
        return Fault("Your microphone is muted", name, "Unmute", lambda: threading.Thread(target=microphones.switch_on, args=(mic,), daemon=True).start(), goes_on=True)
    if microphones.shut_in(mic):
        return Fault("The lid is closed, so the built-in microphone can't hear you", "Open it, or use another microphone.", choose)
    if silent and microphones.taken():
        return Fault("Another program has the microphone to itself", "Close it there, or use another microphone.", choose)
    return None


def cleaner(client, clean: str) -> Fault | None:
    """Why texts come as they were said although there is a clean-up. `clean`: what Client.check() said about it."""
    c = client.config
    if not c["cleanup"] or client.polisher == "server" and not client.lacks_model:
        return None
    if c["llm_source"] == "server" and client.lacks_model:
        return Fault("Your clean-up server doesn't have this model any more", f"Choose another one. {'Until then, this computer tidies up.' if client.polisher == 'builtin' else BASIC}")
    if c["llm_source"] == "server" and not client.polisher:
        if not client.has_server_llm or clean in ("", "none", "off"):
            return None
        return Fault({"Can't reach it": "The clean-up server can't be reached", "It rejected the API key": "The clean-up service doesn't accept your API key",
                      "unloaded": "The clean-up model isn't loaded on your server"}.get(clean, "The clean-up server isn't ready"), BASIC)
    if client.polisher == "builtin" and client.local_llm.stuck:
        return Fault(f"The clean-up model doesn't {'answer' if client.local_llm.stuck == 'silent' else 'start'}", f"{'Windows or a virus scanner keeps it from running. ' if client.local_llm.stuck == 'blocked' else ''}{BASIC}")
    return None


def listener(client) -> Fault | None:
    """Why this computer has listened although a server was chosen for that."""
    return Fault(client.stood_in, "This computer listens by itself until your server does.") if client.config["stt_source"] == "server" and client.stood_in else None


def foreign(words: str, wanted: str) -> str:
    """The language of a text if it's clearly another than the one that is set, else ""."""
    said = plain(words[:2000]).split()
    if len(signs := [w for w in said if w >= "\u3040"]) > len(said) / 2:  # Chinese, Japanese and Korean, a sign or two for each word
        return other if len(signs) >= 2 * FOREIGN and (other := language(" ".join(signs))) != wanted and wanted in COMMON else ""
    count = {lang: sum(w in small for w in said) for lang, small in COMMON.items()}
    other = max((lang for lang in count if lang != wanted), key=count.get)
    return other if count[other] >= FOREIGN and count[other] >= 3 * count.get(wanted, 0) else ""


class Faults(QObject):
    """Notices what goes wrong around LibreWispr, and says it at the pill: each thing once, and never while somebody dictates or another message is there."""

    def __init__(self, engine, hub, window: Callable[[], bool] = lambda: False, show: Callable[[], None] = lambda: None, leave: Callable[[], None] = lambda: None):
        """`window`: is LibreWispr's window open? It says some of this itself. `show` opens it, `leave` quits."""
        super().__init__(engine)
        self.engine, self.hub, self.config, self._window, self._show, self._leave = engine, hub, engine.config, window, show, leave
        self._told: set[str] = set()
        self._waiting: list[tuple[Fault, Callable[[], bool]]] = []
        self._secure = 0   # looks in a row at which the keyboard belonged to another program
        self._other = ""   # the language of the last dictation, if it's another than the one that is set
        self._soon = QTimer(self, interval=1000)
        self._soon.timeout.connect(self._say)
        self._look = QTimer(self, interval=LOOK_S * 1000)
        self._look.timeout.connect(self.look)
        if MAC:
            self._look.start()
        self._presses: list[float] = []  # when the dictation key went down lately
        self._wonders = QTimer(self, interval=round(WONDERS_S * 1000), singleShot=True)
        self._wonders.timeout.connect(self._hint)
        engine._key.connect(self._pressed)
        engine.tapped.connect(self._tapped)
        engine.wrote.connect(self._wrote)
        engine.guarded.connect(lambda: self.tell("the clipboard can't be read", Fault("macOS doesn't let LibreWispr read what you've copied", "So it leaves that alone and types key by key, which is slower. Allow it under "
                                                 "System Settings > Privacy & Security > Paste from Other Apps.", "Open settings", ask_for_clipboard_page)))
        hub.statusChanged.connect(self._permission)
        QTimer.singleShot(FIRST_S * 1000, self._at_first)

    def tell(self, what: str, fault: Fault, still: Callable[[], bool] = lambda: True) -> None:
        """`what`: its name, because each is told once. `still`: is it so when its turn comes?"""
        if what not in self._told:
            self._told.add(what)
            log("fault:", what)
            self.now(fault, still)

    def now(self, fault: Fault, still: Callable[[], bool] = lambda: True) -> None:
        """Whether it was told before is somebody else's business."""
        self._waiting.append((fault, still))
        self._say()

    def _say(self) -> None:
        self._waiting = [w for w in self._waiting if w[1]()]
        e = self.engine
        if self._waiting and e.state == "idle" and not e.recorder and not e.working:
            fault, _ = self._waiting.pop(0)
            e.offer(fault.said, fault.button, fault.do or e.chooseMicrophone.emit, fault.detail, STAYS_S)
        self._soon.start() if self._waiting else self._soon.stop()

    # --- the dictation key --------------------------------------------------------------------------------
    def _at_first(self) -> None:
        if misplaced():
            self.tell("not in Applications", Fault("LibreWispr has to be in your Applications folder", "Where it is now, macOS forgets what you allow. Drag it there, then open it again.", "Quit and show me", self._move))
        self._permission()
        self._robbed()

    def _robbed(self) -> None:
        """The engine for the models is a program of its own, and one that virus scanners don't know."""
        if name := locallm.robbed():
            self.tell("the engine is gone", Fault("The program that runs the models has disappeared", "A virus scanner may have removed it. If so, allow it there first.", "Download it again", lambda: self.hub.downloadModel(name)),
                      lambda: bool(locallm.robbed()))

    def _move(self) -> None:
        for place in ("/Applications", "/Volumes/LibreWispr"):  # what was opened last is in front
            subprocess.Popen(["open", place], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self._leave()

    def _permission(self) -> None:
        """The window says how to give it. But who starts LibreWispr with the computer doesn't see that."""
        if MAC and self.hub.permission and self.config["setup_done"] and not misplaced():
            self.tell("the key isn't allowed", Fault("macOS keeps your dictation key from LibreWispr", "", "Show me", self._show), lambda: bool(self.hub.permission) and not self._window())
        elif not self.hub.permission:
            self._told.discard("the key isn't allowed")  # should it be taken away once more
        if not self.hub.server["ok"] or self.hub.server.get("clean") == "none":
            self._robbed()

    def look(self) -> None:
        why = self.engine.keys.deaf() if hasattr(self.engine.keys, "deaf") else ""
        if why == "taken" and not self.hub.permission:
            self.hub.checkServer()  # which also looks at the permission
        self._secure = self._secure + 1 if why == "secure" else 0
        if self._secure * LOOK_S >= SECURE_S:
            key, front = HOTKEYS.get(self.config["hotkey"], ""), (self.engine.desktop.focused() or {}).get("class", "")
            detail = f"\u201cSecure Keyboard Entry\u201d is on in {front}. Switch it off in its menu, or use another key." if front in ("Terminal", "iTerm2", "Ghostty") else \
                "Another program keeps the keyboard to itself, as for a password. Some keys work all the same."
            self.tell("secure input", Fault(f"The key {key} doesn't reach LibreWispr", detail, f"Use {HOTKEYS['Alt_R']}", lambda: self.hub.set("hotkey", "Alt_R")), lambda: self.engine.keys.deaf() == "secure")

    def _pressed(self, what: str, at: float) -> None:
        if what == "down":
            self._presses = [t for t in self._presses if at - t < ALONE_S] + [at]
            self._wonders.stop()

    def _tapped(self) -> None:
        """Somebody pressed the key for a moment only, and nothing was typed."""
        if len(self._presses) < 2:
            self._wonders.start()

    def _hint(self) -> None:
        if (self.config["setup_done"] or self.hub.tries.on) and not self.engine.rehearsing and "tapped" not in self._told and self.engine.store.words_said() < NEW_WORDS:
            self.tell("tapped", Fault(f"Hold {self.engine.hotkeyLabel} for as long as you talk", "Or press it twice, and you can let go of it."))

    # --- what came of a dictation -------------------------------------------------------------------------
    def _wrote(self, session, result: dict) -> None:
        """It's typed and written down, so nobody waits for this."""
        if result.get("edit") or session.as_heard or not result["raw"].strip():
            return
        if fault := listener(self.engine.client):
            self.tell("the speech server", fault._replace(button="Open Models", do=self.engine.wantsModels.emit))
        else:
            self._told.discard("the speech server")  # should it go away once more
        if (not result["polished"] or self.engine.client.lacks_model) and (fault := cleaner(self.engine.client, self.hub.server.get("clean", ""))):
            self.tell(fault.said, fault._replace(button="Open Models", do=self.engine.wantsModels.emit))
        c = self.config
        if c["language"] and (c["stt_source"] == "server" or c["stt_local"].startswith("cohere")):
            other, names = foreign(result["raw"], c["language"]), localstt.LANGUAGES
            if not other and len(result["raw"].split()) < 2 * FOREIGN:
                return  # too short to tell
            before, self._other = self._other, other
            if other and other == before:
                self.tell("another language", Fault(f"That sounded like {names[other]}, and LibreWispr is set to {names[c['language']]}", "Some words can come out wrong that way.", "Listen for both",
                                                    lambda: self.hub.set("language", "")))


def ask_for_clipboard_page() -> None:
    subprocess.Popen(["open", "x-apple.systempreferences:com.apple.preference.security"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def misplaced() -> bool:
    if not MAC:
        return False
    from .desktop.macos import misplaced
    return misplaced()


def states(engine, server: dict) -> list[str]:
    """For a report about a problem: what of all this is so right now. It names no program and no microphone."""
    out, mic = [], microphones.likely(microphones.order(engine.config))
    why = engine.keys.deaf() if hasattr(engine.keys, "deaf") else ""
    if why:
        out.append({"taken": "the system has taken the dictation key away", "secure": "another program keeps the keyboard to itself"}.get(why, "the dictation key isn't being watched"))
    if misplaced():
        out.append("not in the Applications folder")
    if not engine.config["mic_command"] and (fault := microphone(mic)):
        out.append(fault.said)
    if fault := cleaner(engine.client, server.get("clean", "")):
        out.append(fault.said)
    if locallm.robbed():
        out.append("the engine for the models is missing")
    return out
