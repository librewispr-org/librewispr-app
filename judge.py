"""Has the notes model of LibreWispr judge what was typed: judge.py SET PART PARTS. It sees one text at a time and not which version typed it. What has the wanted words anyway isn't asked about."""
import json, os, sys, tempfile, time
from pathlib import Path

from score import same
from sotto import client as clients
from sotto import locallm
from sotto.config import Config

name, part, parts = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
JUDGE = "qwen3.5-9b"
RULES = """Somebody dictated a text. You see what they SAID, one or more texts that they would have been happy with (WANTED), and what a program TYPED for them.
Would they have to correct TYPED before they send it? They would, if
- a word is wrong, or something they meant is missing: a name, a figure, a reason, a "not", a whole thought
- something stands there that they took back, or that nobody said
- a filler or a false start was left in that WANTED doesn't have: um, like, you know, I mean, okay, so
- a name, an address, a file name, a command or a figure is written in another way than in WANTED, so that it's wrong
They wouldn't, only because of commas, full stops, capitals, line breaks, contractions, another word order or another small word that says the same, or figures written as words.
Answer with JSON: {"correct": ["what they would change, in a few words"]}, with an empty list if nothing."""
if not locallm.installed(JUDGE):
    locallm.download(JUDGE, lambda share, what: None)
c = Config(Path(tempfile.mkdtemp()) / "config.json")
llm = clients.Client(c).local_llm
llm.ensure(JUDGE)
import httpx  # noqa: E402

rows = {r["id"]: r for i, r in enumerate(json.loads(Path(f"sets/{name}.json").read_text(encoding="utf-8"))) if i % parts == part}
asked = {}
with open(f"out/judged-{name}-{part}.jsonl", "w", encoding="utf-8") as out:
    for version in ("before", "after"):
        if not (file := Path(f"out/{version}-{name}-{part}.jsonl")).exists():
            continue
        for line in file.read_text(encoding="utf-8").splitlines():
            g = json.loads(line)
            r, about = rows[g["id"]], (g["id"], g["typed"])
            if about not in asked:
                if same(g["typed"], r["good"]):
                    asked[about] = []
                else:
                    say = f"SAID:\n{r['said']}\n\n" + "\n\n".join(f"WANTED:\n{w}" for w in r["good"]) + f"\n\nTYPED:\n{g['typed']}"
                    body = {"messages": [{"role": "system", "content": RULES}, {"role": "user", "content": say}], "temperature": 0, "max_tokens": 300, "chat_template_kwargs": {"enable_thinking": False},
                            "response_format": {"type": "json_schema", "json_schema": {"name": "correct", "schema": {"type": "object", "properties": {"correct": {"type": "array", "items": {"type": "string"}}}, "required": ["correct"]}}}}
                    with llm.busy():
                        assert llm.ready(JUDGE, 600)
                        a = httpx.post(llm.url + "/chat/completions", json=body, headers={"Authorization": f"Bearer {llm.key}"}, timeout=900).json()
                    try:
                        asked[about] = json.loads(a["choices"][0]["message"]["content"])["correct"]
                    except (ValueError, KeyError):
                        asked[about] = ["(no answer)"]
            print(json.dumps({"id": g["id"], "from": g["from"], "version": version, "correct": asked[about]}, ensure_ascii=False), file=out, flush=True)
llm.stop()
os._exit(0)
