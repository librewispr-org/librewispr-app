# LibreWispr server

Keeps [LibreWispr](https://github.com/librewispr-org/librewispr-app) the same on all of a person's devices, without being able to read any of it. The devices seal everything before they send it. The server stores sealed envelopes, public keys and counters, and nothing else.

**[How to run it](../docs/self-hosting.md)** · [How the protocol works](../docs/sync-protocol.md) · New, and not audited by anybody outside the project

| File | |
| --- | --- |
| `wire.go` | The exact form of everything that a device sends, checked before anything else sees it |
| `api.go` | What the server answers |
| `store.go` | The tables: everything it keeps |
| `limits.go` | How often anybody may ask, how it knows its own logins again, and the rooms where two devices meet |
| `main.go` | The commands and settings |
| `web.go` | Listening, certificates for HTTPS, and what it prints when it starts |
| `system.go`, `service.go` | Whose files it writes, and how it becomes a service |
| `vectors_test.go` | The cryptography of the app, worked out a second time without libsodium, and what `wire.go` takes and refuses |

## Building it

With [Go](https://go.dev/dl) 1.27 or later, in this folder:

```sh
CGO_ENABLED=0 go build -trimpath -buildvcs=false -ldflags "-s -w -X main.version=0.10.0" -o librewispr-server .
```

It becomes one file that needs nothing else. With the same version of Go, anybody gets exactly the file that is in the release for that version. `sha256sum` shows whether that is so.

`go test .` runs the tests of this folder. Those with real devices are in [`../tests`](../tests): `uv run pytest tests/test_server_program.py tests/test_sync_server.py tests/test_sync_over.py`.

## Licence

This folder is under the [GNU Affero General Public License](LICENSE), version 3 or later. **The rest of the repository is under the GNU GPL**, version 3 or later. In short: if you run a changed version of this server for others, you have to offer them its source.
