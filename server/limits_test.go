// SPDX-License-Identifier: AGPL-3.0-or-later

package main

import (
	"bytes"
	"net"
	"net/http"
	"testing"
	"time"
)

func TestWhatTheServerHasGivenOut(t *testing.T) {
	s, other := newSeal(), newSeal()
	a := s.put([]byte("12345678"), time.Minute)
	if len(a) != 32 || string(s.open(a, 8)) != "12345678" || other.open(a, 8) != nil || s.open(a[:31], 8) != nil || s.open(nil, 8) != nil || s.open(a, 9) != nil {
		t.Error("it's known only where it was made, and for what")
	}
	for i := range a {
		wrong := bytes.Clone(a)
		wrong[i] ^= 1
		if s.open(wrong, 8) != nil {
			t.Error("changed at", i)
		}
	}
	if s.open(s.put([]byte("12345678"), -2*time.Second), 8) != nil {
		t.Error("too old")
	}
	o := newOnce(2, time.Minute)
	if !o.first(a) || o.first(a) || !o.first(nil) || o.first(a[1:]) {
		t.Error("each works once, and not too many of them")
	}
}

func TestShare(t *testing.T) {
	s, no := newShare(5, 5), 0
	for range 8 {
		if s.take("a") != nil {
			no++
		}
	}
	if no != 3 || s.take("b") != nil {
		t.Error(no, "were refused")
	}
	s.left["a"].at = time.Now().Add(-time.Minute)
	if s.take("a") != nil {
		t.Error("a minute later it goes on")
	}
	for range 10 {
		s.take("a")
	}
	if s.take("a") == nil {
		t.Error("it's used up again")
	}
}

func TestNobodyTakesThePlacesOfOthersForLargeThings(t *testing.T) {
	largeWait = 50 * time.Millisecond
	s := newServer(nil, 1, false, false, false, nil)
	ann, bob := &call{account: []byte("ann")}, &call{account: []byte("bob")}
	for range largeEach {
		if s.memory(ann, large) != nil {
			t.Fatal("there is room")
		}
	}
	done := make(chan error)
	for range 20 { // all of these wait
		go func() { done <- s.memory(&call{account: []byte("ann")}, large) }()
	}
	for range largeEach {
		if s.memory(bob, large) != nil {
			t.Error("the places of others are free, whoever waits")
		}
	}
	for range 20 {
		if <-done == nil {
			t.Error("one more than an account may have")
		}
	}
	for _, leave := range ann.later {
		leave()
	}
	if s.memory(ann, large) != nil || s.memory(ann, 100) != nil {
		t.Error("when others are done, it goes on")
	}
}

func TestWhoIsBehindAProxy(t *testing.T) {
	s := &Server{proxied: true}
	for _, x := range []struct{ peer, passed, want string }{{"127.0.0.1:5", "203.0.113.9", "203.0.113.9"}, {"172.17.0.1:5", "6.6.6.6, 203.0.113.9", "203.0.113.9"}, {"100.64.0.3:5", "203.0.113.9", "203.0.113.9"},
		{"127.0.0.1:5", "", "127.0.0.1"}, {"198.51.100.7:5", "203.0.113.9", "198.51.100.7"}} { // the last isn't a proxy of ours, and could write there what it likes
		r := &http.Request{RemoteAddr: x.peer, Header: http.Header{}}
		if x.passed != "" {
			r.Header.Set("X-Forwarded-For", x.passed)
		}
		if got := s.caller(r); got != x.want {
			t.Error(x, "counts for", got)
		}
	}
	if (&Server{}).caller(&http.Request{RemoteAddr: "127.0.0.1:5", Header: http.Header{"X-Forwarded-For": {"203.0.113.9"}}}) != "127.0.0.1" {
		t.Error("without a proxy, that line says nothing")
	}
}

func TestWhoALimitCountsFor(t *testing.T) {
	for in, want := range map[string]string{"192.0.2.1:5": "192.0.2.1", "192.0.2.1": "192.0.2.1", "[2001:db8:1:2:3::4]:5": "2001:db8:1:2::/64", "2001:db8:1:2:ffff::1": "2001:db8:1:2::/64", "[::ffff:192.0.2.1]:5": "192.0.2.1", "nonsense": "nonsense"} {
		if got := caller(in); got != want {
			t.Error(in, "counts as", got)
		}
	}
}

func TestNobodyHoldsAllConnections(t *testing.T) {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	d := newDoor(l, 100, 2, false)
	defer d.Close()
	in := make(chan net.Conn, 10)
	go func() {
		for {
			c, err := d.Accept()
			if err != nil {
				return
			}
			in <- c
		}
	}()
	for range 3 {
		c, err := net.Dial("tcp", l.Addr().String())
		if err != nil {
			t.Fatal(err)
		}
		defer c.Close()
	}
	first := <-in
	<-in
	select {
	case <-in:
		t.Error("a third one from the same address got in")
	case <-time.After(200 * time.Millisecond):
	}
	first.Close()
	first.Close() // counts once
	c, _ := net.Dial("tcp", l.Addr().String())
	defer c.Close()
	select {
	case <-in:
	case <-time.After(2 * time.Second):
		t.Error("when one has left, another gets in")
	}
}
