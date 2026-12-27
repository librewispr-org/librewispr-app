// SPDX-License-Identifier: AGPL-3.0-or-later

// The LibreWispr server keeps LibreWispr the same on all of a person's devices, without being able to read any of it.
package main

import (
	"errors"
	"fmt"
	"io"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"golang.org/x/net/idna"
)

var version = "dev" // set when it is built

const source = "https://github.com/librewispr-org/librewispr-app/tree/main/server"

const usage = `usage: librewispr-server [command] [settings]

  (nothing)            run the server
  install              have it start with this computer, as a service. Needs sudo. Again after an update
  uninstall            take the service away again. The data stays
  invite [--days N]    print an invitation for one new account. It works once, for 7 days unless you say otherwise
  accounts             list the accounts: their number, devices, items and size. That's all the server knows
  remove NUMBER        delete an account and everything in it
  backup FILE          write a complete copy, also while the server runs. "-" writes it to standard output
  check FILE           is this backup complete, and what's in it? Changes nothing. "-" reads it from standard input
  restore FILE         replace everything with a backup, while the server is stopped. "-" reads it from standard input
  health               does the running server answer?
  version

Settings, each also as an environment variable:
  --domain NAME        LIBREWISPR_DOMAIN        sync.example.com: get a certificate for this name and speak HTTPS, on ports 80 and 443.
                                                The certificate comes from Let's Encrypt. Using this means that you accept their terms
  --url ADDRESS        LIBREWISPR_URL           https://sync.example.com: something in front of this server takes care of HTTPS. If devices use several
                                                addresses, all of them, with commas between them
  --listen ADDRESS     LIBREWISPR_LISTEN        where to listen without --domain (:8000)
  --data FOLDER        LIBREWISPR_DATA          where to keep everything
  --account-mb N       LIBREWISPR_ACCOUNT_MB    the most that one account may store (500)
  --log-requests       LIBREWISPR_LOG_REQUESTS  print what is asked and the outcome, for finding faults. Never who asked
`

type Settings struct {
	domain, url, listen, data string
	names                     []string // that devices may use. Only with --domain, or with an --url that has HTTPS
	accountMB                 int64
	log, proxied, unlimited   bool
	days                      float64
	args                      []string
	given                     []string // the settings on the command line, to pass on to the service
	told                      bool     // this command was told where the server is
}

// env reads a setting. The server was called sotto-server until version 0.9, and the old names still work.
func env(name string) string {
	if v := os.Getenv("LIBREWISPR_" + name); v != "" {
		return v
	}
	return os.Getenv("SOTTO_" + name)
}

func yes(v string) bool {
	return v == "1" || strings.EqualFold(v, "true") || strings.EqualFold(v, "yes")
}

func read(args []string) (*Settings, error) {
	s := &Settings{domain: env("DOMAIN"), url: env("URL"), listen: env("LISTEN"), data: env("DATA"), log: yes(env("LOG_REQUESTS")), proxied: yes(env("BEHIND_PROXY")),
		unlimited: yes(os.Getenv("LIBREWISPR_TEST_UNLIMITED")), days: 7}
	mb := env("ACCOUNT_MB")
	if port, host := os.Getenv("SOTTO_PORT"), os.Getenv("SOTTO_HOST"); s.listen == "" && port+host != "" {
		s.listen = host + ":" + map[bool]string{true: "8000", false: port}[port == ""]
	}
	days := ""
	into := map[string]*string{"--domain": &s.domain, "--url": &s.url, "--listen": &s.listen, "--data": &s.data, "--account-mb": &mb, "--days": &days}
	for i := 0; i < len(args); i++ {
		name, value, whole := strings.Cut(args[i], "=")
		at := into[name]
		switch {
		case name == "--log-requests" && !whole:
			s.log = true
			s.given = append(s.given, name)
			continue
		case at == nil && strings.HasPrefix(name, "--"):
			return nil, fmt.Errorf("%s isn't a setting. \"librewispr-server help\" lists them", name)
		case at == nil:
			s.args = append(s.args, args[i])
			continue
		case !whole:
			if i++; i >= len(args) {
				return nil, fmt.Errorf("%s needs something after it", name)
			}
			value = args[i]
		}
		*at = value
		if name != "--days" {
			s.given = append(s.given, name+"="+value)
		}
	}
	var err error
	if s.accountMB, err = strconv.ParseInt(orElse(mb, "500"), 10, 64); err != nil || s.accountMB < 1 || s.accountMB > 1_000_000 {
		return nil, errors.New("--account-mb is a whole number of megabytes")
	}
	if days != "" {
		if s.days, err = strconv.ParseFloat(days, 64); err != nil || s.days > 3650 || s.days != s.days {
			return nil, errors.New("--days is a number of days")
		}
	}
	if s.domain != "" {
		name := strings.TrimSuffix(strings.ToLower(strings.TrimPrefix(s.domain, "https://")), "/")
		if strings.ContainsAny(name, "/: ") || !strings.Contains(name, ".") {
			return nil, fmt.Errorf("--domain is only a name, such as sync.example.com, and not %q", s.domain)
		}
		if s.url != "" && strings.TrimSuffix(s.url, "/") != "https://"+name {
			return nil, errors.New("use --domain or --url, not both: with --url, something else takes care of HTTPS")
		}
		if ascii, err := idna.Lookup.ToASCII(name); err == nil {
			name = ascii
		}
		s.domain, s.url, s.names = name, "https://"+name, []string{name}
	} else if s.url != "" {
		for i, one := range strings.Split(s.url, ",") { // the first is the one for links
			one = strings.TrimRight(strings.TrimSpace(one), "/")
			if !strings.HasPrefix(one, "https://") && !strings.HasPrefix(one, "http://") {
				one = "https://" + one
			}
			at, err := url.Parse(one)
			if err != nil || at.Hostname() == "" {
				return nil, fmt.Errorf("--url is an address such as https://sync.example.com, and not %q", one)
			}
			name, err := idna.Lookup.ToASCII(at.Hostname()) // as it goes over the line
			if err != nil {
				name = strings.ToLower(at.Hostname())
			}
			s.names = append(s.names, name)
			if i == 0 {
				s.url = one
			}
		}
		if s.proxied = s.proxied || strings.HasPrefix(s.url, "https://"); !strings.HasPrefix(s.url, "https://") && len(s.names) == 1 {
			s.names = nil // an address in the house: there may well be others
		}
	}
	s.told = s.url != "" || s.listen != ""
	s.listen = orElse(s.listen, ":8000")
	if !strings.Contains(s.listen, ":") {
		s.listen = ":" + s.listen
	}
	if s.data == "" {
		s.data = usualFolder()
	}
	s.data, err = filepath.Abs(s.data)
	return s, err
}

func orElse(a, b string) string {
	if a != "" {
		return a
	}
	return b
}

const (
	systemFolder = "/var/lib/librewispr-server"
	unit         = "/etc/systemd/system/librewispr-server.service"
)

// usualFolder: the administrator's server belongs to the computer, and anybody else's to them.
func usualFolder() string {
	if os.Geteuid() == 0 {
		return systemFolder
	}
	if x := os.Getenv("XDG_DATA_HOME"); filepath.IsAbs(x) {
		return filepath.Join(x, "librewispr-server")
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return "librewispr-data"
	}
	return filepath.Join(home, ".local/share/librewispr-server")
}

// checkFolder: somebody types a command without sudo, and the server on this computer runs as a service.
func (s *Settings) checkFolder() error {
	if os.Geteuid() == 0 || s.data != usualFolder() {
		return nil
	}
	_, service := os.Stat(unit)
	_, own := os.Stat(s.data)
	_, system := os.Stat(systemFolder)
	if service == nil || own != nil && system == nil {
		return errors.New("the server on this computer belongs to the administrator. Put sudo in front")
	}
	return nil
}

func main() {
	if err := run(os.Args[1:]); err != nil {
		says := err.Error()
		fmt.Fprintln(os.Stderr, strings.ToUpper(says[:1])+says[1:])
		os.Exit(1)
	}
}

func run(args []string) error {
	s, err := read(args)
	if err != nil {
		return err
	}
	command, rest := "serve", s.args
	if len(rest) > 0 {
		command, rest = rest[0], rest[1:]
	}
	wants := map[string]int{"remove": 1, "backup": 1, "check": 1, "restore": 1}
	if len(rest) != wants[command] {
		return fmt.Errorf("that isn't how %q works. \"librewispr-server help\" says more", command)
	}
	switch command {
	case "help", "-h":
		fmt.Print(usage)
		return nil
	case "version":
		fmt.Println(version)
		return nil
	case "health":
		return s.health()
	case "install":
		return s.install()
	case "uninstall":
		return uninstall()
	case "check":
		return s.restore(rest[0], true)
	}
	if command != "serve" {
		if err := s.checkFolder(); err != nil {
			return err
		}
	}
	switch command {
	case "serve":
		return s.serve()
	case "backup":
		return s.backup(rest[0])
	case "restore":
		return s.restore(rest[0], false)
	case "invite", "accounts", "remove":
	default:
		return fmt.Errorf("there is no command %q. \"librewispr-server help\" lists them", command)
	}
	if err := s.settle(); err != nil {
		return err
	}
	store, err := openStore(s.data)
	if err != nil {
		return err
	}
	defer store.close()
	switch command {
	case "invite":
		return s.invite(store)
	case "accounts":
		rows, err := store.accounts()
		for _, r := range rows {
			fmt.Printf("%s  %d device%s, %d items, %.1f MB%s\n", r.id, r.devices, plural(r.devices), r.items, float64(r.size)/1e6, map[bool]string{true: ", ended"}[r.ended])
		}
		fmt.Printf("%d account%s\n", len(rows), plural(int64(len(rows))))
		return err
	}
	gone, err := store.remove(rest[0])
	if err == nil && !gone {
		err = errors.New("there is no account with that number")
	}
	if err == nil {
		fmt.Fprintln(os.Stderr, "Removed, with everything in it")
	}
	return err
}

func plural(n int64) string {
	if n == 1 {
		return ""
	}
	return "s"
}

func (s *Settings) invite(store *Store) error {
	code, err := store.invite(s.days)
	if err != nil {
		return err
	}
	_, at := s.remembered()
	fmt.Printf("An invitation for one new account. It works once, until %s.\n\n", time.Now().Add(time.Duration(s.days*24*float64(time.Hour))).Format("Monday, 2 January"))
	fmt.Print(howTo(at, code))
	return nil
}

func (s *Settings) backup(to string) (err error) {
	if to == "-" {
		return s.copyTo(os.Stdout)
	}
	out, err := os.CreateTemp(filepath.Dir(to), "."+filepath.Base(to)+".*") // under a name that nobody can have taken, and as the administrator, who may mean a place that only they reach
	if err != nil {
		return err
	}
	defer func() {
		if err != nil {
			out.Close()
			os.Remove(out.Name())
		}
	}()
	done, err := s.backupInto(out)
	if err == nil && !done {
		err = s.copyTo(out)
	}
	if err != nil {
		return err
	}
	return errors.Join(out.Sync(), out.Close(), os.Rename(out.Name(), to))
}

func (s *Settings) copyTo(out *os.File) error {
	if err := s.settle(); err != nil {
		return err
	}
	if os.Getenv("LIBREWISPR_ONLY_STOPPED") != "" {
		lock, err := onlyOne(s.data)
		if err != nil {
			return err
		}
		if lock == nil {
			return errors.New("the server that you started before is still running. Stop it first (Ctrl + C)")
		}
		defer lock.Close()
	}
	store, err := openStore(s.data)
	if err != nil {
		return err
	}
	defer store.close()
	part := filepath.Join(s.data, fmt.Sprintf("backup-%d.part", os.Getpid()))
	os.Remove(part)
	defer os.Remove(part)
	if err := store.backup(part); err != nil {
		return err
	}
	in, err := os.Open(part)
	if err != nil {
		return err
	}
	defer in.Close()
	if _, err := io.Copy(out, in); err != nil {
		return err
	}
	fmt.Fprintln(os.Stderr, "Backup written")
	return nil
}

func (s *Settings) restore(from string, onlyLook bool) error {
	in := os.Stdin
	if from != "-" {
		var err error
		if in, err = os.Open(from); err != nil {
			return err
		}
		defer in.Close()
	}
	folder := s.data
	if onlyLook {
		err := s.lowest()
		if err != nil {
			return err
		}
		if folder, err = os.MkdirTemp("", "librewispr-check-"); err != nil {
			return err
		}
		defer os.RemoveAll(folder)
	} else {
		if err := s.settle(); err != nil {
			return err
		}
		lock, err := onlyOne(folder)
		if err != nil {
			return err
		}
		if lock == nil {
			return errors.New("stop the server first")
		}
		defer lock.Close()
	}
	part := filepath.Join(folder, "restore.part")
	os.Remove(part)
	defer os.Remove(part)
	out, err := os.OpenFile(part, os.O_CREATE|os.O_WRONLY|os.O_EXCL, 0o600)
	if err != nil {
		return err
	}
	if _, err := io.Copy(out, in); err != nil {
		return err
	}
	if err := errors.Join(out.Sync(), out.Close()); err != nil {
		return err
	}
	fault, accounts, items := checkBackup(part)
	if fault != "" {
		return errors.New(fault + ". Nothing was changed")
	}
	what := fmt.Sprintf("%d account%s, %d items", accounts, plural(int64(accounts)), items)
	if onlyLook {
		fmt.Fprintln(os.Stderr, "The backup is complete:", what)
		return nil
	}
	before, err := restore(folder, part)
	if err != nil {
		return err
	}
	if before {
		what += ". What was here before is in sync.db.old"
	}
	fmt.Fprintln(os.Stderr, "Restored:", what)
	return nil
}
