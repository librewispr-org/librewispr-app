"""A formatted snippet, dictated into real programs: what arrives in those that can show it, and in those that can't?
python formatted.py [BROWSER]...      BROWSER: the path of a Chromium or a Firefox. ONLY=Writer: only this one. SOTTO_SHOTS=folder: a picture of each.
On Linux inside `nested.sh quiet.sh`: LibreOffice may be open on the real screen, and would show the new window there."""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LINUX, WINDOWS = sys.platform == "linux", sys.platform == "win32"
assert os.environ.get("CI") or LINUX and os.environ.get("DISPLAY", ":0") != ":0" and os.environ.get("SOTTO_QUIET"), "only on a hidden display, and inside quiet.sh"
sys.path[:0] = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parent)]
tmp, failures = Path(tempfile.mkdtemp(prefix="sotto-formatted-")), []
os.environ.update({f"XDG_{v}_HOME": str(tmp) for v in ("CONFIG", "DATA", "CACHE")}, **({"HOME": str(tmp), "LIBGL_ALWAYS_SOFTWARE": "1"} if LINUX else {}))
from PySide6.QtGui import QGuiApplication  # noqa: E402

from forward import bring  # noqa: E402
from sotto import app, config, debug, text  # noqa: E402

config.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
(config.CONFIG_DIR / "config.json").write_text(json.dumps({"setup_done": True, "setup_seen": True, "sound": "off", "cleanup": False, "stt_source": "server"}))
a = app.App(sys.argv[:1], hidden=True)
a.hub.poll.stop()
e, got, times, here = a.engine, tmp / "got", tmp / "times", Path(__file__).resolve().parent
a.store.add_snippet("my signature", "Best,\n**Zoë Müller**\n[acme.com](https://acme.com/zoe) · *Berlin*\n\nPhone:\t555 0123\n- weekdays\n- **not** at night\n\nBye")
a.store.add_snippet("my calendar", "[my calendar](https://cal.example.com/zoe)")
LETTERS = "See my calendar (https://cal.example.com/zoe) for a time. Best,\nZoë Müller\nacme.com (https://acme.com/zoe) · *Berlin*\n\nPhone:\t555 0123\n- weekdays\n- not at night\n\nBye"
SEEN = {"the link in the sentence": r'See (<[^>]+>)*<a [^>]*href="https://cal\.example\.com/zoe"[^>]*>(<[^>]+>)*my calendar(<[^>]+>)*</a>', "a bold name with its umlauts": r"(?:<b>|<strong>|font-weight:\s?(?:700|bold)[^>]*>)(<[^>]+>)*(?:Zoë Müller|Zo&euml; M&uuml;ller)",
        "the second link": r'href="https://acme\.com/zoe"[^>]*>(<[^>]+>)*acme\.com', "italics": r"(?:<i>|<em>|font-style:\s?italic[^>]*>)(<[^>]+>)*Berlin", "a list": r"<li[^>]*>(<[^>]+>|\s)*weekdays"}


class Page(BaseHTTPRequestHandler):
    """What a page in a browser has in its box."""
    def do_POST(self):
        got.write_bytes(self.rfile.read(int(self.headers["content-length"])))
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_):
        pass


listener = ThreadingHTTPServer(("127.0.0.1", 0), Page)
threading.Thread(target=listener.serve_forever, daemon=True).start()
for kind, field in (("rich", "<div id=t contenteditable style='width:900px;height:400px;border:1px solid'></div>"), ("plain", "<textarea id=t style='width:900px;height:400px'></textarea>")):
    (tmp / f"{kind}.html").write_text(f"<meta charset=utf-8><title>A box that is {kind}</title><style>body{{font:15px sans-serif}}</style>{field}<script>t=document.getElementById('t');t.focus();"
                                      f"t.oninput=()=>fetch('http://127.0.0.1:{listener.server_port}',{{method:'POST',mode:'no-cors',body:t.value||t.innerHTML}})</script>", encoding="utf-8")
box = [sys.executable, str(here / "boxes.py")]
START = {"Qt, rich": [*box, "formats", str(got)], "Qt, plain": [*box, "plain", str(got)]}
if LINUX:
    START |= {"xterm": ["xterm", "-e", sys.executable, str(here / "ttybox.py"), str(got)], "Writer": ["soffice", "--writer", "--norestore", "--nologo", "--nofirststartwizard"]}
for b in sys.argv[1:]:
    for kind in ("rich", "plain"):
        profile, page = tmp / f"{Path(b).stem}-{kind}", (tmp / f"{kind}.html").as_uri()
        profile.mkdir()
        (profile / "user.js").write_text('user_pref("browser.aboutwelcome.enabled", false); user_pref("datareporting.policy.dataSubmissionEnabled", false); user_pref("browser.shell.checkDefaultBrowser", false);')
        START[f"{Path(b).stem}, {kind}"] = [b, *(["--profile", str(profile), "--no-remote", page] if "fox" in b else [f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check", "--disable-gpu", page])]


def pump(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        a.qt.processEvents()
        if until():
            return True
        time.sleep(0.003)
    return bool(until())


def expect(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    ok or failures.append(what)


def said(words):
    return text.expand_snippets(words, a.store.snippets())


def front(when):
    """Whose the keyboard is, for the case that something doesn't arrive."""
    f = e.desktop.focused() or {}
    debug.log(f"test: {when}, in front {f.get('class')!r} {f.get('title')!r}, process {f.get('pid')}")


def story(p, since):
    """What happened, in LibreWispr and in the box, on one clock."""
    ours = [(float(line[:8]), line[9:]) for line in debug.lately() if float(line[:8]) >= since]
    late = time.time() - float(debug.now())
    theirs = [(float(at) - late, f"     the box: {what}") for at, _, what in (line.partition(" ") for line in (times.read_text("utf-8").splitlines() if times.exists() else []))]
    print(f"     the box is process {p.pid}, LibreWispr is {os.getpid()}. The last message: {e.notice!r}")
    for at, what in sorted([*ours, *theirs]):
        print(f"     {at:8.3f} {what}")
    sys.stdout.flush()


def dictate(words):
    """As if it had been said: from here on, everything is real."""
    front("before a dictation")
    s = e._new_session(e.desktop.focused())
    e.pending.append(s)
    e._on_done(s, {"raw": words, "text": said(words), "polished": False})
    pump(9, lambda: not e.working)
    front("typed, or given up")
    pump(1.2, lambda: not e.holding)
    front("after it")


def in_writer():
    """What Writer has, in its own HTML: marked and copied."""
    from Xlib import XK, X, display
    from Xlib.ext import xtest
    d = display.Display()
    pump(3, lambda: not e.holding)
    for name in ("a", "c"):
        codes = [d.keysym_to_keycode(XK.string_to_keysym(n)) for n in ("Control_L", name)]
        for kind, order in ((X.KeyPress, codes), (X.KeyRelease, codes[::-1])):
            for c in order:
                xtest.fake_input(d, kind, c)
        d.sync()
        pump(0.4)
    pump(1.5, lambda: QGuiApplication.clipboard().mimeData().hasHtml())
    return QGuiApplication.clipboard().mimeData().html()


def end(p):
    if WINDOWS:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
    else:
        os.killpg(p.pid, signal.SIGTERM)
        try:
            p.wait(4)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
    pump(1)


for name, cmd in START.items():
    if os.environ.get("ONLY") and os.environ["ONLY"] not in name or not shutil.which(cmd[0]):
        continue
    got.unlink(missing_ok=True)
    times.unlink(missing_ok=True)
    since, before = float(debug.now()), len(failures)
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, "SOTTO_BOX_LOG": str(times)}, **({} if WINDOWS else {"start_new_session": True}))
    if not bring(e.desktop, p, {"Writer": "Writer", "xterm": ""}.get(name, "A box that"), pump, 40):
        expect(False, f"{name}: doesn't come to the front, there is {e.desktop.focused()}")
        end(p)
        continue
    pump(5 if name == "Writer" or not LINUX else 2.5)
    e._moved(False)
    dictate("See my calendar for a time.")
    dictate("My signature")
    pump(1)
    there = in_writer() if name == "Writer" else got.read_text("utf-8", errors="replace") if got.exists() else ""
    if out := os.environ.get("SOTTO_SHOTS"):
        Path(out).mkdir(exist_ok=True)
        picture = str(Path(out) / f"formatted-{re.sub(r'\W+', '-', name).lower()}.png")
        subprocess.run(["screencapture", "-x", picture]) if sys.platform == "darwin" else QGuiApplication.primaryScreen().grabWindow(0).save(picture)
    if "rich" in name or name == "Writer":
        flat = re.sub(r"\s+", " ", there)
        gone = [what for what, rx in SEEN.items() if not re.search(rx, flat, re.I)]
        expect(not gone and "**" not in there and "](" not in there, f"{name}: " + (f"without {', '.join(gone)}: {there}" if gone else "link, bold, italics and list are there"))
    else:
        want = LETTERS if name != "xterm" else said("See my calendar for a time. my signature")
        expect(there.strip() == want, f"{name}: " + ("the signs, for programs that know them" if name == "xterm" else "clean text") + ("" if there.strip() == want else f": {there!r}"))
    if len(failures) > before:
        story(p, since)
    end(p)
shutil.rmtree(tmp, ignore_errors=True)
print("all good" if not failures else f"{len(failures)} failed")
os._exit(bool(failures))
