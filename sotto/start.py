"""Starting the app: there is only ever one copy. Two would both hear the key, and write everything twice.

The one that runs holds a locked file in the data folder, from before it does anything until it has closed. The system itself lets go of it, however a program ends, so nothing
is left over after a crash. Whoever finds it locked asks the other one to show its window, by the socket. That one may still be starting, and answers in a moment. Or it's just
closing, as after an update, and never answers: then the new one waits, and takes its place."""
from __future__ import annotations

import io
import os
import shutil
import signal
import sqlite3
import sys
import time
from contextlib import suppress
from pathlib import Path

from .config import DATA_DIR
from .system import FROZEN, MAC, WINDOWS

QUIETLY = "QT_MAC_DISABLE_FOREGROUND_APPLICATION_TRANSFORM"
WAIT_S = 60  # for another copy to say that it's there, or to be gone


def lock(path: Path):
    """The file, locked until it's closed. None if another copy has it."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)  # what was said is nobody else's business
        f = path.open("ab")
    except OSError:  # a full disk, for example. That's no sign of another copy
        return io.BytesIO()
    try:
        if WINDOWS:
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):
        f.close()
        return None
    except OSError:  # a disk that knows no locks, such as some network folders
        pass
    return f


def ended(seconds: float = 20, helpers: float = 3) -> bool:
    """Wait until no copy is running any more, and nothing uses its files. On Windows nobody can delete a file that a program runs from. So there, whatever is left by then is ended: the helper that hears
    or a copy that hangs."""
    end = time.monotonic() + seconds
    while there := (DATA_DIR / "running").exists():
        if mine := lock(DATA_DIR / "running"):
            mine.close()
            break
        if time.monotonic() > end:
            break
        time.sleep(0.1)
    free = not there or bool(mine)
    if not (WINDOWS and FROZEN):
        return free
    from .desktop.windows import running_from
    program, patience = str(Path(sys.executable).with_name("LibreWispr.exe")), time.monotonic() + (helpers if free else 0)
    while left := running_from(program):
        if time.monotonic() > patience + 5:
            return False
        for pid in left if time.monotonic() > patience else ():
            with suppress(OSError):
                os.kill(pid, signal.SIGTERM)  # on Windows that's at once
        time.sleep(0.1)
    return True


def alone(send, what: str = "show"):
    """The lock, once this is the only copy. None if there's another one and it has answered. TimeoutError if there is one that does neither."""
    end, mine, silent = time.monotonic() + WAIT_S, None, 0
    while True:
        mine = mine or lock(DATA_DIR / "running")
        said = send(what, max(0.0, end - time.monotonic()))
        if said is None and mine:
            return mine
        silent += said == b""  # it hung up. Up to version 0.10 that was the answer, and there was no lock. But it may also have closed at that moment, so ask again
        if said or mine and silent > 1:
            return mine.close() if mine else None
        if time.monotonic() > end:
            raise TimeoutError
        time.sleep(0.1)


def full() -> bool:
    try:
        return shutil.disk_usage(DATA_DIR).free < 5_000_000
    except OSError:
        return False


def say(why: str) -> int:
    """In a window, because whoever clicked on an icon sees nothing of what a program says to a terminal."""
    from PySide6.QtWidgets import QApplication, QMessageBox
    if sys.stderr:
        print(why, file=sys.stderr)
    os.environ.pop(QUIETLY, None)  # this has to be seen
    _qt = QApplication.instance() or QApplication(sys.argv[:1])
    QMessageBox.critical(None, "LibreWispr", why)
    return 1


def run(argv: list[str], hidden: bool = False) -> int:
    from . import app, debug
    debug.catch()
    try:
        mine = alone(app.send, "here" if hidden else "show")
    except TimeoutError:
        return say("LibreWispr is open already, but it doesn't answer. Restart the computer, and open it again.")
    if not mine:
        return 0
    if MAC and hidden:  # as after an update. Or Qt takes the keyboard from the program in front as soon as LibreWispr has started
        os.environ[QUIETLY] = "1"
    with mine:
        try:
            a = app.App(argv, hidden=hidden)
        except (sqlite3.Error, OSError) as e:
            return say("LibreWispr can't start, because the disk is full. Make some room, and open it again." if full() else
                       f"LibreWispr can't start, because it can't use its files in {DATA_DIR}: {e}")
        return a.run()
