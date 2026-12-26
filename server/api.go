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
	"strconv"
	"strings"
	"time"

	"golang.org/x/crypto/blake2b"
)

const (
	bodyMost     = 9_000_000  // bytes in one request
	pageMost     = 40_000_000 // and in one with a page of the register: the list of everything comes along, and this is enough for 500,000 things
	smallMost    = 160_000    // and in all others, whoever sends them. The longest is a first page
	envelopeMost = 2_100_000  // bytes in one envelope
	atOnce       = 500        // envelopes in one request
	answerMost   = 4_000_000  // about how many bytes of envelopes go into one answer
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
	store                       *Store
	accountBytes                int64
	log, proxied                bool
	logins                      *Logins
	challenges                  *Challenges
	rooms                       *Rooms
	strangers, signups, members *Share
	crowd                       Crowd
	big                         chan struct{} // so many large requests are read at once. The others wait
	accountMB                   int64
}

func newServer(store *Store, accountMB int64, log, proxied, unlimited bool) *Server {
	s := &Server{store: store, accountMB: accountMB, accountBytes: accountMB * 1_000_000, log: log, proxied: proxied, logins: &Logins{tokens: map[[32]byte]login{}, of: map[string][][32]byte{}},
		challenges: newChallenges(), rooms: &Rooms{rooms: map[string]*room{}}, big: make(chan struct{}, 3), crowd: Crowd{in: map[string]int{}}}
	if !unlimited {
		s.strangers, s.signups, s.members = newShare(120), newShare(10), newShare(600)
	}
	return s
}

// call is one request, on its way.
type call struct {
	*http.Request
	w               http.ResponseWriter
	from            string   // who a limit counts for
	most            int64    // bytes that may come with it
	account, device []byte   // set by member
	entered         []string // what it counts for, until the answer is out
}

type route struct {
	member bool
	most   int64
	do     func(*Server, *call) (any, error)
	heavy  bool // with the list of everything, which can have 30 MB
}

var routes = map[string]route{
	"GET /health":       {false, 0, (*Server).health, false},
	"POST /v1/accounts": {false, smallMost, (*Server).signUp, false}, "POST /v1/challenge": {false, smallMost, (*Server).challenge, false}, "POST /v1/login": {false, smallMost, (*Server).logIn, false},
	"GET /v1/pages": {true, 0, (*Server).pages, false}, "POST /v1/pages": {true, pageMost, (*Server).addPage, true}, "GET /v1/inventory": {true, 0, (*Server).inventory, true},
	"GET /v1/items": {true, 0, (*Server).items, false}, "POST /v1/items": {true, bodyMost, (*Server).putItems, false}, "POST /v1/receipt": {true, smallMost, (*Server).receipt, false},
	"POST /v1/rooms": {true, smallMost, (*Server).openRoom, false}, "GET /v1/room": {false, 0, (*Server).look, false}, "POST /v1/room": {false, smallMost, (*Server).say, false},
	"DELETE /v1/account": {true, 0, (*Server).delete, false},
}

func (s *Server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if r.URL.Path == "/" && (r.Method == "GET" || r.Method == "HEAD") {
		welcome(w)
		return
	}
	status, answer := 200, any(struct{}{})
	c := &call{Request: r, w: w, from: caller(r.RemoteAddr)}
	defer func() { // when the answer is out
		for _, who := range c.entered {
			s.crowd.leave(who)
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
	raw, ready := answer.(Ready)
	if !ready {
		raw, _ = json.Marshal(answer)
	}
	h := w.Header()
	h.Set("Content-Type", "application/json")
	h.Set("Content-Length", strconv.Itoa(len(raw)))
	h.Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	w.Write(raw)
}

func (s *Server) answer(c *call) (got any, err error) {
	w, r := c.w, c.Request
	defer func() {
		if p := recover(); p != nil {
			fmt.Fprintf(os.Stderr, "server trouble: %v\n%s", p, debug.Stack())
			got, err = nil, refuse(500, "server trouble")
		}
	}()
	route, known := routes[r.Method+" "+r.URL.Path]
	if !known {
		return nil, refuse(404, "no such thing")
	}
	c.most = route.most
	if s.proxied {
		if passed := r.Header.Values("X-Forwarded-For"); len(passed) > 0 { // the last one is what the proxy itself saw
			all := strings.Split(passed[len(passed)-1], ",")
			c.from = caller(strings.TrimSpace(all[len(all)-1]))
		}
	}
	large, patience := route.most > smallMost, 20*time.Second
	if large {
		patience = 5 * time.Minute
	}
	http.NewResponseController(w).SetReadDeadline(time.Now().Add(patience))
	if route.member { // before anything is read that somebody sent
		if err := s.member(c); err != nil {
			w.Header().Set("Connection", "close")
			return nil, err
		}
		if !s.enter(c, string(c.account), 8) || route.heavy && !s.enter(c, string(c.account)+" heavy", 2) {
			return nil, refuse(429, "slow down")
		}
	}
	if r.ContentLength > route.most {
		if route.member { // read to its end, or they never see the answer
			io.CopyN(io.Discard, r.Body, 2*pageMost)
		}
		w.Header().Set("Connection", "close")
		return nil, refuse(413, "too big")
	}
	if large && (r.ContentLength > 1_000_000 || r.ContentLength < 0) {
		s.big <- struct{}{}
		defer func() { <-s.big }()
	}
	return route.do(s, c)
}

func (s *Server) enter(c *call, who string, most int) bool {
	if !s.crowd.enter(who, most) {
		return false
	}
	c.entered = append(c.entered, who)
	return true
}

// read takes a request apart. What isn't as the protocol says is refused as a whole.
func (c *call) read(into any) error {
	var whole bytes.Buffer
	if c.ContentLength > 0 {
		whole.Grow(int(c.ContentLength) + bytes.MinRead)
	}
	_, err := whole.ReadFrom(http.MaxBytesReader(c.w, c.Body, c.most))
	raw := whole.Bytes()
	var long *http.MaxBytesError
	if errors.As(err, &long) {
		return refuse(413, "too big")
	}
	if err != nil || len(bytes.TrimSpace(raw)) == 0 || bytes.TrimSpace(raw)[0] != '{' || json.Unmarshal(raw, into) != nil {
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
	if err := s.members.take(string(who.account)); err != nil {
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
	Body   Bytes            `json:"body"`
	By     Bytes            `json:"by"`
	Sig    Bytes            `json:"sig"`
	Proofs map[string]Bytes `json:"proofs"`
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
		Account   Bytes  `json:"account"`
		N         Number `json:"n"`
		Epoch     Number `json:"epoch"`
		Inventory Bytes  `json:"inventory"`
		Devices   *[]struct {
			Sign Bytes `json:"sign"`
		} `json:"devices"`
		Ways *[]struct {
			Sign Bytes `json:"sign"`
		} `json:"ways"`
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
	var b struct {
		Invitation json.RawMessage `json:"invitation"`
		Page       *wirePage       `json:"page"`
	}
	if err := c.read(&b); err != nil {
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
	if err := c.read(&b); err != nil {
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
	if err := c.read(&b); err != nil {
		return nil, err
	}
	if len(b.Device) != 32 || len(b.Challenge) != 32 || len(b.Sig) != 64 || b.Account != nil && len(*b.Account) != 16 {
		return nil, nonsense
	}
	host := hostOf(c.Request)
	if !s.challenges.ours(b.Challenge) || !signed(b.Device, "sotto login 1", append(bytes.Clone(b.Challenge), host...), b.Sig) || !s.challenges.use(b.Challenge) {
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

func (s *Server) pages(c *call) (any, error) {
	after, err := c.after()
	if err != nil {
		return nil, err
	}
	got, n := []json.RawMessage{}, int64(0)
	err = s.store.see(func(tx *sql.Tx) error {
		if err := tx.QueryRow("SELECT n FROM accounts WHERE id=?", c.account).Scan(&n); err != nil {
			return err
		}
		rows, err := tx.Query("SELECT page FROM pages WHERE account=? AND n>? ORDER BY n LIMIT 200", c.account, after)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var p string
			if err := rows.Scan(&p); err != nil {
				return err
			}
			got = append(got, json.RawMessage(p))
		}
		return rows.Err()
	})
	return map[string]any{"pages": got, "page": n}, err
}

func (s *Server) inventory(c *call) (any, error) {
	var n int64
	var list []byte
	err := s.store.read.QueryRow("SELECT n, list FROM inventories WHERE account=?", c.account).Scan(&n, &list)
	if errors.Is(err, sql.ErrNoRows) {
		return map[string]any{"page": 0, "list": ""}, nil
	}
	out := fmt.Appendf(make([]byte, 0, len(list)*4/3+100), `{"page":%d,"list":"`, n)
	return Ready(append(strict.AppendEncode(out, list), `"}`...)), err
}

// addPage takes the next page, if nothing has changed since the device looked. The devices on it, and only they, may log in from now on.
func (s *Server) addPage(c *call) (any, error) {
	var b struct {
		Page *wirePage `json:"page"`
		List *Bytes    `json:"list"`
		Seq  Number    `json:"seq"`
	}
	if err := c.read(&b); err != nil {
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
	out := []byte(`{"items":[`)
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
		count, size, more := 0, 0, false
		for rows.Next() {
			if more = count == atOnce || size > answerMost; more {
				break
			}
			var id, envelope sql.RawBytes
			var version, epoch, at int64
			if err := rows.Scan(&id, &version, &epoch, &at, &envelope); err != nil {
				return err
			}
			if count++; count > 1 {
				out = append(out, ',')
			}
			size += len(envelope)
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

// putItems stores each envelope whose `over` is the version that is here now. The others are named in `behind`, with the version that is here.
func (s *Server) putItems(c *call) (any, error) {
	var b struct {
		Items *[]struct {
			ID       Bytes  `json:"id"`
			Version  Number `json:"version"`
			Over     Number `json:"over"`
			Epoch    Number `json:"epoch"`
			Envelope *Bytes `json:"envelope"`
		} `json:"items"`
	}
	if err := c.read(&b); err != nil {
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
	if len(*b.Items) > atOnce {
		return nil, refuse(413, "too big")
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
	if err := c.read(&b); err != nil {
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
	if err := s.signups.take(string(c.account)); err != nil {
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
	if err := c.read(&b); err != nil {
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
