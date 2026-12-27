"""The real app, its window and `librewispr sync`, with a real server and a second device. Run on a throwaway display: python sync_app.py OUTDIR [width]"""
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).parents[1]
sys.path.insert(0, str(HERE))
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
tmp = Path(tempfile.mkdtemp(prefix="sotto-sync-app-"))
for v in ("CONFIG", "DATA", "CACHE"):
    os.environ[f"XDG_{v}_HOME"] = str(tmp / v.lower())

from PySide6.QtCore import QObject  # noqa: E402
from syncing import Device, RealServer  # noqa: E402

from sotto import app  # noqa: E402
from sotto.sync import ComeIn, LetIn, read_link  # noqa: E402

app.Client.check = lambda self, warm=False, about=None: {"ok": True, "llm": True, "message": "", "clean": ""}
server = RealServer(tmp / "server")
a = app.App(["sotto"])
a.config.data.update(name="Sam", setup_done=True, stt_source="builtin")
a.hub.poll.stop()
if len(sys.argv) > 2:
    a.window.setWidth(int(sys.argv[2]))
a.hub.openPage.emit("settings")
s, laptop = a.devices, a.store
slowest = 0.0


def go(seconds: float) -> None:
    global slowest
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        begun = time.monotonic()
        a.qt.processEvents()
        slowest = max(slowest, time.monotonic() - begun)
        time.sleep(0.005)


def until(what, seconds: float = 20):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, f"waited too long. {dict(s.state, qr='')}"
        go(0.05)
    print("ok ", what.__name__ if what.__name__ != "<lambda>" else "")


def section() -> QObject:
    return [c for c in a.window.findChildren(QObject) if c.property("forms") is not None][-1]


def shot(name: str, scroll: bool = True) -> None:
    go(0.4)
    if scroll:
        column = section().parentItem()
        page = column.parentItem().parentItem()
        page.setProperty("contentY", min(section().y() + column.y() - 6, max(0, page.property("contentHeight") - page.height())))
    go(0.3)
    a.window.grabWindow().save(str(out / f"{name}.png"))


def cli(*args: str, say: str = "") -> subprocess.Popen:
    p = subprocess.Popen([sys.executable, "-m", "sotto", "sync", *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    p.stdin.write(say)
    p.stdin.close()
    return p


def said(p: subprocess.Popen, code: int = 0) -> str:
    until(lambda: p.poll() is not None)
    text = p.stdout.read()
    print("   |", text.strip().replace("\n", "\n   | "))
    assert p.returncode == code, p.returncode
    return text


laptop.add_word("Qwen", "quen")
laptop.add_snippet("my calendar link", "https://cal.example.com/sam")
laptop.add("fix the import", "Fix the import for empty rows", "ghostty", 3, 400, True, True, str(HERE.parent))
go(0.5)
shot("off")
section().setProperty("form", "join")
shot("join")
section().setProperty("form", "")
for lost in ("ended", "unknown", "old"):  # as it looks to somebody who finds this
    a.devices._state = {**a.devices._state, "lost": lost, "on": lost != "old", "server": server.url}
    a.devices.changed.emit()
    shot(f"lost {lost}")
a.devices._state = {**a.devices._state, "lost": "", "on": False, "server": ""}
a.devices.changed.emit()
assert "Sync is off" in said(cli())
assert "isn't set up" in said(cli("now"), 1)

s.setUp("sync.example", "", "")  # a slip
until(lambda: not s.state["busy"])
shot("error")
assert s.state["error"] and not s.state["on"]
s.setUp(server.url, server.invite(), "Laptop")
until(lambda: s.state["stage"] == "phrase" and not s.state["busy"])
assert len(s.state["words"].split()) == 12
shot("phrase")
phrase = s.state["words"]
s.dropWords()  # as if LibreWispr was closed now: nobody has said that they are on paper
until(lambda: s.state["on"] and s.state["stage"] == "" and s.state["last"])
assert s.state["words"] == "" and s.state["unwritten"]
shot("unwritten")
assert "haven't written down" in said(cli())
assert "Nothing was changed" in said(cli("words"), 1) and s.state["unwritten"]
assert "12." in said(cli("words", say="y\n")) and not s.state["unwritten"] and "haven't written down" not in said(cli())

s.connectDevice(True)
until(lambda: s.state["qr"])
shot("connect")
s.connectDevice(False)
until(lambda: s.state["code"])
shot("connect-code")
s.connectDevice(True)
until(lambda: s.state["link"])
phone = Device(tmp, "Phone")
result: list = []


def other():
    """The phone, on its own thread."""
    link = read_link(s.state["link"])
    phone2 = Device(tmp, "Phone")
    guest = ComeIn(phone2.sync, link["server"], link["room"], "Phone", link["key"])
    while guest.stage != "done":
        guest.look()
        if guest.stage == "check":
            result.append(guest.number)
            guest.yes()
        time.sleep(0.3)
    phone2.sync.round()
    phone2.sync.items.db.close()
    phone2.store.db.close()


t = threading.Thread(target=other)
t.start()
until(lambda: s.state["stage"] == "check")
shot("check")
assert s.state["number"].replace(" ", "") == result[0]
s.answer(True)
until(lambda: not t.is_alive() and s.state["stage"] == "" and len(s.state["devices"]) == 2)
phone.again()
phone.sync.switch("history", True)
s.switch("history", True)
until(lambda: s.state["history"] and not s.state["busy"])
phone.round()
assert phone.words() == {"Qwen": "quen"} and phone.said() == ["Fix the import for empty rows"]

phone.say("Remember to ask Priyanka about the table saw")
phone.store.add_word("Priyanka")
phone.config.update({"style_notes": {"email": "Never say kind regards"}, "styles": {**phone.config["styles"], "email": "casual"}})
phone.round()
begun = time.monotonic()
s.syncNow()
until(lambda: "Priyanka" in {w["word"] for w in laptop.words()})
until(lambda: a.config["styles"]["email"] == "casual" and a.config["style_notes"]["email"] == "Never say kind regards")
shot("on")
section().setProperty("more", True)
shot("more")
a.hub.set("theme", "dark")
shot("dark")
a.hub.set("theme", "light")
a.window.setProperty("page", 0)
go(0.5)
shot("home", scroll=False)
a.hub.openPage.emit("settings")

laptop.add_word("Anoushka")  # a change here goes out by itself within a few seconds
a.hub.dataChanged.emit()
until(lambda: (phone.round(), "Anoushka" in phone.words())[1], 15)

# the last session, from the other device
phone.say("Now the same for the reader", "C:\\work\\" + HERE.parent.name)
phone.round()
p = subprocess.Popen([sys.executable, "-m", "sotto", "recap"], stdout=subprocess.PIPE, text=True, cwd=HERE.parent)
got = said(p)
assert "on another device, Phone, that has closed" in got and "Now the same for the reader" in got
said(cli())
assert "In" not in said(cli("recordings", "on"))[:3]
assert "leaving it behind" in said(cli("remove", "Phone", say="n\n"), 1) and len(s.state["devices"]) == 2

# a third one joins from the command line of this app: it lets it in, and says no first
stages = []  # the answer is there already, so "check" can be over before anybody looks
s.changed.connect(lambda: stages.append(s.state["stage"]))
p = cli("connect", "--type", say="n\n")
until(lambda: s.state["code"])
tablet = Device(tmp, "Tablet")
guest = ComeIn(tablet.sync, server.url, s.state["code"], "Tablet")
until(lambda: (guest.look() if guest.stage == "waiting" else None, "check" in stages)[1])
assert "Stopped" in said(p, 1)
until(lambda: s.state["stage"] == "" and len(s.state["devices"]) == 2)

# the server goes away: nothing here waits for it
server.stop()
slowest = 0.0
laptop.add_word("Offline")
a.hub.dataChanged.emit()
s.syncNow()
until(lambda: not s.state["busy"] and s.state["error"])
print("    the interface was never held up for more than", round(slowest * 1000), "ms")
assert slowest < 0.25
shot("offline")
got = subprocess.Popen([sys.executable, "-m", "sotto", "recap"], stdout=subprocess.PIPE, text=True, cwd=HERE.parent)
begun = time.monotonic()
assert "Now the same for the reader" in said(got) and time.monotonic() - begun < 6
server.start()
s.syncNow()
until(lambda: not s.state["busy"] and not s.state["error"])

# the phone was stolen
section().setProperty("form", "over")
shot("start over")
section().setProperty("form", "")
s.startOver("")
until(lambda: s.state["stage"] == "phrase" and not s.state["busy"])
shot("start over, the words")
s.wordsWritten()
until(lambda: s.state["stage"] == "" and not s.state["busy"])
shot("start over, done")
assert len(s.state["devices"]) == 1 and s.state["before"] and "have to join again" in said(cli())
try:
    phone.round()
    raise SystemExit("the phone is still in")
except Exception as e:
    assert "started over" in str(e), e
assert "old account is gone" in said(cli("joined")) and not s.state["before"]

# something differed when this one joined, and another one has deleted a lot
s._told.disconnect(s._tell)
s._state = {**s._state, "lot": True, "deleted": "218 dictations and 25 recordings", "aside": [{"day": "Today", "what": "215 dictations and 25 recordings", "first": 1, "last": 2}, {"day": "Yesterday", "what": "3 dictations", "first": 0, "last": 0}], "differ": [{"n": 1, "mine": "Snippet “iban”: DE00 1234 5678 of the laptop", "theirs": "Snippet “iban”: DE00 1234 5678 of the tablet", "private": False},
                                               {"n": 2, "mine": "Dictation: " + "And then we went to the station, because the train was late. " * 3, "theirs": "Dictation: And then we went home", "private": False}, {"n": 3, "mine": "Style for email: formal, No emoji", "theirs": "Deleted", "private": False}]}
s.changed.emit()
shot("differs")
s._state = {**s._state, "lot": False, "differ": []}
s.changed.emit()
shot("deleted, a few", scroll=False)
s._state = {**s._state, "aside": []}
s.changed.emit()
s._told.connect(s._tell)

s.newPhrase()
until(lambda: s.state["stage"] == "phrase" and not s.state["busy"])
shot("new words")
s.dropWords()
until(lambda: s.state["stage"] == "" and not s.state["busy"])
old = s.sync.server.call("GET", "/v3/words")
s.newPhrase()
until(lambda: s.state["stage"] == "phrase" and not s.state["busy"])
s.wordsWritten()
until(lambda: s.state["stage"] == "" and not s.state["busy"])
assert not s.state["error"] and s.sync.server.call("GET", "/v3/words") != old
assert "Stopped" in said(cli("stop"))
assert not s.state["on"] and not (app.DATA_DIR / "sync.json").exists() and {"Qwen", "Priyanka", "Offline"} <= {w["word"] for w in laptop.words()}
shot("stopped")

# joining from this app's side
tablet = Device(tmp, "Tablet2")
tablet.sync.begin("Tablet", server.url, server.invite())
tablet.store.add_word("FromTablet")
tablet.round()
host = LetIn(tablet.sync)
s.join(host.link, "", "Laptop")
s._jobs.put(s._look_here)  # a change from just before it was stopped is only looked at now
until(lambda: (host.look() if host.stage != "check" else None, s.state["stage"] == "check")[1])
shot("guest-check")
s.answer(True)
host.yes()
until(lambda: (host.look() if host.stage != "done" else None, s.state["on"])[1])
until(lambda: "FromTablet" in {w["word"] for w in laptop.words()})
s.stop(True)
until(lambda: not s.state["busy"])
assert server.run("accounts").stdout.count(b"ended") == 2, "the one that was left behind, and this one"
a.qt.quit()
a.devices.shutdown()
server.stop()
print("all fine")
os._exit(0)
