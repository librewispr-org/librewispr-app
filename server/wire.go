// SPDX-License-Identifier: AGPL-3.0-or-later

package main

// The exact form of everything that a device sends, as in docs/sync-protocol.md. It is checked here and nowhere else, before anything is done with it.
// What isn't so to the last byte is refused as a whole. The same examples are tried here and in the app: docs/sync-vectors.json.

import (
	"bytes"
	"encoding/base64"
	"encoding/binary"
	"strings"
)

const (
	envelopeLeast = 1 + 24 + 512 + 16
	envelopeMost  = 2_100_000
	boxSize       = 24 + 48 + 16
	atOnce        = 500 // items in one request or answer
	noteMost      = 100
	top           = 1 << 52
	noRoom        = 1<<64 - 1
	letters       = "0123456789ABCDEFGHJKMNPQRSTVWXYZ" // of codes, without I, L, O and U, which get misread
)

var strict = base64.RawURLEncoding.Strict()

func b64(raw []byte) string { return strict.EncodeToString(raw) }

// is: exactly this long.
func is(size int) func([]byte) bool { return func(raw []byte) bool { return len(raw) == size } }

func isCode(raw []byte, size int) bool {
	return len(raw) == size && !bytes.ContainsFunc(raw, func(r rune) bool { return !strings.ContainsRune(letters, r) })
}

const signUpSize = 16 + 32 + 32 + boxSize

// isSignUp: account, public key of the device, of the 12 words, their box, and perhaps an invitation.
func isSignUp(raw []byte) bool {
	return len(raw) == signUpSize || len(raw) > signUpSize && isCode(raw[signUpSize:], 20)
}

func isRoom(raw []byte) bool { return isCode(raw, 8) }

// isNote: the code of the room, which of the six notes, and the note.
func isNote(raw []byte) bool {
	return len(raw) >= 9 && len(raw) <= 9+noteMost && isCode(raw[:8], 8) && raw[8] >= 1 && raw[8] <= 6
}

func isItems(raw []byte) bool { return changes(raw) != nil }

type change struct {
	id, envelope []byte
	over         int64 // the number of what this replaces
}

// changes takes the items of a request apart. nil if they aren't as they should be.
func changes(raw []byte) (all []change) {
	for len(raw) > 0 {
		if len(raw) < 28 || len(all) == atOnce {
			return nil
		}
		over, size := binary.BigEndian.Uint64(raw[16:]), int(binary.BigEndian.Uint32(raw[24:]))
		if over >= top || size < envelopeLeast || size > envelopeMost || size > len(raw)-28 || raw[28] != 3 {
			return nil
		}
		all = append(all, change{raw[:16], raw[28 : 28+size], int64(over)})
		raw = raw[28+size:]
	}
	return all
}
