"""Three devices that do anything, in any order, with answers that get lost. In the end they agree, and no word of a person is missing."""
import json
import os
import random
import sqlite3
import time

import pytest

from sotto import items, sealed, sync
from sotto.habits import Habit
from sotto.sync import Trouble
from syncing import Device, Line, let_in


def from_seed(monkeypatch, seed: int) -> random.Random:
    """Keys and ids come from the seed as well. Which of two ids is lower decides something now and then, and a failure has to be the same one the next time."""
    fixed, connect = random.Random(seed + 10**6), sqlite3.connect

    def with_ids(*a, **k):
        db = connect(*a, **k)
        db.create_function("randomblob", 1, fixed.randbytes)
        return db
    monkeypatch.setattr(sqlite3, "connect", with_ids)
    monkeypatch.setattr(sealed, "random", fixed.randbytes)
    monkeypatch.setattr(sync.secrets, "token_bytes", fixed.randbytes)
    return random.Random(seed)


@pytest.mark.parametrize("seed", range(int(os.environ.get("SOTTO_SEEDS", 12))))
def test_they_agree_in_the_end(tmp_path, monkeypatch, seed):
    rng = from_seed(monkeypatch, seed)
    line = Line(tmp_path / "server")
    monkeypatch.setattr(sync.Server, "call", lambda self, *a, **k: line.call(self, *a, **k))
    monkeypatch.setattr(items, "QUIET_S", 0 if seed % 2 else 3600)
    devices = [Device(tmp_path, n) for n in ("A", "B", "C")]
    a = devices[0]
    a.sync.begin("A", "http://localhost", line.store.invite(1))
    for d in devices[1:]:
        let_in(a, d)
    for d in devices:
        d.sync.switch("history", True)
        d.sync.switch("recordings", True)
        d.round()  # from now on it doesn't join any more, and nobody has to be asked
    line.lose = lambda: rng.random() < 0.08
    names, written, deleted, count = ["Qwen", "Ghostty", "Priyanka", "Kubernetes"], set(), set(), 0

    def text() -> str:
        nonlocal count
        count += 1
        return f"text{count}."

    for step in range(120):
        d, do = rng.choice(devices), rng.random()
        s = d.store
        if do < 0.35:
            try:
                d.round()
            except Trouble:
                pass
        elif do < 0.45:
            s.add_word(rng.choice(names), rng.choice(["", "quen", "kwen", "goes tea"]))
        elif do < 0.50 and s.words():
            s.delete_word(rng.choice(s.words())["id"])
        elif do < 0.56:
            s.learn_use(" ".join(rng.sample(names, 2)) + " is slow")
        elif do < 0.60:
            s.learn_correction("ask cloud code about it", "ask Claude Code about it")
            some = rng.sample([("pull request", "PR"), ("number <1>", "#<1>"), ("milligrams", "mg")], 2)
            have = {(h.said, h.typed): h for h in s.habits().all}
            found = [Habit(*k, tuple(rng.sample(["chat", "work", "email"], rng.randint(1, 3))), rng.randint(2, 9)) for k in some]
            s.add_night([h for h in found if (h.said, h.typed) not in have], [h for h in found if (h.said, h.typed) in have], rng.sample(s.habits().all, 1) if have and rng.random() < 0.2 else [], 5, 9, 1, 0)
        elif do < 0.61:
            s.undo_night()
        elif do < 0.62 and s.habits().all:
            h = rng.choice(s.habits().all)
            s.delete_habit(h.said, h.typed)
        elif do < 0.68:
            t, trigger = f"**{text()}**", rng.choice(["sig", "link"])
            deleted.add(d.snippets().get(trigger))
            s.add_snippet(trigger, t, rng.choice([True, False] if trigger in d.snippets() else [True, False, None]))  # None: out of a list, where nobody was asked
            written.add(("snippet", t, step))
        elif do < 0.72 and s.snippets():
            row = rng.choice(s.snippets())
            deleted.add(row["text"])
            s.delete_snippet(row["id"])
        elif do < 0.80:
            t = text()
            d.say(t)
            written.add(("said", t, step))
        elif do < 0.85 and s.history():
            row, t = rng.choice(s.history()), text()
            deleted.add(row["text"])
            s.edit_history(row["id"], t, learn=False)
            written.add(("said", t, step))
        elif do < 0.88 and s.history():
            row = rng.choice(s.history())
            deleted.add(row["text"])
            s.delete_history(row["id"])
        elif do < 0.92:
            d.config.update({"style_notes": {**d.config["style_notes"], rng.choice(["chat", "email"]): text()}})
        elif do < 0.95:
            n, t = s.new_note(), text()
            time.sleep(0.001)
            s.add_part(n, 0, 0, t, t)
            s.set_note(n, title=text(), seconds=5)
            written.add(("note", t, step))
        elif do < 0.97 and s.notes():
            s.set_note(rng.choice(s.notes())["id"], written=text())
        else:
            d.again()
    line.calm()
    monkeypatch.setattr(items, "QUIET_S", 0)
    for _ in range(6):
        for d in devices:
            d.round()

    def seen(d: Device):
        words = [(w["word"], sorted(w["sounds"].split(", ")), w["source"], w["uses"]) for w in d.store.words()]
        notes = sorted((n["started"], n["title"], n["written"], [p["text"] for p in d.store.parts(n["id"])]) for n in d.store.notes())
        return words, [(s["trigger"], s["text"], s["formatted"]) for s in d.store.snippets()], sorted(d.said()), notes, {k: v for k, v in d.config["style_notes"].items() if v}, d.config["styles"], [dict(r) for r in d.store.db.execute("SELECT * FROM confusions ORDER BY heard, typed")], \
            [(h.said, h.typed, h.kinds, h.fixed) for h in d.store.habits().all], d.store.unwanted()
    assert seen(devices[0]) == seen(devices[1]) == seen(devices[2])
    assert devices[0].stands() == devices[1].stands() == devices[2].stands()
    assert not any(d.sync.items.differ() for d in devices)
    left = {*devices[0].said(), *devices[0].snippets().values(), *(p["text"] for n in devices[0].store.notes() for p in devices[0].store.parts(n["id"]))}
    for kind, t, step in written:
        assert t in left or t in deleted, f"{kind} {t} from step {step} is gone, and nobody deleted or replaced it"
    before = devices[0].stands()
    for d in devices:
        d.round()
    assert devices[0].stands() == before, "and then they are quiet"
    assert not any(d.notices for d in devices), [d.notices for d in devices]


@pytest.mark.parametrize("seed", range(int(os.environ.get("SOTTO_SEEDS", 8))))
def test_they_agree_after_trouble(tmp_path, monkeypatch, seed):
    """The same with what may go wrong around it: LibreWispr is killed, the server is restored from a backup or starts again, one after the other starts over, which leaves the others behind until they join again, or stops and joins again, also
    before it has seen everything, and History is switched off for a while. Private stays private, names stay with the voices that they were given to, and no word is missing. What differs when somebody joins is still there for them to
    choose."""
    rng = from_seed(monkeypatch, seed)
    line = Line(tmp_path / "server")
    monkeypatch.setattr(sync.Server, "call", lambda self, *a, **k: line.call(self, *a, **k))
    monkeypatch.setattr(items, "QUIET_S", 0 if seed % 2 else 3600)
    devices = [Device(tmp_path, n) for n in ("A", "B", "C", "D")]
    newest = devices[0]  # who has started over last: the others join that one
    newest.sync.begin("A", "http://localhost", line.store.invite(1))
    for d in devices:
        if d is not newest:
            let_in(newest, d)
        for g in ("history", "recordings"):
            d.sync.switch(g, True)
    saved, count, said, gone, private, named, begun = None, 0, set(), set(), set(), {}, 0
    for _ in range(130):
        d, do, count = rng.choice([d for d in devices if d.sync.on]), rng.random(), count + 1
        s, notes = d.store, d.store.notes()
        line.lose = lambda: rng.random() < 0.06
        try:
            if do < 0.38:
                d.round()
            elif do < 0.45:
                n = s.new_note("meeting")
                time.sleep(0.001)
                for k, who in enumerate(("s1", "s2")):
                    s.add_part(n, k, k * 9, "", f"Part {k} of recording {count}, long enough to count as somebody's voice", who=who)
                s.set_note(n, title=f"T{count}", seconds=30)
            elif do < 0.52 and notes:
                n = rng.choice(notes)
                s.set_note(n["id"], private=1)
                private.add(n["started"])
            elif do < 0.60 and notes:
                n, who = rng.choice(notes), rng.choice(("s1", "s2"))
                if who in s.speakers(n["id"]):
                    s.name_speaker(n["id"], who, f"Name{count}")
                    named.setdefault((n["started"], who), []).append(f"Name{count}")
            elif do < 0.65 and notes:
                s.set_note(rng.choice(notes)["id"], title=f"T{count}")
            elif do < 0.74:
                d.say(f"said {count}")
                said.add(f"said {count}")
            elif do < 0.79 and s.history():
                h = rng.choice(s.history())
                gone.add(h["text"])
                said.add(f"said {count}")
                s.edit_history(h["id"], f"said {count}", learn=False)
            elif do < 0.82 and s.history():
                h = rng.choice(s.history())
                gone |= {h["text"], *(x["text"] for r in d.sync.items.db.execute("SELECT data FROM sync_differ WHERE kind='history'") if (x := json.loads(r["data"]))["raw"] == h["raw"])}  # and what was to be chosen of it
                s.delete_history(h["id"])
            elif do < 0.85:
                next(d.sync.items.outgoing(bytes), None)  # counted, about to be sent, and then killed
                d.again()
            elif do < 0.88:
                d.sync.new_words(sealed.phrase_of(rng.randbytes(16)))
            elif do < 0.90 and saved and [x.sync.account for x in devices] == saved[1]:  # from before somebody joined, they'd have to join again. That is in test_sync_over.py
                line.restore(saved[0])
                saved = None
            elif do < 0.93:
                saved = tmp_path / "backup.db", [x.sync.account for x in devices]
                line.store.backup(saved[0])
            elif do < 0.95:
                d.start_over()
                newest, begun = d, begun + 1
            elif do < 0.97 and d is not newest and d.sync.account != newest.sync.account:
                line.lose = lambda: False
                let_in(newest, d)
            elif do < 0.98:
                d.sync.switch("history", not d.sync.data["on"]["history"])
            elif do < 0.99 and d is not newest and not d.sync.items.differ():
                for _ in range(rng.choice([1, 2])):
                    d.sync.stop()
                    line.lose, saved = lambda: False, None
                    let_in(newest, d)
                    line.lose = lambda: True  # so the second time it stops before it has seen anything
                    with pytest.raises(Trouble):
                        d.round()
                    line.lose = lambda: False
                d.sync.switch("recordings", True)
            else:
                d.again()
        except Trouble as e:
            assert e.why in ("offline", "ended", "incomplete") or e.why == "invitation" and begun, e
    line.calm()
    monkeypatch.setattr(items, "QUIET_S", 0)
    try:
        newest.round()
    except Trouble as e:  # it had just started over, and the answer got lost
        assert e.why == "ended"
        newest.sync.begin(invitation=line.store.invite(1))  # there may be five accounts already
    for d in devices:
        if d.sync.account != newest.sync.account or not d.sync.on:
            let_in(newest, d)
        for g in ("history", "recordings"):
            d.sync.switch(g, True)
    for _ in range(8):
        for d in devices:
            d.round()
    kept = [json.loads(r["data"]) for d in devices for r in d.sync.items.db.execute("SELECT * FROM sync_differ")]

    def seen(d: Device):
        notes = sorted((n["started"], n["title"], n["private"], [p["said"] for p in d.store.parts(n["id"])]) for n in d.store.notes())
        return notes, sorted(d.said()), d.stands(), {*d.names()}  # one that couldn't say goodbye is there twice, and only itself knows that this was the same
    notes, there, *_ = seen(devices[0])
    assert all(seen(d) == seen(devices[0]) for d in devices) and seen(devices[0])[3] == {"A", "B", "C", "D"}
    put = {r["text"] for d in devices for (rows,) in d.sync.items.db.execute("SELECT rows FROM aside WHERE kind='history'") for r in json.loads(rows)["history"]}
    assert said - gone <= {*there, *put, *(x.get("text") for x in kept)}, "nothing that was said is missing"
    for started, title, on, parts in notes:
        assert on or started not in private, title
        for who, part in zip(("s1", "s2"), parts):
            assert (started, who) not in named or part.partition(":")[0] in [*named[started, who], *(["Speaker 1", "Speaker 2"] if kept else [])], part
    for d in devices:
        d.notices.clear()
        d.round()
        assert not d.notices, "and then it's quiet"
