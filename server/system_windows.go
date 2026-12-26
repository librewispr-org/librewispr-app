// SPDX-License-Identifier: AGPL-3.0-or-later

package main

// On Windows the server only runs for the tests of the app. There is no service, and no user to change to.

import (
	"errors"
	"os"
	"path/filepath"
)

var noService = errors.New("on Windows it can't be made a service")

func (s *Settings) settle() error                     { return os.MkdirAll(s.data, 0o700) }
func (s *Settings) install() error                    { return noService }
func (s *Settings) lower() error                      { return nil }
func (s *Settings) lowest() error                     { return nil }
func (s *Settings) backupInto(*os.File) (bool, error) { return false, nil }
func uninstall() error                                { return noService }
func onlyOne(folder string) (*os.File, error)         { return os.Create(filepath.Join(folder, "lock")) }
