package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

type runtimeInfo struct {
	Host, Origin string
	Port, PID    int
}

func local() (runtimeInfo, error) {
	var r runtimeInfo
	b, e := os.ReadFile(filepath.Join(home, ".t3/userdata/server-runtime.json"))
	if e != nil || json.Unmarshal(b, &r) != nil || r.Port < 1 || r.Port > 65535 || r.Host != "" && r.Host != "127.0.0.1" || r.Origin != "" && r.Origin != "http://"+addr(r.Port) {
		return r, errors.New("start T3 on 127.0.0.1 with the default T3 home")
	}
	return r, nil
}

func cli(r runtimeInfo) (string, error) {
	root := filepath.Join(home, ".t3")
	path := filepath.Join(root, "bin/t3")
	if info, e := os.Stat(path); e == nil && info.Mode().IsRegular() && info.Mode()&0111 != 0 {
		return path, nil
	}
	if r.PID > 0 {
		b, e := command("/bin/ps", "-p", strconv.Itoa(r.PID), "-o", "comm=")
		if e == nil {
			p, e := filepath.EvalSymlinks(strings.TrimSpace(string(b)))
			if e == nil && filepath.Base(p) == "t3" && strings.HasPrefix(p, filepath.Join(root, "runtime/versions")+"/") {
				return p, nil
			}
		}
	}
	return "", errors.New("T3 CLI not found")
}

func probe(p int) error {
	client := http.Client{Timeout: 6 * time.Second, Transport: &http.Transport{DisableKeepAlives: true}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	res, e := client.Get("http://" + addr(p) + "/.well-known/t3/environment")
	if e != nil {
		return e
	}
	defer res.Body.Close()
	var d struct{ EnvironmentID string }
	if res.StatusCode != 200 || json.NewDecoder(io.LimitReader(res.Body, 1<<20)).Decode(&d) != nil || d.EnvironmentID == "" {
		return errors.New("expected T3 discovery response")
	}
	return nil
}

func terminal(f *os.File) bool {
	var t syscall.Termios
	_, _, errno := syscall.Syscall(syscall.SYS_IOCTL, f.Fd(), syscall.TIOCGETA, uintptr(unsafe.Pointer(&t)))
	return errno == 0
}

type grant struct {
	ID, PairURL, Credential string
	Scopes                  []string
}

func (g grant) valid(url string, scopes []string) bool {
	if !strings.HasPrefix(g.PairURL, url+"/pair#") || strings.IndexFunc(g.PairURL, func(r rune) bool { return r < 33 || r > 126 }) >= 0 || !regexp.MustCompile("^[A-Za-z0-9]+$").MatchString(g.Credential) {
		return false
	}
	got := slices.Clone(g.Scopes)
	want := slices.Clone(scopes)
	slices.Sort(got)
	slices.Sort(want)
	return g.ID != "" && slices.Equal(got, want)
}

func link(url, label string) string {
	return "\033]8;;" + url + "\033\\\033[4;36m" + label + "\033[0m\033]8;;\033\\"
}

func pair(args []string, code bool) error {
	flags := flag.NewFlagSet("pair", flag.ContinueOnError)
	ro := flags.Bool("read-only", false, "request chat read access only")
	port := flags.String("code", "", "local port in the iPhone browser")
	if e := flags.Parse(args); e != nil {
		return e
	}
	if flags.NArg() != 0 {
		return errors.New(usage)
	}
	if !terminal(os.Stdin) || !terminal(os.Stdout) {
		return errors.New("use an interactive terminal for pairing")
	}
	r, e := local()
	if e != nil {
		return e
	}
	if e = probe(r.Port); e != nil {
		return e
	}
	bin, e := cli(r)
	if e != nil {
		return e
	}
	if *port != "" {
		code = true
		r.Port, e = parsePort(*port)
		if e != nil {
			return e
		}
	}
	scopes := []string{"orchestration:read"}
	if !*ro {
		scopes = append(scopes, "orchestration:operate")
	}
	sig := make(chan os.Signal, 1)
	signal.Notify(sig, syscall.SIGTERM, syscall.SIGHUP, os.Interrupt)
	defer signal.Stop(sig)
	input := make(chan string)
	go func() {
		defer close(input)
		s := bufio.NewScanner(os.Stdin)
		for s.Scan() {
			input <- s.Text()
		}
	}()
	fmt.Print("\033[?1049h")
	defer fmt.Print("\033[?1049l")
	for {
		again, e := once(bin, "http://"+addr(r.Port), scopes, code, input, sig)
		if e != nil || !again {
			return e
		}
	}
}

func once(bin, url string, scopes []string, code bool, input <-chan string, sig <-chan os.Signal) (bool, error) {
	args := []string{"auth", "pairing", "create", "--ttl", "3m", "--label", "Rex browser", "--base-url", url, "--json"}
	for _, s := range scopes {
		args = append(args, "--scope", s)
	}
	data, e := command(bin, args...)
	var g grant
	if e != nil || json.Unmarshal(data, &g) != nil || g.ID == "" {
		return false, errors.New("cannot create T3 pairing, check CLI support")
	}
	revoke := func() {
		if g.ID == "" {
			return
		}
		if _, e := command(bin, "auth", "pairing", "revoke", g.ID); e != nil {
			fmt.Fprintln(os.Stderr, "Could not confirm revocation. Unused links expire after 3 minutes.")
		}
		g.ID = ""
	}
	defer revoke()
	if !g.valid(url, scopes) {
		return false, errors.New("unexpected T3 pairing response or scopes")
	}
	fmt.Print("\033[2J\033[HT3 Code · Rex\n\n")
	if code {
		fmt.Printf("Address: %s\nPairing code: %s\n", url, g.Credential)
	} else {
		fmt.Println(link(g.PairURL, "Open T3 in Rex"))
		fmt.Println("Already signed in?", link(url+"/", url+"/"))
	}
	fmt.Println("Private · 3 min · Enter: replace · q + Enter: quit")
	expiry := time.After(3 * time.Minute)
	for {
		select {
		case <-sig:
			return false, nil
		case line, ok := <-input:
			return ok && !strings.EqualFold(strings.TrimSpace(line), "q"), nil
		case <-expiry:
			revoke()
			fmt.Print("\033[2J\033[HExpired · Enter: renew · q + Enter: quit\n")
			if !code {
				fmt.Println(link(url+"/", url+"/"))
			}
		}
	}
}
