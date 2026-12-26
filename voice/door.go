// SPDX-License-Identifier: AGPL-3.0-or-later

package voice

import (
	"bufio"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/base64"
	"encoding/pem"
	"errors"
	"math/big"
	"net"
	"net/netip"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

// A Door is what lets others in: one key for everybody, and the server's own certificate.
type Door struct {
	key  string
	cert tls.Certificate
	pin  string // the fingerprint of the certificate. It is in the link, so LibreWispr knows this server when it sees it
}

func openDoor(folder string) (*Door, error) {
	d := &Door{key: strings.TrimSpace(env("KEY"))}
	if d.key == "" {
		key, err := kept(filepath.Join(folder, "key"), func() ([]byte, error) {
			raw := make([]byte, 24)
			rand.Read(raw)
			return []byte(base64.RawURLEncoding.EncodeToString(raw) + "\n"), nil
		})
		if err != nil {
			return nil, err
		}
		d.key = strings.TrimSpace(string(key))
	}
	if len(d.key) < 16 {
		return nil, errors.New("the key is too short. Use at least 16 characters")
	}
	both, err := kept(filepath.Join(folder, "certificate.pem"), newCertificate)
	if err != nil {
		return nil, err
	}
	if d.cert, err = tls.X509KeyPair(both, both); err != nil {
		return nil, errors.New("certificate.pem can't be read. Delete it to get a new one, and connect your devices again")
	}
	sum := sha256.Sum256(d.cert.Certificate[0])
	d.pin = base64.RawURLEncoding.EncodeToString(sum[:])
	return d, nil
}

// kept reads a file, and makes it the first time.
func kept(path string, first func() ([]byte, error)) ([]byte, error) {
	got, err := os.ReadFile(path)
	if err == nil && len(got) > 0 || err != nil && !errors.Is(err, os.ErrNotExist) {
		return got, err
	}
	if got, err = first(); err != nil {
		return nil, err
	}
	return got, os.WriteFile(path, got, 0o600)
}

// newCertificate makes one for this server alone: it can't sign others. LibreWispr knows it by its fingerprint, so a new one means that every device has to be connected
// again. That is why it lasts for ten years.
func newCertificate() ([]byte, error) {
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		return nil, err
	}
	number, _ := rand.Int(rand.Reader, new(big.Int).Lsh(big.NewInt(1), 120))
	about := &x509.Certificate{SerialNumber: number, Subject: pkix.Name{CommonName: "LibreWispr voice server"}, NotBefore: time.Now().Add(-48 * time.Hour), NotAfter: time.Now().AddDate(10, 0, 0),
		KeyUsage: x509.KeyUsageDigitalSignature, ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth}, BasicConstraintsValid: true, DNSNames: []string{"librewispr-voice"}}
	cert, err := x509.CreateCertificate(rand.Reader, about, about, &key.PublicKey, key)
	if err != nil {
		return nil, err
	}
	secret, err := x509.MarshalPKCS8PrivateKey(key)
	if err != nil {
		return nil, err
	}
	return append(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: cert}), pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: secret})...), nil
}

// link is what somebody pastes into LibreWispr. With an address of somebody's own, a proxy has a certificate that everybody trusts.
func (d *Door) link(address string, own bool) string {
	l := "sotto:models?server=" + url.QueryEscape(address) + "&key=" + url.QueryEscape(d.key)
	if !own {
		l += "&pin=" + d.pin
	}
	return l
}

// A Hall takes encrypted and plain connections on one port. LibreWispr comes encrypted. Many other programs can't be told to trust a certificate, so they may come without.
type Hall struct {
	net.Listener
	config  *tls.Config
	in      chan net.Conn
	shut    chan struct{}
	once    sync.Once
	lines   Crowd
	proxied bool
}

func newHall(l net.Listener, cert tls.Certificate, proxied bool) *Hall {
	h := &Hall{proxied: proxied, Listener: l, config: &tls.Config{Certificates: []tls.Certificate{cert}, MinVersion: tls.VersionTLS12, NextProtos: []string{"http/1.1"}}, in: make(chan net.Conn), shut: make(chan struct{})}
	go h.meet()
	return h
}

func (h *Hall) meet() {
	for {
		c, err := h.Listener.Accept()
		if err != nil {
			h.Close()
			return
		}
		from, each := "from "+caller(c.RemoteAddr().String()), linesEach
		if h.proxied && inside(c.RemoteAddr().String()) {
			each = linesAtOnce // whom a proxy speaks for is only known when a request has come
		}
		if !h.lines.enter("all", linesAtOnce) {
			c.Close()
			continue
		}
		if !h.lines.enter(from, each) {
			h.lines.leave("all")
			c.Close()
			continue
		}
		go func() {
			v := &visitor{Conn: c, leave: func() { h.lines.leave("all"); h.lines.leave(from) }}
			c.SetReadDeadline(time.Now().Add(10 * time.Second))
			r := bufio.NewReaderSize(c, 4096)
			first, err := r.Peek(1)
			if err != nil {
				v.Close()
				return
			}
			c.SetReadDeadline(time.Time{})
			v.r = r
			var out net.Conn = v
			if first[0] == 0x16 { // how every encrypted connection begins
				out = tls.Server(v, h.config)
			}
			select {
			case h.in <- out:
			case <-h.shut:
				v.Close()
			}
		}()
	}
}

func (h *Hall) Accept() (net.Conn, error) {
	select {
	case c := <-h.in:
		return c, nil
	case <-h.shut:
		return nil, net.ErrClosed
	}
}

func (h *Hall) Close() error {
	h.once.Do(func() { close(h.shut) })
	return h.Listener.Close()
}

type visitor struct {
	net.Conn
	r     *bufio.Reader
	once  sync.Once
	leave func()
}

func (v *visitor) Read(p []byte) (int, error) { return v.r.Read(p) }

func (v *visitor) Close() error {
	v.once.Do(v.leave)
	return v.Conn.Close()
}

// --- where to reach it. The sync server finds it out in the same way -----------------------------------------------

func (s *Settings) addresses() (known []string, own bool) {
	if s.url != "" {
		return []string{s.url}, true
	}
	host, port, _ := net.SplitHostPort(s.listen)
	if host != "" && host != "0.0.0.0" && host != "::" {
		return []string{"https://" + s.listen}, false
	}
	if inContainer() && !realNetwork() {
		return nil, false // the address of the computer around it can't be seen from in here
	}
	main := ""
	if c, err := net.Dial("udp4", "192.0.2.1:9"); err == nil { // sends nothing: it only asks which address would be used
		main = netip.MustParseAddrPort(c.LocalAddr().String()).Addr().String()
		c.Close()
	}
	tail := ""
	all, _ := net.InterfaceAddrs()
	for _, i := range all {
		if p, err := netip.ParsePrefix(i.String()); err == nil && tailscale.Contains(p.Addr()) {
			tail = p.Addr().String()
		} else if err == nil && main == "" && p.Addr().Is4() && p.Addr().IsPrivate() { // a network that leads nowhere
			main = p.Addr().String()
		}
	}
	for _, ip := range []string{main, tail} {
		if ip != "" && !(ip == tail && len(known) > 0 && main == tail) {
			known = append(known, "https://"+net.JoinHostPort(ip, port))
		}
	}
	return known, false
}

func inContainer() bool { return os.Getenv("LIBREWISPR_CONTAINER") != "" }

// realNetwork: does this container share the network of the computer it runs on? Then it sees a network card, and otherwise only a virtual cable.
func realNetwork() bool {
	found, _ := filepath.Glob("/sys/class/net/*/device")
	return len(found) > 0
}
