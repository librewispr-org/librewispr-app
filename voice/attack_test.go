// SPDX-License-Identifier: AGPL-3.0-or-later

package voice

// Somebody who wants to keep the others out, to fill the memory, or to get at other files. An independent reviewer did it to the sync server, and part of it to this one.

import (
	"bytes"
	"context"
	"crypto/x509"
	"encoding/binary"
	"encoding/json"
	"encoding/pem"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

func TestNobodyHoldsALineForLong(t *testing.T) {
	quick(t)
	h := house(t, map[string]string{"cpu": "nocard"})
	if err := h.prepare(); err != nil {
		t.Fatal(err)
	}
	key := "Authorization: Bearer " + h.app.door.key + "\r\n"
	head := func(what, more string) string { return what + " HTTP/1.1\r\nHost: x\r\n" + more + "\r\n" }
	quick, slow := 5*time.Second, 24*time.Second
	var all sync.WaitGroup
	for _, x := range []struct {
		name, sent string
		most       time.Duration
	}{{"nothing there", head("POST /nosuch", "Content-Length: 5\r\n"), quick}, {"a page with a body", head("GET /", "Content-Length: 5\r\n"), quick}, {"health", head("GET /health", "Transfer-Encoding: chunked\r\n"), quick},
		{"without the key", head("POST /v1/audio/transcriptions", "Content-Length: 90000000\r\n"), quick}, {"nothing there, with the key", head("POST /nosuch", key+"Content-Length: 5\r\n"), quick},
		{"nothing at all", "", slow}, {"one letter", "G", slow}, {"half an encrypted greeting", "\x16\x03\x01", slow}, {"half a head", "GET / HTTP/1.1\r\nHost: x\r\n", slow},
		{"half a recording", head("POST /v1/audio/transcriptions", key+"Content-Type: multipart/form-data; boundary=x\r\nContent-Length: 90000000\r\n") + "--x\r\n", slow},
		{"half a conversation", head("POST /v1/chat/completions", key+"Content-Length: 5000\r\n") + "{", slow}, {"nothing more", head("GET /health", ""), 33 * time.Second}} {
		c, err := net.Dial("tcp", h.at)
		if err != nil {
			t.Fatal(err)
		}
		c.Write([]byte(x.sent))
		all.Add(1)
		go func() {
			defer all.Done()
			defer c.Close()
			begun := time.Now()
			c.SetReadDeadline(begun.Add(x.most))
			if _, err := io.Copy(io.Discard, c); err != nil && os.IsTimeout(err) {
				t.Errorf("%s is still open after %s", x.name, x.most)
			}
		}()
	}
	all.Wait()
}

func TestTooManyFromOnePlace(t *testing.T) {
	quick(t)
	h := house(t, map[string]string{"cpu": "nocard"})
	if err := h.prepare(); err != nil {
		t.Fatal(err)
	}
	h.app.proxied = true // the lines come from here either way
	lines := []net.Conn{}
	for range 30 {
		c, _ := net.Dial("tcp", h.at)
		fmt.Fprintf(c, "POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nX-Forwarded-For: 203.0.113.9\r\nAuthorization: Bearer %s\r\nContent-Length: 50\r\n\r\n", h.app.door.key)
		lines = append(lines, c)
	}
	time.Sleep(300 * time.Millisecond)
	ask := func(from string) int {
		r, _ := http.NewRequest("GET", "http://"+h.at+"/health", nil)
		r.Header.Set("X-Forwarded-For", from)
		w, err := http.DefaultClient.Do(r)
		if err != nil {
			t.Fatal(err)
		}
		w.Body.Close()
		return w.StatusCode
	}
	if ask("203.0.113.9") != 429 || ask("198.51.100.7") != 200 {
		t.Error("one visitor counts, and the others don't")
	}
	http.DefaultClient.CloseIdleConnections()
	for range 60 { // and in the end this address has all the lines that it may have
		if c, err := net.Dial("tcp", h.at); err == nil {
			lines = append(lines, c)
		}
	}
	time.Sleep(300 * time.Millisecond)
	if n := func() int { h.hall.lines.mu.Lock(); defer h.hall.lines.mu.Unlock(); return h.hall.lines.in["all"] }(); n > linesEach {
		t.Error(n, "lines from one address")
	}
	for _, c := range lines {
		c.Close()
	}
	for i := 0; ; i++ {
		h.hall.lines.mu.Lock()
		n := len(h.hall.lines.in)
		h.hall.lines.mu.Unlock()
		if n == 0 {
			break
		}
		if i == 50 {
			t.Fatal("their places are not free again:", n)
		}
		time.Sleep(100 * time.Millisecond)
	}
}

func ffmpeg(t *testing.T, args ...string) []byte {
	tool, err := exec.LookPath("ffmpeg")
	if err != nil {
		if os.Getenv("CI") != "" {
			t.Fatal("ffmpeg is missing")
		}
		t.Skip("no ffmpeg here")
	}
	out, err := exec.Command(tool, append([]string{"-nostdin", "-v", "error", "-y"}, args...)...).CombinedOutput()
	if err != nil {
		t.Fatalf("ffmpeg %v: %s", args, out)
	}
	return out
}

func TestASmallFileThatIsVeryLong(t *testing.T) {
	folder, all := t.TempDir(), stock.left
	hours := func(n int) string {
		to := filepath.Join(folder, fmt.Sprint(n, ".flac"))
		ffmpeg(t, "-f", "lavfi", "-i", fmt.Sprintf("anullsrc=r=16000:cl=mono:d=%d", n*3600), "-frame_size", "65535", "-c:a", "flac", to)
		return to
	}
	for n, want := range map[int]error{1: nil, 5: errHours} {
		raw, _ := os.ReadFile(hours(n))
		pcm, err := decode(context.Background(), raw)
		if err != want || want == nil && len(pcm) != n*3600*rate {
			t.Errorf("%d hours in %d KB: %d samples, %v", n, len(raw)>>10, len(pcm), err)
		}
		stock.give(cap(pcm) * aSample)
	}
	// The same with a WAV that has little in each second.
	wav := func(hz int) []byte {
		b := bytes.NewBufferString("RIFF\xff\xff\xff\xffWAVEfmt \x10\x00\x00\x00")
		binary.Write(b, binary.LittleEndian, []uint16{1, 1, uint16(hz), 0, uint16(hz), 0, 1, 8})
		b.WriteString("data\xff\xff\xff\xff")
		b.Write(make([]byte, 5*3600*hz))
		return b.Bytes()
	}
	if _, err := decode(context.Background(), wav(4000)); err != errHours {
		t.Error(err)
	}
	if stock.left != all {
		t.Error("not everything was given back:", all-stock.left)
	}
	held := []int{}
	for stock.take(longest * aSample) {
		held = append(held, longest*aSample)
	}
	if _, err := decode(context.Background(), asWav(make([]int16, rate))); err != errFull {
		t.Error("the memory is full:", err)
	}
	for _, n := range held {
		stock.give(n)
	}
}

// A QuickTime file can say that its sound is in another one, by name.
func pointsTo(raw []byte, target string) []byte {
	alias := make([]byte, 150) // as programs for the old Macintosh wrote it, with nearly everything empty
	alias = append(alias, 0, 2)
	alias = binary.BigEndian.AppendUint16(alias, uint16(len(target)))
	alias = append(alias, target...)
	if len(target)%2 == 1 {
		alias = append(alias, 0)
	}
	alias = append(alias, 0xff, 0xff, 0, 0)
	entry := binary.BigEndian.AppendUint32(nil, uint32(12+len(alias)))
	entry = append(append(entry, "alis\x00\x00\x00\x00"...), alias...)
	var rebuild func(raw []byte) []byte
	rebuild = func(raw []byte) (out []byte) {
		for len(raw) >= 8 {
			size, name := int(binary.BigEndian.Uint32(raw)), string(raw[4:8])
			body := raw[8:size]
			raw = raw[size:]
			switch name {
			case "mdat", "free", "wide": // the sound itself isn't in here
				continue
			case "moov", "trak", "mdia", "minf", "dinf":
				body = rebuild(body)
			case "dref":
				body = append([]byte{0, 0, 0, 0, 0, 0, 0, 1}, entry...)
			}
			out = append(append(binary.BigEndian.AppendUint32(out, uint32(8+len(body))), name...), body...)
		}
		return out
	}
	return rebuild(raw)
}

func TestARecordingCanNotOpenOtherFiles(t *testing.T) {
	folder := t.TempDir()
	secret, evil := filepath.Join(folder, "secret.mov"), filepath.Join(folder, "evil.mov")
	ffmpeg(t, "-f", "lavfi", "-i", "sine=440:d=2", "-ar", "16000", "-c:a", "pcm_s16be", secret)
	raw, _ := os.ReadFile(secret)
	bad := pointsTo(raw, secret)
	os.WriteFile(evil, bad, 0o600)
	tool, _ := exec.LookPath("ffmpeg")
	heard, _ := exec.Command(tool, "-nostdin", "-v", "error", "-enable_drefs", "1", "-use_absolute_path", "1", "-i", evil, "-f", "s16le", "-").Output()
	if len(heard) != 2*rate*2 {
		t.Fatal("this file should be able to open another one, for somebody who asks for it:", len(heard))
	}
	for name, how := range map[string][]string{"what is used here": reads(tool), "an older ffmpeg": {"-protocol_whitelist", "file", "-format_whitelist", formats, "-i", "/proc/self/fd/3"}} {
		if pcm, err := convert(context.Background(), tool, raw, how); err != nil || len(pcm) != 2*rate {
			t.Error(name, "can't read an honest one:", len(pcm), err)
		}
		if pcm, err := convert(context.Background(), tool, bad, how); err == nil {
			t.Error(name, "read the other file:", len(pcm))
		}
	}
	if canRead(tool) { // then it can't open anything by a name, even if it is asked to
		how := append([]string{"-enable_drefs", "1", "-use_absolute_path", "1"}, reads(tool)...)
		if pcm, err := convert(context.Background(), tool, bad, how); err == nil {
			t.Error("the list of what may be opened doesn't help:", len(pcm))
		}
	}
	list := []byte("ffconcat version 1.0\nfile " + secret + "\n")
	for _, raw := range [][]byte{list, []byte("#EXTM3U\n#EXTINF:1,\n" + secret + "\n"), []byte("#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nfile://" + secret + "\n")} {
		if pcm, err := decode(context.Background(), raw); err == nil {
			t.Errorf("%.12q was read: %d", raw, len(pcm))
		}
	}
	mp4 := filepath.Join(folder, "phone.m4a") // which says at its end how to read it
	ffmpeg(t, "-f", "lavfi", "-i", "sine=440:d=3", "-c:a", "aac", mp4)
	raw, _ = os.ReadFile(mp4)
	if pcm, err := decode(context.Background(), raw); err != nil || len(pcm) < 3*rate {
		t.Error(len(pcm), err)
	}
}

func TestTheCertificateIsForThisServerOnly(t *testing.T) {
	raw, err := newCertificate()
	if err != nil {
		t.Fatal(err)
	}
	block, _ := pem.Decode(raw)
	c, err := x509.ParseCertificate(block.Bytes)
	if err != nil || c.IsCA || c.KeyUsage&x509.KeyUsageCertSign != 0 || time.Until(c.NotAfter) > 10*366*24*time.Hour {
		t.Error("it could sign others, or lasts too long:", err)
	}
	folder := t.TempDir() // and one from before stays
	old, err := os.ReadFile("../tests/data/voice-server.pem")
	if err != nil {
		t.Fatal(err)
	}
	os.WriteFile(filepath.Join(folder, "certificate.pem"), old, 0o600)
	d, err := openDoor(folder)
	now, _ := os.ReadFile(filepath.Join(folder, "certificate.pem"))
	if err != nil || !bytes.Equal(now, old) || d.pin == "" {
		t.Error("a server that has a certificate keeps it:", err)
	}
}

func TestWordsForTheApp(t *testing.T) { // "busy" and "too long" have to arrive as such
	var got struct{ Error struct{ Message string } }
	w := &answered{head: http.Header{}}
	no(w, 503, "The voice server is busy")
	if json.Unmarshal(w.body, &got) != nil || !strings.Contains(got.Error.Message, "busy") {
		t.Error(string(w.body))
	}
}

type answered struct {
	head http.Header
	body []byte
}

func (a *answered) Header() http.Header         { return a.head }
func (a *answered) WriteHeader(int)             {}
func (a *answered) Write(p []byte) (int, error) { a.body = append(a.body, p...); return len(p), nil }

// What needs the administrator's rights is tried in tests/tools/selfhost.sh.
func TestGivingAFolderAwayStaysInsideOfIt(t *testing.T) {
	outside, folder := t.TempDir(), t.TempDir()
	secret := filepath.Join(outside, "secret")
	os.WriteFile(secret, []byte("x"), 0o600)
	os.Mkdir(filepath.Join(folder, "certificates"), 0o700)
	os.Symlink(outside, filepath.Join(folder, "certificates", "away"))
	os.Symlink(secret, filepath.Join(folder, "sync.db"))
	if err := giveTo(folder, os.Getuid(), os.Getgid()); err != nil {
		t.Error("links are given away themselves, and not what they lead to:", err)
	}
	os.Link(secret, filepath.Join(folder, "certificates", "twin"))
	if err := giveTo(folder, os.Getuid(), os.Getgid()); err == nil || !strings.Contains(err.Error(), "certificates/twin") {
		t.Error("a file that is also somewhere else must not become somebody's:", err)
	}
}

func TestALinkOnTheWay(t *testing.T) {
	if os.Getuid() == 0 {
		t.Skip("the administrator's own links are fine")
	}
	folder := t.TempDir()
	os.Mkdir(filepath.Join(folder, "real"), 0o700)
	os.Symlink("real", filepath.Join(folder, "link"))
	for path, ok := range map[string]bool{"real": true, "link": false, "link/more": false} {
		s := &Settings{data: filepath.Join(folder, path)}
		if _, _, err := s.owner(); (err == nil) != ok {
			t.Error(path, err)
		}
	}
}
