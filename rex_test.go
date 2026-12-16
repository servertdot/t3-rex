package main

import (
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"
)

func sandbox(t *testing.T) {
	t.Helper()
	prev := home
	home = t.TempDir()
	t.Cleanup(func() { home = prev })
}

func TestRuntime(t *testing.T) {
	sandbox(t)
	for _, row := range []struct {
		body string
		ok   bool
	}{
		{`{"port":3773,"origin":"http://127.0.0.1:3773"}`, true},
		{`{"port":3773,"host":"0.0.0.0"}`, false},
		{`{"port":3773,"origin":"https://invalid.example"}`, false},
		{`{"port":65536}`, false},
	} {
		if e := writeFile(filepath.Join(home, ".t3/userdata/server-runtime.json"), []byte(row.body), 0600); e != nil {
			t.Fatal(e)
		}
		if _, e := local(); (e == nil) != row.ok {
			t.Error(row.body)
		}
	}
}

func TestDiscovery(t *testing.T) {
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/.well-known/t3/environment" {
			t.Error(r.URL.Path)
		}
		io.WriteString(w, `{"environmentId":"fixture"}`)
	}))
	defer s.Close()
	p, _ := strconv.Atoi(strings.Split(s.URL, ":")[2])
	if e := probe(p); e != nil {
		t.Fatal(e)
	}
}

func TestGrant(t *testing.T) {
	u := "http://127.0.0.1:3774"
	read := []string{"orchestration:read"}
	g := grant{"id", u + "/pair#test", "CODE", read}
	if !g.valid(u, read) {
		t.Fatal("valid grant rejected")
	}
	if g.valid(u, append(read, "other")) {
		t.Fatal("scope mismatch")
	}
	for _, p := range []string{"https://example.invalid/pair#test", u + "/pair#bad\033"} {
		g.PairURL = p
		if g.valid(u, read) {
			t.Fatal("bad URL accepted")
		}
	}
}

func TestRevokeOnQuit(t *testing.T) {
	sandbox(t)
	bin := filepath.Join(home, "t3")
	body := `#!/bin/sh
if [ "$3" = revoke ]; then echo "$4" > "$0.done"; exit; fi
echo '{"id":"mock","pairUrl":"http://127.0.0.1:3774/pair#test","credential":"CODE","scopes":["orchestration:read"]}'
`
	if e := writeFile(bin, []byte(body), 0700); e != nil {
		t.Fatal(e)
	}
	in := make(chan string, 1)
	in <- "q"
	again, e := once(bin, "http://127.0.0.1:3774", []string{"orchestration:read"}, true, in, nil)
	d, _ := os.ReadFile(bin + ".done")
	if e != nil || again || string(d) != "mock\n" {
		t.Fatal(e)
	}
}

func TestPrivatePorts(t *testing.T) {
	for _, a := range []string{"192.0.2.1", "100.64.1.2 --listen 0", "100.64.1.2 --remote 65536", "100.64.1.2 extra"} {
		if _, e := parseForward(strings.Fields(a)); e == nil {
			t.Error(a)
		}
	}
}

func TestReuseAndCollision(t *testing.T) {
	old := forward{"100.64.1.2", 3774, 3773}
	f, e := choose(forward{IP: old.IP, Remote: 3773}, []forward{old})
	if e != nil || f != old {
		t.Fatal(e)
	}
	other := forward{"100.64.1.3", 3774, 3773}
	if _, e = choose(other, []forward{old}); e == nil {
		t.Fatal("replaced existing host")
	}
	other.Listen = 0
	f, e = choose(other, []forward{old})
	if e != nil || f.Listen <= 3774 {
		t.Fatal(f, e)
	}
}

func TestPlist(t *testing.T) {
	sandbox(t)
	f := forward{"100.64.1.2", 3774, 3773}
	for _, exe := range []string{"/path/a&b/t3-rex", "/bin/test"} {
		if e := writeFile(agent(3774), plist(f, exe), 0600); e != nil {
			t.Fatal(e)
		}
		if e := exec.Command("/usr/bin/plutil", "-lint", agent(3774)).Run(); e != nil {
			t.Fatal(e)
		}
		list, e := routes()
		if e != nil || len(list) != 1 || list[0] != f {
			t.Fatal(list, e)
		}
	}
}

func TestDuplex(t *testing.T) {
	sandbox(t)
	bin := filepath.Join(home, "fake-nc")
	if e := writeFile(bin, []byte("#!/bin/sh\n[ \"$*\" = 'nc 100.64.1.2 3773' ] || exit 1\nexec /bin/cat\n"), 0700); e != nil {
		t.Fatal(e)
	}
	l, e := net.ListenTCP("tcp4", &net.TCPAddr{IP: net.IPv4(127, 0, 0, 1)})
	if e != nil {
		t.Fatal(e)
	}
	defer l.Close()
	go accept(l, forward{"100.64.1.2", 3774, 3773}, bin)
	c, e := net.DialTimeout("tcp4", l.Addr().String(), time.Second)
	if e != nil {
		t.Fatal(e)
	}
	defer c.Close()
	c.SetDeadline(time.Now().Add(3 * time.Second))
	for _, s := range []string{"hello", "\x00\xff\n"} {
		b := make([]byte, len(s))
		if _, e = c.Write([]byte(s)); e != nil {
			t.Fatal(e)
		}
		if _, e = io.ReadFull(c, b); e != nil || string(b) != s {
			t.Fatal(e)
		}
	}
}
