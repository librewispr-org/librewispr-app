"""Somebody who wants to bring the sync server down, or to keep others out: a stranger, a member, and whoever has a stolen laptop. An independent reviewer did most of this to it."""
import itertools
import re
import secrets
import select
import socket
import string
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

from sotto import sealed
from sotto.sealed import b64
from syncing import RealServer
from test_sync_server import Client

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="it needs many addresses on one computer")
MEMORY = {"GOMEMLIMIT": "400MiB"}  # as in the container and as a service, where it may have 512 MB


@pytest.fixture
def serve(tmp_path):
    all_ = []

    def start(**env) -> RealServer:
        all_.append(RealServer(tmp_path / f"server{len(all_)}", **{**MEMORY, **env}))
        return all_[-1]
    yield start
    for s in all_:
        s.stop()


def peak(s: RealServer) -> int:
    """The most memory that it has ever had, in MB."""
    return int(re.search(r"VmHWM:\s+(\d+)", Path(f"/proc/{s.proc.pid}/status").read_text())[1]) // 1024


def line(s: RealServer, raw: bytes, address: str = "127.0.0.1") -> socket.socket:
    x = socket.create_connection(("127.0.0.1", s.port), source_address=(address, 0), timeout=10)
    x.sendall(raw)
    return x


def ask(path: str, more: str = "", method: str = "POST") -> bytes:
    return f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1\r\n{more}\r\n".encode()


def closed(lines: dict, seconds: float) -> dict:
    """When each of them was closed by the server."""
    begun, out = time.monotonic(), {}
    while len(out) < len(lines) and time.monotonic() - begun < seconds:
        for name in lines.keys() - out.keys():
            if select.select([lines[name]], [], [], 0)[0]:
                try:
                    if lines[name].recv(65536):
                        continue
                except OSError:
                    pass
                out[name] = time.monotonic() - begun
        time.sleep(0.05)
    return out


def alive(s: RealServer, address: str = "127.0.0.1", **headers) -> int:
    with httpx.Client(transport=httpx.HTTPTransport(local_address=address), timeout=5) as c:
        return c.get(s.url + "/health", headers=headers).status_code


def together(*jobs) -> list:
    out = [None] * len(jobs)

    def do(i, job):
        try:
            out[i] = job()
        except httpx.HTTPError as e:
            out[i] = type(e).__name__
    all_ = [threading.Thread(target=do, args=x) for x in enumerate(jobs)]
    [t.start() for t in all_]
    [t.join() for t in all_]
    return out


# --- memory ---------------------------------------------------------------------------------------------------------

def test_little_things_do_not_become_large_ones(serve):
    """Nine megabytes of "{}," were hundreds in memory, and three such requests ended a server that may have 512 MB."""
    s = serve(LIBREWISPR_TEST_UNLIMITED="1")
    c, head = Client(s).join(), {}
    head["Authorization"] = f"Bearer {c.token}"
    keys = ("".join(k) for k in itertools.product(string.ascii_letters + string.digits, repeat=4))
    names = ",".join(f'"{k}":""' for k in itertools.islice(keys, 3_300_000)).encode()
    page = lambda inside: b'{"page":{"by":"","sig":"","body":"' + b64(inside).encode() + b'","proofs":{}},"list":"","seq":0}'  # noqa: E731
    bodies = {"/v1/items": [b'{"items":[' + b"{}," * 2_990_000 + b"{}]}", b'{"items":[' + b"[]," * 2_990_000 + b"[]]}", b'{"items":[' + b"null," * 1_790_000 + b"null]}", b"{" + b'"items":[{}],' * 690_000 + b'"items":[]}'],
              "/v1/pages": [b'{"page":{"proofs":{' + names + b"}}}", b'{"page":[' + b"{}," * 13_000_000 + b"{}]}", b'{"list":[' + b"0," * 19_900_000 + b"0]}", page(b'{"devices":[' + b"{}," * 33_000 + b'{}],"ways":[]}')],
              "/v1/receipt": [b'{"body":[' + b"{}," * 19_000 + b"{}]}"], "/v1/accounts": [b'{"page":{"proofs":{' + names[:150_000].rsplit(b",", 1)[0] + b"}}}"]}
    for path, all_ in bodies.items():
        for body in all_:
            before = peak(s)
            got = together(*[lambda: httpx.post(s.url + path, content=body, headers=head, timeout=60).status_code] * 3)
            assert {*got} <= ({200} if body.endswith(b'"items":[]}') else {400, 413, 429, 503}), (path, body[:30], got)
            assert peak(s) < 380, f"{path} {body[:30]} took it from {before} to {peak(s)} MB"
    assert alive(s) == 200


def test_the_largest_honest_requests_at_the_same_time(serve):
    """Several accounts send and fetch the longest lists there are, and leave long answers lying around."""
    s = serve(LIBREWISPR_TEST_UNLIMITED="1")
    all_ = [Client(s).join() for _ in range(4)]
    raw = b"".join(i.to_bytes(16, "big") + bytes(40) for i in range(500_000))

    def send(c):
        c.put(*((secrets.token_bytes(16), 1, 0, 1, secrets.token_bytes(1_000_000)) for _ in range(5)))
        page = sealed.write_page(c.me, c.page, c.account, {1: c.key}, {c.me.sign: c.me.box}, {w: (v["kind"], v["box"]) for w, v in c.page.ways.items()}, 5, raw)
        body = {"page": page.wire(), "list": b64(raw), "seq": 5}
        for _ in range(5):  # "busy" only means later
            if (r := httpx.post(s.url + "/v1/pages", json=body, headers={"Authorization": f"Bearer {c.token}"}, timeout=90)).status_code != 503:
                return r.status_code
        return "never got through"
    assert together(*[lambda c=c: send(c) for c in all_]) == [200] * 4
    print("sending:", peak(s), "MB")
    fetched = together(*[lambda c=c: httpx.get(s.url + "/v1/inventory", headers={"Authorization": f"Bearer {c.token}"}, timeout=60) for c in all_])
    good = [r for r in fetched if r.status_code == 200]
    assert good and all(r.json()["list"] == b64(raw) for r in good) and {r.status_code for r in fetched} <= {200, 503}
    print("fetching:", peak(s), "MB")
    lines = []
    for n, c in enumerate(all_):
        for path in ["/v1/items"] * 5 + ["/v1/inventory"] * 3 + ["/v1/pages"] * 4:
            x = line(s, ask(path, f"Authorization: Bearer {c.token}\r\n", "GET"), f"127.0.0.{n + 2}")
            x.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            lines.append(x)
    time.sleep(2)
    print("nobody fetches the answers:", peak(s), "MB")
    assert peak(s) < 460 and alive(s) == 200
    [x.close() for x in lines]


# --- places ---------------------------------------------------------------------------------------------------------

def test_nobody_holds_a_line_for_long(serve):
    s = serve()
    c = Client(s).join()
    member = f"Authorization: Bearer {c.token}\r\n"
    quick = {"nothing there": ask("/nosuch", "Content-Length: 5\r\n"), "a page with a body": ask("/", "Content-Length: 5\r\n", "GET"), "health": ask("/health", "Content-Length: 5\r\n"),
             "health, chunked": ask("/health", "Transfer-Encoding: chunked\r\n", "GET"), "not logged in": ask("/v1/items", "Content-Length: 8000000\r\n"), "not logged in, chunked": ask("/v1/pages", "Transfer-Encoding: chunked\r\n"),
             "too long": ask("/v1/login", "Content-Length: 80000\r\n"), "a room": ask("/v1/room?room=0", "Content-Length: 5\r\n", "GET"), "another method": ask("/v1/items", "Content-Length: 5\r\n", "PATCH")}
    slow = {"nothing at all": b"", "half a line": b"POST /v1/chal", "half a head": b"GET / HTTP/1.1\r\nHost: x\r\n", "no body": ask("/v1/challenge", "Content-Length: 50\r\n"), "a body in pieces": ask("/v1/accounts", "Transfer-Encoding: chunked\r\n") + b"1\r\n{\r\n",
            "nothing more": ask("/health", "", "GET"), "a member without a body": ask("/v1/items", member + "Content-Length: 8000000\r\n") + b"{", "a member who gets no answer": ask("/v1/receipt", member + "Content-Length: 50\r\n")}
    lines = {k: line(s, raw) for k, raw in (quick | slow).items()}
    drip, stop = [lines["a body in pieces"], lines["half a head"]], time.monotonic() + 40

    def dripping():
        while time.monotonic() < stop:  # a byte now and then doesn't help
            time.sleep(3)
            for x, raw in zip(drip, (b"1\r\n \r\n", b"X: y\r\n")):
                try:
                    x.sendall(raw)
                except OSError:
                    pass
    threading.Thread(target=dripping, daemon=True).start()
    when = closed(lines, 45)
    assert when.keys() == lines.keys(), f"still open: {lines.keys() - when.keys()}"
    assert max(when[k] for k in quick) < 12 and max(when.values()) < 35, when  # it's 3 and 23 seconds, if the computer has nothing else to do


def test_many_who_only_stand_there(serve):
    """540 lines from nine addresses kept everybody else out, for as long as they liked."""
    s = serve()
    lines = [line(s, ask("/v1/challenge", "Content-Length: 5\r\n"), f"127.0.0.{2 + n % 9}") for n in range(540)]
    time.sleep(1)
    assert alive(s) == 200, "others get in"
    left = closed(dict(enumerate(lines)), 40)
    assert len(left) == 540 and alive(s, "127.0.0.3") == 200


def test_one_visitor_behind_a_proxy(serve):
    """All lines come from the proxy. The visitor is only known when a request has come."""
    s = serve(LIBREWISPR_URL="https://sync.example.com")
    lines = {n: line(s, ask("/v1/challenge", "Content-Length: 5\r\nX-Forwarded-For: 6.6.6.6, 203.0.113.9\r\n")) for n in range(600)}
    time.sleep(1)
    assert alive(s, **{"X-Forwarded-For": "198.51.100.7"}) == 200
    left = closed(lines, 5)
    assert len(left) >= 580, "only as many as anybody may have are waited for"
    assert alive(s, **{"X-Forwarded-For": "203.0.113.9"}) == 429
    [x.close() for x in lines.values()]


def test_one_account_does_not_keep_another_waiting(serve):
    s = serve()
    a, b = Client(s).join(), Client(s).join()
    lines = [line(s, ask("/v1/items", f"Authorization: Bearer {a.token}\r\nContent-Length: 8000000\r\n") + b"{", "127.0.0.2") for _ in range(8)]
    lines += [line(s, ask("/v1/pages", f"Authorization: Bearer {a.token}\r\nContent-Length: 39000000\r\n") + b"{", "127.0.0.3") for _ in range(3)]
    time.sleep(0.5)
    begun = time.monotonic()
    b.put((secrets.token_bytes(16), 1, 0, 1, secrets.token_bytes(2_000_000)))
    assert len(b.ask("GET", "/v1/items")["items"]) == 1 and time.monotonic() - begun < 2
    [x.close() for x in lines]


# --- the disk, and a stolen laptop -----------------------------------------------------------------------------------

def size(s: RealServer) -> float:
    return sum(f.stat().st_size for f in s.folder.iterdir()) / 1e6


class Member(Client):
    """Writes pages one after the other, as long as they like."""

    def __init__(self, server):
        super().__init__(server)
        self.keys, self.others, self.seq = {1: self.key}, {self.me.sign: self.me.box}, 0
        self.ways = {w: (v["kind"], v["box"]) for w, v in self.page.ways.items()}

    def turn(self, by=None, pad: int = 0, list_: bytes = b"", new: tuple = (), through=None) -> int:
        page = sealed.write_page(by or self.me, self.page, self.account, self.keys, self.others, self.ways, self.seq, list_, new)
        if pad:  # something that means nothing, but is signed
            import json
            body = sealed.dumps({**json.loads(page.body), "past": "A" * pad})
            page = sealed.read_page({"body": b64(body), "by": b64((by or self.me).sign), "sig": b64((by or self.me).signature(b"sotto page 1", body)), "proofs": {b64(w.sign): b64(w.signature(b"sotto way 1", body)) for w in new}})
        r = httpx.post(self.server.url + "/v1/pages", json={"page": page.wire(), "list": b64(list_), "seq": self.seq}, headers={"Authorization": f"Bearer {(through or self).token}"}, timeout=30)
        if r.status_code == 200:
            self.page = page
        return r.status_code

    def new_key(self) -> None:
        self.keys = {**self.keys, max(self.keys) + 1: secrets.token_bytes(32)}


def test_the_register_does_not_fill_the_disk_and_a_stolen_laptop_can_still_be_removed(serve):
    """With a limit of 1 MB, pages took 127 MB in two seconds. But an account that is full, for whatever reason, must not be one that a thief stays in."""
    s = serve(LIBREWISPR_ACCOUNT_MB="1", LIBREWISPR_TEST_UNLIMITED="1")
    owner, thief = Member(s).join(), Client(s)
    owner.others[thief.me.sign] = thief.me.box
    assert owner.turn() == 200 and thief.log_in()
    owner.put((secrets.token_bytes(16), 1, 0, 1, secrets.token_bytes(900_000)))
    owner.seq = 1
    owner.put((secrets.token_bytes(16), 1, 0, 1, secrets.token_bytes(200_000)), status=507)
    written = 0
    while (got := owner.turn(by=thief.me, pad=70_000, through=thief)) == 200:  # the thief has a device that belongs
        written += 1
        assert written < 200
    assert got == 507 and size(s) < 20, size(s)
    assert owner.turn(by=thief.me, through=thief) == 507, "not a small one either"
    # The owner removes it, although nothing fits in any more, and makes a new phrase.
    del owner.others[thief.me.sign]
    owner.new_key()
    assert owner.turn() == 200
    assert thief.ask("GET", "/v1/items", status=403)["error"] == "removed"
    for _ in range(2):
        phrase = sealed.new_keys()
        owner.ways = {phrase.sign: ("phrase", phrase.box)}
        owner.new_key()
        assert owner.turn(new=(phrase,)) == 200
    assert float(re.search(r"([\d.]+) MB", s.run("accounts").stdout.decode())[1]) > 5, "whoever runs the server sees what it takes"


def test_an_ordinary_life_never_meets_that_limit(serve):
    """Five devices that come and go, and a phrase that is changed, a thousand times."""
    s = serve(LIBREWISPR_ACCOUNT_MB="1", LIBREWISPR_TEST_UNLIMITED="1")
    owner = Member(s).join()
    for n in range(1000):
        if n % 2:
            owner.others.pop(next(k for k in owner.others if k != owner.me.sign))
            owner.new_key() if n % 20 == 1 else None  # a new one each time would make the test slow, and nothing else
            owner.keys = owner.keys if n % 20 == 1 else {**owner.keys, max(owner.keys) + 1: owner.keys[1]}
        else:
            k = sealed.new_keys()
            owner.others[k.sign] = k.box
        if (got := owner.turn()) != 200:
            raise AssertionError(f"page {n}: {got}, {size(s):.1f} MB")


def test_a_stolen_laptop_can_not_talk_all_the_time(serve):
    """The limits count for each device, so the thief can't use up what the owner needs to get rid of them."""
    s = serve()
    owner, thief = Member(s).join(), Client(s)
    owner.others[thief.me.sign] = thief.me.box
    assert owner.turn() == 200 and thief.log_in()
    head = {"Authorization": f"Bearer {thief.token}"}
    with httpx.Client(headers=head) as c:
        said = [c.get(s.url + "/v1/pages", params={"after": 5}).status_code for _ in range(450)]
    assert said.count(429) > 20
    lines = [line(s, ask("/v1/pages", f"Authorization: Bearer {thief.token}\r\nContent-Length: 39000000\r\n") + b"{", "127.0.0.4") for _ in range(12)]
    time.sleep(0.3)
    del owner.others[thief.me.sign]
    owner.new_key()
    begun = time.monotonic()
    assert owner.turn() == 200 and time.monotonic() - begun < 3
    [x.close() for x in lines]


# --- names ----------------------------------------------------------------------------------------------------------

def test_a_login_for_another_server_is_worth_nothing_here(serve):
    """Somebody else's server passes a login on, name and all, and gets in as that device."""
    s = serve(LIBREWISPR_URL="https://sync.example.com, https://home.example.org:8443/")
    c = Client(s)
    invitation = s.invite()
    assert c.ask("POST", "/v1/accounts", {"invitation": invitation, "page": c.page.wire()}, 403, headers={"Host": "evil.example"}) == {"error": "signature", "host": "evil.example"}
    c.ask("POST", "/v1/accounts", {"invitation": invitation, "page": c.page.wire()}, headers={"Host": "sync.example.com"})  # it's still good

    def come(name: str, status: int = 200) -> dict:
        challenge = sealed.unb64(c.ask("POST", "/v1/challenge", {}, headers={"Host": name})["challenge"])
        host = name.split(":")[0]
        return c.ask("POST", "/v1/login", {"device": b64(c.me.sign), "challenge": b64(challenge), "sig": b64(sealed.login_proof(c.me, challenge, host))}, status, headers={"Host": name})
    for good in ("sync.example.com", "SYNC.example.com:443", "home.example.org:8443"):
        assert come(good)["token"]
    assert come("evil.example", 403) == {"error": "signature", "host": "evil.example"}
    log = s.folder.with_suffix(".log")
    assert 'knows this server as "evil.example"' in log.read_text() and "--url" in log.read_text()
    come("evil.example", 403)
    assert log.read_text().count("evil.example") == 1, "it's said once"
    stranger = Client(s)
    challenge = sealed.unb64(stranger.ask("POST", "/v1/challenge", {})["challenge"])
    stranger.ask("POST", "/v1/login", {"device": b64(stranger.me.sign), "challenge": b64(challenge), "sig": b64(sealed.login_proof(stranger.me, challenge, "x\ny"))}, 403, headers={"Host": "stranger.example"})
    assert "stranger.example" not in log.read_text(), "strangers can't write into the log"
    home = serve()  # without a name, it goes by what the devices call it
    Client(home).join()
