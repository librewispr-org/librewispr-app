import contextlib
import sqlite3
import time

import pytest

from sotto import memory
from sotto.habits import Habit
from sotto.store import Store


def test_history_search_count_and_delete():
    s = Store(":memory:")
    s.add("um hi there", "Hi there", "Ghostty", 60, 700, True, keep=True)
    s.add("100 percent done", "100% done", "Slack", 60, 700, True, keep=True)
    assert s.add("private", "not kept", "Slack", 60, 700, True, keep=False) == 0
    assert [h["text"] for h in s.history()] == ["100% done", "Hi there"]
    assert [h["text"] for h in s.history("0%")] == ["100% done"]
    assert s.history()[0]["first"] and not s.history()[1]["first"]
    assert s.words_said() == 4, "what isn't kept isn't counted either"
    s.delete_history(s.history()[0]["id"])
    assert s.words_said() == 2
    s.delete_history()
    assert s.history() == [] and s.words_said() == 0


def test_the_search_knows_the_capitals_of_every_language():
    s = Store(":memory:")
    for said in ("Österreich ist schön.", "Привет, как дела?", "Élan vital", "Ο Γιώργος είναι εδώ", "100% done"):
        s.add(said, said, "", 1, 1, True, keep=True)
    n = s.new_note()
    s.add_part(n, 0, 0, "x", "Über Öl und Äpfel")
    s.set_note(n, written="Нотатки про Їжака", title="x")
    for query, found in (("österreich", 1), ("ÖSTERREICH", 1), ("привет", 1), ("ПРИВЕТ, КАК", 1), ("élan", 1), ("γιώργοσ", 1), ("0%", 1), ("done", 1), ("ü%", 0), ("öst_", 0)):
        assert len(s.history(query)) == found, query
    assert [s.in_recordings(q)[0] for q in ("über öl", "ÄPFEL", "їжака", "birne")] == [1, 1, 1, 0]


def test_dictionary_and_snippet_upsert():
    s = Store(":memory:")
    s.add_word("Qwen", "")
    s.add_word("Qwen", "quen")
    s.add_word("  ")
    assert [(w["word"], w["sounds"]) for w in s.words()] == [("Qwen", "quen")]
    s.add_snippet("sig", "Best,\nMe")
    assert s.snippets()[0]["text"] == "Best,\nMe"


def test_it_learns_from_corrections_and_unlearns():
    s = Store(":memory:")
    s.add("ask cloud code", "Ask cloud code about Quen", "x", 1, 1, True, True)
    assert s.edit_history(s.history()[0]["id"], "Ask Claude Code about Qwen") == ["Claude Code", "Qwen"]
    assert s.history()[0]["text"] == "Ask Claude Code about Qwen"
    assert s.personal().fix("tell cloud code that quen is slow")[0] == "tell Claude Code that Qwen is slow"
    s.learn_correction("The Claude Code region", "The cloud code region")
    s.learn_correction("The Claude Code region", "The cloud code region")
    assert s.personal().fix("the cloud code region")[0] == "the cloud code region"


def test_only_a_person_knows_whether_a_name_is_meant_from_now_on():
    s = Store(":memory:")
    for before, after, ask in (("Ask Sara about it", "Ask Sarah about it", ("Sara", "Sarah")), ("I talked to Jon yesterday", "I talked to John yesterday", ("Jon", "John")), ("Ruf bitte Sara an", "Ruf bitte Sarah an", ("Sara", "Sarah")),
                               ("Send it to Bill", "Send it to Will", None), ("Tell Mark about it", "Tell Mike about it", None), ("their house is big", "there house is big", None), ("See you on Monday", "See you on Tuesday", None)):
        assert s.learn_correction(before, after) == [] and s.doubtful == [ask] * bool(ask) and not s.words(), before
    s.add_word("Sarah")  # it's theirs already, so only the mishearing is new
    assert s.learn_correction("Ask Sara about it", "Ask Sarah about it") == ["Sarah"] and not s.doubtful


def test_words_used_often_are_learned_but_not_repeated_mistakes():
    s = Store(":memory:")
    s.add_word("Qwen")
    for _ in range(3):
        s.learn_use("Priyanka says Quen is slow today")
    got = {w["word"]: w["source"] for w in s.words()}
    assert got == {"Qwen": "you", "Priyanka": "used"}
    s.delete_word(next(w["id"] for w in s.words() if w["word"] == "Priyanka"))
    for _ in range(4):
        s.learn_use("Priyanka called")
    assert "Priyanka" not in {w["word"] for w in s.words()}, "deleted means deleted"


def kept(s):
    return [(w["word"], w["sounds"], w["source"]) for w in s.words()], {(r["heard"], r["typed"]): r["n"] for r in s.db.execute("SELECT * FROM confusions")}


def test_a_word_that_was_picked_up_in_other_capitals_becomes_the_one_they_add():
    for add in (lambda s: s.add_word("Kaspian"), lambda s: s.bring("Kaspian\n"), lambda s: s.change_word(s.add_word("X") or next(w["id"] for w in s.words() if w["word"] == "X"), "Kaspian", ""), lambda s: s.add_fix("caspyan", "Kaspian")):
        s = Store(":memory:")
        for _ in range(3):
            s.learn_use("I met kaspian at the station and we went home")
        assert [w["word"] for w in s.words()] == ["kaspian"]
        add(s)
        s.add_fix("caspyan", "Kaspian")
        assert s.learn_correction("then kaspien came", "then Kaspian came") == ["Kaspian"]
        assert [w["word"] for w in s.words()] == ["Kaspian"] and s.personal().fix("ask kaspian, caspyan and kaspien")[0] == "ask Kaspian, Kaspian and Kaspian"


def test_two_spellings_that_a_person_added_stay_two():
    s = Store(":memory:")
    s.add_word("US")
    s.add_word("us")
    s.add_fix("yoo ess", "US")
    assert [w["word"] for w in s.words()] == ["US", "us"] and s.personal().fix("The US gave us yoo ess dollars")[0] == "The US gave us US dollars"
    s.delete_word(next(w["id"] for w in s.words() if w["word"] == "us"))
    assert kept(s) == ([("US", "", "you")], {("yoo ess", "US"): 1})


def test_quickly_typed_small_letters_dont_change_a_word():
    s = Store(":memory:")
    s.add_word("Kyra")
    assert s.learn_correction("ask kira about it", "ask kyra about it") == ["Kyra"]
    assert kept(s) == ([("Kyra", "", "you")], {("kira", "Kyra"): 1})
    s = Store(":memory:")
    s.learn_correction("ask kira about it", "ask kyra about it")
    s.learn_correction("then kira went home", "then Kyra went home")
    assert kept(s) == ([("Kyra", "", "fixed")], {("kira", "Kyra"): 2}) and s.personal().fix("ask kira")[0] == "ask Kyra"
    s.delete_word(s.words()[0]["id"])
    assert kept(s) == ([], {}) and s.personal().fix("ask kira")[0] == "ask kira"


def test_two_forms_that_are_already_there_are_no_trouble():
    """From an earlier LibreWispr, or from another device."""
    s = Store(":memory:")
    s.db.executescript("INSERT INTO dictionary(word, source, uses) VALUES('ghostty', 'used', 9), ('GhosTTY', 'you', 1); INSERT INTO confusions VALUES('ghosty', 'ghostty', 2), ('gostee', 'GhosTTY', 1);")
    assert s.personal().fix("ghostty, ghosty and gostee")[0] == "GhosTTY, GhosTTY and GhosTTY"
    s.add_fix("ghosty", "GhosTTY")
    assert kept(s) == ([("GhosTTY", "", "you")], {("ghosty", "GhosTTY"): 3, ("gostee", "GhosTTY"): 1}) and s.words()[0]["uses"] == 10


def test_what_was_picked_up_doesnt_stand_in_the_way_of_what_they_say():
    from sotto import teach
    for add in (lambda s: s.add_word("Kyra", "Keera"), lambda s: s.add_word("Kyra"), lambda s: s.bring("heard,typed\nkeera,Kyra\n"), lambda s: teach.keep(s, "Kyra", "Keera")):
        s = Store(":memory:")
        s.add_word("Kiera")
        for _ in range(3):
            s.learn_use("I met Anoushka and Keyboardio at the station")
        s._learn_word("Keera", "used", 3)
        s.delete_word(next(w["id"] for w in s.words() if w["word"] == "Kiera"))
        add(s)
        assert {w["word"] for w in s.words()} == {"Kyra", "Anoushka", "Keyboardio"} and s.personal().fix("Ask Keera about it")[0] == "Ask Kyra about it"
    s = Store(":memory:")
    s.add_word("Keera")
    s.add_word("Kyra")
    assert {w["word"] for w in s.words()} == {"Keera", "Kyra"} and s.personal().fix("Ask Keera and Kyra")[0] == "Ask Keera and Kyra", "both are theirs"


def test_adding_a_word_again_forgets_nothing():
    s = Store(":memory:")
    s.add_word("Kyra", "keera, kaira")
    s.add_word("Kyra")
    assert kept(s)[0] == [("Kyra", "keera, kaira", "you")]
    s.bring("heard,typed\nKeera,Kyra\nkiera,Kyra\n")
    assert [x.lower() for x in s.words()[0]["sounds"].split(", ")] == ["keera", "kaira", "kiera"]
    s.add_word("Kyra", "kiera")
    assert kept(s)[0] == [("Kyra", "kiera", "you")], "what they write into the field counts"
    s.change_word(s.words()[0]["id"], "Kyra", "")
    assert kept(s)[0] == [("Kyra", "", "you")]


def test_deleted_means_deleted_in_every_alphabet():
    for word in ("Ömer", "Łukasz", "Élodie"):
        s = Store(":memory:")
        for n in range(2):
            for _ in range(3):
                s.learn_use(f"I met {word} at the station and we went home")
            assert [w["word"] for w in s.words()] == [word][n:]
            for w in s.words():
                s.delete_word(w["id"])
            s.db.execute("UPDATE ignored SET word=?", (word,))  # as an earlier LibreWispr wrote it
        s.add_word(word)
        assert [w["word"] for w in s.words()] == [word] and not s.db.execute("SELECT * FROM ignored").fetchall()


def test_a_word_has_no_control_characters():
    s = Store(":memory:")
    s.add_word("Grafana\x03")
    s.add_word("Maple\r\n Avenue\x1b")
    assert [w["word"] for w in s.words()] == ["Grafana", "Maple Avenue"] and s.personal().fix("look at grafana")[0] == "look at Grafana"


def test_a_deleted_word_is_gone_from_the_files_too(tmp_path):
    s = Store(tmp_path / "s.db")
    s.add_word("Xyloclinic")
    s.db.execute("PRAGMA secure_delete=ON")
    s.delete_word(s.words()[0]["id"])
    assert not any(b"Xyloclinic" in f.read_bytes() for f in tmp_path.iterdir())


def test_a_dictionary_from_0_1_is_upgraded(tmp_path):
    import sqlite3
    c = sqlite3.connect(tmp_path / "s.db")
    c.execute("CREATE TABLE dictionary(id INTEGER PRIMARY KEY, word TEXT NOT NULL UNIQUE, sounds TEXT NOT NULL DEFAULT '')")
    c.execute("INSERT INTO dictionary(word,sounds) VALUES('Cloudflare','cloud flair')")
    c.commit()
    c.close()
    assert Store(tmp_path / "s.db").personal().fix("the cloud flair tunnel")[0] == "the Cloudflare tunnel"


def test_a_closed_session_can_be_picked_up_again():
    s = Store(":memory:")
    for words, folder in (("Look at the parser", "/w/site"), ("Unrelated", ""), ("Now fix the tests", "/w/site"), ("Other project", "/w/site_two"), ("Ship it", "/w/site")):
        s.add(words, words, "ghostty", 2, 1, True, True, folder)
    s.db.execute("UPDATE history SET ts=ts-90000 WHERE id=1")  # yesterday: a session of its own
    got = s.sessions("/w/site")
    assert [[x["text"] for x in g["said"]] for g in got] == [["Now fix the tests", "Ship it"], ["Look at the parser"]]
    assert len(s.sessions()) == 3 and got[0]["name"] == "site"
    recap = s.recap(got[0])
    assert "1. (" in recap and recap.index("fix the tests") < recap.index("Ship it") and "Unrelated" not in recap


def test_the_sounds_are_soft():
    import numpy as np

    from sotto import sounds
    for style in ("felt", "drop", "wood"):
        for name in ("start", "stop"):
            x = sounds.render(style, name)
            power = np.abs(np.fft.rfft(x)) ** 2
            hz = np.fft.rfftfreq(len(x), 1 / 48000)
            assert (power * hz).sum() / power.sum() < 520, "low pitched"
            assert np.abs(x).max() < 0.1 and abs(x[0]) < 1e-3 and abs(x[-1]) < 1e-3 and len(x) < 0.45 * 48000, "quiet, short, no clicks"


def test_a_list_from_another_app_joins_what_is_there():
    s = Store(":memory:")
    s.add_word("Kubernetes", "cuban eighties")
    got = s.bring("cooper netties -> Kubernetes\nPriya\nbtw -> by the way")
    assert str(got) == "2 words and 1 snippet"
    assert [(w["word"], w["sounds"]) for w in s.words()] == [("Kubernetes", "cuban eighties, cooper netties"), ("Priya", "")]
    assert s.personal().fix("ask pria about cooper netties")[0] == "ask Priya about Kubernetes"
    s.bring("cooper netties -> Kubernetes\nPriya\nbtw -> by the way")
    assert len(s.words()) == 2 and s.words()[0]["sounds"] == "cuban eighties, cooper netties", "bringing it twice changes nothing"


def test_no_recording_gets_the_number_of_one_that_was_deleted(tmp_path):
    s = Store(tmp_path / "s.db")
    a, b = s.new_note(), s.new_note()
    s.delete_note(b)
    c = s.new_note()
    assert (a, b, c) == (1, 2, 3)
    s.db.execute("DELETE FROM notes")  # an earlier LibreWispr deletes like this, and then takes the next number itself
    s.db.execute("INSERT INTO notes(started) VALUES(5)")
    s.db.commit()
    s = Store(tmp_path / "s.db")
    assert [n["id"] for n in s.notes()] == [1] and s.new_note() == 4


def test_a_recording_is_named_after_what_it_is_about():
    from sotto.store import opening
    assert opening("Notes for the shed. We need two more sheets of plywood.") == ("Notes for the shed", "We need two more sheets of plywood.")
    assert opening("Okay, today is about sedimentary rock and how you can read it.") == ("Okay, today is about sedimentary rock and\u2026", "how you can read it.")
    assert opening("Okay. So what is a river? It's water.") == ("Okay. So what is a river?", "It's water.")  # one word is no name
    assert opening("Call the plumber") == ("Call the plumber", "") and opening("") == ("", "")
    s = Store(":memory:")
    said = "Okay, today is about sedimentary rock and how you can read a river's history from it."
    n = s.new_note()
    s.add_part(n, 0, 0, said, said)
    first = s.notes()[0]
    assert first["name"] == "Okay, today is about sedimentary rock and\u2026" and first["preview"].startswith("how you can read")
    s.set_note(n, written="Fast water carries big grains.\n\n### Reading a river's history (0:00)\n\n- Big grains need fast water.")
    assert s.notes()[0]["name"] == "Reading a river's history" and s.notes()[0]["preview"] == said
    s.set_note(n, title="Geology 3")
    assert s.notes()[0]["name"] == "Geology 3" and s.notes()[0]["preview"] == said


def test_what_was_deleted_is_in_no_file(tmp_path):
    """Neither in the database nor in the log beside it."""
    def anywhere(what):
        return sum(f.read_bytes().count(what.encode()) for f in tmp_path.iterdir() if f.is_file())
    s = Store(tmp_path / "sotto.db")
    s.add_snippet("my door", "Code 4711 Xylophon")
    s.delete_snippet(s.snippets()[0]["id"])
    assert anywhere("Xylophon") == 0
    s.add_night([Habit("Quabbel", "Quibbel", ("other",), 3)], [], [], 5, 9, 1, 0)
    s.add_word("Halloran")
    s.learn_use("The Zebulonic parts are here.")
    s.add("x", "The Zebulonic parts are here.", "", 3, 500, True, True)
    s.delete_habit("Quabbel", "Quibbel")
    s.forget_learned()  # what was deleted is remembered until then, or it would be learned again
    assert anywhere("Quabbel") == 0 and anywhere("Halloran")
    s.learn_use("The Zebulonic parts are here.")
    s.delete_history()
    assert anywhere("Zebulonic") == 0


CLIENT = "I told doctor Raghunathan that the mirtazapine for my depression and Ghostty is not working"


def left(s) -> str:
    """Every word that the database has, apart from the dictionary's own."""
    return str([tuple(r) for (t,) in s.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'said%'").fetchall() for r in s.db.execute(f"SELECT * FROM {t}")])


def test_with_the_history_off_no_word_is_written_down(tmp_path):
    s = Store(tmp_path / "sotto.db")
    s.saves(False)
    s.add_word("Ghostty")
    for _ in range(4):
        assert s.add(CLIENT, CLIENT, "Slack", 9, 300, True, keep=False) == 0
        s.learn_use(CLIENT)
    s.refuse("raghu", "Raghunathan")
    assert s.refused("Raghu", "Raghunathan"), "it isn't asked again until LibreWispr ends"
    assert [(w["word"], w["uses"]) for w in s.words()] == [("Ghostty", 4)], "how often their own words are used helps to spell them right, and tells nothing"
    assert not any(w in left(s) for w in ("aghu", "irtazapine", "depression", "doctor"))
    assert not any(b"mirtazapine" in f.read_bytes() or b"depression" in f.read_bytes() for f in tmp_path.iterdir())
    s.saves(True)
    s.learn_use(CLIENT)
    assert "Raghunathan" in left(s) and "depression" in left(s)


def test_words_go_with_the_history(tmp_path):
    """When it's switched off or deleted, and when the learned words are."""
    for gone in (lambda s: s.saves(False), lambda s: s.delete_history(), lambda s: s.forget_learned() or s.delete_history()):
        s = Store(tmp_path / f"{time.monotonic_ns()}.db")
        s.saves(True)
        s.add_word("Ghostty")
        s.add(CLIENT, CLIENT, "Slack", 9, 300, True, keep=True)
        s.learn_use(CLIENT)
        s.refuse("raghu", "Raghunathan")
        assert "irtazapine" in str(s._all("SELECT * FROM seen")) and "depression" in s._all("SELECT near FROM dictionary")[0]["near"] and s.refused("raghu", "Raghunathan")
        gone(s)
        assert not s._all("SELECT * FROM seen") and not s._all("SELECT * FROM refused") and s._all("SELECT word, near FROM dictionary") == [{"word": "Ghostty", "near": "{}"}]
        assert not s.personal().terms[0].near
    s = Store(tmp_path / "learned.db")
    s.add_word("Ghostty")
    s.learn_use(CLIENT)
    s.forget_learned()
    assert "depression" not in left(s), "what was next to a word of their own was learned, too"


def test_a_deleted_dictation_takes_its_words_along():
    s = Store(":memory:")
    s.add_word("Ghostty")
    other = "Doctor Wojciechowski says that Ghostty is a program"

    def say(said, times=1):
        ids = []
        for _ in range(times):
            ids.append(s.add(said, said, "", 5, 300, True, keep=True))
            s.learn_use(said)
        return ids
    first, again, last = *say(CLIENT, 2), *say(other)
    s.delete_history(first)
    assert s._all("SELECT n FROM seen WHERE word='mirtazapine'") == [{"n": 1}] and "depression" in left(s), "it was said twice"
    s.refuse("raghunathan", "Raghu Nathan")
    s.delete_history(again)
    assert not any(w in left(s) for w in ("aghu", "irtazapine", "depression")) and "Wojciechowski" in left(s) and "program" in s._all("SELECT near FROM dictionary")[0]["near"]
    # so do those that are too old, and those of a recording
    note = s.new_note()
    s.add_part(note, 0, 0, "Mister Kowalczyk explains Ghostty and the embezzlement", "Mister Kowalczyk explains Ghostty and the embezzlement")
    s.learn_use("Mister Kowalczyk explains Ghostty and the embezzlement")
    s.db.execute("UPDATE history SET ts=1")
    s.prune(1)
    assert "Wojciechowski" not in left(s) and "program" not in left(s) and "Kowalczyk" in left(s)
    s.delete_note(note)
    assert "Kowalczyk" not in left(s) and s._all("SELECT near FROM dictionary") == [{"near": "{}"}]
    # many at once
    say(CLIENT, 310)
    s.db.execute("UPDATE history SET ts=1")
    say(other)
    s.prune(1)
    assert {r["word"] for r in s._all("SELECT word FROM seen")} == {"Ghostty", "Wojciechowski"} and "depression" not in left(s) and "program" in left(s)
    assert "mirtazapine" in {w["word"] for w in s.words()}, "it was said so often that it's in the dictionary, and can be seen and deleted there"


def test_a_no_to_a_word_holds_as_long_as_somebody_says_it(tmp_path):
    s = Store(tmp_path / "sotto.db")
    drove, called, again = (s.add(t, t, "", 2, 300, True, keep=True) for t in ("We drove to Saratoga", "Sara called", "Then Sara's brother called, and Sara laughed"))
    s.refuse("Sara", "Sarah")
    s.delete_history(drove)
    assert s.refused("Sara", "Sarah"), "that's another word"
    s.delete_history(called)
    assert s.refused("Sara", "Sarah"), "it's still in the other one"
    note = s.new_note()
    s.add_part(note, 0, 0, "x", "Sara explains it")
    s.delete_history(again)
    assert s.refused("Sara", "Sarah"), "and in a recording"
    s.delete_note(note)
    assert not s.refused("Sara", "Sarah") and not any(b"Sarah" in f.read_bytes() for f in tmp_path.iterdir())


def test_deleting_much_doesnt_read_through_all_the_rest(monkeypatch):
    """With 50,000 dictations that took 0.7 s, and the window stood still."""
    s = Store(":memory:")
    s.add_word("Ghostty")
    note = s.new_note()
    for n in range(500):
        s.add_part(note, n, n, CLIENT, CLIENT)
        s.add(CLIENT, CLIENT, "", 5, 300, True, keep=True)
        s.learn_use(CLIENT)
        s.learn_use(CLIENT)
    read = []
    s.db.set_trace_callback(lambda q: read.append(q) if q.startswith("SELECT raw") and "WHERE" not in q else None)
    s.delete_note(note)
    assert not read and {r["word"]: r["n"] for r in s._all("SELECT * FROM seen")}["mirtazapine"] == 500 and s.personal().terms[0].near["depression"] == 500
    s.db.execute("UPDATE history SET ts=1")
    s.prune(1)
    assert not read and not s._all("SELECT * FROM seen") and s._all("SELECT near FROM dictionary WHERE word='Ghostty'") == [{"near": "{}"}]


def test_what_older_versions_wrote_down_with_the_history_off_is_cleaned_up_once(tmp_path):
    def older(name, kept):
        s = Store(tmp_path / name)
        for word, source in (("Ghostty", "you"), ("Kyra", "fixed"), ("SilverBullet", "notes"), ("Raghunathan", "used"), ("Przybylski", "used")):
            s.db.execute("INSERT INTO dictionary(word, source, near) VALUES(?,?,?)", (word, source, '{"depression": 3, "ketamine": 1}'))
        s.db.executemany("INSERT INTO seen VALUES(?,?)", [("Raghunathan", 3), ("mirtazapine", 1)])
        if kept:
            s.add("Raghunathan has a depression", "Raghunathan has a depression", "", 5, 300, True, keep=True)
        s.db.commit()
        assert s.db.execute("PRAGMA user_version").fetchone()[0] == 0
        return s
    everything = ["Ghostty", "Kyra", "Przybylski", "Raghunathan", "SilverBullet"]
    s = older("off.db", False)
    s.saves(False)
    assert not s._all("SELECT * FROM seen") and "depression" not in left(s)
    assert not any(b"mirtazapine" in f.read_bytes() or b"ketamine" in f.read_bytes() for f in tmp_path.iterdir())
    assert [w["word"] for w in s.words()] == everything, "words in the dictionary can be seen there, and somebody may rely on them, also on those that were picked up"
    s = older("on.db", True)
    s.saves(True)  # in the background
    end = time.monotonic() + 10
    while not s.db.execute("PRAGMA user_version").fetchone()[0] and time.monotonic() < end:
        time.sleep(0.01)
    assert [w["word"] for w in s.words()] == everything and s._all("SELECT word FROM seen") == [{"word": "Raghunathan"}] and "ketamine" not in left(s) and "depression" in left(s), "only what was deleted since then is gone"
    for on in (True, False, False, True):
        s.saves(on)
    assert [w["word"] for w in s.words()] == everything


def test_tidying_up_doesnt_undo_a_switch(tmp_path, monkeypatch):
    """The history is switched off while the words of the older version are still being looked through."""
    s = Store(tmp_path / "sotto.db")
    s.learn_use(CLIENT)
    later = []
    monkeypatch.setattr("sotto.store.threading.Thread", lambda target, args, daemon: later.append(lambda: target(*args)) or type("T", (), {"start": lambda self: None})())
    s.saves(True)
    s.saves(False)
    later[0]()
    assert s.db.execute("PRAGMA user_version").fetchone()[0] == 2

def test_the_window_tells_the_database_when_the_history_is_switched_off(window):
    w = window(history=False)
    w.store.learn_use(CLIENT)
    assert not w.store._all("SELECT * FROM seen")
    w.hub.set("history", True)
    w.store.learn_use(CLIENT)
    assert w.store._all("SELECT * FROM seen")
    w.hub.set("history", False)
    assert not w.store._all("SELECT * FROM seen")


def test_somebody_who_reads_doesnt_hold_up_deleting(tmp_path):
    s = Store(tmp_path / "sotto.db")
    s.add_snippet("my door", "Code 4711")
    reader = Store(tmp_path / "sotto.db").db
    reader.execute("BEGIN")
    reader.execute("SELECT * FROM snippets").fetchall()
    begun = time.monotonic()
    s.delete_snippet(1)
    assert time.monotonic() - begun < 2 and not memory.wiped  # it was 5 s
    reader.execute("COMMIT")
    memory.wipe(s.db)
    assert memory.wiped and s.db.execute("PRAGMA busy_timeout").fetchone()[0] == 5000


def test_the_data_folder_may_move(tmp_path):
    """To a computer where the user has another name, or from Windows."""
    s = Store(":memory:")
    for f in ("untranscribed/1.wav", "untranscribed/2.wav", "recordings/3/slide-1.png"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_bytes(b"x")
    s.add_failed("", 1, "The server was away", "/home/sam/.local/share/sotto/untranscribed/1.wav")
    s.add_failed("", 1, "The server was away", r"C:\Users\Sam\AppData\Local\Sotto\untranscribed\2.wav")
    s.add_failed("", 1, "The server was away", "/home/sam/.local/share/sotto/untranscribed/gone.wav")
    s.set_slide(s.new_note(), 1, 4.0, "/home/sam/.local/share/sotto/recordings/3/slide-1.png")
    s.come_home(tmp_path)
    assert s.kept_audio() == {str(tmp_path / "untranscribed/1.wav"), str(tmp_path / "untranscribed/2.wav"), "/home/sam/.local/share/sotto/untranscribed/gone.wav"}
    assert s.slides(1)[0]["picture"] == str(tmp_path / "recordings/3/slide-1.png")


def test_a_damaged_database_isnt_kept_open(tmp_path, monkeypatch):
    """Windows moves no file that is open, so it couldn't be put aside."""
    closed, connect = [], sqlite3.connect

    class Seen(sqlite3.Connection):
        def close(self):
            closed.append(1)
            super().close()
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: connect(*a, **{**k, "factory": Seen}))
    (tmp_path / "x.db").write_bytes(b"This is no database at all. " * 400)
    with pytest.raises(sqlite3.DatabaseError):
        Store(tmp_path / "x.db")
    assert closed


def test_the_snippets_of_an_earlier_version_are_letters_until_somebody_says_otherwise(tmp_path):
    """So there they go in every program as they did in 0.9.3, whatever signs are in them."""
    with contextlib.closing(sqlite3.connect(tmp_path / "x.db")) as old:
        old.execute("CREATE TABLE snippets(id INTEGER PRIMARY KEY, trigger TEXT NOT NULL UNIQUE, text TEXT NOT NULL)")
        old.execute("INSERT INTO snippets(trigger, text) VALUES('role', '**Role:** be *brief*')")
        old.commit()
    s = Store(tmp_path / "x.db")
    s.add_snippet("mine", "**Sam**")
    s.add_snippet("calendar", "https://cal.example.com/sam")
    how = lambda: {x["trigger"]: x["formatted"] for x in s.snippets()}  # noqa: E731
    assert how() == {"role": None, "mine": 1, "calendar": 1}
    s = Store(tmp_path / "x.db")
    with s.db:  # somebody goes back to 0.9.3 for a while
        s.db.execute("INSERT INTO snippets(trigger,text) VALUES('new', '*x*') ON CONFLICT(trigger) DO UPDATE SET text=excluded.text")
    assert how() == {"role": None, "mine": 1, "calendar": 1, "new": None}
    s.change_snippet(s.snippets()[-1]["id"], "role", "**Role:** be *brief*", True)
    assert how()["role"] == 1
