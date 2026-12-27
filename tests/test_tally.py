"""The numbers behind the one on Home: right, only from the history that is there, and never in the way."""
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta

import pytest
from PySide6.QtCore import QObject, QPoint, Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest

from sotto import tally
from sotto.store import Store, spoken

DAY = 86400


@pytest.fixture
def said(tmp_path):
    """A history to put things into: say(days ago, what was heard, what was written, ...), and look() at the numbers."""
    s = Store(tmp_path / "sotto.db")

    def say(ago, raw, text=None, app="Slack", seconds=30.0, wait=600, **more):
        n = s.add(raw, raw if text is None else text, app, seconds, wait, True, True, kind=more.pop("kind", "other"), plain=more.pop("plain", raw))
        noon = datetime.combine(date.today() - timedelta(ago), datetime.min.time()).timestamp() + 12 * 3600
        with s.db:
            s.db.execute("UPDATE history SET ts=? WHERE id=?", (noon, n))
        return n
    s.say, s.look = say, lambda **more: tally.work_out(str(tmp_path / "sotto.db"), **more)
    yield s
    s.db.close()


def test_words_are_those_that_were_said():
    assert spoken("um hello there", "Hello there.") == 2
    assert spoken("my signature", "Best regards,\nSam Miller\nMiller & Sons, 12 Elm Street") == 2, "a snippet isn't talking"
    assert spoken("twenty five percent", "25%") == 1
    assert spoken("今日は天気がいい", "今日は、天気がいい。") == 8 and spoken("so 今日は", "So 今日は!") == 4, "without spaces, letters count"


def test_days_programs_and_speed(said):
    said.say(0, "one two three", app="ghostty")
    said.say(0, "four five", app="org.gnome.TextEditor")
    said.say(3, "six seven eight nine", app="ghostty", seconds=60)
    said.say(3, "ten", app="", seconds=60)
    v = said.look()
    assert (v["words"], v["dictations"]) == (10, 4) and len(v["days"]) == 14
    assert [d["words"] for d in v["days"]] == [0] * 10 + [5, 0, 0, 5] and v["days"][-1]["day"] == "Today" and v["days"][-4]["count"] == 2
    assert v["places"] == [{"name": "Ghostty", "words": 7}, {"name": "TextEditor", "words": 2}] and v["elsewhere"] == 1
    assert v["speech"] == 3 and v["waiting"] == pytest.approx(0.04)


def test_time_is_compared_honestly():
    c = tally.compared(5200, 40, 5, 52)
    assert (c["speed"], c["typed"], c["said"], c["less"], c["sooner"]) == (130, "1\u00a0h\u00a040\u00a0min", "45\u00a0min", "55\u00a0min", True)
    slow = tally.compared(100, 4, 0, 50)
    assert not slow["sooner"] and slow["less"] == "2\u00a0min", "it can also take longer, and then that is what it says"
    assert tally.compared(20, 0.5, 0, 50) == {"speed": 0}, "nobody can tell from half a minute"


def test_only_what_is_there_counts(said):
    keep, gone = said.say(1, "this one stays"), said.say(2, "this one goes away")
    said.add_failed("Slack", 20, "The server was away", "/nowhere.wav")
    said.add("make it shorter", "A text of ten words that a model wrote for them.", "Slack", 0, 900, True, True, kind="other")  # with a key, and nobody said anything
    note = said.new_note("talk")
    said.add_part(note, 0, 0, "a long recording", "A long recording.")
    assert said.look()["words"] == said.words_said() == 7
    said.delete_history(gone)
    assert said.look()["words"] == said.words_said() == 3 and said.look()["dictations"] == 1
    said.delete_history(keep)
    v = said.look()
    assert v["words"] == 0 and v["places"] == [] and tally.compared(v["spoken"], v["speech"], v["waiting"], 52) == {"speed": 0}


def test_without_a_history_nothing_is_counted(tmp_path):
    path = tmp_path / "sotto.db"
    s = Store(path)
    before = [tuple(r) for t in ("history", "dictionary", "confusions", "seen") for r in s.db.execute(f"SELECT * FROM {t}")]
    assert s.add("a secret", "A secret.", "Slack", 5, 500, True, keep=False) == 0
    assert before == [] and all(not s.db.execute(f"SELECT COUNT(*) FROM {r['name']}").fetchone()[0] for r in s.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'said%' AND name<>'memory'").fetchall())
    s.db.close()


def test_what_0_9_counted_behind_their_back_is_gone(tmp_path):
    path = tmp_path / "sotto.db"
    Store(path).db.close()
    with sqlite3.connect(path) as old:
        old.execute("CREATE TABLE daily(day TEXT PRIMARY KEY, words INTEGER NOT NULL, speech_s REAL NOT NULL, count INTEGER NOT NULL)")
        old.execute("INSERT INTO daily VALUES('2026-01-02', 424242, 60, 1)")
    old.close()
    s = Store(path)
    assert s.words_said() == 0 and not s.db.execute("SELECT 1 FROM sqlite_master WHERE name='daily'").fetchone()
    s.db.close()


def test_a_short_memory_says_so(said):
    said.say(2, "one two")
    v = said.look(keep_days=7)
    assert len(v["days"]) == 8, "nobody knows what was on the days before"
    said.say(400, "long ago")
    assert len(said.look()["days"]) == tally.DAYS and said.look()["since"].endswith(str((date.today() - timedelta(400)).year))
    assert [tally.span(n) for n in (0, 1, 7, 30, 365)] == ["", "the last day", "the last week", "the last 30 days", "the last year"]


def test_what_it_puts_right(said):
    said.add_word("Kubernetes", "cooper netties, cube ernetes")
    said.add_word("Claude Code")
    said.learn_fix("cloud code", "Claude Code")
    said.add_word("follow-up")
    for _ in range(3):
        said.say(0, "restart cooper netties now", "Restart Kubernetes now.")
    said.say(0, "ask cloud code", "Ask Claude Code.")
    said.say(0, "ask claude code", "Ask Claude Code.")            # heard right
    said.say(0, "a follow up on it", "A follow-up on it.")        # no other word
    said.say(0, "my tools", "Kubernetes, Claude Code and " + "more " * 9)  # a snippet
    said.say(0, "add the name", "Kubernetes", plain="")           # editing by voice
    n = said.say(0, "restart it", "Restart it.")
    said.edit_history(n, "Restart Kubernetes.", learn=False)      # they did that themselves
    assert said.look()["right"] == [{"word": "Kubernetes", "times": 3, "heard": "cooper netties"}, {"word": "Claude Code", "times": 1, "heard": "cloud code"}]
    assert said.look()["learned"]["you"] == 3


@pytest.mark.parametrize("name, called", [("ghostty", "Ghostty"), ("com.mitchellh.ghostty", "Ghostty"), ("org.gnome.TextEditor", "TextEditor"), ("Google-chrome", "Chrome"), ("WINWORD", "Word"), ("iTerm2", "iTerm2"),
                                          ("Gnome-terminal", "Gnome terminal"), ("TextEdit", "TextEdit"), ("sotto", "LibreWispr"), ("", "")])
def test_programs_have_the_names_that_people_know(name, called):
    assert tally.program(name) == called


def test_a_hundred_thousand_dictations_hold_nobody_up(tmp_path):
    s, now = Store(tmp_path / "sotto.db"), time.time()
    for i in range(300):
        s.add_word(f"Zor{i}ix", f"zorra {i}")
    line = "so i looked at the table saw and the blade was completely dull and zorra {} said a new one comes on friday"
    with s.db:
        s.db.executemany("INSERT INTO history(ts,raw,text,app,words,speech_s,latency_ms,kind,plain) VALUES(?,?,?,?,20,9,600,'other','x')",
                         ((now - i * 300, line.format(i % 300), line.format("").replace("zorra ", f"Zor{i % 300}ix") if i % 9 == 0 else line.format(i % 300), ("ghostty", "Slack", "firefox")[i % 3]) for i in range(100_000)))
    begun = time.perf_counter()
    assert s.words_said() == 2_000_000 and time.perf_counter() - begun < 0.1, "the window waits for this one"
    waits, done = [], threading.Event()
    threading.Thread(target=lambda: (tally.work_out(str(tmp_path / "sotto.db")), done.set())).start()
    begun = time.perf_counter()
    while not done.is_set():  # somebody who dictates or scrolls meanwhile
        at = time.perf_counter()
        time.sleep(0.002)
        waits.append(time.perf_counter() - at)
    assert time.perf_counter() - begun < 20 and sorted(waits)[int(len(waits) * 0.9)] < 0.05
    s.db.close()


# --- in the window --------------------------------------------------------------------------------------------

def opened(w):
    w.hub.dataChanged.emit()
    w.wait()
    count = w.win.findChild(QObject, "count")
    at = count.mapToScene(QPoint(5, 5)).toPoint()
    QTest.mouseClick(w.win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
    assert w.wait(lambda: "words" in w.hub.tally.view, 5)
    w.wait()
    return w.win.findChild(QObject, "numbersPage")


def test_the_number_on_home_opens_them(window):
    w = window()
    assert not w.win.findChild(QObject, "count").isVisible(), "there's nothing to count yet"
    for _ in range(9):
        w.store.add("so this is what somebody says", "So this is what somebody says.", "Slack", 20, 500, True, True)
    page = opened(w)
    assert page and w.find("54") and w.find("words said") and w.find("18"), "nine times six words in three minutes"
    w.press(Qt.Key.Key_Escape)
    assert not w.win.findChild(QObject, "numbersPage") and w.win.isVisible() and w.hub.tally._found is None, "one step back, and nothing of it stays"
    w.win.findChild(QObject, "count").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    w.press(Qt.Key.Key_Return)
    assert w.win.findChild(QObject, "numbersPage")
    w.press(Qt.Key.Key_3, Qt.KeyboardModifier.ControlModifier)
    assert w.win.property("page") == 2 and not w.win.findChild(QObject, "numbersPage") and w.complaints == []


def test_days_can_be_read_with_the_keyboard(window):
    w = window()
    for ago in (0, 1, 5):
        n = w.store.add("one two three", "One two three.", "Slack", 30, 500, True, True)
        w.store.db.execute("UPDATE history SET ts=ts-? WHERE id=?", (ago * DAY, n))
    w.store.db.commit()
    days = opened(w).findChild(QObject, "days")
    assert days.property("told") == "Today: 3 words in 1 dictation"
    days.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    w.press(Qt.Key.Key_Left)
    assert days.property("told").endswith(": 3 words in 1 dictation") and "Today" not in days.property("told")
    w.press(Qt.Key.Key_Left)
    assert days.property("told").endswith(": 0 words")
    w.press(Qt.Key.Key_Home)
    assert days.property("picked") == 0
    w.press(Qt.Key.Key_End)
    assert days.property("told").startswith("Today")


def test_a_screen_reader_hears_what_is_drawn(window):
    QAccessible.setActive(True)
    w = window()
    w.store.add_word("Kubernetes", "cooper netties")
    for _ in range(4):
        w.store.add("restart cooper netties now please", "Restart Kubernetes now, please.", "ghostty", 20, 500, True, True, kind="prompts", plain="x")
    page = opened(w)
    names = {n for c in w.items(page) if (i := QAccessible.queryAccessibleInterface(c)) and (n := i.text(QAccessible.Text.Name))}
    assert {"Words a day. Today: 16 words in 4 dictations", "You, talking: 12 words a minute", "Ghostty: 16", "Kubernetes: in 4 dictations. Heard as \u201ccooper netties\u201d", "How many words a minute you type", "Back"} <= names
    assert all(QAccessible.queryAccessibleInterface(c).text(QAccessible.Text.Name) for c in w.items(page) if c.activeFocusOnTab() and c.isEnabled())


def test_ones_own_typing_speed(window):
    w = window()
    w.store.add("word " * 104, "word " * 104, "Slack", 60, 0, True, True)
    page = opened(w)
    assert w.hub.tally.typing == 52 and w.hub.tally.view["less"] == "1\u00a0min" and w.find("The average, typing")
    field = page.findChild(QObject, "typing")
    field.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    w.type("26")
    w.press(Qt.Key.Key_Return)
    assert w.config["typing_speed"] == 26 and w.hub.tally.view["less"] == "3\u00a0min" and w.find("You, typing")
    for _ in range(2):
        w.press(Qt.Key.Key_Backspace)
    w.press(Qt.Key.Key_Return)
    assert w.config["typing_speed"] == 0 and w.hub.tally.typing == 52


def test_deleting_shows_at_once_and_a_short_history_says_what_it_covers(window):
    w = window(keep_days=7)
    w.store.add("one two", "One two.", "Slack", 90, 500, True, True)
    w.store.add("three", "Three.", "Slack", 90, 500, True, True)
    w.hub.dataChanged.emit()
    w.wait()
    assert w.win.findChild(QObject, "count").property("text") == "3 words said in the last week"
    opened(w)
    assert w.hub.tally.view["words"] == 3 and any("of the last week. What is older gets deleted" in str(c.property("text")) for c in w.items())
    w.hub.clearHistory()
    assert w.wait(lambda: w.hub.tally.view.get("words") == 0, 4) and any("There's nothing in your history to count." in str(c.property("text")) for c in w.items())
    assert w.complaints == []


def test_it_isnt_read_on_the_windows_thread(window, monkeypatch):
    w, on = window(), []
    real = tally.work_out
    monkeypatch.setattr(tally, "work_out", lambda *a: (on.append(threading.current_thread().name), real(*a))[1])
    w.store.add("one two", "One two.", "Slack", 90, 500, True, True)
    opened(w)
    assert on and set(on) == {"sotto-tally"}
    before = len(on)
    w.press(Qt.Key.Key_Escape)
    w.hub.dataChanged.emit()
    w.wait(seconds=1)
    assert len(on) == before, "nobody is looking"


def test_a_history_that_cant_be_read_is_no_disaster(window, monkeypatch):
    w = window()
    w.store.add("one two", "One two.", "Slack", 90, 500, True, True)

    def broken(*a):
        raise sqlite3.DatabaseError("malformed")
    monkeypatch.setattr(tally, "work_out", broken)
    w.win.setProperty("counting", True)
    assert w.wait(lambda: w.find("LibreWispr can't read your history right now. Long recordings aren't in it.") or "trouble" in w.hub.tally.view, 3)
    assert w.complaints == []
