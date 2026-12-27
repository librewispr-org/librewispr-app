"""LibreWispr is there, and its thread is held up, so nobody is let in: its queue is full. A key binding then said that it isn't running, and the dictation was lost. On sockets of our own."""
import getpass
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

from sotto import agent, presence

if sys.platform == "win32":
    pytest.skip("its pipes work in another way", allow_module_level=True)

FULL = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="macOS says something else when a queue is full")


@pytest.fixture
def app(monkeypatch):
    """The socket of an app that does nothing until `wakes`."""
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:  # the name of a socket can't be long
        monkeypatch.setenv("DISPLAY", ":7")
        monkeypatch.setattr(agent.tempfile, "gettempdir", lambda: folder)
        monkeypatch.setattr(presence, "FILE", Path(folder) / "state")
        path = f"{folder}/sotto-{getpass.getuser()}" + (":7" if sys.platform.startswith("linux") else "")
        server, waiting = socket.socket(socket.AF_UNIX), []

        class App:
            env = {**os.environ, "TMPDIR": folder, "XDG_CACHE_HOME": folder, "PYTHONPATH": str(Path(__file__).parents[1])}
            heard: list = []

            @staticmethod
            def starts():
                server.bind(path)
                server.listen(0)

            ends = server.close

            @staticmethod
            def held_up():
                for _ in range(3):
                    s = socket.socket(socket.AF_UNIX)
                    s.setblocking(False)
                    s.connect_ex(path)
                    waiting.append(s)

            @staticmethod
            def wakes(after):
                def work():
                    time.sleep(after)
                    for s in waiting:
                        s.close()
                    while True:
                        try:
                            c, _ = server.accept()
                        except OSError:
                            return
                        if said := c.recv(1000):
                            App.heard.append(said.decode())
                            c.sendall(b'{"text": "here"}\n') if said.startswith(b"json") else None
                        c.close()
                threading.Thread(target=work, daemon=True).start()
        App.heard = []
        yield App
        for s in waiting:
            s.close()
        server.close()


def says(app, *what):
    begun = time.monotonic()
    p = subprocess.run([sys.executable, "-m", "sotto", *what], env=app.env, capture_output=True, text=True, timeout=30)
    return p.returncode, p.stderr.strip(), time.monotonic() - begun


@FULL
def test_the_dictation_key_waits_until_somebody_lets_it_in(app):
    app.starts()
    app.held_up()
    app.wakes(after=0.5)
    pressed = time.monotonic()
    assert says(app, "press")[:2] == (0, "")
    what, at = app.heard[0].split()
    assert what == "press" and pressed < float(at) < pressed + 0.45, "and it counts from when it was pressed"


@FULL
def test_an_app_that_lets_nobody_in_is_there_all_the_same(app):
    app.starts()
    app.held_up()
    code, why, took = says(app, "quit")
    assert code == 1 and why == "LibreWispr is running, but too busy to answer. Try again in a moment" and 0.9 < took < 5
    with pytest.raises(agent.Busy):
        agent.ask({"do": "recap"}, 5)
    app.wakes(after=0.3)
    assert agent.ask({"do": "recap"}, 5) == {"text": "here"} and json.loads(app.heard[0][5:]) == {"do": "recap"}


def test_nobody_waits_for_an_app_that_isnt_there(app):
    begun = time.monotonic()
    for crashed in (False, True):
        if crashed:  # its socket stays behind
            app.starts()
            app.ends()
        with pytest.raises(agent.NotRunning) as e:
            agent.connect(5)
        assert not isinstance(e.value, agent.Busy)
    assert time.monotonic() - begun < 0.5
    if sys.platform.startswith("linux"):
        assert says(app, "press")[:2] == (1, "LibreWispr isn't running")


def test_macos_refuses_while_the_queue_is_full(app, monkeypatch):
    """There, it says the same about a socket that nobody listens to any more. Only the app itself can tell: it writes down what it's doing."""
    app.starts()
    monkeypatch.setattr(agent.sys, "platform", "darwin")
    monkeypatch.setattr(agent.os, "stat", lambda path: type("Mine", (), {"st_uid": os.getuid()}))
    monkeypatch.setattr(agent.socket.socket, "connect", lambda self, path: (_ for _ in ()).throw(ConnectionRefusedError()))
    monkeypatch.setattr(agent, "BUSY_S", 0.1)
    with pytest.raises(agent.NotRunning) as e:
        agent.connect(5)
    assert not isinstance(e.value, agent.Busy)
    presence.FILE.write_text(f"{os.getpid()} ready\n\n")
    with pytest.raises(agent.Busy):
        agent.connect(5)
