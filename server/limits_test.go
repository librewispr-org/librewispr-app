// SPDX-License-Identifier: AGPL-3.0-or-later

package main

import (
	"bytes"
	"encoding/binary"
	"encoding/json"
	"net"
	"net/http"
	"strings"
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
	if s.give("a", 1); s.take("a") != nil || s.take("a") == nil {
		t.Error("one more, and not two")
	}
	rare := newShare(2, 1.0/60)
	rare.take("a")
	rare.take("a")
	rare.left["a"].at = time.Now().Add(-59 * time.Minute)
	if rare.take("a") == nil {
		t.Error("it's only once in an hour")
	}
}

func TestCountingBeforeUnpacking(t *testing.T) {
	for in, n := range map[string]int{`[]`: 0, ` [ ] `: 0, `{}`: 0, `[{}]`: 1, `[[]]`: 1, `[""]`: 1, `[1]`: 1, `[1,2,3]`: 3, `[{"a":[1,2,3],"b":"]"},{}]`: 2, `["a,b","c\",,d"]`: 2, `["\\","\\\"",3]`: 3, `{"a":1,"b":{"c":1,"d":2}}`: 2,
		"[\n1 ,\t2 ]": 2} {
		if !json.Valid([]byte(in)) {
			t.Fatal(in)
		}
		if !few([]byte(in), n) || n > 0 && few([]byte(in), n-1) {
			t.Errorf("%s has %d", in, n)
		}
	}
	var c changes
	if err := json.Unmarshal([]byte("["+strings.Repeat("{},", atOnce)+"{}]"), &c); err == nil || len(c) > 0 {
		t.Error("one too many, and something was made of it")
	}
	if err := json.Unmarshal([]byte("["+strings.Repeat("{},", atOnce-1)+"{}]"), &c); err != nil || len(c) != atOnce {
		t.Error("as many as are allowed", err)
	}
}

func TestTheMemoryIsSharedOut(t *testing.T) {
	b := newBudget()
	if b.take("ann", "ann's laptop", budgetDevice) != nil || b.take("ann", "ann's phone", budgetAccount-budgetDevice) != nil || b.take("bob", "bob's laptop", budgetAll-budgetAccount) != nil {
		t.Fatal("there is room for all of them")
	}
	got := make(chan error, 1)
	go func() { got <- b.take("bob", "bob's laptop", 1<<20) }()
	select {
	case <-got:
		t.Fatal("there is no more")
	case <-time.After(50 * time.Millisecond):
	}
	b.give("ann", "ann's laptop", budgetDevice)
	if <-got != nil {
		t.Error("as soon as there is room, it goes on")
	}
	b.give("ann", "ann's phone", budgetAccount-budgetDevice)
	b.give("bob", "bob's laptop", budgetAll-budgetAccount)
	b.give("bob", "bob's laptop", 1<<20)
	if b.free != budgetAll || len(b.of) != 0 {
		t.Error("it's all back", b.free, b.of)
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
