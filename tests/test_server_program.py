"""The sync server as the program that people start: what it prints, what it takes, and who can get at whom. test_sync_server.py has the protocol."""
import os
import re
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from sotto import sealed, sync
from sotto.sealed import b64
from syncing import HERE, RealServer, program
from test_sync_server import Client

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="it isn't made for Windows")


@pytest.fixture
def server(tmp_path):
    s = RealServer(tmp_path / "server", LIBREWISPR_TEST_UNLIMITED="1")
    yield s
    s.stop()


def start(folder: Path, *args: str, **env) -> tuple[subprocess.Popen, str]:
    """Runs it, and gives back everything that it prints in the beginning."""
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("LIBREWISPR_", "SOTTO_"))}
    p = subprocess.Popen([program(), *args], env={**clean, "LIBREWISPR_DATA": str(folder), **env}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    os.set_blocking(p.stdout.fileno(), False)
    said, end = b"", time.monotonic() + 10
    while time.monotonic() < end and p.poll() is None and b"For more people" not in said and not (b"Address" in said and b"Nobody" not in said and time.monotonic() > end - 9):
        said += p.stdout.read() or b""
        time.sleep(0.02)
    return p, (said + (p.stdout.read() or b"")).decode()


def finish(p: subprocess.Popen) -> None:
    p.terminate()
    assert p.wait(10) == 0, "it stops when it's asked to"
    p.stdout.close()


def test_the_first_start_says_all_that_is_needed(tmp_path):
    p, said = start(tmp_path / "data", "--listen", "127.0.0.1:0")
    link = sync.read_link(re.search(r"sotto:setup\S+", said)[0])
    assert httpx.get(link["server"].replace("localhost", "127.0.0.1") + "/health").json() == {"ok": True} and f"Data      {tmp_path / 'data'}" in said
    c = Client(type("At", (), {"url": link["server"].replace("localhost", "127.0.0.1"), "invite": lambda self: link["invite"]})())
    c.join()
    again = subprocess.run([program(), "invite"], env={**os.environ, "LIBREWISPR_DATA": str(tmp_path / "data")}, capture_output=True, text=True, check=True).stdout
    assert sync.read_link(re.search(r"sotto:setup\S+", again)[0])["server"] == link["server"], "a command of its own finds out where the server is"
    assert subprocess.run([program(), "health"], env={**os.environ, "LIBREWISPR_DATA": str(tmp_path / "data")}, capture_output=True).returncode == 0
    finish(p)
    p, said = start(tmp_path / "data", "--listen=127.0.0.1:0")
    assert "invit" not in said and "Address" in said, "once somebody uses it, no more invitations go into the log"
    finish(p)


def test_an_address_of_ones_own(tmp_path):
    for at in ("https://sync.example.com/", "sync.example.com"):
        p, said = start(tmp_path / "data", "--listen", "127.0.0.1:0", "--url", at)
        assert "server=https%3A%2F%2Fsync.example.com&invite=" in said
        finish(p)
    p, said = start(tmp_path / "data", SOTTO_PORT="0", SOTTO_HOST="127.0.0.1", SOTTO_URL="https://old.example.com")
    assert "server=https%3A%2F%2Fold.example.com&" in said, "the names of the settings until version 0.9"
    finish(p)


@pytest.mark.parametrize(("args", "why"), [(["--domain", "https://a/b"], "only a name"), (["--domain", "a.example.com", "--url", "b.example.com"], "not both"), (["--nonsense"], "isn't a setting"), (["frobnicate"], "no command"),
                                           (["--account-mb", "x"], "megabytes"), (["remove"], "isn't how"), (["--listen"], "needs something"), (["install"], "administrator's rights"), (["remove", "zz"], "no account")])
def test_it_says_what_is_wrong(tmp_path, args, why):
    if args == ["install"] and os.geteuid() == 0:
        return
    r = subprocess.run([program(), *args], env={**os.environ, "LIBREWISPR_DATA": str(tmp_path)}, capture_output=True, text=True, timeout=10)
    assert r.returncode == 1 and why in r.stderr and "panic" not in r.stderr and r.stderr[0].isupper() | (r.stderr[0] == "-"), r.stderr


def test_only_its_user_can_read_what_it_keeps(server):
    server.run("backup", str(server.folder.parent / "copy.db"))
    for f in [server.folder, *server.folder.iterdir(), server.folder.parent / "copy.db"]:
        assert f.stat().st_mode & 0o077 == 0, f


def test_the_port_is_taken(tmp_path, server):
    p, said = start(tmp_path / "other", "--listen", f"127.0.0.1:{server.port}")
    assert p.wait(5) == 1 and "already uses" in said and "--listen" in said
    p.stdout.close()
    p, said = start(server.folder, "--listen", "127.0.0.1:0")
    assert p.wait(5) == 1 and "already using" in said
    p.stdout.close()


def with_others(c: Client, *devices: bytes, new: tuple = ()) -> sealed.Page:
    """The next page of an account, with the keys of others on it. It needs only their public ones."""
    return sealed.write_page(c.me, c.page, c.account, {1: c.key}, {c.me.sign: c.me.box, **{d: bytes(31) + b"\x09" for d in devices}}, {w: (v["kind"], v["box"]) for w, v in c.page.ways.items()} | {
        k.sign: ("phrase", k.box) for k in new}, 0, b"", new)


def test_nobody_can_list_the_keys_of_others_in_their_own_account(server):
    """Whoever was in an account knows the public keys of all its devices. In an account of their own, these would make the others' logins go astray."""
    c, ex = Client(server).join(), Client(server)
    ex.account = bytes(16)  # sorts first
    phrase = sealed.new_keys()
    ex.page = sealed.write_page(ex.me, None, ex.account, {1: ex.key}, {ex.me.sign: ex.me.box}, {phrase.sign: ("phrase", phrase.box)}, 0, b"", (phrase,))
    ex.join()
    way = next(iter(c.page.ways))
    for key in (c.me.sign, way):
        assert ex.ask("POST", "/v1/pages", {"page": with_others(ex, key).wire(), "list": "", "seq": 0}, 400) == {"error": "not understood"}
    assert ex.ask("GET", "/v1/pages")["page"] == 1 and c.log_in()["account"] == b64(c.account)
    # Nor one that was removed there.
    second = sealed.new_keys()
    two = with_others(c, second.sign)
    c.ask("POST", "/v1/pages", {"page": two.wire(), "list": "", "seq": 0})
    out = sealed.write_page(c.me, two, c.account, {1: c.key, 2: secrets.token_bytes(32)}, {c.me.sign: c.me.box}, {w: (v["kind"], v["box"]) for w, v in c.page.ways.items()}, 0, b"")
    c.ask("POST", "/v1/pages", {"page": out.wire(), "list": "", "seq": 0})
    ex.ask("POST", "/v1/pages", {"page": with_others(ex, second.sign).wire(), "list": "", "seq": 0}, 400)
    ex.ask("POST", "/v1/pages", {"page": with_others(ex, sealed.new_keys().sign).wire(), "list": "", "seq": 0})  # an honest one goes


def test_a_refused_account_leaves_nothing_behind(server):
    c, twice, code = Client(server).join(), Client(server), server.invite()
    first = lambda me: sealed.write_page(me, None, twice.account, {1: twice.key}, {me.sign: me.box}, {twice.phrase.sign: ("phrase", twice.phrase.box)}, 0, b"", (twice.phrase,)).wire()  # noqa: E731
    twice.phrase = sealed.new_keys()
    assert twice.ask("POST", "/v1/accounts", {"invitation": code, "page": first(c.me)}, 400) == {"error": "not understood"}
    assert server.run("accounts").stdout.count(b"device") == 1
    twice.ask("POST", "/v1/accounts", {"invitation": code, "page": first(twice.me)})  # and the invitation still works


def test_a_login_can_say_which_account_it_means(server):
    a, b = Client(server).join(), Client(server).join()
    assert a.log_in(account=b64(a.account))["account"] == b64(a.account) == a.log_in()["account"]
    assert a.log_in(403, account=b64(b.account))["error"] == "unknown"
    for wrong in ("", "AA", 5, b64(bytes(17))):
        a.log_in(400, account=wrong)
    a.log_in(account=None)


def test_slow_strangers_and_one_busy_account_hold_nobody_up(server):
    a, b = Client(server).join(), Client(server).join()
    a.put(*((secrets.token_bytes(16), 1, 0, 1, secrets.token_bytes(1_000_000)) for _ in range(5)))
    slow = []
    for _ in range(20):  # strangers who announce something without a length, and then send almost nothing
        s = socket.create_connection(("127.0.0.1", server.port))
        s.sendall(b"POST /v1/challenge HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n1\r\n{\r\n")
        slow.append(s)
    for _ in range(20):  # and a member who asks for a lot, and doesn't fetch it
        s = socket.create_connection(("127.0.0.1", server.port))
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        s.sendall(f"GET /v1/items HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer {a.token}\r\n\r\n".encode())
        slow.append(s)
    time.sleep(1)
    begun = time.monotonic()
    b.put((secrets.token_bytes(16), 1, 0, 1, secrets.token_bytes(1_500_000)))
    assert b.ask("GET", "/v1/items")["seq"] == 1 and time.monotonic() - begun < 3
    assert a.ask("GET", "/v1/items", status=429)["error"] == "slow down"
    if sys.platform == "linux":
        assert int(re.search(r"VmHWM:\s+(\d+)", Path(f"/proc/{server.proc.pid}/status").read_text())[1]) < 300_000
    for s in slow:
        s.close()
    for _ in range(50):  # and as soon as they are gone, it goes on
        if httpx.get(server.url + "/v1/items", headers={"Authorization": f"Bearer {a.token}"}).status_code == 200:
            return
        time.sleep(0.1)
    raise AssertionError("the account can't get in any more")


def test_the_folder_is_marked_with_its_own_licence():
    files = [*Path(HERE / "server").glob("*.go")]
    assert len(files) > 5 and all(f.read_text(encoding="utf-8").startswith("// SPDX-License-Identifier: AGPL-3.0-or-later\n") for f in files)
