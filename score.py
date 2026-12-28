"""Right, if the words are those of a text that the author accepts: score.py SET FOLDER. Capitals, commas, line breaks and the last full stop don't count."""
import json, re, sys, unicodedata
from collections import defaultdict
from pathlib import Path


def norm(t: str) -> list[str]:
    t = unicodedata.normalize("NFKC", t).casefold().replace("’", "'").replace("—", " ").replace("–", " ")
    t = re.sub(r"(?m)^\s*(?:[-*•]|\d{1,2}[.)])\s+", "", t)  # the signs of a list
    return [w for w in (w.strip(".,:;!?'\"-") for w in re.sub(r"[^\w@./:$%€£#+=<>_'\-\\~*]+", " ", t).split()) if w]


def same(typed: str, good: list[str]) -> bool:
    return any(norm(typed) == norm(g) for g in good)


def fixes(typed: str, good: list[str]) -> int:
    """The fewest words to put in, take out or change."""
    best = 10 ** 6
    for g in good:
        a, b = norm(typed), norm(g)
        d = list(range(len(b) + 1))
        for i, x in enumerate(a, 1):
            p, d[0] = d[0], i
            for j, y in enumerate(b, 1):
                p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (x != y))
        best = min(best, d[-1])
    return best


if __name__ == "__main__":
    name, folder = sys.argv[1], Path(sys.argv[2])
    rows = {r["id"]: r for r in json.loads(Path(f"sets/{name}.json").read_text(encoding="utf-8"))}
    load = lambda what: [json.loads(line) for f in sorted(folder.rglob(f"{what}-{name}-*.jsonl")) for line in f.read_text(encoding="utf-8").splitlines()]
    judged = {(j["id"], j["from"], j["version"]): not j["correct"] for j in load("judged")}
    table = defaultdict(list)
    for version in ("before", "after"):
        for g in load(version):
            r = rows[g["id"]]
            long = len(r["said"].split()) >= 30
            gone = any(k.casefold() not in g["typed"].casefold() for k in r["keep"])
            row = (same(g["typed"], r["good"]), fixes(g["typed"], r["good"]), len(norm(r["good"][0])), judged.get((g["id"], g["from"], version)), gone, g["model"], g["s"])
            for k in ("all", r["kind"], "30 words and more" if long else "shorter"):
                table[g["from"], k, version].append(row)
    for (source, kind, version), v in sorted(table.items(), key=lambda x: (x[0][0], x[0][1] != "all", x[0][1], x[0][2] == "after")):
        j = [x[3] for x in v if x[3] is not None]
        print(f"{source:5} {kind:20} {version:6} {len(v):4}: right {sum(x[0] for x in v):4} = {100 * sum(x[0] for x in v) / len(v):5.1f} %, judge {f'{sum(j)}/{len(j)}' if j else '-':>8}, "
              f"{100 * sum(x[1] for x in v) / max(1, sum(x[2] for x in v)):5.1f} words to fix in 100, meaning gone {sum(x[4] for x in v):3}, by rules alone {sum(not x[5] for x in v):3}")
