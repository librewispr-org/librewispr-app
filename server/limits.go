// SPDX-License-Identifier: AGPL-3.0-or-later

package main

import (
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

// give: somebody may do it more often than usual, because of what they did.
func (s *Share) give(who string, n float64) {
	if s != nil {
		s.mu.Lock()
		defer s.mu.Unlock()
		b := s.of(who)
		b.left = min(s.most, b.left+n)
	}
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

// Budget is the memory that all large requests and answers together may take. A device gets a part of its account's, and an account a part of the whole, so that
// a stolen laptop can't keep the others from removing it, and nobody can keep other people out.
type Budget struct {
	mu      sync.Mutex
	free    int64
	of      map[string]int64
	changed chan struct{}
}

const (
	budgetAll     = 230 << 20
	budgetAccount = 150 << 20
	budgetDevice  = 110 << 20
	budgetWait    = 10 * time.Second
)

// take waits for a while if there isn't enough. The answer to give is `busy` if there still isn't.
func (b *Budget) take(account, device string, n int64) error {
	n = min(n, budgetDevice)
	over := time.After(budgetWait)
	for {
		b.mu.Lock()
		if b.free >= n && b.of[account]+n <= budgetAccount && b.of[device]+n <= budgetDevice {
			b.free -= n
			b.of[account] += n
			b.of[device] += n
			b.mu.Unlock()
			return nil
		}
		changed := b.changed
		b.mu.Unlock()
		select {
		case <-changed:
		case <-over:
			return refuse(503, "busy")
		}
	}
}

func (b *Budget) give(account, device string, n int64) {
	n = min(n, budgetDevice)
	b.mu.Lock()
	defer b.mu.Unlock()
	b.free += n
	for _, who := range []string{account, device} {
		if b.of[who] -= n; b.of[who] <= 0 {
			delete(b.of, who)
		}
	}
	close(b.changed)
	b.changed = make(chan struct{})
}

func newBudget() *Budget {
	return &Budget{free: budgetAll, of: map[string]int64{}, changed: make(chan struct{})}
}

// Rooms are forgotten after ten minutes. A restart forgets them all.
type Rooms struct {
	mu    sync.Mutex
	rooms map[string]*room
}

type room struct {
	notes map[string]string
	until time.Time
}

const roomFor, roomsAtOnce = 10 * time.Minute, 1000

func (r *Rooms) open(code string) error {
	now := time.Now()
	r.mu.Lock()
	defer r.mu.Unlock()
	if len(r.rooms) >= roomsAtOnce {
		for k, v := range r.rooms {
			if now.After(v.until) {
				delete(r.rooms, k)
			}
		}
		if len(r.rooms) >= roomsAtOnce {
			return refuse(503, "busy")
		}
	}
	r.rooms[code] = &room{map[string]string{}, now.Add(roomFor)}
	return nil
}

func (r *Rooms) look(code string) (map[string]string, error) {
	r.mu.Lock()
	defer r.mu.Unlock()
	v := r.rooms[code]
	if v == nil || time.Now().After(v.until) {
		return nil, refuse(404, "room")
	}
	notes := map[string]string{}
	for k, n := range v.notes {
		notes[k] = n
	}
	return notes, nil
}

// say leaves a note. Each has a name, can be left once, and stays until the room is gone.
func (r *Rooms) say(code, name, note string) error {
	r.mu.Lock()
	defer r.mu.Unlock()
	v := r.rooms[code]
	if v == nil || time.Now().After(v.until) {
		return refuse(404, "room")
	}
	if there, taken := v.notes[name]; taken && there != note {
		return refuse(409, "taken")
	}
	v.notes[name] = note
	return nil
}

// Logins last a day. Only a hash of each token is kept, and of each device only the newest few.
type Logins struct {
	mu     sync.Mutex
	tokens map[[32]byte]login
	of     map[string][][32]byte
}

type login struct {
	account, device []byte
	until           time.Time
}

const loginFor, loginsEach = 24 * time.Hour, 16

func (l *Logins) add(token string, account, device []byte) {
	h, now := sha256.Sum256([]byte(token)), time.Now()
	l.mu.Lock()
	defer l.mu.Unlock()
	who := string(account) + string(device)
	keep := [][32]byte{}
	for _, t := range l.of[who] {
		if now.Before(l.tokens[t].until) {
			keep = append(keep, t)
		} else {
			delete(l.tokens, t)
		}
	}
	for len(keep) >= loginsEach {
		delete(l.tokens, keep[0])
		keep = keep[1:]
	}
	l.of[who] = append(keep, h)
	l.tokens[h] = login{account, device, now.Add(loginFor)}
}

func (l *Logins) who(token string) (login, bool) {
	l.mu.Lock()
	defer l.mu.Unlock()
	v, ok := l.tokens[sha256.Sum256([]byte(token))]
	return v, ok && time.Now().Before(v.until)
}

// Challenges are 32 bytes that a device signs to log in. The server recognises its own ones without a list, so nobody can fill its memory by asking for
// many. Only those that were used are remembered, until they are too old anyway.
type Challenges struct {
	mu   sync.Mutex
	key  [32]byte
	used map[string]time.Time
}

const challengeFor = 2 * time.Minute

func newChallenges() *Challenges {
	c := &Challenges{used: map[string]time.Time{}}
	rand.Read(c.key[:])
	return c
}

func (c *Challenges) sum(head []byte) []byte {
	m := hmac.New(sha256.New, c.key[:])
	m.Write(head)
	return m.Sum(nil)[:16]
}

func (c *Challenges) make() []byte {
	head := make([]byte, 16)
	rand.Read(head)
	binary.BigEndian.PutUint64(head[8:], uint64(time.Now().Unix()))
	return append(head, c.sum(head)...)
}

func (c *Challenges) ours(ch []byte) bool {
	if len(ch) != 32 || !hmac.Equal(c.sum(ch[:16]), ch[16:]) {
		return false
	}
	age := time.Since(time.Unix(int64(binary.BigEndian.Uint64(ch[8:16])), 0))
	return age < challengeFor && age > -time.Minute
}

// use: true the first time only.
func (c *Challenges) use(ch []byte) bool {
	now := time.Now()
	c.mu.Lock()
	defer c.mu.Unlock()
	for k, until := range c.used {
		if now.After(until) {
			delete(c.used, k)
		}
	}
	if _, was := c.used[string(ch)]; was {
		return false
	}
	c.used[string(ch)] = now.Add(challengeFor + time.Minute)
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
		p, _ := ip.Prefix(64)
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
