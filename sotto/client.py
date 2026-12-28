"""Speech-to-text (built in, or a server) and transcript clean-up (any OpenAI-compatible chat API)."""
from __future__ import annotations

import base64
import itertools
import json
import math
import os
import re
import shlex
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext, suppress
from statistics import median
from urllib.parse import urlsplit

import httpx
import numpy as np

from . import audio, jargon, line, locallm, localstt, providers, redo, text, voice
from .config import Config
from .debug import log
from .habits import Earlier, made_up
from .learn import Personal
from .system import HERE

PRACTICE = ("um so I think we should uh go with the first one", "yes please do that", "can you check the the second page again and tell me what is wrong with it",
            "okay so remember to buy milk and eggs and uh bread no wait not bread", "send it to her no sorry to him", "um what time is it",
            "I was thinking that we could maybe move the meeting to thursday at three because um nobody has time on wednesday and then we can talk about the new design as well",
            "the button on the left does not work when you click it twice in a row")
SIZES = 13         # so many words at once make a difference to a graphics chip. With an AMD chip, its driver builds something new for 3, 7, 9, 10, 11 and 12 of them, one to two seconds for each, and for nothing else
MAKE_WAY_S = 15    # what is seldom needed is practised once nobody has wanted a model for this long
FIRST_TOKEN_S = 5  # a busy model: after this long, basic clean-up is the better answer. One that is still being loaded gets less, see COLD_S and BACK_S in engine.py
PROMPT_S = 0.7     # and for a server, if a model on this computer can take over
HEARS_S = 3        # the same for speech: so long, and as long again as somebody talked. A server that usually takes longer gets twice what it usually takes
HEARS_MOST_S = 60  # but nobody waits longer than this, and by then it's known that it doesn't answer at all
REACH_S = 3        # to connect to a server, counted from when somebody began to talk
AWAY_S = 60        # one that takes the sound and says nothing is left alone for so long, and each time for twice as long
AWAY_MOST_S = 600


GONE = "Your server doesn't have this model any more. Choose another one on the Models page"


class _Slow(Exception):
    """The clean-up server keeps somebody waiting, and there is a model on this computer."""


class ServerError(Exception):
    """Message is shown to the user."""


class _Silent(ServerError):
    """The speech server has the sound, and nothing comes back."""


class Far:
    """A speech server, as far as somebody has to wait for it. One that is right but slow was chosen for a reason, and is waited for. One that hangs isn't. Which of the two it is shows
    if it may finish what it has begun, while a model here has long since helped out."""

    def __init__(self, heard=()):
        self.heard: tuple[tuple[float, float], ...] = tuple((float(s), float(t)) for s, t in heard)  # the last answers: seconds of sound, and how long each took
        self._open: dict[object, float] = {}  # what it's busy with, and from when on that is late
        self._quiet_for, self._quiet_until = 0, 0.0  # it hangs

    @property
    def slow(self) -> float:
        """How many times as long as others have the patience for. One answer that took long, such as the first after a start, doesn't count for much once there are more."""
        return median(took / (HEARS_S + seconds) for seconds, took in self.heard) if self.heard else 0.0

    @property
    def sentence_ms(self) -> int:
        """What somebody waits for a sentence, or 0 if that isn't known yet."""
        short = [took for seconds, took in self.heard if seconds <= 8]
        return round(median(short) * 1000) if len(short) > 2 else 0

    @property
    def hangs(self) -> bool:
        now = time.monotonic()
        return now < self._quiet_until or any(now > late - 0.05 for late in tuple(self._open.values()))  # whoever has just given up on it may be a tick of Windows' clock early

    def patience(self, seconds: float) -> float:
        """So long somebody waits for it. 0 if it hung the last time: it gets the sound, but only to find out whether it answers again."""
        return 0 if self._quiet_for else min(HEARS_MOST_S, (HEARS_S + seconds) * max(1.0, 2 * self.slow))

    def ask(self, question: Callable[[], str], seconds: float, patience: float = HEARS_MOST_S) -> str:
        me, begun = object(), time.monotonic()
        self._open[me] = begun + patience
        try:
            words = question()
            self.heard = (*self.heard, (round(seconds, 1), round(time.monotonic() - begun, 1)))[-5:]
            self._quiet_for, self._quiet_until = 0, 0.0
            return words
        except _Silent:
            self._quiet_for = min(AWAY_MOST_S, max(AWAY_S, self._quiet_for * 2))
            self._quiet_until = time.monotonic() + self._quiet_for
            raise
        finally:
            del self._open[me]


def _said(r: httpx.Response) -> str:
    """Why a server said no, in its own words, if they are fit to be read."""
    try:
        why = r.json()["error"]["message"]
        return why if isinstance(why, str) and 0 < len(why) < 200 and "\n" not in why else ""
    except (ValueError, KeyError, TypeError, httpx.HTTPError):
        return ""


def _whenever() -> float:
    """Until when a text may take if nobody is waiting for it."""
    return math.inf


def _tags_kept(before: str, after: str) -> str | None:
    """The text with its files exactly as they were tagged: "@src/index.ts" is a path, not a word to be tidied. None if one is missing."""
    for tag in dict.fromkeys(re.findall(r"(?<!\S)@[\w./-]*\w", before)):
        if not re.search(rf"(?<![\w@]){re.escape(tag)}(?![\w/])", after):
            letters = r"[\W_]*".join(re.escape(c) for c in re.sub(r"[\W_]", "", tag))
            after, n = re.subn(rf"@?\b{letters}\b", lambda m: tag, after, flags=re.I)
            if not n:
                return None
    return after


class Client:
    def __init__(self, config: Config):
        self.config = config
        self._http: httpx.Client | None = None
        self._certs: dict = {}
        self.local = localstt.Recognizer()
        self.local_quick = localstt.Recognizer()  # hears the last words, while the usual one may still be busy with those before
        self.short_s = localstt.short_s({})  # up to so many seconds of sound, the usual one hears the last words too. best.py knows how quick it is here
        self.pace = localstt.Pace()  # of the usual one, if it's the large one
        self._swapping = threading.Lock()
        self.ear = localstt.Recognizer()  # tells speakers apart, next to the speech model
        self.local_llm = locallm.LocalServer()
        self.local_big = locallm.LocalServer(idle=300)  # the notes model takes a lot of memory: let go of it soon
        self.llm_ready = False   # the clean-up model on a server can be used right now
        self.checked = False     # and that has been found out
        self._asking: threading.Thread | None = None  # finds it out once more, as each dictation starts
        self._asks, self._newest = itertools.count(1), 0
        self._slow_until = 0.0   # it kept somebody waiting, so the model on this computer does it until then
        self._here = threading.local()
        self._warmed = 0.0  # when the clean-up model on this computer was last asked something
        self._has_read = ("", "")  # which one that was, and what came before the words
        self._needed: set = set()  # what somebody waits for at this moment, or may in the next
        self._wanted = 0.0         # when that was the last time
        self._learning = 0         # how many are practising: a model that was started anew has one of its own
        self.learned = 0.0         # how much there is of what ordinary texts need, 0 to 1
        self.practised: Callable[[], None] = lambda: None  # called when there's more of it, and when all is over
        self.away = False  # the speech server couldn't be reached at the last check
        self.servers: dict[str, Far] = {}  # those for speech, by their address and model
        self._look = threading.Event(), 0.0  # whether it can be reached is being found out for the dictation that has just begun: set as soon as it's known, and until when that is worth waiting for
        self._look[0].set()
        self.stood_in = ""  # why a model on this computer heard the last dictation in place of the server
        self._missing: dict[tuple[str, str], float] = {}  # clean-up models that their server says it doesn't have, and until when that is believed
        self._plain: set[tuple[str, str]] = set()  # models that reject our optional settings
        self._blind: set[tuple[str, str]] = set()  # models that can't take pictures

    @property
    def http(self) -> httpx.Client:
        """For everything that goes to a server. A voice server is recognised by its own certificate, and a proxy has no business with it."""
        certs = self.config["server_certs"]
        if not self._http or certs != self._certs:
            keep = httpx.Limits(keepalive_expiry=120)
            own = {}
            for address, pem in certs.items():
                with suppress(ValueError, TypeError, OSError):  # the settings can be edited by hand. Without its certificate, that server just can't be reached
                    own[address] = httpx.HTTPTransport(verify=voice.trust(pem), limits=keep)
            self._http, self._certs = httpx.Client(mounts={**HERE, **own}, timeout=httpx.Timeout(60, connect=3), limits=keep, follow_redirects=True), dict(certs)
        return self._http

    def _headers(self, which: str) -> dict:
        return providers.headers(self.config[f"{which}_url"], self.config.secret(f"{which}_key"))

    def _url(self, which: str, path: str) -> str:
        return self.config[f"{which}_url"].rstrip("/") + path

    @property
    def has_server_llm(self) -> bool:
        return bool(self.config["llm_url"] and self.config["llm_model"])

    @property
    def server_writer(self) -> str:
        """The model on the server that can do more than tidy up, or ""."""
        c = self.config
        return "" if not c["llm_url"] else c["llm_writer"] or (c["llm_model"] if not text.is_tuned(c["llm_model"]) else "")

    @property
    def goes_to(self) -> str:
        """What goes where, in a sentence. A server that is only used for editing and notes gets text as well."""
        c = self.config
        cleans = c["cleanup"] and c["llm_source"] == "server"
        return providers.goes_to("" if c["stt_source"] == "builtin" else c["stt_url"], c["llm_url"] if cleans or self.server_writer else "")

    @property
    def follows_wishes(self) -> bool:
        """Does the clean-up model do what somebody has written on the Style page? Those that were trained for clean-up alone don't."""
        c = self.config
        return bool(c["cleanup"] and c["llm_source"] == "server" and c["llm_url"] and c["llm_model"] and not text.is_tuned(c["llm_model"]))

    @property
    def hears_language(self) -> bool:
        """Does it make a difference which language was chosen? The other models here work it out in any case, and a server may."""
        return self.config["stt_source"] != "builtin" or self.config["stt_local"].startswith("cohere")

    @property
    def can_edit(self) -> bool:
        """Is there a model that can carry out an instruction?"""
        return bool(self.server_writer or locallm.for_notes(self.config["notes_model"]))

    @property
    def polisher(self) -> str:
        """Who cleans up at this moment: "builtin", "server" or "" (basic rules only)."""
        c = self.config
        if not c["cleanup"]:
            return ""
        if c["llm_source"] == "server" and self.has_server_llm and self.llm_ready and not (time.monotonic() < self._slow_until and self._built_in()):
            return "server"
        return "builtin" if self._built_in() else ""  # chosen, or standing in for a server that is away

    @property
    def shows_earlier(self) -> bool:
        """May the clean-up model see earlier dictations? Only one on this computer or in the house."""
        return self.polisher == "builtin" or self.polisher == "server" and providers.is_local(self.config["llm_url"])

    def _built_in(self) -> str:
        c = self.config
        return next((m for m in dict.fromkeys((c["llm_local"], *locallm.MODELS)) if locallm.installed(m)), "")

    # --- status -----------------------------------------------------------------------------------------
    def _probe(self, which: str, met: Callable[[], None] = lambda: None) -> str:
        """Empty when the server answers, else what is wrong. Also warms the connection. `met` is called as soon as there is one."""
        try:
            r = self.http.get(self._url(which, "/models"), headers=self._headers(which), timeout=httpx.Timeout(3, connect=REACH_S), extensions={"trace": lambda what, _: met() if "send_request_headers" in what else None})
        except (httpx.ReadTimeout, httpx.WriteTimeout):  # it's there, and only slow, or busy with something else. The sound that a speech server gets has a limit of its own
            return "" if which == "stt" else "Can't reach it"
        except (httpx.HTTPError, httpx.InvalidURL):
            return "Can't reach it"
        if r.status_code in (401, 403):
            self.config.forget_secrets()
            return "It rejected the API key"
        if r.status_code == 503 and (why := _said(r)):
            return why  # a voice server that isn't ready yet
        return ""  # some servers have no /models; that alone is no reason to call them broken

    def _guard_ok(self) -> bool:
        base = self.config["llm_url"].rstrip("/").removesuffix("/v1")
        try:
            r = self.http.get(base + "/running", headers=self._headers("llm"), timeout=3)
            return r.is_success and any(m.get("model") == self.config["llm_guard"] and m.get("state") == "ready"
                                        for m in r.json().get("running", []))
        except (httpx.HTTPError, ValueError):
            return False

    def check(self, warm: bool = False, about: tuple[str, str, list[str]] | None = None) -> dict:
        """What works right now. warm=True (as a dictation starts) also gets models into memory, and doesn't wait for the clean-up server: no word needs it yet.
        about: the kind of text that is coming, its style, and the vocabulary."""
        c = self.config
        speech = ""
        if warm:
            self._asking = threading.Thread(target=self._find_cleaner, name="sotto-cleaner", daemon=True)
            self._asking.start()
        if c["stt_source"] == "builtin":
            if not localstt.installed(c["stt_local"]):
                speech = "The speech model isn't downloaded yet"
            elif warm:
                if self.quick:
                    self._quick_first()
                    self._tidy_soon(about)  # nor does that part wait for the large one
                try:
                    self.local.load(c["stt_local"])
                except localstt.SpeechError as e:
                    speech = str(e)
            self.away = False
        else:
            speech = self._find_listener(warm) if c["stt_url"] else "No speech server is set up"
            speech = {"Can't reach it": "Can't reach the speech server", "It rejected the API key": "The speech server rejected the API key"}.get(speech, speech)
        if warm:
            if not self.quick:
                self._tidy_soon(about)
            return {"ok": not speech, "message": speech}
        clean = self._find_cleaner()
        return {"ok": not speech, "message": speech, "llm": bool(self.polisher), "clean": clean}

    def _find_listener(self, hurry: bool, known: threading.Event | None = None) -> str:
        """Is the speech server there? It's away only if there's no connection to it. One that is slow to say which models it has gets the sound all the same. Whoever has begun to talk
        doesn't wait for this if a model here can listen as well. That one is made ready as soon as it looks as if it were needed, and at once where the server was away the last time."""
        here, was = self.stand_in(), self.away
        if hurry and here:
            self._look = known, _ = threading.Event(), time.monotonic() + REACH_S
            threading.Thread(target=self._find_listener, args=(False, known), name="sotto-listener", daemon=True).start()
            if was or self.server.hangs:
                self._get_stand_in()
            else:
                soon = threading.Timer(REACH_S / 3, lambda: known.is_set() or self._get_stand_in())
                soon.daemon = True
                soon.start()
            return "Can't reach it" if was else ""

        def met() -> None:
            self.away = False
            if known:
                known.set()
        try:
            speech = self._probe("stt", met)
            self.away = speech == "Can't reach it"
        finally:
            if known:
                known.set()
        if here and self.away and not was and locallm.ROOMY:  # it has just gone, so the next dictation will need this one
            threading.Thread(target=self._get_stand_in, daemon=True).start()
        return speech

    @property
    def server_name(self) -> str:
        return f"{self.config['stt_url']} {self.config['stt_model']}"

    @property
    def server(self) -> Far:
        """The speech server that is set."""
        return self.servers.setdefault(self.server_name, Far())

    def _reached(self) -> bool:
        """Is there a connection? If that is still being found out, it's worth a moment."""
        known, until = self._look
        if not known.wait(max(0.0, until - time.monotonic())):
            self.away = True  # until there is one after all
        return not self.away

    def stand_in(self) -> str:
        """Who listens here when the server can't: the model that was chosen for this computer, or else the best one that knows the language. "" if none does, because words in the wrong
        language are worse than a dictation that has to be tried again."""
        c = self.config
        here, language = [m for m in dict.fromkeys((c["stt_local"], *localstt.MODELS)) if localstt.installed(m)], c["language"]
        if not language and c["stt_local"] in here:
            return c["stt_local"]
        return next((m for m in here if localstt.knows(m, language or localstt.MORE)), "" if language or not here else here[0])

    def _get_stand_in(self) -> None:
        """Into memory. Of the two that work together, the quick one is there in two seconds, and the large one follows."""
        name = self.stand_in()

        def load() -> None:
            with suppress(localstt.SpeechError):
                self.local.load(name)
        if not self._pair(name):
            return load()
        with suppress(localstt.SpeechError):
            self.local_quick.load(locallm.QUICK)
        return None if self.local.loaded(name) else threading.Thread(target=load, daemon=True).start()

    @staticmethod
    def _pair(name: str) -> bool:
        return name == locallm.SPEECH and locallm.ROOMY and localstt.installed(locallm.QUICK)

    def _find_cleaner(self) -> str:
        """Asks whether the clean-up server is there. Empty if it is, or if a model on this computer was chosen."""
        c, number = self.config, next(self._asks)
        clean, ready = "", False  # what was known before counts until this is over: somebody may be waiting for a text
        if not c["cleanup"]:
            clean = "off"
        elif c["llm_source"] == "server":
            if not self.has_server_llm:
                clean = "none"
            elif c["llm_guard"]:
                clean = "" if self._guard_ok() else "unloaded"
            else:
                clean = self._probe("llm") or ("missing" if self.lacks_model and not self._has_it_again() else "")
            ready = clean == ""
            if clean and self._built_in():
                clean = "standby"
        elif not self._built_in():
            clean = "none"
        if number > self._newest:  # it may have taken three seconds to find out that nobody is there, and by now somebody is
            self._newest, self.llm_ready, self.checked = number, ready, True
        return clean

    def _tidy_soon(self, about: tuple[str, str, list[str]] | None) -> None:
        threading.Thread(target=self._warm, args=(self._asking, about), daemon=True).start()

    @property
    def lacks_model(self) -> bool:
        """The clean-up server is there, but says that it has no such model."""
        return time.monotonic() < self._missing.get((self.config["llm_url"], self.config["llm_model"]), 0)

    def _has_it_again(self) -> bool:
        about = self.config["llm_url"], self.config["llm_model"]
        with suppress(httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError):
            if about[1].removeprefix("models/") in self.models("llm"):
                self._missing.pop(about, None)
                return True
        return False

    def _warm(self, asking: threading.Thread, about: tuple[str, str, list[str]] | None = None) -> None:
        asking.join()
        if self.polisher == "builtin":
            self.warm_up(about)
        elif self.llm_ready and urlsplit(self.config["llm_url"]).port == 11434:
            self._wake_ollama()

    def get_ready(self) -> None:
        """Have everything in memory before the first dictation, and used once: the first time, graphics chips take a few seconds to get going."""
        c, hush = self.config, (np.random.default_rng(1).normal(size=audio.RATE * 2) * 20).astype("<i2").tobytes()
        if self.quick:
            self._quick_first()
            with suppress(Exception):
                self.local_quick.transcribe(self.quick, hush, c["language"])
        self.check(warm=True)
        if c["stt_source"] == "builtin" and localstt.installed(c["stt_local"]):
            with suppress(Exception):
                self._local(c["stt_local"], hush)
        if c["cleanup"] and c["llm_source"] == "server" and self._built_in():
            self.warm_up()  # should the server keep somebody waiting

    @contextmanager
    def _first(self) -> Iterator[None]:
        """Around everything that a dictation wants from a model: practising steps aside for that long."""
        mine = object()
        self._needed.add(mine)
        try:
            yield
        finally:
            self._wanted = time.monotonic()
            self._needed.discard(mine)

    def warm_up(self, about: tuple[str, str, list[str]] | None = None) -> None:
        """Get the built-in model into memory while the user is still talking, and have it read what comes before their words. It goes on from there, if that is exactly what it's asked
        with later: reading it anew takes half a second."""
        if self.local_llm.ensure(self._built_in()):
            msgs = text.tuned_messages("", *(about or ("other", "formal", [])))
            if time.monotonic() - self._warmed > 120 or about and self._has_read != (self.local_llm.key, msgs[0]["content"]):
                self._stream(self._body(msgs, 1, False, "http://127.0.0.1", "local"), 1, builtin=True, cut=True)
        if self.local_llm.fresh:
            self.learned, self.local_llm.fresh = 0.0, False
            self._learning += 1
            threading.Thread(target=self.practise, name="sotto-practice", daemon=True).start()

    def practise(self) -> None:
        """The first time that a graphics chip is given two words at once, or seven, or ten, it takes a second or two for it, and the same goes for its first answers. So
        the first five or six dictations after a start were slow: the driver builds a program for each, on the processor and in one go. This goes through all of that once, in about fifteen
        seconds. It steps aside whenever a dictation wants a model. With the sizes, which ordinary texts need, it goes on right after that: while somebody is still talking, the chip has next to nothing to do."""
        try:
            self._first_times()
        finally:
            self._learning = max(0, self._learning - 1)
            self.learned = self.learned if self._learning else 1.0
            self.practised()

    @property
    def practising(self) -> bool:
        """The clean-up model has been loaded, and the first times that matter aren't over yet."""
        return self._learning > 0 and self.learned < 1

    @property
    def cold(self) -> bool:
        """The clean-up model on this computer is still being loaded, or used for the first time. Until that is over, a text can take seconds, and nobody should wait for it."""
        return self.polisher == "builtin" and (self.practising or not self.local_llm.loaded or self.local_llm.fresh)

    def _first_times(self) -> None:
        server, begun = self.local_llm, self.local_llm.key
        about = {"stream": True, "cache_prompt": True, "temperature": 0}
        sizes = [("/completion", {**about, "n_predict": 1, "prompt": [*range(1000, 1150), *range(2000 + 20 * n, 2000 + 21 * n)]}) for n in range(1, SIZES + 1)]  # any words will do: these are only their numbers
        answers = [("/v1/chat/completions", self._body(text.tuned_messages(t, "prompts", "casual", []), 80, False, "http://127.0.0.1", "local")) for t in PRACTICE]
        steps, put_off, done = [] if server.on_processor else [*sizes, *answers], 0, 0  # ordinary texts need the first part

        def over() -> bool:
            if done >= SIZES:
                return bool(self._needed) or time.monotonic() - self._wanted < MAKE_WAY_S
            return bool(self._needed) and put_off < 3  # this has to come to its end, also if somebody talks without a pause
        while steps:
            while over():
                time.sleep(0.02)
            if server.key != begun or not server.running:  # it has ended, or was started anew
                return
            path, body = steps[0]
            self._has_read = ("", "")
            try:
                with server.busy(), self._turn(_whenever):
                    for _ in line.ask(httpx.Request("POST", server.url.removesuffix("/v1") + path, headers={"Authorization": f"Bearer {server.key}"}, json=body), 20, over):
                        pass
            except line.TakenBack:  # once more, in a moment. What the driver has built stays
                put_off += 1
                continue
            except httpx.HTTPError as e:  # nothing for 20 seconds, or only an error
                server.unanswered(error=isinstance(e, httpx.HTTPStatusError) and e.response.status_code >= 500)
            steps.pop(0)
            put_off, done = 0, done + 1
            if done <= SIZES and server.key == begun:
                self.learned = done / SIZES
                self.practised()

    def wake(self) -> None:
        """Have the clean-up model ready before going on. check() only starts it."""
        self.check()
        if self.polisher == "builtin":
            self.warm_up()

    def _wake_ollama(self) -> None:
        """Ollama drops idle models after five minutes; have it load ours while the user is talking."""
        try:
            self.http.post(self.config["llm_url"].rstrip("/").removesuffix("/v1") + "/api/generate",
                           json={"model": self.config["llm_model"], "keep_alive": "30m"}, timeout=0.3)
        except httpx.HTTPError:
            pass  # it keeps loading after we stop waiting

    def models(self, which: str) -> list[str]:
        r = self.http.get(self._url(which, "/models"), headers=self._headers(which), timeout=8)
        r.raise_for_status()
        return sorted(str(m["id"]).removeprefix("models/") for m in r.json()["data"])

    # --- speech ------------------------------------------------------------------------------------------
    def transcribe(self, pcm: bytes, talk: str = "", over: Callable[[], bool] | None = None) -> str:
        """`talk`: the name of a piece that `peek` has heard the beginning of. `over`: tells that nobody needs the words any more. Then a large model on this computer stops."""
        if len(pcm) < audio.RATE * 2 * 0.2:
            return ""
        pieces = audio.split(pcm)
        if len(pieces) > 1:
            return " ".join(filter(None, (self.transcribe(p, over=over) for p in pieces)))
        c = self.config
        if c["stt_source"] == "builtin":
            if not localstt.installed(c["stt_local"]):
                raise ServerError("Download a speech model first")
            return self._tidy(self._local(c["stt_local"], pcm, talk, over))
        here, server, seconds = self.stand_in(), self.server, len(pcm) / (audio.RATE * 2)
        try:
            if self.away and (here or c["offline_command"]):
                raise ServerError("Can't reach the speech server")  # already known: don't wait for timeouts
            if here and server.hangs:
                raise ServerError("The speech server doesn't answer")
            if here and not self._reached():
                raise ServerError("Can't reach the speech server")
            wav = audio.wav_bytes(pcm)
            heard = self._ask_in_time(server, wav, seconds) if here else server.ask(lambda: self._ask_server(wav), seconds)
            self.stood_in = ""
            return self._tidy(heard)
        except ServerError as e:
            if here:
                self.stood_in = str(e)
                if self._pair(here) and not self.local.loaded(here):
                    with suppress(localstt.SpeechError):
                        return self._tidy(self.local_quick.transcribe(locallm.QUICK, pcm, c["language"]))
                return self._tidy(self._local(here, pcm))
            if c["offline_command"]:
                return self._tidy(self._run_command(pcm))
            raise

    def _local(self, model: str, pcm: bytes, talk: str = "", over: Callable[[], bool] | None = None) -> str:
        self._hand_over()
        try:
            # Cohere can leave out ums by itself. With a clean-up model on hand, let that decide instead.
            with self._first():
                return self.local.transcribe(model, pcm, self.config["language"], clean=self.config["cleanup"] and not self.polisher, talk=talk, over=over)
        except localstt.SpeechError as e:
            raise ServerError(str(e)) from None

    @property
    def quick(self) -> str:
        """A second speech model for the last words, if there is one: a third as large as the chosen one, nearly as accurate, and three times as fast."""
        c = self.config
        return locallm.QUICK if c["stt_source"] == "builtin" and c["stt_local"] == locallm.SPEECH and locallm.ROOMY and localstt.installed(locallm.QUICK) else ""

    @property
    def quick_is_ready(self) -> bool:
        """Is it in memory? Otherwise the large one is done sooner."""
        self._hand_over()
        return self.local_quick.loaded(locallm.QUICK)

    @property
    def large_is_ready(self) -> bool:
        return self.local.loaded(self.config["stt_local"])

    def _hand_over(self) -> None:
        """The quick one was in use by itself until now, and the large one has just been chosen, or has arrived. The quick one stays in memory, or there would be none for some seconds."""
        if self.quick and self.local.loaded(locallm.QUICK):
            with self._swapping:
                if self.local.loaded(locallm.QUICK) and not self.local_quick.loaded(locallm.QUICK):
                    self.local, self.local_quick = self.local_quick, self.local

    def _quick_first(self) -> None:
        """It's there after two seconds, and the large one after eight. In between it hears everything, so that nobody waits for the large one."""
        self._hand_over()
        with suppress(localstt.SpeechError):
            self.local_quick.load(locallm.QUICK)

    @property
    def is_writing(self) -> bool:
        """The large model has taken in the sound, which is most of the work, and the first words are there."""
        return self.local.writing

    def transcribe_quickly(self, pcm: bytes) -> str:
        """With the quick model, or the usual one if that doesn't work."""
        if len(pcm) >= audio.RATE * 2 * 0.2 and (name := self.quick):
            with suppress(localstt.SpeechError), self._first():
                return self._tidy(self.local_quick.transcribe(name, pcm, self.config["language"]))
        return self.transcribe(pcm)

    @property
    def peeks(self) -> bool:
        """Whether a dictation is listened to while it is still being spoken: only on this computer, where it costs nobody anything."""
        c = self.config
        return c["stt_source"] == "builtin" and localstt.installed(c["stt_local"])

    @property
    def short_pieces(self) -> bool | str:
        """Whether the speech model takes much longer over long pieces, and hears shorter ones just as well. "long": it does, but a quick one takes over at the end."""
        return self.peeks and localstt._llama(self.config["stt_local"]) and ("long" if self.quick else True)

    @property
    def loading(self) -> bool:
        """Is a speech model on its way into memory? That can take a while, and ends by itself."""
        return self.local.loading or self.local_quick.loading

    def unblock(self) -> None:
        """Whoever listens to a dictation doesn't get any further, so it begins anew."""
        self.local.kill()
        self.local_quick.kill()

    def hurry(self) -> None:
        """What is being listened to in advance is out of date."""
        self.local.hurry()
        self.local_quick.hurry()

    def peek_quickly(self, pcm: bytes, wanted: Callable[[], bool]) -> str | None:
        """peek(), with the quick model."""
        with suppress(localstt.SpeechError), self._first():
            heard = self.local_quick.peek(self.quick, pcm, self.config["language"], False, "", wanted)
            return None if heard is None else self._tidy(heard)
        return None

    def peek(self, pcm: bytes, talk: str, wanted: Callable[[], bool]) -> str | None:
        """The words so far. None if something more important came in between, or if it's no longer `wanted` once it's its turn."""
        self._hand_over()
        try:
            with self._first():
                heard = self.local.peek(self.config["stt_local"], pcm, self.config["language"], self.config["cleanup"] and not self.polisher, talk, wanted)
        except localstt.SpeechError:
            return None  # the real thing will say so
        return None if heard is None else self._tidy(heard)

    @staticmethod
    def _tidy(t: str) -> str:
        t = " ".join(t.split())
        return "" if re.fullmatch(r"\W*(blank_audio|silence|no speech|music)?\W*", t, re.I) else t

    def _ask_in_time(self, server: Far, wav: bytes, seconds: float) -> str:
        """A model on this computer can do it as well, so nobody waits for ever. What was begun goes on, to find out whether an answer comes, and after how long."""
        patience, over, got = server.patience(seconds), threading.Event(), {}

        def ask() -> None:
            try:
                got["words"] = server.ask(lambda: self._ask_server(wav), seconds, patience)
            except Exception as e:  # also that LibreWispr is closing
                got["error"] = e
            finally:
                over.set()
        threading.Thread(target=ask, name="sotto-server", daemon=True).start()
        if patience and not over.wait(patience * 0.7):
            threading.Thread(target=self._get_stand_in, daemon=True).start()  # it will most likely be needed
            over.wait(patience * 0.3)
        if not over.is_set():
            raise ServerError("The speech server took too long" if patience else "The speech server doesn't answer")
        if "error" in got:
            raise got["error"]
        return got["words"]

    def _ask_server(self, wav: bytes) -> str:
        if not self.config["stt_url"]:
            raise ServerError("Set up speech recognition first")
        data = {"response_format": "json", "model": self.config["stt_model"], "language": self.config["language"]}
        data = {k: v for k, v in data.items() if v}
        for attempt in (1, 2):
            try:
                r = self.http.post(self._url("stt", "/audio/transcriptions"), headers=self._headers("stt"), data=data,
                                   files={"file": ("speech.wav", wav, "audio/wav")})
            except httpx.ConnectTimeout:
                self.away = True
                raise ServerError("Can't reach the speech server") from None
            except httpx.TimeoutException:
                raise _Silent("The speech server took too long") from None
            except (httpx.HTTPError, httpx.InvalidURL):
                if attempt == 1:
                    continue  # a kept-alive connection that went stale
                self.away = True
                raise ServerError("Can't reach the speech server") from None
            if r.status_code in (401, 403):
                self.config.forget_secrets()
                if attempt == 1:
                    continue
                raise ServerError("The speech server rejected the API key")
            if not r.is_success:
                raise ServerError(_said(r) or f"The speech server answered {r.status_code}")
            try:
                return str(r.json().get("text", ""))
            except ValueError:
                raise ServerError("The speech server sent something unexpected") from None
        return ""

    def _run_command(self, pcm: bytes) -> str:
        fd, path = tempfile.mkstemp(suffix=".wav", dir=os.environ.get("XDG_RUNTIME_DIR"))
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(audio.wav_bytes(pcm))
            cmd = [os.path.expanduser(a).replace("{wav}", path) for a in shlex.split(self.config["offline_command"])]
            r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=180)
            if r.returncode:
                raise ServerError("Can't reach the speech server")
            return r.stdout
        except (OSError, subprocess.TimeoutExpired):
            raise ServerError("Can't reach the speech server") from None
        finally:
            os.unlink(path)

    # --- clean-up ----------------------------------------------------------------------------------------
    def _body(self, messages: list[dict], limit: int, plain: bool, url: str, model: str, heat: float = 0) -> dict:
        body = {"model": model, "messages": messages, "stream": True}
        if plain:
            return body
        body |= {"temperature": heat, "max_tokens": limit}
        if providers.is_local(url):  # turn "thinking" off, in the two dialects local servers understand
            body |= {"reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}}
        return body

    def polish(self, raw: str, category: str, style: str, words: list[str], before: str = "", hints=(), like: list[tuple[str, str]] = (), who: str = "",
               until: Callable[[], float] = _whenever) -> str | None:
        """Cleaned text, or None when the model is unavailable, slow or produced something suspicious. like: earlier dictations, and how the user wanted them.
        who: what `polisher` said when this text began. until: tells when it has to be there. After that, nothing is begun or asked again."""
        builtin = (who or self.polisher) == "builtin"
        url, model = self.config["llm_url"], self.config["llm_model"]
        if builtin:
            url, model = "http://127.0.0.1", self._built_in()
            with self.local_llm.busy():
                if not self.local_llm.ready(model, max(0.0, min(FIRST_TOKEN_S, until() - time.monotonic())), lambda: self._halted or time.monotonic() > until()):
                    return None
        limit = text.length(raw) * 3 + 80
        spare = not builtin and getattr(self._here, "hurried", False) and bool(self._built_in())  # somebody waits, and somebody else can take over
        if not builtin and not providers.is_local(url):
            like = ()  # what was said earlier stays here
        if text.is_tuned(model):
            msgs = text.tuned_messages(raw, category, style, words, hints)
        else:
            msgs = text.messages(raw, category, style, words, before, hints, self.config["style_notes"].get(category, ""))
        if like:
            gap = "\n" if text.is_tuned(model) else ""
            msgs[-1:-1] = [m for heard, wanted in like for m in ({"role": "user", "content": f"<transcript>{gap}{heard}{gap}</transcript>"}, {"role": "assistant", "content": wanted})]
        # Current Claude and OpenAI reasoning models refuse a temperature or max_tokens. Learn that once.
        plain = (url, model) in self._plain or urlsplit(url).hostname == "api.anthropic.com"
        for attempt in (1, 2):
            begun = time.monotonic()
            status, out = self._stream(self._body(msgs, limit, plain, url, model), limit, first=PROMPT_S if spare else FIRST_TOKEN_S, builtin=builtin, until=until)
            took = time.monotonic() - begun
            if out is None and status == 0 and spare and (took > PROMPT_S * 0.9 or not self.llm_ready) and not self._halted:
                self._slow_until = time.monotonic() + 60  # it's gone, or busy with something else, and somebody is waiting
                raise _Slow
            if status == 400 and not plain:
                plain = True
                self._plain.add((url, model))
                continue
            break
        if not builtin and status == 404:
            self._missing[url, model] = time.monotonic() + AWAY_MOST_S
        elif not builtin and out is not None:
            self._missing.pop((url, model), None)
        if out is None:
            if spare and status >= 400:  # it's there, but it won't do it
                self._slow_until = time.monotonic() + 60
                raise _Slow
            return None
        again = until() - time.monotonic() > took  # is there time to ask once more?
        clean, known = text.tidy(out, style), [*words, *(h.word for h in hints)]
        if like and (made_up(raw, clean, " ".join(w for _, w in like)) or not text.plausible(raw, clean, known) or len(text.lost(raw, clean)) > 2 or text.turned(raw, clean)):
            return self.polish(raw, category, style, words, before, hints, who=who, until=until) if again else None  # led astray: without them, then
        if words and made_up(raw, clean, " ".join(words)):
            return self.polish(raw, category, style, [], before, hints, who=who, until=until) if again else None
        if not text.plausible(raw, clean, known) or text.answered(raw, clean):
            return None
        if cut := text.torn_out(raw, clean):  # one after the other, then neither can stand in for the other
            if not again:
                return None
            first = self.polish(raw[:cut].strip(), category, style, words, before, hints, who=who, until=until)
            second = first and self.polish(raw[cut:], category, style, words, f"{before} {first}".strip(), hints, who=who, until=until)
            return f"{first}{'' if first[-1] in '.?!:' else '.'} {second}" if second else None
        if text.turned(raw, clean):  # it reads well and says the opposite, so nobody would notice
            return None
        clean = text.own_words(raw, clean, known)
        wrong = text.invented(raw, clean)
        if wrong and text.is_tuned(model):  # it can't be asked again
            clean, wrong = text.as_said(raw, clean, wrong), []
            if text.invented(raw, clean):
                return None
        if wrong:
            if not again:
                return None
            more = [*msgs, {"role": "assistant", "content": clean}, {"role": "user", "content":
                     f"{', '.join(wrong)}: that isn't what was said. Return the whole text again with every number exactly as it was spoken."}]
            _, out = self._stream(self._body(more, limit, plain, url, model), limit, builtin=builtin, until=until)
            second = text.tidy(out or "", style)
            if not text.corrects(clean, second) or text.invented(raw, second):
                return None
            clean = second
        if text.misnumbered(raw, clean, known):
            return None
        if gone := text.lost(raw, clean):  # nothing that was said may disappear
            if text.is_tuned(model):  # it can't be asked for more
                return clean if len(gone) < 3 else None
            if again:
                more = [*msgs, {"role": "assistant", "content": clean}, {"role": "user", "content":
                        f"This is missing: {', '.join(dict.fromkeys(gone))}. Return the whole text again with nothing left out, except what the speaker took back."}]
                _, out = self._stream(self._body(more, limit, plain, url, model), limit, builtin=builtin, until=until)
                second = text.tidy(out or "", style)
                if text.completes(clean, second, gone):
                    clean, gone = second, text.lost(raw, second)
            if text.too_much(raw, gone):
                return None
        return clean

    def edit(self, instruction: str, selection: str, category: str, personal: Personal) -> str:
        """Carry out a spoken instruction on the selected text, or write something new. redo.Unsure if what comes back can't be meant, after it was asked twice."""
        if len(selection) > text.EDIT_LIMIT:
            raise ServerError("That's too much text to edit at once")
        wish, known, why, first = personal.fix(instruction)[0], personal.relevant(instruction, 20), "", ""
        for heat in (0, 0.4):
            out = text.tidy_edit(self._general(text.edit_messages(wish, selection, category, known, why), len(selection) // 2 + 900, heat), selection)
            out = redo.signed(out, self.config["name"])
            if not (why := redo.trouble("", selection, out, wish)):
                return out
            first = first or out
        raise redo.Unsure(why, first)

    def rewrite(self, kind: str, order: str, words: str, personal: Personal, others: list[str] = (), halt: threading.Event | None = None) -> str:
        """Do with a text what somebody has saved for it. kind: a key of redo.READY, or "" for an instruction of their own. others: what they have seen already, and want another
        version of. halt: they don't want it any more. redo.Unsure if the answer can't be trusted, after it was asked twice."""
        self._here.halt = halt
        if len(words) > text.EDIT_LIMIT:
            raise ServerError("That's too much text to rewrite at once")
        if kind and redo.is_code(words):
            raise redo.Unsure("That's program code. A model could change what it does.")
        known = [w for w in personal.relevant(words, 20) if w.lower() in words.lower()]
        why = first = ""
        for heat in (0.7 if others else 0, 0.4):
            out = redo.tidied(self._general(redo.messages(order, words, known, why, others), len(words) // 2 + (300 if kind else 900), heat), words)
            if not (why := redo.trouble(kind, words, out, order)):
                return out
            first = first or out
            log("rewrite: the answer isn't good enough")
        raise redo.Unsure(why, first)

    def wake_editor(self) -> None:
        """Have the model for rewriting in memory while somebody is still choosing. The first time, that takes most of the time."""
        if self.can_edit and not self.server_writer:
            self.local_big.ensure(locallm.for_notes(self.config["notes_model"]))

    def _general(self, msgs: list[dict], limit: int, heat: float = 0) -> str:
        """An answer from the model that can carry out instructions. The one for clean-up only knows how to tidy dictation."""
        own = locallm.for_notes(self.config["notes_model"])
        if not self.can_edit:
            raise ServerError("Editing by voice needs a larger model. Add one on the Models page")
        server = self.server_writer and (self.llm_ready or (self.config["llm_source"] != "server" or not self.config["cleanup"]) and self._editor_up())  # with clean-up off, nobody has asked it yet
        if not server and not own:
            raise ServerError("The model for editing isn't available right now")
        if not server:
            return self._ask_big(msgs, limit, heat=heat)
        url, model = self.config["llm_url"], self.server_writer
        plain = (url, model) in self._plain or urlsplit(url).hostname == "api.anthropic.com"
        status, out = self._stream(self._body(msgs, limit, plain, url, model, heat), limit, first=20)
        if status == 400 and not plain:
            self._plain.add((url, model))
            status, out = self._stream(self._body(msgs, limit, True, url, model), limit, first=20)
        if status == 404 and own:
            return self._ask_big(msgs, limit, heat=heat)
        if status == 404:
            raise ServerError(GONE)
        if not out or not out.strip():
            raise ServerError("The model didn't come up with anything")
        return out

    # --- notes -------------------------------------------------------------------------------------------
    @property
    def writer(self) -> str:
        """Who writes notes: "server", "builtin" or "". With clean-up on this computer, recordings stay on it too, whatever else is set up."""
        c = self.config
        if c["llm_source"] == "server" and self.server_writer:
            return "server"
        return "builtin" if locallm.for_notes(self.config["notes_model"]) else ""

    def warm_writer(self, messages: list[dict]) -> None:
        """Get the general model into memory if it runs here, and have it read the beginning of what it will be asked."""
        if self.writer == "builtin" and self.local_big.ensure(locallm.for_notes(self.config["notes_model"])):
            self._stream(self._body(messages, 1, False, "http://127.0.0.1", "local"), 1, first=60, local=self.local_big, cut=True)

    def ask(self, messages: list[dict], limit: int, cut: bool = False) -> str:
        """An answer from a general model, however long it takes. With `cut`, one that ran into the limit is fine too."""
        who = self.writer
        if not who:
            raise ServerError("Writing notes needs a larger model. Add one on the Models page")
        if who == "builtin":
            return self._ask_big(messages, limit, cut)
        if not self._editor_up():
            if locallm.for_notes(self.config["notes_model"]):
                return self._ask_big(messages, limit, cut)
            raise ServerError("The model for notes isn't available right now")
        url, model = self.config["llm_url"], self.server_writer
        plain = (url, model) in self._plain or urlsplit(url).hostname == "api.anthropic.com"
        status, out = self._stream(self._body(messages, limit, plain, url, model), limit, first=120, pace=4, cut=cut)
        if status == 400 and not plain:
            self._plain.add((url, model))
            status, out = self._stream(self._body(messages, limit, True, url, model), limit, first=120, pace=4, cut=cut)
        if status == 404 and locallm.for_notes(self.config["notes_model"]):
            return self._ask_big(messages, limit, cut)
        if status == 404:
            raise ServerError(GONE)
        if not out or not out.strip():
            raise ServerError("The model didn't answer")
        return out

    def look(self, jpeg: bytes, prompt: str) -> str | None:
        """What a picture shows, or None if no model here can see."""
        msgs = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}}, {"type": "text", "text": prompt}]}]
        url, model = self.config["llm_url"], self.server_writer
        if self.writer == "server" and (url, model) not in self._blind and self._editor_up():
            for plain in dict.fromkeys(((url, model) in self._plain or urlsplit(url).hostname == "api.anthropic.com", True)):
                status, out = self._stream(self._body(msgs, 1200, plain, url, model), 1200, first=60, pace=8, cut=True, seen=True)
                if out is not None:
                    return out
            if 400 <= status < 500:
                self._blind.add((url, model))
        try:
            return self._ask_big(msgs, 1200, cut=True, seen=True) if locallm.for_notes(self.config["notes_model"]) else None
        except ServerError:
            return None

    def _ask_big(self, messages: list[dict], limit: int, cut: bool = False, seen: bool = False, heat: float = 0) -> str:
        if not self.local_big.ensure(locallm.for_notes(self.config["notes_model"])):
            raise ServerError("The notes model couldn't start")
        _, out = self._stream(self._body(messages, limit, False, "http://127.0.0.1", "local", heat), limit, first=400, pace=2, local=self.local_big, cut=cut, seen=seen)
        if not out or not out.strip():
            raise ServerError("The model didn't answer")
        return out

    def _editor_up(self) -> bool:
        return self._guard_ok() if self.config["llm_guard"] else self._probe("llm") == ""

    def _stream(self, body: dict, limit: int, first: float = FIRST_TOKEN_S, builtin: bool = False, pace: float = 25, local=None, cut: bool = False, seen: bool = False,
                until: Callable[[], float] = _whenever) -> tuple[int, str | None]:
        """seen: it's about a picture, where a model can get stuck: then what it wrote before that counts. first: seconds to wait for the first word; pace: the fewest tokens a second worth waiting for.
        until: tells by when the first word has to be there, or all of them if it's `strict`."""
        local, out, asked, begun, about = local or (self.local_llm if builtin else None), [], time.monotonic(), 0.0, {}
        sent, cold = False, builtin and self.cold
        strict = getattr(until, "strict", False)
        try:
            with local.busy() if local else nullcontext(), self._turn(until) if builtin else nullcontext():
                waited = time.monotonic() - asked
                if (first := min(first, until() - time.monotonic())) <= 0:
                    raise line.TakenBack
                deadline, sent = time.monotonic() + first + 2 + limit / pace, True
                for attempt in (1, 2):
                    try:
                        for row in self._rows(body, first, local, lambda: self._halted or (strict or not out) and time.monotonic() > until()):
                            if time.monotonic() > deadline or self._halted:
                                return 0, None
                            if not row.startswith("data:") or row.endswith("[DONE]"):
                                continue
                            got = json.loads(row[5:])
                            if builtin and not begun:  # from here on, it has read all that it was asked with
                                local.answered()
                                self._warmed, self._has_read = time.monotonic(), (local.key, body["messages"][0]["content"])
                            begun, about = begun or time.monotonic(), got.get("timings") or about
                            choice = (got.get("choices") or [{}])[0]
                            out.append((choice.get("delta") or {}).get("content") or "")
                            if seen and len(out) % 20 == 0 and (at := text.stuck("".join(out))) is not None:
                                out[:] = ["".join(out)[:at]]
                                break
                            if choice.get("finish_reason") == "length" and not cut:
                                return 0, None
                        break
                    except httpx.RemoteProtocolError:  # llama.cpp closes a kept-alive connection now and then, just as it's used again
                        if attempt == 2 or out:
                            return 0, None
        except httpx.HTTPStatusError as e:
            if builtin and e.response.status_code >= 500:
                local.unanswered(error=True)
            return e.response.status_code, None
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, line.TakenBack) as e:
            if not local and isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout)):
                self.llm_ready = False  # until it answers again. So one that sleeps keeps somebody waiting once, and not with every text
            if builtin and sent and not begun and not self._halted and not cold:  # giving up on a cold one after a moment says nothing about it. Practising notices if it hangs
                local.unanswered()
            return 0, None
        if builtin and about:
            log(f"clean-up: {waited * 1000:.0f} ms until its turn, first word {(begun - asked) * 1000:.0f}, all {(time.monotonic() - asked) * 1000:.0f}; read {about.get('prompt_n')} in {about.get('prompt_ms', 0):.0f}, "
                f"wrote {about.get('predicted_n')} in {about.get('predicted_ms', 0):.0f}")
        return 200, re.sub(r"(?s)^\s*<think>.*?</think>", "", "".join(out))

    def _rows(self, body: dict, first: float, local, over: Callable[[], bool]) -> Iterator[str]:
        """The answer line by line. One of our own servers is let go as soon as it's `over`, also before its first word."""
        if local:
            for row in line.ask(httpx.Request("POST", local.url + "/chat/completions", headers={"Authorization": f"Bearer {local.key}"}, json=body), first, over):
                yield row.decode("utf-8", "replace")
            return
        with self.http.stream("POST", self._url("llm", "/chat/completions"), headers=self._headers("llm"), json=body, timeout=httpx.Timeout(first, connect=min(2, first))) as r:
            r.raise_for_status()
            yield from r.iter_lines()

    @contextmanager
    def _turn(self, until: Callable[[], float]) -> Iterator[None]:
        """The clean-up model answers one after the other. Who waits here and not there is gone at once when the text has changed, and nobody waits behind them."""
        while not self.local_llm.turn.acquire(timeout=0.01):
            if self._halted or time.monotonic() > until():
                raise line.TakenBack
        try:
            yield
        finally:
            self.local_llm.turn.release()

    @property
    def _halted(self) -> bool:
        halt = getattr(self._here, "halt", None)
        return bool(halt and halt.is_set())

    @property
    def thinks_ahead(self) -> bool:
        """May a text be cleaned up before it's certain that it's complete? Only where that costs nobody money and goes nowhere new."""
        return self.polisher == "builtin" or self.polisher == "server" and providers.is_local(self.config["llm_url"])

    def clean_ahead(self, halt: threading.Event, *what, **more) -> tuple[str, bool] | None:
        """clean(), for a text that may still change. None if `halt` came first."""
        self._here.halt = halt
        try:
            done = self.clean(*what, **more)
            return None if halt.is_set() else done
        finally:
            self._here.halt = None

    def clean(self, raw: str, category: str, style: str, personal: Personal, before: str = "", project=None, earlier: Earlier | None = None,
              until: Callable[[], float] = _whenever) -> tuple[str, bool]:
        """The open project's names and personal vocabulary, then the model or basic rules. Returns the text and whether the model did it.
        until: tells by when it has to be there, once somebody waits for it."""
        if self._asking and not self.checked:  # the very first time: is there a model at all? After that, what was known before counts until there's a new answer
            self._asking.join(3)
        blocks = text.blocks(raw)
        if len(blocks) > 1:
            done = []
            for b in blocks:
                done.append(self.clean(b, category, style, personal, " ".join(d[0] for d in done)[-300:], project, earlier, until))
            return text.join((d[0] for d in done), kind=category), all(d[1] for d in done)
        fixed, hints = personal.fix(project.fix(raw) if project else raw)
        done, named = None, personal.relevant(fixed)
        tools = category == "prompts" and self.config["tool_names"] and text.is_english(raw)
        if tools:
            fixed = jargon.fix(fixed, named)
        own_way = bool(self.config["style_notes"].get(category))  # they may want their numbers written out
        who = self.polisher  # it may change at any moment, but not within a text
        rules = not who or text.is_tuned(self._built_in() if who == "builtin" else self.config["llm_model"])  # small models need the help. Large ones know better than any rule
        if rules:
            fixed = text.spelled(text.drop_fillers(fixed, not before))
            fixed = fixed if own_way else text.figures(fixed, named)
        elif not before:
            fixed = text.drop_opener(fixed)  # before the model sees it: of "okay so remember" it often leaves the "okay"
        fixed = project.tag(fixed) if project else fixed
        if who:
            if hints or self.config["style_notes"].get(category) or text.needs_llm(fixed, style, category, small=bool(rules)):
                try:
                    self._here.hurried = True
                    with self._first():
                        done = self.polish(fixed, category, style, named, before, hints, earlier.like(raw, category) if earlier else (), who, until)
                except _Slow:  # from the beginning, because the smaller model gets its text prepared
                    return self.clean(raw, category, style, personal, before, project, earlier, until)
                finally:
                    self._here.hurried = False
            else:
                done = text.tidy(text.quick_clean(fixed), style)
        done = _tags_kept(fixed, done) if done and project else done
        out = done if done is not None else text.quick_clean(fixed)
        if rules or done is None:
            out = out if own_way else text.figures(out, named)
            out = text.drop_fillers(out, not before)
            out = jargon.fix(out, named) if tools else out
        elif not before:
            out = text.drop_opener(out)
        out = personal.fix(out)[0]
        out = (_tags_kept(fixed, out) or out) if project else out
        return text.letter(out) if category == "email" else out, done is not None
