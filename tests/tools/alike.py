"""Is that the sound that was played? Compared by its ups and downs, wherever it begins, and also if a slow computer left a moment of silence somewhere in between."""
import numpy as np

PIECE = 800       # samples, 50 ms
GAPS, LONGEST = 3, 16  # so many moments of silence at most, and so many pieces each


def envelope(pcm: bytes) -> np.ndarray:
    x = np.frombuffer(pcm[:len(pcm) // (2 * PIECE) * 2 * PIECE], "<i2").astype(float).reshape(-1, PIECE)
    return np.sqrt((x ** 2).mean(1))


def _best(a: np.ndarray, b: np.ndarray) -> tuple[float, int]:
    """How well b fits into a, from 0 to 1, and where it begins."""
    return max(((float(np.corrcoef(part, b)[0, 1]), i) for i in range(len(a) - len(b) + 1) if (part := a[i:i + len(b)]).std() > 3), default=(0.0, 0))


def heard(got: bytes, said: bytes) -> tuple[float, list[float]]:
    """How well what was heard goes with what was said, and the silences that had to be left out for that, in seconds. Only what is really silent is left out: a piece that is
    missing, another sound or a distorted one still counts against it."""
    b, found = envelope(said), (0.0, [])
    for off in range(0, 2 * PIECE, 320):  # bytes: it can begin in the middle of a piece
        a, gaps = envelope(got[off:]), []
        like, _ = _best(a, b)
        while like <= 0.9 and len(gaps) < GAPS:
            quiet = a < 0.02 * b.max()
            tries = []
            for at in range(1, len(a) - 1):
                for long in range(1, LONGEST + 1):
                    if at + long >= len(a) or not quiet[at:at + long].all():
                        break
                    if not quiet[at - 1] and (at + long == len(a) or not quiet[at + long] or long == LONGEST):  # from its first piece to its last. A pause that belongs there can stand next to it
                        tries += [(at, n) for n in range(1, long + 1)]
            better = max(((*_best(np.delete(a, slice(at, at + n)), b), at, n) for at, n in tries), default=(0.0, 0, 0, 0))
            if better[0] < like + 0.01:
                break
            like, a = better[0], np.delete(a, slice(better[2], better[2] + better[3]))
            gaps.append(better[3] * PIECE / 16000)
        found = max(found, (like, gaps), key=lambda f: f[0])
    return found
