"""Capture: what kind of window it is, which one is meant, what to call it, and what happens when something is unclear."""
import time
from datetime import datetime

import numpy as np
import pytest

from sotto import capture, playing
from sotto.capture import call_app, file_name, in_call, kind_of, label, pick, still, successor

CALLS = [("zoom", "Zoom Meeting"), ("Zoom", "Zoom Meeting 40-Minutes"), ("zoom.us", "Zoom Meeting"), ("ms-teams", "Weekly sync | Microsoft Teams"), ("Google-chrome", "Meet - abc-defg-hij - Google Chrome"),
         ("firefox", "Meet – Stand-up — Mozilla Firefox"), ("Slack", "Huddle: #general - Acme - Slack"), ("chrome", "Weekly sync | Microsoft Teams - Google Chrome"), ("webex", "Ana's meeting"),
         ("firefox", "(2) Meet – abc-defg-hij — Mozilla Firefox"), ("python3", "Lecture 7 - Zoom Meeting"), ("chrome", "Stand-up | Jitsi Meet - Google Chrome")]
LECTURES = [("firefox", "How to host a Zoom Meeting - YouTube — Mozilla Firefox"), ("Google-chrome", "Lecture 7: CPU scheduling - YouTube - Google Chrome"), ("mpv", "lecture.mp4 - mpv"), ("zoom", "Zoom Webinar"),
            ("vlc", "Meeting of minds.mkv - VLC media player"), ("chrome", "Meeting notes - Google Docs - Google Chrome"), ("Code", "zoom.py - project - Visual Studio Code"), ("firefox", "Where shall we meet? — Mozilla Firefox")]


def test_meeting_or_lecture():
    assert [w for w in CALLS if kind_of(*w) != "meeting"] == [] and [w for w in LECTURES if kind_of(*w) != "lecture"] == []


def test_a_page_that_mentions_a_call_service_is_taken_for_a_call():
    """Zoom in a browser called its page "Launch Meeting - Zoom" or by the name of the meeting. Its notes were those of a lecture, and had nothing that the user said."""
    for title in ("Launch Meeting - Zoom", "Weekly sync - Zoom", "Weekly sync | Zoom", "Sam Miller's Zoom Meeting", "Personal Meeting Room - Zoom", "Zoom Workplace", "Stand-up | Jitsi", "Webex Meetings", "Google Meet: Weekly sync"):
        for app, end in (("librewolf", " — LibreWolf"), ("Google-chrome", " - Google Chrome"), ("crx_abcdefgh", "")):
            assert kind_of(app, title + end) == "meeting", (app, title)
    for app, title in (("librewolf", "Zoom Webinar: Rivers — LibreWolf"), ("firefox", "Zoom in 5 minutes - YouTube — Mozilla Firefox"), ("Code", "zoom.py - project - Visual Studio Code"), ("mpv", "zoom.mp4 - mpv"), ("firefox", "Inbox - Mail — Mozilla Firefox")):
        assert kind_of(app, title) == "lecture", title


def test_a_call_or_only_its_app():
    assert [w for w in CALLS if not in_call(*w)] == []
    for w in (("zoom", "Zoom Workplace"), ("ms-teams", "Calendar | Microsoft Teams"), ("ms-teams", "Chat | Ana | Microsoft Teams"), ("Slack", "general (Channel) - Acme - Slack"), ("firefox", "Meet — Mozilla Firefox")):
        assert not in_call(*w), w
    assert call_app("Slack", "general - Acme - Slack") == "Slack"


LECTURE = "Lecture 7: CPU scheduling - YouTube — Mozilla Firefox"
SAME = [(LECTURE, "(3) Lecture 7: CPU scheduling - YouTube — Mozilla Firefox"), (LECTURE, "▶ Lecture 7: CPU scheduling - YouTube — Mozilla Firefox"), (LECTURE, "🔇 (12) Lecture 7: CPU scheduling - YouTube — Mozilla Firefox"),
        (LECTURE, "Lecture 8: Memory - YouTube — Mozilla Firefox"), (LECTURE, "Lecture 7: CPU scheduling — Mozilla Firefox"), ("(1) Lecture 7: CPU scheduling - YouTube - Google Chrome", "Lecture 7: CPU scheduling - YouTube - Google Chrome"),
        ("Scheduling – Slide 3 of 40 - Google Chrome", "Scheduling – Slide 4 of 40 - Google Chrome"), ("Slide 3/40", "Slide 4/40"), ("3. Round robin | Operating systems - Chromium", "4. Shortest job first | Operating systems - Chromium"),
        ("Chapter 2: Round robin", "Chapter 3: Priorities"), ("Vectors | Chapter 1, Linear algebra - YouTube - Google Chrome", "Matrices | Chapter 3, Linear algebra - YouTube - Google Chrome"), ("Round robin - YouTube - Google Chrome", "LIVE - Round robin - YouTube - Google Chrome"),
        ("Lecture 7: CPU scheduling - YouTube - Personal - Microsoft​ Edge", "Lecture 7: CPU scheduling - YouTube and 3 more pages - Personal - Microsoft​ Edge"), ("第7讲：CPU调度 - 哔哩哔哩", "第8讲：内存 - 哔哩哔哩"), ("", "")]
OTHER = [(LECTURE, t + " — Mozilla Firefox") for t in ("Inbox (8) - me@example.org - Mail", "(2) WhatsApp", "My bank", "YouTube", "Watch later - YouTube", "New Tab", "My lecture notes and other things", "")]
OTHER += [("Round robin - Google Docs - Google Chrome", "My notice - Google Docs - Google Chrome"), ("Week 7 | Moodle - Google Chrome", "Messages | Moodle - Google Chrome"), ("YouTube - Google Chrome", "Watch later - YouTube - Google Chrome"),
          ("Round robin - YouTube - Personal - Microsoft​ Edge", "Watch later - YouTube and 1 more page - Personal - Microsoft​ Edge"), ("Round robin - YouTube - Personal - Microsoft​ Edge", "Watch later - YouTube - Personal - Microsoft​ Edge"),
          ("Lecture 3 | State University Of Example - Google Chrome", "Exam results | State University Of Example - Google Chrome"), ("Lecture 3 | CS 162 | Canvas - Google Chrome", "Grades | CS 162 | Canvas - Google Chrome"),
          ("CS 162: Lecture 3 | Canvas - Google Chrome", "CS 162: Grades | Canvas - Google Chrome"), ("", "My bank — Mozilla Firefox"), ("CPU scheduling.pdf", "Payslip.pdf")]


def test_another_tab_is_another_page():
    assert [w for w in SAME if not still("firefox", *w)] == [] and [w for w in OTHER if still("firefox", *w)] == []
    assert still("mpv", "intro.mp4 - mpv", "graphs.mp4 - mpv") and still("Windows Media Player", "One", "Two") and not still("okular", "CPU scheduling.pdf", "Payslip.pdf"), "a player shows nothing but films"


def test_a_call_stays_one_whatever_it_calls_itself():
    meet, teams = "Meet - abc-defg-hij - Google Chrome", "Weekly sync | Microsoft Teams"
    for app, start, now in (("chrome", meet, "(2) Meet - abc-defg-hij - Google Chrome"), ("chrome", meet, "Ana is presenting - Meet - abc-defg-hij - Google Chrome"), ("chrome", teams, "(1) Weekly sync | Microsoft Teams - Google Chrome"),
                            ("zoom", "Zoom Meeting", "Zoom Meeting 40-Minutes"), ("zoom", "Zoom Meeting", "Ana's screen"), ("webex", "Ana's meeting", "Webex"), ("firefox", "Room 5 - BigBlueButton", "(1) Room 5 - BigBlueButton")):
        assert still(app, start, now), (start, now)
    pages = ("Chat | Ana", "Calendar", "Kalender", "Aktivität", "Calendrier", "Actividad", "チャット | Ana")  # nobody can know them all
    for app, start, now in (("chrome", meet, "Inbox (8) - me@example.org - Mail - Google Chrome"), ("chrome", meet, "Meet - Google Chrome"), *((app, teams, f"{page} | Microsoft Teams") for app in ("ms-teams", "chrome") for page in pages),
                            ("Slack", "Huddle: #general - Acme - Slack", "Ana (DM) - Acme - Slack"), ("firefox", "Stand-up | Jitsi Meet — Mozilla Firefox", "How to use Jitsi Meet - YouTube — Mozilla Firefox")):
        assert not still(app, start, now), (start, now)


def test_names():
    assert label("firefox", "Lecture 7: CPU scheduling - YouTube — Mozilla Firefox") == "Lecture 7: CPU scheduling"
    assert label("zoom", "Zoom Meeting") == "Zoom" and label("mpv", "") == "mpv" and len(label("mpv", "a very long name " * 9)) <= 34
    when = datetime(2026, 12, 23, 14, 5)
    assert file_name("firefox", "(3) Lecture 7: CPU / scheduling - YouTube — Mozilla Firefox", "lecture", when) == "2026-12-23 14.05 Lecture 7 CPU scheduling.md"
    assert file_name("zoom", "Zoom Meeting", "meeting", when) == "2026-12-23 14.05 Zoom call.md"
    assert file_name("", "", "lecture", when) == "2026-12-23 14.05 Lecture.md"


def window(i, app, title, **more):
    return {"id": i, "app": app, "title": title, "pid": i, **more}


def test_which_window_is_meant():
    a, b = window(1, "firefox", "A film"), window(2, "mpv", "Another")
    assert pick(1, [a, b]) is a and pick(2, [a, b]) is b
    assert pick(0, [a, b]) is None and pick(9, [a, b]) is None, "the desktop or LibreWispr is in front: ask"
    assert pick(0, [a]) is a, "there is only one"
    home, call = window(3, "zoom", "Zoom Workplace"), window(4, "zoom", "Zoom Meeting")
    assert pick(3, [home, a, call]) is call and pick(3, [home, a]) is home


def test_a_window_that_closed():
    call, full = window(4, "zoom", "Zoom Meeting"), window(5, "zoom", "Zoom Meeting")
    assert successor(call, [window(3, "zoom", "Zoom Workplace"), full]) is full, "it went full screen"
    assert successor(call, [window(3, "zoom", "Zoom Workplace")]) is None
    assert successor(window(1, "firefox", "Lecture — Mozilla Firefox"), [window(2, "firefox", "My bank — Mozilla Firefox")]) is None, "never a window nobody chose"


# --- the whole of it, with a made-up desktop -----------------------------------------------------------------

@pytest.fixture(scope="module")
def qt():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


class Desktop:
    sees_windows, glance = True, 50

    def __init__(self):
        self.here = [window(1, "mpv", "CPU scheduling"), window(2, "zoom", "Zoom Meeting")]
        self.one, self.moved = 1, 0

    def windows(self):
        return self.here

    def front(self):
        return self.one

    def place(self, i):
        return {"rect": (100 + self.moved, 100, 640, 400), "shown": True} if any(w["id"] == i for w in self.here) else None

    def picture(self, i):
        return None

    def focused(self):
        return None

    def composited(self):
        return True

    def overlay(self, i):
        pass


class Silent:
    """Stands for the computer's sound and for the microphone."""
    made = []

    def __init__(self, *what):
        self.what, self.alone, self.stopped = what, True, False
        Silent.made.append(self)

    def start(self, new_lane):
        pass

    def now(self):
        return self

    def read(self):
        time.sleep(0.02)
        return b"" if self.stopped else bytes(640)

    def stop(self):
        self.stopped = True

    close = stop


@pytest.fixture
def made(qt, tmp_path, monkeypatch):
    from PySide6.QtCore import QObject, Signal

    from sotto import audio
    from sotto.config import Config
    from sotto.notes import Notes
    from sotto.store import Store
    from sotto.system import StayAwake

    class Engine(QObject):
        takeNotes, escaped = Signal(bool), Signal()
        hotkeyLabel, recorder = "Right Ctrl", None

        def __init__(self):
            super().__init__()
            self.desktop, self.said, self.offers = Desktop(), [], []
            self.keys = type("Keys", (), {"capture_escape": lambda *a: None})()

        def tell(self, what, detail=""):
            self.said.append(what)

        def offer(self, what, button, do, detail="", seconds=0):
            self.offers.append((what, button, detail))
            self.do = do

    class Client:
        writer = "server"

        def transcribe(self, pcm):
            return ""

        def check(self, warm=False, about=None):
            return {}
    monkeypatch.setattr(playing, "Playing", Silent)
    monkeypatch.setattr(playing, "available", lambda: True)
    monkeypatch.setattr(playing, "permission", lambda: "")
    monkeypatch.setattr(playing, "mic_in_use", lambda: False)  # by other programs
    monkeypatch.setattr(audio, "Later", lambda open_, *_: Silent("mic"))
    monkeypatch.setattr(audio, "open_source", lambda *a: Silent("mic"))  # never the real one
    monkeypatch.setattr(StayAwake, "__init__", lambda self: setattr(self, "_proc", None))
    Silent.made = []
    config = Config(tmp_path / "config.json")
    config.data.update(sound="off", capture_folder=str(tmp_path / "notes"), capture_known=["lecture", "meeting"])
    engine = Engine()
    notes = Notes(config, Store(":memory:"), Client(), folder=tmp_path / "recordings")
    notes.desktop = engine.desktop
    c = capture.Capture(notes, engine)
    yield c, engine, notes, config, tmp_path
    c.shutdown()
    notes.shutdown()


def test_at_once_or_the_card_first(made):
    c, engine, notes, config, tmp = made
    config.data["capture_known"] = []
    engine.takeNotes.emit(False)
    assert c.isOpen and not notes.active and not c.outline.visible and c.kind == "lecture" and not c.voice, "the first time there is the card, and nothing is looked at"
    c.set("voice", True)
    c.go()
    assert notes.active and not c.isOpen and c.outline.visible and notes.window["id"] == 1 and config["capture_known"] == ["lecture"]
    assert config["capture"]["lecture"] == {"screen": True, "sound": True, "voice": True, "everything": False}
    engine.takeNotes.emit(False)
    assert not notes.active and not c.outline.visible and not c.running, "the same again ends it"
    engine.desktop.one = 2
    c.toggle()
    assert c.isOpen and "Ask them first" in c.askFirst and c.voice, "the first call: say that the others aren't told"
    c.close()
    assert not notes.active and config["capture_known"] == ["lecture"]
    c.toggle()
    c.go()
    c.toggle()
    c.toggle()
    assert notes.active and not c.isOpen and engine.said[-1] == "Taking notes of Zoom", "from then on it starts at once"


@pytest.mark.parametrize("way", ["Escape", "Enter"])
def test_on_a_mac_the_program_in_front_has_the_keyboard_again_after_the_card(made, way):
    """macOS leaves it with LibreWispr. After the card there was no window left to type in, until somebody clicked into one."""
    c, engine, notes, config, tmp = made
    config.data["capture_known"], given = [], []
    engine.desktop.back_to, engine.give_back = None, lambda front: given.append(front["window"])
    engine.desktop.focused = lambda: {"window": 40 if c.isOpen or c.picker.is_open else 31}  # 40: LibreWispr itself
    c.begin()
    assert c.isOpen and not given
    c.close() if way == "Escape" else c.go()
    c.close()
    assert given == [31], "once"
    if way == "Enter":
        notes.stop()
        config.data["capture_known"] = []
    c.before = {"window": 31}
    c.picker.covers = [None]  # pick mode, which is open until the choice has been passed on
    c._picked(window(2, "zoom", "Zoom Meeting"))
    c.picker.covers = []
    assert c.isOpen and given == [31]
    c.close()
    assert given == [31, 2], "from pick mode it's the window that was chosen"


def test_escape_in_the_first_seconds(made):
    c, engine, notes, config, tmp = made
    c.toggle()
    file = next((tmp / "notes").glob("*.md"))
    engine.escaped.emit()
    assert not notes.active and not c.outline.visible and not file.exists() and notes.store.notes() == [] and "Thrown away" in engine.said[-1]
    c.toggle()
    c._undo.stop()  # five seconds pass
    engine.escaped.emit()
    assert notes.active, "later, Escape belongs to the app in front again"


OWN = ["- call Ana\n- three pages of my own notes\n", "no line break at the end", "", "# Week 3\r\n\r\nwritten on Windows\r\n", "\ufeffnot \x00 really text"]


@pytest.mark.parametrize("own", OWN)
def test_escape_gives_back_a_file_that_was_there_before(made, own):
    c, engine, notes, config, tmp = made
    mine, pictures = tmp / "mine.md", tmp / "mine slides"
    mine.write_bytes(own.encode())
    pictures.mkdir()
    (pictures / "holiday.jpg").write_bytes(b"mine")
    c.begin(1, to=str(mine), clear=True)
    assert notes.active and b"## Transcript" in mine.read_bytes()
    engine.escaped.emit()
    assert not notes.active and mine.read_bytes() == own.encode() and (pictures / "holiday.jpg").exists()


def test_escape_keeps_what_was_typed_meanwhile(made):
    c, engine, notes, config, tmp = made
    for own, typed in (("mine\n", "mine, changed\n"), (None, "typed below the line\n")):
        file = tmp / "typed.md"
        file.unlink(missing_ok=True)
        if own:
            file.write_text(own)
        c.begin(1, to=str(file), clear=True)
        there = file.read_text().replace(own, typed) if own else file.read_text() + typed
        file.write_text(there)
        engine.escaped.emit()
        assert not notes.active and file.read_text() == there


def test_a_full_disk(made, qt, monkeypatch):
    c, engine, notes, config, tmp = made
    engine.desktop.one = 2
    put, told = notes._put, []
    notes.failed.connect(told.append)

    def full(path, pcm):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(notes, "_put", full)
    c.toggle()
    loud = np.random.default_rng(1).normal(0, 6000, 16000 * 5).astype("<i2").tobytes()
    for take in (notes._take, notes._voice):
        take.recorder._buf += loud
    notes.stop()
    qt.processEvents()
    assert not c.outline.visible and not c.running and told == ["The disk is full, so nothing was recorded"], "said once, for both streams"
    monkeypatch.setattr(notes, "_put", put)
    c.toggle()
    assert notes.active and c.outline.visible, "the key still works"
    c.toggle()
    monkeypatch.setattr(notes, "room", lambda: 1)
    Silent.made = []
    c.toggle()
    assert not notes.active and not c.running and Silent.made == [] and "disk is full" in engine.said[-1], "nothing listens, not even for a moment"


def test_every_capture_gets_a_file_of_its_own(made):
    c, engine, notes, config, tmp = made
    for _ in range(3):
        c.toggle()
        c.toggle()
    assert len(list((tmp / "notes").glob("*CPU scheduling*.md"))) == 3, "even in the same minute"
    c.begin(1, to=str(tmp / "week 3.md"))
    c.toggle()
    assert (tmp / "week 3.md").exists()


def test_the_outline_makes_room_for_the_card_and_the_pill(made, monkeypatch):
    """On X11 it lies on top of them, and went through the words on the card."""
    from PySide6.QtCore import QRect
    monkeypatch.setattr(capture, "LINUX", True)
    c, engine, notes, config, tmp = made

    def covered(place):
        return [w for w in c.outline.windows if w.isVisible() and (w.mask().isEmpty() or not w.mask().intersected(place.translated(-w.x(), -w.y())).isEmpty()) and w.geometry().intersects(place)]
    c.toggle()
    left = c.outline._sides[2].geometry()
    card = QRect(left.x() - 40, left.y() + 30, 200, 40)
    assert covered(card) == [c.outline._sides[2]], "it runs across that place"
    c.ours = lambda: [card] if c.isOpen else []
    c.change()
    assert covered(card) == [] and c.outline.visible and not c.outline._sides[2].mask().isEmpty(), "at once, and above and below the line is still there"
    c.close()
    assert covered(card) == [c.outline._sides[2]], "and back again"
    c.ours = lambda: [left.adjusted(-5, -5, 5, 5)]
    c._follow()
    assert covered(left) == [], "also if none of it is left"
    notes.stop()


def test_the_outline_is_there_exactly_while_a_window_is_looked_at(made):
    c, engine, notes, config, tmp = made
    c.toggle()
    before = c.outline.frame
    engine.desktop.moved = 80
    c._follow()
    assert c.outline.visible and c.outline.frame.x() == before.x() + 80
    notes.pause()
    assert c.outline.paused and all(w.color == "#A3A194" for w in c.outline._sides)
    notes.pause()
    assert not c.outline.paused
    c.change()
    c.set("screen", False)
    c.go()
    assert notes.active and not c.outline.visible and notes.window == {}, "with the screen off there's only the pill"
    c.change()
    c.set("screen", True)
    c.go()
    assert c.outline.visible
    notes.stop()
    assert not c.outline.visible
    notes.start()  # an ordinary recording, and a window chosen for its slides later on
    assert not c.outline.visible
    notes.watchWindow(1)
    assert c.outline.visible
    engine.desktop.here = [window(3, "mpv", "Something else")]
    c._follow()
    assert not c.outline.visible and notes.active and notes.window == {}
    notes.stop()


def test_only_the_chosen_window_wherever_it_is(made):
    """Minimised: systems that keep such windows alive also hand out pictures of them. On another workspace, the notes go on without an outline."""
    c, engine, notes, config, tmp = made
    d, taken, where = engine.desktop, [], {"rect": (100, 100, 640, 400), "shown": True}
    d.place = lambda i: where
    d.picture = lambda i: taken.append((c.outline.visible, c.outline.frame.x()))
    c.toggle()
    notes._watch()
    where = {**where, "rect": (500, 100, 640, 400)}
    notes._watch()
    assert taken == [(True, 97), (True, 497)], "the outline is there first, and in the right place"
    where = {**where, "shown": False}
    notes._watch()
    assert len(taken) == 2 and not c.outline.visible and notes.active, "only the sound goes on"
    where = {**where, "elsewhere": True}
    notes._watch()
    assert taken.pop()[0] is False and not c.outline.visible, "there's no outline where the window isn't"
    where = {**where, "elsewhere": False}
    where = {**where, "shown": True}
    notes._watch()
    assert taken[2:] == [(True, 497)]
    c.toggle()


@pytest.mark.parametrize("app,title,page", [("firefox", LECTURE, "Lecture 8: Memory - YouTube — Mozilla Firefox"), ("chrome", "Meet - abc-defg-hij - Google Chrome", "(1) Meet - abc-defg-hij - Google Chrome")])
def test_no_picture_of_another_tab(made, app, title, page):
    """Somebody looks at their mail in the same window for a while. It became a slide in the notes, and was read by the model."""
    c, engine, notes, config, tmp = made
    taken, shown, look = [], [], c.outline.show
    c.outline.show = lambda rect, text, paused, away: shown.append((text.split("  ")[0], paused)) or look(rect, text, paused, away)
    engine.desktop.picture = lambda i: taken.append(engine.desktop.here[0]["title"])
    engine.desktop.here = [window(1, app, title)]
    c.toggle()
    notes._watch()
    assert taken == [title] and shown[-1] == ("LibreWispr is taking notes", False)
    engine.desktop.here = [window(1, app, "Inbox (8) - me@example.org - Mail - Google Chrome")]
    for _ in range(4):
        notes._watch()
    assert taken == [title] and shown[-1] == ("LibreWispr only takes in the sound", True) and notes.active and not notes.paused, "the sound goes on"
    engine.desktop.here = [window(1, app, page)]
    notes._watch()
    assert taken == [title, page] and shown[-1] == ("LibreWispr is taking notes", False), "back again, or one further on"
    engine.desktop.here = [window(1, app, "Exercises | Moodle - Google Chrome")]
    notes._watch()
    c.change()
    c.go()
    notes._watch()
    assert len(taken) == 2, "the card was only opened"
    c.change()
    c.set("window", 1)
    c.go()
    notes._watch()
    assert taken[2:] == ["Exercises | Moodle - Google Chrome"], "chosen there, it counts from now on"
    notes.stop()


FIRST, SECOND, HISTORY, MINE = (f"{t} - Google Chrome" for t in ("How vaccines work - YouTube", "Why we get fevers - YouTube", "History - YouTube", "Inbox (8) - me@example.org - Mail"))


@pytest.fixture
def film(made, monkeypatch):
    """Notes of a video in a browser. show(title) is one look at the window, which says whether a picture was taken."""
    c, engine, notes, config, tmp = made
    d, taken, loud = engine.desktop, [], []
    d.picture, d.untouched = lambda i: taken.append(1), lambda: 60.0
    d.here = [window(1, "chrome", FIRST), window(2, "Code", "essay.md")]
    monkeypatch.setattr(type(notes), "heard", property(lambda self: loud))
    c.toggle()

    def show(title, untouched=60.0, front=1):
        taken.clear()
        d.here[0]["title"], d.untouched, d.one = title, lambda: untouched, front
        d.here[0] = dict(d.here[0])
        notes._watch()
        return bool(taken)
    show.c, show.notes, show.loud, show.tmp = c, notes, loud, tmp
    d.here[0] = dict(d.here[0])
    yield show
    notes.stop()


def test_a_playlist_goes_on_by_itself(film):
    """From the second video on, no slide was kept, unless the titles were numbered."""
    assert film(FIRST) and film(FIRST)
    assert film("YouTube - Google Chrome") and film(SECOND) and film(SECOND, untouched=0.1), "nobody has touched the computer, so nobody went to another tab"
    assert film(FIRST, untouched=0.1), "and back"
    assert not film(HISTORY, untouched=0.1) and not film(HISTORY), "somebody clicked. That they sit still afterwards says nothing"
    assert not film("Inbox (9) - me@example.org - Mail - Google Chrome"), "nor does a mail that arrives while it's open"
    assert not film("YouTube - Google Chrome", untouched=0.1) and film(SECOND, untouched=0.1)


def test_somebody_who_works_in_another_window_does_not_change_the_page(film):
    assert film(FIRST, untouched=0.1, front=2) and film(SECOND, untouched=0.1, front=2), "the browser is behind it"
    assert not film(MINE, untouched=0.1, front=1), "now it's in front"
    assert film(SECOND, untouched=0.1, front=2)
    assert film(FIRST, untouched=0.1, front=1) and not film(MINE, untouched=0.1, front=2), "it was, a moment ago"


def test_a_call_that_others_end(made):
    """Teams in the browser then shows the calendar by itself. That's not the next video."""
    c, engine, notes, config, tmp = made
    d, taken = engine.desktop, []
    d.picture, d.untouched, d.here = lambda i: taken.append(1), lambda: 60.0, [window(1, "chrome", "Weekly sync | Microsoft Teams - Google Chrome")]
    c.toggle()
    notes._watch()
    assert c.kind == "meeting" and taken.pop() and not taken
    d.here = [window(1, "chrome", "Kalender | Microsoft Teams - Google Chrome")]
    notes._watch()
    assert not taken and notes.away
    notes.stop()


def test_nobody_looked_for_a_while(film, monkeypatch):
    """Paused, or the computer slept. Whatever was clicked in between is long ago."""
    assert film(FIRST)
    later = time.monotonic() + 60
    monkeypatch.setattr(capture.time, "monotonic", lambda: later)
    assert not film(MINE)


TALK, STILL = [-25.0] * 40 + [-50.0] * 20, [-180.0] * 40  # somebody talks, and a player that stands still


@pytest.mark.parametrize("title,before,after,same", [
    (SECOND, TALK * 20 + STILL, STILL + TALK, True),   # the next video was clicked, and it plays
    (HISTORY, TALK * 20, TALK * 3, False),             # another tab, and the first video is still heard
    (HISTORY, TALK * 20 + STILL, STILL * 5, False),    # the page has no video, so it's silent
    (MINE, TALK * 20 + STILL, STILL + TALK, False),    # not even the same site
    (HISTORY, STILL + TALK * 30 + STILL, STILL + TALK, False),  # a video that is silent now and then, between two sentences: its silence says nothing
], ids=["next", "history", "silent", "mail", "gated"])
def test_the_next_video_that_somebody_clicked_begins_to_play(film, title, before, after, same):
    film.loud += TALK + before
    assert film(FIRST) and not film(title, untouched=0.1), "nothing is certain yet"
    film.loud += after
    assert film(title, untouched=0.1) is same
    if not same:
        film.loud += TALK * 9 + STILL + TALK
        assert not film(title, untouched=0.1), "and it's no use waiting"


def test_one_click_goes_on_with_another_page(film, qt):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    c, o = film.c, film.c.outline
    assert film(FIRST) and not o._too.isVisible()
    assert not film(SECOND, untouched=0.1)
    x = [w.geometry() for w in (o._label, o._too, o._change)]
    assert o._too.isVisible() and x[0].right() + 1 == x[1].x() and x[1].right() + 1 == x[2].x() and o.paused
    o._too.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(5, 5), QPointF(5, 5), Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    assert not o._too.isVisible() and not o.paused and "is taking notes" in o._label.text
    assert film(SECOND, untouched=0.1) and film(FIRST, untouched=0.1) and not film(MINE, untouched=0.1)
    film.notes.pause()
    c._follow()
    assert o.paused and not o._too.isVisible()
    film.notes.pause()


def test_the_notes_say_where_the_pictures_are_missing(film):
    from sotto import writer
    notes, tmp = film.notes, film.tmp
    notes.client.writer = ""
    notes.store.add_part(notes.current, 0, 0, "x", "Vaccines teach the body.")
    at = lambda s: setattr(notes._recorder, "total", s * 32000)  # noqa: E731
    film(FIRST)
    for title, second in ((MINE, 60), (FIRST, 75), (MINE, 750), (FIRST, 1500), (HISTORY, 1800)):
        at(second)
        film(title, untouched=0.1)
    at(2400)
    note = notes.current
    notes.stop()
    assert notes.without_pictures(note) == "No pictures from 12:30 to 25:00 and from 30:00 to the end: the window showed another page.", "a quarter of a minute isn't worth a word"
    assert notes.without_pictures(note) in next((tmp / "notes").glob("*.md")).read_text()
    notes._set_written(writer.Draft(note, "lecture", ""), "Vaccines", "## Topics\n\nThe body.", "")
    assert notes.store.note(note)["written"].endswith("The body.\n\n" + notes.without_pictures(note))


def test_it_ends_with_the_window(made, monkeypatch):
    c, engine, notes, config, tmp = made
    engine.desktop.one = 2
    c.toggle()
    engine.desktop.here = [window(1, "mpv", "CPU scheduling"), window(7, "zoom", "Zoom Meeting")]
    c._follow()
    assert notes.window["id"] == 7 and notes.active, "the call moved to another window"
    engine.desktop.here = [window(1, "mpv", "CPU scheduling")]
    monkeypatch.setattr(capture, "GONE_S", 0.05)
    c._follow()
    assert notes.active and not c.outline.visible
    time.sleep(0.1)
    c._follow()
    assert not notes.active and "window was closed" in engine.said[-1]


def test_where_windows_cannot_be_seen(made):
    c, engine, notes, config, tmp = made
    c.sees = False  # Wayland
    c.choose()
    assert notes.active and notes.window == {} and not c.outline.visible and not c.picker.is_open
    assert "Wayland only lets LibreWispr hear" in engine.said[-1] and Silent.made[0].what == () and c.hears == "Everything this computer plays"
    c.choose()
    assert not notes.active


def test_a_part_of_the_screen(made):
    c, engine, notes, config, tmp = made
    c.picker.windows = [dict(w, rect=r) for w, r in zip(engine.desktop.here, ((0, 0, 800, 600), (900, 0, 500, 400)))]
    c._picked({"area": "selection", "rect": (100, 100, 300, 200)})
    assert notes.active and Silent.made[0].what == (1, "mpv", 1), "the app below its middle is heard"
    assert c.outline.visible and c.outline.frame.getRect() == (97, 97, 306, 206) and next((tmp / "notes").glob("*.md")).name.endswith("CPU scheduling.md")
    notes.stop()
    c._picked({"area": "screen", "rect": (0, 0, 1500, 900)})
    assert Silent.made[1].what == () and c.kind == "meeting" and engine.said[-1] == "Taking notes of this screen", "there's a call on it"
    assert any(f.name.endswith("Screen.md") for f in (tmp / "notes").glob("*.md"))
    notes.stop()


def test_sound_and_voice(made):
    c, engine, notes, config, tmp = made
    c.toggle()
    assert [s.what for s in Silent.made] == [(1, "mpv", 1)], "a film: its own sound, and no microphone"
    notes.stop()
    engine.desktop.one = 2
    c.toggle()
    assert [s.what for s in Silent.made[1:]] == [(2, "zoom", 2), ("mic",)] and notes._voice.who == "you" and notes._take.who == "call"
    c.change()
    c.set("voice", False)
    c.go()
    assert Silent.made[2].stopped and not Silent.made[1].stopped and notes._take.who == ""
    notes.stop()


SYNC = "Weekly sync | Our Meet — LibreWolf"  # a Jitsi server with a name of its own, which no list can know


def test_whoever_has_a_microphone_open_is_in_a_call(made, monkeypatch):
    c, engine, notes, config, tmp = made
    engine.desktop.here, engine.desktop.one = [window(3, "librewolf", SYNC)], 3
    c.toggle()
    assert c.kind == "lecture" and [s.what for s in Silent.made] == [(3, "librewolf", 3)], "nobody else uses one"
    notes.stop()
    monkeypatch.setattr(playing, "mic_in_use", lambda: True)
    Silent.made = []
    c.toggle()
    assert c.kind == "meeting" and [s.what for s in Silent.made] == [(3, "librewolf", 3), ("mic",)] and notes._voice.who == "you" and notes._take.who == "call"
    notes.stop()
    c.begin(3, "lecture", clear=True)
    assert c.kind == "lecture" and not c.voice, "said with the command, it stays what it is"
    notes.stop()
    c.picker.windows = [dict(window(3, "librewolf", SYNC), rect=(0, 0, 800, 600))]
    c.picker.hot, c._said_kind, c._talking = c.picker.windows[0], "", True
    assert c.pickVoice, "pick mode shows it at its switch"


def test_if_nobody_can_tell_the_card_asks_once(made, monkeypatch):
    """The sound system doesn't say who uses a microphone. A lecture that is taken for a call costs a cough, and the other way round half of the call is missing."""
    c, engine, notes, config, tmp = made
    monkeypatch.setattr(playing, "mic_in_use", lambda: None)
    c.toggle()
    assert notes.active and c.kind == "lecture", "a film is no call"
    notes.stop()
    engine.desktop.here, engine.desktop.one = [window(3, "librewolf", SYNC)], 3
    c.toggle()
    assert c.isOpen and not notes.active and c.kind == "meeting" and c.voice
    c.set("kind", "lecture")
    assert not c.voice
    c.go()
    assert notes.active and c.kind == "lecture"
    notes.stop()
    c.toggle()
    assert notes.active and not c.isOpen and c.kind == "lecture", "it isn't asked again for the same page"
    notes.stop()
    engine.desktop.here = [window(3, "librewolf", "Another room — LibreWolf")]
    c.toggle()
    assert c.isOpen, "but for another one"
    c.close()
    c._said_kind, c._said_voice, c._talking = "", None, None
    c._picked(dict(window(3, "librewolf", "A third room — LibreWolf"), rect=(0, 0, 800, 600)))
    assert c.isOpen and c.kind == "meeting" and not notes.active, "in pick mode too, if nobody has touched its switch for the microphone"
    c.close()


def test_a_sound_system_that_hangs_holds_nothing_up(monkeypatch):
    from sotto import calls
    monkeypatch.setattr(calls, "ASK_S", 0.05)
    monkeypatch.setattr(playing, "mic_in_use", lambda: time.sleep(1) or True)
    begun = time.monotonic()
    assert calls.Others().answer() is None and time.monotonic() - begun < 0.6


@pytest.mark.parametrize("takes,answer", [(0.15, True), (0.15, False), (30, None)])
def test_somebody_clicks_before_the_sound_system_has_answered(made, monkeypatch, takes, answer):
    """In pick mode, "no answer yet" was taken for "nobody", and a call with an unknown name became a lecture."""
    from sotto import calls
    c, engine, notes, config, tmp = made
    monkeypatch.setattr(calls, "ASK_S", 2 if answer is not None else 0.1)
    monkeypatch.setattr(playing, "mic_in_use", lambda: time.sleep(takes) or answer)
    monkeypatch.setattr(c.picker, "open", lambda windows: None)
    engine.desktop.here, engine.desktop.one = [window(3, "librewolf", SYNC)], 3
    pick, c._pick = c._pick, lambda among: None  # at once, and not after a moment
    c.choose()
    pick(None)
    begun = time.monotonic()
    c._picked(dict(window(3, "librewolf", SYNC), rect=(0, 0, 800, 600)))
    assert time.monotonic() - begun < 1.5
    if answer is None:
        assert c.isOpen and c.kind == "meeting" and not notes.active, "nobody can tell, so the card asks"
        c.close()
    else:
        assert notes.active and c.kind == ("meeting" if answer else "lecture") and c.voice == answer
        notes.stop()


def test_choosing_meeting_while_it_runs_takes_in_the_voice(made):
    """It stayed off, and "Done" remembered that for all later meetings."""
    c, engine, notes, config, tmp = made
    c.toggle()
    assert c.kind == "lecture" and not c.voice
    c.change()
    c.set("kind", "meeting")
    assert c.voice
    c.set("kind", "lecture")
    assert not c.voice, "nor does it stay on for all later lectures"
    c.set("kind", "meeting")
    c.go()
    assert Silent.made[-1].what == ("mic",) and notes._voice.who == "you" and config["capture"]["meeting"]["voice"] and not config["capture"]["lecture"]["voice"]
    c.change()
    c.set("voice", False)
    c.go()
    assert not c.voice and notes._voice.who == "", "whoever doesn't want that can still say so"
    notes.stop()


def test_what_the_command_asked_for_is_kept_until_the_window_is_chosen(made, monkeypatch):
    from types import SimpleNamespace

    from sotto import app
    c, engine, notes, config, tmp = made
    here, got = [window(1, "librewolf", "Zoom — LibreWolf"), window(2, "gedit", "zoom.txt")], []
    fake = SimpleNamespace(capture=SimpleNamespace(running=False, sees=True, choose=lambda *a: got.append(a)), notes=SimpleNamespace(active=False), engine=SimpleNamespace(desktop=SimpleNamespace(windows=lambda: here)))
    assert app.App._capture(fake, {"window": "zoom", "kind": "meeting", "to": "x.md"}) == {"text": "Click the window you mean"} and got == [([1, 2], "meeting", "x.md")]
    monkeypatch.setattr(c, "_pick", lambda among: None)
    c.choose([1, 2], "meeting", str(tmp / "x.md"))
    assert c.pickVoice
    c._picked(dict(window(2, "gedit", "zoom.txt"), rect=(0, 0, 800, 600)))
    assert notes.active and c.kind == "meeting" and c.voice and (tmp / "x.md").exists()
    notes.stop()
    monkeypatch.setattr(capture, "screen_reader", lambda: True)  # the card with its list, instead of the picker
    config.data["capture_known"] = []
    c.choose([1, 2], "meeting")
    c.set("window", 1)
    assert c.isOpen and c.kind == "meeting" and c.voice, "also when another window is chosen on the card"
    c.close()
    c.choose([1, 2])
    c.set("window", 1)
    assert c.isOpen and c.kind == "lecture"
    c.close()


def test_nothing_is_said_about_a_microphone_that_is_off(made, monkeypatch, qt):
    """After a minute, notes of a lecture said "Nothing comes from the microphone. Use another one, then start the recording again." """
    from sotto import audio, faults
    c, engine, notes, config, tmp = made
    told, asked, why = [], [], [faults.Fault("Your microphone is muted", "Headset", "Unmute", lambda: None)]
    notes.silent.connect(told.append)
    monkeypatch.setattr(faults, "_microphone", lambda *a: asked.append(1) or why[0])
    monkeypatch.setattr(audio.Recorder, "loud", property(lambda self: [-180.0] * 5000, lambda self, _: None), raising=False)
    notes._tick.setInterval(5)

    def minutes():
        end = time.monotonic() + 0.4
        while time.monotonic() < end and not told:
            qt.processEvents()
            time.sleep(0.005)
    c.toggle()
    minutes()
    assert c.kind == "lecture" and not told and not asked, "it's off, so its silence means nothing"
    c.change()
    c.set("voice", True)
    c.go()
    minutes()
    assert [f.said for f in told] == ["Your microphone is muted"], "switched on, it does"
    notes.stop()
    engine.desktop.one, why[0] = 2, None
    told.clear()
    asked.clear()
    c.toggle()
    minutes()
    assert c.kind == "meeting" and asked and not told, "in a call people listen for minutes, and some microphones are silent then"
    notes.stop()


def test_all_sound_or_only_this_app(made):
    """The picture is always of the one window. The sound is that app's, or everything the computer plays: a choice that is remembered for each kind."""
    c, engine, notes, config, tmp = made
    c.toggle()
    assert c.choosesSound and not c.everything and c.app == "Mpv" and c.hears == "Only Mpv"
    c.change()
    c.set("everything", True)
    c.go()
    assert Silent.made[0].stopped and Silent.made[1].what == () and c.hears == "Everything this computer plays" and notes.window["id"] == 1, "changed while it runs"
    c.change()
    c.go()
    assert len(Silent.made) == 2, "nothing changed, so it goes on"
    notes.stop()
    c.toggle()
    assert Silent.made[2].what == () and notes.window["id"] == 1, "the next time too"
    notes.stop()
    engine.desktop.one = 2
    c.toggle()
    assert Silent.made[3].what == (2, "zoom", 2), "but a call is another kind"
    notes.stop()
    c.picker.windows = [dict(w, rect=(0, 0, 800, 600)) for w in engine.desktop.here]
    c.picker.hot = c.picker.windows[0]
    assert c.pickAll, "pick mode shows it as well"
    c.setPickAll(False)
    c._picked(c.picker.windows[0])
    assert Silent.made[-1].what == (1, "mpv", 1) and not config["capture"]["lecture"]["everything"]
    notes.stop()


def test_calls_are_offered_once_and_never_started(made, monkeypatch, qt):
    c, engine, notes, config, tmp = made
    monkeypatch.setattr(playing, "mic_in_use", lambda: False)
    c._look_for_call()
    time.sleep(0.05)
    qt.processEvents()
    assert engine.offers == [], "no microphone, no call"
    monkeypatch.setattr(playing, "mic_in_use", lambda: True)
    for _ in range(3):
        c._look_for_call()
        time.sleep(0.05)
        qt.processEvents()
    assert [o[:2] for o in engine.offers] == [("Take notes of this call?", "Take notes")] and not notes.active
    assert not c._calls.isActive(), "off unless switched on"
    config.data["offer_calls"] = True
    c.apply_config()
    assert c._calls.isActive()


def test_a_model_is_offered_at_the_start(made, monkeypatch):
    from sotto import locallm
    monkeypatch.setattr(locallm, "_fits_beside", lambda: False)  # with more memory, the larger one is offered
    c, engine, notes, config, tmp = made
    notes.client.writer = ""
    monkeypatch.setattr(capture.locallm, "available", lambda: True)
    c.toggle()
    assert notes.active and engine.offers[-1] == ("Taking notes of “CPU scheduling”", "Download", "To write notes, LibreWispr needs a model once: 3.4 GB.")


def test_the_sentence_for_the_chat_is_true(made):
    c, engine, notes, config, tmp = made
    assert "my own computer" not in c.sentence(), "notes are written by a server"
    notes.client.writer = "builtin"
    assert "my own computer" in c.sentence()
    config.data["stt_source"] = "server"
    assert "my own computer" not in c.sentence()


# --- sound -----------------------------------------------------------------------------------------------------

def speech(seconds, seed):
    """Loudness for each 20 ms of somebody talking: syllables and pauses."""
    q, out = np.random.default_rng(seed), []
    while len(out) < seconds * 50:
        out += [*(-22 - q.random(q.integers(8, 40)) * 18), *(-62 + q.random(q.integers(5, 30)) * 4)]
    return np.array(out[:seconds * 50])


def heard(call, own=(), echo=-6.0, late=4, room=-62.0, seed=2):
    """How loud the microphone is for each 20 ms: the room, the call coming out of the speakers that much louder or quieter and later, and the user's own words at (when, loudness)."""
    q = np.random.default_rng(seed)
    mic = room + q.random(len(call)) * 3
    if echo is not None:
        there = np.concatenate([np.full(late, -90.0), call[:len(call) - late]])
        mic = np.maximum(mic, there + echo + q.normal(0, 2.5, len(call)))
    for at, loud in own:
        mic[at:at + len(loud)] = np.maximum(mic[at:at + len(loud)], loud)
    return mic


def talk(*said, seconds=20):
    """The others: words from when to when, and nothing in between."""
    out = np.full(seconds * 50, -90.0)
    for k, (a, b) in enumerate(said):
        out[a:b] = speech((b - a) // 50 + 1, 20 + k)[:b - a]
    return out


YES = np.array([-40, -30, -24, -22, -21, -22, -24, -23, -25, -24, -26, -27, -30, -29, -31, -34, -38, -44, -50, -56.0])  # 0.4 seconds, and only as loud as somebody at arm's length


@pytest.mark.parametrize("echo", [-14, -6, 0, 8])
@pytest.mark.parametrize("late", [1, 4, 15])
def test_a_short_answer_isnt_an_echo(echo, late):
    """Notes of a call on a laptop with its own speakers: "Yes, I'll send it by Friday" was thrown away together with the call that the microphone heard before and after."""
    call = talk((25, 400), (480, 800))
    mine, how = playing.own(heard(call, [(425, YES)], echo, late), call)
    assert mine[427:440].all() and not mine[:400].any() and not mine[480 + late:].any(), "only the answer is left"
    assert how and abs(how[0] - late) <= 2
    assert not playing.own(heard(call, [], echo, late), call)[0].any(), "nobody has answered"


def test_with_headphones_everything_is_the_users():
    call = talk((25, 400), (480, 800))
    for own in ([], [(425, YES)], [(100, YES), (250, YES), (600, YES)], [(50, speech(8, 5))], [(0, speech(20, 5))]):  # also somebody who talks into the others' words all the time
        assert playing.own(heard(call, own, None), call)[0] is None
    assert playing.own(speech(20, 5), np.full(1000, -90.0))[0] is None, "nobody else is talking"


def test_the_speakers_are_remembered_until_there_are_headphones():
    call, little = talk((25, 400), (480, 800)), talk((600, 630))
    _, how = playing.own(heard(call), call)
    mic = heard(little, [(50, speech(8, 5))])
    assert playing.own(mic, little)[0] is None, "too little to go by"
    mine, how = playing.own(mic, little, how)
    assert mine[60:400].mean() > 0.9 and not mine[560:].any(), "but the call sounded like that before"
    assert playing.own(heard(call, [(425, YES)], None), call, how)[0] is None, "now somebody has put headphones on"


@pytest.mark.parametrize("headphones", [False, True])
def test_only_the_users_words_are_left_of_the_microphone(made, headphones):
    """The same with real sound, in the notes: what is kept of the microphone is the answer, in its own place."""
    import wave
    from pathlib import Path

    from sotto import audio
    c, engine, notes, config, tmp = made
    kept, notes._put, notes._add = [], lambda path, pcm: kept.append((path.stem, pcm)) or path, lambda *a: None

    def sound(name):
        with wave.open(str(Path(__file__).parent / f"data/{name}.wav")) as f:
            return np.frombuffer(f.readframes(f.getnframes() // 320 * 320), "<i2").astype("f4")

    def loud(x):
        x = np.concatenate([np.zeros(160, "f4"), x])
        return [audio.voice_level(audio.spectrum(x[i:i + 480])) for i in range(0, len(x) - 479, 320)]
    others, answer, quiet = sound("speech"), sound("ask-price"), np.zeros(8000, "f4")
    call = np.concatenate([quiet, others, quiet, 0 * answer, quiet, others, others])
    mic = np.random.default_rng(1).normal(0, 20, len(call)).astype("f4") + (0 if headphones else 0.7) * np.concatenate([np.zeros(1600, "f4"), call[:-1600]])
    at = len(others) + 16000
    mic[at:at + len(answer)] += answer
    engine.desktop.one = 2
    c.toggle()
    for take, x in ((notes._take, call), (notes._voice, mic)):
        take.recorder.stop()
        take.recorder.loud = loud(x)
    notes._segment(notes._voice, pcm := mic.astype("<i2").tobytes())
    (name, left), = kept
    assert name.endswith("-you")
    if headphones:
        assert left == pcm, "not a single sample is different"
    else:
        left, mic = np.frombuffer(left, "<i2").astype("f4"), np.abs(mic)
        assert not left[:at - 8000].any() and not left[at + len(answer) + 8000:].any() and np.abs(left).sum() > 0.95 * mic[at:at + len(answer)].sum()
    kept.clear()
    notes._voice.bytes = 0
    mic = np.random.default_rng(1).normal(0, 20, len(call)) + 0.7 * np.concatenate([np.zeros(1600), call[:-1600]])
    notes._voice.recorder.loud = loud(mic.astype("f4"))
    notes._segment(notes._voice, mic.astype("<i2").tobytes())
    assert not kept, "of the others' words alone, nothing is"
    notes.stop()


def test_silence_is_not_transcribed():
    q = np.random.default_rng(1)
    quiet = (q.normal(0, 12, 16000 * 3)).astype("<i2")
    talk = quiet.copy()
    talk[16000:22000] += (np.sin(np.arange(6000) / 9) * 4000).astype("<i2")
    assert not playing.spoken(bytes(64000)) and not playing.spoken(quiet.tobytes()) and playing.spoken(talk.tobytes())


def test_two_sounds_in_step():
    m = playing.Mixed()
    a, b = m._lane("playing"), m._lane("mic")
    a.put(np.full(3200, 1000, "<i2").tobytes())
    b.put(np.full(3200, 500, "<i2").tobytes())
    first = np.frombuffer(m.read(), "<i2")
    assert len(first) == 320 and first[0] == 1500
    for _ in range(9):
        m.read()
    begun = time.monotonic()
    assert [m.read() for _ in range(5)] == [bytes(640)] * 5 and 0.05 < time.monotonic() - begun < 0.3, "silence takes its time as well"
    a.over = True
    m.read()
    assert a not in m._lanes["playing"]
    m.stop()
    assert m.read() == b""


def test_which_streams_belong_to_the_app():
    if not hasattr(playing, "linux"):
        pytest.skip("Linux only")
    family = {50: [50, 40, 1], 40: [40, 1], 70: [70, 1]}
    streams = [{"index": 1, "properties": {"application.process.id": "50", "application.name": "Chromium"}}, {"index": 2, "properties": {"application.process.id": "70", "application.name": "Spotify"}},
               {"index": 3, "properties": {"application.process.id": "2", "application.process.binary": "zoom"}}]
    choose = playing.linux.choose
    assert choose(streams, 40, "chrome", lambda p: family.get(p, [])) == [1], "played by a child of the window's process"
    assert choose(streams, 999, "zoom", lambda p: family.get(p, [])) == [3], "in a sandbox, the numbers don't match"
    assert choose(streams, 999, "firefox", lambda p: family.get(p, [])) == []
