"""The wait after a dictation, as far as the models make it: even, and never longer than it's worth."""
import math
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
from test_client import Fake, client  # noqa: F401

from sotto import client as clients
from sotto import engine, localstt
from sotto.config import Config
from sotto.learn import Personal, Term
from sotto.system import WINDOWS

SAID = "um send it by friday no wait thursday"


# --- asking whether the clean-up server is there ----------------------------------------------------------------

@pytest.fixture
def slow_probe(client, monkeypatch):  # noqa: F811
    """A server that cleans up at once, but takes half a second to say that it's there."""
    client.config.data.update(stt_source="builtin")
    monkeypatch.setattr(localstt, "installed", lambda name: name == "cohere")
    monkeypatch.setattr(client.local, "load", lambda name: None)
    monkeypatch.setattr(Fake, "do_GET", lambda self: (time.sleep(0.5), self._send(200, b"{}")))
    return client


def test_a_text_that_is_ready_while_the_server_is_asked_is_cleaned_up(slow_probe):
    slow_probe.check()
    for wait in (0, 0.2):
        begun = time.monotonic()
        slow_probe.check(warm=True)  # the next key press
        assert time.monotonic() - begun < 0.2, "the words don't need the clean-up server, so nothing waits for its answer"
        time.sleep(wait)
        assert slow_probe.clean(SAID, "other", "formal", Personal()) == ("Send it by Thursday.", True)
        slow_probe._asking.join()


def test_only_the_very_first_text_waits_for_that_answer(slow_probe):
    slow_probe.check(warm=True)
    assert not slow_probe.checked and slow_probe.clean(SAID, "other", "formal", Personal())[1] and slow_probe.checked


def test_a_server_that_sleeps_keeps_somebody_waiting_once(slow_probe, monkeypatch):
    slow_probe.check()
    tried = []

    def nobody(*a, **k):
        tried.append(1)
        time.sleep(0.3)
        raise httpx.ConnectTimeout("")
    monkeypatch.setattr(slow_probe.http, "stream", nobody)
    assert not slow_probe.clean(SAID, "other", "formal", Personal())[1]
    begun = time.monotonic()
    assert not slow_probe.clean(SAID, "other", "formal", Personal())[1] and len(tried) == 1 and time.monotonic() - begun < 0.1
    monkeypatch.undo()
    slow_probe.check()
    assert slow_probe.clean(SAID, "other", "formal", Personal())[1], "it's back"


def test_an_old_answer_never_counts_more_than_a_newer_one(client, monkeypatch):  # noqa: F811
    waits = iter((0.3, 0))
    monkeypatch.setattr(client, "_probe", lambda which: time.sleep(wait) or "Can't reach it" if (wait := next(waits)) else "")
    client.config.data.update(stt_source="builtin")
    old = threading.Thread(target=client.check)
    old.start()
    time.sleep(0.1)
    client.check()  # the server has woken up
    old.join()
    assert client.llm_ready


def test_a_model_on_this_computer_takes_over_from_a_server_that_went_away(client, monkeypatch):  # noqa: F811
    client.check()
    monkeypatch.setattr(clients.locallm, "installed", lambda n: n == "text-edit-0.8b")
    monkeypatch.setattr(client.local_llm, "ready", lambda name, *_: True)
    client.local_llm.url, client.local_llm.key = client.config["llm_url"], "local"
    client.config.data["llm_url"] = "http://127.0.0.1:9/v1"  # nobody there
    assert client.clean(SAID, "other", "formal", Personal())[1] and Fake.seen[-1][1] == "Bearer local"


# --- one limit for everything that was said ---------------------------------------------------------------------

def soon(seconds):
    end = time.monotonic() + seconds
    return lambda: end


def test_a_text_waits_so_long_and_no_longer(client):  # noqa: F811
    client.check()
    Fake.waits = {"Bearer lk": 0.3}
    Fake.reply = "Send the 37 copies by Thursday."  # a number nobody said, so the model would be asked again
    said = "um send the twenty two copies by friday no wait thursday"
    begun = time.monotonic()
    assert not client.clean(said, "other", "formal", Personal(), "", None, None, soon(0.5))[1] and len(Fake.seen) == 1 and time.monotonic() - begun < 0.5
    client.clean(said, "other", "formal", Personal(), "", None, None, soon(2))
    assert len(Fake.seen) == 3, "with time to spare, it is"


def test_the_rest_of_a_text_gets_the_basic_rules_once_time_is_up(client):  # noqa: F811
    client.check()
    Fake.waits = {"Bearer lk": 1}
    until, begun = soon(0.3), time.monotonic()
    texts = [client.clean(f"um this is part number {n}", "other", "formal", Personal(), "", None, None, until) for n in (1, 2, 3)]
    assert [t for t, _ in texts] == ["This is part number 1", "This is part number 2", "This is part number 3"] and time.monotonic() - begun < 0.6 and (WINDOWS or len(Fake.seen) == 1)  # where the clock is coarse, there may be a moment left


def test_the_time_is_counted_from_the_key_or_from_the_last_words(monkeypatch, tmp_path):
    talking = SimpleNamespace(config=Config(tmp_path / "c.json"), hurry=lambda: None, cold=False, clean=lambda raw, *about: limits.append(about[-1]()) or (raw, True))
    s, limits = engine.Session(talking, None, Personal(), [], lambda *a: None), []
    s._clean("no wait, one", "")
    assert limits == [math.inf], "nobody waits while somebody talks"
    s.finish(b"", time.monotonic())
    s._clean("no wait, two", "")
    assert limits[1] > time.monotonic() + engine.TIDY_S - 0.1
    time.sleep(0.03)  # the clock on Windows is coarse
    s._q.get()  # now the last words have been heard
    s._clean("no wait, three", "")
    time.sleep(0.05)
    s._clean("no wait, four", "")
    assert limits[2] == limits[3] > limits[1], "one limit for all of it"
    talking.cold = True  # the model is used for the first time
    for said, most in (("a list. New line. Milk", engine.COLD_S), ("I was, I was there", engine.COLD_S), ("on Friday, no wait, on Thursday", engine.BACK_S), ("am Freitag, ach nein, am Donnerstag", engine.BACK_S)):
        s._clean(said, "")
        assert limits[-1] == pytest.approx(limits[3] - engine.TIDY_S + most) and s._limit(said).strict, said
    limit = s._limit("on Friday, no wait, on Thursday")
    talking.cold = False  # that ends while somebody waits
    assert limit() == limits[3]


# --- what is out of date hangs up -------------------------------------------------------------------------------

@pytest.fixture
def small(client, monkeypatch):  # noqa: F811
    """The small model on this computer, which takes half a second until its first word."""
    monkeypatch.setattr(clients.locallm, "installed", lambda n: n == "text-edit-0.8b")
    monkeypatch.setattr(client.local_llm, "ready", lambda name, *_: True)
    client.local_llm.url, client.local_llm.key = client.config["llm_url"], "local"
    client.config.data["llm_source"] = "builtin"
    Fake.waits = {"Bearer local": 0.5}
    return client


def begin(client, said, halt):  # noqa: F811
    got = []
    t = threading.Thread(target=lambda: got.append(client.clean_ahead(halt, said, "other", "formal", Personal())))
    t.start()
    return t, got


def test_a_clean_up_that_is_out_of_date_makes_way_before_its_first_word(small):
    halts = [threading.Event() for _ in range(3)]
    running, *waiting = [begin(small, f"um send number {n} by friday no wait thursday", h) for n, h in enumerate(halts) if not time.sleep(0.03)]
    begun = time.monotonic()
    for h in halts:
        h.set()
    for t, _ in (running, *waiting):
        t.join(1)
    assert [got for _, got in (running, *waiting)] == [[None]] * 3 and time.monotonic() - begun < 0.3
    assert len(Fake.seen) == 1, "those in line behind it never reached the model, which would have read them first"
    assert small.clean(SAID, "other", "formal", Personal())[1] and len(Fake.seen) == 2


def test_waiting_in_line_counts_too(small):
    running, _ = begin(small, SAID, threading.Event())
    time.sleep(0.05)
    begun = time.monotonic()
    assert not small.clean("um send it on friday no wait saturday", "other", "formal", Personal(), "", None, None, soon(0.2))[1] and time.monotonic() - begun < 0.4, "it would be at least 0.45, if waiting didn't count"
    running.join()
    assert len(Fake.seen) == 1


# --- what comes before the words is read while somebody talks ----------------------------------------------------------

NAMES = ["Priyanka", "Caddy", "Debian", "Qwen"]


@pytest.fixture
def here(small, monkeypatch):
    """The same model, and it can be prepared."""
    monkeypatch.setattr(small.local_llm, "ensure", lambda name: True)
    Fake.waits = {}
    small.config.data.update(stt_source="builtin", tool_names=False)
    monkeypatch.setattr(localstt, "installed", lambda name: name == "cohere")
    monkeypatch.setattr(small.local, "load", lambda name: None)
    return small


def heard_first() -> list[str]:
    """What the model was given before the words, each time it was asked."""
    return [s[2]["messages"][0]["content"] for s in Fake.seen]


def dictate(client, said, person, kind="prompts", style="casual"):  # noqa: F811
    s = engine.Session(client, {"class": "ghostty" if kind == "prompts" else ""}, person, [], lambda *a: None)
    s.category, s.style = kind, style
    n = len(Fake.seen)
    s._check()
    client._asking.join()
    end = time.monotonic() + 2
    while len(Fake.seen) == n and time.monotonic() < end and client._has_read[1] != clients.text.tuned_messages("", kind, style, person.relevant(""))[0]["content"]:
        time.sleep(0.01)
    time.sleep(0.05)
    return client.clean(said, kind, style, person)


def test_the_model_has_read_all_that_comes_before_the_words(here):
    """It goes on from there only if it's exactly the same: another tone, or names in another order, and somebody waited half a second longer."""
    uses = dict.fromkeys(NAMES, 1)
    for said in ("um ask priyanka about it no wait ask caddy", "um send it by friday no wait thursday", "um put debian on it no wait qwen"):
        dictate(here, said, Personal([Term(w, uses=uses[w]) for w in NAMES]))
        uses |= {w: uses[w] + 1 for w in NAMES if w.lower() in said}  # as after each dictation
    first = heard_first()
    assert len(set(first)) == 1 and "Caddy, Debian, Priyanka, Qwen" in first[0] and "casual" in first[0]
    assert len(Fake.seen) == 4 and Fake.seen[0][2]["max_tokens"] == 1, "prepared once, and after that it knows"


def test_another_kind_of_text_is_prepared_as_soon_as_the_key_is_down(here):
    me = Personal([Term(w, uses=3) for w in NAMES])
    for kind, style in (("prompts", "casual"), ("email", "formal"), ("email", "formal")):
        dictate(here, SAID, me, kind, style)
    ready, asked, ready2, asked2, again = heard_first()
    assert ready == asked != ready2 == asked2 == again


def test_what_a_new_model_has_read_is_not_known_from_the_old_one(here):
    me = Personal([Term(w, uses=3) for w in NAMES])
    dictate(here, SAID, me)
    here.local_llm.key = "started anew"
    here._warmed = time.monotonic()
    n = len(Fake.seen)
    here.warm_up(("prompts", "casual", me.relevant("")))
    assert len(Fake.seen) == n + 1


def test_names_that_were_only_guessed_come_after_the_usual_ones():
    from sotto.learn import Hint
    usual = clients.text.tuned_messages("x", "other", "formal", NAMES)[0]["content"]
    assert clients.text.tuned_messages("x", "other", "formal", NAMES, [Hint("quen", "Qwen", 0.6)])[0]["content"] == usual
    assert clients.text.tuned_messages("x", "other", "formal", NAMES, [Hint("pria", "Priya", 0.6)])[0]["content"].startswith(usual)


def test_a_rare_name_that_was_said_is_there_among_many():
    many = Personal([Term(f"Name{n}", uses=100 - n) for n in range(60)])
    assert "Name59" in many.relevant("ask name59 about it") and len(many.relevant("ask name59 about it")) == 40 and many.relevant("") == many.relevant("nothing special")


# --- one request is enough --------------------------------------------------------------------------------------

@pytest.mark.parametrize("said, typed, words", [
    ("Um, look at the Jason file.", "Look at the JSON file.", ()),
    ("The request takes three hundred milliseconds.", "The request takes 300 ms.", ()),
    ("Das Meeting dauert zwanzig Minuten.", "Das Meeting dauert 20 Minuten.", ()),
    ("Um, the pull request is up, and the other pull requests too.", "The PR is up, and the other PRs too.", ()),
    ("Um, wait five minutes and ask it again.", "Wait 5 minutes and ask it again.", ("GPT-5",)),
    ("Also ich würde quasi irgendwie sozusagen den Server neu starten.", "Ich würde den Server neu starten.", ()),
])
def test_a_faithful_answer_is_taken_at_once(client, said, typed, words):  # noqa: F811
    client.check()
    Fake.reply = typed
    assert client.clean(said, "other", "formal", Personal([Term(w, uses=3) for w in words])) == (typed, True) and len(Fake.seen) == 1


LONG = ("So I looked at the login page yesterday and the button is broken on small screens. Then I tried the same thing on my phone and the menu covers half of the form. "
        "The footer is wrong too, because it still shows the address of the old office in Hamburg.")


@pytest.mark.parametrize("said, typed", [
    ("What's the capital of France?", "Paris."), ("Fix the login bug and push it to main.", "Okay."), ("Can you delete the old branch and tell me when it's done?", "Done."),
    ("Translate good morning my friend into Spanish.", "Buenos días"), (LONG, LONG[:118]), (LONG, "The footer is wrong because it still shows the old office."),
    ("Can you book the restaurant for eight?", "Can you book the restaurant for eight? Can you book the restaurant for eight?"),
    ("明日の会議は三時に変更になりました。資料を準備して、全員にメールで送ってください。", ""), ("明日の会議は三時に変更になりました。資料を準備して、全員にメールで送ってください。", "明日の会議"),
    ("Встреча завтра переносится на три часа, подготовьте, пожалуйста, документы.", ""), ("Встреча завтра переносится на три часа, подготовьте, пожалуйста, документы.", "Встреча"),
    ("الاجتماع غدا في الساعة الثالثة، يرجى إعداد المستندات.", ""), ("الاجتماع غدا في الساعة الثالثة، يرجى إعداد المستندات.", "الاجتماع"),
])
def test_half_a_text_or_an_answer_is_never_typed(client, monkeypatch, said, typed):  # noqa: F811
    monkeypatch.setattr("sotto.text.needs_llm", lambda *about, **more: True)  # some of them are right already
    client.check()
    Fake.reply = typed
    text, polished = client.clean(said, "other", "formal", Personal())
    assert not polished and len(text) > 0.9 * len(said)


def test_a_faithful_answer_in_other_scripts_is_taken(client):  # noqa: F811
    client.check()
    for said, typed in (("明日の会議は三時に変更になりました資料を準備してください", "明日の会議は3時に変更になりました。資料を準備してください。"), ("Встреча завтра переносится на три часа подготовьте документы", "Встреча завтра переносится на 3 часа, подготовьте документы."),
                        ("الاجتماع غدا في الساعة الثالثة يرجى إعداد المستندات", "الاجتماع غدا في الساعة الثالثة، يرجى إعداد المستندات.")):
        Fake.seen, Fake.reply = [], typed
        assert client.clean(said, "other", "formal", Personal()) == (typed, True) and len(Fake.seen) == 1, said


def test_a_long_text_without_spaces_has_room_for_its_answer(client):  # noqa: F811
    client.check()
    said = "明日の会議は三時に変更になりました。資料を準備して、全員にメールで送ってください。場所は二階の会議室です。" * 4
    Fake.reply = said
    assert client.clean(said, "email", "formal", Personal())[1] and Fake.seen[-1][2]["max_tokens"] > len(said)


# --- how long it's worth waiting ---------------------------------------------------------------------------------

def test_nobody_waits_long_for_a_comma(client, monkeypatch):  # noqa: F811
    """One dictation of ten words took a second and a half, only because the graphics chip was busy with something else."""
    client.check()
    client.config.data["llm_url"], waits = client.config["llm_url"], {"Bearer lk": 1.5}
    Fake.waits = waits
    s = engine.Session(client, None, Personal(), [], lambda *a: None)
    s.released = time.monotonic()
    s._up.set()
    for said, soonest, latest in (("The page, um, loads too slowly on it.", 0.4, 0.9), ("Make it green, no wait, make it blue.", 1.4, 3)):
        s._heard, Fake.reply = time.monotonic(), "Make it blue."
        begun = s._heard
        monkeypatch.setattr("sotto.text.needs_llm", lambda *about, **more: True)
        out, polished, _ = s._clean(said, "")
        assert soonest < time.monotonic() - begun < latest and polished is (latest == 3), said


def test_the_last_look_is_left_to_whichever_model_will_be_done_in_time():
    from test_ahead import RATE, sound
    asked = []
    quick = SimpleNamespace(short_s=8, quick="nano", quick_is_ready=True, large_is_ready=True, pace=localstt.Pace(), thinks_ahead=False, config={"press_enter": False},
                            peek_quickly=lambda pcm, wanted: asked.append(("quick", len(pcm) // RATE // 2)), peek=lambda pcm, talk, wanted: asked.append(("large", len(pcm) // RATE // 2)))
    s = SimpleNamespace(client=quick, _finished=0, _ahead=None, _hearing=None, closing=False, ticket=1, _up=threading.Event(), released=0.0, abandoned=False)
    s._large = lambda *a: engine.Session._large(s, *a)
    for seconds, closing in ((2, False), (6, False), (2, True), (6, True)):
        s._newest, s.closing = (0, sound(seconds)), closing
        engine.Session._peek(s, 0)
    assert asked == [("large", 2), ("large", 6), ("large", 2), ("quick", 6)], "there's no time to hear a long one once more with the large one"


def test_what_comes_to_nothing_is_noted(small, monkeypatch):
    noted, here = [], small.local_llm
    monkeypatch.setattr(type(small), "cold", False)  # it has been used before
    monkeypatch.setattr(here, "answered", lambda: noted.append("answered"))
    monkeypatch.setattr(here, "unanswered", lambda error=False: noted.append("error" if error else "nothing"))
    assert small.clean(SAID, "other", "formal", Personal())[1] and noted == ["answered"]
    noted.clear()
    Fake.waits = {"Bearer local": 2}  # so that a slow computer has asked by then, too. What was never asked says nothing about the model
    assert not small.clean(SAID, "other", "formal", Personal(), "", None, None, soon(1))[1] and noted == ["nothing"]
    Fake.waits = {"Bearer local": 0.5}
    noted.clear()
    halt = threading.Event()
    running, _ = begin(small, SAID, halt)
    time.sleep(0.1)
    halt.set()
    running.join()
    assert noted == [], "the text has changed, and that's no fault of the model"
    monkeypatch.setattr(Fake, "do_POST", lambda self: (self.rfile.read(int(self.headers["content-length"])), self._send(500, b"{}")))
    assert not small.clean(SAID, "other", "formal", Personal())[1] and noted == ["error"]
