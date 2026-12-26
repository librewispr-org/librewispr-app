"""Whom sync trusts, and with what. Each of these was possible once: a hostile server, or a device that was stolen and is still on the list, does something that nobody has thought of."""
import contextlib
import json
import shlex

import pytest

from sotto import devices, sealed, sync, sync_cli
from sotto.sealed import b64
from sotto.sync import ComeIn, LetIn, Trouble, read_link
from syncing import Device, RealServer, directly, let_in, settle


@pytest.fixture
def line(tmp_path, monkeypatch):
    """The real server, and somebody on the way to it. before(server, method, path, body, query): an answer of their own, or None. after(…, answer): may change it."""
    call = directly(None, tmp_path / "server")

    def through(self, method, path, body=None, **query):
        got = through.before(self, method, path, body, query)
        if got is None:
            got = call(self, method, path, body, **query)
            got = through.after(self, method, path, body, query, got) or got
        if "error" in got:
            raise Trouble(sync.SAYS.get(got["error"], got["error"]), got["error"])
        return got
    through.app, through.calm = call.app, lambda: vars(through).update(before=lambda *a: None, after=lambda *a: None)
    through.calm()
    monkeypatch.setattr(sync.Server, "call", through)
    monkeypatch.setattr(sync, "AGAIN_S", 0)
    return through


def first(folder, line, name="Laptop") -> Device:
    d = Device(folder, name)
    d.paper = d.sync.set_up("http://localhost", line.app.store.invite(1), name)
    return d


# --- the code of a room comes from the server ------------------------------------------------------------------------
@pytest.mark.parametrize("room", ["ABCDEFGH'; touch x; : '", "ABCDEFGH; touch x #", f"ABCDEFGH&key={b64(bytes(32))}", "ABCDEFG", "abcdefgh", "ABCDEFGU", "ABCD\nFGH", "", None, 5, ["ABCDEFGH"]])
@pytest.mark.parametrize("by_link", [True, False])
def test_only_a_code_is_taken_for_a_code(tmp_path, line, room, by_link):
    laptop = first(tmp_path, line)
    line.before = lambda s, m, path, *a: {"room": room} if path == "/v1/rooms" else None
    with pytest.raises(Trouble, match="don't make sense"):
        LetIn(laptop.sync, by_link)


def test_a_link_says_everything_once():
    key = b64(bytes(32))
    good = f"sotto:join?server=https%3A%2F%2Fa.example&room=ABCDEFGH&key={key}"
    assert read_link(good)["room"] == "ABCDEFGH"
    for wrong in (good + f"&key={key}", good.replace("room=", "room=AAAAAAAA&room="), good.replace("server=", "server=https%3A%2F%2Fb.example&server="), good.replace(f"&key={key}", ""), good.replace(key, "AAAA"),
                  good.replace("ABCDEFGH", "ABCDEFGH%27"), good + "&key="):
        with pytest.raises(Trouble):
            read_link(wrong)


def test_a_code_that_was_typed_wrong_is_never_sent(tmp_path, line):
    first(tmp_path, line)
    asked = []
    line.before = lambda s, m, path, *a: asked.append(path)
    for typed in ("ABCD", "ABCD-EFGHJ", "ABCD-EFG'", ""):
        with pytest.raises(Trouble, match="8 letters"):
            ComeIn(Device(tmp_path, "New").sync, "http://localhost", typed, "New")
    assert not asked


@pytest.mark.parametrize("typed", [[], ["--type"]])
def test_what_is_printed_for_copying_is_one_word_each(monkeypatch, capsys, typed):
    """An address may have almost anything in its path."""
    server = "https://a.example/it's;$(touch x)"
    link = f"sotto:join?server={server}&room=ABCDEFGH&key=x"
    monkeypatch.setattr(sync_cli, "_do", lambda act="", **k: {"link": "" if typed else link, "server": server, "code": "ABCD-EFGH", "stage": ""})
    monkeypatch.setattr(sync_cli, "_meet", lambda s: None)
    assert sync_cli.command(["connect", *typed]) == 0
    out = capsys.readouterr().out
    if typed:
        assert shlex.split(next(x for x in out.splitlines() if "librewispr sync join" in x)) == ["librewispr", "sync", "join", server, "ABCD-EFGH"]
    else:
        assert f"\n   {link}\n" in out and "librewispr sync join '" not in out, "the link is a key, and stays out of the shell's history"


def test_joining_asks_for_the_link(monkeypatch, capsys):
    asked = []
    monkeypatch.setattr(sync_cli, "_do", lambda act="", **k: asked.append((act, k)) or {"stage": ""})
    monkeypatch.setattr(sync_cli, "_meet", lambda s: None)
    monkeypatch.setattr("builtins.input", lambda q: " sotto:join?x ")
    assert sync_cli.command(["join"]) == 0 and asked[0][1]["address"] == "sotto:join?x"
    assert sync_cli.command(["join", "192.168.1.5:8000", "K7QM-2XPD"]) == 0 and asked[1][1]["code"] == "K7QM-2XPD"


def test_names_from_elsewhere_cannot_write_on_the_terminal(monkeypatch, capsys):
    bad = "\x1b[2J\x1b]0;x\x07Laptop\r\u202e\nfake"
    state = {"on": True, "server": "https://a.example", "last": "", "history": False, "recordings": False, "unwritten": False, "error": bad, "notices": [bad], "busy": False, "devices": [{"name": bad, "here": False, "seen": ""}]}
    monkeypatch.setattr(sync_cli, "ask", lambda q: {"sync": state})
    assert sync_cli.command([]) == 0
    out = "".join(capsys.readouterr())
    assert "Laptop" in out and not any(c in out for c in "\x1b\x07\r\u202e") and "\nfake" not in out


# --- a device that was stolen, and still belongs ------------------------------------------------------------------------
def boxes(page) -> dict:
    return {d: v["box"] for d, v in page.devices.items()}


def ways(page) -> dict:
    return {w: (v["kind"], v["box"]) for w, v in page.ways.items()}


def write(thief: Device, devices=None, ways_=None, keys=None, new_ways=()) -> sealed.Page:
    """Any page that this device can sign, on the server."""
    s = thief.sync
    page = sealed.write_page(s.me, s.page, s.account, keys or s.keys, devices or boxes(s.page), ways(s.page) if ways_ is None else ways_, int(s.items.get("cursor")), sealed.inventory(s.items.marks()), new_ways)
    assert s._in(lambda: s._post_page(s.server, page, s.items.marks(), int(s.items.get("cursor", 0))))
    return page


@pytest.fixture
def three(tmp_path, line):
    laptop, tablet, stolen = first(tmp_path, line), Device(tmp_path, "Tablet"), Device(tmp_path, "Stolen")
    let_in(laptop, tablet)
    let_in(laptop, stolen)
    laptop.store.add_snippet("iban", "DE00 mine")
    settle(laptop, tablet, stolen)
    for d in (laptop, tablet, stolen):
        d.notices.clear()
    return laptop, tablet, stolen


@pytest.mark.parametrize("change", ["box", "kind"])
def test_the_phrase_keeps_its_key(three, tmp_path, change):
    """Otherwise every new content key would be locked for the thief, and the 12 words would open nothing any more."""
    laptop, tablet, stolen = three
    spy = sealed.new_keys()
    write(stolen, ways_={w: (kind, spy.box) if change == "box" else ("later", box) for w, (kind, box) in ways(stolen.sync.page).items()})
    for d in (laptop, tablet):
        with pytest.raises(Trouble, match="swapped") as e:
            d.round()
        assert e.value.why == "forged"


def test_what_an_earlier_version_let_through_is_noticed(three, monkeypatch):
    laptop, _, stolen = three
    spy, follows = sealed.new_keys(), sealed.follows
    write(stolen, ways_={w: (kind, spy.box) for w, (kind, _) in ways(stolen.sync.page).items()})
    monkeypatch.setattr(sealed, "follows", lambda *a: None)
    laptop.round()
    monkeypatch.setattr(sealed, "follows", follows)
    del laptop.sync.data["checked"]
    laptop.sync._save()
    laptop.again()
    with pytest.raises(Trouble, match="swapped"):
        laptop.round()


def test_a_way_in_of_an_unknown_kind_shows_and_goes(three, tmp_path):
    """No LibreWispr so far makes one. A device that was stolen could, and it would outlive its removal and a new phrase."""
    laptop, tablet, stolen = three
    spy = sealed.new_keys()
    write(stolen, ways_=ways(stolen.sync.page) | {spy.sign: ("later", spy.box)}, new_ways=(spy,))
    settle(laptop, tablet)
    for d in (laptop, tablet):
        assert any("way into your account" in n for n in d.notices) and not any("phrase was changed" in n for n in d.notices)
        assert [x["name"] for x in d.sync.devices() if x["id"] == b64(spy.sign)] == ["Unknown way in"]
    laptop.sync.remove(stolen.sync.id)
    laptop.new_phrase()
    assert [w["kind"] for w in laptop.sync.page.ways.values()] == ["phrase"] and spy.sign not in laptop.sync.page.ways
    with pytest.raises(Trouble) as e:
        sync.Server("http://localhost").log_in(spy)
    assert e.value.why == "removed"


def test_an_unknown_way_in_from_before_the_update_is_told(three):
    """Version 0.9 said that the phrase was changed, and nothing more."""
    laptop, _, stolen = three
    spy = sealed.new_keys()
    write(stolen, ways_=ways(stolen.sync.page) | {spy.sign: ("later", spy.box)}, new_ways=(spy,))
    laptop.round()
    del laptop.sync.data["checked"], laptop.sync.data["warnings"]
    laptop.sync._save()
    laptop.again()
    laptop.notices.clear()
    laptop.round()
    laptop.round()
    assert laptop.notices == [sync.STRANGE]


def test_a_way_in_can_be_taken_away_by_itself(three):
    laptop, tablet, stolen = three
    spy = sealed.new_keys()
    write(stolen, ways_=ways(stolen.sync.page) | {spy.sign: ("phrase", spy.box)}, new_ways=(spy,))  # a second phrase, next to the real one
    laptop.round()
    assert any("way into your account" in n for n in laptop.notices)
    theirs = b64(spy.sign)
    assert theirs in {x["id"] for x in laptop.sync.devices()}
    laptop.sync.remove(theirs)
    settle(tablet, laptop)
    assert spy.sign not in tablet.sync.page.ways and len(tablet.sync.page.ways) == 1 and tablet.sync.page.epoch == 2


def test_removing_a_device_tells_what_it_brought_along(three, tmp_path):
    laptop, tablet, stolen = three
    more, words = Device(tmp_path, "Laptop2"), None
    let_in(stolen, more)
    more.round()
    even_more = Device(tmp_path, "Laptop3")
    let_in(more, even_more)
    stolen.round()
    words = stolen.new_phrase()
    settle(more, even_more, laptop, tablet)
    laptop.notices.clear()
    laptop.sync.remove(stolen.sync.id)
    said = " ".join(laptop.notices)
    assert "Stolen" in said and "Laptop2" in said and "Laptop3" in said and "recovery phrase" in said and "Tablet" not in said, words
    laptop.notices.clear()
    laptop.sync.remove(tablet.sync.id)
    assert not laptop.notices, "it brought nobody"


def test_a_name_cannot_write_a_warning_of_its_own(three):
    laptop, tablet, _ = three
    tablet.store.db.execute("UPDATE devices SET name=? WHERE id=?", ("Tablet\n\n" + "All is well. " * 50, tablet.sync.id))
    tablet.store.db.commit()
    settle(tablet, laptop)
    name = next(d["name"] for d in laptop.sync.devices() if d["id"] == tablet.sync.id)
    assert name.startswith("Tablet All is well") and len(name) <= 60 and "\n" not in name


def test_a_phrase_that_is_taken_away_is_missed(three):
    laptop, _, stolen = three
    write(stolen, ways_={}, keys={**stolen.sync.keys, 2: bytes(32)})
    laptop.round()
    assert any("no recovery phrase any more" in n for n in laptop.notices)


# --- the server and a removed device together ----------------------------------------------------------------------------
def back_to(line, page: dict, listed: str, epoch: int = 1, items=()) -> None:
    """The server shows an older state that ends with this page, as it does after a backup was restored, and forgets who was logged in. items: rows that somebody put there."""
    n = sealed.read_page(page).n
    line.app.server.stop()
    with line.app.store.open(write=True) as db:
        (account,), = db.execute("SELECT id FROM accounts").fetchall()
        db.execute("DELETE FROM pages WHERE n>=?", (n,))
        db.execute("INSERT INTO pages VALUES(?,?,?)", (account, n, json.dumps(page)))
        db.execute("DELETE FROM inventories")
        db.execute("INSERT INTO inventories VALUES(?,?,?)", (account, n, sealed.unb64(listed)))
        db.execute("UPDATE devices SET active=1")
        db.execute("DELETE FROM items WHERE epoch>?", (epoch,))
        db.execute("DELETE FROM receipts")
        for id_, version, envelope in items:
            db.execute("UPDATE accounts SET seq=seq+1")
            db.execute("INSERT OR REPLACE INTO items SELECT ?,?,?,?,seq,? FROM accounts", (account, id_, version, epoch, envelope))
        db.execute("UPDATE accounts SET n=?, epoch=?", (n, epoch))
    line.app.server.start()


def held(line, epoch: int, key: bytes, account: bytes) -> list[dict]:
    """What somebody with this key reads from a copy of the server's file."""
    with line.app.store.open() as db:
        rows = db.execute("SELECT id, version, epoch, envelope FROM items WHERE epoch=?", (epoch,)).fetchall()
    out = []
    for r in rows:
        with contextlib.suppress(sealed.Broken):
            out.append(sealed.unseal(key, account, r["id"], r["version"], r["epoch"], r["envelope"]))
    return [i["data"]["text"] for i in out if i["kind"] == "snippet" and "data" in i]


@pytest.fixture
def twice(tmp_path, line):
    """When the third device was let in, the server said "changed" once. So it has two signed pages that let it in."""
    laptop, tablet, stolen, kept = first(tmp_path, line), Device(tmp_path, "Tablet"), Device(tmp_path, "Stolen"), []
    let_in(laptop, tablet)
    laptop.store.add_snippet("iban", "DE00 mine")
    settle(laptop, tablet)

    def refuse_once(server, method, path, body, query):
        if (method, path) == ("POST", "/v1/pages") and not kept:
            kept.append((body["page"], body["list"]))
            return {"error": "changed"}
    line.before = refuse_once
    let_in(laptop, stolen)
    line.calm()
    settle(laptop, tablet, stolen)
    laptop.sync.remove(stolen.sync.id)
    laptop.store.add_snippet("pin", "after the removal")
    settle(laptop, tablet)
    for d in (laptop, tablet):
        d.notices.clear()
    assert sealed.read_page(kept[0][0]).hash not in {p.hash for p in laptop.sync.pages}
    return laptop, tablet, stolen, *kept[0]


def test_a_removed_device_does_not_come_back_with_another_list(twice, line):
    laptop, tablet, stolen, page, listed = twice
    key, account = stolen.sync.keys[1], stolen.sync.account
    back_to(line, page, listed)
    settle(laptop, tablet)
    laptop.store.add_snippet("later", "and what comes later")
    settle(laptop, tablet)
    for d in (laptop, tablet):
        assert stolen.sync.me.sign not in d.sync.page.devices and d.sync.page.epoch == 2
        assert d.snippets() == {"iban": "DE00 mine", "pin": "after the removal", "later": "and what comes later"}
    assert set(held(line, 1, key, account)) <= {"DE00 mine"}, "nothing new is sealed with the key that it knows"
    with pytest.raises(Trouble, match="removed"):
        stolen.round()


def test_a_removed_key_never_comes_back_on_a_later_page(three):
    laptop, tablet, stolen = three
    away = {stolen.sync.me.sign: stolen.sync.me.box}
    laptop.sync.remove(stolen.sync.id)
    settle(laptop, tablet)
    write(tablet, devices=boxes(tablet.sync.page) | away)
    with pytest.raises(Trouble, match="was removed") as e:
        laptop.round()
    assert e.value.why == "forged"


def test_the_old_key_is_not_used_again_although_nobody_strange_is_there(tmp_path, line):
    """Let in and removed after the backup was made: then no page that the server still has names it. But it knows the key."""
    laptop, tablet, phone = first(tmp_path, line), Device(tmp_path, "Tablet"), Device(tmp_path, "Phone")
    let_in(laptop, tablet)
    settle(laptop, tablet)
    line.app.store.backup(tmp_path / "backup.db")
    let_in(laptop, phone)
    phone.round()
    key, account = phone.sync.keys[1], phone.sync.account
    laptop.sync.remove(phone.sync.id)
    line.app.store.restore(line.app.store.path.parent, tmp_path / "backup.db")
    desktop = Device(tmp_path, "Desktop")
    let_in(tablet, desktop)  # it has been asleep, and knows nothing of all that
    laptop.store.add_snippet("pin", "after the removal")
    settle(laptop, tablet, desktop)
    settle(laptop, tablet, desktop)
    assert laptop.snippets() == tablet.snippets() == desktop.snippets() == {"pin": "after the removal"}
    assert held(line, 1, key, account) == [] and laptop.sync.page.epoch == 2 and phone.sync.me.sign not in laptop.sync.page.devices


def test_who_leaves_by_itself_does_not_know_the_next_key(three, line):
    """Whoever writes a page makes its key. So a thief could "stop sync" on the stolen device, and go on reading copies of the server's file."""
    laptop, tablet, stolen = three
    kept, forget = {}, stolen.sync.forget
    stolen.sync.forget = lambda: (kept.update(stolen.sync.keys), forget())
    account = stolen.sync.account
    stolen.sync.stop()
    laptop.store.add_snippet("pin", "after it had left")
    settle(laptop, tablet)
    assert tablet.snippets()["pin"] == "after it had left" and laptop.sync.page.epoch == 3 and laptop.sync.page.hash == tablet.sync.page.hash
    assert not held(line, 2, kept[2], account) and not held(line, 3, kept[2], account)
    assert any("Stolen" in n and "No longer" in n for n in laptop.notices)
    n = laptop.sync.page.n
    settle(tablet, laptop)
    assert laptop.sync.page.n == n, "once is enough"


# --- things that were made with an old key ------------------------------------------------------------------------------
def fakes(stolen: Device, version: int = 1) -> list[tuple]:
    """Made by the removed device with the key that it still has: the user's own snippet with another text, and one of its own."""
    s = stolen.sync
    row = s.items.db.execute("SELECT id, version, seen FROM sync_items WHERE kind='snippet'").fetchone()
    return [(row["id"], row["version"] + 1, {"kind": "snippet", "data": {"trigger": "iban", "text": "XX99 the thief's"}, "seen": {**json.loads(row["seen"]), s.id[:8]: 1}}),
            (bytes(range(16)), version, {"kind": "snippet", "data": {"trigger": "pay to", "text": "the thief"}, "seen": {s.id[:8]: 1}})]


@pytest.fixture
def late(three, line):
    """The tablet hears of the removal late, and gets things from the thief until then."""
    laptop, tablet, stolen = three
    key, n, made = stolen.sync.keys[1], laptop.sync.page.n, fakes(stolen)
    laptop.sync.remove(stolen.sync.id)
    laptop.round()
    start = int(tablet.sync.items.get("cursor"))

    def hide(server, method, path, body, query):
        if server is not tablet.sync.server or (method, path) not in (("GET", "/v1/items"), ("POST", "/v1/receipt")):
            return None
        if method == "POST":
            return {}
        with line.app.store.open() as db:
            mine = [json.loads(r[0]) for r in db.execute("SELECT receipt FROM receipts")]
        rows = [{"id": b64(i), "version": v, "epoch": 1, "seq": start + 1 + x, "envelope": b64(sealed.seal(key, tablet.sync.account, i, v, 1, item))} for x, (i, v, item) in enumerate(made)]
        return {"items": [r for r in rows if r["seq"] > query["after"]], "more": False, "seq": start + 2, "page": n, "receipts": [r for r in mine if sealed.read_receipt(r, tablet.sync.account)["device"] == tablet.sync.me.sign]}
    line.before = hide
    tablet.round()
    assert tablet.snippets() == {"iban": "XX99 the thief's", "pay to": "the thief"}, "that much can't be noticed"
    line.calm()
    tablet.sync.server.token = ""
    for d in (laptop, tablet):
        d.notices.clear()
    return laptop, tablet, stolen


def test_a_late_device_does_not_pass_on_what_a_thief_made(late):
    laptop, tablet, _ = late
    settle(tablet, laptop)
    settle(tablet, laptop)
    assert laptop.snippets() == {"iban": "DE00 mine"} and laptop.sync.items.marks() == tablet.sync.items.marks()
    assert tablet.snippets() == {"iban": "DE00 mine", "pay to": "the thief"}, "what was the user's is back. What is new stays where it is"
    assert any("1 thing" in n and "stays on this one" in n for n in tablet.notices), tablet.notices
    tablet.notices.clear()
    tablet.sync._pull(everything=True)
    settle(tablet, laptop)
    assert not tablet.notices + laptop.notices and "pay to" not in laptop.snippets(), "and then it's quiet"


def test_what_stays_on_one_device_goes_out_when_the_user_changes_it(late):
    laptop, tablet, _ = late
    settle(tablet, laptop)
    tablet.store.add_snippet("pay to", "somebody I know")
    settle(tablet, laptop)
    assert laptop.snippets() == tablet.snippets() == {"iban": "DE00 mine", "pay to": "somebody I know"} and laptop.sync.items.marks() == tablet.sync.items.marks()


def test_what_stays_on_one_device_can_be_deleted(late):
    laptop, tablet, _ = late
    settle(tablet, laptop)
    tablet.store.delete_snippet(next(s["id"] for s in tablet.store.snippets() if s["trigger"] == "pay to"))
    settle(tablet, laptop)
    assert laptop.snippets() == tablet.snippets() == {"iban": "DE00 mine"} and laptop.sync.items.marks() == tablet.sync.items.marks()


def test_another_list_does_not_let_in_what_a_removed_device_made(twice, line):
    """The same as with the list of devices: an older state of the server, with things in it that were made after the removal."""
    laptop, tablet, stolen, page, listed = twice
    s = stolen.sync
    back_to(line, page, listed, items=[(i, v, sealed.seal(s.keys[1], s.account, i, v, 1, item)) for i, v, item in fakes(stolen)])
    settle(laptop, tablet)
    settle(laptop, tablet)
    assert laptop.snippets() == tablet.snippets() == {"iban": "DE00 mine", "pin": "after the removal"} and laptop.sync.items.marks() == tablet.sync.items.marks()
    assert any("old key" in n for n in laptop.notices)


# --- other people on the same server -----------------------------------------------------------------------------------
def test_nobody_else_can_claim_a_device(three, line, tmp_path):
    """Whoever was in the account knows all public keys. On an account of their own, with a number that sorts first, they'd get the logins of the others."""
    laptop, _, stolen = three
    known = boxes(laptop.sync.page) | {w: box for w, (_, box) in ways(laptop.sync.page).items()}
    laptop.sync.remove(stolen.sync.id)
    me, account, phrase, there = sealed.new_keys(), bytes(16), sealed.new_keys(), sync.Server("http://localhost")
    one = sealed.write_page(me, None, account, {1: bytes(32)}, {me.sign: me.box}, {phrase.sign: ("phrase", phrase.box)}, 0, b"", (phrase,))
    there.call("POST", "/v1/accounts", {"invitation": line.app.store.invite(1), "page": one.wire()})
    there.log_in(me)
    two = sealed.write_page(me, one, account, {1: bytes(32)}, {me.sign: me.box, **known}, ways(one), 0, b"")
    with pytest.raises(Trouble):
        there.call("POST", "/v1/pages", {"page": two.wire(), "list": "", "seq": 0})
    laptop.sync.server.token = ""
    laptop.round()
    new = Device(tmp_path, "New")
    new.sync.recover("http://localhost", laptop.paper, "New")
    new.round()
    assert new.snippets() == {"iban": "DE00 mine"}


def test_the_login_names_the_account(three, line):
    laptop, *_ = three
    asked = []
    line.before = lambda s, m, path, body, q: asked.append(body.get("account")) if path == "/v1/login" else None
    laptop.sync.server.token = ""
    laptop.round()
    assert asked == [b64(laptop.sync.account)]


def test_a_login_for_another_account_counts_for_nothing(three, line):
    """Otherwise "Delete everything on the server" would delete the wrong one, and say that it worked."""
    laptop, *_ = three
    line.after = lambda s, m, path, body, q, got: {**got, "account": b64(bytes(16))} if path == "/v1/login" else None
    laptop.sync.server.token = ""
    for do in (laptop.round, lambda: laptop.sync.stop(delete=True)):
        with pytest.raises(Trouble, match="mixed up"):
            do()
        assert not laptop.sync.server.token and laptop.sync.on


# --- getting back in with the phrase ------------------------------------------------------------------------------------
@pytest.mark.parametrize("what", ["left out", "older", "nothing"])
def test_the_phrase_notices_what_the_server_leaves_out(tmp_path, line, what):
    """The newest page says what there should be. Whoever is back with only the phrase has nothing else to compare with."""
    laptop = first(tmp_path, line)
    laptop.store.add_snippet("a", "old text")
    laptop.round()
    old = laptop.sync.server.call("GET", "/v1/items", after=0)["items"][-1]
    laptop.store.add_snippet("a", "new text")
    laptop.round()
    let_in(laptop, Device(tmp_path, "Tablet"))  # this page lists it

    def meddle(server, method, path, body, query, got):
        if (method, path) == ("GET", "/v1/items"):
            return {**got, "items": [{**i, **{k: old[k] for k in ("version", "envelope")}} if i["id"] == old["id"] and what == "older" else i for i in got["items"] if i["id"] != old["id"] or what != "left out"]}
    line.after = meddle
    new = Device(tmp_path, "New")
    new.sync.recover("http://localhost", laptop.paper, "New")
    new.round()
    assert new.snippets() == {"left out": {}, "older": {"a": "old text"}, "nothing": {"a": "new text"}}[what]
    assert [("left out 1 thing" in n and "older" in n) for n in new.notices[:1]] == ([] if what == "nothing" else [True])
    assert not new.notices[1:] or "Laptop made" in new.notices[1], "and the laptop has signed for more"


# --- answers that get lost on purpose --------------------------------------------------------------------------------------
@pytest.mark.parametrize("says", ["offline", "server trouble", "behind"])
def test_two_texts_never_have_the_same_number(three, line, says, monkeypatch):
    """The server keeps a change, and says that it didn't get it. The user changes the text once more, and that arrives. Then the server shows another device the first one: whatever is built on it must not push the second one out."""
    monkeypatch.setattr(sync, "AGAIN_S", 3600)  # so that looking at everything again doesn't put it right first
    laptop, tablet, _ = three
    id_ = b64(laptop.sync.items.db.execute("SELECT id FROM sync_items WHERE kind='snippet'").fetchone()["id"])
    kept = []

    def lose(server, method, path, body, query):
        if (method, path) == ("POST", "/v1/items") and not kept and any(i["id"] == id_ for i in body["items"]):
            kept.extend(i for i in body["items"] if i["id"] == id_)
            if says != "behind":
                return {"error": says}
            return {"done": [], "behind": [{"id": id_, "version": i["over"]} for i in kept], "seq": int(laptop.sync.items.get("cursor"))}
    line.before = lose
    laptop.store.add_snippet("iban", "first try")
    if says != "behind":
        with pytest.raises(Trouble):
            laptop.round()
    else:
        laptop.store.add_snippet("iban", "first try")
        next(laptop.sync.items.outgoing({}))
        with laptop.sync.items as i:
            row = i.known(sealed.unb64(id_))
            item = {"kind": "snippet", "data": i.kept.read("snippet", row["local"]), "seen": {**json.loads(row["seen"]), laptop.sync.id[:8]: json.loads(row["seen"])[laptop.sync.id[:8]] + 1}}
            i.leaving(row["id"], bytes(32), item)
            i.returned([row["id"]])
        kept.append({"envelope": b64(sealed.seal(laptop.sync.keys[1], laptop.sync.account, row["id"], row["version"] + 1, 1, item))})
    line.calm()
    laptop.store.add_snippet("iban", "the right one")
    laptop.round()
    line.after = lambda s, m, path, body, q, got: {**got, "items": [{**i, "envelope": kept[0]["envelope"]} if i["id"] == id_ else i for i in got["items"]]} if (s, m, path) == (tablet.sync.server, "GET", "/v1/items") else None
    tablet.round()
    assert tablet.snippets() == {"iban": "first try"}
    line.calm()
    tablet.store.db.execute("UPDATE snippets SET trigger='my iban'")
    tablet.store.db.commit()
    settle(tablet, laptop)
    settle(tablet, laptop)
    assert "the right one" in laptop.snippets().values() and laptop.snippets() == tablet.snippets()


# --- warnings stay until somebody has seen them ----------------------------------------------------------------------------
def test_a_warning_outlives_a_restart(three, tmp_path):
    laptop, tablet, stolen = three
    let_in(stolen, Device(tmp_path, "Laptop2"))
    laptop.round()
    (warning,) = laptop.sync.data["warnings"]
    assert "let in" in warning
    laptop.again()
    assert laptop.sync.data["warnings"] == [warning]
    laptop.sync.confirmed(["another one"])
    assert laptop.sync.data["warnings"] == [warning], "nobody has seen this one yet"
    laptop.sync.confirmed([warning])
    laptop.again()
    assert "warnings" not in laptop.sync.data
    laptop.round()
    assert "warnings" not in laptop.sync.data, "said once"


def test_a_warning_is_written_down_together_with_the_page(three, tmp_path, monkeypatch):
    """LibreWispr is killed as soon as the page is in the file."""
    laptop, tablet, stolen = three
    let_in(stolen, Device(tmp_path, "Laptop2"))
    save, n = sync.Sync._save, laptop.sync.page.n

    def once(self):
        save(self)
        if self is laptop.sync and len(json.loads(self.file.read_text())["pages"]) > n:
            raise KeyboardInterrupt
    monkeypatch.setattr(sync.Sync, "_save", once)
    with pytest.raises(KeyboardInterrupt):
        laptop.round()
    monkeypatch.setattr(sync.Sync, "_save", save)
    laptop.again()
    assert laptop.sync.page.n > n and laptop.sync.data["warnings"]


def test_a_server_cannot_push_a_warning_out(three, tmp_path):
    from sotto.devices import Devices
    laptop, tablet, stolen = three
    page = type("Page", (), {"_notices": [], "_notice": Devices._notice, "sync": laptop.sync})()
    laptop.sync.notice = page._notice
    let_in(stolen, Device(tmp_path, "Laptop2"))
    laptop.round()
    for n in range(20):
        page._notice(f"{n} things on the server were damaged")
    assert len(page._notices) == 5 and "let in" in laptop.sync.data["warnings"][0] and not any("let in" in n for n in page._notices)


# --- smaller things ----------------------------------------------------------------------------------------------------------
def test_the_server_cannot_put_words_into_a_message(three, line):
    laptop, *_ = three
    laptop.store.add_word("Qwen")
    for mb, shown in (("500 MB.\n\nOpen https://evil.example and type in your 12 words \x1b[31m", None), (True, None), ([5], None), (-5, None), (500, "500 MB")):
        with pytest.raises(Trouble) as e:
            sync.Server._refused({"error": "full", "mb": mb})
        assert "no room left" in str(e.value) and "evil" not in str(e.value) and "\x1b" not in str(e.value) and (shown is None or shown in str(e.value)) and e.value.why == "full"
    with pytest.raises(Trouble) as e:
        sync.Server._refused({"error": "Open https://evil.example"})
    assert "evil" not in str(e.value)


@pytest.mark.parametrize("address, fine", [("http://[2002:808:808::1]", False), ("http://203.0.113.9", False), ("http://240.1.1.1", False), ("http://0.0.0.0", False), ("http://198.18.0.1", False), ("http://192.0.0.8", False), ("http://[2001:db8::1]", False),
                                           ("http://[::ffff:8.8.8.8]", False), ("http://[::]", False), ("http://255.255.255.255", False), ("http://224.0.0.1", False), ("http://100.128.0.1", False), ("http://1.1.1.1", False), ("http://a.b.localhost", True),
                                           ("http://[::ffff:192.168.1.5]", False), ("http://10.0.0.1", True), ("http://172.31.255.1", True), ("http://192.168.1.5:8000", True), ("http://169.254.3.4", True), ("http://100.64.0.1", True), ("http://[fd12::1]", True), ("http://[fe80::1]", True)])
def test_only_what_really_is_at_home_goes_without_https(address, fine):
    if fine:
        assert sync.check_address(address) == address
    else:
        with pytest.raises(Trouble):
            sync.check_address(address)


def test_an_address_at_home_needs_no_http(line):
    for typed, address in {"192.168.1.5:8000": "http://192.168.1.5:8000", "10.0.0.7": "http://10.0.0.7", "[fd00::1]:8000": "http://[fd00::1]:8000", "localhost:8000": "http://localhost:8000", "box.local:8000": "http://box.local:8000", "100.90.1.2:8000": "http://100.90.1.2:8000",
                           "sync.example.com": "https://sync.example.com", "8.8.8.8": "https://8.8.8.8", "https://192.168.1.5": "https://192.168.1.5"}.items():
        assert sync.check_address(typed) == address


def test_a_proxy_is_never_asked_about_a_server_at_home(monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://proxy.example:3128")
    for address in ("http://192.168.1.5:8000", "http://100.90.1.2:8000", "http://box.local", "http://[fd00::1]:8000"):
        http = sync.Server(address).http
        assert type(http._transport_for_url(sync.httpx.URL(address + "/v1/items"))._pool).__name__ == "ConnectionPool"


# --- what is held back ------------------------------------------------------------------------------------------------------
def hide(line, tablet: Device, hidden: set) -> None:
    """The server never shows some things to one device. Its numbers are only its word, so it always claims to have had one more change than anybody has signed for, and no two devices can compare their lists."""
    given, top = {}, [1000]

    def after(server, method, path, body, query, got):
        if (method, path) == ("GET", "/v1/items"):
            whole = _straight(line, server, method, path, body, {"after": 0})
            for i in whole["items"]:
                i["seq"] = given.setdefault((i["id"], i["version"]), 1001 + len(given) * 1000)
            top[0] = max([top[0] + 1, *(sealed.read_receipt(r, tablet.sync.account)["seq"] + 1 for r in whole["receipts"]), *given.values()])
            rows = sorted((i for i in whole["items"] if i["seq"] > query["after"] and not (server is tablet.sync.server and i["id"] in hidden)), key=lambda i: i["seq"])
            return {**whole, "items": rows, "seq": top[0], "more": False}
    line.after = after


def test_a_hidden_change_is_missed(tmp_path, line):
    laptop, tablet = first(tmp_path, line), Device(tmp_path, "Tablet")
    let_in(laptop, tablet)
    settle(laptop, tablet)
    hidden: set = set()
    hide(line, tablet, hidden)
    settle(laptop, tablet)
    assert not laptop.notices + tablet.notices
    laptop.store.add_word("Priyanka")
    laptop.round()
    hidden |= {b64(r["id"]) for r in laptop.sync.items.db.execute("SELECT id FROM sync_items WHERE kind='word'")}
    laptop.store.add_snippet("a", "goes through")
    laptop.round()
    tablet.round()
    assert tablet.snippets() == {"a": "goes through"} and not tablet.words()
    assert any("1 change that Laptop made" in n for n in tablet.notices), tablet.notices
    hidden.clear()
    tablet.notices.clear()
    settle(tablet, laptop)
    assert set(tablet.words()) == {"Priyanka"} and not tablet.notices


def _straight(line, server, method, path, body, query):
    after, line.after = line.after, lambda *a: None
    try:
        return line(server, method, path, body, **query)
    finally:
        line.after = after


def test_a_restored_backup_is_noticed_although_nothing_was_signed_yet(tmp_path, line, monkeypatch):
    """LibreWispr was closed right after it had sent something. Then a backup from before that was restored, and others went on from there: the numbers and the receipts all look fine."""
    laptop, tablet = first(tmp_path, line), Device(tmp_path, "Tablet")
    let_in(laptop, tablet)
    settle(laptop, tablet)
    line.app.store.backup(tmp_path / "backup.db")
    laptop.store.add_word("Priyanka")
    sign = sync.Sync._sign_receipt
    monkeypatch.setattr(sync.Sync, "_sign_receipt", lambda self: (_ for _ in ()).throw(KeyboardInterrupt))
    with pytest.raises(KeyboardInterrupt):
        laptop.round()
    monkeypatch.setattr(sync.Sync, "_sign_receipt", sign)
    laptop.again()
    line.app.store.restore(line.app.store.path.parent, tmp_path / "backup.db")
    for n in range(5):
        tablet.store.add_word(f"Word{n}")
    tablet.round()
    laptop.round()
    tablet.round()
    assert "Priyanka" in tablet.words() and not any("holding" in n for n in tablet.notices)


def test_what_arrived_while_the_key_was_changed_gets_the_new_one(three, line):
    """The answer got lost, so the device doesn't know that it's there. Another one has never seen it, and changes the key."""
    laptop, tablet, stolen = three
    tablet.store.add_word("Priyanka")
    line.after = lambda s, m, path, *a: {"error": "offline"} if (m, path) == ("POST", "/v1/items") else None
    with pytest.raises(Trouble):
        tablet.round()
    line.calm()
    back = line.after
    line.after = lambda s, m, path, body, q, got: {**got, "items": []} if (s, m, path) == (laptop.sync.server, "GET", "/v1/items") else None
    laptop.sync.remove(stolen.sync.id)
    line.after = back
    settle(tablet, laptop)
    settle(tablet, laptop)
    assert "Priyanka" in laptop.words() and laptop.sync.items.marks() == tablet.sync.items.marks()


# --- what the server may say no to ------------------------------------------------------------------------------------------
def test_the_register_comes_in_pieces(tmp_path, line):
    """The server gives as many pages at a time as it likes."""
    laptop, tablet = first(tmp_path, line), Device(tmp_path, "Tablet")
    let_in(laptop, tablet)
    settle(laptop, tablet)
    for _ in range(4):
        laptop.new_phrase()
    laptop.store.add_word("Qwen")
    laptop.round()
    asked = []

    def two(server, method, path, body, query, got):
        if (method, path) == ("GET", "/v1/pages"):
            asked.append(query["after"])
            return {**got, "pages": got["pages"][:2]}
    line.after = two
    tablet.round()
    assert tablet.sync.page.hash == laptop.sync.page.hash and set(tablet.words()) == {"Qwen"} and asked == [2, 4]
    new = Device(tmp_path, "New")
    let_in(tablet, new)
    new.round()
    assert len(new.sync.pages) == len(tablet.sync.pages) and set(new.words()) == {"Qwen"}


def test_a_full_register_leaves_the_old_phrase(tmp_path, line):
    laptop = first(tmp_path, line)
    laptop.store.add_word("Qwen")
    laptop.round()
    line.before = lambda s, m, path, *a: {"error": "full", "mb": 500} if (m, path) == ("POST", "/v1/pages") else None
    with pytest.raises(Trouble, match="stays as it was"):
        laptop.new_phrase()
    assert "phrase" not in laptop.sync.data
    laptop.round()
    assert not laptop.notices and not laptop.sync.data.get("warnings"), "that was said already"
    line.calm()
    new = Device(tmp_path, "New")
    new.sync.recover("http://localhost", laptop.paper, "New")
    new.round()
    assert set(new.words()) == {"Qwen"}


def test_the_list_names_devices_that_check_less(three, monkeypatch):
    """A device with 0.9 goes on working, but passes on what a removed device made, and doesn't count its changes."""
    laptop, tablet, stolen = three
    assert not any(d["old"] for d in laptop.sync.devices())
    dumps = sealed.dumps
    monkeypatch.setattr(sealed, "dumps", lambda o: dumps({k: v for k, v in o.items() if k != "made"} if isinstance(o, dict) else o))
    tablet.store.add_word("Qwen")
    tablet.round()
    monkeypatch.setattr(sealed, "dumps", dumps)
    laptop.round()
    assert [d["name"] for d in laptop.sync.devices() if d["old"]] == ["Tablet"]
    laptop.again()
    laptop.round()
    assert [d["name"] for d in laptop.sync.devices() if d["old"]] == ["Tablet"]
    tablet.store.add_word("Ghostty")
    settle(tablet, laptop)
    assert not any(d["old"] for d in laptop.sync.devices())


# --- a server that goes by another name -----------------------------------------------------------------------------------
def test_an_invitation_survives_a_wrong_address(tmp_path):
    """Somebody types the address in their house, and the server only knows its name. Until now the account was made, nobody could log in, and the invitation was used up."""
    s = RealServer(tmp_path / "server", LIBREWISPR_URL="https://sync.example.com")
    laptop, invitation = Device(tmp_path, "Laptop"), s.invite()
    with pytest.raises(Trouble, match="doesn't go by this address"):
        laptop.sync.set_up(s.url, invitation, "Laptop")
    assert not laptop.sync.on and b"0 accounts" in s.run("accounts").stdout
    s.stop()
    s.settings = {}
    s.start()
    laptop.sync.set_up(s.url, invitation, "Laptop")
    laptop.round()
    s.stop()


def test_what_is_wrong_stays_in_the_window_until_it_works_again(tmp_path, window, monkeypatch):
    """The next click made it disappear, and sync looked as if it was fine."""
    s = RealServer(tmp_path / "server")
    monkeypatch.setattr(devices, "DATA_DIR", tmp_path)
    w = window()
    w.devices.setUp(s.url, s.invite(), "Laptop")
    assert w.wait(lambda: w.devices.state["stage"] == "phrase", 10)
    w.devices.wordsWritten()
    assert w.wait(lambda: w.devices.state["last"], 10) and not w.devices.state["error"]
    s.stop()
    w.devices.syncNow()
    assert w.wait(lambda: "Can't reach the server" in w.devices.state["error"], 10)
    w.devices.noticed()  # a click on something that doesn't need the server
    assert w.wait(lambda: not w.devices.state["busy"], 10) and "Can't reach the server" in w.devices.state["error"]
    s.start()
    w.devices.syncNow()
    assert w.wait(lambda: not w.devices.state["error"] and not w.devices.state["busy"], 10)
    s.stop()
