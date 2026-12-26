// SPDX-License-Identifier: AGPL-3.0-or-later

package voice

// How the server gets along with the computer it runs on: whose files it writes, that it runs only once, and how it becomes a service. As the sync server does it.

import (
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"os/exec"
	"os/user"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"time"
)

const (
	systemFolder = "/var/lib/librewispr-voice"
	program      = "/usr/local/bin/librewispr-voice"
	unit         = "/etc/systemd/system/librewispr-voice.service"
	person       = "librewispr-voice" // the user that the service runs as
	container    = 10001              // the user in a container
)

// usualFolder: the administrator's server belongs to the computer, and anybody else's to them.
func usualFolder() string {
	if os.Geteuid() == 0 {
		return systemFolder
	}
	if x := os.Getenv("XDG_DATA_HOME"); filepath.IsAbs(x) {
		return filepath.Join(x, "librewispr-voice")
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return "librewispr-voice-data"
	}
	return filepath.Join(home, ".local/share/librewispr-voice")
}

func installed() bool {
	_, err := os.Stat(unit)
	return err == nil
}

// settle prepares the data folder and gives up the administrator's rights where that is possible: whoever owns the folder is who this program goes on as.
func (s *Settings) settle() error {
	syscall.Umask(0o077)
	if err := os.MkdirAll(s.data, 0o700); err != nil {
		return fmt.Errorf("can't make the folder for the models: %w", err)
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
		if uid != 0 {
			if err := errors.Join(syscall.Setgroups(graphicsGroups()), syscall.Setgid(gid), syscall.Setuid(uid)); err != nil {
				return fmt.Errorf("can't give up the administrator's rights: %w", err)
			}
			os.Setenv("HOME", s.data) // drivers keep what they have worked out there
		}
	}
	try := filepath.Join(s.data, ".try")
	if err := os.WriteFile(try, nil, 0o600); err != nil {
		return fmt.Errorf("can't write to %s. It has to belong to the user that runs this, or to nobody but root", s.data)
	}
	return errors.Join(os.Remove(try), os.MkdirAll(filepath.Join(s.data, "engines"), 0o700))
}

// graphicsGroups are the ones that may use the graphics card.
func graphicsGroups() (out []int) {
	for _, where := range []string{"/dev/dri/renderD*", "/dev/dri/card*", "/dev/nvidia*", "/dev/kfd"} {
		found, _ := filepath.Glob(where)
		for _, f := range found {
			if about, err := os.Stat(f); err == nil && about.Mode()&os.ModeCharDevice != 0 {
				if g := int(about.Sys().(*syscall.Stat_t).Gid); g != 0 && !slices.Contains(out, g) {
					out = append(out, g)
				}
			}
		}
	}
	return out
}

func giveTo(folder string, uid, gid int) error {
	return filepath.WalkDir(folder, func(path string, _ fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		return os.Lchown(path, uid, gid)
	})
}

// onlyOne is held by the running server. Nil if somebody else has it.
func onlyOne(folder string) (*os.File, error) {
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

// --- as a service --------------------------------------------------------------------------------------------------

func service(more, groups []string) string {
	line := program
	for _, a := range more {
		line += " " + strconv.Quote(strings.ReplaceAll(a, "%", "%%"))
	}
	return `[Unit]
Description=LibreWispr voice server
Documentation=https://librewispr.org/docs/voice-server.html
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=` + line + `
User=` + person + `
Group=` + person + `
SupplementaryGroups=` + strings.Join(groups, " ") + `
Environment=LIBREWISPR_VOICE_DATA=` + systemFolder + ` HOME=` + systemFolder + `
StateDirectory=librewispr-voice
StateDirectoryMode=0700
UMask=0077
Restart=always
RestartSec=10
NoNewPrivileges=yes
CapabilityBoundingSet=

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

// earlier finds the settings of the service that is there, so that an update keeps them.
func earlier(old string) (given []string) {
	for _, l := range strings.Split(old, "\n") {
		line, ok := strings.CutPrefix(l, "ExecStart="+program)
		for ok {
			line = strings.TrimSpace(line)
			one, err := strconv.QuotedPrefix(line)
			if err != nil {
				break
			}
			v, _ := strconv.Unquote(one)
			given, line = append(given, strings.ReplaceAll(v, "%%", "%")), line[len(one):]
		}
	}
	return given
}

func (s *Settings) install(version string) error {
	if os.Geteuid() != 0 {
		return errors.New("this needs the administrator's rights: sudo ./librewispr-voice install")
	}
	if _, err := os.Stat("/run/systemd/system"); err != nil {
		return errors.New("this computer doesn't use systemd, so it can't be made a service this way. Let your system start \"librewispr-voice\" as you'd start other programs")
	}
	if len(s.given) == 0 {
		if old, err := os.ReadFile(unit); err == nil {
			again, err := read(earlier(string(old)))
			if err != nil {
				return err
			}
			*s = *again
		}
	}
	for _, g := range s.given {
		if strings.HasPrefix(g, "--data") {
			return errors.New("as a service it keeps its models in " + systemFolder)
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
	groups := []string{}
	for _, g := range graphicsGroups() {
		if about, err := user.LookupGroupId(strconv.Itoa(g)); err == nil {
			groups = append(groups, about.Name)
		}
	}
	if err := errors.Join(os.MkdirAll(s.data, 0o700), giveTo(s.data, uid, gid), os.WriteFile(unit, []byte(service(s.given, groups)), 0o644)); err != nil {
		return err
	}
	for _, step := range [][]string{{"daemon-reload"}, {"enable", "librewispr-voice"}, {"restart", "librewispr-voice"}} {
		if err := do("systemctl", step...); err != nil {
			return err
		}
	}
	for i := 0; ; i++ {
		if _, err := os.Stat(filepath.Join(s.data, "address")); err == nil && do("systemctl", "is-active", "librewispr-voice") == nil && i > 4 {
			break
		}
		if i == 40 {
			return errors.New("it was installed, but doesn't run. This says why: journalctl -u librewispr-voice")
		}
		time.Sleep(250 * time.Millisecond)
	}
	fmt.Printf("LibreWispr voice server %s runs now, and starts with this computer. The first time it downloads its models. To watch it: journalctl -fu librewispr-voice\n\n", version)
	if err := s.settle(); err != nil {
		return err
	}
	return s.link()
}

func copyProgram() error {
	me, err := os.Executable()
	if err != nil {
		return err
	}
	if me, err = filepath.EvalSymlinks(me); err != nil || me == program {
		return err
	}
	in, err := os.Open(me)
	if err != nil {
		return err
	}
	defer in.Close()
	out, err := os.OpenFile(program+".new", os.O_CREATE|os.O_WRONLY|os.O_TRUNC, 0o755)
	if err != nil {
		return err
	}
	_, err = io.Copy(out, in)
	return errors.Join(err, out.Chmod(0o755), out.Close(), os.Rename(program+".new", program))
}

func uninstall() error {
	if os.Geteuid() != 0 {
		return errors.New("this needs the administrator's rights: sudo librewispr-voice uninstall")
	}
	if !installed() {
		return errors.New("it isn't installed as a service")
	}
	err := errors.Join(do("systemctl", "disable", "--now", "librewispr-voice"), os.Remove(unit), do("systemctl", "daemon-reload"), os.Remove(program))
	if err == nil {
		fmt.Printf("The service is gone. The models are still in %s. To delete them too: sudo rm -r %s\n", systemFolder, systemFolder)
	}
	return err
}
