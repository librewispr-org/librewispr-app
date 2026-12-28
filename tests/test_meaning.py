"""What a text is about, in numbers from a small table."""
import hashlib
from pathlib import Path

import numpy as np

from sotto import meaning


def test_the_table_is_the_one_that_the_script_makes():
    data = (Path(meaning.__file__).parent / "data/meanings-en.npz").read_bytes()
    assert hashlib.sha256(data).hexdigest() == "39f9f6bfaeda4baf450cdf8dc22394e4b0338fdc154f7e8c860f7b1310e6a422", "evals/meanings.py makes it, byte for byte"
    assert meaning.there()


def test_the_same_in_other_words_is_close():
    near = lambda a, b: float(meaning.of(a) @ meaning.of(b))
    assert near("nobody answered the phone", "there was no reply to my call") > near("nobody answered the phone", "the cake needs more sugar") + 0.1
    assert near("The Header", "the header") > 0.999 and near("café", "cafe") > 0.999
    assert not meaning.of("").any() and not meaning.of("。。。 ????").any() and np.isfinite(meaning.of("x" * 5000)).all()


def test_many_pieces_in_groups():
    texts, groups = ["the invoice is blue", "it goes to the bakery", "the train leaves at nine", "we have no bread"], np.array([4, 4, 9, 12])
    kept = np.array([np.frombuffer(meaning.small(meaning.of(t)), np.int8) for t in texts])
    many = meaning.Many(kept, groups)
    best, whole = many.fits(meaning.of("when does the train go"))
    assert many.groups == [4, 9, 12] and best.argmax() == 1 == whole.argmax() and best[1] > 0.4
    less, _ = many.fits(meaning.of("when does the train go"), np.array([1, 1, 0.1, 1]))
    assert less[1] < 0.2 * best[1]
    nothing = meaning.Many(np.zeros((0, meaning.SIZE), np.int8), np.zeros(0, np.int64))
    assert nothing.groups == [] and [len(x) for x in nothing.fits(meaning.of("x"))] == [0, 0]
