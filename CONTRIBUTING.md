# Contributing

```sh
uv sync
uv run pytest -n auto    # everything: a few minutes. One file, such as tests/test_learn.py, takes seconds
uv run sotto             # SOTTO_DEBUG=1 prints state changes and timings, never what you said
```

## Where things are

| | |
| --- | --- |
| `sotto/engine.py` | Key to microphone to text to paste |
| `sotto/desktop/` | One file per operating system: the key, the focused app, pasting |
| `sotto/client.py`, `localstt.py`, `cohere.py` | Speech and clean-up, local or remote |
| `sotto/computer.py`, `best.py` | What this computer has, how long the models take on it, and which ones are best for it. See [docs/models.md](docs/models.md) |
| `sotto/text.py` | The clean-up prompt, and the checks on what comes back |
| `sotto/learn.py` | Learning and correcting personal words |
| `sotto/tries.py` | The first tries: what was said, how fast, and which open programs to go on with |
| `sotto/replay.py` | The sound of dictations, if somebody wants it kept: playing it, recognizing it again, and deleting it in time |
| `sotto/tally.py` | The numbers behind the one on Home, from the history that is there |
| `sotto/teach.py` | Your own words, typed once and said once: what was heard for each of them |
| `sotto/notes.py` | Long recordings |
| `sotto/capture.py`, `outline.py`, `pick.py` | Taking notes of a window: which one, the outline around it, and pointing at it |
| `sotto/playing/` | One file per operating system: the sound of one app, or of the computer |
| `sotto/shared.py`, `slides.py` | Finding the slide in a window, and telling slides apart |
| `sotto/sheet.py`, `rich.py` | The finished notes as a page, and as HTML for the clipboard. And a mail that somebody has marked as Markdown. `rich.py` also has formatted snippets: what counts as a sign, and what each program gets |
| `sotto/signs.py`, `ours.py` | The box in which formatted text is written, and dictating into the boxes of LibreWispr's own window, without keys and without the clipboard |
| `sotto/rewrites.py`, `redo.py` | Rewriting marked text: the list at the pill and the card afterwards, and what the model is asked and has to get right |
| `sotto/memory.py`, `recall.py`, `asking.py`, `ask.py` | Asking what was said: finding, answering, in the window, in the terminal |
| `sotto/hooks.py`, `cards.py`, `consent.py`, `route.py` | Coding agents: what they ask, the cards, what a spoken yes may allow, and which terminal they're in |
| `sotto/sealed.py`, `items.py`, `kept.py`, `sync.py`, `devices.py` | Sync: the cryptography and the form of everything that is sent, what syncs and how changes merge, where it's kept, the network, and the Devices section. See [the protocol](docs/sync-protocol.md) |
| `sotto/updates.py` | Asking GitHub for a newer version, once a day and only after a yes, and the card with the button |
| `sotto/release.py`, `replace.py` | Whether a file is from the project, and putting it in the place of the running version, for each way of having installed it |
| `sotto/faults.py` | What keeps somebody from dictating although nothing is broken, such as a muted microphone or a permission, and the message with the way out |
| `sotto/report.py`, `debug.py` | What somebody can send us when something doesn't work, and the last states and timings for it |
| `sotto/app.py`, `sotto/ui/` | Windows, tray and QML |
| `sotto/connect/` | `librewispr connect`: one small file for each coding agent, see [docs/connect.md](docs/connect.md) |
| `server/` | The [sync server](docs/self-hosting.md), written in Go. Its licence is the AGPL, not the GPL. `cd server && go test ./...` |
| `voice/` | The [voice server](docs/voice-server.md), written in Go. Its licence is the AGPL too. `cd voice && go test ./...` |
| `packaging/` | Installers, built by `.github/workflows/build.yml` |

## Before you open a pull request

- **Changed the prompt or `text.py`?** Run `uv run python evals/cleanup.py -v` with your own model and include the score. `evals/style.py` checks the samples on the Style page.
- **Changed `redo.py`, or how texts are edited?** Put the answer that got through, or the good one that was refused, into `tests/test_redo.py`. `uv run python evals/editing.py -v` tries your model. Read the answers, because the patterns miss what only a reader notices.
  `tests/tools/quiet.sh tests/tools/nested.sh .venv/bin/python tests/tools/rewrites.py` marks and rewrites text in real programs on a hidden display.
- **Changed `learn.py`?** Add the sentence that went wrong to `tests/test_learn.py`, and one that must stay untouched.
- **Changed `memory.py` or `recall.py`?** `uv run python evals/memory.py find` asks a made-up half year without a model, in a second. Run `builtin` for the answers, and include both results. `tests/tools/memory.py` asks out loud, on a hidden display.
- **Changed anything about sync?** `sealed.py`, `server/wire.go`, `docs/sync-protocol.md` and `docs/sync-vectors.json` have to say the same, and apps in other languages depend on them. `SOTTO_SEEDS=200 uv run pytest tests/test_sync_random.py tests/test_sync_thief.py` tries many more orders of events than the usual run,
  `SOTTO_KILL=all` with `tests/test_sync_killed.py` every point at which LibreWispr can be killed, and `SOTTO_MINUTES=10` with `tests/test_sync_thief.py` a device that sends rubbish for that long.
  The tests of sync build the real server, so they need [Go](https://go.dev/dl). Without it they are left out, except in CI, where they fail.
- **Something new that syncs?** `tests/test_nothing_readable.py` puts an unmistakable word into every kind of item and looks for it in the traffic and on the server. It fails until it knows the new one.
- **Changed `server/` or the guide for self-hosting?** `go test .` in that folder, and `tests/tools/selfhost.sh FOLDER`, which runs every command of the guide in containers: the certificate, the proxies, the service, and the file on four distributions.
- **Changed `engine.py` or `desktop/`?** `tests/tools/platform_e2e.py` presses real keys and pastes into a real window. Its own boxes are widgets, because the words go into LibreWispr's window without a paste. It takes over the keyboard for 20 seconds.
  On Linux, `tests/tools/nested.sh` runs it on a hidden display instead. CI runs it on all three systems.
- **Changed capture or `playing/`?** On Linux, `tests/tools/quiet.sh tests/tools/nested.sh .venv/bin/python tests/tools/capture.py MODELS_FOLDER` plays a film in a window on a hidden display with a
  sound system of its own, and checks the outline, the sound and the notes. `tests/tools/quiet.sh tests/tools/nested.sh .venv/bin/python tests/tools/tabs.py CHROME` clicks on another tab and on the next video in a real browser, and checks which pictures are kept. `tests/tools/hearing.py` checks that only the captured app is heard, and CI runs it on all three systems.
- **Changed how a dictation is played?** `tests/tools/quiet.sh .venv/bin/python tests/tools/replay.py` plays one and listens to what comes out, on a sound system of its own. CI runs it on all three systems.
- **Changed `consent.py`?** Add the command that must stay forbidden to `tests/test_consent.py` first. `tests/tools/answers.py` tries cards and "say who" for real, with stand-in agents, on a hidden display.
- **Changed the pill?** `tests/tools/nested.sh .venv/bin/python tests/tools/pill.py` points at it, clicks around it, drags it to every edge and measures how fast it answers. Where it goes is in `sotto/spot.py`.
- **Changed the first run?** `tests/tools/firstrun.py` goes through it, from an empty computer to the first dictation into another program. `platform_e2e.py` does the part after the download on all three systems. `tests/tools/shots.py` has a picture of each step.
- **Changed anything for Wayland?** `tests/tools/wayland/run.sh MODELS_FOLDER kde gnome sway` goes through a first dictation on each desktop, system dialogs included, in a Docker container. `SOTTO_SHOTS=folder` keeps the
  pictures. The models folder is LibreWispr's own, with Parakeet small in it.
- **Changed what a formatted snippet becomes?** `tests/tools/nested.sh tests/tools/quiet.sh .venv/bin/python tests/tools/formatted.py BROWSER…` dictates one into text boxes, a terminal, LibreOffice and the browsers you name, and looks at what arrived. CI does it on all three systems.
- **Changed anything about updates?** `release.py` decides what gets installed on other people's computers: add the way in to `tests/test_release.py` first. `uv sync --group build` and `tests/tools/update.py build FOLDER` make
  real installers of three made-up versions, and `tests/tools/nested.sh .venv/bin/python tests/tools/update.py run FOLDER appimage` updates from one to the next on a hidden display, with a stand-in for GitHub. CI does the same on Windows and macOS, and
  with the `.deb`.
- **Changed how the app looks?** `tests/tools/shots.py` renders every page in light and dark, at the widths you give it. `tests/tools/pictures.sh` makes the pictures in the README again, from the real app.
- **A new setting, or a new line for `log()`?** Both can end up in a report that somebody publishes. `tests/test_report.py` puts an unmistakable word into every place where something personal can be, and fails if one comes out.
- Never log or store what someone says, types or has on their clipboard, outside the history they can see and delete.

## Releasing

1. Change the version in `sotto/__init__.py`, update `docs/release-notes.md`, and push a tag such as `v0.2.0`. What stands there about this version becomes the page of the release. `packaging/notes.py` puts the names of the files in, so don't write them down. CI builds and tests every installer and prepares a draft release. It refuses that, and says so within a minute, if the [update key](#the-update-key) or the [certificate for macOS](#the-certificate-for-macos) is missing, or if the tag isn't the version. A version that is meant to go out without the certificate has its number in `AD_HOC` in `packaging/sign.py`.
2. Sign it, on your own computer, with the version in place of 0.2.0:

   ```sh
   gh release download v0.2.0 -D /tmp/release
   uv run python packaging/sign.py sign /path/to/update.key /tmp/release
   gh release upload v0.2.0 /tmp/release/SHA256SUMS.txt.sig
   ```

   The script compares every file with the list before it asks for the passphrase. It can't know whether the files are good. So check that they come from the CI run of the tag you've just pushed, and that nobody else has changed the draft.
3. Publish the draft. LibreWispr finds it within a day. Without the signature it still says that there is a new version, but only with a link to the download page.

### The update key

LibreWispr installs a new version by itself only if the release's `SHA256SUMS.txt` is signed with the project's update key. Whoever has the private half can put any program on every computer that runs LibreWispr. So:

- **Never** put it in this or any other repository, on GitHub in any form (also not in its secrets), in a chat, or in a cloud folder that isn't encrypted. CI doesn't have it and doesn't need it: that is what protects people if somebody gets into the account on GitHub.
- Keep it on a USB stick or in a password manager, and a second copy somewhere else. Its passphrase belongs in another place.

To make it, once:

```sh
uv run python packaging/sign.py key /path/to/update.key
```

The script asks for a passphrase and prints the public half. Put that into `KEY` in `sotto/release.py`. It's empty until then, and while it is, LibreWispr installs nothing by itself. The first version that has it is the first one that can update itself.

If the private key is lost, make another one. Everybody then has to get one version from the download page, and after that updates work again. If somebody else may have it, do the same at once, take the releases that you didn't sign off the page, and
tell people: versions with the old key go on trusting it. `tests/releases.py` has a key for the tests that everybody can read. It must never get into `KEY`, and a test makes sure of that.

### The certificate for macOS

macOS takes each version of LibreWispr for another app, so everybody has to allow it anew after an update. It doesn't if all versions are signed with the same certificate. One that the project makes for itself is enough, and costs nothing. To make it, once:

```sh
packaging/certificate.sh /path/to/a/folder
```

Then run the two lines that it prints. From the next build on, everything is signed with it. Without the two secrets the build is as before, but [no release is made](#releasing). People have to allow the first version that has it once more, and none after that.

- The folder is the only copy, because GitHub never shows a secret again. Keep it where the update key is. If it's lost or made anew, everybody has to allow LibreWispr once more. It's valid for 20 years.
- Only the step that signs gets the two secrets. Pull requests and forks never do, and nothing prints them. Keep it that way: everybody can read the logs.
- Unlike the update key, it's on GitHub, because the build needs it. Whoever gets hold of it can make an app that macOS takes for LibreWispr, but can't put it on anybody's computer: that needs the update key.
- The warning at the first start stays. Only a paid Apple developer account takes that away. With one, name its certificate in `MACOS_IDENTITY`. Then everybody has to allow LibreWispr once more.

The update job in CI makes a certificate for itself, signs two versions with it, and checks that macOS takes them for the same app. There is no certificate for Windows yet.
