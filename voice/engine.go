// SPDX-License-Identifier: AGPL-3.0-or-later

package voice

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/base64"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

// A Card is a graphics card, or the chip inside a processor, as the engine sees it.
type Card struct {
	device, name string  // CUDA0
	gb           float64 // of memory
	own          bool    // memory of its own, and not the computer's
}

func (c *Card) text(b Build) string {
	if c == nil {
		return "none that can be used. The processor does the work"
	}
	return fmt.Sprintf("%s, %.0f GB (%s)", c.name, c.gb, b.label)
}

var (
	listed   = regexp.MustCompile(`(?m)^\s*((?:CUDA|Vulkan)\d+): (.+) \((\d+) MiB, \d+ MiB free\)`)
	separate = regexp.MustCompile(`(?i)nvidia|geforce|quadro|tesla|\bRX\b|radeon (pro|vii)|instinct|arc.* [ab]\d{3}`)
	driver   = regexp.MustCompile(` \((RADV|NVIDIA|DG2|BMG|AMD open)[^)]*\)$`)
)

// cards reads what `llama-server --list-devices` prints, the one with the most memory first. A program that only pretends to be a card is left out.
func cards(out string) (best *Card) {
	for _, m := range listed.FindAllStringSubmatch(out, -1) {
		mib, _ := strconv.ParseFloat(m[3], 64)
		c := &Card{device: m[1], name: driver.ReplaceAllString(m[2], ""), gb: mib / 1024, own: separate.MatchString(m[2])}
		if strings.Contains(strings.ToLower(c.name), "llvmpipe") {
			continue
		}
		if best == nil || c.own && !best.own || c.own == best.own && c.gb > best.gb {
			best = c
		}
	}
	return best
}

// worth is how much memory a card counts for when the models are picked. A chip that shares the computer's memory may have a lot of it, but it's slower.
func (c *Card) worth() float64 {
	switch {
	case c == nil:
		return 0
	case !c.own:
		return min(c.gb/2, 8)
	}
	return c.gb + 0.3 // a card with 24 GB says 23.99, or a little less
}

// kinds: which builds of the engine to try on this computer, the best one first.
var kinds = func() []string {
	out := []string{}
	_, device := os.Stat("/dev/nvidiactl")
	_, tool := exec.LookPath("nvidia-smi") // in Windows' own Linux (WSL) there is no such device
	if device == nil || tool == nil {
		out = append(out, "cuda")
	}
	if found, _ := filepath.Glob("/dev/dri/renderD*"); len(found) > 0 || len(out) > 0 {
		out = append(out, "vulkan")
	}
	return append(out, "cpu")
}

// An Engine is a build of llama.cpp on the disk.
type Engine struct {
	Build
	folder string
	card   *Card
}

func (e *Engine) command(ctx context.Context, args ...string) *exec.Cmd {
	c := exec.CommandContext(ctx, filepath.Join(e.folder, "llama-server"), args...)
	c.Dir = e.folder
	c.Env = append(os.Environ(), "LD_LIBRARY_PATH="+e.folder+":"+os.Getenv("LD_LIBRARY_PATH"))
	c.SysProcAttr = &syscall.SysProcAttr{Pdeathsig: syscall.SIGKILL} // should this program be killed, nobody would end the engine
	return c
}

// look asks the engine which cards it can use. The error says why it doesn't even start.
func (e *Engine) look(ctx context.Context) error {
	ctx, stop := context.WithTimeout(ctx, 30*time.Second)
	defer stop()
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	out, err := e.command(ctx, "--list-devices").CombinedOutput()
	if err != nil {
		return fmt.Errorf("it doesn't start: %s", why(string(out), err))
	}
	if e.card = cards(string(out)); e.card == nil && e.kind != "cpu" {
		return errors.New("it finds no graphics card. Is the driver installed?")
	}
	return nil
}

var trouble = regexp.MustCompile(`(?i)error|failed|not found|unable|out of memory|cannot`)

// why picks the line that says most from what the engine printed.
func why(out string, err error) string {
	lines := strings.Split(strings.TrimSpace(out), "\n")
	for i := len(lines) - 1; i >= 0; i-- {
		if trouble.MatchString(lines[i]) {
			return strings.TrimSpace(lines[i])
		}
	}
	if last := strings.TrimSpace(lines[len(lines)-1]); last != "" {
		return last
	}
	return fmt.Sprint(err)
}

// A Runner keeps one model in memory.
type Runner struct {
	engine *Engine
	model  *Model
	paths  []string
	url    string
	key    string
	web    *http.Client

	mu    sync.Mutex
	up    bool
	fault string
	turn  chan struct{} // it answers one after the other
	over  chan struct{} // closed when run is over
}

func newRunner(e *Engine, m *Model, paths []string) *Runner {
	raw := make([]byte, 24)
	rand.Read(raw)
	return &Runner{engine: e, model: m, paths: paths, key: base64.RawURLEncoding.EncodeToString(raw), turn: make(chan struct{}, 1), over: make(chan struct{}),
		web: &http.Client{Transport: &http.Transport{MaxIdleConnsPerHost: 4, IdleConnTimeout: time.Minute, DisableCompression: true}}}
}

func (r *Runner) args(port string) []string {
	a := []string{"--model", r.paths[0], "--alias", r.model.id, "--host", "127.0.0.1", "--port", port, "--parallel", "1", "--jinja", "--no-webui", "--offline", "--cache-ram", "256",
		"--threads", strconv.Itoa(max(2, min(8, runtime.NumCPU()/2)))}
	if len(r.paths) > 1 {
		a = append(a, "--mmproj", r.paths[1])
	}
	a = append(a, r.model.args...)
	if r.engine.card == nil {
		return append(a, "--device", "none")
	}
	return append(a, "--device", r.engine.card.device, "--n-gpu-layers", "99")
}

// run starts it, says once through `first` whether that worked, and starts it again whenever it ends, until ctx is over.
func (r *Runner) run(ctx context.Context, first chan<- error) {
	runtime.LockOSThread() // the engine is told when this thread ends, so it has to last as long as the engine
	defer runtime.UnlockOSThread()
	defer close(r.over)
	wait := time.Second
	for ctx.Err() == nil {
		begun := time.Now()
		err := r.once(ctx, func() {
			if first != nil {
				first <- nil
				first = nil
			}
		})
		r.set(false, err.Error())
		if ctx.Err() != nil {
			return
		}
		if first != nil {
			first <- err
			return
		}
		if time.Since(begun) > 10*time.Minute {
			wait = time.Second
		}
		fmt.Printf("%s stopped: %v. It starts again\n", r.model.label, err)
		select {
		case <-ctx.Done():
		case <-time.After(wait):
		}
		wait = min(2*wait, time.Minute)
	}
}

func (r *Runner) once(ctx context.Context, ready func()) error {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return err
	}
	port := strconv.Itoa(l.Addr().(*net.TCPAddr).Port)
	l.Close()
	r.url = "http://127.0.0.1:" + port
	ctx, stop := context.WithCancel(ctx)
	defer stop()
	c := r.engine.command(ctx, r.args(port)...)
	c.Env = append(c.Env, "LLAMA_API_KEY="+r.key)
	last := &tail{}
	c.Stdout, c.Stderr = last, last
	c.Cancel = func() error { return c.Process.Signal(syscall.SIGTERM) }
	c.WaitDelay = 5 * time.Second
	if err := c.Start(); err != nil {
		return err
	}
	ended := make(chan error, 1)
	over := make(chan struct{})
	go func() {
		for began := time.Now(); ; time.Sleep(100 * time.Millisecond) {
			select {
			case <-over:
				return
			default:
			}
			if w, err := r.web.Get(r.url + "/health"); err == nil {
				w.Body.Close()
				if w.StatusCode == 200 {
					last.close() // from here on it could print something about what it's asked
					r.set(true, "")
					ready()
					return
				}
			}
			if time.Since(began) > 10*time.Minute {
				ended <- errors.New("it took longer than ten minutes to load")
				stop()
				return
			}
		}
	}()
	err = c.Wait()
	close(over)
	select {
	case late := <-ended:
		return late
	default:
	}
	if ctx.Err() != nil {
		return ctx.Err()
	}
	return errors.New(why(last.text(), err))
}

func (r *Runner) set(up bool, fault string) {
	r.mu.Lock()
	r.up, r.fault = up, fault
	r.mu.Unlock()
}

// gone waits until the engine has ended.
func (r *Runner) gone(ctx context.Context) {
	select {
	case <-r.over:
	case <-ctx.Done():
	}
}

func (r *Runner) ready() bool {
	if r == nil {
		return false
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.up
}

// ask passes a request on to the model. Whoever hangs up while waiting for their turn is gone at once.
func (r *Runner) ask(ctx context.Context, path, kind string, body io.Reader) (*http.Response, func(), error) {
	select {
	case r.turn <- struct{}{}:
	case <-ctx.Done():
		return nil, nil, ctx.Err()
	}
	free := sync.OnceFunc(func() { <-r.turn })
	q, err := http.NewRequestWithContext(ctx, "POST", r.url+path, body)
	if err != nil {
		free()
		return nil, nil, err
	}
	q.Header.Set("Content-Type", kind)
	q.Header.Set("Authorization", "Bearer "+r.key)
	w, err := r.web.Do(q)
	if err != nil {
		free()
		return nil, nil, err
	}
	return w, func() { w.Body.Close(); free() }, nil
}

// tail keeps the end of what the engine prints while it starts, to say why it didn't. Later on, nothing is kept.
type tail struct {
	mu     sync.Mutex
	buf    []byte
	closed bool
}

func (t *tail) Write(p []byte) (int, error) {
	t.mu.Lock()
	defer t.mu.Unlock()
	if !t.closed {
		t.buf = append(t.buf, p...)
		if len(t.buf) > 64_000 {
			t.buf = bytes.Clone(t.buf[len(t.buf)-32_000:])
		}
	}
	return len(p), nil
}

func (t *tail) close() {
	t.mu.Lock()
	t.closed, t.buf = true, nil
	t.mu.Unlock()
}

func (t *tail) text() string {
	t.mu.Lock()
	defer t.mu.Unlock()
	return string(t.buf)
}
