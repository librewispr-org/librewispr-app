"""Somebody who wants to bring the sync server down, or to keep others out: a stranger, a member, and whoever has a stolen laptop. An independent reviewer did most of this to it."""
import re
import select
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest

from sotto import sealed
from sotto.sealed import b64, public
from syncing import RealServer
from test_sync_server import Client, fake, new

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

def test_the_largest_requests_at_the_same_time(serve):
    """Several accounts send and fetch as much as fits, honest or not, and leave long answers lying around."""
    s = serve(LIBREWISPR_TEST_UNLIMITED="1")
    all_ = [Client(s).join() for _ in range(5)]
    large = [(new(), 0, fake(2_100_000)) for _ in range(4)]
    bodies = [sealed.write_items(large), b"\0" * 9_000_000, sealed.write_items([(new(), 0, fake())] * 500) + b"\x03" * 8_000_000]

    def send(c):
        out = []
        for body in bodies:
            for _ in range(5):  # "busy" only means later
                if (r := httpx.post(s.url + "/v3/items", content=body, headers={"Authorization": f"Bearer {b64(c.token)}"}, timeout=90)).status_code != 503:
                    break
            out.append(r.status_code)
        return out
    assert together(*[lambda c=c: send(c) for c in all_ for _ in range(3)]) == [[200, 400, 400]] * 15
    print("sending:", peak(s), "MB")
    lines = []
    for n, c in enumerate(all_):
        for _ in range(12):
            x = line(s, ask("/v3/items?after=0", f"Authorization: Bearer {b64(c.token)}\r\n", "GET"), f"127.0.0.{n + 2}")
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
    member = f"Authorization: Bearer {b64(c.token)}\r\n"
    quick = {"nothing there": ask("/nosuch", "Content-Length: 5\r\n"), "a page with a body": ask("/", "Content-Length: 5\r\n", "GET"), "health": ask("/health", "Content-Length: 5\r\n"),
             "health, chunked": ask("/health", "Transfer-Encoding: chunked\r\n", "GET"), "not logged in": ask("/v3/items", "Content-Length: 8000000\r\n"), "not logged in, chunked": ask("/v3/words", "Transfer-Encoding: chunked\r\n"),
             "too long": ask("/v3/login", "Content-Length: 80000\r\n"), "a room": ask("/v3/room?code=0", "Content-Length: 5\r\n", "GET"), "another method": ask("/v3/items", "Content-Length: 5\r\n", "PATCH")}
    slow = {"nothing at all": b"", "half a line": b"POST /v3/chal", "half a head": b"GET / HTTP/1.1\r\nHost: x\r\n", "no body": ask("/v3/login", "Content-Length: 50\r\n"), "a body in pieces": ask("/v3/accounts", "Transfer-Encoding: chunked\r\n") + b"1\r\n{\r\n",
            "nothing more": ask("/health", "", "GET"), "a member without a body": ask("/v3/items", member + "Content-Length: 8000000\r\n") + b"{", "a member who gets no answer": ask("/v3/devices", member + "Content-Length: 50\r\n")}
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
    lines = [line(s, ask("/v3/login", "Content-Length: 5\r\n"), f"127.0.0.{2 + n % 9}") for n in range(540)]
    time.sleep(1)
    assert alive(s) == 200, "others get in"
    left = closed(dict(enumerate(lines)), 40)
    assert len(left) == 540 and alive(s, "127.0.0.3") == 200


def test_one_visitor_behind_a_proxy(serve):
    """All lines come from the proxy. The visitor is only known when a request has come."""
    s = serve(LIBREWISPR_URL="https://sync.example.com")
    lines = {n: line(s, ask("/v3/login", "Content-Length: 5\r\nX-Forwarded-For: 6.6.6.6, 203.0.113.9\r\n")) for n in range(600)}
    time.sleep(1)
    assert alive(s, **{"X-Forwarded-For": "198.51.100.7"}) == 200
    left = closed(lines, 5)
    assert len(left) >= 580, "only as many as anybody may have are waited for"
    assert alive(s, **{"X-Forwarded-For": "203.0.113.9"}) == 429
    [x.close() for x in lines.values()]


def test_one_account_does_not_keep_another_waiting(serve):
    s = serve()
    a, b = Client(s).join(), Client(s).join()
    lines = [line(s, ask("/v3/items", f"Authorization: Bearer {b64(a.token)}\r\nContent-Length: 8000000\r\n") + b"{", "127.0.0.2") for _ in range(8)]
    time.sleep(0.5)
    begun = time.monotonic()
    b.put((new(), 0, fake(2_000_000)))
    assert len(b.items()) == 1 and time.monotonic() - begun < 2
    [x.close() for x in lines]


# --- a stolen laptop ------------------------------------------------------------------------------------------------

def test_a_stolen_laptop_can_not_keep_the_others_from_syncing_or_from_leaving(serve):
    """It lets in more devices of its own, and all of them ask as often and as slowly as they can. Each device has a share that nobody else can use up."""
    s = serve()
    owner = Client(s).join()
    thief = owner.let_in()
    gang = [thief, *(thief.let_in() for _ in range(5))]

    def often(c):
        with httpx.Client(headers={"Authorization": f"Bearer {b64(c.token)}"}, transport=httpx.HTTPTransport(local_address="127.0.0.9")) as h:
            return [h.get(s.url + "/v3/items?after=0").status_code for _ in range(200)]
    said = [x for part in together(*[lambda c=c: often(c) for c in gang]) for x in part]
    assert said.count(429) > 300
    lines = [line(s, ask("/v3/items", f"Authorization: Bearer {b64(c.token)}\r\nContent-Length: 9000000\r\n") + b"{", f"127.0.0.{20 + n}") for n, c in enumerate(gang * 5)]
    time.sleep(0.3)
    begun = time.monotonic()
    assert owner.put((new(), 0, fake())) == [1] and len(owner.items()) == 1
    fresh = Client(s)
    fresh.token = owner.token
    fresh.ask("POST", "/v3/accounts", fresh.sign_up())
    fresh.log_in()
    assert fresh.put(*((new(), 0, fake(1_000_000)) for _ in range(5))) == [1, 2, 3, 4, 5] and time.monotonic() - begun < 5
    [x.close() for x in lines]


def test_a_full_account_can_be_left(serve):
    s = serve(LIBREWISPR_ACCOUNT_MB="1")
    owner = Client(s).join()
    thief, id_ = owner.let_in(), new()
    assert owner.put((id_, 0, fake())) == [1]
    assert thief.put((new(), 0, fake(990_000)), (new(), 0, fake(9000)), *((new(), 0, fake()) for _ in range(300)))[-1] == sealed.NO_ROOM
    assert owner.put((new(), 0, fake())) == [sealed.NO_ROOM] and owner.put((id_, 1, fake()))[0] > 1, "what is there can still be changed or deleted"
    fresh = Client(s)
    fresh.token = owner.token
    fresh.ask("POST", "/v3/accounts", fresh.sign_up())
    fresh.log_in()
    assert fresh.put((new(), 0, fake(900_000))) == [1]


# --- names ----------------------------------------------------------------------------------------------------------

def test_a_login_for_another_server_is_worth_nothing_here(serve):
    """Somebody else's server passes a login on, name and all, and gets in as that device."""
    s = serve(LIBREWISPR_URL="https://sync.example.com, https://home.example.org:8443/")
    c = Client(s)
    invitation = s.invite().replace("-", "").encode()
    assert c.ask("POST", "/v3/accounts", c.sign_up() + invitation, 403, headers={"Host": "evil.example"}) == "signature"
    c.ask("POST", "/v3/accounts", c.sign_up() + invitation, headers={"Host": "sync.example.com"})  # it's still good

    def come(who: Client, name: str, status: int = 200) -> bytes | str:
        challenge = who.ask("POST", "/v3/challenge", headers={"Host": name})
        return who.ask("POST", "/v3/login", public(who.seed) + challenge + sealed.login_proof(who.seed, challenge, name.split(":")[0]), status, headers={"Host": name})
    for good in ("sync.example.com", "SYNC.example.com:443", "home.example.org:8443"):
        assert len(come(c, good)) == 56
    assert come(c, "evil.example", 403) == "signature"
    log = s.folder.with_suffix(".log")
    assert 'knows this server as "evil.example"' in log.read_text() and "--url" in log.read_text()
    come(c, "evil.example", 403)
    assert log.read_text().count("evil.example") == 1, "it's said once"
    assert come(Client(s), "stranger.example", 403) == "signature"
    assert "stranger.example" not in log.read_text(), "strangers can't write into the log"
    home = serve()  # without a name, it goes by what the devices call it
    Client(home).join()
