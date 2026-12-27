"""Leaving an account behind, and joining the new one with things on it. Whatever state the old one is in, whoever else is in it, and whatever the server says."""
import json
import os
import random
import sqlite3
import threading
import time

import pytest

from sotto import sealed, sync
from sotto.sealed import Item, b64
from sotto.sync import LetIn, Trouble, read_link
from syncing import Device, Line, first, let_in, settle


@pytest.fixture
def line(tmp_path, monkeypatch):
    """A server without limits, and somebody on the way to it."""
    x = Line(tmp_path / "server")
    monkeypatch.setattr(sync.Server, "call", lambda self, *a, **k: x.call(self, *a, **k))
    return x


@pytest.fixture
def three(tmp_path, line):
    """A laptop, a tablet and a stolen phone, which all have the same."""
    laptop, tablet, stolen = first(tmp_path, line), Device(tmp_path, "Tablet"), Device(tmp_path, "Stolen")
    let_in(laptop, tablet)
    let_in(laptop, stolen)
    for d in (laptop, tablet, stolen):
        for g in ("history", "recordings"):
            d.sync.switch(g, True)
    laptop.store.add_word("Priyanka", "pre anchor")
    laptop.store.add_snippet("iban", "DE00 mine")
    laptop.store.add_snippet("old", "gone soon")
    laptop.config.update({"style_notes": {"chat": "No emoji"}})
    laptop.say("Said on the laptop")
    tablet.say("Said on the tablet")
    stolen.say("Said on the phone")
    record(tablet, "Meeting")
    settle(laptop, tablet, stolen)
    laptop.store.delete_snippet(next(s["id"] for s in laptop.store.snippets() if s["trigger"] == "old"))
    settle(laptop, tablet, stolen)
    return laptop, tablet, stolen


def record(d: Device, title: str) -> int:
    n = d.store.new_note("meeting")
    time.sleep(0.002)
    d.store.add_part(n, 0, 0, "", "The budget is fine, and the balcony door sticks", who="s1")
    d.store.add_part(n, 1, 9, "", "Then I will call the carpenter in the morning", who="s2")
    d.store.set_note(n, title=title, seconds=30)
    d.store.name_speaker(n, "s2", "Priya")
    return n


def has(d: Device) -> dict:
    notes = sorted((n["title"], n["written"], n["private"], [p["said"] for p in d.store.parts(n["id"])]) for n in d.store.notes())
    return {"words": d.words(), "snippets": d.snippets(), "said": sorted(d.said()), "notes": notes, "style": {k: v for k, v in d.config["style_notes"].items() if v}}


def put(d: Device, *rows: tuple[bytes, bytes]) -> None:
    """Whatever bytes somebody who belongs puts there under these ids. No honest app would."""
    there = {i: n for i, n, _ in everything(d)}
    sealed.read_taken(d.sync._in(lambda: d.sync.server.call("POST", "/v3/items", sealed.write_items([(i, there.get(i, 0), e) for i, e in rows]))), len(rows))


def everything(d: Device) -> list:
    rows, more = [], True
    while more:
        after = rows[-1][1] if rows else 0
        _, more, some = sealed.read_items(d.sync._in(lambda: d.sync.server.call("GET", "/v3/items", after=after)), after)
        rows += some
    return rows


def change(d: Device, id_: bytes, kind: str, data: dict | None, seen: dict | None = None) -> None:
    row = d.sync.items.known(id_)
    seen = seen or {**(json.loads(row["seen"]) if row else {}), d.sync.data["id"][:8]: 999}
    there = sealed.outside(d.sync.key, id_)
    put(d, (there, sealed.seal(d.sync.key, d.sync.account, there, Item(kind, data, seen))))


def id_of(d: Device, kind: str, **what) -> bytes:
    return next(r["id"] for r in d.sync.items.db.execute("SELECT * FROM sync_items WHERE kind=? AND local IS NOT NULL", (kind,)) if what.items() <= (d.sync.items.kept.read(kind, r["local"]) or {}).items())


# --- the ordinary case -------------------------------------------------------------------------------------------------

def test_a_stolen_device_is_left_behind(three, line):
    laptop, tablet, stolen = three
    before, old = has(laptop), {i for i, *_ in everything(laptop)}
    paper, account, key = laptop.words12, laptop.sync.account, laptop.sync.key
    laptop.start_over()
    laptop.round()
    assert laptop.sync.account != account and laptop.sync.key != key and laptop.words12 != paper and laptop.names() == ["Laptop"]
    assert has(laptop) == before and not laptop.notices and laptop.sync.items.differ() == [] and laptop.sync.data["unwritten"]
    for d in (tablet, stolen):
        with pytest.raises(Trouble, match="started over") as e:
            d.round()
        assert e.value.why == "ended" and has(d) == before, "it's told, and nothing on it changes"
    let_in(laptop, tablet)
    settle(tablet, laptop)
    assert has(tablet) == has(laptop) == before and tablet.stands() == laptop.stands() and laptop.names() == ["Laptop", "Tablet"]
    assert not tablet.notices + laptop.notices + tablet.sync.items.differ()
    assert {h["text"]: h["from"] for h in tablet.store.history()} == {"Said on the laptop": "Laptop", "Said on the tablet": "", "Said on the phone": "Stolen"}, "who said what stays"
    new = {i for i, *_ in everything(laptop)}
    ids = [{sealed.inside(k, i) for i in x} for k, x in ((key, old), (laptop.sync.key, new))]
    assert len(ids[0] - ids[1]) == 3 and len(ids[1] - ids[0]) == 5, "everything keeps its id, also what was deleted. Only the devices have new ones"
    assert not old & new, "but the server sees others"
    # What was written afterwards is out of its reach, also with the whole disk of the server.
    laptop.store.add_snippet("pin", "written after")
    settle(laptop, tablet)
    opened = 0
    with line.store.open() as db:
        for r in db.execute("SELECT * FROM items WHERE account=?", (laptop.sync.account,)).fetchall():
            for a in (account, laptop.sync.account):
                with pytest.raises(sealed.Broken):
                    sealed.unseal(key, a, r["id"], r["envelope"])
            opened += 1
    assert opened > 8
    laptop.store.edit_history(next(h["id"] for h in laptop.store.history() if h["text"] == "Said on the tablet"), "Corrected on the laptop", learn=False)
    settle(laptop, tablet)
    assert {h["text"]: h["from"] for h in tablet.store.history()}["Corrected on the laptop"] == "", "also when it comes back from another one"
    # And the old account can go once everybody has joined.
    laptop.sync.delete_before()
    assert not laptop.sync.data.get("before") and b" 0 items, 0.0 MB, ended" in line.server.run("accounts").stdout


def test_what_was_deleted_stays_deleted_and_what_was_tidied_away_does_not_vanish(three, tmp_path):
    laptop, tablet, stolen = three
    with laptop.store.db as db:
        db.execute("UPDATE history SET ts=ts-864000")
    with tablet.store.db as db:
        db.execute("UPDATE history SET ts=ts-864000")
    settle(laptop, tablet)
    laptop.store.prune(7)  # its own goes everywhere, the tablet's only from here
    settle(laptop, tablet)
    assert laptop.said() == [] and "Said on the tablet" in tablet.said() and "Said on the laptop" not in tablet.said()
    laptop.start_over()
    laptop.round()
    let_in(laptop, tablet)
    settle(tablet, laptop, tablet)
    assert "old" not in tablet.snippets() and laptop.said() == [], "what it had put away doesn't come back"
    assert "Said on the tablet" in tablet.said() and "Said on the laptop" not in tablet.said() and not tablet.sync.items.differ()
    new = Device(tmp_path, "New")
    let_in(tablet, new)
    new.sync.switch("history", True)
    settle(new)
    assert "Said on the tablet" in new.said() and "old" not in new.snippets()


def test_with_history_switched_off_the_others_bring_it_along(three):
    laptop, tablet, stolen = three
    before = has(tablet)
    laptop.sync.switch("history", False)
    laptop.store.delete_history()  # only here
    laptop.start_over()
    laptop.round()
    let_in(laptop, tablet)
    settle(tablet, laptop)
    laptop.sync.switch("history", True)
    settle(laptop, tablet)
    assert has(tablet) == has(laptop) == before


# --- joining with things on it -------------------------------------------------------------------------------------------

def test_what_differs_is_asked(three):
    laptop, tablet, _ = three
    laptop.start_over()
    laptop.round()
    note = laptop.store.notes()[0]["id"]
    laptop.store.add_snippet("iban", "DE00 of the laptop")
    laptop.store.add_word("Priyanka", "pre anchor, brianca")
    laptop.store.set_note(note, title="Budget")
    tablet.store.add_snippet("iban", "DE00 of the tablet")
    tablet.store.add_snippet("only", "on the tablet")
    tablet.store.add_word("Priyanka", "pre anchor, pre yanka")
    there = tablet.store.notes()[0]["id"]
    tablet.store.set_note(there, title="Salaries", private=1)
    tablet.store.edit_history(next(h["id"] for h in tablet.store.history() if h["text"] == "Said on the laptop"), "Corrected on the tablet", learn=False)
    tablet.config.update({"style_notes": {"chat": "Lower case", "email": "Short"}})
    let_in(laptop, tablet)
    settle(tablet, laptop)
    assert laptop.snippets() == tablet.snippets() == {"iban": "DE00 of the laptop", "only": "on the tablet"} and "Said on the laptop" in tablet.said()
    assert sorted(laptop.words()["Priyanka"].split(", ")) == ["brianca", "pre anchor", "pre yanka"], "how it's misheard isn't worth a question"
    assert laptop.store.notes()[0]["private"] == 1 and laptop.store.notes()[0]["title"] == "Budget", "private counts at once"
    assert laptop.config["style_notes"] == {"chat": "No emoji", "email": "Short"}
    asked = {x["mine"]: x["theirs"] for x in tablet.sync.items.differ()}
    assert {("DE00 of the tablet" in m, "DE00 of the laptop" in t) for m, t in asked.items()} >= {(True, True)} and len(asked) == 4 and not laptop.sync.items.differ()
    tablet.again()
    assert len(tablet.sync.items.differ()) == 4, "until somebody has chosen"
    for x in tablet.sync.items.differ():
        tablet.sync.items.choose(x["n"], "Style" not in x["mine"])
    settle(tablet, laptop)
    assert laptop.snippets()["iban"] == "DE00 of the tablet" and "Corrected on the tablet" in laptop.said() and laptop.store.notes()[0]["title"] == "Salaries" and laptop.config["style_notes"]["chat"] == "No emoji"
    assert tablet.store.notes()[0]["id"] == there and has(tablet) == has(laptop) and not tablet.sync.items.differ(), "the row stays the same one"
    assert [p["said"] for p in laptop.store.parts(note)] == ["Speaker 1: The budget is fine, and the balcony door sticks", "Priya: Then I will call the carpenter in the morning"]


def test_what_is_deleted_is_not_kept_as_a_difference(three):
    laptop, tablet, _ = three
    laptop.start_over()
    laptop.round()
    for text in ("Said on the laptop", "Said on the phone"):
        tablet.store.edit_history(next(h["id"] for h in tablet.store.history() if h["text"] == text), f"Zanzibar, {text}", learn=False)
    let_in(laptop, tablet)
    settle(tablet)
    assert len(tablet.sync.items.differ()) == 2 and tablet.said().count("Said on the laptop") == 1
    tablet.store.delete_history(next(h["id"] for h in tablet.store.history() if h["text"] == "Said on the laptop"))
    assert len(tablet.sync.items.differ()) == 1
    tablet.store.delete_history()
    assert not tablet.sync.items.differ() and not [f for f in tablet.folder.glob("sotto.db*") if b"Zanzibar" in f.read_bytes()]


def test_a_new_account_says_nothing_about_the_things_of_the_old_one(three, line):
    """To the server, together with somebody who has the keys of the old one: not by the ids, nor by the order in which they come."""
    laptop, _, stolen = three
    for n in range(40):
        laptop.store.add_snippet(f"s{n}", "x")
    settle(laptop, stolen)
    known = {sealed.outside(stolen.sync.key, i): i for i in stolen.stands()}
    assert known.keys() >= {i for i, *_ in everything(stolen)}, "that is what the thief knows"
    sent = []
    line.before = lambda s, m, path, body, q: sent.append(body) if (m, path) == ("POST", "/v3/items") else None
    laptop.start_over()
    laptop.round()
    ids, at = [], 0
    while at < len(sent[0]):
        ids.append(sent[0][at:at + 16])
        at += 28 + int.from_bytes(sent[0][at + 24:at + 28], "big")
    assert len(ids) > 45 and not {*ids} & ({*known} | {*known.values()})
    assert ids == sorted(ids) and (ours := [sealed.inside(laptop.sync.key, i) for i in ids]) != sorted(ours) and len({*ours} & {*known.values()}) > 45


def test_what_differs_is_kept_when_two_things_become_one(three, tmp_path):
    """The same snippet comes under a second id, and the one that the question belonged to goes."""
    laptop, tablet, stolen = three
    laptop.start_over()
    laptop.round()
    tablet.store.add_snippet("iban", "of the tablet")
    let_in(laptop, tablet)
    settle(tablet)
    id_ = id_of(tablet, "snippet", trigger="iban")
    for other in (bytes(16), b"\xff" * 16):
        assert ["of the tablet" in x["mine"] for x in tablet.sync.items.differ()] == [True]
        change(laptop, other, "snippet", {"trigger": "iban", "text": "DE00 mine"}, {"abcdefgh": 1})
        settle(tablet, laptop, tablet)
        assert id_of(tablet, "snippet", trigger="iban") == bytes(16) != id_
    assert [("of the tablet" in x["mine"], "DE00 mine" in x["theirs"]) for x in tablet.sync.items.differ()] == [(True, True)] and tablet.snippets() == {"iban": "DE00 mine"}


def test_the_same_things_under_other_ids_are_one_thing(tmp_path, line):
    """Two computers that never synced have the same words, and one of them brings a thousand along."""
    laptop, other = first(tmp_path, line), Device(tmp_path, "Other")
    for d in (laptop, other):
        d.sync.items.db.execute("PRAGMA synchronous=OFF")
        d.store._add_words([(f"Word{n}", "") for n in range(300)])
        d.store.add_snippet("sig", "Best")
        d.store.learn_correction("ask cloud code about it", "ask Claude Code about it")
    other.store.add_word("Mine")
    laptop.round()
    let_in(laptop, other)
    settle(other, laptop)
    assert has(laptop) == has(other) and len(laptop.words()) == 302 and laptop.stands() == other.stands() and not other.sync.items.differ() and len(everything(laptop)) == 306


def test_deleted_there_and_changed_here(three):
    laptop, tablet, _ = three
    laptop.store.add_snippet("a", "one")
    laptop.store.add_snippet("b", "two")
    settle(laptop, tablet)
    laptop.start_over()
    laptop.round()
    for s in laptop.store.snippets():
        if s["trigger"] != "iban":
            laptop.store.delete_snippet(s["id"])
    laptop.round()
    tablet.store.add_snippet("b", "changed here, and nobody has seen it yet")
    tablet.store.delete_snippet(next(s["id"] for s in tablet.store.snippets() if s["trigger"] == "iban"))
    let_in(laptop, tablet)
    settle(tablet, laptop)
    assert laptop.snippets() == tablet.snippets() == {}, "what was deleted here counts too, if nobody had changed it"
    (x,) = tablet.sync.items.differ()
    assert "changed here" in x["mine"] and x["theirs"] == "Deleted"
    tablet.sync.items.choose(x["n"], True)
    settle(tablet, laptop)
    assert laptop.snippets() == tablet.snippets() == {"b": "changed here, and nobody has seen it yet"}


@pytest.mark.parametrize("before", [False, True])
def test_changed_in_one_account_and_deleted_in_the_other(three, before):
    """Two devices have started over, and go on apart for a while. The correction has arrived on the server, but not on the device that deletes the dictation."""
    laptop, tablet, _ = three
    of = lambda d, text: next(h["id"] for h in d.store.history() if h["text"] == text)  # noqa: E731
    correct = lambda: tablet.store.edit_history(of(tablet, "Said on the laptop"), "Corrected on the tablet", learn=False)  # noqa: E731
    laptop.start_over()
    correct() if before else None
    tablet.start_over()
    settle(laptop)
    settle(tablet)
    correct() if not before else None
    settle(tablet)
    for text in ("Said on the laptop", "Said on the phone"):
        laptop.store.delete_history(of(laptop, text))
    settle(laptop)
    let_in(laptop, tablet)
    settle(tablet, laptop)
    assert tablet.said() == laptop.said() == ["Said on the tablet"], "what nobody had touched is gone without a question"
    assert [("Corrected on the tablet" in x["mine"], x["theirs"]) for x in tablet.sync.items.differ()] == [(True, "Deleted")]


def test_whoever_comes_first_brings_no_old_deletion(three):
    """The tablet had deleted something, and the laptop kept it, because it had just been changed there. The tablet doesn't know that yet, and is the first one to send something to the new account."""
    laptop, tablet, _ = three
    tablet.store.delete_snippet(next(s["id"] for s in tablet.store.snippets() if s["trigger"] == "iban"))
    tablet.round()
    laptop.store.add_snippet("iban", "changed by hand")
    laptop.round()
    laptop.start_over()
    let_in(laptop, tablet)
    settle(tablet, laptop)
    assert laptop.snippets() == tablet.snippets() == {"iban": "changed by hand"}


def test_two_start_over_at_the_same_time(three):
    laptop, tablet, stolen = three
    before = has(laptop)
    laptop.start_over()
    tablet.start_over()
    laptop.round()
    tablet.round()
    laptop.store.add_snippet("one", "from the laptop")
    tablet.store.add_snippet("two", "from the tablet")
    settle(laptop)
    settle(tablet)
    let_in(laptop, tablet)  # whoever meets the other one joins it
    settle(tablet, laptop)
    assert has(laptop) == has(tablet) == {**before, "snippets": {**before["snippets"], "one": "from the laptop", "two": "from the tablet"}} and laptop.stands() == tablet.stands() and not tablet.sync.items.differ()


def test_the_device_that_started_over_is_lost_too(three, line):
    """Nobody can join it any more. The old account, or what is on the others, is enough to go on."""
    laptop, tablet, _ = three
    laptop.start_over()
    laptop.round()
    tablet.store.add_snippet("new", "since then")
    with pytest.raises(Trouble):
        tablet.round()
    before = has(tablet)
    tablet.start_over()
    tablet.round()
    assert has(tablet) == before and tablet.names() == ["Tablet"] and len(everything(tablet)) > 8


# --- the old account in every bad state -------------------------------------------------------------------------------------

def rubbish(d: Device) -> None:
    ids = [r["id"] for r in d.sync.items.db.execute("SELECT id FROM sync_items")]
    put(d, *((i, b"\x03" + os.urandom(552)) for i in [*ids, *(os.urandom(16) for _ in range(20))]))


def high_numbers(d: Device) -> None:
    """Every number of everybody at its highest, so that nobody can change anything any more."""
    for r in d.sync.items.db.execute("SELECT * FROM sync_items WHERE state='here' AND kind<>'device'").fetchall():
        change(d, r["id"], r["kind"], d.sync.items.kept.read(r["kind"], r["local"]), {**{k: sealed.MOST - 1 for k in json.loads(r["seen"])}, **{f"{n:08}": sealed.MOST - 1 for n in range(90)}})


def wrong_kinds(d: Device) -> None:
    for r in d.sync.items.db.execute("SELECT * FROM sync_items").fetchall():
        change(d, r["id"], "later" if r["kind"] != "word" else "snippet", {"x": 1} if r["kind"] != "word" else {"trigger": "x", "text": "y"})


def same_names(d: Device) -> None:
    """Things that take the names of others."""
    for n, r in enumerate(d.sync.items.db.execute("SELECT * FROM sync_items WHERE kind IN ('snippet', 'device', 'word') AND state='here'").fetchall()):
        data = {"snippet": {"trigger": "same", "text": str(n)}, "device": {"id": "x" * 22, "name": "Laptop", "at": 1, "keep": 0}, "word": {"word": "Same", "sounds": "", "source": "you", "uses": 1, "near": {}}}[r["kind"]]
        change(d, r["id"], r["kind"], data)
        change(d, os.urandom(16), r["kind"], data)


@pytest.mark.parametrize("state", ["fine", "rubbish", "high numbers", "wrong kinds", "the same names", "full", "deleted", "ended", "unknown", "the server says nonsense", "the words were changed", "it was let in"])
def test_leaving_works_in_every_state(three, tmp_path, line, state):
    """What the thief and the server can do to the old account, taken together from what three reviews have found."""
    laptop, tablet, stolen = three
    before = has(laptop)
    for d in (laptop, tablet, stolen):
        d.sync.items.db.execute("PRAGMA synchronous=OFF")
    do = {"rubbish": rubbish, "high numbers": high_numbers, "wrong kinds": wrong_kinds, "the same names": same_names}.get(state)
    if do:
        do(stolen)
        for d in (laptop, tablet):
            d.round()
            d.round()
        laptop.store.add_snippet("goes", "on")
        settle(laptop, tablet)
        assert tablet.snippets()["goes"] == "on", "everything else goes on syncing"
        if state in ("rubbish", "wrong kinds"):
            theirs = {"x": "y"} if state == "wrong kinds" else {}  # what the thief has put there is one more thing, and the words that it was put in the place of are still here
            assert has(laptop) == has(tablet) == {**before, "snippets": {**before["snippets"], "goes": "on", **theirs}}
    elif state == "deleted":
        stolen.sync.stop(delete=True)
    elif state == "ended":
        stolen.start_over()
    elif state == "unknown":
        line.server.run("remove", laptop.sync.account.hex())
    elif state == "full":
        line.server.stop()
        line.server.settings["LIBREWISPR_ACCOUNT_MB"] = "1"
        line.server.start()
        put(stolen, (os.urandom(16), b"\x03" + os.urandom(980_000)))
        put(stolen, *((os.urandom(16), b"\x03" + os.urandom(552)) for _ in range(50)))
        laptop.store.add_snippet("new", "one")
        laptop.round()
        assert any("no room left on the server" in n for n in laptop.notices)
    elif state == "the server says nonsense":
        line.before = lambda s, m, p, *a: os.urandom(200) if (m, p) == ("GET", "/v3/items") and s is laptop.sync.server else None
        with pytest.raises(Trouble, match="don't make sense"):
            laptop.round()
    elif state == "the words were changed":
        stolen.sync.new_words(sealed.phrase_of(bytes(16)))
    elif state == "it was let in":
        for n in range(3):
            let_in(stolen, Device(tmp_path, f"Laptop{n}"))
    was = has(laptop)
    if state == "unknown":
        with pytest.raises(Trouble) as e:
            laptop.start_over()
        assert e.value.why == "invitation" and has(laptop) == was
        laptop.words12 = laptop.sync.begin(invitation=line.store.invite(1))
    else:
        laptop.start_over()
    line.calm()
    laptop.round()
    let_in(laptop, tablet)
    settle(tablet, laptop)
    assert has(laptop) == has(tablet) and was["said"] == has(laptop)["said"] and was["words"] == has(laptop)["words"] and laptop.names() == ["Laptop", "Tablet"] and laptop.stands() == tablet.stands()
    assert all(has(laptop)["snippets"].get(k) == v for k, v in was["snippets"].items())
    laptop.store.add_snippet("pin", "after")
    settle(laptop, tablet)
    assert tablet.snippets()["pin"] == "after" and not [d for d in (laptop, tablet) for x in d.sync.items.db.execute("SELECT 1 FROM sync_items WHERE dirty OR seen<>bseen")]
    if state not in ("deleted", "ended"):  # there it has an account of its own now, or none
        with pytest.raises(Trouble):
            stolen.round()
    assert "pin" not in stolen.snippets()


def test_the_thief_goes_on_writing_and_nothing_of_it_arrives(three):
    laptop, tablet, stolen = three
    laptop.start_over()
    laptop.round()
    stolen.store.add_snippet("iban", "XX99 of the thief")
    stolen.store.delete_history()
    for d in (stolen, tablet, stolen, tablet):
        with pytest.raises(Trouble, match="started over"):
            d.round()
    with pytest.raises(Trouble) as e:
        put(stolen, (os.urandom(16), b"\x03" + os.urandom(552)))
    assert e.value.why == "ended"
    let_in(laptop, tablet)
    settle(tablet, laptop)
    assert laptop.snippets() == tablet.snippets() == {"iban": "DE00 mine"} and len(tablet.said()) == 3 and not tablet.sync.items.differ()


def test_what_a_thief_did_to_a_late_device_with_the_help_of_the_server_is_asked(three, tmp_path, line):
    """This is written in the document: until it has joined, it belongs to the old account. The server hides from it that this has ended."""
    laptop, tablet, stolen = three
    line.store.backup(tmp_path / "before.db")
    laptop.start_over()
    laptop.round()
    other = Line.__new__(Line)  # another server with the old state, only for the thief and the tablet
    from syncing import RealServer, Tables
    other.server = RealServer(tmp_path / "world", LIBREWISPR_TEST_UNLIMITED="1")
    other.store = Tables(other.server)
    other.http = line.http
    other.calm()
    other.restore(tmp_path / "before.db")
    line.before = lambda s, m, p, b, q: other.call(s, m, p, b, **q) if s in (stolen.sync.server, tablet.sync.server) else None
    for d in (stolen, tablet):
        d.sync.server.token = b""
    stolen.store.add_snippet("iban", "XX99 of the thief")
    stolen.store.add_snippet("pay to", "XX99 as well")
    settle(stolen, tablet)
    assert tablet.snippets()["iban"] == "XX99 of the thief"
    line.calm()
    other.server.stop()
    let_in(laptop, tablet)
    settle(tablet, laptop)
    assert laptop.snippets()["iban"] == tablet.snippets()["iban"] == "DE00 mine" and ["XX99 of the thief" in x["mine"] for x in tablet.sync.items.differ()] == [True]
    assert laptop.snippets()["pay to"] == "XX99 as well", "what is new comes along. The document says so"


def test_a_login_for_another_account_counts_for_nothing(three, tmp_path, line):
    """Whoever has let a device in knows its public key. When its account is gone, they can put that key into an account of their own."""
    laptop, *_ = three
    line.server.run("remove", laptop.sync.account.hex())
    ex = first(tmp_path, line, "Ex")
    ex.sync._in(lambda: ex.sync.server.call("POST", "/v3/devices", sealed.public(laptop.sync.seed)))
    laptop.store.add_snippet("private", "mine")
    laptop.again()
    for do in (laptop.round, lambda: laptop.sync.stop(delete=True)):
        with pytest.raises(Trouble) as e:
            do()
        assert e.value.why == "unknown"
    assert len(everything(ex)) == 1 and laptop.sync.on and "private" in laptop.snippets()


# --- a mass deletion ----------------------------------------------------------------------------------------------------------

def test_a_mass_deletion_waits_for_a_yes(three):
    laptop, tablet, stolen = three
    for n in range(40):
        tablet.store.add_snippet(f"s{n}", f"text {n}")
    settle(tablet, laptop, stolen)
    for s in stolen.store.snippets():
        stolen.store.delete_snippet(s["id"])
    stolen.round()
    tablet.store.add_snippet("s1", "changed meanwhile")
    settle(laptop, tablet)
    assert len(laptop.snippets()) == 41 == len(tablet.snippets()) and laptop.sync.items.held() == 40 and tablet.sync.items.held() == 40, "what was changed isn't among them"
    laptop.store.add_word("GoesOn")
    laptop.again()
    settle(laptop, tablet)
    assert laptop.sync.items.held() == 40 and "GoesOn" in tablet.words() and laptop.snippets()["s1"] == "changed meanwhile"
    laptop.store.add_snippet("s2", "changed while it waits")  # that one is decided
    laptop.store.delete_snippet(next(s["id"] for s in laptop.store.snippets() if s["trigger"] == "s3"))
    settle(laptop)
    assert laptop.sync.items.held() == 38
    tablet.sync.items.keep_held()
    settle(tablet, laptop, stolen)
    assert laptop.sync.items.held() == tablet.sync.items.held() == 0 and laptop.snippets() == tablet.snippets() == stolen.snippets() and laptop.snippets().keys() == {"iban", *(f"s{n}" for n in range(40) if n != 3)}, "only the one that somebody deleted by hand is gone"
    assert laptop.snippets()["s2"] == "changed while it waits"
    for s in tablet.store.snippets():  # and once more, for real
        tablet.store.delete_snippet(s["id"])
    settle(tablet, laptop)
    assert laptop.sync.items.held() == 40
    laptop.sync.items.delete_held()
    settle(laptop, tablet)
    assert laptop.snippets() == tablet.snippets() == {} and laptop.sync.items.held() == 0 and laptop.stands() == tablet.stands()


def test_made_again_while_a_deletion_waits(three):
    """Nobody has said yet whether the old one may go, so both stay."""
    laptop, tablet, stolen = three
    for n in range(40):
        laptop.store.add_snippet(f"s{n}", "x")
    settle(laptop, tablet, stolen)
    for s in stolen.store.snippets():
        stolen.store.delete_snippet(s["id"])
    settle(stolen, tablet)
    assert tablet.sync.items.held() == 41
    stolen.store.add_snippet("iban", "of the thief")
    settle(stolen, tablet)
    assert {k: v for k, v in tablet.snippets().items() if "iban" in k} == {"iban": "of the thief", "iban (Tablet)": "DE00 mine"} and tablet.sync.items.held() == 40


def test_what_somebody_changes_while_a_deletion_waits_stays(three, line):
    """Whether it waits for a yes, or only for the rest of what the server has."""
    laptop, tablet, _ = three
    for n in range(30):
        laptop.store.add_snippet(f"s{n}", f"text {n}")
    settle(laptop, tablet)
    laptop.store.delete_snippet(next(s["id"] for s in laptop.store.snippets() if s["trigger"] == "s29"))
    laptop.round()
    asked = []

    def broken_off(s, m, path, got):
        if (m, path) == ("GET", "/v3/items"):
            asked.append(1)
            if len(asked) > 1:
                raise Trouble("lost", "offline")
            return got[:1] + b"\1" + got[2:]
    line.after = broken_off
    with pytest.raises(Trouble):
        tablet.round()
    line.calm()
    tablet.store.add_snippet("s29", "changed just now")
    settle(tablet, laptop)
    assert laptop.snippets()["s29"] == tablet.snippets()["s29"] == "changed just now"
    for s in laptop.store.snippets():
        laptop.store.delete_snippet(s["id"])
    settle(laptop, tablet)
    assert tablet.sync.items.held() == 31
    tablet.store.add_snippet("s5", "changed at the last moment")
    tablet.sync.items.delete_held()  # the yes was meant for the others
    settle(tablet, laptop)
    assert tablet.snippets() == laptop.snippets() == {"s5": "changed at the last moment"}


def test_a_mass_deletion_waits_also_when_a_device_joins(three):
    """Somebody has emptied the new account before the tablet joined it."""
    laptop, tablet, _ = three
    for n in range(40):
        tablet.store.add_snippet(f"s{n}", f"text {n}")
    settle(tablet, laptop)
    laptop.start_over()
    laptop.round()
    for s in laptop.store.snippets():
        laptop.store.delete_snippet(s["id"])
    laptop.round()
    let_in(laptop, tablet)
    for _ in range(2):
        settle(tablet, laptop)
        assert len(tablet.snippets()) == 41 and tablet.sync.items.held() == 41 and laptop.snippets() == {}
        tablet.again()
    tablet.sync.items.keep_held()
    settle(tablet, laptop)
    assert len(laptop.snippets()) == 41 == len(tablet.snippets()) and laptop.stands() == tablet.stands()


def talked(d: Device, days: int) -> None:
    """Somebody has dictated something every hour, and recorded something three times a day."""
    now = time.time()
    with d.store.db as db:
        db.executemany("INSERT INTO history(ts,raw,text,words,speech_s,latency_ms) VALUES(?,?,?,3,2,500)", [(now - n * 3600 - 60, f"raw {n}", f"Said {n}") for n in range(days * 24)])
        for n in range(days * 3):
            note = db.execute("INSERT INTO notes(started,title,seconds) VALUES(?,?,600)", (now - n * 8 * 3600 - 60, f"Meeting {n}")).lastrowid
            db.execute("INSERT INTO parts(note,n,start,raw,text) VALUES(?,0,0,'x',?)", (note, f"what was decided in meeting {n}"))


def keeps(d: Device, days: int) -> None:
    """Keep for so many days. The app deletes what is older at once, and looks again every hour."""
    d.config.update({"keep_days": days})
    d.store.prune(days)


def test_what_goes_by_age_is_asked_once(three, monkeypatch):
    laptop, tablet, _ = three
    talked(laptop, 10)
    settle(laptop, tablet)
    assert len(tablet.said()) == 243 and len(tablet.store.notes()) == 31
    keeps(laptop, 7)
    settle(laptop, tablet)
    assert tablet.sync.items.held() == 72 + 9 and len(tablet.said()) == 243, "the first time"
    tablet.sync.items.delete_held()
    settle(tablet, laptop)
    assert len(tablet.said()) == 171 and len(tablet.store.notes()) == 22
    now = time.time
    for days in (3, 6):  # nobody was here for the weekend, so three days go at once
        monkeypatch.setattr(time, "time", lambda: now() + days * 86400)
        laptop.store.prune(7)
        settle(laptop, tablet)
        assert len(tablet.said()) == 171 - 24 * days and len(tablet.store.notes()) == 22 - 3 * days and not tablet.sync.items.held() and laptop.stands() == tablet.stands()
    keeps(laptop, 30)  # longer needs no question, and doesn't make one later
    settle(laptop, tablet)
    monkeypatch.setattr(time, "time", lambda: now() + 40 * 86400)
    laptop.store.prune(30)
    settle(laptop, tablet)
    assert not tablet.sync.items.held() and len(tablet.said()) == 2 and len(tablet.store.notes()) == 1, "only what was said on the others"


@pytest.mark.parametrize("how", ["history", "recordings", "days"])
@pytest.mark.parametrize("used_to", [0, 30])
def test_a_thief_who_deletes_everything_that_was_said(three, how, used_to):
    """With nothing but the window of LibreWispr. The sound of a recording is only on the stolen device, so its text is all that is left of it."""
    laptop, tablet, stolen = three
    stolen.config.update({"keep_days": used_to})
    talked(stolen, 10)
    settle(stolen, laptop, tablet)
    before = has(laptop)
    assert len(before["said"]) == 243 and len(before["notes"]) == 31
    if how == "history":
        stolen.store.delete_history()
    elif how == "recordings":
        for n in stolen.store.notes():
            stolen.store.delete_note(n["id"])
    else:
        keeps(stolen, 1)
    settle(stolen, laptop, tablet)
    for d in (laptop, tablet):
        assert has(d) == before and d.sync.items.held() >= {"history": 243, "recordings": 31, "days": 200}[how], "also on the second one, although the first one has it from the thief"
    laptop.start_over()
    laptop.round()
    let_in(laptop, tablet)
    settle(tablet, laptop)
    assert has(laptop) == has(tablet) == before


def test_all_devices_are_gone(three, tmp_path):
    """The guide says: use the 12 words, then start over. That is all that somebody has."""
    laptop, *_ = three
    before = has(laptop)
    new = Device(tmp_path, "New")
    new.sync.recover("http://localhost", laptop.words12, "New")
    new.round()
    assert has(new) == before and new.sync.data["on"] == {"history": True, "recordings": True} and not new.notices
    new.start_over()
    new.round()
    new.sync.delete_before()
    assert has(new) == before and not new.notices
    again = Device(tmp_path, "Again")
    again.sync.recover("http://localhost", new.words12, "Again")
    again.round()
    assert has(again) == before


def test_the_12_words_switch_on_only_what_the_account_has(tmp_path, line):
    """A history that is on this computer already isn't sent because of them."""
    laptop, old = first(tmp_path, line), Device(tmp_path, "Found in a cupboard")
    laptop.store.add_word("Qwen")
    laptop.round()
    old.say("Said long ago")
    old.sync.recover("http://localhost", laptop.words12, "Old")
    old.round()
    assert old.words() == {"Qwen": ""} and old.sync.data["on"] == {"history": False, "recordings": False}
    laptop.sync.switch("history", True)
    settle(laptop, old)
    assert laptop.said() == [] and old.said() == ["Said long ago"]
    for g in ("history", "recordings"):
        old.sync.switch(g, g == "history")
    old.sync.recover("http://localhost", laptop.words12, "Old")  # it was in an account already, with its history
    old.round()
    assert old.sync.data["on"] == {"history": True, "recordings": False}


@pytest.mark.parametrize("do", ["start over", "stop"])
def test_the_line_goes_right_after_the_12_words(tmp_path, line, do):
    """Nobody knows yet what the account has, so nothing of a history that is on this computer already goes anywhere."""
    laptop, old = first(tmp_path, line), Device(tmp_path, "Found in a cupboard")
    old.say("Said long ago")
    old.sync.recover("http://localhost", laptop.words12, "Old")
    line.after = lambda s, m, path, got: (_ for _ in ()).throw(Trouble("Can't reach the server", "offline")) if (m, path) == ("GET", "/v3/items") else None
    with pytest.raises(Trouble):
        old.round()
    if do == "stop":
        old.sync.stop()
        line.calm()
        laptop.sync.switch("history", True)
        laptop.round()
        assert laptop.said() == []
    else:
        old.start_over()
        assert old.sync.data["on"] == {"history": False, "recordings": False}
    assert old.said() == ["Said long ago"]


@pytest.mark.parametrize("trouble", ["", "the line", "no room"])
def test_what_only_the_old_account_has_goes_along(three, tmp_path, line, trouble):
    """History is off on the device that starts over, and the only other one that had it was stolen."""
    laptop, tablet, stolen = three
    stolen.store.delete_history(next(h["id"] for h in stolen.store.history() if h["text"] == "Said on the tablet"))
    settle(stolen, laptop, tablet)
    before = has(stolen)
    assert len(before["said"]) == 2 and len(before["notes"]) == 1
    work = Device(tmp_path, "Work")
    let_in(laptop, work)
    work.round()
    no = sealed.NO_ROOM.to_bytes(8, "big")
    if trouble == "the line":
        dice = random.Random(3)
        line.after = lambda s, m, path, got: (setattr(line, "lose", lambda: dice.random() < 0.25)) if path == "/v3/accounts" else None
    work.start_over()
    if trouble == "no room":
        work.sync._bring_over, bring = (lambda *a: None), work.sync._bring_over
        work.round()
        work.sync._bring_over = bring
        line.after = lambda s, m, path, got: no * (len(got) // 8) if (m, path) == ("POST", "/v3/items") else None
    for _ in range(30):
        try:
            work.round()
        except Trouble:
            assert trouble == "the line"
    assert work.said() == [] and not work.store.notes()
    if trouble == "no room":
        assert "no room for what only the old one has: 2 dictations and 1 recording" in work.notices[-1]
        with pytest.raises(Trouble, match="still has 2 dictations and 1 recording that didn't get into the new one"):
            work.sync.delete_before()
        assert work.sync.data["before"]
    else:
        assert [n for n in work.notices if "now has 2 dictations and 1 recording from the old one" in n] and work.sync.data["before"]["all"]
    line.calm()
    work.sync.delete_before()
    assert "before" not in work.sync.data
    new = Device(tmp_path, "New")
    let_in(work, new)
    for g in ("history", "recordings"):
        new.sync.switch(g, True)
    settle(new, work)
    assert has(new) == before, "what was deleted stays deleted"
    let_in(work, tablet)
    settle(tablet, new)
    assert has(tablet) == before and not tablet.sync.items.differ()


def test_starting_over_deletes_nothing(three):
    """A few are deleted without a question. But whoever starts over may do that because of the one who deletes."""
    laptop, tablet, stolen = three
    laptop.store.add_snippet("mine", "deleted on the tablet")
    settle(laptop, tablet, stolen)
    before = has(laptop)
    stolen.store.delete_history()
    for s in stolen.store.snippets():
        if s["trigger"] != "mine":
            stolen.store.delete_snippet(s["id"])
    for n in stolen.store.notes():
        stolen.store.delete_note(n["id"])
    stolen.store.delete_word(stolen.store.words()[0]["id"])
    stolen.config.update({"style_notes": {}})
    stolen.round()
    tablet.store.delete_snippet(next(s["id"] for s in tablet.store.snippets() if s["trigger"] == "mine"))
    laptop.start_over()
    laptop.round()
    assert has(laptop) == before and not laptop.sync.items.held()
    let_in(laptop, tablet)
    settle(tablet, laptop)
    del before["snippets"]["mine"]
    assert has(laptop) == has(tablet) == before, "what the user has deleted is deleted all the same"


def test_what_is_kept_is_not_deleted_again_by_age(three, monkeypatch):
    laptop, tablet, stolen = three
    talked(laptop, 10)
    settle(laptop, tablet)
    before = has(tablet)
    keeps(laptop, 7)
    settle(laptop, tablet)
    tablet.sync.items.keep_held()
    now = time.time
    for hours in range(4):
        monkeypatch.setattr(time, "time", lambda: now() + hours * 3600)
        settle(tablet, laptop, stolen)
        laptop.store.prune(7)
        settle(laptop, tablet, stolen)
        assert has(tablet)["notes"] == before["notes"] and len(tablet.said()) >= len(before["said"]) - hours and not tablet.sync.items.held() + stolen.sync.items.held()
    assert len(laptop.said()) < 175, "here it's too old all the same"


def test_a_few_are_deleted_without_a_question(three):
    laptop, tablet, _ = three
    talked(laptop, 10)
    settle(laptop, tablet)
    for h in laptop.store.history(limit=20):
        laptop.store.delete_history(h["id"])
    settle(laptop, tablet)
    assert len(tablet.said()) == 223 and not tablet.sync.items.held()


def test_a_recording_that_stays_keeps_who_said_what(three):
    laptop, tablet, stolen = three
    stolen.store.db.execute("DELETE FROM speakers")
    stolen.store.db.commit()
    stolen.sync.items.db.execute("UPDATE sync_items SET state='gone', local=NULL, dirty=1 WHERE kind='speakers'")
    settle(stolen, laptop, tablet)
    assert has(laptop)["notes"] == has(tablet)["notes"] and has(laptop)["notes"][0][3][1].startswith("Priya:")


# --- setting up --------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("what", ["setting up", "starting over", "leaving 0.9"])
def test_an_answer_that_got_lost_costs_no_invitation(tmp_path, line, what):
    d = Device(tmp_path, "Laptop") if what == "setting up" else first(tmp_path, line)
    lost, code = [1, 1], line.store.invite(1)

    def lose(s, m, path, got):
        if path == "/v3/accounts" and lost:
            lost.pop()
            raise Trouble("lost", "offline")
    line.after = lose
    d.store.add_word("Kept")
    for _ in range(2):
        with pytest.raises(Trouble, match="lost"):
            d.sync.begin("Laptop", "http://localhost", code if what == "setting up" else "")
    phrase = d.sync.begin("Laptop", "http://localhost", code if what == "setting up" else "")
    d.round()
    assert line.server.run("accounts").stdout.count(b"device") == 1 + (what != "setting up")
    new = Device(tmp_path, "New")
    new.sync.recover("http://localhost", phrase, "New")
    new.round()
    assert new.words() == {"Kept": ""}


def test_a_lost_answer_for_new_words(three, tmp_path, line):
    laptop, *_ = three
    laptop.sync.written()
    assert not laptop.sync.data.get("unwritten")
    line.after = lambda s, m, p, got: (_ for _ in ()).throw(Trouble("Can't reach the server", "offline")) if (m, p) == ("POST", "/v3/words") else None
    new = sealed.phrase_of(os.urandom(16))
    with pytest.raises(Trouble, match="Keep the old words as well"):
        laptop.sync.new_words(new)
    laptop.again()
    assert laptop.sync.data["unwritten"], "nobody knows which ones work, so it goes on asking"
    line.calm()
    laptop.sync.new_words(new)
    assert not laptop.sync.data.get("unwritten")
    Device(tmp_path, "New").sync.recover("http://localhost", new, "New")


def test_joining_can_be_broken_off(three, tmp_path, line):
    laptop, tablet, _ = three
    laptop.start_over()
    laptop.round()
    before = has(tablet)
    host = LetIn(laptop.sync)
    link = read_link(host.link)
    guest = sync.ComeIn(tablet.sync, link["server"], link["room"], "Tablet", link["key"])
    for x in (host, guest, host, guest):
        x.look()
    guest.no()
    with pytest.raises(Trouble, match="Stopped"):
        host.look()
    assert has(tablet) == before and tablet.sync.on and laptop.names() == ["Laptop"]
    let_in(laptop, tablet)
    settle(tablet)
    assert tablet.sync.account == laptop.sync.account


def test_stopping_waits_for_what_nobody_has_chosen(three):
    laptop, tablet, _ = three
    laptop.start_over()
    laptop.round()
    tablet.store.add_snippet("iban", "mine")
    let_in(laptop, tablet)
    settle(tablet)
    with pytest.raises(Trouble, match="Choose first"):
        tablet.sync.stop()
    tablet.sync.items.choose(tablet.sync.items.differ()[0]["n"], True)
    tablet.sync.stop()
    assert not tablet.sync.on and tablet.snippets()["iban"] == "mine"


def test_a_copy_of_the_same_folder(three, tmp_path):
    """Somebody copies the files of LibreWispr to a new computer, and uses both. They have the same name in `seen`, and must not go on in silence with different things."""
    from shutil import copytree
    laptop, tablet, _ = three
    laptop.sync.items.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    copytree(laptop.folder, tmp_path / "Copy")
    copy = Device(tmp_path, "Copy")
    laptop.store.add_snippet("iban", "changed on the laptop")
    copy.store.add_snippet("iban", "changed on the copy")
    for _ in range(4):
        settle(laptop, copy, tablet)
    texts = {*laptop.snippets().values()}
    assert laptop.snippets() == copy.snippets() == tablet.snippets() and {"changed on the laptop", "changed on the copy"} <= texts


def test_nothing_waits_for_a_server_while_somebody_dictates(three, line):
    laptop, *_ = three
    slow = threading.Event()
    line.before = lambda *a: slow.wait(2) and None
    t = threading.Thread(target=lambda: sqlite3.connect(laptop.folder / "sotto.db").close())
    t.start()
    begun = time.monotonic()
    laptop.say("Said meanwhile")
    assert time.monotonic() - begun < 1
    slow.set()
    t.join()
    assert b64(laptop.sync.account)
