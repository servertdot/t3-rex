package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"net"
	"net/netip"
	"os"
	"os/exec"
	"slices"
	"strconv"
	"strings"
)

type forward struct {
	IP             string
	Listen, Remote int
}

func peerIP(ip string) bool {
	a, e := netip.ParseAddr(ip)
	return e == nil && netip.MustParsePrefix("100.64.0.0/10").Contains(a)
}

func parseForward(args []string) (forward, error) {
	var f forward
	if len(args) == 0 || !peerIP(args[0]) {
		return f, errors.New("expected a Tailscale IPv4 address")
	}
	f.IP = args[0]
	flags := flag.NewFlagSet("forward", flag.ContinueOnError)
	l := flags.String("listen", "", "local port")
	r := flags.String("remote", "3773", "peer port")
	if e := flags.Parse(args[1:]); e != nil {
		return f, e
	}
	if flags.NArg() > 0 {
		return f, errors.New(usage)
	}
	var e error
	if *l != "" {
		f.Listen, e = parsePort(*l)
		if e != nil {
			return f, e
		}
	}
	f.Remote, e = parsePort(*r)
	return f, e
}

func serve(f forward) error {
	l, e := net.ListenTCP("tcp4", &net.TCPAddr{IP: net.IPv4(127, 0, 0, 1), Port: f.Listen})
	if e != nil {
		return e
	}
	defer l.Close()
	return accept(l, f, tailscale)
}

func accept(l *net.TCPListener, f forward, bin string) error {
	slots := make(chan struct{}, 64)
	for {
		c, e := l.AcceptTCP()
		if e != nil {
			return e
		}
		select {
		case slots <- struct{}{}:
		default:
			c.Close()
			continue
		}
		go func() {
			defer func() { <-slots }()
			// Hand the full-duplex socket to nc without buffering WebSocket traffic.
			fd, err := c.File()
			c.Close()
			if err != nil {
				return
			}
			defer fd.Close()
			cmd := exec.Command(bin, "nc", f.IP, strconv.Itoa(f.Remote))
			cmd.Env = append(os.Environ(), "TAILSCALE_BE_CLI=1")
			cmd.Stdin = fd
			cmd.Stdout = fd
			if err = cmd.Run(); err != nil {
				fmt.Fprintln(os.Stderr, "Tailscale connection ended:", err)
			}
		}()
	}
}

type peer struct {
	HostName, OS string
	Online       bool
	TailscaleIPs []string
}

func peers() ([]peer, error) {
	b, e := command(tailscale, "status", "--json")
	var state struct {
		BackendState string
		Peer         map[string]peer
	}
	if e != nil || json.Unmarshal(b, &state) != nil || state.BackendState != "Running" {
		return nil, errors.New("check Tailscale.app and sign in")
	}
	var list []peer
	for _, p := range state.Peer {
		for _, ip := range p.TailscaleIPs {
			if peerIP(ip) {
				p.TailscaleIPs = []string{ip}
				list = append(list, p)
				break
			}
		}
	}
	slices.SortFunc(list, func(a, b peer) int { return strings.Compare(a.HostName, b.HostName) })
	return list, nil
}

func setup(in *bufio.Reader) error {
	r, e := local()
	if e != nil {
		return e
	}
	if _, e = cli(r); e != nil {
		return e
	}
	if e = probe(r.Port); e != nil {
		return e
	}
	fmt.Printf("T3 ready. In Rex forward %d and run ~/.local/bin/t3-rex.\n", r.Port)
	list, e := peers()
	if e != nil {
		return e
	}
	if len(list) == 0 {
		fmt.Println("No additional peers found.")
		return nil
	}
	fmt.Println("Optional second environment. Enable Tailscale Serve TCP 3773 on that peer first.")
	for i, p := range list {
		fmt.Printf("%d. %q (%q) %s online=%t\n", i+1, p.HostName, p.OS, p.TailscaleIPs[0], p.Online)
	}
	fmt.Print("Peer number (Enter for local only): ")
	line, e := in.ReadString('\n')
	if e != nil {
		return e
	}
	line = strings.TrimSpace(line)
	if line == "" {
		return nil
	}
	n, e := strconv.Atoi(line)
	if e != nil || n < 1 || n > len(list) {
		return errors.New("invalid peer number")
	}
	return install(forward{IP: list[n-1].TailscaleIPs[0], Remote: 3773})
}
