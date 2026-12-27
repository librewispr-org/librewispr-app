"""LibreWispr is killed, or the computer loses power, at every point where something is written or sent. Nothing may be missing afterwards, and nobody may be accused.
A few of the points each time. SOTTO_KILL=all: every one."""
import json
import os
import tarfile
import time
from contextlib import suppress
from pathlib import Path

import pytest

from sotto import items, sealed, sync
from sotto.sync import Trouble
from syncing import Device, Line, first, let_in, settle

EVERY = os.environ.get("SOTTO_KILL") == "all"


class Killed(BaseException):
    pass


class Points:
    """Counts what one device writes and sends, and kills it at one of them."""

    def __init__(self, monkeypatch, line: Line, device: Device, at: int):
        self.n, self.at, self.device = 0, at, device
        save, begin, end = sync.Sync._save, items.Items.__enter__, items.Items.__exit__

        def saving(s, data):
            self.hit(s is device.sync)
            save(s, data)
            self.hit(s is device.sync)

        def beginning(i):
            self.hit(i is device.sync.items)
            return begin(i)

        def ending(i, kind, *more):
            if kind is None and self.next(i is device.sync.items):  # everything was written, and not yet kept
                i.db.execute("ROLLBACK")
                raise Killed
            return end(i, kind, *more)
        monkeypatch.setattr(sync.Sync, "_save", saving)
        monkeypatch.setattr(items.Items, "__enter__", beginning)
        monkeypatch.setattr(items.Items, "__exit__", ending)
        line.before = lambda *a: self.hit(self.asking)
        line.after = lambda *a: self.hit(self.asking)
        self.asking = True  # the device that is watched is the one that talks to the server just now

    def next(self, mine: bool) -> bool:
        self.n += bool(mine and self.at > 0)
        return mine and self.n == self.at

    def hit(self, mine: bool) -> None:
        if self.next(mine):
            raise Killed


def whole(d: Device) -> dict:
    d.store.reread()
    notes = sorted((n["title"], [p["said"] for p in d.store.parts(n["id"])]) for n in d.store.notes())
    return {"words": d.words(), "snippets": d.snippets(), "said": sorted(d.said()), "notes": notes, "style": d.config["style_notes"].get("chat")}


def once(tmp_path, line, monkeypatch, what: str, at: int) -> bool:
    """True if it was killed there. False if it was done before that."""
    tmp_path.mkdir()
    laptop, tablet, phone = first(tmp_path, line), Device(tmp_path, "Tablet"), Device(tmp_path, "Phone")
    for d in (tablet, phone):
        let_in(laptop, d)
    for d in (laptop, tablet, phone):
        d.sync.switch("history", True)
        d.sync.switch("recordings", True)
        d.sync.items.db.execute("PRAGMA synchronous=OFF")
    laptop.store.add_snippet("iban", "old")
    laptop.store.add_snippet("gone", "soon")
    laptop.config.update({"style_notes": {"chat": "No emoji"}})
    tablet.say("Said on the tablet")
    settle(laptop, tablet, phone)
    settle(laptop, tablet, phone)
    if what == "a backup was restored":
        line.store.backup(tmp_path / "b.db")
        tablet.store.add_snippet("late", "from the tablet")
        settle(tablet, laptop)
        line.restore(tmp_path / "b.db")
    me = tablet if what == "joining again" else laptop
    if me is tablet:
        laptop.start_over()
        laptop.round()
    me.store.add_snippet("iban", "changed by hand")
    me.store.delete_snippet(next(s["id"] for s in me.store.snippets() if s["trigger"] == "gone"))
    me.store.add_word("Priyanka")
    me.say("Said here")
    n = me.store.new_note("meeting")
    me.store.add_part(n, 0, 0, "", "Recorded here")
    me.store.set_note(n, title="Meeting", seconds=9)
    me.store.edit_history(next(h["id"] for h in me.store.history() if h["text"] == "Said on the tablet"), "Corrected", learn=False)
    before = whole(me)
    for d in (laptop, tablet):
        d.notices.clear()
    with monkeypatch.context() as m:
        points, killed = Points(m, line, me, at), False
        try:
            if what == "starting over":
                me.start_over()
                me.round()
            elif what == "joining again":
                host = sync.LetIn(laptop.sync)
                link = sync.read_link(host.link)
                guest = sync.ComeIn(me.sync, link["server"], link["room"], me.name, link["key"])
                while guest.stage != "done":
                    for x in (host, guest):
                        points.asking = x is guest
                        if x.stage != "done":
                            x.look()
                        if x.stage == "check":
                            x.yes()
                points.asking = True
                me.round()
            else:
                me.round()
        except Killed:
            killed = True
        points.at = 0
        line.calm()
    me.again()
    if me.sync.items.differ():  # what the account says counts already, and what was here waits to be chosen
        waits = str([r["data"] for r in me.sync.items.db.execute("SELECT data FROM sync_differ")])
        assert all(t in waits or t in str(whole(me)) for t in ("changed by hand", "Corrected", "Said here", "Recorded here", "Priyanka")), at
    else:
        assert whole(me) == before, (at, "nothing is missing right after it")
    with suppress(Trouble):
        me.round()
    if what == "starting over":
        if laptop.sync.data.get("before") is None:  # it got no further than that. Whoever presses the button again gets through
            laptop.start_over()
        laptop.round()
        for d in (tablet, phone):
            let_in(laptop, d)
    elif what == "joining again":
        for d in (tablet, phone):
            if d.sync.account != laptop.sync.account:
                let_in(laptop, d)
    settle(laptop, tablet, phone)
    settle(laptop, tablet, phone)
    for d in (laptop, tablet, phone):
        for x in d.sync.items.differ():
            d.sync.items.choose(x["n"], d is me)
    settle(me, laptop, tablet, phone)
    late = {"late": "from the tablet"} if what == "a backup was restored" else {}
    for d in (laptop, tablet, phone):
        assert whole(d) == {**before, "snippets": {"iban": "changed by hand"} | late | ({"gone": "soon"} if "gone" in d.snippets() and me is tablet else {})}, (at, d.name)
        assert d.stands() == laptop.stands() and not d.sync.items.held() and not [n for n in d.notices if "older state" not in n], (at, d.notices)
    return killed


@pytest.mark.parametrize("what", ["a round", "a backup was restored", "starting over", "joining again"])
def test_killed_at_any_point(tmp_path, monkeypatch, what):
    line = Line(tmp_path / "server")
    monkeypatch.setattr(sync.Server, "call", lambda self, *a, **k: line.call(self, *a, **k))
    at, step = (1, 1) if EVERY else (1 + int(time.time()) % 7, 7)
    while once(tmp_path / str(at), line, monkeypatch, what, at):
        at += step
    assert at > 14


def test_killed_while_an_account_from_0_9_is_left(tmp_path, monkeypatch):
    line = Line(tmp_path / "server")
    monkeypatch.setattr(sync.Server, "call", lambda self, *a, **k: line.call(self, *a, **k))
    at, killed = 1, True
    while killed:
        here = tmp_path / str(at)
        here.mkdir()
        with tarfile.open(Path(__file__).parent / "data/sync-0.9.3.tar.xz") as tar:
            tar.extractall(here, filter="data")
        file = here / "Laptop/sync.json"
        file.write_text(json.dumps({**json.loads(file.read_text()), "server": "http://localhost"}))
        line.restore(here / "server.db")
        laptop = Device(here, "Laptop")
        before = whole(laptop)
        with monkeypatch.context() as m:
            points, killed = Points(m, line, laptop, at), False
            try:
                laptop.start_over()
                laptop.round()
            except Killed:
                killed = True
            points.at = 0
            line.calm()
        laptop.again()
        assert whole(laptop) == before, at
        if laptop.sync.old:
            laptop.start_over()
        settle(laptop)
        assert whole(laptop) == before and not laptop.notices, at
        new = Device(here, "New")
        let_in(laptop, new)
        for g in ("history", "recordings"):
            new.sync.switch(g, True)
        settle(new)
        assert whole(new) == {**before, "notes": whole(new)["notes"]} and len(whole(new)["notes"]) == 2
        at += 1 if EVERY else 5
    assert at > 10 and sealed.SMALLEST
