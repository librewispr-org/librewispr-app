// SPDX-License-Identifier: AGPL-3.0-or-later

package voice

import (
	"bytes"
	"context"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"math"
	"os"
	"os/exec"
	"slices"
	"strings"
	"sync"
	"time"
)

const rate = 16000 // samples a second, as the speech models want them

var (
	errSound = errors.New("this isn't a recording that can be read")
	errLong  = errors.New("the engine can't read it in one piece")
	errHours = errors.New("this recording is too long")
	errFull  = errors.New("no memory is left for another recording")
)

// decode reads a recording: WAV by itself, and nearly everything else with ffmpeg if that is there. It gives nil for one that only the engine can read.
func decode(ctx context.Context, raw []byte) ([]int16, error) {
	if len(raw) > 12 && string(raw[:4]) == "RIFF" && string(raw[8:12]) == "WAVE" {
		if pcm, err := wav(raw); !errors.Is(err, errSound) {
			return pcm, err
		}
	}
	if tool, err := exec.LookPath("ffmpeg"); err == nil {
		return convert(ctx, tool, raw, reads(tool))
	}
	if bytes.HasPrefix(raw, []byte("ID3")) || bytes.HasPrefix(raw, []byte("fLaC")) || len(raw) > 2 && raw[0] == 0xff && raw[1]&0xe0 == 0xe0 {
		return nil, nil
	}
	return nil, errSound
}

func wav(raw []byte) ([]int16, error) {
	var kind, channels, bits, hz int
	for at := 12; at+8 <= len(raw); {
		name, size := string(raw[at:at+4]), int(binary.LittleEndian.Uint32(raw[at+4:]))
		body := raw[at+8:]
		if size > len(body) { // written before anybody knew how long it would get
			size = len(body)
		}
		body = body[:size]
		switch {
		case name == "fmt " && size >= 16:
			kind, channels, hz, bits = int(binary.LittleEndian.Uint16(body)), int(binary.LittleEndian.Uint16(body[2:])), int(binary.LittleEndian.Uint32(body[4:])), int(binary.LittleEndian.Uint16(body[14:]))
			if kind == 0xfffe && size >= 26 {
				kind = int(binary.LittleEndian.Uint16(body[24:]))
			}
		case name == "data":
			if channels < 1 || channels > 32 || hz < 4000 || hz > 384_000 {
				return nil, errSound
			}
			return samples(body, kind, channels, bits, hz)
		}
		at += 8 + size + size&1
	}
	return nil, errSound
}

func samples(body []byte, kind, channels, bits, hz int) ([]int16, error) {
	var one func([]byte) float64
	switch {
	case kind == 1 && bits == 8:
		one = func(b []byte) float64 { return (float64(b[0]) - 128) * 256 }
	case kind == 1 && bits == 16:
		one = func(b []byte) float64 { return float64(int16(binary.LittleEndian.Uint16(b))) }
	case kind == 1 && bits == 24:
		one = func(b []byte) float64 {
			return float64(int32(uint32(b[0])<<8|uint32(b[1])<<16|uint32(b[2])<<24)) / 65536
		}
	case kind == 1 && bits == 32:
		one = func(b []byte) float64 { return float64(int32(binary.LittleEndian.Uint32(b))) / 65536 }
	case kind == 3 && bits == 32:
		one = func(b []byte) float64 { return float64(math.Float32frombits(binary.LittleEndian.Uint32(b))) * 32768 }
	default:
		return nil, errSound
	}
	wide := bits / 8
	n := len(body) / wide / channels
	long := n
	if hz != rate {
		long = int(float64(n) / (float64(hz) / rate))
	}
	out, err := space(long)
	if err != nil {
		return nil, err
	}
	out = out[:long]
	x := func(i int) (v float64) { // the sound stays as it was sent, because unpacked it would take many times as much
		for c := range channels {
			v += one(body[(i*channels+c)*wide:]) / float64(channels)
		}
		return v
	}
	if hz == rate {
		for i := range out {
			out[i] = whole(x(i))
		}
	} else {
		resample(out, x, n, hz)
	}
	return out, nil
}

// space is an empty recording with room for this many samples, if there is so much memory. "stock.give" has to follow, with its capacity.
func space(samples int) ([]int16, error) {
	if samples > longest {
		return nil, errHours
	}
	if !stock.take(samples * aSample) {
		return nil, errFull
	}
	return make([]int16, 0, samples), nil
}

func whole(v float64) int16 {
	if v != v { // "not a number"
		return 0
	}
	return int16(math.Round(max(-32768, min(32767, v))))
}

// resample brings n samples to 16,000 a second, without letting what is too high for that fold back into it.
func resample(out []int16, x func(int) float64, n, hz int) {
	step := float64(hz) / rate
	width := max(1, step) // of the filter, in samples of the input
	const lobes = 16
	reach := lobes * width
	near, first := make([]float64, 0, 2*int(reach)+3), 0 // the samples around this place
	for i := range out {
		at := float64(i) * step
		from, to := max(0, int(math.Ceil(at-reach))), min(n-1, int(at+reach))
		if skip := min(from-first, len(near)); skip > 0 {
			near = near[:copy(near, near[skip:])]
		}
		first = from
		for len(near) < to-from+1 {
			near = append(near, x(from+len(near)))
		}
		sum, all := 0.0, 0.0
		for j := from; j <= to; j++ {
			d := (float64(j) - at) / width
			w := 0.5 + 0.5*math.Cos(math.Pi*d/lobes)
			if d != 0 {
				w *= math.Sin(math.Pi*d) / (math.Pi * d)
			}
			sum += w * near[j-from]
			all += w
		}
		if all > 0 {
			out[i] = whole(sum / all)
		}
	}
}

// A playlist can call itself talk.mp3 and have ffmpeg open other files or addresses. So only formats that hold their own sound are read, and nothing can be opened by a name.
const formats = "wav,w64,mp3,mov,mp4,m4a,3gp,aac,flac,ogg,matroska,webm,asf,aiff,avi,caf,amr,au,mpeg,mpegts,flv,wv,ape,tta,ac3,eac3,dts,rm,gsm,voc"

// reads is how ffmpeg gets the recording. A pipe wouldn't do: the files of iPhones say at their end how to read them. Since 6.1, ffmpeg can be told to read what is
// already open, and may then open nothing else at all. Before that, it has to be allowed files. Of these formats only QuickTime can name another one, and that is
// off unless somebody asks for it (enable_drefs).
func reads(tool string) []string {
	if canRead(tool) {
		return []string{"-protocol_whitelist", "fd", "-format_whitelist", formats, "-fd", "3", "-i", "fd:"}
	}
	return []string{"-protocol_whitelist", "file", "-format_whitelist", formats, "-i", "/proc/self/fd/3"}
}

var known sync.Map

func canRead(tool string) bool {
	if v, ok := known.Load(tool); ok {
		return v.(bool)
	}
	said, _ := exec.Command(tool, "-hide_banner", "-protocols").Output()
	in, _, _ := strings.Cut(string(said), "Output:")
	can := slices.Contains(strings.Fields(in), "fd")
	known.Store(tool, can)
	return can
}

// convert lets ffmpeg read it from memory: the file has no name, and is never on a disk.
func convert(ctx context.Context, tool string, raw []byte, reads []string) ([]int16, error) {
	f, err := os.CreateTemp("/dev/shm", "librewispr-")
	if err != nil {
		return nil, err
	}
	defer f.Close()
	if err := os.Remove(f.Name()); err != nil {
		return nil, err
	}
	if _, err := f.Write(raw); err != nil {
		return nil, err
	}
	if _, err := f.Seek(0, io.SeekStart); err != nil {
		return nil, err
	}
	ctx, stop := context.WithTimeout(ctx, 10*time.Minute)
	defer stop()
	c := exec.CommandContext(ctx, tool, slices.Concat([]string{"-nostdin", "-v", "error"}, reads, []string{"-vn", "-sn", "-dn", "-f", "s16le", "-ac", "1", "-ar", fmt.Sprint(rate), "-"})...)
	c.ExtraFiles = []*os.File{f}
	out := &growing{}
	c.Stdout = out
	err = c.Run()
	if out.fault != nil || err != nil || len(out.pcm) == 0 {
		stock.give(cap(out.pcm) * aSample)
		if out.fault != nil {
			return nil, out.fault
		}
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		return nil, errSound
	}
	return out.pcm, nil
}

// growing takes the samples as they come, for as long as there is memory.
type growing struct {
	pcm   []int16
	odd   []byte // half a sample
	fault error
}

func (g *growing) Write(p []byte) (int, error) {
	n := len(p)
	if len(g.odd) > 0 {
		p, g.odd = append(g.odd, p...), nil
	}
	if want := len(g.pcm) + len(p)/2; want > cap(g.pcm) {
		more, err := space(min(max(want, 2*cap(g.pcm), 60*rate), max(want, longest)))
		if err != nil {
			g.fault = err
			return 0, err
		}
		more = append(more, g.pcm...)
		stock.give(cap(g.pcm) * aSample)
		g.pcm = more
	}
	for ; len(p) > 1; p = p[2:] {
		g.pcm = append(g.pcm, int16(binary.LittleEndian.Uint16(p)))
	}
	if len(p) == 1 {
		g.odd = []byte{p[0]}
	}
	return n, nil
}

// cut: speech models hear half a minute at a time. Pieces of at most 27 seconds, cut at the quietest tenth of a second after the fifteenth.
func cut(pcm []int16) (pieces [][]int16) {
	const most, least, tenth = 27 * rate, 15 * rate, rate / 10
	for len(pcm) > most {
		at, quiet := least, math.Inf(1)
		for i := least; i+tenth <= most; i += tenth {
			loud := 0.0
			for _, v := range pcm[i : i+tenth] {
				loud += float64(v) * float64(v)
			}
			if loud < quiet {
				at, quiet = i, loud
			}
		}
		at += tenth / 2
		pieces = append(pieces, pcm[:at])
		pcm = pcm[at:]
	}
	return append(pieces, pcm)
}

func asWav(pcm []int16) []byte {
	b := bytes.NewBuffer(make([]byte, 0, 44+len(pcm)*2))
	n := uint32(len(pcm) * 2)
	b.WriteString("RIFF")
	binary.Write(b, binary.LittleEndian, 36+n)
	b.WriteString("WAVEfmt ")
	binary.Write(b, binary.LittleEndian, []uint32{16, 1<<16 | 1, rate, rate * 2, 16<<16 | 2})
	b.WriteString("data")
	binary.Write(b, binary.LittleEndian, n)
	binary.Write(b, binary.LittleEndian, pcm)
	return b.Bytes()
}

// alike: how much of a sentence was heard, from 0 to 1, whatever its signs and capitals.
func alike(said, heard string) float64 {
	words := func(s string) []string {
		return strings.FieldsFunc(strings.ToLower(s), func(r rune) bool { return !(r >= 'a' && r <= 'z' || r >= '0' && r <= '9') })
	}
	a, b := words(said), words(heard)
	row := make([]int, len(b)+1) // the longest run of words that both have in this order
	for _, x := range a {
		before := 0
		for j, y := range b {
			now := row[j+1]
			if x == y {
				row[j+1] = before + 1
			} else {
				row[j+1] = max(row[j+1], row[j])
			}
			before = now
		}
	}
	return 2 * float64(row[len(b)]) / float64(max(1, len(a)+len(b)))
}
