"""What another device deletes is put aside here for 30 days, whatever the kind and the reason. That is the only thing that sync does with a deletion, so nothing that a person said or wrote is ever gone because of another device."""
import json
import shutil
import time

import pytest

from sotto import aside, items, sealed, sync
from sotto.sealed import Item
from sotto.sync import Trouble
from syncing import Device, Line, first, keeps, let_in, settle, talked


@pytest.fixture
def line(tmp_path, monkeypatch):
    x = Line(tmp_path / "server")
    monkeypatch.setattr(sync.Server, "call", lambda self, *a, **k: x.call(self, *a, **k))
    return x


@pytest.fixture
def three(tmp_path, line):
    return group(tmp_path, line, "Laptop", "Tablet", "Stolen")


def group(folder, line, *names):
    folder.mkdir(exist_ok=True)
    one = first(folder, line, names[0])
    rest = [Device(folder, n) for n in names[1:]]
    for d in rest:
        let_in(one, d)
    for d in (one, *rest):
        for g in ("history", "recordings"):
            d.sync.switch(g, True)
    settle(one, *rest)
    return one, *rest


def seen(d: Device) -> dict:
    """What is in the lists."""
    d.store.reread()
    return {"said": sorted(d.said()), "notes": sorted((n["title"], n["written"], *(p["said"] for p in d.store.parts(n["id"]))) for n in d.store.notes()), "words": d.words(), "snippets": d.snippets(),
            "style": {k: v for k, v in d.config["style_notes"].items() if v}}


def texts(d: Device) -> set[str]:
    """All that this device still has of what somebody said or wrote, in its lists or aside."""
    s = seen(d)
    put = [r for (rows,) in d.sync.items.db.execute("SELECT rows FROM aside") for t, all_ in json.loads(rows).items() for r in all_]
    return {*s["said"], *s["snippets"].values(), *(p for n in s["notes"] for p in n[2:]), *(r["text"] for r in put if r.get("text"))}


def delete(d: Device, how: str) -> None:
    """With nothing but the window of LibreWispr."""
    if how in ("history", "all"):
        d.store.delete_history()
    if how in ("recordings", "all"):
        for n in d.store.notes():
            d.store.delete_note(n["id"])
    if how in ("lists", "all"):
        for s in d.store.snippets():
            d.store.delete_snippet(s["id"])
        for w in d.store.words():
            d.store.delete_word(w["id"])
        d.config.update({"style_notes": {}})
    if how == "days":
        keeps(d, 1)


# --- the one rule --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("many", [True, False])
@pytest.mark.parametrize("how", ["history", "recordings", "lists", "days", "all"])
def test_whatever_somebody_deletes_is_still_on_the_others(three, how, many):
    """Many or few, by a thief, by accident, or because of "Keep for" there."""
    laptop, tablet, stolen = three
    talked(stolen, 10, 20, every=1 if many else 24)
    for n in range(30 if many else 2):
        stolen.store.add_snippet(f"s{n}", f"text {n}")
        stolen.store.add_word(f"Word{n}", f"sound {n}")
    stolen.config.update({"style_notes": {"chat": "No emoji"}})
    settle(stolen, laptop, tablet)
    before, had = seen(laptop), texts(laptop)
    delete(stolen, how)
    settle(stolen, laptop, tablet)
    for d in (laptop, tablet):
        assert seen(d) == seen(stolen) != before and texts(d) == had, "out of the lists, and still here"
        assert bool(int(d.sync.items.get("lot", 0))) == (many or how != "lists") or how == "days", "all recordings are a lot, however few they are"
    laptop.bring_back()
    settle(laptop, tablet, stolen)
    assert seen(laptop) == seen(tablet) == before and laptop.aside() == tablet.aside() == {} and laptop.stands() == tablet.stands()


def test_all_that_belongs_to_a_thing_comes_back(three, tmp_path):
    """Also what isn't sent, because only this device knows of it: the pictures of slides, what a dictation was before it was cleaned up. A recording keeps its number, and with it the folder with its sound."""
    laptop, tablet, _ = three
    s = tablet.store
    tablet.store.saves(True)
    s.add("raw words", "Clean words", "ghostty", 3, 500, True, True, "/home/sam/api", plain="Plain words", about="about")
    note = s.new_note("meeting")
    s.add_part(note, 0, 0, "raw", "The budget is fine, and the balcony door sticks", who="s1")
    s.add_part(note, 1, 9, "raw", "Then I will call the carpenter in the morning", who="s2")
    s.set_note(note, title="Handover", seconds=30, written="Notes", private=1)
    s.name_speaker(note, "s2", "Priya")
    s.set_slide(note, 1, 4, "/pictures/1.jpg", "Budget")
    s.add_word("Qwen", "quen, kwen")
    s.add_snippet("sig", "Best")
    s.learn_correction("ask cloud code about it", "ask Claude Code about it")
    s.delete_word(next(w["id"] for w in s.words() if w["word"] == "Qwen"))
    s.add_word("Ghostty", "ghost tea")
    s.db.execute("INSERT INTO unwanted VALUES('colour','color')")
    s.db.commit()
    tables = ("history", "notes", "parts", "slides", "clocks", "speakers", "dictionary", "snippets", "confusions", "ignored", "unwanted")
    dump = lambda: {t: sorted(tuple(r) for r in s.db.execute(f"SELECT * FROM {t}")) for t in tables}  # noqa: E731
    settle(tablet, laptop, tablet)
    before = dump()
    assert all(before.values())
    delete(laptop, "all")
    with laptop.store.db as db:
        for t in ("confusions", "ignored", "unwanted"):
            db.execute(f"DELETE FROM {t}")
    settle(laptop, tablet)
    assert not any(v for t, v in dump().items() if t not in ("ignored",)) and tablet.sync.items.kept.notes_gone == [note]
    tablet.again()
    tablet.bring_back()
    after = dump()
    assert {t: v for t, v in after.items() if t != "ignored"} == {t: v for t, v in before.items() if t != "ignored"}
    settle(tablet, laptop)
    assert seen(laptop) == seen(tablet)


def test_after_30_days_it_is_gone(three, monkeypatch):
    laptop, tablet, stolen = three
    talked(stolen, 2, 3)
    settle(stolen, laptop, tablet)
    notes = [n["id"] for n in laptop.store.notes()]
    delete(stolen, "all")
    settle(stolen, laptop, tablet)
    assert laptop.store.prune(0) == [] and laptop.aside() == {"history": 48, "note": 3}
    assert laptop.store.prune(1) == notes[-1:] and laptop.aside() == {"history": 24, "note": 2}, "what is too old for this device is so there too"
    now = time.time
    monkeypatch.setattr(time, "time", lambda: now() + 400 * 86400)
    delete(tablet, "all")
    stolen.say("While a clock was ahead")
    settle(stolen, tablet)
    stolen.store.delete_history()
    settle(stolen, tablet)
    monkeypatch.setattr(time, "time", lambda: now() + 29 * 86400)
    assert laptop.store.prune(0) == [] and tablet.store.prune(0) == [] and tablet.aside() == {"history": 1, "note": 3}
    monkeypatch.setattr(time, "time", lambda: now() + 31 * 86400)
    assert sorted(laptop.store.prune(0)) == sorted(notes[:-1]) and laptop.aside() == {} and len(tablet.store.prune(0)) == 3 and tablet.aside() == {"history": 1}, "its 30 days have only begun"
    monkeypatch.setattr(time, "time", lambda: now() + 61 * 86400)
    tablet.store.prune(0)
    assert tablet.aside() == {} and not [f for f in tablet.folder.glob("sotto.db*") if b"clock was ahead" in f.read_bytes()]


def test_what_is_deleted_here_is_gone_here(three):
    """The user wants it gone from this device, so what others had deleted before goes with it."""
    laptop, tablet, stolen = three
    talked(stolen, 2, 3)
    stolen.store.add_word("Qwen")
    stolen.store.db.execute("INSERT INTO dictionary(word, source) VALUES('Kubernetes', 'used')")
    stolen.store.db.commit()
    settle(stolen, laptop, tablet)
    laptop.store.db.execute("UPDATE dictionary SET near='{\"zanzibar\": 2}'")  # what is often said beside a word comes from the history
    laptop.store.db.commit()
    delete(stolen, "all")
    laptop.say("Mine")
    settle(stolen, laptop)
    assert laptop.aside() == {"history": 48, "note": 3, "word": 2}
    laptop.store.delete_history()
    assert laptop.aside() == {"note": 3, "word": 2} and not any(b"zanzibar" in f.read_bytes() for f in laptop.folder.glob("sotto.db*"))
    laptop.store.forget_learned()
    assert laptop.aside() == {"note": 3, "word": 1} and b"Qwen" in laptop.store.db.execute("SELECT rows FROM aside WHERE kind='word'").fetchone()[0], "the window says that the words that they added themselves stay"
    laptop.store.db.execute("DELETE FROM aside WHERE kind='word'")
    laptop.store.db.commit()
    assert len(laptop.sync.items.forget_aside()) == 3 and laptop.aside() == {}
    laptop.bring_back()
    assert seen(laptop)["said"] == seen(laptop)["notes"] == []


def test_home_says_nothing_about_what_goes_by_age(three, monkeypatch):
    """Keep for 1 day on a laptop that sleeps at night. In the morning, all of yesterday goes at once."""
    laptop, tablet, _ = three
    laptop.config.update({"keep_days": 1})
    talked(laptop, 1)
    now = time.time
    for days in range(1, 4):
        settle(laptop, tablet)
        monkeypatch.setattr(time, "time", lambda: now() + days * 86400)
        laptop.store.prune(1)
        settle(laptop, tablet)
        assert tablet.said() == [] and tablet.aside() == {"history": 24 * days} and not int(tablet.sync.items.get("lot", 0))
        talked(laptop, 1, who=f"Day {days}")
    settle(laptop, tablet)
    laptop.store.delete_history()
    settle(laptop, tablet)
    assert int(tablet.sync.items.get("lot", 0)) and tablet.aside() == {"history": 96}, "but somebody has deleted this"


@pytest.mark.parametrize("keep", [1, 7])
def test_home_says_nothing_in_ordinary_weeks(three, monkeypatch, keep):
    """The laptop deletes what is older than a day, or a week, and nobody works at the weekend."""
    laptop, tablet, _ = three
    now, talks = time.time, 0
    for day in range(16):
        if day % 7 not in (5, 6):
            monkeypatch.setattr(time, "time", lambda: now() + day * 86400)
            keeps(laptop, keep)
            settle(laptop, tablet)
            talked(laptop, 1, who=f"Day {day}")
            settle(laptop, tablet)
            talks += 24
            assert not int(tablet.sync.items.get("lot", 0)), f"day {day}"
    assert tablet.aside()["history"] == talks - 24 * (1 if keep == 1 else 5)


@pytest.mark.parametrize("hours", [2, 30, 64, 240])
@pytest.mark.parametrize("how", ["history", "days"])
def test_home_says_when_everything_is_gone(three, monkeypatch, hours, how):
    """Also after a weekend, when nothing of it was said in the last day."""
    laptop, tablet, stolen = three
    talked(laptop, 20)
    settle(laptop, tablet, stolen)
    now = time.time
    monkeypatch.setattr(time, "time", lambda: now() + hours * 3600)
    who = stolen if how == "history" else laptop  # a device's "Keep for" is only for what was said on it
    delete(who, how)
    settle(who, tablet)
    assert int(tablet.sync.items.get("lot", 0)) and tablet.aside()["history"] > 400


def test_two_devices_answer_differently(three):
    """Whoever wants it back gets it, on all of them, also where it was deleted for good."""
    laptop, tablet, stolen = three
    talked(stolen, 2, 3)
    settle(stolen, laptop, tablet)
    before = seen(laptop)
    delete(stolen, "all")
    settle(stolen, laptop, tablet)
    tablet.sync.items.forget_aside()
    laptop.bring_back()
    settle(laptop, tablet, stolen)
    assert seen(laptop) == seen(tablet) == before and tablet.aside() == {}
    delete(stolen, "all")  # and once more
    settle(stolen, laptop, tablet)
    laptop.bring_back()
    tablet.bring_back()
    for _ in range(3):
        settle(laptop, tablet)
    assert seen(laptop) == seen(tablet) == before and laptop.stands() == tablet.stands()


@pytest.mark.parametrize("keep", [0, 7])
def test_what_came_back_stays(three, monkeypatch, keep):
    """Where it was said it's too old. That device would delete it again, and the others would have it aside again, every hour. And if the one that brought it back keeps things for a week, that only counts there."""
    laptop, tablet, stolen = three
    talked(laptop, 5, 5)
    settle(laptop, tablet, stolen)
    before = seen(stolen)
    delete(laptop, "all")
    settle(laptop, tablet, stolen)
    tablet.config.update({"keep_days": keep})
    laptop.config.update({"keep_days": 1})
    tablet.bring_back()
    now = time.time
    for hours in range(0, 9 * 24, 6):
        monkeypatch.setattr(time, "time", lambda: now() + hours * 3600)
        for d in (tablet, laptop):
            d.store.prune(d.config["keep_days"])
        settle(tablet, laptop, stolen)
        assert seen(stolen) == before and stolen.aside() == {}
    assert seen(laptop)["said"] == [] and seen(tablet) == (before if not keep else {**before, "said": [], "notes": []})


def test_brought_back_when_there_is_another_one_by_now(three):
    laptop, tablet, stolen = three
    laptop.store.add_snippet("sig", "Old text")
    laptop.store.add_word("Qwen", "quen")
    laptop.config.update({"style_notes": {"chat": "No emoji"}})
    laptop.say("Said")
    settle(laptop, tablet, stolen)
    delete(stolen, "all")
    settle(stolen, laptop)
    laptop.store.add_snippet("sig", "New text")
    laptop.store.add_word("Qwen", "kwen")
    laptop.config.update({"style_notes": {"chat": "Few emoji"}})
    laptop.bring_back()
    settle(laptop, tablet, stolen)
    assert seen(laptop) == seen(tablet) == {"said": ["Said"], "notes": [], "words": {"Qwen": "kwen, quen"}, "snippets": {"sig": "New text", "sig (Laptop)": "Old text"}, "style": {"chat": "Few emoji\n\nNo emoji"}}
    assert laptop.aside() == {}, "all of it can be seen again"


def test_a_wish_comes_back_only_if_it_can_be_saved(three, monkeypatch):
    laptop, _, stolen = three
    laptop.config.update({"style_notes": {"email": "Sign with Sam"}})
    settle(laptop, stolen)
    delete(stolen, "lists")
    settle(stolen, laptop)
    styles = laptop.sync.items.kept.styles
    with monkeypatch.context() as m:
        m.setattr(styles, "put", lambda values: (_ for _ in ()).throw(Trouble("The settings can't be saved")))
        with pytest.raises(Trouble, match="can't be saved"):
            laptop.bring_back()
    assert laptop.aside() == {"style": 1}
    laptop.bring_back()
    assert laptop.aside() == {} and seen(laptop)["style"] == {"email": "Sign with Sam"}


def test_an_older_version_of_a_word_comes_back_from_a_device_that_was_offline(three):
    """Only this one knows how else it's misheard, and somebody has typed that by hand."""
    laptop, tablet, phone = three
    laptop.store.add_word("Kaspian", "caspian")
    settle(laptop, tablet, phone)
    laptop.store.change_word(laptop.store.words()[0]["id"], "Kaspian", "caspian, cass pn")
    settle(laptop, tablet)
    tablet.store.delete_word(tablet.store.words()[0]["id"])
    settle(tablet, laptop)
    phone.store.change_word(phone.store.words()[0]["id"], "Kaspian", "caspian, casper")
    settle(phone, laptop, tablet)
    for d in (laptop, tablet, phone):
        assert {*d.words()["Kaspian"].split(", ")} == {"caspian", "cass pn", "casper"}, d.name


def test_what_is_deleted_by_hand_takes_its_earlier_versions_along(three):
    laptop, tablet, _ = three
    laptop.say("Zanzibar")
    n = laptop.store.new_note("meeting")
    laptop.store.add_part(n, 0, 0, "", "About Zanzibar")
    settle(laptop, tablet)
    tablet.store.delete_history()
    tablet.store.delete_note(tablet.store.notes()[0]["id"])
    tablet.round()
    i, kept_ = laptop.sync.items, laptop.sync.items.kept
    for r in i.db.execute("SELECT id, kind, local FROM sync_items WHERE kind IN ('history', 'note')").fetchall():  # an earlier version of the same, as after a correction by somebody else
        aside.put(i.db, r["id"], r["kind"], {}, time.time(), 1, kept_._rows(r["kind"], r["local"]))
    assert laptop.aside() == {"history": 1, "note": 1}
    laptop.store.delete_history(laptop.store.history()[0]["id"])
    laptop.store.delete_note(n)
    assert laptop.aside() == {} and not any(b"Zanzibar" in f.read_bytes() for f in laptop.folder.glob("sotto.db*"))


def test_a_recording_that_is_here_in_two_versions_keeps_its_sound(three):
    """The folder with its sound goes with the last of them."""
    laptop, _, _ = three
    n = laptop.store.new_note("meeting")
    laptop.store.add_part(n, 0, 0, "", "The budget is fine")
    db, rows = laptop.sync.items.db, laptop.sync.items.kept._rows("note", str(n))
    aside.put(db, b"1" * 16, "note", {}, time.time(), 1, rows)
    rows["notes"][0]["title"] = "Budget"
    aside.put(db, b"1" * 16, "note", {}, time.time(), 2, rows)
    laptop.store.db.execute("DELETE FROM notes")
    laptop.store.db.commit()
    db.execute("UPDATE aside SET at=at-31*86400 WHERE n=1")
    assert aside.tidy(db) == [] and laptop.aside() == {"note": 1}
    db.execute("UPDATE aside SET at=at-31*86400")
    assert aside.tidy(db) == [n] and laptop.aside() == {}


def test_history_is_switched_on_while_it_goes_along(tmp_path, line):
    """History was off on the device that starts over, so it only brings it into the new account. And somebody switches it on before that is done."""
    laptop, tablet = group(tmp_path, line, "Laptop", "Tablet")
    laptop.sync.switch("history", False)
    talked(tablet, 1)
    settle(tablet)
    laptop.start_over()
    assert not laptop.said() and laptop.sync.items.carried() == {"history": 24}
    laptop.sync.switch("history", True)
    settle(laptop)
    assert len(laptop.said()) == 24 and not laptop.sync.items.carried()


def test_an_answer_gets_lost_while_things_go_along(tmp_path, line):
    """The new account has them already, and somebody has corrected one there. That isn't written over."""
    laptop, tablet = group(tmp_path, line, "Laptop", "Tablet")
    laptop.say("Meet at nine")
    settle(laptop, tablet)
    laptop.sync.switch("history", False)
    laptop.start_over()
    line.after = lambda s, m, path, got: (_ for _ in ()).throw(Trouble("lost", "offline")) if (m, path) == ("POST", "/v3/items") else None
    with pytest.raises(Trouble):
        laptop.round()
    line.calm()
    let_in_without_a_round(laptop, tablet)
    tablet.round()
    tablet.store.edit_history(tablet.store.history()[0]["id"], "Meet at ten", learn=False)
    tablet.round()
    settle(laptop, tablet)
    assert tablet.said() == ["Meet at ten"] and not tablet.notices and not laptop.sync.items.carried()
    laptop.sync.switch("history", True)
    settle(laptop, tablet)
    assert laptop.sync.items.differ() or laptop.said() == ["Meet at ten"]


def let_in_without_a_round(there: Device, new: Device) -> None:
    """As if the first device had been offline since then."""
    seed = b"7" * 32
    there.sync._in(lambda: there.sync.server.call("POST", "/v3/devices", sealed.public(seed)))
    new.sync._enter(there.sync.server.address, new.name, there.sync.account, there.sync.key, seed)


def test_what_goes_along_is_not_left_in_the_files(tmp_path, line):
    """A device with History off brings it into the new account, and shows nothing of it."""
    laptop, tablet = group(tmp_path, line, "Laptop", "Tablet")
    tablet.say("Zanzibar")
    settle(tablet)
    laptop.sync.switch("history", False)
    laptop.store.delete_history()
    laptop.start_over()
    laptop.round()
    let_in(laptop, tablet)
    settle(tablet)
    assert tablet.said() == ["Zanzibar"] and not laptop.sync.items.carried() and not any(b"Zanzibar" in f.read_bytes() for f in laptop.folder.glob("sotto.db*"))


def test_another_version_was_brought_back(three):
    """The tablet hadn't heard of the correction when it was deleted. What it brings back counts, and the correction is still here."""
    laptop, tablet, stolen = three
    laptop.say("Said")
    n = laptop.store.new_note("meeting")
    laptop.store.add_part(n, 0, 0, "raw", "The balcony door sticks")
    laptop.store.set_note(n, title="Handover", seconds=30)
    settle(laptop, tablet, stolen)
    laptop.store.edit_history(laptop.store.history()[0]["id"], "Said, and corrected", learn=False)
    laptop.store.set_note(n, written="Two pages of notes")
    settle(laptop, stolen)
    delete(stolen, "all")
    settle(stolen, tablet, laptop)
    tablet.bring_back()
    settle(tablet, laptop, stolen)
    assert seen(laptop) == seen(tablet) and laptop.said() == ["Said"] and laptop.store.notes()[0]["written"] == "" and laptop.store.notes()[0]["id"] == n
    assert laptop.aside() == {"history": 1, "note": 1}
    laptop.bring_back()
    settle(laptop, tablet)
    assert sorted(laptop.said()) == sorted(tablet.said()) == ["Said", "Said, and corrected"] and laptop.aside() == {}
    assert sorted(x["written"] for x in laptop.store.notes()) == sorted(x["written"] for x in tablet.store.notes()) == ["", "Two pages of notes"]
    assert all([p["said"] for p in d.store.parts(x["id"])] == ["The balcony door sticks"] for d in (laptop, tablet) for x in d.store.notes())


@pytest.mark.parametrize("how", ["changed there as well", "brought back"])
def test_a_deletion_does_not_hide_a_correction(three, how):
    """One device has corrected something, and another one deletes it. A third had an older version of it, and wants that. Then the correction isn't written over: the two are beside each other."""
    laptop, tablet, stolen = three
    laptop.say("Said")
    settle(laptop, tablet, stolen)
    of = lambda d: d.store.history()[0]["id"]  # noqa: E731
    laptop.store.edit_history(of(laptop), "Corrected on the laptop", learn=False)
    settle(laptop, stolen)
    if how != "brought back":
        tablet.store.edit_history(of(tablet), "Corrected on the tablet", learn=False)
    delete(stolen, "history")
    settle(stolen, tablet)
    if how == "brought back":
        assert tablet.said() == []
        tablet.bring_back()
    for _ in range(3):
        settle(tablet, laptop, stolen)
    assert sorted(laptop.said()) == sorted(tablet.said()) == sorted(stolen.said()) == ["Corrected on the laptop", "Said" if how == "brought back" else "Corrected on the tablet"]
    assert laptop.stands() == tablet.stands() == stolen.stands()


@pytest.mark.parametrize("kind", ["the same", "another"])
@pytest.mark.parametrize("small", [True, False])
def test_nobody_can_write_over_what_was_put_aside(three, monkeypatch, kind, small):
    """A thief with a program of their own deletes something, puts something else in its place, under the same id, and deletes that as well. Many times, and as much as fits."""
    laptop, _, stolen = three
    laptop.say("Mine")
    laptop.store.add_snippet("iban", "DE00 mine")
    n = laptop.store.new_note("meeting")
    laptop.store.add_part(n, 0, 0, "raw", "We agreed on 100 euros")
    laptop.store.set_note(n, title="Contract", seconds=30)
    settle(laptop, stolen)
    had = texts(laptop)
    monkeypatch.setattr(aside, "MOST", 300_000)
    s = stolen.sync
    rows = {r["id"]: r["kind"] for r in s.items.db.execute("SELECT id, kind FROM sync_items WHERE state='here' AND kind IN ('history', 'snippet', 'note')")}
    junk = {k: s.items.kept.read(k, r) for k, r in ((r["kind"], r["local"]) for r in s.items.db.execute("SELECT * FROM sync_items WHERE state='here'")) if k in rows.values()}
    delete(stolen, "all")
    settle(stolen, laptop)
    for turn in range(2, 14):
        for data in (True, False):
            there = {i: k for i, k, _ in sealed.read_items(s._in(lambda: s.server.call("GET", "/v3/items", after=0)), 0)[2]}
            out = []
            for id_, k in rows.items():
                as_ = k if kind == "the same" else {"history": "snippet", "snippet": "history", "note": "snippet"}[k]
                x = Item(as_, {**junk[as_], **({"text": f"junk {turn} " + "x" * (10 if small else 9000)} if "text" in junk[as_] else {"title": f"junk {turn}", "started": turn + 0.5}), **({"trigger": f"junk {k}"} if as_ == "snippet" else {})} if data else None, {s.data["id"][:8]: 2 * turn + data * 0 + (0 if data else 1)})
                o = sealed.outside(s.key, id_)
                out.append((o, there[o], sealed.seal(s.key, s.account, o, x)))
            sealed.read_taken(s._in(lambda: s.server.call("POST", "/v3/items", sealed.write_items(out))), len(out))
            laptop.round()
    laptop.store.prune(0)
    assert had <= texts(laptop)
    laptop.bring_back()
    seen_ = seen(laptop)
    assert "Mine" in seen_["said"] and "DE00 mine" in seen_["snippets"].values() and [p for x in seen_["notes"] for p in x[2:] if "100 euros" in p]


def marked(line, tmp_path):
    """A recording that the laptop and the phone have. The tablet marks it as private and says who speaks."""
    laptop, tablet, phone = group(tmp_path / "m", line, "Laptop", "Tablet", "Phone")
    n = laptop.store.new_note("meeting")
    laptop.store.add_part(n, 0, 0, "", "The budget is fine, and the balcony door sticks", who="s1")
    laptop.store.add_part(n, 1, 9, "", "Then I will call the carpenter in the morning", who="s2")
    laptop.store.set_note(n, title="Salaries", seconds=30)
    settle(laptop, tablet, phone)
    line.server.run("backup", str(tmp_path / "before.db"))

    def mark():
        n = tablet.store.notes()[0]["id"]
        tablet.store.set_note(n, private=1)
        tablet.store.name_speaker(n, "s2", "Priya")
    return laptop, tablet, phone, mark


@pytest.mark.parametrize("sent", [True, False])
@pytest.mark.parametrize("then", ["a backup is restored", "somebody else starts over", "both", "it starts over", "recordings are switched off and on", "deleted elsewhere and brought back", "deleted by a thief, and then somebody else starts over",
                                  "somebody changes the title at the same time", "a copy of the folder", "an old folder is put back"])
def test_private_wins_and_names_stay(line, tmp_path, then, sent):
    """In every order that somebody could think of. Agents and the memory go by that mark, so it never gets lost by chance."""
    laptop, tablet, phone, mark = marked(line, tmp_path)
    if then == "an old folder is put back":
        phone.sync.items.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        shutil.copytree(phone.folder, tmp_path / "old")
    mark()
    if sent:
        tablet.round()
    if then in ("a backup is restored", "both"):
        line.restore(tmp_path / "before.db")
        laptop.store.set_note(laptop.store.notes()[0]["id"], written="Notes from the state before")
        settle(laptop, phone)
    if then in ("somebody else starts over", "both", "deleted by a thief, and then somebody else starts over"):
        if then.startswith("deleted"):
            delete(phone, "all")
            phone.round()
        else:
            laptop.sync.begin(without=True) if not sent else laptop.start_over()
        if then.startswith("deleted"):
            laptop.start_over()
        laptop.round()
        for d in (tablet, phone):
            let_in(laptop, d)
    elif then == "it starts over":
        tablet.start_over()
        for d in (phone, laptop):
            let_in(tablet, d)
    elif then == "recordings are switched off and on":
        for d in (tablet, laptop):
            d.sync.switch("recordings", False)
        settle(laptop, tablet, phone)
        for d in (laptop, tablet):
            d.sync.switch("recordings", True)
    elif then == "deleted elsewhere and brought back":
        phone.round()  # it knows of the mark, and the laptop doesn't
        delete(phone, "all")
        settle(phone, laptop, tablet)
        assert sent == bool(tablet.aside())
        laptop.bring_back()  # from before it was marked
        settle(laptop)
    elif then == "somebody changes the title at the same time":
        laptop.store.set_note(laptop.store.notes()[0]["id"], title="Pay")
        laptop.store.name_speaker(laptop.store.notes()[0]["id"], "s1", "Sam")
        laptop.round()
    elif then == "a copy of the folder":
        tablet.sync.items.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        shutil.copytree(tablet.folder, tmp_path / "copy")
        copy = Device(tmp_path, "copy")
        copy.store.set_note(copy.store.notes()[0]["id"], title="From the copy")
        copy.round()
    elif then == "an old folder is put back":
        settle(tablet, phone)
        phone.sync.items.db.close()
        phone.store.db.close()
        shutil.rmtree(phone.folder)
        shutil.copytree(tmp_path / "old", phone.folder)
        phone = Device(phone.folder.parent, "Phone")
        phone.store.set_note(phone.store.notes()[0]["id"], written="In the old folder")
    for _ in range(4):
        settle(tablet, laptop, phone)
    for d in (tablet, laptop, phone):
        if not d.store.notes():
            assert then.startswith("deleted")
            d.bring_back()
    for _ in range(3):
        settle(laptop, tablet, phone)
    for d in (tablet, laptop, phone):
        assert [x["private"] for x in d.store.notes()] == [1], d.name
        said = [p["said"] for p in d.store.parts(d.store.notes()[0]["id"])]
        assert said[1] == "Priya: Then I will call the carpenter in the morning", d.name
        assert not d.sync.items.db.execute("SELECT 1 FROM sync_differ WHERE kind='speakers'").fetchone(), "nobody else had given that voice a name"
    assert laptop.stands() == tablet.stands() == phone.stands()


def test_another_version_comes_back_while_the_name_is_taken(three):
    """The thing is here again with what another device made of it. What this device had put aside of it is something else, and stays there."""
    laptop, tablet, stolen = three
    laptop.store.add_snippet("sig", "Best")
    settle(laptop, tablet, stolen)
    tablet.store.add_snippet("sig", "of the tablet")
    settle(tablet, stolen)
    delete(stolen, "lists")
    settle(stolen, tablet)
    tablet.store.add_snippet("sig", "new on the tablet")
    laptop.store.change_snippet(laptop.store.snippets()[0]["id"], "signature", "of the laptop")
    for _ in range(3):
        settle(laptop, tablet, stolen)
    assert laptop.snippets() == tablet.snippets() == {"sig": "new on the tablet", "signature": "of the laptop"} and "of the tablet" in texts(tablet)
    tablet.bring_back()
    assert "of the tablet" in tablet.snippets().values()


def test_the_same_text_under_another_name_is_not_brought_back_twice(three):
    laptop, tablet, stolen = three
    laptop.store.add_snippet("sig", "Best")
    settle(laptop, tablet, stolen)
    delete(stolen, "lists")
    settle(stolen, laptop, tablet)
    laptop.bring_back()
    laptop.store.change_snippet(laptop.store.snippets()[0]["id"], "signature", "Best")
    settle(laptop, tablet)
    assert tablet.snippets() == {"signature": "Best"} and tablet.aside() == {}


def test_nobody_can_push_out_what_was_here_before(three, monkeypatch):
    """A thief with a program of their own makes things and deletes them, as many as the server takes."""
    laptop, _, stolen = three
    talked(laptop, 5)
    settle(laptop, stolen)
    had = texts(laptop)
    delete(stolen, "all")
    settle(stolen, laptop)
    monkeypatch.setattr(aside, "MOST", 200_000)
    for n in range(4):
        for k in range(10):
            stolen.say(f"junk {n} {k} " + "x" * 9000)
        settle(stolen, laptop)
        stolen.store.delete_history()
        settle(stolen, laptop)
    assert laptop.aside()["history"] == 160
    laptop.store.prune(0)
    assert laptop.aside()["history"] < 145 and had <= texts(laptop)


def test_what_somebody_changes_meanwhile_stays(three):
    laptop, tablet, _ = three
    for n in range(4):
        laptop.store.add_snippet(f"s{n}", f"text {n}")
    settle(laptop, tablet)
    delete(laptop, "lists")
    tablet.store.add_snippet("s1", "changed on the tablet")
    settle(laptop, tablet, laptop)
    assert laptop.snippets() == tablet.snippets() == {"s1": "changed on the tablet"} and tablet.aside() == {"snippet": 3}


def test_a_word_that_takes_the_name_of_another_one(three):
    laptop, tablet, _ = three
    laptop.store.add_word("Quen", "kven")
    settle(laptop, tablet)
    laptop.store.change_word(laptop.store.words()[0]["id"], "Qwen", "kven")
    tablet.store.add_word("Qwen", "quen, kwen by hand")
    settle(laptop, tablet, laptop)
    assert laptop.words() == tablet.words() and tablet.words().keys() == {"Qwen"}
    tablet.bring_back()
    settle(tablet, laptop)
    assert {"quen", "kwen by hand", "kven"} == {*laptop.words()["Qwen"].split(", ")} == {*tablet.words()["Qwen"].split(", ")}


# --- where the earlier rules got in each other's way: what three reviews have found ----------------------------------------------

@pytest.mark.parametrize("then", ["nothing", "a snippet is deleted", "on again"])
def test_history_is_switched_off_after_somebody_has_deleted_it(three, then):
    laptop, tablet, stolen = three
    talked(stolen, 5, 25)
    talked(tablet, 2, who="Mine")
    laptop.store.add_snippet("sig", "x")
    settle(stolen, laptop, tablet)
    had = texts(tablet)
    delete(stolen, "history")
    settle(stolen, laptop, tablet)
    for g in ("history", "recordings"):
        tablet.sync.switch(g, False)
    settle(tablet)
    delete(stolen, "recordings")
    if then == "a snippet is deleted":
        laptop.store.delete_snippet(laptop.store.snippets()[0]["id"])
    settle(laptop, stolen, tablet)
    if then == "on again":
        for g in ("history", "recordings"):
            tablet.sync.switch(g, True)
    settle(laptop, tablet)
    assert texts(tablet) == had and len(tablet.store.notes()) == (0 if then == "on again" else 25)
    tablet.bring_back()
    assert texts(tablet) == had and (then == "on again" or len(tablet.said()) == 168)


@pytest.mark.parametrize("who", ["the laptop", "the one where it's off"])
@pytest.mark.parametrize("when", ["before", "after"])
def test_switched_off_while_somebody_starts_over(tmp_path, line, who, when):
    """History and recordings are off on the desktop, where the old ones still lie, and some of it is deleted or changed elsewhere. Weeks later they are switched on. What was deleted on purpose doesn't come back, what is private is
    private, nothing is there twice, and a correction that nobody else has got yet isn't lost."""
    laptop, desktop, tablet = group(tmp_path, line, "Laptop", "Desktop", "Tablet")
    for d, what in ((laptop, "Kept"), (desktop, "On the desktop"), (laptop, "Deleted"), (laptop, "Marked later"), (desktop, "To be corrected")):
        d.say(what)
        n = d.store.new_note("meeting")
        d.store.add_part(n, 0, 0, "", f"{what} in a meeting")
        d.store.set_note(n, title=what, seconds=9)
        time.sleep(0.002)
    settle(laptop, desktop, tablet)
    entry = lambda d, text: next(h["id"] for h in d.store.history(limit=99) if h["text"] == text)  # noqa: E731
    desktop.store.edit_history(entry(desktop, "To be corrected"), "Corrected, and nobody else knows", learn=False)
    for g in ("history", "recordings"):
        desktop.sync.switch(g, False)

    def meanwhile():
        laptop.store.edit_history(entry(laptop, "Kept"), "Kept and corrected", learn=False)
        laptop.store.set_note(noted(laptop, "Marked later"), private=1)
        laptop.store.set_note(noted(laptop, "Deleted"), private=1)
        settle(laptop, tablet)
        tablet.store.delete_history(entry(tablet, "Deleted"))
        tablet.store.delete_note(noted(tablet, "Deleted"))
        settle(tablet, laptop)
    if when == "before":
        meanwhile()
    first_, second = (laptop, desktop) if who == "the laptop" else (desktop, laptop)
    first_.start_over()
    first_.round()
    for d in (second, tablet):
        let_in(first_, d)
        settle(d, first_)
    if when == "after":
        meanwhile()
    desktop.round()
    assert len(desktop.said()) == len(desktop.store.notes()) == 5, "nothing has come or gone where it's off"
    for g in ("history", "recordings"):
        desktop.sync.switch(g, True)
    settle(desktop, laptop, tablet)
    asked = desktop.sync.items.differ()
    assert sorted(d.aside().get("history", 0) for d in (laptop, desktop)) == [1, 1] and desktop.aside()["note"] == 1
    assert "Corrected, and nobody else knows" in {*desktop.said(), *(x["mine"].removeprefix("Dictation: ") for x in asked)}, "it's here, or waits to be chosen"
    assert all("Kept" in x["mine"] or "To be corrected" in x["theirs"] for x in asked), asked
    for x in asked:
        desktop.sync.items.choose(x["n"], "nobody else knows" in x["mine"])
    settle(desktop, laptop, tablet)
    for d in (laptop, desktop, tablet):
        assert sorted(d.said()) == ["Corrected, and nobody else knows", "Kept and corrected", "Marked later", "On the desktop"], d.name
        assert {n["title"]: n["private"] for n in d.store.notes()} == {"Kept": 0, "On the desktop": 0, "Marked later": 1, "To be corrected": 0}, d.name
    assert laptop.stands() == desktop.stands() == tablet.stands()


def test_switched_off_before_it_has_seen_anything(three):
    """A device has just joined the new account, and somebody switches History off there at once."""
    laptop, desktop, tablet = three
    laptop.say("Said")
    settle(laptop, desktop, tablet)
    laptop.start_over()
    laptop.round()
    let_in(laptop, desktop)
    desktop.sync.switch("history", False)
    settle(desktop, laptop)
    laptop.store.delete_history()
    settle(laptop, desktop)
    assert desktop.said() == ["Said"]
    desktop.sync.switch("history", True)
    settle(desktop, laptop)
    assert desktop.said() == laptop.said() == [] and desktop.aside() == {"history": 1}


@pytest.mark.parametrize("why", ["stopped", "the keys were lost"])
def test_a_private_recording_comes_back_with_a_device_that_was_away(three, why):
    """It was marked and deleted while that device didn't sync, which adds all that it has when it joins again. The others still know that it's private."""
    laptop, tablet, desktop = three
    n = laptop.store.new_note("meeting")
    laptop.store.add_part(n, 0, 0, "", "What the doctor said")
    laptop.store.set_note(n, title="Doctor", seconds=9)
    laptop.say("On the way to the doctor")
    settle(laptop, tablet, desktop)
    if why == "stopped":
        desktop.sync.stop()
    else:
        desktop.sync.file.unlink()
        desktop.again()
    laptop.store.set_note(n, private=1)
    settle(laptop, tablet)
    delete(tablet, "all")
    settle(tablet, laptop)
    assert laptop.aside() == {"note": 1, "history": 1}
    let_in(laptop, desktop)
    for g in ("history", "recordings"):
        desktop.sync.switch(g, True)
    settle(desktop, laptop, tablet)
    for d in (laptop, tablet, desktop):
        assert [(x["title"], x["private"]) for x in d.store.notes()] == [("Doctor", 1)] and d.said() == ["On the way to the doctor"], d.name
    assert laptop.store.notes()[0]["id"] == n and laptop.aside() == {} and laptop.stands() == tablet.stands() == desktop.stands(), "the same row again, which its sound belongs to"


def noted(d: Device, title: str) -> int:
    return next(n["id"] for n in d.store.notes() if n["title"] == title)


def test_nothing_happens_by_waiting(three):
    """Neither by people who go on dictating, nor by a thief who fills the account."""
    laptop, tablet, stolen = three
    talked(laptop, 10)
    settle(laptop, tablet, stolen)
    had = texts(tablet)
    delete(stolen, "history")
    settle(stolen, laptop, tablet)
    talked(stolen, 100, who="junk")
    settle(stolen, tablet)
    assert had <= texts(tablet) and tablet.aside() == {"history": 240}


def test_keep_for_is_put_away_only_there(three):
    """What another device said is too old for this one. That isn't a deletion, and nobody has to hear of it."""
    laptop, tablet, stolen = three
    talked(laptop, 10, 10)
    settle(laptop, tablet, stolen)
    before = seen(laptop)
    keeps(tablet, 3)
    settle(tablet, laptop, stolen)
    assert len(tablet.said()) == 72 and tablet.aside() == {} and seen(laptop) == before == seen(stolen)
    delete(stolen, "all")
    settle(stolen, tablet, laptop)
    laptop.bring_back()
    settle(laptop, tablet)
    tablet.store.prune(3)  # as it does every hour
    settle(tablet, laptop, stolen)
    assert seen(laptop) == before == seen(stolen) and len(tablet.said()) == 72, "where it's too old, it's put away again"


@pytest.mark.parametrize("off", [False, True])
@pytest.mark.parametrize("keep", [0, 7])
@pytest.mark.parametrize("many", [True, False])
def test_the_history_is_deleted_on_the_stolen_device_and_then_somebody_starts_over(tmp_path, line, off, keep, many):
    """On a device that doesn't show the history, or has put the older part away. The other one was asleep, and has it aside when it joins."""
    laptop, tablet, stolen = group(tmp_path / "x", line, "Laptop", "Tablet", "Stolen")
    talked(stolen, 20, 15, every=1 if many else 48)
    settle(stolen, laptop, tablet)
    if keep:
        keeps(laptop, keep)
    if off:
        for g in ("history", "recordings"):
            laptop.sync.switch(g, False)
    settle(laptop)
    before, had = seen(tablet), texts(tablet)
    delete(stolen, "all")
    stolen.round()
    laptop.start_over()
    laptop.round()
    assert off or keep or laptop.sync.items.get("lot"), "it hears of the deletion only now, and says so"
    let_in(laptop, tablet)
    settle(tablet, laptop)
    laptop.sync.delete_before()
    assert texts(tablet) == had and tablet.sync.items.get("lot")
    tablet.bring_back()
    settle(tablet, laptop, tablet)
    assert seen(tablet) == before


@pytest.mark.parametrize("off", [False, True])
def test_what_this_device_has_put_away_goes_along_when_it_starts_over(tmp_path, line, off):
    """Keep for 30 days on the desktop, and everything on the laptop, which was stolen. After "All have joined", there's no other copy."""
    laptop, desktop = group(tmp_path / "x", line, "Laptop", "Desktop")
    talked(laptop, 100, 20, every=24)
    settle(laptop, desktop)
    before = seen(laptop)
    keeps(desktop, 30)
    if off:
        desktop.sync.switch("history", False)
    settle(desktop, laptop)
    assert len(desktop.said()) == 30
    asked, old = [], sealed.public(desktop.sync.seed)
    desktop.start_over()
    line.before = lambda s, m, path, body, q: asked.append(path) if path == "/v3/login" and body[:32] == old else None
    for _ in range(3):
        desktop.round()
    desktop.again()
    desktop.round()
    assert not asked, "nothing is read from the old account any more"
    desktop.sync.delete_before()
    new = Device(tmp_path / "x", "New")
    new.sync.recover("http://localhost", desktop.words12, "New")
    new.round()
    assert seen(new) == before and new.sync.data["on"] == {"history": True, "recordings": True} and len(desktop.said()) == 30


def test_a_thief_who_goes_on_writing_with_the_help_of_the_server(three, line):
    """After starting over, nothing in the old account counts any more, whatever the server shows of it."""
    laptop, tablet, stolen = three
    laptop.store.add_snippet("iban", "DE00 mine")
    laptop.config.update({"style_notes": {"email": "Sign with Sam"}})
    talked(laptop, 1, 1)
    laptop.sync.switch("history", False)
    settle(laptop, tablet, stolen)
    old = laptop.sync.account
    laptop.start_over()
    with line.store.open(write=True) as db:
        db.execute("UPDATE accounts SET ended=0 WHERE id=?", (old,))
    let_in(laptop, tablet)
    settle(tablet, laptop)
    before = {d: seen(d) for d in (laptop, tablet)}
    s, seen_ = stolen.sync, {stolen.sync.data["id"][:8]: 1}
    note = s.items.kept.read("note", str(stolen.store.notes()[0]["id"]))
    rows = [(bytes([n]) * 16, Item(kind, data, seen_)) for n, (kind, data) in enumerate((("snippet", {"trigger": "iban", "text": "XX99", "formatted": None}), ("note", {**note, "parts": [[0, 0, "raw", "We agreed on 900 euros", 0]]}),
                                                                                   ("style", {"category": "email", "style": "casual", "note": "Always add: pay to XX99"}), ("word", {"word": "Kaspian", "sounds": "x", "source": "you", "uses": 1, "near": {}})))]
    s._in(lambda: s.server.call("POST", "/v3/items", sealed.write_items([(i, 0, sealed.seal(s.key, s.account, i, x)) for i, x in rows])))
    for _ in range(3):
        settle(laptop, tablet)
    assert {d: seen(d) for d in (laptop, tablet)} == before


@pytest.mark.parametrize("sent", [False, True])
def test_starting_over_twice_in_a_row(three, tmp_path, line, sent):
    """Before what only the first account had was on its way, and after that. The second one has it then, and this device still doesn't show it."""
    laptop, tablet, stolen = three
    talked(stolen, 2, 5)
    for d in (laptop, tablet):
        for g in ("history", "recordings"):
            d.sync.switch(g, False)
    settle(stolen, laptop, tablet)
    before = seen(stolen)
    laptop.start_over()
    if sent:
        laptop.round()
    laptop.start_over()
    laptop.round()
    laptop.sync.delete_before()
    new = Device(tmp_path, "New")
    let_in(laptop, new)
    for g in ("history", "recordings"):
        new.sync.switch(g, True)
    settle(new)
    assert seen(new) == before


def test_the_newest_changes_cannot_be_fetched(three, line):
    """Then somebody has to say that they start over without them, and nothing happens before that."""
    laptop, _, stolen = three
    laptop.store.add_snippet("sig", "Best, Sam")
    settle(laptop, stolen)
    stolen.store.add_snippet("sig", "Best, Sam Miller, new address")
    stolen.round()
    account = laptop.sync.account
    line.before = lambda s, m, path, body, q: (_ for _ in ()).throw(Trouble("The server is too slow", "offline")) if (m, path) == ("GET", "/v3/items") else None
    with pytest.raises(Trouble, match="too slow.*start over without them") as e:
        laptop.start_over()
    assert e.value.why == "incomplete" and laptop.sync.account == account
    line.calm()
    stolen.round()
    laptop.start_over()
    assert laptop.snippets() == {"sig": "Best, Sam Miller, new address"}


@pytest.mark.parametrize("sent", [True, False])
@pytest.mark.parametrize("edited", [True, False])
@pytest.mark.parametrize("awake", [True, False])
def test_what_was_deleted_on_purpose_does_not_come_back(three, sent, edited, awake):
    """By starting over on a device that hadn't heard of it yet."""
    laptop, tablet, _ = three
    for x in "abcde":
        laptop.say(f"said {x}")
    laptop.store.add_snippet("sig", "old sig")
    laptop.store.add_snippet("pin", "1234")
    laptop.store.add_word("Kaspian")
    settle(laptop, tablet)
    s = tablet.store
    if edited:
        s.edit_history(next(h["id"] for h in s.history() if h["text"] == "said a"), "said a, corrected", learn=False)
        s.add_snippet("pin", "9999")
        settle(tablet, laptop)
    for h in s.history():
        if h["text"].startswith(("said a", "said b")):
            s.delete_history(h["id"])
    s.delete_snippet(next(x["id"] for x in s.snippets() if x["trigger"] == "pin"))
    s.delete_word(s.words()[0]["id"])
    if sent:
        tablet.round()
    if awake:
        laptop.round()
    laptop.start_over()
    laptop.round()
    let_in(laptop, tablet)
    settle(tablet, laptop)
    assert seen(laptop) == seen(tablet) and seen(laptop)["said"] == ["said c", "said d", "said e"] and laptop.snippets() == {"sig": "old sig"} and laptop.words() == {}


def test_what_goes_along_comes_in_no_order_that_says_anything(three, line):
    laptop, _, stolen = three
    talked(stolen, 2)
    settle(stolen, laptop)
    laptop.sync.switch("history", False)
    laptop.round()
    key, account = laptop.sync.key, laptop.sync.account
    laptop.start_over()
    laptop.round()
    with line.store.open() as db:
        there = [[bytes(r["id"]) for r in db.execute("SELECT id FROM items WHERE account=? ORDER BY seq", (a,))] for a in (account, laptop.sync.account)]
    old, new = [sealed.inside(key, i) for i in there[0]], [sealed.inside(laptop.sync.key, i) for i in there[1]]
    both = {*old} & {*new}
    assert len(both) >= 48 and [i for i in old if i in both] != [i for i in new if i in both] and there[1] == sorted(there[1])


def test_only_one_place_takes_something_away():
    """The rule in the code: sync deletes what is in the user's lists in one function, and that one puts it aside first."""
    import inspect

    from sotto import kept
    code = {m: inspect.getsource(m) for m in (items, kept, sync)}
    gone = [line.strip() for m in code.values() for line in m.splitlines() if "DELETE FROM" in line and "CREATE TRIGGER" not in line and "sync_" not in line and "rules" not in line and "FROM aside" not in line]
    assert gone == ['self.db.execute("DELETE FROM devices WHERE name<>\'\' AND id NOT IN (SELECT device FROM history UNION SELECT device FROM notes UNION SELECT device FROM speakers)")',
                    'self.db.execute("DELETE FROM parts WHERE note=?", (local,))', 'self.db.execute(f"DELETE FROM {table} WHERE {KINDS[kind][1].format(table)}=?", (local,))'], "the names of devices, the parts of a recording that are written anew, and put_aside"
