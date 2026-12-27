"""LibreWispr is running, and somebody opens it once more: its window has to be there. For real, with the installed program: tests/tools/again.py, on GitHub."""
import gc
from types import SimpleNamespace as Some

import pytest
from PySide6.QtCore import QCoreApplication, QTimer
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
        a = Some(qt=qt, shown=shown, show=lambda: shown.append(True), capture=nothing, asking=nothing, fix=nothing, notes=nothing, config={"paste_key": True},
                 engine=Some(desktop=desktop, toggle=None, pasteLast=None, typeLast=None, fixLabel="", lastLabel=""))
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
    window = Some(show=lambda: None, raise_=lambda: None, requestActivate=lambda: module.user32.SetForegroundWindow(4711), winId=lambda: 4711)
    a = Some(window=window, hub=Some(dataChanged=Some(emit=lambda: None), lookAtTheme=lambda: None), engine=Some(desktop=module.Desktop()))
    a._to_front = lambda w: app.App._to_front(a, w)
    window.requestActivate()
    assert board.front == 0, "as Microsoft describes it"
    app.App.show(a)
    assert board.front == 4711
