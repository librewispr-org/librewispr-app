// SPDX-License-Identifier: AGPL-3.0-or-later

package main

import (
	"bytes"
	"encoding/binary"
	"net"
	"testing"
	"time"
)

func TestChallenges(t *testing.T) {
	c := newChallenges()
	a := c.make()
	if !c.ours(a) || newChallenges().ours(a) || c.ours(a[:31]) || c.ours(nil) || bytes.Equal(a, c.make()) {
		t.Error("a challenge is known only where it was made")
	}
	for i := range a {
		wrong := bytes.Clone(a)
		wrong[i] ^= 1
		if c.ours(wrong) {
			t.Error("changed at", i)
		}
	}
	for _, age := range []time.Duration{challengeFor + time.Second, -2 * time.Minute} {
		old := binary.BigEndian.AppendUint64(bytes.Clone(a[:8]), uint64(time.Now().Add(-age).Unix()))
		if c.ours(append(old, c.sum(old)...)) {
			t.Error("too old, or from the future:", age)
		}
	}
	if !c.use(a) || c.use(a) {
		t.Error("each works once")
	}
}

func TestLoginsOfOneDeviceDontPileUp(t *testing.T) {
	l := &Logins{tokens: map[[32]byte]login{}, of: map[string][][32]byte{}}
	for i := range 100 {
		l.add(string(rune('a'+i)), []byte("account"), []byte("device"))
	}
	if _, ok := l.who("a"); ok || len(l.tokens) != loginsEach {
		t.Error(len(l.tokens), "are kept")
	}
	if w, ok := l.who(string(rune('a' + 99))); !ok || string(w.account) != "account" {
		t.Error("the newest works")
	}
}

func TestShare(t *testing.T) {
	s, no := newShare(5), 0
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
	d := newDoor(l, 100, 2)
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

func TestNothingTurnsUpTwice(t *testing.T) {
	for in, ok := range map[string]bool{"AAAA": true, "AAA": true, "AAB": false, "AA==": false, "AA\nAA": false, "A": false, "+/+/": false, "-_-_": true} {
		if _, err := unb64(in); (err == nil) != ok {
			t.Error(in)
		}
	}
	for in, ok := range map[string]bool{"0": true, "4503599627370495": true, "4503599627370496": false, "-1": false, "1.0": false, "1e3": false, "true": false, "\"1\"": false, "null": false} {
		var n Number
		if err := n.UnmarshalJSON([]byte(in)); (err == nil) != ok {
			t.Error(in)
		}
	}
}
