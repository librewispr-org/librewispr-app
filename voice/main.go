// SPDX-License-Identifier: AGPL-3.0-or-later

// Package voice is the LibreWispr voice server: it runs large speech models for the other computers in the house.
package voice

import (
	"context"
	_ "embed"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

const source = "https://github.com/librewispr-org/librewispr-app/tree/main/voice"

const usage = `usage: librewispr-voice [command] [settings]

  (nothing)          find the graphics card, fetch the models that suit it, and run the server
  link               print the link again that connects LibreWispr on another computer
  install            have it start with this computer, as a service. Needs sudo. Again after an update
  uninstall          take the service away again. The models stay
  models             list the models, and which card gets which
  health             does the running server answer?
  version

Settings, each also as an environment variable:
  --speech NAME      LIBREWISPR_VOICE_SPEECH    another speech model, or a file of your own: /path/model.gguf, with its mmproj file next to it
  --cleanup NAME     LIBREWISPR_VOICE_CLEANUP   the same for tidying up dictations. "none" for none
  --writer NAME      LIBREWISPR_VOICE_WRITER    the same for notes and editing by voice
  --size GB          LIBREWISPR_VOICE_SIZE      pick the models for a card with so much memory, instead of looking
  --engine KIND      LIBREWISPR_VOICE_ENGINE    cuda, vulkan or cpu, instead of trying them in this order
  --listen ADDRESS   LIBREWISPR_VOICE_LISTEN    where to listen (:8645)
  --url ADDRESS      LIBREWISPR_VOICE_URL       https://voice.example.com: something in front of this server takes care of HTTPS
  --data FOLDER      LIBREWISPR_VOICE_DATA      where to keep the models
  --mirror ADDRESS   LIBREWISPR_VOICE_MIRROR    download from here instead of huggingface.co and github.com
                     LIBREWISPR_VOICE_KEY       a key of your own, instead of one that is made up the first time
`

//go:embed sample.wav
var sample []byte // read by a computer voice

const sampleSays = "Could you send me the notes from this morning? I'd like to read them before we meet again on Thursday afternoon."

type Settings struct {
	speech, cleanup, writer, size, engine, listen, url, data, mirror string
	args, given                                                      []string // given: the settings on the command line, to pass on to the service
}

func env(name string) string { return os.Getenv("LIBREWISPR_VOICE_" + name) }

func yes(v string) bool {
	return v == "1" || strings.EqualFold(v, "true") || strings.EqualFold(v, "yes")
}

func orElse(a, b string) string {
	if a != "" {
		return a
	}
	return b
}

func read(args []string) (*Settings, error) {
	s := &Settings{speech: env("SPEECH"), cleanup: env("CLEANUP"), writer: env("WRITER"), size: env("SIZE"), engine: env("ENGINE"), listen: env("LISTEN"), url: env("URL"), data: env("DATA"), mirror: env("MIRROR")}
	into := map[string]*string{"--speech": &s.speech, "--cleanup": &s.cleanup, "--writer": &s.writer, "--size": &s.size, "--engine": &s.engine, "--listen": &s.listen, "--url": &s.url, "--data": &s.data, "--mirror": &s.mirror}
	for i := 0; i < len(args); i++ {
		name, value, whole := strings.Cut(args[i], "=")
		at := into[name]
		switch {
		case at == nil && strings.HasPrefix(name, "--") && name != "--help":
			return nil, fmt.Errorf("%s isn't a setting. \"librewispr-voice help\" lists them", name)
		case at == nil:
			s.args = append(s.args, args[i])
			continue
		case !whole:
			if i++; i >= len(args) {
				return nil, fmt.Errorf("%s needs something after it", name)
			}
			value = args[i]
		}
		*at = value
		s.given = append(s.given, name+"="+value)
	}
	if s.engine != "" {
		if _, ok := builds[s.engine]; !ok {
			return nil, errors.New("--engine is cuda, vulkan or cpu")
		}
	}
	if s.size != "" {
		var gb float64
		if n, err := fmt.Sscanf(s.size, "%g", &gb); n != 1 || err != nil || !(gb >= 0 && gb < 1000) {
			return nil, errors.New("--size is a number of gigabytes, such as 10 or 24")
		}
	}
	if s.url != "" {
		if !strings.Contains(s.url, "://") {
			s.url = "https://" + s.url
		}
		s.url = strings.TrimRight(s.url, "/")
	}
	s.listen = orElse(s.listen, ":8645")
	if !strings.Contains(s.listen, ":") {
		s.listen = ":" + s.listen
	}
	s.data = orElse(s.data, usualFolder())
	var err error
	s.data, err = filepath.Abs(s.data)
	return s, err
}

// Main is the whole program, for its own command and for whatever may contain it one day.
func Main(args []string, version string) int {
	if err := run(args, version); err != nil {
		fmt.Fprintln(os.Stderr, "librewispr-voice:", err)
		return 1
	}
	return 0
}

func run(args []string, version string) error {
	s, err := read(args)
	if err != nil {
		return err
	}
	command := "serve"
	if len(s.args) > 0 {
		command = s.args[0]
	}
	if len(s.args) > 1 {
		return fmt.Errorf("that isn't how %q works. \"librewispr-voice help\" says more", command)
	}
	switch command {
	case "serve":
		return s.serve(version)
	case "help", "-h", "--help":
		fmt.Print(usage)
	case "version":
		fmt.Println(version)
	case "models":
		s.list()
	case "health":
		return s.health()
	case "link":
		return s.link()
	case "install":
		return s.install(version)
	case "uninstall":
		return uninstall()
	default:
		return fmt.Errorf("there is no command %q. \"librewispr-voice help\" lists them", command)
	}
	return nil
}

func (s *Settings) list() {
	fmt.Println("A card with        speech                       clean-up         notes and editing by voice")
	for _, c := range choices {
		who, writer := fmt.Sprintf("%.0f GB or more", c.gb), "-"
		if c.gb == 0 {
			who = "less, or no card"
		}
		if c.gb == 9 {
			who = "10 GB or more"
		}
		if c.gb == 5 {
			who = "6 GB or more"
		}
		if c.gb == 22 {
			who = "24 GB or more"
		}
		if c.writer != nil {
			writer = c.writer.id
		}
		fmt.Printf("%-18s %-28s %-16s %s\n", who, c.speech.id, c.cleanup.id, writer)
	}
}

func (s *Settings) port() string { return s.listen[strings.LastIndex(s.listen, ":")+1:] }

// running says how to reach the server that uses this folder: it may have been started with other settings than this command.
func (s *Settings) running() (known []string, own bool, port string) {
	raw, _ := os.ReadFile(filepath.Join(s.data, "address"))
	if f := strings.Fields(string(raw)); len(f) > 1 {
		return f[2:], f[0] == "own", f[1]
	}
	known, own = s.addresses()
	return known, own, s.port()
}

func (s *Settings) health() error {
	if err := s.lower(); err != nil {
		return err
	}
	_, _, port := s.running()
	r, err := (&http.Client{Timeout: 4 * time.Second}).Get("http://127.0.0.1:" + port + "/health")
	if err != nil {
		return errors.New("the server doesn't answer")
	}
	defer r.Body.Close()
	raw, _ := io.ReadAll(io.LimitReader(r.Body, 1000))
	fmt.Println(string(raw))
	if !strings.Contains(string(raw), `"ok":true`) {
		return errors.New("the server can't start. Its log says why")
	}
	return nil
}

func (s *Settings) link() error {
	if _, err := os.Stat(filepath.Join(s.data, "key")); errors.Is(err, os.ErrPermission) || os.Geteuid() != 0 && s.data == usualFolder() && installed() {
		return errors.New("the server on this computer belongs to the administrator. Put sudo in front")
	} else if err != nil {
		return errors.New("there is no server here yet. Start it first")
	}
	if err := s.lower(); err != nil {
		return err
	}
	door, err := openDoor(s.data)
	if err != nil {
		return err
	}
	known, own, port := s.running()
	fmt.Print(howTo(door, known, own, port))
	return nil
}

// howTo says how a device is connected.
func howTo(d *Door, known []string, own bool, port string) string {
	if len(known) == 0 {
		return fmt.Sprintf("  In LibreWispr, open Models > My own server, and paste this link. Put the address of this computer into it first, for example 192.168.1.20:\n\n  %s\n",
			strings.Replace(d.link("https://ADDRESS:"+port, own), "ADDRESS%3A", "ADDRESS:", 1))
	}
	out := "  In LibreWispr, open Models > My own server, and paste this link:\n\n  " + d.link(known[0], own) + "\n"
	for _, more := range known[1:] {
		out += "\n  Or, for a device that uses Tailscale:\n\n  " + d.link(more, own) + "\n"
	}
	return out + "\n  The link contains the key to this server, so keep it to yourself.\n"
}

// webServer gives everybody little time from the first byte on. Whoever has the key gets more, see ServeHTTP.
func webServer(app http.Handler) *http.Server {
	return &http.Server{Handler: app, ReadHeaderTimeout: 10 * time.Second, ReadTimeout: 20 * time.Second, WriteTimeout: 30 * time.Second, IdleTimeout: 30 * time.Second, MaxHeaderBytes: 16_000, ErrorLog: log.New(io.Discard, "", 0)} // what it writes can hold addresses
}

func (s *Settings) serve(version string) error {
	l, err := net.Listen("tcp", s.listen)
	if errors.Is(err, syscall.EADDRINUSE) {
		return fmt.Errorf("another program already uses %s. Is the server running already? Otherwise choose another port, such as --listen :8646", s.listen)
	}
	if err != nil {
		return err
	}
	if s.port() == "0" { // whichever is free
		s.listen = strings.TrimSuffix(s.listen, "0") + fmt.Sprint(l.Addr().(*net.TCPAddr).Port)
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
	door, err := openDoor(s.data)
	if err != nil {
		return err
	}
	known, own := s.addresses()
	if err := os.WriteFile(filepath.Join(s.data, "address"), []byte(map[bool]string{true: "own", false: "here"}[own]+" "+s.port()+"\n"+strings.Join(known, "\n")+"\n"), 0o600); err != nil {
		return err
	}
	fmt.Printf("LibreWispr voice server %s, on port %s\n\n  Data      %s\n", version, s.port(), s.data)
	for i, a := range known {
		fmt.Printf("  %-9s %s\n", map[bool]string{true: "Address", false: "or"}[i == 0], a)
	}

	ctx, done := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer done()
	joined := filepath.Join(s.data, "joined")
	app := &Server{door: door, version: version, proxied: own, state: "looking", big: make(chan struct{}, 3), joined: func() { os.WriteFile(joined, nil, 0o600) }}
	hall := newHall(l, door.cert, own)
	web := webServer(app)
	failed := make(chan error, 1)
	go func() { failed <- web.Serve(hall) }()

	models := make(chan struct{})
	go func() {
		defer close(models)
		for { // it stays, and says what is wrong to whoever asks. Somebody may be making room on the disk, or on the card
			err := s.prepare(ctx, app)
			if ctx.Err() != nil {
				return
			}
			if err == nil {
				break
			}
			fmt.Fprintf(os.Stderr, "\nThe voice server can't start: %v\nThe next try is in %s\n", err, later)
			select {
			case <-ctx.Done():
				return
			case <-time.After(later):
			}
		}
		if _, err := os.Stat(joined); err != nil && os.Getenv("INVOCATION_ID") == "" { // as a service, "install" has printed it, and the key has no business in the system's log
			fmt.Printf("\n%s\n", howTo(door, known, own, s.port()))
		} else {
			fmt.Printf("\nTo connect another device: librewispr-voice link\n")
		}
	}()
	select {
	case err = <-failed:
	case <-ctx.Done():
		err = nil
	}
	done()
	wait, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	web.Shutdown(wait)
	<-models
	for _, r := range app.runners() {
		r.gone(wait)
	}
	return err
}

// again: how long to wait before a download is tried once more. later: the same for everything.
var again, later = 20 * time.Second, 10 * time.Minute

// prepare gets everything going: the engine, the models, and a first sentence.
func (s *Settings) prepare(ctx context.Context, app *Server) (err error) {
	defer func() {
		if err != nil {
			app.now("stuck", 0, brief(err))
		}
	}()
	fetch := &Fetcher{mirror: s.mirror, web: &http.Client{Transport: &http.Transport{Proxy: http.ProxyFromEnvironment, ResponseHeaderTimeout: time.Minute, TLSHandshakeTimeout: 20 * time.Second}}, pause: again}
	show := progress()
	fetch.say = func(done, total int64) {
		app.now("downloading", min(1, float64(done)/float64(max(1, total))), "")
		show(done, total)
	}
	try := kinds()
	if s.engine != "" {
		try = []string{s.engine}
	}
	var last error
	for _, kind := range try {
		app.now("looking", 0, "")
		e, err := s.engineOf(ctx, fetch, builds[kind])
		if err == nil {
			err = s.begin(ctx, app, fetch, e)
		}
		if err == nil || ctx.Err() != nil {
			return err
		}
		var final *Final
		if errors.As(err, &final) { // no other engine would change that
			return err
		}
		last = err
		fmt.Printf("\n%s can't be used: %v\n", builds[kind].label, err)
	}
	return last
}

// Final: a fault that has nothing to do with the engine.
type Final struct{ error }

func (f *Final) Unwrap() error { return f.error }

func (s *Settings) engineOf(ctx context.Context, fetch *Fetcher, b Build) (*Engine, error) {
	folder := filepath.Join(s.data, "engines", release+"-"+b.kind)
	e := &Engine{Build: b, folder: folder}
	if _, err := os.Stat(filepath.Join(folder, "llama-server")); err != nil {
		fresh := folder + ".new"
		if err := errors.Join(os.RemoveAll(fresh), os.MkdirAll(fresh, 0o700)); err != nil {
			return nil, &Final{err}
		}
		fetch.done, fetch.total = 0, 0
		for _, f := range b.files {
			fetch.total += f.size
		}
		if err := room(s.data, 4*fetch.total); err != nil {
			return nil, &Final{err}
		}
		fmt.Printf("\nDownloading llama.cpp for %s, %.2f GB\n", map[string]string{"cuda": "NVIDIA cards", "vulkan": "AMD and Intel graphics", "cpu": "the processor"}[b.kind], float64(fetch.total)/1e9)
		for _, f := range b.files {
			packed := filepath.Join(s.data, "engines", f.name())
			if err := fetch.get(ctx, f, packed); err != nil {
				return nil, err
			}
			if err := errors.Join(unpack(packed, fresh), os.Remove(packed)); err != nil {
				return nil, &Final{err}
			}
		}
		if err := os.Rename(fresh, folder); err != nil {
			return nil, &Final{err}
		}
	}
	return e, e.look(ctx)
}

// pick chooses the models for a card, and puts what the user wants instead in their place.
func (s *Settings) pick(c *Card) (Choice, error) {
	gb := c.worth()
	if s.size != "" {
		fmt.Sscanf(s.size, "%g", &gb)
	}
	out := suits(gb)
	var err error
	for _, w := range []struct {
		name, want string
		known      []*Model
		args       []string
		at         **Model
	}{{"speech", s.speech, speechModels, listens, &out.speech}, {"cleanup", s.cleanup, cleanupModels, tidies, &out.cleanup}, {"writer", s.writer, writerModels, writes, &out.writer}} {
		if w.want == "" {
			continue
		}
		if *w.at, err = wanted(w.name, w.want, w.known, w.args); err != nil {
			return out, err
		}
	}
	if out.speech == nil {
		return out, errors.New("a voice server needs a speech model")
	}
	return out, nil
}

func wanted(name, want string, known []*Model, args []string) (*Model, error) {
	if want == "none" {
		return nil, nil
	}
	if m := byID(known, want); m != nil {
		return m, nil
	}
	if !strings.HasSuffix(want, ".gguf") {
		ids := []string{}
		for _, m := range known {
			ids = append(ids, m.id)
		}
		return nil, fmt.Errorf("--%s: there is no model %q. There is %s, or a file of your own that ends in .gguf", name, want, strings.Join(ids, ", "))
	}
	if _, err := os.Stat(want); err != nil {
		return nil, fmt.Errorf("--%s: %w", name, err)
	}
	m := &Model{id: strings.TrimSuffix(filepath.Base(want), ".gguf"), args: args, own: []string{want}}
	m.label = m.id
	if eyes, _ := filepath.Glob(filepath.Join(filepath.Dir(want), "mmproj-*.gguf")); len(eyes) == 1 {
		m.own = append(m.own, eyes[0])
	} else if name == "speech" {
		return nil, fmt.Errorf("--speech: a speech model has a second file, mmproj-….gguf. Exactly one has to be next to %s", want)
	}
	return m, nil
}

func (s *Settings) begin(ctx context.Context, app *Server, fetch *Fetcher, e *Engine) error {
	choice, err := s.pick(e.card)
	if err != nil {
		return &Final{err}
	}
	fmt.Printf("\n  Graphics  %s\n  Speech    %s\n", e.card.text(e.Build), choice.speech.label)
	models := []*Model{choice.speech}
	for _, m := range []struct {
		name string
		m    *Model
	}{{"Clean-up", choice.cleanup}, {"Notes", choice.writer}} {
		if m.m != nil {
			fmt.Printf("  %-9s %s\n", m.name, m.m.label)
			models = append(models, m.m)
		}
	}
	app.mu.Lock()
	app.plan = choice
	app.mu.Unlock()
	paths, err := s.fetchModels(ctx, fetch, models)
	if err != nil {
		return &Final{err}
	}
	app.now("loading", 0, "")
	fmt.Println("\nLoading the models")
	ctx, stop := context.WithCancel(ctx) // of this attempt
	runners := map[*Model]*Runner{}
	give := func(err error) error {
		stop()
		wait, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		for _, r := range runners {
			r.gone(wait)
		}
		return err
	}
	for i, m := range models {
		r := newRunner(e, m, paths[i])
		runners[m] = r
		first := make(chan error, 1)
		go r.run(ctx, first)
		if err := <-first; err != nil {
			return give(fmt.Errorf("%s doesn't load: %w", m.label, err))
		}
		if m != choice.speech {
			continue
		}
		took, heard, err := listen(ctx, r)
		if err != nil {
			return give(err)
		}
		if alike(sampleSays, heard) < 0.7 {
			return give(errors.New("the speech model hears the wrong words with it"))
		}
		app.mu.Lock()
		app.took = took
		app.mu.Unlock()
	}
	if choice.cleanup != nil {
		warm(ctx, runners[choice.cleanup])
	}
	app.mu.Lock()
	app.speech, app.cleanup, app.writer = runners[choice.speech], nil, nil
	if choice.cleanup != nil {
		app.cleanup = runners[choice.cleanup]
	}
	if choice.writer != nil {
		app.writer = runners[choice.writer]
	}
	took := app.took
	app.mu.Unlock()
	app.now("ready", 1, "")
	fmt.Printf("Ready. A sentence of 6 seconds takes %.2f seconds\n", took.Seconds())
	return nil
}

func (s *Settings) fetchModels(ctx context.Context, fetch *Fetcher, models []*Model) ([][]string, error) {
	out := make([][]string, len(models))
	type job struct {
		File
		to string
	}
	jobs := []job{}
	fetch.done, fetch.total = 0, 0
	for i, m := range models {
		if len(m.own) > 0 {
			out[i] = m.own
			continue
		}
		folder := filepath.Join(s.data, "models", m.id)
		if err := os.MkdirAll(folder, 0o700); err != nil {
			return nil, err
		}
		for _, f := range m.files {
			to := filepath.Join(folder, f.name())
			out[i] = append(out[i], to)
			if _, err := os.Stat(to); err != nil {
				fetch.total += f.size
				jobs = append(jobs, job{f, to})
			}
		}
	}
	if len(jobs) == 0 {
		return out, nil
	}
	have := int64(0)
	for _, j := range jobs {
		if about, err := os.Stat(j.to + ".part"); err == nil {
			have += about.Size()
		}
	}
	if err := room(s.data, fetch.total-have); err != nil {
		return nil, err
	}
	fmt.Printf("\nDownloading the models, %.1f GB\n", float64(fetch.total)/1e9)
	for _, j := range jobs {
		if err := fetch.get(ctx, j.File, j.to); err != nil {
			return nil, err
		}
	}
	return out, nil
}

// listen has the model hear the test sentence. The first time graphics cards take a few seconds, so the fastest of three counts.
func listen(ctx context.Context, r *Runner) (best time.Duration, heard string, err error) {
	for range 3 {
		begun := time.Now()
		parts, err := transcribe(ctx, r, sample, "en")
		if err != nil {
			return 0, "", err
		}
		took := time.Since(begun)
		if best == 0 || took < best {
			best = took
		}
		heard = ""
		for _, p := range parts {
			heard += p.Text + " "
		}
	}
	return best, heard, nil
}

// warm has the clean-up model write a few words, so that the first dictation doesn't wait for it.
func warm(ctx context.Context, r *Runner) {
	for _, n := range []string{"one", "one two three four", "one two three four five six seven eight nine ten eleven twelve"} {
		body := `{"messages":[{"role":"user","content":"` + n + `"}],"max_tokens":24,"temperature":0}`
		if w, done, err := r.ask(ctx, "/v1/chat/completions", "application/json", strings.NewReader(body)); err == nil {
			io.Copy(io.Discard, w.Body)
			done()
		}
	}
}

// progress shows how far a download is: in one line for somebody who watches, and every tenth in a log.
func progress() func(done, total int64) {
	about, err := os.Stdout.Stat()
	watched, last := err == nil && about.Mode()&os.ModeCharDevice != 0, int64(-1)
	return func(done, total int64) {
		now := done * 100 / max(1, total)
		if !watched {
			now -= now % 10
		}
		if now == last || now > 100 {
			return
		}
		last = now
		if watched {
			fmt.Printf("\r  %d%%, %.1f of %.1f GB   ", now, float64(done)/1e9, float64(total)/1e9)
			if now == 100 {
				fmt.Println()
			}
			return
		}
		fmt.Printf("  %d%%\n", now)
	}
}
