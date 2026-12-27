"""The model server must not outlive LibreWispr."""
import subprocess
import sys
import threading
import time

import pytest

from sotto import locallm


@pytest.mark.skipif(sys.platform == "win32", reason="uses a script as the server")
def test_quitting_does_not_wait_for_a_model_that_is_still_loading(tmp_path, monkeypatch):
    engine = tmp_path / "llama-server"
    engine.write_text(f"#!{sys.executable}\nimport time; time.sleep(60)")
    engine.chmod(0o755)
    for name, fake in (("root", lambda: tmp_path), ("_engine", lambda since=0: engine), ("installed", lambda name: True)):
        monkeypatch.setattr(locallm, name, fake)
    server, got = locallm.LocalServer(), []
    loading = threading.Thread(target=lambda: got.append(server.ensure("text-edit-0.8b")))
    loading.start()
    while not server.running:
        time.sleep(0.01)
    t = time.monotonic()
    server.close()
    loading.join(5)
    assert time.monotonic() - t < 2 and got == [False] and not server.running
    assert not server.ensure("text-edit-0.8b"), "and it doesn't start again"


def test_the_engine_may_not_fill_the_memory_with_earlier_prompts(tmp_path, monkeypatch):
    """llama.cpp's own default is 8 GB of main memory, on top of the model."""
    started = []

    class Ended:
        pid, returncode, stdin, _handle = 1, 1, None, 0

        def __init__(self, cmd, **_):
            started.append(cmd)

        def poll(self):
            return 1

        kill = wait = lambda self, *_: 1
    monkeypatch.setattr(locallm.subprocess, "Popen", Ended)
    monkeypatch.setattr(locallm, "_engine", lambda since=0: tmp_path / "llama-server")
    monkeypatch.setattr(locallm, "root", lambda: tmp_path)
    for name in locallm._ALL:
        locallm.LocalServer()._launch(name)
        assert int(started[-1][started[-1].index("--cache-ram") + 1]) <= 512
        assert "--sleep-idle-seconds" not in started[-1], "the engine would fall asleep by a clock of its own, and somebody would wait until it's awake"
        assert ("ngram-cache" in started[-1]) == (name not in locallm.NOTES_MODELS), "what comes again is guessed: words in a clean-up, and in a dictation that was listened to in a pause"


@pytest.mark.skipif(sys.platform == "win32", reason="uses a script as the server")
def test_it_starts_behind_a_proxy(tmp_path, monkeypatch):
    """A proxy for the whole computer can't reach a server on this one. Asking it whether the engine is ready would take a minute, and then there was no built-in model."""
    engine = tmp_path / "llama-server"
    engine.write_text(f"#!{sys.executable}\nimport sys\nfrom http.server import BaseHTTPRequestHandler, HTTPServer\n"
                      "class H(BaseHTTPRequestHandler):\n def do_GET(self):\n  self.send_response(200); self.end_headers()\n"
                      "HTTPServer(('127.0.0.1', int(sys.argv[sys.argv.index('--port') + 1])), H).serve_forever()\n")
    engine.chmod(0o755)
    for name, value in (("root", lambda: tmp_path), ("_engine", lambda since=0: engine), ("_file", lambda name: tmp_path / "model"), ("installed", lambda name: True)):
        monkeypatch.setattr(locallm, name, value)
    for v in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    s = locallm.LocalServer()
    try:
        assert s.ensure("text-edit-2b")
    finally:
        s.close()


def test_the_best_notes_model_is_used_unless_another_was_chosen(monkeypatch):
    here = set()
    monkeypatch.setattr(locallm, "installed", lambda m: m in here)
    assert locallm.for_notes() == ""
    here.add("qwen3.5-4b")
    assert locallm.for_notes() == locallm.for_notes("qwen3.5-9b") == "qwen3.5-4b"  # the chosen one was deleted, or is still on its way
    here.add("qwen3.5-9b")
    assert locallm.for_notes() == "qwen3.5-9b" and locallm.for_notes("qwen3.5-4b") == "qwen3.5-4b"


@pytest.mark.parametrize("memory, free, best", [(16, 14, "qwen3.5-4b"), (30, 9, "qwen3.5-4b"), (31, 20, "qwen3.5-9b"), (31, 0, "qwen3.5-4b")])
def test_the_notes_model_has_to_fit_into_what_is_free(monkeypatch, memory, free, best):
    """Next to the models that hear and tidy up. A laptop with 30 GB, of which other programs had 21, was offered the large one."""
    monkeypatch.setattr(locallm, "memory_gb", lambda: memory)
    monkeypatch.setattr(locallm, "free_gb", lambda: free)
    locallm._fits_beside.cache_clear()
    try:
        assert locallm.recommended_for_notes() == best
        monkeypatch.setattr(locallm, "free_gb", lambda: 20 if free < 12 else 1)
        assert locallm.recommended_for_notes() == best, "the next page says the same, whatever was opened or closed meanwhile"
        assert locallm.recommended_for_notes(["cohere-2b", "qwen3.5-9b"]) == "qwen3.5-9b", "somebody has chosen"
    finally:
        locallm._fits_beside.cache_clear()


def test_a_full_disk_is_known_before_the_download(tmp_path, monkeypatch):
    monkeypatch.setattr(locallm, "root", lambda: tmp_path / "not/there/yet")
    for free, room in ((4_000_000_000, False), (6_000_000_000, True)):
        monkeypatch.setattr(locallm.shutil, "disk_usage", lambda at, free=free: type("Disk", (), {"free": free})())
        assert (locallm.no_room("qwen3.5-4b") == "") == room
    assert "GB free" in locallm.no_room("qwen3.5-9b")


# --- one clock, and more than one chance ------------------------------------------------------------------------

@pytest.fixture
def engine(tmp_path, monkeypatch):
    """A stand-in for llama.cpp's server. Files in its folder say how it behaves: "no room" (on the graphics chip), "loading", "deaf",
    and what it does with questions: "errors", "errors on the chip", "errors at first" (until it's started anew) and "mute"."""
    if sys.platform == "win32":
        pytest.skip("uses a script as the server")
    path = tmp_path / "llama-server"
    path.write_text(f"#!{sys.executable} -S\n" + """import os, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
ThreadingHTTPServer.server_bind = TCPServer.server_bind  # or it looks for the computer's name first, which takes many seconds on a Mac
here = lambda name: os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), name))
chip = "none" not in sys.argv
with open(__file__ + ".log", "a") as f: print("chip" if chip else "processor", file=f)
first = len(open(__file__ + ".log").readlines()) == 1
if chip and here("no room"): sys.exit(1)
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        while here("deaf"): pass
        self.send_response(503 if here("loading") else 200); self.end_headers()
    def do_POST(self):
        self.rfile.read(int(self.headers["content-length"]))
        while here("mute"): pass
        bad = here("errors") or chip and here("errors on the chip") or first and here("errors at first")
        self.send_response(500 if bad else 200); self.send_header("content-length", "2"); self.end_headers(); self.wfile.write(b"{}")
    def log_message(self, *a): pass
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), H).serve_forever()
""")
    path.chmod(0o755)
    for name, value in (("root", lambda: tmp_path), ("_engine", lambda since=0: path), ("_file", lambda name: tmp_path / "model"), ("installed", lambda name: True), ("ON_PROCESSOR", set())):
        monkeypatch.setattr(locallm, name, value)
    made = []

    def server(**options):
        made.append(locallm.LocalServer(**options))
        return made[-1]
    server.folder = tmp_path
    server.starts = lambda: (tmp_path / "llama-server.log").read_text().split()
    yield server
    for s in made:
        s.close()


def until(what, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not what():
        time.sleep(0.01)
    return what()


def test_a_model_never_leaves_while_somebody_waits_for_it(engine):
    """Notes on a slow computer take longer than the five minutes after which the model goes when nobody uses it."""
    s = engine(idle=0.4)
    assert s.ensure("qwen3.5-4b")
    with s.busy():
        time.sleep(0.7)
        assert s.running
    time.sleep(0.2)
    assert s.running and until(lambda: not s.running, 1), "the time without use begins after the answer"
    assert s.ensure("qwen3.5-4b")
    with s.busy():
        s.stop()
        assert not s.running, "but whoever says so ends it at once"


def test_one_failure_with_the_graphics_chip_is_not_for_ever(engine, monkeypatch):
    (engine.folder / "no room").touch()
    s = engine()
    assert s.ensure("cohere-2b") and s.on_processor
    (engine.folder / "no room").unlink()
    assert s.ensure("cohere-2b") and s.on_processor and engine.starts() == ["chip", "processor"], "not at once"
    assert any(getattr(t, "interval", 0) == locallm.AGAIN_S + 1 for t in threading.enumerate()), "but later, by itself"
    monkeypatch.setattr(locallm, "AGAIN_S", -1)  # and this is later
    with s.busy():
        s._try_again()
        assert s.ensure("cohere-2b") and s.on_processor, "nobody loses an answer over it"
    s._try_again()
    assert s.running and not s.on_processor and engine.starts() == ["chip", "processor", "chip"]


def test_a_driver_that_always_crashes_is_tried_three_times(engine, monkeypatch):
    monkeypatch.setattr(locallm, "AGAIN_S", -1)
    monkeypatch.setattr(locallm.LocalServer, "_try_again", lambda self: None)
    (engine.folder / "no room").touch()
    s = engine()
    for _ in range(5):
        assert s.ensure("cohere-2b") and s.on_processor
    assert engine.starts() == ["chip", "processor"] * 3


def test_a_model_that_doesnt_start_at_all_says_so(engine, monkeypatch):
    s, begins = engine(), locallm.children.start
    monkeypatch.setattr(locallm.LocalServer, "_try_again", lambda self: None)
    monkeypatch.setattr(locallm.children, "start", lambda cmd, **how: begins([sys.executable, "-c", "raise SystemExit(1)"], **how))
    assert not s.ensure("cohere-2b") and s.stuck == "broken"

    def refused(*_, **__):
        e = OSError(22, "An Application Control policy has blocked this file")
        e.winerror = 4551
        raise e
    monkeypatch.setattr(locallm.children, "start", refused)
    assert not s.ensure("cohere-2b") and s.stuck == "blocked"
    monkeypatch.setattr(locallm.children, "start", begins)
    assert s.ensure("cohere-2b") and not s.stuck


def test_nothing_of_the_last_session_is_in_the_way(engine, monkeypatch):
    """Until 0.10, a list of the servers was kept, and Windows was asked about each of them. The German answer has an umlaut that Python couldn't read, so there was no text, and the start broke off
    halfway: no clean-up from the second start on, and nobody was told."""
    asked = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **how: asked.append(cmd) or subprocess.CompletedProcess(cmd, 0, None, ""))
    for left in ("[[999999, 999998]]", "[[1, 1]]", "rubbish", ""):
        (engine.folder / "running.json").write_text(left)
        s = engine()
        assert s.ready("text-edit-2b", 5) and s.loaded and not s.stuck and not (engine.folder / "running.json").exists(), "nor does it stay behind"
        s.close()
    assert not asked


@pytest.mark.parametrize("trouble, said", [(AttributeError("'NoneType' object has no attribute 'strip'"), "broken"), (UnicodeDecodeError("cp1252", b"\x81", 0, 1, ""), "broken"), (PermissionError(13, ""), "blocked")])
def test_a_start_that_breaks_off_halfway_leaves_nothing_behind(engine, monkeypatch, trouble, said):
    s, begun, begins = engine(), [], locallm.children.start
    monkeypatch.setattr(locallm.children, "start", lambda *a, **how: begun.append(begins(*a, **how)) or begun[-1])

    def breaks(*a, **k):
        raise trouble
    with monkeypatch.context() as m:
        m.setattr(locallm.httpx, "get", breaks)
        since = time.monotonic()
        assert not s.ready("text-edit-2b", 5) and time.monotonic() - since < 3, "nobody waits for something that isn't coming"
        assert s.stuck == said and not s.running and begun[0].poll() is not None
    assert s.ready("text-edit-2b", 5) and not s.stuck, "the next dictation tries again"


def test_a_first_try_that_fails_is_no_failed_start(engine):
    s = engine()
    s.first = lambda: 1 / 0
    assert s.ensure("cohere-2b") and not s.on_processor and engine.starts() == ["chip"]


def test_a_slow_load_is_no_failure(engine, monkeypatch):
    slow = 3 if sys.platform == "darwin" else 1  # GitHub's Macs take a while to start anything
    monkeypatch.setattr(locallm, "SILENT_S", 0.6 * slow)
    (engine.folder / "loading").touch()
    threading.Timer(1.5 * slow, (engine.folder / "loading").unlink).start()
    s, begun = engine(), time.monotonic()
    assert s.ensure("cohere-2b") and not s.on_processor and time.monotonic() - begun > 1.4 * slow and engine.starts() == ["chip"]
    monkeypatch.setattr(locallm, "SILENT_S", 0.3)
    (engine.folder / "deaf").touch()
    assert not engine().ensure("cohere-2b"), "one that says nothing at all hangs"


def test_two_models_that_need_the_same_engine_fetch_it_once(tmp_path, monkeypatch):
    fetched, both = [], ("text-edit-2b", "text-edit-0.8b")

    def fetch(url, to, sha, step, stopped):
        part = to.with_name(to.name + ".part")
        with open(part, "x") as f:  # two of them into one file would damage each other's
            time.sleep(0.5)
            f.write("x")
        fetched.append(to.name)
        part.rename(to)

    class Packed:
        def __init__(self, path):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def extractall(self, to, **_):
            to.mkdir()
            (to / ("llama-server.exe" if locallm.WINDOWS else "llama-server")).write_text("")
    monkeypatch.setattr(locallm, "root", lambda: tmp_path)
    monkeypatch.setattr(locallm, "_fetch", fetch)
    monkeypatch.setattr(locallm, "_runtime", lambda: (13683, "x.tar.gz", "", 1))
    monkeypatch.setattr(locallm.tarfile, "open", Packed)
    both_at_once = [threading.Thread(target=locallm.download, args=(name, lambda *a: None)) for name in both]
    for t in both_at_once:
        t.start()
    time.sleep(0.05)
    locallm.download("text-edit-2b", lambda *a: None, stopped=lambda: True)
    assert not fetched, "Cancel doesn't wait for the other one"
    for t in both_at_once:
        t.join(5)
    assert all(map(locallm.installed, both)) and sum("bin" in name for name in fetched) == 1


def test_a_model_is_used_once_before_anybody_needs_it(engine):
    s, done = engine(), []
    s.first = lambda: done.append(s.running)
    assert s.ensure("cohere-2b") and s.ensure("cohere-2b") and done == [True]
    s.stop()
    with s.busy():
        assert s.ensure("cohere-2b") and done == [True], "somebody waits already, so it's their turn at once"


# --- an engine that runs, but is no good -----------------------------------------------------------------------------

def anew(s, what="", error=True):
    """A question went wrong, and it has been looked into."""
    s.unanswered(error)
    assert until(lambda: not s._looking, 15)


@pytest.mark.parametrize("trouble, starts, there", [("errors at first", ["chip", "chip"], True), ("errors on the chip", ["chip", "chip", "processor"], True), ("errors", ["chip", "chip", "processor"], False)])
def test_an_engine_that_only_answers_errors_is_started_anew(engine, trouble, starts, there):
    """After the driver of the graphics chip was reset, it went on running, and no text was cleaned up until the next start of LibreWispr."""
    (engine.folder / trouble).touch()
    s = engine()
    assert s.ensure("text-edit-2b")
    anew(s)
    assert engine.starts() == starts and s.ready("text-edit-2b", 5) is there and s.stuck == ("" if there else "silent")
    assert engine.starts() == starts, "if that doesn't help, it's left alone, and nobody waits for it"


def test_starting_it_anew_has_an_end(engine, monkeypatch):
    monkeypatch.setattr(locallm, "AGAIN_S", 0)
    monkeypatch.setattr(locallm.LocalServer, "_try_again", lambda self: None)
    (engine.folder / "errors").touch()
    s = engine()
    for _ in range(5):
        if s.ensure("text-edit-2b"):
            anew(s)
        assert s.stuck == "silent"
    assert len(engine.starts()) == 9, "three times it was tried once more, some minutes later"
    (engine.folder / "errors").unlink()
    assert s.ensure("text-edit-0.8b") and not s.stuck, "another model may do better"


def test_one_that_is_only_busy_stays(engine):
    s = engine()
    assert s.ensure("text-edit-2b")
    pid = s._proc.pid
    s.unanswered()
    assert not s._looking, "one text that came too late says nothing"
    s.answered()
    s.unanswered()
    assert not s._looking
    anew(s, error=False)
    assert s._proc.pid == pid and engine.starts() == ["chip"]


def test_one_that_says_nothing_at_all_is_started_anew(engine, monkeypatch):
    monkeypatch.setattr(locallm, "ANSWERS_S", 0.5)
    s = engine()
    assert s.ensure("text-edit-2b")
    (engine.folder / "mute").touch()
    s.unanswered()
    s.unanswered()
    begun = time.monotonic()
    assert s._looking and not s.ready("text-edit-2b", 5) and time.monotonic() - begun < 0.2, "nobody waits for it meanwhile"
    (engine.folder / "mute").unlink()
    assert until(lambda: not s._looking, 15) and s.ready("text-edit-2b", 5)
