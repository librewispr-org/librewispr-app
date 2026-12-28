"""The sound of one app during a capture, when the sound system hiccups. With real programs: tests/tools/hearing.py."""
import json
import sys
import threading
import time

import pytest

if not sys.platform.startswith("linux"):
    pytest.skip("PulseAudio and PipeWire only", allow_module_level=True)

from sotto.playing import linux

ZOOM = [{"index": 7, "properties": {"application.name": "Zoom"}}]


@pytest.fixture
def zoom(monkeypatch):
    """A call that is being recorded. `answer` is what the sound system says is being played: None for no answer at all."""
    class Stream:
        def __init__(self, which, lane, ended):
            self.which, self.ended = which, ended
            running.append(which)

        def stop(self):
            if self.which in running:
                running.remove(self.which)

    class Events:
        """pactl subscribe"""
        def __init__(self, *_, **__):
            self.over, self.stdout = threading.Event(), self
            listening.append(self)

        def __iter__(self):
            self.over.wait(20)
            return iter(())

        def terminate(self):
            self.over.set()

        def wait(self):
            pass
    running, listening = [], []
    monkeypatch.setattr(linux, "_Stream", Stream)
    monkeypatch.setattr(linux.subprocess, "Popen", Events)
    monkeypatch.setattr(linux, "_streams", lambda: p.answer)
    p = linux.Playing(1, "Zoom", 5)
    p.answer, p.running, p.listening = ZOOM, running, listening
    p.start(lambda: None)
    assert until(lambda: running == ["--monitor-stream=7"])
    yield p
    p.stop()


def until(what, seconds=4.0):
    end = time.monotonic() + seconds
    while not what() and time.monotonic() < end:
        time.sleep(0.01)
    return what()


def test_no_answer_ends_no_recording(zoom):
    zoom.answer = None
    zoom._news.set()  # a notification makes a sound
    time.sleep(0.1)
    assert zoom.running == ["--monitor-stream=7"]
    zoom.answer = []
    assert until(lambda: not zoom.running), "but one that has really gone does, without any more news"
    time.sleep(0.1)
    assert not zoom.running, "and then it's silent, rather than everything else being recorded"


def test_the_sound_system_starts_again(zoom):
    zoom.answer = None
    zoom._over(7)  # its recording ends by itself
    zoom.running.clear()
    zoom.listening[0].terminate()
    zoom.answer = []
    time.sleep(0.5)
    zoom.answer = [{**ZOOM[0], "index": 3}]  # the call is back, under another number, before anybody listens for news again
    assert until(lambda: zoom.running == ["--monitor-stream=3"]) and until(lambda: len(zoom.listening) == 2)


def recording(index, source=1, driver="PipeWire", method="PipeWire", **about):
    return {"index": index, "driver": driver, "owner_module": "9", "source": source, "corked": False, "resample_method": method, "properties": {k.replace("__", "-").replace("_", "."): v for k, v in about.items()}}


NATIVE = "../src/pulsecore/protocol-native.c"
FIREFOX = {"application_name": "Firefox", "application_process_id": "77", "media_name": "AudioStream"}


@pytest.mark.parametrize("there,used", [
    ([], False),
    ([recording(1, **FIREFOX)], True),
    ([recording(1, driver=NATIVE, method="speex-float-1", **FIREFOX)], True),  # PulseAudio has a module for programs, too
    ([recording(1, node_name="input.rnnoise", node_link__group="filter-chain-12-34")], False),  # PipeWire's filter-chain, which NoiseTorch uses as well
    ([recording(1, driver="../src/modules/module-loopback.c", method="copy", media_role="abstract")], False),  # NoiseTorch in PulseAudio
    ([recording(1, driver="../src/modules/echo-cancel/module-echo-cancel.c", method="copy")], False),
    ([recording(1, stream_monitor="true", application_id="org.PulseAudio.pavucontrol")], False),  # the level meter of the sound settings
    ([recording(1, driver=NATIVE, method="peaks", application_id="org.gnome.VolumeControl")], False),
    ([recording(1, node_link__group="filter-chain-12-34"), recording(2, source=3, **FIREFOX)], True),  # a call that uses the filter's microphone
    ([recording(1, driver="module-loopback.c", method="copy"), recording(2, source=3, driver=NATIVE, method="copy", **FIREFOX)], True),
    ([recording(1, source=2, **FIREFOX)], False),  # it records what the computer plays
    ([recording(1, application_name="LibreWispr")], False)])
def test_who_is_in_a_call(monkeypatch, tmp_path, there, used):
    """Filters and level meters hold a microphone open all day. If those counted, every film would be a call."""
    sources = [{"index": 1, "name": "alsa_input.pci"}, {"index": 2, "name": "alsa_output.pci.monitor"}, {"index": 3, "name": "rnnoise_source"}]
    (tmp_path / "sources.json").write_text(json.dumps(sources))
    (tmp_path / "source-outputs.json").write_text(json.dumps(there))
    (tmp_path / "pactl").write_text(f"#!/bin/sh\nwhile read -r line; do echo \"$line\"; done < {tmp_path}/$4.json\necho \"$line\"\n")
    (tmp_path / "pactl").chmod(0o755)
    monkeypatch.setattr(linux, "_ENV", {"PATH": str(tmp_path)})
    assert linux.mic_in_use() is used


def test_a_failure_is_not_nothing(monkeypatch, tmp_path):
    (tmp_path / "pactl").write_text("#!/bin/sh\nexit 1\n")
    (tmp_path / "pactl").chmod(0o755)
    monkeypatch.setattr(linux, "_ENV", {"PATH": str(tmp_path)})  # never the real one
    assert linux._streams() is None and linux.mic_in_use() is None
    (tmp_path / "pactl").write_text("#!/bin/sh\necho []\n")
    assert linux._streams() == [] and linux.mic_in_use() is False


@pytest.mark.parametrize("about, name", [({"ID": "linuxmint", "ID_LIKE": "ubuntu debian"}, "pulseaudio-utils"), ({"ID": "fedora"}, "pulseaudio-utils"), ({"ID": "manjaro", "ID_LIKE": "arch"}, "libpulse"),
                                         ({"ID": "opensuse-tumbleweed", "ID_LIKE": "opensuse suse"}, "pulseaudio-utils"), ({"ID": "something"}, ""), (None, "")])
def test_what_to_install_is_called_as_the_distribution_does(monkeypatch, about, name):
    from sotto.playing import linux

    def read():
        if about is None:
            raise OSError
        return about
    monkeypatch.setattr(linux.platform, "freedesktop_os_release", read)
    assert linux.package() == name
