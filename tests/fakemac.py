"""Just enough of macOS to load desktop/macos.py elsewhere: its clipboard, its list of allowed apps, and events with their flags."""
import contextlib
import importlib.util
import queue
import sys
import threading
import time
import types
import weakref
from pathlib import Path


class Item:
    """NSPasteboardItem. Bound to the clipboard it was written to, so a second time is an error."""

    def __init__(self):
        self.forms, self.from_, self.written = {}, None, False
        self.of = None  # the clipboard, if somebody else has copied this

    alloc = classmethod(lambda cls: cls())

    def init(self):
        return self

    def types(self):
        return list(self.forms)

    def setData_forType_(self, data, kind):
        self.forms[kind] = data

    setString_forType_ = setData_forType_

    def setDataProvider_forTypes_(self, provider, kinds):
        """As in macOS: no, if its class doesn't say that it can do this."""
        if "NSPasteboardItemDataProvider" not in provider.protocols:
            return False
        self.from_ = provider
        self.forms.update(dict.fromkeys(kinds))
        return True

    def dataForType_(self, kind):
        if self.of and not self.of.may_read:
            return None
        if self.forms.get(kind) is None and self.from_:
            self.from_.pasteboard_item_provideDataForType_(None, self, kind)
        return self.forms.get(kind)


class NSObject:
    protocols = ()

    def __init_subclass__(cls, protocols=(), **more):
        super().__init_subclass__(**more)
        cls.protocols = protocols

    alloc = classmethod(lambda cls: cls())

    def init(self):
        return self


class Board:
    def __init__(self):
        self.items, self.count = [], 1
        self.may_read = True  # what others have copied. Otherwise the kinds are listed, and the data isn't there

    def privacy(self, choice):
        """From macOS 15.4 on: what is chosen under "Paste from Other Apps". 0: nothing yet, 1: ask, 2: always allow, 3: always deny."""
        self.accessBehavior = lambda: choice
        self.may_read = choice in (0, 2)

    def generalPasteboard(self):
        return self

    def pasteboardItems(self):
        return self.items

    def changeCount(self):
        return self.count

    def clearContents(self):
        self.items, self.count = [], self.count + 1

    def writeObjects_(self, items):
        assert not any(i.written for i in items)
        for i in items:
            i.written = True
        self.items += items
        return True

    def copy(self, *items):
        """The user copies something in another app."""
        self.clearContents()
        for forms in items:
            i = Item()
            i.forms, i.of = dict(forms), self
            self.writeObjects_([i])


ALPHABETS = {"en": "", "de": "äöüß", "pl": "ąćęłńóśźż", "fr": "àâæçéèêëîïôœùûüÿ", "es": "áéíñóúü", "it": "àèéìòóù", "uk": "абвгґдеєжзиіїйклмнопрстуфхцчшщьюя", "hr": "čćđšž", "cs": "áčďéěíňóřšťúůýž", "lv": "āčēģīķļņšūž",
             "tr": "çğıöşü", "el": "αβγδεζηθικλμνξοπρστυφχψωςάέήίόύώϊϋ"}


class CharacterSet:
    """What a locale says about its letters. PyObjC hands it over as a thing of CoreFoundation, and the methods that Apple describes for NSCharacterSet can't be called on that. On a real Mac this
    kept LibreWispr from starting."""

    def __init__(self, letters):
        self.letters = {c for small in {*"abcdefghijklmnopqrstuvwxyz", *letters} for c in (small, small.upper())}  # capitals too: a French Ï on J counted as a letter that people need

    def _not_here(self, *_):
        raise TypeError("Expecting instance of __NSCFCharacterSet as self, got one of CFMutableCharacterSetRef")
    characterIsMember_ = longCharacterIsMember_ = bitmapRepresentation = _not_here


def is_member(letters, sign):
    """CFCharacterSetIsLongCharacterMember, as PyObjC describes it: a set, and a number."""
    if not isinstance(letters, CharacterSet) or not isinstance(sign, int):
        raise ValueError("depythonifying")
    return chr(sign) in letters.letters


class AppleEvents:
    """NSAppleEventManager: who is told when somebody opens the program that is running already. It holds on to nobody, and when the event loop begins, AppKit's own answers replace what was set before that."""

    def __init__(self):
        self.table = {}

    def sharedAppleEventManager(self):
        return self

    def setEventHandler_andSelector_forEventClass_andEventID_(self, handler, selector, kind, event):
        self.table[kind.to_bytes(4, "big") + event.to_bytes(4, "big")] = weakref.ref(handler), selector

    def loop_begins(self):
        self.table[b"aevtrapp"] = lambda: None, ""

    def opened_again(self):
        """Finder, Spotlight, the Dock, or `open -a`."""
        who, selector = self.table[b"aevtrapp"]
        if handler := who():
            getattr(handler, selector.replace(":", "_"))("the event", "the reply")


class Constants(types.ModuleType):
    """Every constant that is asked for is a number of its own."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        value = 1 << 40 + len(vars(self))
        setattr(self, name, value)
        return value


class Crash(BaseException):
    """Here, macOS would have ended the program. No `except Exception` gets around that."""


class Taps:
    """What macOS does with programs that want every key: as long as one's tap is switched on, all keys wait for its answer. Taken out of the list of allowed programs, it's switched off, and told so.
    It's as strict as the real thing: a tap that is None or gone, or one that is given up inside its own callback or by another thread than its own, is a crash."""

    def __init__(self, mac, quartz):
        self.mac, self.quartz, self.all, self.turns, self.stale = mac, quartz, [], [], False  # turns: what happens, one after the other. stale: macOS says "allowed" when it's asked, and it isn't so
        self.queue, self.stopped, self.inside, self.crashed = queue.Queue(), False, None, []
        self.live = False  # the loop waits for what comes, as a real one
        quartz.CGEventTapCreate = lambda _a, _b, _c, _mask, callback, _d: self.make(callback)
        quartz.CGEventTapEnable = self.enable
        quartz.CGEventTapIsEnabled = lambda tap: self.there(tap)["on"]
        quartz.CGEventMaskBit = lambda kind: 0
        quartz.CFMachPortCreateRunLoopSource = lambda _a, tap, _b: self.there(tap)
        quartz.CFMachPortIsValid = lambda tap: tap["there"] if tap is not None else self.crash("a tap that is None")
        quartz.CFMachPortInvalidate = self.end
        quartz.CFRunLoopAddSource = lambda _loop, tap, _mode: self.there(tap).update(heard=True)
        quartz.CFRunLoopRemoveSource = lambda _loop, tap, _mode: self.own(tap).update(heard=False)
        quartz.CFRunLoopGetCurrent = lambda: "the loop"
        quartz.CFRunLoopStop = lambda loop: self.stop(loop)
        quartz.CFRunLoopRunInMode = self.run

    def crash(self, why):
        self.crashed.append(why)
        raise Crash(why)

    def there(self, tap):
        return tap if tap is not None and tap["there"] else self.crash("a tap that is None" if tap is None else "a tap that is gone")

    def own(self, tap):
        if self.inside is tap:
            self.crash("given up inside its own callback")
        if tap["thread"] != threading.get_ident():
            self.crash("given up by another thread")
        return tap

    def make(self, callback):
        if not self.mac.listed:
            return None
        self.all.append({"on": True, "there": True, "heard": False, "callback": callback, "thread": threading.get_ident()})
        return self.all[-1]

    def enable(self, tap, on):
        if self.there(tap)["thread"] != threading.get_ident():
            self.crash("switched by another thread, and its own may be closing it at that moment")
        if tap["on"] and not on:
            self.queue.put((tap, self.quartz.kCGEventTapDisabledByUserInput, None))  # which it's told as well
        tap["on"] = on

    def end(self, tap):
        self.own(self.there(tap))["there"] = False

    def stop(self, loop):
        if loop is None:
            self.crash("a loop that is None")
        self.stopped = True
        self.queue.put(None)

    def run(self, _mode, seconds, _once):
        self.stopped = False
        if not any(t["heard"] and t["there"] for t in self.all):
            return self.quartz.kCFRunLoopRunFinished
        if self.turns:
            self.turns.pop(0)()
        end = time.monotonic() + (seconds if self.live else 0)
        while not self.stopped and (self.live or not self.queue.empty()):
            try:
                got = self.queue.get(timeout=max(0.001, end - time.monotonic()))
            except queue.Empty:
                break
            if got:
                self._call(*got)
        return self.quartz.kCFRunLoopRunStopped if self.stopped else self.quartz.kCFRunLoopRunTimedOut

    def _call(self, tap, kind, event):
        if tap["heard"] and tap["there"]:
            self.inside = tap
            try:
                return tap["callback"](None, kind, event, None)
            finally:
                self.inside = None

    def says(self, kind, event=None):
        """To the one that is there."""
        return self._call(self.all[-1], kind, event or {"flags": 0})

    def switched_off(self):
        self.all[-1]["on"] = False
        self.says(self.quartz.kCGEventTapDisabledByTimeout)

    @property
    def waiting(self):
        """Do the keys of the whole Mac wait for LibreWispr?"""
        return any(t["on"] and t["there"] for t in self.all)


def load(monkeypatch, tmp_path, listed=True, version="26.4"):
    mac = types.SimpleNamespace(listed=listed, posts=listed, board=Board(), version=version, prefs={}, calls=[], events=AppleEvents())
    ax, objc, appkit, quartz = types.ModuleType("ApplicationServices"), types.ModuleType("objc"), types.ModuleType("AppKit"), Constants("Quartz")
    mac.taps = Taps(mac, quartz)
    ax.AXIsProcessTrusted = lambda: mac.listed or mac.taps.stale
    ax.AXUIElementCreateSystemWide, ax.AXUIElementSetMessagingTimeout = object, lambda *a: 0
    ax.AXUIElementCopyAttributeValue = lambda *a: (0 if mac.listed else -25211, None)
    mac.access = 3  # the microphone: allowed
    objc.autorelease_pool, objc.loadBundle = contextlib.nullcontext, lambda *a, **k: None
    objc.lookUpClass = lambda name: types.SimpleNamespace(authorizationStatusForMediaType_=lambda kind: mac.access if kind == "soun" else None)
    quartz.CGPreflightPostEventAccess = lambda: mac.posts
    quartz.kCGEventFlagMaskShift, quartz.kCGEventFlagMaskControl, quartz.kCGEventFlagMaskAlternate, quartz.kCGEventFlagMaskCommand, quartz.kCGEventFlagMaskSecondaryFn = 0x20000, 0x40000, 0x80000, 0x100000, 0x800000
    quartz.CGEventGetFlags, quartz.CGEventGetIntegerValueField = (lambda e: e["flags"]), lambda e, field: e.get(field, 0)
    appkit.NSObject, objc.protocolNamed = NSObject, lambda name: name
    appkit.NSPasteboard, appkit.NSPasteboardItem = mac.board, Item
    appkit.NSAppleEventManager, appkit.NSLocaleExemplarCharacterSet = mac.events, "kCFLocaleExemplarCharacterSetKey"
    appkit.NSLocale = types.SimpleNamespace(localeWithLocaleIdentifier_=lambda name: types.SimpleNamespace(
        objectForKey_={"kCFLocaleExemplarCharacterSetKey": CharacterSet(ALPHABETS[name])}.get))
    appkit.NSPasteboardTypeString = "public.utf8-plain-text"
    appkit.NSData = types.SimpleNamespace(data=lambda: b"")
    cf = types.ModuleType("CoreFoundation")
    cf.CFPreferencesCopyAppValue = lambda key, domain: mac.prefs.get((domain, key))
    cf.CFPreferencesSetAppValue = lambda key, value, domain: mac.prefs.update({(domain, key): value})
    cf.CFCharacterSetIsLongCharacterMember = is_member
    cf.CFPreferencesAppSynchronize = lambda domain: mac.calls.append(domain)
    for name, module in (("CoreFoundation", cf), ("ApplicationServices", ax), ("objc", objc), ("AppKit", appkit), ("Quartz", quartz)):
        monkeypatch.setitem(sys.modules, name, module)

    def no_library(name, *a, **k):
        raise OSError(name)

    def start():
        """LibreWispr, started anew."""
        spec = importlib.util.spec_from_file_location("sotto.desktop.macos", Path(__file__).parents[1] / "sotto/desktop/macos.py")
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, "sotto.desktop.macos", module)
        spec.loader.exec_module(module)
        monkeypatch.setattr(module.subprocess, "run", lambda *a, **k: types.SimpleNamespace(stdout=mac.version + "\n"))
        module._ALLOWED, module._GLOBE = tmp_path / "allowed", tmp_path / "globe"
        monkeypatch.setattr(module.ctypes, "CDLL", no_library)
        module._before = False
        return module
    mac.start, mac.quartz = start, quartz
    return mac
