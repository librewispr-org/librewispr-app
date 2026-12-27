// SPDX-License-Identifier: AGPL-3.0-or-later

package main

import (
	"bytes"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/binary"
	"net"
	"net/netip"
	"sync"
	"time"
)

// Share: so many requests a minute for each caller, with some room for bursts. Callers are kept in memory only, and only until they have their full share again.
type Share struct {
	mu           sync.Mutex
	most, minute float64
	left         map[string]*bucket
}

type bucket struct {
	left float64
	at   time.Time
}

func newShare(most, aMinute float64) *Share {
	return &Share{most: most, minute: aMinute, left: map[string]*bucket{}}
}

func (s *Share) take(who string) error {
	if s == nil { // no limits, for tests
		return nil
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if b := s.of(who); b.left >= 1 {
		b.left--
		return nil
	}
	return refuse(429, "slow down")
}

func (s *Share) of(who string) *bucket {
	now := time.Now()
	if len(s.left) > 10_000 {
		for k, b := range s.left {
			if b.left+now.Sub(b.at).Minutes()*s.minute >= s.most {
				delete(s.left, k)
			}
		}
	}
	b := s.left[who]
	if b == nil {
		b = &bucket{s.most, now}
		s.left[who] = b
	}
	b.left, b.at = min(s.most, b.left+now.Sub(b.at).Minutes()*s.minute), now
	return b
}

// Crowd: so many requests at once for each caller, each device and each account.
type Crowd struct {
	mu sync.Mutex
	in map[string]int
}

func (c *Crowd) enter(who string, most int) bool {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.in[who] >= most {
		return false
	}
	c.in[who]++
	return true
}

func (c *Crowd) leave(who string) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.in[who]--; c.in[who] <= 0 {
		delete(c.in, who)
	}
}

// Rooms are forgotten after ten minutes. A restart forgets them all.
type Rooms struct {
	mu    sync.Mutex
	rooms map[string]*room
}

type room struct {
	notes [7][]byte // by their number in docs/sync-protocol.md. nil: not there yet
	until time.Time
}

const roomFor, roomsAtOnce = 10 * time.Minute, 1000

func (r *Rooms) open(code string) error {
	now := time.Now()
	r.mu.Lock()
	defer r.mu.Unlock()
	for k, v := range r.rooms {
		if now.After(v.until) {
			delete(r.rooms, k)
		}
	}
	if len(r.rooms) >= roomsAtOnce {
		return refuse(503, "busy")
	}
	if r.rooms[code] != nil {
		return refuse(409, "taken")
	}
	r.rooms[code] = &room{until: now.Add(roomFor)}
	return nil
}

func (r *Rooms) look(code string) (out []byte, err error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	v := r.rooms[code]
	if v == nil || time.Now().After(v.until) {
		return nil, refuse(404, "room")
	}
	for which, note := range v.notes {
		if note != nil {
			out = append(append(out, byte(which), byte(len(note))), note...)
		}
	}
	return out, nil
}

// say leaves a note. Each can be left once, and stays until the room is gone.
func (r *Rooms) say(code string, which byte, note []byte) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	v := r.rooms[code]
	if v == nil || time.Now().After(v.until) {
		return refuse(404, "room")
	}
	if there := v.notes[which]; there != nil && !bytes.Equal(there, note) {
		return refuse(409, "taken")
	}
	v.notes[which] = append([]byte{}, note...)
	return nil
}

// Seal marks what this server has given out, so that it knows its own again without keeping a list, which somebody could fill. It ends with the server.
type Seal [32]byte

func newSeal() (s Seal) {
	rand.Read(s[:])
	return s
}

// put adds until when it counts, and the mark.
func (s *Seal) put(what []byte, for_ time.Duration) []byte {
	what = binary.BigEndian.AppendUint64(bytes.Clone(what), uint64(time.Now().Add(for_).Unix()))
	return append(what, s.mark(what)...)
}

func (s *Seal) mark(what []byte) []byte {
	m := hmac.New(sha256.New, s[:])
	m.Write(what)
	return m.Sum(nil)[:16]
}

// open gives back what was put in, or nil if it isn't from here, or too old.
func (s *Seal) open(raw []byte, size int) []byte {
	if len(raw) != size+24 || !hmac.Equal(s.mark(raw[:size+8]), raw[size+8:]) || time.Now().Unix() > int64(binary.BigEndian.Uint64(raw[size:])) {
		return nil
	}
	return raw[:size]
}

const loginFor, challengeFor = 24 * time.Hour, 2 * time.Minute

// Once lets everything through one time only, for as long as it's remembered, and not too many different things.
type Once struct {
	mu   sync.Mutex
	most int
	keep time.Duration
	used map[string]time.Time
}

func newOnce(most int, keep time.Duration) *Once {
	return &Once{most: most, keep: keep, used: map[string]time.Time{}}
}

func (o *Once) first(what []byte) bool {
	now := time.Now()
	o.mu.Lock()
	defer o.mu.Unlock()
	for k, until := range o.used {
		if now.After(until) {
			delete(o.used, k)
		}
	}
	if _, was := o.used[string(what)]; was || len(o.used) >= o.most {
		return false
	}
	o.used[string(what)] = now.Add(o.keep)
	return true
}

// caller is who a limit counts for. Somebody with IPv6 has billions of addresses that all begin the same, so they count as one.
func caller(addr string) string {
	host, _, err := net.SplitHostPort(addr)
	if err != nil {
		host = addr
	}
	ip, err := netip.ParseAddr(host)
	if err != nil {
		return host
	}
	if ip = ip.Unmap().WithZone(""); ip.Is6() {
		p, _ := ip.Prefix(56) // what one household gets from its provider
		return p.String()
	}
	return ip.String()
}

// inside: is that an address inside of a house, a computer or a private network? A proxy in front of this server has one.
func inside(addr string) bool {
	ip, err := netip.ParseAddrPort(addr)
	if err != nil {
		return false
	}
	a := ip.Addr().Unmap()
	return a.IsLoopback() || a.IsPrivate() || a.IsLinkLocalUnicast() || tailscale.Contains(a)
}

var tailscale = netip.MustParsePrefix("100.64.0.0/10")

// Door lets in only so many connections at once, in all and from each address, so that nobody can hold them all. A proxy may hold as many as it likes: whom
// it speaks for is only known when a request has come, and then ServeHTTP counts.
type Door struct {
	net.Listener
	mu        sync.Mutex
	in        int
	from      map[string]int
	most, own int
	proxied   bool
}

func newDoor(l net.Listener, most, own int, proxied bool) *Door {
	return &Door{Listener: l, from: map[string]int{}, most: most, own: own, proxied: proxied}
}

func (d *Door) Accept() (net.Conn, error) {
	for {
		c, err := d.Listener.Accept()
		if err != nil {
			return nil, err
		}
		who := caller(c.RemoteAddr().String())
		d.mu.Lock()
		if d.in >= d.most || d.from[who] >= d.own && !(d.proxied && inside(c.RemoteAddr().String())) {
			d.mu.Unlock()
			c.Close()
			continue
		}
		d.in++
		d.from[who]++
		d.mu.Unlock()
		return &visitor{Conn: c, leave: func() {
			d.mu.Lock()
			defer d.mu.Unlock()
			d.in--
			if d.from[who]--; d.from[who] <= 0 {
				delete(d.from, who)
			}
		}}, nil
	}
}

type visitor struct {
	net.Conn
	once  sync.Once
	leave func()
}

func (v *visitor) Close() error {
	v.once.Do(v.leave)
	return v.Conn.Close()
}
