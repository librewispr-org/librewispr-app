"""Whom sync trusts, and with what. Each of these was possible once: a hostile server, or a device that was stolen and is still on the list, does something that nobody has thought of."""
import shlex

import pytest

from sotto import sealed, sync, sync_cli
from sotto.sealed import b64
from sotto.sync import ComeIn, LetIn, Trouble, read_link
from syncing import Device, directly, let_in, settle


@pytest.fixture
def line(tmp_path, monkeypatch):
    """The real server, and somebody on the way to it. before(server, method, path, body, query): an answer of their own, or None. after(…, answer): may change it."""
    call = directly(None, tmp_path / "server")

    def through(self, method, path, body=None, **query):
        got = through.before(self, method, path, body, query)
        if got is None:
            got = call(self, method, path, body, **query)
            got = through.after(self, method, path, body, query, got) or got
        if "error" in got:
            raise Trouble(sync.SAYS.get(got["error"], got["error"]), got["error"])
        return got
    through.app, through.calm = call.app, lambda: vars(through).update(before=lambda *a: None, after=lambda *a: None)
    through.calm()
    monkeypatch.setattr(sync.Server, "call", through)
    monkeypatch.setattr(sync, "AGAIN_S", 0)
    return through


def first(folder, line, name="Laptop") -> Device:
    d = Device(folder, name)
    d.paper = d.sync.set_up("http://localhost", line.app.store.invite(1), name)
    return d


# --- the code of a room comes from the server ------------------------------------------------------------------------
@pytest.mark.parametrize("room", ["ABCDEFGH'; touch x; : '", "ABCDEFGH; touch x #", f"ABCDEFGH&key={b64(bytes(32))}", "ABCDEFG", "abcdefgh", "ABCDEFGU", "ABCD\nFGH", "", None, 5, ["ABCDEFGH"]])
@pytest.mark.parametrize("by_link", [True, False])
def test_only_a_code_is_taken_for_a_code(tmp_path, line, room, by_link):
    laptop = first(tmp_path, line)
    line.before = lambda s, m, path, *a: {"room": room} if path == "/v1/rooms" else None
    with pytest.raises(Trouble, match="don't make sense"):
        LetIn(laptop.sync, by_link)


def test_a_link_says_everything_once():
    key = b64(bytes(32))
    good = f"sotto:join?server=https%3A%2F%2Fa.example&room=ABCDEFGH&key={key}"
    assert read_link(good)["room"] == "ABCDEFGH"
    for wrong in (good + f"&key={key}", good.replace("room=", "room=AAAAAAAA&room="), good.replace("server=", "server=https%3A%2F%2Fb.example&server="), good.replace(f"&key={key}", ""), good.replace(key, "AAAA"),
                  good.replace("ABCDEFGH", "ABCDEFGH%27"), good + "&key="):
        with pytest.raises(Trouble):
            read_link(wrong)


def test_a_code_that_was_typed_wrong_is_never_sent(tmp_path, line):
    first(tmp_path, line)
    asked = []
    line.before = lambda s, m, path, *a: asked.append(path)
    for typed in ("ABCD", "ABCD-EFGHJ", "ABCD-EFG'", ""):
        with pytest.raises(Trouble, match="8 letters"):
            ComeIn(Device(tmp_path, "New").sync, "http://localhost", typed, "New")
    assert not asked


@pytest.mark.parametrize("typed", [[], ["--type"]])
def test_what_is_printed_for_copying_is_one_word_each(monkeypatch, capsys, typed):
    """An address may have almost anything in its path."""
    server = "https://a.example/it's;$(touch x)"
    link = f"sotto:join?server={server}&room=ABCDEFGH&key=x"
    monkeypatch.setattr(sync_cli, "_do", lambda act="", **k: {"link": "" if typed else link, "server": server, "code": "ABCD-EFGH", "stage": ""})
    monkeypatch.setattr(sync_cli, "_meet", lambda s: None)
    assert sync_cli.command(["connect", *typed]) == 0
    said = next(x for x in capsys.readouterr().out.splitlines() if "librewispr sync join" in x)
    assert shlex.split(said) == ["librewispr", "sync", "join", *([server, "ABCD-EFGH"] if typed else [link])]


def test_names_from_elsewhere_cannot_write_on_the_terminal(monkeypatch, capsys):
    bad = "\x1b[2J\x1b]0;x\x07Laptop\r\u202e\nfake"
    state = {"on": True, "server": "https://a.example", "last": "", "history": False, "recordings": False, "unwritten": False, "error": bad, "notices": [bad], "busy": False, "devices": [{"name": bad, "here": False, "seen": ""}]}
    monkeypatch.setattr(sync_cli, "ask", lambda q: {"sync": state})
    assert sync_cli.command([]) == 0
    out = "".join(capsys.readouterr())
    assert "Laptop" in out and not any(c in out for c in "\x1b\x07\r\u202e") and "\nfake" not in out


# --- a device that was stolen, and still belongs ------------------------------------------------------------------------
def boxes(page) -> dict:
    return {d: v["box"] for d, v in page.devices.items()}


def ways(page) -> dict:
    return {w: (v["kind"], v["box"]) for w, v in page.ways.items()}


def write(thief: Device, devices=None, ways_=None, keys=None, new_ways=()) -> sealed.Page:
    """Any page that this device can sign, on the server."""
    s = thief.sync
    page = sealed.write_page(s.me, s.page, s.account, keys or s.keys, devices or boxes(s.page), ways(s.page) if ways_ is None else ways_, int(s.items.get("cursor")), sealed.inventory(s.items.marks()), new_ways)
    assert s._in(lambda: s._post_page(s.server, page, s.items.marks(), int(s.items.get("cursor", 0))))
    return page


@pytest.fixture
def three(tmp_path, line):
    laptop, tablet, stolen = first(tmp_path, line), Device(tmp_path, "Tablet"), Device(tmp_path, "Stolen")
    let_in(laptop, tablet)
    let_in(laptop, stolen)
    laptop.store.add_snippet("iban", "DE00 mine")
    settle(laptop, tablet, stolen)
    for d in (laptop, tablet, stolen):
        d.notices.clear()
    return laptop, tablet, stolen


@pytest.mark.parametrize("change", ["box", "kind"])
def test_the_phrase_keeps_its_key(three, tmp_path, change):
    """Otherwise every new content key would be locked for the thief, and the 12 words would open nothing any more."""
    laptop, tablet, stolen = three
    spy = sealed.new_keys()
    write(stolen, ways_={w: (kind, spy.box) if change == "box" else ("later", box) for w, (kind, box) in ways(stolen.sync.page).items()})
    for d in (laptop, tablet):
        with pytest.raises(Trouble, match="swapped") as e:
            d.round()
        assert e.value.why == "forged"


def test_what_an_earlier_version_let_through_is_noticed(three, monkeypatch):
    laptop, _, stolen = three
    spy, follows = sealed.new_keys(), sealed.follows
    write(stolen, ways_={w: (kind, spy.box) for w, (kind, _) in ways(stolen.sync.page).items()})
    monkeypatch.setattr(sealed, "follows", lambda *a: None)
    laptop.round()
    monkeypatch.setattr(sealed, "follows", follows)
    del laptop.sync.data["checked"]
    laptop.sync._save()
    laptop.again()
    with pytest.raises(Trouble, match="swapped"):
        laptop.round()
