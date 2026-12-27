"""Reading the clipboard through a stand-in for KDE's side of the conversation."""
import os
import socket
import struct
import sys
import threading
import time

import pytest

if not sys.platform.startswith("linux"):
    pytest.skip("Linux only", allow_module_level=True)

from sotto.desktop import datacontrol, wayland


def text(value):
    b = value.encode() + b"\0"
    return struct.pack("I", len(b)) + b + b"\0" * (-len(b) % 4)


class Compositor(threading.Thread):
    """Knows a clipboard and a highlighted text, each {type: contents}. A content of None is an app that never answers."""

    def __init__(self, path, copied, highlighted, manager="ext_data_control_manager_v1"):
        super().__init__(daemon=True)
        self.offers = {0xFF000000: copied, 0xFF000001: highlighted}
        self.manager = manager
        self.kept = []
        self.door = socket.socket(socket.AF_UNIX)
        self.door.bind(path)
        self.door.listen()

    def run(self):
        while True:
            self.talk(self.door.accept()[0])

    def talk(self, c):
        def send(obj, code, args=b""):
            c.sendall(struct.pack("II", obj, (8 + len(args)) << 16 | code) + args)
        fds, buffer, bound = [], b"", {}
        while True:
            more, new, _, _ = socket.recv_fds(c, 4096, 8)
            fds += new
            if not more:
                return
            buffer += more
            while len(buffer) >= 8 and len(buffer) >= struct.unpack_from("I", buffer, 4)[0] >> 16:
                obj, what = struct.unpack_from("II", buffer)
                body, buffer = buffer[8:what >> 16], buffer[what >> 16:]
                if (obj, what & 0xFFFF) == (1, 0):  # sync
                    send(struct.unpack("I", body)[0], 0, struct.pack("I", 0))
                elif (obj, what & 0xFFFF) == (1, 1):  # get_registry
                    for n, kind in enumerate(("wl_compositor", "wl_seat", self.manager)):
                        send(struct.unpack("I", body)[0], 0, struct.pack("I", n) + text(kind) + struct.pack("I", 5))
                elif obj == 2:  # bind
                    bound[struct.unpack_from("I", body, len(body) - 4)[0]] = struct.unpack_from("I", body)[0]
                elif bound.get(obj) == 2 and what & 0xFFFF == 1:  # get_data_device
                    device = struct.unpack_from("I", body)[0]
                    for code, (offer, held) in zip((1, 3), self.offers.items()):
                        if held is None:
                            send(device, code, struct.pack("I", 0))
                            continue
                        send(device, 0, struct.pack("I", offer))
                        for kind in held:
                            send(offer, 0, text(kind))
                        send(device, code, struct.pack("I", offer))
                elif obj in self.offers and what & 0xFFFF == 0:  # receive
                    value, fd = self.offers[obj][body[4:].split(b"\0")[0].decode()], fds.pop(0)
                    if value is None:
                        self.kept.append(fd)
                        continue
                    with open(fd, "wb") as f:
                        f.write(value)


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    def make(copied, highlighted=None, **more):
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
        monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-9")
        c = Compositor(str(tmp_path / "wayland-9"), copied, highlighted, **more)
        c.start()
        return c
    return make


def test_what_was_copied_and_highlighted_in_a_wayland_app(desktop):
    picture = os.urandom(300_000)  # more than fits in a pipe
    desktop({"text/plain;charset=utf-8": "Grüße".encode(), "image/png": picture}, {"text/plain": b"this"})
    with datacontrol.look() as offer:
        assert offer.types == ["text/plain;charset=utf-8", "image/png"]
        assert offer.read() == {"text/plain;charset=utf-8": "Grüße".encode(), "image/png": picture}
    with datacontrol.look(primary=True) as offer:
        assert offer.read() == {"text/plain": b"this"}


def test_an_empty_clipboard_and_the_older_protocol(desktop):
    desktop(None, manager="zwlr_data_control_manager_v1")
    with datacontrol.look() as offer:
        assert offer.types == [] and offer.read() == {}


def test_an_app_that_does_not_answer_holds_nothing_up(desktop):
    desktop({"text/plain": b"quick", "text/html": None})
    before = len(os.listdir("/proc/self/fd"))
    with datacontrol.look() as offer:
        assert offer.read(seconds=0.2) == {"text/plain": b"quick"}
    assert len(os.listdir("/proc/self/fd")) <= before + 2  # nothing left open but the stand-in's own


def test_desktops_without_it(desktop, tmp_path, monkeypatch):
    desktop({}, manager="something_else")
    assert datacontrol.look() is None
    monkeypatch.setenv("WAYLAND_DISPLAY", "nothing-here")
    assert datacontrol.look() is None


@pytest.fixture
def sway(desktop, monkeypatch):
    """Sway with wl-copy, and a program that takes a paste."""
    monkeypatch.setattr(wayland, "WLROOTS", True)
    monkeypatch.setattr(wayland.shutil, "which", lambda name: name)
    timer = threading.Timer
    monkeypatch.setattr(wayland.threading, "Timer", lambda _after, do, args: timer(0.15, do, args))

    def make(copied, **more):
        c, d = desktop(copied, **more), wayland.Desktop.__new__(wayland.Desktop)
        d.pasted = []

        def run(*cmd, stdin=None):
            if cmd[0] == "wl-paste":
                return next((v.decode() for t, v in (c.offers[0xFF000000] or {}).items() if t.startswith("text/plain")), None)
            if "--primary" not in cmd:
                kind = cmd[2] if "--type" in cmd else "text/plain"
                c.offers[0xFF000000] = None if "--clear" in cmd else {kind: stdin.encode() if isinstance(stdin, str) else stdin}
            return ""
        monkeypatch.setattr(wayland, "_run", run)
        d._press = lambda keys: d.pasted.append(next(iter(c.offers[0xFF000000].values())).decode()) or True
        return c, d
    return make


def later(what, seconds=2):
    end = time.monotonic() + seconds
    while not (got := what()) and time.monotonic() < end:
        time.sleep(0.01)
    return got


PICTURE = os.urandom(300_000)


@pytest.mark.parametrize("copied, back", [
    ({"image/png": PICTURE}, {"image/png": PICTURE}), ({"text/html": b"<img>", "image/jpeg": b"jpg", "image/png": PICTURE}, {"image/png": PICTURE}), ({"text/plain": b"old", "text/html": b"<b>old"}, {"text/plain": b"old"}),
    ({"UTF8_STRING": "Grüße".encode(), "STRING": b"Gr??e"}, {"text/plain": "Grüße".encode()}), (None, None)])
def test_what_was_copied_on_sway_is_there_again(sway, copied, back):
    """A screenshot was gone after a dictation."""
    c, d = sway(copied)
    assert d.paste({"text": "some words"}) and d.pasted == ["some words"]
    assert later(lambda: c.offers[0xFF000000] == back), c.offers[0xFF000000] and list(c.offers[0xFF000000])


def test_what_is_copied_right_after_a_dictation_stays_on_sway(sway):
    c, d = sway({"text/plain": b"old"})
    d.paste({"text": "some words"})
    c.offers[0xFF000000] = {"text/plain": b"new"}
    d._back.join()
    assert c.offers[0xFF000000] == {"text/plain": b"new"}
    c.offers[0xFF000000] = {"image/png": PICTURE}
    for words in ("one", "two", "three"):  # the next ones come before it was given back
        d.paste({"text": words})
    assert d.pasted[1:] == ["one", "two", "three"] and later(lambda: c.offers[0xFF000000] == {"image/png": PICTURE})
    d.paste({"text": "four"})
    c.offers[0xFF000000] = {"text/plain": b"copied in between"}
    d.paste({"text": "five"})
    assert later(lambda: c.offers[0xFF000000] == {"text/plain": b"copied in between"})


def test_a_desktop_that_doesnt_tell_keeps_the_text_as_before(sway):
    c, d = sway({"text/plain": b"old"}, manager="something_else")
    d.paste({"text": "some words"})
    assert later(lambda: c.offers[0xFF000000] == {"text/plain": b"old"})


def test_our_own_clipboard_is_told_apart(desktop, monkeypatch):
    monkeypatch.setattr(wayland, "WLROOTS", False)
    d = wayland.Desktop.__new__(wayland.Desktop)
    c = desktop({"text/plain": b"theirs"})
    assert d.copied() == {"text/plain": b"theirs"} and d.copied_since()
    c.offers[0xFF000000] = {"text/plain": None, datacontrol.OURS: None}  # reading this would wait for ourselves
    assert d.copied() is None and not d.copied_since()
