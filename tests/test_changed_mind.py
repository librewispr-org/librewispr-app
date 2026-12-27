"""Somebody changes their mind while dictating: "Let's order pizza. You know what? Let's order tacos." """
import sys
from pathlib import Path

import pytest

from sotto import text
from sotto.client import Client
from sotto.config import Config
from sotto.learn import Personal

sys.path.append(str(Path(__file__).resolve().parents[1] / "evals"))
from changes import rows  # noqa: E402

EVERY = rows(0) + rows(1)
PIZZA, TACOS = "Let's order pizza.", "Let's order tacos."


@pytest.mark.parametrize("said, wanted", [r for r in EVERY if r[1]], ids=lambda x: x[:60] if isinstance(x, str) else "")
def test_the_model_is_asked_and_believed(said, wanted):
    assert text.needs_llm(said, "formal", "other") and text.needs_llm(said, "casual", "prompts"), "it was typed as it was heard"
    typed = max(wanted, key=len)
    assert text.plausible(said, typed) and len(text.lost(said, typed)) < 3 and text.torn_out(said, typed) is None


def test_it_is_worth_waiting_for():
    for turn in ("You know what?", "On second thought,", "Forget that.", "I changed my mind.", "Let me change that.", "Nah,", "Hold on,"):
        assert text.needs_sense(f"{PIZZA} {turn} {TACOS}"), turn


def test_what_was_taken_back_is_seen_without_a_model():
    """While the model is still being loaded, only these are worth a longer wait: without it, the text would be wrong."""
    assert [said for said, wanted in EVERY if wanted and not text.takes_back(said)] == []
    for said in ("The mediation is on Monday, no, Tuesday.", "can we meet on tuesday no wait wednesday at three", "I'll be out on Tuesday, I mean Wednesday.", "Friday, sorry, Monday at two.", "Dinner at seven, actually make it eight.",
                 "Freitag um drei, ach nein, um vier.", "Wir treffen uns am Freitag, nein, am Donnerstag.", "On se voit vendredi, non, jeudi.", "El viernes, no, el jueves.", "Vrijdag, nee, donderdag."):
        assert text.takes_back(said), said
    for said in ("I actually like it.", "Please wait for me, I'm late.", "Patient settled overnight, no complaints of pain.", "It's out, no errors so far.", "No, I don't think so.", "Um, no, I can't come.", "I'm sorry, the meeting is at four.",
                 "There is no time, sorry.", "You know what I mean. It's hard to explain.", "A list. New line. Milk.", "I think we should start over with the design.", "No, Freitag passt mir nicht.", "Ich komme nicht, weil ich keine Zeit habe.",
                 "No puedo ir hoy.", "Je ne peux pas venir.", "Never mind the noise."):
        assert not text.takes_back(said), said


def test_what_only_sounds_like_it_needs_nobody():
    for said in ("Do you know what time it is? I have to leave soon.", "You know what they say. Better late than never.", "Did you call Anna? You know what she said to me?", "Forget that meeting. It's cancelled for today.",
                 "I'm sorry, the meeting is at four today."):
        assert not text.needs_llm(said, "formal", "other"), said


def test_a_pause_in_between_changes_nothing():
    for turn in ("You know what? ", "You know what, ", "On second thought, ", "Forget that, ", "I changed my mind, ", "Nah, ", "Or better, "):
        assert text.depends_on_previous(turn + TACOS), turn
    assert not text.depends_on_previous("You know what they say about that.") and not text.depends_on_previous("Forget that meeting.")
    before = "I had a look at the new version this morning and most of it works well."
    assert text.in_groups(f"{before} {PIZZA} You know what? {TACOS} And then we go home again.")[:1] == [before], "the pizza and the tacos stay together"


@pytest.mark.parametrize("said, typed, at", [
    ("Open the settings page. Actually, can you check the logs too?", "Can you check the logs too?", "Actually"),
    ("Is it Monday? No, it's Tuesday.", "Is it Tuesday?", "No"),
    (f"{PIZZA} {TACOS}", TACOS, "Let's order tacos"),
    (f"{PIZZA} You know what? Let's also order tacos.", "Let's also order tacos.", "You know"),
    ("Never mind the noise. It's only the neighbors.", "It's only the neighbors.", "It's"),
])
def test_nothing_goes_that_nobody_took_back(said, typed, at):
    assert said[text.torn_out(said, typed):].startswith(at)


def test_what_may_go():
    for said, typed in ((f"{PIZZA} You know what? {TACOS}", TACOS), ("Can we meet on Monday? No, on Tuesday.", "Can we meet on Tuesday?"), ("Shopping list. New paragraph. Two kilos of apples.", "Shopping list.\n\nTwo kilos of apples."),
                        ("Yeah. So. I think it works.", "I think it works."), ("It costs five dollars. It works.", "It costs $5. It works."), ("Go to the shop.", "Go to the shop.")):
        assert text.torn_out(said, typed) is None, said


@pytest.fixture
def client(tmp_path, monkeypatch):
    c = Client(Config(tmp_path / "c.json"))
    c.config.data.update(llm_source="builtin", llm_local="text-edit-2b", cleanup=True)
    monkeypatch.setattr(Client, "polisher", "builtin")
    monkeypatch.setattr(Client, "_built_in", lambda self: "text-edit-2b")
    monkeypatch.setattr(c.local_llm, "ready", lambda *a: True)
    return c


def test_the_two_halves_are_asked_for_one_by_one(client, monkeypatch):
    asked = []

    def stream(body, *a, **k):
        said = body["messages"][-1]["content"].removeprefix("<transcript>\n").removesuffix("\n</transcript>")
        asked.append(said)
        return 200, {"Open the settings page. Actually, can you check the logs too?": "Can you check the logs too?", "Open the settings page.": "Open the settings page"}.get(said, said)
    monkeypatch.setattr(client, "_stream", stream)
    out, by_model = client.clean("Open the settings page. Actually, can you check the logs too?", "prompts", "casual", Personal())
    assert out == "Open the settings page. Actually, can you check the logs too?" and by_model and len(asked) == 3


def test_with_no_time_left_everything_stays(client, monkeypatch):
    monkeypatch.setattr(client, "_stream", lambda *a, **k: (200, "Can you check the logs too?"))
    out, by_model = client.clean("Open the settings page. Actually, can you check the logs too?", "prompts", "casual", Personal(), until=lambda: 0.0)
    assert "settings" in out and "logs" in out and not by_model
