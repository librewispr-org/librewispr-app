"""Nothing that somebody said, wrote or named can be read outside of their devices. Real devices put an unmistakable word into everything that syncs, everything between them and the real server
is written down on the way, and then all of it is searched: the traffic, the server's database with its journal, a backup, and its log. The same search has to find words that weren't sealed."""
import base64
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import threading
from pathlib import Path
from urllib.parse import quote

import pytest

from sotto import items
from sotto.habits import Habit
from sotto.items import GROUPS
from sotto.sealed import Words, entropy_of, kdf, phrase_of, public
from syncing import Device, RealServer, let_in, settle
from test_sync_server import Client

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the server runs on GNU/Linux")


class Wire:
    """Passes everything on to a port, and keeps a copy. With a certificate, it opens the TLS first, as a proxy in front of the server does."""

    def __init__(self, to: int, tls: ssl.SSLContext | None = None):
        self.to, self.tls, self.seen, self.door = to, tls, [], socket.create_server(("127.0.0.1", 0))
        self.port = self.door.getsockname()[1]
        threading.Thread(target=self._wait, daemon=True).start()

    def _wait(self) -> None:
        while True:
            try:
                come = self.door.accept()[0]
            except OSError:
                return
            threading.Thread(target=self._join, args=(come,), daemon=True).start()

    def _join(self, come: socket.socket) -> None:
        try:
            come = self.tls.wrap_socket(come, server_side=True) if self.tls else come
            go = socket.create_connection(("127.0.0.1", self.to))
        except OSError:
            return
        for a, b in ((come, go), (go, come)):
            self.seen.append(copy := bytearray())
            threading.Thread(target=self._pass, args=(a, b, copy), daemon=True).start()

    @staticmethod
    def _pass(a: socket.socket, b: socket.socket, copy: bytearray) -> None:
        try:
            while got := a.recv(65536):
                copy += got
                b.sendall(got)
        except OSError:
            pass
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def all(self) -> bytes:
        return b"\n".join(bytes(s) for s in self.seen)


def forms(what: str | bytes) -> dict[str, bytes]:
    """The ways in which it could turn up."""
    out: dict[str, bytes] = {}
    for case, w in ({"": what} if isinstance(what, bytes) else {"": what, " in small letters": what.lower(), " in capitals": what.upper()}).items():
        raw = {"as it is": w} if isinstance(w, bytes) else {"as it is": w.encode(), "UTF-16": w.encode("utf-16-le"), "UTF-16, the other way round": w.encode("utf-16-be"), "Latin-1": w.encode("latin-1"),
                                                             "escaped as in JSON": w.encode("ascii", "backslashreplace").replace(b"\\x", b"\\u00"), "as in an address": quote(w).encode()}
        for name, r in raw.items():
            out[name + case] = r
            out[f"{name}, hex{case}"], out[f"{name}, HEX{case}"] = r.hex().encode(), r.hex().upper().encode()
            for shift in range(3):  # base64, whichever way it falls. Only the letters that depend on nothing else
                b = base64.b64encode(bytes(shift) + r + bytes(3))[-(-shift * 8 // 6):(shift + len(r)) * 8 // 6]
                out[f"{name}, base64 {shift}{case}"], out[f"{name}, base64url {shift}{case}"] = b, b.replace(b"+", b"-").replace(b"/", b"_")
    return out


def opened(raw: bytes, times: int = 3) -> bytes:
    """Also with every piece of base64 in it taken apart, and what is in those."""
    out = [raw]
    for _ in range(times):
        raw = b"\n".join(base64.urlsafe_b64decode(m + b"=" * (-len(m) % 4)) for m in re.findall(rb"[A-Za-z0-9_-]{16,}", raw.replace(b"+", b"-").replace(b"/", b"_")) if len(m) % 4 != 1)
        out.append(raw)
    return b"\n".join(out)


def found(places: dict[str, bytes], secret: dict[str, str | bytes]) -> set[tuple[str, str, str]]:
    return {(what, where, form) for where, hay in places.items() for what, s in secret.items() for form, f in forms(s).items() if f in hay}


def word(n: str) -> str:
    return f"Qu\xf6rx{n}zebra"  # an umlaut, so that it looks different in each of the forms


def fill(d: Device) -> dict[str, str]:
    """Something in every kind of item that there is, and in every field that a person fills."""
    s, m = d.store, {n: word(n) for n in ("Word", "Sound", "Gonewordx", "Heard", "Typed", "Habit", "Habitual", "Unwantedx", "Unwanted", "Trigger", "Snippet", "Style", "Raw", "Dictation", "App", "Folder",
                                          "Title", "Written", "Partraw", "Part", "Slide", "Speaker")} | {"Near": "lighthouse"}  # only ordinary words are remembered as neighbours
    s.add_word(m["Word"], m["Sound"])
    s.learn_use(f"Tell {m['Near']} about {m['Word']} before {m['Near']} asks for {m['Word']}")
    s.add_word(m["Gonewordx"])
    s.delete_word(next(w["id"] for w in s.words() if w["word"] == m["Gonewordx"]))
    s.learn_fix(m["Heard"], m["Typed"])
    s._put_habits([Habit(m["Habit"], m["Habitual"], ("chat",), 3), Habit(m["Unwantedx"], m["Unwanted"], ("chat",), 3)])
    s.delete_habit(m["Unwantedx"], m["Unwanted"])
    s.add_snippet(m["Trigger"], f"With love, {m['Snippet']}")
    d.config.update({"style_notes": {"chat": f"Write like {m['Style']}"}, "styles": {**d.config["styles"], "chat": "casual"}})
    s.add(f"so {m['Raw']}", f"So, {m['Dictation']}.", m["App"], 3, 500, True, True, f"/home/{m['Folder']}/code")
    n = s.new_note("meeting")
    s.add_part(n, 0, 0, m["Partraw"], f"We begin with {m['Part']}, and then we go on for quite a while", who="s1")
    s.add_part(n, 1000, 9, "x", "Yes, and nobody says anything about it until the very end of the meeting", who="s2")
    s.set_slide(n, 0, 1.0, "", f"A slide about {m['Slide']}")
    s.name_speaker(n, "s2", m["Speaker"])
    s.set_note(n, title=m["Title"], written=f"# Notes\n- {m['Written']}", seconds=60)
    return m


def places(server: RealServer, wire: Wire, folder: Path) -> dict[str, bytes]:
    """Everything that somebody could get hold of, who has the server or the line to it."""
    files = {f.name: f.read_bytes() for f in server.folder.rglob("*") if f.is_file()}
    assert len(files["sync.db-wal"]) > 10_000, "the journal is looked at while there is something in it"
    copy = folder / "backup.db"
    server.run("backup", str(copy))
    return {k: opened(v) for k, v in {**files, "backup": copy.read_bytes(), "log": server.folder.with_suffix(".log").read_bytes(), "traffic": wire.all()}.items()}


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_nothing_readable_leaves_the_devices(tmp_path, monkeypatch, scheme):
    monkeypatch.setattr(items, "QUIET_S", 0)
    server = RealServer(tmp_path / "server", LIBREWISPR_LOG_REQUESTS="1", LIBREWISPR_TEST_UNLIMITED="1")
    if scheme == "https":
        if not (tool := shutil.which("openssl")):
            pytest.fail("openssl is missing") if os.environ.get("CI") else pytest.skip("no openssl here")
        key, cert = tmp_path / "key.pem", tmp_path / "cert.pem"
        subprocess.run([tool, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost", "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
        monkeypatch.setenv("SSL_CERT_FILE", str(cert))
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        wire = Wire(server.port, tls)
        outside = Wire(wire.port)
        url = f"https://localhost:{outside.port}"
    else:
        wire = outside = Wire(server.port)
        url = f"http://127.0.0.1:{wire.port}"
    names = {n: word(n) for n in ("Laptop", "Phone", "Tablet")}
    laptop, phone, tablet = (Device(tmp_path, n) for n in names.values())
    phrases = [laptop.sync.begin(names["Laptop"], url, server.invite())]
    for d in (phone, tablet):
        let_in(laptop, d, by_link=d is phone)
    for d in (laptop, phone, tablet):
        d.sync.switch("history", True)
        d.sync.switch("recordings", True)
    mine = fill(laptop)
    settle(laptop, phone, tablet)

    # It has all arrived, and nothing was forgotten here: when a new kind of item is made, this test has to know it.
    kinds = {r[0] for r in phone.sync.items.db.execute("SELECT DISTINCT kind FROM sync_items WHERE there>0")}
    assert kinds == {k for g in GROUPS.values() for k in g}
    here = {"phone": b"".join(f.read_bytes() for f in phone.folder.rglob("*") if f.is_file())}
    arrived = {what for what, _, _ in found(here, mine)}
    assert arrived == mine.keys(), f"not on the phone: {mine.keys() - arrived}"

    # A device is stolen. The laptop starts over, the phone joins it again and has something else in one place, there are new words, and something is changed after that.
    keys = [d.sync.key for d in (laptop,)] + [d.sync.seed for d in (laptop, phone, tablet)]
    phrases.append(laptop.start_over())
    phone.store.add_snippet(mine["Trigger"], mine.setdefault("Differs", word("Differs")))
    let_in(laptop, phone)
    phone.round()
    phone.sync.items.choose(phone.sync.items.differ()[0]["n"], True)
    phrases.append(phrase_of(os.urandom(16)))
    laptop.sync.new_words(phrases[-1])
    mine["Later"] = word("Later")
    phone.store.add_snippet("later", mine["Later"])
    settle(phone, laptop)
    assert laptop.snippets() == {"later": mine["Later"], mine["Trigger"]: mine["Differs"]}

    secret: dict[str, str | bytes] = {**mine, **names} | {f"key {n}": k for n, k in enumerate([*keys, laptop.sync.key, laptop.sync.seed, phone.sync.seed])} | {"key for items": kdf(laptop.sync.key, 1, b"sottosyn")}
    for n, p in enumerate(phrases):
        secret |= {f"words {n}": p, f"words {n} in bytes": entropy_of(p), f"their key {n}": Words(p).seed, f"their other key {n}": Words(p)._key}
        secret |= {f"words {i} of {n}": " ".join(p.split()[i:i + 3]) for i in range(10)}
    where = places(server, wire, tmp_path)
    assert len(where["traffic"]) > 50_000 and b"/v3/items" in where["traffic"] and public(laptop.sync.seed) in where["traffic"] and b"POST" in where["log"], "it was all looked at"
    assert not (there := found(where, secret)), there
    readable = where["traffic"] + where["log"]
    assert not any(w in readable for w in (*(f'"kind":"{k}"'.encode() for k in kinds), b'"data"', b"snippet", b"dictation", b"speaker", b"meeting", b"casual")), "nor what kind of thing it is"
    if scheme == "https":  # on the line itself, not even what is asked for
        line = outside.all()
        assert len(line) > 50_000 and not found({"line": opened(line)}, secret) and not any(w in line for w in (b"/v3/", b"Bearer", b"HTTP/1.1", public(laptop.sync.seed), laptop.sync.account))

    # Would it have been found? Another account, with the same server and the same line, that doesn't seal.
    careless = Client(type("Through", (), {"url": f"http://127.0.0.1:{(plain := Wire(server.port)).port}", "invite": server.invite})()).join()
    planted = {n: s for n, s in secret.items() if not n.startswith("words")}
    careless.put(*((secrets.token_bytes(16), 0, b"\3" + (s if isinstance(s, bytes) else s.encode()).ljust(552, b"\0")) for s in planted.values()))
    then = places(server, plain, tmp_path)
    for place in ("sync.db-wal", "backup", "traffic"):
        assert {what for what, _, _ in found({place: then[place]}, planted)} == planted.keys(), f"the search is blind in {place}"
    server.stop()


def test_the_search_finds_every_form():
    for what in ("Qu\xf6rxzebra", bytes(range(100, 132))):
        for form, f in forms(what).items():
            assert len(f) >= 8 and found({"here": b"abc" + f + b"xyz"}, {"it": what}), form
    raw = "say Qu\xf6rxzebra now".encode()
    for shift in range(3):
        for coded in (base64.b64encode(b"-" * shift + raw), base64.urlsafe_b64encode(b"-" * shift + raw), (b"-" * shift + raw).hex().encode()):
            assert found({"here": coded}, {"it": "Qu\xf6rxzebra"})
    nested = base64.urlsafe_b64encode(b'{"body": "' + base64.urlsafe_b64encode(b'{"name": "' + raw + b'"}').rstrip(b"=") + b'"}')
    assert found({"here": opened(nested)}, {"it": "Qu\xf6rxzebra"})
    assert not found({"here": opened(secrets.token_bytes(200_000))}, {"it": "Qu\xf6rxzebra"})
