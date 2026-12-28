"""macOS: a session event tap (needs Accessibility access) and synthetic Cmd+V."""
from __future__ import annotations

import ctypes
import functools
import math
import os
import subprocess
import sys
import threading
import time
import unicodedata
from collections.abc import Callable
from contextlib import suppress

import AppKit
import ApplicationServices as AX
import CoreFoundation as CF
import objc
import Quartz as Q

from .. import __version__, project
from ..debug import error, log
from ..start import QUIETLY
from ..system import folder
from . import ASK_S, stroke

# Whenever Qt raises a window on a Mac, it makes the whole program active as well, unless it's told not to (QCocoaWindow::raise). For the pill that would take the keyboard from the program in
# front with everything it says. to_front() does it where it's wanted.
os.environ["QT_MAC_SET_RAISE_PROCESS"] = "0"

HOTKEYS = {"Alt_R": "Right Option", "Super_R": "Right Command", "Fn": "Fn", "Control_R": "Right Control", "Shift_R": "Right Shift",
           **{f"F{n}": f"F{n}" for n in range(1, 21)}}
BUTTONS = {"back": 3, "forward": 4, "middle": 2}
_CODES = {"Alt_R": 61, "Super_R": 54, "Fn": 63, "Control_R": 62, "Shift_R": 60, "F1": 122, "F2": 120, "F3": 99, "F4": 118, "F5": 96,
          "F6": 97, "F7": 98, "F8": 100, "F9": 101, "F10": 109, "F11": 103, "F12": 111, "F13": 105, "F14": 107, "F15": 113,
          "F16": 106, "F17": 64, "F18": 79, "F19": 80, "F20": 90}
# Which bit of an event's flags says that this particular (right-hand) modifier is down.
_BITS = {"Alt_R": 0x40, "Super_R": 0x10, "Fn": 0x800000, "Control_R": 0x2000, "Shift_R": 0x4}
_MASKS = {"Alt_R": Q.kCGEventFlagMaskAlternate, "Super_R": Q.kCGEventFlagMaskCommand, "Fn": Q.kCGEventFlagMaskSecondaryFn,
          "Control_R": Q.kCGEventFlagMaskControl, "Shift_R": Q.kCGEventFlagMaskShift}
_ESC, _SPACE, _V = 53, 49, 9
_WITH = {"?": 44} | dict(zip("asdfhgzxcvbqweryt", (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17))) | dict(zip("ouipljknm", (31, 32, 34, 35, 37, 38, 40, 45, 46)))  # where they are on a US keyboard
_DIGITS = {code: str(n) for row in ((18, 19, 20, 21, 23, 22, 26, 28, 25), (83, 84, 85, 86, 87, 88, 89, 91, 92)) for n, code in enumerate(row, 1)}
_WITH_REPLY = {36: "enter", 76: "enter", 29: "0", 82: "0", **_DIGITS}
_CHOOSE = {**_DIGITS, 125: "next", 126: "previous"}  # the arrows, in the list of rewrites
_COMMANDS = {55: 0x8, 54: 0x10}  # the left and the right one, and their bits
_TERMINALS = ("terminal", "iterm", "ghostty", "kitty", "alacritty", "wezterm", "warp", "tabby", "hyper")
_OURS = 0x50770
_US = {ch: (code, False) for ch, code in zip("asdfghjkl;'zxcvbnm,./qwertyuiop[]1234567890-=`\\ \n\t", (0, 1, 2, 3, 5, 4, 38, 40, 37, 41, 39, 6, 7, 8, 9, 11, 45, 46, 43, 47, 44, 12, 13, 14, 15, 17, 16, 32, 34, 31, 35, 33, 30,
                                                                                                       18, 19, 20, 21, 23, 22, 26, 28, 25, 29, 27, 24, 50, 42, 49, 36, 48))}
_US |= {up: (_US[low][0], True) for low, up in zip("asdfghjkl;'zxcvbnm,./qwertyuiop[]1234567890-=`\\", 'ASDFGHJKL:"ZXCVBNM<>?QWERTYUIOP{}!@#$%^&*()_+~|')}
_MODS = Q.kCGEventFlagMaskCommand | Q.kCGEventFlagMaskControl | Q.kCGEventFlagMaskAlternate | Q.kCGEventFlagMaskShift


_strange: set[str] = set()


def _odd(e: Exception, what: str) -> None:
    """macOS has answered with something else than expected. That's written down once, and everything goes on without the answer: none of this may keep LibreWispr from starting, or a key from working."""
    if what not in _strange:
        _strange.add(what)
        error(e, what)


def _load():
    c = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
    p, u16, u32 = ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint32
    for name, back, takes in (("TISCopyCurrentKeyboardLayoutInputSource", p, []), ("TISGetInputSourceProperty", p, [p, p]), ("CFDataGetBytePtr", p, [p]), ("CFRelease", None, [p]), ("LMGetKbdType", ctypes.c_uint8, []),
                              ("UCKeyTranslate", ctypes.c_int32, [p, u16, u16, u32, u32, u32, ctypes.POINTER(u32), ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(u16)])):
        f = getattr(c, name)
        f.restype, f.argtypes = back, takes
    return c, p.in_dll(c, "kTISPropertyUnicodeKeyLayoutData")


def _ask_layout(do: Callable, otherwise):
    """do(press) for the keyboard layout in use, and `otherwise` if macOS doesn't say. press(key, state, waiting): what this key writes, and what waits for the next one after it, as an accent does for
    its letter. `state`: 0 for the key alone, 1 with Command, 2 with Shift, 8 with Option. `shown`: as it stands on the key, so an accent alone counts too. Only for the main thread."""
    try:
        carbon, layout_data = _load()
        if not (source := carbon.TISCopyCurrentKeyboardLayoutInputSource()):
            return otherwise
        try:
            data = carbon.TISGetInputSourceProperty(source, layout_data)
            layout, board = carbon.CFDataGetBytePtr(data) if data else None, carbon.LMGetKbdType()

            def press(code: int, state: int, waiting: int = 0, shown: bool = False) -> tuple[str, int]:
                dead, n, out = ctypes.c_uint32(waiting), ctypes.c_ulong(), (ctypes.c_uint16 * 4)()
                failed = carbon.UCKeyTranslate(layout, code, 3 if shown else 0, state, board, shown, ctypes.byref(dead), 4, ctypes.byref(n), out)
                return chr(out[0]) if not failed and n.value == 1 else "", dead.value
            return do(press) if layout else otherwise
        finally:
            carbon.CFRelease(source)
    except Exception as e:
        _odd(e, "the keys of the layout")
        return otherwise


def _signs(*states: int) -> list[tuple[str, int]]:
    """What is on the keys of the layout in use, as (sign, key), or nothing if macOS doesn't say. Only for the main thread."""
    return _ask_layout(lambda press: [(sign.lower(), code) for state in states for code in range(51) if (sign := press(code, state, shown=True)[0])], [])


def _layout() -> tuple[str, str]:
    """The keyboard layout in use, by the name that macOS has for it, and the language that it's made for. Only for the main thread."""
    try:
        carbon = _load()[0]
        if not (source := carbon.TISCopyCurrentKeyboardLayoutInputSource()):
            return "", ""
        try:
            name, languages = (objc.objc_object(c_void_p=carbon.TISGetInputSourceProperty(source, ctypes.c_void_p.in_dll(carbon, f"kTISPropertyInputSource{what}"))) for what in ("ID", "Languages"))
            return str(name), str(languages[0])
        finally:
            carbon.CFRelease(source)
    except Exception as e:
        _odd(e, "the layout")
    return "", ""


def _in_alphabet(language: str) -> Callable[[str], bool]:
    """Is this a letter that the language is written with? Asked by way of CoreFoundation: the set is one of its kind, and in Python the methods of NSCharacterSet can't be called on that."""
    letters = AppKit.NSLocale.localeWithLocaleIdentifier_(language).objectForKey_(AppKit.NSLocaleExemplarCharacterSet) if language else None
    return lambda sign: letters is not None and bool(CF.CFCharacterSetIsLongCharacterMember(letters, ord(sign)))


def _same(letter: str, plain: str) -> bool:
    """Is it the same letter with something added, as ń and ł are to n and l?"""
    return bool(plain) and unicodedata.name(letter, "").startswith(unicodedata.name(plain.lower(), "nothing") + " WITH ")


@functools.lru_cache(maxsize=4)
def _with_option(_name: str, language: str) -> tuple[dict[str, tuple[int, ...]], dict[int, str]]:
    """What people need Option for on this layout, which is the one in use. First {sign: keys} of what can't be typed without it: [ or @ in many countries, or the German ~, for which N waits for a space. An
    î can, where ^ has a key of its own. Then {key: letter} of the letters of their language that are on the key of the same letter, such as the Polish ń on N. That's where everybody looks for them, so
    it doesn't matter that there's another way: ń is on F, too. Neither has capitals, or what hardly anybody types, such as the triangle on J. Only for the main thread."""
    def find(press) -> tuple[dict[str, tuple[int, ...]], dict[int, str]]:
        letter, there, at_once, later, own = _in_alphabet(language), {""}, {}, {}, {}
        for code, state in ((code, state) for state in (0, 2) for code in range(51)):
            sign, waiting = press(code, state)
            there |= {sign.lower()} | ({press(then, s, waiting)[0].lower() for then in range(51) for s in (0, 2)} if waiting else set())
        for code, state in ((code, state) for state in (8, 10) for code in range(51)):
            sign, waiting = press(code, state)
            theirs = state == 8 and sign != "" and sign == sign.lower() and letter(sign)
            if theirs and _same(sign, press(code, 0)[0]):
                own[code] = sign
            if " " < sign < "\x7f" or sign == "€" and not language.startswith("en") or theirs:
                at_once[sign] = at_once.get(sign, ()) + (code,)
            elif waiting and " " < (sign := press(_SPACE, 0, waiting)[0]) < "\x7f":
                later[sign] = later.get(sign, ()) + (code,)
        return {sign: keys for sign, keys in (*at_once.items(), *((s, k) for s, k in later.items() if s not in at_once)) if sign.lower() not in there}, own
    return _ask_layout(find, ({}, {}))


def key_for(letter: str) -> int:
    """Which key gives this letter together with Command, on the keyboard layout in use. It's another one on Dvorak. Only for the main thread.

    Writing the letter into the event instead looks simpler, but then the menus of Apple's own programs don't take it for a shortcut."""
    usual, there = _US[letter][0], _signs(1)
    return usual if (letter, usual) in there else dict(reversed(there)).get(letter, usual)  # layouts without Latin letters: there, shortcuts are where they are on a US keyboard


# What "Press the globe key to" in the settings of macOS is set to. Fn is the same key, so whatever it says there would happen with each dictation as well.
_GLOBE = folder("DATA") / "globe"  # what it was before, once we have changed it
_DOES = {1: "no longer changes the input source", 2: "no longer opens the emoji window", 3: "no longer starts Apple's dictation"}


def globe(to: int | None = None) -> int:
    """The number that stands for it, or set it to that: 0 does nothing. Only for the main thread. Apple describes neither the setting nor these two functions,
    which its own settings use. Written straight into the settings, it would only count after logging in again."""
    domain, key = "com.apple.HIToolbox", "AppleFnUsageType"
    with suppress(OSError, AttributeError):
        carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
        if to is None:
            carbon.TISGetFnUsageType.restype = ctypes.c_long
            return carbon.TISGetFnUsageType() & 0xFFFFFFFF
        carbon.TISUpdateFnUsageType.argtypes = [ctypes.c_long]
        carbon.TISUpdateFnUsageType(to)
    if to is not None:
        CF.CFPreferencesSetAppValue(key, to, domain)
        CF.CFPreferencesAppSynchronize(domain)
        return to
    was = CF.CFPreferencesCopyAppValue(key, domain)
    return 2 if was is None else int(was)  # what a Mac does that nobody has changed


@functools.cache
def version() -> tuple[int, ...]:
    """Which macOS this is. From Apple's own tool, because macOS tells programs that were built for an older one a wrong number."""
    try:
        said = subprocess.run(["/usr/bin/sw_vers", "-productVersion"], capture_output=True, text=True, timeout=5).stdout
        return tuple(int(n) for n in said.strip().split(".")[:2])
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return (0,)


_ALLOWED = folder("DATA") / "allowed"  # the version of LibreWispr that had the permission last
_before = (folder("DATA") / "sotto.db").exists()  # somebody has used LibreWispr here before today
_state = {"works": False, "since the start": None, "taken": False}  # has the key watcher been given a key, has LibreWispr been in the list all the time, and has macOS taken the keys away since?
_LOOK_S, _BRIEFLY_S, _MOST = 2.0, 20, 3  # how often the watcher looks whether it's still given keys, and how often in so many seconds macOS may switch it off before it begins anew
_PAUSE_S = 1.5  # until it tries to begin, or to begin anew. If macOS takes that away as well, the keys go to the others at least in between


def permission() -> str:
    """What the user still has to allow, in the words that this macOS uses. An update can take the permission away: to macOS it's another program, because
    there is no paid certificate that says it's the same one. The entry in the list stays, looks as if it were on, and only taking it out helps."""
    now, listed = version(), bool(AX.AXIsProcessTrusted()) and not _state["taken"]
    strict = now >= (27, 3)  # from there on, being in the list isn't enough: somebody can allow it for some apps only, and then no key arrives
    _state["since the start"] = listed and _state["since the start"] is not False
    if listed and (not strict or _state["works"] or Q.CGPreflightPostEventAccess()):
        _remember()
        return ""
    page = "System & App Protection Override" if strict else "Device Control & Data Access" if now >= (27, 0) else "Accessibility"
    which = " Choose Override System Protections. With Choose Apps, the key does nothing. The red warning is the same for every app that needs this." if strict else ""
    again = "take LibreWispr out of the list with the minus button, and add it again with +." + (which or " Switching it off and on is not enough.")
    if listed and not _state["since the start"]:
        return "macOS allows it now. If your dictation key does nothing yet, quit LibreWispr and open it again."
    if listed:
        return f"macOS keeps your dictation key from LibreWispr, because it was allowed for some apps only. Under {page}, {again}"
    if (had := _last_allowed()) and had != __version__:
        return f"Since the update, macOS no longer lets LibreWispr notice your dictation key and type into your other apps. Under {page}, {again}"
    told = f"Let LibreWispr notice your dictation key and type into your other apps. macOS calls it {page}."
    if _before and not had:
        return f"{told} If it's in the list already, {again}"
    return told + (f" In that list, press + and choose LibreWispr.{which}" if strict else "")


def _last_allowed() -> str:
    try:
        return _ALLOWED.read_text().strip()
    except (OSError, UnicodeDecodeError):
        return ""


def _remember() -> None:
    if _last_allowed() != __version__:
        with suppress(OSError):
            _ALLOWED.parent.mkdir(parents=True, exist_ok=True)
            _ALLOWED.write_text(__version__)


def _trusted() -> bool:
    """Is LibreWispr still allowed to watch the keys? AXIsProcessTrusted alone can go on saying yes for a while after somebody has taken it out of the list. So a question that is only
    answered to those who are in it is asked, too."""
    if not AX.AXIsProcessTrusted():
        return False
    everything = AX.AXUIElementCreateSystemWide()
    AX.AXUIElementSetMessagingTimeout(everything, 0.15)
    return AX.AXUIElementCopyAttributeValue(everything, "AXFocusedApplication", None)[0] != -25211  # kAXErrorAPIDisabled


def ask_permission() -> None:
    AX.AXIsProcessTrustedWithOptions({AX.kAXTrustedCheckOptionPrompt: True})
    subprocess.Popen(["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"])


def secure() -> bool:
    """Does a program keep the keyboard to itself, as password fields do, and Terminal with "Secure Keyboard Entry"? Then no other one gets letters and F-keys. Ctrl, Option and their kind still come through."""
    try:
        ask = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon").IsSecureEventInputEnabled
        ask.restype = ctypes.c_ubyte
        return bool(ask())
    except (OSError, AttributeError):
        return False


class _Address(ctypes.Structure):  # AudioObjectPropertyAddress
    _fields_ = [("what", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("element", ctypes.c_uint32)]


def microphones() -> list[bytes]:
    """The numbers of all sound devices and of the default microphone, as macOS keeps them. Asked every few seconds: other numbers mean that something has changed."""
    sound, out = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio"), []
    for what in (b"dev#", b"dIn "):  # kAudioHardwarePropertyDevices, kAudioHardwarePropertyDefaultInputDevice
        where, size = _Address(int.from_bytes(what, "big"), int.from_bytes(b"glob", "big"), 0), ctypes.c_uint32()
        system = ctypes.c_uint32(1)  # kAudioObjectSystemObject
        if sound.AudioObjectGetPropertyDataSize(system, ctypes.byref(where), 0, None, ctypes.byref(size)):
            continue
        data = ctypes.create_string_buffer(size.value)
        if not sound.AudioObjectGetPropertyData(system, ctypes.byref(where), 0, None, ctypes.byref(size), data):
            out.append(data.raw[:size.value])
    return out


def _ask(device: int, what: bytes, answer, scope: bytes = b"glob", element: int = 0) -> bool:
    """One thing that macOS knows about a sound device. False if it doesn't."""
    sound = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
    where, size = _Address(int.from_bytes(what, "big"), int.from_bytes(scope, "big"), element), ctypes.c_uint32(ctypes.sizeof(answer))
    return not sound.AudioObjectGetPropertyData(ctypes.c_uint32(device), ctypes.byref(where), 0, None, ctypes.byref(size), ctypes.byref(answer))


def _microphone(name: str) -> int:
    """The number of the microphone with this name, or of the default one. 0 if it isn't there."""
    for data in reversed(microphones()):  # the default one comes last, and is alone
        for device in (int.from_bytes(data[i:i + 4], sys.byteorder) for i in range(0, len(data), 4)):
            called = ctypes.c_void_p()
            if not name or _ask(device, b"lnam", called) and called.value and str(objc.objc_object(c_void_p=called.value)) == name:
                return device
        if not name:
            break
    return 0


def microphone_goes_by(name: str) -> str:
    """How a microphone is connected, in the four letters that macOS has for it: "bltn" is in the computer, "usb " and "blue" speak for themselves. Without a name, the default one."""
    by = ctypes.c_uint32()
    return by.value.to_bytes(4, "big").decode("latin-1") if (device := _microphone(name)) and _ask(device, b"tran", by) else ""


def built_in(name: str) -> bool:
    """Is it the Mac's own microphone? A headset with a plug goes by the same, but comes from outside."""
    source = ctypes.c_uint32()
    return microphone_goes_by(name) == "bltn" and not (_ask(_microphone(name), b"ssrc", source, b"inpt") and source.value == int.from_bytes(b"emic", "big"))


def microphone_access() -> str:
    """What was answered when macOS asked whether LibreWispr may use the microphone: "yes", "no", or "" while nobody has answered yet."""
    try:
        objc.loadBundle("AVFoundation", {}, "/System/Library/Frameworks/AVFoundation.framework", scan_classes=False)
        said = objc.lookUpClass("AVCaptureDevice").authorizationStatusForMediaType_("soun")
    except Exception:  # then what comes out of the microphone has to tell
        return "yes"
    return {0: "", 1: "no", 2: "no"}.get(said, "yes")  # 1: whoever looks after this Mac doesn't allow it


def ask_for_microphone_page() -> None:
    subprocess.Popen(["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone"])


def _levels(device: int) -> dict[int, float]:
    """How far up a microphone is turned, 0 to 1, for the whole of it (0) or each of its channels."""
    level = ctypes.c_float()
    return {n: level.value for n in (0, 1, 2) if _ask(device, b"volm", level, b"inpt", n)}


def microphone_off(name: str) -> bool:
    """Is it muted, or turned down to nothing, which is what the programs with a key for it do?"""
    device, muted = _microphone(name), ctypes.c_uint32()
    levels = _levels(device) if device else {}
    return bool(device and _ask(device, b"mute", muted, b"inpt") and muted.value or levels and not any(levels.values()))


def microphone_on(name: str) -> None:
    sound, device = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio"), _microphone(name)
    levels = _levels(device)
    for what, element, value in ((b"mute", 0, ctypes.c_uint32(0)), *((b"volm", n, ctypes.c_float(0.75)) for n in levels if not any(levels.values()))):
        where = _Address(int.from_bytes(what, "big"), int.from_bytes(b"inpt", "big"), element)
        sound.AudioObjectSetPropertyData(ctypes.c_uint32(device), ctypes.byref(where), 0, None, ctypes.c_uint32(4), ctypes.byref(value))


def lid_closed() -> bool:
    """macOS switches the microphone in a MacBook off then, and goes on listing it."""
    try:
        said = subprocess.run(["/usr/sbin/ioreg", "-r", "-k", "AppleClamshellState", "-d", "1"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return '"AppleClamshellState" = Yes' in said


def misplaced() -> bool:
    """Was it opened from the disk image, or from the hidden folder where macOS runs what was never moved to Applications? There, macOS forgets what somebody allows."""
    return getattr(sys, "frozen", False) and (sys.executable.startswith("/Volumes/") or "/AppTranslocation/" in sys.executable)


def _speakers() -> tuple[ctypes.CDLL, dict[str, int], int]:
    """All sound devices by the name that macOS always knows them by, and the number of the speakers in use."""
    sound = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
    there, number, size = {}, ctypes.c_uint32(), ctypes.c_uint32(4)
    where = _Address(int.from_bytes(b"dOut", "big"), int.from_bytes(b"glob", "big"), 0)  # kAudioHardwarePropertyDefaultOutputDevice
    sound.AudioObjectGetPropertyData(ctypes.c_uint32(1), ctypes.byref(where), 0, None, ctypes.byref(size), ctypes.byref(number))
    data = next(iter(microphones()), b"")
    for device in (int.from_bytes(data[i:i + 4], sys.byteorder) for i in range(0, len(data), 4)):
        name, size, where = ctypes.c_void_p(), ctypes.c_uint32(8), _Address(int.from_bytes(b"uid ", "big"), int.from_bytes(b"glob", "big"), 0)  # kAudioDevicePropertyDeviceUID
        if not sound.AudioObjectGetPropertyData(ctypes.c_uint32(device), ctypes.byref(where), 0, None, ctypes.byref(size), ctypes.byref(name)) and name.value:
            there[str(objc.objc_object(c_void_p=name.value))] = device
    return sound, there, number.value


_MUTE = _Address(int.from_bytes(b"mute", "big"), int.from_bytes(b"outp", "big"), 0)  # kAudioDevicePropertyMute, for what goes out


def speakers() -> str:
    """The speakers in use, or "" if they are muted already or can't be, such as some that are connected by HDMI."""
    sound, there, number = _speakers()
    muted, size, can = ctypes.c_uint32(), ctypes.c_uint32(4), ctypes.c_ubyte()
    device = ctypes.c_uint32(number)
    if (sound.AudioObjectIsPropertySettable(device, ctypes.byref(_MUTE), ctypes.byref(can)) or not can.value
            or sound.AudioObjectGetPropertyData(device, ctypes.byref(_MUTE), 0, None, ctypes.byref(size), ctypes.byref(muted)) or muted.value):
        return ""
    return next((name for name, n in there.items() if n == number), "")


def mute(speakers: str, on: bool) -> None:
    sound, there, _ = _speakers()
    if speakers not in there or sound.AudioObjectSetPropertyData(ctypes.c_uint32(there[speakers]), ctypes.byref(_MUTE), 0, None, ctypes.c_uint32(4), ctypes.byref(ctypes.c_uint32(on))):
        raise OSError("these speakers aren't there")


class KeyWatcher(threading.Thread):
    REPLY, LAST = "Command", "Control + Command + V"

    def __init__(self, hotkey: str, on_key: Callable[[str, float], None]):
        super().__init__(name="sotto-keys", daemon=True)
        self.on_key = on_key
        self._escape = self._down = self._reply = self._last = False
        self._swallowed: set[int] = set()
        self._over = threading.Event()
        self._loop = None            # of run(), which others may only stop. The tap itself is nowhere to be found from outside: see _watch
        self._asleep = False         # macOS has said that the tap is switched off
        self._off: list[float] = []  # when it was lately
        self._ask: int | None = None
        self._sign, self._does = "", {}  # what set_ask() and set_letters() were told
        self._since = math.inf  # when the dictation key went down, if no other key was pressed after it
        self._letters: dict[int, str] = {}
        self._needed: dict[str, tuple[int, ...]] = {}  # what somebody needs Option for, and the keys that write it: see _with_option
        self._own: dict[int, str] = {}  # and the letters of their language that are on the key of the same letter
        self._theirs: dict[int, str] = {}  # and which of ours that leaves to them
        self._choosing = False  # the list of rewrites can be there: until the dictation key goes up, digits and arrows are ours
        self._follow = False
        self._mouse, self._button = -1, False  # the button that counts as the dictation key too, and whether it's down
        self._v = key_for("v")
        self.watch_paste = False  # say when somebody pastes by hand: only while a new picture is on the clipboard
        self.on_edit: Callable[[str], None] = lambda key: None
        self.set_hotkey(hotkey)

    def set_hotkey(self, name: str) -> None:
        name = name if name in _CODES else "Alt_R"
        if name == self.name:  # another setting was saved, and the key may be held just now
            return
        self.name = name
        self.code = _CODES[self.name]
        self._down = self._button = False

    def set_mouse(self, name: str) -> None:
        self._mouse = BUTTONS.get(name, -1)

    def mouse_held(self) -> bool:
        return self._button

    def quiet_globe(self) -> tuple | None:
        """Fn is the dictation key from now on, so nothing else may happen when it's pressed: (what has changed, the way back). Done once. Whoever changes it
        back in the settings of macOS keeps it that way. When another dictation key is chosen, it is again as it was."""
        try:
            before = int(_GLOBE.read_text()) if _GLOBE.exists() else None
            if self.name != "Fn":
                if before is not None:
                    _GLOBE.unlink()
                    if globe() == 0:
                        globe(before)
                return None
            if before is not None or (now := globe()) == 0:
                return None
            _GLOBE.parent.mkdir(parents=True, exist_ok=True)
            _GLOBE.write_text(str(now))  # first, so that the way back isn't lost whatever happens
            globe(0)
        except (OSError, ValueError):
            return None
        return f"The globe key {_DOES.get(now, 'does nothing else any more')}", lambda: globe(now)

    def set_ask(self, sign: str) -> None:
        self._sign = sign
        self._look()

    def set_letters(self, letters: dict[str, str]) -> None:
        """{letter: what it does together with the dictation key}, such as "notes" or "fix"."""
        self._does = letters
        self._look()

    def _look(self) -> None:
        """Where these are on the keyboard layout in use: ? is another key in nearly every country. Looked up with each dictation, because somebody may have switched to another layout."""
        there = _WITH | dict(reversed(_signs(0, 2)))  # the key alone counts before the one with Shift
        self._ask, self._letters = there.get(self._sign), {there[k]: what for k, what in self._does.items() if k in there}
        (self._needed, self._own), ours = _with_option(*_layout()), {self._ask, *self._letters}
        # If a sign is on another key as well, that one is enough. And if all of its keys are ours, it needs only one of them: N, where people look for the ~. Of two signs on a key, the one without Shift.
        self._theirs = {min(keys, key=lambda k: k != 45): sign for sign, keys in reversed(self._needed.items()) if ours.issuperset(keys)} | {code: sign for code, sign in self._own.items() if code in ours}

    def typed(self) -> tuple[dict[str, str], list[str]]:
        """If Option is the dictation key: {letter: what the two write} for those of set_letters() and set_ask() that can't do anything then, because people need that sign. And all signs that are
        typed with Option, the ones first that everybody knows."""
        if self.name != "Alt_R":
            return {}, []
        by = {what: letter for letter, what in self._does.items()}
        letters = {self._ask: self._sign, **{code: by[what] for code, what in self._letters.items() if what in by}}
        return {letters[code]: sign for code, sign in self._theirs.items() if code in letters}, sorted({*self._needed, *self._own.values()}, key=lambda c: ("@[{~#|\\".find(c) % 99, c))

    def follow(self, on: bool) -> None:
        """Say what is pressed, for as long as somebody may be putting our own last words right: see retouch.py."""
        self._follow = on

    @staticmethod
    def _stroke(code: int, event) -> str:
        """What a key does to a text: one of retouch.EDITS, a letter, or "" for everything else."""
        flags = Q.CGEventGetFlags(event)
        option, shift = bool(flags & Q.kCGEventFlagMaskAlternate), bool(flags & Q.kCGEventFlagMaskShift)
        if flags & Q.kCGEventFlagMaskCommand and code in (123, 124):
            return stroke("home" if code == 123 else "end", shift, False)
        if flags & (Q.kCGEventFlagMaskCommand | Q.kCGEventFlagMaskControl):
            return "word_back" if code == 13 and flags & Q.kCGEventFlagMaskControl else ""  # Ctrl+W, in terminals
        what = {51: "back", 117: "delete", 123: "left", 124: "right", 115: "home", 119: "end"}.get(code)
        if what:
            return stroke(what, shift, option)
        _, letters = Q.CGEventKeyboardGetUnicodeString(event, 4, None, None)
        return letters if letters and len(letters) == 1 and letters.isprintable() else ""

    def ignore_for(self, seconds: float) -> None:
        pass  # our own keys carry a tag instead

    def capture_escape(self, on: bool) -> None:
        self._escape = on
        if on:  # a dictation has begun, and this comes from the main thread
            self._look()

    def set_last(self, on: bool) -> None:
        self._last = on

    def stop(self) -> None:
        """It gives the keyboard back first. Otherwise every key would go on waiting for an answer until LibreWispr is gone."""
        self._over.set()
        if self._loop:
            Q.CFRunLoopStop(self._loop)  # that may be done from any thread
        if self.is_alive():
            self.join(1)

    def _set_down(self, down: bool, flags: int) -> None:
        if down != self._down:
            self._down, self._since, self._choosing = down, time.monotonic(), False
            self._reply = down and any(flags & bit for code, bit in _COMMANDS.items() if code != self.code)
            self.on_key("reply" if self._reply else "down" if down else "up", time.monotonic())

    def _handle(self, kind: int, event) -> bool:
        """True to swallow the event."""
        if Q.CGEventGetIntegerValueField(event, Q.kCGEventSourceUserData) == _OURS:
            return False
        _state["works"] = True
        if kind == Q.kCGEventLeftMouseDown:
            self.on_key("click", time.monotonic())
            return False
        if kind in (Q.kCGEventOtherMouseDown, Q.kCGEventOtherMouseUp):
            if Q.CGEventGetIntegerValueField(event, Q.kCGMouseEventButtonNumber) != self._mouse:
                return False
            down = kind == Q.kCGEventOtherMouseDown
            if down and self._button:  # its release got lost, so what is on its way ends here
                self._down = False
            if down and not self._down or not down and self._button:  # else the key is held anyway
                self._button = down
                self._set_down(down, Q.CGEventGetFlags(event))
            return True
        code = Q.CGEventGetIntegerValueField(event, Q.kCGKeyboardEventKeycode)
        if self._button and code == self.code:  # the button is holding already, and the key changes nothing
            return self.name not in _BITS
        if kind == Q.kCGEventFlagsChanged:
            if code == self.code and self.name in _BITS:
                self._set_down(bool(Q.CGEventGetFlags(event) & _BITS[self.name]), Q.CGEventGetFlags(event))
            elif self._down and Q.CGEventGetFlags(event) & _COMMANDS.get(code, 0):
                self._reply = True
                self.on_key("reply", time.monotonic())
            elif Q.CGEventGetFlags(event) & _MODS and code != self.code:
                shift = code in (56, 60)
                self._since = self._since if shift else math.inf
                self.on_key("shift" if shift else "other", time.monotonic())
            return False
        down = kind == Q.kCGEventKeyDown
        if code == self.code:
            self._set_down(down, Q.CGEventGetFlags(event))
            return True  # an F-key does something by itself, and says so again and again while it's held
        if not down:
            swallow = code in self._swallowed
            self._swallowed.discard(code)
            return swallow
        if code in self._swallowed:
            return True
        # With Option, keys write signs, and with Command they are shortcuts. Pressed quickly, or after another key, that's what is meant, and with Option also slowly where people need the sign.
        held, flags = time.monotonic() - self._since, Q.CGEventGetFlags(event)
        writes, theirs = flags & (Q.kCGEventFlagMaskAlternate | Q.kCGEventFlagMaskCommand), self._theirs if flags & Q.kCGEventFlagMaskAlternate else ()
        letters = {**({self._ask: "ask"} if held >= ASK_S else {}), **(self._letters if held >= ASK_S or not writes else {})}
        ours = {**({_SPACE: "space"} if held >= 0 or not writes else {}), **{c: what for c, what in letters.items() if c not in theirs}, **(_CHOOSE if self._choosing else {})}
        if code == _ESC and self._escape or code in ours and self._down and not self._reply or code in _WITH_REPLY and self._reply:
            self._swallowed.add(code)
            what = "escape" if code == _ESC else (_WITH_REPLY if self._reply else ours)[code]
            self._choosing = self._choosing or what == "rewrite"
            self.on_key("choose" if what == "notes" and Q.CGEventGetFlags(event) & Q.kCGEventFlagMaskShift else what, time.monotonic())
            return True
        if code == _V and self._last and Q.CGEventGetFlags(event) & _MODS == Q.kCGEventFlagMaskCommand | Q.kCGEventFlagMaskControl:
            self._swallowed.add(code)
            self.on_key("last", time.monotonic())
            return True
        self._since = math.inf
        if self.watch_paste and code == self._v and Q.CGEventGetFlags(event) & (Q.kCGEventFlagMaskCommand | Q.kCGEventFlagMaskControl):
            self.on_key("pasted", time.monotonic())
        self.on_key("other", time.monotonic())
        if self._follow and not self._down:
            self.on_edit(self._stroke(code, event))
        return False

    def _may_go_on(self, tap, was: bool) -> bool:
        """Between two turns of the loop: does macOS still want an answer from this tap? It switches one off when an answer took too long, or when LibreWispr was taken out of the list (`was`: it
        was in it when the tap was made). In that second case every key of the whole computer waits for an answer that macOS no longer takes. Switched on again and again, that would look
        as if the Mac had crashed. So it's asked first, and never done more than a few times in a row."""
        if not Q.CFMachPortIsValid(tap):  # macOS has closed it
            return False
        if not self._asleep and Q.CGEventTapIsEnabled(tap):
            return not was or bool(AX.AXIsProcessTrusted())
        now, self._asleep = time.monotonic(), False
        self._off = [t for t in self._off if now - t < _BRIEFLY_S] + [now]
        if len(self._off) > _MOST or not _trusted():
            return False
        Q.CGEventTapEnable(tap, True)
        return True

    def _watch(self, tap) -> None:
        """All that ever happens to a tap, from here to its end, in this one thread and between two turns of its loop. Never from another thread, and never from inside its own callback: macOS goes
        on with the tap when that returns, and with one that is gone by then, or with none at all, LibreWispr crashes. So it isn't kept anywhere that others could get it from."""
        source, was, lost = Q.CFMachPortCreateRunLoopSource(None, tap, 0), bool(AX.AXIsProcessTrusted()), False
        self._asleep, self._off, _state["taken"] = False, [], False
        Q.CFRunLoopAddSource(self._loop, source, Q.kCFRunLoopCommonModes)
        Q.CGEventTapEnable(tap, True)
        while not self._over.is_set() and not lost:
            with objc.autorelease_pool():
                ended = Q.CFRunLoopRunInMode(Q.kCFRunLoopDefaultMode, _LOOK_S, False)
            lost = not self._over.is_set() and (ended == Q.kCFRunLoopRunFinished or not self._may_go_on(tap, was))  # finished: there's nothing left to wait for
        Q.CFRunLoopRemoveSource(self._loop, source, Q.kCFRunLoopCommonModes)
        if Q.CFMachPortIsValid(tap):
            Q.CGEventTapEnable(tap, False)
            Q.CFMachPortInvalidate(tap)  # as long as it's there, macOS waits for it
        if lost:
            log("keys: macOS has taken them away")
            _state["taken"], _state["works"] = True, False
            self._swallowed.clear()
            if self._down:  # nobody will say when it's let go
                self._down = self._button = False
                self.on_key("up", time.monotonic())

    def deaf(self) -> str:
        """Why the dictation key can't be heard: "taken" by macOS, "secure" while another program keeps the keyboard to itself, or ""."""
        return "taken" if _state["taken"] else "secure" if self.name not in _BITS and secure() else ""

    def run(self) -> None:
        def callback(_proxy, kind, event, _ref):
            try:
                if kind in (Q.kCGEventTapDisabledByTimeout, Q.kCGEventTapDisabledByUserInput):  # what to do about it is decided when this is over: see _watch
                    self._asleep = True
                    Q.CFRunLoopStop(self._loop)
                    return event
                return None if self._handle(kind, event) else event
            except Exception as e:  # macOS can't do anything with a mistake of ours, and would end LibreWispr
                error(e, "keys")
                return event
        mask = 0
        for kind in (Q.kCGEventKeyDown, Q.kCGEventKeyUp, Q.kCGEventFlagsChanged, Q.kCGEventLeftMouseDown, Q.kCGEventOtherMouseDown, Q.kCGEventOtherMouseUp):
            mask |= Q.CGEventMaskBit(kind)
        self._loop = Q.CFRunLoopGetCurrent()
        while not self._over.is_set():
            with objc.autorelease_pool():
                if not _state["taken"] or _trusted():
                    tap = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGHeadInsertEventTap, Q.kCGEventTapOptionDefault, mask, callback, None)
                    if tap is not None:
                        self._watch(tap)
            self._over.wait(_PAUSE_S)  # not allowed yet, or not any more: keep trying, so granting access works without a restart


HTML = "public.html"
TRANSIENT = "org.nspasteboard.TransientType"  # nspasteboard.org: it's only there for a moment. Maccy, Alfred, Raycast and others don't keep what is marked like this


def _protocol(name: str) -> list:
    with suppress(Exception):
        return [objc.protocolNamed(name)]
    return []


class _Words(AppKit.NSObject, protocols=_protocol("NSPasteboardItemDataProvider")):
    """Hands our words over when an app comes for them, so that we know when that was. macOS takes no object for this that doesn't say in its class that it can."""

    def pasteboard_item_provideDataForType_(self, _board, item, kind):
        item.setString_forType_(self.words.html() if kind == HTML else self.words.fetched(), kind)


class _Active(AppKit.NSObject):
    def becameActive_(self, _notification):
        try:
            self.do()
        except Exception as e:  # as below
            error(e, "made active")

    def cameToFront_(self, notification):
        """Any program did. macOS and AppKit need not agree on that: should the one have us in front without telling the other, this is the only word of it."""
        try:
            app = notification.userInfo()[AppKit.NSWorkspaceApplicationKey]
            self.do() if app.processIdentifier() == os.getpid() else self.other(app)
        except Exception as e:
            error(e, "came to the front")


class _Opened(AppKit.NSObject):
    def handleReopen_withReplyEvent_(self, _event, _reply):
        try:
            self.do()
        except Exception as e:  # macOS can't do anything with a mistake of ours, and would end LibreWispr
            error(e, "opened again")


LOOKS_MS, HELPED_MS = 150, 300  # after LibreWispr was made active: when to look whether it has a window for that, and when to look whether giving the keyboard back has helped
ONE_S = 1.5  # a slow Mac tells of the same thing twice, a quarter of a second apart. So what comes so soon after the last time doesn't count again
PUSHES = 5  # so often it's tried, because macOS can refuse
FIGHTS, FORGETS_S = 2, 60  # so often in this time it's given back. A program that insists has its way then
# Parts of macOS that may be named in a report. What else somebody uses is their business.
_PARTS = {f"com.apple.{n}": n for n in ("finder", "dock", "Spotlight", "loginwindow", "systemuiserver", "controlcenter", "notificationcenterui", "UserNotificationCenter", "coreservices.uiagent", "systempreferences")}


class Desktop:
    sees_windows = True  # can other windows be looked at here?
    _read: tuple[int, list] = (0, [])  # what is on the clipboard, and its number then
    _before = 0  # the program that was in front last, before LibreWispr
    _sent = -9.0  # when go_to() brought another program to the front. That takes a moment

    def __init__(self):
        if os.environ.get(QUIETLY) and (us := AppKit.NSApplication.sharedApplication()).activationPolicy() == AppKit.NSApplicationActivationPolicyProhibited:
            us.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)  # run from its source it's no app to macOS. Qt would have seen to that

    def when_opened(self, do: Callable[[], None]) -> None:
        """Somebody opens LibreWispr while it's running: in Finder, Spotlight or the Dock, or with `open -a`. macOS then starts no second copy, it only sends an event, of which Qt says no more than
        that LibreWispr is active. Only once the event loop runs: macOS sets its own answers when that begins, and they'd take the place of this one."""
        try:
            self._opened = _Opened.alloc().init()  # macOS doesn't hold on to it
            self._opened.do = do
            AppKit.NSAppleEventManager.sharedAppleEventManager().setEventHandler_andSelector_forEventClass_andEventID_(self._opened, "handleReopen:withReplyEvent:", 0x61657674, 0x72617070)  # "aevt", "rapp"
        except Exception as e:
            _odd(e, "being opened again")

    def stay_behind(self, needed: Callable[[], bool]) -> None:
        """LibreWispr is only in front with a window that somebody types into, or that asks something: `needed` says whether there is one. Now and then macOS makes it the active program without any, for
        example a few seconds after a start in the background, and nobody has found out why. Then the words of the next dictation would go nowhere, so the keyboard goes to the program behind."""
        from PySide6.QtCore import QTimer
        self._needed, self._gave, self._pushes, self._how = needed, [], 0, ("", "")
        self._look = QTimer(singleShot=True)
        self._look.timeout.connect(self._look_behind)
        try:
            self._active = _Active.alloc().init()
            self._active.do, self._active.other = self._made_active, self._other_in_front
            AppKit.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(self._active, "becameActive:", AppKit.NSApplicationDidBecomeActiveNotification, None)
            spaces = AppKit.NSWorkspace.sharedWorkspace()
            spaces.notificationCenter().addObserver_selector_name_object_(self._active, "cameToFront:", AppKit.NSWorkspaceDidActivateApplicationNotification, None)
            if (now := spaces.frontmostApplication()) and now.processIdentifier() != os.getpid():
                self._other_in_front(now)
        except Exception as e:
            _odd(e, "being made active")

    def _other_in_front(self, app) -> None:
        if app.activationPolicy() == AppKit.NSApplicationActivationPolicyRegular:  # not one that only asks something and has no window afterwards
            self._before = int(app.processIdentifier())
        self._settled()

    def _made_active(self) -> None:
        if self._pushes or self._look.isActive() or self._needed():  # it's being seen to, or one of our windows was opened, as nearly always
            return
        self._look.start(LOOKS_MS)
        self._how = self._circumstances()  # as long as macOS still knows

    @staticmethod
    def _in_front() -> bool:
        return AppKit.NSApp.isActive() or bool(app := AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()) and app.processIdentifier() == os.getpid()

    def _look_behind(self) -> None:
        if not self._in_front():
            return self._settled()
        if AppKit.NSApp.modalWindow() or self._needed():
            self._pushes = 0
            return
        if AppKit.NSRunLoop.currentRunLoop().currentMode() == AppKit.NSEventTrackingRunLoopMode:  # a menu is open
            return self._look.start(HELPED_MS)
        now, to = time.monotonic(), self._behind()
        self._gave = [t for t in self._gave if now - t < FORGETS_S]
        if not to:
            return log("in front without a window, and there's no other program")
        if not self._pushes and len(self._gave) >= FIGHTS:
            return log("in front without a window again, and it stays there")
        if self._pushes >= PUSHES:
            return self._settled("that didn't help")
        if not self._pushes:
            log("in front without a window, so the keyboard goes back.", self._how[0])
            log("    ", self._how[1], keep=False)
        self._pushes += 1
        self._hand_to(to)
        if not self._pushes:  # it has come already
            return
        if self._pushes > 1:  # macOS may refuse that. With the permission that pressing keys needs anyway, it can be told without asking
            element = AX.AXUIElementCreateApplication(to)
            AX.AXUIElementSetMessagingTimeout(element, 0.15)
            AX.AXUIElementSetAttributeValue(element, "AXFrontmost", True)
        self._look.start(HELPED_MS)

    def _settled(self, how: str = "that helped") -> None:
        """Another program has the keyboard, or it isn't to be had."""
        if self._pushes:
            if self._pushes > 1:
                log(f"in front without a window: {how}, after {self._pushes} times")
            if not self._gave or time.monotonic() - self._gave[-1] > ONE_S:
                self._gave.append(time.monotonic())
            self._pushes = 0
            self._look.stop()

    def _circumstances(self) -> tuple[str, str]:
        """What macOS says about it, for whoever wants to find out why: for a report, so without the names of programs, and what only SOTTO_DEBUG shows."""
        def ask(what: Callable[[], object], otherwise: object = "?"):
            try:
                return what()
            except Exception:  # some of these can't be asked for every kind of event
                return otherwise

        def called(app) -> str:
            return "nobody" if app is None else "LibreWispr" if app.processIdentifier() == os.getpid() else str(app.bundleIdentifier() or app.localizedName() or "?")

        def letters(n: int) -> str:
            return n.to_bytes(4, "big").decode("latin-1")
        event, apple = ask(lambda: AppKit.NSApp.currentEvent(), None), ask(lambda: AppKit.NSAppleEventManager.sharedAppleEventManager().currentAppleEvent(), None)
        by = ask(lambda: AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(apple.attributeDescriptorForKeyword_(0x73706964).int32Value()), None) if apple else None  # "spid", who sent it
        spaces = ask(lambda: AppKit.NSWorkspace.sharedWorkspace(), None)
        bar, front = (ask(lambda q=q: called(getattr(spaces, q)())) for q in ("menuBarOwningApplication", "frontmostApplication"))
        before = ask(lambda: called(AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(self._before)))
        mouse = ask(lambda: AppKit.NSEvent.mouseLocation(), None)
        windows = [(type(w).__name__, w.level(), "key" if w.isKeyWindow() else "", "mouse" if ask(lambda w=w: AppKit.NSPointInRect(mouse, w.frame()), False) else "") for w in ask(lambda: AppKit.NSApp.windows(), []) if w.isVisible()]
        kept = [f"event {event.type()}/{ask(event.subtype) if event.type() in range(13, 17) else '-'}, {ask(lambda: AppKit.NSProcessInfo.processInfo().systemUptime() - event.timestamp(), 0):.1f} s old" if event else "no event",
                f"apple event {ask(lambda: letters(apple.eventClass()) + '/' + letters(apple.eventID()))}" if apple else "no apple event",
                f"before it {before if before in ('nobody', 'LibreWispr') else _PARTS.get(before, 'another program')}", f"mouse buttons {ask(lambda: AppKit.NSEvent.pressedMouseButtons())}", "windows " + ", ".join(" ".join(filter(None, map(str, w))) for w in windows)]
        return "; ".join(kept), f"the menu bar was {bar}'s, before it {before}, in front is {front}, active: {ask(lambda: AppKit.NSApp.isActive())}, asked by {called(by) if apple else 'nobody'}"

    def focused(self) -> dict | None:
        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if app is None:
            return None
        name, title = str(app.localizedName() or ""), ""
        element = AX.AXUIElementCreateApplication(app.processIdentifier())
        AX.AXUIElementSetMessagingTimeout(element, 0.15)
        err, window = AX.AXUIElementCopyAttributeValue(element, "AXFocusedWindow", None)
        if not err and window is not None:
            err, value = AX.AXUIElementCopyAttributeValue(window, "AXTitle", None)
            title = str(value or "") if not err else ""
        return {"class": name, "title": title, "terminal": False, "parts": any(n in name.lower() for n in _TERMINALS), "window": int(app.processIdentifier()), "pid": int(app.processIdentifier())}

    def around(self) -> tuple[str, str, str] | None:
        """What stands before and after the cursor, and what is marked. None in a password field, and where the program doesn't tell. Chrome, Slack and others only do so after they
        were asked to serve a screen reader, which makes them slower, so they aren't asked."""
        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if app is None or app.processIdentifier() == os.getpid():
            return None
        element = AX.AXUIElementCreateApplication(app.processIdentifier())
        AX.AXUIElementSetMessagingTimeout(element, 0.15)

        def ask(what: str):
            err, value = AX.AXUIElementCopyAttributeValue(box, what, None)
            return None if err else value
        box = element
        if (box := ask("AXFocusedUIElement")) is None or "AXSecureTextField" in (ask("AXRole"), ask("AXSubrole")):
            return None
        AX.AXUIElementSetMessagingTimeout(box, 0.15)
        if (chosen := ask("AXSelectedTextRange")) is None or (total := ask("AXNumberOfCharacters")) is None:
            return None
        ok, (at, long) = AX.AXValueGetValue(chosen, AX.kAXValueCFRangeType, None)
        if not ok:
            return None

        def part(begin: int, end: int) -> str:
            if end <= begin:
                return ""
            err, words = AX.AXUIElementCopyParameterizedAttributeValue(box, "AXStringForRange", AX.AXValueCreate(AX.kAXValueCFRangeType, (begin, end - begin)), None)
            if err or words is None:
                raise OSError("no text")
            return str(words)
        try:
            before, marked, after = part(max(0, at - 200), at), part(at, min(at + long, at + 200)), part(at + long, min(int(total), at + long + 80))
        except OSError:
            return None
        return ("", "", "") if not at and str(ask("AXPlaceholderValue") or "\0").startswith(after or "\1") else (before, after, marked)

    def programs(self) -> list[dict]:
        """[{"id", "app"}] of the programs that have a window, the one used last first. Only their names are asked for, not what is written on the windows."""
        out = []
        for w in Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements, Q.kCGNullWindowID) or []:
            if w.get("kCGWindowLayer", 1) == 0 and w.get("kCGWindowOwnerName") and w.get("kCGWindowOwnerPID"):
                out.append({"id": int(w["kCGWindowOwnerPID"]), "app": str(w["kCGWindowOwnerName"])})
        return out

    def go_to(self, program: int) -> None:
        """Bring one of those to the front."""
        self._sent = time.monotonic()
        self._hand_to(program)

    def _hand_to(self, program: int) -> None:
        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(program)
        if app and hasattr(AppKit.NSApp, "yieldActivationToApplication_"):  # since macOS 14, the one in front has to agree
            AppKit.NSApp.yieldActivationToApplication_(app)
        self._activate(program)

    def windows(self) -> list[dict]:
        """[{"id", "app", "title", "pid"}] of the windows someone could be showing slides in, the one in front first. Titles need the Screen Recording permission."""
        out = []
        for w in Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements, Q.kCGNullWindowID) or []:
            box, app = w.get("kCGWindowBounds", {}), str(w.get("kCGWindowOwnerName", ""))
            if w.get("kCGWindowLayer", 1) == 0 and app not in ("", "LibreWispr") and box.get("Width", 0) >= 300 and box.get("Height", 0) >= 200:
                out.append({"id": int(w["kCGWindowNumber"]), "app": app, "title": str(w.get("kCGWindowName", "") or app), "pid": int(w.get("kCGWindowOwnerPID", 0))})
        return out

    def front(self) -> int:
        """The window in front, as in windows()."""
        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        return next((w["id"] for w in self.windows() if app and w["pid"] == app.processIdentifier()), 0)

    glance = 200  # ms between looks at where a window is

    def place(self, window: int) -> dict | None:
        """Where a window is on the screen, in points: {"rect", "shown"}. None once it's closed. Needs no permission."""
        found = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionIncludingWindow, window)
        if not found:
            return None
        box = found[0].get("kCGWindowBounds", {})
        return {"rect": tuple(round(box.get(k, 0)) for k in ("X", "Y", "Width", "Height")), "shown": bool(found[0].get("kCGWindowIsOnscreen", False))}

    def untouched(self) -> float:
        """For how many seconds nobody has used the mouse or the keyboard, in any program. 0 if that isn't known."""
        return Q.CGEventSourceSecondsSinceLastEventType(Q.kCGEventSourceStateCombinedSessionState, 0xFFFFFFFF)  # any kind of event. Needs no permission

    def composited(self) -> bool:
        return True

    def to_front(self, window_id: int) -> None:
        """One of our own windows, with the keyboard."""
        AppKit.NSApp.activateIgnoringOtherApps_(True)
        self._window(window_id).makeKeyWindow()

    def back_to(self, pid: int) -> None:
        """Give the keyboard back to another app. macOS leaves it with LibreWispr after one of its windows had it. Was LibreWispr itself in front before that, its
        window gets it, and without one the program right behind it."""
        if not AppKit.NSApp.isActive():  # somebody has gone on somewhere else
            return
        if pid == os.getpid():
            if (ours := AppKit.NSApp.keyWindow()) and ours.isVisible() or time.monotonic() - self._sent < 2:
                return
            if left := next((w for w in AppKit.NSApp.windows() if w.level() == AppKit.NSNormalWindowLevel and w.isVisible() and w.canBecomeKeyWindow()), None):  # when a card closes, macOS doesn't see to that
                left.makeKeyWindow()
                return
            pid = self._behind()
        self._activate(pid)

    def _behind(self) -> int:
        """The program that was in front before LibreWispr. Should it have ended, the first one that has a window."""
        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(self._before) if self._before else None
        return self._before if app and not app.isTerminated() else next((p["id"] for p in self.programs() if p["id"] != os.getpid()), 0)

    @staticmethod
    def _activate(pid: int) -> None:
        if app := AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid):
            app.activateWithOptions_(0)

    def picture(self, window: int):
        """What a window shows, even behind others. None if it can't be read. macOS asks for the Screen Recording permission the first time."""
        return self._shoot("-l", str(window))

    def area(self, x: int, y: int, width: int, height: int):
        """What a part of the screen shows, in points."""
        return self._shoot("-R", f"{x},{y},{width},{height}")

    @staticmethod
    def _shoot(*what: str):
        import tempfile

        from PySide6.QtGui import QImage
        with tempfile.TemporaryDirectory(prefix="sotto-") as d:  # Apple's own tool: the function for this is gone from current versions
            try:
                subprocess.run(["/usr/sbin/screencapture", "-x", "-o", "-t", "png", *what, f"{d}/w.png"], timeout=5, capture_output=True)
            except (OSError, subprocess.TimeoutExpired):
                return None
            image = QImage(f"{d}/w.png")
        return None if image.isNull() else image

    def modifiers_down(self) -> bool:
        # Both have to agree. The session's own state also counts keys that programs pressed, and can keep them after they were let go.
        return bool(Q.CGEventSourceFlagsState(Q.kCGEventSourceStateCombinedSessionState)
                    & Q.CGEventSourceFlagsState(Q.kCGEventSourceStateHIDSystemState) & _MODS)

    def key_down(self, name: str) -> bool:
        if name in _MASKS:  # left or right isn't reported here, only that one of them is down
            return bool(Q.CGEventSourceFlagsState(Q.kCGEventSourceStateCombinedSessionState) & _MASKS[name])
        return bool(Q.CGEventSourceKeyState(Q.kCGEventSourceStateCombinedSessionState, _CODES.get(name, 61)))

    def clipboard_serial(self) -> int:
        """Goes up whenever anyone copies something."""
        return int(AppKit.NSPasteboard.generalPasteboard().changeCount())

    def put(self, words) -> bool:
        """Our own words, for as long as it takes to paste them, with the mark that keeps them out of clipboard histories. Qt can't set one here.
        False if that didn't work: then they go there without it, because arriving matters more."""
        with suppress(Exception):
            board, item, self._words = AppKit.NSPasteboard.generalPasteboard(), AppKit.NSPasteboardItem.alloc().init(), _Words.alloc().init()
            self._words.words = words
            if not item.setDataProvider_forTypes_(self._words, [*([HTML] if words.hasHtml() else []), AppKit.NSPasteboardTypeString]):
                return False
            item.setData_forType_(AppKit.NSData.data(), TRANSIENT)
            board.clearContents()
            return bool(board.writeObjects_([item]))
        return False

    def guarded(self) -> bool:
        """Has something been copied that macOS doesn't let LibreWispr read? Since macOS 15.4 that's a choice in its settings, "Paste from Other Apps". What can't be read can't be put back, so
        nothing may take its place. Where macOS asks somebody each time, that counts as well: nobody wants a question with every dictation."""
        with suppress(Exception):
            board = AppKit.NSPasteboard.generalPasteboard()
            if not any(item.types() for item in board.pasteboardItems() or []):
                return False
            if hasattr(board, "accessBehavior") and (may := board.accessBehavior()):  # 0: nobody was asked yet, 1: ask, 2: always allow, 3: always deny
                return may != 2
            serial = self.clipboard_serial()
            self._read = serial, self.kept(2)
            return not self._read[1]
        return False

    def kept(self, seconds: float) -> list[list[tuple]]:
        """What the user has copied, in every form there is. Qt only knows the usual ones. It would leave out, for one, the mark that says that it's a password."""
        (serial, read), self._read = self._read, (0, [])
        if read and serial == self.clipboard_serial():  # guarded() has just done it
            return read
        end, out = time.monotonic() + seconds, []
        with suppress(Exception):
            for item in AppKit.NSPasteboard.generalPasteboard().pasteboardItems() or []:
                forms = [(kind, data) for kind in item.types() if time.monotonic() < end and (data := item.dataForType_(kind)) is not None]
                out += [forms] if forms else []
        return out

    def put_back(self, kept: list[list[tuple]]) -> bool:
        """The same again, form by form, and without any mark of ours."""
        with suppress(Exception):
            items = []
            for forms in kept:
                items.append(item := AppKit.NSPasteboardItem.alloc().init())
                for kind, data in forms:
                    item.setData_forType_(data, kind)
            board = AppKit.NSPasteboard.generalPasteboard()
            board.clearContents()
            return bool(board.writeObjects_(items))
        return False

    def clicked(self) -> bool:
        return False  # the event tap reports clicks

    def paste(self, target: dict) -> None:
        self._press(key_for("v"))

    @staticmethod
    def refuses(target: dict) -> str:
        """Why nothing can be pasted there, "" if nothing speaks against it."""
        return "" if AX.AXIsProcessTrusted() or Q.CGPreflightPostEventAccess() else "macOS doesn't let LibreWispr type into your other apps yet"

    @staticmethod
    def in_front(target: dict) -> list[dict[int, str]]:
        """What runs in the foreground of a terminal's window: see project.in_front."""
        if not any(n in target["class"].lower() for n in _TERMINALS):
            return []
        return project.in_front(target["pid"], "iTermServer" if "iterm" in target["class"].lower() else "")

    def paste_picture(self, target: dict, space: bool = False) -> None:
        """The keys that coding agents have for a picture: Command+V belongs to the terminal."""
        source, v = Q.CGEventSourceCreate(Q.kCGEventSourceStatePrivate), key_for("v")
        for key, down in (*(((_SPACE, True), (_SPACE, False)) if space else ()), (59, True), (v, True), (v, False), (59, False)):
            e = Q.CGEventCreateKeyboardEvent(source, key, down)
            Q.CGEventSetFlags(e, Q.kCGEventFlagMaskControl if key == v or key == 59 and down else 0)
            if key == 59:
                Q.CGEventSetType(e, Q.kCGEventFlagsChanged)
            Q.CGEventSetIntegerValueField(e, Q.kCGEventSourceUserData, _OURS)
            Q.CGEventPost(Q.kCGSessionEventTap, e)

    def copy(self, target: dict) -> None:
        self._press(key_for("c"))

    @staticmethod
    def type_out(words: str, stopped=lambda: False) -> bool:
        """Press a key for every character, for windows that refuse a paste, such as remote desktops and virtual machines."""
        source = Q.CGEventSourceCreate(Q.kCGEventSourceStatePrivate)
        for ch in words.replace("\r\n", "\n"):
            if stopped():
                break
            code, shifted = _US.get(ch, (0, False))  # where it is on a US keyboard, for programs that only look at the key
            for down in (True, False):
                e = Q.CGEventCreateKeyboardEvent(source, code, down)
                Q.CGEventSetFlags(e, Q.kCGEventFlagMaskShift if shifted else 0)
                if ch not in "\n\t":
                    Q.CGEventKeyboardSetUnicodeString(e, len(ch.encode("utf-16-le")) // 2, ch)
                Q.CGEventSetIntegerValueField(e, Q.kCGEventSourceUserData, _OURS)
                Q.CGEventPost(Q.kCGSessionEventTap, e)
                time.sleep(0.008)
        return True

    def press_enter(self) -> None:
        self._press(36, command=False)

    def undo(self, target: dict) -> None:
        self._press(key_for("z"))

    def shift_down(self) -> bool:
        return bool(Q.CGEventSourceFlagsState(Q.kCGEventSourceStateCombinedSessionState) & Q.kCGEventFlagMaskShift)

    def _press(self, code: int, command: bool = True) -> None:
        source = Q.CGEventSourceCreate(Q.kCGEventSourceStatePrivate)
        # Command is let go at the end like a real key. Otherwise macOS goes on reporting it as held.
        for key, down in ((code, True), (code, False), *([(55, False)] if command else [])):
            e = Q.CGEventCreateKeyboardEvent(source, key, down)
            Q.CGEventSetFlags(e, Q.kCGEventFlagMaskCommand if command and key == code else 0)
            if key != code:
                Q.CGEventSetType(e, Q.kCGEventFlagsChanged)
            Q.CGEventSetIntegerValueField(e, Q.kCGEventSourceUserData, _OURS)
            Q.CGEventPost(Q.kCGSessionEventTap, e)

    def _window(self, window_id: int):
        view = objc.objc_object(c_void_p=window_id)
        return view.window()

    def overlay(self, window_id: int) -> None:
        win = self._window(window_id)
        win.setLevel_(AppKit.NSStatusWindowLevel)
        win.setHidesOnDeactivate_(False)
        win.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
                                   | AppKit.NSWindowCollectionBehaviorStationary)
        win.setIgnoresMouseEvents_(True)
        if not win.canBecomeKeyWindow():  # then a click on it leaves the keyboard with the program in front, too. Otherwise macOS makes LibreWispr the active one, and the words go nowhere
            with suppress(Exception):
                win.setStyleMask_(win.styleMask() | AppKit.NSWindowStyleMaskNonactivatingPanel)
                win._setPreventsActivation_(True)  # macOS itself only looks at the mask as the window is made, and that's Qt's work: philz.blog/nspanel-nonactivating-style-mask-flag

    def click_through(self, window_id: int, on: bool) -> None:
        self._window(window_id).setIgnoresMouseEvents_(on)
