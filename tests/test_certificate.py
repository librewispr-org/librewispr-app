"""The certificate that all Mac versions are signed with, and what the build does with and without it. On stand-ins for Apple's tools. For real, with two versions of LibreWispr: tests/tools/signature.py, on GitHub."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

PACKAGING = Path(__file__).parents[1] / "packaging"
pytestmark = pytest.mark.skipif(os.name == "nt" or not shutil.which("openssl"), reason="needs a shell and openssl")
# A list of keychains, and in each the certificate that was imported. As in macOS: codesign finds one only in the keychains on the list, and only after it was allowed to use it without a window that asks.
SECURITY = """
what=$1; shift
case $what in
  create-keychain) mkdir -p "$3" ;;
  delete-keychain) rm -r "$1" && grep -vxF "$1" "$STATE/list" > "$STATE/new"; mv "$STATE/new" "$STATE/list" ;;
  import) openssl pkcs12 -in "$1" -passin "pass:$7" -nodes | openssl x509 -noout -fingerprint -sha1 | sed 's/.*=//; s/://g' > "$3/found" && [ "$8 $9" = "-T /usr/bin/codesign" ] && [ -s "$3/found" ] ;;
  set-key-partition-list) for k; do :; done; touch "$k/open" ;;
  list-keychains) shift 2; if [ "${1:-}" = -s ]; then shift; printf '%s\\n' "$@" > "$STATE/list"; else sed 's/.*/    "&"/' "$STATE/list"; fi ;;
  find-identity) printf 'Policy: Code Signing\\n  Matching identities\\n  1) %s "LibreWispr" (CSSMERR_TP_NOT_TRUSTED)\\n     1 identities found\\n' "$(cat "$3/found")" ;;
esac
"""
CODESIGN = """
if [ "$1" = --force ]; then
  if [ "$4" = - ]; then echo "# designated => cdhash H\\"$RANDOM$RANDOM\\"" > "$5/signature"; exit; fi
  while read -r k; do if [ -e "$k/open" ] && [ "$(cat "$k/found")" = "$4" ]; then echo "designated => identifier \\"io.github.buck3y.sotto\\" and certificate leaf = H\\"$4\\"" > "$5/signature"; exit; fi; done < "$STATE/list"
  echo "$4: no identity found" >&2; exit 1
fi
for app; do :; done; cat "$app/signature"
"""


@pytest.fixture
def build(tmp_path):
    """The step of the build that makes the disk image. Returns the signature, or why there is none."""
    bin_, own = tmp_path / "bin", tmp_path / "own"
    for folder in (bin_, own / "packaging", own / "sotto", own / "dist/LibreWispr.app", tmp_path / "login"):
        folder.mkdir(parents=True)
    shutil.copy2(PACKAGING / "macos.sh", own / "packaging")
    (own / "sotto/__init__.py").write_text('__version__ = "99.0"\n')
    for name, script in (("security", SECURITY), ("codesign", CODESIGN), ("hdiutil", "exit 0")):
        (bin_ / name).write_text("#!/usr/bin/env bash\n" + script)
        (bin_ / name).chmod(0o755)
    (tmp_path / "list").write_text(f"{tmp_path / 'login'}\n")

    def run(**env):
        said = subprocess.run(["bash", str(own / "packaging/macos.sh")], capture_output=True, text=True,
                              env={**{k: v for k, v in os.environ.items() if not k.startswith("MACOS_")}, "PATH": f"{bin_}:{os.environ['PATH']}", "STATE": str(tmp_path), "TMPDIR": str(tmp_path), **env})
        run.printed = said.stdout + said.stderr
        assert (tmp_path / "list").read_text().split() == [str(tmp_path / "login")] and not list(tmp_path.rglob("*.p12")), "nothing of the certificate stays behind"
        return (own / "dist/LibreWispr.app/signature").read_text() if not said.returncode else said.stderr
    return run


@pytest.fixture
def certificate(tmp_path):
    def make(at=tmp_path / "safe", **more):
        return subprocess.run(["bash", str(PACKAGING / "certificate.sh"), str(at)], capture_output=True, text=True, **more)
    make.folder = tmp_path / "safe"
    return make


def test_with_the_certificate_each_version_is_the_same_app(build, certificate):
    """macOS writes down the "designated requirement" of what somebody allows, and the next version has to satisfy it: Apple's Technical Note 3127."""
    assert certificate().returncode == 0
    env = {"MACOS_CERT": (certificate.folder / "certificate").read_text(), "MACOS_CERT_PASSWORD": (certificate.folder / "password").read_text()}
    first = build(**env)
    assert re.search(r'identifier "io.github.buck3y.sotto" and certificate leaf = H"[0-9A-F]{40}"', first) and build(**env) == first
    assert build(MACOS_CERT_FOLDER=str(certificate.folder)) == first, "and by way of the files"
    assert build(MACOS_CERT=env["MACOS_CERT"], MACOS_CERT_PASSWORD="another one") != first, "stopped, and not signed in another way without a word"


def test_nothing_of_the_certificate_is_ever_printed(build, certificate):
    """The log of a build can be read by everybody."""
    certificate()
    kept, password = ((certificate.folder / name).read_text().strip() for name in ("certificate", "password"))
    assert "\n" not in kept, "GitHub takes a secret out of its logs line by line"
    for env in ({"MACOS_CERT": kept, "MACOS_CERT_PASSWORD": password}, {"MACOS_CERT_FOLDER": str(certificate.folder)}, {"MACOS_CERT": kept, "MACOS_CERT_PASSWORD": "wrong-" + password}, {"MACOS_CERT": "broken" + kept, "MACOS_CERT_PASSWORD": password}):
        build(**env)
        assert kept[:60] not in build.printed and kept[-60:] not in build.printed and password not in build.printed
    for script in ("macos.sh", "certificate.sh"):
        assert not re.search(r"set -\w*[xv]|bash -\w*[xv]", (PACKAGING / script).read_text())


def test_only_the_step_that_signs_gets_the_certificate():
    """What is in the environment of a job stands at the head of each of its steps in the log. The certificate of a test did. Whether there is one may be asked, because the answer is only true or false."""
    asked = """MACOS_SIGNED: "${{ secrets.MACOS_CERT != '' && secrets.MACOS_CERT_PASSWORD != '' }}\""""
    for file in (PACKAGING.parent / ".github/workflows").glob("*.yml"):
        text = file.read_text(encoding="utf-8")
        assert text.count(asked) == text.count("sign.py ready") == 2 * (file.name == "build.yml")
        text = text.replace(asked, "")
        outside, *steps = re.split(r"^ {6}- ", text, flags=re.M)
        outside += "".join(re.split(r"^ {2,4}\S", s, maxsplit=1, flags=re.M)[1] for s in steps if re.search(r"^ {2,4}\S", s, re.M))  # what comes after the last step of a job
        assert "GITHUB_ENV" not in text and "secrets." not in outside and "MACOS_CERT" not in outside, file.name
        for step in steps:
            if "secrets." in step or "MACOS_CERT" in step and "MACOS_CERT_FOLDER" not in step:
                assert file.name == "build.yml" and "run: packaging/macos.sh\n" in step
                found = re.findall(r"\$\{\{.*?\}\}", step)
                assert len(found) == 2 and all(f.startswith("${{ github.event_name != 'pull_request' && secrets.MACOS_CERT") for f in found)


def test_without_it_the_build_is_as_before(build):
    first = build()
    assert "cdhash" in first and build(MACOS_CERT="", MACOS_CERT_PASSWORD="") != first, "secrets that aren't there are empty, as in a fork"


def test_the_certificate_is_made_once_and_never_in_a_repository(certificate, tmp_path):
    said = certificate()
    assert said.returncode == 0 and "gh secret set MACOS_CERT " in said.stdout and "gh secret set MACOS_CERT_PASSWORD " in said.stdout
    files = {f.name: f.read_bytes() for f in certificate.folder.iterdir()}
    assert set(files) == {"certificate", "password"} and all(f.stat().st_mode & 0o77 == 0 for f in certificate.folder.iterdir()) and files["password"].strip() not in said.stdout.encode()
    (tmp_path / "p12").write_bytes(subprocess.run(["openssl", "base64", "-d", "-A", "-in", str(certificate.folder / "certificate")], capture_output=True, check=True).stdout)
    pem = subprocess.run(["openssl", "pkcs12", "-in", str(tmp_path / "p12"), "-passin", f"file:{certificate.folder / 'password'}", "-nodes"], capture_output=True, check=True).stdout
    about = subprocess.run(["openssl", "x509", "-noout", "-text"], input=pem, capture_output=True, check=True).stdout.decode()
    assert "Code Signing" in about and "Digital Signature" in about and "CA:FALSE" in about and "CN" in about
    assert subprocess.run(["openssl", "x509", "-noout", "-checkend", str(19 * 365 * 86400)], input=pem, capture_output=True).returncode == 0, "a renewed one would count as another app"
    assert certificate().returncode == 1 and {f.name: f.read_bytes() for f in certificate.folder.iterdir()} == files, "the one that is there isn't written over"
    subprocess.run(["git", "init", "-q", str(tmp_path / "project")], check=True)
    said = certificate(tmp_path / "project/deep")
    assert said.returncode == 1 and "never be in one" in said.stderr and not list((tmp_path / "project").rglob("certificate"))
