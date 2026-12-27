"""Something doesn't work, and somebody wants to tell us. This puts together what is needed to find out why: what kind of computer it is, which models it uses, the settings that were
changed, and what LibreWispr did last (debug.py). LibreWispr sends none of it. Whoever it's about sees the whole text first and can change it, and then copies it, saves it, or opens
GitHub's form for a new problem.

Nothing personal may ever be in it. So nothing goes in because it looks harmless: a setting is only shown if it's a switch, a number, or one of the words that LibreWispr itself offers. Of
all others, also those that are added later, it says that they are set and not what to. tests/test_report.py puts an unmistakable word into every place where something personal can be."""
from __future__ import annotations

import os
import platform
import re
import shutil
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path
from urllib.parse import quote, urlencode

from PySide6.QtCore import Property, QObject, QStandardPaths, QUrl, Signal, Slot, qVersion
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QFileDialog

from . import __version__, computer, debug, faults, locallm, localstt, microphones, providers, redo, replace, sounds, writer
from .config import DATA_DIR, DEFAULTS
from .desktop import BUTTONS, HOTKEYS
from .system import FROZEN, LINUX, MAC, WINDOWS, memory_gb

FORM = "https://github.com/librewispr-org/librewispr-app/issues/new"
LONGEST = 2000  # letters of an address. Windows hands no more than 2083 on to the browser, and a report has four times as many, so that goes by the clipboard
BELOW = "It says so at the top of the report, in the last box."
LETTERS = tuple("abcdefghijklmnopqrstuvwxyz")
# What a setting may be, if it isn't a switch or a number.
KNOWN = {"stt_source": ("builtin", "server"), "llm_source": ("builtin", "server"), "stt_local": localstt.MODELS, "stt_coming": localstt.MODELS, "llm_local": locallm.MODELS,
         "notes_model": locallm.NOTES_MODELS, "language": localstt.LANGUAGES, "hotkey": HOTKEYS, "mouse": BUTTONS, "sound": sounds.CHOICES, "notes_kind": writer.KINDS, "theme": ("light", "dark"),
         "updates": ("yes", "no"), "ask_key": ("m", "a"), **dict.fromkeys(("notes_key", "fix_key", "hide_key", "rewrite_key"), LETTERS)}
# Those that say nothing about a problem, or are in the report in another way.
LEFT_OUT = {"name", "measured", "setup_done", "setup_at", "setup_seen", "stt_local", "llm_local", "stt_coming", "coming", "dictionary_seen", "updates_seen", "tidied", "night_seen", "hide_told", "calls_asked", "capture_known"}


def _system() -> str:
    if WINDOWS:
        v = sys.getwindowsversion()
        return f"Windows {11 if v.build >= 22000 else 10} (build {v.build})"
    if MAC:
        return f"macOS {platform.mac_ver()[0]}"
    name = "GNU/Linux"
    with suppress(OSError):
        name = platform.freedesktop_os_release().get("PRETTY_NAME", name)
    kernel = re.match(r"[\d.]*\d", platform.release())  # who builds their own may have put a name after it
    return f"{name} (kernel {kernel[0]})" if kernel else name


def _desktop() -> str:
    if not LINUX:
        return ""
    words = [os.environ.get(v, "") for v in ("XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP")]
    return ", ".join(w for w in words if re.fullmatch(r"[\w:.+-]{1,40}", w))


def _installed() -> str:
    how = replace.way()
    return {"windows": "installer", "mac": "Mac app", "deb": ".deb", "appimage": "AppImage"}.get(how.kind, "") if how else "" if FROZEN else "from source"


def _where(url: str) -> str:
    return "a server on this computer or in its network" if providers.is_local(url) else "a server on the internet"


def _models(client) -> list[str]:
    """What listens, what tidies up and what writes, and whether each is in memory right now."""
    c = client.config

    def about(name: str, kind, runs: bool, on_processor: bool | None) -> str:
        label = {**localstt.MODELS, **locallm.MODELS, **locallm.NOTES_MODELS}.get(name, {}).get("label", "none")
        return label + ("" if label == "none" else ", not downloaded" if not kind.installed(name) else ", not in memory now" if not runs else
                        ", in memory" if on_processor is None else f", in memory, on the {'processor' if on_processor else 'graphics chip'}")
    big = c["stt_local"] in locallm._SPEECH
    speech = _where(c["stt_url"]) if c["stt_source"] == "server" else about(c["stt_local"], localstt, client.local.has(c["stt_local"]), client.local.on_processor if big else None)
    if c["stt_coming"] in localstt.MODELS:
        speech += f". {localstt.MODELS[c['stt_coming']]['label']} is on its way"
    if not c["cleanup"]:
        clean = "off"
    elif c["llm_source"] == "server":
        clean = _where(c["llm_url"]) + (", ready" if client.llm_ready else ", not ready")
    else:
        clean = about(c["llm_local"], locallm, client.local_llm.running, client.local_llm.on_processor)
    writes = locallm.for_notes(c["notes_model"])
    return [f"Speech: {speech}", f"Clean-up: {clean}", f"Notes: {about(writes, locallm, client.local_big.running, client.local_big.on_processor)}"]


def _times(kept) -> str:
    """What best.py has measured here."""
    out = []
    with suppress(AttributeError, TypeError, KeyError):  # the settings can be edited by hand
        for name, t in kept.get("models", {}).items():
            if name in computer.USUAL and isinstance(t["ms"], int):
                out.append(f"{name} {f'{t['ms']} ms' if t['ms'] else 'does not work'}{' on the processor' if t['processor'] else ''}")
    return ", ".join(out)


def _sound(config, there: list[dict]) -> str:
    """Which microphone, without what it's called: "Anna's headphones"."""
    wanted, here = microphones.order(config), [m["value"] for m in there]
    at = next((i for i, m in enumerate(wanted) if m in here), -1)
    out = ["a command of the user's" if config["mic_command"] else "the system's default" if not wanted else f"number {at + 1} of the {len(wanted)} chosen" if at >= 0 else "none of the chosen ones is here, so the system's default",
           f"{len(here) - 1} connected"]
    with suppress(Exception):
        out += ["wireless"] * microphones.wireless(wanted[at] if at >= 0 else "")
    with suppress(Exception):
        if not LINUX:
            import sounddevice as sd
            out.append(str(sd.query_hostapis(sd.default.hostapi)["name"]))
        else:
            out.append(next((p for p in ("parecord", "pw-record") if shutil.which(p)), "no recorder"))
    return ", ".join(out)


def _rewrites(entries: list) -> str:
    """Which of the ready ones are there. Of those that somebody has written or changed only how many: what they say is personal."""
    ready = [r["id"] for r in entries if isinstance(r, dict) and set(r) == {"id"} and isinstance(r["id"], str) and r["id"] in redo.READY]
    return f"rewrites: {', '.join(ready) or 'no ready one'}" + (f" and {len(entries) - len(ready)} own" if len(entries) > len(ready) else "")


def _changed(config) -> str:
    """The settings that aren't as they were at the very beginning."""
    out = []
    for key, was in DEFAULTS.items():
        value = config[key]
        if key in LEFT_OUT or value == was:
            continue
        if key == "rewrites":
            out.append(_rewrites(value))
        elif isinstance(was, bool):
            out.append(f"{key} {'on' if value else 'off'}")
        elif isinstance(was, (int, float)) and isinstance(value, (int, float)):
            out.append(f"{key} {value}")
        else:
            out.append(f"{key} {value}" if isinstance(value, str) and value in KNOWN.get(key, ()) else f"{key} set" if value else f"{key} empty")
    return ", ".join(out)


def put_together(hub, screens: list[str]) -> str:
    """All of it, as text. `screens`: only the interface's own thread may ask for them."""
    client, config, engine, chip = hub.client, hub.config, hub.engine, computer.graphics()
    seen, disk = time.monotonic() - engine.last_input, ""
    with suppress(OSError):
        disk = f", {shutil.disk_usage(DATA_DIR).free / 1e9:.0f} GB free on the disk"
    rows = [f"LibreWispr {__version__} ({', '.join(filter(None, (_installed(), f'Python {platform.python_version()}', f'Qt {qVersion()}')))})",
            f"System: {', '.join(filter(None, (_system(), platform.machine(), _desktop())))}",
            f"Screens: {'; '.join(screens)}",
            f"Computer: {os.cpu_count()} threads, {memory_gb():.0f} GB of memory{disk}",
            f"Graphics chip: {f'{chip.name}, ' + (f'{chip.gb:.0f} GB of its own' if chip.own else 'shares the memory') + ('' if chip.good else ', not used for models') if chip else 'none that can be used'}",
            *_models(client)]
    if times := _times(config["measured"]):
        rows.append(f"Measured: {times}")
    rows += [f"Microphone: {_sound(config, hub._mics)}",
             f"Dictation key: {HOTKEYS.get(config['hotkey'], 'unknown')}. A key or a click was last noticed {seen:.0f} s ago",
             f"State: {debug.own(hub._server['message']) if not hub._server['ok'] else 'ready'}"]
    if hub._permission:
        rows.append(f"Not allowed yet: {debug.own(hub._permission)}")
    with suppress(Exception):
        if wrong := faults.states(engine, hub._server):
            rows.append(f"In the way right now: {'; '.join(wrong)}")
    rows += [f"Changed settings: {_changed(config) or 'none'}", f"What happened last, in seconds since the start (now {debug.now().strip()}):", *(_safe(line) for line in debug.lately())]
    return "\n".join(rows)


_PLACES = re.compile(r"\S*(?:://|@|[/\\](?:home|Users)[/\\])\S*", re.I)


def _safe(line: str) -> str:
    """Nothing of the kind is ever noted. Should a later version slip up, addresses and folders still don't get out."""
    return _PLACES.sub("…", line)


def address(what: str, about: str) -> str:
    """GitHub's form, with its short boxes filled in. Only with what is still in the text, as it was read and changed."""
    rows = about.splitlines()
    fields = {"version": ", ".join(r for r in rows if r.startswith(("LibreWispr ", "System: "))), "models": ". ".join(r for r in rows if r.startswith(("Speech: ", "Clean-up: ")))}
    for said in (what.strip(), BELOW if what.strip() else ""):
        url = f"{FORM}?{urlencode({'template': 'bug.yml', 'what': said, **fields}, quote_via=quote)}"
        if len(url) <= LONGEST:
            return url
    return f"{FORM}?template=bug.yml"


class Report(QObject):
    """The page "Report a problem"."""
    changed = Signal()
    wrote = Signal()
    _done = Signal(str)

    def __init__(self, hub):
        super().__init__(hub)
        self.hub, self._text, self._what, self._given = hub, "", "", ""
        self._done.connect(self._show)

    text = Property(str, lambda s: s._text, notify=changed)

    def _write(self, said: str) -> None:
        self._what = said
        self.wrote.emit()
    what = Property(str, lambda s: s._what, _write, notify=wrote)  # what somebody has written stays until LibreWispr is closed
    unsaved = Property(bool, lambda s: s._what.strip() not in ("", s._given), notify=wrote)  # and no update does that before it was copied, saved or taken to GitHub

    def _gave(self, what: str) -> None:
        self._given = what.strip()
        self.wrote.emit()

    @Slot()
    def forget(self) -> None:
        self._write("")

    @Slot()
    def begin(self) -> None:
        """What is true at this moment. Looking at the microphones and the disk can take one."""
        self._text = ""
        self.changed.emit()
        screens = [f"{s.geometry().width()} x {s.geometry().height()} at {s.devicePixelRatio() * 100:.0f} %" for s in QGuiApplication.screens()]
        threading.Thread(target=lambda: self._done.emit(put_together(self.hub, screens)), name="sotto-report", daemon=True).start()

    def _show(self, text: str) -> None:
        self._text = text
        self.changed.emit()

    @staticmethod
    def _whole(what: str, about: str) -> str:
        return "\n\n".join(filter(None, (what.strip(), about.strip()))) + "\n"

    @Slot(str, str)
    def copy(self, what: str, about: str) -> None:
        self.hub.copy(self._whole(what, about))
        self._gave(what)

    @Slot(str, str, result=bool)
    def save(self, what: str, about: str) -> bool:
        start = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)) / "LibreWispr report.txt"
        path, _ = QFileDialog.getSaveFileName(None, "Save the report", str(start), "Text (*.txt)")
        if path:
            try:
                Path(path).write_text(self._whole(what, about), encoding="utf-8")
                self.hub.toast.emit("Saved")
                self._gave(what)
                return True
            except OSError as e:
                self.hub.toast.emit(e.strerror or "Couldn't save there")
        return False

    @Slot(str, str)
    def open(self, what: str, about: str) -> None:
        """The text goes along on the clipboard. GitHub gets nothing but the address, and publishes nothing before a click there."""
        self.copy(what, about)
        if not QDesktopServices.openUrl(QUrl.fromEncoded(address(what, about).encode())):
            self.hub.toast.emit("Copied, but no browser opened")
