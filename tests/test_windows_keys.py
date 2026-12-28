"""The dictation key on Windows, on a stand-in for its keyboard. With real keys: tests/tools/platform_e2e.py, on GitHub."""
import os
import sys
import time

import pytest

import fakewindows


@pytest.fixture
def windows(monkeypatch):
    module, board = fakewindows.load(monkeypatch)
    said = []

    def watch(hotkey):
        """The watcher with its hook set, but without a loop: the test is the one that calls it."""
        k = module.KeyWatcher(hotkey, lambda what, at: said.append(what))
        module.user32.GetMessageW = lambda *a: 0
        module.user32.UnhookWindowsHookEx, unhook = (lambda h: 0), module.user32.UnhookWindowsHookEx
        k.run()
        module.user32.UnhookWindowsHookEx = unhook
        return k
    usual = sys.getswitchinterval()
    yield module, board, said, watch
    sys.setswitchinterval(usual)


HOT = 0xA3


def test_a_hook_that_windows_took_away_is_set_again(windows, monkeypatch):
    module, board, said, watch = windows
    k = watch("Control_R")
    board.key(HOT, True)
    board.key(HOT, False)
    assert said == ["down", "up"]
    board.hooks.clear()  # Windows does that without a word
    board.key(HOT, True)
    board.key(HOT, False)
    assert said == ["down", "up"], "now the key is dead"
    k._renew()
    assert not board.hooks, "keys came through a moment ago, so there's no reason yet"
    k._seen -= 16
    k._renew()
    board.key(HOT, True)
    board.key(HOT, False)
    assert said == ["down", "up"] * 2


def test_after_sleeping_it_doesnt_take_that_long(windows, monkeypatch):
    module, board, said, watch = windows
    k = watch("Control_R")
    board.key(HOT, True)
    board.key(HOT, False)
    board.hooks.clear()
    began = time.time
    monkeypatch.setattr(module.time, "time", lambda: began() + 3600)
    k._renew()
    assert len(board.hooks) == 1


def test_there_is_never_more_than_one_and_never_none(windows):
    module, board, said, watch = windows
    k, there = watch("Control_R"), []
    unhook = module.user32.UnhookWindowsHookEx
    module.user32.UnhookWindowsHookEx = lambda h: (there.append(len(board.hooks)), unhook(h))
    for _ in range(5):
        k._seen -= 16
        k._renew()
        assert len(board.hooks) == 1
    assert there == [2] * 5, "the new one comes first"


CAPS, CTRL, WIN, SHIFT, ALT, NOTHING = 0x14, 0xA2, 0x5B, 0xA0, 0xA4, 0xE8
CTRL_, SHIFT_ = 0x11, 0x10  # either side


def test_caps_lock_is_kept_from_windows(windows):
    module, board, said, watch = windows
    k, desktop = watch("Caps_Lock"), module.Desktop()
    for n in range(200):
        board.key(CAPS, True)
        assert desktop.key_down("Caps_Lock") and not board.held, "Windows doesn't know that it's held, so it can't be asked"
        for _ in range(n % 4):
            board.key(CAPS, True)  # a held key repeats itself
        board.key(CAPS, False)
        assert not desktop.key_down("Caps_Lock") and not board.capitals
    assert said == ["down", "up"] * 200 and not board.reached
    assert k.held() is False


def test_with_shift_it_is_for_capitals(windows):
    module, board, said, watch = windows
    watch("Caps_Lock")
    for on in (True, False, True):
        board.key(SHIFT, True)
        board.key(CAPS, True)
        board.key(CAPS, True)  # held for a moment
        board.key(SHIFT, False)  # let go of in any order
        board.key(CAPS, False)
        assert board.capitals == on and not board.held
        assert set(said) == {"shift"}
        said.clear()
    board.key(CAPS, True)  # talking with capitals on leaves them on
    board.key(CAPS, False)
    assert said == ["down", "up"] and board.capitals
    said.clear()
    board.key(CAPS, True)  # and Shift afterwards is for editing by voice
    board.key(SHIFT, True)
    board.key(CAPS, False)
    board.key(SHIFT, False)
    assert said == ["down", "shift", "up"] and board.capitals


def test_capitals_that_a_busy_computer_let_through_are_switched_off_again(windows):
    module, board, said, watch = windows
    k = watch("Caps_Lock")
    board.busy = True
    board.key(CAPS, True)
    board.key(CAPS, False)
    board.busy = False
    assert board.capitals and k._check is not None and said == ["down", "up"]
    k._put_back()  # a moment later
    board.key(HOT, False)  # whatever comes next
    assert not board.capitals and said == ["down", "up"], "and that wasn't taken for the dictation key"
    board.key(SHIFT, True)
    board.key(CAPS, True)
    board.key(CAPS, True)
    board.key(CAPS, False)
    board.key(SHIFT, False)
    board.key(CAPS, True)
    board.key(CAPS, False)
    k._put_back()
    board.key(HOT, False)
    assert board.capitals, "those that were wanted stay"
    board.key(CAPS, True)
    k._put_back()
    assert not board.queue, "not while it's held"


def test_choosing_it_switches_capitals_off_once(windows):
    module, board, said, watch = windows
    k = watch("Control_R")
    board.key(CAPS, True)
    board.key(CAPS, False)
    assert board.capitals and said == ["other"]
    k.set_hotkey("Caps_Lock")
    board.key(HOT, False)  # whatever comes next
    assert not board.capitals and not board.held
    board.key(SHIFT, True)
    board.key(CAPS, True)
    board.key(CAPS, False)
    board.key(SHIFT, False)
    k.set_hotkey("Caps_Lock")  # as with every change in the settings
    board.key(HOT, False)
    assert board.capitals, "capitals that were wanted stay"


def test_a_release_of_caps_lock_that_got_lost(windows, monkeypatch):
    """Nobody can ask Windows about it. But a key that has repeated itself and stopped isn't held any more."""
    module, board, said, watch = windows
    k = watch("Caps_Lock")
    board.key(CAPS, True)
    began = time.monotonic
    monkeypatch.setattr(module.time, "monotonic", lambda: began() + 60)
    assert k.held(), "a key that a program presses never repeats itself, and may well be held for a minute"
    board.key(CAPS, True)
    assert k.held()
    monkeypatch.setattr(module.time, "monotonic", lambda: began() + 63)
    assert not k.held()
    board.key(CAPS, True)
    board.key(SHIFT, True)  # from here on, it's Shift that repeats itself
    monkeypatch.setattr(module.time, "monotonic", lambda: began() + 90)
    assert k.held()


@pytest.mark.parametrize("keys", [(CTRL, WIN), (WIN, CTRL), (0xA3, 0x5C)])
def test_ctrl_and_win(windows, keys):
    module, board, said, watch = windows
    watch("Control_Super")
    desktop = module.Desktop()
    for n in range(100):
        board.key(keys[0], True)
        assert said[-1:] != ["down"] and not desktop.key_down("Control_Super")
        board.key(keys[1], True)
        assert said[-1] == "down" and desktop.key_down("Control_Super")
        board.key(keys[1], True)
        first, second = keys if n % 2 else keys[::-1]
        board.key(first, False)
        assert said[-1] == "up"
        board.key(second, False)
    assert said == ["down", "up"] * 100, "and Ctrl alone isn't told either, because it moves no cursor"
    assert not board.held
    downs = [vk for vk, down in board.reached if down]
    assert downs.count(NOTHING) == 100, "so that the Start menu stays closed"
    at = board.reached.index((NOTHING, True))
    assert (keys[1], True) in board.reached[:at] and (WIN if WIN in keys else 0x5C, False) in board.reached[at:]


def test_ctrl_and_win_with_other_keys(windows):
    module, board, said, watch = windows
    k = watch("Control_Super")
    k.set_letters({"n": "notes"})
    board.key(CTRL, True)
    board.key(0x43, True)
    board.key(0x43, False)
    board.key(CTRL, False)
    board.key(WIN, True)
    board.key(0x45, True)
    board.key(0x45, False)
    board.key(WIN, False)
    assert said == ["other", "other"], "Ctrl + C and Win + E are what they always were"
    said.clear()
    board.reached.clear()
    for vk in (CTRL, WIN, 0x44):  # a new desktop
        board.key(vk, True)
    assert said == ["down", "other"] and (0x44, True) in board.reached, "the engine takes this for a shortcut"
    board.key(0x44, False)
    board.key(0x4E, True)
    board.key(0x4E, False)
    assert said[-1] == "notes" and (0x4E, True) not in board.reached
    board.key(ALT, True)
    assert said[-1] == "reply"
    for vk in (ALT, WIN, CTRL):
        board.key(vk, False)
    assert said[-1] == "up" and not board.held


def test_0_is_only_ours_while_the_two_keys_are_held(windows):
    module, board, said, watch = windows
    watch("Control_R")

    def press(vk):
        board.key(vk, True)
        board.key(vk, False)
        return (vk, True) in board.reached
    assert press(0x30) and press(0x60)
    board.key(HOT, True)
    board.reached.clear()
    assert press(0x30) and "0" not in said, "Ctrl + 0 is the usual size of a page"
    board.key(ALT, True)
    board.reached.clear()
    said.clear()
    assert not press(0x30) and not press(0x60) and not press(0x0D) and not press(0x31) and said == ["0", "0", "enter", "1"]
    board.key(ALT, False)
    board.key(HOT, False)
    board.reached.clear()
    assert press(0x30) and said.count("0") == 2


def test_digits_and_arrows_are_only_ours_after_the_key_for_rewriting(windows):
    module, board, said, watch = windows
    k = watch("Control_R")
    k.set_letters({"r": "rewrite"})

    def press(*keys):
        for vk in keys:
            board.key(vk, True)
            board.key(vk, False)
    board.key(HOT, True)
    press(0x32, 0x28)
    assert said == ["down", "other", "other"] and (0x32, True) in board.reached, "the second tab of a browser"
    said.clear()
    board.reached.clear()
    press(0x52, 0x32, 0x63, 0x28, 0x26)
    assert said == ["rewrite", "2", "3", "next", "previous"] and not board.reached
    board.key(HOT, False)
    board.key(HOT, True)
    press(0x32)
    board.key(HOT, False)
    assert said[-3:] == ["down", "other", "up"] and (0x32, True) in board.reached


def test_the_other_keys_work_as_before(windows):
    module, board, said, watch = windows
    k = watch("Control_R")
    k.capture_escape(True)
    board.key(HOT, True)
    board.key(HOT, True)
    assert module.Desktop().key_down("Control_R")
    board.key(0x20, True)
    board.key(0x20, False)
    board.key(0x1B, True)
    board.key(0x1B, False)
    board.key(HOT, False)
    assert said == ["down", "space", "escape", "up"] and board.reached == [(HOT, True), (HOT, True), (HOT, False)]


@pytest.mark.parametrize("name", ["Menu", "Insert", "Pause", "Scroll_Lock", "F1", "F13", "F24"])
def test_a_key_that_does_something_by_itself_is_kept_from_the_program_in_front(windows, name):
    """Menu opened one each time, and F13 wrote ~~~~ into a shell."""
    module, board, said, watch = windows
    watch(name)
    vk, desktop = module._VK[name], module.Desktop()
    for _ in range(20):
        for _ in range(5):
            board.key(vk, True)
            assert desktop.key_down(name)
        board.key(vk, False)
        assert not desktop.key_down(name)
    assert said == ["down", "up"] * 20 and not board.reached
    module.Desktop().paste({"mintty": True})  # our own Shift + Insert still gets there
    board.key(SHIFT, False)
    assert (0x2D, True) in board.reached


@pytest.mark.parametrize("name", ["Control_R", "F5"])
def test_a_setting_that_is_saved_while_the_key_is_held_ends_nothing(windows, monkeypatch, name):
    """A download that has ended does that as well. Windows goes on repeating the key, which counted as a second press, and the dictation was over in the middle of a sentence."""
    module, board, said, watch = windows
    k, vk = watch(name), module._VK[name]
    for _ in range(3):
        board.key(vk, True)
    k.set_hotkey(name)
    for _ in range(3):
        board.key(vk, True)
    assert said == ["down"]
    board.key(vk, False)
    assert said == ["down", "up"]
    k.set_hotkey("F9")
    board.key(module._VK["F9"], True)
    assert said == ["down", "up", "down"], "another key counts at once"


def test_right_alt_opens_no_menu(windows):
    module, board, said, watch = windows
    watch("Alt_R")
    board.key(0xA5, True)
    board.key(0xA5, True)
    board.key(0xA5, False)
    assert said == ["down", "up"] and not board.held, "but it reaches the program, because AltGr is needed for signs such as @"
    assert (NOTHING, True) in board.reached[board.reached.index((0xA5, True)):board.reached.index((0xA5, False))]


TERMINAL = {1: (0, "explorer"), 10: (1, "windowsterminal"), 11: (10, "openconsole"), 12: (10, "powershell")}


def fill(value):
    return lambda window, buf, n: setattr(buf, "value", value) or len(value)


def test_what_else_runs_from_the_same_file(windows, monkeypatch):
    module, here = windows[0], r"C:\Users\Ann\Programs\LibreWispr\LibreWispr.exe"
    files = {os.getpid(): here, 11: here.lower(), 12: r"D:\Other\LibreWispr.exe", 13: r"C:\Windows\notepad.exe", 14: "", 15: here.replace("LibreWispr.exe", "sotto-cli.exe")}
    monkeypatch.setattr(module, "_processes", lambda: {pid: (1, module.PureWindowsPath(file or here).stem.lower()) for pid, file in files.items()})
    monkeypatch.setattr(module, "_file", files.get)
    assert module.running_from(here) == [11]


@pytest.mark.parametrize("processes, target, there", [
    ({**TERMINAL, 13: (12, "claude")}, {"class": "WindowsTerminal", "pid": 10}, [{12: "powershell", 13: "claude"}]),
    ({**TERMINAL, 13: (12, "grok")}, {"class": "WindowsTerminal", "pid": 10}, [{12: "powershell", 13: "grok"}]),
    ({**TERMINAL, 13: (12, "claude"), 20: (1, "cmd"), 21: (20, "conhost")}, {"class": "cmd", "pid": 20}, [{20: "cmd", 21: "conhost"}])])
def test_what_runs_in_the_console_in_front(windows, monkeypatch, processes, target, there):
    module, *_ = windows
    monkeypatch.setattr(module, "_processes", lambda: processes)
    module.user32.GetClassNameW = fill("ConsoleWindowClass" if target["class"] == "cmd" else "CASCADIA_HOSTING_WINDOW_CLASS")
    assert module.in_front({"title": "", "window": 1, **target}) == there


@pytest.mark.parametrize("program, kind, keys", [("cmd", "ConsoleWindowClass", [CTRL_, SHIFT_, 0x43]), ("ubuntu", "ConsoleWindowClass", [CTRL_, SHIFT_, 0x43]), ("claude", "ConsoleWindowClass", [CTRL_, SHIFT_, 0x43]),
                                                 ("WindowsTerminal", "CASCADIA_HOSTING_WINDOW_CLASS", [CTRL_, SHIFT_, 0x43]), ("mintty", "mintty", [CTRL_, 0x2D]), ("notepad", "Notepad", [CTRL_, 0x43])])
def test_reading_what_is_highlighted_interrupts_no_program(windows, monkeypatch, program, kind, keys):
    """A console window belongs to whatever was started in it, and there Ctrl + C ends that."""
    module, board, *_ = windows
    module.user32.GetForegroundWindow, module.user32.GetClassNameW, module.user32.GetWindowTextW = (lambda: 7), fill(kind), fill("title")
    monkeypatch.setattr(module, "_program", lambda window: (program, 4711))
    desktop = module.Desktop()
    front = desktop.focused()
    desktop.copy(front)
    assert [vk for vk, down, _ in board.queue if down] == keys
    board.queue.clear()
    desktop.paste(front)
    assert [vk for vk, down, _ in board.queue if down] == ([SHIFT_, 0x2D] if program == "mintty" else [CTRL_, 0x56]), "pasting is what it was"


def test_a_clock_that_stands_still_for_a_moment_changes_nothing(windows, monkeypatch):
    """The one of Windows only moves every 16 ms."""
    module, board, said, watch = windows
    k = watch("Caps_Lock")
    monkeypatch.setattr(module.time, "monotonic", lambda: 5000.0)
    board.key(SHIFT, True)
    for _ in range(3):
        board.key(CAPS, True)
    board.key(CAPS, False)
    board.key(SHIFT, False)
    assert board.capitals and k._capitals


DOWN, UP, MIDDLE, MIDDLE_UP, LEFT, MOVE = 0x020B, 0x020C, 0x0207, 0x0208, 0x0201, 0x0200


def test_a_button_of_the_mouse_dictates_too(windows):
    module, board, said, watch = windows
    k = watch("Control_R")
    k.set_mouse("back")
    k._renew_mouse()
    board.button(DOWN, 1)
    assert said == ["down"] and k.mouse_held()
    board.button(UP, 1)
    assert said == ["down", "up"] and not k.mouse_held() and not board.reached, "the program in front hears nothing of it"
    for message, number in ((DOWN, 2), (UP, 2), (MIDDLE, 0), (MIDDLE_UP, 0), (LEFT, 0), (MOVE, 0)):
        board.button(message, number)
    assert said == ["down", "up"] and len(board.reached) == 6, "the others are as they were"
    k.set_mouse("middle")
    board.button(MIDDLE)
    board.button(MIDDLE_UP)
    board.button(DOWN, 1)
    assert said == ["down", "up"] * 2 and board.reached[6:] == [(DOWN, 1)]
    board.key(HOT, True)
    board.key(HOT, False)
    assert said == ["down", "up"] * 3, "and so is the key"


def test_the_key_and_the_button_at_once_are_one_dictation(windows):
    module, board, said, watch = windows
    k = watch("Caps_Lock")
    k.set_mouse("back")
    k._renew_mouse()
    board.button(DOWN, 1)
    board.key(CAPS, True)
    board.key(CAPS, False)
    board.button(UP, 1)
    assert said == ["down", "up"] and not board.capitals
    board.key(CAPS, True)
    board.button(DOWN, 1)
    board.button(UP, 1)
    assert said == ["down", "up", "down"] and not k.mouse_held()
    board.key(CAPS, False)
    assert said == ["down", "up"] * 2 and board.reached == []


def test_a_button_with_alt_answers_an_agent(windows):
    module, board, said, watch = windows
    k = watch("Control_R")
    k.set_mouse("forward")
    k._renew_mouse()
    board.key(ALT, True)
    board.button(DOWN, 2)
    assert said == ["other", "reply"] and (NOTHING, True) in board.reached, "or letting go of Alt alone would open a menu"
    board.button(UP, 2)
    assert said[-1] == "up"


def test_a_button_whose_release_got_lost_works_again(windows):
    module, board, said, watch = windows
    k = watch("Control_R")
    k.set_mouse("back")
    k._renew_mouse()
    board.button(DOWN, 1)
    board.button(DOWN, 1)
    board.button(UP, 1)
    assert said == ["down", "down", "up"] and not k.mouse_held()


def test_the_mouse_is_only_watched_while_a_button_is_chosen(windows):
    """Windows asks a hook about every movement, and the pointer waits for the answer."""
    module, board, said, watch = windows
    k = watch("Control_R")
    usual = sys.getswitchinterval()
    assert board.mice == []
    k.set_mouse("back")
    assert sys.getswitchinterval() < usual
    k._renew_mouse()
    k._renew_mouse()
    assert len(board.mice) == 1
    board.mice.clear()  # taken away without a word
    k._mouse_seen -= 16
    k._renew_mouse()
    assert len(board.mice) == 1
    k.set_mouse("")
    k._renew_mouse()
    assert board.mice == [] and k._mouse_hook is None and sys.getswitchinterval() == usual


def test_a_program_of_an_administrator_takes_no_words(windows, monkeypatch):
    """Windows says nothing when it throws our keys away. A program that it doesn't let us look into is one of an administrator, too."""
    module, _, _, watch = windows
    elevated, ours = {40: 1, 41: 0}, module.os.getpid()
    elevated[ours] = 0

    def token(proc, _access, out):
        out._obj.value = proc
        return 0 if proc == 42 else 1

    def about(t, _what, out, _size, _):
        out._obj.value = elevated[t.value]
        return 1
    monkeypatch.setattr(module.ctypes, "get_last_error", lambda: 5, raising=False)
    module.kernel32.OpenProcess = lambda _access, _inherit, pid: pid if pid != 43 else 0
    module.advapi32.OpenProcessToken, module.advapi32.GetTokenInformation = token, about
    refuses = lambda pid: bool(module.Desktop.refuses({"pid": pid}))  # noqa: E731
    assert [refuses(p) for p in (40, 41, 42, 43, 0)] == [True, False, True, True, False]
    elevated[ours] = 1
    assert not refuses(40), "LibreWispr runs as administrator itself"
    assert watch("Control_R").deaf() == ""
