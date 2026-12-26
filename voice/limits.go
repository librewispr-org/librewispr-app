// SPDX-License-Identifier: AGPL-3.0-or-later

package voice

import (
	"io"
	"net"
	"net/http"
	"net/netip"
	"strings"
	"sync"
	"time"
)

// What keeps a stranger from taking all places, and a small file from filling the memory. The sync server has the same limits, and more of them.

const (
	linesAtOnce     = 400 // connections in all,
	linesEach       = 40  // and from each address
	requestsEach    = 20  // at once from each address, or from each visitor behind a proxy
	strangersAtOnce = 200 // from everybody without the key
	slowest         = 20_000
)

// patience: how long somebody may take for so many bytes. A line that is slower than 20 KB in a second is taken for one that has stopped.
func patience(bytes int64) time.Duration {
	return min(20*time.Second+time.Duration(bytes)*time.Second/slowest, 30*time.Minute)
}

// steady reads for as long as enough of it comes.
type steady struct {
	io.ReadCloser
	line  *http.ResponseController
	begun time.Time
	got   int64
	done  bool
}

func (s *steady) Read(into []byte) (int, error) {
	s.line.SetReadDeadline(s.begun.Add(patience(s.got)))
	n, err := s.ReadCloser.Read(into)
	s.got += int64(n)
	if err == io.EOF {
		s.done = true
		s.line.SetReadDeadline(time.Time{}) // so that hanging up is noticed
	}
	return n, err
}

// Crowd: so many at once for each caller.
type Crowd struct {
	mu sync.Mutex
	in map[string]int
}

func (c *Crowd) enter(who string, most int) bool {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.in == nil {
		c.in = map[string]int{}
	}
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

var tailscale = netip.MustParsePrefix("100.64.0.0/10")

// inside: is that an address inside of a house, a computer or a private network? A proxy in front of this server has one.
func inside(addr string) bool {
	ip, err := netip.ParseAddrPort(addr)
	if err != nil {
		return false
	}
	a := ip.Addr().Unmap()
	return a.IsLoopback() || a.IsPrivate() || a.IsLinkLocalUnicast() || tailscale.Contains(a)
}

// from is whom a request comes from. Behind a proxy it is whom the proxy names.
func (s *Server) from(r *http.Request) string {
	if passed := r.Header.Values("X-Forwarded-For"); s.proxied && len(passed) > 0 && inside(r.RemoteAddr) { // the last one is what the proxy itself saw
		all := strings.Split(passed[len(passed)-1], ",")
		return caller(strings.TrimSpace(all[len(all)-1]))
	}
	return caller(r.RemoteAddr)
}

// Stock is the memory that unpacked sound may take, for all recordings together.
type Stock struct {
	mu   sync.Mutex
	left int
}

func (s *Stock) take(n int) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	if n > s.left {
		return false
	}
	s.left -= n
	return true
}

func (s *Stock) give(n int) {
	s.mu.Lock()
	s.left += n
	s.mu.Unlock()
}

const (
	longest = 4 * 3600 * rate // samples in one recording
	aSample = 2               // bytes
)

var stock = &Stock{left: 3 * longest * aSample} // 1.4 GB
