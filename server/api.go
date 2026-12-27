// SPDX-License-Identifier: AGPL-3.0-or-later

package main

// What the server answers. What is sent and answered is described in docs/sync-protocol.md, and wire.go checks it before anything here sees it.
//
// The server checks who is asking, that changes come in order, and that nobody takes more than their share. It can't check what is inside an
// envelope, and doesn't try to: that's what the devices do.

import (
	"bytes"
	"crypto/ed25519"
	"crypto/rand"
	"database/sql"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"runtime/debug"
	"slices"
	"strconv"
	"strings"
	"time"
)

const (
	bodyMost        = 9_000_000 // bytes in one request
	answerMost      = 4_000_000 // about how many bytes of envelopes go into one answer
	devicesMost     = 100       // in one account
	accountsMost    = 5         // at the same time that go back to one invitation
	endedFor        = 30 * 24 * time.Hour
	requestsEach    = 20        // at once from one address. All devices of a house may have the same
	requestsAccount = 12        // and from one account. On top of that, each device always gets one through, whatever the others do
	strangersAtOnce = 600       // and from everybody who isn't logged in. The other places are for those who are
	large           = 1_000_000 // bytes in a request or an answer. Those need memory, so each account has one place for them that nobody can take. On top of that,
	largeAtOnce     = 12        // there are so many for all,
	largeEach       = 3         // and one account may have so many of them
	slowest         = 20_000
)

var largeWait = 10 * time.Second

// Refusal: the answer is no. `why` is a word for the app.
type Refusal struct {
	status int
	why    string
}

func (r *Refusal) Error() string { return r.why }

func refuse(status int, why string) *Refusal { return &Refusal{status, why} }

type Server struct {
	store                      *Store
	names                      []string // the names that this server is known to have. None: whatever the devices call it
	accountBytes               int64
	log, proxied               bool
	run                        []byte // new each time. The devices see from it that a backup may have been restored
	seal                       Seal   // of logins and challenges
	challenges, strange        *Once  // those that were used, and names that devices have called this server by without knowing it
	rooms                      *Rooms
	strangers, signups         *Share // for each caller
	devices, accounts, opening *Share // for each device, for all of an account on top of that, and for the rooms that it opens
	crowd                      Crowd
}

func newServer(store *Store, accountMB int64, log, proxied, unlimited bool, names []string) *Server {
	s := &Server{store: store, names: names, accountBytes: accountMB * 1_000_000, log: log, proxied: proxied, run: random(8), seal: newSeal(),
		challenges: newOnce(100_000, challengeFor+time.Minute), strange: newOnce(5, 24*time.Hour), rooms: &Rooms{rooms: map[string]*room{}}, crowd: Crowd{in: map[string]int{}}}
	if !unlimited {
		s.strangers, s.signups, s.devices, s.accounts, s.opening = newShare(120, 120), newShare(10, 10), newShare(60, 60), newShare(400, 400), newShare(10, 10)
	}
	return s
}

func random(n int) []byte {
	raw := make([]byte, n)
	rand.Read(raw)
	return raw
}

// call is one request, on its way.
type call struct {
	*http.Request
	w            http.ResponseWriter
	line         *http.ResponseController
	from         string   // who a limit counts for
	sent         []byte   // all that came with it, in the form that wire.go describes
	account, key []byte   // whose it is, if they are logged in
	done         bool     // all that was sent has been read
	later        []func() // when the answer is out
}

// route. member: only for those who are logged in. most, form: what may be sent, nothing if there is no form.
type route struct {
	member bool
	most   int64
	form   func([]byte) bool
	do     func(*Server, *call) ([]byte, error)
}

var routes = map[string]route{
	"GET /": {do: welcome}, "HEAD /": {do: welcome}, "GET /health": {do: (*Server).health},
	"POST /v3/challenge": {do: (*Server).challenge}, "POST /v3/login": {false, 200, is(32 + 32 + 64), (*Server).logIn}, "POST /v3/accounts": {false, 200, isSignUp, (*Server).signUp},
	"GET /v3/items": {member: true, do: (*Server).items}, "POST /v3/items": {true, bodyMost, isItems, (*Server).putItems}, "POST /v3/devices": {true, 200, is(32), (*Server).addDevice},
	"GET /v3/words": {member: true, do: (*Server).words}, "POST /v3/words": {true, 200, is(32 + boxSize), (*Server).putWords}, "DELETE /v3/account": {member: true, do: (*Server).end},
	"POST /v3/rooms": {true, 200, isRoom, (*Server).openRoom}, "POST /v3/room": {false, 200, isNote, (*Server).say}, "GET /v3/room": {do: (*Server).look},
}

func welcome(_ *Server, c *call) ([]byte, error) { return pageFor(c.w.Header()), nil }

func (s *Server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	c := &call{Request: r, w: w, line: http.NewResponseController(w), from: s.caller(r)}
	defer func() {
		for _, after := range c.later {
			after()
		}
	}()
	h, status := w.Header(), 200
	h.Set("Content-Type", "application/octet-stream")
	h.Set("Cache-Control", "no-store")
	answer, err := s.answer(c)
	if err != nil {
		var no *Refusal
		if !errors.As(err, &no) {
			fmt.Fprintln(os.Stderr, "server trouble:", err)
			no = refuse(500, "server trouble")
		}
		status = no.status
		answer, _ = json.Marshal(map[string]string{"error": no.why})
		h.Set("Content-Type", "application/json")
	}
	if s.log && r.URL.Path != "/health" {
		fmt.Fprintln(os.Stderr, strconv.Quote(r.Method), strconv.Quote(r.URL.Path), status) // never who, and never what
	}
	if r.ContentLength != 0 && !c.done { // something is still coming that nobody wants. It gets a moment, and then the line is cut
		h.Set("Connection", "close")
		c.line.SetReadDeadline(time.Now().Add(2 * time.Second))
	}
	h.Set("Content-Length", strconv.Itoa(len(answer)))
	begun := time.Now()
	c.line.SetWriteDeadline(begun.Add(patience(0)))
	w.WriteHeader(status)
	if r.Method == "HEAD" {
		return
	}
	for at := 0; at < len(answer); at += 64 << 10 { // piece by piece, so that somebody who doesn't fetch it doesn't hold it for long
		c.line.SetWriteDeadline(begun.Add(patience(int64(at))))
		if _, err := w.Write(answer[at:min(len(answer), at+64<<10)]); err != nil {
			return
		}
		c.line.Flush()
	}
}

// patience: how long somebody may take for so many bytes. A line that is slower than 20 KB in a second is taken for one that has stopped.
func patience(bytes int64) time.Duration {
	return min(20*time.Second+time.Duration(bytes)*time.Second/slowest, 5*time.Minute)
}

// caller is who the limits count for. Behind a proxy it is whom the proxy names, if it is one: something in the same house, and not anybody who writes that line.
func (s *Server) caller(r *http.Request) string {
	if passed := r.Header.Values("X-Forwarded-For"); s.proxied && len(passed) > 0 && inside(r.RemoteAddr) { // the last one is what the proxy itself saw
		all := strings.Split(passed[len(passed)-1], ",")
		return caller(strings.TrimSpace(all[len(all)-1]))
	}
	return caller(r.RemoteAddr)
}

// answer: who is asking, may they, is there room, is it as it should be. Only then is it looked at.
func (s *Server) answer(c *call) (got []byte, err error) {
	defer func() {
		if p := recover(); p != nil {
			fmt.Fprintf(os.Stderr, "server trouble: %v\n%s", p, debug.Stack())
			got, err = nil, refuse(500, "server trouble")
		}
	}()
	if !s.enter(c, "from "+c.from, requestsEach) {
		return nil, refuse(429, "slow down")
	}
	route, known := routes[c.Method+" "+c.URL.Path]
	if !route.member && !s.enter(c, "strangers", strangersAtOnce) {
		return nil, refuse(503, "busy")
	}
	if !known {
		return nil, refuse(404, "no such thing")
	}
	if route.member {
		if err := s.member(c); err != nil {
			return nil, err
		}
		if !s.enter(c, "device "+string(c.key), 1) && !s.enter(c, "account "+string(c.account), requestsAccount) {
			return nil, refuse(429, "slow down")
		}
	}
	if err := s.read(c, route.most); err != nil {
		return nil, err
	}
	if route.form != nil && !route.form(c.sent) || route.form == nil && len(c.sent) > 0 {
		return nil, refuse(400, "not understood")
	}
	return route.do(s, c)
}

func (s *Server) enter(c *call, who string, most int) bool {
	if !s.crowd.enter(who, most) {
		return false
	}
	c.later = append(c.later, func() { s.crowd.leave(who) })
	return true
}

// memory waits for a place, if this many bytes need one, and keeps it until the answer is out. Of the places for all, somebody first needs a share, so that nobody blocks others while they wait.
func (s *Server) memory(c *call, n int64) error {
	share := false
	for until := time.Now().Add(largeWait); n >= large && !s.enter(c, "large, its own "+string(c.account), 1); time.Sleep(largeWait / 100) {
		share = share || s.enter(c, "large "+string(c.account), largeEach)
		if share && s.enter(c, "large", largeAtOnce) {
			return nil
		}
		if time.Now().After(until) {
			return refuse(503, "busy")
		}
	}
	return nil
}

// read fetches what was sent. Members may take their time for as long as enough of it comes. Everybody else has the time that the web server gives for a whole request.
func (s *Server) read(c *call, most int64) error {
	from, size := io.Reader(c.Body), c.ContentLength
	if c.account != nil {
		from = &steady{c: c, begun: time.Now()}
	}
	if size > most || most == 0 && size != 0 {
		if c.account != nil && size > 0 { // to its end, or they never see the answer
			_, err := io.CopyN(io.Discard, from, min(size, 2*bodyMost))
			c.done = err == nil
		}
		return refuse(413, "too big")
	}
	if size < 0 {
		size = most
	}
	if err := s.memory(c, size); err != nil {
		return err
	}
	into := bytes.NewBuffer(make([]byte, 0, size+bytes.MinRead))
	n, err := into.ReadFrom(io.LimitReader(from, most+1))
	if n > most {
		return refuse(413, "too big")
	}
	if err != nil {
		return refuse(400, "not understood")
	}
	c.sent, c.done = into.Bytes(), true
	c.line.SetReadDeadline(time.Time{})
	return nil
}

type steady struct {
	c     *call
	begun time.Time
	got   int64
}

func (s *steady) Read(into []byte) (int, error) {
	s.c.line.SetReadDeadline(s.begun.Add(patience(s.got)))
	n, err := s.c.Body.Read(into)
	s.got += int64(n)
	return n, err
}

// member finds the account that is asking. An error if they aren't logged in, or it's gone since.
func (s *Server) member(c *call) error {
	token, _ := strict.DecodeString(strings.TrimPrefix(c.Header.Get("Authorization"), "Bearer "))
	if c.key = s.seal.open(token, 32); c.key == nil {
		return refuse(401, "log in")
	}
	account, err := s.store.accountOf(c.key)
	if err != nil {
		return err
	}
	if account == nil {
		return refuse(403, "unknown")
	}
	if s.devices.take(string(c.key)) != nil && s.accounts.take(string(account)) != nil {
		return refuse(429, "slow down")
	}
	c.account = account
	return nil
}

func (s *Server) health(c *call) ([]byte, error) {
	var n int
	err := s.store.read.QueryRow("SELECT COUNT(*) FROM (SELECT 1 FROM accounts LIMIT 1)").Scan(&n)
	return []byte(`{"ok":true}`), err
}

// --- accounts ----------------------------------------------------------------------------------------------------

// signUp makes an account, for an invitation, or for somebody who is logged in to one that they leave behind. That one ends with it.
func (s *Server) signUp(c *call) ([]byte, error) {
	if err := s.signups.take(c.from); err != nil {
		return nil, err
	}
	if !s.isMe(hostOf(c.Request)) { // nobody could log in afterwards, and the invitation would be gone
		return nil, refuse(403, "signature")
	}
	if c.Header.Get("Authorization") != "" {
		if err := s.member(c); err != nil {
			return nil, err
		}
	}
	account, device, words, box, invitation := c.sent[:16], c.sent[16:48], c.sent[48:80], c.sent[80:signUpSize], c.sent[signUpSize:]
	if there, err := s.store.accountOf(device); err != nil || bytes.Equal(there, account) { // the same request once more, because the answer got lost
		return nil, err
	}
	return nil, s.store.change(func(tx *sql.Tx) error {
		root := account
		if len(invitation) > 0 {
			if n, err := edit(tx, "DELETE FROM invitations WHERE code=? AND until>?", codeHash(string(invitation)), time.Now().Unix()); err != nil {
				return err
			} else if n == 0 {
				return refuse(403, "invitation")
			}
		} else if c.account == nil {
			return refuse(403, "invitation")
		} else {
			var n int
			if err := tx.QueryRow("SELECT root, (SELECT COUNT(*) FROM accounts WHERE root=a.root) FROM accounts a WHERE id=?", c.account).Scan(&root, &n); err != nil {
				return err
			}
			if n >= accountsMost {
				return refuse(403, "invitation")
			}
		}
		if err := each(tx, []any{"INSERT OR IGNORE INTO accounts(id, root) VALUES(?,?)", account, root}, []any{"INSERT OR IGNORE INTO members VALUES(?,?,NULL)", device, account},
			[]any{"INSERT OR IGNORE INTO members VALUES(?,?,?)", words, account, box}); err != nil {
			return err
		}
		_, err := edit(tx, "UPDATE accounts SET ended=? WHERE id=? AND ended=0", time.Now().Unix(), c.account)
		return err
	})
}

// each runs statements that all have to change something. If one doesn't, that number or key is somebody else's.
func each(tx *sql.Tx, all ...[]any) error {
	for _, q := range all {
		if n, err := edit(tx, q[0].(string), q[1:]...); err != nil {
			return err
		} else if n == 0 {
			return refuse(409, "taken")
		}
	}
	return nil
}

// edit runs one statement, and says how much it has changed.
func edit(tx *sql.Tx, q string, about ...any) (int64, error) {
	r, err := tx.Exec(q, about...)
	if err != nil {
		return 0, err
	}
	return r.RowsAffected()
}

// end empties the account. Its devices can log in for some time, to hear about it, and to begin another one.
func (s *Server) end(c *call) ([]byte, error) {
	err := s.store.change(func(tx *sql.Tx) error {
		for _, q := range []string{"DELETE FROM items WHERE account=?", "DELETE FROM members WHERE account=? AND box IS NOT NULL", "UPDATE accounts SET size=0, ended=CASE ended WHEN 0 THEN unixepoch() ELSE ended END WHERE id=?"} {
			if _, err := edit(tx, q, c.account); err != nil {
				return err
			}
		}
		return nil
	})
	s.store.tidy()
	return nil, err
}

func (s *Server) challenge(c *call) ([]byte, error) {
	if err := s.strangers.take(c.from); err != nil {
		return nil, err
	}
	return s.seal.put(random(8), challengeFor), nil
}

// hostOf is the name of the server as the device wrote it, without the port. A proxy has to pass it on.
func hostOf(r *http.Request) string {
	u, err := url.Parse("//" + r.Host)
	if err != nil {
		return ""
	}
	return strings.ToLower(u.Hostname())
}

// isMe: may a device call this server by that name?
func (s *Server) isMe(host string) bool {
	return len(s.names) == 0 || slices.Contains(s.names, strings.TrimSuffix(host, "."))
}

func (s *Server) logIn(c *call) ([]byte, error) {
	if err := s.strangers.take(c.from); err != nil {
		return nil, err
	}
	key, challenge, sig, host := c.sent[:32], c.sent[32:64], c.sent[64:], hostOf(c.Request)
	if s.seal.open(challenge, 8) == nil || !ed25519.Verify(key, slices.Concat([]byte("sotto login 1\x00"), challenge, []byte(host)), sig) || !s.challenges.first(challenge) {
		return nil, refuse(403, "signature")
	}
	account, err := s.store.accountOf(key)
	if err != nil {
		return nil, err
	}
	if !s.isMe(host) { // it has signed for another server, which passes this on to get in here. Or this server has a name that nobody has told it. Whoever runs it knows
		if account != nil && s.strange.first([]byte(host)) {
			fmt.Fprintf(os.Stderr, "A device was turned away, because it knows this server as %q. If that is a name of this server, add it: --url https://sync.example.com,https://other.example.com\n", host)
		}
		return nil, refuse(403, "signature")
	}
	if account == nil {
		return nil, refuse(403, "unknown")
	}
	return slices.Concat(s.seal.put(key, loginFor), s.run, account), s.store.sweep()
}

// addDevice lets one more key log in. Whether whoever has it can read anything is not for the server to say.
func (s *Server) addDevice(c *call) ([]byte, error) {
	there, err := s.store.accountOf(c.sent)
	if err != nil || bytes.Equal(there, c.account) {
		return nil, err
	}
	return nil, s.store.change(func(tx *sql.Tx) error {
		var n int
		if err := tx.QueryRow("SELECT COUNT(*) FROM members WHERE account=?", c.account).Scan(&n); err != nil {
			return err
		}
		if n >= devicesMost {
			return refuse(409, "too many")
		}
		return each(tx, []any{"INSERT OR IGNORE INTO members VALUES(?,?,NULL)", c.sent, c.account})
	})
}

func (s *Server) words(c *call) (box []byte, err error) {
	err = s.store.read.QueryRow("SELECT box FROM members WHERE account=? AND box IS NOT NULL", c.account).Scan(&box)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, refuse(404, "no words")
	}
	return box, err
}

func (s *Server) putWords(c *call) ([]byte, error) {
	return nil, s.store.change(func(tx *sql.Tx) error {
		if err := alive(tx, c.account); err != nil {
			return err
		}
		if _, err := edit(tx, "DELETE FROM members WHERE account=? AND box IS NOT NULL", c.account); err != nil {
			return err
		}
		return each(tx, []any{"INSERT OR IGNORE INTO members VALUES(?,?,?)", c.sent[:32], c.account, c.sent[32:]})
	})
}

// --- items -------------------------------------------------------------------------------------------------------

// items gives everything that changed after `after`, oldest change first.
func (s *Server) items(c *call) ([]byte, error) {
	after, err := strconv.ParseInt(c.URL.Query().Get("after"), 10, 64)
	if err != nil || after < 0 || after >= top {
		return nil, refuse(400, "not understood")
	}
	size, err := s.store.sizeAfter(c.account, after)
	if err == nil {
		err = s.memory(c, size)
	}
	if err != nil {
		return nil, err
	}
	out := make([]byte, 10, size+10)
	err = s.store.see(func(tx *sql.Tx) error {
		var ended bool
		var newest uint64
		if err := tx.QueryRow("SELECT ended>0, seq FROM accounts WHERE id=?", c.account).Scan(&ended, &newest); err != nil {
			return err
		}
		if ended {
			out[0] = 1
		}
		binary.BigEndian.PutUint64(out[2:], newest)
		rows, err := tx.Query("SELECT id, seq, envelope FROM items WHERE account=? AND seq>? ORDER BY seq", c.account, after)
		if err != nil {
			return err
		}
		defer rows.Close()
		for n := 0; rows.Next(); n++ {
			var id, envelope sql.RawBytes
			var seq uint64
			if err := rows.Scan(&id, &seq, &envelope); err != nil {
				return err
			}
			if n == atOnce || n > 0 && len(out)+28+len(envelope) > cap(out) { // something may have come in since it was measured. The rest comes when they ask again
				out[1] = 1
				break
			}
			out = binary.BigEndian.AppendUint64(append(out, id...), seq)
			out = append(binary.BigEndian.AppendUint32(out, uint32(len(envelope))), envelope...)
		}
		return errors.Join(rows.Err(), rows.Close())
	})
	return out, err
}

// putItems stores each item that replaces what is here now, and has room. It answers with the new number of each.
func (s *Server) putItems(c *call) (out []byte, err error) {
	return out, s.store.change(func(tx *sql.Tx) error {
		if err := alive(tx, c.account); err != nil {
			return err
		}
		var seq, size int64
		if err := tx.QueryRow("SELECT seq, size FROM accounts WHERE id=?", c.account).Scan(&seq, &size); err != nil {
			return err
		}
		for _, i := range changes(c.sent) {
			var here, was int64
			if err := tx.QueryRow("SELECT seq, LENGTH(envelope) + 100 FROM items WHERE account=? AND id=?", c.account, i.id).Scan(&here, &was); err != nil && !errors.Is(err, sql.ErrNoRows) {
				return err
			}
			more, number := int64(len(i.envelope))+100-was, uint64(0)
			switch {
			case here != i.over:
			case more > 0 && size+more > s.accountBytes: // what gets smaller always fits
				number = noRoom
			default:
				seq, size, number = seq+1, size+more, uint64(seq+1)
				if _, err := edit(tx, "INSERT OR REPLACE INTO items VALUES(?,?,?,?)", c.account, i.id, seq, i.envelope); err != nil {
					return err
				}
			}
			out = binary.BigEndian.AppendUint64(out, number)
		}
		_, err := edit(tx, "UPDATE accounts SET seq=?, size=? WHERE id=?", seq, size, c.account)
		return err
	})
}

// alive: an account that has ended takes nothing any more. Otherwise a device that was left behind could go on feeding those that haven't heard of it.
func alive(tx *sql.Tx, account []byte) error {
	var ended bool
	if err := tx.QueryRow("SELECT ended>0 FROM accounts WHERE id=?", account).Scan(&ended); err != nil {
		return err
	}
	if ended {
		return refuse(409, "ended")
	}
	return nil
}

// --- rooms: where two devices meet to let one of them in --------------------------------------------------------------

func (s *Server) openRoom(c *call) ([]byte, error) {
	if err := s.opening.take(string(c.account)); err != nil {
		return nil, err
	}
	return nil, s.rooms.open(string(c.sent))
}

func (s *Server) say(c *call) ([]byte, error) {
	if err := s.strangers.take(c.from); err != nil {
		return nil, err
	}
	return nil, s.rooms.say(string(c.sent[:8]), c.sent[8], c.sent[9:])
}

func (s *Server) look(c *call) ([]byte, error) {
	if err := s.strangers.take(c.from); err != nil {
		return nil, err
	}
	return s.rooms.look(c.URL.Query().Get("code"))
}
