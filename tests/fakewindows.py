"""Just enough of Windows to load desktop/windows.py elsewhere: its keyboard, with hooks, held keys and Caps Lock, as Microsoft describes them.
A key goes through the hooks first, the newest one first. Only if none keeps it does it count as pressed, switch capitals and reach the app in front."""
import ctypes
import importlib.util
import sys
import types
from pathlib import Path

CAPS = 0x14


class Any:
    """A function of Windows that nobody here asks anything of."""
    argtypes = restype = None

    def __init__(self, do=lambda *a: 0):
        self.do = do

    def __call__(self, *a):
        return self.do(*a)


class Library:
    def __init__(self, **functions):
        for name, do in functions.items():
            setattr(self, name, Any(do))

    def __getattr__(self, name):
        setattr(self, name, Any())
        return getattr(self, name)


class Keyboard:
    def __init__(self):
        self.mice = []  # the hooks for the mouse, in the same way
        self.hooks, self.held, self.capitals, self.reached = [], set(), False, []  # reached: what the app in front got
        self.set, self.queue = 0, []
        self.busy = False  # then Windows doesn't wait for what a hook says, and the key goes through
        self.front, self.last_input = 0, "the program in front"  # which window is in front, and who had to do with the last key or click

    def hook(self, kind, proc, *_):
        self.set += 1
        (self.mice if kind == 14 else self.hooks).insert(0, (self.set, proc))
        return self.set

    def unhook(self, handle):
        self.hooks, self.mice = ([h for h in hooks if h[0] != handle] for hooks in (self.hooks, self.mice))
        return 1

    def button(self, message, number=0):
        """A mouse button, or a movement."""
        for _, proc in list(self.mice):
            m = self.module._MOUSE(5, 5, number << 16, 0, 0, 0)
            if proc(0, message, ctypes.addressof(m)):
                break
        else:
            self.reached.append((message, number))
        while self.queue:
            self._one(*self.queue.pop(0))

    def key(self, vk, down, extra=0):
        self._one(vk, down, extra)
        while self.queue:  # what a hook has pressed meanwhile comes after the key that it was called for
            self._one(*self.queue.pop(0))

    def _one(self, vk, down, extra):
        for _, proc in list(self.hooks):
            k = self.module._KBD(vk, 0, 0, 0, extra)
            if proc(0, 0x0100 if down else 0x0101, ctypes.addressof(k)) and not self.busy:
                return
        if down and vk == CAPS and CAPS not in self.held:
            self.capitals = not self.capitals
        (self.held.add if down else self.held.discard)(vk)
        self.reached.append((vk, down))

    def state(self, vk):
        both = {0x10: (0xA0, 0xA1), 0x11: (0xA2, 0xA3), 0x12: (0xA4, 0xA5)}.get(vk, ())
        return -0x8000 if self.held & {vk, *both} else 0

    def to_front(self, window):
        """SetForegroundWindow: only for the program that is in front already or has to do with the last input. For any other, the button in the taskbar blinks."""
        if self.last_input != "us":
            return 0
        self.front = getattr(window, "value", window)
        return 1

    def send(self, n, events, _size):
        self.last_input = "us"
        self.queue += [(events[i].u.ki.vk, not events[i].u.ki.flags & 2, events[i].u.ki.extra) for i in range(n)]
        return n


def load(monkeypatch):
    """desktop/windows.py and the keyboard it is connected to."""
    board = Keyboard()
    user = Library(SetWindowsHookExW=board.hook, UnhookWindowsHookEx=board.unhook, GetAsyncKeyState=board.state, SendInput=board.send, SetForegroundWindow=board.to_front, CallNextHookEx=lambda *a: 0,
                   GetKeyState=lambda vk: board.state(vk) | (board.capitals if vk == CAPS else 0), VkKeyScanW=lambda c: c, MapVirtualKeyW=lambda *a: 0)
    monkeypatch.setattr(ctypes, "WinDLL", lambda name, **_: user if name == "user32" else Library(), raising=False)
    monkeypatch.setattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, raising=False)
    spec = importlib.util.spec_from_file_location("sotto.desktop.windows", Path(__file__).parents[1] / "sotto/desktop/windows.py")
    module = importlib.util.module_from_spec(spec)
    assert isinstance(module, types.ModuleType)
    monkeypatch.setitem(sys.modules, "sotto.desktop.windows", module)
    spec.loader.exec_module(module)
    board.module = module
    return module, board
