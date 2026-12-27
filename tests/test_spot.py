"""The pill in another place than usual: it stays there, on each screen, and nothing that it says is ever cut off by the edge. With a real mouse: tests/tools/pill.py."""
import itertools
import json
from types import SimpleNamespace as Some

import pytest
from PySide6.QtCore import QObject, QPoint, QPointF, QRect, Qt, QUrl

from sotto import app, spot

WIDE, HIGH = 461, 376  # the pill's window, as in Pill.qml
SCREENS = [QRect(0, 0, 1280, 720), QRect(0, 0, 1366, 728), QRect(-1920, 40, 1920, 1040), QRect(2560, -300, 1080, 1880), QRect(0, 25, 1024, 543), QRect(100, 100, 3440, 1400)]


def everywhere(area):
    steps = [i / 23 for i in range(24)]
    return [spot.within(QPoint(area.x() + round(x * area.width()), area.y() + round(y * area.height())), area) for x, y in itertools.product(steps, steps)]


@pytest.mark.parametrize("area", SCREENS)
def test_the_usual_place_is_where_it_always_was(area):
    s = spot.stand(spot.usual(area), area, WIDE, HIGH)
    assert (s.x, s.y + HIGH, s.at, s.under) == (area.x() + (area.width() - WIDE) // 2, area.y() + area.height(), WIDE / 2, False)


@pytest.mark.parametrize("area", SCREENS)
def test_whatever_it_says_is_on_the_screen(area):
    for at in everywhere(area):
        s = spot.stand(at, area, WIDE, HIGH)
        assert area.x() <= s.x and s.x + WIDE <= area.x() + area.width()
        assert abs(s.x + s.at + 0.5 - at.x()) < 0.01, "and the pill is exactly where it was put"
        free = at.y() - spot.HALF - area.y() if not s.under else area.y() + area.height() - at.y() - spot.HALF
        assert free >= min(HIGH - 2 * spot.GAP - 2 * spot.HALF, area.height() / 2 - 40), "on the side with room for it"
        for high in (60, 250, 420):
            c = QRect(spot.card(at, s.y + 64 if s.under else s.y + HIGH - 64, s.under, area, 440, high), QRect(0, 0, 440, high).size())
            assert area.contains(c), (at, c)


def test_what_is_kept_leads_back_to_the_same_place():
    for area in SCREENS:
        for at in everywhere(area):
            back = spot.kept(json.loads(json.dumps(spot.share(at, area))), area)
            assert (back - at).manhattanLength() <= 2, (area, at, back)
    big, small = QRect(0, 0, 2560, 1400), QRect(0, 0, 1280, 700)
    assert spot.kept(spot.share(QPoint(2000, 700), big), small) == QPoint(1000, 350), "the screen got another size"
    for nonsense in (None, "middle", [], [0.5], [2, 0.5], [-1, 0], ["a", "b"], {"x": 1}, [float("nan"), 0]):
        assert spot.kept(nonsense, big) is None


def test_close_to_its_usual_place_it_goes_there():
    area = SCREENS[0]
    home = spot.usual(area)
    assert spot.dropped(home + QPoint(20, -20), area) is None and spot.dropped(home + QPoint(200, 500), area) == home + QPoint(200, 0)
    assert spot.dropped(home + QPoint(25, 0), area) == home + QPoint(25, 0) and spot.dropped(QPoint(-50, -50), area) == QPoint(33, 16), "and never over the edge"


def screen(area, serial="", port="DP-1", model="U2720Q"):
    return Some(geometry=lambda: area.adjusted(0, 0, 0, 40), availableGeometry=lambda: QRect(area), manufacturer=lambda: "Maker", model=lambda: model, serialNumber=lambda: serial, name=lambda: port)


def test_a_screen_is_known_again_wherever_it_is_plugged_in():
    a, b = screen(SCREENS[0], "ZQX991", "DP-1"), screen(SCREENS[0], "ZQX991", "HDMI-2")
    assert spot.name(a) == spot.name(b) != spot.name(screen(SCREENS[0], "ZQX992", "DP-1"))
    assert spot.name(screen(SCREENS[0], "", "DP-1")) != spot.name(screen(SCREENS[0], "", "DP-2")), "two of a kind without a number"
    assert "ZQX" not in spot.name(a) and len(spot.name(a)) == 12


class Part:
    """A window that only remembers what it was told."""

    def __init__(self):
        self.has, self.at, self.region = {"hotAbove": QRect(), "under": False}, QRect(0, 0, WIDE, HIGH), None

    property = lambda self, name: self.has.get(name)  # noqa: E731
    setProperty = lambda self, name, value: self.has.update({name: value})  # noqa: E731
    setGeometry = lambda self, r: setattr(self, "at", r)  # noqa: E731
    width, height = (lambda self: WIDE), lambda self: HIGH
    raise_ = lambda self: None  # noqa: E731
    setOpacity = lambda self, n: None  # noqa: E731


@pytest.fixture
def desk(window, monkeypatch):
    """The part of the app that places the pill, with two screens and a mouse."""
    w = window()
    left, right = screen(QRect(0, 0, 1920, 1040), "A1"), screen(QRect(1920, 0, 1280, 720), "B2")
    d = Some(screens=[left, right], mouse=QPoint(100, 100), left=left, right=right, hub=w.hub, config=w.config, window=w)
    d.find = lambda at: next((s for s in d.screens if s.geometry().contains(at)), None)
    monkeypatch.setattr(app, "QGuiApplication", Some(screenAt=d.find))
    monkeypatch.setattr(app, "QCursor", Some(pos=lambda: QPoint(d.mouse)))

    def begin():
        a = app.App.__new__(app.App)
        a.config, a.hub, a.engine, a._grip = w.config, w.hub, w.engine, None
        a.qt, a.pill, a.card, a.answer_card, a.choices, a.right = Some(primaryScreen=lambda: d.screens[0]), Part(), Part(), Part(), None, None
        d.app = a
        a._place()
    begin()
    d.begin = begin
    w.engine.raisePill.connect(lambda: d.app._place())

    def drag(to):
        a, start = d.app, QPoint(d.app._at)
        d.mouse = start + QPoint(3, 2)
        a._grab(d.mouse.x(), d.mouse.y())
        for i in range(1, 11):
            d.mouse = start + QPoint(3, 2) + (to - start) * i / 10
            a._drag()
            a._place()  # a dictation begins meanwhile, for example
        assert a._at == to or not a._area.contains(to)
        a._drop()
    d.drag = drag
    return d


def test_each_screen_has_its_own_place_also_after_a_restart(desk):
    home = QPoint(desk.app._at)
    assert home == spot.usual(QRect(0, 0, 1920, 1040)) and desk.app.pill.has["usual"]
    desk.drag(QPoint(300, 200))
    assert (desk.app._at - QPoint(300, 200)).manhattanLength() <= 2 and desk.app.pill.has["under"] and not desk.app.pill.has["usual"]
    desk.mouse = QPoint(2500, 300)
    desk.app._place()
    assert desk.app._at == spot.usual(QRect(1920, 0, 1280, 720)), "the other screen knows nothing of it"
    desk.drag(QPoint(3100, 400))
    desk.mouse = QPoint(50, 50)
    desk.config.data = {**desk.config.data, **json.loads(desk.config.path.read_text(encoding="utf-8"))}
    desk.begin()
    assert (desk.app._at - QPoint(300, 200)).manhattanLength() <= 2
    desk.screens.remove(desk.left)  # unplugged: the other one moves to where it was
    desk.right.availableGeometry, desk.right.geometry = (lambda: QRect(0, 0, 1280, 720)), lambda: QRect(0, 0, 1280, 760)
    desk.app._place()
    assert (desk.app._at - QPoint(3100 - 1920, 400)).manhattanLength() <= 2, "on that one, it's where it was on that one"
    desk.screens[:] = [desk.left]
    desk.app._place()
    assert (desk.app._at - QPoint(300, 200)).manhattanLength() <= 2, "and back again"
    assert len(desk.config["pill_at"]) == 2


def test_the_ways_back(desk):
    home = QPoint(desk.app._at)
    desk.drag(QPoint(300, 200))
    desk.app._keep_at(None)  # from the pill's menu, for the screen that it's on
    assert desk.app._at == home and desk.config["pill_at"] == {}
    desk.drag(QPoint(1000, 500))
    desk.drag(home + QPoint(10, -10))
    assert desk.app._at == home and desk.config["pill_at"] == {}, "or dragged there"
    desk.drag(QPoint(1000, 500))
    w = desk.window.page("settings")
    w.find("Back to its usual place").click()
    w.wait()
    assert desk.app._at == home and desk.config["pill_at"] == {} and not w.find("Back to its usual place") and w.complaints == [], "or in Settings, where it's only offered then"


def test_dragged_across_to_the_other_screen(desk):
    desk.drag(QPoint(2600, 300))
    assert (desk.app._at - QPoint(2600, 300)).manhattanLength() <= 2 and list(desk.config["pill_at"]) == [spot.name(desk.right)]


def test_the_pill_and_its_cards_near_the_edges(window):
    """The real ones, drawn on a screen that doesn't exist."""
    w = window()
    for f in ("Pill.qml", "Cards.qml", "AnswerCard.qml"):
        w.qml.load(QUrl.fromLocalFile(str(app.UI / f)))
    pill, card, answer = w.qml.rootObjects()[-3:]
    assert (pill.width(), pill.height()) == (WIDE, HIGH)
    pill.show()  # or nothing in it has a size
    w.wait(seconds=0.1)  # Qt's clock for timers stands still while something is loaded, and the first one after that would come up to 50 ms too soon
    menu = pill.findChild(QObject, "menu")

    def parts():
        return [pill.property(r) for r in ("hot", "hotAbove")]
    before = parts()[0]
    assert (before.x() + before.width() / 2, before.y() + before.height()) == (WIDE / 2, HIGH - 12), "as it always was"
    for at, under in itertools.product((33, 60, 230.5, 430), (False, True)):
        pill.setProperty("at", at), pill.setProperty("under", under), pill.setProperty("usual", False)
        rest = parts()[0]
        assert abs(rest.x() + rest.width() / 2 - at) < 1 and (rest.y() if under else HIGH - rest.y() - rest.height()) == 12
        pill.setProperty("near", True)
        w.wait(seconds=0.2)
        wide = parts()[0]
        there = [i for i in w.items(pill.contentItem()) if i.property("glyph") in ("more", "notes")]
        assert len(there) == 2 and not any(b.mapToScene(QPointF(-5, 0)).x() < at < b.mapToScene(QPointF(27, 0)).x() for b in there), "and no button comes up under it, which a click would press"
        assert wide.width() > 200 and wide.x() >= 0 and wide.x() + wide.width() <= WIDE and wide.contains(rest), "it grows around where the mouse is"
        pill.setProperty("near", False)
        menu.setProperty("on", True)
        w.wait(seconds=0.2)
        above = parts()[1]
        assert above.x() >= 0 and above.x() + above.width() <= WIDE and above.y() >= 0 and above.y() + above.height() <= HIGH and not above.intersects(parts()[0]), "and so does the menu, on its side"
        menu.setProperty("on", False)
        w.engine.tell("Copied. Click a text box, then press Ctrl+V", "So I looked at the table saw and the blade was completely dull. I ordered a new one, it should be here Friday.")
        w.wait(seconds=0.2)
        above = parts()[1]
        assert above.width() > 200 and above.x() >= 0 and above.x() + above.width() <= WIDE and above.y() >= 0 and above.y() + above.height() <= HIGH and not above.intersects(parts()[0])
        w.engine._dismiss()
    area = QRect(0, 0, 800, 600)
    w.cards.news({"event": "asks", "name": "api", "session": "s", "ask": "1", "pane": "p", "questions": [{"text": "Which one?", "options": ["This", "That"]}]}, lambda got: None)
    for one in (card, answer):
        for centre, base, under in ((20, 80, True), (790, 590, False), (400, 40, False), (400, 590, True)):
            for name, value in (("area", area), ("centre", centre), ("base", base), ("under", under)):
                one.setProperty(name, value)
            w.wait()
            assert one.x() >= 6 and one.x() + one.width() <= 794 and one.y() >= 6 and one.y() + one.height() <= 600 + 6, (one.title(), centre, base, under)
    assert w.complaints == []


def test_on_a_mac_the_pill_notices_the_mouse_while_another_program_is_in_front(window, monkeypatch):
    """Qt keeps quiet about the mouse then. The pill didn't open under it, and its menu closed while somebody was pointing at it."""
    w = window()
    w.qml.load(QUrl.fromLocalFile(str(app.UI / "Pill.qml")))
    a, mouse, active = app.App.__new__(app.App), QPoint(5000, 5000), []
    a.engine, a.pill, a.card, a.answer_card = w.engine, w.qml.rootObjects()[-1], *(Some(isVisible=lambda: False) for _ in "ab")
    a.qt, a._grip, a._clickable, a._pointed = Some(applicationState=lambda: Qt.ApplicationState.ApplicationActive if active else Qt.ApplicationState.ApplicationInactive), None, False, (None, None)
    w.engine.desktop = Some(clicked=lambda: False, click_through=lambda *_: None)
    monkeypatch.setattr(app, "QCursor", Some(pos=lambda: QPoint(mouse)))
    monkeypatch.setattr(app, "MAC", True)
    a.pill.show()
    menu = a.pill.findChild(QObject, "menu")

    def follow(seconds, until=lambda: False):
        return w.wait(lambda: a._follow_mouse() or until(), seconds)
    follow(0.3)
    assert not a.pill.property("open")
    middle = lambda name="hot": a.pill.position() + a.pill.property(name).toRect().center()  # noqa: E731
    mouse = middle()
    assert follow(1, lambda: a.pill.property("open"))
    menu.setProperty("on", True)
    w.wait(seconds=0.2)
    mouse = middle("hotAbove")
    assert not follow(2.2, lambda: not menu.property("on")), "for as long as the mouse is on it"
    mouse = QPoint(5000, 5000)
    assert follow(2.5, lambda: not menu.property("on")) and not a.pill.property("open")
    active.append(True)  # one of our windows is in front, and Qt says it itself
    mouse = middle()
    assert not follow(0.5, lambda: a.pill.property("open"))


def test_away_from_the_edge_it_fades_instead_of_falling(window):
    w = window()
    w.qml.load(QUrl.fromLocalFile(str(app.UI / "Pill.qml")))
    pill = w.qml.rootObjects()[-1]
    shape = next(c for c in pill.contentItem().childItems() if c.property("goalWidth") is not None)
    pill.setProperty("usual", False)
    falls = []
    for away in (True, False):
        w.engine.togglePill()
        w.engine._dismiss()
        end = w.wait(lambda: falls.append(shape.property("fall")) or shape.opacity() == (0 if away else 0.72), 2)
        assert end or abs(shape.opacity() - 0.72) < 0.01
    assert set(falls) == {0}
