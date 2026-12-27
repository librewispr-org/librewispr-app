"""A LibreWispr voice server: a stronger computer in the house that hears, tidies up and writes for this one. docs/voice-server.md

One link says everything: where it is, its key, and how to recognise it. It has a certificate that it made itself, so nobody needs a domain for an
encrypted connection. The link carries the fingerprint of that certificate, and from then on this one certificate is trusted for this one address."""
from __future__ import annotations

import hashlib
import hmac
import socket
import ssl
import time
from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit

import httpx

from . import __version__, computer
from .sealed import Broken, unb64

PUBLISHED = False  # nobody can download the server yet: no workflow puts it into a release or on ghcr.io. Until one does, the Models page doesn't mention it, except to those who are connected to one
READY_S = 20  # a server that has just been started doesn't know for a moment what it will use


class Trouble(Exception):
    """The message is for the user."""


def is_link(typed: str) -> bool:
    return typed.strip().startswith("sotto:models")


def read_link(link: str) -> dict:
    """sotto:models?server=https://192.168.1.20:8645&key=…&pin=…"""
    u = urlsplit(link.strip())
    q = {k: v[0].strip() for k, v in parse_qs(u.query).items()}
    if u.scheme != "sotto" or u.path != "models":
        raise Trouble("That isn't a link from a voice server")
    if not q.get("server") or not q.get("key"):
        raise Trouble("Part of the link is missing. Copy all of it")
    try:
        at = urlsplit(q["server"])
        good = at.scheme in ("http", "https") and at.hostname and at.hostname.upper() != "ADDRESS" and (at.port or True)
        pin = unb64(q["pin"], 32) if q.get("pin") else b""
    except (ValueError, Broken):
        raise Trouble("Part of the link is damaged. Copy it again") from None
    if not good:
        raise Trouble("Put the address of the server into the link, in the place of ADDRESS")
    if pin and at.scheme != "https":
        raise Trouble("Part of the link is damaged. Copy it again")
    return {"address": f"{at.scheme}://{at.netloc}", "key": q["key"], "pin": pin}


def trust(pem: str) -> ssl.SSLContext:
    """Only this one certificate. Its name doesn't matter then, because nobody else has its key."""
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    c.check_hostname = False
    c.load_verify_locations(cadata=pem)
    return c


def certificate(address: str, pin: bytes) -> str:
    """The certificate that the server shows, if it's the one that the link is about."""
    at = urlsplit(address)
    look = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    look.check_hostname, look.verify_mode = False, ssl.CERT_NONE  # it's compared right here, before anything is sent
    try:
        with socket.create_connection((at.hostname, at.port or 443), timeout=5) as s, look.wrap_socket(s, server_hostname=at.hostname) as t:
            raw = t.getpeercert(binary_form=True) or b""
    except ssl.SSLError:
        raise Trouble("There is something else at this address, and not a voice server") from None
    except OSError:
        raise Trouble("Can't reach the voice server. Is it running, and is this computer in the same network?") from None
    if not hmac.compare_digest(hashlib.sha256(raw).digest(), pin):
        raise Trouble("This isn't the server that the link is from. If you have set it up anew, use its new link")
    return ssl.DER_cert_to_PEM_cert(raw)


def meet(link: str, wait: float = READY_S, over: Callable[[], bool] = lambda: False) -> tuple[dict, str]:
    """(settings, what to tell the user). Asks the server what it has, and has it hear a sentence."""
    to = read_link(link)
    pem = certificate(to["address"], to["pin"]) if to["pin"] else ""
    with httpx.Client(verify=trust(pem) if pem else True, trust_env=not pem, timeout=httpx.Timeout(60, connect=5), headers={"Authorization": f"Bearer {to['key']}", "User-Agent": f"LibreWispr/{__version__}"}) as web:
        until = time.monotonic() + wait
        try:
            while True:
                r = web.get(to["address"] + "/v1/librewispr")
                if r.status_code == 401:
                    raise Trouble("The server doesn't accept the key in this link. It may have a new one: librewispr-voice link prints it")
                r.raise_for_status()
                about = r.json()
                if about.get("speech") or about["state"] == "stuck":
                    break
                if time.monotonic() > until or over():
                    raise Trouble("The server is still getting ready. Try again in a few minutes")
                time.sleep(1)
            if about["state"] == "stuck":
                raise Trouble(f"The server can't start: {str(about.get('fault', ''))[:200]}")
            took = None
            if about["state"] == "ready":
                begun = time.monotonic()
                r = web.post(to["address"] + "/v1/audio/transcriptions", data={"language": "en"} if "en" in (about["speech"].get("languages") or ["en"]) else {}, files={"file": ("speech.wav", computer.SAMPLE.read_bytes(), "audio/wav")})
                r.raise_for_status()
                took = time.monotonic() - begun
                if not computer.heard_right(str(r.json()["text"])):
                    raise Trouble("The server answers, but it mishears. Look at its log")
            names = {k: about[k] for k in ("speech", "cleanup", "writer") if about.get(k)}
            jobs = ", ".join(f"{what} with {str(names[k]['label'])[:60]}" for k, what in (("speech", "hears"), ("cleanup", "tidies up"), ("writer", "writes notes")) if k in names)
            ids = {k: str(v["id"]) for k, v in names.items()}
        except httpx.HTTPStatusError as e:
            raise Trouble(f"There is something else at this address, and not a voice server ({e.response.status_code})") from None
        except httpx.HTTPError:
            raise Trouble("Can't reach the voice server. Is it running, and is this computer in the same network?") from None
        except (ValueError, KeyError, TypeError, AttributeError):
            raise Trouble("There is something else at this address, and not a voice server") from None
    url = to["address"] + "/v1"
    out = {"server_certs": {to["address"]: pem} if pem else {}, "stt_source": "server", "stt_url": url, "stt_key": to["key"], "stt_model": ids["speech"], "stt_coming": ""}
    if "cleanup" in ids or "writer" in ids:
        out |= {"llm_url": url, "llm_key": to["key"], "llm_model": ids.get("cleanup", ""), "llm_writer": ids.get("writer", ""), "llm_guard": ""}
    if "cleanup" in ids:
        out |= {"cleanup": True, "llm_source": "server"}
    state = f"A sentence takes {f'{took:.1f} seconds' if took >= 0.1 else 'less than a tenth of a second'}, there and back." if took is not None else "It's still downloading its models. Until it's done, this computer does the work." if about["state"] == "downloading" else "It's still loading its models."
    return out, f"Connected. It {jobs}. {state}"
