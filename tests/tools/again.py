"""LibreWispr is running, as after a login, and somebody opens it: its window has to be there, in front of the others, each time. With the installed program, because only that one is an app to macOS.

usage: again.py /Applications/LibreWispr.app      or, on Windows: again.py ...\\LibreWispr.exe"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
MAC, program = sys.platform == "darwin", Path(sys.argv[1]).resolve()
tmp, failures = Path(tempfile.mkdtemp(prefix="sotto-again-")), []
env = os.environ | {f"XDG_{v}_HOME": str(tmp) for v in ("CONFIG", "DATA", "CACHE")}
(tmp / "librewispr").mkdir()
(tmp / "librewispr/config.json").write_text(json.dumps({"setup_done": True, "setup_seen": True, "sound": "off", "stt_source": "server", "stt_url": "http://127.0.0.1:9/v1", "cleanup": False}))


def soon(what, seconds=10):
    end = time.monotonic() + seconds
    while not (got := what()) and time.monotonic() < end:
        time.sleep(0.1)
    return got


def expect(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    ok or failures.append(what)


if MAC:
    import AppKit
    import ApplicationServices as AX
    import Quartz as Q

    def windows():
        """All that can be seen, from front to back: (program, layer, x, y, width, height)."""
        found = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements, Q.kCGNullWindowID) or []
        return [(int(w["kCGWindowOwnerPID"]), int(w["kCGWindowLayer"]), *(round(w["kCGWindowBounds"][k]) for k in ("X", "Y", "Width", "Height"))) for w in found]

    def there():
        return any(w[0] == p.pid and w[1] == 0 and w[4] > 700 for w in windows())

    def in_front():
        return next((w[0] for w in windows() if w[1] == 0 and w[4] > 200), 0) == p.pid

    def key(code, flags):
        """With Command, that key goes down and up as well. Otherwise macOS takes it for held from then on, and LibreWispr is right not to type anything then."""
        steps = [(code, True, flags), (code, False, flags)]
        for code_, down, flags_ in [(55, True, flags), *steps, (55, False, 0)] if flags else steps:
            e = Q.CGEventCreateKeyboardEvent(None, code_, down)
            Q.CGEventSetFlags(e, flags_)
            Q.CGEventPost(Q.kCGHIDEventTap, e)
            time.sleep(0.03)

    def click(x, y):
        for kind in (Q.kCGEventMouseMoved, Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp):
            Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateMouseEvent(None, kind, (x, y), 0))
            time.sleep(0.1)
    start = [str(program / "Contents/MacOS/LibreWispr"), "run", "--hidden"]  # as launchd does it

    def open_it():
        subprocess.run(["open", "-a", str(program)], check=True)

    def close_it():
        key(13, Q.kCGEventFlagMaskCommand)  # Command + W reaches only the window that has the keyboard
    def keyboard():
        """The program that has it. Not always the one whose window is on top: one without any can have it, too."""
        who = subprocess.run(["lsappinfo", "front"], capture_output=True, text=True).stdout.strip()
        return subprocess.run(["lsappinfo", "info", "-only", "pid", who], capture_output=True, text=True).stdout.strip()
    def push():
        """Something makes LibreWispr the active program, and it has no window. As macOS did by itself on some starts."""
        AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(p.pid).activateWithOptions_(2)
        AX.AXUIElementSetAttributeValue(AX.AXUIElementCreateApplication(p.pid), "AXFrontmost", True)

    def seen(seconds):
        """Who has the keyboard from now on: [(program, since when)]."""
        begun, out = time.monotonic(), []
        while time.monotonic() - begun < seconds:
            now = keyboard()
            if not out or out[-1][0] != now:
                out.append((now, round(time.monotonic() - begun, 2)))
            time.sleep(0.02)
        return out

    def said():
        return [line for line in (tmp / "log").read_text(errors="replace").splitlines() if "in front without a window" in line or "the menu bar was" in line]
    other = ["open", "-a", "TextEdit", str(tmp / "letter.txt")]
    (tmp / "letter.txt").write_text("")
else:
    import ctypes

    from sotto.desktop import windows as W
    desk = W.Desktop()

    def ours():
        """The number of LibreWispr's window, if it can be seen."""
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def each(hwnd, _):
            box = W.w.RECT()
            W.user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(box))
            if W._program(ctypes.c_void_p(hwnd))[1] == p.pid and W.user32.IsWindowVisible(ctypes.c_void_p(hwnd)) and not W.user32.GetWindowLongW(ctypes.c_void_p(hwnd), -20) & 0x80 and box.right - box.left > 700:
                found.append(hwnd)
            return True
        W.user32.EnumWindows(each, None)
        return found

    def there():
        return bool(ours())

    def in_front():
        return (desk.focused() or {}).get("pid") == p.pid
    start = [str(program), "run", "--hidden"]

    def open_it():
        os.startfile(program)

    def close_it():
        W.send_keys([(0x11, True), (0x57, True), (0x57, False), (0x11, False)], tag=0)  # Ctrl + W reaches only the window that has the keyboard
    other = ["notepad.exe"]
    wait = W.w.DWORD()
    W.user32.SystemParametersInfoW(0x2000, 0, ctypes.byref(wait), 0)  # SPI_GETFOREGROUNDLOCKTIMEOUT
    print(f"     Windows keeps others from coming to the front for {wait.value} ms", flush=True)


def left():
    """Everything that runs from the folder of the program: which, by whom it was started, since when, and how."""
    folder = str(program if MAC else program.parent)
    if MAC:
        rows = subprocess.run(["ps", "-axo", "pid=,ppid=,etime=,command="], capture_output=True, text=True).stdout.splitlines()
        return [r.strip() for r in rows if folder in r and str(os.getpid()) not in r.split()[:1] and "again.py" not in r]
    ask = f"Get-CimInstance Win32_Process | Where-Object {{ $_.ExecutablePath -and $_.ExecutablePath.StartsWith('{folder}', 'OrdinalIgnoreCase') }} | ForEach-Object {{ \"$($_.Name), $($_.ProcessId) by $($_.ParentProcessId), since $($_.CreationDate.ToString('HH:mm:ss')): $($_.CommandLine)\" }}"
    return subprocess.run(["powershell", "-NoProfile", "-Command", ask], capture_output=True, text=True).stdout.split("\n")[:-1]


def another_program():
    """Somebody works in it, and so it's in front."""
    subprocess.Popen(other)
    time.sleep(3)
    if not MAC and (found := next((w["id"] for w in desk.windows() if "notepad" in w["app"].lower()), 0)):
        desk.to_front(found)
        time.sleep(1)


if MAC:
    another_program()
    had = keyboard()
p = subprocess.Popen(start, env=env | {"SOTTO_DEBUG": "1"}, stderr=open(tmp / "log", "w"))
time.sleep(12)
expect(p.poll() is None and not there(), "after a login, LibreWispr runs without a window")
if MAC:
    expect(had and keyboard() == had, f"and the program in front keeps the keyboard: it was {had}, now it is {keyboard()}, and LibreWispr is {p.pid}")
another_program()
if MAC:
    print("     by itself so far:", *said() or ["nothing"], sep="\n       ", flush=True)
    if before := len(said()):
        time.sleep(61)  # it counts how often that was in the last minute
    for n in (1, 2):
        push()
        who = seen(2.5)
        ours = next((at for pid, at in who if str(p.pid) in pid), None)
        ends = next((at for pid, at in who if ours is not None and at > ours and pid == had), 99)
        expect(who[-1][0] == had and (ours is None or ends - ours < 0.5) and len([x for x in said()[before:] if "so the keyboard goes back" in x]) >= n,
               f"made active without a window, it gives the keyboard back within half a second, and says so: {who}, {had} had it, and LibreWispr is {p.pid}")
    push()
    time.sleep(1.5)
    expect(str(p.pid) in keyboard() and "it stays there" in said()[-1], f"but it doesn't fight: the third time within a minute it stays: {keyboard()}")
    print("     its log:", *said()[before:], sep="\n       ", flush=True)
    another_program()
    expect(keyboard() == had, f"and TextEdit can be used again: {keyboard()}")
    icon = next((w for w in windows() if w[0] == p.pid and w[1] == 25 and w[3] < 5 and w[5] < 45 and w[4] < 80), None)  # the pill is on the same layer, but not up there
    if icon:
        click(icon[2] + icon[4] / 2, icon[3] + icon[5] / 2)
        menu = lambda: any(w[0] == p.pid and w[1] > 25 and w[5] > 60 for w in windows())  # noqa: E731  (and not the icon's tooltip)
        if not soon(menu, 3):
            print("     nothing came of the click on the icon, once more", flush=True)
            click(icon[2] + icon[4] / 2, icon[3] + icon[5] / 2)
        expect(soon(menu, 3), "a click on the icon in the menu bar opens its menu")
        expect(not there() and not in_front(), "and no window along with it")
        key(53, 0)  # Escape
        time.sleep(1)
    else:
        print("     NOT PROVEN: the icon in the menu bar isn't to be found from here", [w for w in windows() if w[1] == 25], flush=True)
for time_ in ("the first time", "again, after it was closed", "and once more"):
    begun = time.monotonic()
    open_it()
    expect(soon(there) and soon(in_front, 3), f"opening LibreWispr shows its window, in front: {time_}, after {time.monotonic() - begun:.1f} s")
    time.sleep(1)
    close_it()
    if not soon(lambda: not there(), 5):  # the first window of a slow computer may not listen to keys yet
        print("     the keys for closing did nothing, once more", flush=True)
        close_it()
    expect(soon(lambda: not there(), 5), "it has the keyboard, and the keys for closing close it")
    if MAC:
        expect(soon(lambda: keyboard() == had, 3), f"then the program behind it has it again: {keyboard()}")
    time.sleep(1)
open_it()
expect(soon(there), "it's there")
another_program()
print(f"     behind another program now: {not in_front()}", flush=True)
open_it()
expect(soon(in_front), "and opening it brings it back to the front")
expect(p.poll() is None, "all of that was one and the same copy")
print("     what runs from its folder:", *left(), sep="\n       ", flush=True)
p.kill()  # as when it crashes, or somebody ends it by force. What it has started from its own file may not stay: nobody could delete or replace that file then
p.wait(30)
begun = time.monotonic()
gone = soon(lambda: not left(), 5)
expect(gone, f"and when it's killed, nothing of it is left after {time.monotonic() - begun:.1f} s")
gone or print("     still there:", *left(), sep="\n       ", flush=True)
subprocess.run(["killall", "TextEdit"] if MAC else ["taskkill", "/IM", "notepad.exe", "/F"], capture_output=True)
print(f"{len(failures)} failures" if failures else "all good", flush=True)
sys.exit(bool(failures))
