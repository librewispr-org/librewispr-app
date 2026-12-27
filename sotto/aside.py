"""What another device has deleted is put aside here for 30 days, out of every list and every search. Sync does nothing else with a deletion: whatever the kind, whoever made it, and for whatever reason.

So a thief who empties the history, a wrong click and "Keep for" on another device all come to the same: it's gone from sight, and somebody can bring it back. What is deleted on this device, by hand or by its own
"Keep for", doesn't come here, and what is here goes with it."""
from __future__ import annotations

import json
import sqlite3
import time
from collections import Counter

DAYS = 30
MOST = 300_000_000  # bytes. A thief could go on making things and deleting them. See `tidy`
# rows: what it was, {table: [row, …]}, with everything that only this device knows of it. id: what sync calls it. Each version of a thing has a row of its own, or somebody could put rubbish in the place of something and delete that as
# well, and then the rubbish would be here. seen: whose changes were in it. said: when it was said, if it was. came: the higher, the later it came to this device.
MADE = "CREATE TABLE IF NOT EXISTS aside(n INTEGER PRIMARY KEY, id BLOB NOT NULL, kind TEXT NOT NULL, seen TEXT NOT NULL, at REAL NOT NULL, said REAL, came INTEGER NOT NULL, rows BLOB NOT NULL); CREATE INDEX IF NOT EXISTS aside_id ON aside(id); CREATE INDEX IF NOT EXISTS aside_said ON aside(said)"

TOO_MUCH = """SELECT n FROM (SELECT n, SUM(size) OVER (ORDER BY version, came, n) AS upto FROM
    (SELECT n, came, LENGTH(rows) AS size, ROW_NUMBER() OVER (PARTITION BY id ORDER BY n) AS version FROM aside)) WHERE upto>?"""


def put(db: sqlite3.Connection, id_: bytes, kind: str, seen: dict[str, int], said: float | None, came: int, rows: dict[str, list[dict]]) -> None:
    now, raw = time.time(), json.dumps(rows).encode()
    if not db.execute("UPDATE aside SET at=? WHERE id=? AND kind=? AND rows=?", (now, id_, kind, raw)).rowcount:
        db.execute("INSERT INTO aside(id, kind, seen, at, said, came, rows) VALUES(?,?,?,?,?,?,?)", (id_, kind, json.dumps(seen), now, said, came, raw))


def clear(db: sqlite3.Connection, which: str = "1", *given) -> list[int]:
    """For good. Returns the recordings among them, whose sound and pictures are still in their folders."""
    notes = lambda which, *a: {json.loads(r[0])["notes"][0]["id"] for r in db.execute(f"SELECT rows FROM aside WHERE kind='note' AND ({which})", a)}  # noqa: E731
    went = notes(which, *given)
    db.execute(f"DELETE FROM aside WHERE {which}", given)
    return [n for n in went - (notes("1") if went else set()) if not db.execute("SELECT 1 FROM notes WHERE id=?", (n,)).fetchone()]  # another version of it may still be here, or in the lists again


def tidy(db: sqlite3.Connection, keep_days: int = 0) -> list[int]:
    """What has been here for 30 days, or is older than this device keeps such things. And if it's too much, first the later versions of things go, and then what came to this device last. So nobody can push out what was here before."""
    now = time.time()
    db.execute("UPDATE aside SET at=? WHERE at>?", (now, now + 86400))  # a clock was ahead
    return clear(db, f"at<? OR said<? OR n IN ({TOO_MUCH})", now - DAYS * 86400, now - keep_days * 86400 if keep_days else 0, MOST)


def days(db: sqlite3.Connection) -> list[dict]:
    """How much of each kind was put aside on which day, the latest first."""
    out: dict[str, dict] = {}
    for r in db.execute("SELECT date(at, 'unixepoch', 'localtime') AS day, kind, COUNT(*) AS n, MIN(at) AS first, MAX(at) AS last FROM aside GROUP BY day, kind ORDER BY day DESC"):
        d = out.setdefault(r["day"], {"day": r["day"], "kinds": {}, "first": r["first"], "last": r["last"]})
        d["kinds"][r["kind"]] = r["n"]
        d["first"], d["last"] = min(d["first"], r["first"]), max(d["last"], r["last"])
    return list(out.values())


def in_all(per_day: list[dict]) -> dict[str, int]:
    return dict(sum((Counter(d["kinds"]) for d in per_day), Counter()))


def in_numbers(kinds: dict[str, int]) -> str:
    """{"history": 30, "note": 1}: 30 dictations and 1 recording"""
    names = {"history": "dictation", "note": "recording", "word": "word", "snippet": "snippet"}
    all_ = [f"{n} {name}{'s' * (n != 1)}" for k, name in names.items() if (n := kinds.get(k))]
    if more := sum(n for k, n in kinds.items() if k not in names and k != "speakers"):
        all_.append(f"{more} other thing{'s' * (more != 1)}")
    return " and ".join([", ".join(all_[:-1]), all_[-1]] if len(all_) > 1 else all_)
