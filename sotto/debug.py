"""What happens, and how long it takes. The last of it stays in memory, for a report about a problem (report.py), and SOTTO_DEBUG=1 prints it as well."""
from __future__ import annotations

import os
import sys
import threading
import time
from collections import deque
from contextlib import suppress
from types import CodeType

KEPT = 300  # about fifteen dictations. In memory, they are as large as one second of sound
_T0 = time.monotonic()
_lines: deque[str] = deque(maxlen=KEPT)
_sentences: set[str] = set()  # everything that LibreWispr itself says
_read: set[str] = set()


def now() -> str:
    return f"{time.monotonic() - _T0:8.3f}"


def log(*what, keep: bool = True) -> None:
    """Never text, titles, names or keys. `keep`: in a report, too."""
    line = " ".join((now(), *map(str, what)))
    if keep:
        _lines.append(line)
    if os.environ.get("SOTTO_DEBUG"):
        print(line, file=sys.stderr, flush=True)


def lately() -> list[str]:
    return list(_lines)


def error(e: BaseException | None, what: str = "") -> None:
    """What kind of mistake it is and where in the code. Not what it says, because that can be a text, or the name of a file."""
    if e is None:
        return
    places, tb = [], e.__traceback__
    while tb:
        code = tb.tb_frame.f_code
        places.append(f"{os.path.basename(code.co_filename)}:{tb.tb_lineno} {code.co_name}")
        tb = tb.tb_next
    log(f"{what or 'error'}:", type(e).__name__, *(a for a in e.args if isinstance(a, int)), "at", " > ".join(places[-4:]))


def catch() -> None:
    """From now on, note the mistakes that nobody has thought of. They are printed as before."""
    def into(module, name: str, which) -> None:
        before = getattr(module, name)

        def hook(*a) -> None:
            with suppress(Exception):
                error(which(*a))
            before(*a)
        setattr(module, name, hook)
    into(sys, "excepthook", lambda kind, e, tb: e)
    into(sys, "unraisablehook", lambda about: about.exc_value)
    into(threading, "excepthook", lambda about: about.exc_value)


def _learn() -> None:
    """The texts in LibreWispr's own code, of the modules that are loaded by now."""
    for name, module in list(sys.modules.items()):
        if name.partition(".")[0] == __package__ and name not in _read:
            _read.add(name)
            with suppress(Exception):
                todo = [module.__spec__.loader.get_code(module.__spec__.name)]
                while todo:
                    one = todo.pop()
                    if isinstance(one, CodeType):
                        todo += one.co_consts
                    elif isinstance(one, tuple):
                        todo += one
                    elif isinstance(one, str) and len(one) < 300:
                        _sentences.add(one)


def own(said: str) -> str:
    """As much of a message as stands in LibreWispr's own code. What follows was put in while it ran, and can be a name, a file or somebody's words."""
    _learn()
    if not said or said in _sentences:
        return said
    return next((said[:n] + "…" for n in range(len(said) - 1, 7, -1) if said[:n] in _sentences), "…")
