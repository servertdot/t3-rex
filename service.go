package main

import (
	"bytes"
	"encoding/json"
	"encoding/xml"
	"errors"
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"time"
)

const label = "local.t3-rex.forward"

func domain() string { return fmt.Sprintf("gui/%d", os.Getuid()) }

func name(port int) string {
	if port == 3774 {
		return label
	}
	return label + "." + strconv.Itoa(port)
}

func agent(port int) string { return filepath.Join(home, "Library/LaunchAgents", name(port)+".plist") }

func plist(f forward, bin string) []byte {
	var buf bytes.Buffer
	buf.WriteString(`<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict><key>Label</key><string>` + name(f.Listen) + `</string><key>ProgramArguments</key><array>`)
	for _, arg := range []string{bin, "service", "run", f.IP, "--listen", strconv.Itoa(f.Listen), "--remote", strconv.Itoa(f.Remote)} {
		buf.WriteString("<string>")
		xml.EscapeText(&buf, []byte(arg))
		buf.WriteString("</string>")
	}
	buf.WriteString(`</array><key>KeepAlive</key><true/><key>RunAtLoad</key><true/><key>ThrottleInterval</key><integer>10</integer></dict></plist>`)
	return buf.Bytes()
}

func routes() ([]forward, error) {
	entries, e := os.ReadDir(filepath.Dir(agent(3774)))
	if os.IsNotExist(e) {
		return nil, nil
	}
	if e != nil {
		return nil, e
	}
	var result []forward
	for _, entry := range entries {
		file := entry.Name()
		if !(file == label+".plist" || strings.HasPrefix(file, label+".") && strings.HasSuffix(file, ".plist")) {
			continue
		}
		path := filepath.Join(filepath.Dir(agent(3774)), file)
		data, e := command("/usr/bin/plutil", "-extract", "ProgramArguments", "json", "-o", "-", path)
		var a []string
		if e != nil || json.Unmarshal(data, &a) != nil || len(a) < 4 || a[2] != "run" {
			return nil, fmt.Errorf("unrecognized agent %s", file)
		}
		f, e := parseForward(a[3:])
		if e != nil || f.Listen == 0 || agent(f.Listen) != path {
			return nil, fmt.Errorf("unexpected port in %s", file)
		}
		result = append(result, f)
	}
	return result, nil
}

func loaded(port int) bool {
	_, e := command("/bin/launchctl", "print", domain()+"/"+name(port))
	return e == nil
}

func unload(port int) error {
	if !loaded(port) {
		return nil
	}
	if _, e := command("/bin/launchctl", "bootout", domain()+"/"+name(port)); e != nil {
		return e
	}
	for i := 0; i < 50; i++ {
		if !loaded(port) {
			return nil
		}
		time.Sleep(100 * time.Millisecond)
	}
	return errors.New("launchd did not unload the old job")
}

func free(port int) bool {
	l, e := net.Listen("tcp4", addr(port))
	if e != nil {
		return false
	}
	l.Close()
	return true
}

func choose(f forward, all []forward) (forward, error) {
	used := map[int]bool{}
	for _, old := range all {
		if old.IP == f.IP && old.Remote == f.Remote && f.Listen == 0 {
			f.Listen = old.Listen
		}
		if old.Listen == f.Listen && old.IP != f.IP {
			return f, errors.New("port belongs to another host; remove it first")
		}
		used[old.Listen] = true
	}
	if f.Listen != 0 {
		if !used[f.Listen] && !free(f.Listen) {
			return f, errors.New("port in use")
		}
		return f, nil
	}
	for p := 3774; p < 3874; p++ {
		if !used[p] && free(p) {
			f.Listen = p
			return f, nil
		}
	}
	return f, errors.New("no free port, specify --listen")
}

func writeFile(path string, b []byte, mode os.FileMode) error {
	dir := filepath.Dir(path)
	if e := os.MkdirAll(dir, 0700); e != nil {
		return e
	}
	tmp, e := os.CreateTemp(dir, ".rex-*")
	if e != nil {
		return e
	}
	defer os.Remove(tmp.Name())
	_, e = tmp.Write(b)
	closeErr := tmp.Close()
	if e != nil {
		return e
	}
	if closeErr != nil {
		return closeErr
	}
	if e = os.Chmod(tmp.Name(), mode); e != nil {
		return e
	}
	return os.Rename(tmp.Name(), path)
}

func install(f forward) error {
	if _, e := os.Stat(tailscale); e != nil {
		return e
	}
	all, e := routes()
	if e != nil {
		return e
	}
	f, e = choose(f, all)
	if e != nil {
		return e
	}
	path := agent(f.Listen)
	old, e := os.ReadFile(path)
	if e != nil && !os.IsNotExist(e) {
		return e
	}
	bin, e := exec.LookPath(os.Args[0])
	if e != nil {
		return e
	}
	bin, e = filepath.Abs(bin)
	if e != nil {
		return e
	}
	if filepath.Base(bin) == "t3-rex-forward" {
		bin, e = os.Executable()
		if e != nil {
			return e
		}
	}
	data := plist(f, bin)
	wasLoaded := loaded(f.Listen)
	if !bytes.Equal(old, data) || !wasLoaded {
		if e = unload(f.Listen); e != nil {
			return e
		}
		if e = writeFile(path, data, 0600); e == nil {
			_, e = command("/bin/launchctl", "bootstrap", domain(), path)
		}
		if e == nil {
			for i := 0; i < 40 && free(f.Listen); i++ {
				time.Sleep(100 * time.Millisecond)
			}
			if free(f.Listen) || !loaded(f.Listen) {
				e = errors.New("forward failed to start")
			}
		}
		if e != nil {
			unload(f.Listen)
			if old == nil {
				os.Remove(path)
			} else {
				if err := writeFile(path, old, 0600); err != nil {
					return fmt.Errorf("restore agent: %w", err)
				}
				if wasLoaded {
					if _, err := command("/bin/launchctl", "bootstrap", domain(), path); err != nil {
						return fmt.Errorf("restore service: %w", err)
					}
				}
			}
			return fmt.Errorf("install failed: %w", e)
		}
	}
	fmt.Printf("Rex: add port %d on this host. On the second Mac run t3-rex --code %d (use the iPhone local port).\n", f.Listen, f.Listen)
	if e = probe(f.Listen); e != nil {
		return fmt.Errorf("installed but peer unavailable; check T3 and Tailscale Serve: %w", e)
	}
	return nil
}

func remove(port int) error {
	all, e := routes()
	if e != nil {
		return e
	}
	if !slices.ContainsFunc(all, func(f forward) bool { return f.Listen == port }) {
		return errors.New("no managed forward on that port")
	}
	if e = unload(port); e != nil {
		return e
	}
	return os.Remove(agent(port))
}

func uninstall() error {
	all, e := routes()
	if e != nil {
		return e
	}
	for _, f := range all {
		if e = remove(f.Listen); e != nil {
			return e
		}
	}
	exe, e := os.Executable()
	if e != nil {
		return e
	}
	local := filepath.Join(home, ".local/bin/t3-rex")
	if exe == local {
		alias := local + "-forward"
		if target, _ := os.Readlink(alias); target == "t3-rex" {
			if e = os.Remove(alias); e != nil {
				return e
			}
		}
		return os.Remove(local)
	}
	fmt.Println("Forwards removed. Remove the binary via your package manager.")
	return nil
}

func status(check bool) error {
	all, e := routes()
	if e != nil {
		return e
	}
	r, e := local()
	var issues []error
	if e == nil {
		fmt.Println("Local T3:", addr(r.Port))
		if check {
			_, e = cli(r)
			issues = append(issues, e, probe(r.Port))
		}
	} else {
		issues = append(issues, e)
	}
	if check {
		_, e = peers()
		issues = append(issues, e)
	}
	for _, f := range all {
		active := loaded(f.Listen)
		fmt.Printf("%s -> %s:%d (loaded=%t)\n", addr(f.Listen), f.IP, f.Remote, active)
		if check {
			if !active {
				issues = append(issues, fmt.Errorf("port %d: agent stopped", f.Listen))
			} else {
				issues = append(issues, probe(f.Listen))
			}
		}
	}
	if e = errors.Join(issues...); e != nil {
		return e
	}
	if check {
		fmt.Println("T3 and configured routes OK")
	}
	return nil
}
