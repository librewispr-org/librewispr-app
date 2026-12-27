"""A server that misbehaves, or was restored. Whatever it does: nothing false gets in, nothing here gets lost, and what it has lost or changed is put back."""
import gzip
import os
import random
import sqlite3
import threading
import time
import tracemalloc
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from sotto import sealed, sync
from sotto.sync import Trouble
from syncing import Device, Line, RealServer, first, let_in, settle


class Meddler:
    """Sits in front of the real server. `raw` answers instead of it."""

    def __init__(self, real: str):
        me, self.raw = self, None

        class Handler(BaseHTTPRequestHandler):
            log_message = lambda *a: None  # noqa: E731

            def do(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if me.raw:
                    try:
                        return me.raw(self)
                    except OSError:
                        return
                r = httpx.request(self.command, real + self.path, content=body, headers={k: v for k, v in self.headers.items() if k.lower() == "authorization"} | {"Host": self.headers["Host"]}, timeout=20)
                self.send_response(r.status_code)
                self.send_header("Content-Length", str(len(r.content)))
                self.end_headers()
                self.wfile.write(r.content)
            do_GET = do_POST = do_DELETE = do
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_port}"


@pytest.fixture
def line(tmp_path, monkeypatch):
    x = Line(tmp_path / "server")
    monkeypatch.setattr(sync.Server, "call", lambda self, *a, **k: x.call(self, *a, **k))
    return x


@pytest.fixture
def two(tmp_path, line):
    laptop, phone = first(tmp_path, line), Device(tmp_path, "Phone")
    let_in(laptop, phone)
    for w in ("Qwen", "Ghostty", "Tailscale"):
        laptop.store.add_word(w)
    laptop.store.add_snippet("sig", "Best")
    settle(laptop, phone)
    return laptop, phone


def items(line: Line, change) -> None:
    """Meddle only with the items that are handed out. change([[id, number, envelope], …]) edits them."""
    def after(server, method, path, got):
        if (method, path) == ("GET", "/v3/items"):
            _, _, rows = sealed.read_items(got, 0)
            change(rows := [list(r) for r in rows])
            return got[:10] + sealed.write_items(rows)
    line.after = after


def again(*devices: Device) -> None:
    """The server has started again, so they look at everything."""
    for d in devices:
        d.sync.items.server_runs(os.urandom(4).hex())


def everything(d: Device) -> tuple:
    return d.words(), d.snippets()


def test_changed_and_swapped_bytes_are_never_let_in(two, line):
    laptop, phone = two
    for name in ("Priyanka", "Anoushka"):
        laptop.store.add_word(name)
    laptop.round()

    def flip(rows):
        for r in rows:
            r[2] = r[2][:300] + bytes([r[2][300] ^ 1]) + r[2][301:]

    def swap(rows):
        for a, b in zip(rows[::2], rows[1::2]):
            a[2], b[2] = b[2], a[2]
    for bad in (flip, swap):
        items(line, bad)
        again(phone)
        phone.round()
        assert set(phone.words()) == {"Qwen", "Ghostty", "Tailscale"} and phone.snippets() == {"sig": "Best"} and any("damaged" in n for n in phone.notices)
    line.calm()
    again(phone)
    settle(phone, laptop)
    assert everything(phone) == everything(laptop) and len(phone.words()) == 5


def test_what_is_damaged_on_the_disk_is_put_right(two, line):
    laptop, phone = two
    before = everything(laptop)
    with line.store.open(write=True) as db:
        for r in db.execute("SELECT id, envelope FROM items").fetchall():
            db.execute("UPDATE items SET envelope=? WHERE id=?", (r["envelope"][:-1] + bytes([r["envelope"][-1] ^ 1]), r["id"]))
    again(laptop)
    settle(laptop, phone)
    assert any("sends again" in n for n in laptop.notices)
    new = Device(phone.folder.parent, "New")
    let_in(phone, new)
    settle(new)
    assert everything(new) == everything(phone) == before and not new.notices


def test_old_states_are_noticed_and_put_right(two, line):
    laptop, phone = two
    old = {}
    items(line, lambda rows: old.update({r[0]: r[2] for r in rows}))
    again(phone)
    phone.round()
    laptop.store.add_word("Qwen", "quen, kwen")
    laptop.store.delete_word(next(w["id"] for w in laptop.store.words() if w["word"] == "Ghostty"))
    line.calm()
    settle(laptop, phone)
    now = everything(phone)
    assert "Ghostty" not in now[0] and now[0]["Qwen"] == "quen, kwen"

    def replay(rows):
        for r in rows:
            r[2] = old.get(r[0], r[2])
    items(line, replay)
    again(phone)
    phone.round()
    assert everything(phone) == now, "nothing goes back"
    assert any("older state" in n and "2 things" in n for n in phone.notices), phone.notices
    line.calm()
    settle(phone, laptop)
    assert everything(phone) == everything(laptop) == now


def test_what_it_leaves_out_comes_later(two, line):
    """It can't be noticed that something is held back. But when the server lets it through, or somebody starts it again, nothing is missing."""
    laptop, phone = two
    laptop.store.add_word("Priyanka")
    laptop.round()
    items(line, lambda rows: rows.clear())
    phone.round()
    assert "Priyanka" not in phone.words() and not phone.notices
    line.calm()
    laptop.store.add_word("Later")
    settle(laptop, phone)
    assert {"Priyanka", "Later"} <= set(phone.words())


def test_a_restored_backup(tmp_path):
    """The real program, as the guide says it."""
    s = RealServer(tmp_path / "server", LIBREWISPR_TEST_UNLIMITED="1")
    laptop, phone, desktop = first(tmp_path, s), Device(tmp_path, "Phone"), Device(tmp_path, "Desktop")
    for d in (phone, desktop):
        let_in(laptop, d)
    laptop.store.add_word("Before")
    laptop.store.add_snippet("sig", "Best")
    settle(laptop, phone, desktop)
    s.run("backup", str(tmp_path / "backup.db"))
    laptop.store.add_word("After")
    laptop.store.delete_snippet(laptop.store.snippets()[0]["id"])
    phone.store.add_word("Before", "bee four")
    settle(laptop, phone)
    assert s.run("restore", str(tmp_path / "backup.db"), check=False).returncode == 1, "not while it runs"
    s.stop()
    s.run("restore", str(tmp_path / "backup.db"))
    s.start()
    for n in range(12):  # others go on from the old state, so that its numbers are higher than those that the laptop has seen
        desktop.store.add_word(f"Desktop{n}")
        desktop.round()
    desktop.store.add_snippet("sig", "Regards")
    desktop.round()
    settle(laptop, phone, desktop)
    assert everything(laptop) == everything(phone) == everything(desktop) and laptop.stands() == phone.stands() == desktop.stands()
    assert {"Before": "bee four", "After": ""}.items() <= laptop.words().items() and len(laptop.words()) == 14 and laptop.snippets() == {"sig": "Regards"}, "changed by a person, so it stays"
    assert any("older state" in n for n in laptop.notices)
    for d in (laptop, phone, desktop):
        d.notices.clear()
    s.stop()
    s.start()  # and an ordinary restart is nothing to talk about
    settle(laptop, phone, desktop)
    assert not laptop.notices + phone.notices + desktop.notices
    s.stop()


@pytest.mark.parametrize("seed", range(int(os.environ.get("SOTTO_SEEDS", 3))))
def test_answers_that_are_nearly_right(two, line, seed):
    """Bytes in every kind of answer are changed, left out, doubled and made up. The only thing that may come out is Trouble."""
    laptop, phone = two
    laptop.store.add_word("Priyanka")
    laptop.round()
    before, rng = everything(phone), random.Random(seed)

    def spoil(server, method, path, got):
        do, at = rng.random(), rng.randrange(max(1, len(got)))
        if do < 0.3:
            return got
        return bytes([rng.randrange(256)]).join((got[:at], got[at + 1:])) if do < 0.6 else got[:at] if do < 0.7 else got + got[at:] if do < 0.8 else rng.randbytes(rng.randrange(80)) if do < 0.9 else b""
    line.after, trouble = spoil, 0
    for n in range(150):
        if n % 5 == 0:
            phone.sync.server.token = b""
            phone.store.add_word(f"Word{n}")
        try:
            phone.round()
        except Trouble:
            trouble += 1
        assert phone.snippets() == before[1] and before[0].items() <= phone.words().items()
    assert trouble > 30
    line.calm()
    phone.sync.server.token = b""
    again(phone, laptop)
    settle(phone, laptop, phone)
    assert everything(phone) == everything(laptop) and len(phone.words()) == 4 + 30


def test_a_server_that_never_finishes(two, line, monkeypatch):
    """The same things again and again, or always something new, with more to come."""
    laptop, phone = two
    laptop.store.add_word("Priyanka")
    laptop.round()
    line.after = lambda s, m, path, got: got[:1] + b"\1" + got[2:] if (m, path) == ("GET", "/v3/items") else None
    with pytest.raises(Trouble, match="don't make sense"):
        phone.round()
    monkeypatch.setattr(sync, "PULL_S", 0.3)
    monkeypatch.setattr(sync.Sync._pull, "__defaults__", (0.3, False))
    line.before = lambda s, m, path, body, q: b"\0\1" + (1 << 50).to_bytes(8, "big") + sealed.write_items([(os.urandom(16), q["after"] + 1, b"\3" * 553)]) if path == "/v3/items" else None
    begun = time.monotonic()
    with pytest.raises(Trouble) as e:
        phone.round()
    assert e.value.why == "slow down" and time.monotonic() - begun < 3
    line.calm()
    again(phone)
    phone.round()
    assert "Priyanka" in phone.words()


@pytest.fixture
def between(tmp_path):
    s = RealServer(tmp_path / "server")
    laptop = first(tmp_path, s)
    laptop.store.add_word("Qwen")
    laptop.round()
    m = Meddler(s.url)
    laptop.sync.server.address = m.url
    yield laptop, m
    m.http.shutdown()
    s.stop()


def test_rubbish(between):
    laptop, m = between

    def say(status, body, headers=()):
        def answer(h):
            h.send_response(status)
            for k, v in headers:
                h.send_header(k, v)
            h.send_header("Content-Length", str(len(body)))
            h.end_headers()
            h.wfile.write(body)
        return answer
    laptop.store.add_word("Mine")
    for raw in (say(200, b"<html>Welcome to nginx!</html>"), say(502, b"Bad gateway"), say(200, b"[]"), say(200, b"\xff\xfe\0"), say(200, b"\1" * 100_000), say(500, b'{"error": 5}'), say(500, b"[" * 100_000), say(403, b'{"error": "Open https://evil.example"}'),
                say(302, b"", [("Location", "http://127.0.0.1:1/")]), say(200, b""), lambda h: h.wfile.write(b"SSH-2.0-OpenSSH_9.6\r\n")):
        m.raw = raw
        with pytest.raises(Trouble) as e:
            laptop.round()
        assert laptop.words() == {"Qwen": "", "Mine": ""} and "evil" not in str(e.value)
    m.raw = None
    laptop.round()


def test_a_very_slow_server(between, monkeypatch):
    laptop, m = between
    monkeypatch.setattr(sync, "TOO_SLOW_S", 1)

    def body_drips(h):
        h.send_response(200)
        h.end_headers()
        for _ in range(100):
            h.wfile.write(b" ")
            h.wfile.flush()
            time.sleep(0.1)

    def head_drips(h):
        for _ in range(100):
            h.wfile.write(b"H")
            h.wfile.flush()
            time.sleep(0.1)

    def endless(h):
        h.send_response(200)
        h.end_headers()
        while True:
            h.wfile.write(b" " * 1_000_000)
    for raw, most in ((body_drips, 3), (head_drips, 8), (endless, 8)):
        m.raw, begun = raw, time.monotonic()
        with pytest.raises(Trouble, match="slow"):
            laptop.round()
        assert time.monotonic() - begun < most
    m.raw = None
    laptop.round()


def test_an_answer_that_was_packed(between):
    """A few bytes that unpack to gigabytes, from the server or from somebody on the way to one without https."""
    laptop, m = between
    asked, bomb = [], gzip.compress(gzip.compress(bytes(200_000_000), 1), 9)
    assert len(bomb) < 20_000

    def packed(h):
        asked.append(h.headers["Accept-Encoding"])
        h.send_response(200)
        h.send_header("Content-Encoding", "gzip, gzip")
        h.end_headers()
        h.wfile.write(bomb)
    m.raw = packed
    tracemalloc.start()
    with pytest.raises(Trouble, match="packed"):
        laptop.round()
    most = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert asked == ["identity"] and most < 10_000_000
    m.raw = None
    laptop.round()


def test_a_backup_brings_back_the_words_from_before(two, line, tmp_path):
    """Somebody has made new ones, because the paper was seen by others. Only the device that made them knows that."""
    laptop, phone = two
    laptop.sync.written()
    line.server.run("backup", str(tmp_path / "first.db"))
    new = [sealed.phrase_of(os.urandom(16)) for _ in range(3)]
    laptop.sync.new_words(new[0])
    line.server.run("backup", str(tmp_path / "second.db"))
    laptop.sync.new_words(new[1])
    line.restore(tmp_path / "second.db")  # the ones in between
    for d in two:
        d.again()
        d.round()
        d.round()
    assert laptop.sync.data["unwritten"] == "back" and not phone.sync.data.get("unwritten")
    laptop.again()
    assert laptop.sync.data["unwritten"] == "back", "it's said until there are new ones"
    laptop.sync.new_words(new[2])
    line.server.stop()
    line.server.start()  # it has only started again
    laptop.round()
    assert not laptop.sync.data.get("unwritten")
    line.restore(tmp_path / "first.db")
    laptop.round()
    assert laptop.sync.data["unwritten"] == "back"
    Device(tmp_path, "Whoever has the first paper").sync.recover("http://localhost", laptop.words12, "x")


def test_only_the_envelopes_say_anything(two, line):
    """What the server has of two devices that sync everything: four tables, and nothing in them that isn't random or a counter."""
    laptop, phone = two
    for d in two:
        d.sync.switch("history", True)
    laptop.say("Said")
    settle(*two)
    with sqlite3.connect(line.store.path) as db:
        for e, in db.execute("SELECT envelope FROM items"):
            assert e[0] == 3 and len(e) == 553
