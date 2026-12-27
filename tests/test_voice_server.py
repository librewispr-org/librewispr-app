"""A voice server in the house: connected with one link, recognised by its certificate, and nobody notices much when it's away. The server itself is tested in voice/."""
import base64
import hashlib
import json
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest

from sotto import computer, localstt, voice
from sotto.client import Client, ServerError
from sotto.config import Config
from sotto.learn import Personal

DATA = Path(__file__).parent / "data"
PCM = b"\0\0" * 16000
READY = {"version": "0.10.0", "state": "ready", "progress": 1, "speech": {"id": "cohere-transcribe-2.0", "label": "Cohere Transcribe 2.0", "languages": ["en", "de"]},
         "cleanup": {"id": "text-edit-2b", "label": "Text Edit 2B"}, "writer": {"id": "qwen3.5-9b", "label": "Qwen 3.5 9B", "sees": True}}


class Fake:
    """Answers as voice/api.go does. Its certificates are only for this test."""

    def __init__(self, cert="voice-server.pem"):
        self.about, self.key, self.says, self.seen, fake = dict(READY), "the-key-of-the-house", computer.SAID, [], self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, what, kind="application/json"):
                raw = what if isinstance(what, bytes) else json.dumps(what).encode()
                self.send_response(code)
                self.send_header("content-type", kind)
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                body = self.rfile.read(int(self.headers.get("content-length", 0)))
                if self.headers.get("authorization") != f"Bearer {fake.key}":
                    return self.send(401, {"error": {"message": "Wrong or missing API key"}})
                if self.path == "/v1/librewispr":
                    return self.send(200, fake.about)
                if fake.about["state"] != "ready":
                    return self.send(503, {"error": {"message": "The voice server is still downloading its models (37%)"}})
                if self.path == "/v1/models":
                    return self.send(200, {"data": [{"id": fake.about[k]["id"]} for k in ("speech", "cleanup", "writer") if k in fake.about]})
                if self.path == "/v1/audio/transcriptions":
                    fake.seen.append("speech")
                    if b"\r\n\r\nsv\r\n" in body:
                        return self.send(400, {"error": {"message": "Cohere Transcribe 2.0 doesn't know the language \"sv\""}})
                    return self.send(200, {"text": fake.says})
                asked = json.loads(body)
                fake.seen.append(asked["model"])
                words = {"text-edit-2b": "Send it by Thursday."}.get(asked["model"], "Dear Sam, thank you.")
                self.send(200, b"data: " + json.dumps({"choices": [{"delta": {"content": words}}]}).encode() + b"\n\ndata: [DONE]\n\n", "text/event-stream")
            do_POST = do_GET
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        c.load_cert_chain(DATA / cert)
        self.http.socket = c.wrap_socket(self.http.socket, server_side=True, do_handshake_on_connect=False)
        self.http.handle_error = lambda *a: None  # somebody who doesn't trust it hangs up
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.at = f"https://127.0.0.1:{self.http.server_port}"
        raw = ssl.PEM_cert_to_DER_cert((DATA / cert).read_text().split("-----BEGIN PRIVATE KEY")[0])
        self.pin = base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).rstrip(b"=").decode()

    @property
    def link(self) -> str:
        return f"sotto:models?server={quote(self.at, safe='')}&key={self.key}&pin={self.pin}"

    def stop(self):
        self.http.shutdown()
        self.http.server_close()


@pytest.fixture
def server():
    s = Fake()
    yield s
    s.stop()


@pytest.fixture
def client(tmp_path, server):
    c = Config(tmp_path / "c.json")
    c.update(voice.meet(server.link)[0])
    server.seen.clear()
    return Client(c)


def test_one_link_is_enough(server, tmp_path):
    settings, said = voice.meet(f"  {server.link}\n")
    assert said.startswith("Connected. It hears with Cohere Transcribe 2.0, tidies up with Text Edit 2B, writes notes with Qwen 3.5 9B. A sentence takes")
    Config(tmp_path / "c.json").update(settings)
    c = Client(Config(tmp_path / "c.json"))  # as after a restart
    assert c.check() == {"ok": True, "message": "", "llm": True, "clean": ""}
    assert c.transcribe(PCM) == computer.SAID and c.clean("um send it by friday no wait thursday", "work", "formal", Personal()) == ("Send it by Thursday.", True)
    assert c.writer == "server" and c.ask([{"role": "user", "content": "x"}], 50) == "Dear Sam, thank you." and c.edit("make it polite", "thanks", "email", Personal()) == "Dear Sam, thank you."
    assert server.seen == ["speech", "speech", "text-edit-2b", "qwen3.5-9b", "qwen3.5-9b"], "the one that can only tidy up is never asked to write"


@pytest.mark.parametrize("cert", ["voice-server.pem", "voice-plain.pem"])
def test_certificates_from_before_and_from_now(cert, tmp_path):
    """The first ones could sign others and last thirty years. New ones can't, and last ten. LibreWispr goes by the fingerprint, so both are fine."""
    s = Fake(cert)
    try:
        c = Config(tmp_path / "c.json")
        c.update(voice.meet(s.link)[0])
        assert Client(c).transcribe(PCM) == computer.SAID
        with pytest.raises(httpx.ConnectError):
            httpx.get(s.at + "/v1/librewispr", headers={"Authorization": f"Bearer {s.key}"})
    finally:
        s.stop()


@pytest.mark.parametrize("model_here", [False, True])
def test_only_the_server_that_the_link_is_from(server, client, monkeypatch, model_here):
    monkeypatch.setattr(localstt, "installed", lambda m: model_here)
    monkeypatch.setattr(client.local, "transcribe", lambda *a, **k: "heard here")
    other = Fake("voice-other.pem")
    try:
        with pytest.raises(voice.Trouble, match="isn't the server"):
            voice.meet(server.link.replace(quote(server.at, safe=""), quote(other.at, safe="")))
        assert not other.seen
        client.config.update({"stt_url": other.at + "/v1", "server_certs": {other.at: client.config["server_certs"][server.at]}})  # somebody has taken its address
        if model_here:
            assert client.transcribe(PCM) == "heard here"
        else:
            with pytest.raises(ServerError, match="Can't reach"):
                client.transcribe(PCM)
        assert not other.seen, "it never got the key, nor any sound"
    finally:
        other.stop()


def test_the_certificate_counts_for_this_address_only(server, client):
    with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
        client.http.get(server.at.replace("127.0.0.1", "localhost"))


def test_when_it_is_away_this_computer_does_it(server, client, monkeypatch):
    monkeypatch.setattr(localstt, "installed", lambda m: m == "cohere")
    monkeypatch.setattr(client.local, "transcribe", lambda *a, **k: "heard here")
    assert client.transcribe(PCM) == computer.SAID
    server.about["state"] = "downloading"
    assert client.check()["message"] == "The voice server is still downloading its models (37%)" and client.transcribe(PCM) == "heard here"
    server.stop()
    server.http = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)  # so that there is something to stop
    threading.Thread(target=server.http.serve_forever, daemon=True).start()
    client.http.close()
    client._http = None
    assert client.check()["message"] == "Can't reach the speech server" and client.away and client.transcribe(PCM) == "heard here"


def test_it_says_in_its_own_words_what_is_wrong(server, client, monkeypatch):
    monkeypatch.setattr(localstt, "installed", lambda m: False)
    client.config.set("language", "sv")
    with pytest.raises(ServerError, match='doesn\'t know the language "sv"'):
        client.transcribe(PCM)


@pytest.mark.parametrize("change, says", [
    (lambda s: s.about.update(state="looking") or s.about.pop("speech"), "still getting ready"),
    (lambda s: s.about.update(state="stuck", fault="not enough disk space"), "can't start: not enough disk space"),
    (lambda s: setattr(s, "key", "another-key"), "doesn't accept the key"),
    (lambda s: setattr(s, "says", "la la la"), "mishears"),
    (lambda s: setattr(s, "about", ["something", "else"]), "not a voice server"),
])
def test_what_can_go_wrong_when_connecting(server, change, says):
    link = server.link
    change(server)
    with pytest.raises(voice.Trouble, match=says):
        voice.meet(link, wait=0)


def test_a_server_that_still_downloads_can_be_connected(server):
    server.about["state"] = "downloading"
    settings, said = voice.meet(server.link)
    assert settings["stt_model"] == "cohere-transcribe-2.0" and "this computer does the work" in said


def test_a_server_without_a_writer(server, monkeypatch):
    del server.about["writer"], server.about["cleanup"]
    monkeypatch.setattr(voice.time, "monotonic", lambda: 100.0)  # the clock of Windows goes in steps, and an answer can come within one
    settings, said = voice.meet(server.link)
    assert "llm_url" not in settings and "llm_source" not in settings and said.startswith("Connected. It hears with Cohere Transcribe 2.0. A")


@pytest.mark.parametrize("link", ["", "https://192.168.1.20:8645", "sotto:setup?server=https%3A%2F%2Fa&invite=b", "sotto:models?server=https%3A%2F%2Fa", "sotto:models?key=k", "sotto:models?server=ftp%3A%2F%2Fa&key=k",
                                  "sotto:models?server=https%3A%2F%2FADDRESS:8645&key=k&pin=AAAA", "sotto:models?server=https%3A%2F%2F1.2.3.4%3A8645&key=k&pin=AAAA", "sotto:models?server=http%3A%2F%2F1.2.3.4%3A8645&key=k&pin=" + "A" * 43,
                                  "sotto:models?server=https%3A%2F%2F1.2.3.4%3A99999&key=k"])
def test_links_that_are_none(link):
    with pytest.raises(voice.Trouble):
        voice.meet(link)


def test_nobody_is_there():
    with pytest.raises(voice.Trouble, match="Can't reach"):
        voice.meet("sotto:models?server=https%3A%2F%2F127.0.0.1%3A1&key=k&pin=" + "A" * 43)


def test_a_model_that_only_tidies_is_no_editor(client):
    """Before, a server with only Text Edit was asked to edit by voice, and gave back the instruction."""
    client.config.set("llm_writer", "")
    assert client.writer == ""
    with pytest.raises(ServerError, match="needs a larger model"):
        client.edit("make it polite", "thanks", "email", Personal())


def test_damaged_settings_do_not_stop_anything(client):
    client.config.set("server_certs", {"https://a": "nonsense", "https://b": 5})
    client.http.close()


def test_the_window_takes_the_link(window, server, monkeypatch):
    w = window(stt_source="server", stt_url="http://localhost:8080/v1").page("models")
    assert not w.find("LibreWispr voice server"), "nobody can download one yet"
    monkeypatch.setattr(voice, "PUBLISHED", True)
    w.hub.modelsChanged.emit()
    w.wait()
    field = next(c for c in w.items() if c.property("label") == "Link of the voice server")
    field.setProperty("text", "sotto:models?server=nothing")
    w.hub.connectServer(field.property("text"))
    assert w.wait(lambda: w.find("Part of the link is missing. Copy all of it"), 3) and w.config["stt_url"] == "http://localhost:8080/v1"
    field.setProperty("text", server.link)
    w.hub.connectServer(server.link)
    assert w.wait(lambda: any(str(c.property("text")).startswith("Connected. It hears with") for c in w.items()), 5)
    assert w.config["stt_url"] == server.at + "/v1" and w.config["llm_writer"] == "qwen3.5-9b" and w.config["cleanup"] and list(w.config["server_certs"]) == [server.at]
    assert field.property("text") == "" and not w.complaints
    monkeypatch.setattr(voice, "PUBLISHED", False)
    w.hub.modelsChanged.emit()
    w.wait()
    assert w.find("LibreWispr voice server"), "whoever has one keeps the place for its link"
    assert server.key not in json.dumps(w.hub.settings), "the key isn't shown to the window"
