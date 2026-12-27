"""For the tests of sync: the real server as a program of its own, and devices that each have their own folder."""
from __future__ import annotations

import functools
import getpass
import hashlib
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
from sotto.sealed import b64
from sotto.store import Store
from sotto.sync import SAYS, ComeIn, LetIn, Sync, Trouble, read_link

HERE = Path(__file__).parents[1]


@functools.cache
def program() -> str:
    """The server, built from server/. LIBREWISPR_SERVER: one that is there already."""
    if ready := os.environ.get("LIBREWISPR_SERVER"):
        return ready
    if not (go := shutil.which("go")):
        why = "The sync server is written in Go, and Go isn't here: https://go.dev/dl"
        pytest.fail(why) if os.environ.get("CI") else pytest.skip(why)
    source = hashlib.sha256(b"".join(f.name.encode() + f.read_bytes() for f in sorted((HERE / "server").iterdir()) if f.suffix in (".go", ".mod", ".sum", ".html"))).hexdigest()[:16]
    folder = Path(os.environ.get("SOTTO_TESTS_IN") or tempfile.gettempdir()) / f"librewispr-server-{getpass.getuser()}"  # one for all that run at the same time, and for the next time
    folder.mkdir(mode=0o700, exist_ok=True)
    if sys.platform != "win32" and (folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o077):
        pytest.fail(f"{folder} isn't ours")
    end = ".exe" * (sys.platform == "win32")
    file, new = folder / f"{source}{end}", folder / f"{source}-{os.getpid()}{end}"
    if file.exists():
        return str(file)
    for old in folder.iterdir():
        if time.time() - old.stat().st_mtime > 86400:
            old.unlink(missing_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")} | {"CGO_ENABLED": "0"}
    if sys.platform != "win32":  # the tests have a home of their own, and what Go has built before is in the real one
        import pwd
        env["HOME"] = pwd.getpwuid(os.getuid()).pw_dir
    subprocess.run([go, "build", "-o", str(new), "."], cwd=HERE / "server", env=env, check=True)
    try:
        new.replace(file)
    except PermissionError:  # on Windows, when another one was quicker and is using it
        new.unlink()
    return str(file)


class RealServer:
    running: list[RealServer] = []

    def __init__(self, folder: Path, **settings):
        self.folder, self.settings, self.port = folder, settings, 0
        self.start()

    def env(self) -> dict:
        return {**os.environ, "LIBREWISPR_DATA": str(self.folder), "LIBREWISPR_LISTEN": f"127.0.0.1:{self.port}", "LIBREWISPR_TEST_STDIN": "1", **self.settings}

    def start(self) -> None:
        self.log = open(self.folder.with_suffix(".log"), "ab+")
        for _ in range(40):
            said = self.log.seek(0, os.SEEK_END)
            self.proc = subprocess.Popen([program()], env=self.env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log)  # it ends when this end is closed, so none is left when a test breaks off
            if at := re.search(rb"port (\d+)", self.proc.stdout.readline()):
                break
            self.proc.wait(10)
            self.log.seek(said)
            why = self.log.read().decode()
            if "already uses" not in why:
                pytest.fail(f"The server doesn't start: {why}")
            time.sleep(0.25)  # when it starts again, a test beside this one may have been given its port for a moment
        else:
            pytest.fail(why)
        self.port = int(at[1])
        self.url = f"http://127.0.0.1:{self.port}"
        self.running.append(self)

    def stop(self) -> None:
        if self in self.running:
            self.running.remove(self)
        self.proc.terminate()
        self.proc.wait(10)
        self.proc.stdin.close()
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

    def start_over(self) -> str:
        self.words12 = self.sync.begin()
        return self.words12

    def stands(self) -> dict:
        """What it knows of each thing, to compare it with other devices."""
        return {r["id"]: (r["state"], json.loads(r["seen"])) for r in self.sync.items.db.execute("SELECT * FROM sync_items WHERE state NOT IN ('hidden', 'off') AND seen<>'{}'")}

    def aside(self) -> dict[str, int]:
        """What others have deleted, and is still here, out of sight."""
        return {r["kind"]: r["n"] for r in self.sync.items.db.execute("SELECT kind, COUNT(*) AS n FROM aside GROUP BY kind")}

    def bring_back(self) -> None:
        self.sync.items.bring_back(0, 1e12)
        self.store.reread()

    def names(self) -> list[str]:
        return sorted(d["name"] for d in self.sync.devices())

    # what can be seen on it
    def words(self) -> dict:
        return {w["word"]: w["sounds"] for w in self.store.words()}

    def snippets(self) -> dict:
        return {s["trigger"]: s["text"] for s in self.store.snippets()}

    def said(self) -> list[str]:
        return [h["text"] for h in self.store.history(limit=10**6)]


def let_in(there: Device, new: Device, by_link: bool = True) -> tuple[str, str]:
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
        server = next(s for s in RealServer.running if s.folder == folder)
        server.stop()
        server.run("restore", str(copy))
        server.start()


_direct: list[RealServer] = []


class Line:
    """The way from the devices to a server without limits, for tests that ask it thousands of things. before(server, method, path, body, query): an answer in the place of the server's, or None.
    after(server, method, path, answer): what becomes of its answer, or None. lose(): does this one get lost?"""

    def __init__(self, folder: Path):
        while _direct:  # of the test before this one
            _direct.pop().stop()
        self.server = RealServer(folder, LIBREWISPR_TEST_UNLIMITED="1")
        self.store = Tables(self.server)
        _direct.append(self.server)
        self.http = httpx.Client(timeout=30, headers={"Host": "localhost"})
        self.calm()

    def calm(self) -> None:
        self.before, self.after, self.lose = lambda *a: None, lambda *a: None, lambda: False

    def ask(self, method: str, path: str, body: bytes = b"", token: bytes = b"", **query) -> httpx.Response:
        for again in (True, False):
            try:
                return self.http.request(method, self.server.url + path, content=body, params=query, headers={"Authorization": f"Bearer {b64(token)}"} if token else {})
            except httpx.TransportError:  # the line from before the server was restarted
                if not again:
                    raise

    def call(self, server, method: str, path: str, body: bytes = b"", **query) -> bytes:
        got = self.before(server, method, path, body, query)
        if got is None:
            r = self.ask(method, path, body, server.token, **query)
            if self.lose():
                raise Trouble("lost", "offline")
            if r.status_code != 200:
                why = r.json()["error"]
                raise Trouble(SAYS.get(why, why), why)
            got = r.content
            changed = self.after(server, method, path, got)
            got = got if changed is None else changed
        return got

    def restore(self, copy: Path) -> None:
        self.store.restore(self.server.folder, copy)


def first(folder: Path, server, name: str = "Laptop") -> Device:
    """The first device of a new account. server: a Line or a RealServer."""
    d = Device(folder, name)
    d.words12 = d.sync.begin(name, "http://localhost" if isinstance(server, Line) else server.url, server.store.invite(1) if isinstance(server, Line) else server.invite())
    d.round()
    return d


def talked(d: Device, days: int, notes: int = 0, who: str = "Said", every: float = 1) -> None:
    """Somebody has dictated something every hour, or every so many hours, and recorded something so many times."""
    now = time.time()
    with d.store.db as db:
        db.executemany("INSERT INTO history(ts,raw,text,words,speech_s,latency_ms) VALUES(?,?,?,3,2,500)", [(now - n * 3600 * every - 60, f"raw {who} {n}", f"{who} {n}") for n in range(int(days * 24 / every))])
        for n in range(notes):
            note = db.execute("INSERT INTO notes(started,title,seconds) VALUES(?,?,600)", (now - n * days * 86400 / notes - 60, f"Meeting {n}")).lastrowid
            db.execute("INSERT INTO parts(note,n,start,raw,text) VALUES(?,0,0,'x',?)", (note, f"{who} in meeting {n}"))


def keeps(d: Device, days: int) -> None:
    """Keep for so many days. The app deletes what is older at once, and looks again every hour."""
    d.config.update({"keep_days": days})
    d.store.prune(days)
