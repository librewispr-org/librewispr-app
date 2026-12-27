"""The server by itself: who may do what, and how much. What it can't check is what is inside an envelope, and that is on purpose."""
import json
import os
import secrets
import socket
import sqlite3
import sys

import httpx
import pytest

from sotto import sealed
from sotto.sealed import NO_ROOM, Words, b64, phrase_of, public
from syncing import RealServer

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="it runs in a Linux container, and .github/workflows/server.yml tries it there")


def fake(size: int = 553, fill: bytes = b"x") -> bytes:
    """What looks like an envelope to a server."""
    return b"\x03" + fill * (size - 1)


class Client:
    """The bare protocol, with everything that an honest app would never do."""

    def __init__(self, server: RealServer, account: bytes = b""):
        self.server, self.seed, self.account, self.key, self.token = server, secrets.token_bytes(32), account or secrets.token_bytes(16), secrets.token_bytes(32), b""
        self.words = Words(phrase_of(secrets.token_bytes(16)))

    def ask(self, method: str, path: str, body: bytes = b"", status: int = 200, headers: dict | None = None, **query) -> bytes | str:
        """The answer, or the word for why not."""
        r = httpx.request(method, self.server.url + path, content=body, params=query, headers={**({"Authorization": f"Bearer {b64(self.token)}"} if self.token else {}), **(headers or {})}, timeout=60)
        assert r.status_code == status, (path, r.status_code, r.text[:200])
        return r.content if status == 200 else r.json()["error"]

    def sign_up(self) -> bytes:
        return self.account + public(self.seed) + self.words.public + self.words.box(self.account, self.key)

    def join(self) -> "Client":
        self.ask("POST", "/v3/accounts", self.sign_up() + self.server.invite().replace("-", "").encode())
        self.log_in()
        return self

    def log_in(self, status: int = 200, host: str = "127.0.0.1", seed: bytes = b"", sig: bytes = b"", key: bytes = b"") -> bytes | str:
        seed, challenge = seed or self.seed, self.ask("POST", "/v3/challenge")
        got = self.ask("POST", "/v3/login", (key or public(seed)) + challenge + (sig or sealed.login_proof(seed, challenge, host)), status)
        if status == 200:
            self.token, self.run, there = sealed.split(got, 32, 8, 16)
            assert there == self.account
        return got

    def let_in(self) -> "Client":
        """Another device of the same account."""
        d = Client(self.server, self.account)
        self.ask("POST", "/v3/devices", public(d.seed))
        d.log_in()
        return d

    def put(self, *rows, status: int = 200) -> list[int] | str:
        """(id, over, envelope)"""
        got = self.ask("POST", "/v3/items", sealed.write_items(rows), status)
        return sealed.read_taken(got, len(rows)) if status == 200 else got

    def items(self, after: int = 0) -> list:
        return sealed.read_items(self.ask("GET", "/v3/items", after=after), after)[2]


def new() -> bytes:
    return secrets.token_bytes(16)


@pytest.fixture
def server(tmp_path):
    s = RealServer(tmp_path / "server", SOTTO_ACCOUNT_MB="3")
    yield s
    s.stop()


def test_what_it_says_about_itself(server):
    r = httpx.get(server.url)
    assert "AGPL-3.0-or-later" in r.text and "github.com/librewispr-org/librewispr-app" in r.text and "waitress" not in str(r.headers).lower()
    assert httpx.get(server.url + "/health").json() == {"ok": True} and server.run("health").returncode == 0
    assert httpx.get(server.url + "/v3/nothing").status_code == 404 and httpx.get(server.url + "/../etc/passwd").status_code == 404
    assert httpx.post(server.url + "/v1/challenge", json={}).json() == {"error": "no such thing"}, "what version 0.9 reads"


def test_nobody_gets_in_without_an_invitation(server):
    c = Client(server)
    for code, status in ((b"", 403), (b"00000000000000000000", 403), (b"x", 400), (b"00000-00000-00000-00000", 400)):
        assert c.ask("POST", "/v3/accounts", c.sign_up() + code, status) in ("invitation", "not understood")
    server.run("invite", "--days", "-1")  # already too old
    for method, path in (("GET", "/v3/items"), ("POST", "/v3/items"), ("GET", "/v3/words"), ("POST", "/v3/words"), ("POST", "/v3/devices"), ("POST", "/v3/rooms"), ("DELETE", "/v3/account")):
        assert c.ask(method, path, status=401) == "log in"
    assert c.log_in(403) == "unknown"


def test_logging_in_needs_the_private_key_and_only_works_here(server):
    c, other = Client(server).join(), Client(server)
    assert c.log_in(403, host="another.example.com") == "signature", "a signature for another server is worth nothing here"
    assert c.log_in(403, sig=bytes(64)) == "signature" and c.log_in(403, seed=other.seed, key=public(c.seed)) == "signature"
    challenge = c.ask("POST", "/v3/challenge")
    body = public(c.seed) + challenge + sealed.login_proof(c.seed, challenge, "127.0.0.1")
    c.ask("POST", "/v3/login", body)
    assert c.ask("POST", "/v3/login", body, 403) == "signature", "each challenge works once"
    assert c.ask("POST", "/v3/login", body[:32] + bytes(32) + body[64:], 403) == "signature", "nor one that isn't from here"
    run = c.run
    c.log_in()
    assert c.run == run
    server.stop()
    server.start()
    assert c.ask("GET", "/v3/items", status=401, after=0) == "log in"
    c.log_in()
    assert c.run != run, "it has started again, and the devices can see that"


def test_accounts_are_apart(server):
    a, b, id_ = Client(server).join(), Client(server).join(), new()
    a.put((id_, 0, fake(fill=b"a")))
    b.put((id_, 0, fake(fill=b"b")))  # the same id in another account is another item
    assert [e[1:2] for _, _, e in a.items()] == [b"a"] and a.words.open(a.ask("GET", "/v3/words")) == [a.account, a.key]
    assert b.ask("POST", "/v3/devices", public(a.seed), 409) == "taken" and b.ask("POST", "/v3/words", a.words.public + bytes(88), 409) == "taken", "a key belongs to one account"
    c = Client(server)
    c.seed = a.seed  # whoever knows the public key of somebody else could make their logins go astray
    assert c.ask("POST", "/v3/accounts", c.sign_up() + server.invite().replace("-", "").encode(), 409) == "taken"
    c = Client(server, a.account)
    assert c.ask("POST", "/v3/accounts", c.sign_up() + (code := server.invite().replace("-", "").encode()), 409) == "taken"
    c.account = new()
    c.ask("POST", "/v3/accounts", c.sign_up() + code)  # and the invitation still works
    b.ask("DELETE", "/v3/account")
    assert b.items() == [] and len(a.items()) == 1


def test_changes_come_in_order(server):
    c, id_ = Client(server).join(), new()
    assert c.put((id_, 0, fake())) == [1]
    assert c.put((id_, 0, fake()), (new(), 0, fake()), (id_, 2, fake()), (id_, 1, fake(600))) == [0, 2, 0, 3]
    assert [(i, n, len(e)) for i, n, e in c.items(2)] == [(id_, 3, 600)] and c.items(3) == [] == c.items(99)
    for _ in range(2):
        c.put(*((new(), 0, fake()) for _ in range(400)))
    raw = c.ask("GET", "/v3/items", after=0)
    _, more, rows = sealed.read_items(raw, 0)
    assert len(rows) == 500 and more
    rest = c.items(rows[-1][1])
    assert len(rest) == 302 and not sealed.read_items(c.ask("GET", "/v3/items", after=rows[-1][1]), rows[-1][1])[1]
    for wrong in ("x", "-1", "", 1 << 52, "1 OR 1"):
        assert c.ask("GET", "/v3/items", status=400, after=wrong) == "not understood"


def test_long_answers_come_in_pieces(server):
    c = Client(server).join()
    for _ in range(2):
        c.put((new(), 0, fake(1_400_000)))
    c.server.settings["SOTTO_ACCOUNT_MB"] = "20"
    server.stop()
    server.start()
    c.log_in()
    for _ in range(6):
        c.put((new(), 0, fake(2_100_000)))
    seen, more = [], True
    while more:
        raw = c.ask("GET", "/v3/items", after=seen[-1] if seen else 0)
        assert len(raw) < 6_300_000
        _, more, rows = sealed.read_items(raw, seen[-1] if seen else 0)
        seen += [n for _, n, _ in rows]
    assert seen == [1, 2, 3, 4, 5, 6, 7, 8]


def test_nobody_takes_more_than_their_share(server):
    c, big, small = Client(server).join(), new(), new()
    assert c.put((big, 0, fake(2_100_001)), status=400) == "not understood"
    assert c.put((big, 0, fake(2_000_000)), (new(), 0, fake(1_500_000)), (small, 0, fake())) == [1, NO_ROOM, 2], "what fits is taken"
    assert c.put((big, 1, fake())) == [3], "getting smaller always works"
    assert c.put((new(), 0, fake(1_500_000))) == [4]
    assert c.ask("POST", "/v3/items", b"x" * 9_000_001, 413) == "too big"
    assert c.put(*((new(), 0, fake()) for _ in range(501)), status=400) == "not understood"
    codes = [httpx.post(server.url + "/v3/accounts", content=c.sign_up() + b"0" * 20).status_code for _ in range(15)]
    assert 429 in codes


def test_starting_over_needs_no_invitation(server):
    c, d = Client(server).join(), None
    d, id_ = c.let_in(), new()
    c.put((id_, 0, fake()))
    n = Client(server)
    n.token = c.token
    n.ask("POST", "/v3/accounts", n.sign_up())
    n.ask("POST", "/v3/accounts", n.sign_up())  # the answer got lost, and it asks once more
    n.log_in()
    ended, _, rows = sealed.read_items(d.ask("GET", "/v3/items", after=0), 0)
    assert ended and len(rows) == 1, "the others are told, and can still read"
    assert d.put((id_, 1, fake()), status=409) == d.ask("POST", "/v3/words", bytes(32 + 88), 409) == "ended", "and nobody can write there any more"
    assert not sealed.read_items(n.ask("GET", "/v3/items", after=0), 0)[0] and n.put((id_, 0, fake())) == [1]
    e = Client(server)
    e.token = d.token  # another device had the same idea, and nobody can stop it from leaving
    e.ask("POST", "/v3/accounts", e.sign_up())
    e.log_in()
    d.ask("DELETE", "/v3/account")
    assert sealed.read_items(c.ask("GET", "/v3/items", after=0), 0)[::2] == (True, []), "still told, for a while"
    # Not for ever, or whoever was in there once would have the server for themselves.
    for _ in range(2):
        more = Client(server)
        more.token = c.token
        more.ask("POST", "/v3/accounts", more.sign_up())
    more = Client(server)
    more.token = n.token
    assert more.ask("POST", "/v3/accounts", more.sign_up(), 403) == "invitation"
    more.ask("POST", "/v3/accounts", more.sign_up() + server.invite().replace("-", "").encode())
    assert server.run("accounts").stdout.count(b"ended") == 2 and b"6 accounts" in server.run("accounts").stdout


def test_what_was_left_behind_goes_after_30_days(server):
    c = Client(server).join()
    n = Client(server)
    n.token = c.token
    n.ask("POST", "/v3/accounts", n.sign_up())
    db = sqlite3.connect(server.folder / "sync.db", timeout=10)
    db.execute("UPDATE accounts SET ended=ended-29*86400 WHERE ended>0")
    db.commit()
    c.log_in()
    db.execute("UPDATE accounts SET ended=ended-2*86400 WHERE ended>0")
    db.commit()
    n.log_in()  # somebody comes by
    assert c.log_in(403) == "unknown" and c.ask("GET", "/v3/items", status=403, after=0) == "unknown" and n.items() == []
    db.close()


def test_the_words(server):
    c = Client(server).join()
    box = c.ask("GET", "/v3/words")
    old, c.words = c.words, Words(phrase_of(secrets.token_bytes(16)))
    c.log_in(seed=old.seed)
    c.put((new(), 0, fake()))
    c.log_in()
    for _ in range(2):  # the answer got lost, and it asks once more
        c.ask("POST", "/v3/words", c.words.public + c.words.box(c.account, c.key))
    assert c.ask("GET", "/v3/words") != box and c.words.open(c.ask("GET", "/v3/words")) == [c.account, c.key]
    assert c.log_in(403, seed=old.seed) == "unknown" and c.log_in(seed=c.words.seed)


def test_not_too_many_devices(server):
    server.settings["LIBREWISPR_TEST_UNLIMITED"] = "1"
    server.stop()
    server.start()
    c = Client(server).join()
    for _ in range(98):
        c.ask("POST", "/v3/devices", secrets.token_bytes(32))
    assert c.ask("POST", "/v3/devices", secrets.token_bytes(32), 409) == "too many"
    n = Client(server)
    n.token = c.token
    n.ask("POST", "/v3/accounts", n.sign_up())


def test_rooms(server):
    c, stranger, room = Client(server).join(), Client(server), b"K7QM2XPD"
    assert stranger.ask("POST", "/v3/rooms", room, 401) == "log in"
    c.ask("POST", "/v3/rooms", room)
    assert c.ask("POST", "/v3/rooms", room, 409) == "taken"
    assert stranger.ask("GET", "/v3/room", status=404, code="00000000") == stranger.ask("POST", "/v3/room", b"00000000\x01", 404) == "room"
    stranger.ask("POST", "/v3/room", room + b"\x01a")
    stranger.ask("POST", "/v3/room", room + b"\x01a")
    assert stranger.ask("POST", "/v3/room", room + b"\x01b", 409) == "taken" and stranger.ask("POST", "/v3/room", room + b"\x01", 409) == "taken"
    c.ask("POST", "/v3/room", room + b"\x06")
    assert sealed.read_notes(c.ask("GET", "/v3/room", code=room.decode())) == {1: b"a", 6: b""}


def test_nonsense_never_breaks_it(server):
    c = Client(server).join()
    for path in ("/v3/accounts", "/v3/challenge", "/v3/login", "/v3/words", "/v3/devices", "/v3/items", "/v3/rooms", "/v3/room"):
        for body in (b"x", b"[]", b"null", b"\xff" * 188, os.urandom(128), os.urandom(32), json.dumps({"items": 5}).encode(), b"[" * 150):
            if (path, len(body)) in {("/v3/devices", 32), ("/v3/login", 128)}:
                continue
            r = httpx.post(server.url + path, content=body, headers={"Authorization": f"Bearer {b64(c.token)}"})
            assert r.status_code in (400, 413, 429), (path, body[:30], r.status_code, r.text)
    for token in ("", "x", "Bearer", "Bearer é".encode(), "Bearer " + "A" * 10_000, "Basic " + b64(c.token)):
        assert httpx.get(server.url + "/v3/items?after=0", headers={"Authorization": token}).status_code == 401
    s = socket.create_connection(("127.0.0.1", server.port))
    s.sendall(b"POST /v3/items HTTP/1.1\r\nHost: x\r\nContent-Length: 100\r\n\r\nhalf")  # and then silence
    assert httpx.get(server.url + "/health", timeout=5).status_code == 200
    s.close()
    assert b"trouble" not in server.folder.with_suffix(".log").read_bytes()


def test_deleting_an_account_really_deletes(server):
    c = Client(server).join()
    marks = [secrets.token_bytes(552) for _ in range(50)]
    c.put(*((new(), 0, b"\x03" + m) for m in marks))
    held = lambda: b"".join(f.read_bytes() for f in server.folder.iterdir())  # noqa: E731
    assert marks[25][:100] in held() and c.words.public in held()
    c.ask("DELETE", "/v3/account")
    assert not any(m[:100] in held() for m in marks) and c.words.public not in held(), "also not as a remainder in the file"
    d = Client(server).join()
    d.put((new(), 0, b"\x03" + marks[0]))
    number = d.account.hex()
    assert number.encode() in server.run("accounts").stdout and server.run("remove", number).returncode == 0
    assert marks[0][:100] not in held() and d.account not in held() and server.run("remove", number, check=False).returncode == 1


def test_backup_while_it_runs_and_restore(server, tmp_path):
    c = Client(server).join()
    c.put((new(), 0, fake()))
    raw = server.run("backup", "-").stdout
    assert raw[:15] == b"SQLite format 3"
    assert server.run("restore", "-", input=raw, check=False).returncode == 1, "not while it runs"
    other = RealServer(tmp_path / "elsewhere")
    other.stop()
    assert b"isn't a backup" in other.run("restore", "-", input=b"rubbish", check=False).stderr
    assert b"Nothing was changed" in other.run("restore", "-", input=raw[:len(raw) // 2], check=False).stderr, "half a backup"
    assert b"complete: 1 account, 1 items" in other.run("check", "-", input=raw).stderr and other.run("accounts").stdout.strip() == b"0 accounts", "looking changes nothing"
    assert other.run("restore", "-", input=raw).returncode == 0
    other.start()
    c.server = other
    c.log_in()
    assert len(c.items()) == 1
    other.stop()


def test_no_addresses_and_no_names_are_kept(server):
    c = Client(server).join()
    c.items()
    schema = [r[0] for r in sqlite3.connect(server.folder / "sync.db").execute("SELECT sql FROM sqlite_master WHERE type='table'")]
    assert len(schema) == 4 and not any(w in s.lower() for s in schema for w in ("address", "ip ", "name", "time", "agent"))
    log = server.folder.with_suffix(".log").read_text()
    assert "127.0.0.1" not in log and "GET" not in log
