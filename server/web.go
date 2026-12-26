// SPDX-License-Identifier: AGPL-3.0-or-later

package main

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	_ "embed"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"net/netip"
	"net/url"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"golang.org/x/crypto/acme"
	"golang.org/x/crypto/acme/autocert"
	_ "golang.org/x/crypto/x509roots/fallback" // a small container may have no list of certificate authorities
)

//go:embed welcome.html
var welcomePage string

// pageFor is what a browser gets.
func pageFor(h http.Header) []byte {
	h.Set("Content-Type", "text/html; charset=utf-8")
	h.Set("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
	h.Set("X-Content-Type-Options", "nosniff")
	h.Set("Referrer-Policy", "no-referrer")
	return []byte(strings.NewReplacer("{version}", version, "{source}", source).Replace(welcomePage))
}

func web(handler http.Handler) *http.Server {
	return &http.Server{Handler: handler, ReadHeaderTimeout: 10 * time.Second, ReadTimeout: 20 * time.Second, WriteTimeout: 30 * time.Second, IdleTimeout: 20 * time.Second, // from the first byte. Members get more, see steady
		MaxHeaderBytes: 16_000, TLSNextProto: map[string]func(*http.Server, *tls.Conn, http.Handler){}, // one request at a time on each connection, so that connections can be counted
		ErrorLog: log.New(io.Discard, "", 0)} // what it writes can hold addresses
}

func (s *Settings) serve() error {
	ports := []string{s.listen}
	if s.domain != "" {
		ports = []string{":443", ":80"}
	}
	doors := []net.Listener{}
	for _, port := range ports { // before the rights are given up
		l, err := net.Listen("tcp", port)
		if errors.Is(err, syscall.EACCES) {
			return errors.New("ports 80 and 443 need the administrator's rights. Put sudo in front, or let it run as a service: sudo ./librewispr-server install --domain " + s.domain)
		}
		if errors.Is(err, syscall.EADDRINUSE) {
			if s.domain == "" {
				return fmt.Errorf("another program already uses %s. Choose another port, such as --listen :8123", port)
			}
			return fmt.Errorf("another program already uses port %s. If that is a web server, let it pass this name on, and use --url instead of --domain", port[1:])
		}
		if err != nil {
			return err
		}
		doors = append(doors, newDoor(l, 1000, 40, s.proxied))
	}
	if err := s.settle(); err != nil {
		return err
	}
	lock, err := onlyOne(s.data)
	if err != nil {
		return err
	}
	if lock == nil {
		return errors.New("another server is already using " + s.data)
	}
	defer lock.Close()
	store, err := openStore(s.data)
	if err != nil {
		return err
	}
	defer store.close()
	app := newServer(store, s.accountMB, s.log, s.proxied, s.unlimited, s.names)
	if s.domain == "" {
		host, _, _ := net.SplitHostPort(s.listen)
		s.listen = net.JoinHostPort(host, port(doors[0].Addr()))
	}
	at := s.addresses()
	if err := at.remember(s.data, s.inside()); err != nil {
		return err
	}

	failed := make(chan error, 2)
	servers := []*http.Server{web(app)}
	if s.domain == "" {
		go func() { failed <- servers[0].Serve(doors[0]) }()
	} else {
		certs, err := s.certificates()
		if err != nil {
			return err
		}
		servers[0].TLSConfig = certs.TLSConfig()
		servers[0].TLSConfig.MinVersion = tls.VersionTLS12
		servers[0].TLSConfig.NextProtos = []string{"http/1.1", acme.ALPNProto}
		servers = append(servers, web(certs.HTTPHandler(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.URL.Path == "/health" {
				app.ServeHTTP(w, r)
				return
			}
			http.Redirect(w, r, "https://"+s.domain+r.URL.Path, http.StatusMovedPermanently)
		}))))
		go func() { failed <- servers[0].ServeTLS(doors[0], "", "") }()
		go func() { failed <- servers[1].Serve(doors[1]) }()
		go s.fetchCertificate(certs)
	}
	fmt.Printf("LibreWispr server %s, on port %s\n\n  Data      %s\n%s", version, port(doors[0].Addr()), s.data, at.text())
	if rows, err := store.accounts(); err == nil && len(rows) == 0 {
		code, err := store.invite(s.days)
		if err != nil {
			return err
		}
		fmt.Printf("\nNobody uses this server yet. Here is an invitation for the first account:\n\n%s", howTo(at, code)+"\n"+s.more())
	}

	stop, done := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer done()
	if os.Getenv("LIBREWISPR_TEST_STDIN") != "" { // the tests: it ends with whoever has started it
		go func() {
			io.Copy(io.Discard, os.Stdin)
			done()
		}()
	}
	clean := time.NewTicker(5 * time.Minute)
	defer clean.Stop()
	for {
		select {
		case <-clean.C:
			store.tidy()
		case err := <-failed:
			return err
		case <-stop.Done():
			wait, cancel := context.WithTimeout(context.Background(), 5*time.Second)
			defer cancel()
			for _, w := range servers {
				w.Shutdown(wait)
			}
			return nil
		}
	}
}

func port(a net.Addr) string {
	_, p, _ := net.SplitHostPort(a.String())
	return p
}

// certificates come from Let's Encrypt, or from an authority of your own that speaks the same language (ACME), and are renewed in time.
func (s *Settings) certificates() (*autocert.Manager, error) {
	m := &autocert.Manager{Prompt: autocert.AcceptTOS, HostPolicy: autocert.HostWhitelist(s.domain), Cache: autocert.DirCache(filepath.Join(s.data, "certificates"))}
	if directory := env("ACME_DIRECTORY"); directory != "" {
		m.Client = &acme.Client{DirectoryURL: directory}
		if file := env("ACME_CA"); file != "" {
			pem, err := os.ReadFile(file)
			if err != nil {
				return nil, err
			}
			roots := x509.NewCertPool()
			if !roots.AppendCertsFromPEM(pem) {
				return nil, errors.New(file + " holds no certificate")
			}
			m.Client.HTTPClient = &http.Client{Timeout: time.Minute, Transport: &http.Transport{TLSClientConfig: &tls.Config{RootCAs: roots}}}
		}
	}
	return m, nil
}

// fetchCertificate gets it now, so that whoever starts the server learns at once if something is in the way.
func (s *Settings) fetchCertificate(m *autocert.Manager) {
	for wait := 5 * time.Minute; ; wait = min(2*wait, 6*time.Hour) {
		_, err := m.GetCertificate(&tls.ClientHelloInfo{ServerName: s.domain, CipherSuites: []uint16{tls.TLS_AES_128_GCM_SHA256, tls.TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256},
			SupportedVersions: []uint16{tls.VersionTLS13, tls.VersionTLS12}, SupportedCurves: []tls.CurveID{tls.X25519, tls.CurveP256}, SignatureSchemes: []tls.SignatureScheme{tls.ECDSAWithP256AndSHA256}})
		if err == nil {
			fmt.Printf("\nHTTPS works for %s\n", s.domain)
			return
		}
		fmt.Fprintf(os.Stderr, "\nNo certificate for %s yet: %v\nThe name has to point to this computer, and ports 80 and 443 have to be reachable from the internet. The next try is in %s\n", s.domain, err, wait)
		time.Sleep(wait)
	}
}

// --- where to reach it ---------------------------------------------------------------------------------------------

type Addresses struct {
	known  []string // what a device can use, the best one first
	public bool     // this computer is on the internet, and has no HTTPS
	port   string
}

// remember writes down how this server can be reached, for "invite" and "health", which are programs of their own and may not have been given the same settings.
func (a Addresses) remember(folder, inside string) error {
	return os.WriteFile(filepath.Join(folder, "running"), []byte(strings.Join(append([]string{inside, a.port}, a.known...), "\n")+"\n"), 0o600)
}

// remembered: what the running server has written down. Nothing if there is none, or if this command was given settings of its own.
func (s *Settings) remembered() (inside string, a Addresses) {
	raw, err := os.ReadFile(filepath.Join(s.data, "running"))
	if lines := strings.Fields(string(raw)); err == nil && len(lines) > 1 && !s.told {
		return lines[0], Addresses{port: lines[1], known: lines[2:]}
	}
	return s.inside(), s.addresses()
}

// inside is where the server answers on this computer.
func (s *Settings) inside() string {
	if s.domain != "" {
		return "localhost:80"
	}
	host, port, _ := net.SplitHostPort(s.listen)
	if ip := net.ParseIP(host); host == "" || ip != nil && (ip.IsUnspecified() || ip.IsLoopback()) {
		host = "localhost"
	}
	return net.JoinHostPort(host, port)
}

// addresses finds out how devices reach this server.
func (s *Settings) addresses() Addresses {
	a := Addresses{port: s.listen[strings.LastIndex(s.listen, ":")+1:]}
	if s.url != "" {
		a.known = []string{s.url}
		return a
	}
	if inContainer() && !realNetwork() {
		return a // the address of the computer around it can't be seen from in here
	}
	if host, _, _ := net.SplitHostPort(s.listen); host != "" && host != "0.0.0.0" && host != "::" {
		a.known = []string{"http://" + s.inside()}
		return a
	}
	main := ""
	if c, err := net.Dial("udp4", "192.0.2.1:9"); err == nil { // sends nothing: it only asks which address would be used
		main = netip.MustParseAddrPort(c.LocalAddr().String()).Addr().String()
		c.Close()
	}
	all, _ := net.InterfaceAddrs()
	home, tail := "", ""
	for _, i := range all {
		p, err := netip.ParsePrefix(i.String())
		if err != nil || !p.Addr().Is4() || p.Addr().IsLoopback() {
			continue
		}
		switch ip := p.Addr(); {
		case tailscale.Contains(ip):
			tail = ip.String()
		case ip.IsPrivate() && (ip.String() == main || main == "" && home == ""): // the second: a network that leads nowhere
			home = ip.String()
		case ip.String() == main:
			a.public = true
		}
	}
	for _, ip := range []string{home, tail} {
		if ip != "" {
			a.known = append(a.known, "http://"+net.JoinHostPort(ip, a.port))
		}
	}
	return a
}

func (a Addresses) text() string {
	out := ""
	for i, x := range a.known {
		what := "Address "
		if i > 0 {
			what = "or      "
		}
		if strings.HasPrefix(x, "http://100.") {
			x += "   with Tailscale"
		}
		out += fmt.Sprintf("  %s  %s\n", what, x)
	}
	if a.public && len(a.known) == 0 {
		out += "\nThis computer is on the internet, where LibreWispr only talks to servers with HTTPS. Point a name at it, and start the server with that name:\n\n  librewispr-server --domain sync.example.com\n"
	}
	return out
}

// more says how to make the next invitation.
func (s *Settings) more() string {
	do := "librewispr-server invite"
	if inContainer() {
		name, _ := os.Hostname() // the container's number, unless it shares the network of the computer
		if raw, err := hex.DecodeString(name); err != nil || len(raw) != 6 {
			name = "librewispr"
		}
		do = "docker exec " + name + " " + do
	} else if s.data == systemFolder {
		do = "sudo " + do
	}
	return "For more people: " + do + "\n"
}

// howTo says what to do with an invitation.
func howTo(a Addresses, code string) string {
	if len(a.known) > 0 {
		return fmt.Sprintf("  In LibreWispr, open Settings > Devices > Set up, and paste this link:\n\n  sotto:setup?server=%s&invite=%s\n", url.QueryEscape(a.known[0]), code)
	}
	return fmt.Sprintf("  In LibreWispr, open Settings > Devices > Set up, and type in:\n\n  Address     the one of this computer, such as http://192.168.1.5:%s\n  Invitation  %s\n", a.port, code)
}

func inContainer() bool { return os.Getenv("LIBREWISPR_CONTAINER") != "" }

// realNetwork: does this container share the network of the computer it runs on? Then it sees a network card, and otherwise only a virtual cable.
func realNetwork() bool {
	cards, _ := filepath.Glob("/sys/class/net/*/device")
	_, err := os.Stat("/sys/class/net/docker0") // which is outside, too
	return len(cards) > 0 || err == nil
}

func (s *Settings) health() error {
	if err := s.lower(); err != nil {
		return err
	}
	at, _ := s.remembered()
	r, err := (&http.Client{Timeout: 4 * time.Second}).Get("http://" + at + "/health")
	if err != nil {
		return errors.New("the server doesn't answer")
	}
	defer r.Body.Close()
	if r.StatusCode != 200 {
		return fmt.Errorf("the server has a problem: %s", r.Status)
	}
	return nil
}
