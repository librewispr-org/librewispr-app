// SPDX-License-Identifier: AGPL-3.0-or-later

package voice

import (
	"archive/tar"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

// A Fetcher gets files that aren't here yet, and says how far it is.
type Fetcher struct {
	mirror      string // instead of huggingface.co and github.com: for a house without internet, and for tests
	web         *http.Client
	total, done int64
	say         func(done, total int64)
	pause       time.Duration // before trying again
}

var errWrong = errors.New("it isn't the right file")

func (f *Fetcher) from(url string) string {
	if f.mirror == "" {
		return url
	}
	for _, host := range []string{"https://huggingface.co/", "https://github.com/"} {
		url = strings.Replace(url, host, strings.TrimRight(f.mirror, "/")+"/", 1)
	}
	return url
}

// room says no before a download that wouldn't fit.
func room(folder string, need int64) error {
	var fs syscall.Statfs_t
	if err := syscall.Statfs(folder, &fs); err != nil {
		return err
	}
	if free := int64(fs.Bavail) * int64(fs.Bsize); free < need+1000*mb {
		return fmt.Errorf("not enough disk space in %s: this needs %.0f GB, and %.0f GB are free", folder, float64(need+1000*mb)/1e9, float64(free)/1e9)
	}
	return nil
}

// get makes sure that `file` is at `to`. It keeps trying as long as the network is the problem, and goes on where it stopped, also after a restart.
func (f *Fetcher) get(ctx context.Context, file File, to string) error {
	part, wrong := to+".part", 0
	for {
		err := f.goOn(ctx, file, part)
		if err == nil {
			return os.Rename(part, to)
		}
		if errors.Is(err, errWrong) {
			os.Remove(part)
			if wrong++; wrong == 2 {
				return fmt.Errorf("%s: %w", file.name(), err)
			}
		}
		var no refused
		if errors.As(err, &no) && no != 429 && no < 500 || errors.Is(err, syscall.ENOSPC) || errors.Is(err, os.ErrPermission) {
			return fmt.Errorf("%s: %w", file.name(), err)
		}
		fmt.Printf("Can't download right now (%v). It goes on in a moment\n", brief(err))
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(f.pause):
		}
	}
}

type refused int

func (r refused) Error() string { return fmt.Sprintf("the other side answered %d", int(r)) }

func brief(err error) string {
	s := err.Error()
	if i := strings.LastIndex(s, ": "); i > 0 && len(s) > 90 {
		return s[i+2:]
	}
	return s
}

func (f *Fetcher) goOn(ctx context.Context, file File, part string) error {
	out, err := os.OpenFile(part, os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return err
	}
	defer out.Close()
	sum := sha256.New()
	have, err := io.Copy(sum, out) // what came earlier counts for the checksum too
	if err != nil {
		return err
	}
	before := f.done
	defer func() { f.done = before }()
	if hex.EncodeToString(sum.Sum(nil)) == file.sha { // it was complete, and only its name was still missing
		before += file.size
		return nil
	}
	ctx, stop := context.WithCancel(ctx)
	defer stop()
	r, err := http.NewRequestWithContext(ctx, "GET", f.from(file.url), nil)
	if err != nil {
		return err
	}
	r.Header.Set("User-Agent", "LibreWispr")
	if have > 0 {
		r.Header.Set("Range", fmt.Sprintf("bytes=%d-", have))
	}
	w, err := f.web.Do(r)
	if err != nil {
		return err
	}
	defer w.Body.Close()
	switch {
	case w.StatusCode == 206:
	case w.StatusCode == 200:
		have = 0
		sum.Reset()
		if err := errors.Join(out.Truncate(0), second(out.Seek(0, io.SeekStart))); err != nil {
			return err
		}
	case w.StatusCode == 416: // more than there is
		return errWrong
	default:
		return refused(w.StatusCode)
	}
	silent := time.AfterFunc(time.Minute, stop) // a line that has gone dead
	defer silent.Stop()
	buf := make([]byte, 1<<20)
	for {
		n, err := w.Body.Read(buf)
		if n > 0 {
			silent.Reset(time.Minute)
			if _, err := out.Write(buf[:n]); err != nil {
				return err
			}
			sum.Write(buf[:n])
			have += int64(n)
			f.done = before + have
			f.say(f.done, f.total)
		}
		if err == io.EOF {
			break
		}
		if err != nil {
			return err
		}
	}
	if hex.EncodeToString(sum.Sum(nil)) != file.sha {
		return errWrong
	}
	before += have
	return out.Sync()
}

func second[T any](_ T, err error) error { return err }

// unpack puts the files of an archive into a folder, without the folder that the archive has around them. The archive was checked before.
func unpack(archive, folder string) error {
	f, err := os.Open(archive)
	if err != nil {
		return err
	}
	defer f.Close()
	z, err := gzip.NewReader(f)
	if err != nil {
		return err
	}
	for t := tar.NewReader(z); ; {
		h, err := t.Next()
		if err == io.EOF {
			return nil
		}
		if err != nil {
			return err
		}
		_, name, _ := strings.Cut(strings.TrimPrefix(filepath.ToSlash(h.Name), "./"), "/")
		if name == "" || !filepath.IsLocal(name) {
			continue
		}
		to := filepath.Join(folder, name)
		switch h.Typeflag {
		case tar.TypeDir:
			err = os.MkdirAll(to, 0o755)
		case tar.TypeSymlink:
			if filepath.IsLocal(filepath.Join(filepath.Dir(name), h.Linkname)) {
				err = os.Symlink(h.Linkname, to)
			}
		case tar.TypeReg:
			err = os.MkdirAll(filepath.Dir(to), 0o755)
			var out *os.File
			if err == nil {
				out, err = os.OpenFile(to, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, os.FileMode(h.Mode)&0o755|0o600)
			}
			if err == nil {
				_, err = io.Copy(out, t)
				err = errors.Join(err, out.Close())
			}
		}
		if err != nil {
			return err
		}
	}
}
