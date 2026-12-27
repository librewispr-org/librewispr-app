"""macOS: are two versions of LibreWispr the same app to it, so that what somebody has allowed stays after an update? With the versions that `update.py build FOLDER` has made, once with a certificate
that stays the same (packaging/certificate.sh) and once without any. python signature.py FOLDER

macOS writes down the "designated requirement" of an app that is allowed something, and asks each time whether the one that is there now satisfies it: Apple's Technical Note 3127."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from sotto import replace

folder, tmp, failures = Path(sys.argv[1]).absolute(), Path(tempfile.mkdtemp(prefix="sotto-signature-")), []
AT, ID = Path("/Applications/LibreWispr.app"), "io.github.buck3y.sotto"
ALLOWED = "/Library/Application Support/com.apple.TCC/TCC.db"


def expect(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    ok or failures.append(what)


def run(*what, **more):
    return subprocess.run([str(w) for w in what], capture_output=True, text=True, **more)


def app(version):
    """The app from its disk image."""
    image, at = next((folder / "source/release").glob(f"LibreWispr-{version}-*.dmg")), tmp / f"{version}.app"
    mount = tmp / "mount"
    mount.mkdir(exist_ok=True)
    run("hdiutil", "attach", "-quiet", "-nobrowse", "-mountpoint", mount, image, check=True)
    run("ditto", mount / "LibreWispr.app", at, check=True)
    run("hdiutil", "detach", "-quiet", mount, check=True)
    return at


def requirement(at):
    said = run("codesign", "-d", "-r-", at)
    return re.search(r"designated => (.+)", said.stdout + said.stderr)[1].strip()


def satisfies(at, wanted):
    return run("codesign", "--verify", f"-R={wanted}", at).returncode == 0


def allow(at):
    """What a click on the switch in the settings does. False where nobody may write into that list."""
    blob = tmp / "requirement"
    run("csreq", f"-r={requirement(at)}", "-b", blob, check=True)
    said = run("sudo", "-n", "sqlite3", ALLOWED, f"DELETE FROM access WHERE client='{ID}'; INSERT INTO access (service, client, client_type, auth_value, auth_reason, auth_version, csreq, indirect_object_identifier, flags) "
               f"VALUES ('kTCCServiceAccessibility', '{ID}', 0, 2, 4, 1, X'{blob.read_bytes().hex()}', 'UNUSED', 0);")
    run("sudo", "-n", "killall", "tccd")
    time.sleep(2)
    if said.returncode:
        print("     ", said.stderr.strip(), flush=True)
    return not said.returncode


def allowed(at):
    """Opened as by somebody who clicks on it: is it allowed to notice the dictation key?"""
    shutil.rmtree(AT, ignore_errors=True)
    run("ditto", at, AT, check=True)
    out = tmp / "selftest.json"
    out.unlink(missing_ok=True)
    said = run("open", "-n", "-W", "-a", AT, "--env", f"SOTTO_SELFTEST_OUT={out}", "--args", "selftest", timeout=180)
    if not out.exists():
        raise SystemExit(f"The app wrote nothing: {said.stderr}")
    return json.loads(out.read_text())["the dictation key"] == "allowed"


first, second = app("98.0"), app("99.0")
print("     the signature of the first:", *[line for line in run("codesign", "-dvv", first).stderr.splitlines() if line.startswith(("Authority", "Signature", "TeamIdentifier", "flags", "CodeDirectory"))], sep="\n       ", flush=True)
wants = [requirement(a) for a in (first, second)]
expect(wants[0] == wants[1] and "certificate" in wants[0] and "cdhash" not in wants[0], f"both versions have the same requirement: {wants}")
expect(satisfies(first, wants[1]) and satisfies(second, wants[0]), "and each satisfies that of the other")
before = {}
for at in (first, second):
    before[at] = tmp / f"adhoc-{at.name}"
    run("ditto", at, before[at], check=True)
    run("codesign", "--force", "--deep", "--sign", "-", before[at], check=True)
wants = [requirement(a) for a in before.values()]
expect(wants[0] != wants[1] and not satisfies(before[second], wants[0]), f"without a certificate, they are two different apps, as until now: {wants}")
expect("stays, too" in replace.App(first).note and "takes the permission" in replace.App(before[first]).note, "and LibreWispr says so before an update")
for at, how in ((first, "with the certificate"), (before[first], "without")):
    run("xattr", "-w", "com.apple.quarantine", "0083;00000000;Safari;", at)
    print(f"     what macOS says about a download, {how}:", (run("spctl", "-a", "-t", "exec", "-vv", at).stderr or "nothing").strip().replace("\n", ", "), flush=True)
    run("xattr", "-d", "com.apple.quarantine", at)

if allow(first) and allowed(first):
    expect(allowed(second), "with the certificate, the new version is allowed what the old one was, without anybody doing anything")
    allow(before[first])
    expect(allowed(before[first]) and not allowed(before[second]), "without one, it isn't")
else:
    print("     NOT PROVEN: this Mac doesn't let its list of allowed apps be changed from here. What is above is what macOS goes by", flush=True)
run("sudo", "-n", "sqlite3", ALLOWED, f"DELETE FROM access WHERE client='{ID}'")
shutil.rmtree(AT, ignore_errors=True)
shutil.rmtree(tmp, ignore_errors=True)
print(f"{len(failures)} failures" if failures else "all good", flush=True)
sys.exit(bool(failures))
