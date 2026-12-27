"""Gigabytes on the first day: a line that breaks costs nobody more than the time it's gone, and nothing but the whole file ever counts."""
import errno
import hashlib
import io
import tarfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from sotto import locallm, localstt

DATA = bytes(range(256)) * 8000  # 2 MB
SHA = hashlib.sha256(DATA).hexdigest()


class Host:
    """A server for files. `plan` says what it does with each request, one after the other: a number is how many bytes come before the line breaks, "short" the same without a word about it,
    "busy" and "gone" are answers, and None is all of it."""

    def __init__(self):
        self.plan, self.asked, self.data = [], [], DATA
        host = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                at = int((self.headers.get("range") or "bytes=0-")[6:-1])
                host.asked.append(at)
                what = host.plan.pop(0) if host.plan else None
                if what in ("busy", "gone"):
                    self.send_response(503 if what == "busy" else 404)
                    self.send_header("content-length", "0")
                    return self.end_headers()
                body = host.data[at:]
                self.send_response(206 if at else 200)
                self.send_header("content-range", f"bytes {at}-{len(host.data) - 1}/{len(host.data)}")
                if what == "short":  # as some proxies do it: no length, and then it's simply over
                    self.send_header("connection", "close")
                else:
                    self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body[:600_000] if what == "short" else body if what is None else body[:what])
                self.close_connection = True
                return None
        self.handler, self.server = H, None
        self.open()

    def open(self, port=0):
        self.server = ThreadingHTTPServer(("127.0.0.1", port), self.handler)
        self.server.daemon_threads = True
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/model.gguf"


@pytest.fixture
def host(monkeypatch):
    monkeypatch.setattr(localstt, "AGAIN_S", (0.05,))
    for v in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(v, raising=False)
    h = Host()
    yield h
    h.close()


@pytest.fixture
def get(host, tmp_path):
    """Fetches the file, and notes how many bytes counted and what was said meanwhile."""
    def fetch(stopped=lambda: False, sha=SHA):
        localstt._fetch(host.url, get.file, sha, lambda n, stage="Downloading": (get.bytes.append(n), get.said.append(stage)), stopped)
    fetch.file, fetch.bytes, fetch.said = tmp_path / "model.gguf", [], []
    fetch.part = tmp_path / "model.gguf.part"
    get = fetch
    return fetch


def test_it_goes_on_however_often_the_line_breaks(host, get):
    host.plan = [700_000, 0, "short", 1, "busy", 300_000]
    get()
    assert get.file.read_bytes() == DATA and not get.part.exists()
    assert host.asked[0] == 0 and host.asked == sorted(host.asked) and host.asked[-1] > 1_000_000, "each time from where it stopped"
    assert sum(get.bytes) == len(DATA) and all(n >= 0 for n in get.bytes), "nothing counts twice"
    assert f"Waiting for the network. {localstt.BY_ITSELF}" in get.said and f"127.0.0.1 is busy. {localstt.BY_ITSELF}" in get.said and get.said[-1] == "Downloading"


def test_without_a_network_it_waits_and_says_so(host, get, monkeypatch):
    monkeypatch.setattr(localstt, "BLOCKED_S", 0.3)
    host.close()
    fetching = threading.Thread(target=get, daemon=True)
    fetching.start()
    end = time.monotonic() + 20  # Windows takes two seconds to say that nobody is there
    while time.monotonic() < end and "company" not in (get.said or [""])[-1]:
        time.sleep(0.01)
    assert get.said[0] == f"Waiting for the network. {localstt.BY_ITSELF}" and get.said[-1] == f"{get.said[0]}. If other pages open, a company network may be blocking 127.0.0.1"
    host.open(host.port)  # the lid is open again
    fetching.join(20)
    assert not fetching.is_alive() and get.file.read_bytes() == DATA


def test_it_can_be_stopped_while_it_waits(host, get, monkeypatch):
    monkeypatch.setattr(localstt, "AGAIN_S", (60,))
    host.plan, stop = [100_000], threading.Event()
    threading.Timer(0.3, stop.set).start()
    begun = time.monotonic()
    with pytest.raises(localstt._Stopped):
        get(stop.is_set)
    assert time.monotonic() - begun < 2 and not get.file.exists() and get.part.exists()
    get()  # and once somebody wants it after all
    assert host.asked == [0, 100_000] and get.file.read_bytes() == DATA, "it goes on there"


def test_what_the_network_has_nothing_to_do_with_is_said_at_once(host, get, monkeypatch):
    host.plan = ["gone"]
    with pytest.raises(localstt.DownloadError, match="127.0.0.1 refused the download"):
        get()
    assert host.asked == [0]

    def full(fd):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(localstt.os, "fsync", full)
    with pytest.raises(localstt.DownloadError, match="The disk is full"):
        get()
    assert not get.file.exists()


def test_only_the_right_file_counts(host, get):
    get.part.write_bytes(b"x" * 900_000)  # after a power cut, there may be nothing in it
    get()
    assert host.asked == [900_000, 0] and get.file.read_bytes() == DATA, "once more from the beginning"
    get()
    assert len(host.asked) == 2, "it's here already"
    get.file.unlink()
    host.data = DATA[:-1] + b"?"
    with pytest.raises(localstt.DownloadError, match="damaged"):
        get()
    assert len(host.asked) == 4 and not get.file.exists() and not get.part.exists()


# --- a virus scanner looks at what is new -----------------------------------------------------------------------------

@pytest.fixture
def engine(tmp_path, monkeypatch):
    """The engine to download, on a Windows where new files are held for a moment."""
    fetched = []

    def fetch(url, to, sha, step, stopped):
        if not to.exists():
            fetched.append(to.name)
            with tarfile.open(to, "w:gz") as t:
                for name in ("llama/llama-server", "llama/llama-server.exe"):
                    t.addfile(tarfile.TarInfo(name), io.BytesIO(b""))
    monkeypatch.setattr(locallm, "root", lambda: tmp_path)
    monkeypatch.setattr(locallm, "_fetch", fetch)
    monkeypatch.setattr(localstt, "WINDOWS", True)
    rename = Path.rename

    def get(held: float):
        free = time.monotonic() + held

        def refused(self, to):
            if self.is_dir() and time.monotonic() < free:
                raise PermissionError(13, "Access is denied", str(self))
            return rename(self, to)
        monkeypatch.setattr(Path, "rename", refused)
        locallm._fetch_engine(13683, "x.tar.gz", "", lambda *a: None, lambda: get.stop)
    get.stop, get.fetched, get.there = False, fetched, lambda: list((tmp_path / "llama-b13683").rglob("llama-server*")) if (tmp_path / "llama-b13683").exists() else []
    return get


def test_a_virus_scanner_may_look_at_the_engine_first(engine):
    engine(held=0.7)
    assert engine.there() and engine.fetched == ["llama-b13683-bin-x.tar.gz"]


def test_one_that_never_lets_go_is_named_and_nothing_is_fetched_again(engine, monkeypatch):
    monkeypatch.setattr(localstt, "HELD_S", 0.3)
    with pytest.raises(localstt.DownloadError, match="Windows or a virus scanner doesn't let go of the new files"):
        engine(held=60)
    engine.stop = True
    with pytest.raises(localstt._Stopped):
        engine(held=60)
    engine.stop = False
    engine(held=0)
    assert engine.there() and len(engine.fetched) == 1


def test_elsewhere_a_refusal_is_one(engine, monkeypatch):
    monkeypatch.setattr(localstt, "WINDOWS", False)
    with pytest.raises(PermissionError):
        engine(held=60)
