"""`librewispr connect` against agents with the kind of settings people have. The agents are pretend programs that only know their version."""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest

from sotto import connect, presence
from sotto.connect import agents, edit, footer

WINDOWS = sys.platform == "win32"
KEYS = [a.key for a in agents.ALL]
SECRET = "sk-never-show-this"
VERSIONS = {"claude": "2.1.356 (Claude Code)", "codex": "codex-cli 0.180.0", "antigravity": "1.6.4", "opencode": "opencode v2.6.7", "pi": "1.11.0", "gemini": "0.74.1", "grok": "grok 1.0.92", "copilot": "1.0.129"}
MINE = {  # what is there already: remarks, other servers, hooks, a status line, a key
    "claude": {".claude/settings.json": '{\n  "env": {"KEY": "%s"},\n  "statusLine": {"type": "command", "command": "~/.claude/line.sh"},\n  "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "true"}]}]}\n}\n',
               ".claude/skills/mine/SKILL.md": "---\nname: mine\n---\n"},
    "codex": {".codex/config.toml": '# mine\nmodel = "x" # good\nkey = "%s"\n\n[tui]\nstatus_line = ["model", "git-branch"]\n\n[mcp_servers.github]\ncommand = "gh"\n\n[projects."/a [b]"]\ntrust_level = "trusted"\n',
              ".codex/hooks.json": '{\n  "hooks": {\n    "Stop": [\n      {"hooks": [{"type": "command", "command": "say done"}]}\n    ]\n  }\n}\n'},
    "antigravity": {".gemini/antigravity-cli/settings.json": '{\n  // mine\n  "key": "%s",\n  "statusLine": {\n    "command": "sh \\"$HOME/my line.sh\\" --it\'s", // keep\n    "padding": 1\n  },\n}\n', ".gemini/config/mcp_config.json": "{}"},
    "opencode": {".config/opencode/opencode.jsonc": '{\n  // mine\n  "key": "%s",\n}\n', ".config/opencode/plugins/other/index.ts": "export default {}\n"},
    "pi": {".pi/agent/settings.json": '{"key": "%s"}', ".pi/agent/extensions/other.ts": "export default () => {}\n"},
    "gemini": {".gemini/settings.json": '{\n    "key": "%s", /* mine */\n    "hooks": {\n        "SessionStart": [{"hooks": [{"type": "command", "command": "true"}]}]\n    },\n    "mcpServers": {"github": {"command": "gh"}}\n}\n'},
    "grok": {".grok/config.toml": '# mine\n[ui]\nkey = "%s"\n\n[ui.status_line]\ntype = "command"\ncommand = "~/.grok/line.sh"  # keep\n\n[mcp_servers.github]\ncommand = "gh"\n'},
    "copilot": {".copilot/mcp-config.json": '{"mcpServers": {"github": {"type": "local", "command": "gh", "env": {"K": "%s"}}}}', ".copilot/settings.json": '{\n\t"statusLine": {"type": "command", "command": "~/line.sh"}\n}'},
}
EDITED = {"codex": ".codex/config.toml", "gemini": ".gemini/settings.json", "copilot": ".copilot/mcp-config.json", **({} if WINDOWS else {"antigravity": ".gemini/antigravity-cli/settings.json"}), "grok": ".grok/config.toml"}


@pytest.fixture
def home(tmp_path, monkeypatch):
    bin_, home = tmp_path / "bin", tmp_path / "home"
    bin_.mkdir()
    home.mkdir()
    for v in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(v, str(home))
    for v in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "PI_CODING_AGENT_DIR", "OPENCODE_CONFIG_DIR", "GEMINI_CLI_HOME", "GROK_HOME", "COPILOT_HOME"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("PATH", str(bin_) + os.pathsep + os.environ["PATH"])
    monkeypatch.setattr(connect, "FOLDER", tmp_path / "data/connect")
    for a in agents.ALL:
        install(bin_, a.program, VERSIONS[a.key])
    return home


def install(bin_, program, version):
    if WINDOWS:
        (bin_ / f"{program}.cmd").write_text(f"@echo off\nif \"%1\"==\"--version\" (echo {version}) else (exit /b 1)\n")
    else:
        path = bin_ / program
        path.write_text(f'#!/bin/sh\n[ "$1" = --version ] && echo "{version}"\n')
        path.chmod(0o755)


def fill(home, key):
    for name, text in MINE[key].items():
        path = home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.replace("%s", SECRET).encode())


def look(home):
    """Everything under the home folder, down to the last byte, empty folders too."""
    return {str(p.relative_to(home)): p.read_bytes() if p.is_file() else None for p in sorted(home.rglob("*"))}


def data(path):
    text = path.read_text(encoding="utf-8")
    return tomllib.loads(text) if path.suffix == ".toml" else edit.parse(text).value


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("filled", [False, True], ids=["fresh", "with settings"])
def test_there_and_back(home, key, filled, capsys):
    if filled:
        fill(home, key)
    before = look(home)
    assert connect.connect([key, "--dry-run"]) == 0 and look(home) == before
    assert connect.connect([key, "--yes"]) == 0
    there = look(home)
    assert there != before
    for name, was in before.items():  # nothing of theirs is gone
        if was and name.endswith((".json", ".jsonc", ".toml")):
            old, line = (edit.toml(was.decode()), ("ui", "status_line")) if name.endswith(".toml") else (edit.parse(was.decode()).value, ("statusLine",))
            edit.check(old, data(home / name), line)
            assert all(remark in there[name].decode() for remark in ("mine", "keep", "good") if remark in was.decode())
    assert connect.connect([key, "--yes"]) == 0 and look(home) == there  # twice changes nothing
    assert "nothing to do" in capsys.readouterr().out
    assert connect.disconnect([key]) == 0
    assert look(home) == before
    assert not connect.Record().agents and not list((connect.FOLDER / "backups").glob("*"))
    assert SECRET not in capsys.readouterr().out


@pytest.mark.parametrize("filled", [False, True], ids=["fresh", "with settings"])
@pytest.mark.parametrize("key", ["grok", "codex"])
def test_entries_from_its_old_name(home, key, filled):
    """What Sotto wrote is recognised after the update, not written a second time around it, and it goes when it should."""
    if filled:
        fill(home, key)
    before = look(home)
    connect.connect([key, "--yes"])
    path = home / {"grok": ".grok/config.toml", "codex": ".codex/config.toml"}[key]
    new = path.read_bytes()
    path.write_bytes(old := new.replace(b"# librewispr connect", b"# sotto connect"))
    assert old != new
    connect.connect([key, "--yes"])
    assert data(path) == tomllib.loads(new.decode())
    assert connect.disconnect([key]) == 0 and look(home) == before


@pytest.mark.parametrize("key", KEYS)
def test_what_is_written_can_be_read(home, key):
    fill(home, key)
    connect.connect([key, "--yes"])
    said = "".join(look(home)) + b"".join(v for v in look(home).values() if v).decode()
    assert not re.search(r"@[A-Z]{2,}@", said), "every placeholder is filled in"
    assert "hook" in said and "mcp" in said and "ecap" in said
    for path in home.rglob("*"):
        if path.suffix in (".json", ".jsonc", ".toml"):
            data(path)


@pytest.mark.parametrize("key", EDITED)
def test_what_they_change_afterwards_stays(home, key):
    fill(home, key)
    path = home / EDITED[key]
    connect.connect([key, "--yes"])
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".toml":
        path.write_text(text + '\n[new]\nadded = "later"\n', encoding="utf-8")
    else:  # some agents write the whole file again, in their own way
        path.write_text(json.dumps({**data(path), "added": "later"}, indent=1), encoding="utf-8")
    assert connect.disconnect([key]) == 0
    left, was = data(path), MINE[key][EDITED[key]].replace("%s", SECRET)
    assert "added" in json.dumps(left) and "sotto" not in path.read_text(encoding="utf-8").lower()
    left.pop("new", None), left.pop("added", None)
    assert left == (tomllib.loads(was) if path.suffix == ".toml" else edit.parse(was).value)


@pytest.mark.parametrize("key", EDITED)
@pytest.mark.parametrize("text", [b'{"a": ', b"\xff\xfe\x00", b"[1, 2"])
def test_a_broken_file_is_left_alone(home, key, text, capsys):
    path = home / EDITED[key]
    path.parent.mkdir(parents=True)
    path.write_bytes(text)
    assert connect.connect([key, "--yes"]) == 1
    assert path.read_bytes() == text
    assert "left it alone" in capsys.readouterr().out
    assert connect.disconnect([key]) in (0, 1)
    assert path.read_bytes() == text and [p for p in look(home).values() if p is not None] == [text]


@pytest.mark.parametrize("key,version", [("claude", "2.0.9"), ("codex", "0.90.1"), ("antigravity", "1.0.0"), ("opencode", "1.18.29"), ("pi", "0.70.2"), ("gemini", "0.20.0"), ("copilot", "0.0.400")])
def test_an_old_version_is_told_so(home, key, version, capsys):
    agent = agents.ALL[KEYS.index(key)]
    install(home.parent / "bin", agent.program, version)
    assert connect.connect([key, "--yes"]) == 1
    assert "too old" in capsys.readouterr().out and not look(home)


@pytest.mark.skipif(WINDOWS, reason="the script behind a status line is for Linux and macOS")
def test_claude_before_mods_gets_the_mark_through_its_setting(home):
    fill(home, "claude")
    before = look(home)
    install(home.parent / "bin", "claude", "2.1.200")
    assert connect.connect(["claude", "--yes"]) == 0
    line = data(home / ".claude/settings.json")["statusLine"]
    assert shlex.split(line["command"])[1:] == [str(connect.me().icon), "~/.claude/line.sh"] and "refreshInterval" not in line
    install(home.parent / "bin", "claude", "2.1.356")  # it updated itself: the setting goes back, and the mod takes over
    assert connect.connect(["claude", "--status"]) == 0
    assert (home / ".claude/settings.json").read_bytes() == before[str(Path(".claude/settings.json"))]
    assert (home / ".claude/skills/sotto/hooks/mark.js").exists()
    connect.disconnect([])
    assert look(home) == before


@pytest.mark.parametrize("key", KEYS)
def test_the_same_from_the_window(home, key):
    """It names every file before anything is written, connects only what was ticked, and puts everything back."""
    fill(home, key)
    before = look(home)
    offer = next(o for o in connect.offers() if o["id"] == key)
    assert look(home) == before and not offer["connected"] and offer["changes"] and SECRET not in str(offer)
    said = connect.plug([key])[key]
    there = look(home)
    changed = [name for name in there if there[name] is not None and there[name] != before.get(name)]
    said_before = " ".join(offer["changes"])
    assert changed and all(any(f"~/{p.as_posix()}" in said_before for p in (Path(name), *Path(name).parents) if p == Path(name) or "sotto" in p.name) for name in changed), "nothing that it didn't say"
    assert len(offer["changes"]) <= 2
    assert SECRET not in said["text"] and set(connect.Record().agents) == {key} and next(o for o in connect.offers() if o["id"] == key)["connected"]
    assert connect.unplug(key)[key]["ok"] and look(home) == before and not connect.Record().agents


def claude():
    return next(o for o in connect.offers() if o["id"] == "claude")


def test_what_is_missing_to_follow_a_chat(home, monkeypatch):
    mark = home / ".claude/skills/sotto/hooks/mark.js"
    assert connect.lacks() == "apart" and claude()["changes"] and not claude()["early"]
    connect.plug(["claude"])
    good = look(home)
    assert connect.lacks() == "" and claude()["changes"] == []
    mark.write_text("// sotto, from before\n")
    assert connect.lacks() == "old" and claude()["changes"] == ["Changes the folder ~/.claude/skills/sotto"] and claude()["connected"]
    connect.plug(["claude"])
    assert connect.lacks() == "" and look(home) == good
    shutil.rmtree(home / ".claude/skills/sotto")
    assert connect.lacks() == "apart" and claude()["changes"] == ["Adds the folder ~/.claude/skills/sotto"]
    connect.plug(["claude"])
    monkeypatch.setattr(connect, "here", lambda: [])
    assert connect.lacks() == "" and look(home) == good, "an app that was started from the menu doesn't find every program, but what is connected works"
    connect.unplug("claude")
    assert connect.lacks() == "gone"


def test_a_claude_code_that_cannot_do_it_yet(home):
    install(home.parent / "bin", "claude", "2.1.200 (Claude Code)")
    assert connect.lacks() == "apart" and claude()["early"] == "This needs Claude Code 2.1.287 or later." and next(o for o in connect.offers() if o["id"] == "codex")["early"] == ""
    connect.plug(["claude"])
    assert connect.lacks() == "old" and claude()["early"]
    install(home.parent / "bin", "claude", VERSIONS["claude"])  # it updated itself
    assert connect.lacks() == "old" and not claude()["early"] and claude()["changes"]
    assert connect.plug(["claude"])["claude"] and connect.lacks() == ""


# --- and in Settings, at the switch for finding things in chats

SWITCH = "Find things in my chats with Claude Code"


def titled(w, name):
    return next((c for c in w.items() if str(c.property("title") or "") == name), None)


@pytest.fixture
def settings(home, window, monkeypatch):
    monkeypatch.setattr(connect, "here", lambda: [a for a in agents.ALL if a.key in ("claude", "pi")])

    def opened():
        w = window()
        w.page("settings/memory")
        assert w.wait(lambda: not w.hub.plugs["busy"] or w.hub.chatsLack in ("", "gone"), 10) and titled(w, SWITCH)
        return w
    return opened


def test_the_switch_offers_to_connect_and_says_first_what_that_writes(home, settings):
    before, w = look(home), settings()
    row = titled(w, "Claude Code isn't connected yet")
    assert "Adds the folder ~/.claude/skills/sotto\n" in row.property("detail") and "can also read your dictations" in row.property("detail") and look(home) == before
    w.find("Connect").click()
    assert w.wait(lambda: titled(w, "Claude Code is connected"), 20) and "/reload-plugins" in titled(w, "Claude Code is connected").property("detail")
    assert connect.lacks() == "" and set(connect.Record().agents) == {"claude"} and not w.find("Connect") and w.config["chats"] is False and w.complaints == []


def test_with_claude_code_connected_the_switch_is_all_there_is(home, settings):
    connect.plug(["claude"])
    w = settings()
    assert not w.find("Connect") and not any(titled(w, t) for t in ("Claude Code isn't connected yet", "Claude Code is connected")) and w.hub.plugs["agents"] == [], "and nobody was asked for a version"
    assert w.complaints == []


def test_an_old_plugin_can_be_renewed_there(home, settings):
    connect.plug(["claude"])
    good = look(home)
    (home / ".claude/skills/sotto/hooks/mark.js").write_text("// sotto, and mine\n")
    w = settings()
    row = titled(w, "LibreWispr's plugin in Claude Code is too old for this")
    assert "Changes the folder ~/.claude/skills/sotto\nWhat you've changed there yourself is replaced." in row.property("detail") and "mine" in (home / ".claude/skills/sotto/hooks/mark.js").read_text()
    w.find("Connect").click()
    assert w.wait(lambda: connect.lacks() == "", 20) and look(home) == good and w.complaints == []


def test_connected_in_a_terminal_while_the_page_is_open(home, settings):
    w = settings()
    assert w.find("Connect")
    connect.connect(["claude", "--yes"])
    assert w.wait(lambda: not w.find("Connect") and not titled(w, "Claude Code isn't connected yet"), 5) and titled(w, SWITCH) and w.complaints == []


def test_without_claude_code_the_switch_says_so(home, settings, monkeypatch):
    monkeypatch.setattr(connect, "here", lambda: [a for a in agents.ALL if a.key == "pi"])
    w = settings()
    assert titled(w, "LibreWispr can't find Claude Code on this computer") and not w.find("Connect") and w.complaints == []


def test_an_old_claude_code_is_said_to_be_that(home, settings):
    install(home.parent / "bin", "claude", "2.1.200 (Claude Code)")
    w = settings()
    assert titled(w, "Claude Code is too old for this").property("detail") == "This needs Claude Code 2.1.287 or later. Update it first." and not w.find("Connect") and w.complaints == []


def test_the_window_shows_only_the_agents_that_are_there(home, monkeypatch):
    monkeypatch.setattr(connect, "which", lambda program: program if program in ("pi", "gemini") else None)
    monkeypatch.setattr(connect, "version_of", lambda program: {"pi": (1, 11), "gemini": (0, 2)}[program])
    assert [(o["id"], bool(o["changes"]), o["trouble"][:14]) for o in connect.offers()] == [("pi", True, ""), ("gemini", False, "It's too old: ")]


def test_status_repairs_what_an_update_broke(home, capsys):
    connect.connect(["pi", "copilot", "--yes"])
    good = look(home)
    (home / ".pi/agent/extensions/sotto/index.ts").unlink()
    (home / ".copilot/mcp-config.json").write_text('{"mcpServers": {"new": {"command": "x"}}}')
    capsys.readouterr()
    assert connect.connect(["--status", "pi", "copilot"]) == 0
    said = capsys.readouterr().out
    assert said.count("repaired") == 2
    now = look(home)
    assert now.pop(str(Path(".copilot/mcp-config.json"))) != good.pop(str(Path(".copilot/mcp-config.json"))) and now == good
    assert set(data(home / ".copilot/mcp-config.json")["mcpServers"]) == {"new", "sotto"}
    connect.disconnect([])
    assert data(home / ".copilot/mcp-config.json") == {"mcpServers": {"new": {"command": "x"}}}


def test_a_folder_that_is_not_ours(home, capsys):
    path = home / ".pi/agent/extensions/sotto/index.ts"
    path.parent.mkdir(parents=True)
    path.write_text("// something else\n")
    assert connect.connect(["pi", "--yes"]) == 1 and path.read_text() == "// something else\n"
    assert "isn't LibreWispr's" in capsys.readouterr().out


@pytest.mark.skipif(WINDOWS, reason="no links or modes")
def test_a_linked_file_stays_a_link_and_keeps_its_mode(home):
    fill(home, "gemini")
    real, link = home / "dotfiles.json", home / ".gemini/settings.json"
    link.rename(real)
    link.symlink_to(real)
    real.chmod(0o600)
    connect.connect(["gemini", "--yes"])
    assert link.is_symlink() and "sotto" in real.read_text() and real.stat().st_mode & 0o777 == 0o600
    for p in (connect.FOLDER / "backups").iterdir():  # they can hold keys
        assert p.stat().st_mode & 0o777 == 0o600
    connect.disconnect(["gemini"])
    assert link.is_symlink() and "sotto" not in real.read_text()


def test_codex_hooks_go_where_the_user_has_them(home):
    path = home / ".codex/config.toml"
    path.parent.mkdir()
    path.write_text('[[hooks.Stop]]\n[[hooks.Stop.hooks]]\ntype = "command"\ncommand = "say done"\n')
    before = look(home)
    connect.connect(["codex", "--yes"])
    assert not (home / ".codex/hooks.json").exists()
    hooks = data(path)["hooks"]
    assert len(hooks["Stop"]) == 2 and hooks["SessionStart"][0]["hooks"][0]["async"] is True
    connect.disconnect(["codex"])
    assert look(home) == before


@pytest.mark.parametrize("tui", ['status_line = ["model", "pull-request-number"]', 'status_line_provider = { server = "mine", tool = "line" }'])
def test_a_codex_footer_that_only_codex_can_draw_is_left_alone(home, tui):
    path = home / ".codex/config.toml"
    path.parent.mkdir()
    path.write_text(f"[tui]\n{tui}\n")
    connect.connect(["codex", "--yes"])
    assert data(path)["tui"] == tomllib.loads(tui) and data(path)["mcp_servers"]["sotto"]


def test_says_when_sotto_was_added_by_hand(home, capsys):
    (home / ".claude.json").write_text('{"mcpServers": {"sotto": {"command": "sotto", "args": ["mcp"]}}}')
    connect.connect(["claude", "--yes"])
    assert "claude mcp remove sotto" in capsys.readouterr().out


def test_nobody_to_ask(home, monkeypatch, capsys):
    monkeypatch.setattr(connect, "_yes", lambda question: False)
    assert connect.connect(["pi"]) == 1 and not look(home)


def test_unknown_names_and_missing_agents(home, capsys):
    assert connect.connect(["nope"]) == 2
    assert connect.connect(["--force"]) == 2
    assert connect.disconnect(["pi"]) == 0 and "isn't connected" in capsys.readouterr().out


def from_before(key, path, text="// sotto, as an older one wrote it\n"):
    """This file is from another LibreWispr, and nobody has touched it since."""
    path.write_bytes(text.encode())
    record = connect.Record()
    record.agents[key]["files"][str(path)]["wrote"] = connect._sum(text.encode())
    record.save()


def test_a_new_sotto_refreshes_its_own_files_only(home, monkeypatch):
    fill(home, "gemini")
    connect.connect(["gemini", "pi", "--yes"])
    good = look(home)
    from_before("pi", home / ".pi/agent/extensions/sotto/index.ts")
    (home / ".gemini/settings.json").write_text("{}")
    monkeypatch.setattr(connect, "__version__", "99.0")
    connect.refresh()
    now = look(home)
    assert now.pop(str(Path(".gemini/settings.json"))) == b"{}"
    good.pop(str(Path(".gemini/settings.json")))
    assert now == good


def test_another_build_with_the_same_number_brings_its_own_files_too(home, monkeypatch):
    connect.connect(["claude", "pi", "--yes"])
    good, own = look(home), home / ".claude/skills/sotto"
    record = connect.Record().path.read_bytes()
    connect.refresh()
    assert look(home) == good and connect.Record().path.read_bytes() == record, "with the same files there's nothing to do"
    from_before("claude", own / "hooks/mark.js")
    from_before("pi", home / ".pi/agent/extensions/sotto/index.ts")
    connect.refresh()
    assert look(home) == good and connect.Record().path.read_bytes() == record


@pytest.mark.parametrize("version", ["the same", "99.0"])
def test_a_file_that_the_user_has_changed_or_deleted_stays_that_way(home, monkeypatch, version):
    connect.connect(["claude", "--yes"])
    own = home / ".claude/skills/sotto"
    (own / "hooks/mark.js").write_text("// sotto, and mine\n")
    (own / "skills/recap/SKILL.md").unlink()
    from_before("claude", own / "hooks/hooks.json", "{}")
    if version != "the same":
        monkeypatch.setattr(connect, "__version__", version)
    connect.refresh()
    connect.refresh()
    assert (own / "hooks/mark.js").read_text() == "// sotto, and mine\n" and not (own / "skills/recap/SKILL.md").exists() and "mark.js" in (own / "hooks/hooks.json").read_text()
    assert connect.lacks() == "old"


@pytest.mark.parametrize("filled", [False, True], ids=["fresh", "with settings"])
def test_an_update_of_librewispr_leaves_every_agent_connected(home, filled, monkeypatch):
    """The files that `connect` had made, such as ~/.codex/hooks.json, were deleted by the first start of a new version."""
    for key in KEYS if filled else ():
        fill(home, key)
    before = look(home)
    connect.connect(["--yes"])
    good = look(home)
    monkeypatch.setattr(connect, "__version__", "99.0")
    connect.refresh()
    assert look(home) == good and all(a["sotto"] == "99.0" for a in connect.Record().agents.values())
    assert connect.disconnect([]) == 0 and look(home) == before


def test_the_app_does_not_know_the_folders_that_a_terminal_does(home, monkeypatch):
    """CODEX_HOME and the like stand in the settings of the shell, and the app is started from the menu."""
    with monkeypatch.context() as shell:
        for v in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "PI_CODING_AGENT_DIR", "OPENCODE_CONFIG_DIR", "GEMINI_CLI_HOME", "GROK_HOME", "COPILOT_HOME"):
            shell.setenv(v, str(home / "elsewhere" / v))
        connect.connect(["--yes"])
    good = look(home)
    from_before("codex", path := home / "elsewhere/CODEX_HOME/skills/sotto-recap/SKILL.md")
    monkeypatch.setattr(connect, "__version__", "99.0")
    connect.refresh()
    assert look(home) == good and path.exists()


def test_what_an_update_to_0_9_3_deleted_comes_back(home, monkeypatch):
    connect.connect(["codex", "copilot", "--yes"])
    good, record = look(home), connect.Record()
    for key, name in (("codex", ".codex/hooks.json"), ("copilot", ".copilot/mcp-config.json")):
        (home / name).unlink()
        del record.agents[key]["files"][str(home / name)]
    record.save()
    (home / ".codex/config.toml").unlink()  # and this one was the user
    monkeypatch.setattr(connect, "__version__", "99.0")
    connect.refresh()
    good.pop(str(Path(".codex/config.toml")))
    assert look(home) == good


@pytest.mark.parametrize("line,mine", [("/home/me/.local/share/sotto/connect/sotto hook codex", True), ("'/Users/Jane Doe/Library/Application Support/LibreWispr/connect/sotto' hook grok", True),
                                       ('"C:\\Users\\Jane Doe\\AppData\\Local\\Programs\\LibreWispr\\sotto-cli.exe" hook codex', True), ("C:\\x\\.venv\\Scripts\\sotto.exe hook codex", True),
                                       ("say done", False), ("/home/sotto/hooks/mine.sh", False), ("sottovoce hook", False)])
def test_which_hooks_are_ours(line, mine):
    assert agents.ours({"hooks": [{"type": "command", "command": line}]}) is mine


def test_agents_on_windows_get_the_program_with_a_console(tmp_path, monkeypatch):
    for name in ("LibreWispr.exe", "sotto-cli.exe"):
        (tmp_path / name).touch()
    monkeypatch.setattr(connect, "WINDOWS", True)
    monkeypatch.setattr(connect, "command", lambda *a: [str(tmp_path / "LibreWispr.exe"), *a])
    assert connect.me().launcher.name == "sotto-cli.exe"


# --- the mark ---------------------------------------------------------------------------------------------------

@pytest.fixture
def icon(home, tmp_path, monkeypatch):
    if WINDOWS:
        pytest.skip("for Linux and macOS")
    state = tmp_path / "state"
    monkeypatch.setattr(agents, "STATE", state)
    path = tmp_path / "sotto-icon"
    path.write_text(agents.template("icon.sh"))

    def run(word, *args, said="", pid=os.getpid(), programs=os.environ["PATH"]):
        state.unlink(missing_ok=True)
        if word:
            state.write_text(f"{pid} {word}\n")
        r = subprocess.run([shutil.which("sh"), str(path), *args], input=said, capture_output=True, text=True, env={**os.environ, "PATH": programs})
        assert not r.stderr
        return r.stdout, r.returncode
    return run


def test_the_mark(icon):
    assert icon("ready") == ("\033[2m▂▄▆▃▁\033[0m\n", 0)
    assert icon("listening") == ("\033[35m▂▄▆▃▁ listening\033[0m\n", 0)
    assert icon("tidying up") == ("\033[35m▂▄▆▃▁ tidying up\033[0m\n", 0)
    assert icon("listening\n/tmp/door\n▁▁▄▁▁▁█▁▁▁▄▁▁") == ("\033[35m▁▁▄▁▁▁█▁▁▁▄▁▁ listening\033[0m\n", 0), "as loud as the voice"
    assert icon("listening\n/tmp/door\n\033[2J") == ("\033[35m▂▄▆▃▁ listening\033[0m\n", 0)
    assert icon("") == icon("ready", pid=2 ** 22 + 1) == icon("$(rm -rf x)") == ("", 0)


def test_the_mark_comes_after_your_own_line(icon):
    assert icon("listening", "cat; exit 3", said='{"model": 1}') == ('{"model": 1}  \033[35m▂▄▆▃▁ listening\033[0m\n', 3)
    assert icon("ready", "printf 'one\\ntwo\\n'")[0] == "one\ntwo  \033[2m▂▄▆▃▁\033[0m\n"
    assert icon("", "printf 'as it was'; exit 3") == ("as it was", 3)
    assert icon("ready", "true")[0] == "\033[2m▂▄▆▃▁\033[0m\n"


def test_the_mark_is_quick(icon, tmp_path):
    """An agent asks for it over and over. A busy Mac needs 50 ms to start a shell that does nothing, so that is what it's compared with."""
    assert icon("listening", programs="/nowhere") == icon("listening") != ("", 0), "it starts no other program"
    (tmp_path / "nothing").write_text("")
    took = {"sotto-icon": [], "nothing": []}
    for _ in range(15):
        for script, times in took.items():
            start = time.perf_counter()
            subprocess.run(["sh", str(tmp_path / script)], input="", capture_output=True, text=True)
            times.append(time.perf_counter() - start)
    assert min(took["sotto-icon"]) < 4 * min(took["nothing"]), took


def test_presence(tmp_path, monkeypatch):
    monkeypatch.setattr(presence, "FILE", tmp_path / "x/state")
    monkeypatch.setattr(presence, "_said", "")
    assert presence.now() == ""
    for state, word in {"idle": "ready", "recording": "listening", "processing": "tidying up", "notice": "ready"}.items():
        presence.tell(state)
        assert presence.settled() and presence.now() == word
    presence.tell("recording", "/tmp/door", presence.bars([1, 0, 0, 0, 0.5, 0, 0]))
    assert presence.settled() and presence.now() == "listening" and presence.door() == "/tmp/door"
    assert presence.shown() == presence.FILE.read_text(encoding="utf-8").split("\n")[2] == "▁▁▄▁▁▁█▁▁▁▄▁▁", "the loudness of the middle voices, mirrored like the pill"
    presence.tell("idle")
    assert presence.settled()
    presence.FILE.unlink()
    presence.alive()
    assert presence.settled() and presence.now() == "ready"
    presence.gone()
    assert not presence.FILE.exists()
    presence.FILE.write_text("999999999 ready\n")
    assert WINDOWS or presence.now() == ""


STATE = {"app": {"cli_version": "0.180.0", "display_mode": "standard"}, "config": {"statusline_items": ["model-with-reasoning", "current-dir", "thread-name", "context-remaining"]}, "account": {"rate_limits": []},
         "thread": {"id": "t", "name": None, "agent": {"state": "ready"}, "model": {"display_name": "GPT-5.5", "provider": "openai", "reasoning_level": "high"}, "workspace": {"cwd": "/tmp"},
                    "usage": {"context": {"used_percentage": 12, "context_window_size": 272000}}}}


def words(tree):
    return "".join(c if isinstance(c, str) else words(c) for c in tree["children"]) if tree else ""


def test_codex_footer(monkeypatch):
    monkeypatch.setattr(presence, "now", lambda: "listening")
    assert words(footer.draw(STATE)) == "GPT-5.5 high · /tmp · Context 88% left · ▂▄▆▃▁ listening"
    monkeypatch.setattr(presence, "now", lambda: "")
    assert words(footer.draw(STATE)) == "GPT-5.5 high · /tmp · Context 88% left"
    assert footer.draw({**STATE, "config": {"statusline_items": []}}) is None and footer.draw({}) is None
    assert footer.cant_draw(["model-name", "context-usage"]) == [] and footer.cant_draw(["model", "task-progress"]) == ["task-progress"]
    assert [footer._size(n) for n in (950, 1500, 272000, 1_000_000)] == ["950", "1.5K", "272K", "1M"]


def test_codex_gets_the_footer_and_others_do_not(monkeypatch):
    from sotto import agent
    monkeypatch.setattr(presence, "now", lambda: "ready")
    ask = {"id": 1, "method": "tools/list"}
    assert "statusline" not in str(agent.handle(ask)) and "ui://sotto/footer" in str(agent.handle(ask, footer=True))
    got = agent.handle({"id": 2, "method": "resources/read", "params": {"uri": footer.URI, "_meta": {"com.openai/codex-statusline-state": STATE}}}, footer=True)
    assert "▂▄▆▃▁" in got["result"]["contents"][0]["text"]
    assert "error" in agent.handle({"id": 2, "method": "resources/read", "params": {"uri": footer.URI}})


def test_no_name_in_the_mark_is_declared_twice():
    """Claude Code doesn't load it then, and the pill is gone too."""
    from sotto.connect.agents import template
    text = template("claude-mark.js", LAUNCHER="/x/sotto")
    names = [n for line in re.findall(r"^(?:export )?(?:async )?(?:let|const|function)\s+(\[[^\]]+\]|\w+)", text, re.M) for n in re.findall(r"\w+", line)]
    assert len(names) > 20 and len(names) == len(set(names)) and "@" not in re.sub(r"'@\w+/", "", text)
