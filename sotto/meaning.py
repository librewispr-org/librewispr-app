"""What a text is about, as 128 numbers: texts that say the same in other words get similar ones. "Hiding where the rare birds are" and "never show the exact spot of an eagle".

It's the middle of the numbers that a table has for each word. No model runs for this, and it takes a thousandth of a second. The table knows English only. Where it comes from: data/README.md"""
from __future__ import annotations

import re
import unicodedata
from functools import cache
from pathlib import Path

import numpy as np

SIZE = 128
_WORD = re.compile(r"\w+")


@cache
def _table() -> tuple[np.ndarray, np.ndarray, dict[str, int]]:
    with np.load(Path(__file__).parent / "data/meanings-en.npz") as f:
        return f["v"], f["large"].astype(np.float32), {w: i for i, w in enumerate(f["words"].tobytes().decode().split("\n"))}


@cache
def there() -> bool:
    """Is the table there and whole? Without it, the words themselves have to do."""
    try:
        v, large, words = _table()
        return len(v) == len(large) == len(words) and v.shape[1] == SIZE and v.dtype == np.int8
    except Exception:
        return False


@cache
def _bits(word: str) -> tuple[int, ...]:
    """A word that isn't in the table, in the largest pieces that are. Nothing if there are none."""
    known, out, at = _table()[2], [], 0
    while at < len(word):
        end = next((e for e in range(len(word), at, -1) if ("##" if at else "") + word[at:e] in known), 0)
        if not end:
            return ()
        out.append(known[("##" if at else "") + word[at:end]])
        at = end
    return tuple(out)


def of(text: str) -> np.ndarray:
    """A direction of length 1, or nothing but zeros if no word of the text is known."""
    v, large, _ = _table()
    plain = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")
    ids = [i for w in _WORD.findall(plain) if len(w) < 40 for i in _bits(w)]
    if not ids:
        return np.zeros(SIZE, np.float32)
    middle = (v[ids] * large[ids, None]).sum(0)
    return middle / (np.linalg.norm(middle) or 1)


def small(direction: np.ndarray) -> bytes:
    """A byte for each number, to keep it."""
    return np.round(direction / (np.abs(direction).max() or 1) * 127).astype(np.int8).tobytes()


class Many:
    """What the pieces of a chat are about, in groups that belong together. They stay as bytes: as larger numbers, 10,000 messages would take four times as much memory."""

    def __init__(self, pieces: np.ndarray, groups: np.ndarray):
        self._pieces = pieces
        self._starts = np.flatnonzero(np.diff(groups, prepend=-1))
        self.groups = groups[self._starts].tolist()
        self._length, whole = np.zeros(len(self._pieces), np.float32), np.zeros((len(self.groups), SIZE), np.float32)
        which = np.repeat(np.arange(len(self.groups)), np.diff(self._starts, append=len(groups)))
        for i, m in self._parts():
            self._length[i:i + len(m)] = np.maximum(np.linalg.norm(m, axis=1), 1e-9)
            np.add.at(whole, which[i:i + len(m)], m / self._length[i:i + len(m), None])
        self._whole = np.round(whole / np.maximum(np.abs(whole).max(1, keepdims=True), 1e-9) * 127).astype(np.int8) if len(whole) else whole

    def _parts(self):
        for i in range(0, len(self._pieces), 4096):
            yield i, self._pieces[i:i + 4096].astype(np.float32)

    def fits(self, about: np.ndarray, less: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
        """For each group how much its best piece, and all of it together, are about the same. `less`: what a piece counts."""
        if not self.groups:
            return np.zeros(0), np.zeros(0)
        one = np.concatenate([m @ about for _, m in self._parts()]) / self._length
        whole = self._whole.astype(np.float32)
        return np.maximum.reduceat(one if less is None else one * less, self._starts), whole @ about / np.maximum(np.linalg.norm(whole, axis=1), 1e-9)
