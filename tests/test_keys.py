"""Keys that LibreWispr keeps from other apps on X11, without a screen."""
import os
import struct
import sys
from types import SimpleNamespace

import pytest

if not sys.platform.startswith("linux"):
    pytest.skip("X11 only", allow_module_level=True)

from Xlib import XK, X

from sotto.desktop import x11

CODES = {"1": 10, "2": 11, "0": 19, "KP_0": 90, "Return": 36, "Alt_L": 64, "Down": 116, "Up": 111, "r": 27, "Control_R": 105, "F9": 75, "space": 65, "n": 57, "Control_L": 37, "Super_L": 133, "Super_R": 134, "Caps_Lock": 66, "Shift_L": 50}


class Server:
    """Writes down what it is asked to keep back, and how much had been asked for each time something was sent."""
    def __init__(self):
        self.kept, self.sent, self.buttons = [], [], []
        self.first = {}  # what a key is by itself, where that isn't what it's called above
        self.notes = {}  # and what is written on its root window
        self.taken, self.repeats = False, [255] * 32  # is the whole keyboard ours just now, as it is from when a key goes down that we asked for? And which keys repeat themselves

    def keysym_to_keycode(self, sym):
        return next((code for name, code in CODES.items() if XK.string_to_keysym(name) == sym), 0)

    def keycode_to_keysym(self, code, _):
        return XK.string_to_keysym(self.first.get(code) or next(name for name, c in CODES.items() if c == code))

    def get_modifier_mapping(self):
        return [[50, 62], [66], [37, 105], [64], [77], [], [133], []]

    def grab_key(self, code, held, *_, **__):
        self.kept.append((code, held))

    def ungrab_key(self, code, held, **_):
        if (code, held) in self.kept:  # X11 doesn't mind if it wasn't
            self.kept.remove((code, held))

    def grab_button(self, button, held, *_, **__):
        self.buttons.append((button, held))

    def ungrab_button(self, button, held, **_):
        self.buttons.remove((button, held))

    def ungrab_keyboard(self, _time):
        self.taken = False

    def change_keyboard_control(self, key, auto_repeat_mode, onerror=None):
        self.repeats[key // 8] = self.repeats[key // 8] & ~(1 << key % 8) | (auto_repeat_mode == X.AutoRepeatModeOn) << key % 8

    def intern_atom(self, name):
        return name

    def get_display_name(self):
        return ":nowhere"  # what waits for our end asks this one, and never the screen of whoever runs the tests

    def change_property(self, name, kind, size, value):
        self.notes[name] = value

    def delete_property(self, name):
        self.notes.pop(name, None)

    def flush(self):
        self.sent.append(len(self.kept))
    sync = flush


@pytest.mark.parametrize("key, held", [("Control_R", X.ControlMask), ("F9", 0)])
def test_the_keys_as_they_come_with_the_dictation_key_are_asked_for_first(key, held):
    """Someone may press both at almost the same moment, and all the other combinations take a while."""
    w = x11.KeyWatcher.__new__(x11.KeyWatcher)
    w.d = w.root = server = Server()
    w.set_hotkey(key)
    keys = [XK.XK_space, XK.string_to_keysym("n")]
    w._grab(keys, True)
    first = server.kept[:server.sent[0]]
    assert set(first) == {(code, held | lock) for code in (65, 57) for lock in (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask)}
    assert len(server.kept) == len(set(server.kept)) == 2 * 4 * 10  # and none of the others is forgotten
    w._grab(keys, False)
    assert not server.kept


@pytest.mark.parametrize("key, shift, by_word, what", [
    ("back", False, False, "back"), ("back", True, False, "back"), ("back", False, True, "word_back"), ("delete", False, True, "word_delete"), ("delete", True, False, ""),
    ("left", True, False, "mark_left"), ("left", True, True, "mark_word_left"), ("right", False, True, "word_right"), ("home", False, False, "home"), ("end", True, False, "mark_end"), ("end", False, True, "")])
def test_what_a_key_does_to_a_text(key, shift, by_word, what):
    from sotto.desktop import stroke
    from sotto.retouch import EDITS
    assert stroke(key, shift, by_word) == what and what in EDITS | {""}


def test_a_key_that_is_held_down_counts_every_time():
    w, done = x11.KeyWatcher.__new__(x11.KeyWatcher), []
    w.on_edit, w._follow, w._down, w._pressed_last = done.append, True, False, (22, "back")
    r = x11.Repeats.__new__(x11.Repeats)
    r.again, r.down, r.d = w._again, set(), None
    presses = [(X.KeyPress, 22)] * 4 + [(X.KeyRelease, 22), (X.KeyPress, 22), (X.KeyRelease, 22), (X.KeyPress, 38), (X.KeyPress, 38)]
    for kind, code in presses:
        r.told(kind, code)
    assert done == ["back"] * 3, "the first time, raw events have told already, and 38 isn't the last key that did something"
    w._follow = False
    r.told(X.KeyPress, 22), r.told(X.KeyPress, 22)
    assert len(done) == 3


def watcher(key):
    w = x11.KeyWatcher.__new__(x11.KeyWatcher)
    w.d = w.root = server = Server()
    w._mods, w._xkb, w.down = set(), 1, set()
    w.d.pending_events = lambda: 0
    w._pressed = lambda codes: bool(w.down & codes)
    w.locks = []
    w._lock = lambda: w.locks.append(w._capitals)
    w.set_hotkey(key)
    return w, server


def test_ctrl_and_super_keep_the_other_keys_too():
    w, server = watcher("Control_Super")
    w._grab([XK.XK_space], True)
    both = X.ControlMask | X.Mod4Mask
    assert set(server.kept[:server.sent[0]]) == {(65, both | lock) for lock in (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask)}, "first the ones that come with these two"
    assert (65, both | X.ShiftMask) in server.kept and len(server.kept) == len(set(server.kept))
    w._grab([XK.XK_space], False)
    assert not server.kept


def test_ctrl_and_super_count_when_both_are_down():
    w, _ = watcher("Control_Super")
    control, super_, letter = 37, 133, 57
    assert w._dictates(letter, True) is None
    w._mods, w.down = {control}, {control}
    assert w._dictates(control, True) is False
    w._mods, w.down = {control, super_}, {control, super_}
    assert w._dictates(super_, True) is True
    assert w._dictates(control, False) is False
    w._mods, w.down = {control, super_}, {super_}  # the release of Ctrl got lost
    assert w._dictates(super_, True) is False and w._mods == {super_}
    w._mods, w.down, w.d.pending_events = {control, super_}, set(), lambda: 1  # both were let go of already, and that is still on its way
    assert w._dictates(super_, True) is True


def test_caps_lock_leaves_capitals_as_they_were_chosen():
    w, _ = watcher("Caps_Lock")
    shifts = {50}
    assert w.code == 66 and w.locks == [False], "choosing it switches them off"
    w.set_hotkey("Caps_Lock")
    assert w.locks == [False], "once"
    assert not w._for_capitals(True, shifts) and not w._for_capitals(False, shifts) and w.locks == [False] * 3
    for on in (True, False):
        w._mods, w.down = set(shifts), set(shifts)
        assert w._for_capitals(True, shifts) and w._for_capitals(True, shifts), "holding it changes nothing"
        w._mods, w.down = set(), set()
        assert w._for_capitals(False, shifts), "with Shift let go of first"
        assert w._capitals == on == w.locks[-1]
        assert not w._for_capitals(True, shifts) and w.locks[-1] == on, "a dictation doesn't change them"
        w._for_capitals(False, shifts)


def test_a_caps_lock_that_changes_the_language_is_left_alone(monkeypatch):
    first = {66: "ISO_Next_Group"}
    monkeypatch.setattr(Server, "keycode_to_keysym", lambda self, code, _: XK.string_to_keysym(first.get(code, "a")) or 1)
    assert watcher("Caps_Lock")[0].code == 0


def run(monkeypatch, key, steps):
    """The watcher's own loop. `steps`: (code, "down" or "up", the keys that are down then), with "button" for one of the mouse, with "old" for the news that comes while a key is kept from other apps, or
    something to do once it waits. What it said, and what it still keeps."""
    w, server = watcher(key)
    said, steps = [], list(steps)
    w.on_key, w.letters, w._ask, w._pretend, w._running = lambda what, at: said.append(what), {"n": "notes", "r": "rewrite"}, "", set(), True
    w._down = w._holding = w._follow = w.watch_paste = w._want_escape = w._has_escape = w._want_last = w._has_last = False
    w._muted_until = w.touched = 0.0
    w._wake_r, w._wake_w = os.pipe()

    def next_event():
        code, what, w.down = steps.pop(0)
        server.taken = what.endswith("down") and ((code, 0) in server.kept or server.taken)
        if "button" in what:
            kind = {"old button down": X.ButtonPress, "old button up": X.ButtonRelease}.get(what)
            return SimpleNamespace(type=kind, detail=code) if kind else SimpleNamespace(type=35, evtype=15 if what == "button down" else 16, _data={"data": struct.pack("=HIIH", 2, 0, code, 9)})
        if what.startswith("old"):
            return SimpleNamespace(type=X.KeyRelease if what == "old up" else X.KeyPress, detail=code)
        return SimpleNamespace(type=35, evtype=13 if what == "down" else 14, _data={"data": struct.pack("=HIIH", 2, 0, code, 9)})

    def wait(*_):
        steps.pop(0)(w) if steps else setattr(w, "_running", False)
        return [], [], []
    server.fileno, server.next_event, server.pending_events = lambda: 0, next_event, lambda: bool(steps) and not callable(steps[0])
    monkeypatch.setattr(x11, "select", SimpleNamespace(select=wait))
    w._sync_key()
    w.run()
    assert not w._own_key and server.repeats == [255] * 32 and not server.notes and not w._after, "when it ends, nothing is left of it"
    return said, server.kept


def test_the_dictation_key_comes_up_before_the_key_pressed_with_it(monkeypatch):
    """While Space is kept from other apps, only the old kind of news tells about any key."""
    said = run(monkeypatch, "Control_R", [(105, "down", {105}), (65, "down", {105, 65}), (105, "old up", {65}), (65, "old up", {65}), (65, "old down", {65}), (65, "old up", set()),
                                          (65, "down", {65}), (65, "up", set()), (105, "down", {105}), (105, "up", set())])
    assert said == (["down", "space", "up", "other", "down", "up"], [])


@pytest.mark.parametrize("key, code", [("Control_R", 105), ("Caps_Lock", 66), ("F9", 75)])
def test_a_release_that_was_never_told_gives_the_other_keys_back(monkeypatch, key, code):
    assert run(monkeypatch, key, [(code, "down", {code}), lambda w: w.down.clear()]) == (["down", "up"], [])


def test_saving_a_setting_while_the_key_is_held(monkeypatch):
    assert run(monkeypatch, "Control_R", [(105, "down", {105}), lambda w: w.set_hotkey("Control_R"), (105, "up", set())]) == (["down", "up"], [])
    both = [(37, "down", {37}), (133, "down", {37, 133})]
    assert run(monkeypatch, "Control_Super", [*both, lambda w: w.set_hotkey("F9")]) == (["down", "up"], []), "also with another key chosen"


@pytest.mark.parametrize("key, code", [("F9", 75), ("Menu", 135), ("Insert", 118)])
def test_a_key_that_does_something_by_itself_is_kept_from_the_app_in_front(monkeypatch, key, code):
    """F5 loaded the page anew, and Menu opened one."""
    monkeypatch.setitem(CODES, key, code)
    seen = []

    def look(w):
        seen.append(((code, 0) in w.d.kept, (code, X.ShiftMask) in w.d.kept, w.d.taken, bool(w.d.repeats[code // 8] >> code % 8 & 1)))
    said, kept = run(monkeypatch, key, [look, (code, "down", {code}), (code, "old down", {code}), look, (57, "down", {code, 57}), (57, "up", {code}), (code, "up", set()), look, lambda w: w.set_hotkey("Control_R"),
                                        lambda w: w._sync_key(), look])
    assert said == ["down", "notes", "up"] and not kept
    shift = key != "Insert"  # Shift + Insert pastes, also when we do it
    assert seen == [(True, shift, False, False)] * 3 + [(False, False, False, True)], "it's ours, and nobody else's keys are, not even while it's held"
    assert run(monkeypatch, "Control_R", [lambda w: w._sync_key(), look])[0] == [] and not seen[-1][0], "one that does nothing by itself is watched, and that's all"


def test_a_key_repeats_itself_again_after_a_kill(monkeypatch, tmp_path):
    """The server leaves it as it was told for the whole session. Holding F5 or Insert did nothing any more, until LibreWispr was started and ended once more."""
    asked = tmp_path / "asked"
    (tmp_path / "xset").write_text(f'#!/bin/sh\necho "$@" >> "{asked}"\n')
    (tmp_path / "xset").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setitem(CODES, "F5", 71)
    w, server = watcher("F5")
    w._down = False
    w._sync_key()
    assert server.notes == {x11._STILL: [71]} and not server.repeats[8] >> 7 & 1 and not asked.exists()
    after = w._after
    after.stdin.close()  # as the system does when it's killed
    assert after.wait(5) == 0 and asked.read_text() == "-display :nowhere r 71\n"
    w._after = None

    # And if nobody was left to do that, the next one does it, whichever key it has.
    server.screen, server.display = lambda: SimpleNamespace(root=server), server
    server.xinput_select_events, server.get_extension_major = lambda what: None, lambda name: 0
    server.get_full_property = lambda name, kind: SimpleNamespace(value=server.notes[name]) if name in server.notes else None
    monkeypatch.setattr(x11.display, "Display", lambda: server)
    monkeypatch.setattr(x11.xinput, "XIQueryVersion", lambda **_: None)
    monkeypatch.setattr(x11.KeyWatcher, "_pretenders", lambda self: set())
    x11.KeyWatcher("Control_R", lambda *a: None)
    assert server.repeats == [255] * 32 and not server.notes


def test_words_can_be_pasted_while_space_is_still_down(monkeypatch):
    """The dictation key and Space end a long recording, and its text comes at once. As long as Space was down, X11 gave every key to us, also the ones that paste."""
    seen = []
    run(monkeypatch, "F9", [(75, "down", {75}), (65, "down", {75, 65}), lambda w: seen.append(w.d.taken), (65, "old down", {75, 65}), lambda w: seen.append(w.d.taken), (65, "up", {75}), (75, "up", set())])
    assert seen == [True, False]


def test_a_button_of_the_mouse_dictates_too(monkeypatch):
    """The server tells of it in two ways at once, or only in one. Both are one press."""
    choose = lambda w: (w.set_mouse("back"), w._sync_mouse())  # noqa: E731
    both = [(8, "button down", set()), (8, "old button down", set()), (8, "button up", set()), (8, "old button up", set())]
    for steps in (both, both[::2], both[1::2], [both[0], both[1], both[3]]):
        assert run(monkeypatch, "Control_R", [choose, *steps]) == (["down", "up"], [])
    assert run(monkeypatch, "Control_R", both[::2])[0] == ["click"], "it isn't anything special unless it's chosen"
    others = [(n, "button down", set()) for n in (1, 2, 3, 9, 4, 5)]
    assert run(monkeypatch, "Control_R", [choose, *others])[0] == ["click"] * 4, "and the wheel isn't a click"
    said, kept = run(monkeypatch, "Control_R", [choose, both[0], (57, "down", {57}), (57, "up", set()), both[2]])
    assert said == ["down", "notes", "up"] and not kept, "with the letters, as with the key"


def test_digits_and_arrows_are_only_ours_after_the_key_for_rewriting(monkeypatch):
    """Ctrl + 1 is the first tab of a browser."""
    seen = []
    look = lambda w: seen.append({code for code, _ in w.d.kept} & {10, 11, 116, 111})  # noqa: E731
    down, up = [(105, "down", {105}), (105, "up", set())]
    keys = [(c, kind, {105, c} if kind == "down" else {105}) for c in (11, 116, 111) for kind in ("down", "up")]
    said, kept = run(monkeypatch, "Control_R", [down, *keys, look, (27, "down", {105, 27}), (27, "up", {105}), look, *keys, up, down, *keys, up])
    assert said == ["down", "other", "other", "other", "rewrite", "2", "next", "previous", "up", "down", "other", "other", "other", "up"]
    assert seen == [set(), {10, 11, 116, 111}] and not kept, "and they go back with the dictation key"


def test_0_is_only_ours_while_the_two_keys_are_held(monkeypatch):
    monkeypatch.setattr(x11.KeyWatcher, "_hold", lambda w, on: setattr(w, "_holding", on) or on)  # the whole keyboard, as it is from then on
    asked = []
    look = lambda w: asked.append({code for code, _ in w.d.kept} & {19, 90, 36})  # noqa: E731
    press = lambda code, held: [(code, "down", {*held, code}), (code, "up", held)]  # noqa: E731
    said, _ = run(monkeypatch, "Control_R", [*press(19, set()), look, (105, "down", {105}), *press(19, {105}), look, (64, "down", {105, 64}), *press(19, {105, 64}), *press(90, {105, 64}),
                                             *press(36, {105, 64}), *press(10, {105, 64}), (64, "up", {105}), (105, "up", set()), *press(19, set()), look])
    assert [s for s in said if s not in ("other", "up")] == ["down", "reply", "0", "0", "enter", "1"], "Ctrl + 0 is the usual size of a page"
    assert asked == [set()] * 3, "otherwise it's never asked for, and goes to the program in front"


def test_the_key_and_the_button_at_once_are_one_dictation(monkeypatch):
    choose = lambda w: (w.set_mouse("back"), w._sync_mouse())  # noqa: E731
    key, button = [(105, "down", {105}), (105, "up", set())], [(8, "button down", set()), (8, "button up", set())]
    assert run(monkeypatch, "Control_R", [choose, button[0], *key, button[1]])[0] == ["down", "up"]
    assert run(monkeypatch, "Control_R", [choose, key[0], (8, "button down", {105}), (8, "button up", {105}), key[1]])[0] == ["down", "up"]
    assert run(monkeypatch, "Control_R", [choose, button[0], lambda w: None, lambda w: None, button[1]])[0] == ["down", "up"], "it counts as held, although no key is"


def test_the_button_is_kept_from_the_apps_only_while_it_is_chosen():
    w, server = watcher("Control_R")
    w._wake_w = os.open(os.devnull, os.O_WRONLY)
    w.set_mouse("back")
    w._sync_mouse()
    assert {b for b, _ in server.buttons} == {8} and (8, 0) in server.buttons and (8, X.ShiftMask) in server.buttons and not any(held & (X.ControlMask | X.Mod4Mask) for _, held in server.buttons)
    w.set_mouse("middle")
    w._button = True
    w._sync_mouse()
    assert {b for b, _ in server.buttons} == {8}, "not in the middle of a dictation"
    w._button = False
    w._sync_mouse()
    assert {b for b, _ in server.buttons} == {2}
    for name in ("left", "right", ""):
        w.set_mouse(name)
        w._sync_mouse()
        assert server.buttons == []
    os.close(w._wake_w)
