"""The server client against a small fake server."""
import json
import socket
import threading
import time
from contextlib import nullcontext, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import httpx
import pytest

from sotto import client as clients
from sotto import localstt
from sotto.client import Client, ServerError
from sotto.config import Config
from sotto.learn import Personal, Term

PCM = b"\0\0" * 16000


class Fake(BaseHTTPRequestHandler):
    seen: list = []
    picky = False  # refuse temperature and max_tokens, as current reasoning models do
    reply = "Send it by Thursday."
    waits: dict = {}  # how long somebody with this key has to wait

    def log_message(self, *a):
        pass

    def _send(self, code, body, kind="application/json"):
        self.send_response(code)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(200, json.dumps({"data": [{"id": "models/b"}, {"id": "a"}]}).encode())

    def do_POST(self):
        body = self.rfile.read(int(self.headers["content-length"]))
        if self.path.endswith("/audio/transcriptions"):
            Fake.seen.append(("stt", self.headers.get("authorization"), b"RIFF" in body))
            return self._send(200, b'{"text": " send it by friday  no wait thursday "}')
        d = json.loads(body)
        Fake.seen.append(("chat", self.headers.get("authorization"), d))
        if Fake.picky and "temperature" in d:
            return self._send(400, b'{"error": "temperature"}')
        time.sleep(Fake.waits.get(self.headers.get("authorization"), 0))
        reply = Fake.reply if isinstance(Fake.reply, str) else Fake.reply.pop(0)
        pieces = [reply[i:i + 4] for i in range(0, len(reply), 4)] if len(reply) > 400 else [reply]
        chunks = [{"choices": [{"delta": {"content": w}}]} for w in ("<think>hm</think>", *pieces)]
        self._send(200, b"".join(b"data: " + json.dumps(c).encode() + b"\n\n" for c in chunks) + b"data: [DONE]\n\n", "text/event-stream")


@pytest.fixture
def client(tmp_path):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    Fake.seen, Fake.picky, Fake.reply, Fake.waits = [], False, "Send it by Thursday.", {}
    c = Config(tmp_path / "c.json")
    url = f"http://127.0.0.1:{srv.server_port}/v1"
    c.update({"stt_source": "server", "stt_url": url, "stt_key": "sk", "stt_model": "m", "llm_source": "server", "llm_url": url, "llm_key": "lk", "llm_model": "q"})
    yield Client(c)
    srv.shutdown()


def test_speech_then_cleanup(client):
    assert client.check()["ok"] and client.llm_ready
    heard = client.transcribe(PCM)
    assert heard == "send it by friday no wait thursday"
    assert client.clean(heard, "other", "formal", Personal()) == ("Send it by Thursday.", True)
    assert [s[:2] for s in Fake.seen] == [("stt", "Bearer sk"), ("chat", "Bearer lk")]


def test_with_clean_up_off_the_server_still_edits(client):
    """It said that its model wasn't available: whether the server is there was only looked at for the clean-up."""
    client.config.set("cleanup", False)
    assert client.check()["ok"] and client.can_edit and not client.polisher
    assert client.edit("make it shorter", "Could you please send it by Thursday?", "other", Personal()) == "Send it by Thursday."


def test_models_that_refuse_settings_are_asked_again_plainly(client):
    Fake.picky = True
    assert client.polish("send it by friday no wait thursday", "other", "formal", []) == "Send it by Thursday."
    client.polish("send it by friday no wait thursday", "other", "formal", [])
    assert ["temperature" in s[2] for s in Fake.seen] == [True, False, False], "it should only learn this once"


def test_the_built_in_model_stands_in_when_the_server_is_away(client, monkeypatch):
    from sotto import locallm
    client.config.set("llm_guard", "big-model")  # which this server doesn't have loaded
    assert client.check()["clean"] == "unloaded" and client.polisher == ""
    monkeypatch.setattr(locallm, "installed", lambda n: n == "text-edit-0.8b")
    assert client.check()["clean"] == "standby" and client.polisher == "builtin"
    monkeypatch.setattr(client.local_llm, "ready", lambda name, *_: name == "text-edit-0.8b")
    client.local_llm.url, client.local_llm.key = client.config["llm_url"], "local"
    assert client.clean("send it by friday no wait thursday", "chat", "casual", Personal([Term("Qwen", uses=1)])) == ("Send it by Thursday", True)
    _, key, body = Fake.seen[-1]
    assert key == "Bearer local" and body["messages"][1]["content"] == "<transcript>\nsend it by friday no wait thursday\n</transcript>"
    assert "Qwen" in body["messages"][0]["content"] and "personal chat" in body["messages"][0]["content"]


def test_a_server_that_keeps_somebody_waiting_is_relieved(client, monkeypatch):
    """It was busy with something else, and every dictation waited five seconds for it, only to come out as it was heard."""
    from sotto import locallm
    client.check()
    Fake.waits = {"Bearer lk": 3}
    begun = time.monotonic()
    assert client.clean("send it by friday no wait thursday", "chat", "casual", Personal())[1] and 2 < time.monotonic() - begun, "nobody else is there"
    monkeypatch.setattr(locallm, "installed", lambda n: n == "text-edit-0.8b")
    monkeypatch.setattr(client.local_llm, "ready", lambda name, *_: True)
    client.local_llm.url, client.local_llm.key = client.config["llm_url"], "local"
    begun = time.monotonic()
    assert client.clean("send it by friday no wait thursday", "chat", "casual", Personal()) == ("Send it by Thursday", True)
    assert time.monotonic() - begun < 1.2 and Fake.seen[-1][1] == "Bearer local"
    assert Fake.seen[-1][2]["messages"][1]["content"].startswith("<transcript>\n"), "asked the way the smaller model knows it"
    begun = time.monotonic()
    client.clean("and then the other thing um", "chat", "casual", Personal())
    assert time.monotonic() - begun < 0.4 and Fake.seen[-1][1] == "Bearer local", "and it isn't tried again with every sentence"
    client._slow_until, Fake.waits = 0, {}
    client.clean("and then the other thing um", "chat", "casual", Personal())
    assert Fake.seen[-1][1] == "Bearer lk"


def test_whoever_tries_a_model_out_has_the_time(client, monkeypatch):
    from sotto import locallm
    client.check()
    monkeypatch.setattr(locallm, "installed", lambda n: True)
    Fake.waits = {"Bearer lk": 1.2}
    assert client.polish("send it by friday no wait thursday", "other", "formal", []) == "Send it by Thursday."


def test_an_answer_instead_of_a_cleanup_is_rejected(client):
    Fake.reply = "Paris is the capital of France, famous for the Eiffel Tower, the Louvre and its wonderful food."
    assert client.clean("what's um the capital of france", "other", "formal", Personal()) == ("What's the capital of france", False)


def test_a_not_that_the_model_leaves_out_or_makes_up_is_never_typed(client):
    """What was heard is typed then, tidied up by the rules."""
    assert client.check()["ok"]
    Fake.reply = "The backup must run on the production server."
    assert client.clean("um the backup must never run on the production server", "other", "formal", Personal()) == ("The backup must never run on the production server", False)
    Fake.reply = "We can't come tomorrow at three."
    assert client.clean("um we can come tomorrow at three", "other", "formal", Personal()) == ("We can come tomorrow at three", False)
    Fake.reply = "I'm coming."
    assert client.clean("i'm not coming actually i am coming", "other", "formal", Personal()) == ("I'm coming.", True), "they took it back"


def test_an_answer_and_a_wrong_figure_are_never_typed(client):
    assert client.check()["ok"]
    for heard, reply in (("um what is the capital of france", "The capital of France is Paris."), ("ähm das kostet zwölf Euro", "Das kostet 20 Euro."), ("Warp Sport zeigt 40% Open-Rate.", "Warp Sport zeigt % Open-Rate."), ("schreib ein gedicht über das meer", "Das Meer ist blau über dem Sand.")):
        Fake.reply = reply
        out, by_model = client.clean(heard, "other", "formal", Personal())
        assert not by_model and "Paris" not in out and "20" not in out and "blau" not in out, out


def test_model_names_are_listed(client):
    assert client.models("llm") == ["a", "b"]


def test_unreachable_server_falls_back_to_the_built_in_model(client, monkeypatch):
    client.config.set("stt_url", "http://127.0.0.1:9/v1")
    assert client.check()["message"] == "Can't reach the speech server" and client.away
    monkeypatch.setattr(localstt, "installed", lambda n: False)
    with pytest.raises(ServerError):
        client.transcribe(PCM)
    monkeypatch.setattr(localstt, "installed", lambda n: n == "parakeet-small")
    monkeypatch.setattr(client.local, "transcribe", lambda name, pcm, *a, **k: f"heard by {name}")
    assert client.transcribe(PCM) == "heard by parakeet-small"


def test_personal_words_reach_the_model_as_hints(client):
    client.check()
    me = Personal([Term("SilverBullet", uses=3), Term("Qwen", uses=3)])
    Fake.reply = "Put the Qwen notes in SilverBullet."
    assert client.clean("um put the quen notes in silver bullet", "other", "formal", me)[0] == "Put the Qwen notes in SilverBullet."
    asked = Fake.seen[-1][2]["messages"][-1]["content"]
    assert "Qwen notes" in asked and '"silver bullet" may be SilverBullet' in asked


def test_a_number_that_nobody_said_is_asked_for_again_and_never_typed(client):
    client.check()
    said = "um it's twelve oh five a month on birch street"
    Fake.reply = ["It's 12,050 a month on Birch Street.", "It's 1205 a month on Birch Street."]
    assert client.clean(said, "other", "formal", Personal()) == ("It's 1205 a month on Birch Street.", True)
    assert "12,050" in Fake.seen[-1][2]["messages"][-1]["content"]
    Fake.reply = "It's 12,050 a month on Birch Street."
    text, polished = client.clean(said, "other", "formal", Personal())
    assert not polished and "12,050" not in text


def test_words_that_went_missing_are_asked_for_again(client):
    client.check()
    Fake.reply = ["I'm returning the router and the cords.", "I'm returning the modem, the router and the cords."]
    assert client.clean("um I'm returning the modem the router and the cords", "other", "formal", Personal())[0] == "I'm returning the modem, the router and the cords."


@pytest.fixture
def proxy(monkeypatch):
    """A proxy for the whole computer, as companies have them. It answers everything with a page of its own."""
    asked = []

    class Proxy(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.rfile.read(int(self.headers.get("content-length") or 0))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<html>Not allowed here</html>")
        do_POST = do_GET

        def log_message(self, *a):
            pass
    p = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    threading.Thread(target=p.serve_forever, daemon=True).start()
    for v in ("no_proxy", "NO_PROXY", "HTTP_PROXY", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{p.server_port}")
    yield asked
    p.shutdown()


def test_a_proxy_gets_nothing_that_stays_on_this_computer(proxy, client, monkeypatch):
    monkeypatch.setattr(localstt, "installed", lambda m: False)  # GitHub has a speech model, which would stand in for the server that can't be reached
    from types import SimpleNamespace

    from sotto import sync
    c, port = client.config, client.config["stt_url"].split(":")[2].split("/")[0]
    for host in ("127.0.0.1", "localhost"):
        c.data.update(stt_url=f"http://{host}:{port}/v1")
        assert Client(c).transcribe(PCM) == "send it by friday no wait thursday"
    assert Client(c).polish("so send it by friday no wait thursday", "other", "formal", []) == "Send it by Thursday."
    r = localstt.Recognizer()
    r._server = lambda name: SimpleNamespace(url=f"http://127.0.0.1:{port}/v1", key="k", stop=lambda: None)
    assert r._listen("cohere-2b", PCM, "").split() == "send it by friday no wait thursday".split()
    assert sync.Server(f"http://localhost:{port}").call("GET", "/health")["data"]
    assert proxy == []
    c.data["stt_url"] = "http://192.0.2.7/v1"
    with pytest.raises(ServerError):
        Client(c).transcribe(PCM)
    assert proxy and all(p.startswith("http://192.0.2.7/") for p in proxy), "what goes through the network still follows the computer's settings"


def test_a_connection_that_drops_as_it_is_used_is_made_again(tmp_path):
    """llama.cpp closes a kept-alive connection now and then, just as the next question arrives."""
    body = b'data: {"choices": [{"delta": {"content": "Yes."}}]}\n\ndata: [DONE]\n\n'
    door, answered, dropped = socket.create_server(("127.0.0.1", 0)), [], []

    def serve():
        while True:
            c, _ = door.accept()
            for turn in (1, 2):  # the second question on the same connection is read, and then there's silence
                got = b""
                while b"\r\n\r\n" not in got or len(got.split(b"\r\n\r\n", 1)[1]) < int(got.lower().split(b"content-length: ")[1].split(b"\r\n")[0]):
                    if not (more := c.recv(65536)):
                        break
                    got += more
                if turn == 1 and got:
                    c.sendall(b"HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\ncontent-length: %d\r\n\r\n" % len(body) + body)
                    answered.append(1)
                else:
                    dropped.append(1)
            c.close()
    threading.Thread(target=serve, daemon=True).start()
    c = Client(Config(tmp_path / "config.json"))
    c._editor_up = lambda: True
    c.config.data.update(llm_source="server", llm_url=f"http://127.0.0.1:{door.getsockname()[1]}/v1", llm_model="big")
    assert [c.ask([{"role": "user", "content": "?"}], 50) for _ in range(4)] == ["Yes."] * 4 and dropped


def test_a_model_that_gets_stuck_on_a_chart(client):
    """It drew the bars of a timeline with blocks and didn't stop. What it had written before that is kept, and nobody waits for the rest."""
    head = "# Schedule\n\n| | Jan 4 | Jan 5 |\n|---|---|---|\n"
    Fake.reply = head + "| Testing | " + "\u2588" * 4000
    assert client.look(b"x", "What is on it?") == head
    long = "# A page\n\n" + "\n".join(f"- Point {i} says something about {i * 7 % 13} other things" for i in range(40))
    Fake.reply = long
    assert client.look(b"x", "What is on it?") == long


def test_stuck():
    from sotto.text import stuck
    assert stuck("") is None and stuck("ha " * 50) is None and stuck("ha " * 200) == 0
    assert not stuck("|" + "---|" * 30) and not stuck("- one\n- two\n" + "".join(f"- number {i}\n" for i in range(99)))
    assert stuck("Title\nsame line\n" + "again and again\n" * 30) == len("Title\nsame line\n")


# --- the first times are over before anybody waits ---------------------------------------------------------------

@pytest.fixture
def practising(tmp_path, monkeypatch):
    c = Client(Config(tmp_path / "c.json"))
    c.done, c.taking = [], 0.0
    c.local_llm = SimpleNamespace(key="a", url="http://127.0.0.1:1/v1", running=True, on_processor=False, busy=nullcontext, turn=threading.Lock(), answered=lambda: None, unanswered=lambda *a, **k: None)

    def ask(question, patience, over):
        end, body = time.monotonic() + c.taking, json.loads(question.content)
        while not over() and time.monotonic() < end:
            time.sleep(0.005)
        if over():
            raise clients.line.TakenBack
        c.done.append(len(body["prompt"]) if "prompt" in body else body["messages"][-1]["content"])
        yield b""
    monkeypatch.setattr(clients.line, "ask", ask)
    return c


def test_a_new_model_is_given_every_size_once(practising):
    practising.practise()
    assert practising.done[:13] == [150 + n for n in range(1, 14)] and len(practising.done) == 13 + len(clients.PRACTICE), "what a text needs comes first"
    practising.done.clear()
    practising.local_llm.on_processor = True
    practising.practise()
    assert not practising.done, "a processor has no first times"


def test_practising_steps_aside_only_while_a_model_is_wanted(practising, monkeypatch):
    """The driver builds its programs on the processor, so somebody who is still talking isn't held up. A model that has to hear or tidy something is."""
    monkeypatch.setattr(clients, "MAKE_WAY_S", 1.5)
    practising.taking = 0.03
    t = threading.Thread(target=practising.practise)
    t.start()
    time.sleep(0.08)
    with practising._first():
        time.sleep(0.03)
        n = len(practising.done)
        assert 0 < n < clients.SIZES and not practising.local_llm.turn.locked(), "in the middle of something, it hangs up"
        time.sleep(0.2)
        assert len(practising.done) == n
    end = time.monotonic() + 3
    while len(practising.done) < clients.SIZES and time.monotonic() < end:
        time.sleep(0.005)
    time.sleep(0.1)
    assert len(practising.done) == clients.SIZES, "it goes on at once with what ordinary texts need, and not with the rest: one step of that would hold up the next text for seconds"
    t.join(4)
    assert len(practising.done) == 13 + len(clients.PRACTICE)


def test_what_ordinary_texts_need_is_there_soon_also_with_somebody_who_never_stops(practising):
    """In every gap it can only begin, and is interrupted again."""
    practising.taking, practising._learning, over = 0.06, 1, threading.Event()

    def talks():
        while not over.is_set():
            with practising._first():
                time.sleep(0.02)
            time.sleep(0.03)
    talker = threading.Thread(target=talks, daemon=True)
    talker.start()
    threading.Thread(target=practising.practise, daemon=True).start()
    end = time.monotonic() + 8
    while practising.practising and time.monotonic() < end:
        time.sleep(0.01)
    assert not practising.practising and len(practising.done) == clients.SIZES
    practising.local_llm.key = "ended"
    over.set()
    talker.join(1)


def test_giving_up_on_a_cold_model_says_nothing_about_it(practising, monkeypatch):
    """Two texts in a row without an answer have it looked into, and maybe started anew. Then all the first times would begin again."""
    c, noted = practising, []
    monkeypatch.setattr(clients.Client, "_built_in", lambda s: "text-edit-2b")
    c.config.data.update(cleanup=True, llm_source="builtin")
    c.local_llm.loaded, c.local_llm.fresh, c.taking = True, False, 5
    c.local_llm.unanswered = lambda error=False: noted.append("error" if error else "nothing")
    c._learning = 1
    soon = time.monotonic() + 0.05
    assert c._stream({"prompt": "x"}, 10, builtin=True, until=lambda: soon) == (0, None) and noted == []
    c._learning, soon = 0, time.monotonic() + 0.05
    assert c._stream({"prompt": "x"}, 10, builtin=True, until=lambda: soon) == (0, None) and noted == ["nothing"], "a warm one should have answered"
    noted.clear()

    def hangs(*a):
        raise clients.httpx.ReadTimeout("It takes too long")
        yield
    monkeypatch.setattr(clients.line, "ask", hangs)
    monkeypatch.setattr(clients, "MAKE_WAY_S", 0)
    c.practise()
    assert noted[:2] == ["nothing", "nothing"], "but one that hangs is noticed while it practises"


def test_what_a_dictation_wants_from_a_model_comes_first(client, monkeypatch):
    seen = []
    ear = SimpleNamespace(transcribe=lambda *a, **k: seen.append(len(client._needed)) or "so", peek=lambda *a: seen.append(len(client._needed)) or "so", loaded=lambda name: False)
    client.local = client.local_quick = ear
    monkeypatch.setattr(clients.Client, "quick", "cohere-nano")
    monkeypatch.setattr(clients.localstt, "installed", lambda name: True)
    client.config.data.update(stt_source="builtin", cleanup=True, llm_source="builtin")
    client.transcribe(bytes(32000)), client.transcribe_quickly(bytes(32000)), client.peek(bytes(32000), "", lambda: True), client.peek_quickly(bytes(32000), lambda: True)
    monkeypatch.setattr(clients.Client, "_built_in", lambda s: "text-edit-2b")
    monkeypatch.setattr(client, "polish", lambda *a, **k: seen.append(len(client._needed)) and None)
    client.clean("send it by friday no wait thursday", "other", "formal", Personal())
    assert seen == [1] * 5 and not client._needed


def test_a_cold_model_is_one_that_was_never_used(client, monkeypatch):
    monkeypatch.setattr(clients.Client, "_built_in", lambda s: "text-edit-2b")
    client.config.data.update(cleanup=True, llm_source="builtin")
    for loaded, fresh, learning, cold in ((False, False, 0, True), (True, True, 0, True), (True, False, 1, True), (True, False, 0, False)):
        client.local_llm = SimpleNamespace(loaded=loaded, fresh=fresh)
        client._learning = learning
        assert client.cold is cold
    client._learning = 1
    client.config.data["cleanup"] = False
    assert not client.cold, "nobody waits for it anyway"


def test_it_can_be_known_when_the_first_times_are_over(practising, monkeypatch):
    c, told = practising, []
    c.practised, c.local_llm.fresh, c.taking = (lambda: told.append(len(c.done))), True, 0.01
    c.local_llm.ensure = lambda name: True
    monkeypatch.setattr(c, "_stream", lambda *a, **k: None)
    assert not c.practising
    c.warm_up()
    assert c.practising and not c.local_llm.fresh
    c.warm_up()  # with each dictation. It isn't new any more
    end = time.monotonic() + 5
    while c.practising and time.monotonic() < end:
        time.sleep(0.005)
    assert not c.practising and c.learned == 1 and clients.SIZES <= len(c.done) < 13 + len(clients.PRACTICE), "what ordinary texts need is enough. The rest follows"
    while len(told) <= clients.SIZES and time.monotonic() < end:
        time.sleep(0.005)
    assert told == [*range(1, clients.SIZES + 1), 13 + len(clients.PRACTICE)], "each step of it is told, and the end"


def test_nobody_practises_with_a_model_that_was_started_anew(practising, monkeypatch):
    practising.taking = 0.05
    threading.Timer(0.12, lambda: setattr(practising.local_llm, "key", "b")).start()
    practising.practise()
    assert len(practising.done) < 5, "that one does it by itself"


# --- the first dictation after a start ------------------------------------------------------------------------------

class Ear:
    """Loads a model when it's told to, and then has it."""

    def __init__(self, log, slow=()):
        self.log, self.slow, self.name = log, slow, ""

    def load(self, name):
        if name != self.name:
            self.log.append(f"load {name}")
            self.name = ""
            time.sleep(0.5 if name in self.slow else 0)
            self.name = name
            self.log.append(f"{name} is there")

    def loaded(self, name):
        return self.name == name

    def transcribe(self, name, pcm, *a, **k):
        self.load(name)
        return f"heard by {name}"


@pytest.fixture
def two(tmp_path, monkeypatch):
    """The large speech model and the quick one, and one for clean-up."""
    from sotto import locallm
    monkeypatch.setattr(locallm, "ROOMY", True)
    for kind in (locallm, localstt):
        monkeypatch.setattr(kind, "installed", lambda name: name in ("cohere-2b", "cohere-nano", "text-edit-2b"))
    c = Client(Config(tmp_path / "c.json"))
    c.config.data.update(stt_source="builtin", stt_local="cohere-2b", llm_source="builtin")
    c.log = []
    c.local, c.local_quick = Ear(c.log, ("cohere-2b",)), Ear(c.log)
    c.warm_up = lambda about=None: c.log.append("clean-up")
    return c


def test_nothing_waits_for_the_large_model_after_a_start(two):
    """It was loaded first, for eight seconds, and until then there was neither a quick one nor a clean-up."""
    for begin in (two.get_ready, lambda: two.check(warm=True)):  # as LibreWispr starts, and as the key goes down after a long time without use
        two.log.clear()
        two.local.name = two.local_quick.name = ""
        begin()
        assert two.log[:2] == ["load cohere-nano", "cohere-nano is there"] and two.log.index("clean-up") < two.log.index("cohere-2b is there"), two.log
        assert two.quick_is_ready and two.large_is_ready
    two.log.clear()
    two.check(warm=True)
    assert "load" not in " ".join(two.log), "and with every dictation after that, there's nothing to do"


def test_the_quick_model_stays_when_the_large_one_arrives(two):
    """On the first day it's used by itself. It was thrown out for the large one and then loaded once more, so for some seconds there was none."""
    two.config.data["stt_local"] = "cohere-nano"
    two.check(warm=True)
    small = two.local
    two.config.data["stt_local"] = "cohere-2b"
    two.log.clear()
    assert two.quick_is_ready and not two.large_is_ready and two.local_quick is small
    assert two.transcribe_quickly(PCM) == "heard by cohere-nano" and two.log == []
    two.get_ready()
    assert "load cohere-nano" not in two.log and two.large_is_ready and two.quick_is_ready
    two.config.data["stt_local"] = "cohere-nano"
    two.check(warm=True)
    two.config.data["stt_local"] = "cohere-2b"
    two.local_quick.name = ""
    assert two.transcribe(PCM) == "heard by cohere-2b" and two.local_quick.name == "cohere-nano", "also if the large one is asked first"


# --- a server that is away, says nothing, or has other models ----------------------------------------------------------

@pytest.fixture
def laptop(client, monkeypatch):
    """A server is set up, and `here` are the models of this computer. What they hear says which one it was."""
    from sotto import locallm
    client.here, client.log = {"cohere-nano"}, []
    for kind in (locallm, localstt):
        monkeypatch.setattr(kind, "installed", lambda name: name in client.here)
    monkeypatch.setattr(locallm, "ROOMY", True)
    client.local, client.local_quick = Ear(client.log), Ear(client.log)
    client.config.data.update(stt_local="cohere-nano", cleanup=False)
    return client


class Nowhere(httpx.BaseTransport):
    """There's no connection to anybody, and that takes as long to find out as somebody has the patience for: as when the laptop isn't at home."""

    def handle_request(self, request):
        time.sleep(request.extensions["timeout"]["connect"])
        raise httpx.ConnectTimeout("")


@pytest.fixture
def nowhere(laptop, monkeypatch):
    monkeypatch.setattr(clients, "REACH_S", 1)
    laptop._http = httpx.Client(transport=Nowhere(), timeout=1)
    return laptop


@pytest.mark.parametrize("here, chosen, language, who", [
    ({"parakeet-en", "ribbon"}, "ribbon", "de", "ribbon"), ({"parakeet-en", "ribbon"}, "parakeet-en", "de", "ribbon"), ({"parakeet-en", "ribbon"}, "parakeet-en", "", "parakeet-en"),
    ({"cohere-2b", "cohere-nano"}, "cohere-nano", "en", "cohere-nano"), ({"parakeet-en", "ribbon"}, "cohere", "", "ribbon"), ({"parakeet-en"}, "cohere", "", "parakeet-en"),
    ({"parakeet-en"}, "parakeet-en", "de", ""), (set(), "cohere", "", "")])
def test_who_stands_in_for_the_server(nowhere, here, chosen, language, who):
    """It was the first one in the list, whatever had been chosen and whatever language it knows."""
    laptop = nowhere
    laptop.here = here
    laptop.config.data.update(stt_local=chosen, language=language)
    laptop.away = True
    if who:
        assert laptop.transcribe(PCM) == f"heard by {who}"
    else:
        with pytest.raises(ServerError):  # words in the wrong language would be worse: the sound is kept
            laptop.transcribe(PCM)


def test_nobody_waits_for_a_server_that_is_away(nowhere):
    """In a cafe, every dictation waited two seconds or more until it was known once again that nobody is there."""
    laptop = nowhere
    for limit in (1.6, 0.3, 0.3):  # only the first one has to find it out
        begun = time.monotonic()
        laptop.check(warm=True)
        assert time.monotonic() - begun < 0.3, "and not even that one while somebody begins to talk"
        assert laptop.transcribe(PCM) == "heard by cohere-nano" and time.monotonic() - begun < limit and laptop.stood_in == "Can't reach the speech server"
        assert laptop.away and laptop.local.name == "cohere-nano"
    laptop._http = None  # at home again
    laptop.check(warm=True)
    end = time.monotonic() + 4
    while laptop.away and time.monotonic() < end:
        time.sleep(0.01)
    assert laptop.transcribe(PCM) == "send it by friday no wait thursday" and not laptop.stood_in, "it was looked for meanwhile"


def test_a_server_that_is_slow_to_say_what_it_has_is_not_away(laptop, monkeypatch):
    """It had a second for its list of models. A slow line is enough to need longer, or a server that is still busy with the sentence before, and then it was never used any more."""
    listed, answer = [], Fake.do_GET
    monkeypatch.setattr(Fake, "do_GET", lambda self: (time.sleep(1.4), listed.append(1), answer(self)))
    for n in range(3):
        begun = time.monotonic()
        laptop.check(warm=True)
        assert laptop.transcribe(PCM) == "send it by friday no wait thursday" and time.monotonic() - begun < 0.5 and not laptop.stood_in, "and nobody waits for the list"
        if not n:
            time.sleep(1.6)
            assert listed and not laptop.away, "also when it has come, too late"
    assert "load" not in " ".join(laptop.log), "nor is a model loaded here for nothing"


def test_nor_is_one_whose_list_never_comes(laptop):
    class Busy(httpx.BaseTransport):
        def handle_request(self, request):
            if request.method == "GET":
                raise httpx.ReadTimeout("")
            return httpx.Response(200, json={"text": "heard by the server"})
    laptop._http = httpx.Client(transport=Busy())
    assert laptop.check()["message"] == "" and not laptop.away and laptop.transcribe(PCM) == "heard by the server"
    laptop.config.data.update(cleanup=True)
    assert laptop.check()["clean"] == "Can't reach it", "the clean-up has no limit of its own that would be long enough"


def test_the_two_that_work_together_stand_in_together(nowhere):
    """The large one was loaded for that, and the first dictation took ten seconds."""
    laptop = nowhere
    laptop.here, laptop.away = {"cohere-2b", "cohere-nano"}, True
    laptop.config.data["stt_local"] = "cohere-2b"
    laptop.local.slow = ("cohere-2b",)
    laptop.check(warm=True)
    assert laptop.transcribe(PCM) == "heard by cohere-nano"
    time.sleep(0.7)
    assert laptop.transcribe(PCM) == "heard by cohere-2b", "it's more accurate, as soon as it's there"


@pytest.fixture
def slowly(laptop, monkeypatch):
    """A server that takes so many seconds over a sentence, or that never answers. Nobody has the patience for more than a second here, and after four seconds it's certain that it hangs."""
    monkeypatch.setattr(clients, "HEARS_S", 0)
    laptop._http = httpx.Client(timeout=httpx.Timeout(4))
    answer, laptop.takes, laptop.asked = Fake.do_POST, 2, []

    def post(self):
        laptop.asked.append(1)
        end = time.monotonic() + (laptop.takes or 60)
        while time.monotonic() < end and laptop.takes != 0:
            time.sleep(0.01)
        with suppress(OSError):
            answer(self)
    monkeypatch.setattr(Fake, "do_POST", post)

    def dictate():
        begun = time.monotonic()
        said = laptop.transcribe(PCM)
        return {"send it by friday no wait thursday": "server", "heard by cohere-nano": "here"}[said], time.monotonic() - begun

    def settled():
        end = time.monotonic() + 10
        while laptop.server._open and time.monotonic() < end:
            time.sleep(0.01)
    laptop.dictate, laptop.settled = dictate, settled
    yield laptop
    laptop.takes = 0
    settled()


def test_a_server_that_is_right_but_slow_is_waited_for(slowly):
    """Somebody has chosen it for its accuracy. It was left alone for longer and longer, and they got the small model without having asked."""
    who, took = slowly.dictate()
    assert who == "here" and 0.9 < took < 1.9 and slowly.stood_in == "The speech server took too long", "nobody knows it yet"
    who, took = slowly.dictate()
    assert who == "here" and took < 0.8, "it hasn't answered yet, so it may hang"
    slowly.settled()
    for _ in range(2):
        who, took = slowly.dictate()
        assert who == "server" and took > 1.9 and not slowly.stood_in, "but it has, so it's only slow"
    assert len(slowly.asked) == 3
    fresh = Client(slowly.config)
    fresh.servers[fresh.server_name] = clients.Far(json.loads(json.dumps(slowly.server.heard)))  # as after a restart
    fresh.local = fresh.local_quick = slowly.local
    assert fresh.transcribe(PCM) == "send it by friday no wait thursday"


def test_a_server_that_hangs_costs_one_wait_and_no_more(slowly):
    """It was a minute each time, and then some seconds every few minutes."""
    slowly.takes = None
    who, took = slowly.dictate()
    assert who == "here" and 0.9 < took < 1.9
    slowly.settled()  # it's certain now
    assert slowly.server._quiet_for == clients.AWAY_S and all(who == "here" and took < 0.8 for who, took in (slowly.dictate() for _ in range(3))) and len(slowly.asked) == 1
    assert slowly.stood_in == "The speech server doesn't answer"
    slowly.server._quiet_until = 0  # a minute later
    who, took = slowly.dictate()
    assert who == "here" and took < 0.8, "it's asked again, but nobody waits for that"
    slowly.settled()
    assert len(slowly.asked) == 2 and slowly.server._quiet_for == 2 * clients.AWAY_S and slowly.server.hangs, "and each time it's left alone for longer"
    slowly.server._quiet_until, slowly.takes = 0, 0.1
    assert slowly.dictate()[0] == "here"
    slowly.settled()
    assert slowly.dictate()[0] == "server" and not slowly.server._quiet_for and not slowly.stood_in, "it's back"


def test_one_that_answers_with_an_error_neither_hangs_nor_is_it_slow(slowly, monkeypatch):
    monkeypatch.setattr(Fake, "do_POST", lambda self: (self.rfile.read(int(self.headers["content-length"])), self._send(500, b"{}")))
    for _ in range(2):
        who, took = slowly.dictate()
        assert who == "here" and took < 0.8 and slowly.stood_in == "The speech server answered 500" and not slowly.server.hangs
    slowly.config.data["stt_model"] = "another"
    slowly.server._quiet_until = time.monotonic() + 99
    slowly.config.data["stt_model"] = "m"
    assert not slowly.server.hangs, "what is known goes for one server and one model"


def test_how_long_a_server_is_waited_for():
    far = clients.Far()
    assert (far.patience(2), far.patience(10), far.sentence_ms) == (5, 13, 0)
    far = clients.Far([(2, 0.4), (10, 0.9), (4, 0.5)])
    assert (far.patience(2), far.patience(10), far.sentence_ms) == (5, 13, 0), "a quick one has no more than anybody else"
    far = clients.Far([(2, 6), (2, 6.4), (3, 6.2)])
    assert far.sentence_ms == 6200 and far.patience(2) >= 12 and far.patience(120) == clients.HEARS_MOST_S
    far = clients.Far([(2, 0.4), (2, 28), (2, 0.5)])
    assert far.patience(2) == 5 and far.sentence_ms == 500, "a model that had to be loaded once says little"


def test_without_a_model_here_the_server_has_its_time(laptop, monkeypatch):
    monkeypatch.setattr(clients, "HEARS_S", 0)
    laptop.here = set()  # nobody could stand in
    answer = Fake.do_POST
    monkeypatch.setattr(Fake, "do_POST", lambda self: (time.sleep(1.5), answer(self)))
    assert laptop.transcribe(PCM) == "send it by friday no wait thursday"


@pytest.fixture
def other_models(client, monkeypatch):
    """The server has other models than when it was set up, such as after its graphics card was taken out."""
    client.has = ["a", "b"]
    answer = Fake.do_POST

    def post(self):
        if self.path.endswith("/chat/completions") and self.headers["authorization"] == "Bearer lk" and "q" not in client.has:
            Fake.seen.append(("no", self.rfile.read(int(self.headers["content-length"]))))
            return self._send(404, json.dumps({"error": {"message": "That model isn't here. There is: a, b"}}).encode())
        return answer(self)
    monkeypatch.setattr(Fake, "do_POST", post)
    monkeypatch.setattr(Fake, "do_GET", lambda self: self._send(200, json.dumps({"data": [{"id": m} for m in client.has]}).encode()))
    return client


def test_a_clean_up_model_that_the_server_no_longer_has(other_models, monkeypatch):
    """Every text came as it was heard, and nobody was told."""
    from sotto import faults, locallm
    client, said = other_models, "send it by friday no wait thursday"
    monkeypatch.setattr(locallm, "installed", lambda n: False)
    assert client.check()["clean"] == "" and client.polisher == "server"
    assert not client.clean(said, "other", "formal", Personal())[1] and client.lacks_model
    assert faults.cleaner(client, "").said == "Your clean-up server doesn't have this model any more" and faults.BASIC in faults.cleaner(client, "").detail
    assert client.check()["clean"] == "missing" and client.polisher == ""
    asked = len(Fake.seen)
    assert not client.clean(said, "other", "formal", Personal())[1] and len(Fake.seen) == asked
    monkeypatch.setattr(locallm, "installed", lambda n: n == "text-edit-0.8b")
    monkeypatch.setattr(client.local_llm, "ready", lambda name, *_: True)
    client.local_llm.url, client.local_llm.key = client.config["llm_url"], "local"
    client._missing.clear()
    assert client.check()["clean"] == "" and client.polisher == "server"
    assert client.clean(said, "other", "formal", Personal())[1] and Fake.seen[-1][1] == "Bearer local", "this computer does it, already with the first text"
    assert client.check()["clean"] == "standby" and "this computer tidies up" in faults.cleaner(client, "standby").detail
    client.has, client._slow_until = ["a", "q"], 0
    assert client.check()["clean"] == "" and client.polisher == "server" and not client.lacks_model, "it's back"
    assert client.clean(said, "other", "formal", Personal())[1] and Fake.seen[-1][1] == "Bearer lk"


def test_neither_does_editing_fail_without_a_reason(other_models, monkeypatch):
    client = other_models
    client.config.data["llm_writer"] = "q"
    monkeypatch.setattr(clients.locallm, "for_notes", lambda chosen="": "")
    client.check()
    for ask in (lambda: client.edit("make it polite", "thanks", "email", Personal()), lambda: client.ask([{"role": "user", "content": "x"}], 50)):
        with pytest.raises(ServerError, match="doesn't have this model any more"):
            ask()
    monkeypatch.setattr(clients.locallm, "for_notes", lambda chosen="": "qwen3.5-4b")
    monkeypatch.setattr(client, "_ask_big", lambda *a, **k: "Thank you.")
    assert client.edit("make it polite", "thanks", "email", Personal()) == "Thank you."


def test_it_says_what_goes_where(tmp_path):
    """The box in the window says it next to a green dot, so it has to be true."""
    c = Config(tmp_path / "config.json")
    client = Client(c)
    here, mine, openai, groq = "http://localhost:11434/v1", "http://192.168.1.5:8080/v1", "https://api.openai.com/v1", "https://api.groq.com/openai/v1"

    def said(**settings):
        c.data.update({"stt_source": "builtin", "stt_url": "", "cleanup": True, "llm_source": "builtin", "llm_url": "", "llm_model": "", "llm_writer": "", **settings})
        return client.goes_to
    assert said() == said(cleanup=False) == said(stt_source="server", stt_url=here, llm_source="server", llm_url=here, llm_model="x") == "Everything runs on this computer"
    assert said(stt_url=openai) == "Everything runs on this computer", "entered once, and not used"
    assert said(stt_source="server", stt_url=mine) == "Your voice goes to your server. The rest runs on this computer"
    assert said(llm_source="server", llm_url=openai, llm_model="gpt-5-mini") == "Your text goes to OpenAI. Your voice stays on this computer"
    assert said(llm_url=openai, llm_model="gpt-5-mini") == "Your text goes to OpenAI. Your voice stays on this computer", "it edits and writes notes, though clean-up runs here"
    assert said(stt_source="server", stt_url=groq, llm_source="server", llm_url=openai) == "Your voice goes to Groq, and your text to OpenAI"
    assert said(stt_source="server", stt_url="https://speech.example.com/v1") == "Your voice goes to speech.example.com. The rest runs on this computer", "whose that is, LibreWispr can't know"
    assert said(stt_source="server", stt_url=mine, llm_source="server", llm_url=mine) == "Your voice and your text go to your server"
