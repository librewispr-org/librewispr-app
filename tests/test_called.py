"""LibreWispr is running, and somebody opens it once more: its window has to be there. For real, with the installed program: tests/tools/again.py, on GitHub."""
import gc
import time
from types import SimpleNamespace as Some

import pytest
from PySide6.QtCore import QCoreApplication, QPointF, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

import fakemac
import fakewindows
from sotto import app


class Part:
    """The icon, its menu or a line of it. Qt only makes real ones for a whole application, and another test may have begun a smaller one."""
    ActivationReason = QSystemTrayIcon.ActivationReason

    def __init__(self, *_):
        self.does = []
        self.activated = self.triggered = Some(connect=self.does.append, emit=lambda *a: [do(*a) for do in self.does])
        self.aboutToShow, self.opens, self.lines = Some(connect=lambda do: self.opens.append(do)), [], []
        self.words = str(_[0]) if _ else ""

    def setText(self, words):
        self.words = words

    def addAction(self, line):
        self.lines.append(line)

    def __getattr__(self, _name):
        return lambda *a: None


@pytest.fixture
def tray(monkeypatch):
    """The icon in the menu bar or the taskbar, and how often the window was opened."""
    qt, shown = QCoreApplication.instance() or QApplication([]), []
    for name in ("QSystemTrayIcon", "QMenu", "QAction", "QIcon", "draw_icon"):
        monkeypatch.setattr(app, name, Part)

    def make(mac, desktop):
        monkeypatch.setattr(app, "MAC", mac)
        nothing = Some(toggle=None, talk=None, open=None, choose=None)
        changed = []
        a = Some(qt=qt, shown=shown, show=lambda: shown.append(True), capture=nothing, asking=nothing, fix=nothing, notes=nothing, config={"paste_key": True},
                 hub=Some(configChanged=Some(connect=changed.append, emit=lambda: [do() for do in changed])),
                 engine=Some(desktop=desktop, recorder=None, toggle=lambda: shown.append("dictates"), pasteLast=lambda: shown.append("pasted"), typeLast=None, fixLabel="Right Ctrl + J", lastLabel="Alt + Shift + Z"))
        app.App._tray(a)
        return a
    yield make
    qt.processEvents()


def turn():
    """What waits for the event loop happens now."""
    done = []
    QTimer.singleShot(0, lambda: done.append(True))
    while not done:
        QCoreApplication.processEvents()


def test_on_a_mac_opening_it_again_shows_the_window(tray, monkeypatch, tmp_path):
    """macOS starts no second copy. It sends an event, and nobody else tells us: with the window closed there is no icon in the Dock either."""
    mac = fakemac.load(monkeypatch, tmp_path)
    a = tray(True, mac.start().Desktop())
    mac.events.loop_begins()
    turn()
    gc.collect()  # macOS doesn't keep the one that is told
    mac.events.opened_again()
    assert a.shown == [True]


def test_a_mistake_while_opening_doesnt_reach_macos(tray, monkeypatch, tmp_path):
    mac = fakemac.load(monkeypatch, tmp_path)
    desktop = mac.start().Desktop()
    desktop.when_opened(lambda: 1 / 0)
    mac.events.opened_again()
    monkeypatch.setattr(mac.events, "sharedAppleEventManager", lambda: None)
    desktop.when_opened(lambda: None)  # and one of macOS doesn't keep LibreWispr from starting


@pytest.mark.parametrize("mac", [True, False])
def test_on_a_mac_a_click_on_the_icon_only_opens_its_menu(tray, mac):
    """Qt says "Trigger" when a menu in the menu bar opens. The window that came along took the keyboard from the program that the last dictation was meant for."""
    a = tray(mac, Some(when_opened=lambda do: None))
    a.tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
    assert a.shown == ([] if mac else [True])


def test_on_windows_it_comes_to_the_front(monkeypatch):
    """The second copy, which the Start menu has started, may do that. This one may not: it hasn't been used just now."""
    module, board = fakewindows.load(monkeypatch)
    window = Some(windowStates=lambda: Qt.WindowState.WindowNoState, setWindowStates=lambda s: None, setVisible=lambda on: None, raise_=lambda: None, requestActivate=lambda: module.user32.SetForegroundWindow(4711), winId=lambda: 4711)
    a = Some(window=window, hub=Some(dataChanged=Some(emit=lambda: None), lookAtTheme=lambda: None), engine=Some(desktop=module.Desktop(), giving=Some(stop=lambda: None)))
    a._to_front = lambda w: app.App._to_front(a, w)
    window.requestActivate()
    assert board.front == 0, "as Microsoft describes it"
    app.App.show(a)
    assert board.front == 4711


def test_the_menu_names_the_keys_as_they_are_now(tray):
    a = tray(False, Some())
    names = lambda: [line.words for line in a.menu.lines if "the last dictation" in line.words]  # noqa: E731
    assert names() == ["Correct the last dictation\tRight Ctrl + J", "Paste the last dictation again\tAlt + Shift + Z"]
    a.engine.fixLabel, a.config["paste_key"] = "F9 + K", False
    a.hub.configChanged.emit()
    assert names() == ["Correct the last dictation\tF9 + K", "Paste the last dictation again"]
    a.engine.fixLabel = ""  # as after a change of the desktop's own
    a.menu.opens[0]()
    assert names()[0] == "Correct the last dictation"


def test_on_windows_the_menu_is_about_the_program_used_before_it(tray, monkeypatch):
    """For its menu, a window that nobody sees takes the keyboard, and Windows leaves it there. The words went nowhere."""
    module, board = fakewindows.load(monkeypatch)
    desk = module.Desktop()
    hidden, player, letter = 1, 2, 3
    monkeypatch.setattr(desk, "programs", lambda: [{"id": player, "app": "On another desktop"}, {"id": letter, "app": "Notepad"}])
    monkeypatch.setattr(desk, "place", lambda w: {"shown": w == letter})
    monkeypatch.setattr(desk, "focused", lambda: {"window": board.front, "pid": 0} if board.front else None)
    module.user32.IsWindowVisible = lambda w: w.value != hidden
    a = tray(False, desk)
    line = next(line for line in a.menu.lines if line.words.startswith("Paste"))
    for front in (hidden, 0, letter, player):  # 0: the taskbar. The last two can be seen, so nothing has to be done
        board.front, a.shown[:] = front, []
        line.triggered.emit()
        end = time.monotonic() + 2
        while not a.shown and time.monotonic() < end:
            QCoreApplication.processEvents()
        assert a.shown == ["pasted"] and board.front == (player if front == player else letter)
    line, board.front, a.shown[:] = next(line for line in a.menu.lines if line.words.startswith("Start or stop dictating")), hidden, []
    line.triggered.emit()
    assert not a.shown, "the program comes back first"
    end = time.monotonic() + 2
    while not a.shown and time.monotonic() < end:
        QCoreApplication.processEvents()
    assert a.shown == ["dictates"] and board.front == letter
    a.engine.recorder = object()
    line.triggered.emit()
    assert a.shown == ["dictates"] * 2, "and to stop, nobody waits"


def test_elsewhere_the_menu_starts_a_dictation_at_once(tray):
    a = tray(False, Some())
    next(line for line in a.menu.lines if line.words.startswith("Start or stop dictating")).triggered.emit()
    assert a.shown == ["dictates"]


def test_the_window_comes_back_as_large_as_it_was(window):
    w = window()
    a = Some(window=w.win, hub=w.hub, engine=Some(desktop=Some(), giving=Some(stop=lambda: None)))
    a._to_front = lambda it: app.App._to_front(a, it)
    state = lambda: w.win.windowStates()  # noqa: E731
    small, large, away = Qt.WindowState.WindowNoState, Qt.WindowState.WindowMaximized, Qt.WindowState.WindowMinimized
    for before in (large, small):
        w.win.setWindowStates(before)
        app.App.show(a)
        assert state() == before, "it was open already"
        w.win.close()
        w.wait(lambda: not w.win.isVisible())
        app.App.show(a)
        w.wait()
        assert w.win.isVisible() and state() == before, "it was closed"
        w.win.setWindowStates(state() | away)
        app.App.show(a)
        assert state() == before, "it was put away"


def test_what_needs_a_permission_leads_to_where_it_can_be_given(window):
    w = window()
    w.hub._set_status({"ok": True, "message": "", "llm": True, "clean": "", "permission": "macOS no longer lets LibreWispr notice your dictation key."})
    w.page("settings")
    label = w.find("Needs permission")
    QTest.mouseClick(w.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, label.mapToScene(QPointF(3, 3)).toPoint())
    assert w.wait(lambda: any("no longer lets" in str(c.property("text")) for c in w.items()), 1), "and not to the models"
    w.hub._set_status({"ok": False, "message": "", "llm": True, "clean": "", "permission": ""})
    w.page("settings")
    label = w.find("Not ready")
    QTest.mouseClick(w.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, label.mapToScene(QPointF(3, 3)).toPoint())
    assert w.wait(lambda: w.find("1. Speech"), 1)
