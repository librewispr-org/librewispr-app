"""What is left of the user's changes when an answer gets lost, LibreWispr is closed in the middle, or two devices change the same thing without having heard of each other."""
import os
import time

import pytest

from sotto import sync
from sotto.sync import Trouble
from syncing import Device, Line, first, let_in, settle


@pytest.fixture
def line(tmp_path, monkeypatch):
    x = Line(tmp_path / "server")
    monkeypatch.setattr(sync.Server, "call", lambda self, *a, **k: x.call(self, *a, **k))
    return x


@pytest.fixture
def two(tmp_path, line):
    """Both have a snippet and a recording."""
    laptop, desktop = first(tmp_path, line), Device(tmp_path, "Desktop")
    let_in(laptop, desktop)
    for d in (laptop, desktop):
        d.sync.switch("history", True)
        d.sync.switch("recordings", True)
    n = laptop.store.new_note("meeting")
    laptop.store.add_part(n, 0, 0, "", "Can you send the budget by Thursday, and the plan for the spring too?", who="s1")
    laptop.store.add_part(n, 1000, 9, "", "Yes, both of them, first thing in the morning, before anybody is here.", who="s2")
    laptop.store.set_note(n, title="Call", seconds=60)
    laptop.store.add_snippet("address", "Old Street 1")
    settle(laptop, desktop)
    assert see(desktop) == see(laptop) == ("Old Street 1", "Call", 0)
    return laptop, desktop


def see(d: Device) -> tuple:
    note = d.store.notes()[0]
    return d.snippets()["address"], note["title"], note["private"]


def change(d: Device) -> None:
    """What the user does, and wouldn't want to lose."""
    d.store.add_snippet("address", "New Street 2")
    d.store.set_note(d.store.notes()[0]["id"], title="Salaries", private=1)


def older(line: Line, rows: list) -> None:
    """The server shows this once more, as if it were new."""
    with line.store.open(write=True) as db:
        for r in rows:
            db.execute("UPDATE accounts SET seq=seq+1")
            db.execute("UPDATE items SET envelope=?, seq=(SELECT seq FROM accounts) WHERE id=?", (r["envelope"], r["id"]))


def test_a_change_on_top_of_an_older_state(two, line):
    """The server shows the laptop nothing of what the desktop did. So the laptop goes on from an older state, and its changes are the last ones."""
    laptop, desktop = two
    with line.store.open() as db:
        before = db.execute("SELECT * FROM items").fetchall()
    change(desktop)
    desktop.round()
    older(line, before)
    for title in ("Call one", "Call two"):
        laptop.store.set_note(laptop.store.notes()[0]["id"], title=title)
        laptop.round()
    settle(desktop, laptop)
    assert see(desktop) == see(laptop) == ("New Street 2", "Call two / Salaries", 1), "both titles are there, and it's still private"


def test_deleted_on_top_of_an_older_state(two, line):
    laptop, desktop = two
    laptop.say("One that is corrected here, and deleted there")
    settle(laptop, desktop)
    with line.store.open() as db:
        before = db.execute("SELECT * FROM items").fetchall()
    desktop.store.edit_history(desktop.store.history()[0]["id"], "Corrected", learn=False)
    desktop.round()
    older(line, before)
    laptop.store.delete_history(laptop.store.history()[0]["id"])
    settle(laptop, desktop, laptop)
    assert desktop.said() == laptop.said() == ["Corrected"], "a change made by a person stays"
    laptop.store.delete_history(laptop.store.history()[0]["id"])
    settle(laptop, desktop)
    assert desktop.said() == laptop.said() == [], "and this time it's known"


@pytest.mark.parametrize("here, there, both", [([1], [], 1), ([1, 0], [], 0), ([1, 0, 1], [], 1), ([1], [1, 0], 1), ([1, 0], [1, 0], 0)])
def test_private_when_both_switched_it(two, here, there, both):
    laptop, desktop = two
    for d, switched in ((laptop, here), (desktop, there)):
        for on in switched:
            d.store.set_note(d.store.notes()[0]["id"], private=on)
    settle(laptop, desktop)
    assert see(laptop)[2] == see(desktop)[2] == both
    desktop.store.set_note(desktop.store.notes()[0]["id"], private=1 - both)
    settle(desktop, laptop)
    assert see(laptop)[2] == see(desktop)[2] == 1 - both, "and it can be switched again"


# --- answers that get lost ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("closed", [False, True])
def test_a_lost_answer_does_not_count_twice(two, line, closed):
    laptop, desktop = two
    laptop.store.add_word("Qwen")
    settle(laptop, desktop)
    desktop.store.learn_use("Qwen is slow")
    desktop.sync.items.db.execute("DELETE FROM sync_meta WHERE key='counts_at'")
    desktop.store.add_word("Priyanka")
    change(desktop)
    lost = []

    def lose(s, m, path, got):
        if (m, path) == ("POST", "/v3/items"):
            lost.append(1)
            raise Trouble("lost", "offline")
    line.after = lose
    with pytest.raises(Trouble):
        desktop.round()
    line.calm()
    desktop.store.add_snippet("address", "Final Road 3")  # once more, before it's known that the last one has arrived
    if closed:
        desktop.again()
    settle(desktop, laptop)
    assert lost and {w["word"]: w["uses"] for w in laptop.store.words()}["Qwen"] == 1 and "Priyanka" in laptop.words()
    assert see(laptop) == see(desktop) == ("Final Road 3", "Salaries", 1) and len(laptop.snippets()) == 1 and desktop.stands() == laptop.stands()


def test_two_texts_never_have_the_same_number(two, line):
    """The server keeps a change, and says that it didn't get it. Later it shows that to somebody. Whatever is built on it must not push the real one out."""
    laptop, desktop = two
    kept = []

    def lose(s, m, path, body, q):
        if (m, path) == ("POST", "/v3/items"):
            kept.append(body)
            raise Trouble("lost", "offline")
    laptop.store.add_snippet("address", "First try 2")
    line.before = lose
    with pytest.raises(Trouble):
        laptop.round()
    line.calm()
    laptop.store.add_snippet("address", "Final Road 3")
    laptop.round()
    id_, envelope = kept[0][:16], kept[0][28:28 + 553]
    older(line, [{"id": id_, "envelope": envelope}])
    desktop.round()
    desktop.store.add_snippet("address 2", "something else")
    settle(desktop, laptop)
    assert laptop.snippets() == desktop.snippets() == {"address": "Final Road 3", "address 2": "something else"}


def test_a_number_that_was_never_seen_again_is_not_used_again(two, line):
    """Both write the same, and only one of them arrives. The other one may have been kept by the server, with its number."""
    laptop, desktop = two
    laptop.store.add_snippet("address", "Both 2")
    line.before = lambda s, m, path, *a: (_ for _ in ()).throw(Trouble("lost", "offline")) if (m, path) == ("POST", "/v3/items") else None
    with pytest.raises(Trouble):
        laptop.round()
    line.calm()
    desktop.store.add_snippet("address", "Both 2")
    settle(desktop, laptop)
    me, id_ = laptop.sync.data["id"][:8], next(r["id"] for r in laptop.sync.items.db.execute("SELECT id FROM sync_items WHERE kind='snippet'"))
    assert laptop.stands()[id_][1][me] == 1
    laptop.store.add_snippet("address", "Three")
    settle(laptop, desktop)
    assert laptop.stands()[id_][1][me] == 3 and desktop.snippets() == {"address": "Three"}


@pytest.mark.parametrize("what", ["a change", "a deletion", "something new"])
def test_closed_just_before_it_is_sent(two, what):
    laptop, desktop = two
    if what == "a change":
        change(laptop)
    elif what == "a deletion":
        laptop.store.delete_note(laptop.store.notes()[0]["id"])
    else:
        laptop.say("New")
    assert next(laptop.sync.items.outgoing(bytes))
    laptop.again()
    settle(laptop, desktop)
    assert {"a change": lambda: see(desktop) == ("New Street 2", "Salaries", 1), "a deletion": lambda: not desktop.store.notes(), "something new": lambda: desktop.said() == ["New"]}[what]() and laptop.stands() == desktop.stands()


def test_something_that_cannot_be_sent_does_not_hold_up_the_rest(two, line):
    laptop, desktop = two
    n = laptop.store.new_note("meeting")
    laptop.store.add_part(n, 0, 0, "", "x" * 2_100_000)
    laptop.store.db.execute("INSERT INTO snippets(trigger, text) VALUES('odd', ?)", ("a\0b",))
    laptop.store.db.commit()
    laptop.say("Said after it")
    settle(laptop, desktop)
    assert desktop.said() == ["Said after it"] and len(desktop.store.notes()) == 1 and desktop.snippets() == {"address": "Old Street 1"}
    assert [("can't be synced" in x) for x in laptop.notices] == [True, True], "told once for each"
    laptop.store.add_snippet("odd", "fine now")
    settle(laptop, desktop)
    assert desktop.snippets()["odd"] == "fine now"


def test_one_large_thing_does_not_hold_up_the_small_ones(two, line):
    laptop, desktop = two
    line.server.stop()
    line.server.settings["LIBREWISPR_ACCOUNT_MB"] = "1"
    line.server.start()

    def record(d, title, kb):
        n = d.store.new_note("meeting")
        time.sleep(0.002)
        d.store.add_part(n, 0, 0, "", os.urandom(kb * 512).hex())
        d.store.set_note(n, title=title, seconds=30)
        return n
    n = record(laptop, "large", 700)
    settle(laptop, desktop)
    record(desktop, "too much", 600)
    desktop.store.add_word("Priyanka")
    desktop.round()
    desktop.store.delete_snippet(desktop.store.snippets()[0]["id"])
    desktop.store.add_word("Ghostty")
    settle(desktop, laptop)
    assert set(laptop.words()) == {"Priyanka", "Ghostty"} and not laptop.snippets() and "too much" not in [x["title"] for x in laptop.store.notes()]
    assert any("no room left on the server for 1 thing" in x for x in desktop.notices)
    desktop.notices.clear()
    asked = []
    line.before = lambda s, m, path, body, q: asked.append(len(body)) if m == "POST" else None
    for _ in range(3):
        desktop.round()
    assert not desktop.notices and not asked, "it's told once, and not sent again before something has changed there"
    line.calm()
    laptop.store.delete_note(n)
    settle(laptop, desktop, laptop)
    assert "too much" in [x["title"] for x in laptop.store.notes()]
    # The same when it's this device that makes room, or when the server gets more of it.
    record(desktop, "larger", 1100)
    desktop.store.change_word(next(w["id"] for w in desktop.store.words() if w["word"] == "Ghostty"), "Ghostty", "x" * 450_000)
    desktop.round()
    assert any("no room left on the server for 2 things" in x for x in desktop.notices)
    line.server.stop()
    line.server.start()
    desktop.notices.clear()
    settle(desktop, laptop)
    assert not any("older state" in x for x in desktop.notices + laptop.notices), "it never had what was too large for it"
    desktop.store.delete_note(next(x["id"] for x in desktop.store.notes() if x["title"] == "too much"))
    desktop.round()
    desktop.round()
    desktop.notices.clear()
    settle(desktop, laptop)
    assert laptop.words()["Ghostty"].startswith("xxx") and not desktop.notices and "larger" not in [x["title"] for x in laptop.store.notes()]
    line.server.stop()
    line.server.settings["LIBREWISPR_ACCOUNT_MB"] = "500"
    line.server.start()
    settle(desktop, laptop)
    assert "larger" in [x["title"] for x in laptop.store.notes()] and not desktop.notices


# --- deleted here, changed there ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("deleter_first", [True, False])
def test_a_recording_that_stays_keeps_who_said_what(two, deleter_first):
    laptop, desktop = two
    n, there = laptop.store.notes()[0]["id"], desktop.store.notes()[0]["id"]
    laptop.store.name_speaker(n, "s1", "Dana")
    settle(laptop, desktop)
    laptop.store.delete_note(n)
    desktop.store.set_note(there, title="Budget 2027")
    for _ in range(3):
        settle(*(two if deleter_first else (desktop, laptop)))
    for d in two:
        note = d.store.notes()[0]
        assert note["title"] == "Budget 2027" and [p["who"] for p in d.store.parts(note["id"])] == ["Dana", "Speaker 2"]
    assert laptop.stands() == desktop.stands()


def test_names_go_with_their_recording(two):
    laptop, desktop = two
    laptop.store.delete_note(laptop.store.notes()[0]["id"])
    settle(laptop, desktop, laptop)
    for d in two:
        assert not d.store.notes() and not d.store._all("SELECT * FROM speakers") and not d.sync.items.db.execute("SELECT 1 FROM sync_items WHERE kind='speakers' AND state<>'gone'").fetchone()


# --- a recording that is still being worked on ------------------------------------------------------------------------------
@pytest.mark.parametrize("busy", [False, True])
def test_a_change_that_arrives_while_notes_are_being_written(two, busy):
    laptop, desktop = two
    n = laptop.store.notes()[0]["id"]
    writing = {n} if busy else set()
    laptop.sync.items.kept.busy = lambda: writing
    laptop.store.set_note(n, private=1, title="Salaries")
    laptop.store.name_speaker(n, "s1", "Dana")
    there = desktop.store.notes()[0]["id"]
    desktop.store.set_note(there, title="Budget")
    desktop.store.name_speaker(there, "s2", "Priya")
    desktop.round()
    laptop.round()
    assert see(laptop)[1:] == ("Budget / Salaries", 1) and set(laptop.store.speakers(n).values()) == {"Dana", "Priya"}
    settle(desktop)
    assert see(desktop)[1] == ("Budget" if busy else "Budget / Salaries"), "nothing is sent before it's finished"
    writing.clear()
    settle(laptop, desktop)
    assert see(desktop) == see(laptop) and set(desktop.store.speakers(there).values()) == {"Dana", "Priya"}


def test_deleted_there_while_it_is_changed_and_worked_on_here(two):
    laptop, desktop = two
    n = laptop.store.notes()[0]["id"]
    laptop.sync.items.kept.busy = lambda: {n}
    laptop.store.set_note(n, written="My own corrections")
    desktop.store.delete_note(desktop.store.notes()[0]["id"])
    desktop.round()
    laptop.round()
    assert laptop.store.note(n)["written"] == "My own corrections", "a change made by a person stays"


# --- an earlier LibreWispr on the same database -----------------------------------------------------------------------------
def test_what_an_earlier_sotto_tidies_up_stays_on_the_others(two):
    """It has "Keep for" too, but knows nothing of sync: it just deletes what is old, whoever said it."""
    laptop, desktop = two
    desktop.say("Said on the desktop")
    laptop.say("Said on the laptop")
    n = desktop.store.new_note()
    desktop.store.add_part(n, 0, 0, "", "Recorded on the desktop")
    desktop.store.set_note(n, title="Theirs", seconds=9)
    settle(desktop, laptop)
    db = laptop.store.db
    db.execute("DELETE FROM history WHERE ts<?", (time.time() + 1,))
    db.execute("DELETE FROM notes")
    db.commit()
    laptop.again()
    settle(laptop, desktop)
    assert desktop.said() == ["Said on the desktop"] and [x["title"] for x in desktop.store.notes()] == ["Theirs"], "only what came from the laptop itself is gone everywhere"
    assert laptop.said() == [] and laptop.store.notes() == []
    desktop.say("One more")
    settle(desktop, laptop)
    laptop.store.delete_history(laptop.store.history()[0]["id"])
    settle(laptop, desktop)
    assert desktop.said() == ["Said on the desktop"], "and what the user deletes in this one goes everywhere"


def test_looking_for_what_waits_does_not_read_everything(two):
    """That happens every minute, and somebody may have a hundred thousand dictations."""
    laptop, _ = two
    asked = []
    laptop.sync.items.db.set_trace_callback(asked.append)
    laptop.round()
    laptop.sync.items.waiting()
    laptop.sync.items.db.set_trace_callback(None)
    looks = [q for q in asked if q.startswith("SELECT") and "FROM sync_items WHERE dirty" in q]
    assert len(looks) >= 2
    for q in looks:
        assert "sync_items_out" in " ".join(r["detail"] for r in laptop.sync.items.db.execute(f"EXPLAIN QUERY PLAN {q}")), q
