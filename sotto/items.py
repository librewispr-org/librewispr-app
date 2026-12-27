"""What syncs, and what happens when two devices changed the same thing. The rules are in docs/sync-protocol.md.

Each word, snippet, style, dictation and recording is one item. The table sync_items says which item stands for which row here, whose changes are in
it, and what the server has of it. A change is a difference from that, whoever made it: the app, or someone with an editor. SQLite's triggers point at
what may have changed, so that not everything has to be compared all the time. They exist only while sync is on."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import suppress
from pathlib import Path

from . import memory
from .kept import SAID, Kept, Styles, in_words
from .sealed import TRUST, H, Item, b64, dumps
from .store import Store

# What can be switched on by itself -> the kinds of items in it. The first is always on.
GROUPS = {"words": ("device", "word", "heard", "ignored", "habit", "unwanted", "snippet", "style"), "history": ("history",), "recordings": ("note", "speakers")}
COUNTS = ("uses", "n")          # numbers that go up on several devices at once
QUIET = {"uses", "near"}        # changes with every dictation. Sending it every time would tell the server how many of your words you just used
QUIET_S = 3600
STILL_S = 3600                  # say "still here" this often, for "last synced" on the other devices
BY_ITSELF = {"habit"}           # kinds that only LibreWispr changes. A person can delete one, and that counts, whatever another device has worked out meanwhile
ASKED = ("text", "written", "title", "trigger", "word", "note", "style", "names", "parts", "slides")  # what a person wrote or said. If it differs when this device joins, they choose
MANY = 20                       # when more than this vanishes at once, it may be an accident, or somebody else
SCHEMA = (
    # One row for each thing. state: here (row `local` stands for it), gone (deleted), hidden (put away on this device only), off (as it was when its kind was switched off here).
    # What is here. seen: how many changes of each device are in it. now: what it looked like with these. used: the highest number of this device so far. dirty: it may have changed since.
    # mine: a person has changed it on this device, and nothing newer has come since. So nobody can say whether another account has heard of that.
    # What the server has. there: its number for that, 0 if it has nothing, below zero while everything is looked at again. bseen, base: seen, and what it looked like, {} if that can't be used.
    # So whatever has seen<>bseen has to be sent. held: `seen` of a deletion from elsewhere that hasn't been carried out.
    """CREATE TABLE IF NOT EXISTS sync_items(id BLOB PRIMARY KEY, kind TEXT NOT NULL, local TEXT, state TEXT NOT NULL DEFAULT 'here', seen TEXT NOT NULL DEFAULT '{}', now TEXT NOT NULL DEFAULT '{}',
      used INTEGER NOT NULL DEFAULT 0, dirty INTEGER NOT NULL DEFAULT 1, mine INTEGER NOT NULL DEFAULT 0, there INTEGER NOT NULL DEFAULT 0, bseen TEXT NOT NULL DEFAULT '{}', base TEXT NOT NULL DEFAULT '{}', held TEXT)""",
    "CREATE UNIQUE INDEX IF NOT EXISTS sync_items_local ON sync_items(kind, local) WHERE local IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS sync_items_out ON sync_items(id) WHERE dirty OR seen<>bseen",
    "CREATE INDEX IF NOT EXISTS sync_items_held ON sync_items(kind) WHERE held IS NOT NULL",
    # What this device had when it joined, where the account says something else. The user chooses.
    "CREATE TABLE IF NOT EXISTS sync_differ(n INTEGER PRIMARY KEY, id BLOB NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL)",
    # What somebody deletes here, or what is too old, goes from there as well.
    "CREATE TRIGGER IF NOT EXISTS sync_forget AFTER UPDATE OF state ON sync_items WHEN NEW.state='hidden' OR NEW.state='gone' AND NEW.dirty BEGIN DELETE FROM sync_differ WHERE id=NEW.id; END",
    "CREATE TABLE IF NOT EXISTS sync_meta(key TEXT PRIMARY KEY, value)")


def agreed(data: dict) -> dict:
    """What to remember of an item to see later which fields changed: a short hash of each, and counts as they are."""
    return {f: v if f in COUNTS else b64(H(dumps(v))[:9]) for f, v in data.items() if f != "device"}


def changed(base: dict, data: dict) -> set[str]:
    return {f for f, v in agreed(data).items() if f not in base or base[f] != v}


def by_hand(kind: str, base: dict, data: dict) -> set[str]:
    """The fields that a person changed."""
    return set() if kind in BY_ITSELF else changed(base, data) - QUIET


def lacks(seen: dict, other: dict) -> bool:
    """Is there a change in `other` that `seen` doesn't have?"""
    return any(seen.get(d, 0) < n for d, n in other.items())


def together(a: dict, b: dict) -> dict:
    return {d: max(a.get(d, 0), b.get(d, 0)) for d in a | b}


def _both(theirs: str, mine: str) -> str:
    return theirs if mine.strip() in theirs else mine if theirs.strip() in mine else f"{theirs}\n\n{mine}"


def merge(kind: str, base: dict, mine: dict, theirs: dict) -> tuple[dict, dict | None]:
    """Both sides may have changed since `base`. Returns what it becomes, and what has to be kept next to it because it doesn't fit in."""
    out, spare = dict(theirs), None
    i_did, they_did = changed(base, mine), changed(base, theirs)
    for f in theirs.keys() & mine.keys() - {"device"}:
        m, t = mine[f], theirs[f]
        if f not in i_did:
            continue
        if f in COUNTS:
            out[f] = t + m - base[f] if f in base else max(t, m, key=abs)
        elif f not in they_did or m == t:
            out[f] = m
        elif f == "near" and not (t and m) and f in base:  # somebody has deleted their history, and these words came from there
            out[f] = {}
        elif f == "near":
            top = {w: max(t.get(w, 0), m.get(w, 0)) for w in t | m}
            out[f] = dict(sorted(top.items(), key=lambda x: (-x[1], x[0]))[:30])
        elif f == "sounds":
            out[f] = ", ".join(dict.fromkeys(s.strip() for s in f"{t},{m}".split(",") if s.strip()))
        elif f == "source":
            out[f] = max(t, m, key=lambda s: TRUST.index(s) if s in TRUST else -1)
        elif f in ("note", "written"):
            out[f] = _both(t, m)
        elif f == "kinds":  # of text that a habit belongs to
            out[f] = sorted({*t, *m})
        elif f in ("fixed", "private", "at"):  # each device counts its own corrections. Not for agents: if one of them said so, it is
            out[f] = max(t, m)
        elif f == "title":
            out[f] = f"{t} / {m}" if t and m else t or m
        elif f == "names":  # of the speakers in a recording
            out[f] = {**m, **t}
        elif f in ("parts", "slides", "voices"):
            out[f] = sorted({p[0]: p for p in [*m, *t]}.values())
        elif f == "text" and kind in ("snippet", "history"):
            spare = mine
    return out, spare


class Items:
    """Used from one thread, which isn't the one that draws the interface. It has its own connection to the database."""

    def __init__(self, path: Path | str, styles: Styles):
        self.db = sqlite3.connect(str(path), timeout=20, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.kept = Kept(self.db, styles)
        self.clashes: list[str] = []
        self._now_gone: set[bytes] = set()  # what others have deleted, as it came in just now

    def __enter__(self):
        self.db.execute("BEGIN IMMEDIATE")
        self._since = time.monotonic()
        return self

    def __exit__(self, kind, *_):
        gone, self.kept.unsaid = self.kept.unsaid, []
        if gone and not kind:
            with suppress(sqlite3.Error):
                Store.reading(self.db).unsay(gone)
        self.db.execute("ROLLBACK" if kind else "COMMIT")
        if self.kept.said_gone and not kind:
            memory.wipe(self.db)
            self.kept.said_gone = False
            self.kept.touched.add("gone")  # an answer on the screen may still have it
        time.sleep(min(0.05, time.monotonic() - self._since))  # leave the database alone for as long as it was held, so that a dictation gets its turn

    def _one(self, q: str, *a) -> sqlite3.Row | None:
        return self.db.execute(q, a).fetchone()

    def get(self, key: str, default=None):
        row = self._one("SELECT value FROM sync_meta WHERE key=?", key)
        return row["value"] if row else default

    def last(self) -> float:
        """When everything last went well."""
        return float(self.get("last", 0))

    def set(self, key: str, value) -> None:
        self.db.execute("INSERT OR REPLACE INTO sync_meta VALUES(?,?)", (key, value))

    def known(self, id_: bytes) -> sqlite3.Row | None:
        return self._one("SELECT * FROM sync_items WHERE id=?", id_)

    def _put(self, id_: bytes, **what) -> None:
        what = {f: json.dumps(v, sort_keys=True) if isinstance(v, dict) else v for f, v in what.items()}
        if what.get("local") is not None:
            self.db.execute("DELETE FROM sync_items WHERE kind=? AND local=? AND id<>?", (what["kind"], what["local"], id_))
        if not self.db.execute(f"UPDATE sync_items SET {','.join(f'{f}=?' for f in what)} WHERE id=?", (*what.values(), id_)).rowcount:
            self.db.execute(f"INSERT INTO sync_items(id, {', '.join(what)}) VALUES(?{',?' * len(what)})", (id_, *what.values()))

    # --- on and off --------------------------------------------------------------------------------------
    def start(self, me: str, name: str, account: str, groups: list[str], was: list[str]) -> None:
        """Watches the kinds in `groups` and no others. me: the id of this device in this account. was: its ids in earlier ones."""
        self.kept.me, self.kept.name, self.me = me, name, me[:8]
        self.kinds = {k for g in groups for k in GROUPS[g]}
        before = None
        if "version" in {r["name"] for r in self.db.execute("PRAGMA table_info(sync_items)")}:  # from version 0.9. Everything keeps its id
            before = self.db.execute("SELECT id, kind, local, CASE WHEN state IN ('gone', 'hidden') THEN state ELSE 'here' END, base, seen FROM sync_items WHERE state<>'skipped'").fetchall()
        with self:  # all of it or nothing
            if before is not None:
                self._clear()
            for s in SCHEMA:
                self.db.execute(s)
            me = was[-1][:8] if was else ""
            self.db.executemany("INSERT INTO sync_items(id, kind, local, state, base, mine) VALUES(?,?,?,?,?,?)", [(*r[:5], me in (seen := json.loads(r["seen"])) and sum(seen.values()) > 1) for r in before or []])
            if self.get("account") != account:
                self._enter(was)
                self.set("account", account)
            for kind in (k for g in GROUPS.values() for k in g):
                self.kept.watch(kind, kind in self.kinds)
            some = ",".join("?" * len(self.kinds))
            self.db.execute(f"UPDATE sync_items SET state='off' WHERE state='here' AND kind NOT IN ({some})", (*self.kinds,))
            self.db.execute(f"DELETE FROM sync_items WHERE kind NOT IN ({some}) AND state='gone' AND NOT dirty AND seen=bseen", (*self.kinds,))
            if self.kinds - set(json.loads(self.get("kinds", "[]"))):  # switched on now, or a newer LibreWispr that knows it
                for r in self.db.execute(f"SELECT id, kind, local, now FROM sync_items WHERE state='off' AND kind IN ({some})", (*self.kinds,)).fetchall():
                    data, at = self.kept.read(r["kind"], r["local"]), SAID.get(r["kind"])
                    if data and at in (then := json.loads(r["now"])) and agreed(data)[at] == then[at]:  # it's still there. Then what others have done to it meanwhile counts
                        self._put(r["id"], state="here")
                    else:
                        self.db.execute("DELETE FROM sync_items WHERE id=?", (r["id"],))
                self._look_again()
                self.set("joining", 1)
            self.set("kinds", json.dumps(sorted(self.kinds)))
        self.scan()

    def _enter(self, was: list[str]) -> None:
        """This device has another account now. Everything keeps its id, and nothing that is known of the old account counts any more, except for one thing: what this device had in common with it. That tells
        later what has been changed here since."""
        self.db.execute("DELETE FROM devices WHERE name<>'' AND id NOT IN (SELECT device FROM history UNION SELECT device FROM notes UNION SELECT device FROM speakers)")
        self._own(was)
        self.db.execute("DELETE FROM sync_items WHERE kind='device' OR state='off'")
        self.db.execute("UPDATE sync_items SET base='{}' WHERE mine AND kind NOT IN ('word', 'heard')")
        self.db.execute("UPDATE sync_items SET seen='{}', now='{}', used=0, there=0, bseen='{}', held=NULL, dirty=state<>'hidden'")
        self.db.execute("DELETE FROM sync_meta")
        self.set("joining", 1)

    def scan(self, kinds: set[str] | None = None) -> None:
        """Finds what is new, changed or gone by comparing everything here with what was last seen of it."""
        for kind in self.kinds if kinds is None else kinds:
            here = self.kept.all(kind)
            for at in range(0, len(here), 200):  # in steps, so that the app never waits long for the database
                with self:
                    for local in here[at:at + 200]:
                        row = self._one("SELECT id, now, dirty FROM sync_items WHERE kind=? AND local=?", kind, local)
                        if not row:
                            self.db.execute("INSERT INTO sync_items(id, kind, local) VALUES(randomblob(16),?,?)", (kind, local))
                        elif not row["dirty"] and (data := self.kept.read(kind, local)) and changed(json.loads(row["now"]), data):
                            self._put(row["id"], dirty=1)
            with self:
                gone = {r["local"] for r in self.db.execute("SELECT local FROM sync_items WHERE kind=? AND state='here'", (kind,))} - set(here)
                gone -= set(self.kept.all(kind)) if gone else set()
                if len(gone) > MANY and len(gone) > len(here):
                    # Nobody deletes that much one by one, so it's rather a disk that isn't there or a folder that was moved. Don't delete it everywhere: get it back.
                    self.db.executemany("DELETE FROM sync_items WHERE kind=? AND local=?", [(kind, g) for g in gone])
                    self._look_again()
                    self.clashes.append(f"{len(gone)} things were suddenly missing on this device. LibreWispr is getting them back from the server. To delete them everywhere, delete them in LibreWispr")
                    continue
                for local in gone:
                    self.db.execute("DELETE FROM sync_items WHERE kind=? AND local=? AND seen='{}' AND base='{}'", (kind, local))
                    self.db.execute("UPDATE sync_items SET state='gone', local=NULL, dirty=1 WHERE kind=? AND local=?", (kind, local))

    def _clear(self) -> None:
        for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'sync\\_%' ESCAPE '\\'").fetchall():
            self.db.execute(f"DROP TRIGGER {r['name']}")
        for t in ("sync_items", "sync_meta", "sync_differ"):
            self.db.execute(f"DROP TABLE IF EXISTS {t}")

    def stop(self, was: list[str]) -> None:
        """Back to how it was before sync. Everything that came from other devices stays."""
        with self:
            self._clear()
            self._own(was)

    def _own(self, was: list[str]) -> None:
        """These were names of this device. What was said under them is its own, also if it syncs again later."""
        self.db.execute("UPDATE devices SET at=0")
        self.db.executemany("INSERT OR REPLACE INTO devices(id, name) VALUES(?, '')", [(d,) for d in was])

    def _look_again(self) -> None:
        """At everything that the server has. Until something was seen there again, its number has a minus. That way it doesn't matter if LibreWispr is closed in the middle of it."""
        self.db.execute("UPDATE sync_items SET there=-there WHERE there>0")
        self.set("cursor", 0)
        self.set("looking", 1)

    def server_runs(self, run: str) -> None:
        """It has started again since the last time, perhaps with a backup from before."""
        with self:
            if self.get("run") != run:
                self._look_again()
                self.set("run", run)

    # --- what came in ------------------------------------------------------------------------------------------
    def take(self, id_: bytes, number: int, c: Item | None) -> str:
        """One thing from the server, None if it didn't open. All of it happens, or nothing. Returns "older" if we have more than what is there, or "damaged" if it can't be used. Ours goes there again then, if we have it."""
        row, nested = self.known(id_), self.db.in_transaction  # not for a style, see Sync._pull
        if row:
            self._put(id_, there=number)
            if row["state"] == "off":
                return ""
        if not c:
            if row:
                self._put(id_, bseen={}, **({} if row["seen"] == "{}" else {"base": {}}))
            return "damaged"
        for row in (row, None) if row and row["kind"] == c.kind else (None,):
            if not row and self.known(id_):  # it can't be the same thing as ours, so that gets an id of its own. If each side insisted on what it has, they'd send them to and fro for ever
                self.db.execute("UPDATE sync_items SET id=randomblob(16), seen='{}', now='{}', used=0, dirty=1, there=0, bseen='{}', base='{}', held=NULL WHERE id=? AND state='here'", (id_,))
                self.db.execute("DELETE FROM sync_items WHERE id=?", (id_,))
            if c.kind not in self.kinds or c.kind == "style" and c.data and c.data["category"] not in self.kept.styles.names():
                return ""  # something that this version doesn't know, or that is off here
            if not nested:
                return self._take(id_, number, row, c)
            self.db.execute("SAVEPOINT one")
            try:
                return self._take(id_, number, row, c)
            except (ValueError, TypeError, KeyError, OverflowError, sqlite3.IntegrityError, sqlite3.ProgrammingError):  # it would take the name of another thing here, for example
                self.db.execute("ROLLBACK TO one")
            finally:
                self.db.execute("RELEASE one")
        return "damaged"

    def _take(self, id_: bytes, number: int, row: sqlite3.Row | None, c: Item) -> str:
        ours, bseen, base, now = (json.loads(row[f]) for f in ("seen", "bseen", "base", "now")) if row else ({}, {}, {}, {})
        state, local, theirs = row["state"] if row else "", row["local"] if row else None, agreed(c.data or {})
        known = {"kind": c.kind, "there": number, "bseen": c.seen, "base": theirs, "used": max(row["used"] if row else 0, c.seen.get(self.me, 0))}
        if state == "hidden":
            self._put(id_, **known, seen=c.seen, state="hidden" if c.data else "gone")
            return ""
        if row and row["held"] and not c.data and c.seen == json.loads(row["held"]):
            return ""  # it still waits
        clash = c.seen == ours and theirs not in (now, base)  # the same numbers and something else. A copy of this device's folder is in use, for example
        if ours and not lacks(ours, c.seen) and not clash:
            self._put(id_, **known, held=None)
            return "older" if lacks(c.seen, bseen) else ""  # than what was there before. If ours was never sent, nobody has lost anything
        both = together(ours, c.seen)
        misses = clash or lacks(c.seen, ours)  # whoever made this hadn't heard of all that is here
        if clash or lacks(c.seen, bseen):
            base = {}  # nor did it come from what we had in common
        if state == "gone" and c.data:
            if (row["dirty"] or misses) and not by_hand(c.kind, base, c.data):  # deleted here, and only counted there
                self._put(id_, **known, seen=both, dirty=1)
                return ""
            local = None
        mine = self.kept.read(c.kind, local) if local is not None else None
        unsent = mine is not None and (misses or bool(changed(now, mine)))
        if c.data is None:
            if mine is None:
                self._put(id_, **known | self._gone(c.seen))
            elif unsent and by_hand(c.kind, base, mine) and self.get("joining"):  # what the account says counts, also here. See `differ`
                self.db.execute("INSERT INTO sync_differ(id, kind, data) VALUES(?,?,?)", (id_, c.kind, json.dumps(mine)))
                self._put(id_, **self._gone(c.seen))
                self.kept.remove(c.kind, local)
            elif unsent and by_hand(c.kind, base, mine):  # somebody changed it here meanwhile, so it stays, and goes back to the others
                self._keep(id_, c.seen)
            else:
                self._put(id_, held=c.seen)  # see `seen_all`
                self._now_gone.add(id_)
            return ""
        if local is None and (local := self.kept.find(c.kind, c.data)) is not None:
            other, mine, unsent, base = self._one("SELECT * FROM sync_items WHERE kind=? AND local=?", c.kind, local), self.kept.read(c.kind, local), True, {}
            if other and other["held"]:  # the same thing under that id is deleted, and lives on under this one. If nobody has changed it here, somebody made it again as it should be now
                unsent = other["id"] not in self._now_gone or bool(self.get("joining")) or self._touched(other, mine)
                self._put(other["id"], **self._gone(json.loads(other["held"])))
            elif other and other["seen"] != "{}":
                # The same thing was added on two devices, and both are out there already. The lower id stays, and the other one is deleted.
                stays, goes = sorted((other["id"], id_))
                self.db.execute("UPDATE sync_differ SET id=? WHERE id=?", (stays, goes))  # what somebody has yet to choose stays with the thing
                if stays != id_:
                    self._settle(other["id"], None, c, local, mine, {}, {}, unsent)
                    self._put(id_, **known, state="gone", local=None, seen=c.seen, dirty=1)
                    return ""
                self._put(other["id"], state="gone", local=None, dirty=1)
        self._settle(id_, known, c, local, mine, base, both, unsent)
        return ""

    @staticmethod
    def _gone(seen: dict) -> dict:
        """Deleted here as it is on the server."""
        return {"state": "gone", "local": None, "seen": seen, "bseen": seen, "now": {}, "base": {}, "held": None, "dirty": 0}

    def _settle(self, id_: bytes, known: dict | None, c: Item, local: str | None, mine: dict | None, base: dict, both: dict, unsent: bool) -> None:
        """What is here and what came in become one. unsent: there is something here that whoever made that didn't know. known: what to remember of what the server has, None if that belongs to another id."""
        merged, spare = c.data, None
        if mine and unsent and self.get("joining"):
            merged = merge(c.kind, {}, mine, c.data)[0] | {f: v for f, v in c.data.items() if f in ASKED}
            if any(mine[f] and mine[f] != v for f, v in c.data.items() if f in ASKED):
                self.db.execute("INSERT INTO sync_differ(id, kind, data) VALUES(?,?,?)", (id_, c.kind, json.dumps(mine)))
        elif mine and unsent:
            merged, spare = merge(c.kind, base, mine, c.data)
        if not mine or changed(agreed(mine), merged):
            local = self.kept.write(c.kind, local, merged)
        if known is None:
            self._put(id_, dirty=1)
        elif changed(known["base"], merged):  # there is more in it than what came in, so it's a change of this device. See `_count`
            self._put(id_, **known, state="here", local=local, seen=both, now=known["base"], held=None, dirty=1)
        else:  # as it reads back here. Otherwise two apps that write numbers differently would correct each other for ever
            self._put(id_, **known, state="here", local=local, seen=c.seen, now=agreed(self.kept.read(c.kind, local) or c.data), held=None, dirty=0, mine=0)
        if spare and c.kind == "snippet":  # both devices rewrote the same text. Mine becomes one of its own
            self.kept.write(c.kind, None, {**spare, "trigger": self.kept.free_name(spare["trigger"])})
            self.clashes.append(f"The snippet \"{spare['trigger']}\" was changed on two devices. Both are kept")
        elif spare:
            while self.kept.find(c.kind, spare) is not None:  # there may be one beside it already, and at the same time they'd be the same thing
                spare = {**spare, "ts": spare["ts"] + 0.001}
            self.kept.write(c.kind, None, spare)
            self.clashes.append("A dictation was corrected differently on two devices. Both are kept")

    def seen_all(self, delete: bool = True) -> int:
        """That was everything that the server has. Returns how much of ours it has lost. delete: what others have deleted goes here too, unless it's a lot."""
        lost = 0
        if self.get("looking"):
            with self:
                lost = self._one("SELECT COUNT(*) AS n FROM sync_items WHERE there<0 AND state NOT IN ('hidden', 'off')")["n"]
                self.db.execute("UPDATE sync_items SET there=0, bseen='{}', base='{}' WHERE there<0 AND state<>'off'")
                self.db.execute("DELETE FROM sync_meta WHERE key IN ('joining', 'looking')")
        rows = self.db.execute("SELECT id, kind, local FROM sync_items WHERE held IS NOT NULL AND state='here'").fetchall()
        if delete and rows and not any(self._too_many(kind, {r["local"] for r in rows if r["kind"] == kind}) for kind in {r["kind"] for r in rows} - BY_ITSELF):
            self.delete_held()
        self.kept.look_at_clearing()
        self._now_gone.clear()
        return lost

    def _too_many(self, kind: str, gone: set[str]) -> bool:
        n = len(gone - self.kept.cleared(kind))
        return n > MANY and n * 10 > self._one("SELECT COUNT(*) AS n FROM sync_items WHERE state='here' AND kind=?", kind)["n"]

    # --- what somebody decides ----------------------------------------------------------------------------------
    def held(self) -> int:
        """How many things here another device has deleted, all at once. They stay until the user has said yes or no."""
        return self._one("SELECT COUNT(*) AS n FROM sync_items WHERE held IS NOT NULL AND state='here'")["n"]

    def delete_held(self) -> None:
        ids = [r["id"] for r in self.db.execute("SELECT id FROM sync_items WHERE held IS NOT NULL ORDER BY kind")]  # recordings before who speaks in them
        for at in range(0, len(ids), 100):
            styles = []
            with self:
                for r in map(self.known, ids[at:at + 100]):
                    here = r["local"] is not None and self.kept.read(r["kind"], r["local"])
                    if here and (self._touched(r, here) or r["kind"] == "speakers" and self.kept.recording(r["local"])):
                        self._keep(r["id"], json.loads(r["held"]))  # somebody has changed it since, or its recording is still here
                        continue
                    self._put(r["id"], **self._gone(json.loads(r["held"])))
                    if r["kind"] == "style":
                        styles.append(r["local"])
                    elif r["local"] is not None:
                        self.kept.remove(r["kind"], r["local"])
            for s in styles:  # they are in the settings, which belong to another thread. Never hold on to the database while waiting for it
                self.kept.remove("style", s)

    def _touched(self, r: sqlite3.Row, data: dict) -> bool:
        """Has a person changed this since it was last in step with the others? A device that has just joined was so with those of the old account."""
        return bool(by_hand(r["kind"], json.loads(r["now"]) or json.loads(r["base"]), data))

    def _keep(self, id_: bytes, gone: dict) -> None:
        """It stays although it was deleted elsewhere, and goes back to the others. gone: whose changes are in the deletion."""
        r = self.known(id_)
        n = max(gone.get(self.me, 0), r["used"]) + 1
        self._put(id_, seen=together(json.loads(r["seen"]), gone) | {self.me: n}, used=n, held=None)

    def keep_held(self) -> None:
        """They go back to the others."""
        with self:
            for r in self.db.execute("SELECT * FROM sync_items WHERE held IS NOT NULL AND state='here'").fetchall():
                self.kept.adopt(r["kind"], r["local"])
                self._keep(r["id"], json.loads(r["held"]))

    def differ(self) -> list[dict]:
        """What was different here when this device joined, and what counts now."""
        out = []
        for r in self.db.execute("SELECT * FROM sync_differ ORDER BY kind, n").fetchall():
            row = self.known(r["id"])
            now = self.kept.read(r["kind"], row["local"]) if row and row["local"] is not None else None
            mine = json.loads(r["data"])
            private = r["kind"] == "speakers" or bool(mine.get("private") or now and now.get("private"))  # names may be from a private recording
            out.append({"n": r["n"], "mine": in_words(r["kind"], mine), "theirs": in_words(r["kind"], now) if now else "Deleted", "private": private})
        return out

    def choose(self, n: int, mine: bool) -> None:
        """The row stays the same one, because sound and pictures belong to it. Only what somebody wrote or said in it changes."""
        if (r := self._one("SELECT * FROM sync_differ WHERE n=?", n)) and mine:
            row, data = self.known(r["id"]), json.loads(r["data"])
            local = row["local"] if row and row["local"] is not None else self.kept.find(r["kind"], data)
            now = self.kept.read(r["kind"], local) if local is not None else None
            with self if r["kind"] != "style" else suppress():
                self.kept.write(r["kind"], local, now | {f: v for f, v in data.items() if f in ASKED} if now else data)
        self.db.execute("DELETE FROM sync_differ WHERE n=?", (n,))

    # --- what goes out ------------------------------------------------------------------------------------------
    def here(self, now: int) -> None:
        """Notes for the other devices, once an hour, that this one is still in use, and how long it keeps things."""
        me = self._one("SELECT at, keep FROM devices WHERE id=?", self.kept.me)
        if not me or not 0 <= now - me["at"] < STILL_S or me["keep"] != self.kept.keep:
            with self:
                self.db.execute("INSERT INTO devices(id, name, at, keep) VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, at=excluded.at, keep=excluded.keep", (self.kept.me, self.kept.name, now, self.kept.keep))

    def _quiet(self) -> bool:
        """Was it long ago that counts went out? A clock that was ahead for a while doesn't hold them up."""
        return not 0 <= time.time() - float(self.get("counts_at", 0)) <= QUIET_S

    def waiting(self) -> bool:
        """Is there anything to send now? Cheap, and may say yes for things that turn out not to be."""
        self.scan({"style"})  # nothing points at changes in the settings
        quiet = self._quiet()
        return any(not r["held"] and r["state"] != "off" and (r["seen"] != r["bseen"] or quiet or r["kind"] != "word" or r["state"] != "here" or changed(json.loads(r["now"]), self.kept.read("word", r["local"]) or {}) - QUIET)
                   for r in self.db.execute("SELECT * FROM sync_items WHERE dirty OR seen<>bseen LIMIT 200").fetchall())

    def _count(self, r: sqlite3.Row, quiet: bool) -> Item | None:
        """What the server doesn't have of this. If it was changed here since it was last counted, that is a change of this device, with a number of its own."""
        seen, bseen, held, data = json.loads(r["seen"]), json.loads(r["bseen"]), r["held"], None
        if r["state"] == "here":
            if self.kept.unfinished(r["kind"], r["local"]):
                return None  # later, when it's finished
            data = self.kept.read(r["kind"], r["local"])
            news = changed(json.loads(r["now"]), data) if data else set()
            if held and not (data and self._touched(r, data)):
                return None
            if r["kind"] == "word" and news and news <= QUIET and seen == bseen:
                if not quiet:
                    return None
                self.set("counts_at", time.time())
        else:
            news = r["dirty"] and r["state"] == "gone"
        if held:  # what somebody changes, or deletes, meanwhile is decided
            seen, held = together(seen, json.loads(held)), None
        if news:
            n = max(seen.get(self.me, 0), r["used"]) + 1
            seen = {**seen, self.me: n}
            mine = r["mine"] or data is not None and (r["now"], r["base"]) != ("{}", "{}") and self._touched(r, data)
            self._put(r["id"], seen=seen, now=agreed(data or {}), used=n, held=held, dirty=0, mine=mine)
        else:
            self._put(r["id"], dirty=0)
        return Item(r["kind"], data, seen) if seen != bseen and (data or r["state"] == "gone") else None

    def outgoing(self, outside, most: int = 200, size: int = 2_500_000):
        """Batches of [(id, the server's id for it, the number of what it replaces, the item)]. Call `sent` for what has arrived. outside: makes the server's id. They go in the order of those, because the order of ours
        would say which is which."""
        self.scan({"style"})
        quiet = self._quiet()
        ids = sorted(((outside(r["id"]), r["id"]) for r in self.db.execute("SELECT id FROM sync_items WHERE dirty OR seen<>bseen")), reverse=True)
        while ids:
            batch, weight = [], 0
            with self:
                for _ in range(1000):
                    if not ids or len(batch) == most or weight > size:
                        break
                    there, id_ = ids.pop()
                    if (r := self.known(id_)) and (c := self._count(r, quiet)):
                        batch.append((id_, there, max(0, r["there"]), c))
                        weight += len(dumps(c.data))
            if batch:
                yield batch

    def sent(self, id_: bytes, number: int | None, c: Item) -> None:
        """The server has it now. number: None if it can't be sent as it is."""
        self._put(id_, base=agreed(c.data or {}), bseen=c.seen, **({"there": number} if number else {}))
