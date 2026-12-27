"""Three devices of somebody who works on, and a fourth one in the hands of a thief, who is a full member and does whatever a program could do. At some moment the owner starts over on one device, and the others
join it when somebody gets around to it. In any order, with a server that loses things, shows old ones and starts again. Two rules: no word of the owner is missing unless somebody deleted or replaced it who might do that,
and nothing that the thief makes after that moment ever arrives."""
import json
import os
import re
import sys
import threading
import time

import pytest

from sotto import items, sealed, sync
from sotto.sealed import Item
from sotto.sync import Trouble
from syncing import Device, Line, RealServer, first, let_in, settle
from test_sync_random import from_seed


def nonsense(rng, deep: int = 3):
    """Any JSON at all."""
    do = rng.random()
    if deep and do < 0.25:
        return {rng.choice(["kind", "data", "seen", "text", "trigger", "id", "", "\ud800", "a" * 300]): nonsense(rng, deep - 1) for _ in range(rng.randrange(4))}
    if deep and do < 0.4:
        return [nonsense(rng, deep - 1) for _ in range(rng.randrange(4))]
    return rng.choice([None, True, False, 0, -1, 1, 1.5, 1e300, float("nan"), 2**31, 2**53, 2**64, 10**400, "", "a", "\0", "\ud800", "a\nb", "x" * 5000, "<1>", "\u202e", "word", "snippet", [], {}])


def bend(rng, x, deep: int = 4):
    """Something real, with one thing in it changed."""
    if isinstance(x, dict) and x and deep and rng.random() < 0.85:
        k = rng.choice(list(x))
        return rng.choice([lambda: {**x, k: bend(rng, x[k], deep - 1)}, lambda: {**x, k: bend(rng, x[k], deep - 1)}, lambda: {a: b for a, b in x.items() if a != k}, lambda: {**x, "more": nonsense(rng)}])()
    if isinstance(x, list) and x and deep and rng.random() < 0.85:
        n = rng.randrange(len(x))
        return [*x[:n], bend(rng, x[n], deep - 1), *x[n:][rng.randrange(2):]]
    return nonsense(rng)


class Thief:
    """What somebody can do who has the keys, a program of their own, and time."""

    def __init__(self, d: Device, rng):
        self.d, self.rng, self.sent, self.ever, self.aimed = d, rng, 0, set(), set()  # aimed: the ids of what it has put something else in the place of, as far as it knows

    def there(self) -> list[tuple[bytes, int, Item | None]]:
        out, more = [], True
        while more:
            after = out[-1][1] if out else 0
            _, more, rows = sealed.read_items(self.d.sync._in(lambda: self.d.sync.server.call("GET", "/v3/items", after=after)), after)
            for id_, n, e in rows:
                try:
                    out.append((id_, n, sealed.unseal(self.d.sync.key, self.d.sync.account, id_, e)))
                except sealed.Broken:
                    out.append((id_, n, None))
        return out

    def seal(self, id_: bytes, plain: bytes) -> bytes:
        """Without looking at what it is."""
        s, plain = self.d.sync, plain + b"\x80"
        return b"\x03" + sealed.lock(sealed.kdf(s.key, 1, b"sottosyn"), plain.ljust(sealed.padded_size(len(plain)), b"\0"), b"sotto item 3\0" + s.account + id_)

    def put(self, rows: list) -> None:
        if rows:
            self.d.sync._in(lambda: self.d.sync.server.call("POST", "/v3/items", sealed.write_items(rows)))
            self.sent += len(rows)

    def attack(self, only: str = "") -> None:
        """One request with anything in it."""
        self.aimed = set()
        rng, there, rows = self.rng, self.there(), []
        for _ in range(rng.randint(1, 30)):
            id_, n, item = rng.choice(there) if there and rng.random() < 0.7 else (rng.randbytes(16), 0, None)
            if any(r[0] == id_ for r in rows):
                continue
            item = item or next((x for *_, x in rng.sample(there, len(there)) if x), None) or Item("snippet", {"trigger": "a", "text": "b", "formatted": None}, {"abcdefgh": 1})
            whole = {"kind": item.kind, **({"gone": True} if item.data is None else {"data": item.data}), "seen": item.seen}
            do = only or rng.choice(["bytes", "json", "bent", "bent", "bent", "well-formed", "as it was"])
            if do == "bytes":
                e = b"\x03" + rng.randbytes(rng.choice([552, 552, 600, 5000]))
            elif do == "json":
                e = self.seal(id_, self.text(nonsense(rng)))
            elif do == "bent":
                e = self.seal(id_, self.text(bend(rng, whole)))
            elif do == "well-formed":  # but not true: numbers of others, another kind, no content, what belongs to something else
                seen = {rng.choice([*item.seen, "zzzzzzzz"]): rng.choice([1, 2**31, sealed.MOST - 1]) for _ in range(3)}
                other = next((x for *_, x in rng.sample(there, len(there)) if x), item)
                data = rng.choice([None, other.data])
                e = self.seal(id_, self.text({"kind": other.kind, **({"gone": True} if data is None else {"data": data}), "seen": {**item.seen, **seen}}))
            else:
                e = self.seal(id_, self.text(whole))
            rows.append((id_, n, e))
        self.aimed = {r[0] for r in rows}
        self.ever |= self.aimed
        self.put(rows)

    @staticmethod
    def text(x) -> bytes:
        try:
            return json.dumps(x).encode()
        except (ValueError, RecursionError):
            return b"[]"


def texts(d: Device) -> set[str]:
    return {*d.said(), *d.snippets().values(), *(p["text"] for n in d.store.notes() for p in d.store.parts(n["id"])), *(w for n in d.store.notes() for w in re.findall(r"by hand \d+|thief \d+", f"{n['written']} {n['title']}"))}


def in_sight(d: Device) -> set[str]:
    """Also what waits to be chosen, and what others have deleted."""
    return texts(d) | {t for r in d.sync.items.db.execute("SELECT data FROM sync_differ UNION ALL SELECT CAST(rows AS TEXT) FROM aside") for t in re.findall(r"(?:own|by hand|thief) \d+", r["data"])}


@pytest.mark.parametrize("seed", range(int(os.environ.get("SOTTO_SEEDS", 8))))
def test_no_word_is_missing_and_none_arrives_from_the_thief(tmp_path, monkeypatch, seed):
    rng = from_seed(monkeypatch, seed)
    monkeypatch.setattr(items, "QUIET_S", 0)
    line = Line(tmp_path / "server")
    monkeypatch.setattr(sync.Server, "call", lambda self, *a, **k: line.call(self, *a, **k))
    mine = [first(tmp_path, line, "A"), Device(tmp_path, "B"), Device(tmp_path, "C")]
    stolen = Device(tmp_path, "Thief")
    for d in (*mine, stolen):
        if d is not mine[0]:
            let_in(mine[0], d)
        for g in ("history", "recordings"):
            d.sync.switch(g, True)
        d.sync.items.db.execute("PRAGMA synchronous=OFF")
        d.round()
    thief, count, owner, over, late, log, kept, said = Thief(stolen, rng), 0, {}, set(), set(), [], [], {}  # said: the texts of each dictation
    left, fresh = rng.randrange(20, 90), None  # when somebody starts over, and on which device
    line.lose = lambda: rng.random() < 0.05

    def text(kind: str = "own") -> str:
        nonlocal count
        count += 1
        t = f"{kind} {count}"
        if kind != "thief":
            owner[t] = step
        elif fresh:
            late.add(t)
        return t

    def of(id_: bytes) -> set[str]:
        """What there is of this, before the thief puts something in its place."""
        found = set()
        for d in (*mine, stolen):
            r = d.sync.items.known(sealed.inside(stolen.sync.key, id_))
            if r and r["local"] is not None:
                found |= {*re.findall(r"(?:own|by hand|thief) \d+", json.dumps(d.sync.items.kept.read(r["kind"], r["local"])))}
        return found

    def steal() -> str:
        do, s = rng.random(), stolen.store
        if do < 0.2:
            stolen.round()
            return "syncs"
        if do < 0.3:
            stolen.say(text("thief"))
        elif do < 0.4:
            row = {x["trigger"]: x["text"] for x in s.snippets()}
            trigger = rng.choice(["sig", "iban"])
            if not fresh:
                over.update({row.get(trigger)} | {d.snippets().get(trigger) for d in mine})
            s.add_snippet(trigger, text("thief"))
        elif do < 0.5 and s.history():
            s.delete_history(rng.choice(s.history())["id"])  # that may be missing in the lists of the others, but not on them
        elif do < 0.55:
            s.delete_history()
        elif fresh:
            with pytest.raises(Trouble) as e:
                thief.attack()
            assert e.value.why in ("ended", "offline")
            return "attacks what nobody uses any more"
        else:
            before = {i: of(i) | {*re.findall(r"(?:own|by hand|thief) \d+", str(x))} for i, _, x in thief.there()}
            try:
                thief.attack()
            finally:  # also if only the answer got lost
                for i in thief.aimed & before.keys():
                    over.update(before[i])
            return "attacks"
        stolen.round()
        return "works with it"

    def serve() -> str:
        do = rng.random()
        if do < 0.2:
            for d in (*mine, stolen):  # it has started again
                d.sync.items.server_runs(rng.randbytes(4).hex())
            return "starts again"
        with line.store.open(write=True) as db:
            rows = db.execute("SELECT * FROM items WHERE account IN (SELECT id FROM accounts WHERE ended=0)").fetchall()
            if do < 0.45 and rows:
                db.execute("DELETE FROM items WHERE id=?", (rng.choice(rows)["id"],))
                return "loses something"
            if do < 0.75 and kept:
                r = rng.choice(kept)
                db.execute("UPDATE accounts SET seq=seq+1")
                db.execute("INSERT OR REPLACE INTO items SELECT ?,?,seq,? FROM accounts WHERE id=?", (r["account"], r["id"], r["envelope"], r["account"]))
                return "shows something old"
            kept.extend(rng.sample(rows, min(5, len(rows))))
        return "keeps something for later"

    def own(d: Device) -> str:
        do, s = rng.random(), d.store
        if do < 0.42:
            d.round()
            return "syncs"
        if do < 0.55:
            d.say(t := text())
        elif do < 0.65:
            trigger, t = rng.choice(["sig", "iban"]), text()
            over.add(d.snippets().get(trigger))
            s.add_snippet(trigger, t)
        elif do < 0.73 and s.history():
            row, t = rng.choice(s.history()), text()
            over.add(row["text"])
            said.setdefault(row["raw"], {row["text"]}).add(t)
            s.edit_history(row["id"], t, learn=False)
        elif do < 0.76 and s.history():
            row = rng.choice(s.history())
            over.update(said.get(row["raw"], ()))  # whoever deletes it may not have heard of its last correction, if the server shows an old state and somebody starts over just then
            over.add(t := row["text"])
            s.delete_history(row["id"])
        elif do < 0.82:
            n, t = s.new_note(), text()
            time.sleep(0.001)
            s.add_part(n, 0, 0, t, t)
            s.set_note(n, title="Meeting", seconds=5)
        elif do < 0.90 and s.notes():
            n, t = rng.choice(s.notes()), text("by hand")
            s.set_note(n["id"], written=f"{n['written']} {t}")
        elif do < 0.93 and d.aside():
            d.bring_back()
            return "brings back what was deleted"
        else:
            d.again()
            return "is closed"
        return f"writes {t}"

    try:
        for step in range(130):
            who = rng.choices((*mine, stolen, None), (5, 5, 5, 6, 2))[0]
            try:
                if step >= left and not fresh and who in mine:
                    line.lose = lambda: False  # what gets lost on the way is in test_sync_over.py
                    who.start_over()
                    line.lose, fresh, did = lambda: rng.random() < 0.05, who, "STARTS OVER"
                elif fresh and who in mine and who.sync.account != fresh.sync.account and rng.random() < 0.3:
                    lose, line.lose = line.lose, lambda: False
                    let_in(fresh, who)
                    line.lose, did = lose, "joins"
                else:
                    did = serve() if who is None else steal() if who is stolen else own(who)
            except Trouble as e:
                did = f"{e.why}: {e}"
                assert e.why in ("offline", "ended"), (step, did)
            log.append(f"{step} {who.name if who else 'Server'} {did}")
        line.calm()
        for d in mine:
            if d.sync.account != fresh.sync.account:
                let_in(fresh, d)
        for d in mine:  # what the server has lost, or shown in an older state, is found the next time that it starts
            d.sync.items.server_runs("the last time")
        for _ in range(8):
            for d in mine:
                d.round()
        for d in mine:
            assert {t: owner[t] for t in owner.keys() - over - texts(d) - set().union(*map(in_sight, mine))} == {}, f"missing on {d.name}"
            assert not in_sight(d) & late, f"from the thief, on {d.name}"
            assert d.stands() == mine[0].stands() and texts(d) == texts(mine[0]) and {*d.names()} >= {"A", "B", "C"} and "Thief" not in d.names()
        for d in mine:
            for x in d.sync.items.differ():
                d.sync.items.choose(x["n"], rng.random() < 0.5)
        settle(*mine, *mine)
        for d in mine:
            d.notices.clear()
            d.round()
            assert not d.notices and d.stands() == mine[0].stands(), "and then it's quiet"
    except BaseException:
        print("\n".join(log))
        raise


@pytest.mark.skipif(sys.platform == "win32", reason="the server runs on GNU/Linux")
def test_whatever_a_member_sends_the_others_go_on(tmp_path, monkeypatch):
    """SOTTO_MINUTES: for how long. Bytes, any JSON at all, real things with something changed in them, and things in perfect form that aren't true, as fast as it can, while the others work. What it puts in the place of something is
    its right. But each device goes on syncing what is its own, nobody's program stumbles, and starting over works the first time."""
    rng = from_seed(monkeypatch, int(os.environ.get("SOTTO_SEED", time.time())))
    server = RealServer(tmp_path / "server", LIBREWISPR_TEST_UNLIMITED="1")
    laptop = first(tmp_path, server)
    tablet, stolen = Device(tmp_path, "Tablet"), Device(tmp_path, "Thief")
    for d in (tablet, stolen):
        let_in(laptop, d)
    for d in (laptop, tablet, stolen):
        for g in ("history", "recordings"):
            d.sync.switch(g, True)
    n = laptop.store.new_note("meeting")
    laptop.store.add_part(n, 0, 0, "", "The budget is fine, and the balcony door sticks", who="s1")
    laptop.store.add_part(n, 1, 9, "", "Then I will call the carpenter in the morning", who="s2")
    laptop.store.set_note(n, title="Meeting", seconds=30)
    laptop.store.add_word("Qwen", "quen")
    laptop.store.learn_correction("ask cloud code about it", "ask Claude Code about it")
    laptop.config.update({"style_notes": {"chat": "No emoji"}})
    laptop.say("Said on the laptop")
    settle(laptop, tablet, stolen)
    odd = []
    take = items.Items._take

    def watched(self, *a):
        try:
            return take(self, *a)
        except Exception as e:
            odd.append(f"{type(e).__name__}: {e}")
            raise
    monkeypatch.setattr(items.Items, "_take", watched)
    end, stop, thief, failed = time.monotonic() + 60 * float(os.environ.get("SOTTO_MINUTES", 0.2)), threading.Event(), Thief(stolen, rng), []

    def attack():
        db = Device(tmp_path, "Thief")  # a connection of its own, for this thread
        thief.d = db
        while not stop.is_set():
            with turn:
                pass
            try:
                with busy:
                    thief.attack()
            except Trouble as e:
                failed.append(e.why)
                if e.why == "ended":
                    return
    t, count, rounds, turn, busy = threading.Thread(target=attack), 0, 0, threading.Lock(), threading.Lock()

    def both(times: int) -> None:
        nonlocal rounds
        for d in (laptop, tablet) * times:
            d.round()
            d.store.history()  # what the window reads
            d.store.notes()
            d.sync.devices()
            rounds += 1
    t.start()
    try:
        while time.monotonic() < end:
            both(3)  # while it does its worst
            count += 1
            for d in (laptop, tablet):
                d.say(f"{d.name} says {count}")
                d.store.add_snippet(f"{d.name} {count}", "its own")
            with turn, busy:  # what is new now, it hasn't seen yet. In the state that it has left behind, that has to get through
                both(2)
                for d in (laptop, tablet):
                    assert {f"Laptop says {count}", f"Tablet says {count}"} <= {h["text"] for h in d.store.history(limit=10**6)} and {f"Laptop {count}", f"Tablet {count}"} <= d.snippets().keys(), "what is new goes from one to the other"
        assert {*failed} <= {"offline"}, failed
        before = {r["text"]: sealed.outside(laptop.sync.key, r["id"]) for r in laptop.sync.items.db.execute("SELECT s.id, text FROM sync_items s JOIN history h ON h.id=s.local WHERE s.kind='history'")}
        thief.ever.clear()
        laptop.start_over()
        laptop.round()
        t.join(30)
        assert not t.is_alive() and failed[-1] == "ended"
    finally:
        stop.set()
        t.join(30)
    let_in(laptop, tablet)
    settle(tablet, laptop)
    still = {*laptop.said()} | {r["text"] for (rows,) in laptop.sync.items.db.execute("SELECT rows FROM aside WHERE kind='history'") for r in json.loads(rows)["history"]}
    assert len(before) > 5 and {i for text, i in before.items() if text not in still} <= thief.ever, "only what it has put something else in the place of at the last moment. What it had deleted is aside"
    assert laptop.stands() == tablet.stands() and {*laptop.said()} == {*tablet.said()}
    laptop.store.add_snippet("pin", "after")
    settle(laptop, tablet)
    assert tablet.snippets()["pin"] == "after"
    print(f"{thief.sent} things in {rounds} rounds. Not in the right form after all: {sorted({*odd})}")
    assert all(x.startswith(("IntegrityError", "ValueError")) for x in odd), odd
    server.stop()
