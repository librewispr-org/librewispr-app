"""Tagging a file by voice: "look at tag index dot ts" -> "look at @src/index.ts". Only for whoever knows what that is, only a file that is there, and never a guess."""
import shutil
import subprocess
import sys
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

from sotto import client as clients
from sotto import engine, project, route, text
from sotto.config import Config
from sotto.learn import Personal, Term

FILES = ("README.md", "package.json", "Dockerfile", "src/index.ts", "src/engine.py", "src/components/Button.tsx", "src/components/user-card.tsx", "web/Button.tsx", "docs/README.md", "docs/plan.md",
         "tests/test_engine.py", "tests/data.csv", "web/my notes.md", "api/v1/routes.go", "api/v2/routes.go", "build.log", "src/größe.ts", "src/日本.ts")


@pytest.fixture
def top(tmp_path):
    folder = tmp_path / "shop"
    for f in FILES:
        (folder / f).parent.mkdir(parents=True, exist_ok=True)
        (folder / f).write_text("")
    (folder / ".gitignore").write_text("*.log\n")
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    project._read.cache_clear()
    return folder


def open_in(folder) -> project.Project:
    return replace(project._read(folder, 0), tags=True)


def say(p: project.Project, words: str) -> str:
    """As in client.clean, without the clean-up."""
    return p.tag(text.spelled(p.fix(words)))


@pytest.mark.parametrize("said, typed", [
    ("Look at tag index dot ts and tell me what it does", "Look at @src/index.ts and tell me what it does"),
    ("tag index.ts", "@src/index.ts"), ("Tag engine dot pie, it's slow.", "@src/engine.py, it's slow."),
    ("at index dot ts fix the types", "@src/index.ts fix the types"), ("At index.ts, fix the types.", "@src/index.ts, fix the types."),
    ("look at at index dot ts", "look at @src/index.ts"), ("compare tag index dot ts and engine dot py", "compare @src/index.ts and @src/engine.py"),
    ("Tag index.ts, engine.py, and plan.md", "@src/index.ts, @src/engine.py, and @docs/plan.md"), ("please fix at engine dot py", "please fix @src/engine.py"),
    ("can you explain at index.ts to me", "can you explain @src/index.ts to me"), ("the bug is in at engine.py", "the bug is in @src/engine.py"), ("at sign index dot ts", "@src/index.ts"),
    ("@index.ts is wrong", "@src/index.ts is wrong"), ("Read @src/index.ts first", "Read @src/index.ts first"), ("compare at index.ts and at engine.py", "compare @src/index.ts and @src/engine.py"),
    ("tag user card dot tsx", "@src/components/user-card.tsx"), ("tag the file index.ts", "@src/index.ts"), ("tag the index.ts file please", "@src/index.ts please"),
    ("tag docker file", "@Dockerfile"), ("tag the engine file", "@src/engine.py"), ("(tag index.ts)", "(@src/index.ts)"), ("tag data dot csv", "@tests/data.csv"), ("tag größe.ts", "@src/größe.ts"),
    ("compare tag index.ts with tag engine.py", "compare @src/index.ts with @src/engine.py"), ("fix the types in tag engine dot py", "fix the types in @src/engine.py"),
    ("first tag index.ts is slow and second tag engine.py has no tests", "first @src/index.ts is slow and second @src/engine.py has no tests"), ("what I want is tag index.ts", "what I want is @src/index.ts"),
    # several of that name: the one that lies right here, or the folder that was said
    ("tag readme dot md", "@README.md"), ("tag docs slash readme dot md", "@docs/README.md"), ("tag web slash button dot tsx", "@web/Button.tsx"), ("tag components/Button.tsx", "@src/components/Button.tsx"),
    ("tag source slash components slash button dot tsx", "@src/components/Button.tsx"), ("tag api slash v2 slash routes dot go", "@api/v2/routes.go"),
])
def test_a_file_that_is_there_is_tagged(top, said, typed):
    assert say(open_in(top), said) == typed


@pytest.mark.parametrize("said", [
    "Look at index.ts and tell me what it does.", "The error is at engine.py line 40.", "It crashes at index.ts.", "look at engine.py and at index.ts", "At index.ts there's a bug.", "At engine.py line 5 we call it twice.",
    "What happens at index.ts?", "We met at the office.", "Look at the tag index.ts in the list.", "The git tag index.ts is old.", "Add a tag to index.ts.", "Which tag index.ts has is not clear.", "I want you to tag index.ts as done.",
    "tag index.ts with the word done", "Please tag index.ts as old.", "The old tag index.ts is gone.", "My first tag index.ts was wrong.", "Tag me in the post.", "Tag the release and push it.", "Tag the new version file.", "tag along with us", "He's at index.", "tag index", "The price tag file is gone.",
    "Write to me@index.ts", "The one that we fix at engine.py is old.", "the line at index.ts", "Tag, you're it.", "tag team, engine and index", "Play tag at the park.", "at engine speed",
    "It stops twice, at index.ts and at the end.", "At index.ts, we call it twice.", "At index.ts, line 4, it stops.",
    # nobody can know which one, or there is none
    "tag button dot tsx", "tag routes.go", "tag main.py", "tag v3/routes.go", "tag lib/index.ts", "tag build.log", "tag my notes.md", "tag the button file", "tag ts", "tag 日本語.ts", "tag src/index.ts.bak",
])
def test_everything_else_stays_as_it_was_said(top, said):
    p = open_in(top)
    assert p.tag(said) == said and p.tag(p.fix(said)) == p.fix(said)


def test_the_path_begins_where_the_agent_is(top):
    p = open_in(top / "src")
    assert [p.tag(f"tag {f}") for f in ("index.ts", "Button.tsx", "docs/README.md", "plan.md")] == ["@index.ts", "tag Button.tsx", "@../docs/README.md", "@../docs/plan.md"]


def test_a_file_that_is_gone_is_not_tagged_and_no_longer_in_the_way(top):
    p = open_in(top)
    (top / "src/index.ts").unlink()
    (top / "web/Button.tsx").unlink()
    assert p.tag("tag index.ts") == "tag index.ts" and p.tag("tag Button.tsx") == "@src/components/Button.tsx"


def test_without_git_only_what_lies_right_there(tmp_path):
    (tmp_path / "sub").mkdir()
    for f in ("notes.md", "sub/plan.md", ".secret.md"):
        (tmp_path / f).write_text("")
    p = open_in(tmp_path)
    assert [p.tag(f"tag {f}") for f in ("notes.md", "plan.md", ".secret.md")] == ["@notes.md", "tag plan.md", "tag .secret.md"]


def test_a_large_project_keeps_nobody_waiting(top, monkeypatch):
    many = [f"part{a}/mod{b}/thing{a * b % 977}_{c}.ts" for a in range(30) for b in range(40) for c in range(50)]  # 60,000
    monkeypatch.setattr(project, "_files", lambda folder: (str(top), [*many, *FILES]))
    project._read.cache_clear()
    begun = time.process_time()
    p = open_in(top)
    listed, begun = time.process_time() - begun, time.process_time()
    assert p.tag("tag index.ts " + "and then look at the thing at once, and tag the best one " * 40).startswith("@src/index.ts") and time.process_time() - begun < 0.05
    assert listed < 2, "that is while they talk"
    monkeypatch.setattr(project, "MANY", 1000)
    project._read.cache_clear()
    assert open_in(top).tag("tag index.ts") == "tag index.ts", "too many to know them all"


# --- who gets it ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("tabs, title, takes", [
    ([{1: "claude"}], "", ""), ([{1: "node", 2: "codex"}], "", ""), ([{1: "zsh"}], "", None), ([{1: "vim"}], "", None), ([{1: "aider"}], "", None), ([], "", None),
    ([{1: "claude"}, {2: "zsh"}], "shop", None), ([{1: "claude"}, {2: "zsh"}], "✳ shop", None), ([{1: "herdr"}], "", "/work/shop"), ([{2: "tmux: client"}], "", "/work/api"), ([{1: "herdr"}, {2: "tmux: client"}], "", None),
    ([{11: "claude"}], "", "/work/a"), ([{11: "claude"}, {12: "claude"}], "", None), ([{11: "claude"}, {13: "claude"}], "", "/work/a"), ([{11: "claude"}, {12: "zsh"}], "✳ shop", "/work/a"), ([{1: "claude"}, {2: "claude"}], "", None)])
def test_only_agents_that_know_files_get_a_tag(monkeypatch, tabs, title, takes):
    monkeypatch.setattr(project, "in_front", lambda pid: [])
    monkeypatch.setattr(route, "_folder", lambda pid: {11: "/work/a", 12: "/work/b", 13: "/work/a"}.get(pid, ""))
    monkeypatch.setattr(route, "in_front", lambda program, client: ("claude", "/work/shop" if program == "herdr" else "/work/api"))
    assert route.takes_files(SimpleNamespace(in_front=lambda target: tabs), {"class": "ghostty", "title": title, "pid": 7}) == takes


def test_the_chat_of_an_editor_knows_files_too(monkeypatch):
    monkeypatch.setattr(project, "in_front", lambda pid: [{1: "claude"}] if pid == 7 else [])
    nothing = SimpleNamespace(in_front=lambda target: [])
    assert route.takes_files(nothing, {"class": "Cursor", "title": ""}) == "" and route.takes_files(nothing, {"class": "gedit", "title": "", "pid": 8}) is None
    assert route.takes_files(nothing, {"class": "code", "title": "", "pid": 7}) == ("" if route.LINUX else None)


@pytest.mark.parametrize("knows, reply, typed", [("", None, "Look at @src/index.ts"), (None, None, "look at tag index.ts"), ("", print, "look at tag index.ts")])
def test_a_dictation(top, tmp_path, monkeypatch, knows, reply, typed):
    monkeypatch.setattr(project, "of_terminal", lambda pid, told=False: project.of_folder(top))
    c = clients.Client(Config(tmp_path / "c.json"))
    c.config.data["cleanup"] = False
    s = engine.Session(c, {"class": "ghostty", "title": "", "pid": 7}, Personal(), [], lambda *a: None)
    s.takes_files, s.reply = lambda: knows, reply
    s._prepare()
    got = s._clean("look at tag index dot ts", "")[0]
    assert got.lower() == typed.lower() and (s.project is None) == bool(reply)
    assert not project.of_folder(top).tags, "the next one may go somewhere else"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
def test_from_a_real_terminal_to_the_tag(top, tmp_path):
    import os
    import pty
    shutil.copy(shutil.which("sleep"), tmp_path / "claude")
    pid, fd = pty.fork()
    if not pid:
        os.chdir(top / "src")
        os.execv(tmp_path / "claude", ["claude", "20"])
    try:
        window = {"class": "ghostty", "title": "", "terminal": True, "pid": os.getpid()}
        desktop, c, end = SimpleNamespace(in_front=lambda target: project.in_front(target["pid"])), clients.Client(Config(tmp_path / "c.json")), time.monotonic() + 5
        while route.takes_files(desktop, window) is None and time.monotonic() < end:
            time.sleep(0.05)
        c.config.data["cleanup"] = False
        s = engine.Session(c, window, Personal(), [], lambda *a: None)
        s.takes_files = lambda: route.takes_files(desktop, window)
        s._prepare()
        assert s._clean("Fix tag index dot ts and tag readme dot md", "")[0] == "Fix @index.ts and tag README.md", "two are called that, and neither lies here"
        assert s._clean("Fix tag user card dot tsx please", "")[0] == "Fix @components/user-card.tsx please"
    finally:
        os.kill(pid, 9)
        os.waitpid(pid, 0)
        os.close(fd)


def test_the_agent_in_front_counts_and_not_the_one_used_last(top, tmp_path, monkeypatch):
    other = tmp_path / "other"
    (other / "lib").mkdir(parents=True)
    (other / "lib/index.ts").write_text("")
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    monkeypatch.setattr(project, "of_terminal", lambda pid, told=False: project.of_folder(top))
    c = clients.Client(Config(tmp_path / "c.json"))
    c.config.data["cleanup"] = False
    s = engine.Session(c, {"class": "ghostty", "title": "", "pid": 7}, Personal(), [], lambda *a: None)
    s.takes_files = lambda: str(other)
    s._prepare()
    assert s._clean("tag index dot ts", "")[0] == "@lib/index.ts" and s.project.folder == str(other)


# --- and through the clean-up -------------------------------------------------------------------------------------

@pytest.mark.parametrize("model, typed", [
    ("Look at @src/index.ts and tell me why it's slow.", "Look at @src/index.ts and tell me why it's slow."), ("Look at @Src/Index.ts and tell me why it's slow.", "Look at @src/index.ts and tell me why it's slow."),
    ("Look at src/index.ts and tell me why it's slow.", "Look at @src/index.ts and tell me why it's slow."), ("Look at it and tell me why it's slow.", None)])
def test_the_model_can_neither_change_a_path_nor_lose_it(top, tmp_path, monkeypatch, model, typed):
    c = clients.Client(Config(tmp_path / "c.json"))
    c.config.data.update(llm_source="builtin", tool_names=False)
    monkeypatch.setattr(clients.Client, "polisher", "builtin")
    monkeypatch.setattr(c, "polish", lambda raw, *a: model if "@src/index.ts" in raw else None)
    out, polished = c.clean("um look at tag index dot ts and and tell me why it's slow", "prompts", "casual", Personal([Term("Index", uses=9), Term("SRC", uses=9)]), "", open_in(top))
    assert polished == bool(typed) and (out == typed if typed else "@src/index.ts" in out)
