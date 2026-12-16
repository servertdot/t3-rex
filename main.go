package main

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

const tailscale = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"
const usage = `t3-rex · Open T3 Code inside Rex

  t3-rex [--read-only]                 Open a private sign-in link
  t3-rex pair [--code PORT] [--read-only]   Show a code for Add environment
  t3-rex setup                         Check T3 and select a Tailscale peer
  t3-rex hosts [list|add IP|remove PORT]
  t3-rex service install IP [--listen PORT] [--remote PORT]
  t3-rex service remove PORT
  t3-rex status | doctor               Show configuration or probe each route
  t3-rex uninstall                     Remove managed forwards and local commands`

var home string

func main() {
	var err error
	home, err = os.UserHomeDir()
	if err == nil {
		err = run(os.Args[1:])
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "t3-rex:", err)
		os.Exit(1)
	}
}

func run(a []string) error {
	if filepath.Base(os.Args[0]) == "t3-rex-forward" && (len(a) == 0 || a[0] != "service") {
		if len(a) == 1 && a[0] == "remove" {
			a = append(a, "3774")
		}
		a = append([]string{"service"}, a...)
	}
	if len(a) == 0 || strings.HasPrefix(a[0], "--read-only") || a[0] == "--code" {
		return pair(a, false)
	}
	switch a[0] {
	case "help", "-h", "--help":
		fmt.Println(usage)
		return nil
	case "pair":
		return pair(a[1:], true)
	case "status", "doctor":
		return status(a[0] == "doctor")
	case "setup":
		return setup(bufio.NewReader(os.Stdin))
	case "hosts", "service":
		if len(a) == 1 || a[1] == "list" || a[1] == "status" {
			return status(false)
		}
		if a[1] == "remove" && len(a) == 3 {
			p, e := parsePort(a[2])
			if e != nil {
				return e
			}
			return remove(p)
		}
		if len(a) >= 3 && (a[1] == "add" || a[1] == "install" || a[1] == "run") {
			f, e := parseForward(a[2:])
			if e != nil {
				return e
			}
			if a[1] == "run" {
				if f.Listen == 0 {
					return errors.New("missing listen port")
				}
				return serve(f)
			}
			return install(f)
		}
	case "uninstall":
		if len(a) == 1 {
			return uninstall()
		}
	}
	return errors.New(usage)
}

func command(path string, args ...string) ([]byte, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 12*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, path, args...)
	if path == tailscale {
		cmd.Env = append(os.Environ(), "TAILSCALE_BE_CLI=1")
	}
	return cmd.Output()
}

func parsePort(s string) (int, error) {
	n, e := strconv.Atoi(s)
	if e != nil || n < 1024 || n > 65535 {
		return 0, errors.New("expected port 1024–65535")
	}
	return n, nil
}

func addr(p int) string { return "127.0.0.1:" + strconv.Itoa(p) }
