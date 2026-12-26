// SPDX-License-Identifier: AGPL-3.0-or-later

package main

import (
	"context"
	"crypto/rand"
	"database/sql"
	"encoding/hex"
	"errors"
	"fmt"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"time"

	"golang.org/x/crypto/blake2b"
	_ "modernc.org/sqlite"
)

// Everything the server keeps, in one SQLite file. This list of tables is all there is: no names, no addresses, no times.
const schema = `
-- n: the newest page of its register. epoch: the number of its current content key. seq: counts every change. size: bytes of envelopes.
CREATE TABLE IF NOT EXISTS accounts(id BLOB PRIMARY KEY, n INTEGER NOT NULL, epoch INTEGER NOT NULL, seq INTEGER NOT NULL DEFAULT 0, size INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS pages(account BLOB NOT NULL REFERENCES accounts(id) ON DELETE CASCADE, n INTEGER NOT NULL, page TEXT NOT NULL, PRIMARY KEY(account, n));
-- What was on the server when the newest page was written.
CREATE TABLE IF NOT EXISTS inventories(account BLOB PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE, n INTEGER NOT NULL, list BLOB NOT NULL);
-- Public keys that may log in. The recovery phrase counts as a device. Removed ones stay with active = 0, to be told so.
CREATE TABLE IF NOT EXISTS devices(device BLOB NOT NULL, account BLOB NOT NULL REFERENCES accounts(id) ON DELETE CASCADE, active INTEGER NOT NULL, PRIMARY KEY(device, account));
CREATE TABLE IF NOT EXISTS items(account BLOB NOT NULL REFERENCES accounts(id) ON DELETE CASCADE, id BLOB NOT NULL, version INTEGER NOT NULL, epoch INTEGER NOT NULL,
  seq INTEGER NOT NULL, envelope BLOB NOT NULL, PRIMARY KEY(account, id));
CREATE INDEX IF NOT EXISTS items_seq ON items(account, seq);
CREATE TABLE IF NOT EXISTS receipts(account BLOB NOT NULL REFERENCES accounts(id) ON DELETE CASCADE, device BLOB NOT NULL, receipt TEXT NOT NULL, PRIMARY KEY(account, device));
-- Only a hash of each invitation, until it's used or too old.
CREATE TABLE IF NOT EXISTS invitations(code BLOB PRIMARY KEY, until INTEGER NOT NULL);
`

const (
	fileKind = 0x50770                            // marks the file as ours, so that restoring another program's database is refused
	letters  = "0123456789ABCDEFGHJKMNPQRSTVWXYZ" // without I, L, O and U, which get misread
	notOurs  = "That isn't a backup of a LibreWispr sync server"
)

func newCode(n int) string {
	raw := make([]byte, n)
	rand.Read(raw)
	for i, b := range raw {
		raw[i] = letters[b&31] // 32 letters, so each is as likely as the others
	}
	return string(raw)
}

func codeHash(code string) []byte {
	plain := strings.NewReplacer("-", "", " ", "", "O", "0", "I", "1", "L", "1").Replace(strings.ToUpper(code))
	h := blake2b.Sum256([]byte(plain))
	return h[:]
}

type Store struct {
	folder, path string
	read, write  *sql.DB
}

func dsn(path string, more ...string) string {
	if path = filepath.ToSlash(path); path[0] != '/' { // C:/...
		path = "/" + path
	}
	return (&url.URL{Scheme: "file", Path: path, RawQuery: strings.Join(more, "&")}).String()
}

func openStore(folder string) (*Store, error) {
	if err := os.MkdirAll(folder, 0o700); err != nil {
		return nil, err
	}
	s := &Store{folder: folder, path: filepath.Join(folder, "sync.db")}
	f, err := os.OpenFile(s.path, os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return nil, err
	}
	if err := errors.Join(f.Chmod(0o600), f.Close()); err != nil { // the journal gets the same rights
		return nil, err
	}
	each := []string{"_pragma=busy_timeout(15000)", "_pragma=foreign_keys(1)", "_pragma=secure_delete(1)"} // the last: what is replaced or deleted gets overwritten in the file
	if s.write, err = sql.Open("sqlite", dsn(s.path, append(each, "_txlock=immediate")...)); err != nil {
		return nil, err
	}
	s.write.SetMaxOpenConns(1)
	if _, err = s.write.Exec(fmt.Sprintf("PRAGMA journal_mode=WAL; PRAGMA application_id=%d; %s", fileKind, schema)); err != nil {
		return nil, fmt.Errorf("%s: %w", s.path, err)
	}
	if s.read, err = sql.Open("sqlite", dsn(s.path, append(each, "_pragma=query_only(1)")...)); err != nil {
		return nil, err
	}
	s.read.SetMaxOpenConns(8)
	return s, nil
}

func (s *Store) close() {
	s.tidy()
	s.read.Close()
	s.write.Close()
}

// change runs one transaction. Everything in it happens, or nothing does.
func (s *Store) change(do func(*sql.Tx) error) error { return in(s.write, do) }

// see gives one unchanging view of everything, while others may write.
func (s *Store) see(do func(*sql.Tx) error) error { return in(s.read, do) }

func in(db *sql.DB, do func(*sql.Tx) error) error {
	tx, err := db.BeginTx(context.Background(), nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	if err := do(tx); err != nil {
		return err
	}
	return tx.Commit()
}

// tidy writes everything into the main file and empties the journal, so that deleted things don't linger there.
func (s *Store) tidy() { s.write.Exec("PRAGMA wal_checkpoint(TRUNCATE)") }

// --- for whoever runs the server --------------------------------------------------------------------------------

func (s *Store) invite(days float64) (string, error) {
	code, now := newCode(20), time.Now()
	err := s.change(func(tx *sql.Tx) error {
		if _, err := tx.Exec("DELETE FROM invitations WHERE until<?", now.Unix()); err != nil {
			return err
		}
		_, err := tx.Exec("INSERT INTO invitations VALUES(?,?)", codeHash(code), now.Unix()+int64(days*86400))
		return err
	})
	return code[:5] + "-" + code[5:10] + "-" + code[10:15] + "-" + code[15:], err
}

type accountRow struct {
	id                   string
	devices, items, size int64
}

func (s *Store) accounts() (rows []accountRow, err error) {
	r, err := s.read.Query("SELECT id, size + (SELECT COALESCE(SUM(octet_length(page)), 0) FROM pages WHERE account=a.id) + COALESCE((SELECT octet_length(list) FROM inventories WHERE account=a.id), 0)," +
		" (SELECT COUNT(*) FROM items WHERE account=a.id), (SELECT COUNT(*) FROM devices WHERE account=a.id AND active) - 1 FROM accounts a ORDER BY id")
	if err != nil {
		return nil, err
	}
	defer r.Close()
	for r.Next() {
		var id []byte
		var a accountRow
		if err := r.Scan(&id, &a.size, &a.items, &a.devices); err != nil {
			return nil, err
		}
		a.id = hex.EncodeToString(id)
		rows = append(rows, a)
	}
	return rows, r.Err()
}

func (s *Store) remove(id string) (bool, error) {
	raw, err := hex.DecodeString(id)
	if err != nil {
		return false, nil
	}
	var gone int64
	err = s.change(func(tx *sql.Tx) error {
		r, err := tx.Exec("DELETE FROM accounts WHERE id=?", raw)
		if err == nil {
			gone, err = r.RowsAffected()
		}
		return err
	})
	s.tidy()
	return gone > 0, err
}

// backup writes a complete copy, also while the server is running.
func (s *Store) backup(to string) error {
	_, err := s.write.Exec("VACUUM INTO ?", to)
	return err
}

// checkBackup says why this file can't be used, or nothing, and what is in it.
func checkBackup(path string) (fault string, accounts, items int) {
	db, err := sql.Open("sqlite", dsn(path, "mode=ro", "_pragma=query_only(1)"))
	if err != nil {
		return notOurs, 0, 0
	}
	defer db.Close()
	kind, state := 0, ""
	if db.QueryRow("PRAGMA application_id").Scan(&kind) != nil || kind != fileKind {
		return notOurs, 0, 0
	}
	if err := db.QueryRow("PRAGMA integrity_check").Scan(&state); err != nil || state != "ok" {
		if err != nil {
			state = err.Error()
		}
		return "The backup is damaged: " + state, 0, 0
	}
	if db.QueryRow("SELECT (SELECT COUNT(*) FROM accounts), (SELECT COUNT(*) FROM items)").Scan(&accounts, &items) != nil {
		return notOurs, 0, 0
	}
	return "", accounts, items
}

// restore puts a checked backup in place. What was there is kept as sync.db.old.
func restore(folder, checked string) (before bool, err error) {
	path := filepath.Join(folder, "sync.db")
	if _, err := os.Stat(path); err == nil {
		if db, err := sql.Open("sqlite", dsn(path)); err == nil {
			db.Exec("PRAGMA wal_checkpoint(TRUNCATE)") // may fail: the file could be damaged, which may be why somebody is restoring
			db.Close()
		}
		if err := os.Rename(path, path+".old"); err != nil {
			return false, err
		}
		before = true
	}
	for _, rest := range []string{"-wal", "-shm"} {
		if err := os.Remove(path + rest); err != nil && !errors.Is(err, os.ErrNotExist) {
			return before, err
		}
	}
	return before, errors.Join(os.Rename(checked, path), os.Chmod(path, 0o600))
}
