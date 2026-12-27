"""What people see of sync, in the window and in the terminal: what it says when something has happened, and what it never passes on."""
import shlex
import sqlite3
import time

import pytest

from sotto import devices, sync, sync_cli
from sotto.sync import ComeIn, LetIn, Trouble, read_link
from syncing import Device, RealServer, Tables, settle

STATE = {**devices.NOTHING, "on": True, "server": "https://a.example", "devices": [{"id": "x", "name": "Laptop", "here": True, "seen": "just now"}, {"id": "y", "name": "Phone", "here": False, "seen": "Today, 3:05 PM"}]}


def say(monkeypatch, state: dict) -> list:
    """The app has this state. Returns what it's asked for."""
    asked = []
    monkeypatch.setattr(sync_cli, "ask", lambda q: asked.append(q) or {"sync": state})
    return asked


# --- the terminal ---------------------------------------------------------------------------------------------------------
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


def test_joining_asks_for_the_link(monkeypatch):
    asked = []
    monkeypatch.setattr(sync_cli, "_do", lambda act="", **k: asked.append((act, k)) or {"stage": ""})
    monkeypatch.setattr(sync_cli, "_meet", lambda s: None)
    monkeypatch.setattr("builtins.input", lambda q: " sotto:join?x ")
    assert sync_cli.command(["join"]) == 0 and asked[0][1]["address"] == "sotto:join?x"
    assert sync_cli.command(["join", "192.168.1.5:8000", "K7QM-2XPD"]) == 0 and asked[1][1]["code"] == "K7QM-2XPD"


def test_names_from_elsewhere_cannot_write_on_the_terminal(monkeypatch, capsys):
    bad = "\x1b[2J\x1b]0;x\x07Laptop\r\u202e\nfake"
    say(monkeypatch, {**STATE, "error": bad, "notices": [bad], "devices": [{"name": bad, "here": False, "seen": ""}], "differ": [{"n": 1, "mine": bad, "theirs": bad}]})
    assert sync_cli.command([]) == 0 and sync_cli.command(["differences"]) == 0
    out = "".join(capsys.readouterr())
    assert "Laptop" in out and not any(c in out for c in "\x1b\x07\r\u202e") and "\nfake" not in out


@pytest.mark.parametrize("lost, says", [("ended", "started over"), ("unknown", "doesn't know this computer"), ("old", "Since version 0.10")])
def test_it_says_what_to_do_when_the_account_is_gone(monkeypatch, capsys, lost, says):
    say(monkeypatch, {**STATE, "lost": lost, "on": lost != "old"})
    assert sync_cli.command([]) == 0
    out = capsys.readouterr().out
    assert says in out and "`librewispr sync startover`" in out and "stays" in out


@pytest.mark.parametrize("args", [["startover"], ["remove", "Phone"], ["remove"]])
def test_somebody_who_wants_to_remove_a_device_is_led_to_it(monkeypatch, capsys, args):
    asked = say(monkeypatch, {**STATE, "words": " ".join(["word"] * 12)})
    monkeypatch.setattr("builtins.input", lambda q: "n")
    assert sync_cli.command(args) == 1 and not asked and "Nothing was changed" in capsys.readouterr().err
    monkeypatch.setattr("builtins.input", lambda q: "y")
    assert sync_cli.command(args) == 0 and [q["act"] for q in asked if q.get("act")] == ["startover", "written"]
    out = capsys.readouterr().out
    assert "nothing on them is lost" in out and "12. word" in out and "sync connect" in out


def test_choosing_in_the_terminal(monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda q: "y")
    asked = say(monkeypatch, {**STATE, "differ": [{"n": 7, "mine": "Snippet “sig”: Best", "theirs": "Snippet “sig”: Cheers"}], "aside": [{"day": "Today", "what": "300 dictations and 25 recordings", "first": 5.5, "last": 7.5}, {"day": "Yesterday", "what": "1 word", "first": 1, "last": 1}], "lot": True, "before": True})
    assert sync_cli.command([]) == 0
    out = capsys.readouterr().out
    assert "1 thing differed" in out and "deleted a lot at once" in out and "30 days" in out
    assert sync_cli.command(["differences", "use", "7"]) == sync_cli.command(["differences", "leave"]) == sync_cli.command(["deleted", "back", "1"]) == sync_cli.command(["deleted", "forget"]) == sync_cli.command(["joined"]) == 0
    acts = [{k: v for k, v in q.items() if k != "do"} for q in asked if q.get("act")]
    assert acts == [{"act": "choose", "n": 7, "mine": True}, {"act": "choose", "n": 0, "mine": False}, {"act": "back", "first": 5.5, "last": 7.5}, {"act": "forget"}, {"act": "joined"}]
    capsys.readouterr()
    assert sync_cli.command(["deleted"]) == 0 and "1. Today: 300 dictations and 25 recordings\n2. Yesterday: 1 word" in capsys.readouterr().out
    assert sync_cli.command(["deleted", "back", "3"]) == 1 and "no such number" in capsys.readouterr().err
    monkeypatch.setattr("builtins.input", lambda q: "")
    assert sync_cli.command(["deleted", "forget"]) == 1 and "Nothing was changed" in capsys.readouterr().err and sum(q.get("act") == "forget" for q in asked) == 1
    assert sync_cli.command(["differences", "use", "x"]) == sync_cli.command(["deleted", "back"]) == sync_cli.command(["deleted", "no"]) == 2


# --- links, codes and addresses -----------------------------------------------------------------------------------------------
def test_a_link_says_everything_once():
    key = "A" * 43
    good = f"sotto:join?server=https%3A%2F%2Fa.example&room=ABCDEFGH&key={key}"
    assert read_link(good)["room"] == "ABCDEFGH"
    for wrong in (good + f"&key={key}", good.replace("room=", "room=AAAAAAAA&room="), good.replace("server=", "server=https%3A%2F%2Fb.example&server="), good.replace(f"&key={key}", ""), good.replace(key, "AAAA"),
                  good.replace("ABCDEFGH", "ABCDEFGH%27"), good + "&key="):
        with pytest.raises(Trouble):
            read_link(wrong)


def test_a_code_that_was_typed_wrong_is_never_sent(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(sync.Server, "call", lambda self, *a, **k: asked.append(a))
    for typed in ("ABCD", "ABCD-EFGHJ", "ABCD-EFG'", ""):
        with pytest.raises(Trouble, match="8 letters"):
            ComeIn(Device(tmp_path, "New").sync, "http://localhost", typed, "New")
    assert not asked


@pytest.mark.parametrize("address, fine", [("http://[2002:808:808::1]", False), ("http://203.0.113.9", False), ("http://240.1.1.1", False), ("http://0.0.0.0", False), ("http://198.18.0.1", False), ("http://192.0.0.8", False), ("http://[2001:db8::1]", False),
                                           ("http://[::ffff:8.8.8.8]", False), ("http://[::]", False), ("http://255.255.255.255", False), ("http://224.0.0.1", False), ("http://100.128.0.1", False), ("http://1.1.1.1", False), ("http://a.b.localhost", True),
                                           ("http://[::ffff:192.168.1.5]", False), ("http://10.0.0.1", True), ("http://172.31.255.1", True), ("http://192.168.1.5:8000", True), ("http://169.254.3.4", True), ("http://100.64.0.1", True), ("http://[fd12::1]", True), ("http://[fe80::1]", True)])
def test_only_what_really_is_at_home_goes_without_https(address, fine):
    if fine:
        assert sync.check_address(address) == address
    else:
        with pytest.raises(Trouble):
            sync.check_address(address)


def test_a_proxy_is_never_asked_about_a_server_at_home(monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://proxy.example:3128")
    for address in ("http://192.168.1.5:8000", "http://100.90.1.2:8000", "http://box.local", "http://[fd00::1]:8000"):
        http = sync.Server(address).http
        assert type(http._transport_for_url(sync.httpx.URL(address + "/v3/items"))._pool).__name__ == "ConnectionPool"


def test_an_invitation_survives_a_wrong_address(tmp_path):
    """Somebody types the address in their house, and the server only knows its name."""
    s = RealServer(tmp_path / "server", LIBREWISPR_URL="https://sync.example.com")
    laptop, invitation = Device(tmp_path, "Laptop"), s.invite()
    with pytest.raises(Trouble, match="doesn't go by this address"):
        laptop.sync.begin("Laptop", s.url, invitation)
    assert not laptop.sync.on and b"0 accounts" in s.run("accounts").stdout
    s.stop()
    s.settings = {}
    s.start()
    laptop.sync.begin("Laptop", s.url, invitation)
    laptop.round()
    s.stop()


# --- the window -----------------------------------------------------------------------------------------------------------------
@pytest.fixture
def app(tmp_path, monkeypatch, window):
    """The app itself, and a server."""
    s = RealServer(tmp_path / "server", LIBREWISPR_TEST_UNLIMITED="1")
    monkeypatch.setattr(devices, "DATA_DIR", tmp_path)
    monkeypatch.setattr(devices, "LOOK_S", 0.05)
    w = window()
    w.server = s
    w.state = lambda: w.devices.state
    w.done = lambda ok=lambda: True, seconds=15: w.wait(lambda: not w.state()["busy"] and ok(), seconds) or pytest.fail(str(w.state()))
    yield w
    w.devices.shutdown()
    s.stop()


def on(w) -> None:
    w.devices.setUp(w.server.url, w.server.invite(), "Laptop")
    w.done(lambda: w.state()["stage"] == "phrase")
    w.devices.wordsWritten()
    w.done(lambda: w.state()["last"] and not w.state()["unwritten"])


def joins(w, d: Device) -> None:
    """Another device comes in."""
    w.devices.connectDevice(True)
    w.done(lambda: w.state()["link"])
    link = read_link(w.state()["link"])
    guest = ComeIn(d.sync, link["server"], link["room"], d.name, link["key"])
    w.done(lambda: (guest.look() if guest.stage == "waiting" else None, w.state()["stage"] == guest.stage == "check")[1])
    assert w.state()["number"].replace(" ", "") == guest.number
    guest.yes()
    w.devices.answer(True)
    w.done(lambda: (guest.look() if guest.stage != "done" else None, guest.stage == "done" and w.state()["stage"] == "")[1])


def test_a_stolen_device_from_beginning_to_end(app, tmp_path):
    """As somebody does it whose phone was stolen an hour ago, with nothing but what is in the window."""
    w = app
    on(w)
    w.store.add_snippet("sig", "Best")
    phone, tablet = Device(tmp_path, "Phone"), Device(tmp_path, "Tablet")
    joins(w, phone)
    joins(w, tablet)
    settle(phone, tablet)
    w.devices.syncNow()
    w.done(lambda: len(w.state()["devices"]) == 3)
    assert [d["name"] for d in w.state()["devices"]] == ["Laptop", "Phone", "Tablet"] and w.state()["warnings"] == [] and not w.state()["lost"]
    old = w.server.run("accounts").stdout
    w.devices.startOver("")
    w.done(lambda: w.state()["stage"] == "phrase")
    assert len(w.state()["words"].split()) == 12 and w.state()["before"] and [d["name"] for d in w.state()["devices"]] == ["Laptop"] and not w.state()["error"] and not w.state()["notices"]
    w.devices.wordsWritten()
    w.done(lambda: not w.state()["unwritten"])
    for d in (phone, tablet):
        with pytest.raises(Trouble, match="started over"):
            d.round()
    joins(w, tablet)
    settle(tablet)
    w.store.add_snippet("pin", "after")
    w.devices.syncNow()
    w.done(lambda: len(w.state()["devices"]) == 2)
    tablet.round()
    assert tablet.snippets() == {"sig": "Best", "pin": "after"} and "pin" not in phone.snippets()
    w.devices.allJoined()
    w.done(lambda: not w.state()["before"])
    assert old.count(b"device") == 1 and w.server.run("accounts").stdout.count(b"ended") == 1


def test_the_other_one_started_over(app, tmp_path):
    w = app
    on(w)
    tablet = Device(tmp_path, "Tablet")
    joins(w, tablet)
    tablet.store.add_snippet("sig", "of the tablet")
    tablet.start_over()
    tablet.round()
    w.store.add_snippet("sig", "of the laptop")
    w.store.add_word("Only")
    w.devices.syncNow()
    w.done(lambda: w.state()["lost"] == "ended")
    assert not w.state()["error"] and "started over" in w.state()["warnings"][0] and w.state()["on"]
    host = LetIn(tablet.sync)
    w.devices.join(host.link, "", "")
    w.done(lambda: (host.look() if host.stage != "check" else None, w.state()["stage"] == "check")[1])
    host.yes()
    w.devices.answer(True)
    w.done(lambda: (host.look() if host.stage != "done" else None, w.state()["last"] and not w.state()["lost"] and w.state()["stage"] == "")[1])
    w.done(lambda: w.state()["differ"])
    assert [("of the laptop" in d["mine"], "of the tablet" in d["theirs"]) for d in w.state()["differ"]] == [(True, True)] and "different here" in w.state()["warnings"][0]
    w.devices.choose(w.state()["differ"][0]["n"], True)
    w.done(lambda: not w.state()["differ"] and not w.state()["warnings"])
    settle(tablet)
    assert tablet.snippets() == {"sig": "of the laptop"} and "Only" in tablet.words() and [d["name"] for d in w.state()["devices"]] == ["Laptop", "Tablet"], "it keeps its name"


def test_what_is_wrong_stays_in_the_window_until_it_works_again(app):
    w = app
    on(w)
    w.server.stop()
    w.devices.syncNow()
    w.done(lambda: "Can't reach the server" in w.state()["error"])
    w.devices.noticed()  # a click on something that doesn't need the server
    w.done(lambda: "Can't reach the server" in w.state()["error"])
    w.server.start()
    w.devices.syncNow()
    w.done(lambda: not w.state()["error"])


def test_home_says_when_nothing_has_synced_for_a_week(app, monkeypatch):
    """The certificate has run out, say, or the server moved. In the settings alone, nobody would see that."""
    w = app
    on(w)
    w.server.stop()
    w.devices.syncNow()
    w.done(lambda: w.state()["error"])
    assert not w.state()["warnings"]
    w.devices.shutdown()
    w.devices._thread = None
    now = time.time
    monkeypatch.setattr(time, "time", lambda: now() + 8 * 86400)
    w.devices._begin()
    w.done(lambda: w.state()["warnings"] and w.state()["error"])
    assert "more than a week" in w.state()["warnings"][0] and w.state()["last"], "it knows when it last worked, also after it was closed"
    w.server.start()
    w.devices.syncNow()
    w.done(lambda: not w.state()["error"] and not w.state()["warnings"])


def test_a_lost_account_offers_all_ways_back(app, tmp_path):
    """Somebody with one computer has put back an old folder: only the 12 words help then."""
    w = app
    on(w)
    other = Device(tmp_path, "Other")
    joins(w, other)
    other.store.add_word("Newer")
    words = other.start_over()
    other.round()
    w.devices.syncNow()
    w.done(lambda: w.state()["lost"] == "ended")
    w.page("settings")
    w.find("Use the 12 words").click()
    w.wait()
    assert w.find("Get back in") and not w.complaints
    w.devices.recover(w.server.url, words, "")
    w.done(lambda: not w.state()["lost"] and "Newer" in {x["word"] for x in w.store.words()})


def test_a_code_that_ran_out(app, monkeypatch):
    """The device that showed it says so, and it's this one that has to make a new one."""
    w = app
    on(w)
    w.devices.connectDevice(True)
    w.done(lambda: w.state()["link"])
    monkeypatch.setattr(sync.Meeting, "_notes", lambda s: (_ for _ in ()).throw(Trouble(sync.SAYS["room"], "room")))
    w.done(lambda: w.state()["stage"] == "" and w.state()["error"])
    assert "on the one that already syncs" in w.state()["error"]


def test_an_invitation_is_asked_for_only_if_the_server_wants_one(app):
    w = app
    on(w)
    number = w.server.run("accounts").stdout.split()[0].decode()
    w.server.run("remove", number)
    w.devices.syncNow()
    w.done(lambda: w.state()["lost"] == "unknown")
    assert not w.state()["invite"] and "doesn't know this computer" in w.state()["warnings"][0]
    w.devices.startOver("")
    w.done(lambda: w.state()["invite"])
    assert "invitation" in w.state()["error"]
    w.devices.startOver(f"sotto:setup?server={w.server.url}&invite={w.server.invite()}")
    w.done(lambda: w.state()["stage"] == "phrase" and not w.state()["invite"] and not w.state()["lost"])


def test_words_that_a_backup_brings_back_in_the_window(app, tmp_path, monkeypatch, capsys):
    w = app
    on(w)
    w.server.run("backup", str(tmp_path / "old.db"))
    w.devices.newPhrase()
    w.done(lambda: w.state()["stage"] == "phrase")
    w.devices.wordsWritten()
    w.done(lambda: w.state()["stage"] == "" and not w.state()["warnings"])
    Tables.restore(w.server.folder, tmp_path / "old.db")
    w.devices.syncNow()
    w.done(lambda: w.state()["back"])
    assert "earlier 12 words count again" in w.state()["warnings"][0]
    w.page("settings")
    assert any("Whoever has that paper" in str(c.property("text")) for c in w.items()) and not w.complaints
    say(monkeypatch, {**STATE, "unwritten": True, "back": True})
    assert sync_cli.command([]) == 0 and "earlier 12 words count again" in capsys.readouterr().out
    w.devices.newPhrase()
    w.done(lambda: w.state()["stage"] == "phrase")
    w.devices.wordsWritten()
    w.done(lambda: w.state()["stage"] == "" and not w.state()["back"] and not w.state()["warnings"])


def test_the_sound_of_a_dictation_is_put_aside_with_it(app, tmp_path):
    w = app
    on(w)
    w.hub.set("keep_said", 7)
    w.devices.switch("history", True)
    w.done()
    tablet = Device(tmp_path, "Tablet")
    joins(w, tablet)
    tablet.sync.switch("history", True)
    replay = w.hub.replay

    def say(words):
        n = w.store.add(words.lower(), words, "Slack", 5, 500, True, True, kind="work", plain=words)
        replay.keep(n, b"\1\0" * 32000)
        assert w.wait(lambda: replay.of(w.store.entry(n)), 5)

    def gone():
        settle(tablet)
        tablet.store.delete_history()
        tablet.round()
        w.devices.syncNow()
        w.done(lambda: w.state()["aside"])
        w.wait(seconds=0.2)
        assert not w.store.history()
    say("What I said this morning")
    w.devices.syncNow()
    w.done()
    gone()
    assert len(replay.there()) == 1, "its sound is still here"
    say("And this is new")  # and has the number of the one before
    w.devices.bringBack(0, 1e12)
    w.done(lambda: not w.state()["aside"])
    w.wait(seconds=0.2)
    assert len({replay.of(w.store.entry(h["id"])) for h in w.store.history()} - {None}) == 2 and [h["sound"] for h in w.hub._rows.rows] == [True, True]
    gone()
    w.devices.forgetAside()
    w.done(lambda: not w.state()["aside"])
    assert not replay.there(), "it went for good, with the text"
    say("One more")
    w.devices.syncNow()
    w.done()
    gone()
    w.hub.set("keep_said", 1)
    assert len(replay.there()) == 1
    with w.store.db:
        w.store.db.execute("UPDATE aside SET said=said-90000")
    w.hub.prune()
    assert not replay.there() and w.state()["aside"], "never longer than somebody chose"


def test_deleting_for_good_with_a_full_disk(app, tmp_path):
    w = app
    on(w)
    w.store.add_snippet("sig", "Best")
    tablet = Device(tmp_path, "Tablet")
    joins(w, tablet)
    settle(tablet)
    tablet.store.delete_snippet(tablet.store.snippets()[0]["id"])
    settle(tablet)
    w.devices.syncNow()
    w.done(lambda: w.state()["aside"])
    full = sqlite3.OperationalError("database or disk is full")
    forget, w.devices.sync.items.forget_aside = w.devices.sync.items.forget_aside, lambda: (_ for _ in ()).throw(full)
    w.devices.forgetAside()
    w.done()
    assert "disk may be full" in w.state()["error"] and w.state()["aside"]
    w.devices.sync.items.forget_aside = forget
    w.devices.forgetAside()
    w.done(lambda: not w.state()["aside"])
    assert not w.state()["error"]


def test_what_others_have_deleted_in_the_window(app, tmp_path, monkeypatch):
    """Home says so if it was a lot at once. A day comes back with one click, with the sound of a recording, and all of it goes for good with another. After sync was stopped, too."""
    w = app
    on(w)
    for n in range(30):
        w.store.add_snippet(f"s{n}", "x")
    for g in ("history", "recordings"):
        w.devices.switch(g, True)
        w.done()
    note = w.store.new_note("meeting")
    w.store.add_part(note, 0, 0, "raw", "The balcony door sticks")
    w.store.set_note(note, title="Handover", seconds=30)
    folder = w.notes.folder / str(note)
    folder.mkdir(parents=True)
    (folder / "00000000-0.wav").write_bytes(b"sound")
    (folder / "notes.md").write_text("what an agent got")
    tablet = Device(tmp_path, "Tablet")
    joins(w, tablet)
    for g in ("history", "recordings"):
        tablet.sync.switch(g, True)
    settle(tablet)
    tablet.store.delete_snippet(tablet.store.snippets()[0]["id"])
    settle(tablet)
    w.devices.syncNow()
    w.done(lambda: w.state()["aside"])
    assert [(d["day"], d["what"]) for d in w.state()["aside"]] == [("Today", "1 snippet")] and not w.state()["lot"] and not w.state()["warnings"]
    w.page("settings")
    assert w.find("Deleted on your other devices") and not w.find("Bring back") and any(str(c.property("text")).startswith("1 snippet. Out of your lists") for c in w.items())
    says = lambda: next(str(c.property("text")) for c in w.items() if str(c.property("text")).startswith("1 snippet. Out of your lists"))  # noqa: E731
    assert "for up to 30 days" in says() and "Keep for" not in says()
    w.hub.set("keep_days", 7)
    w.wait()
    assert "never longer than you chose under Keep for" in says()
    w.hub.set("keep_days", 0)
    for s in tablet.store.snippets():
        tablet.store.delete_snippet(s["id"])
    tablet.store.delete_note(tablet.store.notes()[0]["id"])
    tablet.round()
    w.devices.syncNow()
    w.done(lambda: w.state()["lot"])
    assert "deleted a lot at once" in w.state()["warnings"][0] and w.state()["aside"][0]["what"] == "1 recording and 30 snippets" and not w.store.snippets() + w.store.notes()
    assert (folder / "00000000-0.wav").exists() and not (folder / "notes.md").exists()
    assert w.find("OK") and w.find("1 recording and 30 snippets") and not w.complaints
    w.find("Bring back").click()
    w.done(lambda: not w.state()["aside"])
    tablet.round()
    assert len(tablet.snippets()) == len(w.store.snippets()) == 30 and w.store.notes()[0]["id"] == note and not w.state()["warnings"]
    tablet.store.delete_note(tablet.store.notes()[0]["id"])
    tablet.round()
    w.devices.syncNow()
    w.done(lambda: w.state()["aside"] and w.state()["lot"])
    w.devices.lotSeen()
    w.done(lambda: not w.state()["warnings"])
    w.devices.stop(False)
    w.done(lambda: not w.state()["on"])
    assert w.state()["aside"]
    w.devices.shutdown()
    w.devices._thread = None
    again = devices.Devices(w.config, w.store, w.notes, w.hub)
    assert w.wait(lambda: again.state["aside"], 5), "also when it's opened again without sync"
    again.forgetAside()
    assert w.wait(lambda: not again.state["aside"], 5) and not folder.exists()
    again.shutdown()


def test_an_agent_hears_nothing_of_a_private_recording(app, monkeypatch):
    w = app
    w.devices._state = {**w.state(), "on": True, "differ": [{"n": 1, "mine": "Recording “Salaries”: SECRET", "theirs": "SECRET too", "private": True}, {"n": 2, "mine": "Snippet “a”: b", "theirs": "c", "private": False}]}
    got = str(w.devices.request({"act": ""}))
    assert "SECRET" not in got and "Salaries" not in got and "Snippet “a”: b" in got and "SECRET" in str(w.state())


@pytest.mark.parametrize("what, says", [("{", "keys for sync are damaged"), ('{"v": 3}', "keys for sync are damaged"), ('{"v": 9}', "newer LibreWispr"), ("a locked database", "Its disk may be full, or another program")])
def test_a_start_that_fails_says_why(tmp_path, monkeypatch, window, capsys, what, says):
    """Whoever is told to throw their keys away has to join again. So it's only said when that is what helps. And no button waits for ever."""
    monkeypatch.setattr(devices, "DATA_DIR", tmp_path)
    (tmp_path / "sync.json").write_text(what if what[0] == "{" else "{}")
    begin = sync.Sync.__init__
    if what[0] != "{":
        monkeypatch.setattr(sync.Sync, "__init__", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    w = window()
    assert w.wait(lambda: says in w.devices.state["error"], 5), w.devices.state["error"]
    assert (tmp_path / "sync.json").exists()
    for ask in (lambda: w.devices.join("localhost:9", "K7QM2XPD", ""), lambda: w.devices.setUp("localhost:9", "A" * 20, "")):
        ask()
        assert w.devices.state["busy"] and not w.devices.state["error"]
        assert w.wait(lambda: not w.devices.state["busy"], 5) and says in w.devices.state["error"]
    say(monkeypatch, w.devices.state)
    assert sync_cli.command([]) == 0 and says in capsys.readouterr().out
    (tmp_path / "sync.json").unlink()
    monkeypatch.setattr(sync.Sync, "__init__", begin)
    w.devices.join("localhost:9", "K7QM2XPD", "")
    assert w.wait(lambda: not w.devices.state["busy"], 10) and "Can't reach the server" in w.devices.state["error"], "now it does what was asked for"
