"""Sync between a person's own devices, through a server that can't read any of it. docs/sync-protocol.md explains how and why.

This is the part without an interface: devices.py runs it on a thread of its own. sealed.py has the cryptography, items.py says what syncs and
how two changes become one."""
from __future__ import annotations

import functools
import ipaddress
import json
import os
import queue
import re
import secrets
import socket
import ssl
import threading
import time
from collections import Counter
from contextlib import suppress
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

import certifi
import httpx

from . import __version__, sealed
from .items import GROUPS, Items, Styles
from .sealed import BIGGEST, NO_ROOM, Broken, Words, b64, public, unb64
from .system import HERE

TOO_SLOW_S = 60      # for one request, however slowly the answer trickles in
ANSWER = 12_000_000  # bytes in one answer
PULL_S = 900         # after this long, go on in the next round


class Trouble(Exception):
    """Sync can't go on now. The message is for the user; `why` is for the program."""

    def __init__(self, message: str, why: str = ""):
        super().__init__(message)
        self.why = why


SAYS = {  # what the server's refusals mean. Its own words are never shown: they could tell people to type in their 12 words somewhere
    "invitation": "The server wants an invitation for a new account. Each one works once, and only for some days. Whoever runs the server can make one",
    "ended": "This account has ended, because one of your devices has started over or deleted it. What's on this one stays",
    "unknown": "The server doesn't know this device any more. Join your other devices again, or start over here. What's on this one stays",
    "signature": "The server doesn't go by this address. Use the one in the link that it printed. If there's a proxy in front of it, it has to pass on the host name",
    "room": "That code isn't valid any more. Choose \"Connect another device\" once more, on the one that already syncs",
    "busy": "The server is busy", "slow down": "The server asks to go slower",
    "too big": "The server refused something as too big", "server trouble": "The server has a problem of its own. Its log may say more",
    "no words": "These 12 words are from version 0.9, and that account can't be opened any more. What was in it is on your other devices: start over on one of them. If there are none, the guide to sync says how to get in with version 0.9 first",
    "too many": "There are 100 devices in this account, and no more fit in. Start over on one of them",
    "no such thing": "The server is older than this LibreWispr. Update the server first",
}
NOT_OURS = "There's something at that address, but it isn't a LibreWispr sync server"


def check_address(typed: str) -> str:
    """https://host[:port][/path], or http:// for a server on this computer, in this house or in a private network. Without either, it's what fits the address. A name with an umlaut becomes its xn-- form."""
    typed = typed.strip()
    try:
        u = urlsplit(typed if "://" in typed else f"https://{typed}")
        if "://" not in typed and _private(u.hostname or ""):  # a server at home has no certificate, unless somebody has gone to some trouble. They know, and type https://
            u = urlsplit(f"http://{typed}")
        host, _, sent = _host(u.geturl()), u.port, httpx.URL(u.geturl()).netloc.decode()
    except (ValueError, httpx.InvalidURL):
        host = ""
    if not host or u.scheme not in ("http", "https") or u.username or u.query or " " in typed or not typed.isprintable():
        raise Trouble("That doesn't look like the address of a server")
    if u.scheme == "http" and not _private(host):
        raise Trouble("Use an address that starts with https:// so that others on the network can't watch or interfere")
    return f"{u.scheme}://{sent}{u.path.rstrip('/')}"


def _host(address: str) -> str:
    """The name of the server as it goes into the Host header, without the port."""
    return httpx.URL(address).raw_host.decode().lower()


# What nobody on the internet can have. Python's own is_private also counts addresses that belong to nobody, or that lead somewhere else. The last one of the first six is Tailscale's.
HOME = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10", "::1/128", "fc00::/7", "fe80::/10")]


def _private(host: str) -> bool:
    if host == "localhost" or host.endswith((".localhost", ".local")):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return any(ip in net for net in HOME if net.version == ip.version)
    except (ValueError, TypeError):
        return False


def read_link(link: str) -> dict:
    """sotto:setup?server=…&invite=… or sotto:join?server=…&room=…&key=…"""
    u = urlsplit(link.strip())
    if u.scheme != "sotto" or u.path not in ("setup", "join"):
        raise Trouble("That isn't a link from LibreWispr")
    q = parse_qs(u.query, keep_blank_values=True)
    if any(len(v) > 1 for v in q.values()):  # whoever put in the second one wants it to count
        raise Trouble("Something was added to this link. Don't use it, and make a new one")
    q = {k: v[0] for k, v in q.items()}
    if not all(q.get(k) for k in (("server", "invite") if u.path == "setup" else ("server", "room", "key"))):
        raise Trouble("Part of the link is missing. Copy all of it")
    if u.path == "join":
        with suppress(Broken):
            if ROOM.fullmatch(q["room"]) and unb64(q["key"], 32):
                return {"do": "join", "server": check_address(q["server"]), "room": q["room"], "key": q["key"]}
        raise Trouble("That link was changed on the way. Copy all of it, or make a new one")
    return {"do": u.path, **q, "server": check_address(q["server"])}


LETTERS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # without I, L, O and U, which get misread
ROOM, INVITATION = re.compile("[0-9A-HJKMNP-TV-Z]{8}"), re.compile("[0-9A-HJKMNP-TV-Z]{20}")


def as_code(typed: str) -> str:
    """A code or an invitation, however somebody typed it."""
    return typed.upper().replace("-", "").replace(" ", "").replace("O", "0").replace("I", "1").replace("L", "1")


class Server:
    """The network side. It only passes on bytes. What they mean, and whether they're as they should be, is for `sealed` to say."""

    def __init__(self, address: str):
        self.address, self.token = address, b""
        self._fresh()

    def _fresh(self) -> None:
        trust = ssl.create_default_context(cafile=certifi.where())
        trust.load_default_certs()  # also the system's, for people who run their own certificate authority
        self.http = httpx.Client(mounts={**HERE, "http://": None}, verify=trust, timeout=httpx.Timeout(20, connect=8), headers={"User-Agent": f"LibreWispr/{__version__}", "Accept-Encoding": "identity"})

    def call(self, method: str, path: str, body: bytes = b"", **query) -> bytes:
        got: queue.Queue = queue.Queue()
        client, slow = self.http, TOO_SLOW_S + len(body) // 20_000

        def work():  # on a thread, because a server that sends one byte now and then never runs into an ordinary time limit
            try:
                end, raw = time.monotonic() + slow, bytearray()
                with client.stream(method, self.address + path, content=body, params=query or None, headers={"Authorization": f"Bearer {b64(self.token)}"} if self.token else {}) as r:
                    if r.headers.get("Content-Encoding", "identity") != "identity":  # nobody asked for that, and a few bytes could become gigabytes
                        raise Trouble("The server's answer was packed. If there's a proxy in front of it, it has to pass on answers as they are", "offline")
                    for chunk in r.iter_raw():
                        raw += chunk
                        if len(raw) > ANSWER or time.monotonic() > end:
                            raise Trouble("The server's answer was far too long or slow", "offline")
                got.put((r.status_code, bytes(raw)))
            except Trouble as e:
                got.put(e)
            except ssl.SSLError:
                got.put(Trouble("The connection to the server isn't secure", "offline"))
            except httpx.HTTPError as e:
                got.put(Trouble("The server's certificate isn't valid, or the clock of this computer is wrong" if "CERTIFICATE_VERIFY" in str(e) else "Can't reach the server", "offline"))
            except Exception as e:
                got.put(Trouble(f"Can't talk to the server: {type(e).__name__}", "offline"))
        threading.Thread(target=work, name="sotto-sync-request", daemon=True).start()
        try:
            answer = got.get(timeout=slow + 5)
        except queue.Empty:
            client.close()
            self._fresh()
            raise Trouble("The server is too slow", "offline") from None
        if isinstance(answer, Trouble):
            raise answer
        status, raw = answer
        if status == 200:
            return raw
        try:
            why = str(sealed.loads(raw)["error"])
        except (Broken, KeyError, TypeError):
            raise Trouble(NOT_OURS if status in (404, 405) else "The server isn't answering properly", "offline") from None
        raise Trouble(SAYS.get(why, "The server didn't understand. One of the two may need an update"), why)

    def log_in(self, seed: bytes, account: bytes | None = None) -> tuple[str, bytes]:
        """seed: of this device, or of the 12 words. account: the one that is meant, if it's known. Returns the server's `run`, and the account."""
        self.token = b""
        if len(challenge := self.call("POST", "/v3/challenge")) != 32:
            raise Trouble(NOT_OURS, "offline")
        token, run, there = sealed.split(self.call("POST", "/v3/login", public(seed) + challenge + sealed.login_proof(seed, challenge, _host(self.address))), 56, 8, 16)
        if account and there != account:  # somebody else on the same server knew this device's public key
            raise Trouble(SAYS["unknown"], "unknown")
        self.token = token
        return b64(run), there


def in_numbers(kinds: dict[str, int]) -> str:
    """{"history": 30, "note": 1}: 30 dictations and 1 recording"""
    names = {"history": "dictation", "note": "recording", "word": "word", "snippet": "snippet"}
    all_ = [f"{n} {name}{'s' * (n != 1)}" for k, name in names.items() if (n := kinds.get(k))]
    if more := sum(n for k, n in kinds.items() if k not in names and k != "speakers"):
        all_.append(f"{more} other thing{'s' * (more != 1)}")
    return " and ".join([", ".join(all_[:-1]), all_[-1]] if len(all_) > 1 else all_)


def _sensible(fn):
    """What the server says is checked everywhere. If it fails a check, that's trouble with the server."""
    @functools.wraps(fn)
    def checked(*a, **k):
        try:
            return fn(*a, **k)
        except Broken as e:
            raise Trouble(f"The server's answers don't make sense ({e})", "offline") from None
    return checked


class Sync:
    """One device. Everything here may take a while, so it's called from one background thread."""

    def __init__(self, folder: Path, styles: Styles, notice=lambda text: None):
        """notice: called with things that the user should know."""
        self.file, self.items, self.notice = folder / "sync.json", Items(folder / "sotto.db", styles), notice
        self.data: dict = {}
        self.server: Server | None = None
        self._draft: tuple | None = None  # an account that was asked for, and the answer got lost
        self._no_room, self._no_room_at = {}, None  # what the server had no room for, and whether it's more than a deletion, until something has changed or was deleted there, or it has started again
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return self.items.stop([])
        if data["v"] not in (1, 3):
            raise Trouble("Sync was set up by a newer LibreWispr. Update this one")
        self._open(data)

    # --- what this device knows, in sync.json -----------------------------------------------------------------
    @property
    def on(self) -> bool:
        return self.data.get("v") == 3

    @property
    def old(self) -> bool:
        """Set up by version 0.9. That account is left behind."""
        return self.data.get("v") == 1

    def _open(self, data: dict) -> None:
        self.seed, self.account, server = unb64(data["sign"], 32), unb64(data["account"], 16), Server(data["server"])
        if data["v"] == 3:
            self.key = unb64(data["key"], 32)
            self._watch(data)
        self.data, self.server = data, server

    def _watch(self, data: dict) -> None:
        self.items.start(data["id"], data["name"], data["account"], ["words", *(g for g in ("history", "recordings") if data["on"].get(g))], data["was"])

    def _save(self, data: dict) -> None:
        tmp = self.file.with_suffix(".tmp")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(self.file)

    def _enter(self, server: str, name: str, account: bytes, key: bytes, seed: bytes, **more) -> None:
        """This device belongs to this account from now on, whether it's new, joined, or found again with the 12 words. If LibreWispr is closed after the file was written, `Items.start` does the rest the next time."""
        data = {"v": 3, "server": server, "name": name.strip()[:60] or self.data.get("name") or device_name(), "account": b64(account), "key": b64(key), "sign": b64(seed), "id": b64(secrets.token_bytes(16)),
                "on": self.data.get("look") or self.data.get("on", {"history": False, "recordings": False}), "was": self._was(), **{k: v for k, v in more.items() if v}}
        self._save(data)
        self._open(data)
        self._draft = None

    def _was(self) -> list[str]:
        """What this device was called in its accounts so far. In version 0.9 that was its public key."""
        return [*self.data.get("was", []), self.data.get("id") or b64(public(self.seed))] if self.data else []

    def _set(self, **what) -> None:
        self.data = {k: v for k, v in (self.data | what).items() if v is not None}
        self._save(self.data)

    def devices(self) -> list[dict]:
        """What each device says of itself. That's a hint, and no more: every device in the account could write it."""
        return [{"id": r["id"], "name": " ".join(r["name"].split()), "here": r["id"] == self.data["id"], "seen": r["at"]}
                for r in self.items.db.execute("SELECT * FROM devices WHERE at>0 AND name<>'' ORDER BY id<>?, name, id", (self.data["id"],))]

    def switch(self, group: str, on: bool) -> None:
        assert group in GROUPS and group != "words"
        self._set(on={**self.data["on"], group: on})
        self._open(self.data)

    @_sensible
    def move(self, address: str) -> None:
        """The server has a new address."""
        there = Server(check_address(address))
        there.log_in(self.seed, self.account)
        self._set(server=there.address)
        self.server = there

    # --- a new account, and the 12 words ------------------------------------------------------------------------
    @_sensible
    def begin(self, name: str = "", address: str = "", invitation: str = "") -> str:
        """Makes a new account from what is on this device. It may be its first one, or the one that it leaves another one behind for. Returns the 12 words, which aren't kept anywhere.
        Nothing here depends on what the old account holds: if it can't be read, or the server doesn't know it, this goes on. And nothing is deleted here because of it: somebody else may have done that. If it was one of
        the user's own devices, the deletion comes along when that one joins."""
        server, before = Server(check_address(address) if address else self.data["server"]), None
        if self.on:
            try:
                self._in(lambda: self._pull(60, delete=False))
            except Exception as e:  # whatever it is
                if getattr(e, "why", "") != "ended":  # then all was fetched that there is
                    self.notice("The newest changes of your other devices couldn't be fetched before starting over. If something is missing here, they bring it along when they join again")
        if self.data:
            try:
                server.log_in(self.seed, self.account)
                before = {"server": server.address, "account": b64(self.account), "sign": b64(self.seed), "at": int(time.time()), **({"key": b64(self.key)} if self.on else {})}
            except Trouble as e:
                if e.why not in ("unknown", "signature"):
                    raise
        if invitation := as_code(invitation):
            if not INVITATION.fullmatch(invitation):
                raise Trouble("That isn't an invitation. It has 20 letters and digits. Check what you typed", "invitation")
        elif not before:
            raise Trouble(SAYS["invitation"], "invitation")
        account, key, seed, phrase = self._draft = self._draft or (secrets.token_bytes(16), secrets.token_bytes(32), secrets.token_bytes(32), sealed.phrase_of(secrets.token_bytes(16)))
        words = Words(phrase)
        server.call("POST", "/v3/accounts", account + public(seed) + words.public + words.box(account, key) + invitation.encode())
        self._enter(server.address, name, account, key, seed, unwritten=True, before=before)
        return phrase

    @_sensible
    def delete_before(self) -> None:
        """All devices have joined, so nobody needs the account any more that was left behind. It only goes if nothing is left that the new one doesn't have."""
        if (b := self.data["before"]).get("left"):  # there may be room for it now
            self._set(before={k: v for k, v in b.items() if k not in ("after", "all", "left")})
        try:
            self._bring_over(PULL_S)
            b = self.data["before"]
            if "key" in b and (not b.get("all") or b.get("left")):
                raise Trouble(f"The old account still has {in_numbers(b.get('left', {})) or 'things'} that didn't get into the new one. " + ("There's no room for that. Ask whoever runs the server for more" if b.get("left") else "Try again in a minute"))
            server = Server(b["server"])
            server.log_in(unb64(b["sign"], 32), unb64(b["account"], 16))
            server.call("DELETE", "/v3/account")
        except Trouble as e:
            if e.why != "unknown":
                raise
        self._set(before=None)

    @_sensible
    def recover(self, address: str, phrase: str, name: str) -> None:
        """Back in with only the 12 words, on a new device."""
        try:
            words = Words(phrase)
        except Broken as e:
            raise Trouble(str(e)) from None
        server = Server(check_address(address))
        try:
            _, there = server.log_in(words.seed)
        except Trouble as e:
            raise Trouble("No account on that server belongs to these words. Newer ones may have replaced them", e.why) if e.why == "unknown" else e from None
        account, key = words.open(server.call("GET", "/v3/words"))
        if account != there:
            raise Broken("another account")
        server.call("POST", "/v3/devices", public(seed := secrets.token_bytes(32)))
        self._enter(server.address, name, account, key, seed, on={"history": True, "recordings": True}, look=self.data.get("on") or {"history": False, "recordings": False})

    def _switch_as_there(self) -> None:
        """Whoever comes back with the 12 words wants everything that they had. If the account has no history or no recordings, that is as it was before, before anything is sent."""
        if look := self.data.get("look"):
            there = {r["kind"] for r in self.items.db.execute("SELECT DISTINCT kind FROM sync_items WHERE state='here' AND bseen<>'{}'")}
            self._set(look=None, on={g: was or bool(there & {*GROUPS[g]}) for g, was in look.items()})
            self._watch(self.data)

    def _bring_over(self, seconds: float = 60) -> None:
        """The account that was left behind may have things that this device doesn't know, for example history and recordings, if they are off here. They go into the new one as they are."""
        if not (b := self.data.get("before", {})).get("key") or b.get("all"):
            return
        old, account, key, end, more, went = Server(b["server"]), unb64(b["account"], 16), unb64(b["key"], 32), time.monotonic() + seconds, True, Counter()
        try:
            old.log_in(unb64(b["sign"], 32), account)
        except Trouble as e:
            if e.why != "unknown":
                raise
            more = False  # it's gone
        while more:
            if time.monotonic() > end:
                return  # it goes on in the next round
            after, kinds, rows, left = b.get("after", 0), [], [], Counter(b.get("left", {}))
            _, more, there = sealed.read_items(old.call("GET", "/v3/items", after=after), after)
            for id_, _, envelope in there:
                with suppress(Broken):
                    c = sealed.unseal(key, account, id_, envelope)
                    if c.kind != "device" and not self.items.known(id_ := sealed.inside(key, id_)):
                        rows.append((new := sealed.outside(self.key, id_), 0, sealed.seal(self.key, self.account, new, sealed.Item(c.kind, c.data, {self.items.me: 1}))))
                        kinds.append(c.kind if c.data else "")
            if rows:
                numbers = sealed.read_taken(self._in(lambda: self.server.call("POST", "/v3/items", sealed.write_items(rows))), len(rows))
                left.update(k for k, n in zip(kinds, numbers) if n == NO_ROOM and k)
                went.update(k for k, n in zip(kinds, numbers) if n != NO_ROOM and k and k not in self.items.kinds)  # 0: it's there already, perhaps because an answer got lost
            b = {**b, "after": there[-1][1] if there else after, "left": left}
            self._set(before=b)
        self._set(before={**b, "all": True})
        if went:
            self.notice(f"The new account now has {in_numbers(went)} from the old one. That doesn't show up here, because it's switched off on this device")
        if b.get("left"):
            self.notice(f"The new account has no room for what only the old one has: {in_numbers(b['left'])}. Ask whoever runs the server for more, and choose \"All have joined\" then. The old account is deleted after 30 days")

    @_sensible
    def new_words(self, phrase: str) -> None:
        """These take the place of the old ones. Only for words that the user has on paper already: if the answer gets lost, nobody knows which of the two work, and then LibreWispr goes on asking for new ones."""
        words = Words(phrase)
        self._set(unwritten=self.data.get("unwritten") or True)
        try:
            old = [*self.data.get("words", {"old": []})["old"], self._box()]
            self._in(lambda: self.server.call("POST", "/v3/words", words.public + words.box(self.account, self.key)))
        except Trouble as e:
            raise Trouble(f"{e}. Keep the old words as well, and try once more", e.why) from None
        self._set(unwritten=None, words={"old": old, "run": self.items.get("run")})

    def _box(self) -> str:
        """Which box the server has for the 12 words. It says nothing about them."""
        try:
            return b64(sealed.H(self._in(lambda: self.server.call("GET", "/v3/words")))[:9])
        except Trouble as e:
            if e.why != "no words":
                raise
            return ""

    def _look_at_words(self) -> None:
        """A restored backup also has the 12 words from then. If this device has replaced those, whoever found that paper can use it again. The user has to hear that until there are new ones."""
        if (w := self.data.get("words")) and w["run"] != self.items.get("run"):
            back = self._box() in w["old"]
            self._set(words={**w, "run": self.items.get("run")}, **({"unwritten": "back"} if back else {}))

    def written(self) -> None:
        self._set(unwritten=None)

    def stop(self, delete: bool = False) -> None:
        """This device leaves. With delete, everything goes from the server."""
        if self.on and self.items.differ():
            raise Trouble("Choose first between the things that differ on this device. They would be gone otherwise")
        if delete:
            self._in(lambda: self.server.call("DELETE", "/v3/account"))
        elif self.on:
            with suppress(Trouble, Broken):  # leaving has to work without the server too
                self.items.here(0)  # so that it isn't in the list of the others any more
                self._in(lambda: (self._pull(20), self._push()))
        self.forget()

    def forget(self) -> None:
        self.file.unlink(missing_ok=True)
        self.items.stop(self._was())
        self.data, self.server = {}, None

    # --- one round ------------------------------------------------------------------------------------------------
    def _log_in(self) -> None:
        if not self.server.token:
            self.items.server_runs(self.server.log_in(self.seed, self.account)[0])

    def _in(self, ask):
        """Logs in first if that's needed. A server that has started again may have other things than before, so then everything that is asked begins again."""
        for again in (True, True, False):
            self._log_in()
            try:
                return ask()
            except Trouble as e:
                if e.why != "log in" or not again:
                    raise
                self.server.token = b""

    @_sensible
    def round(self) -> None:
        """Fetch what others changed, and send what changed here."""
        self.items.here(int(time.time()))
        self._in(lambda: (self._pull(), self._push()))
        self._look_at_words()
        if not 0 <= time.time() - self.items.last() < 600:
            self.items.set("last", time.time())
        with suppress(Trouble, Broken):  # the next round tries it again
            self._bring_over()

    def _pull(self, seconds: float = PULL_S, delete: bool = True) -> None:
        i, end, joining = self.items, time.monotonic() + seconds, self.items.get("joining")
        more, said = True, []
        while more:
            if time.monotonic() > end:
                raise Trouble(SAYS["slow down"], "slow down")
            after = int(i.get("cursor", 0))
            ended, more, rows = sealed.read_items(self.server.call("GET", "/v3/items", after=after), after)
            opened, styles = [], []
            for there, number, envelope in rows:
                try:
                    c = sealed.unseal(self.key, self.account, there, envelope)
                except Broken:
                    c = None
                # Styles are in the settings, which belong to the interface's thread. Never hold on to the database while waiting for it.
                (styles if c and c.kind == "style" else opened).append((sealed.inside(self.key, there), number, c))
            for all_ in (opened, styles):  # deletions first: somebody may have deleted something and made it again
                all_.sort(key=lambda x: bool(x[2] and x[2].data))
            for at in range(0, len(opened), 100):  # in small steps, so that the app never waits long for the database
                with i:
                    said += [i.take(*x) for x in opened[at:at + 100]]
            said += [i.take(*x) for x in styles]
            if rows:
                with i:
                    i.set("cursor", rows[-1][1])
        older, damaged = said.count("older") + i.seen_all(delete), said.count("damaged")
        if older and not joining:
            self.notice(f"The server went back to an older state, as it does when a backup is restored. This device is putting back {older} thing{'s' * (older != 1)}. If you didn't restore a backup, find out why")
        if damaged:
            self.notice(f"{damaged} thing{'s' * (damaged != 1)} on the server {'were' if damaged != 1 else 'was'} damaged. What this device has of that, it sends again")
        self._switch_as_there()
        if ended:
            raise Trouble(SAYS["ended"], "ended")

    def _push(self) -> None:
        i, had, freed = self.items, sum(self._no_room.values()), False
        if (i.get("cursor", 0), i.get("run")) != self._no_room_at:
            self._no_room, had = {}, 0
        for _ in range(3):  # if others are quicker each time, the next round goes on
            behind = False
            for batch in i.outgoing(lambda id_: sealed.outside(self.key, id_)):
                rows = []
                for id_, there, over, c in batch:
                    if (id_, json.dumps(c.seen)) not in self._no_room:
                        try:
                            rows.append((id_, c, (there, over, sealed.seal(self.key, self.account, there, c))))
                        except Broken:
                            self.notice(f"Something can't be synced. It's longer than {BIGGEST // 1_000_000} MB of text, or has something in it that isn't text")
                            with i:
                                i.sent(id_, None, c)
                if not rows:
                    continue
                numbers = sealed.read_taken(self.server.call("POST", "/v3/items", sealed.write_items([row for *_, row in rows])), len(rows))
                done = [n for n in numbers if 0 < n < NO_ROOM]
                with i:
                    for (id_, c, _), number in zip(rows, numbers):
                        if number == NO_ROOM:
                            self._no_room[id_, json.dumps(c.seen)] = bool(c.data)
                        elif number:
                            i.sent(id_, number, c)
                            freed = freed or not c.data
                    if done == [int(i.get("cursor", 0)) + 1 + n for n in range(len(done))] != []:  # nobody else wrote meanwhile, so there's nothing to fetch
                        i.set("cursor", done[-1])
                behind = behind or 0 in numbers
            if not behind:
                break
            self._pull()
        self._no_room_at = None if freed else (i.get("cursor", 0), i.get("run"))
        if (n := sum(self._no_room.values())) > had:
            self.notice(f"There's no room left on the server for {n} thing{'s' * (n != 1)}. Everything else goes on syncing. Delete long recordings, or ask whoever runs the server for more room")


# --- letting a device in ----------------------------------------------------------------------------------------

COMMIT, THERE, NEW, DEVICE, WELCOME, NO = range(1, 7)  # the notes that they leave each other, as numbered in the document


class Meeting:
    """Both sides of adding a device. Call `look` every second or so until `stage` is "check", compare `number` on both screens, call `yes`, and go
    on looking until it's "done"."""

    def __init__(self, server: Server, room: str, link_key: bytes):
        self.server, self.room, self.link_key, self.secret = server, room, link_key, secrets.token_bytes(32)
        self.public = sealed.sodium.crypto_scalarmult_base(self.secret)
        self.stage, self.agreed, self.between = "waiting", False, None

    @property
    def number(self) -> str:
        return self.between.number if self.between else ""

    def _say(self, which: int, note: bytes = b"") -> None:
        self.server.call("POST", "/v3/room", self.room.encode() + bytes([which]) + note)

    def _notes(self) -> dict[int, bytes]:
        return sealed.read_notes(self.server.call("GET", "/v3/room", code=self.room))

    def yes(self) -> None:
        self.agreed = True

    def no(self) -> None:
        with suppress(Trouble):
            self._say(NO)

    def look(self) -> None:
        try:
            if NO in (notes := self._notes()):
                raise Trouble("Stopped on the other device", "stopped")
            self._look(notes)
        except Broken:
            self.no()
            raise Trouble("The two devices didn't get the same message. Someone may be in between, or the link was for another device. Start again") from None


class LetIn(Meeting):
    """The side of the device that already syncs."""

    def __init__(self, sync: Sync, by_link: bool = True):
        sync.round()  # the account has to have all that is here before somebody else comes, or what they know of it that is older would count
        self.sync, room = sync, "".join(secrets.choice(LETTERS) for _ in range(8))
        sync._in(lambda: sync.server.call("POST", "/v3/rooms", room.encode()))
        super().__init__(sync.server, room, secrets.token_bytes(32) if by_link else b"")
        self.code = f"{room[:4]}-{room[4:]}"
        self.link = f"sotto:join?server={quote(sync.server.address, safe='')}&room={room}&key={b64(self.link_key)}" if by_link else ""

    def _look(self, notes: dict[int, bytes]) -> None:
        if self.stage == "waiting" and COMMIT in notes:
            self.commit = notes[COMMIT]
            self._say(THERE, self.public)
            self.stage = "meeting"
        elif self.stage == "meeting" and NEW in notes:
            if sealed.commitment(notes[NEW]) != self.commit:
                raise Broken("not the key that was promised")
            self.between = sealed.joining(self.secret, self.room, self.public, notes[NEW], self.link_key)
            self.stage = "check"
        elif self.stage == "check" and DEVICE in notes and self.agreed:
            device, = sealed.split(self.between.unlock(True, notes[DEVICE]), 32)
            self.sync._in(lambda: self.server.call("POST", "/v3/devices", device))
            self.welcome = self.between.lock(False, self.sync.account + self.sync.key)
            self.stage = "finishing"
        if self.stage == "finishing":
            self._say(WELCOME, self.welcome)
            self.stage = "done"


class ComeIn(Meeting):
    """The side of the new device. It may have an account already, which it then leaves behind."""

    def __init__(self, sync: Sync, address: str, room: str, name: str, key: str = ""):
        room = as_code(room)
        if not ROOM.fullmatch(room):
            raise Trouble("The code has 8 letters and digits, such as K7QM-2XPD. Check what you typed")
        super().__init__(Server(check_address(address)), room, unb64(key, 32) if key else b"")
        self.sync, self.name, self.seed = sync, name, secrets.token_bytes(32)
        self._say(COMMIT, sealed.commitment(self.public))

    def _look(self, notes: dict[int, bytes]) -> None:
        if self.stage == "waiting" and THERE in notes:
            self.between = sealed.joining(self.secret, self.room, notes[THERE], self.public, self.link_key)
            self._say(NEW, self.public)
            self.stage = "check"
        elif self.stage == "check" and self.agreed:
            self._say(DEVICE, self.between.lock(True, public(self.seed)))
            self.stage = "finishing"
        elif self.stage == "finishing" and WELCOME in notes:
            account, key = sealed.split(self.between.unlock(False, notes[WELCOME]), 16, 32)
            self.server.log_in(self.seed, account)
            self.sync._enter(self.server.address, self.name, account, key, self.seed)
            self.stage = "done"


def device_name() -> str:
    return socket.gethostname().split(".")[0][:60] or "Computer"
