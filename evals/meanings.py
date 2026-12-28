"""Makes sotto/data/meanings-en.npz, the table behind sotto/meaning.py, out of potion-base-8M by MinishLab: evals/meanings.py [FILE TO WRITE]

It fetches the original at one certain revision, keeps the first half of its dimensions and rounds each number to a byte: 4 MB instead of 30. In our tests that found as much as all of it.
The result is the same file, byte for byte, whoever makes it."""
import hashlib
import io
import json
import struct
import sys
import urllib.request
import zipfile
from pathlib import Path

import numpy as np

FROM = "https://huggingface.co/minishlab/potion-base-8M/resolve/bf8b056651a2c21b8d2565580b8569da283cab23/"
SUMS = {"model.safetensors": "f65d0f325faadc1e121c319e2faa41170d3fa07d8c89abd48ca5358d9a223de2", "tokenizer.json": "e67e803f624fb4d67dea1c730d06e1067e1b14d830e2c2202569e3ef0f70bb50"}
SIZE = 128


def fetch(name: str) -> bytes:
    with urllib.request.urlopen(FROM + name, timeout=60) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() != SUMS[name]:
        sys.exit(f"{name} isn't the file that this was made from")
    return data


def main(to: Path) -> None:
    data = fetch("model.safetensors")
    n = struct.unpack("<Q", data[:8])[0]
    head = json.loads(data[8:8 + n])["embeddings"]
    v = np.frombuffer(data, "<f4", offset=8 + n).reshape(head["shape"])[:, :SIZE]
    vocabulary = json.loads(fetch("tokenizer.json"))["model"]["vocab"]
    words = sorted(vocabulary, key=vocabulary.__getitem__)
    assert [vocabulary[w] for w in words] == list(range(len(v))) and not any("\n" in w for w in words)
    large = np.abs(v).max(1) + 1e-9
    parts = {"v": np.round(v / large[:, None] * 127).astype("i1"), "large": large.astype("<f2"), "words": np.frombuffer("\n".join(words).encode(), "u1")}
    with zipfile.ZipFile(to, "w", zipfile.ZIP_STORED) as z:  # as numpy does it, but always with the same date and system
        for name, a in parts.items():
            np.lib.format.write_array(part := io.BytesIO(), a, version=(1, 0), allow_pickle=False)
            info = zipfile.ZipInfo(f"{name}.npy", (1980, 1, 1, 0, 0, 0))
            info.create_system = 3  # Windows would say 0
            z.writestr(info, part.getvalue())
    print(to, to.stat().st_size, "bytes", hashlib.sha256(to.read_bytes()).hexdigest())


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parents[1] / "sotto/data/meanings-en.npz")
