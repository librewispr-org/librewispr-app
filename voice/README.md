# LibreWispr voice server

Runs the speech, clean-up and notes models of [LibreWispr](https://github.com/librewispr-org/librewispr-app) on a computer with a strong graphics card, for the other computers in the house. It has no window. **[How to set it up](../docs/voice-server.md)**

## How it is made

It is one static program without anything around it. It doesn't run models itself: it looks after [llama.cpp](https://github.com/ggml-org/llama.cpp), which does, and stands at the door.

1. **It looks for a graphics card** and fetches the build of llama.cpp for it: CUDA for NVIDIA, Vulkan for AMD and Intel, or the one for the processor. If one doesn't start, or mishears the test sentence, the next one is tried.
2. **It picks the models** by the memory of the card. All files are listed in `models.go` with their checksums. An interrupted download goes on where it stopped.
3. **It keeps them in memory,** each in a process of its own that only this program can talk to, warms them up, and starts them again if one stops.
4. **It answers** on one port, with the interface that OpenAI made common (`/v1/audio/transcriptions`, `/v1/chat/completions`, `/v1/models`). Everybody needs the key. LibreWispr uses an encrypted connection: the link that is pasted into it contains the fingerprint of the server's own certificate, so no domain is needed.
5. **It forgets.** Sound and text are only ever in memory. Nothing that is said, and nobody who asked, is written to a file or a log.

| File | |
| --- | --- |
| `main.go` | The commands and settings, and the start |
| `models.go` | The models, which card gets which, and the builds of the engine |
| `fetch.go` | Downloads |
| `engine.go` | Finds the card, and runs the engine |
| `sound.go` | Reads recordings, and cuts long ones at quiet places |
| `api.go` | What it answers |
| `door.go` | The key, the certificate and the address |
| `system.go` | Users, folders, and the service |

**One program with the sync server, later.** Both are written in Go, have the same commands and settings, and answer under different paths. This folder is a package with one entrance, `voice.Main`, so that `librewispr-server voice` could call it.

`go build ./cmd/librewispr-voice` builds it. It needs nothing but Go's own library. `go test ./...` tests it with a stand-in for the engine, and `../tests/test_voice_server.py` with LibreWispr itself.

## Licence

This folder is under the [GNU Affero General Public License](LICENSE), version 3 or later, like the sync server. The rest of the repository is under the GNU GPL, version 3 or later.
