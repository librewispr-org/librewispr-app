import importlib.util
import sys
import threading
from pathlib import Path

import pytest

from sotto import text
from sotto.client import Client
from sotto.config import DEFAULTS, Config
from sotto.learn import Personal

EVALS = Path(__file__).resolve().parents[1] / "evals"
sys.path.append(str(EVALS))  # sentences.py takes something from people.py
spec = importlib.util.spec_from_file_location("sentences", EVALS / "sentences.py")
sentences = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sentences)
# "I want to test order totals dot py" says something else, so this one is left to the model.
TOO_HARD = ("Add a case to test order totals dot py.",)


def test_quick_clean_drops_fillers_and_stutters():
    assert text.quick_clean("Um so I uh I think the the plan, um, works") == "So I think the plan, works"
    assert text.quick_clean("I know that that is very very good") == "I know that that is very very good"


def test_fillers_inside_words_survive():
    assert text.quick_clean("Summer umbrellas hum") == "Summer umbrellas hum"


def test_snippets_ignore_punctuation_and_case():
    s = [{"trigger": "my calendar link", "text": "https://cal.example/me"}]
    assert text.expand_snippets("My calendar link.", s) == "https://cal.example/me"
    assert text.expand_snippets("Book via my calendar link, thanks", s) == "Book via https://cal.example/me, thanks"
    assert text.expand_snippets("my calendar linked", s) == "my calendar linked"


def test_plausible_accepts_cleanup():
    assert text.plausible("um meet at three p.m. on tuesday no wait wednesday", "Meet at 3 PM on Wednesday.")
    assert text.plausible("the cloud flare tunnel", "The Cloudflare tunnel", ["Cloudflare"])
    assert text.plausible("um uh", "")


def test_plausible_rejects_answers_and_summaries():
    assert not text.plausible("what's the capital of france", "The capital of France is Paris, a city known for the Eiffel Tower and its museums.")
    assert not text.plausible("write me a poem about the sea", "Waves crash upon golden shores, whispering secrets of ancient tides")
    assert not text.plausible("so today I went to the shop and bought milk and eggs and then I came home and cooked dinner for everyone", "Shopping and cooking.")


def test_categories():
    assert text.categorize("com.mitchellh.ghostty", "pi") == "prompts"
    assert text.categorize("firefox", "Inbox - Gmail") == "email"
    assert text.categorize("discord", "x") == "chat"
    assert text.categorize("libreoffice-writer", "essay") == "other"


def test_blocks_that_belong_together():
    for t in ("Scratch that, six thousand", "Um, no wait, Thursday", "And third, snacks", "Actually make it two"):
        assert text.depends_on_previous(t), t
    for t in ("So I ordered a new one", "Then I talked to Mike", "Nobody came"):
        assert not text.depends_on_previous(t), t


def test_join_keeps_lists_on_their_own_lines():
    assert text.join(["One.", "", "Two."]) == "One. Two."
    assert text.join(["Buy:\n1. Milk\n2. Eggs", "Then go home."]) == "Buy:\n1. Milk\n2. Eggs\n\nThen go home."


def test_segments_end_at_shorter_pauses_as_they_grow():
    from sotto.audio import Recorder
    needed = [Recorder.pause_needed(s) for s in (5, 13, 18, 40)]
    assert needed == sorted(needed, reverse=True) and needed[0] == float("inf")
    needed = [Recorder.pause_needed(s, soon=True) for s in (7, 9, 13, 18, 30, 50)]
    assert needed == sorted(needed, reverse=True) and needed[0] == float("inf") and needed[-1] == 0


def test_press_enter_only_counts_at_the_end():
    assert text.split_enter("See you there, press enter.") == ("See you there", True)
    assert text.split_enter("Sounds good. Press Enter") == ("Sounds good.", True)
    assert text.split_enter("press enter") == ("", True)
    assert text.split_enter("Press enter to continue the setup") == ("Press enter to continue the setup", False)


def test_edits_keep_what_surrounds_the_selection():
    assert text.tidy_edit("```python\nx = 1\n```", "    y = 2\n") == "    x = 1\n"
    assert text.tidy_edit('"Short version"', "A long version") == "Short version"
    assert text.tidy_edit("Hello there", "") == "Hello there"
    assert text.tidy_edit("```js\nx\n```", "```js\ny\n```") == "```js\nx\n```"


def test_long_texts_are_split_for_terminals_without_losing_anything():
    long = "One sentence with a few words in it. " * 60 + "\n1. First\n2. Second\n3. Third\n4. Fourth"
    parts = text.in_parts(long)
    assert "".join(parts) == long and len(parts) > 3
    assert all(len(p) <= 700 and p.count("\n") <= 2 for p in parts)
    assert text.in_parts("Short.") == ["Short."] and text.in_parts("") == []


def test_other_languages_keep_their_words():
    for said in ("Eu tenho um carro", "Wir treffen uns um acht, er kommt auch", "Nous nous voyons demain", "Je vous vous dis", "J'ai um rendez-vous \u00e0 midi"):
        assert text.quick_clean(said) == said
    assert text.quick_clean("um so I uh think the the plan works") == "So I think the plan works"


def test_long_transcripts_are_cleaned_in_parts():
    long = " ".join(f"This is sentence number {i} of a long talk." for i in range(120))
    parts = text.blocks(long)
    assert " ".join(parts) == long and len(parts) > 3 and all(len(p.split()) <= 260 for p in parts)
    assert " ".join(text.blocks("word " * 900)).split() == ["word"] * 900


def test_languages_without_spaces_are_measured_and_divided_too():
    said = "明日の会議は三時に変更になりました。資料を準備して、全員にメールで送ってください。場所は二階の会議室です。"
    assert 20 < text.length(said) < 40 and text.length("We meet at three, don't we?") == 6
    assert text.needs_llm(said, "formal") and not text.needs_llm("はい。", "formal")
    parts = text.in_parts(said * 30)
    assert "".join(parts) == said * 30 and len(parts) == 3 and all(len(p) <= 700 and p[-1] in "。、" for p in parts)
    parts = text.blocks(said * 30)
    assert "".join(parts) == said * 30 and len(parts) > 2 and all(text.length(p) <= 260 and p[-1] == "。" for p in parts)
    assert "".join(text.blocks("会" * 1500)) == "会" * 1500


def test_openers_go_and_words_that_mean_something_stay():
    from sotto.text import drop_opener
    for said, typed in (("Okay, so can you send it?", "Can you send it?"), ("So I was thinking we wait.", "I was thinking we wait."), ("okay so we need chairs", "we need chairs"),
                        ("Alright, so the invoice is late.", "The invoice is late."), ("Okay, can you look at this?", "Can you look at this?"), ("Well, so what if we stop?", "What if we stop?"),
                        ("Okay, open the file.", "Open the file."), ("Right, so the boiler is fixed.", "The boiler is fixed."), ("Right, okay, so we need chairs.", "We need chairs."),
                        ("Okay, so remember to call the vet.", "Remember to call the vet."), ("Right, so quarterly numbers for Q3.", "Quarterly numbers for Q3."), ("Right, so quarterly numbers for Q3. Revenue came in at two point three million euros and that is \u20ac200,000 more.", "Quarterly numbers for Q3. Revenue came in at two point three million euros and that is \u20ac200,000 more."), ("So good news about the interview.", "Good news about the interview.")):
        assert drop_opener(said) == typed
    for kept in ("Okay, I'll do it.", "So that's why it failed.", "So much for that.", "Okay, let's go.", "Well done!", "Oh no, not again.", "Okay.", "So far so good.", "Some people left.", "Sofia can do it.",
                 "Yeah, that works.", "So good to see you.", "Okay, so far so good.", "Okay, so?", "Right, so many people came.", "So quick, isn't it?", "So long, and thanks.", "Okay, so machen wir das.", "Okay, so geht das nicht.", "Ok, so ist es gut.", "Okay, so in etwa.", "Okay so was habe ich noch nie gesehen", "Also the door squeaks.", "Right.", "Right, that one."):
        assert drop_opener(kept) == kept


def test_a_word_that_disappears_is_noticed():
    from sotto.text import lost
    assert lost("Hi, I'm returning the modem, the router and the power cords.", "Hi, I'm returning the router and the power cords.") == ["modem"]
    assert lost("um so can you like send me the the draft you know by friday", "Can you send me the draft by Friday?") == []
    assert lost("let's meet tuesday no wait wednesday at the bakery", "Let's meet Wednesday at the bakery.") == [], "taken back"
    assert lost("get milk and eggs oh wait we have eggs take that off and call the plumber about the boiler in the basement tomorrow morning first",
                "Get milk and call the plumber tomorrow morning first.") == ["boiler", "basement"], "far from the correction, so really lost"
    assert lost("we deployed the web socket server", "We deployed the WebSocket server.") == [] and lost("she sings and sang", "She sings and sang.") == []
    assert lost("it costs forty two dollars", "It costs $42.") == []


def test_numbers_that_nobody_said_are_noticed():
    from sotto.text import invented
    assert invented("it's twelve oh five a month on birch street", "It's 12,050 a month on Birch Street.") == ["12,050"]
    assert invented("it's 1,200 a month", "It's 12,000 a month.") == ["12,000"]
    assert invented("the router is at 192.168.0.1", "The router is at 1.168.0.1.") == ["1.168.0.1"]
    assert invented("June seventeenth", "June 27th") == ["27"]
    for said, typed in (("the seventeenth party we went to", "The 17th party we went to"), ("it returns four twenty nine when it's too much", "It returns 429 when it's too much."), ("let's meet at three pm", "Let's meet at 3:00 PM."), ("the call is at three thirty", "The call is at 3:30."),
                        ("half past three is fine", "3:30 is fine."), ("let's meet at ten past four", "Let's meet at 4:10."), ("point five of a mile", "0.5 of a mile"), ("it's ten to six", "It's 5:50."), ("room two o four's projector", "Room 204's projector"), ("the budget was $58, so we're over", "The budget was $58,000, so we're over."), ("get a dozen eggs", "Get 12 eggs."), ("call five five five oh one four two", "Call 555-0142."), ("we have forty two of them", "We have 42 of them."),
                        ("first the bug second the docs third ship it", "1. The bug\n2. The docs\n3. Ship it"), ("in twenty twenty six", "In 2026."), ("the build is two point one", "The build is 2.1."), ("wir treffen uns um halb vier", "Wir treffen uns um 15:30.")):
        assert invented(said, typed) == [], (said, typed)


def test_what_people_say_while_they_think_goes():
    from sotto.text import drop_fillers
    for said, typed in (("Okay, so remember to call Dave.", "Remember to call Dave."), ("Right so physio notes, session four.", "Physio notes, session four."), ("So okay, I want a workflow.", "I want a workflow."),
                        ("Hey Tom, so I took the bike there.", "Hey Tom, I took the bike there."), ("Hi everyone, okay so the office is closed.", "Hi everyone, the office is closed."), ("So hi Fatima, I checked it.", "Hi Fatima, I checked it."),
                        ("Add a menu. Oh and use flexbox, not grid.", "Add a menu. Use flexbox, not grid."), ("Add a menu.\nOkay, so first item, revenue.", "Add a menu.\nFirst item, revenue."),
                        ("I've been waiting for like three months now.", "I've been waiting for three months now."), 
                         ("It's ridiculous but it's done, so yeah.", "It's ridiculous but it's done."), ("It wasn't that bad, so yeah, bring your helmet.", "It wasn't that bad, so bring your helmet."),
                        ("He did a massage and I mean I was in pain.", "He did a massage and I was in pain."), ("Cancel the paper, and oh right, book the van.", "Cancel the paper, and book the van.")):
        assert drop_fillers(said) == typed
        assert drop_fillers(typed) == typed
    for kept in ("It's down. So we can't deploy.", "It looks like 5 people came.", "Something like 90 degrees.", "Not 6, like the flyer says.", "Bring something warm, like a jacket.", "I like 3 of them.", "Do it like before.", "It tastes like maybe there's salt in it.",
                 "So much for that.", "So far, so good.", "Is that right? So be it.", "Tuesday, I mean Wednesday.", "I know what I mean.", "Okay, that works.", "Right, that one.", "Oh, that's nice.", "She said so, yeah.", "Would you like two or three?", "I'd like 2 tickets."):
        assert drop_fillers(kept) == kept
    assert drop_fillers("Okay, so the next one", start=False) == "Okay, so the next one", "in the middle of a long dictation it may answer what was before"


def test_file_names_said_out_loud():
    from sotto.text import spelled
    assert spelled("put it in guest underscore list dot csv") == "put it in guest_list.csv"
    assert spelled("rename main underscore old underscore file dot py to new.py") == "rename main_old_file.py to new.py"
    assert spelled("I want to underscore the point. The red dot goes here.") == "I want to underscore the point. The red dot goes here."


def crossed(raw, clean):
    """The heard sentence with what was dropped in [brackets]."""
    spots = text.dropped(raw, clean)
    if spots is None:
        return None
    for start, end in reversed(spots):
        raw = f"{raw[:start]}[{raw[start:end]}]{raw[end:]}"
    return raw


@pytest.mark.parametrize("clean, heard", [
    ("Can you send me the report by Thursday, end of day?", "[um] can you [uh] send me the report by [Friday? No wait,] Thursday, end of day."),
    ("Can you send me the draft by Thursday?", "[um] can you [uh] send me the draft by [friday no wait] thursday"),
    ("So the meeting is at 2:30 in the small room.", "so the meeting is at two thirty in [the] the small room"),  # written differently isn't dropped
    ("So the meeting is at 3:00 in the small room.", "So the meeting is at [two thirty, no, scratch that,] three o'clock, in the small room."),
    ("Open /etc/hosts and add a line for the new server", "Open slash etc slash hosts, and, [um,] add a line for the new server."),
    ("Tell Mike that it's 15% off, so $42.", "tell [mark sorry i mean] mike that it's fifteen percent off so forty two dollars"),
    ("Okay, three things:\n1. Fix the login bug\n2. Update the docs\n3. Ship 2.1", "okay three things first fix the login bug second [um] update the docs and third ship two point one"),
    ("I'm running late, sorry.", "I am running late, sorry."),
    ("Hello Sam,\n\nthe plywood is here.", "hello sam comma new paragraph the plywood is here"),
    ("Sounds good.", "sounds good"),
    ("Ask Claude Code about it", "ask cloud code about it"),
])
def test_only_what_was_dropped_is_crossed_out(clean, heard):
    raw = heard.replace("[", "").replace("]", "")
    assert crossed(raw, clean) == heard


def test_nothing_is_crossed_out_when_little_is_left():
    assert crossed("can we um no wait forget all that just say yes", "Yes") is None
    assert crossed("", "") is None


def test_a_second_answer_may_only_add_what_was_missing():
    from sotto.text import completes, corrects, lost
    first = "I'm returning the router and the cords."
    assert completes(first, "I'm returning the modem, the router and the cords.", ["modem"])
    for wrong in ("I'm returning the modem and the router.", "Okay, I'm returning the modem, the router and the cords.", first, "", "You said modem. Would you prefer it with the modem?",
                  "I am going to return the modem, the router and the cords."):
        assert not completes(first, wrong, ["modem"]), wrong
    assert corrects("It's 12,050 a month.", "It's 1,205 a month.") and not corrects("It's 12,050 a month.", "It's twelve oh five a month.") and not corrects("It's 12,050.", "Sorry, it's 1,205.")
    assert lost("add a verified underscore at column on march eighth", "Add a verified_at column on March 8th.") == [], "signs and figures aren't missing"


@pytest.mark.parametrize("said", [
    "You should call nine one one right now.", "The code is two two seven.", "They drew one one with Arsenal.", "The board voted five one one.", "I need five five gallon buckets.", "Q four twenty twenty four was good.", "We drove to Walla Walla.",
])
def test_numbers_and_names_said_twice_are_not_stutters(said):
    assert text.quick_clean(said) == said


@pytest.mark.parametrize("said", [
    "Don't do that again, and I mean it.", "But I mean no harm to you.", "I'm serious because I mean business.", "He's rude but I mean well.", "Well, so far so good.", "Okay so far it's working.", "Yeah, so am I.", "He was tired. Yeah so was I.",
    "Well, so be it.", "Okay so much for that plan.", "So okay is not good enough for me.", "I think so yeah.", "I hope so yeah.", "He said so yeah.", "He is like one of the family.", "Pick a number, like 5, and write it down.", "He asked what it is like under water.",
    "So do I.", "So did I", "So can you.", "So does my brother.", "It's like two different worlds.", "I want to like three posts a day.", "She was like a mother to us.", "It is like that.", "He's just like you.",
    "So did Tom.", "So do most people.", "So did everyone else.", "So could anyone with a computer.", "So what? I don't care.", "Hey, so far so good on my end.", "What will the world be like thirty years from now?", "The three years went by like three days.",
    "A dollar a day is like thirty dollars a month.", "And I mean you no harm.", "Okay so and so called again.", "And I mean it as a compliment.",
])
def test_talk_that_means_something_stays(said):
    assert text.drop_fillers(said) == said


@pytest.mark.parametrize("said", [
    "Use underscore instead of a hyphen.", "Replace the underscore with a dash.", "Add an underscore at the end of the name.", "Save it as a dot csv file.", "We are moving to dot net eight.",
    "Rename all dot js files to dot ts.", "Put a dot in the middle.", "The dot com bubble burst.",
    "I like underscore names better", "The word underscore has ten letters.", "Edit dot js files only.",
])
def test_talking_about_signs_is_not_a_file_name(said):
    assert text.spelled(said) == said


def test_file_names_with_a_dot_in_front():
    for said, typed in (("Never commit dot env to git.", "Never commit .env to git."), ("Check your dot env file.", "Check your .env file."), ("add a verified underscore at column", "add a verified_at column"), ("call the function read underscore selection", "call the function read_selection")):
        assert text.spelled(said) == typed


@pytest.fixture(scope="module")
def alone(tmp_path_factory):
    """Without a model."""
    client = Client(Config(tmp_path_factory.mktemp("alone") / "c.json"))
    client.config.data["cleanup"] = False
    return client


@pytest.mark.parametrize("kind, heard, typed", [r for r in sentences.rows() if r[1] not in TOO_HARD])
def test_the_sentences_come_out_right_without_a_model(alone, kind, heard, typed):
    assert alone.clean(heard, kind, DEFAULTS["styles"][kind], Personal()) == (typed, False)
    assert alone.clean(typed, kind, DEFAULTS["styles"][kind], Personal())[0] == typed, "nothing changes the second time"


def test_an_address_is_written_whole_or_left_whole():
    for said, typed in (("Write me at a dot b dot smith at mail dot example dot co dot uk please.", "Write me at a.b.smith@mail.example.co.uk please."), ("Email support at example dot com if it breaks.", "Email support@example.com if it breaks."),
                        ("cc jane dot doe at example dot com and tom underscore b at example dot com.", "cc jane.doe@example.com and tom_b@example.com."), ("My email is sam at example dot com.", "My email is sam@example.com."),
                        ("It's on www.example.com slash docs.", "It's on www.example.com/docs."), ("Copy tilde slash notes dot txt to slash etc slash hosts dot txt.", "Copy ~/notes.txt to /etc/hosts.txt."),
                        ("Put it in dot env dot local.", "Put it in .env.local."), ("Why does user card dot tsx crash?", "Why does UserCard.tsx crash?"), ("What does auth middleware dot ts do?", "What does authMiddleware.ts do?"), ("Call it from api client dot ts.", "Call it from apiClient.ts."), ("Look at the file index.ts.", "Look at the file index.ts."), ("The test file main dot py is slow.", "The test file main.py is slow."), ("Open the file user profile dot tsx.", "Open the file UserProfile.tsx."), ("Fix the types in tag engine dot py.", "Fix the types in tag engine.py.")):
        assert text.spelled(said) == typed and text.spelled(typed) == typed
    for said in ("Send it to jane dot doe at the office dot com.", "Go to example dot com slash about us.", "Go to example dot com slash blog slash twenty twenty six.", "Import it from src slash ui kit slash button dot tsx."):
        assert text.spelled(said) == said, "half of it would be worse than none"


@pytest.mark.parametrize("said", [
    "I met Sam at booking.com and he was nice.", "Contact support at example.com if it breaks.", "Send the invite to everyone at example.com.", "The email is from Sam at example.com.", "It went from version 2.1 at example.com to 3.0.",
    "The login is slow at example.com.", "My email is broken at example.com.", "The email was sent at example.com.", "Look at main.py at example.com.", "I read about the co dash founder at example.com.", "The red dot me and Tom saw was a laser.",
    "I want to test order totals.py.", "Look for the missing user list.tsx.", "The failing login test.py needs work.", "Add error handling to form.tsx.", "Either and slash or.", "Save it as march report.pdf.", "Our payment Node.js server is down.", "Look at the latest header.tsx.", "He said dot dot dot and left.",
])
def test_what_only_looks_like_an_address_or_a_name_stays(said):
    assert text.spelled(said) == said


def test_you_know_and_like_between_commas():
    for said, typed in (("The garden, you know, is wild.", "The garden is wild."), ("The man, you know, the one with the hat, called.", "The man, the one with the hat, called."), ("We went, you know, to the beach.", "We went to the beach."),
                        ("Well, you know, it's fine.", "Well, it's fine."), ("We could, like, go home.", "We could go home."), ("He's, like, five foot two.", "He's five foot two."), ("They told me, like, five times.", "They told me five times."),
                        ("And, like, nobody came.", "And nobody came.")):
        assert text.drop_fillers(said) == typed and text.drop_fillers(typed) == typed
    for kept in ("The people you like, you know, and the rest you meet.", "It was, you know, it was great.", "If you have kids, you know, what I mean.", "Everything you want, like, a boat and a car.", "Fruits, like, apples and pears.",
                 "Pick a number, like, five, and write it down.", "And, like, I said, it's fine.", "They, like, everyone else, want more.", "I told them, like, you said.", "She was, like, stop it."):
        assert text.drop_fillers(kept) == kept


def test_signs_that_are_said():
    assert text.quick_clean("jane.doe@example.com is the one") == "jane.doe@example.com is the one"
    for said, typed in (("dear ms Novak comma new paragraph the parts have arrived full stop we will send them full stop new paragraph best regards comma new line Ruth", "Dear ms Novak,\n\nThe parts have arrived. We will send them.\n\nBest regards,\nRuth"),
                        ("is it raining question mark new line I hope not", "Is it raining?\nI hope not"), ("are you coming question mark let me know", "Are you coming? Let me know"), ("Send it to Sam comma please.", "Send it to Sam, please."),
                        ("Hello, comma, this is, new line, a test.", "Hello, this is\nA test.")):
        assert text.quick_clean(said) == typed and text.quick_clean(typed) == typed
    for kept in ("Add a new line after each comma and a period at the end.", "Next line please.", "New line.", "During this period we rest.", "He has colon cancer.", "Use new line characters.", "What's the question mark for?", "She said comma and left.",
                 "We launched it in e.g. Spain and it works.", "There's a big question mark over it.", "Every new line starts with a dash."):
        assert text.quick_clean(kept) == kept


def test_a_greeting_and_a_sign_off_get_their_own_lines():
    for said, typed in (("Hi Tom, Sarah and I went to the shop.", "Hi Tom,\n\nSarah and I went to the shop."), ("Dear Sir or Madam, I am writing about the flat. Yours sincerely, Ruth Keller", "Dear Sir or Madam,\n\nI am writing about the flat.\n\nYours sincerely,\nRuth Keller"),
                        ("Good evening, I would like to book a table.", "Good evening,\n\nI would like to book a table."), ("Dear parents, the school tour is on Friday.", "Dear parents,\n\nThe school tour is on Friday."), ("It went well. Best regards.", "It went well.\n\nBest regards"), ("Hi Tom,\nThe paint is here.", "Hi Tom,\nThe paint is here.")):
        assert text.letter(said) == typed and text.letter(typed) == typed
    for kept in ("Hi Tom, sounds good.", "Hey, that's great, thanks for sending it.", "Give her my best regards.", "We stayed at a hotel by the sea. Best Western", "Dear Santa Claus is a film.", "Thanks, Monday works for me.", "Dear me, what a day that was.", "Dear customers are hard to find."):
        assert text.letter(kept) == kept


TALK = " ".join(["The kitchen is nearly done and the tiles arrive this week."] * 7)  # 77 words


def test_a_long_pause_begins_a_paragraph_in_emails_and_documents():
    assert text.join([TALK, "The garden comes next."], [0, 2.4], "other") == TALK + "\n\nThe garden comes next."
    assert text.join([TALK, "", "The garden comes next."], [0, 2.4, 0.3], "email") == TALK + "\n\nThe garden comes next.", "a noise in between"
    assert text.join([TALK, "The garden comes next.", TALK], [0, 2.4, 2.4], "other").count("\n\n") == 1, "not after a few words"
    assert text.join([TALK, TALK, "The garden comes next."], [0, 0.5, 1.2], "other") == f"{TALK} {TALK}\n\nThe garden comes next.", "the longer it gets, the shorter the pause"
    for parts, pauses, kind in (([TALK, "The garden comes next."], [0, 1.2], "other"), ([TALK, "The garden comes next."], [0, 2.4], "chat"), ([TALK, "The garden comes next."], [0, 2.4], "prompts"), ([TALK, "The garden comes next."], (), "other"),
                                ([TALK, "And the garden comes next."], [0, 2.4], "other"), ([TALK.rstrip("."), "The garden comes next."], [0, 2.4], "other"), ([TALK, "the garden comes next."], [0, 2.4], "other")):
        assert "\n" not in text.join(parts, pauses, kind), (pauses, kind)


def test_the_recorder_knows_how_long_it_was_quiet():
    import numpy as np

    from sotto import audio
    rng, pauses = np.random.default_rng(1), []

    class Tape:
        pcm = b"".join(rng.normal(0, loud, int(audio.RATE * s)).astype("<i2").tobytes() for loud, s in ((8, 0.4), (2000, 13), (8, 1), (900, 0.04), (8, 2.2), (2000, 14), (8, 0.7), (2000, 1)))
        at = 0

        def read(self):
            self.at += audio.CHUNK
            return self.pcm[self.at - audio.CHUNK:self.at]

        def stop(self):
            pass
        close = stop
    r = audio.Recorder(Tape(), lambda pcm: pauses.append(r.pause), lambda b: None, lambda why: None)
    r._run()
    assert len(pauses) == 2 and abs(pauses[1] - 2.2) < 0.1 and abs(r.pause - 0.7) < 0.1, "a click in between isn't the next word"


@pytest.mark.parametrize("window, breaks", [("libreoffice-writer", 1), ("thunderbird", 1), ("discord", 0), ("com.mitchellh.ghostty", 0)])
def test_a_dictation_arrives_in_paragraphs(tmp_path, window, breaks):
    from sotto import engine
    client = Client(Config(tmp_path / "c.json"))
    client.config.data.update(cleanup=False, project_names=False)
    heard = [TALK, "It smells of paint.", "The garden comes next, once it stops raining."]
    client.check, client.transcribe, client.hurry = lambda warm=False: {}, lambda pcm, talk="", over=None: heard[pcm[0]], lambda: None
    got, ready = [], threading.Event()
    s = engine.Session(client, {"class": window, "title": ""}, Personal(), [], lambda session, result: (got.append(result), ready.set()))
    s.start()
    s.feed(b"\0\0", pause=0.2)
    s.feed(b"\1\0", pause=0.4)
    s.finish(b"\2\0", 0.0, pause=3.0)
    assert ready.wait(5) and got[0]["text"].count("\n\n") == breaks and got[0]["plain"] == got[0]["text"]
    assert " ".join(got[0]["text"].split()) == " ".join(heard), "and not a word is lost"


def test_a_part_of_a_number_is_not_the_number():
    said = "the plan is nineteen ninety nine a month"
    assert text.invented(said, "The plan is $199 a month.") == ["199"] and text.as_said(said, "The plan is $199 a month.", ["199"]) == "The plan is nineteen ninety nine a month."
    assert text.invented("they're eleven ninety five each", "They're 11:95 each.") == ["11:95"], "no time either"
    assert text.as_said("we have $15,000 left", "We have $1,500 left.", ["1,500"]) == "We have $15,000 left."
    for heard, typed in (("call five five five oh one four two", "Call 555-0142"), ("we have 15,000 rows", "We have 15k rows"), ("it's 1,999 a month", "It's $1,999 a month."), ("the code is 4567890", "The code is 456 7890")):
        assert text.invented(heard, typed) == [], typed


def test_ums_take_their_dots_with_them():
    assert text.quick_clean("Um... can we join you?") == "Can we join you?" and text.quick_clean("Uh..., where is it?") == "Where is it?" and text.quick_clean("Hmm?") == ""


def test_websites_that_are_chats():
    for title, kind in (("(2) Messaging | LinkedIn", "work"), ("Priya Raghunathan - Google Chat", "work"), ("Instagram • Messages", "chat"), ("LinkedIn invitations - Inbox - Gmail", "email"), ("Holiday pictures", "other")):
        assert text.categorize("firefox", title + " — Mozilla Firefox") == kind


@pytest.mark.parametrize("said", ["Let's go ahead and do that.", "Fix the login bug on the settings page.", "That looks really good to me.", "Yes."])
def test_what_is_right_already_needs_no_model(said):
    assert not text.needs_llm(said, "casual")


@pytest.mark.parametrize("said", ["The page, um, loads too slowly on it.", "Make it green, no wait, blue.", "I I think so.", "Send it to anna at example dot com.", "Make it blue. then make it green.",
                                  "Scratch that and start again."])
def test_what_needs_work_gets_it(said):
    assert text.needs_llm(said, "casual")


def test_a_text_is_divided_only_after_a_finished_sentence():
    one, two, three = "I want the page to load right away on every phone we have.", "Then we look at the menu again.", "It feels crowded to me."
    assert text.in_groups(f"{one} {two} {three}") == [one, f"{two} {three}"]
    for whole in ("We create like a full. Movie night kind of page.",  # too short to be worth it
                  "Move it to the left side of the page and make it bigger please. No wait, to the right side.",  # the second belongs to the first
                  "First fix the login bug because it blocks everybody else today. Second update the read me.",  # a list
                  "Hi Anna, thank you for the pictures that you sent me last week. They are wonderful, and everybody here likes them. See you soon.",  # a letter
                  "I think that before we go on with all of this we should really go and ask Dr. Miller about the results of the test"):
        assert text.in_groups(whole) == [whole]


def test_the_groups_of_a_growing_text_stay_the_same():
    """What was cleaned up while somebody talked must not be out of date with the next sentence. After ten seconds, all of it was done once more at the end."""
    said = ("The login page is much too slow on my phone, and nobody knows why. I looked at it with Anna yesterday. She thinks that it loads all of the pictures twice before it shows any. "
            "That would explain the long wait. Can you find out whether that's true and tell me what it would take to change it? I'd like to have it done by Friday. Then we can show it to everybody.").split()
    seen = []
    for n in range(8, len(said) + 1):
        groups = text.in_groups(" ".join(said[:n]))
        assert " ".join(groups) == " ".join(said[:n])
        done = groups[:-1]
        assert done[:len(seen)] == seen or len(done) == len(seen) - 1, "one more at most is open again, for as long as hardly anything follows"
        seen = done if len(done) > len(seen) else seen
    assert len(seen) == 3 and all(len(g.split()) >= 12 for g in seen)


@pytest.mark.parametrize("said, typed, wanted", [
    ("Update my Linux with LibreOrchester constantly.", "Update my Linux with LibreOffice constantly.", "Update my Linux with LibreOrchester constantly."),
    ("The kids are at the harbour today.", "The children are at the harbour today.", "The kids are at the harbour today."),
    ("Milvis is what we use.", "Milvus is what we use.", "Milvus is what we use."),  # sounds alike: a mishearing put right
    ("It's a propriety format in that direct.", "It's a proprietary format in that directory.", "It's a proprietary format in that directory."),
    ("Move it Friday, no wait, Monday.", "Move it Monday.", "Move it Monday."),
    ("Um, so we goes there, and it works.", "So we go there, and it works.", "So we go there, and it works.")])
def test_a_word_nobody_said_doesnt_take_the_place_of_one(said, typed, wanted):
    assert text.own_words(said, typed) == wanted


def test_the_persons_own_words_may():
    assert text.own_words("Ask Kiara about it.", "Ask Xochitl about it.", ["Xochitl"]) == "Ask Xochitl about it."


@pytest.mark.parametrize("said", ["What the fuck is going on with this thing?", "Yo, what's up, biatch? Let's get this shit done.", "That's a damn good idea, let's fucking do it.", "Fuck.", "Son of a bitch, it works now."])
def test_swearing_is_written_as_it_was_said(said):
    bare = said.rstrip(".")
    assert text.quick_clean(said).rstrip(".") == bare and text.tidy(said, "casual").rstrip(".") == bare and text.drop_fillers(said).rstrip(".") == bare


def test_a_model_that_softens_it_is_corrected():
    assert text.own_words("This is fucking broken, and that bitch of a bug is back.", "This is really broken, and that beast of a bug is back.").count("bitch") == 1
    assert text.lost("What the fuck is going on?", "What is going on?") == ["fuck"]


@pytest.mark.parametrize("said", ["I moved the index to its own migration so the deploy doesn't lock the table.", "Can you look at the login page? The button is too small, and nobody finds it.",
                                  "Tell her that the package arrives on Monday, and that she doesn't have to be there for it.", "It took 300 ms before, and now it's instant.", "What the fuck is going on with this build, and who broke it?",
                                  "We have three of them left, and nobody has asked for a new one in two weeks.", "In the first year, nobody knew what they were doing."])
def test_whole_sentences_that_are_right_need_no_model(said):
    for style in ("casual", "formal"):
        assert not text.needs_llm(said, style)
        assert text.tidy(text.quick_clean(said), style).rstrip(".") == said.rstrip(".")
    assert text.needs_llm(said, "formal", "email"), "a greeting and a closing need lines of their own"
    assert text.needs_llm(said, "formal", small=False), "a large model also puts words right that were misheard"
    assert text.needs_llm(said, "very_casual")


@pytest.mark.parametrize("said, typed", [("Um, I looked at the page yesterday, and it's too slow.", "I looked at the page yesterday, and it's too slow."), ("So the page is, uh, much too slow on my phone.", "So the page is much too slow on my phone."),
                                         ("I went to the, um, the shop, and it was closed.", "I went to the shop, and it was closed."), ("I went home, um, because the, uh, shop was closed.", "I went home, because the shop was closed."), ("Can you, um, have a look at the menu? It's, uh, not where it was.", "Can you have a look at the menu? It's not where it was.")])
def test_ums_go_without_a_model(said, typed):
    assert not text.needs_llm(said, "casual") and text.quick_clean(said) == typed


@pytest.mark.parametrize("said", ["Let's meet on Tuesday, no, Wednesday would be better for all of us.", "I was, um, I was there when it happened to her.", "And I've, uh, I've never seen that before in my life.", "It has fifteen thirty six rows, and that's too many.", "The un- unimportant ones will not write to you again.",
                                  "Give him the G T N spray and call me when it's done.", "We need three things for this. First, a new door for the shop.", "That's, like, the best thing that I've seen all year.",
                                  "Send it to her at the the office before you go home.", "This is a long sentence that nobody has finished yet because", "Write the title, new line, and then the name of the author.",
                                  "We signed it on the fourteenth of February in the old town hall.", "I'd say wait until the build is through before you merge it."])
def test_whatever_a_model_could_put_right_goes_to_it(said):
    assert text.needs_llm(said, "casual")


@pytest.mark.parametrize("said", ["Er kommt um acht.", "Meeting um neun.", "Start um vier.", "Ist er da?", "Das war er.", "Er ist in Berlin.", "Hat er was in der Hand?", "Will er was?", "Kommt er, dann gut.", "Er kommt.", "Foi um erro.", "Tem um carro.", "Det er bra."])
def test_er_and_um_are_words_elsewhere(said):
    assert text.quick_clean(said) == said


@pytest.mark.parametrize("said, typed", [
    ("Um, okay.", "Okay."), ("Uh yes.", "Yes."), ("Um. Yes.", "Yes."), ("Yes, um, sure.", "Yes, sure."), ("um", ""), ("Uhm yes", "Yes"), ("We met um at the café.", "We met at the café."), ("Um, it costs €35, uh, per month.", "It costs €35, per month."),
    ("I want to to go to to the shop.", "I want to go to the shop."), ("But I I think so.", "But I think so."), ("The plan works um .", "The plan works."), ("I'm going to to do it.", "I'm going to do it."), ("Is it , you know , really ?!", "Is it, you know, really?!")])
def test_and_in_english_they_go(said, typed):
    assert text.quick_clean(said) == typed and text.quick_clean(typed) == typed


@pytest.mark.parametrize("said", [
    "Who do I talk to to get a refund?", "Which address should it be sent to to arrive in time?", "Take vitamin A a few times a week.", "Option A a second time.", "I read about World War I I think.", "We trained an HMM on the data.",
    "HM Revenue wrote to me again.", "Our ERM policy is new.", "He studies at UM and works.", "iPhone 15 is out.", "eBay is down again.", "Run sh ./configure and then make.", "Type cd .. and then ls.", "Check that x != y first.", "Run git add .",
    "Nike's new line looks great.", "The subway's next line opens in June."])
def test_right_words_and_signs_stay_without_a_model(said):
    assert text.quick_clean(said) == said


def test_a_sentence_never_begins_with_a_changed_iphone():
    assert text.drop_opener("Okay, so iPhone sales are up in the US.") == "iPhone sales are up in the US."
    assert text.drop_fillers("It's fine. Okay, so iPhone sales are up in the US.") == "It's fine. iPhone sales are up in the US."
    assert text.marked("open it new line iPhone 15 is out") == "open it\niPhone 15 is out"


def test_a_dot_that_is_part_of_a_command_or_a_time_stays():
    for said in ("Run git add .", "docker build -t web .", "We meet at 5 p.m.", "Wait...", "cd .."):
        assert text.tidy(said, "casual") == said
    for said in ("Sounds good.", "It's 5%.", 'He said "hi".', "It costs 5€.", "Look in docs/."):
        assert text.tidy(said, "casual") == said[:-1]


def test_a_block_of_nothing_but_hmm_leaves_no_dot():
    from sotto.engine import stop_left_out
    assert not stop_left_out("Hmm.", "") and stop_left_out("It works.", "It works")


def test_what_a_snippet_put_in_is_not_looked_through_again():
    s = [{"trigger": "alex", "text": "Alexander Miller"}, {"trigger": "my email", "text": "alex@example.com"}, {"trigger": "my address", "text": "Alex Miller, 12 Main Street"}]
    assert text.expand_snippets("Send it to my email please, Alex.", s) == "Send it to alex@example.com please, Alexander Miller."
    assert text.expand_snippets("Ship it to my address today.", s) == "Ship it to Alex Miller, 12 Main Street today." and text.expand_snippets("My email.", s) == "alex@example.com" and text.expand_snippets("Hi", []) == "Hi"


def test_a_greeting_without_a_comma_ends_before_the_sentence():
    for said, typed in (("Hi Tom I hope you're well.", "Hi Tom,\n\nI hope you're well."), ("Hi Anna I'm sorry about the delay.", "Hi Anna,\n\nI'm sorry about the delay."), ("Hi Tom Can we meet on Monday?", "Hi Tom,\n\nCan we meet on Monday?"),
                        ("Hello Mr. Novak I would like to book a table.", "Hello Mr. Novak,\n\nI would like to book a table."), ("Dear Anna Hope, I have it here with me.", "Dear Anna Hope,\n\nI have it here with me."),
                        ("It went well. Kind regards, Anna Hope.", "It went well.\n\nKind regards,\nAnna Hope")):
        assert text.letter(said) == typed and text.letter(typed) == typed


def test_what_is_worth_waiting_for():
    for said in ("Let's meet on Tuesday, no, Wednesday.", "Make it green, wait, blue.", "I was, um, I was there.", "Write the title new line and the name.", "First, the door. Second, the window.", "Das ist ein ganz normaler Satz, den jemand gesagt hat."):
        assert text.needs_sense(said), said
    for said in ("The page, um, loads too slowly on it.", "We need fifteen thirty six of them.", "this begins small and doesn't end"):
        assert not text.needs_sense(said), said


# --- a "not" that is gone, or that nobody said --------------------------------------------------------------------

# (heard, typed): it says the opposite, and reads well
TURNED = [("I don't want to cancel the contract.", "I want to cancel the contract."), ("The backup must never run on the production server.", "The backup must run on the production server."), ("Patient no by mouth from 2 or M.", "Patient by mouth from 2 or M."),
 ("Please do not send the invoice yet.", "Please send the invoice yet."), ("I'm not sure if we should do it.", "I'm sure if we should do it."), ("I can't come tomorrow.", "I can come tomorrow."), ("We never got the money.", "We got the money."), ("I won't be there.", "I will be there."),
 ("This isn't urgent.", "This is urgent."), ("There's no problem with the brakes.", "There's a problem with the brakes."), ("He left without paying.", "He left paying."), ("I can hardly hear you.", "I can hear you."), ("It doesn't work.", "It works."), ("We didn't get the parts.", "We got the parts."),
 ("The key hasn't arrived.", "The key has arrived."), ("Neither the lawyer nor the client agreed.", "The lawyer and the client agreed."), ("I can come tomorrow.", "I can't come tomorrow."), ("The tests pass.", "The tests don't pass."), ("I like it.", "I don't like it."), ("Tell her that I am not angry, and that I will call.", "Tell her that I am angry, and that I will call."),
 ("Das Medikament darf man nicht mit Alkohol nehmen.", "Das Medikament darf man mit Alkohol nehmen."), ("Ich komme morgen nicht.", "Ich komme morgen."), ("Wir haben kein Geld bekommen.", "Wir haben Geld bekommen."), ("Das geht nie gut.", "Das geht gut."), ("Bitte ohne Zwiebeln.", "Bitte mit Zwiebeln."), ("Das ist erlaubt.", "Das ist nicht erlaubt."), ("Weder Anna noch Peter kommen.", "Anna und Peter kommen."),
 ("Il ne faut pas ouvrir la porte.", "Il faut ouvrir la porte."), ("Je sais pas nager.", "Je sais nager."), ("Un café sans sucre.", "Un café avec sucre."), ("Il n'est jamais venu.", "Il est venu."), ("Je n'en veux plus.", "J'en veux."), ("Je viendrai demain.", "Je ne viendrai pas demain."),
 ("No quiero cancelar el contrato.", "Quiero cancelar el contrato."), ("Mañana no puedo.", "Mañana puedo."), ("Nunca lo he visto.", "Lo he visto."), ("Un café sin azúcar.", "Un café con azúcar."),
 ("Non voglio disdire il contratto.", "Voglio disdire il contratto."), ("Domani non posso.", "Domani posso."), ("Un caffè senza zucchero.", "Un caffè con zucchero."),
 ("Não quero cancelar o contrato.", "Quero cancelar o contrato."), ("Amanhã não posso.", "Amanhã posso."), ("Um café sem açúcar.", "Um café com açúcar."),
 ("Ik wil het contract niet opzeggen.", "Ik wil het contract opzeggen."), ("Ik heb geen tijd.", "Ik heb tijd."), ("Koffie zonder suiker.", "Koffie met suiker."), ("Hij komt nooit te laat.", "Hij komt te laat."),
 ("Nie chcę rozwiązać umowy.", "Chcę rozwiązać umowy."), ("Jutro nie mogę.", "Jutro mogę."), ("Kawa bez cukru.", "Kawa z cukru."), ("Nigdy tam byłem.", "Tam byłem."),
 ("Я не хочу отменять договор.", "Я хочу отменять договор."), ("Я не можу прийти завтра.", "Я можу прийти завтра."),
 # What the built-in model really made of it
 ("Is the bladder scanner on Juniper or did Rowan Ward take it again?", "Is the bladder scanner on Juniper or the drone won't take it again?"), ("So Dieter sent the wrong tuners, these aren't Rubner.", "So data sent the wrong tuners, they sent Rubner."),
 ("Non Non ehm, hai il passaporto lussemburghese.", "Hai il passaporto lussemburghese."), ("Non ehm, andiamo a costruire arene in Australia.", "Andiamo a costruire arene in Australia."),
 ("A co jeśli coś pójdzie coś pójdzie nie yyy, tak?", "A co jeśli coś pójdzie, tak?"), ("Ik heb geen eh, wasmachine, daarom moet ik naar de wasserette.", "Ik wasmachine, daarom moet ik naar de wasserette.")]
# (heard, typed): taken back, said twice, an answer, or the same in other words
NOT_TURNED = [("I'm not coming, actually I am coming.", "I'm coming."), ("I'm not coming. No wait, I am coming.", "I am coming."), ("On Tuesday, no, Wednesday.", "On Wednesday."), ("On Tuesday no Wednesday.", "On Wednesday."), ("Send it Monday, no, not Monday, Tuesday.", "Send it Tuesday."),
 ("I don't, I don't think it works.", "I don't think it works."), ("I do not do not want that.", "I do not want that."), ("I cannot come.", "I can't come."), ("i dont know if he can come", "I don't know if he can come."), ("I don't know if he comes.", "idk if he comes"), ("I do not have any time.", "I have no time."), ("I didn't see nobody.", "I didn't see anybody."),
 ("No, I think we should go.", "I think we should go."), ("no I think we should go", "I think we should go."), ("It's good, isn't it?", "It's good."), ("I wonder whether or not we should go.", "I wonder whether we should go."), ("Never mind, let's stay home.", "Let's stay home."), ("Let's go to the park. Never mind let's stay home.", "Let's stay home."), ("Look at number five.", "Look at No. 5."),
 ("If x is not equal to y, stop.", "If x != y, stop."), ("Um, not, uh, not today.", "Not today."), ("It's, um, not ready.", "It's not ready."), ("Without sugar please, I mean with sugar.", "With sugar please."), ("Let's not order pizza. You know what? Let's order tacos.", "Let's order tacos."), ("Don't delete it. Actually, delete it.", "Delete it."), ("I can't make it at three, but four works.", "I can't make it at 3, but 4 works."),
 ("Ich komme nicht, ach doch, ich komme.", "Ich komme."), ("Am Dienstag, nein, am Mittwoch.", "Am Mittwoch."), ("Nein, das geht so.", "Das geht so."), ("Das ist gut, nicht wahr?", "Das ist gut."), ("Das ist ähm, nicht, nicht gut.", "Das ist nicht gut."), ("Wir sind nicht da. Quatsch, wir sind da.", "Wir sind da."), ("Ich hab keine keine Zeit.", "Ich habe keine Zeit."), ("Hast du Zeit oder nicht?", "Hast du Zeit?"),
 ("Je sais pas.", "Je ne sais pas."), ("J'ai jamais vu ça.", "Je n'ai jamais vu ça."), ("Je viens pas, enfin si, je viens.", "Je viens."), ("Mardi, non, mercredi.", "Mercredi."), ("Non, je pense qu'on y va.", "Je pense qu'on y va."), ("Je peux pas pas venir.", "Je ne peux pas venir."), ("Le trois mai je pars.", "Le 03/05 je pars."),
 ("El martes, no, el miércoles.", "El miércoles."), ("No voy, bueno sí, sí voy.", "Sí voy."), ("No no quiero eso.", "No quiero eso."), ("Está bien, ¿no?", "Está bien."), ("No tengo ningún problema.", "No tengo problema."),
 ("Martedì, no, mercoledì.", "Mercoledì."), ("Non ho visto nessuno.", "Non ho visto alcuno."), ("No, penso che vada bene.", "Penso che vada bene."), ("Va bene, no?", "Va bene."),
 ("Na terça, não, na quarta.", "Na quarta."), ("Eu não não quero.", "Eu não quero."), ("Vou no sábado no no carro dele.", "Vou no sábado no carro dele."), ("Não é, é bom.", "É bom.") ,
 ("Dinsdag, nee, woensdag.", "Woensdag."), ("Ik heb geen geen tijd.", "Ik heb geen tijd."), ("Nee, ik denk dat het goed is.", "Ik denk dat het goed is."),
 ("We wtorek, nie, w środę.", "W środę."), ("No, idziemy jutro.", "Idziemy jutro."), ("Nie, nie mam czasu.", "Nie mam czasu."), ("To jest nie ważne.", "To jest nieważne."), ("Fajne, nie?", "Fajne."),
 ("Во вторник, нет, в среду.", "В среду."), ("Нет, я приду.", "Я приду."),
 # The same
 ("Dear MS Marchetti, it's regrettable that the defendant hasn't engaged with ADR.", "Dear Ms Marchetti, it is regrettable that the defendant has not engaged with ADR."), ("Non ehm, può restare a lungo. Tom Tom è molto distratto.", "Non può restare a lungo. Tom è molto distratto."),
 ("They couldn't couldn't um, find out why your car won't start.", "They couldn't find out why your car won't start."), ("Certains professeurs ne comprennent pas pas ce problème.", "Certains professeurs ne comprennent pas ce problème."),
 ("Ich konnte ähm, nicht verstehen, was er gesagt hatte. Ich konnte nicht verstehen, nicht verstehen, was er gesagt hatte.", "Ich konnte nicht verstehen, was er gesagt hatte."), ("Tom ehm, non non ha trovato ciò che ho nascosto.", "Tom non ha trovato ciò che ho nascosto."),
 ("Wait a Wait a minute! Don't hang up! uh, Wait a minute! Don't hang up!", "Wait a minute! Don't hang up!"), ("Roubaram o carro dele no no estacionamento.", "Roubaram o carro dele no estacionamento.")]


@pytest.mark.parametrize("heard, typed", TURNED)
def test_the_opposite_is_noticed(heard, typed):
    assert text.turned(heard, typed) and text.turned(heard.replace("'", "’"), typed)


@pytest.mark.parametrize("heard, typed", NOT_TURNED)
def test_and_nothing_else_is_taken_for_it(heard, typed):
    assert not text.turned(heard, typed) and not text.turned(heard, heard) and not text.turned(typed, typed)


# --- figures, in any language -----------------------------------------------------------------------------------

# (heard, typed): a figure is gone, or another one. What models have really made of it, and what they could
MISNUMBERED = [("Give her 40 units.", "Give her units."), ("Warp Sport zeigt 40% Open-Rate.", "Warp Sport sagt % Open-Rate."), ("Codeine 60 milligrams four times a day.", "Codeine 16 milligrams four times a day."), ("It runs at 80 millilitres an hour.", "It runs at 18 milliliters an hour."),
 ("It needs 3 GB in production, not 2.", "It needs 2 GB in production, not 2."), ("Take 5 mg in the morning.", "Take 8 mg in the morning."), ("We meet at 3 on gate 7.", "We meet at 4 on gate 7."), ("The meeting is on March 14 at 3.", "The meeting is on March 15 at 3."),
 ("Der Termin ist am 14. März um 15 Uhr.", "Der Termin ist am 15. März um 15 Uhr."), ("Die Nummer ist 0171 2345678.", "Die Nummer ist 0171 2354678."), ("Überweise 1500 Euro.", "Überweise 15.000 Euro."), ("Ruf ihn nach siebzehn Uhr an.", "Ruf ihn nach 7:30 Uhr an."),
 ("Das kostet zwölf Euro.", "Das kostet 20 Euro."), ("Nimm fünf Tabletten am Tag.", "Nimm 50 Tabletten am Tag."), ("El vuelo sale a las 18:45.", "El vuelo sale a las 8:45."), ("El precio es quince euros.", "El precio es 50 euros."), ("Le virement est de 250 euros.", "Le virement est de 2 500 euros."),
 ("J'ai rendez-vous à quatorze heures trente.", "J'ai rendez-vous à 16h30."), ("Costa ventidue euro.", "Costa 32 euro."), ("Custa quinze euros.", "Custa 50 euros."), ("Het kost vijfentwintig euro.", "Het kost 52 euro."), ("To kosztuje dwanaście złotych.", "To kosztuje 20 złotych."), ("Это стоит двенадцать рублей.", "Это стоит 20 рублей.")]
# (heard, typed): the same figure in another form
NUMBERED = [("Um neun Uhr fünfzehn.", "Um 9:15 Uhr."), ("Um 15 Uhr.", "Um 15:00 Uhr."), ("Um halb vier.", "Um 15:30 Uhr."), ("Um halb vier.", "Um 3:30 Uhr."), ("Das kostet fünfundzwanzig Euro.", "Das kostet 25 Euro."), ("Überweise 1500 Euro.", "Überweise 1.500 Euro."), ("Es sind eintausendfünfhundert Euro.", "Es sind 1.500 Euro."),
 ("Die Nummer ist 0171 2345678.", "Die Nummer ist 0171 234 56 78."), ("Am 14. März 2026.", "Am 14.03.2026."), ("Am 14.3. um 8.", "Am 14. März um 8."), ("Um drei, nein, um vier Uhr, also 16 Uhr.", "Um 16 Uhr."), ("Am 3., ach nein, am 4. Mai.", "Am 4. Mai."), ("Wir brauchen 2 Kisten.", "Wir brauchen zwei Kisten."), ("Null eins sieben eins, zwei drei.", "0171, 23."),
 ("J'ai rendez-vous à quatorze heures trente.", "J'ai rendez-vous à 14h30."), ("Ça coûte quatre-vingt-dix euros.", "Ça coûte 90 euros."), ("Ça coûte soixante-dix euros.", "Ça coûte 70 euros."), ("Il y en a vingt-deux.", "Il y en a 22."), ("Il y en a 2.", "Il y en a deux."),
 ("Son treinta y dos euros.", "Son 32 euros."), ("Son dos mil euros.", "Son 2.000 euros."), ("A las seis y media.", "A las 6:30."), ("Costa trentadue euro.", "Costa 32 euro."), ("Alle otto e mezza.", "Alle 8:30."), ("São vinte e cinco euros.", "São 25 euros."), ("Het kost vijfentwintig euro.", "Het kost 25 euro."), ("Om half vier.", "Om 15:30 uur."),
 ("O trzeciej.", "O 15:00."), ("Dwadzieścia pięć złotych.", "25 złotych."), ("Двадцать пять рублей.", "25 рублей."), ("В три часа дня.", "В 15:00."), ("Meet at 8 PM.", "Meet at 20:00."), ("Quarter three starts well.", "Q3 starts well."), ("Given at O600.", "Given at 06:00."), ("It's 5 k.", "It's 5,000."), ("Five to six.", "5 to 6."),
 ("I need 2 of them.", "I need two of them."), ("Send it 2 me.", "Send it to me."), ("First the door, second the window, third the roof.", "1. The door\n2. The window\n3. The roof"), ("World War 2 ended then.", "World War II ended then."), ("50 50 mg.", "50 mg."), ("In einem Jahr.", "In 1 Jahr."), ("Around 7 30 I think.", "Around 7:30, I think."),
 ("Nobody said a number.", "Nobody said a number."), ("It's for you to say.", "It's 4 you to say."), ("Version 2 point 1.", "Version 2.1."), ("Drei Komma fünf Prozent.", "3,5 %.")]


@pytest.mark.parametrize("heard, typed", MISNUMBERED)
def test_a_wrong_figure_is_noticed(heard, typed):
    assert text.misnumbered(heard, typed)


@pytest.mark.parametrize("heard, typed", NUMBERED)
def test_a_figure_may_be_written_in_another_way(heard, typed):
    assert text.misnumbered(heard, typed) == [] and text.misnumbered(text.figures(heard), typed) == []


@pytest.mark.parametrize("heard, typed", [
    ("明日の会議は三時に変更になりました", "明日の会議は3時に変更になりました。"), ("我们二十分钟后见", "我们20分钟后见。"), ("회의는 세 시에 시작합니다", "회의는 3시에 시작합니다."), ("الاجتماع في الساعة ثلاثة", "الاجتماع في الساعة 3."), ("الاجتماع في الساعة ٣", "الاجتماع في الساعة 3."),
    ("Toplantı saat beşte", "Toplantı saat 5'te."), ("Vi ses klockan fem på fredag", "Vi ses klockan 5 på fredag."), ("Sejdeme se v pět hodin", "Sejdeme se v 5 hodin."), ("Ne vedem la ora cinci", "Ne vedem la ora 5."), ("Hẹn gặp lúc năm giờ", "Hẹn gặp lúc 5 giờ."), ("Viisi euroa", "5 euroa"),
    ("Die Fläche ist 20 m².", "Die Fläche ist 20 m²."),
])
def test_number_words_that_nobody_knows_here_are_believed(heard, typed):
    assert text.misnumbered(heard, typed) == []


@pytest.mark.parametrize("heard, typed", [("Vi ses klockan 5 på fredag", "Vi ses klockan 6 på fredag."), ("会議は3時です", "会議は8時です。"), ("Toplantı saat 14.30'da", "Toplantı saat 14.50'da."), ("Fiyatı 40 lira", "Fiyatı lira"), ("Vi ses på fredag", "Vi ses på fredag 19:30.")])
def test_but_a_figure_stays_a_figure_there_too(heard, typed):
    assert text.misnumbered(heard, typed)


@pytest.mark.parametrize("heard, typed", [
    ("Der Code ist neun acht sieben sechs ähm fünf vier.", "Der Code ist 987654."), ("The code is nine eight seven six um five four.", "The code is 987654."), ("De code is negen acht zeven zes, eh, vijf vier.", "De code is 987654."), ("Il numero è tre tre otto, ehm, quattro.", "Il numero è 3384."),
    ("Il a quatre-vingt-dix-huit ans, euh, je crois.", "Il a 98 ans, je crois."), ("Ça coûte soixante-dix-huit euros.", "Ça coûte 78 euros."), ("soixante dix sept personnes", "77 personnes"), ("C'est au quatre-vingt-dix-neuf.", "C'est au 99."), ("Il a quatre-vingt-onze ans.", "Il a 91 ans."),
    ("dial nine one one um right now", "Dial 911 right now."), ("O código é três, um, dois.", "O código é 312."), ("quatre-vingt-dix euros", "90 euros"), ("quatre-vingts euros", "80 euros"), ("soixante et onze", "71"), ("dix-sept ans", "17 ans"),
])
def test_an_um_among_the_figures_changes_nothing(heard, typed):
    assert text.misnumbered(heard, typed) == []


@pytest.mark.parametrize("heard, typed", [  # what the built-in model has made of them
    ("ça fait quatre-vingt-dix-neuf euros euh", "Ça fait 49 euros."), ("Ça coûte soixante-dix-huit euros, euh, je crois.", "Ça coûte 68 euros, je crois."), ("Il a quatre-vingt-onze ans, euh, je crois.", "Il a 49 ans, je crois."), ("Es sind achtundsiebzig Leute, ähm, da.", "Es sind 87 Leute, da."),
    ("De code is negen acht zeven zes, eh, vijf vier.", "Decode is 7654."), ("Meine Nummer ist null eins sieben sechs, acht neun, ähm, acht neun.", "Meine Nummer ist 0176, 89."), ("meine Nummer ist null eins sieben sechs acht neun ähm acht neun vier zwo eins", "Meine Nummer ist 017689."), ("Ruf an unter null dreißig, zwölf, vierunddreißig, ähm, sechsundfünfzig.", "Ruf an unter 65, 12, 45, 65."), ("Meine Nummer ist null eins sieben sechs dreiundzwanzig.", "Meine Nummer ist 0176320."),
    ("meine Nummer ist null eins sieben sechs dreiundzwanzig vierundfünfzig ähm achtundsiebzig", "Meine Nummer ist 01763245876."), ("het kost vijfendertig euro vijftig uh", "Het kost 55 euro."), ("Il mio numero è tre tre otto, ehm, quarantacinque, sessantasette.", "Il mio numero è 308, 415, 697."),
])
def test_and_a_wrong_figure_is_still_noticed(heard, typed):
    assert text.misnumbered(heard, typed)


def test_a_name_may_have_a_figure_in_it():
    assert text.misnumbered("ask ess four about it", "Ask S4 about it.", ["S4"]) == [] and text.misnumbered("the pee ninety five latency", "The p95 latency.", ["p95"]) == []


# --- a question that is answered, an order that is carried out ----------------------------------------------------

ANSWERED = [("what is the capital of france", "The capital of France is Paris."), ("What's the capital of France?", "The capital of France is Paris."), ("was ist die hauptstadt von frankreich", "Die Hauptstadt von Frankreich ist Paris."), ("what's two plus two", "Four."), ("what's two plus two", "2 + 2 = 4"), ("how do you spell necessary", "Necessary."),
 ("how many days does february have", "February has 28 days."), ("translate good morning to german", "Guten Morgen."), ("is it raining", "No, it is not raining."), ("is it raining", "It is raining."), ("can you help me with this", "Sure, I can help you with this."), ("can you help me with this problem", "Yes, I can help you with this problem."), ("write a poem about the sea", "The sea is blue, the waves are free."),
 ("quelle est la capitale de la france", "La capitale de la France est Paris."), ("cuál es la capital de francia", "La capital de Francia es París."), ("schreib ein gedicht über das meer", "Das Meer ist blau."), ("um hey what time is it in tokyo", "It's 3 AM in Tokyo."), ("какая столица франции", "Столица Франции - Париж."), ("jaka jest stolica francji", "Stolicą Francji jest Paryż.")]
WRITTEN_DOWN = [("what is the capital of france", "What is the capital of France?"), ("when i get home i'll call you", "When I get home, I'll call you."), ("were going to the park", "We're going to the park."), ("um can you uh send me the file", "Can you send me the file?"), ("what a day", "What a day."), ("who do i ask um about the invoice", "Who do I ask about the invoice?"), ("so what's the plan", "What's the plan?"),
 ("write to anna that we're late", "Write to Anna that we're late."), ("no i can't come", "No, I can't come."), ("yes that works", "Yes, that works."), ("yeah sure", "Sure."), ("wie geht es dir", "Wie geht es dir?"), ("ja klar das geht", "Klar, das geht."), ("translate this i mean send this to anna", "Send this to Anna."), ("so um does it work", "Does it work?"), ("is the meeting on tuesday no wait on wednesday", "Is the meeting on Wednesday?")]


@pytest.mark.parametrize("heard, typed", ANSWERED)
def test_an_answer_is_noticed(heard, typed):
    assert text.answered(heard, typed)


@pytest.mark.parametrize("heard, typed", WRITTEN_DOWN)
def test_a_question_may_be_tidied_up(heard, typed):
    assert not text.answered(heard, typed)


# --- changing one's mind in other languages ----------------------------------------------------------------------

@pytest.mark.parametrize("heard, typed", [
    ("wir treffen uns am dienstag in der kantine mit thomas ach ne am mittwoch im büro mit stefan", "Wir treffen uns am Mittwoch im Büro mit Stefan."),
    ("wir treffen uns am dienstag in der kantine mit thomas moment stopp am mittwoch im büro mit stefan", "Wir treffen uns am Mittwoch im Büro mit Stefan."),
    ("wir treffen uns am dienstag in der kantine mit thomas besser gesagt am mittwoch im büro mit stefan", "Wir treffen uns am Mittwoch im Büro mit Stefan."),
    ("on se voit mardi devant le cinéma avec thomas non plutôt mercredi à la gare avec marie", "On se voit mercredi à la gare avec Marie."),
    ("on se voit mardi devant le cinéma avec thomas enfin je veux dire mercredi à la gare avec marie", "On se voit mercredi à la gare avec Marie."),
    ("nos vemos el martes delante del cine con tomás no mejor el miércoles en la estación con maría", "Nos vemos el miércoles en la estación con María."),
    ("nos vemos el martes delante del cine con tomás digo el miércoles en la estación con maría", "Nos vemos el miércoles en la estación con María."),
    ("ci vediamo martedì davanti al cinema con tommaso anzi mercoledì alla stazione con maria", "Ci vediamo mercoledì alla stazione con Maria."),
    ("we zien elkaar dinsdag voor de bioscoop met thomas nee wacht woensdag op het station met maria", "We zien elkaar woensdag op het station met Maria."),
    ("vamos encontrar-nos terça em frente ao cinema com tomás quer dizer quarta na estação com maria", "Vamos encontrar-nos quarta na estação com Maria."),
])
def test_a_long_correction_is_believed(heard, typed):
    assert text.plausible(heard, typed) and text.lost(heard, typed) == [] and text.torn_out(heard, typed) is None and not text.turned(heard, typed)


def test_words_that_are_gone_without_a_correction_still_count():
    for heard, typed in (("wir treffen uns am dienstag in der kantine mit thomas und am mittwoch im büro mit stefan", "Wir treffen uns am Mittwoch im Büro mit Stefan."),
                         ("ich meine das ernst und die kantine schließt am dienstag für immer", "Ich meine das ernst."), ("on se voit mardi devant le cinéma avec thomas et mercredi à la gare avec marie", "On se voit mercredi à la gare avec Marie.")):
        assert len(text.lost(heard, typed)) > 2 or not text.plausible(heard, typed), heard


@pytest.mark.parametrize("heard, typed", [
    ("Ich, äh, komme morgen.", "Ich komme morgen."), ("äh also ich wollte ähm sagen dass das nicht geht", "also ich wollte sagen dass das nicht geht"), ("Euh, je viens demain.", "Je viens demain."), ("Ähm, öh, ja.", "Ja."), ("Äh.", ""),
    ("Wir gehen, wenn du, ähm, willst.", "Wir gehen, wenn du willst."), ("Es muy, ehm, bonito.", "Es muy bonito."), ("Э, я приду.", "Я приду."),
    ("Das ist eh klar.", "Das ist eh klar."), ("Er kommt um acht.", "Er kommt um acht."), ("Nous nous voyons demain.", "Nous nous voyons demain."), ("Um homem veio.", "Um homem veio."),  # words, there
])
def test_hums_go_in_every_language(heard, typed):
    assert text.quick_clean(heard) == typed


def test_a_dash_stays_where_it_means_something():
    for said in ("Москва — столица России.", "Київ — столиця України.", "Η Αθήνα — πρωτεύουσα της Ελλάδας.", "他终于来了——虽然迟到了。"):
        assert text.tidy(said) == said and text.tidy_edit(said, "Moscow is the capital.") == said
    assert text.tidy("The plan \u2014 as always \u2014 is late.") == "The plan, as always, is late."


# --- when rewriting: a "not" that only asks politely ----------------------------------------------------------------

# (kind, before, after): asking for something, or for agreement, with or without its "not". And with "prompt", what doesn't work becomes what is to be done
POLITE = [
    ("tidy", "Meinst du nicht, dass es Zeit ist?", "Meinst du, dass es Zeit ist?"), ("tidy", "Tom, non vieni domani?", "Tom, vieni domani?"), ("formal", "Couldn't you send it tomorrow?", "Could you send it tomorrow?"),
    ("friendlier", "Can't you call me tomorrow?", "Hey! Could you call me tomorrow?"), ("tidy", "Didn't you get my mail?", "Did you get my mail?"), ("tidy", "didnt you get my mail", "Did you get my mail?"),
    ("shorter", "Don't you think we should wait for the others?", "Should we wait for the others?"), ("shorter", "I don't think that we need it. Isn't it better to wait?", "We don't need it. Is it better to wait?"),
    ("tidy", "Wouldn't it be better to wait?", "Would it be better to wait?"), ("tidy", "Hey, won't you join us on Friday?", "Hey, will you join us on Friday?"), ("tidy", "Shouldn't we ask Anna first?", "Should we ask Anna first?"),
    ("tidy", "Isn't the deploy done yet?", "Is the deploy done yet?"), ("friendlier", "Could you send it tomorrow?", "Couldn't you send it tomorrow?"), ("tidy", "Is it not better to wait?", "Is it better to wait?"),
    ("tidy", "Have you not seen it?", "Have you seen it?"), ("formal", "Kannst du nicht morgen vorbeikommen?", "Könnten Sie morgen vorbeikommen?"), ("friendlier", "Kannst du nicht morgen vorbeikommen?", "Hey, kannst du morgen vorbeikommen?"),
    ("tidy", "Wäre es nicht besser zu warten?", "Wäre es besser zu warten?"), ("tidy", "Sollten wir nicht erst Anna fragen?", "Sollten wir erst Anna fragen?"), ("tidy", "Hast du meine Mail nicht bekommen?", "Hast du meine Mail bekommen?"),
    ("tidy", "Ist der Vertrag nicht schon unterschrieben?", "Ist der Vertrag schon unterschrieben?"), ("tidy", "Das ist gut, nicht wahr?", "Das ist gut, oder?"), ("tidy", "Tu peux pas venir demain ?", "Tu peux venir demain ?"),
    ("tidy", "Ne pourrais-tu pas l'envoyer demain ?", "Pourrais-tu l'envoyer demain ?"), ("tidy", "Ce ne serait pas mieux d'attendre ?", "Ce serait mieux d'attendre ?"),
    ("tidy", "C'est bon pour demain, n'est-ce pas ?", "C'est bon pour demain ?"), ("tidy", "¿No puedes venir mañana?", "¿Puedes venir mañana?"), ("tidy", "¿No sería mejor esperar?", "¿Sería mejor esperar?"),
    ("tidy", "Oye, ¿no recibiste mi correo?", "Oye, ¿recibiste mi correo?"), ("tidy", "Non puoi venire domani?", "Puoi venire domani?"), ("tidy", "Non sarebbe meglio aspettare?", "Sarebbe meglio aspettare?"),
    ("tidy", "Não podes vir amanhã?", "Podes vir amanhã?"), ("tidy", "Não seria melhor esperar?", "Seria melhor esperar?"), ("tidy", "Kun je niet morgen langskomen?", "Kun je morgen langskomen?"),
    ("tidy", "Zou het niet beter zijn om te wachten?", "Zou het beter zijn om te wachten?"), ("tidy", "Nie możesz przyjść jutro?", "Możesz przyjść jutro?"), ("tidy", "Czy nie lepiej poczekać?", "Czy lepiej poczekać?"),
    ("tidy", "Ты не можешь прийти завтра?", "Ты можешь прийти завтра?"), ("tidy", "Не лучше ли подождать?", "Лучше ли подождать?"), ("tidy", "Ти не можеш прийти завтра?", "Ти можеш прийти завтра?"),
    ("prompt", "Fix the login, it doesn't work.", "Fix the login so that it works."), ("prompt", "the export doesn't open on phones, look into it", "Make sure that the export opens on phones."),
    ("prompt", "Die Suche funktioniert nicht, mach das heil.", "Repariere die Suche, damit sie funktioniert."),
]
# The opposite: something shall not be done, or why isn't it? A statement before the question, or a clause in it
NOT_POLITE = [
    ("tidy", "No tienes buen aspecto, ¿estás bien?", "Tienes buen aspecto, ¿estás bien?"), ("tidy", "Tu ne vas pas venir, n'est-ce pas ?", "Tu vas venir, n'est-ce pas ?"),
    ("tidy", "Bist du sicher, dass das nicht passiert?", "Bist du sicher, dass das passiert?"), ("tidy", "Sais-tu pourquoi Tom ne vient pas ?", "Sais-tu pourquoi Tom vient ?"),
    ("tidy", "Weet jij waarom hij niet kon komen?", "Weet jij waarom hij kon komen?"), ("tidy", "Почему ты здесь, а не в офисе?", "Почему ты здесь, а в офисе?"),
    ("tidy", "Kennst du jemand, den du nicht magst?", "Kennst du jemand, den du magst?"), ("tidy", "What, no lunch?", "What, lunch?"), ("tidy", "Can you not park there?", "Can you park there?"),
    ("tidy", "Could you please not call me before nine?", "Could you please call me before nine?"), ("tidy", "Why can't we ship on Friday?", "Why can we ship on Friday?"), ("tidy", "Why didn't you call me?", "Why did you call me?"),
    ("tidy", "What if we don't pay it?", "What if we pay it?"), ("tidy", "Can we not talk about it today?", "Can we talk about it today?"), ("tidy", "Can you make sure it doesn't run on Sunday?", "Can you make sure it runs on Sunday?"),
    ("tidy", "Did you tell him that it's not working?", "Did you tell him that it's working?"), ("tidy", "Can't we ship it without the tests?", "Can we ship it with the tests?"), ("tidy", "Don't touch it, okay?", "Touch it, okay?"),
    ("tidy", "You're not coming tomorrow?", "You're coming tomorrow?"), ("tidy", "Couldn't you send it? It isn't urgent.", "Could you send it? It is urgent."), ("tidy", "Don't you merge it before Friday.", "You merge it before Friday."),
    ("tidy", "Isn't it done? Don't deploy it then.", "Is it done? Deploy it then."), ("tidy", "Kannst du bitte nicht so laut sein?", "Kannst du bitte so laut sein?"),
    ("tidy", "Könntest du das bitte nicht an Peter schicken?", "Könntest du das bitte an Peter schicken?"), ("tidy", "Kannst du nicht so laut reden?", "Kannst du so laut reden?"),
    ("tidy", "Könnten Sie mich nicht vor neun anrufen?", "Könnten Sie mich vor neun anrufen?"), ("tidy", "Warum kannst du nicht kommen?", "Warum kannst du kommen?"),
    ("tidy", "Hast du gesagt dass es nicht läuft?", "Hast du gesagt dass es läuft?"), ("tidy", "Kannst du nicht kommen, ruf mich an.", "Kannst du kommen, ruf mich an."),
    ("tidy", "Können wir das ohne Peter machen?", "Können wir das mit Peter machen?"), ("tidy", "Pourriez-vous ne pas fumer ici ?", "Pourriez-vous fumer ici ?"), ("tidy", "Tu es sûr que ça marche pas ?", "Tu es sûr que ça marche ?"),
    ("tidy", "Pourquoi tu ne viens pas ?", "Pourquoi tu viens ?"), ("tidy", "Tu ne viens pas demain.", "Tu viens demain."), ("tidy", "¿Puedes no llamarme antes de las nueve?", "¿Puedes llamarme antes de las nueve?"),
    ("tidy", "¿Por qué no vienes?", "¿Por qué vienes?"), ("tidy", "No vengas mañana.", "Vengas mañana."), ("tidy", "Puoi non chiamarmi prima delle nove?", "Puoi chiamarmi prima delle nove?"), ("tidy", "Perché non vieni?", "Perché vieni?"),
    ("tidy", "Podes não ligar antes das nove?", "Podes ligar antes das nove?"), ("tidy", "Kun je alsjeblieft niet zo hard praten?", "Kun je alsjeblieft zo hard praten?"), ("tidy", "Waarom kom je niet?", "Waarom kom je?"),
    ("tidy", "Możesz nie dzwonić przed dziewiątą?", "Możesz dzwonić przed dziewiątą?"), ("tidy", "Можешь не звонить до девяти?", "Можешь звонить до девяти?"), ("tidy", "Почему ты не придёшь?", "Почему ты придёшь?"),
    ("prompt", "fix the header, and the api must not change", "Fix the header.\n\n- The API must change."), ("prompt", "the job doesn't run on sundays, that's fine", "Ensure that the job runs on Sundays."),
    ("prompt", "it shouldn't log the password", "It should log the password."), ("prompt", "don't open the port", "Open the port."),
]


@pytest.mark.parametrize("kind, before, after", POLITE)
def test_a_polite_question_may_lose_its_not(kind, before, after):
    assert not text.turned(before, after, reworded=True, job=kind == "prompt")
    assert kind == "prompt" or not text.turned(after, before, reworded=True)


@pytest.mark.parametrize("kind, before, after", NOT_POLITE)
def test_but_no_other_sentence_may(kind, before, after):
    assert text.turned(before, after, reworded=True, job=kind == "prompt")


def test_the_clean_up_keeps_it_there_too():
    """It has no business with leaving out words. In doubt, what was heard is typed."""
    assert text.turned("Couldn't you send it tomorrow?", "Could you send it tomorrow?")


@pytest.mark.parametrize("heard, typed", [
    ("no no eso no es verdad", "No, eso no es verdad."), ("no no eso no es eh verdad", "Eso no es verdad."), ("non non euh ça va", "Ça va."), ("non non ça va", "Non, ça va."), ("não não isso não é verdade", "Não, isso não é verdade."),
    ("no no yo no voy", "No, yo no voy."), ("Нет нет это не так", "Нет, это не так."), ("No no quiero eso.", "No quiero eso."), ("No, no quiero eso.", "No quiero eso."), ("yo no no quiero", "Yo no quiero."),
    ("no no no eso no", "No, eso no."), ("Nothing's wrong with it.", "Nothing is wrong with it."), ("Nobody's there.", "Nobody is there."), ("i do n't think um that's right", "I don't think that's right."),
    ("no no I think we should go", "I think we should go."), ("no no that's fine", "That's fine."), ("Não não quero.", "Não quero."), ("nie nie nie mam czasu", "Nie, nie mam czasu."), ("Nein nein, das geht nicht.", "Nein, das geht nicht."),
])
def test_no_said_twice_is_an_answer_or_a_stutter(heard, typed):
    assert not text.turned(heard, typed)


@pytest.mark.parametrize("heard, typed", [
    ("no no quiero eso", "Quiero eso."), ("No no puedo venir mañana.", "Puedo venir mañana."), ("no eso no es verdad", "No, eso es verdad."), ("no no eso no es verdad", "No, eso es verdad."),
    ("Nothing's wrong with it.", "Something's wrong with it."), ("i do n't think that's right", "I do think that's right."), ("não não quero ir", "Quero ir."), ("no sé si no viene", "No sé si viene."), ("Нет, я не приду.", "Нет, я приду."),
    ("There is no no parking sign.", "There is parking sign."),
])
def test_but_a_no_that_means_not_has_to_stay(heard, typed):
    assert text.turned(heard, typed)
