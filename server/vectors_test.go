// SPDX-License-Identifier: AGPL-3.0-or-later

package main

// The examples in docs/sync-vectors.json, worked out a second time. The app does its cryptography with libsodium. Here, none of it is used: Go's own
// library and golang.org/x/crypto have to come to the same bytes from what docs/sync-protocol.md says. And what the server takes and refuses is the same as in the file.

import (
	"bytes"
	"crypto/cipher"
	"crypto/ecdh"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"math/bits"
	"net/url"
	"os"
	"strings"
	"testing"

	"golang.org/x/crypto/blake2b"
	"golang.org/x/crypto/chacha20poly1305"
)

// Bytes are base64url in the file.
type Bytes []byte

func (b *Bytes) UnmarshalJSON(raw []byte) (err error) {
	var s string
	if err = json.Unmarshal(raw, &s); err == nil {
		*b, err = strict.DecodeString(s)
	}
	return err
}

type way struct {
	LinkKey   Bytes `json:"link_key"`
	Secret    Bytes
	Number    string
	FromNew   Bytes `json:"from_new"`
	FromThere Bytes `json:"from_there"`
}

type vectors struct {
	Hash []struct{ In, Key, Out Bytes }
	Kdf  []struct {
		Key, Out Bytes
		N        uint64
		Label    string
	}
	Words struct {
		Entropy, Seed, Public, Box Bytes
		Phrase                     string
	}
	Padding      [][2]int
	Account, Key Bytes
	Envelopes    []struct {
		ID, Nonce, Envelope Bytes
		JSON                string
	}
	Refused []struct {
		Why          string
		ID, Envelope Bytes
	}
	Login struct {
		Seed, Public, Challenge, Sig Bytes
		Host                         string
	}
	Requests []struct {
		To, Why string
		Body    Bytes
		Fine    bool
	}
	Joining struct {
		Code                              string
		ThereSecret                       Bytes `json:"there_secret"`
		NewSecret                         Bytes `json:"new_secret"`
		There, New, Commit, Device, Hands Bytes
		Link, Typed                       way
	}
	CodesRefused []string `json:"codes_refused"`
	Links        struct {
		Good  string
		Wrong []string
	}
}

func load(t *testing.T) (v vectors) {
	raw, err := os.ReadFile("../docs/sync-vectors.json")
	if err == nil {
		err = json.Unmarshal(raw, &v)
	}
	if err != nil {
		t.Fatal(err)
	}
	return v
}

// blake is BLAKE2b with 32 bytes of output, written down from RFC 7693, because x/crypto has no salt and no personalisation, and crypto_kdf needs both.
func blake(key, in, salt, person []byte) []byte {
	iv := [8]uint64{0x6a09e667f3bcc908, 0xbb67ae8584caa73b, 0x3c6ef372fe94f82b, 0xa54ff53a5f1d36f1, 0x510e527fade682d1, 0x9b05688c2b3e6c1f, 0x1f83d9abfb41bd6b, 0x5be0cd19137e2179}
	sigma := [10][16]int{{0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15}, {14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3}, {11, 8, 12, 0, 5, 2, 15, 13, 10, 14, 3, 6, 7, 1, 9, 4},
		{7, 9, 3, 1, 13, 12, 11, 14, 2, 6, 5, 10, 4, 0, 15, 8}, {9, 0, 5, 7, 2, 4, 10, 15, 14, 1, 11, 12, 6, 8, 3, 13}, {2, 12, 6, 10, 0, 11, 8, 3, 4, 13, 7, 5, 15, 14, 1, 9},
		{12, 5, 1, 15, 14, 13, 4, 10, 0, 7, 6, 3, 9, 2, 8, 11}, {13, 11, 7, 14, 12, 1, 3, 9, 5, 0, 15, 4, 8, 6, 2, 10}, {6, 15, 14, 9, 11, 3, 0, 8, 12, 2, 13, 7, 1, 4, 10, 5}, {10, 2, 8, 4, 7, 6, 1, 5, 15, 11, 9, 14, 3, 12, 13, 0}}
	param := make([]byte, 64)
	param[0], param[1], param[2], param[3] = 32, byte(len(key)), 1, 1
	copy(param[32:48], salt)
	copy(param[48:64], person)
	var h [8]uint64
	for i := range h {
		h[i] = iv[i] ^ binary.LittleEndian.Uint64(param[8*i:])
	}
	if len(key) > 0 {
		in = append(append(bytes.Clone(key), make([]byte, 128-len(key))...), in...)
	}
	for at := 0; ; at += 128 {
		end, last := at+128, false
		if end >= len(in) {
			end, last = len(in), true
		}
		block := make([]byte, 128)
		copy(block, in[at:end])
		var m, w [16]uint64
		for i := range m {
			m[i] = binary.LittleEndian.Uint64(block[8*i:])
		}
		copy(w[:8], h[:])
		copy(w[8:], iv[:])
		w[12] ^= uint64(end)
		if last {
			w[14] = ^w[14]
		}
		g := func(a, b, c, d int, x, y uint64) {
			w[a] += w[b] + x
			w[d] = bits.RotateLeft64(w[d]^w[a], -32)
			w[c] += w[d]
			w[b] = bits.RotateLeft64(w[b]^w[c], -24)
			w[a] += w[b] + y
			w[d] = bits.RotateLeft64(w[d]^w[a], -16)
			w[c] += w[d]
			w[b] = bits.RotateLeft64(w[b]^w[c], -63)
		}
		for r := range 12 {
			s := sigma[r%10]
			for i := range 4 {
				g(i, 4+i, 8+i, 12+i, m[s[2*i]], m[s[2*i+1]])
			}
			for i := range 4 {
				g(i, 4+(i+1)%4, 8+(i+2)%4, 12+(i+3)%4, m[s[8+2*i]], m[s[9+2*i]])
			}
		}
		for i := range h {
			h[i] ^= w[i] ^ w[i+8]
		}
		if last {
			break
		}
	}
	out := make([]byte, 0, 32)
	for i := range 4 {
		out = binary.LittleEndian.AppendUint64(out, h[i])
	}
	return out
}

func hash(in ...[]byte) []byte { return blake(nil, bytes.Join(in, nil), nil, nil) }

func kdf(key []byte, n uint64, label string) []byte {
	return blake(key, nil, binary.LittleEndian.AppendUint64(nil, n), []byte(label))
}

func aead(t *testing.T, key []byte) cipher.AEAD {
	a, err := chacha20poly1305.NewX(key)
	if err != nil {
		t.Fatal(err)
	}
	return a
}

func unlock(t *testing.T, key, locked []byte, bound ...[]byte) ([]byte, error) {
	if len(locked) < 24 {
		return nil, fmt.Errorf("too short")
	}
	return aead(t, key).Open(nil, locked[:24], locked[24:], bytes.Join(bound, nil))
}

func same(t *testing.T, what string, got, want []byte) {
	t.Helper()
	if !bytes.Equal(got, want) {
		t.Errorf("%s: %s, and it should be %s", what, b64(got), b64(want))
	}
}

func TestHashesKeysAndWords(t *testing.T) {
	v := load(t)
	for n := range 300 { // the function above against x/crypto, where that can do the same
		in, key := bytes.Repeat([]byte{byte(n)}, n), bytes.Repeat([]byte{7}, n%65)
		h, err := blake2b.New256(key)
		if err != nil {
			t.Fatal(err)
		}
		h.Write(in)
		same(t, "BLAKE2b", blake(key, in, nil, nil), h.Sum(nil))
	}
	for _, x := range v.Hash {
		same(t, "H", blake(x.Key, x.In, nil, nil), x.Out)
	}
	for _, x := range v.Kdf {
		same(t, "kdf", kdf(x.Key, x.N, x.Label), x.Out)
	}
	raw, err := os.ReadFile("../sotto/data/bip39-en.txt")
	if err != nil {
		t.Fatal(err)
	}
	list, check := strings.Fields(string(raw)), sha256.Sum256(v.Words.Entropy)
	all, words := append(bytes.Clone(v.Words.Entropy), check[0]), []string{}
	for i := range 12 {
		n := 0
		for j := i * 11; j < i*11+11; j++ {
			n = n<<1 | int(all[j/8]>>(7-j%8)&1)
		}
		words = append(words, list[n])
	}
	if strings.Join(words, " ") != v.Words.Phrase {
		t.Error("not the words of", v.Words.Entropy)
	}
	master := hash([]byte("sotto recovery 1\x00"), v.Words.Entropy)
	same(t, "seed", kdf(master, 1, "sottorec"), v.Words.Seed)
	same(t, "public key", ed25519.NewKeyFromSeed(v.Words.Seed).Public().(ed25519.PublicKey), v.Words.Public)
	box, err := unlock(t, kdf(master, 3, "sottorec"), v.Words.Box, []byte("sotto words 3\x00"), v.Words.Public)
	if err != nil {
		t.Fatal(err)
	}
	same(t, "what is in the box", box, append(bytes.Clone(v.Account), v.Key...))
}

func TestEnvelopes(t *testing.T) {
	v := load(t)
	open := func(id, envelope []byte) ([]byte, error) {
		return unlock(t, kdf(v.Key, 1, "sottosyn"), envelope[1:], []byte("sotto item 3\x00"), v.Account, id)
	}
	for _, e := range v.Envelopes {
		plain, err := open(e.ID, e.Envelope)
		if err != nil {
			t.Fatal(err)
		}
		same(t, "nonce", e.Envelope[1:25], e.Nonce)
		same(t, "what is in it", bytes.TrimRight(plain, "\x00"), append([]byte(e.JSON), 0x80))
		if n := padded(len(e.JSON) + 1); n != len(plain) || !isItems(append(append(make([]byte, 24), binary.BigEndian.AppendUint32(nil, uint32(len(e.Envelope)))...), e.Envelope...)) {
			t.Errorf("%d bytes became %d, and it should be %d. And the server has to take it", len(e.JSON), len(plain), n)
		}
	}
	for _, e := range v.Refused {
		if plain, err := open(e.ID, e.Envelope); err == nil && e.Envelope[0] == 3 {
			text := bytes.TrimRight(plain, "\x00")
			if bytes.HasSuffix(text, []byte{0x80}) && len(plain) == padded(len(text)) {
				t.Error("this must not open:", e.Why)
			}
		}
	}
	for _, p := range v.Padding {
		if padded(p[0]) != p[1] {
			t.Errorf("%d bytes become %d, and it should be %d", p[0], padded(p[0]), p[1])
		}
	}
}

// padded: https://lbarman.ch/blog/padme/, and never less than 512
func padded(n int) int {
	if n <= 512 {
		return 512
	}
	e := bits.Len(uint(n)) - 1
	mask := 1<<(e-bits.Len(uint(e))) - 1
	return (n + mask) &^ mask
}

// What the server takes, and what it refuses, for every kind of request.
func TestRequests(t *testing.T) {
	tried := map[string][2]int{}
	for _, r := range load(t).Requests {
		route, known := routes[r.To]
		if !known {
			t.Fatal("no such request:", r.To)
		}
		if fine := int64(len(r.Body)) <= route.most && route.form(r.Body); fine != r.Fine {
			t.Errorf("%s, %s: %v", r.To, r.Why, fine)
		}
		n := tried[r.To]
		if r.Fine {
			n[0]++
		} else {
			n[1]++
		}
		tried[r.To] = n
	}
	for to, route := range routes {
		if n := tried[to]; route.form != nil && (n[0] == 0 || n[1] == 0) {
			t.Error("the file has no good or no bad example for", to)
		}
	}
}

func TestLoggingIn(t *testing.T) {
	l := load(t).Login
	same(t, "public key", ed25519.NewKeyFromSeed(l.Seed).Public().(ed25519.PublicKey), l.Public)
	same(t, "signature", ed25519.Sign(ed25519.NewKeyFromSeed(l.Seed), append(append([]byte("sotto login 1\x00"), l.Challenge...), l.Host...)), l.Sig)
}

func TestLettingADeviceIn(t *testing.T) {
	v := load(t)
	j := v.Joining
	public := func(secret []byte) []byte {
		k, err := ecdh.X25519().NewPrivateKey(secret)
		if err != nil {
			t.Fatal(err)
		}
		return k.PublicKey().Bytes()
	}
	same(t, "commitment", hash([]byte("sotto join commit 1\x00"), j.New), j.Commit)
	same(t, "public key", public(j.ThereSecret), j.There)
	same(t, "public key", public(j.NewSecret), j.New)
	mine, _ := ecdh.X25519().NewPrivateKey(j.ThereSecret)
	other, _ := ecdh.X25519().NewPublicKey(j.New)
	shared, err := mine.ECDH(other)
	if err != nil {
		t.Fatal(err)
	}
	for _, w := range []way{j.Link, j.Typed} {
		s := blake(w.LinkKey, bytes.Join([][]byte{[]byte("sotto join 1\x00"), []byte(j.Code), j.There, j.New, shared}, nil), nil, nil)
		same(t, "secret", s, w.Secret)
		if n := fmt.Sprintf("%06d", binary.BigEndian.Uint64(kdf(s, 1, "sottojoi"))%1_000_000); n != w.Number {
			t.Error("the number is", n)
		}
		for n, note := range map[uint64][2]Bytes{2: {w.FromNew, j.Device}, 3: {w.FromThere, j.Hands}} {
			raw, err := unlock(t, kdf(s, n, "sottojoi"), note[0], []byte("sotto join message 3\x00"))
			if err != nil {
				t.Fatal(err)
			}
			same(t, "a note", raw, note[1])
		}
	}
	same(t, "what a new device gets", j.Hands, append(bytes.Clone(v.Account), v.Key...))
}

func TestCodesAndLinks(t *testing.T) {
	v := load(t)
	for range 1000 {
		if !isCode([]byte(newCode(20)), 20) {
			t.Fatal("an invitation that no server takes")
		}
	}
	for _, r := range v.CodesRefused {
		if isRoom([]byte(r)) {
			t.Error("not a code:", r)
		}
	}
	fine := func(link string) bool {
		u, err := url.Parse(link)
		q := u.Query()
		key, wrong := strict.DecodeString(q.Get("key"))
		return err == nil && u.Scheme == "sotto" && u.Opaque == "join" && len(q["server"]) == 1 && len(q["room"]) == 1 && len(q["key"]) == 1 && isRoom([]byte(q.Get("room"))) && wrong == nil && len(key) == 32
	}
	if !fine(v.Links.Good) {
		t.Error("a good link was refused")
	}
	for _, l := range v.Links.Wrong {
		if fine(l) {
			t.Error("a link that must be refused:", l)
		}
	}
}
