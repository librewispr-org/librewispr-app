// SPDX-License-Identifier: AGPL-3.0-or-later

package main

// The examples in docs/sync-vectors.json, worked out a second time. The app does its cryptography with libsodium. Here, none of it is used: Go's own
// library and golang.org/x/crypto have to come to the same bytes from what docs/sync-protocol.md says. The server itself needs almost nothing of this.

import (
	"bytes"
	"crypto/cipher"
	"crypto/ecdh"
	"crypto/ed25519"
	"crypto/sha256"
	"crypto/sha512"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"math/bits"
	"net/url"
	"os"
	"reflect"
	"regexp"
	"strings"
	"testing"

	"golang.org/x/crypto/blake2b"
	"golang.org/x/crypto/chacha20poly1305"
	"golang.org/x/crypto/nacl/box"
)

type pair struct {
	SignSeed  Bytes `json:"sign_seed"`
	Sign      Bytes `json:"sign"`
	BoxSecret Bytes `json:"box_secret"`
	Box       Bytes `json:"box"`
}

type sealedItem struct {
	Why, Envelope  string
	ID, Nonce      Bytes
	Version, Epoch uint64
	Item           any
	Mark           Bytes
}

type entry struct {
	Kind           string
	Sign, Box, Key Bytes
}

type body struct {
	V, N, Epoch, Seq                 uint64
	Account, Before, Past, Inventory Bytes
	Devices, Ways                    []entry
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
	Phrase []struct {
		Entropy Bytes
		Words   string
		pair
	}
	Padding          [][2]int
	Devices          map[string]pair
	Account          Bytes
	ContentKeys      map[string]Bytes `json:"content_keys"`
	Envelopes        []sealedItem
	EnvelopesRefused []sealedItem `json:"envelopes_refused"`
	Inventory        struct {
		Items []struct {
			ID, Mark Bytes
			Version  uint64
		}
		List, Hash Bytes
	}
	Register struct {
		Pages  []wirePage
		Hashes []Bytes
		Opens  []struct {
			Who          string
			Page, Epochs int
		}
		StaysClosed []struct {
			Who  string
			Page int
		} `json:"stays_closed"`
		Refused []struct {
			Why   string
			After int
			Page  wirePage
		}
	}
	Receipt struct {
		Body, Sig, Device Bytes
		Refused           []struct{ Body, Sig Bytes }
	}
	Login struct {
		Device, Challenge, Sig Bytes
		Host                   string
	}
	Joining struct {
		Room           string
		ThereSecret    Bytes `json:"there_secret"`
		There          Bytes
		NewSecret      Bytes `json:"new_secret"`
		New, Commit    Bytes
		Hello, Welcome any
		Link, Typed    way
	}
	Numbers []struct {
		Secret Bytes
		Number string
	}
	RoomsRefused []string `json:"rooms_refused"`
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

func u64(n uint64) []byte { return binary.BigEndian.AppendUint64(nil, n) }

func aead(t *testing.T, key []byte) cipher.AEAD {
	a, err := chacha20poly1305.NewX(key)
	if err != nil {
		t.Fatal(err)
	}
	return a
}

func unlock(t *testing.T, key, locked, bound []byte) ([]byte, error) {
	if len(locked) < 24 {
		return nil, fmt.Errorf("too short")
	}
	return aead(t, key).Open(nil, locked[:24], locked[24:], bound)
}

func same(t *testing.T, what string, got, want []byte) {
	t.Helper()
	if !bytes.Equal(got, want) {
		t.Errorf("%s: %s, and it should be %s", what, b64(got), b64(want))
	}
}

func TestHashesAndKeys(t *testing.T) {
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
	list := strings.Fields(string(raw))
	for _, p := range v.Phrase {
		check := sha256.Sum256(p.Entropy)
		all, words := append(bytes.Clone(p.Entropy), check[0]), []string{}
		for i := range 12 {
			n := 0
			for j := i * 11; j < i*11+11; j++ {
				n = n<<1 | int(all[j/8]>>(7-j%8)&1)
			}
			words = append(words, list[n])
		}
		if strings.Join(words, " ") != p.Words {
			t.Error("not the words of", p.Entropy)
		}
		master := hash([]byte("sotto recovery 1\x00"), p.Entropy)
		same(t, "seed", kdf(master, 1, "sottorec"), p.SignSeed)
		half := sha512.Sum512(kdf(master, 2, "sottorec"))
		same(t, "secret", half[:32], p.BoxSecret)
		p.pair.check(t)
	}
	for _, d := range v.Devices {
		d.check(t)
	}
}

func (p pair) check(t *testing.T) {
	t.Helper()
	same(t, "Ed25519", ed25519.NewKeyFromSeed(p.SignSeed).Public().(ed25519.PublicKey), p.Sign)
	same(t, "X25519", public(t, p.BoxSecret), p.Box)
}

func public(t *testing.T, secret []byte) []byte {
	k, err := ecdh.X25519().NewPrivateKey(secret)
	if err != nil {
		t.Fatal(err)
	}
	return k.PublicKey().Bytes()
}

func (e sealedItem) parts(t *testing.T, v vectors) (key, raw, bound []byte) {
	raw, err := unb64(e.Envelope)
	if err != nil {
		t.Fatal(err)
	}
	return kdf(v.ContentKeys[fmt.Sprint(e.Epoch)], 1, "sottosyn"), raw, bytes.Join([][]byte{[]byte("sotto item 1\x00"), v.Account, e.ID, u64(e.Version), u64(e.Epoch)}, nil)
}

func TestEnvelopes(t *testing.T) {
	v := load(t)
	for _, e := range v.Envelopes {
		key, raw, bound := e.parts(t, v)
		plain, err := unlock(t, key, raw[1:], bound)
		if err != nil || raw[0] != 1 {
			t.Fatal(b64(e.ID), err)
		}
		same(t, "nonce", raw[1:25], e.Nonce)
		same(t, "sealed again", aead(t, key).Seal(bytes.Clone(raw[:25]), e.Nonce, plain, bound), raw)
		same(t, "mark", hash(raw), e.Mark)
		text := bytes.TrimRight(plain, "\x00")
		var item any
		if text[len(text)-1] != 0x80 || json.Unmarshal(text[:len(text)-1], &item) != nil || !reflect.DeepEqual(item, e.Item) {
			t.Errorf("%s holds something else: %s", b64(e.ID), text)
		}
		if n := padded(len(text)); n != len(plain) {
			t.Errorf("%d bytes became %d, and it should be %d", len(text), len(plain), n)
		}
	}
	for _, e := range v.EnvelopesRefused {
		key, raw, bound := e.parts(t, v)
		if plain, err := unlock(t, key, raw[1:], bound); err == nil && raw[0] == 1 && bytes.HasSuffix(bytes.TrimRight(plain, "\x00"), []byte{0x80}) {
			t.Error("this must not open:", e.Why)
		}
	}
	for _, p := range v.Padding {
		if padded(p[0]) != p[1] {
			t.Errorf("%d bytes become %d, and it should be %d", p[0], padded(p[0]), p[1])
		}
	}
}

// padded: https://lbarman.ch/blog/padme/, and never less than 256
func padded(n int) int {
	if n <= 256 {
		return 256
	}
	e := bits.Len(uint(n)) - 1
	last := e - bits.Len(uint(e))
	mask := 1<<last - 1
	return (n + mask) &^ mask
}

func TestTheRegister(t *testing.T) {
	v := load(t)
	who, pages, before := map[string]pair{}, []body{}, []byte{}
	for _, d := range v.Devices {
		who[b64(d.Sign)] = d
	}
	for _, p := range v.Phrase {
		who[b64(p.Sign)] = p.pair
	}
	for i, w := range v.Register.Pages {
		if _, err := w.open(); err != nil {
			t.Error("the server refuses page", i+1)
		}
		var b body
		if err := json.Unmarshal(w.Body, &b); err != nil {
			t.Fatal(err)
		}
		if !ed25519.Verify(ed25519.PublicKey(w.By), append([]byte("sotto page 1\x00"), w.Body...), w.Sig) {
			t.Error("not signed: page", i+1)
		}
		for k, sig := range w.Proofs {
			key, _ := unb64(k)
			if !ed25519.Verify(key, append([]byte("sotto way 1\x00"), w.Body...), sig) {
				t.Error("no proof on page", i+1)
			}
		}
		same(t, "before", b.Before, before)
		before = hash(w.Body)
		same(t, "hash", before, v.Register.Hashes[i])
		pages = append(pages, b)
	}
	for i := range len(v.Register.Pages) - 1 {
		if !follows(v.Register.Pages[:i+1], v.Register.Pages[i+1]) {
			t.Error("a good page was refused:", i+2)
		}
	}
	for _, r := range v.Register.Refused {
		if follows(v.Register.Pages[:r.After], r.Page) {
			t.Error("this page must be refused:", r.Why)
		}
	}
	open := func(name string, b body) ([]byte, bool) {
		me := who[name]
		for _, e := range append(b.Devices, b.Ways...) {
			if bytes.Equal(e.Sign, me.Sign) {
				return box.OpenAnonymous(nil, e.Key, (*[32]byte)(me.Box), (*[32]byte)(me.BoxSecret))
			}
		}
		return nil, false
	}
	for _, o := range v.Register.Opens {
		b := pages[o.Page-1]
		key, ok := open(o.Who, b)
		if !ok || int(b.Epoch) != o.Epochs {
			t.Fatal(o, "doesn't open")
		}
		same(t, "content key", key, v.ContentKeys[fmt.Sprint(b.Epoch)])
		if b.Epoch == 1 {
			continue
		}
		raw, err := unlock(t, kdf(key, 2, "sottosyn"), b.Past, bytes.Join([][]byte{[]byte("sotto past 1\x00"), b.Account, u64(b.Epoch)}, nil))
		var old []Bytes
		if err != nil || json.Unmarshal(raw, &old) != nil || len(old) != o.Epochs-1 {
			t.Fatal("the earlier keys", err)
		}
		for i, k := range old {
			same(t, "earlier key", k, v.ContentKeys[fmt.Sprint(i+1)])
		}
	}
	for _, o := range v.Register.StaysClosed {
		if _, ok := open(o.Who, pages[o.Page-1]); ok {
			t.Error(o, "must not open")
		}
	}
	list := []byte{}
	for _, i := range v.Inventory.Items {
		list = append(list, bytes.Join([][]byte{i.ID, u64(i.Version), i.Mark}, nil)...)
	}
	same(t, "inventory", list, v.Inventory.List)
	same(t, "its hash", hash(list), v.Inventory.Hash)
}

// follows is what the document says about the next page of the register. The server doesn't check it: the devices do.
func follows(earlier []wirePage, page wirePage) bool {
	before, ever := earlier[len(earlier)-1], map[string]bool{}
	for _, p := range earlier {
		var b body
		json.Unmarshal(p.Body, &b)
		for _, e := range append(b.Devices, b.Ways...) {
			ever[string(e.Sign)] = true
		}
	}
	var old, now body
	if json.Unmarshal(before.Body, &old) != nil || json.Unmarshal(page.Body, &now) != nil {
		return false
	}
	was, is, signer, gone := map[string]entry{}, map[string]entry{}, false, false
	for _, e := range append(old.Devices, old.Ways...) {
		was[string(e.Sign)] = e
		signer = signer || bytes.Equal(e.Sign, page.By)
	}
	for _, e := range append(now.Devices, now.Ways...) {
		is[string(e.Sign)] = e
		if o, stays := was[string(e.Sign)]; stays && (!bytes.Equal(o.Box, e.Box) || o.Kind != e.Kind) || !stays && ever[string(e.Sign)] {
			return false
		}
	}
	for k := range was {
		_, stays := is[k]
		gone = gone || !stays
	}
	for _, e := range now.Ways {
		if _, stays := was[string(e.Sign)]; !stays && !signed(e.Sign, "sotto way 1", page.Body, page.Proofs[b64(e.Sign)]) {
			return false
		}
	}
	return signer && signed(page.By, "sotto page 1", page.Body, page.Sig) && bytes.Equal(now.Account, old.Account) && now.N == old.N+1 && bytes.Equal(now.Before, hash(before.Body)) &&
		(now.Epoch == old.Epoch+1 || now.Epoch == old.Epoch && !gone)
}

func TestReceiptsAndLoggingIn(t *testing.T) {
	v := load(t)
	if !signed(v.Receipt.Device, "sotto receipt 1", v.Receipt.Body, v.Receipt.Sig) {
		t.Error("the receipt")
	}
	for _, r := range v.Receipt.Refused {
		if signed(v.Receipt.Device, "sotto receipt 1", r.Body, r.Sig) {
			t.Error("a receipt that nobody signed")
		}
	}
	l := v.Login
	if !signed(l.Device, "sotto login 1", append(bytes.Clone(l.Challenge), l.Host...), l.Sig) || signed(l.Device, "sotto login 1", append(bytes.Clone(l.Challenge), "other.example.com"...), l.Sig) {
		t.Error("logging in")
	}
}

func TestLettingADeviceIn(t *testing.T) {
	j := load(t).Joining
	same(t, "commitment", hash([]byte("sotto join commit 1\x00"), j.New), j.Commit)
	same(t, "public key", public(t, j.ThereSecret), j.There)
	same(t, "public key", public(t, j.NewSecret), j.New)
	mine, _ := ecdh.X25519().NewPrivateKey(j.ThereSecret)
	other, _ := ecdh.X25519().NewPublicKey(j.New)
	shared, err := mine.ECDH(other)
	if err != nil {
		t.Fatal(err)
	}
	for _, w := range []way{j.Link, j.Typed} {
		s := blake(w.LinkKey, bytes.Join([][]byte{[]byte("sotto join 1\x00"), []byte(j.Room), j.There, j.New, shared}, nil), nil, nil)
		same(t, "secret", s, w.Secret)
		if number(s) != w.Number {
			t.Error("the number is", number(s))
		}
		for n, note := range map[uint64]Bytes{2: w.FromNew, 3: w.FromThere} {
			raw, err := unlock(t, kdf(s, n, "sottojoi"), note, []byte("sotto join message 1\x00"))
			var got any
			if err != nil || json.Unmarshal(raw, &got) != nil || !reflect.DeepEqual(got, map[uint64]any{2: j.Hello, 3: j.Welcome}[n]) {
				t.Error("a note of the two devices:", err)
			}
		}
	}
	for _, x := range load(t).Numbers {
		if number(x.Secret) != x.Number {
			t.Error(number(x.Secret), "should be", x.Number)
		}
	}
}

func TestCodesAndLinks(t *testing.T) {
	v := load(t)
	code := regexp.MustCompile(`^[` + letters + `]{8}\z`)
	for range 1000 {
		if c := newCode(8); !code.MatchString(c) {
			t.Fatal("the server makes a code that no device takes:", c)
		}
	}
	for _, r := range v.RoomsRefused {
		if code.MatchString(r) {
			t.Error("not a code:", r)
		}
	}
	fine := func(link string) bool {
		u, err := url.Parse(link)
		q := u.Query()
		key, wrong := unb64(q.Get("key"))
		return err == nil && u.Scheme == "sotto" && u.Opaque == "join" && len(q["server"]) == 1 && len(q["room"]) == 1 && len(q["key"]) == 1 && code.MatchString(q.Get("room")) && wrong == nil && len(key) == 32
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

func number(secret []byte) string {
	return fmt.Sprintf("%06d", binary.BigEndian.Uint64(kdf(secret, 1, "sottojoi"))%1_000_000)
}
