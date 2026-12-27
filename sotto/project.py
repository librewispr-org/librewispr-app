"""Names from the project open in a terminal, so that "fix engine dot py" comes out as engine.py.

When you dictate into a terminal, this looks at which folder its shell is in and lists the file names there and the functions and classes defined
in recently changed files. They only help with spelling for that one dictation. Nothing is stored, and file contents never leave this module."""
from __future__ import annotations

import os
import posixpath
import re
import subprocess
import time
from collections import Counter
from contextlib import suppress
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import islice
from pathlib import Path

from .learn import Sounds, alike, sound
from .system import MAC

_DEFINED = re.compile(r"^[ \t]*(?:export\s+|pub(?:\([a-z]+\))?\s+|public\s+|private\s+|static\s+|async\s+|default\s+)*"
                      r"(?:def|class|function|func|fn|struct|enum|trait|interface|type|const|component)\s+\*?([A-Za-z_][A-Za-z0-9_]{2,40})", re.M)
_CODE = {".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".kt", ".swift", ".c", ".h", ".cpp", ".cs", ".rb", ".php", ".qml", ".sh", ".lua", ".vue", ".svelte"}
MANY = 100_000  # with more files than this, none is tagged: listing them would take too long
_SHELLS = {"bash", "zsh", "fish", "nu", "sh", "dash", "pwsh", "elvish", "xonsh"}


def _processes() -> tuple[dict[int, list[int]], dict[int, tuple[int, int, int, int]]]:
    """Who started whom, and about each: its start time, its group, its terminal's foreground group, its terminal."""
    kids: dict[int, list[int]] = {}
    info: dict[int, tuple[int, int, int, int]] = {}
    for p in os.listdir("/proc") if os.path.isdir("/proc") else []:
        if p.isdigit():
            try:
                with open(f"/proc/{p}/stat") as f:
                    rest = f.read().rsplit(")", 1)[1].split()
            except OSError:
                continue
            kids.setdefault(int(rest[1]), []).append(int(p))
            info[int(p)] = (int(rest[19]), int(rest[2]), int(rest[5]), int(rest[4]))
    return kids, info


def runs_a_terminal(pid: int) -> bool:
    """Is there a terminal in this program's window, or could there be? Then something it started has one that isn't its own (Linux).
    Yes, if the program isn't known."""
    kids, info = _processes()
    if pid not in info:
        return True
    own, todo = info.get(pid, (0, 0, 0, 0))[3], list(kids.get(pid, []))
    while todo:
        here = todo.pop()
        todo += kids.get(here, [])
        if (tty := info.get(here, (0, 0, 0, 0))[3]) and tty != own:
            return True
    return False


def front(pid: int) -> int:
    """The newest foreground program under a terminal's process (Linux). 0 when there is none."""
    kids, info = _processes()
    best, todo = None, [pid]  # (when its terminal last had input, when it started, process)
    while todo:
        here = todo.pop()
        todo += kids.get(here, [])
        start, group, front, tty = info.get(here, (0, 0, -1, 0))
        if here != pid and tty and group == front:
            try:  # one process can hold many windows and tabs: the one typed in last is the one in front
                typed = os.stat(f"/dev/pts/{tty & 0xff | tty >> 12 & 0xfff00}").st_atime
            except OSError:
                typed = 0.0
            best = max(best or (0.0, 0, 0), (typed, start, here))
    return best[2] if best else 0


def _ps() -> tuple[dict[int, list[int]], dict[int, tuple[int, int, int, str]], dict[int, str]]:
    """The same as _processes on a Mac, with the names of the programs."""
    kids: dict[int, list[int]] = {}
    info, names = {}, {}
    for line in subprocess.run(["/bin/ps", "-axo", "pid=,ppid=,pgid=,tpgid=,tty=,ucomm="], capture_output=True, text=True, timeout=2).stdout.splitlines():
        pid, parent, group, front_, tty, name = line.split(None, 5)
        kids.setdefault(int(parent), []).append(int(pid))
        info[int(pid)], names[int(pid)] = (0, int(group), int(front_), "" if tty.startswith("?") else tty), name.strip()
    return kids, info, names


def in_front(pid: int, server: str = "") -> list[dict[int, str]]:
    """What runs in the foreground under a terminal's process: the programs, by number, for each window or tab that could be the one in front. Not on Windows.
    `server`: a program of this name holds them instead, as in iTerm.

    One process can hold many of them. The system says when each was last typed in, but only to within eight seconds."""
    kids, info, *known = _ps() if MAC else _processes()
    names: dict[int, str] = known[0] if known else {}
    typed: dict[int | str, tuple[float, int]] = {}  # terminal -> when it was used, and its foreground group
    todo = [pid, *(p for p, n in names.items() if server and n.startswith(server))]
    while todo:
        here = todo.pop()
        todo += kids.get(here, [])
        _, group, front_, tty = info.get(here, (0, 0, -1, 0))
        if here != pid and tty and group == front_ and tty not in typed:
            with suppress(OSError):
                typed[tty] = os.stat(f"/dev/{tty}" if MAC else f"/dev/pts/{tty & 0xff | tty >> 12 & 0xfff00}").st_atime, group
    last = max((when for when, _ in typed.values()), default=0.0)
    return [{p: n for p, (_, group, _, on) in info.items() if on == tty and group == g and (n := name_of(p, names.get(p, "")))} for tty, (when, g) in typed.items() if last - when < 10]


def arguments(pid: int) -> list[str]:
    """What a program was started with, after its own name."""
    if MAC:
        return subprocess.run(["/bin/ps", "-o", "args=", "-p", str(pid)], capture_output=True, text=True, timeout=2).stdout.split()[1:]
    return Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", "replace").rstrip("\0").split("\0")[1:]


def name_of(pid: int, name: str = "") -> str:
    """What a program is called. For a script, that's the name of the script, not of what runs it."""
    try:
        name = name or Path(f"/proc/{pid}/comm").read_text().strip()
        if name in ("node", "bun", "deno", "python", "python3", "MainThread"):
            args = arguments(pid)
            return next((Path(a).name.removesuffix(".js") for a in args[:3] if a and not a.startswith("-")), name)
        return name
    except OSError:
        return ""


def folder_of(pid: int) -> Path | None:
    """The folder that the program in front of a terminal is in (Linux)."""
    try:
        return Path(os.readlink(f"/proc/{front(pid)}/cwd"))
    except OSError:
        return None


@dataclass
class Told:
    """A coding agent's session that said where it is, through `librewispr hook`."""
    folder: Path
    terminal: str
    at: float
    names: "Project | None" = None  # of a session on another computer

    def used(self) -> float:
        """When something last happened there. Agents ask terminals to say when they come to the front, which counts as input too."""
        try:
            return max(self.at, os.stat(self.terminal).st_atime) if self.terminal else self.at
        except OSError:
            return self.at


_told: dict[str, Told] = {}


def tell(session: str, folder: str, terminal: str = "", names: dict | None = None, ended: bool = False) -> None:
    if ended or not folder:
        _told.pop(session, None)
        return
    there = Project(files={str(k): dict(v) for k, v in names["files"].items()}, names=dict(names["names"]), folder=str(names["folder"])) if names else None
    _told[session] = Told(Path(folder), terminal if terminal.startswith("/dev/") else "", time.time(), there)
    for old in sorted(_told, key=lambda s: _told[s].at)[:-50]:
        del _told[old]


def of_session(remote: bool = False) -> Project | None:
    """The project of the session that was used last: for desktops that don't say which folder the window in front is in."""
    now = [t for t in _told.values() if time.time() - t.used() < 12 * 3600 and (t.names or not remote and (not t.terminal or os.path.exists(t.terminal)))]
    if not now:
        return None
    last = max(now, key=Told.used)
    return last.names or of_folder(last.folder)


def names(folder: str) -> dict:
    """What `fix` needs, for a LibreWispr on another computer. Names of files, functions and classes, never what is in them."""
    p = of_folder(Path(folder)) or Project()
    return {"files": p.files, "names": p.names, "folder": p.folder}


def _top(folder: Path) -> Path | None:
    """The folder that holds .git, if any."""
    return next((p for p in (folder, *folder.parents) if (p / ".git").exists()), None)


def _git(folder: Path, *what: str) -> subprocess.CompletedProcess:
    """The folder may come out of an archive from anywhere, with settings of its own that name programs: one that knows which files have changed, and one that fetches a file that is
    missing. Git would start them, so it's told to do without the first and to fetch nothing. tests/test_project.py has the settings that were tried."""
    return subprocess.run(["git", "-C", str(folder), "-c", "core.fsmonitor=false", *what], capture_output=True, encoding="utf-8", errors="replace", timeout=1,
                          env={**os.environ, "GIT_ALLOW_PROTOCOL": "none", "GIT_NO_LAZY_FETCH": "1"})


def _files(folder: Path) -> tuple[str, list[str]]:
    """The top of the project, and its files as they are called from there. What .gitignore names is left out. Without Git, only the files that lie right in this folder."""
    try:
        r = _git(folder, "ls-files", "--cached", "--others", "--exclude-standard", "-z", "--full-name", ":/")
        top = _git(folder, "rev-parse", "--show-toplevel").stdout.strip()
        if r.returncode == 0 and top:
            return top, r.stdout.removesuffix("\0").split("\0") if r.stdout else []
    except (OSError, subprocess.TimeoutExpired):
        pass
    if folder in (Path.home(), Path("/")):  # not a project
        return str(folder), []
    try:
        with os.scandir(folder) as there:
            return str(folder), [f.name for f in islice((f for f in there if f.is_file() and not f.name.startswith(".")), 500)]
    except OSError:
        return str(folder), []


# How the ends of file names are said, or misheard.
_ENDS = {"py": "py|p y|pie|pi|pai", "js": "js|j s|jay ?ess", "ts": "ts|t s", "tsx": "tsx|t s x", "jsx": "jsx|j s x", "md": "md|m d", "rs": "rs|r s", "go": "go", "qml": "qml|q m l",
         "yml": "yml|y m l|yaml|iml|y ml|wml", "yaml": "yaml|yammel", "json": "json|jason|j son", "toml": "toml|tom l|tomal|tommel", "sh": "sh|s h", "css": "css|c s s", "html": "html|h t m l",
         "txt": "txt|t x t|text", "c": "c|see", "h": "h|aitch", "cpp": "cpp|c p p|c plus plus", "java": "java", "kt": "kt|k t", "rb": "rb|r b", "php": "php|p h p", "sql": "sql|s q l|sequel",
         "lock": "lock", "env": "env|e n v", "cfg": "cfg|c f g|config", "conf": "conf", "ini": "ini|i n i", "spec": "spec", "vue": "vue|view", "svelte": "svelte", "swift": "swift", "lua": "lua"}
_WORDS = {"go", "c", "h", "java", "lock", "spec", "swift"}  # endings that begin a sentence just as well: "Restart the server. Go ahead."
_CUE = r"function|method|class|variable|component|struct|type|interface|hook|module|test|constant"


def _letters(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _parts(name: str) -> list[str]:
    return re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name).replace("_", " ").split()


# "The type is valid" and "add to cart" are ordinary, and "is_valid" and "addToCart" are in every other project. With these it takes more than a word like "type" before it.
_LITTLE = set("is are was were be has have had can could will would should does do did to in on at of for with from by as and or if it that this not".split())


@lru_cache(maxsize=200)
def _ending(end: str) -> tuple[re.Pattern, re.Pattern]:
    """What finds file names with this ending: its end alone, to be quick, and with up to four words before it. "engine dot pie", "engine.pi", "engine. py", but not "Check the notes. Text is small"."""
    real, heard = re.escape(end), _ENDS.get(end, re.escape(end))
    dot = rf"(?: dot (?:{heard})|\.(?:{real}|(?-i:{heard}))" + ("" if end in _WORDS else rf"|(?-i:\. {real})") + r")\b"
    return re.compile(dot, re.I), re.compile(rf"((?:[\w'-]+ ){{0,3}}[\w'-]+){dot}", re.I)


# --- tagging a file -----------------------------------------------------------------------------------------
# Agents read a file that is named with an @: "@src/index.ts". It's said as "tag index dot ts", or "at index dot ts" where "at" can't be an ordinary one.

_NAME = r"(?:\.{0,2}/)?(?:[\w.-]+(?: ?/ ?| slash )|(?:[\w-]+ ){2}slash )*\.?[\w-]+(?:\.[\w-]+)*\.[A-Za-z]\w{0,7}(?![\w/])(?!\.\w)"
_TAG = re.compile(rf"(?<![^\s(\"'])(?P<cue>(?:tag[,:]?|at[ -]mention|at sign|at)(?= )|@) ?(?P<the>the )?(?:file (?:called |named )?)?(?P<name>{_NAME})(?P<file> file\b)?", re.I)
_MORE = re.compile(rf"(?P<link>,? and |, )(?P<name>{_NAME})", re.I)
_BARE = re.compile(r"(?<![^\s(\"'])tag (?:the )?(?P<name>(?:docker|make|just|proc|gem|rake|vagrant|jenkins|container) ?file)\b(?! \w+ file\b)", re.I)
_STEM = re.compile(r"(?<![^\s(\"'])tag the (?P<name>[\w-]+(?: [\w-]+){0,2}) file\b", re.I)
# "The old tag index.ts" is one, and so is a "git tag". And whoever says "tag index.ts as done" means just that, unless something else is done with it: "compare tag index.ts with ..."
_A_TAG = re.compile(r"\b(?:(?:an?|the|this|that|these|those|each|every|any|no|which|what|its?|my|your|our|their)(?: (?!in\b|at\b|to\b|with\b)[\w-]+)?|git|html|xml|docker|image|version|release|script|style|meta|price|name|dog|skin|to|of)$", re.I)
_LABELS = re.compile(r"(?:^|[.!?:;,\n]|\b(?:please|and|then|you|just|also|so|now|we|i))$", re.I)
_BEGINS = re.compile(r"(?:^|[.!?:\n])\s*$")  # after a comma it's mostly an ordinary one: "it stops twice, at main.py and at the end"
_LEAD = r"(?:^|[.!?:;,\n]\s*|\b(?:please|then|and|to|now|also|just|let's|first|next|finally|so|okay|ok|(?:can|could|would|will|should) (?:you|we|i))\s+)"
_TAKES = re.compile(rf"(?:\b(?:in|to|from|with|of|for|into|about|at)|{_LEAD}(?:open|read|fix|edit|update|refactor|review|explain|compare|rename|delete|remove|import|follow|debug|simplify|rewrite|revert|include))$", re.I)
_WHERE = re.compile(r"[\s,]*(?:lines?|\d+|around|near|there(?:'s)?|we(?:'\w+)?|you(?:'\w+)?|it(?:'s)?|i(?:'\w+)?|he|she|they(?:'\w+)?|the|this|that|these|those|our|your|my|an?|nothing|something|somebody|everything)\b", re.I)  # "At main.py we call it twice"
_ALSO = {"source": "src", "sources": "src", "documentation": "docs", "doc": "docs", "library": "lib"}  # how folders are said


def _plain(s: str) -> str:
    return re.sub(r"[\W_]+", "", s.lower())


def _said(name: str) -> str:
    """A file by its letters, and its ending: "User-Card.tsx" and "usercard.tsx" are said the same."""
    stem, dot, end = name.rpartition(".")
    return f"{_plain(stem)}.{end.lower()}" if dot and stem else _plain(name)


@dataclass
class Project:
    files: dict[str, dict[str, str]] = field(default_factory=dict)  # ending -> {letters of the stem: file name}
    folder: str = ""  # the top of the project
    names: dict[str, str] = field(default_factory=dict)  # letters of an identifier with several words -> the identifier
    here: str = ""  # the folder that the agent is in, and what `paths` are counted from
    paths: dict[str, list[str]] = field(default_factory=dict)  # how a file is said -> where such files are
    tags: bool = False  # whoever gets the text knows what @index.ts is
    _heard: dict[str, tuple[Sounds, dict[str, str]]] = field(default_factory=dict, repr=False, compare=False)  # ending -> how the files sound

    def fix(self, said: str) -> str:
        """Spoken file names and identifiers, written the way the project writes them. Strict, because everyday words are everywhere in code."""
        for end in self.files if "." in said or " dot " in said.lower() else ():
            there, whole = _ending(end)
            if there.search(said):
                said = whole.sub(lambda m: self._file(m, end), said)
        if self.names:
            said = re.sub(rf"\b({_CUE}) (called |named )?((?:[\w'-]+ ){{0,3}}[\w'-]+)", lambda m: self._after(m), said, flags=re.I)
            said = re.sub(rf"((?:[\w'-]+ ){{1,4}})({_CUE})\b", lambda m: self._before(m), said, flags=re.I)
            said = self._long(said)
        return said

    def tag(self, said: str) -> str:
        """"Look at tag index.ts" -> "Look at @src/index.ts", if there is exactly one file that this can be. Otherwise the words stay as they are."""
        if not self.tags or not self.paths:
            return said
        out, done, last = [], 0, ("", -1)  # the cue of the tag before, and where it ended

        def put(m: re.Match, start: int, end: int, path: str) -> None:
            nonlocal done
            out.extend((said[done:start], "@", path))
            done = end
        for m in sorted([*_TAG.finditer(said), *_BARE.finditer(said), *_STEM.finditer(said)], key=lambda m: m.start()):
            if m.start() < done:
                continue
            cue, before, after = (m.groupdict().get("cue") or "tag").lower().rstrip(",:"), said[:m.start()].rstrip(), said[m.end():]
            if cue == "tag" and (_A_TAG.search(before) or re.match(r" (?:as|with) ", after) and _LABELS.search(before)):
                continue
            if cue == "at" and not (_TAKES.search(before) or _BEGINS.search(said[:m.start()]) and not _WHERE.match(after)
                                    or re.fullmatch(r",?\s+(?:and|or)\s+", said[last[1]:m.start()] if last[1] >= 0 else "") and last[0] != "tag"):
                continue
            path = self._stem(m["name"]) if m.re is _STEM else self._path(m["name"])
            if not path:
                continue
            end = m.end() if m.re is not _TAG or not m["file"] or m["the"] else m.start("file")
            put(m, m.start(), end, path)
            while cue == "tag" and (more := _MORE.match(said, done)) and (path := self._path(more["name"])):  # "tag index.ts and main.ts"
                put(more, more.start("name"), more.end(), path)
            last = cue, done
        return "".join(out) + said[done:]

    def _path(self, name: str) -> str:
        """Where the one file is that can be meant, or nothing. One that lies right here goes before others of that name, because that's all of its path."""
        *folders, name = re.split(r"\s*/\s*| slash ", name.removeprefix("./"))
        above, same, whole, ends = [_plain(f) for f in folders if f], [], [], []

        def usual(way: list[str]) -> list[str]:
            return [_ALSO.get(f, f) for f in way]
        for path in self.paths.get(_said(name), ()):
            there = [_plain(f) if f != ".." else f for f in path.split("/")[:-1]]
            if there == above:
                same.append(path)
            elif usual(there) == usual(above):
                whole.append(path)
            elif not above or usual(there)[-len(above):] == usual(above):
                ends.append(path)
        return self._sure(same or whole or ends)

    def _stem(self, name: str) -> str:
        """The same for "the engine file"."""
        low = _plain(name)
        return self._sure([p for said, paths in self.paths.items() if said.rpartition(".")[0] == low for p in paths]) if low not in _LITTLE else ""

    def _sure(self, found: list[str]) -> str:
        """It has to be there still. A name with a space can't be told from the words after it."""
        there = [p for p in found if os.path.isfile(os.path.join(self.here, p))] if len(found) < 20 else []
        return there[0] if len(there) == 1 and not re.search(r"\s", there[0]) else ""

    def sounds(self, end: str) -> tuple[Sounds, dict[str, str]]:
        """How the files with this ending sound: there may be thousands, so that's worked out once."""
        if end not in self._heard:
            heard: dict[str, str] = {}
            for k, name in sorted(self.files[end].items(), key=lambda f: f[1]):
                if len(k) > 3:
                    heard[sound(k)] = name
            self._heard[end] = Sounds(heard), heard
        return self._heard[end]

    def _file(self, m: re.Match, end: str) -> str:
        words = m[1].split(" ")
        for i in range(len(words)):  # the longest run of words that names a file
            if name := self.files[end].get(_letters("".join(words[i:]))):
                return " ".join([*words[:i], name])
        sounds, names = self.sounds(end)
        said = [sound(" ".join(words[i:])) for i in range(len(words))]
        best = max(((alike(snd, s), i, names[s]) for i, snd in enumerate(said) for s in sounds.like(snd, 0.9, 1 + len(snd) // 3)), default=(0, 0, ""))
        return " ".join([*words[:best[1]], best[2]]) if best[0] >= 0.9 else m[0]

    def _after(self, m: re.Match) -> str:
        words = m[3].split(" ")
        for n in range(len(words), 0, -1):  # one word is enough: only names made of several are listed, and models often join them
            if (name := self.names.get(_letters("".join(words[:n])))) and (m[2] or not _LITTLE & set(map(str.lower, words[:n]))):
                return m[0][:m.start(3) - m.start()] + " ".join([name, *words[n:]])
        return m[0]

    def _before(self, m: re.Match) -> str:
        words = m[1].split()
        for i in range(len(words)):
            if (name := self.names.get(_letters("".join(words[i:])))) and (not _LITTLE & set(map(str.lower, words[i:])) or i and words[i - 1].lower() in ("the", "a", "an", "my", "our", "your")):
                return " ".join([*words[:i], name, m[2]])
        return m[0]

    def _long(self, said: str) -> str:
        """Three words or more in a row that spell an identifier are no accident."""
        words = list(re.finditer(r"[\w']+", said))
        out, at, i = [], 0, 0
        while i < len(words):
            for n in (6, 5, 4, 3):
                if i + n <= len(words) and said[words[i].start():words[i + n - 1].end()].count(" ") == n - 1:
                    if (name := self.names.get(_letters("".join(w.group() for w in words[i:i + n])))) and not _LITTLE & {w.group().lower() for w in words[i:i + n]}:
                        out += [said[at:words[i].start()], name]
                        at, i = words[i + n - 1].end(), i + n - 1
                        break
            i += 1
        return "".join(out) + said[at:]


def _from(way: str, path: str) -> str:
    """A file, seen from a folder that lies `way` below the top."""
    if way == ".":
        return path
    if path.startswith(way + "/"):
        return path[len(way) + 1:]
    return posixpath.relpath(path, way)


@lru_cache(maxsize=8)
def _read(folder: Path, _minute: int) -> Project:
    end, project = time.monotonic() + 0.8, Project()
    top, listed = _files(folder)
    files = [Path(top, f) for f in listed[:6000]]
    project.folder = str(_top(folder) or folder)
    project.here = str(folder)
    if len(listed) <= MANY:
        way = os.path.relpath(folder.resolve(), Path(top).resolve()).replace(os.sep, "/")  # from the top to here
        for f in listed:
            project.paths.setdefault(_said(f.rpartition("/")[2]), []).append(_from(way, f))
    counts: Counter = Counter(f.name for f in files)
    for f in sorted(files, key=lambda f: (counts[f.name], len(f.parts))):
        stem, dot, ending = f.name.rpartition(".")
        if dot and stem and ending.lower() in _ENDS and _letters(stem) and f.name.isprintable():  # a line break in a name would be typed as one
            project.files.setdefault(ending.lower(), {}).setdefault(_letters(stem), f.name)
    for ending in project.files:
        project.sounds(ending)
    changed = []
    for f in files:
        if f.suffix in _CODE:
            try:
                s = f.stat()
                if s.st_size < 400_000:
                    changed.append((s.st_mtime, f))
            except OSError:
                pass
    for _, f in sorted(changed, reverse=True)[:80]:
        if time.monotonic() > end:
            break
        try:
            found = _DEFINED.findall(f.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
        for n in found:
            if len(_parts(n)) > 1:
                project.names.setdefault(_letters(n), n)
    return project


def of_folder(folder: Path) -> Project | None:
    try:
        return _read(Path(folder), int(time.time() // 60))
    except Exception:
        return None


def of_terminal(pid: int, told: bool = False) -> Project | None:
    """The project open in the terminal with this process id. `told`: agents may say it instead, where the process doesn't."""
    try:
        here = front(pid) if pid else 0
        if not here:
            return of_session() if told else None
        program = Path(f"/proc/{here}/comm").read_text().strip()
        if program in ("ssh", "mosh-client", "et"):
            return of_session(remote=True)
        if program in ("tmux: client", "herdr", "zellij", "screen") and (found := of_session()):  # what they show runs elsewhere
            return found
        return _read(Path(os.readlink(f"/proc/{here}/cwd")), int(time.time() // 60))
    except Exception:  # only ever a bonus: it must never get in the way of a dictation
        return None
