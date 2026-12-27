"""Which microphones there are, what they are called, and noticing on macOS and Windows when that changes.

There, sound comes in through PortAudio, which looks for microphones once, when it starts, and also settles then which one is the system's default. So
a headset that is connected later isn't there for it, until it is started again. That takes a moment and ends every recording. So it is only done when
the system says that something has changed, in the background, and never while something is being recorded. Linux is asked anew each time."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from collections.abc import Callable

from .debug import error
from .system import LINUX, MAC, WINDOWS

LOOK_S = 2  # between two looks at whether something has changed. One takes about as long as reading a small file
SETTINGS = "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone" if MAC else "ms-settings:privacy-microphone"
CUT = 31    # Windows hands PortAudio no more of a name than this
DEFAULT = {"value": "", "label": "System default"}

_lock = threading.RLock()  # held while PortAudio is started again, while a microphone is opened, and while the list is read
_open: list = []           # the microphones in use
_ready = None              # what keeps one of them open between two dictations: audio.Awake
_whole: dict[tuple, list[str]] = {}  # names in full, because asking Windows for them takes longer than opening a microphone may
_now: str | None = None   # one that was chosen for the time being, over those in the settings
_last: tuple[list[str], str] = ([], "")  # what was wanted the last time, and what that came to
_refused: tuple[int, ...] = ()  # PortAudio's numbers for why the last one couldn't be opened


def saved(config) -> list[str]:
    """The microphones that somebody wants, the best one first. After them comes the system's default. The first one is on its own in the settings, because older versions know only that."""
    first = config["mic"]
    return [first, *(m["value"] for m in config["mics"] if m["value"] != first)] if first else []


def order(config) -> list[str]:
    """The same, with the one that was chosen for now in front."""
    wanted = saved(config)
    return wanted if _now is None else [_now, *(m for m in wanted if m != _now)] if _now else []


def use(mic: str | None) -> None:
    """This one for now, whatever the settings say, until it goes away. None: as in the settings."""
    global _now
    _now = mic


def for_now() -> str | None:
    return _now


def pick(wanted: list[str]) -> str:
    """The first of them that is there now, "" for the system's default. On Linux this takes 4 ms, which is why open_source doesn't wait for it."""
    global _last
    if not wanted:
        return ""
    if LINUX:
        try:
            r = subprocess.run(["pactl", "list", "short", "sources"], capture_output=True, text=True, timeout=3)
            there = {line.split("\t")[1] for line in r.stdout.splitlines() if "\t" in line}
        except (OSError, subprocess.TimeoutExpired):
            there = set()
        mic = next((m for m in wanted if m in there), "") if there else wanted[0]  # whoever can't say may be able to record all the same
    else:
        try:
            with _lock:
                mic = number(wanted)[2]
        except Exception:  # no audio system at all
            return ""
    if _now and mic != _now:
        use(None)  # it has gone, and with it the reason for it
    _last = wanted, mic
    return mic


def likely(wanted: list[str]) -> str:
    """What `pick` is going to say, as long as nothing was plugged in or taken away."""
    return _last[1] if wanted and _last[0] == wanted else wanted[0] if wanted else ""


def begin(open_: Callable):
    """Open a microphone. If that fails, it may have gone since PortAudio looked: start that again and try once more."""
    global _refused
    with _lock:
        try:
            try:
                source = open_()
            except Exception:
                if not renew():
                    raise
                source = open_()
        except Exception as e:
            _refused = (*(a for a in e.args if isinstance(a, int)), *(a[1] for a in e.args if isinstance(a, tuple)))
            raise
        _refused = ()
        _open.append(source)
    return source


def end(source) -> None:
    """It has been closed. Nobody waits for the lock here: the next microphone may just be opening, and what was said is wanted now."""
    _open.remove(source)


def kept_by(awake) -> None:
    global _ready
    _ready = awake


def _resting() -> bool:
    """Is what's open only being kept ready, and nobody is talking?"""
    return bool(_ready and _ready.resting) and len(_open) == 1


def renew() -> bool:
    """Have PortAudio look again. False if it can't be done now."""
    import sounddevice as sd
    with _lock:
        if _open:
            return False
        try:
            while sd._initialized:
                sd._terminate()
            sd._initialize()
        except sd.PortAudioError:
            return False
        _whole.clear()
        return True


def look_again() -> None:
    """One has gone in the middle of a recording. PortAudio only notices that when it is started again, which has to wait until that one is closed."""
    if not LINUX:
        renew()


def state():
    """Something that is different as soon as a microphone comes or goes, or another one is the default."""
    if WINDOWS:
        from .playing.windows import microphones
        return microphones()
    if MAC:
        from .desktop.macos import microphones
        return microphones()
    return None


def watch(changed: Callable[[], None], every: float = LOOK_S) -> threading.Event:
    """Calls changed() from a thread of its own, once PortAudio knows about it too. Until the event that it returns is set."""
    over = threading.Event()
    if LINUX:
        return over

    def work() -> None:
        found()  # this starts PortAudio, which takes a moment. Better now than with the first dictation
        known, meanwhile = state(), None
        while not over.wait(every):
            if _open:  # what is recorded with can show up as a device of its own, so this is compared with nothing from before
                if not _resting():
                    meanwhile = None
                elif meanwhile is None:
                    meanwhile = state()
                elif state() != meanwhile:  # a headset was connected, for example: let go of the other one, so that it's found
                    meanwhile = None
                    _ready.close(unused=True)
                continue
            meanwhile = None
            now = state()
            if now != known and renew():
                known = now
                changed()
    threading.Thread(target=work, name="sotto-microphones", daemon=True).start()
    return over


def found() -> list[dict]:
    """[{"value": how it is remembered in the settings, "label": what it is called}], the default first."""
    try:
        if LINUX:
            return [DEFAULT] + [{"value": s["name"], "label": s.get("description") or s["name"]} for s in _sources() if not s["name"].endswith(".monitor")]
        with _lock:
            import sounddevice as sd
            names = [d["name"] for d in sd.query_devices() if d["max_input_channels"] > 0 and d["hostapi"] == sd.default.hostapi]
        whole = in_full(names)
        # The short name is what older versions remembered. Two microphones with the same one can only be told apart by the whole name.
        return [DEFAULT] + [{"value": n if names.count(n) == 1 else full, "label": full} for n, full in zip(names, whole)]
    except Exception:  # no audio system at all: the default entry still makes sense
        return [DEFAULT]


def in_full(names: list[str]) -> list[str]:
    """The same names, those that Windows has cut off with the rest of them."""
    if not WINDOWS or not any(len(n) >= CUT for n in names):
        return names
    if (known := _whole.get(tuple(names))) is None:
        from .playing.windows import microphone_names
        rest, known = microphone_names(), []
        for n in names:
            full = next((f for f in rest if len(n) >= CUT and f.startswith(n)), "")
            if full:
                rest.remove(full)  # the next one with the same beginning is another
            known.append(full or n)
        _whole[tuple(names)] = known
    return known


def number(wanted: list[str]) -> tuple[int | None, str, str]:
    """PortAudio's number for the first of these microphones that is there, its whole name, and how it is called in the settings. None and "" for the default one. By number, because the
    same name is listed once for every Windows audio system, and a name that matches twice is an error."""
    import sounddevice as sd
    here = [(i, d["name"]) for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0 and d["hostapi"] == sd.default.hostapi]
    whole = in_full([name for _, name in here])
    for mic in wanted:
        for (i, name), full in zip(here, whole):
            if mic in (name, full):
                return i, full, mic
    return None, next((full for (i, _), full in zip(here, whole) if i == sd.default.device["input"]), ""), ""


def _sources() -> list[dict]:
    r = subprocess.run(["pactl", "-f", "json", "list", "sources"], capture_output=True, text=True, timeout=3)
    return json.loads(r.stdout)


def called(mic: str) -> str:
    """What the microphone is called that Linux records with, "" if it can't say."""
    try:
        mic = mic or subprocess.run(["pactl", "get-default-source"], capture_output=True, text=True, timeout=3).stdout.strip()
        return next((s.get("description") or s["name"] for s in _sources() if s["name"] == mic), "")
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        return ""


def shared() -> bool:
    """Can one stay open between dictations? With PulseAudio and PipeWire that keeps nothing from anybody, and neither does it on macOS and Windows."""
    return not LINUX or bool(shutil.which("parecord"))


def wireless(mic: str) -> bool:
    """Headphones sound like a telephone for as long as their microphone is open, and a telephone that serves as one runs down. If it can't be known: yes."""
    try:
        if MAC:
            from .desktop.macos import microphone_goes_by
            return microphone_goes_by(mic) not in ("bltn", "usb ", "pci ", "thun", "fire")  # what is in the computer, or has a cable
        if WINDOWS:
            from .playing.windows import microphone_goes_by
            return (by := microphone_goes_by(mic).upper()) == "" or by.startswith("BTH") or "HANDS-FREE" in mic.upper()
        return "bluez" in mic + subprocess.run(["pactl", "info"], capture_output=True, text=True, timeout=3).stdout
    except Exception:  # an odd device, or none at all
        return True


def _part():
    """What each system can do with a microphone, beyond recording with it."""
    if LINUX:
        from .playing import linux as part
    elif MAC:
        from .desktop import macos as part
    else:
        from .playing import windows as part
    return part


def access() -> str:
    """May LibreWispr use the microphone? "yes", "no", or "" as long as macOS is still asking."""
    if WINDOWS:
        return "yes" if _part().microphone_allowed() else "no"
    return _part().microphone_access() if MAC else "yes"


def forbidden() -> bool:
    """Do the settings of Windows or macOS keep the microphone from programs like this one?"""
    return access() == "no"


def open_settings() -> None:
    """The page of the system's settings where that is changed."""
    if WINDOWS:
        os.startfile(SETTINGS)
    elif MAC:
        _part().ask_for_microphone_page()


def off(mic: str) -> bool:
    """Is it muted, or turned down to nothing, in the system itself? Asked only once it's silent."""
    try:
        return _part().microphone_off(mic)
    except Exception:  # an odd device, or none at all
        return False


def switch_on(mic: str) -> None:
    try:
        _part().microphone_on(mic)
    except Exception as e:  # the warning stays, because it's still silent
        error(e, "unmute")


def shut_in(mic: str) -> bool:
    """Is it the one of a laptop whose lid is closed? Windows doesn't say."""
    try:
        return not WINDOWS and _part().lid_closed() and _part().built_in(mic)
    except Exception:
        return False


def none_there() -> bool:
    """Is there no microphone at all? No, if that can't be found out."""
    try:
        if LINUX:
            return not [s for s in _sources() if not s["name"].endswith(".monitor")]
        with _lock:
            import sounddevice as sd
            return not [d for d in sd.query_devices() if d["max_input_channels"] > 0]
    except Exception:
        return False


def taken() -> bool:
    """Couldn't the last one be opened because another program has it to itself? On Windows, some for music and calls do that."""
    return WINDOWS and (-9985 in _refused or 4 in _refused)  # paDeviceUnavailable, MMSYSERR_ALLOCATED
