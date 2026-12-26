// SPDX-License-Identifier: AGPL-3.0-or-later

package main

// What the server answers. Requests and answers are JSON, with bytes as base64url. The format is described in docs/sync-protocol.md.
//
// The server checks who is asking, that changes come in order, and that nobody takes more than their share. It can't check what is inside an
// envelope, and doesn't try to: that's what the devices do.

import (
	"bytes"
	"crypto/ed25519"
	"crypto/rand"
	"database/sql"
	"encoding/base64"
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
	"sync"
	"time"

	"golang.org/x/crypto/blake2b"
)

const (
	bodyMost     = 9_000_000  // bytes in one request
	pageMost     = 40_000_000 // and in one with a page of the register: the list of everything comes along, and this is enough for 500,000 things
	signUpMost   = 160_000    // and in the one that makes an account: a page as long as they get, and nothing else
	smallMost    = 60_000     // and in all others, whoever sends them
	envelopeMost = 2_100_000  // bytes in one envelope
	atOnce       = 500        // envelopes in one request
	answerMost   = 4_000_000  // about how many bytes of envelopes or pages go into one answer
	devicesMost  = 100
	top          = 1 << 52
)

// Refusal: the answer is no. `why` is a word for the app, `more` goes along with it.
type Refusal struct {
	status int
	why    string
	more   map[string]any
}

func (r *Refusal) Error() string { return r.why }

func refuse(status int, why string) *Refusal { return &Refusal{status: status, why: why} }

var nonsense = refuse(400, "not understood")

var strict = base64.RawURLEncoding.Strict()

func b64(raw []byte) string { return base64.RawURLEncoding.EncodeToString(raw) }

// Bytes are read only if they are written exactly as b64 would, so that there is one way to write everything.
type Bytes []byte

func (b *Bytes) UnmarshalJSON(raw []byte) error {
	if raw[0] == '"' && bytes.IndexByte(raw, '\\') < 0 { // straight from what was sent, because it can be long
		text := raw[1 : len(raw)-1]
		got := make([]byte, base64.RawURLEncoding.DecodedLen(len(text)))
		n, err := strict.Decode(got, text)
		if err != nil || bytes.ContainsAny(text, "\r\n") {
			return nonsense
		}
		*b = got[:n]
		return nil
	}
	var s *string
	if err := json.Unmarshal(raw, &s); err != nil {
		return err
	}
	if s == nil {
		*b = nil
		return nil
	}
	got, err := unb64(*s)
	*b = got
	return err
}

// Ready is an answer that is JSON already. The long ones are put together in one piece, or each would take several times its size.
type Ready []byte

func (b Bytes) MarshalJSON() ([]byte, error) { return json.Marshal(b64(b)) }

func unb64(s string) ([]byte, error) {
	got, err := strict.DecodeString(s)
	if err != nil || strings.ContainsAny(s, "\r\n") {
		return nil, nonsense
	}
	return got, nil
}

// few: has this array or object at most so many things in it? It is JSON for sure. They are counted before anything is made of them, because a few letters
// for each, such as "{},", become a hundred bytes of memory.
func few(raw []byte, most int) bool {
	depth, count, text, empty := 0, 1, false, true
	for i := 0; i < len(raw); i++ {
		switch c := raw[i]; {
		case text && c == '\\':
			i++
		case c == '"':
			text, empty = !text, false
		case text || c == ' ' || c == '\n' || c == '\r' || c == '\t':
		case c == '{' || c == '[':
			if depth++; depth > 1 {
				empty = false
			}
		case c == '}' || c == ']':
			depth--
		case c == ',' && depth == 1:
			if count++; count > most {
				return false
			}
		default:
			empty = false
		}
	}
	return empty || count <= most
}

// Number is a whole number from 0 up. A missing one stays nil.
type Number struct{ n *int64 }

func (n *Number) UnmarshalJSON(raw []byte) error {
	got, err := strconv.ParseInt(string(raw), 10, 64)
	if err != nil || got < 0 || got >= top {
		return nonsense
	}
	n.n = &got
	return nil
}

func numbers(all ...Number) bool {
	for _, n := range all {
		if n.n == nil {
			return false
		}
	}
	return true
}

func signed(device []byte, label string, body, sig []byte) bool {
	return len(device) == 32 && len(sig) == 64 && ed25519.Verify(device, append(append([]byte(label), 0), body...), sig)
}

type Server struct {
	store                    *Store
	names                    []string // the names that this server is known to have. None: whatever the devices call it
	accountMB, accountBytes  int64
	log, proxied             bool
	logins                   *Logins
	challenges               *Challenges
	rooms                    *Rooms
	strangers, signups       *Share // for each caller
	devices, accounts, doors *Share // for each device, for each account, and for the rooms that an account opens
	late                     *Share // pages of an account whose register is full
	crowd                    Crowd
	budget                   *Budget
	strange                  strangeNames
}

func newServer(store *Store, accountMB int64, log, proxied, unlimited bool, names []string) *Server {
	s := &Server{store: store, names: names, accountMB: accountMB, accountBytes: accountMB * 1_000_000, log: log, proxied: proxied, logins: &Logins{tokens: map[[32]byte]login{}, of: map[string][][32]byte{}},
		challenges: newChallenges(), rooms: &Rooms{rooms: map[string]*room{}}, crowd: Crowd{in: map[string]int{}}, budget: newBudget()}
	if !unlimited {
		s.strangers, s.signups, s.devices, s.accounts, s.doors = newShare(120, 120), newShare(10, 10), newShare(400, 400), newShare(1000, 1000), newShare(10, 10)
	}
	s.late = newShare(5, 1.0/60)
	return s
}

const (
	requestsEach    = 20  // at once from one address. All devices of a house may have the same
	requestsDevice  = 5   // and from one device,
	requestsAccount = 12  // and from one account
	strangersAtOnce = 600 // and from everybody who isn't logged in. The other places are for those who are
	slowest         = 20_000
)

// call is one request, on its way.
type call struct {
	*http.Request
	w               http.ResponseWriter
	line            *http.ResponseController
	from            string   // who a limit counts for
	most            int64    // bytes that may come with it
	account, device []byte   // set by member
	done            bool     // all that was sent has been read
	later           []func() // when the answer is out
}

type route struct {
	member bool
	most   int64
	do     func(*Server, *call) (any, error)
}

// Page is the answer for a browser.
type Page struct{}

var routes = map[string]route{
	"GET /": {false, 0, welcome}, "HEAD /": {false, 0, welcome}, "GET /health": {false, 0, (*Server).health},
	"POST /v1/accounts": {false, signUpMost, (*Server).signUp}, "POST /v1/challenge": {false, smallMost, (*Server).challenge}, "POST /v1/login": {false, smallMost, (*Server).logIn},
	"GET /v1/pages": {true, 0, (*Server).pages}, "POST /v1/pages": {true, pageMost, (*Server).addPage}, "GET /v1/inventory": {true, 0, (*Server).inventory},
	"GET /v1/items": {true, 0, (*Server).items}, "POST /v1/items": {true, bodyMost, (*Server).putItems}, "POST /v1/receipt": {true, smallMost, (*Server).receipt},
	"POST /v1/rooms": {true, smallMost, (*Server).openRoom}, "GET /v1/room": {false, 0, (*Server).look}, "POST /v1/room": {false, smallMost, (*Server).say},
	"DELETE /v1/account": {true, 0, (*Server).delete},
}

func welcome(*Server, *call) (any, error) { return Page{}, nil }

func (s *Server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	status, answer := 200, any(struct{}{})
	c := &call{Request: r, w: w, line: http.NewResponseController(w), from: s.caller(r)}
	defer func() { // when the answer is out
		for _, do := range c.later {
			do()
		}
	}()
	got, err := s.answer(c)
	var no *Refusal
	switch {
	case err == nil:
		if got != nil {
			answer = got
		}
	case errors.As(err, &no):
		more := map[string]any{"error": no.why}
		for k, v := range no.more {
			more[k] = v
		}
		status, answer = no.status, more
	default:
		fmt.Fprintln(os.Stderr, "server trouble:", err)
		status, answer = 500, map[string]any{"error": "server trouble"}
	}
	if s.log && r.URL.Path != "/health" {
		fmt.Fprintln(os.Stderr, strconv.Quote(r.Method), strconv.Quote(r.URL.Path), status) // never who, and never what
	}
	h := w.Header()
	if r.ContentLength != 0 && !c.done { // something is still coming that nobody wants. It gets a moment, and then the line is cut
		h.Set("Connection", "close")
		c.line.SetReadDeadline(time.Now().Add(2 * time.Second))
	}
	raw, ready := answer.(Ready)
	if _, page := answer.(Page); page {
		raw, ready = pageFor(h), true
	} else {
		h.Set("Content-Type", "application/json")
		h.Set("Cache-Control", "no-store")
	}
	if !ready {
		raw, _ = json.Marshal(answer)
	}
	h.Set("Content-Length", strconv.Itoa(len(raw)))
	begun := time.Now()
	c.line.SetWriteDeadline(begun.Add(patience(0)))
	w.WriteHeader(status)
	if r.Method == "HEAD" {
		return
	}
	for at := 0; at < len(raw); at += 64 << 10 { // piece by piece, so that somebody who doesn't fetch it doesn't hold it for long
		c.line.SetWriteDeadline(begun.Add(patience(int64(at))))
		if _, err := w.Write(raw[at:min(len(raw), at+64<<10)]); err != nil {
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

func (s *Server) answer(c *call) (got any, err error) {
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
	c.most = route.most
	if route.member { // before anything is read that somebody sent
		if err := s.member(c); err != nil {
			return nil, err
		}
		if !s.enter(c, "device "+string(c.account)+string(c.device), requestsDevice) || !s.enter(c, "account "+string(c.account), requestsAccount) {
			return nil, refuse(429, "slow down")
		}
	}
	if c.ContentLength > route.most {
		if route.member { // read to its end, or they never see the answer
			_, err := io.CopyN(io.Discard, c.body(), min(c.ContentLength, 2*pageMost))
			c.done = err == nil
		}
		return nil, refuse(413, "too big")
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

// room waits until there is memory for this many bytes, and keeps it until the answer is out.
func (s *Server) room(c *call, n int64) error {
	if n < 1_000_000 {
		return nil
	}
	account, device := "account "+string(c.account), "device "+string(c.account)+string(c.device)
	if err := s.budget.take(account, device, n); err != nil {
		return err
	}
	c.later = append(c.later, func() { s.budget.give(account, device, n) })
	return nil
}

// body reads what a member sends for as long as enough of it comes. Everybody else has the time that the web server gives for a whole request.
func (c *call) body() io.Reader { return &steady{c: c, begun: time.Now()} }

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

// read takes a request apart. What isn't as the protocol says is refused as a whole.
func (s *Server) read(c *call, into any) error {
	var from io.Reader = c.Body
	size := c.ContentLength
	if c.account != nil {
		from = c.body()
		if size < 0 {
			size = c.most
		}
		if err := s.room(c, 3*size); err != nil { // as text, as bytes, and once more on its way into the database
			return err
		}
	}
	var whole bytes.Buffer
	if size > 0 && c.account != nil {
		whole.Grow(int(size) + bytes.MinRead)
	}
	n, err := whole.ReadFrom(io.LimitReader(from, c.most+1))
	if n > c.most {
		return refuse(413, "too big")
	}
	if err != nil {
		return nonsense
	}
	c.done = true
	c.line.SetReadDeadline(time.Time{})
	raw := bytes.TrimSpace(whole.Bytes())
	if len(raw) == 0 || raw[0] != '{' {
		return nonsense
	}
	var no *Refusal
	if err := json.Unmarshal(raw, into); errors.As(err, &no) {
		return no
	} else if err != nil {
		return nonsense
	}
	return nil
}

func (c *call) after() (int64, error) {
	s := c.URL.Query().Get("after")
	if s == "" {
		return 0, nil
	}
	n, err := strconv.ParseInt(s, 10, 64)
	if err != nil {
		return 0, nonsense
	}
	return n, nil
}

// member finds the account and device that are asking. An error if they aren't logged in, or were removed since.
func (s *Server) member(c *call) error {
	who, ok := s.logins.who(strings.TrimPrefix(c.Header.Get("Authorization"), "Bearer "))
	if !ok {
		return refuse(401, "log in")
	}
	if err := errors.Join(s.devices.take(string(who.account)+string(who.device)), s.accounts.take(string(who.account))); err != nil {
		return err
	}
	active := false
	err := s.store.read.QueryRow("SELECT active FROM devices WHERE account=? AND device=?", who.account, who.device).Scan(&active)
	if errors.Is(err, sql.ErrNoRows) {
		return refuse(403, "unknown")
	}
	if err == nil && !active {
		return refuse(403, "removed")
	}
	c.account, c.device = who.account, who.device
	return err
}

func (s *Server) health(c *call) (any, error) {
	var n int
	err := s.store.read.QueryRow("SELECT COUNT(*) FROM (SELECT 1 FROM accounts LIMIT 1)").Scan(&n)
	return map[string]any{"ok": true}, err
}

// --- signing up and logging in -----------------------------------------------------------------------------------

type wirePage struct {
	Body   Bytes  `json:"body"`
	By     Bytes  `json:"by"`
	Sig    Bytes  `json:"sig"`
	Proofs proofs `json:"proofs"`
}

// UnmarshalJSON: no page is longer than this, and most of it is one text.
func (w *wirePage) UnmarshalJSON(raw []byte) error {
	type plain wirePage
	if len(raw) > signUpMost {
		return refuse(413, "too big")
	}
	return json.Unmarshal(raw, (*plain)(w))
}

type proofs map[string]Bytes

func (p *proofs) UnmarshalJSON(raw []byte) error {
	type plain proofs
	if !few(raw, devicesMost) {
		return nonsense
	}
	return json.Unmarshal(raw, (*plain)(p))
}

// members are the devices or the ways in on a page.
type members []struct {
	Sign Bytes `json:"sign"`
}

func (m *members) UnmarshalJSON(raw []byte) error {
	type plain members
	if !few(raw, devicesMost) {
		return nonsense
	}
	return json.Unmarshal(raw, (*plain)(m))
}

type page struct {
	by        []byte
	who       [][]byte
	account   []byte
	n, epoch  int64
	inventory []byte
	proofs    int
	keep      string
}

func (p *page) has(device []byte) bool {
	for _, d := range p.who {
		if bytes.Equal(d, device) {
			return true
		}
	}
	return false
}

// open takes the few things from a page that the server needs: who may log in from now on. It checks that the page is signed, not whether it makes sense.
func (w *wirePage) open() (*page, error) {
	if w == nil || w.Proofs == nil || len(w.Body) > 100_000 || len(w.Proofs) > devicesMost || !signed(w.By, "sotto page 1", w.Body, w.Sig) {
		return nil, nonsense
	}
	var b struct {
		Account   Bytes    `json:"account"`
		N         Number   `json:"n"`
		Epoch     Number   `json:"epoch"`
		Inventory Bytes    `json:"inventory"`
		Devices   *members `json:"devices"`
		Ways      *members `json:"ways"`
	}
	if json.Unmarshal(w.Body, &b) != nil || !numbers(b.N, b.Epoch) || len(b.Account) != 16 || len(b.Inventory) != 32 || b.Devices == nil || b.Ways == nil {
		return nil, nonsense
	}
	p := &page{by: w.By, account: b.Account, n: *b.N.n, epoch: *b.Epoch.n, inventory: b.Inventory, proofs: len(w.Proofs)}
	for _, d := range append(*b.Devices, *b.Ways...) {
		if len(d.Sign) != 32 {
			return nil, nonsense
		}
		p.who = append(p.who, d.Sign)
	}
	if len(p.who) == 0 || len(p.who) > devicesMost {
		return nil, nonsense
	}
	for way, sig := range w.Proofs {
		key, err := unb64(way)
		if err != nil || !signed(key, "sotto way 1", w.Body, sig) {
			return nil, nonsense
		}
	}
	keep, err := json.Marshal(w)
	p.keep = string(keep)
	return p, err
}

// each runs statements one after the other, until one fails.
func each(tx *sql.Tx, all ...[]any) error {
	for _, q := range all {
		if _, err := tx.Exec(q[0].(string), q[1:]...); err != nil {
			return err
		}
	}
	return nil
}

func keepPage(tx *sql.Tx, p *page, listed []byte) error {
	for _, d := range p.who { // everybody's public keys can be known to somebody else, who could list them in an account of their own and so lock them out
		var elsewhere bool
		if err := tx.QueryRow("SELECT EXISTS(SELECT 1 FROM devices WHERE device=? AND account<>?)", d, p.account).Scan(&elsewhere); err != nil || elsewhere {
			return errors.Join(err, nonsense)
		}
	}
	do := [][]any{{"INSERT INTO pages VALUES(?,?,?)", p.account, p.n, p.keep}, {"UPDATE devices SET active=0 WHERE account=?", p.account}}
	for _, d := range p.who {
		do = append(do, []any{"INSERT INTO devices VALUES(?,?,1) ON CONFLICT DO UPDATE SET active=1", d, p.account})
	}
	do = append(do, []any{"DELETE FROM receipts WHERE account=? AND device NOT IN (SELECT device FROM devices WHERE account=? AND active)", p.account, p.account},
		[]any{"DELETE FROM inventories WHERE account=?", p.account})
	if listed != nil {
		do = append(do, []any{"INSERT INTO inventories VALUES(?,?,?)", p.account, p.n, listed})
	}
	return each(tx, do...)
}

func (s *Server) signUp(c *call) (any, error) {
	if err := s.signups.take(c.from); err != nil {
		return nil, err
	}
	if host := hostOf(c.Request); !s.isMe(host) { // nobody could log in afterwards, and the invitation would be gone
		return nil, &Refusal{403, "signature", map[string]any{"host": host}}
	}
	var b struct {
		Invitation json.RawMessage `json:"invitation"`
		Page       *wirePage       `json:"page"`
	}
	if err := s.read(c, &b); err != nil {
		return nil, err
	}
	p, err := b.Page.open()
	if err != nil || b.Invitation == nil {
		return nil, nonsense
	}
	if p.n != 1 || p.epoch != 1 || !p.has(p.by) || len(p.who) != 1+p.proofs {
		return nil, nonsense
	}
	var code string
	if json.Unmarshal(b.Invitation, &code) != nil {
		code = ""
	}
	return nil, s.store.change(func(tx *sql.Tx) error {
		r, err := tx.Exec("DELETE FROM invitations WHERE code=? AND until>?", codeHash(code), time.Now().Unix())
		if err != nil {
			return err
		}
		if n, _ := r.RowsAffected(); n == 0 {
			return refuse(403, "invitation")
		}
		var there int
		if err := tx.QueryRow("SELECT COUNT(*) FROM accounts WHERE id=?", p.account).Scan(&there); err != nil || there > 0 {
			return errors.Join(err, nonsense)
		}
		if err := each(tx, []any{"INSERT INTO accounts(id, n, epoch) VALUES(?,1,1)", p.account}); err != nil {
			return err
		}
		return keepPage(tx, p, []byte{})
	})
}

func (s *Server) challenge(c *call) (any, error) {
	if err := s.strangers.take(c.from); err != nil {
		return nil, err
	}
	var b struct{}
	if err := s.read(c, &b); err != nil {
		return nil, err
	}
	return map[string]any{"challenge": b64(s.challenges.make())}, nil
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

// strangeNames says in the log, once for each, under which other names devices of an account here have come. Whoever runs the server knows whether they are theirs.
type strangeNames struct {
	mu   sync.Mutex
	told map[string]bool
}

func (t *strangeNames) tell(store *Store, device []byte, name string) {
	var known bool
	if store.read.QueryRow("SELECT EXISTS(SELECT 1 FROM devices WHERE device=? AND active)", device).Scan(&known) != nil || !known {
		return
	}
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.told == nil {
		t.told = map[string]bool{}
	}
	if len(t.told) < 5 && !t.told[name] {
		t.told[name] = true
		fmt.Fprintf(os.Stderr, "A device was turned away, because it knows this server as %q. If that is a name of this server, add it: --url https://sync.example.com,https://other.example.com\n", name)
	}
}

func (s *Server) logIn(c *call) (any, error) {
	if err := s.strangers.take(c.from); err != nil {
		return nil, err
	}
	var b struct {
		Account   *Bytes `json:"account"` // apps before 0.10 don't say which one they mean
		Device    Bytes  `json:"device"`
		Challenge Bytes  `json:"challenge"`
		Sig       Bytes  `json:"sig"`
	}
	if err := s.read(c, &b); err != nil {
		return nil, err
	}
	if len(b.Device) != 32 || len(b.Challenge) != 32 || len(b.Sig) != 64 || b.Account != nil && len(*b.Account) != 16 {
		return nil, nonsense
	}
	host := hostOf(c.Request)
	if !s.challenges.ours(b.Challenge) || !signed(b.Device, "sotto login 1", append(bytes.Clone(b.Challenge), host...), b.Sig) || !s.challenges.use(b.Challenge) {
		return nil, &Refusal{403, "signature", map[string]any{"host": host}}
	}
	if !s.isMe(host) {
		// It has signed for another server, which passes this on to get in here. Or this server has a name that nobody has told it.
		s.strange.tell(s.store, b.Device, host)
		return nil, &Refusal{403, "signature", map[string]any{"host": host}}
	}
	var account, only []byte
	var active bool
	if b.Account != nil {
		only = *b.Account
	}
	err := s.store.read.QueryRow("SELECT account, active FROM devices WHERE device=? AND (? IS NULL OR account=?) ORDER BY active DESC", []byte(b.Device), only, only).Scan(&account, &active)
	if errors.Is(err, sql.ErrNoRows) {
		return nil, refuse(403, "unknown")
	}
	if err != nil {
		return nil, err
	}
	if !active {
		return nil, refuse(403, "removed")
	}
	raw := make([]byte, 32)
	rand.Read(raw)
	token := b64(raw)
	s.logins.add(token, account, b.Device)
	return map[string]any{"token": token, "account": b64(account)}, nil
}

// --- the register ------------------------------------------------------------------------------------------------

// fits finds out how much a long answer will take, before any of it is fetched, and waits for the memory. sizes: how long each row is, in their order.
func (s *Server) fits(c *call, most int, sizes string, about ...any) (whole int64, err error) {
	rows, err := s.store.read.Query(sizes, about...)
	if err != nil {
		return 0, err
	}
	defer rows.Close()
	for n := 0; rows.Next() && n < most && whole <= answerMost; n++ {
		var size int64
		if err := rows.Scan(&size); err != nil {
			return 0, err
		}
		whole += size
	}
	return whole, errors.Join(rows.Err(), rows.Close(), s.room(c, 3*whole)) // as it is stored, as it is answered, and what is left behind on the way
}

func (s *Server) pages(c *call) (any, error) {
	const most = 200
	after, err := c.after()
	if err != nil {
		return nil, err
	}
	whole, err := s.fits(c, most, "SELECT octet_length(page) FROM pages WHERE account=? AND n>? ORDER BY n", c.account, after)
	if err != nil {
		return nil, err
	}
	out := append(make([]byte, 0, whole+most+100), `{"pages":[`...)
	err = s.store.see(func(tx *sql.Tx) error {
		var n int64
		if err := tx.QueryRow("SELECT n FROM accounts WHERE id=?", c.account).Scan(&n); err != nil {
			return err
		}
		rows, err := tx.Query("SELECT page FROM pages WHERE account=? AND n>? ORDER BY n LIMIT ?", c.account, after, most)
		if err != nil {
			return err
		}
		defer rows.Close()
		size := int64(0)
		for i := 0; rows.Next(); i++ {
			var p sql.RawBytes
			if err := rows.Scan(&p); err != nil {
				return err
			}
			if size += int64(len(p)); i > 0 && size > whole { // the rest comes when they ask again
				break
			}
			if i > 0 {
				out = append(out, ',')
			}
			out = append(out, p...)
		}
		out = fmt.Appendf(out, `],"page":%d}`, n)
		return errors.Join(rows.Err(), rows.Close())
	})
	return Ready(out), err
}

func (s *Server) inventory(c *call) (any, error) {
	whole, err := s.fits(c, 1, "SELECT octet_length(list) FROM inventories WHERE account=?", c.account)
	if err != nil {
		return nil, err
	}
	out := append(make([]byte, 0, whole*4/3+200), `{"page":0,"list":""}`...)
	err = s.store.see(func(tx *sql.Tx) error {
		rows, err := tx.Query("SELECT n, list FROM inventories WHERE account=? AND octet_length(list)<=?", c.account, whole)
		if err != nil {
			return err
		}
		defer rows.Close()
		if rows.Next() {
			var n int64
			var list sql.RawBytes
			if err := rows.Scan(&n, &list); err != nil {
				return err
			}
			out = append(strict.AppendEncode(fmt.Appendf(out[:0], `{"page":%d,"list":"`, n), list), `"}`...)
		}
		return errors.Join(rows.Err(), rows.Close())
	})
	return Ready(out), err
}

const (
	registerFree = 5_000_000 // bytes for the pages of each account, and a fiftieth of what it may store on top. A page has two or three thousand
	pagesFree    = 5000
)

// registerHas: is there room for this page? The register isn't counted with the envelopes, because somebody whose account is full must be able to remove a stolen
// device and to change the phrase. It has limits of its own. Of the lists of everything only the newest is kept, so 30 MB are the most that they take. When they are reached, a page that takes somebody away is still accepted, always. So nobody who gets hold of
// one device can fill the register to stay in. Any other page is then accepted a few times, and after that once an hour.
func (s *Server) registerHas(tx *sql.Tx, c *call, p *page) error {
	var bytes, pages, active int64
	if err := tx.QueryRow("SELECT COALESCE(SUM(octet_length(page)), 0), COUNT(*), (SELECT COUNT(*) FROM devices WHERE account=?1 AND active) FROM pages WHERE account=?1",
		c.account).Scan(&bytes, &pages, &active); err != nil {
		return err
	}
	if bytes < registerFree+s.accountBytes/50 && pages < pagesFree {
		return nil
	}
	known := map[string]bool{}
	for _, d := range p.who {
		known[string(d)] = true
	}
	if int64(len(known)) < active {
		s.late.give(string(c.account), 2) // for a new phrase after that
		return nil
	}
	if s.late.take(string(c.account)) != nil {
		return &Refusal{507, "full", map[string]any{"mb": s.accountMB}}
	}
	return nil
}

// addPage takes the next page, if nothing has changed since the device looked. The devices on it, and only they, may log in from now on.
func (s *Server) addPage(c *call) (any, error) {
	var b struct {
		Page *wirePage `json:"page"`
		List *Bytes    `json:"list"`
		Seq  Number    `json:"seq"`
	}
	if err := s.read(c, &b); err != nil {
		return nil, err
	}
	p, err := b.Page.open()
	if err != nil || !numbers(b.Seq) || !bytes.Equal(p.account, c.account) {
		return nil, nonsense
	}
	var listed []byte
	if b.List != nil {
		listed = *b.List
		if h := blake2b.Sum256(listed); !bytes.Equal(h[:], p.inventory) {
			return nil, nonsense
		}
	}
	return nil, s.store.change(func(tx *sql.Tx) error {
		var n, seq, epoch int64
		var active bool
		if err := s.registerHas(tx, c, p); err != nil {
			return err
		}
		if err := tx.QueryRow("SELECT n, seq, epoch FROM accounts WHERE id=?", c.account).Scan(&n, &seq, &epoch); err != nil {
			return err
		}
		if p.n != n+1 || *b.Seq.n != seq {
			return refuse(409, "changed")
		}
		if err := tx.QueryRow("SELECT active FROM devices WHERE account=? AND device=?", c.account, p.by).Scan(&active); err != nil && !errors.Is(err, sql.ErrNoRows) {
			return err
		}
		if !active || p.epoch != epoch && p.epoch != epoch+1 {
			return nonsense
		}
		if err := keepPage(tx, p, listed); err != nil {
			return err
		}
		return each(tx, []any{"UPDATE accounts SET n=?, epoch=? WHERE id=?", p.n, p.epoch, c.account})
	})
}

// --- envelopes ---------------------------------------------------------------------------------------------------

// items gives everything that changed after `after`, oldest change first, and what the other devices last signed for.
func (s *Server) items(c *call) (any, error) {
	after, err := c.after()
	if err != nil {
		return nil, err
	}
	whole, err := s.fits(c, atOnce, "SELECT octet_length(envelope) FROM items WHERE account=? AND seq>? ORDER BY seq", c.account, after)
	if err != nil {
		return nil, err
	}
	out := append(make([]byte, 0, whole*4/3+10_000), `{"items":[`...)
	err = s.store.see(func(tx *sql.Tx) error {
		var n, seq int64
		if err := tx.QueryRow("SELECT n, seq FROM accounts WHERE id=?", c.account).Scan(&n, &seq); err != nil {
			return err
		}
		rows, err := tx.Query("SELECT id, version, epoch, seq, envelope FROM items WHERE account=? AND seq>? ORDER BY seq LIMIT ?", c.account, after, atOnce+1)
		if err != nil {
			return err
		}
		defer rows.Close()
		count, size, more := 0, int64(0), false
		for rows.Next() {
			var id, envelope sql.RawBytes
			var version, epoch, at int64
			if err := rows.Scan(&id, &version, &epoch, &at, &envelope); err != nil {
				return err
			}
			if size += int64(len(envelope)); count == atOnce || count > 0 && size > whole { // something may have come in since it was measured
				more = true
				break
			}
			if count++; count > 1 {
				out = append(out, ',')
			}
			out = fmt.Appendf(out, `{"id":"%s","version":%d,"epoch":%d,"seq":%d,"envelope":"`, b64(id), version, epoch, at)
			out = append(strict.AppendEncode(out, envelope), `"}`...)
		}
		if err := errors.Join(rows.Err(), rows.Close()); err != nil {
			return err
		}
		out = fmt.Appendf(out, `],"more":%t,"seq":%d,"page":%d,"receipts":[`, more, seq, n)
		said, err := tx.Query("SELECT receipt FROM receipts WHERE account=?", c.account)
		if err != nil {
			return err
		}
		defer said.Close()
		for i := 0; said.Next(); i++ {
			var r sql.RawBytes
			if err := said.Scan(&r); err != nil {
				return err
			}
			if i > 0 {
				out = append(out, ',')
			}
			out = append(out, r...)
		}
		out = append(out, "]}"...)
		return said.Err()
	})
	return Ready(out), err
}

// changes are the envelopes in one request.
type changes []struct {
	ID       Bytes  `json:"id"`
	Version  Number `json:"version"`
	Over     Number `json:"over"`
	Epoch    Number `json:"epoch"`
	Envelope *Bytes `json:"envelope"`
}

func (i *changes) UnmarshalJSON(raw []byte) error {
	type plain changes
	if !few(raw, atOnce) {
		return refuse(413, "too big")
	}
	return json.Unmarshal(raw, (*plain)(i))
}

// putItems stores each envelope whose `over` is the version that is here now. The others are named in `behind`, with the version that is here.
func (s *Server) putItems(c *call) (any, error) {
	var b struct {
		Items *changes `json:"items"`
	}
	if err := s.read(c, &b); err != nil {
		return nil, err
	}
	if b.Items == nil {
		return nil, nonsense
	}
	for _, i := range *b.Items {
		if len(i.ID) != 16 || !numbers(i.Version, i.Over, i.Epoch) || i.Envelope == nil {
			return nil, nonsense
		}
		if len(*i.Envelope) > envelopeMost || *i.Version.n <= *i.Over.n {
			return nil, refuse(413, "too big")
		}
	}
	type did struct {
		ID  Bytes `json:"id"`
		Seq int64 `json:"seq"`
	}
	type late struct {
		ID      Bytes `json:"id"`
		Version int64 `json:"version"`
	}
	done, behind := []did{}, []late{}
	var seq int64
	err := s.store.change(func(tx *sql.Tx) error {
		var epoch, before int64
		if err := tx.QueryRow("SELECT epoch, seq, size FROM accounts WHERE id=?", c.account).Scan(&epoch, &seq, &before); err != nil {
			return err
		}
		size := before
		for _, i := range *b.Items {
			if *i.Epoch.n != epoch {
				return refuse(409, "page") // the content key was changed: look at the register first
			}
		}
		for _, i := range *b.Items {
			var here, length int64
			err := tx.QueryRow("SELECT version, LENGTH(envelope) + 100 FROM items WHERE account=? AND id=?", c.account, []byte(i.ID)).Scan(&here, &length)
			if err != nil && !errors.Is(err, sql.ErrNoRows) {
				return err
			}
			if here != *i.Over.n {
				behind = append(behind, late{i.ID, here})
				continue
			}
			seq, size = seq+1, size+int64(len(*i.Envelope))+100-length
			if err := each(tx, []any{"INSERT OR REPLACE INTO items VALUES(?,?,?,?,?,?)", c.account, []byte(i.ID), *i.Version.n, *i.Epoch.n, seq, append([]byte{}, *i.Envelope...)}); err != nil {
				return err
			}
			done = append(done, did{i.ID, seq})
		}
		if size > s.accountBytes && size > before {
			return &Refusal{507, "full", map[string]any{"mb": s.accountMB}}
		}
		return each(tx, []any{"UPDATE accounts SET seq=?, size=? WHERE id=?", seq, size, c.account})
	})
	return map[string]any{"done": done, "behind": behind, "seq": seq}, err
}

func (s *Server) receipt(c *call) (any, error) {
	var b struct {
		Body Bytes `json:"body"`
		Sig  Bytes `json:"sig"`
	}
	if err := s.read(c, &b); err != nil {
		return nil, err
	}
	var r struct {
		Device Bytes `json:"device"`
	}
	if len(b.Body) > 2000 || json.Unmarshal(b.Body, &r) != nil || !bytes.Equal(r.Device, c.device) || !signed(c.device, "sotto receipt 1", b.Body, b.Sig) {
		return nil, nonsense
	}
	keep, _ := json.Marshal(b)
	return nil, s.store.change(func(tx *sql.Tx) error {
		return each(tx, []any{"INSERT OR REPLACE INTO receipts VALUES(?,?,?)", c.account, c.device, string(keep)})
	})
}

// --- rooms: where two devices meet to let one of them in --------------------------------------------------------------

func (s *Server) openRoom(c *call) (any, error) {
	if err := s.doors.take(string(c.account)); err != nil {
		return nil, err
	}
	code := newCode(8)
	return map[string]any{"room": code}, s.rooms.open(code)
}

func (s *Server) say(c *call) (any, error) {
	if err := s.strangers.take(c.from); err != nil {
		return nil, err
	}
	var b struct{ Room, Name, Note *string }
	if err := s.read(c, &b); err != nil {
		return nil, err
	}
	if b.Room == nil || b.Name == nil || b.Note == nil || len(*b.Note) > 4000 || !strings.Contains(" commit there new hello welcome no ", " "+*b.Name+" ") || strings.Contains(*b.Name, " ") {
		return nil, nonsense
	}
	return nil, s.rooms.say(*b.Room, *b.Name, *b.Note)
}

func (s *Server) look(c *call) (any, error) {
	if err := s.strangers.take(c.from); err != nil {
		return nil, err
	}
	notes, err := s.rooms.look(c.URL.Query().Get("room"))
	return map[string]any{"notes": notes}, err
}

// delete takes away the whole account, with everything in it.
func (s *Server) delete(c *call) (any, error) {
	err := s.store.change(func(tx *sql.Tx) error { return each(tx, []any{"DELETE FROM accounts WHERE id=?", c.account}) })
	s.store.tidy()
	return nil, err
}
