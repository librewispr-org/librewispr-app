"""Is the first sentence of somebody new as quick and as tidy as the later ones? From an empty computer to six dictations, as fast as the window allows, on a hidden Linux display: one under
"Hold the key", one under "Two taps", and the others under "Just talk".
nested.sh python first_sentence.py FOLDER [small]   FOLDER has the files of the models and llama.cpp's archive, with the names that they have on the internet. They are served from this
computer at SOTTO_TEST_MB (25) MB a second, a large speech model that comes last at 3. small: the models for a computer with little memory, instead of what suits this one.
SOTTO_TEST_WAITS=no: somebody who doesn't say their own words in between, but goes on at once."""
import os
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

here = Path(__file__).resolve().parent
tmp = Path(tempfile.mkdtemp(prefix="sotto-sentence-"))
for v in ("CONFIG", "DATA", "CACHE"):
    os.environ[f"XDG_{v}_HOME"] = str(tmp)
os.environ.pop("SOTTO_MODELS", None)
FILES, SMALL, MB = {p.name: p for p in Path(sys.argv[1]).iterdir()}, "small" in sys.argv[2:], float(os.environ.get("SOTTO_TEST_MB", "25"))


def voice(name):
    (tmp / "speech.pcm").write_bytes((here.parent / f"data/{name}.wav").read_bytes()[44:])


class Shop(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        path = FILES[self.path.strip("/")]
        self.send_response(200)
        self.send_header("content-length", str(path.stat().st_size))
        self.end_headers()
        speed = 3 if "cohere-transcribe-2.0-Q8" in path.name else MB
        try:
            with open(path, "rb") as f:
                while part := f.read(round(speed * 100_000)):
                    self.wfile.write(part)
                    time.sleep(0.1)
        except OSError:  # the test is over
            pass


shop = ThreadingHTTPServer(("127.0.0.1", 0), Shop)
threading.Thread(target=shop.serve_forever, daemon=True).start()

from Xlib import XK, X, display  # noqa: E402
from Xlib.ext import xtest  # noqa: E402

from sotto import app, locallm, localstt, sounds, teach  # noqa: E402

fetch = localstt._fetch
localstt._fetch = locallm._fetch = lambda url, *a: fetch(f"http://127.0.0.1:{shop.server_port}/{url.rsplit('/', 1)[1]}", *a)
if SMALL:
    localstt.recommended, locallm.recommended = (lambda *_: "parakeet-small"), (lambda *_: "text-edit-0.8b")
app.microphones = lambda: [{"value": "", "label": "System default"}]
app.rival, sounds.play, teach.account_name = (lambda: ""), (lambda *a: None), (lambda: "Kyra Nguyen")
voice("speech")
a = app.App(sys.argv[:1])
a.config.data.update(mic_command=f"{sys.executable} {here / 'fake_mic.py'} {tmp / 'speech.pcm'}")
d, hub, seen, begun = display.Display(), a.hub, {}, 0.0


def look():
    """When was each thing there for the first time?"""
    now = time.monotonic() - begun
    speech, cleaner = localstt.together(a.config["stt_coming"] or a.config["stt_local"])[0], locallm.recommended()
    settled = not getattr(hub, "_preparing", 0)
    for what, is_so in (("speech model downloaded", lambda: localstt.installed(speech)), ("speech model used once", lambda: localstt.installed(speech) and settled and not hub._jobs.get(speech)),
                        ("clean-up model downloaded", lambda: locallm.installed(cleaner)), ("clean-up model loaded", lambda: locallm.installed(cleaner) and hub._server["llm"] and cleaner not in hub._jobs),
                        ("its first times are over", lambda: "clean-up model loaded" in seen and not getattr(hub.client, "practising", not any(t.name == "sotto-practice" for t in threading.enumerate())))):
        if what not in seen and is_so():
            seen[what] = now
            print(f"{now:6.1f} s  {what}", flush=True)


def pump(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        a.qt.processEvents()
        if begun:
            look()
        if until():
            return True
        time.sleep(0.004)
    return until()


def key(down):
    xtest.fake_input(d, X.KeyPress if down else X.KeyRelease, d.keysym_to_keycode(XK.string_to_keysym("Control_R")))
    d.sync()


def hold(seconds):
    key(True)
    pump(seconds)
    key(False)


def find(text, at=None):
    for c in (at or a.window.contentItem()).childItems():
        if c.isVisible():
            if c.property("text") == text:
                return c
            if got := find(text, c):
                return got


def on():
    """Next, as soon as it can be pressed."""
    ok = pump(400, lambda: find("Next") and find("Next").property("enabled"))
    now = time.monotonic() - begun
    find("Next").click()
    pump(0.2)
    print(f"{now:6.1f} s  Next{'' if ok else ' CAN NOT BE PRESSED'}, to: {next(t for t in ('Your own words', 'Now your own words', 'How your words are written', 'The key and the microphone', 'Hold the key and talk', 'Two taps for hands-free', 'Just talk') if find(t))}", flush=True)


pump(5, lambda: find("Download"))
pump(4)  # nobody clicks before they have read it, and by then the graphics chip is known, on which the choice of the models depends
print(f"         {hub.setup['gb']:.1f} GB: {', '.join((*localstt.together(a.config['stt_local']), locallm.recommended()))}", flush=True)
begun = time.monotonic()
find("Download").click()
pump(2)
on()  # what else it's wanted for
hold(2.5)
on()
if find("Your own words"):
    if os.environ.get("SOTTO_TEST_WAITS") != "no":
        voice("names")
        next(c for c in [a.window.activeFocusItem()] if c).setProperty("text", "Kubernetes, Priya, Tailscale, Anoushka")
        hold(5.2)
        pump(20, lambda: hub.teach.rows)
        voice("speech")
    on()
    on()  # their style
took = []
for n in range(6):
    if n in (1, 2):
        on()
    hub.tries.next()
    hold(5.4)
    if not pump(25, lambda: hub.tries.last):
        print(f"nothing came of sentence {n + 1}", flush=True)
        continue
    last = hub.tries.last
    tidy = "Thursday" in last["text"] and "Friday" not in last["text"]
    took.append(last["seconds"])
    print(f"{time.monotonic() - begun:6.1f} s  sentence {n + 1}: {last['seconds']:.2f} s after the key{'' if tidy else ', NOT TIDIED UP: ' + last['text']}", flush=True)
    pump(1.5)
print(f"load {os.getloadavg()[0]:.1f}, on the processor: {hub.client.local_llm.on_processor}, models {a.config['stt_local']} and {a.config['llm_local']}", flush=True)
a.engine.shutdown()
for model in (hub.client.local, hub.client.local_quick, hub.client.ear, hub.client.local_llm, hub.client.local_big):
    model.close()
shutil.rmtree(tmp, ignore_errors=True)
sys.stdout.flush()
os._exit(0)
