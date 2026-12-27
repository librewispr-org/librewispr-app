"""Writes docs/sync-vectors.json: fixed examples of everything in sotto/sealed.py, of what the server takes, and of the rules in items.py and sync.py, for apps in other languages. Run it only when the format changes."""
import json
from pathlib import Path

from sotto import sealed, sync
from sotto.items import agreed, merge
from sotto.sealed import H, Item, Joining, Words, b64, sodium

OUT = Path(__file__).parents[2] / "docs/sync-vectors.json"


def fixed(name: str, size: int = 32) -> bytes:
    """Bytes that look random and are the same every time. Real keys come from sealed.random."""
    return H(b"sotto test vectors: " + name.encode())[:size]


def u32(n: int) -> bytes:
    return n.to_bytes(4, "big")


def u64(n: int) -> bytes:
    return n.to_bytes(8, "big")


def make() -> dict:
    account, key, id_, other = fixed("account", 16), fixed("content key"), fixed("item", 16), fixed("other item", 16)
    entropy, seed, seed2 = fixed("phrase", 16), fixed("laptop sign"), fixed("phone sign")
    words, count = Words(sealed.phrase_of(entropy)), iter(range(10**6))

    def nonce() -> bytes:
        return fixed(f"nonce {next(count)}", 24)
    box, snippet = words.box(account, key, nonce()), Item("snippet", {"trigger": "my café", "text": "Zoë’s, 12 Quay St\nask for “Sam” ☕", "formatted": 0}, {ME: 2, ALSO: 1})

    def envelope(i: bytes, item: Item) -> dict:
        n = nonce()
        return {"id": b64(i), "nonce": b64(n), "json": sealed.write_item(item).decode(), "envelope": b64(sealed.seal(key, account, i, item, n))}

    def of_size(n: int) -> Item:
        empty = Item("ignored", {"word": ""}, {ME: 1})
        return Item("ignored", {"word": "x" * (n - len(sealed.write_item(empty)))}, {ME: 1})

    def flipped(raw: bytes, at: int) -> bytes:
        return raw[:at] + bytes([raw[at] ^ 1]) + raw[at + 1:]

    def padded(plain: bytes) -> bytes:
        return b"\x03" + sealed.lock(sealed.kdf(key, 1, b"sottosyn"), plain, b"sotto item 3\0" + account + id_, nonce())
    raw = sealed.unb64((env := envelope(id_, snippet))["envelope"])
    text = env["json"].encode() + b"\x80"
    a, b, link = fixed("joining: the device that is in"), fixed("joining: the new device"), fixed("link key")
    pa, pb = sodium.crypto_scalarmult_base(a), sodium.crypto_scalarmult_base(b)

    def joined(by: bytes) -> dict:
        j: Joining = sealed.joining(a, "K7QM2XPD", pa, pb, by)
        return {"link_key": b64(by), "secret": b64(j.secret), "number": j.number, "from_new": b64(j.lock(True, sealed.public(seed2), nonce())), "from_there": b64(j.lock(False, account + key, nonce()))}
    challenge = fixed("challenge")
    sign_up = account + sealed.public(seed) + words.public + box
    item, note = sealed.write_items([(id_, 7, raw)]), b"K7QM2XPD\x01"
    requests = [(to, why, body, fine) for to, all_ in {
        "POST /v3/login": [("fine", sealed.public(seed) + challenge + sealed.login_proof(seed, challenge, "sync.example.com"), True), ("cut short", bytes(127), False), ("too long", bytes(129), False), ("nothing", b"", False)],
        "POST /v3/accounts": [("without an invitation", sign_up, True), ("with one", sign_up + b"0123456789ABCDEFGHJK", True), ("one letter too many", sign_up + b"0123456789ABCDEFGHJKM", False), ("small letters", sign_up + b"0123456789abcdefghjk", False),
                              ("a letter that no code has", sign_up + b"0123456789ABCDEFGHIJ", False), ("bytes that aren't letters", sign_up + bytes(20), False), ("cut short", sign_up[:-1], False), ("nothing", b"", False)],
        "POST /v3/items": [("one item", item, True), ("two", item + sealed.write_items([(other, 0, raw)]), True), ("nothing", b"", False), ("cut short", item[:-1], False), ("one byte more", item + b"\0", False), ("only the beginning of one", item[:27], False),
                           ("another format", item[:28] + b"\x02" + item[29:], False), ("shorter than any envelope", sealed.write_items([(id_, 0, raw[:552])]), False), ("a number that is too high", id_ + u64(1 << 52) + item[24:], False),
                           ("a length that is too high", id_ + u64(7) + u32((1 << 32) - 1) + raw, False), ("a length of nothing", id_ + u64(7) + u32(0), False), ("JSON", b'{"items":[]}', False)],
        "POST /v3/devices": [("fine", sealed.public(seed2), True), ("cut short", bytes(31), False), ("too long", bytes(33), False)],
        "POST /v3/words": [("fine", words.public + box, True), ("cut short", (words.public + box)[:-1], False), ("without a box", words.public, False)],
        "POST /v3/rooms": [("fine", b"K7QM2XPD", True), ("small letters", b"k7qm2xpd", False), ("with a dash", b"K7QM-2XPD", False), ("cut short", b"K7QM2XP", False), ("a letter that no code has", b"K7QM2XPU", False), ("a line break", b"K7QM2XP\n", False)],
        "POST /v3/room": [("fine", note + bytes(32), True), ("an empty one", b"K7QM2XPD\x06", True), ("as long as they get", note + bytes(100), True), ("too long", note + bytes(101), False), ("a note that isn't one of the six", b"K7QM2XPD\x07", False),
                          ("another one", b"K7QM2XPD\x00", False), ("no number", b"K7QM2XPD", False), ("not a code", b"k7qm2xpd\x01", False)],
    }.items() for why, body, fine in all_]
    row = id_ + u64(9) + u32(len(raw)) + raw
    items = [(why, after, body, fine) for why, after, body, fine in (
        ("nothing new", 9, b"\0\0" + u64(9), True), ("one item", 8, b"\0\0" + u64(12) + row, True), ("one item, more to come, and the account has ended", 0, b"\1\1" + u64(12) + row, True), ("two", 0, b"\0\0" + u64(12) + row + other + u64(10) + u32(3) + b"abc", True),
        ("nothing at all", 0, b"", False), ("cut short", 0, (b"\0\0" + u64(12) + row)[:-1], False), ("a number that was there before", 9, b"\0\0" + u64(12) + row, False), ("a number higher than the newest", 0, b"\0\0" + u64(8) + row, False),
        ("the same number twice", 0, b"\0\0" + u64(12) + row + row, False), ("more, but nothing", 0, b"\0\1" + u64(12), False), ("neither yes nor no", 0, b"\2\0" + u64(12), False), ("a number that is too high", 0, b"\0\0" + u64(1 << 52) + id_ + u64(1 << 52) + u32(0), False),
        ("a length that is too high", 0, b"\0\0" + u64(12) + id_ + u64(9) + u32(99) + raw, False), ("a web page", 0, b"<html><body>Welcome to nginx", False))]
    return {
        "about": "Examples for docs/sync-protocol.md. Bytes are base64url without padding. These keys are public: never use them for anything real.",
        "hash": [{"in": b64(b"sotto"), "out": b64(H(b"sotto"))}, {"in": b64(b"sotto"), "key": b64(link), "out": b64(H(b"sotto", link))}],
        "kdf": [{"key": b64(key), "n": n, "label": label, "out": b64(sealed.kdf(key, n, label.encode()))} for n, label in ((1, "sottosyn"), (1, "sottorec"), (3, "sottorec"), (3, "sottojoi"))],
        "account": b64(account), "key": b64(key),
        "words": {"entropy": b64(entropy), "phrase": sealed.phrase_of(entropy), "seed": b64(words.seed), "public": b64(words.public), "box": b64(box)},
        "words_refused": ["abandon " * 12, "abandon " * 11 + "abuot", "abandon " * 11],
        "padding": [[n, sealed.padded_size(n)] for n in (0, 1, 511, 512, 513, 1000, 1025, 5000, 65537, 1234567, 2_000_000)],
        "envelopes": [env, *(envelope(i, x) for i, x in ((other, Item("word", None, {ALSO: 1})), (other, Item("snippet", {"trigger": "long", "text": "word " * 150, "formatted": 1}, {ALSO: 2})), *((id_, of_size(n)) for n in (510, 511, 512, 543, 544))))],
        "outer_ids": [{"id": b64(i), "outer": b64(sealed.outside(k, i)), "key": b64(k)} for i, k in ((id_, key), (other, key), (id_, fixed("the content key of a new account")), (bytes(16), key))],
        "refused": [{"why": why, "id": b64(i), "envelope": b64(e)} for why, i, e in (
            ("one bit changed", id_, flipped(raw, 40)), ("under another id", other, raw), ("cut short", id_, raw[:-1]), ("another format", id_, flipped(raw, 0)), ("nothing in it", id_, raw[:41]),
            ("padded with less", id_, padded(text.ljust(400, b"\0"))), ("padded with more", id_, padded(text.ljust(1024, b"\0"))), ("padded with something else", id_, padded(text.ljust(512, b"\1"))), ("without an end", id_, padded(text[:-1].ljust(512, b"\0"))))],
        "items": [{"why": why, "json": x if type(x) is str else json.dumps(x, separators=(",", ":")), "fine": fine} for why, x, fine in forms()],
        "seen": [{"here": h, "there": t, "is": x} for h, t, x in (
            ({}, {ALSO: 1}, "newer"), ({ALSO: 1}, {ALSO: 1}, "the same"), ({ALSO: 1}, {ALSO: 1, ME: 2}, "newer"), ({ALSO: 2, ME: 1}, {ALSO: 1, ME: 1}, "older"), ({ALSO: 2}, {ALSO: 1, ME: 1}, "both"))],
        "login": {"seed": b64(seed), "public": b64(sealed.public(seed)), "challenge": b64(challenge), "host": "sync.example.com", "sig": b64(sealed.login_proof(seed, challenge, "sync.example.com"))},
        "requests": [{"to": to, "why": why, "body": b64(body), "fine": fine} for to, why, body, fine in requests],
        "answers": {"items": [{"why": why, "after": after, "body": b64(body), "fine": fine} for why, after, body, fine in items],
                    "taken": [{"why": why, "of": n, "body": b64(body), "fine": fine} for why, n, body, fine in (
                        ("two", 2, u64(5) + u64(0), True), ("no room", 1, u64((1 << 64) - 1), True), ("one is missing", 2, u64(5), False), ("one too many", 1, u64(5) * 2, False), ("cut short", 1, u64(5)[:-1], False), ("a number that is too high", 1, u64(1 << 52), False))],
                    "room": [{"why": why, "body": b64(body), "fine": fine} for why, body, fine in (
                        ("nobody there yet", b"", True), ("two notes", b"\1\x20" + bytes(32) + b"\6\0", True), ("a note that isn't one of the six", b"\7\0", False), ("the same one twice", b"\6\0\6\0", False), ("cut short", b"\1\x20" + bytes(31), False),
                        ("no length", b"\1", False), ("too long", b"\1\x65" + bytes(101), False))]},
        "joining": {"code": "K7QM2XPD", "there_secret": b64(a), "there": b64(pa), "new_secret": b64(b), "new": b64(pb), "commit": b64(sealed.commitment(pb)), "device": b64(sealed.public(seed2)), "hands": b64(account + key),
                    "link": joined(link), "typed": joined(b"")},
        "codes": [{"typed": t, "code": sync.as_code(t)} for t in ("K7QM2XPD", "k7qm-2xpd", " k7qm 2xpd ", "kOqm-lxpi")],
        "codes_refused": ["ABCDEFGH'; touch x; '", "ABCDEFGH&key=AAAA", "ABCDEFG", "ABCDEFGHJ", "abcdefgh", "ABCDEFGU", "ABCD-EFG", "ABCDEFG\n", ""],
        "links": {"good": GOOD_LINK.replace("KEY", b64(link)), "wrong": [x.replace("KEY", b64(link)) for x in WRONG_LINKS]},
        "numbers": [{"secret": b64(s), "number": Joining(s).number} for s in map(fixed, ("number 1", "number 2", small_number()))],
        "addresses": {"good": {x: sync.check_address(x) for x in GOOD}, "wrong": WRONG},
        "login_hosts": [{"address": x, "host": sync._host(x)} for x in ("https://sync.example.com", "https://Sync.Example.COM:8443/sotto", "http://192.168.1.5:8000", "http://[fd00::1]:8000", "https://müller.example")],
        "merges": [merged(*c) for c in CASES],
    }


ME, ALSO = "rJfFDzvT", "qAjb-1Fo"


def small_number() -> str:
    return next(n for n in (f"number {i}" for i in range(3, 10**6)) if Joining(fixed(n)).number.startswith("00"))


def forms() -> list[tuple]:
    """Something of each kind, and everything that can be wrong with it."""
    seen = {ME: 1}
    device = {"id": "aB3_-x", "name": "Laptop", "at": 1766570000}
    good = {"word": WORD, "heard": HEARD | {"n": -2}, "ignored": {"word": "colour"}, "habit": {"said": "number <1>", "typed": "#<1>", "kinds": ["chat", "work"], "fixed": 3}, "unwanted": {"said": "(earlier dictations)", "typed": ""},
            "snippet": {"trigger": "a", "text": "", "formatted": None}, "style": STYLE, "history": SAID, "note": NOTE | {"slides": [[1, 5.5, "Slide", 1766570005.5]]}, "speakers": PEOPLE, "device": device}
    out = [(f"a {k}", {"kind": k, "data": d, "seen": seen}, True) for k, d in good.items()]
    for k, d in good.items():
        f = next(iter(d))
        out += [(f"{k}: {f} is missing", {"kind": k, "data": {x: v for x, v in d.items() if x != f}, "seen": seen}, False), (f"{k}: a field that nobody knows", {"kind": k, "data": d | {"more": 1}, "seen": seen}, False)]
        out += [(f"{k}: {x} is null", {"kind": k, "data": d | {x: None}, "seen": seen}, x == "formatted") for x in d]
    for k, change in (("word", {"word": ""}), ("word", {"word": "two\nlines"}), ("word", {"source": "me"}), ("word", {"uses": -1}), ("word", {"uses": 1.0}), ("word", {"uses": True}), ("word", {"uses": 1 << 53}), ("word", {"near": {"a": "1"}}), ("word", {"near": []}), ("word", {"near": {f"{n}": 1 for n in range(1001)}}), ("habit", {"kinds": ["a"] * 1001}),
                      ("heard", {"n": 0.5}), ("heard", {"heard": "a\nb"}), ("habit", {"kinds": "chat"}), ("habit", {"kinds": [1]}), ("snippet", {"trigger": 5}), ("snippet", {"text": "\ud800"}), ("snippet", {"text": "a\0b"}), ("snippet", {"text": ["a"]}), ("snippet", {"formatted": 2}), ("snippet", {"formatted": True}),
                      ("history", {"ts": -1}), ("history", {"ts": 1e300}), ("history", {"ts": "1"}), ("history", {"polished": 2}), ("history", {"device": ""}), ("history", {"device": "a b"}), ("history", {"device": "x" * 65}), ("note", {"private": True}),
                      ("note", {"parts": [[0, 0.0, "", "Hello"]]}), ("note", {"parts": [[1, 0.0, "", "a", 0], [1, 0.0, "", "b", 0]]}), ("note", {"parts": [[1, 0.0, "", "a", 0], [0, 0.0, "", "b", 0]]}), ("note", {"slides": [["1", 0.0, "a", 0]]}), ("note", {"seconds": 1e10}),
                      ("speakers", {"voices": {"0": "s1"}}), ("speakers", {"names": {"s1": 5}}), ("device", {"id": "x\n"}), ("device", {"name": ""}), ("device", {"name": "x" * 61}), ("device", {"at": 1e12})):
        out.append((f"{k}: {next(iter(change))} is {next(iter(change.values()))!r:.40}", {"kind": k, "data": good[k] | change, "seen": seen}, False))
    s, d = {"trigger": "a", "text": "b", "formatted": 1}, '"data":{"trigger":"a","text":"b","formatted":1}'
    whole = f'{{"kind":"snippet",{d},"seen":{{"{ME}":1}}}}'
    out += [("deleted", {"kind": "snippet", "gone": True, "seen": seen}, True), ("a kind that nobody knows yet", {"kind": "later", "data": {"x": [1]}, "seen": seen}, True), ("deleted, of a kind that nobody knows yet", {"kind": "later", "gone": True, "seen": seen}, True),
            ("with room around it", whole.replace(":", " : "), True), ("numbers without a point", {"kind": "history", "data": SAID | {"ts": 5, "speech_s": 1}, "seen": seen}, True), ("changed on a hundred devices", {"kind": "snippet", "data": s, "seen": {f"{n:08}": 1 for n in range(100)}}, True),
            ("not quite deleted", {"kind": "snippet", "gone": False, "seen": seen}, False), ("deleted, 1", {"kind": "snippet", "gone": 1, "seen": seen}, False), ("deleted, and here", {"kind": "snippet", "gone": True, "data": s, "seen": seen}, False),
            ("no data, and not deleted either", {"kind": "snippet", "seen": seen}, False), ("no kind", {"data": s, "seen": seen}, False), ("a kind that isn't a word", {"kind": "Snippet", "data": s, "seen": seen}, False), ("a kind that isn't text", {"kind": "\ud800", "data": s, "seen": seen}, False),
            ("a kind that is a list", {"kind": ["snippet"], "data": s, "seen": seen}, False), ("data that isn't an object", {"kind": "later", "data": [], "seen": seen}, False), ("something else as well", {"kind": "snippet", "data": s, "seen": seen, "v": 1}, False),
            ("no seen", {"kind": "snippet", "data": s}, False), ("nobody's", {"kind": "snippet", "data": s, "seen": {}}, False), ("seen isn't numbers", {"kind": "snippet", "data": s, "seen": {ME: "1"}}, False), ("seen is a list", {"kind": "snippet", "data": s, "seen": [ME]}, False),
            ("seen is 0", {"kind": "snippet", "data": s, "seen": {ME: 0}}, False), ("seen is below zero", {"kind": "snippet", "data": s, "seen": {ME: -1}}, False), ("seen is a fraction", {"kind": "snippet", "data": s, "seen": {ME: 1.5}}, False), ("seen is too high", {"kind": "snippet", "data": s, "seen": {ME: 1 << 32}}, False),
            ("a name that is too short", {"kind": "snippet", "data": s, "seen": {"abc": 1}}, False), ("a name with other letters", {"kind": "snippet", "data": s, "seen": {"abcdéfgh": 1}}, False), ("changed on too many devices", {"kind": "snippet", "data": s, "seen": {f"{n:08}": 1 for n in range(101)}}, False),
            ("a field twice", whole.replace('"text":"b"', '"text":"b","text":"c"'), False), ("the kind twice", whole.replace("{", '{"kind":"word",', 1), False), ("NaN", whole.replace('"b"', "NaN"), False), ("a list", "[]", False), ("null", "null", False), ("text", '"snippet"', False),
            ("cut short", whole[:-1], False), ("something after it", whole + "{}", False), ("nothing", "", False), ("very deep", "[" * 5000, False)]
    return out


GOOD = [" sync.example.com/ ", "https://home.example.com:8443/sotto/", "https://müller.example", "http://192.168.1.5:8000", "http://10.0.0.7", "http://172.16.3.4", "http://169.254.1.2", "http://100.90.1.2:8000", "http://127.0.0.1:8000",
        "http://localhost:8000", "http://box.local", "http://box.localhost", "http://[fd00::1]:8000", "http://[fe80::1]", "http://[::1]:8000",
        "192.168.1.5:8000", "box.local:8000", "localhost:8000", "100.90.1.2", "[fd00::1]:8000", "8.8.8.8", "https://192.168.1.5"]
WRONG = ["http://sync.example.com", "http://box", "http://8.8.8.8", "http://172.32.0.1", "http://100.128.0.1", "http://[2001:4860:4860::8888]", "http://box.local.example.com", "ftp://x", "", "https://", "http://a b",
         "https://me:pw@x.com", "http://[2002:808:808::1]", "http://203.0.113.9", "http://240.1.1.1", "http://0.0.0.0", "http://[2001:db8::1]", "http://[::ffff:192.168.1.5]", "https://x:99999999", "https://x.com/?a=b"]

GOOD_LINK = "sotto:join?server=https%3A%2F%2Fsync.example.com&room=K7QM2XPD&key=KEY"
WRONG_LINKS = [GOOD_LINK + "&key=KEY", GOOD_LINK.replace("room=", "room=AAAAAAAA&room="), GOOD_LINK.replace("&key=KEY", ""), GOOD_LINK + "A", GOOD_LINK.replace("XPD", "XPD%27"), GOOD_LINK.replace("&room=K7QM2XPD", "")]

# Two devices changed the same thing. base: what both last had, None if they never agreed on anything. Then what is here, and what comes from the server.
WORD = {"word": "Qwen", "sounds": "quen", "source": "used", "uses": 5, "near": {"model": 3}}
HEARD = {"heard": "clothe", "typed": "Claude", "n": 1}
STYLE = {"category": "chat", "style": "casual", "note": ""}
NOTE = {"started": 1766570000.25, "title": "Call", "seconds": 60.0, "kind": "meeting", "written": "", "private": 0, "parts": [[0, 0.0, "", "Hello", 0.0]], "slides": [], "device": "A"}
SAID = {"ts": 1766570000.25, "raw": "hello", "text": "Hello", "app": "", "words": 1, "speech_s": 1.0, "latency_ms": 5, "polished": 1, "folder": "", "device": "A"}
PEOPLE = {"started": 1.5, "voices": [[0, "s1"], [1, "s2"]], "names": {}, "device": "A"}
CASES = [
    ("only the other side changed it", "snippet", {"trigger": "sig", "text": "Best", "formatted": None}, {}, {"text": "Cheers"}),
    ("only this side changed it", "snippet", {"trigger": "sig", "text": "Best", "formatted": None}, {"text": "Regards", "formatted": 1}, {}),
    ("both changed a snippet", "snippet", {"trigger": "sig", "text": "Best", "formatted": 1}, {"text": "Regards"}, {"text": "Cheers", "formatted": 0}),
    ("both have the snippet, and nobody was asked in one of them whether it's formatted", "snippet", None, {"trigger": "sig", "text": "*Best*", "formatted": 1}, {"trigger": "sig", "text": "*Best*", "formatted": None}),
    ("both changed how it's misheard, and used it", "word", WORD, {"sounds": "quen, kwen", "uses": 7, "near": {"model": 4, "slow": 1}}, {"sounds": "queen, quen", "uses": 6, "near": {"model": 3, "fast": 2}}),
    ("one has deleted the history that near comes from", "word", WORD, {"near": {}}, {"uses": 6, "near": {"model": 4}}),
    ("only the 30 largest counts of near are kept", "word", WORD, {"near": {f"w{n:02}": n for n in range(1, 21)}}, {"near": {f"v{n:02}": n for n in range(1, 21)}}),
    ("both added the same word", "word", None, {**WORD, "uses": 2}, {**WORD, "uses": 9, "source": "you", "sounds": ""}),
    ("a correction that was undone here", "heard", HEARD, {"n": -1}, {"n": 2}),
    ("both learned the same correction before they met", "heard", None, {**HEARD, "n": -2}, HEARD),
    ("wishes for a style", "style", STYLE, {"style": "formal", "note": "Lower case"}, {"style": "very_casual", "note": "No emoji"}),
    ("one wish has the other in it", "style", STYLE, {"note": "No emoji"}, {"note": "No emoji, and short"}),
    ("a dictation that was corrected on both", "history", SAID, {"text": "Hallo"}, {"text": "Hello there"}),
    ("title, notes and private", "note", NOTE, {"title": "Salaries", "private": 1, "written": "A"}, {"title": "Budget", "written": "B"}),
    ("private was on, and the other side switched it off", "note", {**NOTE, "private": 1}, {}, {"private": 0}),
    ("neither knew of the other, and one says private", "note", None, {**NOTE, "private": 1}, {**NOTE, "title": "Budget"}),
    ("names of the same speaker", "speakers", PEOPLE, {"names": {"s1": "Dana", "s2": "Priya"}}, {"names": {"s1": "Dan"}}),
    ("parts of a recording", "note", NOTE, {"parts": [[0, 0.0, "", "Hello", 0.0], [2, 9.0, "", "Here", 0.0]]}, {"parts": [[0, 0.0, "", "Hello!", 0.0], [1, 5.0, "", "There", 0.0]]}),
]


def merged(what: str, kind: str, base: dict | None, here: dict, there: dict) -> dict:
    here, there = {**(base or {}), **here}, {**(base or {}), **there}
    becomes, beside = merge(kind, agreed(base or {}), here, there)
    return {"what": what, "kind": kind, "base": base, "here": here, "there": there, "becomes": becomes, "beside": beside}


if __name__ == "__main__":
    OUT.write_text(json.dumps(make(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(OUT, OUT.stat().st_size)
