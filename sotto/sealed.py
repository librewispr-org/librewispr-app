"""All of the cryptography behind sync, and the one exact form of everything that is sent, in one place.

It only puts together what libsodium offers. docs/sync-protocol.md says why, and what it does and doesn't protect. docs/sync-vectors.json has fixed
examples for apps in other languages. Nothing here talks to the network or the database, and nothing should be changed without changing those two."""
from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from nacl import bindings as sodium
from nacl.exceptions import CryptoError
from nacl.utils import random

SMALLEST = 512       # envelopes hold at least this much, so that short things all look the same
BIGGEST = 2_000_000  # and at most this
TOP = 1 << 52        # whole numbers stay below this
MOST = 1 << 32       # and those that count the changes of one thing below this
NAMES = 100          # so many devices may have changed one thing
NO_ROOM = (1 << 64) - 1
TRUST = ("used", "notes", "fixed", "you")  # where a word came from


class Broken(Exception):
    """Something isn't what it claims to be: damaged, or made by someone who doesn't have the key."""


# --- small tools ------------------------------------------------------------------------------------------

def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64(s: object, size: int | None = None) -> bytes:
    """Accepts only what b64() would have written, so that there's one way to write everything."""
    try:
        raw = base64.b64decode(s + "=" * (-len(s) % 4), altchars=b"-_", validate=True)
    except (ValueError, TypeError):
        raise Broken("not base64url") from None
    if b64(raw) != s or size is not None and len(raw) != size:
        raise Broken("not the right size")
    return raw


def H(raw: bytes, key: bytes = b"") -> bytes:
    return hashlib.blake2b(raw, digest_size=32, key=key).digest()


def kdf(key: bytes, n: int, label: bytes) -> bytes:
    """crypto_kdf_derive_from_key, which PyNaCl doesn't have. It's BLAKE2b with the number as salt and the label as personalisation."""
    assert len(key) == 32 and len(label) == 8
    return hashlib.blake2b(b"", digest_size=32, key=key, salt=n.to_bytes(8, "little") + bytes(8), person=label + bytes(8)).digest()


def dumps(o: object) -> bytes:
    return json.dumps(o, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "surrogatepass")


def loads(raw: bytes) -> object:
    """JSON that says everything once."""
    def once(pairs: list) -> dict:
        if len(got := dict(pairs)) != len(pairs):
            raise Broken("the same field twice")
        return got

    def nonsense(name: str):
        raise Broken(f"{name} isn't a number")
    try:
        return json.loads(raw.decode(), object_pairs_hook=once, parse_constant=nonsense)
    except (ValueError, RecursionError):
        raise Broken("not JSON") from None


def lock(key: bytes, plain: bytes, bound: bytes, nonce: bytes | None = None) -> bytes:
    nonce = nonce or random(24)
    return nonce + sodium.crypto_aead_xchacha20poly1305_ietf_encrypt(plain, bound, nonce, key)


def unlock(key: bytes, locked: bytes, bound: bytes) -> bytes:
    if len(locked) < 24 + 16:
        raise Broken("too short")
    try:
        return sodium.crypto_aead_xchacha20poly1305_ietf_decrypt(locked[24:], bound, locked[:24], key)
    except CryptoError:
        raise Broken("doesn't open") from None


def split(raw: bytes, *sizes: int) -> list[bytes]:
    """Pieces of exactly these lengths."""
    if len(raw) != sum(sizes):
        raise Broken("not the right length")
    return [raw[(at := sum(sizes[:n])):at + size] for n, size in enumerate(sizes)]


# --- keys -------------------------------------------------------------------------------------------------

def public(seed: bytes) -> bytes:
    """What the server knows a device or the 12 words by."""
    return sodium.crypto_sign_seed_keypair(seed)[0]


def login_proof(seed: bytes, challenge: bytes, host: str) -> bytes:
    return sodium.crypto_sign(b"sotto login 1\0" + challenge + host.lower().encode(), sodium.crypto_sign_seed_keypair(seed)[1])[:64]


@lru_cache(maxsize=1)
def _words() -> list[str]:
    return (Path(__file__).parent / "data/bip39-en.txt").read_text(encoding="ascii").split()


def phrase_of(entropy: bytes) -> str:
    """16 bytes as 12 words. The last word also holds a check, so that a slip of the pen is noticed."""
    bits = int.from_bytes(entropy, "big") << 4 | hashlib.sha256(entropy).digest()[0] >> 4
    return " ".join(_words()[bits >> 11 * i & 2047] for i in reversed(range(12)))


def entropy_of(phrase: str) -> bytes:
    known, words = _words(), phrase.lower().split()
    if len(words) != 12:
        raise Broken(f"There are 12 words. This has {len(words)}")
    bits = 0
    for w in words:
        if w not in known:
            raise Broken(f"\"{w[:20]}\" isn't one of the words. Check the spelling")
        bits = bits << 11 | known.index(w)
    entropy = (bits >> 4).to_bytes(16, "big")
    if phrase_of(entropy).split() != words:
        raise Broken("These words don't belong together. Check their order, and that none was misread")
    return entropy


class Words:
    """What the 12 words are worth: a pair of keys to log in with, and a key for the box that the server keeps for them."""

    def __init__(self, phrase: str):
        master = H(b"sotto recovery 1\0" + entropy_of(phrase))
        self.seed, self._key = kdf(master, 1, b"sottorec"), kdf(master, 3, b"sottorec")
        self.public = public(self.seed)

    def box(self, account: bytes, key: bytes, nonce: bytes | None = None) -> bytes:
        return lock(self._key, account + key, b"sotto words 3\0" + self.public, nonce)

    def open(self, box: bytes) -> list[bytes]:
        """The account and its content key."""
        return split(unlock(self._key, box, b"sotto words 3\0" + self.public), 16, 32)


# --- items ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Item:
    """One thing as it is sent. data: None if it was deleted. seen: how many changes of each device are in it."""
    kind: str
    data: dict | None
    seen: dict[str, int]


def outside(key: bytes, id_: bytes, rounds: tuple = (1, 2, 3, 4)) -> bytes:
    """The id under which the server knows a thing. In each account it's another one, so whoever knows it from an account that was left behind doesn't recognise it.
    This is a Feistel cipher: 16 bytes become 16 others, and `inside` gets the first ones back."""
    a, b, key = id_[:8], id_[8:], kdf(key, 2, b"sottosyn")
    for n in rounds:
        a, b = b, bytes(x ^ y for x, y in zip(a, H(bytes([n]) + b, key)))
    return b + a


def inside(key: bytes, id_: bytes) -> bytes:
    return outside(key, id_, (4, 3, 2, 1))


_ODD = re.compile("[\0\ud800-\udfff]")  # what isn't text, or what the database would cut it off at


def _text(v) -> bool:
    return type(v) is str and not _ODD.search(v)


def _line(v) -> bool:
    return _text(v) and v != "" and "\n" not in v


def _id(v) -> bool:
    return type(v) is str and bool(re.fullmatch(r"[\w-]{1,64}", v, re.A))


def _whole(low: int, high: int):
    return lambda v: type(v) is int and low <= v <= high


def _number(low: float, high: float):
    return lambda v: type(v) in (int, float) and low <= v <= high


def _list(*form):
    """Of texts, or of rows with these fields, the first of which rises."""
    if len(form) == 1:
        return lambda v: type(v) is list and len(v) <= 1000 and all(map(form[0], v))
    return lambda v: type(v) is list and all(type(r) is list and len(r) == len(form) and all(f(x) for f, x in zip(form, r)) for r in v) and all(a[0] < b[0] for a, b in zip(v, v[1:]))


def _map(form):
    return lambda v: type(v) is dict and len(v) <= 1000 and all(_text(k) and form(x) for k, x in v.items())


_count, _yes, _time, _seconds = _whole(0, TOP), _whole(0, 1), _number(0, 32e9), _number(-1e9, 1e9)
FORMS = {
    "word": {"word": _line, "sounds": _text, "source": lambda v: v in TRUST, "uses": _count, "near": _map(_count)},
    "heard": {"heard": _line, "typed": _text, "n": _whole(-TOP, TOP)}, "ignored": {"word": _text},
    "habit": {"said": _line, "typed": _text, "kinds": _list(_text), "fixed": _count}, "unwanted": {"said": _line, "typed": _text},
    "snippet": {"trigger": _text, "text": _text, "formatted": lambda v: v is None or _yes(v)}, "style": {"category": _line, "style": _text, "note": _text},
    "history": {"ts": _time, "raw": _text, "text": _text, "app": _text, "folder": _text, "words": _count, "latency_ms": _count, "speech_s": _seconds, "polished": _yes, "device": _id},
    "note": {"started": _time, "title": _text, "kind": _text, "written": _text, "seconds": _seconds, "private": _yes, "device": _id,
             "parts": _list(_count, _seconds, _text, _text, _time), "slides": _list(_count, _seconds, _text, _time)},
    "speakers": {"started": _time, "voices": _list(_count, _text), "names": _map(_text), "device": _id},
    "device": {"id": _id, "name": lambda v: _line(v) and len(v) <= 60, "at": _time}}


def read_item(raw: bytes) -> Item:
    """The only way for something from elsewhere to get in. It raises unless everything is exactly as the document says, so nothing after this has to look again.
    Something of a kind that this version doesn't know comes without a promise about `data`."""
    o = loads(raw)
    if type(o) is not dict or o.keys() not in ({"kind", "data", "seen"}, {"kind", "gone", "seen"}):
        raise Broken("not an item")
    kind, data, seen, form = o["kind"], o.get("data"), o["seen"], None
    if type(kind) is not str or not re.fullmatch("[a-z]{1,20}", kind) or (type(data) is not dict if "data" in o else o["gone"] is not True):
        raise Broken("not an item")
    if type(seen) is not dict or not 1 <= len(seen) <= NAMES or not all(re.fullmatch(r"[\w-]{8}", d, re.A) and type(n) is int and 0 < n < MOST for d, n in seen.items()):
        raise Broken("its numbers make no sense")
    if data is not None and (form := FORMS.get(kind)) and (data.keys() != form.keys() or not all(fits(data[f]) for f, fits in form.items())):
        raise Broken(f"not a {kind}")
    return Item(kind, data, seen)


def write_item(item: Item) -> bytes:
    raw = dumps({"kind": item.kind, **({"gone": True} if item.data is None else {"data": item.data}), "seen": item.seen})
    if len(raw) >= BIGGEST:
        raise Broken("too big to sync")
    read_item(raw)  # what nobody else would take isn't sent
    return raw


def padded_size(n: int) -> int:
    """How long something of n bytes is made. Above the smallest size this is Padmé: at most 12% more."""
    if n <= SMALLEST:
        return SMALLEST
    e = n.bit_length() - 1
    low = (1 << e - e.bit_length()) - 1
    return n + low & ~low


def seal(key: bytes, account: bytes, id_: bytes, item: Item, nonce: bytes | None = None) -> bytes:
    plain = write_item(item) + b"\x80"
    return b"\x03" + lock(kdf(key, 1, b"sottosyn"), plain.ljust(padded_size(len(plain)), b"\0"), b"sotto item 3\0" + account + id_, nonce)


def unseal(key: bytes, account: bytes, id_: bytes, envelope: bytes) -> Item:
    if envelope[:1] != b"\x03":
        raise Broken("an envelope of a kind that this version doesn't know")
    whole = unlock(kdf(key, 1, b"sottosyn"), envelope[1:], b"sotto item 3\0" + account + id_)
    plain = whole.rstrip(b"\0")
    if plain[-1:] != b"\x80" or len(whole) != padded_size(len(plain)) or len(plain) > BIGGEST:
        raise Broken("badly padded")
    return read_item(plain[:-1])


# --- what the server is told, and what it answers ---------------------------------------------------------------

def read_items(raw: bytes, after: int) -> tuple[bool, bool, list[tuple[bytes, int, bytes]]]:
    """Has the account ended, is there more to fetch, and (id, number, envelope) of what has changed after that number."""
    if len(raw) < 10 or raw[0] > 1 or raw[1] > 1:
        raise Broken("not a list of items")
    newest, at, rows = int.from_bytes(raw[2:10], "big"), 10, []
    while at < len(raw):
        number, size = int.from_bytes(raw[at + 16:at + 24], "big"), int.from_bytes(raw[at + 24:at + 28], "big")
        if at + 28 + size > len(raw) or not after < number <= newest < TOP:  # in order, so that a server can't keep us going round in circles
            raise Broken("an item that doesn't fit")
        rows.append((raw[at:at + 16], number, raw[at + 28:at + 28 + size]))
        at, after = at + 28 + size, number
    if raw[1] and not rows:
        raise Broken("more, but nothing")
    return bool(raw[0]), bool(raw[1]), rows


def write_items(rows: list[tuple[bytes, int, bytes]]) -> bytes:
    """(id, the number of what it replaces, envelope)"""
    return b"".join(id_ + over.to_bytes(8, "big") + len(envelope).to_bytes(4, "big") + envelope for id_, over, envelope in rows)


def read_taken(raw: bytes, count: int) -> list[int]:
    """The new number of each, 0 if something else is there now, or NO_ROOM."""
    numbers = [int.from_bytes(n, "big") for n in split(raw, *[8] * count)] if len(raw) == 8 * count else [-1]
    if any(not (0 <= n < TOP or n == NO_ROOM) for n in numbers):
        raise Broken("not what was asked for")
    return numbers


def read_notes(raw: bytes) -> dict[int, bytes]:
    """What was left in a room, by its number in the document."""
    at, notes = 0, {}
    while at < len(raw):
        which, note = raw[at], raw[at + 2:at + 2 + (raw[at + 1] if at + 1 < len(raw) else 256)]
        if not 1 <= which <= 6 or which in notes or at + 1 >= len(raw) or len(note) != raw[at + 1] or len(note) > 100:
            raise Broken("not a note")
        notes[which] = note
        at += 2 + len(note)
    return notes


# --- letting a device in ------------------------------------------------------------------------------------

def commitment(key: bytes) -> bytes:
    return H(b"sotto join commit 1\0" + key)


@dataclass(frozen=True)
class Joining:
    """What two devices share once they have swapped keys. If someone sits in between, their numbers differ."""
    secret: bytes

    @property
    def number(self) -> str:
        return f"{int.from_bytes(kdf(self.secret, 1, b'sottojoi')[:8], 'big') % 1_000_000:06}"

    def lock(self, from_new: bool, note: bytes, nonce: bytes | None = None) -> bytes:
        return lock(kdf(self.secret, 2 if from_new else 3, b"sottojoi"), note, b"sotto join message 3\0", nonce)

    def unlock(self, from_new: bool, locked: bytes) -> bytes:
        return unlock(kdf(self.secret, 2 if from_new else 3, b"sottojoi"), locked, b"sotto join message 3\0")


def joining(mine: bytes, room: str, there: bytes, new: bytes, link_key: bytes = b"") -> Joining:
    """mine: this side's secret. there, new: the public keys of the device that is already in, and of the new one."""
    if len(there) != 32 or len(new) != 32:  # libsodium reads 32 bytes, however many there are
        raise Broken("not a key")
    other = new if sodium.crypto_scalarmult_base(mine) == there else there
    try:
        shared = sodium.crypto_scalarmult(mine, other)
    except CryptoError:
        raise Broken("not a key") from None
    return Joining(H(b"sotto join 1\0" + room.encode() + there + new + shared, link_key))
