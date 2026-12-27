"""An account from version 0.9. The one in data/sync-0.9.3.tar.xz was made by that version itself, with its own server: one device was removed, and the two that are left have changed things that they
hadn't sent yet. Nothing in the old account is read: one device begins a new one, and the other joins it. No word is missing afterwards."""
import json
import sqlite3
import tarfile
from pathlib import Path

import pytest

from sotto import sealed, sync
from sotto.sync import Trouble
from syncing import Device, Line, let_in, settle

HERE = Path(__file__).parent


@pytest.fixture
def line(tmp_path, monkeypatch):
    x = Line(tmp_path / "server")
    monkeypatch.setattr(sync.Server, "call", lambda self, *a, **k: x.call(self, *a, **k))
    return x


@pytest.fixture
def account(tmp_path, line):
    """The folders of both devices as version 0.9.3 left them, and its server's data in the server of today."""
    with tarfile.open(HERE / "data/sync-0.9.3.tar.xz") as tar:
        tar.extractall(tmp_path, filter="data")
    for name in ("Laptop", "Tablet"):
        file = tmp_path / name / "sync.json"
        file.write_text(json.dumps({**json.loads(file.read_text()), "server": "http://localhost"}))
    line.restore(tmp_path / "server.db")
    return tmp_path


def has(d: Device) -> dict:
    d.store.reread()
    return {"words": d.words(), "snippets": d.snippets(), "said": sorted(d.said()), "style": d.config["style_notes"].get("email"),
            "notes": sorted((n["title"], n["written"], [p["text"] for p in d.store.parts(n["id"])], sorted(d.store.speakers(n["id"]).values())) for n in d.store.notes())}


@pytest.mark.parametrize("names", [("Laptop", "Tablet"), ("Tablet", "Laptop")])
def test_one_begins_and_the_other_joins(account, line, names):
    one, two = (Device(account, n) for n in names)
    before, old = {d: has(d) for d in (one, two)}, {d.name: {bytes(r["id"]) for r in d.sync.items.db.execute("SELECT id FROM sync_items WHERE state='here' AND kind<>'device'")} for d in (one, two)}
    for d in (one, two):
        assert d.sync.old and not d.sync.on and not d.notices
        d.again()
    one.say("Said since the update")
    phrase = one.sync.begin()  # it needs no invitation, because the server still knows its key
    assert len(phrase.split()) == 12 and one.sync.on and one.sync.data["name"] == names[0] and one.sync.data["on"] == {"history": True, "recordings": True}
    one.round()
    assert has(one) == {**before[one], "said": sorted([*before[one]["said"], "Said since the update"])} and one.names() == [names[0]] and not one.notices
    assert old[one.name] <= {r["id"] for r in one.sync.items.db.execute("SELECT id FROM sync_items")}, "everything keeps its id, so that the other one finds it"
    let_in(one, two)
    settle(two, one)
    asked = two.sync.items.differ()
    assert 0 < len(asked) < 8 and len({*one.said()}) == len(one.said()), asked
    for x in asked:  # what the other one had changed last
        if any(w in x["mine"] for w in ("corrected", "from the laptop", "from the tablet", "and more", "Ben", "Be kind")):
            two.sync.items.choose(x["n"], True)
        else:
            two.sync.items.choose(x["n"], False)
    settle(two, one)
    now = has(one)
    assert now == has(two) and one.stands() == two.stands()
    assert {"One, corrected", "Two, corrected", "Four", "Five", "From the phone", "Said since the update"} <= {*now["said"]} and "Three" not in now["said"], "what was deleted stays deleted"
    assert now["words"].keys() == {"Qwen", "Priyanka"} and now["snippets"]["iban"] == "DE11" and now["snippets"]["phone"] == "Its own" and now["style"] == "Be kind"
    assert [(n[0], n[1], n[3]) for n in now["notes"]] == [("Kickoff", "Short, and more", ["Ann", "Ben"]), ("Offline", "", ["Speaker 1", "Speaker 2"])]
    froms = {h["text"]: h["from"] for h in two.store.history()}
    assert froms["From the phone"] == "Phone" and froms["Said since the update"] == names[0]
    for d in (one, two):
        d.notices.clear()
        d.round()
        assert not d.notices and d.names() == ["Laptop", "Tablet"]


def test_going_on_as_before_until_somebody_begins(account, line):
    """Whoever doesn't do anything loses nothing. What changes is noted, as before."""
    laptop = Device(account, "Laptop")
    laptop.say("Said later")
    laptop.store.delete_history(next(h["id"] for h in laptop.store.history() if h["text"] == "Four"))
    laptop.again()
    assert laptop.sync.old and "Said later" in laptop.said()
    laptop.sync.begin()
    laptop.round()
    tablet = Device(account, "Tablet")
    let_in(laptop, tablet)
    settle(tablet, laptop)
    assert "Four" not in tablet.said() + laptop.said() and "Said later" in tablet.said()


def test_the_server_keeps_what_was_there(account, line):
    before = sqlite3.connect(line.server.folder / "sync-0.9.db")
    assert before.execute("SELECT COUNT(*) FROM items").fetchone()[0] > 10 and before.execute("SELECT COUNT(*) FROM pages").fetchone()[0] > 3, "for whoever wants to go back to the old server"
    with line.store.open() as db:
        assert db.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0 and {r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")} == {"accounts", "members", "items", "invitations"}
    assert b"1 account" in line.server.run("accounts").stdout
    line.server.stop()
    line.server.start()


def test_the_phone_that_was_removed_long_ago_has_no_way_in(account, line):
    with sqlite3.connect(account / "server.db") as db:
        out = [r[0] for r in db.execute("SELECT device FROM devices WHERE NOT active")]
    with line.store.open() as db:
        there = {r["key"] for r in db.execute("SELECT key FROM members")}
    assert len(out) == 1 and out[0] not in there and len(there) == 3


def test_the_old_words_say_what_to_do(account, line):
    with pytest.raises(Trouble, match="version 0.9"):
        Device(account, "New").sync.recover("http://localhost", (account / "words.txt").read_text(), "New")


def test_the_server_was_not_updated_or_set_up_anew(account, line):
    laptop = Device(account, "Laptop")
    before = has(laptop)
    line.before = lambda *a: (_ for _ in ()).throw(Trouble(sync.SAYS["no such thing"], "no such thing"))
    with pytest.raises(Trouble, match="Update the server first"):
        laptop.sync.begin()
    line.calm()
    line.server.run("remove", sealed.unb64(laptop.sync.data["account"]).hex())
    with pytest.raises(Trouble, match="invitation"):
        laptop.sync.begin()
    laptop.sync.begin(invitation=line.store.invite(1))
    laptop.round()
    assert has(laptop) == before and laptop.sync.on


def test_stopping_instead(account, line):
    laptop = Device(account, "Laptop")
    before = has(laptop)
    laptop.sync.stop()
    laptop.again()
    assert not laptop.sync.old and not laptop.sync.on and has(laptop) == before and not laptop.store.db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'sync%'").fetchone()
    laptop.sync.begin("Laptop", "http://localhost", line.store.invite(1))
    laptop.round()
    assert {h["text"]: h["from"] for h in laptop.store.history()}["One, corrected"] == "", "what was said here is still its own"
