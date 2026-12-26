// SPDX-License-Identifier: AGPL-3.0-or-later

//go:build !windows

package main

// How the server gets along with the computer it runs on: whose files it writes, and that it runs only once.

import (
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"syscall"
)

const container = 10001 // the user in a container

// settle prepares the data folder and gives up the administrator's rights where that is possible: whoever owns the folder is who this program goes on as.
func (s *Settings) settle() error { return s.settleFor(false) }

func (s *Settings) settleFor(keepOpen bool) error {
	syscall.Umask(0o077)
	if err := os.MkdirAll(s.data, 0o700); err != nil {
		return fmt.Errorf("can't make the folder for the data: %w", err)
	}
	if os.Geteuid() == 0 {
		about, err := os.Stat(s.data)
		if err != nil {
			return err
		}
		owner := about.Sys().(*syscall.Stat_t)
		uid, gid := int(owner.Uid), int(owner.Gid)
		if uid == 0 && inContainer() {
			uid, gid = container, container
			if err := giveTo(s.data, uid, gid); err != nil {
				return fmt.Errorf("can't take over %s: %w", s.data, err)
			}
		}
		if uid != 0 && !keepOpen {
			if syscall.Setgroups(nil) != nil || syscall.Setgid(gid) != nil || syscall.Setuid(uid) != nil {
				return fmt.Errorf("this can't go on as the owner of %s. A container without any rights has to be started as that user: --user %d:%d", s.data, uid, gid)
			}
		}
	}
	try := filepath.Join(s.data, ".try")
	if err := os.WriteFile(try, nil, 0o600); err != nil {
		return fmt.Errorf("can't write to %s. It has to belong to the user that runs this, or to nobody but root", s.data)
	}
	return os.Remove(try)
}

func giveTo(folder string, uid, gid int) error {
	return filepath.WalkDir(folder, func(path string, _ fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		return os.Lchown(path, uid, gid)
	})
}

// onlyOne is held by the running server, so that nobody restores a backup underneath it. Nil if somebody else has it.
func onlyOne(folder string) (*os.File, error) {
	if err := os.MkdirAll(folder, 0o700); err != nil {
		return nil, err
	}
	f, err := os.OpenFile(filepath.Join(folder, "lock"), os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return nil, err
	}
	if err := syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		f.Close()
		return nil, nil
	}
	return f, nil
}
