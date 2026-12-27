"""A folder that LibreWispr looks into now and then. Sound and video that arrive there become text by themselves: voice memos that a phone
syncs to this computer, or the recordings that Zoom and OBS leave behind. Zoom makes a folder for each meeting, so it looks into those, too, but no deeper."""
from __future__ import annotations

import re
import time
from contextlib import suppress
from pathlib import Path

from .store import Store

EVERY_S = 10
SETTLED_S = 5  # a file that is still being written or synced keeps changing
DAY_S = 86400
MEETING_S = 60  # in the folder of a meeting, Zoom writes one file after the other
SUFFIXES = set(".wav .mp3 .m4a .aac .flac .ogg .opus .oga .wma .aiff .aif .amr .caf .3gp .mp4 .mov .mkv .webm .avi .m4v".split())


def called(path: str) -> str:
    """The name for its recording. Zoom only gives numbers to the files, and the name of the meeting to the folder."""
    path = Path(path)
    if re.fullmatch(r"(audio|video|zoom)[_\d].*|audio_only.*", path.stem, re.I) and (name := re.sub(r"^\d{4}-\d\d-\d\d \d\d\.\d\d\.\d\d ", "", path.parent.name)):
        return name
    return path.stem


class Inbox:
    def __init__(self, store: Store):
        self.store = store
        self._sizes: dict[str, int] = {}  # what was there at the last look
        self._folder, self._changed = "", {}

    @staticmethod
    def _files(folder: Path) -> dict[str, tuple[int, float]]:
        """Path: (size, when something last changed there)."""
        found, folders = Inbox._inside(folder)
        for f in folders:
            files = Inbox._inside(f)[0]
            last = max((at for _, at in files.values()), default=0) + MEETING_S - SETTLED_S
            found.update({path: (size, last) for path, (size, _) in files.items()})
        return found

    @staticmethod
    def _inside(folder: Path) -> tuple[dict[str, tuple[int, float]], list[Path]]:
        files, folders = {}, []
        with suppress(OSError):  # a drive that isn't there right now, or a folder that nobody may look into
            for f in folder.iterdir():
                if f.name.startswith("."):
                    continue
                if f.suffix.lower() in SUFFIXES and f.is_file():
                    s = f.stat()
                    files[str(f)] = s.st_size, s.st_mtime
                elif f.is_dir():
                    folders.append(f)
        return files, folders

    def begin(self, folder: str) -> None:
        """A folder has been chosen. What is in it already stays as it is: that could be years of files."""
        for path, (size, _) in self._files(Path(folder)).items():
            self.store.mark_seen(path, size)
        self.store.mark_seen(folder, 1)  # what isn't marked is new, however old it may be

    def look(self, folder: str) -> list[tuple[str, int]]:
        """What has fully arrived there, the oldest first. For any thread: a network drive can take its time to answer."""
        files, now = self._files(Path(folder)), time.time()
        before, self._sizes, self._folder = self._sizes, {p: size for p, (size, _) in files.items()}, folder
        self._changed = {p: changed for p, (_, changed) in files.items()}
        return [(path, size) for path, (size, changed) in sorted(files.items(), key=lambda f: (f[1][1], f[0])) if size and before.get(path) == size and now - changed > SETTLED_S]

    def take(self, there: list[tuple[str, int]]) -> str:
        """The first of them that is new, or "". It isn't given out again."""
        if not (known := self.store._all("SELECT size FROM inbox WHERE path=?", self._folder)):  # chosen in a version that didn't look into folders. What is in them has been there all along
            for path, size in self._sizes.items():
                if Path(path).parent != Path(self._folder):
                    self.store.mark_seen(path, size)
            self.store.mark_seen(self._folder, 1 if self._sizes else int(time.time()) - DAY_S)  # nothing there can also mean that its drive isn't: then what is older than that is old
        since = known[0]["size"] if known else 1
        for path, size in there:
            if not self.store.was_seen(path, size):
                self.store.mark_seen(path, size)
                if Path(path).parent != Path(self._folder) and self._changed.get(path, since) < since:
                    continue
                if Path(path).name.startswith("audio") and Path(path).parent != Path(self._folder):  # Zoom leaves the same meeting as a video beside it
                    for other, its in there:
                        if other.endswith(".mp4") and Path(other).parent == Path(path).parent:
                            self.store.mark_seen(other, its)
                return path
        return ""
