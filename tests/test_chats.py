"""Following a chat with a coding agent, and going to the place that somebody asks about."""
import io
import json
import re
import sys
import time
from types import SimpleNamespace

import pytest

from sotto import asking, chats, jump, meaning, presence, route
from sotto.chats import Chats

TALK = [("a1", "user", "The invoice header should be dark blue, Marta asked for that."), ("a2", "assistant", "I changed the colour in `invoice.css` and ran the tests. All 42 pass."),
        ("b1", "user", "here is what the server says\n\n<pasted_content id=\"77\">\n2026-11-03 12:01 worker started\n2026-11-03 12:04 ERROR upstream timed out after 30 s\nDB_PASSWORD=tulip-77-garden\n</pasted_content>"),
        ("b2", "assistant", "The payment service didn't answer in time. I'd raise the limit to 60 seconds, and add a second try."),
        ("c1", "user", "no, keep the limit. Call them again after five minutes instead"), ("c2", "assistant", "Done. `retry.py` waits five minutes now."),
        ("d1", "user", "the newsletter goes out on Thursdays from now on"), ("d2", "assistant", "I moved the job to Thursday at nine.")]


def given(rows=TALK, session="one", at=0, **more):
    return {"session": session, "agent": "claude", "pane": "herdr:w1:p1", "pid": 4711, "folder": "/work/shop", "rows": [[*r, at] for r in rows], **more}


@pytest.fixture
def there(tmp_path):
    c = Chats(tmp_path / "chats.db")
    c.take(given())
    yield c
    c.close()


def places(c, question, chat="one", **more):
    look = c.look(question, c.db.execute("SELECT id FROM chats WHERE session=?", (chat,)).fetchone()[0], **more)
    return look.clear, [p.row for p in look.places]


@pytest.mark.parametrize("question, row", [("What did I say about Marta?", "a1"), ("where was that log with the timeout", "b1"), ("When did you suggest a second try?", "b2"), ("take me to the newsletter thing", "d1")])
def test_it_finds_where_something_was_said(there, question, row):
    assert places(there, question)[1] == [row]


@pytest.mark.parametrize("question, clear", [("What did I say about Marta?", True), ("where was that log with the timeout", True), ("take me to the newsletter thing", True), ("where was that thing about the tests or the minutes", False)])
def test_it_goes_there_only_if_it_stands_out(there, question, clear):
    assert places(there, question)[0] == clear


@pytest.fixture(params=["with the table", "without it", "with a broken one"])
def table(request, monkeypatch, tmp_path):
    """What words mean comes from a file. The words themselves have to do if it isn't there."""
    if request.param != "with the table":
        (tmp_path / "data").mkdir()
        if "broken" in request.param:
            (tmp_path / "data/meanings-en.npz").write_bytes(b"PK\x03\x04 and then nothing")
        monkeypatch.setattr(meaning, "__file__", str(tmp_path / "meaning.py"))
    for f in (meaning._table, meaning._bits, meaning.there):
        f.cache_clear()
    yield request.param
    monkeypatch.undo()
    for f in (meaning._table, meaning._bits, meaning.there):
        f.cache_clear()


def test_with_and_without_the_table(table, tmp_path):
    c = Chats(tmp_path / "table.db")
    c.take(given())
    assert places(c, "What did I say about Marta?") == (True, ["a1"]) and places(c, "What did I say about the zebra?") == (False, [])
    if meaning.there():
        c.chat = 1
        ranked = lambda q: c._rank(q, None, time.time())[1]
        assert table == "with the table" and ranked("when did you say nobody replied")[0].row == "b2" and ranked("the mailing that people get every week")[0].row == "d1", "said in quite other words"
    c.close()


def test_a_name_that_only_sounds_alike_is_offered_and_not_gone_to(there):
    clear, rows = places(there, "What did Martha want?")
    assert not clear and "a1" in rows


SPOKEN = [("s1", "user", "we call it Oventide from now on, not Crumbline"), ("s2", "assistant", "Renamed everywhere. In `nginx.conf` the name stands twice, and notify/sms.py is gone."), ("s3", "user", "Ottilie can't sign in, and Kofi neither"), ("s4", "assistant", "There was a dot missing in her address."),
          ("s5", "user", "the kubectl command from yesterday doesn't work any more"), ("s6", "assistant", "The cluster has a new address.")]


@pytest.mark.parametrize("question, row", [("when did I say it's called oven tied", "s1"), ("where was that about oh tilly", "s3"), ("What did I say about Coffee?", "s3"), ("when did you talk about engine x", "s2"), ("when did s m s dot pie go", "s2"), ("the cube control command", "s5"), ("what was it with steam c m d", "u1"), ("what does traffic dot g d do", "u2"), ("the warning about the legion Ella", "u3")])
def test_a_name_as_speech_recognition_hears_it(there, question, row):
    there.take(given([*SPOKEN, ("u1", "user", "how do I upload it with steamcmd"), ("u2", "user", "look into traffic.gd please"), ("u3", "user", "is there a danger of Legionellen in the pipes")]))
    there.chat, turn = 1, lambda row: there.db.execute("SELECT turn FROM messages WHERE row=?", (row,)).fetchone()[0]
    _, ranked = there._rank(question, None, time.time())
    assert turn(ranked[0].row) == turn(row), [(p.row, p.score) for p in ranked]


def test_a_word_that_only_sounds_like_a_name_still_means_itself(there):
    there.take(given([*SPOKEN, ("t1", "user", "the coffee machine in the kitchen is broken"), ("t2", "assistant", "I'm sorry to hear that.")]))
    assert places(there, "what was it with the coffee machine")[1][0] == "t1"


def test_what_was_never_said_is_not_found(there):
    for question in ("What did I say about the zebra?", "Where did I paste the train tickets?", "What did I say about Leonora?"):
        assert places(there, question) == (False, []), question


def test_only_the_chat_that_was_asked_about(there):
    there.take(given([("x1", "user", "Marta wants the menu in green")], session="two", pane="herdr:w1:p2"))
    assert places(there, "What did I say about Marta?")[1] == ["a1"] and places(there, "What did I say about Marta?", "two")[1] == ["x1"]
    assert places(there, "Where was the newsletter?", "two") == (False, [])


def test_each_message_counts_once_and_what_the_program_writes_does_not(there):
    n = lambda: there.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    assert there.take(given()) == 0 and n() == len(TALK)
    assert there.take(given([("e1", "user", "<command-name>/compact</command-name>"), ("e2", "user", "<local-command-stdout>Compacted</local-command-stdout>"), ("e3", "user", "This session is being continued from a previous conversation that ran out of context. Marta"),
                             ("e4", "user", "[Request interrupted by user]"), ("e5", "user", "<task-notification>done</task-notification>"), ("e6", "user", "yes do that\n<system-reminder>Marta is in here</system-reminder>")])) == 1
    assert there.db.execute("SELECT text FROM messages WHERE row='e6'").fetchone()[0] == "yes do that"


def test_a_password_is_in_no_byte_of_the_file(there, tmp_path):
    there.refresh()
    assert "•••" in there.db.execute("SELECT text FROM messages WHERE row='b1'").fetchone()[0]
    files = [f.read_bytes() for f in tmp_path.glob("chats.db*")]
    assert files and not any(b"tulip-77" in f or b"tulip 77" in f for f in files) and any(b"upstream" in f for f in files)


def test_forgetting_leaves_no_word(there, tmp_path):
    there.refresh()
    assert there.forget() == len(TALK) and there.empty()
    assert not any(b"Marta" in f.read_bytes() or b"marta" in f.read_bytes() for f in tmp_path.glob("chats.db*"))
    assert there.take(given()) == 0 and there.empty(), "a chat that is resumed is handed over once more, but forgotten is forgotten"
    assert there.take(given([("k1", "user", "Marta wants it lighter after all")])) == 1 and places(there, "What did I say about Marta?") == (True, ["k1"]), "and it goes on"


def test_what_was_on_its_way_when_everything_was_forgotten_stays_away(there):
    read = time.time() * 1000
    there.forget()
    late = given([("l1", "user", "the rest of the old chat, about Marta")])
    assert there.take({**late, "read": read}) == 0 and there.take({**late, "read": time.time() * 1000 + 5}) == 1


def test_a_long_chat_is_searched_quickly(tmp_path):
    import random
    from pathlib import Path
    r, c = random.Random(1), Chats(tmp_path / "long.db")
    common = (Path(chats.__file__).parent / "data/common-en.txt").read_text().split()[:9000]
    say = lambda n: " ".join(r.choices(common, [1 / (i + 5) for i in range(len(common))], k=n))
    rows = [(f"r{i}", "assistant" if i % 2 else "user", say(80 if i % 2 else 20)) for i in range(3000)]
    rows[500] = ("r500", "user", "Marta wants the brochure in dark green by Friday")
    for i in range(0, 3000, 200):
        c.take(given(rows[i:i + 200]))
    c.refresh()
    c.close()
    c = Chats(tmp_path / "long.db")
    looks = [c.look(q, 1) for q in ("What did I say about Marta?", "what did we decide about the price of the water", "where was that thing with the green brochure")]
    assert looks[0].places[0].row == "r500" == looks[2].places[0].row and max(x.ms for x in looks) < 1500, [x.ms for x in looks]
    c.close()


def test_what_is_older_than_thirty_days_goes_or_sooner_if_that_is_set(tmp_path):
    now, c = time.time(), Chats(tmp_path / "old.db")
    c.take(given(TALK[:2], at=int((now - 31 * 86400) * 1000)), now=now - 31 * 86400)
    c.take(given(TALK[2:], at=int((now - 8 * 86400) * 1000)), now=now - 8 * 86400)
    assert (chats.days({"keep_days": 0}), chats.days({"keep_days": 365}), chats.days({"keep_days": 7})) == (30, 30, 7)
    assert c.forget(now - 30 * 86400) == 2 and c.forget(now - 7 * 86400) == 6 and c.empty() and not c.db.execute("SELECT 1 FROM chats").fetchone()
    c.close()


def test_a_place_has_one_chat(there):
    assert there.found_at("herdr:w1:p1")["session"] == "one" == there.found_at(pids=[4711])["session"] and there.found_at("herdr:w9:p9") is None and there.found_at("", []) is None
    there.take(given([("x1", "user", "something else")], session="two"))
    assert there.found_at("herdr:w1:p1")["session"] == "two"


@pytest.mark.parametrize("rows", [None, "text", {"a": 1}, [None, 3, "x", [], ["a"], ["a", "user"], ["a", "user", None, 0], ["", "user", "x", 0], ["a", "tool", "x", 0], ["a", "user", {"text": "x"}, 0], [1, "user", "x", 0]]])
def test_another_form_of_the_messages_means_that_nothing_new_is_found(there, rows):
    assert there.take({**given(), "rows": rows}) == 0 and places(there, "What did I say about Marta?") == (True, ["a1"])
    assert there.take({}) == 0 and there.take(given([("f1", "user", "but this is fine")], at="soon")) == 1


def test_a_long_message_is_found_by_a_piece_in_the_middle(tmp_path):
    c = Chats(tmp_path / "long.db")
    c.take(given([("p1", "user", "the whole list:\n<pasted_content id=\"1\">\n" + "\n".join(f"item {i} costs {i * 3} euros" for i in range(300)) + "\nthe harpsichord needs new strings\n" + "\n".join(f"item {i} is there" for i in range(300)) + "\n</pasted_content>"), ("p2", "assistant", "Noted.")]))
    look = c.look("where was the harpsichord?", 1)
    assert look.clear and look.places[0].pasted and "harpsichord" in look.places[0].text and len(look.places[0].text.split()) <= chats.PIECE and "pasted_content" not in chats.excerpt(look.places[0])
    c.close()


# --- the command ------------------------------------------------------------------------------------------------------

def fed(monkeypatch, tmp_path, what, **settings):
    monkeypatch.setattr(chats, "FILE", tmp_path / "chats.db")
    monkeypatch.setattr("sotto.config.Config", lambda: {"chats": True, "history": True, "keep_days": 0, **settings})
    monkeypatch.setattr(chats.Chats.__init__, "__defaults__", (tmp_path / "chats.db",))
    monkeypatch.setattr(route, "my_pane", lambda: "herdr:w1:p1")
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(what if isinstance(what, bytes) else json.dumps(what).encode())))
    return chats.run([])


def test_the_command_takes_it_in_and_only_if_that_is_switched_on(monkeypatch, tmp_path):
    for off in ({"chats": False}, {"history": False}):
        assert fed(monkeypatch, tmp_path, given(), **off) == 0 and not (tmp_path / "chats.db").exists()
    assert fed(monkeypatch, tmp_path, given()) == 0 and (tmp_path / "chats.db").exists()
    assert fed(monkeypatch, tmp_path, b"{nonsense") == 1 and fed(monkeypatch, tmp_path, b"[1]") == 1
    c = Chats(tmp_path / "chats.db")
    assert c.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == len(TALK) and not c.shelf.unread(1), "and it's in the index already"
    if sys.platform != "win32":
        assert (tmp_path / "chats.db").stat().st_mode & 0o77 == 0
    c.close()


# --- the jump -----------------------------------------------------------------------------------------------------------

class Herdr:
    """herdr with Claude Code and its plugin in one pane."""

    def __init__(self, session="one", deny="", finds=True):
        self.session, self.deny, self.finds, self.pressed, self.scrolled, self.at, self.used = session, deny, finds, [], [], [], set()

    def press(self, pane):
        self.pressed.append(pane)
        if pane != "herdr:w1:p1":
            return False
        to = json.loads(jump.TARGET.read_text())
        if to["session"] == self.session and to["n"] not in self.used and time.time() * 1000 < to["key"] and self.deny is not None:
            self.used.add(to["n"])
            self.at.append(to["row"])
            jump.DONE.write_text(json.dumps({"n": to["n"], "deny": self.deny}))
        return True

    def scroll_to(self, pane, words):
        self.scrolled.append((pane, words))
        return self.finds

    def pane_in_front(self, client):
        return "herdr:w1:p1"


@pytest.fixture
def herdr(monkeypatch, tmp_path):
    monkeypatch.setattr(jump, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(jump, "TARGET", tmp_path / "chat-target")
    monkeypatch.setattr(jump, "DONE", tmp_path / "chat-done")
    monkeypatch.setattr(jump, "ANSWER_S", 0.15)
    h = Herdr()
    monkeypatch.setitem(route.TERMINALS, "herdr", h)
    return h


CHAT = {"session": "one", "pane": "herdr:w1:p1", "agent": "claude"}


def test_one_key_for_one_question(herdr):
    ticket = jump.Ticket()
    assert jump.go(CHAT, "a1", "x", ticket) == jump.THERE and herdr.pressed == ["herdr:w1:p1"] and herdr.at == ["a1"] and not jump.TARGET.exists()
    assert jump.go(CHAT, "b1", "x", ticket) == jump.TYPE and jump.go(CHAT, "b1", "x", None) == jump.TYPE and herdr.pressed == ["herdr:w1:p1"], "a ticket is good for one, and without one there's none"
    left = json.loads(jump.TARGET.read_text())
    assert left["key"] == 0 and left["typed"] > time.time() * 1000, "what is left can only be used by typing /there"


def test_the_key_counts_for_a_few_seconds_only(herdr, monkeypatch):
    seen = []
    monkeypatch.setattr(herdr, "press", lambda pane: seen.append(json.loads(jump.TARGET.read_text())) or True)
    before = time.time() * 1000
    assert jump.go(CHAT, "a1", "x", jump.Ticket()) == jump.TYPE and before + 4000 < seen[0]["key"] < before + 6000


def test_without_herdr_no_key_goes_out(herdr):
    for pane in ("", "tmux:/tmp/tmux-1000/default:%3"):
        assert jump.go({**CHAT, "pane": pane}, "a1", "x", jump.Ticket()) == jump.TYPE and herdr.pressed == [] and json.loads(jump.TARGET.read_text())["key"] == 0


def test_when_it_is_no_longer_on_the_screen_and_when_the_terminal_has_the_text(herdr):
    herdr.deny = "nothing drawn under that requestId"
    assert jump.go(CHAT, "a1", "x", jump.Ticket()) == jump.OLD and not herdr.scrolled
    herdr.deny = "transcript not scrollable here"
    assert jump.go(CHAT, "a1", "The invoice header should be dark blue, Marta asked for that.", jump.Ticket(), "Marta asked for that. Again") == jump.THERE
    assert herdr.scrolled[0][1][0] == ("The invoice header should be dark", 0)
    herdr.finds = False
    assert jump.go(CHAT, "a1", "x", jump.Ticket()) == jump.STAYED and len(herdr.pressed) == 3


def test_a_phrase_that_comes_again_is_told_apart():
    assert dict(jump.phrases("yes do that now please", "no\nyes do that now please\nyes do that now please"))["yes do that"] == 2
    assert all("`" not in p and "*" not in p for p, _ in jump.phrases("I changed **the colour** in `invoice.css` and ran all the tests"))


def test_several_agents_in_front_mean_that_nobody_can_be_sure(monkeypatch, herdr):
    front = lambda tabs: jump.in_front(SimpleNamespace(in_front=lambda target: tabs), {"pid": 1})
    assert front([{5: "herdr"}]) == (["herdr:w1:p1"], []) and front([{7: "claude"}]) == ([], [7]) and front([{8: "bash"}]) == ([], [])
    assert front([{7: "claude"}, {9: "claude"}]) == ([], [7, 9])


# --- in the app ----------------------------------------------------------------------------------------------------------

@pytest.fixture
def life(window, herdr, monkeypatch, tmp_path):
    monkeypatch.setattr(chats, "FILE", tmp_path / "chats.db")
    monkeypatch.setattr(chats.Chats.__init__, "__defaults__", (tmp_path / "chats.db",))
    w = window(chats=True)
    w.told = []
    monkeypatch.setattr(presence, "chats", lambda on, asked=False: w.told.append("asked" if asked else on))
    w.asking.follow()
    w.asking._chats.take(given())
    w.engine.desktop.focused = lambda: {"window": 1, "pid": 1, "terminal": True, "class": "ghostty"}
    w.engine.desktop.in_front = lambda target: [{5: "herdr"}]
    w.warmed = []
    monkeypatch.setattr(w.asking.recall, "warm", lambda: w.warmed.append(1))
    w.herdr = herdr
    return w


def spoken(w, words, **how):
    w.asking._by_program = how.get("by_program", False)
    heard = w.asking.listen()
    heard({"text": words})
    assert w.wait(lambda: w.asking.card["stage"] == "done", 8), w.asking.card
    return w.asking.card


def test_a_spoken_question_moves_the_terminal_and_shows_the_place(life):
    w, shown = life, []
    w.asking.changed.connect(lambda: shown.append(w.asking.card["spotNote"]))
    card = spoken(w, "What did I say about Marta?")
    assert not any("could be" in note for note in shown), "no list flashes up on the way"
    assert card["spot"] == "there" and "gone there" in card["spotNote"] and w.herdr.at == ["a1"] and len(w.herdr.pressed) == 1
    assert len(card["places"]) == 1 and card["places"][0]["label"] == "You, earlier" and "dark blue" in card["places"][0]["words"]
    assert not card["text"] and not card["sources"] and not w.warmed, "for a place, no model is loaded and nothing else is looked up"
    assert w.told == [True, "asked"], "and the plugins were called when they began to ask"


def test_a_question_that_wants_an_answer_gets_one_as_well(life, monkeypatch):
    w = life
    from tests.test_memory import say
    say(w.store, "Marta wants dark blue for the invoices", "2026-07-23 08:40")
    card = spoken(w, "What colour did Marta want?")
    assert card["spot"] == "there" and len(w.herdr.pressed) == 1 and card["sources"] and "invoices" in card["sources"][0]["words"]


def test_what_is_not_in_the_chat_is_looked_up_as_before(life):
    w = life
    from tests.test_memory import say
    say(w.store, "The train to Lyon leaves at nine", "2026-07-23 08:40")
    card = spoken(w, "What did I say about Lyon?")
    assert card["spot"] == "none" and card["spotNote"] == "Not found in this chat." and "Lyon" in card["sources"][0]["words"] and w.herdr.pressed == []


def test_what_is_nowhere_is_said_once(life):
    card = spoken(life, "What did I say about the zebra?")
    assert card["spotNote"] == "Not found, neither in this chat nor in anything else you've said." and card["note"] == card["text"] == "" and not card["places"] and not card["sources"]


@pytest.mark.parametrize("lacks,words", [("apart", "isn't connected"), ("gone", "isn't connected"), ("old", "too old"), ("", "/reload-plugins")])
def test_a_chat_that_cannot_be_looked_into(life, monkeypatch, lacks, words):
    """The plugin isn't there, or not in this session yet. The card says so, above what memory has."""
    from tests.test_memory import say
    w, wanted = life, []
    say(w.store, "The train to Lyon leaves at nine", "2026-07-23 08:40")
    monkeypatch.setattr(asking.connect, "lacks", lambda: lacks)
    w.engine.desktop.in_front = lambda target: [{4712: "claude"}]
    card = spoken(w, "What did I say about Lyon?")
    assert words in card["spotNote"] and card["apart"] is bool(lacks) and "Lyon" in card["sources"][0]["words"] and not card["places"] and w.herdr.pressed == []
    w.asking.connects.connect(lambda: wanted.append(1))
    w.asking.showConnect()
    assert wanted and w.asking.card["stage"] == ""
    w.engine.desktop.in_front = lambda target: [{4712: "codex"}]
    assert spoken(w, "What did I say about Lyon?")["spotNote"] == "", "other agents can't do that at all"
    w.engine.desktop.in_front = lambda target: [{4712: "claude"}, {4713: "claude"}]
    assert spoken(w, "What did I say about Lyon?")["spotNote"] == "", "and with two of them, nobody knows which one was meant"


def test_a_chat_that_has_just_begun_is_there_by_the_end_of_the_question(life):
    w = life
    w.engine.desktop.in_front = lambda target: [{4712: "claude"}]
    heard = w.asking.listen()
    w.asking._card.front.join(5)
    assert w.asking._card.chat is None
    w.asking._chats.take({**given([("n1", "user", "Ottilie wants the poster in green")], session="new"), "pid": 4712, "pane": ""})
    heard({"text": "What did I say about Ottilie?"})
    assert w.wait(lambda: w.asking.card["stage"] == "done", 8) and "green" in w.asking.card["places"][0]["words"]


def test_when_nothing_fits_well_the_card_says_so(life, monkeypatch):
    w = life
    p = lambda i, s: chats.Place(i, f"r{i}", True, time.time(), True, f"text {i}", False, s)
    look = chats.Look()
    w.asking._chats._decide(look, [p(1, 0.4), p(2, 0.35)], SimpleNamespace(words="text"))
    assert look.weak and not look.clear and len(look.places) == 2
    monkeypatch.setattr(w.asking._chats, "look", lambda *a: look)
    assert spoken(w, "where was that text")["spotNote"] == "Nothing fits well. These come closest."
    look.places.pop()
    assert spoken(w, "where was that text")["spotNote"] == "Nothing fits well. This comes closest."
    strong = chats.Look()
    w.asking._chats._decide(strong, [p(1, 0.6), p(2, 0.55)], SimpleNamespace(words="text"))
    assert not strong.weak and not strong.clear


BACKUPS = [("g1", "user", "the backup of the photos goes to the second disk"), ("g2", "assistant", "It does now."), ("h1", "user", "the backup of the letters goes to the first disk"), ("h2", "assistant", "It does now.")]


def test_torn_between_two_the_user_takes_one_and_then_the_other(life):
    w = life
    w.asking._chats.take(given(BACKUPS))
    card = spoken(w, "where was that about the backup")
    assert card["spot"] == "which" and len(card["places"]) == 2 and card["at"] == -1 and w.herdr.pressed == [], card
    assert all(k in p["words"] for k, p in zip(("photos", "letters") if "photos" in card["places"][0]["words"] else ("letters", "photos"), card["places"])), "each shows what tells it apart"
    i = next(i for i, p in enumerate(card["places"]) if "photos" in p["words"])
    w.asking.choose(i)
    assert w.wait(lambda: w.asking.card["spot"] == "there", 5) and w.herdr.at == ["g1"] and len(w.herdr.pressed) == 1 and w.asking.card["at"] == i and len(w.asking.card["places"]) == 2
    w.asking.choose(i)
    assert len(w.herdr.pressed) == 1, "it's there already"
    w.asking.choose(1 - i)
    assert w.wait(lambda: w.asking.card["spot"] == "there", 5) and w.herdr.at == ["g1", "h1"] and len(w.herdr.pressed) == 2, "the other one is one key away"


def test_the_reply_keys_and_a_number_take_a_place(life):
    w = life
    w.asking._chats.take(given(BACKUPS))
    from sotto.deck import Deck
    w.engine.cards = w.cards
    w.deck2 = Deck(w.cards, w.asking, w.fix, w.capture)
    card = spoken(w, "where was that about the backup")
    assert w.deck2.top == "answer" and w.engine._choosing()
    w.engine._on_key("reply", time.monotonic())
    assert not w.engine.recorder and w.deck2.top == "answer", "with a list in view the two keys alone do nothing"
    w.engine._on_key("2", time.monotonic())
    assert w.wait(lambda: w.asking.card["at"] == 1 and w.asking.card["spot"] == "there", 5) and w.herdr.at == [{"photos": "g1", "letters": "h1"}[next(k for k in ("photos", "letters") if k in card["places"][1]["words"])]]
    w.engine._on_key("9", time.monotonic())
    w.asking.close()
    assert len(w.herdr.pressed) == 1 and not w.engine._choosing()


def test_an_older_jump_does_not_take_over_from_a_newer_choice(life):
    w = life
    w.asking._chats.take(given(BACKUPS))
    spoken(w, "where was that about the backup")
    asked, spot = w.asking._card, w.asking._card.spot
    spot.turn = spot.at = 1
    w.asking._on_spotted(asked, spot, 0, "old")
    assert spot.at == 1 and spot.state != "old"


def test_who_said_it_and_when():
    from datetime import datetime
    at, now = lambda *a: datetime(2026, 12, *a).timestamp(), datetime(2026, 12, 28, 18, 0).timestamp()
    said = lambda ts, **k: chats.stamp(chats.Place(1, "a", **{"mine": True, "ts": ts, "timed": True, "text": "x", "pasted": False, **k}), {"agent": "claude"}, now)
    assert [said(at(28, 9, 12)), said(at(27, 23, 59)), said(at(23, 0, 5)), said(at(4, 14, 30))] == ["You, today, 9:12 AM", "You, yesterday, 11:59 PM", "You, Wednesday, 12:05 AM", "You, December 4, 2:30 PM"]
    assert said(at(28, 9, 12), mine=False) == "Claude, today, 9:12 AM" and said(0, timed=False, pasted=True) == "You pasted this, earlier"


def test_something_pasted_comes_with_what_was_written_before_it(there):
    look = there.look("where was that log with the timeout", 1)
    assert look.places[0].short.startswith("here is what the server says") and "timed out" in look.places[0].short


def test_what_tells_places_apart():
    texts = ["We went through the plan for the summer party again and then you said that the invoice for the tent should go to Anna and not to the club, because she pays it.",
             "We went through the plan for the summer party again and then you said that the invoice for the band should wait until they have really played."]
    a, b = chats.apart("invoice summer party", texts, 14)
    assert "tent" in a and "band" in b and len(a.split()) <= 16 and a.startswith("\u2026")


def test_a_program_that_starts_a_question_gets_no_key(life):
    card = spoken(life, "What did I say about Marta?", by_program=True)
    assert card["spot"] == "type" and "/there" in card["spotNote"] and life.herdr.pressed == []


def test_a_question_that_is_worked_out_again_goes_nowhere(life):
    w = life
    spoken(w, "What did I say about Marta?")
    w.asking._card.answer = asking.Answer("x", sources=[SimpleNamespace(source="history", ref=9)])
    w.asking.corrected(9)
    assert w.wait(lambda: w.asking.card["stage"] == "done", 5) and len(w.herdr.pressed) == 1


def test_typed_on_home_it_stays_in_memory(life):
    life.asking.ask("What did I say about Marta?")
    assert life.wait(lambda: life.asking.home["stage"] == "done", 5) and life.asking.home["spot"] == "" and life.herdr.pressed == []


def test_switched_off_everything_is_as_before(life, tmp_path):
    w = life
    w.config.data["chats"] = False
    w.asking.follow()
    assert w.told == [True, False] and w.asking._chats is None and not jump.TARGET.exists()
    card = spoken(w, "What did I say about Marta?")
    assert card["spot"] == "" and card["places"] == [] and w.herdr.pressed == [] and w.wait(lambda: w.warmed, 2)
    assert w.asking.keepsChats()
    w.asking.forgetChats()
    assert w.wait(lambda: not w.asking.keepsChats(), 5)


def item(w, name):
    return next((c for c in w.items() if str(c.property("title") or "") == name and c.isVisible()), None)


def test_the_switch_and_what_it_leaves_behind(window, monkeypatch, tmp_path):
    monkeypatch.setattr(chats, "FILE", tmp_path / "chats.db")
    monkeypatch.setattr(chats.Chats.__init__, "__defaults__", (tmp_path / "chats.db",))
    from sotto import app
    monkeypatch.setattr(app.connect, "Record", lambda: SimpleNamespace(agents={"claude": {}}))
    monkeypatch.setattr(app.connect, "lacks", lambda: "")
    w = window()
    w.hub.configChanged.connect(w.asking.follow)
    w.page("settings/memory")
    row = item(w, "Find things in my chats with Claude Code")
    assert row and w.config["chats"] is False and not item(w, "Forget my chats") and not (tmp_path / "chats.db").exists()
    assert "30 days" in row.property("detail") and "not what commands print" in row.property("detail")
    inside = lambda c: c is row or bool(c.parentItem()) and inside(c.parentItem())
    toggle = next(c for c in w.items() if c.property("checked") is not None and inside(c))
    toggle.click()
    assert w.wait(lambda: w.config["chats"] is True and item(w, "Forget my chats"), 3) and (tmp_path / "chats.db").exists()
    w.asking._chats.take(given())
    w.hub.set("chats", False)
    w.wait()
    assert w.asking._chats is None and w.asking.keepsChats()
    w.asking.forgetChats()
    assert w.wait(lambda: not w.asking.keepsChats(), 5) and w.complaints == []


def test_four_sessions_at_the_same_moment(tmp_path):
    """Each of them hands over in a process of its own."""
    import subprocess
    code = "import json, sys; from sotto.chats import Chats; c = Chats(sys.argv[1]); s = sys.argv[2]\nfor i in range(5): c.take({'session': s, 'agent': 'claude', 'rows': [[f'{s}-{i}-{k}', 'user' if k % 2 else 'assistant', f'word {i} {k} ' * 20, 0] for k in range(40)]}); c.refresh()"
    ps = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path / "chats.db"), f"s{n}"], stderr=subprocess.PIPE) for n in range(4)]
    said = [p.communicate(timeout=60)[1].decode() for p in ps]
    assert [p.returncode for p in ps] == [0] * 4, said
    c = Chats(tmp_path / "chats.db")
    assert [tuple(r) for r in c.db.execute("SELECT session, COUNT(*) FROM messages JOIN chats ON chats.id=chat GROUP BY 1 ORDER BY 1")] == [(f"s{n}", 200) for n in range(4)] and not c.shelf.unread(1)
    c.close()


def test_nothing_of_a_chat_gets_out_of_its_file(life, tmp_path, monkeypatch, capsys):
    """Not into a problem report, the log, the history, sync, or what an agent's tools return. Here with a word that stands nowhere else."""
    import itertools

    from sotto import agent, app, debug, report
    w, word = life, "Zirbelwurz"
    monkeypatch.setenv("SOTTO_DEBUG", "1")
    w.asking._chats.take(given([("z1", "user", f"the {word} brochure goes to the printer on Friday, and the {word} poster too"), ("z2", "assistant", f"The {word} files are ready."), ("z3", "user", f"a second time about the brochure, {word} in green")]))
    for question in ("where was that about the brochure", "What did I decide about the brochure?"):
        assert word in str(spoken(w, question)["places"])
    w.asking.choose(1)
    w.wait(lambda: w.asking.card["spot"] == "there", 3)
    answers = []
    me = SimpleNamespace(hub=w.hub, store=w.store, notes=w.notes, engine=w.engine, devices=w.devices, asking=w.asking, client=w.client, memory=w.asking.recall.memory, _askers={}, _asking={}, _serial=itertools.count(1))
    me._recall, me._session = (lambda q, reply: app.App._recall(me, q, reply)), app.App._session
    w.hub.answered.connect(lambda key, answer: answers.append(answer))
    asked = {"ask_memory": {"question": f"What was it with the {word}?"}, "search_dictations": {"query": word}, "recall_session": {"folder": "/work/shop"}, "read_recording": {"id": 1}, "list_recordings": {}, "add_words": {"words": ["Marta"]}}
    assert set(asked) == {t[0] for t in agent.TOOLS} - {"ask_by_voice"}, "a new tool belongs in here"
    for do, more in {**asked, "recall": {"question": "What about the brochure?"}, "recap": {"folder": "/work/shop"}, "handoff": {}, "sync": {}}.items():
        answers.clear()
        app.App._request(me, SimpleNamespace(disconnected=SimpleNamespace(connect=lambda do: None)), json.dumps({"do": do, **more}))
        assert w.wait(lambda: answers, 8), do
        assert not any("brochure goes" in a or f"{word} files" in a or f"{word} in green" in a for a in answers), do
    assert word not in report.put_together(w.hub, ["1920 x 1080"]) and not any(word in line for line in debug.lately()) and word not in "".join(capsys.readouterr())
    w.store.db.execute("PRAGMA wal_checkpoint")
    for f in tmp_path.rglob("*"):  # sync and everything else reads from these
        if f.is_file() and not f.name.startswith("chats.db"):
            assert word.encode() not in f.read_bytes() and word.lower().encode() not in f.read_bytes(), f


def test_agents_get_nothing_of_it():
    """The tools of agents, sync and the answers from memory don't know the file."""
    from pathlib import Path
    folder = Path(chats.__file__).parent
    knows = {f.relative_to(folder).as_posix() for f in folder.rglob("*.py") if re.search(r"import [^\n]*\bchats\b|\bchats\.(?:db|FILE|Chats)\b", f.read_text(encoding="utf-8"))}
    assert knows == {"__main__.py", "app.py", "asking.py", "chats.py"}


def test_plugins_are_told_only_when_it_is_on(monkeypatch):
    lines = []
    monkeypatch.setattr(presence, "_soon", lambda line=None: lines.append(line))
    monkeypatch.setattr(presence, "_said", "")
    monkeypatch.setattr(presence, "_chats", 0)
    presence.tell("idle", "/door")
    presence.chats(True)
    presence.chats(True)
    presence.chats(True, asked=True)
    presence.tell("recording", "/door", "▁▂")
    presence.chats(False)
    presence.chats(False, asked=True)
    assert [line.split(" ", 1)[1] for line in lines] == ["ready\n/door\n", "ready\n/door\n\nchats 1\n", "ready\n/door\n\nchats 2\n", "listening\n/door\n▁▂\nchats 2\n", "listening\n/door\n▁▂\n"]
