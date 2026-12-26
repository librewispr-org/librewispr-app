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
	"strings"
	"time"
)

const rate = 16000 // samples a second, as the speech models want them

var (
	errSound = errors.New("this isn't a recording that can be read")
	errLong  = errors.New("the engine can't read it in one piece")
)

// decode reads a recording: WAV by itself, and nearly everything else with ffmpeg if that is there. It gives nil for one that only the engine can read.
func decode(ctx context.Context, raw []byte) ([]int16, error) {
	if len(raw) > 12 && string(raw[:4]) == "RIFF" && string(raw[8:12]) == "WAVE" {
		if pcm, err := wav(raw); err == nil {
			return pcm, nil
		}
	}
	if tool, err := exec.LookPath("ffmpeg"); err == nil {
		return convert(ctx, tool, raw)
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
	x := make([]float64, len(body)/wide/channels)
	for i := range x {
		for c := range channels {
			x[i] += one(body[(i*channels+c)*wide:]) / float64(channels)
		}
	}
	if hz != rate {
		x = resample(x, hz)
	}
	out := make([]int16, len(x))
	for i, v := range x {
		if v == v { // not "not a number"
			out[i] = int16(math.Round(max(-32768, min(32767, v))))
		}
	}
	return out, nil
}

// resample brings sound to 16,000 samples a second, without letting what is too high for that fold back into it.
func resample(x []float64, hz int) []float64 {
	step := float64(hz) / rate
	width := max(1, step) // of the filter, in samples of the input
	const lobes = 16
	reach := lobes * width
	out := make([]float64, int(float64(len(x))/step))
	for i := range out {
		at := float64(i) * step
		sum, all := 0.0, 0.0
		for j := max(0, int(math.Ceil(at-reach))); j <= min(len(x)-1, int(at+reach)); j++ {
			d := (float64(j) - at) / width
			w := 0.5 + 0.5*math.Cos(math.Pi*d/lobes)
			if d != 0 {
				w *= math.Sin(math.Pi*d) / (math.Pi * d)
			}
			sum += w * x[j]
			all += w
		}
		if all > 0 {
			out[i] = sum / all
		}
	}
	return out
}

// A playlist can call itself talk.mp3 and have ffmpeg open other files or addresses. So only formats that hold their own sound are read.
const formats = "wav,w64,mp3,mov,mp4,m4a,3gp,aac,flac,ogg,matroska,webm,asf,aiff,avi,caf,amr,au,mpeg,mpegts,flv,wv,ape,tta,ac3,eac3,dts,rm,gsm,voc"

// convert lets ffmpeg read it from memory: the file has no name, and is never on a disk.
func convert(ctx context.Context, tool string, raw []byte) ([]int16, error) {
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
	ctx, stop := context.WithTimeout(ctx, 10*time.Minute)
	defer stop()
	c := exec.CommandContext(ctx, tool, "-nostdin", "-v", "error", "-protocol_whitelist", "file", "-format_whitelist", formats, "-i", "/proc/self/fd/3", "-vn", "-sn", "-dn", "-f", "s16le", "-ac", "1", "-ar", fmt.Sprint(rate), "-")
	c.ExtraFiles = []*os.File{f}
	var out bytes.Buffer
	c.Stdout = &limited{&out, 12 * 3600 * rate * 2}
	if err := c.Run(); err != nil || out.Len() < 2 {
		if ctx.Err() != nil {
			return nil, ctx.Err()
		}
		return nil, errSound
	}
	pcm := make([]int16, out.Len()/2)
	return pcm, binary.Read(&out, binary.LittleEndian, pcm)
}

type limited struct {
	to   io.Writer
	left int
}

func (l *limited) Write(p []byte) (int, error) {
	if l.left -= len(p); l.left < 0 {
		return 0, errors.New("too long")
	}
	return l.to.Write(p)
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
