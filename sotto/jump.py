"""Going to a message in the chat that is in front.

Claude Code moves its chat only when the user does something in that window. So LibreWispr writes down which message is meant and presses one key for the user, and the plugin there goes to it.
That key follows a question that the user has just spoken, and nothing else. It goes through herdr, to the one pane whose chat was asked about, and herdr gives it to an agent only: if
Claude Code has been closed in the meantime, nothing is typed. Without herdr there is no such way, and the user types /there."""
from __future__ import annotations

import json
import re
import secrets
import time
from contextlib import suppress

from . import project, route
from .config import CACHE_DIR
from .system import LINUX

TARGET, DONE = CACHE_DIR / "chat-target", CACHE_DIR / "chat-done"
KEY_S = 5       # for so long the key counts
TYPED_S = 300   # and what the user types
ANSWER_S = 1.0  # so long the plugin may take
THERE, TYPE, OLD, STAYED = "there", "type", "old", "stayed"


class Ticket:
    """Made when the user begins to speak a question. It lets one key go out, once."""

    def __init__(self):
        self._left = True

    def spend(self) -> bool:
        left, self._left = self._left, False
        return left


def in_front(desktop, target: dict) -> tuple[list[str], list[int]]:
    """Where an agent runs in the window in front: panes of herdr or tmux, and otherwise processes. More than one of them means that nobody can be sure."""
    look = getattr(desktop, "in_front", None)
    tabs = look(target) if look else []
    if not tabs and LINUX and target.get("pid"):  # an editor with a terminal in it
        tabs = project.in_front(target["pid"])
    panes, pids = [], []
    for programs in tabs:
        around = next(((n.partition(":")[0], p) for p, n in programs.items() if n in route.AROUND), None)
        if around:
            panes += [p for p in [route.pane_in_front(*around)] if p]
        else:
            pids += [p for p, n in programs.items() if route.kind_of(n) in route.KINDS]
    return panes, pids


def _put(what: dict) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    new = TARGET.with_suffix(".new")
    new.write_text(json.dumps(what), encoding="utf-8")
    new.replace(TARGET)


def forget() -> None:
    for f in (TARGET, DONE):
        with suppress(OSError):
            f.unlink(missing_ok=True)


def _done(n: str) -> str | None:
    """Why the plugin didn't go there, "" if it did, None if it says nothing."""
    end = time.monotonic() + ANSWER_S
    while time.monotonic() < end:
        with suppress(OSError, ValueError, KeyError, TypeError):
            if (got := json.loads(DONE.read_text(encoding="utf-8")))["n"] == n:
                return str(got["deny"])
        time.sleep(0.01)
    return None


def go(chat: dict, row: str, text: str, ticket: Ticket | None, after: str = "") -> str:
    """Go to this message. Returns what came of it. From a worker thread: it waits for the terminal. `after`: what was said later in this chat, to tell apart what was said more than once."""
    n, now = secrets.token_hex(8), time.time() * 1000
    herdr = chat["pane"].startswith("herdr:")
    press = herdr and ticket is not None and ticket.spend()
    forget()
    _put({"n": n, "session": chat["session"], "row": row, "key": now + KEY_S * 1000 if press else 0, "typed": now + TYPED_S * 1000})
    if not press or not route.TERMINALS["herdr"].press(chat["pane"]):
        return TYPE
    said = _done(n)
    if said == "":
        forget()
        return THERE
    if said is None:  # it has a question open, or the plugin isn't there
        _put({"n": n, "session": chat["session"], "row": row, "key": 0, "typed": now + TYPED_S * 1000})
        return TYPE
    forget()
    if "scrollable" in said:  # the classic mode, where the terminal has the text. Then herdr can go there itself
        return THERE if route.TERMINALS["herdr"].scroll_to(chat["pane"], phrases(text, after)) else STAYED
    return OLD


def phrases(text: str, after: str = "") -> list[tuple[str, int]]:
    """Pieces of a text to look for on the screen, and how often each comes again later. Claude Code draws some of it differently, and breaks lines where the window ends, so there are
    longer and shorter ones. Those that were said only once come first."""
    after = " ".join(re.sub(r"[*_`#>|]+", " ", after).split())
    lines = [re.sub(r"[*_`#>|]+", " ", line).split() for line in re.sub(r"</?pasted_content[^>]*>", "\n", text).split("\n")]
    out = []
    for words in sorted((w for w in lines if w), key=lambda w: -min(len(w), 8))[:3]:
        out += [" ".join(words[i:i + n]) for n in (6, 4, 3) for i in ((0, len(words) // 2) if len(words) > n else (0,))]
    return sorted(((p, after.count(p)) for p in dict.fromkeys(out) if len(p) > 5), key=lambda x: x[1] > 0)
