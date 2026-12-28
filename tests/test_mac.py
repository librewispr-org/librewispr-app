"""What is particular to macOS, with stand-ins for its clipboard and its list of allowed apps. The real clipboard: tests/tools/clipboard.py, on GitHub."""
import os
import sys
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QCoreApplication, QMimeData, QUrl
from PySide6.QtWidgets import QApplication

import fakemac
from sotto import app, engine, start


@pytest.fixture
def mac(monkeypatch, tmp_path):
    return fakemac.load(monkeypatch, tmp_path)


@pytest.mark.parametrize("version, page", [("15.7", "Accessibility"), ("26.4", "Accessibility"), ("27.0", "Device Control & Data Access"), ("27.2.1", "Device Control & Data Access"),
                                           ("27.3", "System & App Protection Override"), ("28", "System & App Protection Override")])
def test_the_page_is_called_what_this_mac_calls_it(mac, version, page):
    mac.version, mac.listed, mac.posts = version, False, False
    said = mac.start().permission()
    assert f"macOS calls it {page}." in said
    assert ("Choose Override System Protections. With Choose Apps, the key does nothing" in said) == (page.startswith("System"))
    mac.listed = mac.posts = True
    assert mac.start().permission() == ""


def test_an_update_that_took_the_permission_away(mac, monkeypatch):
    m = mac.start()
    assert m.permission() == "" and m._ALLOWED.read_text() == m.__version__
    mac.listed = mac.posts = False
    assert "Since the update" not in mac.start().permission(), "taken away by hand, so there's nothing to explain"
    m = mac.start()
    m.__version__ = "99.0"
    said = m.permission()
    assert said.startswith("Since the update") and "minus button" in said and "add it again with +" in said and "Accessibility" in said
    mac.version = "27.3"
    m = mac.start()
    m.__version__ = "99.0"
    assert "Choose Override System Protections" in m.permission()
    mac.listed = mac.posts = True
    assert m.permission() == "" and m._ALLOWED.read_text() == "99.0"


def test_somebody_who_comes_from_a_version_that_wrote_nothing_down(mac):
    mac.listed = mac.posts = False
    m = mac.start()
    m._before = True
    assert "If it's in the list already, take LibreWispr out" in m.permission()


def test_allowed_for_some_apps_only(mac):
    """From 27.3 on. macOS says yes when it's asked, but no key ever arrives."""
    mac.version, mac.posts = "27.3", False
    m = mac.start()
    assert "allowed for some apps only" in m.permission() and m._last_allowed() == ""
    mac.listed = False  # taken out of the list
    assert "macOS calls it" in m.permission()
    mac.listed = True  # and added again. macOS only says whether that's enough after a new start
    assert "quit LibreWispr and open it again" in m.permission()
    m._state["works"] = True  # but a key that arrives is proof
    assert m.permission() == ""
    mac.version = "26.4"
    assert mac.start().permission() == "", "before 27.3, there was no such choice"


@pytest.fixture
def desk(mac, window, monkeypatch):
    """The engine with the clipboard of a Mac."""
    w, m = window(), mac.start()
    real = m.Desktop()
    pasted = []

    class Desk:
        put, kept, put_back, clipboard_serial = real.put, real.kept, real.put_back, real.clipboard_serial
        front = {"class": "TextEdit", "title": "", "terminal": False, "window": 1, "pid": 0}
        focused = staticmethod(lambda: Desk.front)
        modifiers_down = clicked = staticmethod(lambda: False)
        key_down = staticmethod(lambda _: False)
        paste = staticmethod(lambda target: engine.QTimer.singleShot(20, lambda: pasted.append(mac.board.items[0].dataForType_("public.utf8-plain-text"))))
    w.engine.desktop, w.pasted, w.mac, w.module = Desk(), pasted, mac, m
    monkeypatch.setattr(engine, "QGuiApplication", type("App", (), {"clipboard": staticmethod(lambda: Qt(mac.board))}))
    return w


class Qt:
    """What Qt sees of it: the usual forms only."""

    def __init__(self, board):
        self.board = board

    def mimeData(self):
        data = QMimeData()
        for item in self.board.items:
            if text := item.forms.get("public.utf8-plain-text"):
                data.setText(text)
        return data

    def setMimeData(self, data, *_):
        self.board.copy({"public.utf8-plain-text": data.text(), "com.trolltech.anymime": b""})

    def clear(self):
        self.board.clearContents()


def test_only_a_window_that_asks_for_it_takes_the_keyboard(mac, monkeypatch):
    """Qt makes the whole program active whenever it raises a window. A message at the pill then took the keyboard from the program in front, and the next words went nowhere."""
    monkeypatch.setenv("QT_MAC_SET_RAISE_PROCESS", "1")
    m, did = mac.start(), []
    assert m.os.environ["QT_MAC_SET_RAISE_PROCESS"] == "0"
    m.AppKit.NSApp = SimpleNamespace(activateIgnoringOtherApps_=lambda on: did.append("active"))
    desktop = m.Desktop.__new__(m.Desktop)
    desktop._window = lambda id_: SimpleNamespace(makeKeyWindow=lambda: did.append(id_))
    desktop.to_front(7)
    assert did == ["active", 7]


@pytest.mark.parametrize("before, active, has, window, now", [
    (31, True, None, None, 31), (31, True, None, "open", 31),  # a card opened over another program, whether or not LibreWispr's window lies behind that
    (31, False, None, None, None),  # somebody clicked into another one while the card was still there
    (0, True, "the window", "open", None), (0, True, None, "open", "ours"), (0, True, "the card", "open", "ours"),  # LibreWispr was in front itself, and macOS gives its window the keyboard or doesn't
    (0, True, None, "closed", 52), (0, True, "the card", "closed", 52)])  # without that window, nothing would have it
def test_whoever_had_the_keyboard_before_gets_it_back(mac, monkeypatch, before, active, has, window, now):
    m, did = mac.start(), []

    def one(name, level, seen, takes=True):
        return SimpleNamespace(level=lambda: level, isVisible=lambda: seen, canBecomeKeyWindow=lambda: takes, makeKeyWindow=lambda: did.append(name))
    m.AppKit.NSNormalWindowLevel = 0
    ours = {"the icon in the menu bar": one("the icon", 25, True), "the pill": one("the pill", 25, True, False), "the card": one("the card", 3, False), "the window": one("ours", 0, window == "open")}
    m.AppKit.NSApp = SimpleNamespace(isActive=lambda: active, keyWindow=lambda: ours.get(has), windows=lambda: list(ours.values()))
    m.AppKit.NSRunningApplication = SimpleNamespace(runningApplicationWithProcessIdentifier_=lambda pid: SimpleNamespace(activateWithOptions_=lambda _: did.append(pid)) if pid else None)
    desktop = m.Desktop()
    monkeypatch.setattr(desktop, "programs", lambda: [{"id": os.getpid(), "app": "LibreWispr"}, {"id": 52, "app": "Mail"}, {"id": 31, "app": "TextEdit"}])
    desktop.back_to(before or os.getpid())
    assert did == ([now] if now else [])
    did.clear()
    desktop.go_to(31)  # the end of the first run: this program, please, and then the window closes
    desktop.back_to(os.getpid())
    assert did == [31]


def test_a_card_that_follows_another_one_keeps_the_keyboard(window, monkeypatch):
    """The first one gives it back a moment after it has gone, and by then the second is there."""
    w, given = window(), []
    w.engine.desktop = SimpleNamespace(back_to=given.append, to_front=lambda _: None)
    monkeypatch.setattr(engine, "MAC", True)
    a = app.App.__new__(app.App)
    a.engine, card = w.engine, SimpleNamespace(raise_=lambda: None, requestActivate=lambda: None, winId=lambda: 5)
    w.engine.give_back({"window": 31})
    a._to_front(card)
    assert not w.wait(lambda: given, 0.3)
    w.engine.give_back({"window": 31})
    assert w.wait(lambda: given == [31], 1)


def test_a_card_in_the_place_of_another_one_knows_who_had_the_keyboard_before_both():
    """It has only seen the other card in front, and that's gone. LibreWispr's window would have come up instead of the program somebody was working in."""
    program, first, a = {"window": 31}, {"window": os.getpid()}, app.App.__new__(app.App)
    a.choices = a.right = SimpleNamespace()
    a._open_card = lambda card: None
    a.capture, a.fix = (SimpleNamespace(isOpen=True, before=program, close=lambda: None), SimpleNamespace(isOpen=True, front=first, close=lambda: None))
    a._show_fix()
    assert a.fix.front == program
    a.capture.before = first
    a._show_card()
    assert a.capture.before == program
    a.fix.isOpen, a.capture.before = False, first
    a._show_card()
    assert a.capture.before == first, "there was no other card"


class Stage:
    """A Mac with TextEdit in front, on which something makes LibreWispr the active program. Everything it needs is in here, also the log, so it doesn't matter what ran before it."""

    def __init__(self, m, monkeypatch):
        self.active, self.menu, self.modal, self.needed, self.given, self.told, self.log = False, False, None, False, [], [], []
        self.refuses, self.unheard = 0, False  # so often macOS doesn't do it. unheard: macOS has us in front, and AppKit knows nothing of it
        self.qt = QCoreApplication.instance() or QApplication([])
        for name, value in (("LOOKS_MS", 15), ("HELPED_MS", 30), ("log", lambda *what, keep=True: self.log.append((" ".join(map(str, what)), keep)))):
            monkeypatch.setattr(m, name, value)
        kit, ax, icon = m.AppKit, m.AX, SimpleNamespace(level=lambda: 25, isVisible=lambda: True, isKeyWindow=lambda: False, canBecomeKeyWindow=lambda: False, frame=lambda: "up there")
        event = SimpleNamespace(type=lambda: 13, subtype=lambda: 1, timestamp=lambda: 99.5)
        self.us = SimpleNamespace(processIdentifier=os.getpid)
        self.apps = {pid: self.app(pid, name, policy) for pid, name, policy in ((52, "com.apple.TextEdit", 0), (31, "org.example.mail", 0), (77, "com.apple.UserNotificationCenter", 1))}
        self.front = self.apps[52]
        kit.NSNormalWindowLevel, kit.NSEventTrackingRunLoopMode, kit.NSApplicationDidBecomeActiveNotification, kit.NSApplicationActivationPolicyRegular = 0, "tracking", "became active", 0
        kit.NSApp = SimpleNamespace(isActive=lambda: self.active, modalWindow=lambda: self.modal, keyWindow=lambda: None, windows=lambda: [icon], currentEvent=lambda: event, yieldActivationToApplication_=lambda app: None)
        kit.NSRunLoop = SimpleNamespace(currentRunLoop=lambda: SimpleNamespace(currentMode=lambda: "tracking" if self.menu else "usual"))
        kit.NSNotificationCenter = SimpleNamespace(defaultCenter=lambda: SimpleNamespace(addObserver_selector_name_object_=lambda who, what, name, _: self.told.append((who, what.replace(":", "_"), name))))
        kit.NSRunningApplication = SimpleNamespace(runningApplicationWithProcessIdentifier_=self.apps.get)
        kit.NSWorkspaceDidActivateApplicationNotification, kit.NSWorkspaceApplicationKey = "came to the front", "who"
        kit.NSWorkspace = SimpleNamespace(sharedWorkspace=lambda: SimpleNamespace(menuBarOwningApplication=lambda: self.apps[52], frontmostApplication=lambda: self.us if self.active or self.unheard else self.front,
                                                                                  notificationCenter=kit.NSNotificationCenter.defaultCenter))
        kit.NSEvent = SimpleNamespace(mouseLocation=lambda: "there", pressedMouseButtons=lambda: 0)
        kit.NSPointInRect = lambda point, frame: frame == "up there"
        kit.NSProcessInfo = SimpleNamespace(processInfo=lambda: SimpleNamespace(systemUptime=lambda: 100.0))
        ax.AXUIElementCreateApplication, ax.AXUIElementSetAttributeValue = lambda pid: pid, lambda pid, what, on: self.told_directly.append((pid, what, on))
        self.told_directly = []
        self.desktop = m.Desktop()
        monkeypatch.setattr(self.desktop, "programs", lambda: [{"id": 31, "app": "Mail"}, {"id": 52, "app": "TextEdit"}])  # Mail's window lies on top
        self.desktop.stay_behind(lambda: self.needed)

    def app(self, pid, name, policy):
        return SimpleNamespace(processIdentifier=lambda: pid, bundleIdentifier=lambda: name, activationPolicy=lambda: policy, isTerminated=lambda: False, activateWithOptions_=lambda _: self.give(pid))

    def give(self, pid):
        """macOS is asked to bring this one to the front."""
        self.given.append(pid)
        if self.refuses:
            self.refuses -= 1
        else:
            self.use(pid)

    def use(self, pid):
        """This program is in front from now on, whoever wanted it."""
        self.front, self.active, self.unheard = self.apps[pid], False, False
        self.tell("came to the front", self.front)

    def push(self):
        self.active = True
        self.tell("became active", None)
        self.tell("came to the front", self.us)

    def tell(self, news, about):
        for who, what, name in list(self.told):
            if name == news:
                getattr(who, what)(SimpleNamespace(userInfo=lambda: {"who": about}))

    def wait(self, until=lambda: False, seconds=0.15):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not until():
            self.qt.processEvents()
            time.sleep(0.002)
        return bool(until())

    @property
    def lines(self):
        """What a report would say."""
        return [line for line, keep in self.log if keep]

    @property
    def quiet(self):
        return not self.desktop._look.isActive()


@pytest.fixture
def stage(mac, monkeypatch):
    s = Stage(mac.start(), monkeypatch)
    yield s
    s.desktop._look.stop()


def test_made_active_without_a_window_the_keyboard_goes_back_at_once(stage):
    """On some starts macOS brought LibreWispr to the front seconds later, with nothing but its pill. It stayed there, and no dictation arrived anywhere."""
    assert stage.quiet, "there is nothing to do until then"
    stage.push()
    assert stage.wait(lambda: stage.given, 2) and not stage.active
    stage.wait()
    assert stage.given == [52] and stage.quiet and not stage.told_directly
    assert stage.lines == ["in front without a window, so the keyboard goes back. event 13/1, 0.5 s old; no apple event; before it another program; mouse buttons 0; windows SimpleNamespace 25 mouse"], "a report names no programs"
    assert [line.strip() for line, keep in stage.log if not keep] == ["the menu bar was com.apple.TextEdit's, before it com.apple.TextEdit, in front is LibreWispr, active: True, asked by nobody"]


def test_it_goes_back_to_the_program_that_had_it(stage):
    """Not to the one whose window happens to lie on top, and not to one that has only asked something."""
    stage.use(31)
    stage.use(52)
    stage.use(77)
    stage.push()
    assert stage.wait(lambda: not stage.active, 2) and stage.given == [52]
    del stage.apps[52]  # it has ended meanwhile
    stage.push()
    assert stage.wait(lambda: not stage.active, 2) and stage.given == [52, 31]


@pytest.mark.parametrize("times", [1, 3])
def test_macos_may_refuse_at_first(stage, times):
    stage.refuses = times
    stage.push()
    assert stage.wait(lambda: not stage.active, 3) and stage.given == [52] * (times + 1)
    stage.wait()
    assert stage.quiet and stage.told_directly == [(52, "AXFrontmost", True)] * (times - 1) and stage.lines[1:] == [f"in front without a window: that helped, after {times + 1} times"]
    stage.push()
    assert stage.wait(lambda: not stage.active, 2), "that was one time, and not several"


def test_and_if_it_always_refuses_that_ends(stage):
    stage.refuses = 99
    stage.push()
    assert stage.wait(lambda: len(stage.lines) == 2, 3) and stage.lines[1] == "in front without a window: that didn't help, after 5 times" and len(stage.given) == 5 and stage.quiet


def test_also_when_appkit_hasnt_heard_of_it(stage):
    stage.use(31)
    stage.use(52)
    assert stage.quiet, "other programs may, all day"
    stage.unheard = True
    stage.tell("came to the front", stage.us)
    assert stage.wait(lambda: stage.given, 2) and not stage.unheard
    stage.wait()
    assert stage.given == [52]


def test_with_a_window_that_needs_the_keyboard_it_stays(stage):
    stage.needed = True
    stage.push()
    assert stage.quiet, "one that was opened just now, as nearly always. That's no reason to look at anything"
    stage.needed = False
    stage.push()  # opened from Finder: the window comes a moment later
    stage.needed = True
    stage.wait()
    assert stage.active and stage.quiet and not stage.given and not stage.log
    stage.needed, stage.modal = False, "a message"
    stage.push()
    stage.wait()
    assert stage.active and stage.quiet and not stage.given and not stage.log
    stage.modal = None
    stage.push()
    stage.use(31)  # somebody was quicker
    stage.wait()
    assert stage.quiet and not stage.given and not stage.log


def test_cards_that_come_and_go_quickly_dont_count(stage):
    """Two of them within a minute, each closed within a tenth of a second, and LibreWispr took it for a fight: the third time it really was in front without a window, and stayed there."""
    for _ in range(3):
        stage.needed = True
        stage.push()
        stage.needed = False
        stage.use(52)  # as engine.give_back() does
    stage.push()
    assert stage.wait(lambda: stage.given == [52], 2) and not stage.active


def test_as_long_as_the_menu_is_open_nobody_takes_it_away(stage):
    stage.menu = True
    stage.push()
    stage.wait()
    assert stage.active and not stage.given
    stage.menu = False
    assert stage.wait(lambda: stage.given, 2)


def test_it_doesnt_fight_with_a_program_that_insists(stage):
    for n in (1, 2):
        stage.push()
        assert stage.wait(lambda: not stage.active, 2) and len(stage.given) == n
        stage.desktop._gave = [t - 3 for t in stage.desktop._gave]  # some seconds later
    stage.push()
    stage.wait()
    assert stage.active and stage.quiet and len(stage.given) == 2 and stage.lines[-1] == "in front without a window again, and it stays there"
    stage.desktop._gave = [t - 60 for t in stage.desktop._gave]  # a minute later
    stage.push()
    assert stage.wait(lambda: not stage.active, 2) and len(stage.given) == 3


def test_what_a_slow_mac_tells_twice_counts_once(stage):
    """Both ways of hearing of it came a quarter of a second apart, and after that the guard was off for a minute."""
    for n in (1, 2):
        stage.push()
        assert stage.wait(lambda: not stage.active, 2) and len(stage.given) == n
    assert len(stage.desktop._gave) == 1
    stage.desktop._gave = [t - 3 for t in stage.desktop._gave]
    stage.push()
    assert stage.wait(lambda: not stage.active, 2) and len(stage.given) == 3, "it's still on"


def test_without_another_program_it_stays(stage):
    stage.apps.clear()
    stage.desktop.programs = list
    stage.push()
    stage.wait()
    assert stage.quiet and stage.lines == ["in front without a window, and there's no other program"]


def test_what_macos_cant_say_changes_nothing(stage):
    kit = sys.modules["AppKit"]
    kit.NSEvent = kit.NSAppleEventManager = SimpleNamespace()
    kit.NSApp.currentEvent = lambda: 1 / 0
    stage.push()
    assert stage.wait(lambda: stage.given, 2) and "no event" in stage.lines[0]


def test_which_windows_need_the_keyboard(window):
    w = window()
    for f in ("Pill.qml", "Cards.qml", "AnswerCard.qml", "PickBar.qml", "FixCard.qml", "CaptureCard.qml"):
        w.qml.load(QUrl.fromLocalFile(str(app.UI / f)))
    pill, card, answer, bar, fix, capture = w.qml.rootObjects()[-6:]
    a = app.App.__new__(app.App)
    w.win.close()
    w.wait()
    others = [o for o in w.qt.topLevelWindows() if o.isVisible()]  # should another test have left one open
    a.qt = SimpleNamespace(activeModalWidget=lambda: None, topLevelWindows=lambda: [o for o in w.qt.topLevelWindows() if o not in others])
    for one in (pill, bar):
        one.show()
    w.wait()
    assert pill.isVisible() and bar.isVisible() and not a._needs_keyboard()
    for one in (w.win, fix, capture):
        one.show()
        assert a._needs_keyboard(), one.title()
        one.hide()
        assert not a._needs_keyboard()
    from sotto.pick import Picker
    p = Picker(SimpleNamespace(composited=lambda: True, overlay=lambda _: None), lambda w: "")
    p.open([])
    assert a._needs_keyboard()
    p.leave()
    assert not a._needs_keyboard()
    pill.hide(), bar.hide()


@pytest.mark.parametrize("refuses", [True, False])
def test_a_click_on_the_pill_leaves_the_program_in_front_where_it_is(mac, refuses):
    """macOS makes a program active when one of its windows is clicked, also one that takes no keyboard. What was said after a click on the pill went nowhere. Pick mode, though, needs the keyboard."""
    m, did = mac.start(), {}

    class Window:
        def __getattr__(self, name):
            return lambda *what: did.update({name: what})
        canBecomeKeyWindow, styleMask = (lambda s: not refuses), lambda s: 0b10000
    for i, name in enumerate(("NSStatusWindowLevel", "NSWindowCollectionBehaviorCanJoinAllSpaces", "NSWindowCollectionBehaviorFullScreenAuxiliary", "NSWindowCollectionBehaviorStationary", "NSWindowStyleMaskNonactivatingPanel")):
        setattr(m.AppKit, name, 1 << i + 3)
    desktop = m.Desktop()
    desktop._window = lambda _: Window()
    desktop.overlay(7)
    assert (did.get("setStyleMask_"), did.get("_setPreventsActivation_")) == (((0b10010000,), (True,)) if refuses else (None, None)) and did["setIgnoresMouseEvents_"] == (True,)


@pytest.mark.parametrize("hidden, bundled", [(True, False), (True, True), (False, False)])
def test_started_in_the_background_from_its_source_it_may_still_have_windows(mac, monkeypatch, hidden, bundled):
    """Told not to come to the front, Qt also leaves out what makes a program without a bundle one that may have windows."""
    m, did = mac.start(), []
    m.AppKit.NSApplicationActivationPolicyProhibited, m.AppKit.NSApplicationActivationPolicyAccessory = 2, 1
    m.AppKit.NSApplication = SimpleNamespace(sharedApplication=lambda: SimpleNamespace(activationPolicy=lambda: 1 if bundled else 2, setActivationPolicy_=did.append))
    monkeypatch.setenv(start.QUIETLY, "1") if hidden else monkeypatch.delenv(start.QUIETLY, raising=False)
    m.Desktop()
    assert did == ([1] if hidden and not bundled else [])


def test_our_words_are_marked_and_what_was_copied_comes_back_as_it_was(desk):
    board = desk.mac.board
    copied = [{"public.utf8-plain-text": "hunter2", "org.nspasteboard.ConcealedType": b"", "com.example.own": b"\0\1"}, {"public.file-url": b"file:///a"}]
    board.copy(*copied)
    desk.engine.paste_text("Some words.")
    assert desk.wait(lambda: board.items and desk.module.TRANSIENT in board.items[0].forms, 2)
    assert list(board.items[0].forms) == ["public.utf8-plain-text", desk.module.TRANSIENT]
    assert desk.wait(lambda: desk.pasted == ["Some words."], 2), "and the words are handed over when somebody asks"
    assert desk.wait(lambda: desk.engine._ours is None, 3), "which is noticed, so it doesn't take the seven seconds"
    assert [i.forms for i in board.items] == copied


def test_links_and_lists_go_along(desk):
    """A rewritten mail: programs that know HTML get it, and all others the words."""
    from sotto import engine
    board, mine = desk.mac.board, engine.ClipboardText("a **b**", "a <b>b</b>")
    assert desk.engine.desktop.put(mine) if hasattr(desk.engine.desktop, "put") else desk.module.Desktop.put(desk.engine.desktop, mine)
    assert list(board.items[0].forms) == ["public.html", "public.utf8-plain-text", desk.module.TRANSIENT]
    assert board.items[0].dataForType_("public.html") == "a <b>b</b>" and board.items[0].dataForType_("public.utf8-plain-text") == "a **b**"


@pytest.mark.parametrize("why", ["an error", "macOS says no"])
def test_when_marking_fails_the_words_arrive_all_the_same(desk, monkeypatch, why):
    """macOS did say no while 0.10 was being made: the class didn't say that it can hand something over. No word arrived anywhere, and nothing noticed."""
    desk.mac.board.copy({"public.utf8-plain-text": "OLD"})
    monkeypatch.setattr(desk.module._Words, *(("alloc", None) if why == "an error" else ("protocols", ())))
    desk.engine.paste_text("Some words.")
    assert desk.wait(lambda: desk.pasted == ["Some words."], 2)


@pytest.fixture
def typing(desk, monkeypatch):
    """The same with a program that takes keys, and somebody who doesn't let LibreWispr read what they have copied."""
    desk.typed, desk.told = [], []

    def type_out(words, stopped=lambda: False):
        for letter in words:
            if stopped():
                break
            desk.typed.append(letter)
            time.sleep(0.002)
        return True
    d = desk.engine.desktop
    d.type_out, d.guarded, d.press_enter = type_out, desk.module.Desktop.guarded.__get__(d), lambda: desk.typed.append("<Enter>")
    d._read = (0, [])
    desk.engine.guarded.connect(lambda: desk.told.append(True))
    return desk


@pytest.mark.parametrize("choice", [None, 0, 1, 3])
def test_what_cant_be_read_stays_and_the_words_are_typed(typing, choice):
    """It couldn't be put back, so after each dictation the clipboard was empty."""
    board, copied = typing.mac.board, {"public.utf8-plain-text": "my address", "public.html": "<b>my address</b>"}
    if choice is not None:
        board.privacy(choice)
    board.may_read = False
    board.copy(copied)
    typing.engine.paste_text("Two lines.\nAnd a second.")
    assert typing.wait(lambda: "".join(typing.typed) == "Two lines. And a second." and not typing.engine.working, 3), typing.typed
    assert [i.forms for i in board.items] == [copied] and not typing.pasted and typing.told == [True]
    assert typing.engine._caret.text == "Two lines. And a second.", "and they can be put right like any others"
    typing.engine._enter_after = True
    typing.engine._paste("Send it.", typing.engine.desktop.front)
    assert typing.wait(lambda: typing.typed[-1:] == ["<Enter>"] and not typing.engine.working, 3)


def test_the_rest_isnt_typed_into_another_window(typing):
    typing.mac.board.privacy(3)
    typing.mac.board.copy({"public.utf8-plain-text": "my address"})
    typing.engine.paste_text("word " * 200)
    typing.wait(lambda: len(typing.typed) > 20, 2)
    type(typing.engine.desktop).front = {"class": "Mail", "title": "", "terminal": False, "window": 2, "pid": 0}
    assert typing.wait(lambda: not typing.engine.working, 3) and len(typing.typed) < 500 and typing.engine.notice.startswith("The window changed")


@pytest.mark.parametrize("choice, copied", [(2, True), (0, True), (None, True), (3, False)])
def test_what_can_be_read_or_isnt_there_is_no_reason_to_type(typing, choice, copied):
    board = typing.mac.board
    if choice is not None:
        board.privacy(choice)
    if copied:
        board.copy({"public.utf8-plain-text": "my address"})
    typing.engine.paste_text("Some words.")
    assert typing.wait(lambda: typing.pasted == ["Some words."], 2) and not typing.typed and not typing.told
    assert typing.wait(lambda: typing.engine._ours is None, 3) and [i.forms for i in board.items] == [{"public.utf8-plain-text": "my address"}] * copied


def test_marked_text_isnt_copied_over_what_cant_be_put_back(typing, monkeypatch):
    monkeypatch.setattr(engine, "LINUX", False)
    typing.mac.board.privacy(3)
    typing.mac.board.copy({"public.utf8-plain-text": "my address"})
    typing.engine.desktop.copy, found = lambda target: found.append("copied"), []
    typing.engine._look_at_marked(found.append)
    assert typing.wait(lambda: found, 2) and found == [""] and typing.mac.board.items[0].forms == {"public.utf8-plain-text": "my address"}


KEY = ("com.apple.HIToolbox", "AppleFnUsageType")


def test_the_globe_key_does_nothing_else_while_it_is_the_dictation_key(mac):
    mac.prefs[KEY] = 2
    k = mac.start().KeyWatcher("Alt_R", lambda *a: None)
    assert k.quiet_globe() is None and mac.prefs[KEY] == 2
    k.set_hotkey("Fn")
    said, back = k.quiet_globe()
    assert said == "The globe key no longer opens the emoji window" and mac.prefs[KEY] == 0
    assert k.quiet_globe() is None, "with every other change in the settings"
    k.set_hotkey("Alt_R")
    assert k.quiet_globe() is None and mac.prefs[KEY] == 2, "it is as it was"
    k.set_hotkey("Fn")
    assert k.quiet_globe() and mac.prefs[KEY] == 0
    back()  # Undo
    assert mac.prefs[KEY] == 2
    k = mac.start().KeyWatcher("Fn", lambda *a: None)
    assert k.quiet_globe() is None and mac.prefs[KEY] == 2, "and it isn't done again behind anybody's back"


def test_what_somebody_sets_in_the_settings_of_macos_stays(mac):
    mac.prefs[KEY] = 3
    k = mac.start().KeyWatcher("Fn", lambda *a: None)
    assert k.quiet_globe()[0] == "The globe key no longer starts Apple's dictation"
    mac.prefs[KEY] = 1
    k.set_hotkey("Alt_R")
    k.quiet_globe()
    assert mac.prefs[KEY] == 1
    mac.prefs[KEY] = 0  # chosen by hand, long before
    k.set_hotkey("Fn")
    assert k.quiet_globe() is None
    k.set_hotkey("Alt_R")
    k.quiet_globe()
    assert mac.prefs[KEY] == 0, "so there's nothing to give back"


def test_it_is_said_with_a_way_back(window, monkeypatch):
    w, undone = window(), []
    monkeypatch.setattr(w.engine.keys, "quiet_globe", lambda: ("The globe key no longer opens the emoji window", lambda: undone.append(1)), raising=False)
    w.engine.recorder = object()
    w.hub.set("hotkey", "Fn")
    assert not w.engine.notice, "not while somebody is talking"
    w.engine.recorder = None
    w.engine._globe.setInterval(20)
    w.engine._globe.start()
    assert w.wait(lambda: w.engine.notice, 1) and w.engine.notice.startswith("The globe key") and w.engine.action == "Undo"
    w.engine.act()
    assert undone == [1]


US, GERMAN, FRENCH = ([("/", 44), ("m", 46), ("a", 0), ("-", 27), ("?", 44)], [("ß", 27), ("m", 46), ("a", 0), ("-", 44), ("?", 27), ("_", 44)],
                      [("a", 12), ("q", 0), ("m", 41), (",", 46), ("?", 46)])


@pytest.mark.parametrize("layout, sign, key, other", [(US, "?", 44, 27), (GERMAN, "?", 27, 44), (FRENCH, "?", 46, 44), (FRENCH, "a", 12, 0), (FRENCH, "m", 41, 46), ([("ф", 0)], "?", 44, 27), ([], "m", 46, 41)])
def test_the_key_for_asking_is_where_its_sign_is(mac, monkeypatch, layout, sign, key, other):
    """On a German keyboard, ? was taken for a shortcut and ended the dictation, and the key with the - on it asked."""
    m, q, said, clock = mac.start(), mac.quartz, [], [1000.0]
    monkeypatch.setattr(m.time, "monotonic", lambda: clock[0])
    k = m.KeyWatcher("Alt_R", lambda what, at: said.append(what))
    k.set_ask(sign)
    monkeypatch.setattr(m, "_signs", lambda *states: layout)  # switched to another layout since the start
    held = 0x40 | q.kCGEventFlagMaskAlternate
    for code in (key, other):
        k.capture_escape(False)
        k._handle(q.kCGEventFlagsChanged, {"flags": held, q.kCGKeyboardEventKeycode: 61})
        k.capture_escape(True)
        clock[0] += 0.4
        kept = k._handle(q.kCGEventKeyDown, {"flags": held | q.kCGEventFlagMaskShift, q.kCGKeyboardEventKeycode: code})
        k._handle(q.kCGEventFlagsChanged, {"flags": 0, q.kCGKeyboardEventKeycode: 61})
        assert kept == (code == key) and said == ["down", "ask" if kept else "other", "up"]
        said.clear()


KEYS = {key: code for keys, codes in (("asdfhgzxcv", range(10)), ("bqweryt", range(11, 18)), ("123465=97-80]ou[ip", range(18, 36)), ("lj'k;\\,/nm.", range(37, 48)), (" `", (49, 50))) for key, code in zip(keys, codes)}


class Layout:
    """A keyboard layout as macOS describes it: what each key writes, and which ones wait for the next key. `plain`: what can be typed without Option, besides letters and digits. `option` and `shifted`:
    with Option, and with Shift as well. `waits`: {(state, key): what comes of it with a space, and then with each letter}. `letters`: what the letters are, if they aren't Latin. The keys go by what a US
    keyboard has on them."""

    def __init__(self, language, plain, option, shifted="", waits=(), letters=None):
        self.language, self.code, letters = language, KEYS, letters or {}
        self.writes = {(code, 0): letters.get(key, key) for key, code in KEYS.items() if key.isalnum() or key == " "} | {(code, 2): sign for code, sign in enumerate(plain)}
        for state, which in ((8, option), (10, shifted)):
            self.writes |= {(KEYS[key], state): sign for key, sign in ((pair[0], pair[2:]) for pair in which.split())}
        self.dead = list(dict(waits))
        self.waits = {(KEYS[key], state): dict(zip([" ", *becomes[1::2]], [becomes[0], *becomes[2::2]])) for (state, key), becomes in dict(waits).items()}

    def press(self, code, state, waiting=0, shown=False):
        """UCKeyTranslate. An accent without its letter gives none."""
        if waiting:
            return list(self.waits.values())[waiting - 1].get(self.writes.get((code, 0)), ""), 0
        if (code, state) in self.waits and not shown:
            return "", 1 + list(self.waits).index((code, state))
        return self.waits.get((code, state), {" ": self.writes.get((code, state), "")})[" "], 0


class Carbon:
    """The part of macOS that knows the layout in use, called as ctypes does it."""

    def __init__(self, board):
        self.board, self.held = board, 0

    def TISCopyCurrentKeyboardLayoutInputSource(self):
        self.held += 1
        return 1

    def TISGetInputSourceProperty(self, source, what):
        return 2

    def CFDataGetBytePtr(self, data):
        return 3

    def LMGetKbdType(self):
        return 40

    def CFRelease(self, source):
        assert source == 1
        self.held -= 1

    def UCKeyTranslate(self, layout, code, action, state, board, options, waiting, room, long, out):
        assert (layout, board, room) == (3, 40, 4) and (action, bool(options)) in ((0, False), (3, True))
        sign, waiting._obj.value = self.board.press(code, state, waiting._obj.value, bool(options))
        long._obj.value = len(sign)
        out[0] = ord(sign or "\0")
        return 0


SIGNS = "`~!@#$%^&*()_+-=[]{}\\|;:'\",.<>?/"
CYRILLIC = dict(zip("qwertyuiopasdfghjklzxcvbnm", "йцукенгшщзфівапролдячсмить"))
# From the table that tests/tools/option.py prints on a real Mac, here with macOS 15: what only Option writes, and on which keys. It doesn't say what waits for a letter, and what the keys write that nobody
# needs. That is filled in as far as it matters, and so is the î on the French I. Now the tool prints all of it: whoever adds a layout can take it from there.
LAYOUTS = {
    "US": Layout("en", SIGNS, "h=˙ j=∆ r=® l=¬ 5=∞ a=å", "h=Ó j=Ô", {(8, "n"): "˜nñ", (8, "e"): "´eéoó", (8, "i"): "ˆiîoô", (8, "u"): "¨uü"}),
    "PolishPro": Layout("pl", SIGNS, "a=ą s=ś f=ń z=ż x=ź c=ć e=ę 1=Ń 3=€ o=ó l=ł k=Ż n=ń h=˙ j=∆ r=®", "n=Ń h=Ó j=Ô"),  # ń twice, and N is the one that people press
    "German": Layout("de", "!$%&/()=?_:;,.-+*#'<>ßäöü\"", "e=€ 6=] 5=[ 9=} 7=| 8={ l=@ h=ª j=º r=®", "7=\\", {(0, "`"): "^aâ", (8, "n"): "~nñ"}),
    "SwissGerman": Layout("de", "!$%&/()=?_:;,.-+*'<>äöü\"", "s=ß g=@ e=€ 3=# 6=] 5=[ 9=} 7=| 8={ h=ª j=˜ r=®", "7=\\", {(0, "="): "^aâ", (8, "n"): "~nñ"}),
    "French": Layout("fr", "!$%&/()=?_:;,.-+*#'<>`@\"éèàçù", "q=æ w=Â 5={ 9=Ç -=} ]=€ o=œ i=î j=Ï '=Ù k=È h=Ì r=®", "5=[ -=] l=| .=\\ h=Î", {(0, "["): "^iîeêaâ", (2, "["): "¨iïeë", (8, "n"): "~nñ"}, letters={"q": "a", "a": "q", "w": "z", "z": "w"}),
    "Spanish": Layout("es", "!$%&/()=?_:;,.-+*'<>ñ\"", ";=~ g=@ 6=\\ 7=| u=€ r=® j=¶", "`={ \\=}", {(0, "["): "´aáeé", (8, "i"): "^iî", (8, "n"): "˜nñ"}),
    "Italian": Layout("it", "!$%&/()=?^_:;,.-+*'<>èàòù\"", "e=€ 5=~ ]=] [=[ '=# ;=@", "]=} [={", {(8, "n"): "˜nñ"}),
    "Ukrainian": Layout("uk", "!%()=_+-;:'\",.<>?/", "h=} 2=@ 3=# 4=$ 6=^ 7=& 8=* `=] n=™ j=° r=®", "h={ 1=| 4=€ 0=` `=[", letters=CYRILLIC),
    "Croatian": Layout("hr", "!$%&/()=?_:;,.-+*#'<>čćđšž\"", "1=~ 3=^ f=[ g=] v=@ b={ q=\\ w=| e=€ n=} h=ˆ j=√ r=°"),
    "Czech": Layout("cs", "!%()=?_:;,.-+/'<>\"áéíýůú", "r=€ 2=@ 3=# 4=$ 9={ 7=& 8=* 0=} ]=] [=[ ;=; n=¬ h=˝ j=√", waits={(0, "="): "´nńaá", (8, "6"): "^aâ", (8, "5"): "~nñ"}),
    "Latvian": Layout("lv", SIGNS[1:], "a=ā c=č e=ē g=ģ i=ī k=ķ l=ļ n=ņ s=š u=ū z=ž q=€ h=˙ j=∆ r=®", waits={(0, "'"): "'aācčeēgģiīkķlļnņsšuūzž"}),  # the letters are on ' as well, and still where people look
}
LOST = {("PolishPro", "n"): "ń", ("German", "n"): "~", ("SwissGerman", "n"): "~", ("French", "n"): "~", ("Ukrainian", "h"): "}", ("Croatian", "n"): "}", ("Czech", "r"): "€", ("Latvian", "n"): "ņ"}


@pytest.fixture
def option(mac, monkeypatch):
    """Somebody types with the right Option key, which is the dictation key as well. Returns what reached the program in front, and what LibreWispr did."""
    m, q, clock = mac.start(), mac.quartz, [1000.0]
    monkeypatch.setattr(m.time, "monotonic", lambda: clock[0])

    def type_(layout, keys, wait, between=0.12, hotkey="Alt_R", does=None):
        board, said, reached, waiting = LAYOUTS[layout], [], "", 0
        carbon = Carbon(board)
        monkeypatch.setattr(m, "_load", lambda: (carbon, "the data"))
        monkeypatch.setattr(m, "_layout", lambda: (layout, board.language), raising=False)
        k = m.KeyWatcher(hotkey, lambda what, at: said.append(what))
        k.set_letters(does or {"h": "hide", "j": "fix", "n": "notes", "r": "rewrite"})
        k.set_ask("?")
        code, held = {"Alt_R": (61, 0x40 | q.kCGEventFlagMaskAlternate), "Super_R": (54, 0x10 | q.kCGEventFlagMaskCommand)}[hotkey]
        k._handle(q.kCGEventFlagsChanged, {"flags": held, q.kCGKeyboardEventKeycode: code})
        clock[0] += wait
        for key in keys:
            event = {"flags": held, q.kCGKeyboardEventKeycode: board.code[key]}
            if not k._handle(q.kCGEventKeyDown, event):
                sign, waiting = board.press(board.code[key], 8, waiting)
                reached += sign or ("" if waiting else key)
            k._handle(q.kCGEventKeyUp, event)
            clock[0] += between
        k._handle(q.kCGEventFlagsChanged, {"flags": 0, q.kCGKeyboardEventKeycode: code})
        assert not carbon.held, "what macOS hands over is given back"
        return reached, [w for w in said if w not in ("down", "up", "other")], k
    return type_


@pytest.mark.parametrize("wait", [0.03, 0.2, 0.5, 3])
@pytest.mark.parametrize("layout, keys, wanted", [("PolishPro", "n", "ń"), ("PolishPro", "n ", "ń "), ("PolishPro", "a", "ą"), ("German", "5", "["), ("German", "5 ", "[ "), ("German", "l", "@"), ("German", "8 ", "{ "),
                                                  ("German", "e", "€"), ("German", "e ", "€ "), ("German", "n ", "~"), ("SwissGerman", "n ", "~"), ("French", "n ", "~"), ("French", "nn", "ñ"), ("Spanish", ";", "~"), ("Spanish", "g ", "@ "), ("Ukrainian", "h", "}"), ("Croatian", "n", "}"), ("Latvian", "n", "ņ")])
def test_a_character_that_needs_option_is_typed_and_records_nothing(option, layout, keys, wanted, wait):
    """The Polish n with its accent never arrived, and notes of the window began. After a "[", the space was gone, and a long recording ran."""
    assert option(layout, keys, wait)[:2] == (wanted, [])


@pytest.mark.parametrize("layout", LAYOUTS)
def test_what_the_letters_do_together_with_option_takes_a_moment(option, layout):
    for keys, does in (("n", "notes"), ("j", "fix"), ("h", "hide"), ("r", "rewrite")):
        assert option(layout, keys, 0.1)[1] == [], "typed at once, as a shortcut or a sign"
        got, waits = option(layout, keys, 0.4), (8, keys) in {(state, key) for state, key in LAYOUTS[layout].dead}  # for a letter or a space
        assert got[:2] == (("" if waits else LOST[layout, keys], []) if (layout, keys) in LOST else ("", [does])), (layout, keys)
    assert option(layout, " ", 0.05)[:2] == ("", ["space"]), "for a long recording, nobody has to wait"
    for keys in "eiua" if layout == "US" else "":  # there, these write an accent or an å, but every sign that people need has a key of its own
        assert option(layout, keys, 0.4, does={keys: "notes"})[:2] == ("", ["notes"])
    assert option(layout, "n", 0.1, hotkey="Super_R")[1] == [] and option(layout, "n", 0.4, hotkey="Super_R")[:2] == ("", ["notes"]), "Command with a letter is a shortcut, but writes nothing"


@pytest.mark.parametrize("what, wrong", [("_layout", lambda: ("Klingon", "tlh")), ("_layout", lambda: ("Klingon", 7)), ("NSLocale", None), ("CFCharacterSetIsLongCharacterMember", None), ("_load", None)])
def test_nothing_that_macos_answers_keeps_a_key_from_working(mac, monkeypatch, what, wrong):
    """A set of letters that couldn't be asked kept LibreWispr from starting, on every real Mac."""
    m, q, said, logged = mac.start(), mac.quartz, [], []

    def fails(*_):
        raise TypeError("Expecting instance of something else")
    monkeypatch.setattr(m, "error", lambda e, about="": logged.append(about))
    monkeypatch.setattr(m, "_load", lambda: (Carbon(LAYOUTS["PolishPro"]), "the data"))
    monkeypatch.setattr(m, "_layout", lambda: ("PolishPro", "pl")) if what != "_load" else None
    owner = {"NSLocale": m.AppKit, "CFCharacterSetIsLongCharacterMember": m.CF}.get(what, m)
    monkeypatch.setattr(owner, what, type("Locale", (), {"localeWithLocaleIdentifier_": fails}) if what == "NSLocale" else wrong or fails)
    for _ in range(3):
        k = m.KeyWatcher("Alt_R", lambda what, at: said.append(what))
        k.set_ask("?")
        k.set_letters({"n": "notes"})
        k.capture_escape(True)
        assert k.typed() == ({}, []), "then no sign is protected"
        k._handle(q.kCGEventFlagsChanged, {"flags": 0x40, q.kCGKeyboardEventKeycode: 61})
        k._handle(q.kCGEventFlagsChanged, {"flags": 0, q.kCGKeyboardEventKeycode: 61})
    assert said == ["down", "up"] * 3 and m.key_for("v") == 9
    assert logged and len(logged) == len(set(logged)), "and each is written down once"


@pytest.mark.parametrize("layout", LAYOUTS)
def test_a_letter_that_cant_be_had_is_known(option, layout):
    """Too few, and people can't type. Too many, and notes, the pill and the rest have no key."""
    assert option(layout, "", 0)[2].typed()[0] == {letter: sign for (where, letter), sign in LOST.items() if where == layout}
    assert option(layout, "", 0, hotkey="Super_R")[2].typed() == ({}, []), "with another dictation key, nothing is in the way"


def test_what_people_type_with_option_is_named_the_best_known_first(option):
    for layout, signs in (("US", []), ("PolishPro", ["ó", "ą", "ć", "ę", "ł", "ń", "ś", "ź", "ż", "€"]), ("German", ["@", "[", "{", "~", "|", "\\", "]", "}", "€"]),
                          ("French", ["[", "{", "~", "|", "\\", "]", "}", "æ", "î", "œ", "€"])):  # no capitals: nobody looks for an Ï there
        assert option(layout, "", 0)[2].typed()[1] == signs, layout


def test_one_key_for_a_sign_is_enough_but_a_letter_stays_where_people_look_for_it(option):
    lost = lambda layout, **does: option(layout, "", 0, does=does)[2].typed()[0]  # noqa: E731
    assert lost("German", e="notes") == {"e": "€"} and option("German", "e", 2, does={"e": "notes"})[:2] == ("€", [])
    assert lost("PolishPro", f="notes") == {}, "ń is on N"
    assert lost("PolishPro", n="notes", f="fix") == {"n": "ń"} and lost("PolishPro", l="notes", k="fix") == {"l": "ł"}
    assert lost("French", i="notes") == {"i": "î"}, "it could be typed with ^ as well, but some type it here"
    assert lost("French", j="notes", k="fix") == {}
    assert lost("SwissGerman", j="notes") == {}, "what is there looks like the ~, and isn't"


@pytest.mark.parametrize("typed, hint, settings", [(({}, []), " No such key on your keyboard? Choose another.", False),
                                                   (({"n": "ń"}, ["ą", "ć", "ę", "ń"]), " If you type characters such as ą and ć with it, choose Right Command or Fn.", True)])
def test_who_types_with_option_hears_of_a_better_key(window, monkeypatch, typed, hint, settings):
    w = window(setup_done=False, stt_url="https://example.com/v1")
    w.hub._set_status({"ok": True, "llm": True, "message": "", "clean": ""})
    monkeypatch.setattr(w.engine.keys, "typed", lambda: typed, raising=False)
    w.config.data["fix_key"] = "n"  # that row is there on every system
    w.engine.changed.emit()
    w.first("check")
    assert w.find("It turns gold." + hint)
    w.config.data["setup_done"] = True
    w.hub.configChanged.emit()
    w.page("settings/keys")
    said = f" With {w.engine.hotkeyLabel}, this key writes ń on your keyboard, so choose another one here or another dictation key."
    assert any(str(c.property("text")).endswith(said) for c in w.items()) == settings and w.complaints == []


def test_0_is_only_ours_while_the_two_keys_are_held(mac):
    m, q, said = mac.start(), mac.quartz, []
    k = m.KeyWatcher("Alt_R", lambda what, at: said.append(what))
    option, command = 0x40 | q.kCGEventFlagMaskAlternate, 0x8 | q.kCGEventFlagMaskCommand

    def flags(now, code):
        k._handle(q.kCGEventFlagsChanged, {"flags": now, q.kCGKeyboardEventKeycode: code})

    def press(code, now):
        kept = k._handle(q.kCGEventKeyDown, {"flags": now, q.kCGKeyboardEventKeycode: code})
        k._handle(q.kCGEventKeyUp, {"flags": now, q.kCGKeyboardEventKeycode: code})
        return kept
    assert not press(29, 0) and not press(29, command), "Command + 0 is the usual size of a page"
    flags(option, 61)
    assert not press(29, option) and "0" not in said
    flags(option | command, 55)
    assert said[-1] == "reply"
    said.clear()
    assert press(29, option | command) and press(82, option | command) and press(36, option | command) and press(18, option | command) and said == ["0", "0", "enter", "1"]
    flags(option, 55)
    flags(0, 61)
    assert not press(29, 0)


def test_digits_and_arrows_are_only_ours_after_the_key_for_rewriting(mac, monkeypatch):
    m, q, said, clock = mac.start(), mac.quartz, [], [1000.0]
    monkeypatch.setattr(m.time, "monotonic", lambda: clock[0])
    k = m.KeyWatcher("Alt_R", lambda what, at: said.append(what))
    monkeypatch.setattr(m, "_signs", lambda *states: [("r", 15)])
    k.set_letters({"r": "rewrite"})
    held = 0x40 | q.kCGEventFlagMaskAlternate

    def hot(down):
        k._handle(q.kCGEventFlagsChanged, {"flags": held if down else 0, q.kCGKeyboardEventKeycode: 61})

    def press(code):
        kept = k._handle(q.kCGEventKeyDown, {"flags": held, q.kCGKeyboardEventKeycode: code})
        k._handle(q.kCGEventKeyUp, {"flags": held, q.kCGKeyboardEventKeycode: code})
        return kept
    hot(True)
    assert not press(19) and said == ["down", "other"]
    hot(False)
    said.clear()
    hot(True)
    clock[0] += 0.3
    said.append("held")
    assert [press(c) for c in (15, 19, 125, 126)] == [True] * 4 and said[2:] == ["rewrite", "2", "next", "previous"]
    hot(False)
    hot(True)
    assert not press(19) and said[-3:] == ["up", "down", "other"]


@pytest.fixture
def watcher(mac, monkeypatch):
    """The dictation key's watcher, whose thread is this test. `do`: what happens, one after the other."""
    m, said = mac.start(), []
    monkeypatch.setattr(m, "_PAUSE_S", 0)

    def watch(*do, hotkey="Alt_R"):
        k = m.KeyWatcher(hotkey, lambda what, at: said.append(what))
        mac.taps.turns = [*(lambda f=f: f() if callable(f) else mac.taps.says(*f) for f in do), k.stop]
        k.run()
        assert not mac.taps.waiting, "at the end, the keyboard belongs to everybody again"
        return k
    down, up = ((mac.quartz.kCGEventFlagsChanged, {"flags": flags, mac.quartz.kCGKeyboardEventKeycode: 61}) for flags in (0x40, 0))
    yield type("Watcher", (), {"m": m, "said": said, "watch": staticmethod(watch), "taps": mac.taps, "down": down, "up": up})()
    assert not mac.taps.crashed


def test_an_answer_that_took_too_long_ends_nothing(mac, watcher):
    k = watcher.watch(mac.taps.switched_off, watcher.down)
    assert len(mac.taps.all) == 1 and watcher.said == ["down"] and not k.deaf() and watcher.m.permission() == ""


@pytest.mark.parametrize("stale", [False, True])
def test_the_keyboard_is_given_back_when_the_permission_is_taken_away(mac, watcher, stale):
    """Switched on again and again, LibreWispr would have held up every key of the Mac, also those with which somebody tries to end it."""
    looks, really = [], watcher.m._trusted

    def trusted():
        looks.append((mac.taps.waiting, watcher.m.permission(), watcher.m._state["taken"]))
        if len(looks) == 5:
            mac.listed, mac.posts, mac.taps.stale = True, True, False
        return really()
    watcher.m._trusted = trusted

    def gone():
        mac.listed, mac.posts, mac.taps.stale = False, False, stale
        mac.taps.switched_off()
    k = watcher.watch(watcher.down, gone, watcher.down)
    assert looks[1][0] is False and "Accessibility" in looks[1][1] and looks[1][2] is True
    assert len(looks) == 5 and not any(look[0] for look in looks[1:]) and len(mac.taps.all) == 2, "a new one is made as soon as it's allowed again, without a restart"
    assert watcher.said == ["down", "up", "down"], "the key that was held is let go"
    assert k.deaf() == "" and watcher.m.permission() == ""


def test_the_permission_is_gone_and_macos_goes_on_as_if_nothing_were(mac, watcher):
    def gone():
        mac.listed = mac.posts = False
        monkey.append(watcher.m._trusted)
        watcher.m._trusted = lambda: setattr(mac, "listed", True) or True
    monkey = []
    watcher.watch(gone, watcher.down)
    assert len(mac.taps.all) == 2 and watcher.said == ["down"]


def test_a_tap_that_is_switched_off_all_the_time_makes_room(mac, watcher):
    """Whatever the reason is, and whatever macOS says about the permission."""
    free = []
    k = watcher.watch(*[mac.taps.switched_off] * 3, lambda: free.append(len(mac.taps.all)), mac.taps.switched_off, watcher.down)
    assert free == [1] and len(mac.taps.all) == 2 and not mac.taps.all[0]["there"] and watcher.said == ["down"] and not k.deaf()


def test_one_that_was_switched_off_without_a_word_is_noticed(mac, watcher):
    watcher.watch(lambda: mac.taps.all[-1].update(on=False), watcher.down)
    assert len(mac.taps.all) == 1 and watcher.said == ["down"]


def test_one_that_macos_has_closed_is_replaced(mac, watcher):
    """The loop has nothing left to wait for then, and would go round and round as fast as it can."""
    watcher.watch(lambda: mac.taps.all[-1].update(on=False, there=False), watcher.down)
    assert len(mac.taps.all) == 2 and watcher.said == ["down"]


def test_a_mistake_of_ours_doesnt_reach_macos(mac, watcher, monkeypatch):
    monkeypatch.setattr(watcher.m.KeyWatcher, "_handle", lambda self, kind, event: {}["nothing"])
    passed = []
    watcher.watch(lambda: passed.append(mac.taps.says(*watcher.down)))
    assert passed == [watcher.down[1]], "and the key goes on to the app in front"


def test_nobody_else_can_get_hold_of_the_tap(mac, watcher):
    """Whoever switches it at the moment when its own thread closes it crashes. The end-to-end test did, on a real Mac."""
    found = []

    def look():
        tap = mac.taps.all[-1]
        found.append(any(v is tap for where in (keys, watcher.m, watcher.m._state) for v in (where if isinstance(where, dict) else vars(where)).values()))
    make, keys = watcher.m.KeyWatcher.__init__, None

    def init(self, *a):
        nonlocal keys
        make(self, *a)
        keys = self
    watcher.m.KeyWatcher.__init__ = init
    watcher.watch(look, watcher.down, look)
    assert found == [False, False]


def test_with_real_threads_and_keys_coming_in_all_the_time(mac, monkeypatch):
    """The permission comes and goes, the tap is switched off from outside, and somebody types. On a real Mac, this ended LibreWispr."""
    import threading
    import time
    m, said, over = mac.start(), [], threading.Event()
    monkeypatch.setattr(m, "_PAUSE_S", 0.005)
    monkeypatch.setattr(m, "_LOOK_S", 0.02)
    monkeypatch.setattr(m, "_MOST", 10 ** 6)
    mac.taps.live, q = True, mac.quartz

    def until(what):
        end = time.monotonic() + 10
        while not what() and time.monotonic() < end:
            time.sleep(0.001)
        return what()

    def types():
        while not over.is_set():
            for flags in (0x40, 0):
                if mac.taps.all:
                    mac.taps.queue.put((mac.taps.all[-1], q.kCGEventFlagsChanged, {"flags": flags, q.kCGKeyboardEventKeycode: 61}))
            time.sleep(0.0005)
    k = m.KeyWatcher("Alt_R", lambda what, at: said.append(what))
    k.start()
    typist = threading.Thread(target=types)
    typist.start()
    try:
        for n in range(40):
            assert until(lambda: not k.deaf() and mac.taps.waiting), mac.taps.crashed
            tap = mac.taps.all[-1]
            if n % 2:
                mac.listed = mac.posts = False
            tap["on"] = False
            mac.taps.queue.put((tap, q.kCGEventTapDisabledByUserInput, None))
            if n % 2:
                assert until(lambda: k.deaf() == "taken" and not mac.taps.waiting), mac.taps.crashed
                mac.listed = mac.posts = True
        assert until(lambda: not k.deaf()) and len(mac.taps.all) == 21
        heard = len(said)
        assert until(lambda: len(said) > heard + 4), "and the key still works"
    finally:
        over.set()
        typist.join()
        k.stop()
    assert not k.is_alive() and not mac.taps.waiting and not mac.taps.crashed


def test_another_program_keeps_the_keyboard_to_itself(mac, monkeypatch):
    """Measured by others: letters and F-keys no longer come, Option and its kind do."""
    m, on = mac.start(), []

    class Carbon:
        @staticmethod
        def IsSecureEventInputEnabled():
            return bool(on)
    monkeypatch.setattr(m.ctypes, "CDLL", lambda path: type("L", (), {"IsSecureEventInputEnabled": type("F", (), {"__call__": lambda s: len(on)})()})() if "Carbon" in path else None)
    f5, option = (m.KeyWatcher(name, lambda *a: None) for name in ("F5", "Alt_R"))
    assert f5.deaf() == option.deaf() == ""
    on.append(1)
    assert f5.deaf() == "secure" and option.deaf() == ""


@pytest.mark.parametrize("said, means", [(0, ""), (1, "no"), (2, "no"), (3, "yes")])
def test_what_was_answered_about_the_microphone(mac, said, means):
    mac.access = said
    assert mac.start().microphone_access() == means


def test_without_an_answer_from_macos_nothing_is_claimed(mac, monkeypatch):
    m = mac.start()
    monkeypatch.setattr(m.objc, "lookUpClass", lambda name: 1 / 0)
    assert m.microphone_access() == "yes"
    assert m.lid_closed() is False


def test_the_lid(mac, monkeypatch):
    m = mac.start()
    for said, closed in (('    "AppleClamshellState" = Yes\n', True), ('    "AppleClamshellState" = No\n', False), ("", False)):  # the last one: a Mac without a lid
        monkeypatch.setattr(m.subprocess, "run", lambda *a, said=said, **k: type("R", (), {"stdout": said})())
        assert m.lid_closed() == closed


def test_opened_from_the_disk_image(mac, monkeypatch):
    m = mac.start()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    for where, wrong in (("/Volumes/LibreWispr/LibreWispr.app/Contents/MacOS/LibreWispr", True), ("/private/var/folders/x/T/AppTranslocation/1/d/LibreWispr.app/Contents/MacOS/LibreWispr", True),
                         ("/Applications/LibreWispr.app/Contents/MacOS/LibreWispr", False), ("/Users/x/Applications/LibreWispr.app/Contents/MacOS/LibreWispr", False)):
        monkeypatch.setattr(sys, "executable", where)
        assert m.misplaced() == wrong


def test_nothing_can_be_pasted_without_the_permission(mac):
    m = mac.start()
    assert m.Desktop.refuses({}) == ""
    mac.listed = mac.posts = False
    assert m.Desktop.refuses({}) == "macOS doesn't let LibreWispr type into your other apps yet"


@pytest.mark.skipif(sys.platform != "darwin", reason="asks macOS")
def test_macos_says_what_is_on_the_keys():
    from sotto.desktop import macos
    there = macos._signs(0, 2)
    assert {("v", 9), ("m", 46), ("?", 44)} <= set(there) and macos.key_for("v") == 9, there  # CI has a US keyboard


def test_an_f_key_is_kept_from_the_program_in_front(mac):
    """Terminal got F5 thirty times a second while somebody talked."""
    m, q, said = mac.start(), mac.quartz, []
    k = m.KeyWatcher("F5", lambda what, at: said.append(what))
    k.set_letters({"n": "notes"})

    def press(code, down, tag=0):
        return k._handle(q.kCGEventKeyDown if down else q.kCGEventKeyUp, {"flags": q.kCGEventFlagMaskSecondaryFn, q.kCGKeyboardEventKeycode: code, q.kCGEventSourceUserData: tag})
    assert all(press(96, True) for _ in range(30)) and press(45, True) and press(45, False) and press(96, False) and said == ["down", "notes", "up"]
    assert not press(97, True) and not press(97, False), "the others go on"
    assert not press(96, True, m._OURS)
    k.set_mouse("back")
    k._handle(q.kCGEventOtherMouseDown, {"flags": 0, q.kCGMouseEventButtonNumber: 3})
    assert press(96, True) and press(96, False) and k.mouse_held(), "also while the button of the mouse is holding"
    k.set_hotkey("Alt_R")
    assert not press(96, True)


@pytest.mark.parametrize("key, code", [("Alt_R", 61), ("F5", 96)])
def test_a_setting_that_is_saved_while_the_key_is_held_ends_nothing(mac, key, code):
    m, q, said = mac.start(), mac.quartz, []
    k = m.KeyWatcher(key, lambda what, at: said.append(what))

    def press(down):
        kind = q.kCGEventFlagsChanged if key == "Alt_R" else q.kCGEventKeyDown if down else q.kCGEventKeyUp
        k._handle(kind, {"flags": 0x40 | q.kCGEventFlagMaskAlternate if key == "Alt_R" and down else 0, q.kCGKeyboardEventKeycode: code})
    press(True)
    k.set_hotkey(key)
    press(True)
    press(False)
    assert said == ["down", "up"]


def test_a_button_of_the_mouse_dictates_too(mac):
    m, q, said = mac.start(), mac.quartz, []
    k = m.KeyWatcher("Alt_R", lambda what, at: said.append(what))
    k.set_mouse("back")

    def button(n, down, flags=0):
        return k._handle(q.kCGEventOtherMouseDown if down else q.kCGEventOtherMouseUp, {"flags": flags, q.kCGMouseEventButtonNumber: n})

    def option(down):
        return k._handle(q.kCGEventFlagsChanged, {"flags": q.kCGEventFlagMaskAlternate | 0x40 if down else 0, q.kCGKeyboardEventKeycode: 61})
    assert button(3, True) and k.mouse_held() and button(3, False) and said == ["down", "up"] and not k.mouse_held(), "and the app in front gets neither"
    for other in (2, 4, 5):
        assert not button(other, True) and not button(other, False)
    assert said == ["down", "up"]
    option(True)
    assert button(3, True) and button(3, False) and said == ["down", "up", "down"], "the key is held already"
    option(False)
    assert said == ["down", "up"] * 2
    button(3, True)
    option(True)
    option(False)
    assert said == ["down", "up"] * 2 + ["down"], "and the other way round"
    button(3, True)  # the release got lost
    button(3, False)
    assert said == ["down", "up"] * 2 + ["down", "down", "up"]
    button(3, True, q.kCGEventFlagMaskCommand | 0x8)
    button(3, False)
    assert said[-2:] == ["reply", "up"]
    k.set_mouse("")
    assert not button(3, True) and not button(3, False)
