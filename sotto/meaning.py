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


def large(kept: list[bytes]) -> np.ndarray:
    """Many of them back again, one in each row."""
    m = np.frombuffer(b"".join(kept), np.int8).reshape(-1, SIZE).astype(np.float32)
    return m / np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-9)
