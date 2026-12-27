"""Windows: LibreWispr is running and connected to a coding agent, and somebody takes it away. The uninstaller asks what else should go, with nothing ticked. Everything is ticked here, and has to be
gone afterwards. python uninstall.py FOLDER_OF_THE_PROGRAM. This deletes the history of whoever runs it, so it only does that in CI."""
import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
if sys.platform != "win32" or not os.environ.get("CI"):
    sys.exit("Only on Windows, in CI")
from sotto import system  # noqa: E402
from sotto.desktop import windows as W  # noqa: E402

program, failures = Path(sys.argv[1]), []
settings, data, agent = system.folder("CONFIG"), system.folder("DATA"), Path.home() / ".pi/agent/extensions/sotto"


def expect(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    ok or failures.append(what)


def soon(what, seconds=30):
    end = time.monotonic() + seconds
    while not (got := what()) and time.monotonic() < end:
        time.sleep(0.2)
    return got


def about(hwnd):
    name, text = ctypes.create_unicode_buffer(100), ctypes.create_unicode_buffer(400)
    W.user32.GetClassNameW(ctypes.c_void_p(hwnd), name, 100)
    W.user32.GetWindowTextW(ctypes.c_void_p(hwnd), text, 400)
    return int(hwnd), name.value, text.value


def windows(parent=None):
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(hwnd, _):
        if W.user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            found.append(about(hwnd))
        return True
    W.user32.EnumChildWindows(ctypes.c_void_p(parent), each, None) if parent else W.user32.EnumWindows(each, None)
    return found


def dialog(kind, title):
    return next((w[0] for w in windows() if kind in w[1] and title in w[2]), 0)


def picture(name):
    if out := os.environ.get("SOTTO_SHOTS"):
        Path(out).mkdir(exist_ok=True)
        W.Desktop().area(0, 0, W.user32.GetSystemMetrics(0), W.user32.GetSystemMetrics(1)).save(f"{out}/uninstall-{name}.png")


def press(*keys):
    W.send_keys([(k, True) for k in keys] + [(k, False) for k in reversed(keys)], tag=0)


subprocess.run([program / "sotto-cli.exe", "connect", "pi", "--yes"], check=True)
expect(agent.exists(), "a coding agent is connected")
running = subprocess.Popen([program / "LibreWispr.exe", "run", "--hidden"])
time.sleep(12)
(data / "models/x").mkdir(parents=True, exist_ok=True)
(data / "models/x/model.onnx").write_bytes(bytes(7_000_000))
(data / "recordings").mkdir(exist_ok=True)
(data / "recordings/talk.opus").write_bytes(bytes(3_000_000))
expect(running.poll() is None and (data / "sotto.db").exists(), f"LibreWispr is running, with a history in {data}")
subprocess.Popen([program / "unins000.exe"])
sure = soon(lambda: dialog("", "LibreWispr Uninstall"))
time.sleep(1)
W.Desktop().to_front(sure)
time.sleep(0.5)
press(0x12, ord("Y"))
form = soon(lambda: dialog("TSetupForm", "LibreWispr"))
time.sleep(1)
picture("asked")
parts = windows(form) if form else []
print("    ", [p[1:] for p in parts], flush=True)
boxes = sorted((p for p in parts if "CheckBox" in p[1]), key=lambda p: "models" in p[2])  # Windows names the last one first
expect(len(boxes) == 2 and "MB)" in boxes[0][2] and "7 MB" in boxes[1][2], "it asks about what is ours and about the models, and says how large they are")
expect(not any(W.user32.SendMessageW(ctypes.c_void_p(b[0]), 0x00F0, 0, 0) for b in boxes), "nothing is ticked")  # BM_GETCHECK
for b in boxes:
    W.user32.SendMessageW(ctypes.c_void_p(b[0]), 0x00F5, 0, 0)  # BM_CLICK
expect(all(W.user32.SendMessageW(ctypes.c_void_p(b[0]), 0x00F0, 0, 0) == 1 for b in boxes), "both can be")
picture("ticked")
for p in parts:
    if p[2] == "Go on":
        W.user32.PostMessageW(ctypes.c_void_p(p[0]), 0x00F5, 0, 0)
expect(soon(lambda: running.poll() is not None, 60), "LibreWispr ends")
expect(soon(lambda: not (program / "LibreWispr.exe").exists(), 90), "and is gone")
done = soon(lambda: dialog("", "LibreWispr Uninstall"))
time.sleep(2)
picture("done")
W.Desktop().to_front(done)
time.sleep(0.5)
press(0x0D)
expect(soon(lambda: not data.exists() and not settings.exists()), f"with the history, the models and the settings: {[str(p) for f in (data, settings) if f.exists() for p in f.rglob('*')][:20]}")
expect(not agent.exists(), "and the agent no longer calls it")
print(f"{len(failures)} failures" if failures else "all good", flush=True)
sys.exit(bool(failures))
