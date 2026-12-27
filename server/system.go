// SPDX-License-Identifier: AGPL-3.0-or-later

//go:build !windows

package main

// How the server gets along with the computer it runs on: whose files it writes, and that it runs only once.

import (
	"errors"
	"fmt"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
)

const container = 10001 // the user in a container

// The rule for everything here: the data folder belongs to a user without rights, who can put links into it. So the administrator's rights are given up
// before anything in it is opened, and what needs both sides is done by two programs.

// owner says who the data folder belongs to. A link on the way there has to be the administrator's own.
func (s *Settings) owner() (uid, gid int, err error) {
	for at := s.data; at != filepath.Dir(at); at = filepath.Dir(at) {
		about, err := os.Lstat(at)
		if errors.Is(err, fs.ErrNotExist) {
			continue
		}
		if err != nil {
			return 0, 0, err
		}
		if about.Mode()&fs.ModeSymlink != 0 && about.Sys().(*syscall.Stat_t).Uid != 0 {
			return 0, 0, fmt.Errorf("%s is a link that another user has made. Give the folder itself", at)
		}
	}
	about, err := os.Stat(s.data)
	if err != nil {
		return 0, 0, err
	}
	who := about.Sys().(*syscall.Stat_t)
	return int(who.Uid), int(who.Gid), nil
}

// settle prepares the data folder and gives up the administrator's rights where that is possible: whoever owns the folder is who this program goes on as.
func (s *Settings) settle() error {
	syscall.Umask(0o077)
	if os.Geteuid() == 0 { // before the folder is made. Anybody else may have as many links as they like
		if _, _, err := s.owner(); err != nil && !errors.Is(err, fs.ErrNotExist) {
			return err
		}
	}
	if err := os.MkdirAll(s.data, 0o700); err != nil {
		return fmt.Errorf("can't make the folder for the data: %w", err)
	}
	if err := s.lower(); err != nil {
		return err
	}
	try := filepath.Join(s.data, ".try")
	if err := os.WriteFile(try, nil, 0o600); err != nil {
		return fmt.Errorf("can't write to %s. It has to belong to the user that runs this, or to nobody but root", s.data)
	}
	if err := os.Remove(try); err != nil && !errors.Is(err, fs.ErrNotExist) { // another one of these programs may have been quicker
		return err
	}
	return nil
}

// lower gives up the administrator's rights.
func (s *Settings) lower() error {
	if os.Geteuid() != 0 {
		return nil
	}
	uid, gid, err := s.owner()
	if errors.Is(err, fs.ErrNotExist) {
		return nil
	}
	if err != nil {
		return err
	}
	if uid == 0 && inContainer() {
		uid, gid = container, container
		if err := giveTo(s.data, uid, gid); err != nil {
			return fmt.Errorf("can't take over %s: %w", s.data, err)
		}
	}
	if uid == 0 {
		return nil // it's the administrator's own folder
	}
	return become(uid, gid)
}

func become(uid, gid int) error {
	if syscall.Setgroups(nil) != nil || syscall.Setgid(gid) != nil || syscall.Setuid(uid) != nil {
		return fmt.Errorf("this can't go on as user %d, who owns the data. A container without any rights has to be started as that user: --user %d:%d", uid, uid, gid)
	}
	return nil
}

// lowest is for looking at a file that could be anything: as the owner of the data, and otherwise as nobody.
func (s *Settings) lowest() error {
	if err := s.lower(); err != nil || os.Geteuid() != 0 {
		return err
	}
	return become(65534, 65534)
}

// giveTo makes everything in a folder somebody's. It never leaves the folder, whatever is changed in it meanwhile.
func giveTo(folder string, uid, gid int) error {
	root, err := os.OpenRoot(folder)
	if err != nil {
		return err
	}
	defer root.Close()
	return fs.WalkDir(root.FS(), ".", func(path string, _ fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		about, err := root.Lstat(path)
		if err != nil {
			return err
		}
		if !about.IsDir() && about.Sys().(*syscall.Stat_t).Nlink > 1 {
			return fmt.Errorf("%s is also somewhere else, under another name. Take it out of this folder", filepath.Join(folder, path))
		}
		return root.Lchown(path, uid, gid)
	})
}

// self is this program once more, as somebody else.
func self(uid, gid int, folder string, args ...string) *exec.Cmd {
	me := "/proc/self/exe"
	if _, err := os.Stat(me); err != nil {
		me, _ = os.Executable()
	}
	c := exec.Command(me, append(args, "--data="+folder)...)
	c.Env, c.Dir, c.Stderr = []string{"GOMEMLIMIT=" + os.Getenv("GOMEMLIMIT")}, "/", os.Stderr
	c.SysProcAttr = &syscall.SysProcAttr{Credential: &syscall.Credential{Uid: uint32(uid), Gid: uint32(gid)}}
	return c
}

// backupInto writes a backup into a file that only the administrator can write, without reading the data as the administrator. False: they are the same.
func (s *Settings) backupInto(out *os.File) (bool, error) {
	if os.Geteuid() != 0 {
		return false, nil
	}
	uid, gid, err := s.owner()
	if errors.Is(err, fs.ErrNotExist) {
		return true, errors.New("there is no server here yet: " + s.data + " doesn't exist")
	}
	if err != nil || uid == 0 {
		return err != nil, err
	}
	c := self(uid, gid, s.data, "backup", "-")
	c.Stdout = out
	return true, c.Run()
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
