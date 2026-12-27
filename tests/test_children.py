"""Models hold gigabytes: none may be left behind when LibreWispr is killed."""
import contextlib
import os
import signal
import subprocess
import sys
import time

import pytest

from sotto import children
from sotto.system import MAC, WINDOWS

SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"] if WINDOWS else ["/bin/sleep", "60"]  # on a Mac, Python goes by another name once it runs


def alive(pid: int) -> bool:
    if WINDOWS:
        return str(pid) in subprocess.run(["tasklist", "/fi", f"PID eq {pid}", "/fo", "csv", "/nh"], capture_output=True, text=True).stdout
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def gone(pid: int, within: float = 5) -> bool:
    end = time.monotonic() + within
    while time.monotonic() < end:
        if not alive(pid):
            return True
        time.sleep(0.05)
    return False


def test_a_killed_app_leaves_nothing_behind():
    app = subprocess.Popen([sys.executable, "-c", f"from sotto import children; import time; print(children.start({SLEEP!r}).pid, flush=True); time.sleep(60)"], stdout=subprocess.PIPE, text=True)
    pid = int(app.stdout.readline())
    time.sleep(0.3)
    assert alive(pid)
    app.kill()
    app.wait()
    assert gone(pid)


def suspend(pid: int) -> None:
    """As a program that is busy with something else, such as loading a model: it notices nothing."""
    if WINDOWS:
        import ctypes
        kernel, nt = ctypes.WinDLL("kernel32"), ctypes.WinDLL("ntdll")
        kernel.OpenProcess.restype, nt.NtSuspendProcess.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        assert nt.NtSuspendProcess(kernel.OpenProcess(0x0800, False, pid)) == 0  # PROCESS_SUSPEND_RESUME
    else:
        os.kill(pid, signal.SIGSTOP)


HEARS = "r = localstt.Recognizer(); r._start(); print(r._proc.pid, flush=True)"
ASKS = f"""start = children.start
children.start = lambda *a, **k: (p := start(*a, **k), print(p.pid, flush=True))[0]
computer._program = lambda path: {SLEEP!r}
threading.Thread(target=computer.ask, daemon=True).start()"""


@pytest.mark.parametrize("what", [HEARS, pytest.param(ASKS, marks=pytest.mark.skipif(MAC, reason="there, nobody has to ask"))], ids=["the one that hears", "the one that asks the graphics driver"])
def test_a_helper_from_librewisprs_own_file_ends_with_it(what):
    """It was started in another way. One that was just loading a model outlived an app that was killed, and Windows couldn't delete or replace the file that both run from."""
    app = subprocess.Popen([sys.executable, "-c", f"from sotto import children, computer, localstt; import threading, time\n{what}\ntime.sleep(60)"], stdout=subprocess.PIPE, text=True)
    pid = int(app.stdout.readline())
    time.sleep(0.3)
    assert alive(pid)
    suspend(pid)
    app.kill()
    app.wait()
    try:
        assert gone(pid)
    finally:
        with contextlib.suppress(OSError):
            os.kill(pid, 9)


@pytest.mark.skipif(WINDOWS, reason="a job doesn't go by names")
def test_a_program_that_changes_its_name_ends_as_well():
    """Python does that on a Mac as soon as it runs, and the watcher went by the name."""
    code = "from sotto import children; import time; print(children.start(['/bin/sh', '-c', 'exec /bin/sleep 60']).pid, flush=True); time.sleep(60)"
    app = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    pid = int(app.stdout.readline())
    time.sleep(0.5)
    assert alive(pid)
    app.kill()
    app.wait()
    assert gone(pid)


@pytest.mark.skipif(WINDOWS, reason="a job knows its programs")
def test_a_number_that_belongs_to_something_else_by_now_is_left_alone(monkeypatch):
    assert children._WATCHED.count("s=$(since)") == 1
    monkeypatch.setattr(children, "_WATCHED", children._WATCHED.replace("s=$(since)", "s=earlier"))
    p = children.start(SLEEP)
    time.sleep(0.3)
    p.stdin.close()  # as when the app is gone
    time.sleep(0.7)
    assert p.poll() is None, "it began at another time"
    p.kill()
    p.wait()


def test_a_helper_notices_by_itself_that_the_app_is_gone():
    """Should the system not end it. The app of this test is a program that starts it in the plain way."""
    helper = "import os, sys, time; from sotto import children; children.end_with(int(sys.argv[1])); print(os.getpid(), flush=True); time.sleep(60)"
    app = subprocess.Popen([sys.executable, "-c", f"import os, subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {helper!r}, str(os.getpid())]); time.sleep(60)"], stdout=subprocess.PIPE, text=True)
    pid = int(app.stdout.readline())
    time.sleep(1.5)
    assert alive(pid), "not as long as the app is there"
    app.kill()
    app.wait()
    assert gone(pid)


def test_ended_by_the_app():
    p = children.start(SLEEP)
    time.sleep(0.2)
    assert p.poll() is None
    children.end(p)
    assert p.returncode is not None


@pytest.mark.skipif(WINDOWS, reason="there's no nice")
def test_with_less_priority():
    p = children.start(["nice", "-n", "10", *SLEEP])
    time.sleep(0.3)
    assert os.getpriority(os.PRIO_PROCESS, p.pid) == min(19, os.nice(0) + 10)
    children.end(p)


def test_what_ends_by_itself_is_noticed():
    p = children.start([sys.executable, "-c", "raise SystemExit(3)"])
    assert p.wait(10) == 3
    children.end(p)


def test_a_program_that_cannot_be_tied_to_the_app_is_not_lost(monkeypatch):
    """It's running already. Whoever asked for it has to get it, or nobody could end it."""
    monkeypatch.setattr(children, "WINDOWS", True)
    for answer in (lambda process: False, lambda process: 1 / 0):
        monkeypatch.setattr(children, "_bind", answer)
        p = children.start(SLEEP)
        assert p.poll() is None
        children.end(p)
        assert p.returncode is not None


def test_nobody_waits_for_ever_for_a_program_to_end(monkeypatch):
    """One that waits for a graphics driver that hangs can't be ended by anybody."""
    monkeypatch.setattr(children, "ENDS_S", 0.1)
    p = subprocess.Popen(SLEEP)
    kill, p.kill = p.kill, lambda: None
    children.end(p)
    assert p.poll() is None
    kill()
    p.wait(5)
