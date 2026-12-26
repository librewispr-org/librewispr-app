"""For the tests of sync: the real server as a program of its own, and devices that each have their own folder."""
from __future__ import annotations

import atexit
import functools
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest

from sotto.config import Config
from sotto.items import Styles
from sotto.sealed import phrase_of
from sotto.store import Store
from sotto.sync import ComeIn, LetIn, Sync

HERE = Path(__file__).parents[1]


@functools.cache
def program() -> str:
    """The server, built from server/. LIBREWISPR_SERVER: one that is there already."""
    if ready := os.environ.get("LIBREWISPR_SERVER"):
        return ready
    if not (go := shutil.which("go")):
        why = "The sync server is written in Go, and Go isn't here: https://go.dev/dl"
        pytest.fail(why) if os.environ.get("CI") else pytest.skip(why)
    folder = Path(tempfile.mkdtemp(prefix="server-", dir=os.environ.get("SOTTO_TESTS_IN")))
    file = folder / ("librewispr-server.exe" if sys.platform == "win32" else "librewispr-server")
    env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")} | {"CGO_ENABLED": "0"}
    if sys.platform != "win32":  # the tests have a home of their own, and what Go has built before is in the real one
        import pwd
        env["HOME"] = pwd.getpwuid(os.getuid()).pw_dir
    subprocess.run([go, "build", "-o", str(file), "."], cwd=HERE / "server", env=env, check=True)
    return str(file)


class RealServer:
    running: list[RealServer] = []

    def __init__(self, folder: Path, **settings):
        self.folder, self.settings, self.port = folder, settings, 0
        self.start()

    def env(self) -> dict:
        return {**os.environ, "LIBREWISPR_DATA": str(self.folder), "LIBREWISPR_LISTEN": f"127.0.0.1:{self.port}", **self.settings}

    def start(self) -> None:
        self.log = open(self.folder.with_suffix(".log"), "ab+")
        self.proc = subprocess.Popen([program()], env=self.env(), stdout=subprocess.PIPE, stderr=self.log)
        self.port = int(re.search(rb"port (\d+)", self.proc.stdout.readline())[1])
        self.url = f"http://127.0.0.1:{self.port}"
        self.running.append(self)

    def stop(self) -> None:
        if self in self.running:
            self.running.remove(self)
        self.proc.terminate()
        self.proc.wait(10)
        self.proc.stdout.close()
        self.log.close()

    def run(self, *args: str, **kw) -> subprocess.CompletedProcess:
        return subprocess.run([program(), *args], env=self.env(), capture_output=True, check=kw.pop("check", True), **kw)

    def invite(self) -> str:
        return re.search(rb"[0-9A-Z]{5}(-[0-9A-Z]{5}){3}", self.run("invite").stdout)[0].decode()


class Device:
    def __init__(self, folder: Path, name: str):
        self.folder, self.name = folder / name, name
        self.folder.mkdir(exist_ok=True)
        self.config, self.store = Config(self.folder / "config.json"), Store(self.folder / "sotto.db")
        self.notices: list[str] = []
        self.sync = Sync(self.folder, Styles(self.config), self.notices.append)

    def again(self) -> None:
        """As if LibreWispr was closed and opened."""
        self.sync.items.db.close()
        self.sync = Sync(self.folder, Styles(self.config), self.notices.append)

    def round(self) -> None:
        self.sync.round()
        self.store.reread()

    def say(self, words: str, folder: str = "") -> None:
        self.store.add(words.lower(), words, "ghostty", 3, 500, True, True, folder)
        time.sleep(0.002)

    def new_phrase(self) -> str:
        words = phrase_of(os.urandom(16))
        self.sync.new_phrase(words)
        return words

    # what can be seen on it
    def words(self) -> dict:
        return {w["word"]: w["sounds"] for w in self.store.words()}

    def snippets(self) -> dict:
        return {s["trigger"]: s["text"] for s in self.store.snippets()}

    def said(self) -> list[str]:
        return [h["text"] for h in self.store.history()]


def let_in(there: Device, new: Device, by_link: bool = True) -> tuple[str, str]:
    from sotto.sync import read_link
    host = LetIn(there.sync, by_link)
    if by_link:
        link = read_link(host.link)
        guest = ComeIn(new.sync, link["server"], link["room"], new.name, link["key"])
    else:
        guest = ComeIn(new.sync, there.sync.server.address, host.code.lower(), new.name)
    for _ in range(4):
        host.look()
        guest.look()
    assert host.stage == guest.stage == "check"
    numbers = host.number, guest.number
    host.yes()
    guest.yes()
    for _ in range(4):
        guest.look()
        host.look() if host.stage != "done" else None
        if guest.stage == "done":
            break
    assert host.stage == guest.stage == "done"
    return numbers


def settle(*devices: Device) -> None:
    for _ in range(3):
        for d in devices:
            d.round()


class Tables:
    """What the server keeps, for looking at, for changing as only a hostile server would, and for backups."""

    def __init__(self, server: RealServer):
        self.server, self.path = server, server.folder / "sync.db"

    @contextmanager
    def open(self, write: bool = False):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.execute("COMMIT")
        finally:
            db.close()

    def invite(self, days: float) -> str:
        return re.search(rb"[0-9A-Z]{5}(-[0-9A-Z]{5}){3}", self.server.run("invite", "--days", str(days)).stdout)[0].decode()

    def backup(self, to: Path) -> None:
        self.server.run("backup", str(to))

    @staticmethod
    def restore(folder: Path, copy: Path) -> None:
        """`from sotto_server import store; store.restore(…)`, as the tests write it since the server was a Python program."""
        server = next(s for s in RealServer.running if s.folder == folder)
        server.stop()
        server.run("restore", str(copy))
        server.start()


sys.modules["sotto_server"] = type("SottoServer", (), {"store": Tables})


_direct: list[RealServer] = []
atexit.register(lambda: [s.stop() for s in _direct])


def directly(server, folder: Path):
    """The same server without limits, and with answers that can get lost, for tests that ask it thousands of things."""
    from sotto import sync
    while _direct:  # of the test before this one
        _direct.pop().stop()
    server = RealServer(folder, LIBREWISPR_TEST_UNLIMITED="1")
    _direct.append(server)
    http = httpx.Client(timeout=30, headers={"Host": "localhost"})

    def call(self, method, path, body=None, **query):
        r = http.request(method, server.url + path, json=body, params=query, headers={"Authorization": f"Bearer {self.token}"} if self.token else {})
        got = json.loads(r.content)
        if call.lose():
            raise sync.Trouble("lost", "offline")
        if r.status_code != 200:
            raise sync.Trouble(got["error"], got["error"])
        return got
    call.lose = lambda: False
    forget = type("Nothing", (), {"clear": lambda self: None})()  # it was restarted, and has forgotten all logins
    call.app = type("App", (), {"store": Tables(server), "logins": type("Logins", (), {"things": forget})(), "server": server})()
    return call
