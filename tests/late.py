"""A test that measures how long something takes also fails if the computer stops for a moment, and those at GitHub do. There, and only there, such a test has two more tries. Something that has really
become slow fails all three times. Every test that needed another try is named at the end, and all others have only one: a test that fails now and then without measuring time has found something."""
import inspect
import os
import re

import pytest
from _pytest.runner import runtestprotocol

TRIES = 3
_CLOCK = re.compile(r"(monotonic|perf_counter)\(\) - \w+")


def measures_time(item) -> bool:
    try:
        return bool(_CLOCK.search(inspect.getsource(item.function)))
    except (AttributeError, OSError, TypeError):
        return False


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_protocol(item, nextitem):
    if "CI" not in os.environ or not measures_time(item):
        return None
    item.ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
    for n in range(1, TRIES + 1):
        reports = runtestprotocol(item, nextitem=nextitem, log=False)
        if n == TRIES or not any(r.failed for r in reports):
            break
        item._initrequest()  # its fixtures are made anew
    for r in reports:
        if n > 1 and r.when == "call":
            r.user_properties.append(("tries", n))  # which also comes through from the other processes of xdist
        item.ihook.pytest_runtest_logreport(report=r)
    item.ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)
    return True


def pytest_terminal_summary(terminalreporter):
    for r in terminalreporter.stats.get("passed", []):
        if n := dict(r.user_properties).get("tries"):
            terminalreporter.write_line(f"passed only at try {n}: {r.nodeid}")
