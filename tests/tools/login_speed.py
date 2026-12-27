"""macOS: what does it cost to be started at login? The same work, in an app that somebody has opened, in a program that such an app has started, as LibreWispr does with its models, and in one that launchd
has started, with and without "ProcessType: Interactive" in its entry, on a Mac that is idle and on one that is busy, as during a video call. "From a shell" is only for comparing: a rented Mac starts its
shell as a job in the background, and passes that on. python login_speed.py [MODELS_FOLDER]: with a folder, the work is recognizing a sentence, and else only arithmetic."""
import json
import os
import plistlib
import shlex
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

here = Path(__file__).resolve()


def work(out, models):
    """What is timed, in a program of its own."""
    sys.path.insert(0, str(here.parents[2]))
    if models != "-":
        os.environ["SOTTO_MODELS"] = models
        from sotto import localstt
        name, pcm = next(m for m in localstt.MODELS if localstt.installed(m)), (here.parents[1] / "data/speech.wav").read_bytes()[44:]
        r = localstt.Recognizer()
        begun = time.monotonic()
        r.transcribe(name, pcm, "en")
        first = time.monotonic() - begun

        def once():
            r.transcribe(name, pcm, "en")
    else:
        first = 0

        def once():
            sum(n * n for n in range(4_000_000))
    times = []
    for _ in range(8):
        begun = time.monotonic()
        once()
        times.append(time.monotonic() - begun)
    priority = subprocess.run(["ps", "-o", "pri=,nice=", "-p", str(os.getpid())], capture_output=True, text=True).stdout.split()
    if models != "-":
        r.stop()
    Path(out).write_text(json.dumps({"first": first, "times": times, "priority": priority}))


def app(at, command, child):
    """A little app that does nothing but this: itself, or by starting a program."""
    (at / "Contents/MacOS").mkdir(parents=True)
    (at / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "run", "CFBundleIdentifier": f"org.librewispr.test{time.time_ns()}", "CFBundlePackageType": "APPL", "LSUIElement": True}))
    run = at / "Contents/MacOS/run"
    run.write_text(f"#!/bin/sh\n{'' if child else 'exec '}{shlex.join(command)}\n{'exit' if child else ''}\n")
    run.chmod(0o755)
    return at


def main(models):
    tmp, rows, me = Path(tempfile.mkdtemp(prefix="sotto-login-")), {}, f"gui/{os.getuid()}"
    for load in ("idle", "busy"):
        others = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(os.cpu_count() if load == "busy" else 0)]
        for how in ("from a shell", "opened", "started by an app", "at login, as before", "at login, Interactive") * 2:  # twice, because a rented Mac has moods
            out = tmp / f"{len(list(tmp.iterdir()))}.json"
            command = [sys.executable, str(here), "work", str(out), models]
            if how == "from a shell":
                subprocess.run(command, check=True)
            elif "login" not in how:
                subprocess.run(["open", "-n", "-W", "-a", str(app(tmp / f"{time.time_ns()}.app", command, child="started" in how))], check=True, timeout=600)
                if not out.exists():
                    raise SystemExit(f"the app never answered: {how}")
            else:
                label = f"org.librewispr.test{time.time_ns()}"
                entry = tmp / f"{label}.plist"
                entry.write_bytes(plistlib.dumps({"Label": label, "RunAtLoad": True, "ProgramArguments": command, "StandardErrorPath": str(tmp / "errors"), "EnvironmentVariables": {"PATH": os.environ["PATH"]},
                                                  **({"ProcessType": "Interactive"} if "Interactive" in how else {})}))
                subprocess.run(["launchctl", "bootstrap", me, str(entry)], check=True)
                end = time.monotonic() + 600
                while not out.exists() and time.monotonic() < end:
                    time.sleep(0.2)
                time.sleep(0.5)
                subprocess.run(["launchctl", "bootout", f"{me}/{label}"], capture_output=True)
                if not out.exists():
                    print((tmp / "errors").read_text() if (tmp / "errors").exists() else "", flush=True)
                    raise SystemExit("launchd's program never answered")
            rows.setdefault((load, how), []).append(json.loads(out.read_text()))
        for p in others:
            p.kill()
    print(f"{os.cpu_count()} processors, {'recognizing 5 s of speech' if models != '-' else 'arithmetic'}. Seconds: the middle one of all, and the slowest")
    for (load, how), got in rows.items():
        times = [t for g in got for t in g["times"]]
        print(f"{load:5} {how:24} {statistics.median(times):7.3f} {max(times):7.3f}   the first one, with loading: {max(g['first'] for g in got):7.3f}   priority and nice {got[0]['priority']}", flush=True)


if len(sys.argv) > 2 and sys.argv[1] == "work":
    work(*sys.argv[2:])
elif sys.platform == "darwin":
    main(str(Path(sys.argv[1]).resolve()) if len(sys.argv) > 1 else "-")
else:
    raise SystemExit("Only on a Mac")
