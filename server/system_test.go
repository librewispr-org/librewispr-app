// SPDX-License-Identifier: AGPL-3.0-or-later

//go:build !windows

package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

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

func TestTwoOfTheseProgramsAtTheSameMoment(t *testing.T) {
	s, done := &Settings{data: t.TempDir()}, make(chan error)
	for range 8 {
		go func() {
			for range 300 {
				if err := s.settle(); err != nil {
					done <- err
					return
				}
			}
			done <- nil
		}()
	}
	for range 8 {
		if err := <-done; err != nil {
			t.Error(err)
		}
	}
}
