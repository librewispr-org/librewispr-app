"""tests/late.py: which tests have another try, and that nothing is hidden by it."""
import os
import subprocess
import sys
from pathlib import Path

CASES = '''
import time
from pathlib import Path

import pytest

def again(name, good):
    f = Path(__file__).with_name(name)
    n = int(f.read_text()) + 1 if f.exists() else 1
    f.write_text(str(n))
    return n >= good

@pytest.fixture
def made(tmp_path):
    assert not (tmp_path / "used").exists(), "each try has fixtures of its own"
    (tmp_path / "used").touch()

def test_late_once(made):
    begun = time.monotonic()
    assert again("once", 2) and time.monotonic() - begun < 5

def test_always_late():
    begun = time.monotonic()
    assert again("always", 99) and time.monotonic() - begun < 5

def test_without_a_clock():
    assert again("clockless", 2)
'''


def run(tmp_path, **env):
    (tmp_path / "test_cases.py").write_text(CASES)
    clean = {k: v for k, v in os.environ.items() if k != "CI" and not k.startswith("PYTEST")}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "late", "-p", "no:cacheprovider", "--basetemp", str(tmp_path / "t"), "test_cases.py"], cwd=tmp_path, capture_output=True, text=True,
                       env={**clean, "PYTHONPATH": str(Path(__file__).parent), **env})
    return r.stdout, lambda name: int((tmp_path / name).read_text())


def test_only_what_measures_time_has_another_try_and_it_is_named(tmp_path):
    said, tried = run(tmp_path, CI="true")
    assert "2 failed, 1 passed" in said and "passed only at try 2: test_cases.py::test_late_once" in said, said
    assert (tried("once"), tried("always"), tried("clockless")) == (2, 3, 1)


def test_at_home_each_test_has_one(tmp_path):
    said, tried = run(tmp_path)
    assert "3 failed" in said and (tried("once"), tried("always"), tried("clockless")) == (1, 1, 1), said
