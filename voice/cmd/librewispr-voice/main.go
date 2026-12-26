// SPDX-License-Identifier: AGPL-3.0-or-later

package main

import (
	"os"

	"github.com/librewispr-org/librewispr-app/voice"
)

var version = "dev" // set when it is built

func main() { os.Exit(voice.Main(os.Args[1:], version)) }
