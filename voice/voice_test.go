// SPDX-License-Identifier: AGPL-3.0-or-later

package voice

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"crypto/tls"
	"encoding/base64"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"math"
	"mime/multipart"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"
)

// The tests start this program itself in the place of llama.cpp.
func TestMain(m *testing.M) {
	if how := os.Getenv("STAND_IN"); how != "" {
		standIn(how, os.Args[1:])
		return
	}
	if os.Getenv("RUN_MAIN") != "" {
		os.Exit(Main(os.Args[1:], "test"))
	}
	os.Exit(m.Run())
}

func standIn(how string, args []string) {
	after := func(name string) string {
		if i := slices.Index(args, name); i >= 0 {
			return args[i+1]
		}
		return ""
	}
	if slices.Contains(args, "--list-devices") {
		switch how {
		case "broken":
			fmt.Println("llama-server: error while loading shared libraries: libcuda.so.1: cannot open shared object file")
			os.Exit(127)
		case "nocard":
			fmt.Println("Available devices:")
		default:
			fmt.Println("Available devices:\n  Vulkan0: AMD Radeon RX 7900 XTX (RADV NAVI31) (24560 MiB, 24000 MiB free)")
		}
		return
	}
	says := sampleSays
	if how == "deaf" {
		says = "la la la"
	}
	http.HandleFunc("/health", func(w http.ResponseWriter, r *http.Request) {})
	http.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer "+os.Getenv("LLAMA_API_KEY") {
			w.WriteHeader(401)
			return
		}
		if strings.HasSuffix(r.URL.Path, "/chat/completions") {
			raw, _ := io.ReadAll(r.Body)
			fmt.Println("the engine says SECRET WORDS") // as a talkative engine would
			w.Header().Set("Content-Type", "text/event-stream")
			fmt.Fprintf(w, "data: %d bytes for %s\n\n", len(raw), after("--alias"))
			return
		}
		says := says
		f, _, err := r.FormFile("file")
		if err != nil {
			w.WriteHeader(400)
			return
		}
		raw, _ := io.ReadAll(f)
		pcm, _ := wav(raw)
		if len(raw) > 100_000 && bytes.HasPrefix(raw, []byte("ID3")) { // too long for one piece
			w.WriteHeader(400)
			return
		}
		if len(pcm) == rate/2 { // half a second of sound: the sign to fall over
			os.Exit(3)
		}
		if len(pcm) == rate { // a whole one: take long
			select {
			case <-r.Context().Done():
			case <-time.After(20 * time.Second):
			}
		}
		if len(pcm) > 7*rate {
			says = fmt.Sprintf("%.0f seconds", float64(len(pcm))/rate)
		}
		json.NewEncoder(w).Encode(map[string]string{"text": says + "\n", "language": r.FormValue("language")})
	})
	http.ListenAndServe(after("--host")+":"+after("--port"), nil)
}

// A Site is where downloads come from. The first try of each file breaks off in the middle.
type Site struct {
	mu     sync.Mutex
	files  map[string][]byte
	tried  map[string]int
	asked  []string
	closed bool
}

func (s *Site) add(url string, raw []byte) File {
	path := strings.TrimPrefix(url, "https://huggingface.co")
	path = strings.TrimPrefix(path, "https://github.com")
	s.files[path] = raw
	sum := sha256.Sum256(raw)
	return File{url, hex.EncodeToString(sum[:]), int64(len(raw))}
}

func (s *Site) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	s.mu.Lock()
	raw, ok := s.files[r.URL.Path]
	s.tried[r.URL.Path]++
	first := s.tried[r.URL.Path] == 1
	s.asked = append(s.asked, r.URL.Path+" "+r.Header.Get("Range"))
	s.mu.Unlock()
	if !ok || s.closed {
		w.WriteHeader(404)
		return
	}
	if first {
		w.Header().Set("Content-Length", fmt.Sprint(len(raw)))
		w.Write(raw[:len(raw)/2])
		w.(http.Flusher).Flush()
		time.Sleep(10 * time.Millisecond)
		panic(http.ErrAbortHandler)
	}
	http.ServeContent(w, r, "", time.Time{}, bytes.NewReader(raw))
}

func engineArchive(how string) []byte {
	me, _ := os.Executable()
	script := fmt.Sprintf("#!/bin/sh\nSTAND_IN=%s exec %s \"$@\"\n", how, me)
	var b bytes.Buffer
	z := gzip.NewWriter(&b)
	t := tar.NewWriter(z)
	t.WriteHeader(&tar.Header{Name: "llama-b1/", Typeflag: tar.TypeDir, Mode: 0o755})
	t.WriteHeader(&tar.Header{Name: "llama-b1/llama-server", Typeflag: tar.TypeReg, Mode: 0o755, Size: int64(len(script))})
	t.Write([]byte(script))
	t.WriteHeader(&tar.Header{Name: "llama-b1/../../outside", Typeflag: tar.TypeReg, Mode: 0o644, Size: 1})
	t.Write([]byte("x"))
	t.WriteHeader(&tar.Header{Name: "llama-b1/link", Typeflag: tar.TypeSymlink, Linkname: "../../../etc/passwd"})
	t.Close()
	z.Close()
	return b.Bytes()
}

type House struct {
	*testing.T
	site   *Site
	mirror *httptest.Server
	data   string
	app    *Server
	at     string
	out    *os.File
	stop   func()
	hall   *Hall
}

// house: everything that the server would fetch, small and made up. engines says how each build behaves.
func house(t *testing.T, engines map[string]string) *House {
	h := &House{T: t, site: &Site{files: map[string][]byte{}, tried: map[string]int{}}, data: t.TempDir()}
	h.mirror = httptest.NewServer(h.site)
	h.mirror.Config.ErrorLog = nil
	t.Cleanup(h.mirror.Close)
	oldBuilds, oldChoices, oldKinds, oldSpeech := builds, choices, kinds, speechModels
	t.Cleanup(func() { builds, choices, kinds, speechModels = oldBuilds, oldChoices, oldKinds, oldSpeech })
	builds = map[string]Build{}
	order := []string{}
	for _, kind := range []string{"cuda", "vulkan", "cpu"} {
		if how := engines[kind]; how != "" {
			order = append(order, kind)
			builds[kind] = Build{kind, oldBuilds[kind].label, []File{h.site.add("https://github.com/engine/"+kind+".tar.gz", engineArchive(how))}}
		}
	}
	kinds = func() []string { return order }
	model := func(id string, two bool) *Model {
		m := &Model{id: id, label: strings.ToUpper(id), languages: map[bool][]string{true: fourteen}[two], files: []File{h.site.add("https://huggingface.co/m/"+id+".gguf", bytes.Repeat([]byte(id), 9000))}}
		if two {
			m.files = append(m.files, h.site.add("https://huggingface.co/m/mmproj-"+id+".gguf", bytes.Repeat([]byte("eyes"), 9000)))
		}
		return m
	}
	speechModels = []*Model{model("big-ear", true), model("small-ear", true)}
	choices = []Choice{{22, speechModels[0], model("text-edit-2b", false), model("pen", true)}, {0, speechModels[1], model("text-edit-0.8b", false), nil}}
	return h
}

func (h *House) prepare(args ...string) error {
	h.Helper()
	s, err := read(append([]string{"--data", h.data, "--mirror", h.mirror.URL}, args...))
	if err != nil {
		return err
	}
	if err := s.settle(); err != nil {
		return err
	}
	door, err := openDoor(h.data)
	if err != nil {
		return err
	}
	ctx, stop := context.WithCancel(context.Background())
	h.app = &Server{door: door, version: "test", state: "looking", big: make(chan struct{}, 2), joined: func() {}}
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		h.Fatal(err)
	}
	h.at = l.Addr().String()
	web := webServer(h.app)
	h.hall = newHall(l, door.cert, false)
	go web.Serve(h.hall)
	h.stop = sync.OnceFunc(func() {
		stop()
		web.Close()
		wait, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		for _, r := range h.app.runners() {
			r.gone(wait)
		}
	})
	h.Cleanup(h.stop)
	return s.prepare(ctx, h.app)
}

func quick(t *testing.T) { // no waiting for a network that comes back
	old := again
	again = 10 * time.Millisecond
	t.Cleanup(func() { again = old })
}

func (h *House) ask(method, path, kind string, body io.Reader, key string) (int, string) {
	h.Helper()
	r, _ := http.NewRequest(method, "http://"+h.at+path, body)
	r.Header.Set("Authorization", "Bearer "+key)
	r.Header.Set("Content-Type", kind)
	w, err := http.DefaultClient.Do(r)
	if err != nil {
		h.Fatal(err)
	}
	defer w.Body.Close()
	raw, _ := io.ReadAll(w.Body)
	return w.StatusCode, string(raw)
}

func form(sound []byte, fields ...string) (io.Reader, string) {
	var b bytes.Buffer
	f := multipart.NewWriter(&b)
	for i := 0; i+1 < len(fields); i += 2 {
		f.WriteField(fields[i], fields[i+1])
	}
	if sound != nil {
		p, _ := f.CreateFormFile("file", "x")
		p.Write(sound)
	}
	f.Close()
	return &b, f.FormDataContentType()
}

func (h *House) hear(sound []byte, fields ...string) (int, string) {
	h.Helper()
	body, kind := form(sound, fields...)
	return h.ask("POST", "/v1/audio/transcriptions", kind, body, h.app.door.key)
}

func TestFromNothingToTheFirstSentence(t *testing.T) {
	quick(t)
	h := house(t, map[string]string{"vulkan": "good"})
	if err := h.prepare(); err != nil {
		t.Fatal(err)
	}
	if _, about := h.ask("GET", "/v1/librewispr", "", nil, h.app.door.key); !strings.Contains(about, `"state":"ready"`) || !strings.Contains(about, `"id":"big-ear"`) || !strings.Contains(about, `"id":"pen"`) {
		t.Fatal("a card with 24 GB gets everything:", about)
	}
	if code, got := h.hear(sample); code != 200 || !strings.Contains(got, "notes from this morning") {
		t.Fatal(code, got)
	}
	if n := len(h.site.asked); n != 2*6 { // the engine and five files, each broken off once
		t.Fatal(n, h.site.asked)
	}
	for i, a := range h.site.asked {
		if i%2 == 1 && !strings.Contains(a, "bytes=") {
			t.Fatal("it begins again instead of going on:", a)
		}
	}
	if _, err := os.Lstat(filepath.Join(h.data, "outside")); err == nil {
		t.Fatal("an archive wrote outside its folder")
	}
	if left, _ := filepath.Glob(h.data + "/*/*/*.part"); len(left) > 0 {
		t.Fatal(left)
	}
	h.stop()
	h.site.closed = true
	if err := h.prepare(); err != nil {
		t.Fatal("the second time it needs no network:", err)
	}
}

func TestAWrongFileIsNeverUsed(t *testing.T) {
	quick(t)
	h := house(t, map[string]string{"cpu": "nocard"})
	h.site.files["/m/small-ear.gguf"][5]++
	if err := h.prepare(); err == nil || !strings.Contains(err.Error(), "isn't the right file") {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(h.data, "models/small-ear/small-ear.gguf")); err == nil {
		t.Fatal("it's there")
	}
	delete(h.site.files, "/m/small-ear.gguf")
	if err := h.prepare(); err == nil || !strings.Contains(err.Error(), "404") {
		t.Fatal("a file that isn't there is no reason to try for ever:", err)
	}
}

func TestTheNextEngineTakesOver(t *testing.T) {
	quick(t)
	for _, c := range []struct{ first, want string }{{"broken", "vulkan"}, {"nocard", "vulkan"}, {"deaf", "vulkan"}} {
		h := house(t, map[string]string{"cuda": c.first, "vulkan": "good", "cpu": "nocard"})
		if err := h.prepare(); err != nil {
			t.Fatal(c, err)
		}
		if got := h.app.speech.engine.kind; got != c.want {
			t.Fatal(c, got)
		}
		h.stop()
	}
	h := house(t, map[string]string{"cuda": "broken", "cpu": "nocard"})
	if err := h.prepare(); err != nil || h.app.speech.engine.card != nil || h.app.speech.model.id != "small-ear" {
		t.Fatal(err, "without a card the small one does it")
	}
	h.stop()
	h = house(t, map[string]string{"cuda": "broken"})
	if err := h.prepare(); err == nil || !strings.Contains(err.Error(), "libcuda.so.1") {
		t.Fatal("it says why:", err)
	}
	if code, got := h.hear(sample); code != 503 || !strings.Contains(got, "can't start: ") {
		t.Fatal(code, got)
	}
}

func TestWhatItAnswers(t *testing.T) {
	quick(t)
	t.Setenv("PATH", "/nonexistent") // no ffmpeg
	h := house(t, map[string]string{"vulkan": "good"})
	if err := h.prepare("--writer", "none"); err != nil {
		t.Fatal(err)
	}
	key := h.app.door.key
	for _, c := range []struct {
		fields []string
		sound  []byte
		code   int
		has    string
	}{
		{nil, sample, 200, `{"text":"Could you`}, {[]string{"model", "whisper-1", "language", "en-US"}, sample, 200, "Could you"},
		{[]string{"response_format", "text"}, sample, 200, "Could you"}, {[]string{"response_format", "verbose_json"}, sample, 200, `"segments":[{"id":0,"start":0,"end":6`},
		{[]string{"stream", "true"}, sample, 200, `"type":"transcript.text.done"`}, {[]string{"response_format", "srt"}, sample, 400, "response_format"},
		{[]string{"language", "sv"}, sample, 400, "doesn't know the language"}, {nil, nil, 400, "field named file"}, {nil, []byte("no sound at all"), 400, "can't be read"},
		{nil, asWav(make([]int16, 60*rate)), 200, "seconds 1"}, // in pieces
		{nil, []byte("ID3 short"), 200, "Could you"}, {nil, append([]byte("ID3 long"), make([]byte, 200_000)...), 400, "Without ffmpeg"},
	} {
		if code, got := h.hear(c.sound, c.fields...); code != c.code || !strings.Contains(got, c.has) {
			t.Errorf("%v: %d %s", c.fields, code, got)
		}
	}
	chat := func(model string) (int, string) {
		return h.ask("POST", "/v1/chat/completions", "application/json", strings.NewReader(`{"model":"`+model+`","messages":[]}`), key)
	}
	if code, got := chat("text-edit-2b"); code != 200 || !strings.Contains(got, "bytes for text-edit-2b") {
		t.Error(code, got)
	}
	if code, got := chat("gpt-9"); code != 404 || !strings.Contains(got, "There is: text-edit-2b") {
		t.Error(code, got)
	}
	for _, path := range []string{"/v1/models", "/v1/librewispr", "/v1/audio/transcriptions", "/metrics"} {
		for _, wrong := range []string{"", key + "x", key[:10]} {
			if code, got := h.ask("GET", path, "", nil, wrong); code != 401 || strings.Contains(got, "ear") {
				t.Error(path, code, got)
			}
		}
	}
	if code, got := h.ask("GET", "/health", "", nil, ""); code != 200 || got != `{"ok":true,"state":"ready"}` {
		t.Error(code, got)
	}
	if code, got := h.ask("GET", "/", "", nil, ""); code != 200 || !strings.Contains(got, "voice server is running") || strings.Contains(got, key) {
		t.Error(code, got)
	}
}

func TestEncryptedAndPlainOnOnePort(t *testing.T) {
	quick(t)
	h := house(t, map[string]string{"cpu": "nocard"})
	if err := h.prepare(); err != nil {
		t.Fatal(err)
	}
	seen := ""
	web := http.Client{Transport: &http.Transport{TLSClientConfig: &tls.Config{InsecureSkipVerify: true, VerifyConnection: func(c tls.ConnectionState) error {
		sum := sha256.Sum256(c.PeerCertificates[0].Raw)
		seen = base64.RawURLEncoding.EncodeToString(sum[:])
		return nil
	}}}}
	r, err := web.Get("https://" + h.at + "/health")
	if err != nil || r.StatusCode != 200 {
		t.Fatal(err)
	}
	r.Body.Close()
	link := h.app.door.link("https://"+h.at, false)
	if !strings.HasSuffix(link, "&pin="+seen) || !strings.Contains(link, "key="+h.app.door.key) || !strings.HasPrefix(link, "sotto:models?server=https%3A%2F%2F127.0.0.1%3A") {
		t.Fatal(link)
	}
	again, err := openDoor(h.data)
	if err != nil || again.pin != h.app.door.pin || again.key != h.app.door.key {
		t.Fatal("after a restart it has to be the same server", err)
	}
	for _, f := range []string{"key", "certificate.pem"} {
		if about, _ := os.Stat(filepath.Join(h.data, f)); about.Mode().Perm() != 0o600 {
			t.Error(f, about.Mode())
		}
	}
	silent, _ := net.Dial("tcp", h.at) // somebody who says nothing doesn't keep the others out
	defer silent.Close()
	if code, _ := h.ask("GET", "/health", "", nil, ""); code != 200 {
		t.Error(code)
	}
}

func TestAnEngineThatFallsOver(t *testing.T) {
	quick(t)
	h := house(t, map[string]string{"cpu": "nocard"})
	if err := h.prepare(); err != nil {
		t.Fatal(err)
	}
	if code, got := h.hear(asWav(make([]int16, rate/2))); code != 502 {
		t.Fatal(code, got)
	}
	for i := 0; ; i++ {
		if code, _ := h.hear(sample); code == 200 {
			break
		}
		if i > 100 {
			t.Fatal("it never came back")
		}
		time.Sleep(50 * time.Millisecond)
	}
}

func TestWhoeverHangsUpKeepsNobodyWaiting(t *testing.T) {
	quick(t)
	h := house(t, map[string]string{"cpu": "nocard"})
	if err := h.prepare(); err != nil {
		t.Fatal(err)
	}
	body, kind := form(asWav(make([]int16, rate))) // takes twenty seconds
	ctx, stop := context.WithCancel(context.Background())
	r, _ := http.NewRequestWithContext(ctx, "POST", "http://"+h.at+"/v1/audio/transcriptions", body)
	r.Header.Set("Authorization", "Bearer "+h.app.door.key)
	r.Header.Set("Content-Type", kind)
	gone := make(chan struct{})
	go func() { http.DefaultClient.Do(r); close(gone) }()
	time.Sleep(300 * time.Millisecond)
	stop()
	<-gone
	begun := time.Now()
	if code, got := h.hear(sample); code != 200 || time.Since(begun) > 5*time.Second {
		t.Fatal(code, got, time.Since(begun))
	}
}

// The whole program, as somebody starts it: what it prints, what it leaves behind, and that nothing anybody said is in there.
func TestTheProgram(t *testing.T) {
	h := house(t, map[string]string{"cpu": "nocard"})
	me, _ := os.Executable()
	run := func(args ...string) *exec.Cmd {
		c := exec.Command(me, append(args, "--data", h.data)...)
		c.Env = append(os.Environ(), "RUN_MAIN=1", "PATH=/nonexistent")
		return c
	}
	if out, err := run("link").CombinedOutput(); err == nil || !strings.Contains(string(out), "Start it first") {
		t.Fatal(string(out))
	}
	if out, err := run("--no-such-thing").CombinedOutput(); err == nil || !strings.Contains(string(out), "isn't a setting") {
		t.Fatal(string(out))
	}
	c := run("--listen", "127.0.0.1:0", "--mirror", "http://127.0.0.1:1", "--engine", "cpu") // nothing can be fetched there
	var out bytes.Buffer
	c.Stdout, c.Stderr = &out, &out
	c.Start()
	time.Sleep(700 * time.Millisecond)
	two, _ := run("--listen", "127.0.0.1:0").CombinedOutput()
	if !strings.Contains(string(two), "another server is already using") {
		t.Error(string(two))
	}
	link, err := run("link").CombinedOutput()
	if err != nil || !strings.Contains(string(link), "sotto:models?server=https%3A%2F%2F127.0.0.1%3A") {
		t.Error(string(link), err)
	}
	if out, err := run("health").CombinedOutput(); err != nil || !strings.Contains(string(out), `"ok":true`) { // without being told the port
		t.Error(string(out), err)
	}
	c.Process.Signal(os.Interrupt)
	if err := c.Wait(); err != nil {
		t.Error(err)
	}
	if got := out.String(); !strings.Contains(got, "voice server test, on port") || !strings.Contains(got, "It goes on in a moment") {
		t.Error(got)
	}
}

func TestNothingThatIsSaidIsWrittenDown(t *testing.T) {
	quick(t)
	h := house(t, map[string]string{"cpu": "nocard"})
	r, w, _ := os.Pipe()
	out, bad := os.Stdout, os.Stderr
	os.Stdout, os.Stderr = w, w
	kept := make(chan string)
	go func() { raw, _ := io.ReadAll(r); kept <- string(raw) }()
	err := h.prepare()
	if err == nil {
		h.hear(sample)
		h.hear(asWav(make([]int16, rate/2)))
		h.ask("POST", "/v1/chat/completions", "application/json", strings.NewReader(`{"model":"text-edit-0.8b","messages":[{"content":"MY SECRET"}]}`), h.app.door.key)
	}
	h.stop()
	w.Close()
	os.Stdout, os.Stderr = out, bad
	log := <-kept
	if err != nil {
		t.Fatal(err)
	}
	for _, word := range []string{"SECRET", "morning", h.app.door.key, "127.0.0.1:" + strings.Split(h.at, ":")[1]} {
		if strings.Contains(log, word) {
			t.Errorf("%q is in the log:\n%s", word, log)
		}
	}
	filepath.WalkDir(h.data, func(path string, d os.DirEntry, err error) error {
		if raw, _ := os.ReadFile(path); bytes.Contains(raw, []byte("SECRET")) {
			t.Error(path)
		}
		return nil
	})
}

func TestCards(t *testing.T) {
	for _, c := range []struct {
		says, name, speech string
		writes             bool
	}{
		{"  CUDA0: NVIDIA GeForce RTX 4090 (24111 MiB, 23700 MiB free)", "NVIDIA GeForce RTX 4090", "cohere-transcribe-2.0", true},
		{"  CUDA0: NVIDIA GeForce RTX 3080 (9871 MiB, 9400 MiB free)", "NVIDIA GeForce RTX 3080", "cohere-transcribe-2.0", false},
		{"  CUDA0: NVIDIA GeForce GTX 1660 (5929 MiB, 5800 MiB free)\n  CUDA1: NVIDIA GeForce RTX 3090 (24268 MiB, 24000 MiB free)", "NVIDIA GeForce RTX 3090", "cohere-transcribe-2.0", true},
		{"  CUDA0: NVIDIA GeForce GTX 1650 (3900 MiB, 3800 MiB free)", "NVIDIA GeForce GTX 1650", "cohere-transcribe-2.0-nano", false},
		{"  Vulkan0: AMD Radeon 780M Graphics (RADV PHOENIX) (16206 MiB, 7983 MiB free)\n  Vulkan1: AMD Radeon RX 7600 (RADV NAVI33) (8176 MiB, 8000 MiB free)", "AMD Radeon RX 7600", "cohere-transcribe-2.0-q8", false},
		{"  Vulkan0: AMD Radeon 780M Graphics (RADV PHOENIX) (16206 MiB, 7983 MiB free)", "AMD Radeon 780M Graphics", "cohere-transcribe-2.0-q8", false},
		{"  Vulkan0: Intel(R) Arc(tm) B580 Graphics (BMG G21) (12216 MiB, 11000 MiB free)", "Intel(R) Arc(tm) B580 Graphics", "cohere-transcribe-2.0", false},
		{"  Vulkan0: llvmpipe (LLVM 21.1.0, 256 bits) (31389 MiB, 31389 MiB free)", "", "cohere-transcribe-2.0-nano", false},
		{"", "", "cohere-transcribe-2.0-nano", false},
	} {
		card := cards("Available devices:\n" + c.says + "\n")
		name := ""
		if card != nil {
			name = card.name
		}
		if got := suits(card.worth()); name != c.name || got.speech.id != c.speech || (got.writer != nil) != c.writes {
			t.Errorf("%s: %q gets %s", c.says, name, got.speech.id)
		}
	}
}

func TestSoundOfEveryKind(t *testing.T) {
	tone := func(hz, channels, bits, kind int) []byte { // one second of 440 Hz, and of something far too high that must not come back as another tone
		var b bytes.Buffer
		for i := range hz {
			v := 0.5 * math.Sin(2*math.Pi*440*float64(i)/float64(hz))
			if hz > 40_000 {
				v += 0.3 * math.Sin(2*math.Pi*15_000*float64(i)/float64(hz))
			}
			for range channels {
				switch {
				case kind == 3:
					binary.Write(&b, binary.LittleEndian, float32(v))
				case bits == 8:
					b.WriteByte(byte(128 + 127*v))
				case bits == 16:
					binary.Write(&b, binary.LittleEndian, int16(32767*v))
				case bits == 24:
					n := int32(8388607 * v)
					b.Write([]byte{byte(n), byte(n >> 8), byte(n >> 16)})
				case bits == 32:
					binary.Write(&b, binary.LittleEndian, int32(2147483000*v))
				}
			}
		}
		h := bytes.NewBufferString("RIFF\xff\xff\xff\xffWAVELIST\x03\x00\x00\x00abc\x00fmt \x10\x00\x00\x00")
		binary.Write(h, binary.LittleEndian, uint16(kind))
		binary.Write(h, binary.LittleEndian, uint16(channels))
		binary.Write(h, binary.LittleEndian, uint32(hz))
		binary.Write(h, binary.LittleEndian, uint32(hz*channels*bits/8))
		binary.Write(h, binary.LittleEndian, uint16(channels*bits/8))
		binary.Write(h, binary.LittleEndian, uint16(bits))
		h.WriteString("data\xff\xff\xff\xff") // as a program writes it that doesn't know how long it will get
		h.Write(b.Bytes())
		return h.Bytes()
	}
	for _, c := range [][4]int{{16000, 1, 16, 1}, {44100, 2, 16, 1}, {48000, 1, 24, 1}, {48000, 2, 32, 3}, {8000, 1, 8, 1}, {96000, 2, 32, 1}} {
		pcm, err := wav(tone(c[0], c[1], c[2], c[3]))
		if err != nil || len(pcm) < rate-2 || len(pcm) > rate {
			t.Fatal(c, len(pcm), err)
		}
		off := 0.0
		for i := 1000; i < len(pcm)-1000; i++ {
			off = max(off, math.Abs(float64(pcm[i])/32768-0.5*math.Sin(2*math.Pi*440*float64(i)/rate)))
		}
		if off > 0.02 {
			t.Errorf("%v: off by %.3f", c, off)
		}
	}
	for _, raw := range [][]byte{nil, []byte("RIFF"), []byte("RIFF0000WAVE"), []byte("RIFF0000WAVEfmt \xff\xff\xff\xff"), []byte("RIFF0000WAVEdata\x01\x00\x00\x00x"), tone(16000, 1, 16, 7)} {
		if _, err := wav(raw); err == nil {
			t.Errorf("%.20q", raw)
		}
	}
}

func TestLongOnesAreCutWhereItIsQuiet(t *testing.T) {
	pcm := make([]int16, 100*rate)
	for i := range pcm {
		pcm[i] = int16(8000 * math.Sin(float64(i)))
		if s := float64(i) / rate; s > 20 && s < 20.3 || s > 43 && s < 43.2 {
			pcm[i] = 0
		}
	}
	all, at := 0, []int{}
	for _, p := range cut(pcm) {
		all += len(p)
		at = append(at, all/(rate/10))
		if len(p) > 27*rate {
			t.Error(len(p))
		}
	}
	if all != len(pcm) || at[0] < 200 || at[0] > 203 || at[1] < 430 || at[1] > 432 {
		t.Error(all, at)
	}
}

func TestSettings(t *testing.T) {
	for _, wrong := range [][]string{{"--size", "many"}, {"--engine", "rocm"}, {"--speech"}, {"--domain", "x"}} {
		if _, err := read(wrong); err == nil {
			t.Error(wrong)
		}
	}
	s, err := read([]string{"--url=voice.example.com/", "--listen", "9000", "--size", "10"})
	if err != nil || s.url != "https://voice.example.com" || s.listen != ":9000" {
		t.Fatal(s, err)
	}
	if known, own := s.addresses(); !own || known[0] != s.url {
		t.Error(known)
	}
	if _, err := s.pick(nil); err != nil {
		t.Error(err)
	}
	folder := t.TempDir()
	ear := filepath.Join(folder, "ear.gguf")
	os.WriteFile(ear, nil, 0o600)
	if s, _ = read([]string{"--speech", ear}); s != nil {
		if _, err := s.pick(nil); err == nil || !strings.Contains(err.Error(), "mmproj") {
			t.Error(err)
		}
		os.WriteFile(filepath.Join(folder, "mmproj-ear.gguf"), nil, 0o600)
		if c, err := s.pick(nil); err != nil || len(c.speech.own) != 2 || c.speech.id != "ear" {
			t.Error(c, err)
		}
	}
	if s, _ = read([]string{"--speech", "whisper-99"}); s != nil {
		if _, err := s.pick(nil); err == nil || !strings.Contains(err.Error(), "cohere-transcribe-2.0-nano") {
			t.Error("it names those that there are:", err)
		}
	}
}

func TestAnUpdateKeepsTheSettings(t *testing.T) {
	given := []string{"--size=10", `--data=/a "b" 100%`, "--url=https://x.example.com"}
	if got := earlier(service(given, []string{"video", "render"})); !slices.Equal(got, given) {
		t.Errorf("%q", got)
	}
	if got := earlier(service(nil, nil)); len(got) != 0 {
		t.Errorf("%q", got)
	}
}
