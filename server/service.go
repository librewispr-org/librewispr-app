// SPDX-License-Identifier: AGPL-3.0-or-later

//go:build !windows

package main

// How the server becomes a service that starts with the computer.

import (
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"os/user"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

const (
	program = "/usr/local/bin/librewispr-server"
	person  = "librewispr-server" // the user that the service runs as
)

func service(more []string) string {
	line := program
	for _, a := range more {
		line += " " + strconv.Quote(strings.ReplaceAll(a, "%", "%%"))
	}
	return `[Unit]
Description=LibreWispr server
Documentation=https://librewispr.org/docs/self-hosting.html
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=` + line + `
User=` + person + `
Group=` + person + `
Environment=LIBREWISPR_DATA=` + systemFolder + `
StateDirectory=librewispr-server
StateDirectoryMode=0700
UMask=0077
Restart=always
RestartSec=5
# It needs one right, to use ports 80 and 443, and can't get any other
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=yes
MemoryMax=512M
Environment=GOMEMLIMIT=400MiB

[Install]
WantedBy=multi-user.target
`
}

func do(name string, args ...string) error {
	out, err := exec.Command(name, args...).CombinedOutput()
	if err != nil {
		return fmt.Errorf("%s %s: %s", name, strings.Join(args, " "), strings.TrimSpace(string(out)+" "+err.Error()))
	}
	return nil
}

func (s *Settings) install() error {
	if os.Geteuid() != 0 {
		return errors.New("this needs the administrator's rights: sudo ./librewispr-server install")
	}
	if _, err := os.Stat("/run/systemd/system"); err != nil {
		return errors.New("this computer doesn't use systemd, so it can't be made a service this way. Let your system start \"librewispr-server\" as you'd start other programs")
	}
	if len(s.given) == 0 { // an update: with the settings that it has
		if old, err := os.ReadFile(unit); err == nil {
			for _, l := range strings.Split(string(old), "\n") {
				if line, ok := strings.CutPrefix(l, "ExecStart="+program+" "); ok {
					for _, a := range strings.SplitAfter(line, "\" ") {
						if v, err := strconv.Unquote(strings.TrimSpace(a)); err == nil {
							s.given = append(s.given, strings.ReplaceAll(v, "%%", "%"))
						}
					}
				}
			}
			again, err := read(append(s.given, "install"))
			if err != nil {
				return err
			}
			again.given, *s = s.given, *again
		}
	}
	for _, g := range s.given {
		if strings.HasPrefix(g, "--data") {
			return errors.New("as a service it keeps its data in " + systemFolder)
		}
	}
	s.data = systemFolder
	if err := copyProgram(); err != nil {
		return err
	}
	if _, err := user.Lookup(person); err != nil {
		if err := do("useradd", "--system", "--user-group", "--home-dir", systemFolder, "--no-create-home", "--shell", "/usr/sbin/nologin", person); err != nil {
			return err
		}
	}
	who, err := user.Lookup(person)
	if err != nil {
		return err
	}
	uid, _ := strconv.Atoi(who.Uid)
	gid, _ := strconv.Atoi(who.Gid)
	if _, err := os.Stat(unit); err == nil {
		do("systemctl", "stop", "librewispr-server")
	}
	if err := s.handOver(uid, gid); err != nil {
		return err
	}
	if err := s.takeAlong(uid, gid); err != nil {
		return err
	}
	if err := errors.Join(os.WriteFile(unit, []byte(service(s.given)), 0o644), os.Chmod(unit, 0o644)); err != nil {
		return err
	}
	for _, step := range [][]string{{"daemon-reload"}, {"enable", "librewispr-server"}, {"restart", "librewispr-server"}} {
		if err := do("systemctl", step...); err != nil {
			return err
		}
	}
	if err := s.settle(); err != nil { // the rest needs no rights
		return err
	}
	for i := 0; s.health() != nil; i++ {
		if i == 40 {
			return errors.New("it was installed, but doesn't answer. This says why: journalctl -u librewispr-server")
		}
		time.Sleep(250 * time.Millisecond)
	}
	_, at := s.remembered()
	fmt.Printf("LibreWispr server %s runs now, and starts with this computer.\n\n  Data      %s\n%s  Its log   journalctl -u librewispr-server\n", version, s.data, at.text())
	if s.domain != "" {
		fmt.Println("\n" + s.whenCertified())
	}
	store, err := openStore(s.data)
	if err != nil {
		return err
	}
	defer store.close()
	if rows, err := store.accounts(); err != nil || len(rows) > 0 {
		return err
	}
	code, err := store.invite(s.days)
	if err != nil {
		return err
	}
	fmt.Printf("\nNobody uses this server yet. Here is an invitation for the first account:\n\n%s", howTo(at, code)+"\n"+s.more())
	return nil
}

// whenCertified waits for the certificate, which takes a few seconds.
func (s *Settings) whenCertified() string {
	for range 60 {
		if _, err := os.Stat(filepath.Join(s.data, "certificates", s.domain)); err == nil {
			return "HTTPS works for " + s.domain
		}
		time.Sleep(500 * time.Millisecond)
	}
	return "There is no certificate for " + s.domain + " yet. This says why: journalctl -u librewispr-server"
}

// copyProgram puts the program that is running, and not whatever has its name by now, into its place.
func copyProgram() error {
	me, err := os.Executable()
	if err == nil {
		me, err = filepath.EvalSymlinks(me)
	}
	if err != nil || me == program {
		return err
	}
	in, err := os.Open("/proc/self/exe")
	if err != nil {
		return err
	}
	defer in.Close()
	out, err := os.CreateTemp(filepath.Dir(program), ".librewispr-server-*")
	if err != nil {
		return err
	}
	_, err = io.Copy(out, in)
	if err = errors.Join(err, out.Chmod(0o755), out.Close()); err == nil {
		err = os.Rename(out.Name(), program)
	}
	if err != nil {
		os.Remove(out.Name())
	}
	return err
}

// handOver makes the data folder the service's own. It is that already, or the administrator's, or it is left from a user that no longer exists.
func (s *Settings) handOver(uid, gid int) error {
	was, _, err := s.owner()
	if errors.Is(err, os.ErrNotExist) {
		err = os.Mkdir(s.data, 0o700)
	}
	if err != nil || was == uid {
		return err
	}
	if who, err := user.LookupId(strconv.Itoa(was)); was != 0 && err == nil {
		return fmt.Errorf("%s belongs to %s. Move it away, or give it to root", s.data, who.Username)
	}
	return errors.Join(giveTo(s.data, uid, gid), os.Chmod(s.data, 0o700))
}

// takeAlong: somebody tried the server as themselves first, and now makes it a service. Their account comes along. One program reads it as them, and another one writes it as the service.
func (s *Settings) takeAlong(uid, gid int) error {
	name := os.Getenv("SUDO_USER")
	if _, err := os.Lstat(filepath.Join(s.data, "sync.db")); err == nil || name == "" || name == "root" {
		return nil
	}
	who, err := user.Lookup(name)
	if err != nil {
		return nil
	}
	folder := filepath.Join(who.HomeDir, ".local/share/librewispr-server")
	if _, err := os.Stat(filepath.Join(folder, "sync.db")); err != nil {
		return nil
	}
	fromUID, _ := strconv.Atoi(who.Uid)
	fromGID, _ := strconv.Atoi(who.Gid)
	if list, err := self(fromUID, fromGID, folder, "accounts").Output(); err != nil {
		return fmt.Errorf("what you tried before can't be read. To begin anew, move %s away", folder)
	} else if string(list) == "0 accounts\n" {
		return nil
	}
	give, take := self(fromUID, fromGID, folder, "backup", "-"), self(uid, gid, s.data, "restore", "-")
	give.Env = append(give.Env, "LIBREWISPR_ONLY_STOPPED=1")
	said := &strings.Builder{}
	give.Stderr, take.Stderr = said, nil
	between, err := give.StdoutPipe()
	if err != nil {
		return err
	}
	take.Stdin = between
	if err := errors.Join(take.Start(), give.Start()); err != nil {
		return err
	}
	between.Close() // it's theirs now, and if one of them ends, the other one notices
	taken, given := take.Wait(), give.Wait()
	if given != nil {
		return errors.New(strings.TrimSpace(said.String()))
	}
	if taken != nil {
		return fmt.Errorf("the account from %s can't be taken along: %w", folder, taken)
	}
	fmt.Printf("The account from %s comes along. That folder isn't needed any more.\n\n", folder)
	return nil
}

func uninstall() error {
	if os.Geteuid() != 0 {
		return errors.New("this needs the administrator's rights: sudo librewispr-server uninstall")
	}
	if _, err := os.Stat(unit); err != nil {
		return errors.New("it isn't installed as a service")
	}
	err := errors.Join(do("systemctl", "disable", "--now", "librewispr-server"), os.Remove(unit), do("systemctl", "daemon-reload"), os.Remove(program))
	if err == nil {
		fmt.Printf("The service is gone. The data is still in %s. To delete that too: sudo rm -r %s\n", systemFolder, systemFolder)
	}
	return err
}
