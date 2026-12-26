// SPDX-License-Identifier: AGPL-3.0-or-later

package voice

// What the server answers: the interface that OpenAI made common, and /v1/librewispr, which tells LibreWispr what there is.

import (
	"bytes"
	"context"
	"crypto/subtle"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"mime/multipart"
	"net/http"
	"net/textproto"
	"os"
	"runtime/debug"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
)

const (
	soundMost = 200 << 20 // bytes in one request: several hours of compressed speech
	textMost  = 40 << 20  // and in one with a conversation, which may have pictures in it
)

//go:embed welcome.html
var welcomePage string

type Refusal struct {
	status int
	why    string
}

func (r *Refusal) Error() string { return r.why }

type Server struct {
	door    *Door
	version string
	proxied bool // something in front of this server names its visitors
	crowd   Crowd

	mu                      sync.Mutex
	state                   string  // looking, downloading, loading, ready, stuck
	share                   float64 // of the download
	fault                   string
	took                    time.Duration // for the test sentence of six seconds
	speech, cleanup, writer *Runner
	plan                    Choice // what is being fetched

	big    chan struct{} // so many large requests are held in memory at once. The others wait
	joined func()        // somebody came with the key. Called once
	once   sync.Once
}

func (s *Server) runners() []*Runner {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := []*Runner{}
	for _, r := range []*Runner{s.speech, s.cleanup, s.writer} {
		if r != nil {
			out = append(out, r)
		}
	}
	return out
}

func (s *Server) now(state string, share float64, fault string) {
	s.mu.Lock()
	s.state, s.share, s.fault = state, share, fault
	s.mu.Unlock()
}

func (s *Server) waiting() string {
	s.mu.Lock()
	defer s.mu.Unlock()
	switch s.state {
	case "downloading":
		return fmt.Sprintf("The voice server is still downloading its models (%.0f%%)", s.share*100)
	case "stuck":
		return "The voice server can't start: " + s.fault
	}
	return "The voice server is still starting"
}

func (s *Server) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	defer func() {
		switch p := recover(); p {
		case nil:
		case http.ErrAbortHandler:
			panic(p)
		default:
			fmt.Fprintf(os.Stderr, "server trouble: %v\n%s", p, debug.Stack())
			no(w, 500, "The voice server has a problem")
		}
	}()
	line, from := http.NewResponseController(w), s.from(r)
	body := &steady{ReadCloser: r.Body, line: line, begun: time.Now()}
	r.Body = body
	defer func() {
		if r.ContentLength != 0 && !body.done { // something is still coming that nobody wants. It gets a moment, and then the line is cut
			line.SetReadDeadline(time.Now().Add(2 * time.Second))
		}
	}()
	if !s.crowd.enter(from, requestsEach) {
		w.Header().Set("Connection", "close")
		no(w, 429, "Too many requests at once")
		return
	}
	defer s.crowd.leave(from)
	path := strings.TrimRight(r.URL.Path, "/")
	member := subtle.ConstantTimeCompare([]byte(strings.TrimSpace(strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer "))), []byte(s.door.key)) == 1
	if !member {
		if r.ContentLength != 0 {
			w.Header().Set("Connection", "close")
		}
		if !s.crowd.enter("strangers", strangersAtOnce) {
			no(w, 503, "Too many requests at once")
			return
		}
		defer s.crowd.leave("strangers")
	}
	if r.Method == "GET" && path == "" {
		h := w.Header()
		h.Set("Content-Type", "text/html; charset=utf-8")
		h.Set("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
		h.Set("X-Content-Type-Options", "nosniff")
		h.Set("Referrer-Policy", "no-referrer")
		io.WriteString(w, strings.NewReplacer("{version}", s.version, "{source}", source).Replace(welcomePage))
		return
	}
	if r.Method == "GET" && path == "/health" {
		s.mu.Lock()
		state := s.state
		s.mu.Unlock()
		answer(w, 200, map[string]any{"ok": state != "stuck", "state": state})
		return
	}
	if !member {
		w.Header().Set("Connection", "close")
		no(w, 401, "Wrong or missing API key")
		return
	}
	s.once.Do(s.joined)
	line.SetWriteDeadline(time.Time{}) // hearing takes as long as it takes. "answer" and "write" set one again
	var err error
	switch r.Method + " " + path {
	case "GET /v1/librewispr":
		s.about(w)
	case "GET /v1/models":
		err = s.models(w)
	case "POST /v1/audio/transcriptions":
		err = s.hear(w, r)
	case "POST /v1/chat/completions":
		err = s.write(w, r)
	default:
		err = &Refusal{404, "There's nothing here. The voice server answers /v1/audio/transcriptions, /v1/chat/completions and /v1/models"}
	}
	var refusal *Refusal
	switch {
	case err == nil || r.Context().Err() != nil: // or they have hung up
	case errors.As(err, &refusal):
		w.Header().Set("Connection", "close")
		no(w, refusal.status, refusal.why)
	default:
		fmt.Fprintln(os.Stderr, "server trouble:", err)
		no(w, 502, "The model stopped working. It starts again by itself")
	}
}

func answer(w http.ResponseWriter, status int, what any) {
	raw, _ := json.Marshal(what)
	http.NewResponseController(w).SetWriteDeadline(time.Now().Add(patience(int64(len(raw)))))
	h := w.Header()
	h.Set("Content-Type", "application/json")
	h.Set("Content-Length", strconv.Itoa(len(raw)))
	h.Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	w.Write(raw)
}

func no(w http.ResponseWriter, status int, why string) {
	answer(w, status, map[string]any{"error": map[string]string{"message": why, "type": "invalid_request_error"}})
}

func (s *Server) about(w http.ResponseWriter) {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := map[string]any{"version": s.version, "state": s.state, "progress": s.share}
	if s.fault != "" {
		out["fault"] = s.fault
	}
	if s.took > 0 {
		out["sample_ms"] = s.took.Milliseconds()
	}
	for name, m := range map[string]*Model{"speech": s.plan.speech, "cleanup": s.plan.cleanup, "writer": s.plan.writer} {
		if m != nil {
			out[name] = map[string]any{"id": m.id, "label": m.label, "languages": m.languages, "sees": name == "writer" && len(m.files)+len(m.own) > 1}
		}
	}
	answer(w, 200, out)
}

func (s *Server) models(w http.ResponseWriter) error {
	list := []map[string]any{}
	for _, r := range s.runners() {
		list = append(list, map[string]any{"id": r.model.id, "object": "model", "created": 0, "owned_by": "librewispr"})
	}
	if len(list) == 0 {
		return &Refusal{503, s.waiting()}
	}
	answer(w, 200, map[string]any{"object": "list", "data": list})
	return nil
}

// --- speech --------------------------------------------------------------------------------------------------------

type part struct {
	ID    int     `json:"id"`
	Start float64 `json:"start"`
	End   float64 `json:"end"`
	Text  string  `json:"text"`
}

func (s *Server) hear(w http.ResponseWriter, r *http.Request) error {
	if r.ContentLength > soundMost {
		return &Refusal{413, "At most 200 MB"}
	}
	leave, err := s.large(r)
	if err != nil {
		return err
	}
	defer leave()
	r.Body = http.MaxBytesReader(w, r.Body, soundMost)
	form, err := r.MultipartReader()
	if err != nil {
		return &Refusal{400, "Send the sound as a form field named file"}
	}
	var sound []byte
	said := map[string]string{}
	for {
		p, err := form.NextPart()
		if err == io.EOF {
			break
		}
		if err != nil {
			return &Refusal{400, "The form can't be read"}
		}
		if p.FormName() == "file" {
			sound, err = io.ReadAll(p)
		} else if len(said) < 50 {
			var v []byte
			v, err = io.ReadAll(io.LimitReader(p, 20_000))
			said[p.FormName()] = strings.TrimSpace(string(v))
		}
		var long *http.MaxBytesError
		if errors.As(err, &long) {
			return &Refusal{413, "At most 200 MB"}
		}
		if err != nil {
			return &Refusal{400, "The form can't be read"}
		}
	}
	if len(sound) == 0 {
		return &Refusal{400, "Send the sound as a form field named file"}
	}
	s.mu.Lock()
	model := s.speech
	s.mu.Unlock()
	if !model.ready() {
		return &Refusal{503, s.waiting()}
	}
	kind := orElse(said["response_format"], "json")
	if !slices.Contains([]string{"json", "text", "verbose_json"}, kind) {
		return &Refusal{400, "response_format can be json, text or verbose_json"}
	}
	language, _, _ := strings.Cut(strings.ToLower(said["language"]), "-")
	if known := model.model.languages; language != "" && len(known) > 0 && !slices.Contains(known, language) {
		return &Refusal{400, fmt.Sprintf("%s doesn't know the language %q. It knows %s", model.model.label, language, strings.Join(known, ", "))}
	}
	parts, err := transcribe(r.Context(), model, sound, language)
	if errors.Is(err, errHours) {
		return &Refusal{413, fmt.Sprintf("At most %d hours at a time", longest/3600/rate)}
	}
	if errors.Is(err, errFull) {
		return &Refusal{503, "The voice server is busy with other long recordings. Try again in a minute"}
	}
	if errors.Is(err, errLong) {
		return &Refusal{400, "Without ffmpeg on the server, MP3 and FLAC are only read up to half a minute. Install ffmpeg there, or send WAV"}
	}
	if errors.Is(err, errSound) {
		return &Refusal{400, "This recording can't be read. Send WAV, MP3 or FLAC, or install ffmpeg on the server for other formats"}
	}
	if err != nil {
		return err
	}
	words := []string{}
	for _, p := range parts {
		words = append(words, p.Text)
	}
	text := strings.Join(words, " ")
	http.NewResponseController(w).SetWriteDeadline(time.Now().Add(patience(int64(len(text)))))
	switch {
	case yes(said["stream"]):
		w.Header().Set("Content-Type", "text/event-stream")
		raw, _ := json.Marshal(map[string]string{"type": "transcript.text.done", "text": text})
		fmt.Fprintf(w, "data: %s\n\ndata: [DONE]\n\n", raw)
	case kind == "text":
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		io.WriteString(w, text+"\n")
	case kind == "verbose_json":
		end := 0.0
		if len(parts) > 0 {
			end = parts[len(parts)-1].End
		}
		answer(w, 200, map[string]any{"task": "transcribe", "language": language, "duration": end, "segments": parts, "text": text})
	default:
		answer(w, 200, map[string]string{"text": text})
	}
	return nil
}

// large lets in only a few of the requests that take a lot of memory. The others wait.
func (s *Server) large(r *http.Request) (leave func(), err error) {
	if r.ContentLength >= 0 && r.ContentLength <= 4<<20 {
		return func() {}, nil
	}
	select {
	case s.big <- struct{}{}:
		return func() { <-s.big }, nil
	case <-r.Context().Done():
		return nil, r.Context().Err()
	}
}

// transcribe hears a recording of any length, piece by piece.
func transcribe(ctx context.Context, model *Runner, sound []byte, language string) ([]part, error) {
	pcm, err := decode(ctx, sound)
	if err != nil {
		return nil, err
	}
	defer stock.give(cap(pcm) * aSample)
	if pcm == nil { // only the engine can read it
		t, err := one(ctx, model, sound, language)
		if err != nil && ctx.Err() == nil && model.ready() { // it's still there, so it was the recording
			return nil, errLong
		}
		return []part{{Text: t}}, err
	}
	out, at := []part{}, 0
	for _, piece := range cut(pcm) {
		if len(piece) > rate/10 {
			t, err := one(ctx, model, asWav(piece), language)
			if err != nil {
				return nil, err
			}
			if t != "" {
				out = append(out, part{len(out), round(at), round(at + len(piece)), t})
			}
		}
		at += len(piece)
	}
	return out, nil
}

func round(samples int) float64 { return float64(samples*100/rate) / 100 }

func one(ctx context.Context, model *Runner, sound []byte, language string) (string, error) {
	var body bytes.Buffer
	form := multipart.NewWriter(&body)
	fields := map[string]string{"model": model.model.id, "response_format": "json", "temperature": "0"}
	if language != "" {
		fields["language"] = language
	}
	for k, v := range fields {
		form.WriteField(k, v)
	}
	f, _ := form.CreatePart(textproto.MIMEHeader{"Content-Disposition": {`form-data; name="file"; filename="speech.wav"`}, "Content-Type": {"audio/wav"}})
	f.Write(sound)
	form.Close()
	r, done, err := model.ask(ctx, "/v1/audio/transcriptions", form.FormDataContentType(), &body)
	if err != nil {
		return "", err
	}
	defer done()
	raw, err := io.ReadAll(io.LimitReader(r.Body, 10<<20))
	var got struct{ Text *string }
	if err != nil || r.StatusCode != 200 || json.Unmarshal(raw, &got) != nil || got.Text == nil {
		return "", errors.Join(err, fmt.Errorf("%s answered %d", model.model.label, r.StatusCode)) // not what it said: that could quote somebody
	}
	return strings.Join(strings.Fields(*got.Text), " "), nil
}

// --- text ------------------------------------------------------------------------------------------------------------

// write passes a conversation on to the model that was asked for: the one that tidies up dictations, or the one that writes.
func (s *Server) write(w http.ResponseWriter, r *http.Request) error {
	leave, err := s.large(r)
	if err != nil {
		return err
	}
	defer leave()
	raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, textMost))
	if err != nil {
		return &Refusal{413, "At most 40 MB"}
	}
	var body struct{ Model string }
	if json.Unmarshal(raw, &body) != nil {
		return &Refusal{400, "Send JSON with a model"}
	}
	s.mu.Lock()
	var model *Runner
	names := []string{}
	for _, m := range []*Runner{s.cleanup, s.writer} {
		if m != nil {
			names = append(names, m.model.id)
			if m.model.id == body.Model {
				model = m
			}
		}
	}
	s.mu.Unlock()
	if model == nil && len(names) > 0 {
		return &Refusal{404, "That model isn't here. There is: " + strings.Join(names, ", ")}
	}
	if !model.ready() {
		return &Refusal{503, s.waiting()}
	}
	got, done, err := model.ask(r.Context(), "/v1/chat/completions", "application/json", bytes.NewReader(raw))
	if err != nil {
		return err
	}
	defer done()
	w.Header().Set("Content-Type", orElse(got.Header.Get("Content-Type"), "application/json"))
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(got.StatusCode)
	out, buf := http.NewResponseController(w), make([]byte, 32<<10)
	for {
		n, err := got.Body.Read(buf)
		if n > 0 {
			out.SetWriteDeadline(time.Now().Add(30 * time.Second)) // or whoever doesn't listen any more would keep the model from the others
			if _, err := w.Write(buf[:n]); err != nil {
				return nil
			}
			out.Flush()
		}
		if err == io.EOF {
			return nil
		}
		if err != nil { // half an answer must not look like a whole one
			panic(http.ErrAbortHandler)
		}
	}
}
