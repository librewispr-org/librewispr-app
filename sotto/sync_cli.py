"""`librewispr sync`: the same as Settings > Devices, for the terminal. It asks the running app, which does the work."""
from __future__ import annotations

import shlex
import sys
import time
import unicodedata

from .agent import NotRunning, ask

USAGE = """usage: librewispr sync [command]

  (nothing)                          how it stands: devices, what syncs, last time
  setup LINK                         start, with the invitation from your server. Or: setup ADDRESS INVITATION
  connect [--type]                   let another device in. Shows a QR code and a link, or with --type a short code
  join                               join your other devices. It asks for the link that "connect" shows there. Or: join ADDRESS CODE
  recover ADDRESS                    get back in with the 12 words. It asks for them
  history on|off, recordings on|off  sync these too. Each device has its own switch
  now                                sync right away
  startover [INVITATION] [--anyway]  a device was lost or stolen: leave everybody behind, with new keys, and join your other devices again.
                                     It needs an invitation only if the server asks for one. --anyway: also if not everything could be fetched
  joined                             all of them have joined again, so delete the old account on the server
  differences [use N | leave]        what was different on this device when it joined: show it, use number N, or leave the rest as it is
  deleted [back N | forget]          what your other devices have deleted in the last 30 days, by day: show it, bring back number N, or delete all of it here for good
  words                              make new 12 words. The old ones stop working
  address ADDRESS                    the server has moved
  stop [--delete]                    stop on this device. With --delete, everything on the server goes too

Add --name NAME to setup, join or recover to call this device something else than the computer's name.
Sync is new and hasn't been independently audited. More: https://github.com/librewispr-org/librewispr-app/blob/main/docs/sync.md
"""


class Failed(Exception):
    pass


def _plain(x):
    """Without anything that would move the cursor or change the order of letters: names and messages may come from another device, or from the server."""
    if isinstance(x, str):
        return "".join(c if unicodedata.category(c) not in ("Cc", "Cf", "Zl", "Zp") else " " * (c in "\n\t") for c in x)
    return {k: _plain(v) for k, v in x.items()} if isinstance(x, dict) else [_plain(v) for v in x] if isinstance(x, list) else x


def _do(act: str = "", **more) -> dict:
    """Asks for something, waits until it's done, and returns how things are then."""
    got = _plain(ask({"do": "sync", "act": act, **more}))
    state = got.get("sync") or {"refused": got.get("error", "LibreWispr didn't answer")}
    if state.get("refused"):
        raise Failed(state["refused"])
    while state["busy"]:
        time.sleep(0.2)
        state = _plain(ask({"do": "sync"}).get("sync")) or state
    if state["error"] and act:
        raise Failed(state["error"])
    return state


def _yes(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _show_words(state: dict) -> bool:
    """Returns whether they are on paper now."""
    words = state["words"].split()
    print("\nWrite these 12 words down, on paper:\n")
    for row in range(0, 12, 4):
        print("   " + "".join(f"{n + 1:3}. {words[n]:<10}" for n in range(row, row + 4)))
    print("\nThey're the only way back if you lose all your devices, and they give access to everything, so keep them somewhere safe.\nThey won't be shown again. Nobody can reset them for you.\n" + "Until you say that you have them, the old ones work.\n" * (state["replaces"] and not state["unwritten"]))
    while not (sure := _yes("Have you written them down?")) and sys.stdin.isatty():
        pass
    _do("written" if sure else "keep")
    return sure


def _meet(state: dict) -> None:
    """Both sides: wait for the other device, compare the numbers, wait until it's in."""
    try:
        while state["stage"] == "waiting":
            time.sleep(0.5)
            state = _do()
            if state["error"]:
                raise Failed(state["error"])
        if state["stage"] != "check":
            raise Failed(state["error"] or "It was stopped")
        print(f"\nBoth devices should show this number now:\n\n   {state['number']}\n")
        if not _yes("Does the other one show the same?"):
            _do("no")
            raise Failed("Stopped. If the numbers were different, someone may be in between. Don't try again on this network until you know why")
        state = _do("yes")
        print("Now say yes on the other device too, if you haven't.")
        while state["stage"]:
            time.sleep(0.5)
            state = _do()
        if state["error"]:
            raise Failed(state["error"])
    except KeyboardInterrupt:
        _do("no")
        raise


LOST = {"ended": "This account has ended, because one of your devices has started over or deleted it. If it has started over, join it again: `librewispr sync join`. If none of yours did that, start over here: `librewispr sync startover`",
        "unknown": "The server doesn't know this computer any more. Join another of your devices, or start over here: `librewispr sync startover`",
        "old": "Since version 0.10, sync works in a new way, and this account from before can't be used any more. Start over on one of your computers with `librewispr sync startover`, and join the others to it with `librewispr sync join`"}


def _status(s: dict) -> None:
    if s["lost"]:
        print(f"{LOST[s['lost']]}. What's on this computer stays")
        return
    if not s["on"]:
        print(s["error"] or "Sync is off on this device. `librewispr sync help` shows how to start")
        return
    print(f"Syncing with {s['server']}" + (f", last time {s['last']}" if s["last"] else ""))
    print(f"History: {'on' if s['history'] else 'off'}. Recordings: {'on' if s['recordings'] else 'off'}. Words, snippets and styles always sync\n")
    for d in s["devices"]:
        print(f"  {d['name']}" + (" (this one)" if d["here"] else f", last synced {d['seen']}"))
    print("\nIf somebody else may have one of these, leave it behind: `librewispr sync startover`")
    if s["unwritten"]:
        print("\n" + ("The server went back to a backup, and with it your earlier 12 words count again. Whoever has that paper can read everything, and the one that you have now opens nothing" if s["back"] else
                       "You haven't written down your 12 words yet. Without them, nobody can get your things back if you lose your devices") + ". `librewispr sync words` shows you new ones")
    if s["before"]:
        print("\nYour other devices have to join again: `librewispr sync connect`. When all are in, `librewispr sync joined` deletes the old account. The server does it by itself after 30 days")
    if s["aside"]:
        print("\n" + ("Another of your devices has deleted a lot at once. " if s["lot"] else "") + "What your other devices have deleted stays on this computer for up to 30 days, out of your lists: `librewispr sync deleted` shows how much, and brings it back")
    if s["differ"]:
        print(f"\n{len(s['differ'])} thing{'s' * (len(s['differ']) != 1)} differed when this device joined: `librewispr sync differences`")
    for n in s["notices"]:
        print(f"\nNote: {n}")
    if s["notices"] and sys.stdout.isatty():
        _do("noticed")
    if s["error"]:
        print(f"\n{s['error']}", file=sys.stderr)


def command(args: list[str]) -> int:
    args, name = list(args), ""
    if "--name" in args[:-1]:
        at = args.index("--name")
        name = args[at + 1]
        del args[at:at + 2]
    cmd, rest = (args[0], args[1:]) if args else ("", [])
    try:
        if not cmd:
            _status(_do())
        elif cmd == "setup" and len(rest) in (1, 2):
            _show_words(_do("setup", address=rest[0], code=rest[-1], name=name))
            print("Sync is on. Run `librewispr sync connect` to add another device")
        elif cmd == "connect" and rest in ([], ["--type"]):
            s = _do("connect", typed=bool(rest))
            if s["link"]:
                import segno
                segno.make(s["link"], error="l").terminal(compact=True)
                print(f"This is for a phone's camera. On another computer, run `librewispr sync join`, and paste this link when it asks:\n\n   {s['link']}\n")
            else:
                print(f"On the other device, run:\n\n   librewispr sync join {shlex.quote(s['server'])} {shlex.quote(s['code'])}\n")
            print("Or open Settings there, find Devices, and choose \"Join my other devices\". Works for 10 minutes.")
            _meet(s)
            print("It's in")
        elif cmd == "join" and len(rest) in (0, 1, 2):
            rest = rest or [input("Paste the link: ").strip()]  # as part of the command, it would be in the shell's history, and in the list of processes
            _meet(_do("join", address=rest[0], code=rest[-1], name=name))
            print("This device is in. Everything arrives in a moment. History and recordings have their own switch: `librewispr sync history on`")
        elif cmd == "recover" and len(rest) == 1:
            _do("recover", address=rest[0], words=input("The 12 words: "), name=name)
            print("You're back in. If somebody else may have one of your devices, start over now: `librewispr sync startover`")
        elif cmd in ("history", "recordings") and rest in (["on"], ["off"]):
            _do(cmd, on=rest == ["on"])
            print(f"{cmd.capitalize()} {'now sync' if cmd == 'recordings' else 'now syncs'} on this device. What you delete here goes from all of them. The others keep it for up to 30 days, out of sight" if rest == ["on"] else
                  "Off. What's already on the server and your other devices stays there")
        elif cmd == "now" and not rest:
            _status(_do("now"))
        elif cmd == "remove" or cmd == "startover" and len([x for x in rest if x != "--anyway"]) < 2:
            anyway, rest = "--anyway" in rest, [x for x in rest if x != "--anyway"]
            if cmd == "remove":  # as it was called until version 0.9
                rest = []
                print("A device is removed by leaving it behind.")
            print("This computer begins a new account with new keys, and everything that is on it goes there.\nAll your other devices are out. You join yours again, one after the other, and nothing on them is lost.\n"
                  "A device that you don't join again is out for good. It gets nothing new and can't change anything here, whoever has it. What is on it already stays on it.\n")
            if not _yes("Start over?"):
                raise Failed("Nothing was changed")
            _show_words(_do("startover", code=rest[0] if rest else "", anyway=anyway))
            print("Done. The old words only open the old account. Now join your other devices again: `librewispr sync connect` here, and `librewispr sync join` there")
        elif cmd == "joined" and not rest:
            _do("joined")
            print("The old account is gone from the server")
        elif cmd == "differences" and (not rest or rest == ["leave"] or len(rest) == 2 and rest[0] == "use" and rest[1].isdecimal()):
            if rest:
                _do("choose", n=int(rest[1]) if len(rest) == 2 else 0, mine=len(rest) == 2)
            for d in (left := _do()["differ"]):
                print(f"{d['n']}. {d['mine']}\n   Your other devices: {d['theirs']}\n" if d["theirs"] else f"{d['n']}. {d['mine']}\n")
            print("Theirs counts. `librewispr sync differences use N` takes the one from here, and `librewispr sync differences leave` gives up what is only here" if left else "Nothing differs any more")
        elif cmd == "deleted" and (rest in ([], ["forget"]) or len(rest) == 2 and rest[0] == "back" and rest[1].isdecimal()):
            all_ = _do()["aside"]
            if rest == ["forget"]:
                if not _yes("Really delete all of it for good?"):
                    raise Failed("Nothing was changed")
                _do("forget")
                print("It's gone from this computer for good")
            elif rest:
                if not 0 < int(rest[1]) <= len(all_):
                    raise Failed("There is no such number. `librewispr sync deleted` shows them")
                _do("back", first=all_[int(rest[1]) - 1]["first"], last=all_[int(rest[1]) - 1]["last"])
                print("It's back, and goes to your other devices as well")
            else:
                for n, d in enumerate(all_, 1):
                    print(f"{n}. {d['day']}: {d['what']}")
                print("\n`librewispr sync deleted back N` brings a day back. Everything goes by itself after 30 days, or now with `librewispr sync deleted forget`" if all_ else "Your other devices haven't deleted anything in the last 30 days")
        elif cmd in ("words", "phrase") and not rest:
            try:
                if not _show_words(_do("phrase")):
                    raise Failed("Nothing was changed")
            except KeyboardInterrupt:
                _do("keep")
                raise
            print("The old words don't work any more")
        elif cmd == "address" and len(rest) == 1:
            print(f"Syncing with {_do('address', address=rest[0])['server']}")
        elif cmd == "stop" and rest in ([], ["--delete"]):
            _do("stop", delete=bool(rest))
            print("Stopped. Everything that's on this device stays here")
        else:
            print(USAGE, file=sys.stdout if cmd in ("help", "--help", "-h") else sys.stderr)
            return 0 if cmd in ("help", "--help", "-h") else 2
        return 0
    except (NotRunning, Failed) as e:
        print(e, file=sys.stderr)
    except (KeyboardInterrupt, EOFError):
        print("Stopped", file=sys.stderr)
        return 130
    return 1
