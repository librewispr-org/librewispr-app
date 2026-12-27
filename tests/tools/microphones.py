"""Is a microphone that comes, goes or gets another name noticed without a restart? For macOS and Windows, on CI, after a made-up sound card was installed:
it switches that one off and on (Windows) or adds another (macOS), and changes the permission for the microphone and back. python microphones.py"""
import ctypes
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from sotto import audio, microphones  # noqa: E402
from sotto.system import MAC, WINDOWS  # noqa: E402

failures, changes = [], []


def expect(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    ok or failures.append(what)


def wait(until, seconds=12.0):
    begun = time.monotonic()
    while not until() and time.monotonic() < begun + seconds:
        time.sleep(0.05)
    return round(time.monotonic() - begun, 1) if until() else None


def powershell(script):
    r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=90)
    if r.returncode:
        print("     ", r.stderr[-300:])
    return r.stdout


def known():
    """What PortAudio knows, as it is now."""
    import sounddevice as sd
    with microphones._lock:
        return [d["name"] for d in sd.query_devices()]


microphones.found()  # this starts PortAudio
begun = time.perf_counter()
for _ in range(50):
    microphones.state()
print(f"     one look takes {(time.perf_counter() - begun) / 50 * 1000:.2f} ms: {microphones.state()}")
begun = time.perf_counter()
renewed = microphones.renew()
print(f"     starting PortAudio again: {renewed}, {(time.perf_counter() - begun) * 1000:.0f} ms", flush=True)
expect(microphones.state() == microphones.state(), "nothing changes by itself")
found = microphones.found()
print("     found:", json.dumps(found, ensure_ascii=False), flush=True)
microphones.watch(lambda: changes.append(microphones.found()))
time.sleep(5)
expect(not changes, "and nothing is started again for no reason")

source = None
if len(found) > 1:
    begun = time.perf_counter()
    try:
        source = audio.DeviceSource([])
    except RuntimeError as e:
        expect(False, f"the default microphone can be opened: {e.__cause__}. Kept from programs by Windows: {microphones.forbidden()}")
if source:
    print(f"     the default one is {source.name!r}, opened in {(time.perf_counter() - begun) * 1000:.0f} ms", flush=True)
    got = [source.read() for _ in range(5)]
    expect(all(len(g) == audio.CHUNK for g in got), "sound comes from it")
    expect(source.name in [m["label"] for m in found], "and it's called what the list calls it")
    expect(not microphones.renew(), "while it's open, PortAudio isn't started again")
    source.stop()
    source.close()

    # Kept ready between two dictations, the second one has its sound at once, and a little from before it.
    awake, took = audio.Awake(), []
    for n in range(3):
        begun = time.monotonic()
        share = awake.take("", lambda: audio.DeviceSource([]), begun, lambda: True)
        first = share.read()
        took.append(round((time.monotonic() - begun) * 1000))
        early = 1
        while n and time.monotonic() - begun < 0.02:
            early += len(share.read()) == audio.CHUNK
        expect(len(first) == audio.CHUNK, f"dictation {n + 1}: sound after {took[-1]} ms, {early * 20} ms of it within the first 20")
        time.sleep(0.3)
        share.stop()
        time.sleep(1)
    expect(max(took[1:]) < 40, f"the microphone was ready: {took}")
    expect(awake.resting and not microphones.renew(), "it's still open")
    awake.close(unused=True)
    expect(wait(lambda: not microphones._open, 5) is not None and microphones.renew(), "and closed when it's told to")
    for m in found:
        by = (__import__("sotto.desktop.macos", fromlist=["x"]) if MAC else __import__("sotto.playing.windows", fromlist=["x"])).microphone_goes_by(m["value"])
        print(f"     {m['label']!r} goes by {by!r}, so it stays open: {not microphones.wireless(m['value'])}", flush=True)
        expect(by != "" or m["label"].startswith("Microsoft Sound Mapper"), "the system says how it's connected")  # that one is only another name for the default

from sotto import faults  # noqa: E402

part = microphones._part()
print(f"     allowed: {microphones.access()!r}, none there: {microphones.none_there()}, lid closed: {microphones.shut_in('')}. So: {faults.microphone('')}", flush=True)
expect(microphones.none_there() == (len(found) < 2), "whether there is a microphone at all")
for m in found[1:]:
    name = m["value"]
    if WINDOWS:
        if not part._microphone(name):  # the sound mapper is only another name for the default one
            continue
        mute = lambda on, name=name: part.mute(part._microphone(name), on)  # noqa: E731
    else:
        def mute(on, name=name):
            """As the programs with a key for it do: muted if that can be done, or turned down to nothing."""
            device, coreaudio = part._microphone(name), ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
            for what, value in ((b"mute", ctypes.c_uint32(on)), *([(b"volm", ctypes.c_float(0))] if on else [])):
                where = part._Address(int.from_bytes(what, "big"), int.from_bytes(b"inpt", "big"), 0)
                coreaudio.AudioObjectSetPropertyData(ctypes.c_uint32(device), ctypes.byref(where), 0, None, ctypes.c_uint32(4), ctypes.byref(value))
    if microphones.off(name):  # some made-up devices are turned down to nothing from the beginning
        print(f"     {name!r} is muted already", flush=True)
        microphones.switch_on(name)
        time.sleep(0.3)
        if microphones.off(name):
            print(f"     NOT PROVEN: {name!r} can't be switched on", flush=True)
            continue
    try:
        mute(True)
    except OSError as e:
        print(f"     NOT PROVEN: {name!r} can't be muted: {e}", flush=True)
        continue
    time.sleep(0.3)
    if not microphones.off(name):
        print(f"     NOT PROVEN: {name!r} has no switch for that", flush=True)
        continue
    said = faults.microphone(name, m["label"])
    expect(said and said.button == "Unmute", f"{m['label']!r} is muted, and that's noticed: {said and said.said}")
    microphones.switch_on(name)
    time.sleep(0.3)
    expect(not microphones.off(name), "and the button switches it on again")
if WINDOWS:  # a program for music may take a microphone for itself alone
    import sounddevice as sd
    wasapi = next((i for i, h in enumerate(sd.query_hostapis()) if "WASAPI" in h["name"]), -1)
    alone = None
    for i, d in enumerate(sd.query_devices()):
        if d["hostapi"] == wasapi and d["max_input_channels"] and not alone:
            for rate, channels, kind in ((44100, 2, "int16"), (48000, 2, "int16"), (48000, 2, "int24"), (48000, 1, "int16"), (44100, 1, "int16")):
                try:
                    alone = sd.RawInputStream(device=i, samplerate=rate, channels=channels, dtype=kind, extra_settings=sd.WasapiSettings(exclusive=True))
                    alone.start()
                    break
                except Exception as e:
                    print(f"     {d['name']!r} for one program alone, {rate} Hz: {e}", flush=True)
                    alone = None
            whose = d["name"]
    if alone:
        name = next((m["value"] for m in found if whose.startswith(m["value"]) or m["label"] == whose), "")
        try:
            audio.DeviceSource([name]).close()
            print("     NOT PROVEN: it can be opened all the same", flush=True)
        except RuntimeError as e:
            expect(microphones.taken(), f"another program has it to itself, and that's noticed: {e.__cause__}, {microphones._refused}")
        alone.stop()
        alone.close()
    else:
        print("     NOT PROVEN: no microphone can be taken for one program alone here", flush=True)

if WINDOWS:
    from sotto.playing import windows
    cable = next((m for m in found if m["label"].startswith("CABLE Output")), None)
    if cable:
        expect(len(cable["label"]) > 31 and cable["label"].endswith(")"), f"the whole name: {cable['label']!r}, which was {cable['value']!r}")
        both = [audio.DeviceSource([cable[k]]) for k in ("value", "label")]
        expect(both[0].name == both[1].name == cable["label"], "and it's found by either")
        for s in both:
            s.stop()
            s.close()
        for what, there in (("Disable", False), ("Enable", True)):
            changes.clear()
            powershell(f"Get-PnpDevice -Class MEDIA | Where-Object {{ $_.HardwareID -contains 'VBAudioVACWDM' }} | {what}-PnpDevice -Confirm:$false")
            took = wait(lambda: changes and (cable in changes[-1]) == there)
            expect(took is not None and (cable in microphones.found()) == there, f"{what}d: noticed after {took} s")
    else:
        print("     NOT PROVEN: there is no made-up sound card here")
    import winreg
    path = windows._CONSENT + r"\NonPackaged"
    print("     allowed:", windows.microphone_allowed(), "| in use:", windows.mic_in_use())
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
        try:
            before = winreg.QueryValueEx(k, "Value")[0]
        except OSError:
            before = None
        winreg.SetValueEx(k, "Value", 0, winreg.REG_SZ, "Deny")
        try:
            expect(microphones.forbidden(), "it's noticed when Windows keeps the microphone from programs")
            try:
                s = audio.DeviceSource([])
                quiet = {bytes(s.read()) for _ in range(20)}
                print("     then a microphone can still be opened, and gives", "nothing" if quiet == {bytes(audio.CHUNK)} else "sound", flush=True)
                s.stop()
                s.close()
            except RuntimeError as e:
                print("     then a microphone can't be opened:", e.__cause__, flush=True)
        finally:
            winreg.SetValueEx(k, "Value", 0, winreg.REG_SZ, before) if before else winreg.DeleteValue(k, "Value")
    expect(microphones.forbidden() == (before == "Deny") or not before, "and when that's over")

if MAC:
    import objc
    from Foundation import NSDictionary
    sound = ctypes.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
    sound.AudioHardwareCreateAggregateDevice.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    extra, plan = ctypes.c_uint32(), NSDictionary.dictionaryWithDictionary_({"uid": "io.github.buck3y.sotto.test", "name": "A device that comes later"})
    wrong = sound.AudioHardwareCreateAggregateDevice(objc.pyobjc_id(plan), ctypes.byref(extra))
    if wrong:
        print("     NOT PROVEN: macOS doesn't add a device here:", wrong)
    else:
        took = wait(lambda: changes)
        expect(took is not None and "A device that comes later" in known(), f"a device that is added: noticed after {took} s")
        changes.clear()
        sound.AudioHardwareDestroyAggregateDevice(extra)
        took = wait(lambda: changes)
        expect(took is not None and "A device that comes later" not in known(), f"and taken away: after {took} s")
print(f"{len(failures)} failures" if failures else "all good", flush=True)
sys.exit(bool(failures))
