package main

import (
	"bufio"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

// TestMain: the program presses Ctrl+C on Windows by starting itself again (interruptRun), here the test's.
func TestMain(m *testing.M) {
	if len(os.Args) == 3 && os.Args[1] == "ctrl-c" {
		os.Exit(realMain(os.Args[1:]))
	}
	os.Exit(m.Run())
}

// TestFakeHarness is not a test: it is the program TestRun starts, a harness that reads its input, asks its "model"
// through the port it was given, and ends at Ctrl+C.
func TestFakeHarness(t *testing.T) {
	if os.Getenv("FAKE_HARNESS") == "" {
		t.Skip("started by TestRun")
	}
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, os.Interrupt)
	in := bufio.NewReader(os.Stdin)
	line, _ := in.ReadString('\n')
	resp, err := http.Get(os.Getenv("MODEL_URL"))
	if err != nil {
		fmt.Println("model:", err)
		os.Exit(3)
	}
	b, _ := io.ReadAll(resp.Body)
	conf, _ := os.ReadFile(filepath.Join(os.Getenv("HARNESS_HOME"), "sub", "conf.txt"))
	cwd, _ := os.Getwd()
	out, _ := json.Marshal(map[string]string{"said": strings.TrimSpace(line), "model": string(b), "conf": string(conf),
		"cwd": filepath.ToSlash(cwd), "secret": os.Getenv("SECRET_OF_THE_PC")})
	fmt.Println(string(out))
	fmt.Fprintln(os.Stderr, "a warning")
	select {
	case <-stop:
		fmt.Println("interrupted")
		os.Exit(7)
	case <-time.After(5 * time.Second):
		os.Exit(8)
	}
}

func runFrame(kind byte, data []byte) []byte {
	b := append([]byte{kind, 0, 0, 0, 0}, data...)
	binary.BigEndian.PutUint32(b[1:5], uint32(len(data)))
	return b
}

func TestRun(t *testing.T) {
	work, cwd := t.TempDir(), t.TempDir()
	t.Setenv("HARNESS_LINK_WORK_DIR", work)
	t.Setenv("SECRET_OF_THE_PC", "never told")
	h := newHarnessRun(func(lineKind, string) {})
	defer h.Close()
	send := func(kind byte, data []byte) {
		t.Helper()
		b := runFrame(kind, data)
		for _, part := range [][]byte{b[:3], b[3:]} { // a frame comes cut anywhere
			if _, err := h.Write(part); err != nil {
				t.Fatal(err)
			}
		}
	}
	next := func() (byte, []byte) {
		t.Helper()
		head := make([]byte, 5)
		if _, err := io.ReadFull(h, head); err != nil {
			t.Fatal(err)
		}
		data := make([]byte, binary.BigEndian.Uint32(head[1:]))
		if _, err := io.ReadFull(h, data); err != nil {
			t.Fatal(err)
		}
		return head[0], data
	}
	exe, _ := os.Executable()
	spec, _ := json.Marshal(runSpec{Home: "fake-1", Files: map[string][]byte{"sub/conf.txt": []byte("in {{kokpit:cwd}}")},
		Skills: map[string]string{"one": "d1", "../bad": "d2"}, Argv: []string{exe, "-test.run=TestFakeHarness"},
		Env: map[string]string{"FAKE_HARNESS": "1", "HARNESS_HOME": "{{kokpit:home}}",
			"MODEL_URL": "http://127.0.0.1:{{kokpit:port:1}}/v1"},
		Unset: []string{"SECRET_"}, Cwd: cwd, Ports: 2})
	send(0, spec)
	if kind, data := next(); kind != 4 || string(data) != `["one"]` {
		t.Fatalf("missing skills: %d %s", kind, data)
	}
	skill, _ := json.Marshal(runSkill{Name: "one", Digest: "d1", Files: map[string][]byte{"SKILL.md": []byte("hello")}})
	send(5, skill)
	send(6, nil)
	if b, _ := os.ReadFile(filepath.Join(work, "harness", "homes", "claude", "skills", "one", "SKILL.md")); string(b) != "hello" {
		t.Fatalf("skill: %q", b)
	}
	if m := missingSkills(map[string]string{"one": "d1"}); len(m) != 0 {
		t.Fatalf("asked again: %v", m)
	}
	dropSkills(map[string]string{"other": ""})
	if m := missingSkills(map[string]string{"one": "d1"}); len(m) != 1 {
		t.Fatal("a skill the server removed is still here")
	}
	send(7, []byte(`{"in/0-note.txt":"aGk="}`))
	send(1, []byte("read {{kokpit:home}}/in/0-note.txt\n"))

	var out, errs, asked string
	var exit struct {
		Code  int
		Error string
	}
	interrupted := false
	for done := false; !done; {
		kind, data := next()
		switch kind {
		case 1:
			out += string(data)
		case 2:
			errs += string(data)
		case 10:
			if which := binary.BigEndian.Uint16(data[4:]); which != 1 {
				t.Fatalf("port %d", which)
			}
		case 11: // the request to the model: answered as the server's model would
			asked += string(data[4:])
			if strings.HasSuffix(asked, "\r\n\r\n") {
				send(11, append(data[:4:4], "HTTP/1.1 200 OK\r\nContent-Length: 6\r\nConnection: close\r\n\r\nQwen 4"...))
				send(12, data[:4])
			}
		case 3:
			if err := json.Unmarshal(data, &exit); err != nil {
				t.Fatal(err)
			}
			done = true
		}
		if strings.Contains(out, "\n") && !interrupted {
			interrupted = true
			if runtime.GOOS == "windows" { // this test is another program: the ports are not for it
				c, err := net.Dial("tcp", h.lns[0].Addr().String())
				if err != nil {
					t.Fatal(err)
				}
				_ = c.SetDeadline(time.Now().Add(5 * time.Second))
				_, _ = c.Write([]byte("{}\n"))
				if n, err := c.Read(make([]byte, 1)); n != 0 || err == nil || os.IsTimeout(err) {
					t.Fatalf("another program was let in: %d %v", n, err)
				}
				c.Close()
			}
			send(3, nil)
		}
	}
	var said map[string]string
	first, _, _ := strings.Cut(out, "\n")
	if err := json.Unmarshal([]byte(first), &said); err != nil {
		t.Fatalf("%v: %q", err, out)
	}
	real, _ := filepath.EvalSymlinks(cwd)
	note := filepath.Join(work, "harness", "homes", "fake-1", "in", "0-note.txt")
	if b, _ := os.ReadFile(note); string(b) != "hi" {
		t.Fatalf("attached file: %q", b)
	}
	if said["said"] != "read "+filepath.ToSlash(note) || said["model"] != "Qwen 4" || said["conf"] != "in "+filepath.ToSlash(cwd) ||
		said["secret"] != "" || said["cwd"] != filepath.ToSlash(cwd) && said["cwd"] != filepath.ToSlash(real) {
		t.Fatalf("%v", said)
	}
	if !strings.HasPrefix(asked, "GET /v1 ") || !strings.Contains(errs, "a warning") || !strings.Contains(out, "interrupted") ||
		exit.Code != 7 || exit.Error != "" {
		t.Fatalf("asked %q errs %q out %q exit %+v", asked, errs, out, exit)
	}
	if _, err := io.ReadAll(h); err != nil { // the stream ends after the exit
		t.Fatal(err)
	}
}

func TestRunRefuses(t *testing.T) {
	t.Setenv("HARNESS_LINK_WORK_DIR", t.TempDir())
	for name, s := range map[string]runSpec{
		"home outside": {Home: "../x", Argv: []string{"x"}, Cwd: t.TempDir()},
		"file outside": {Home: "x", Argv: []string{"x"}, Cwd: t.TempDir(), Files: map[string][]byte{"../../x": nil}},
		"no folder":    {Home: "x", Argv: []string{"x"}, Cwd: filepath.Join(t.TempDir(), "gone")},
		"no program":   {Home: "x", Argv: []string{"no-such-program-here"}, Cwd: t.TempDir()},
	} {
		h := newHarnessRun(func(lineKind, string) {})
		b, _ := json.Marshal(s)
		if _, err := h.Write(runFrame(0, b)); err != nil {
			t.Fatal(err)
		}
		all, _ := io.ReadAll(h)
		if len(all) < 5 || all[0] != 3 || !strings.Contains(string(all), `"error":"`) {
			t.Errorf("%s: %q", name, all)
		}
		h.Close()
	}
}

// A run on a terminal: the program sees a console, its size changes, what is typed reaches it and its code comes back.
func TestRunOnATerminal(t *testing.T) {
	argv, line := []string{"cmd.exe", "/q", "/k", "echo ready"}, "exit 7\r"
	if runtime.GOOS != "windows" {
		argv, line = []string{"/bin/sh", "-c", "test -t 0 && echo ready; read x; exit 7"}, "go\r"
	}
	home := t.TempDir()
	t.Setenv("HARNESS_LINK_WORK_DIR", home)
	h := newHarnessRun(func(lineKind, string) {})
	defer h.Close()
	spec, _ := json.Marshal(map[string]any{"home": "screen", "argv": argv, "cwd": home, "env": map[string]string{"X": "1"}, "pty": []int{80, 24}})
	send := func(kind byte, b []byte) {
		f := make([]byte, 5, 5+len(b))
		f[0] = kind
		binary.BigEndian.PutUint32(f[1:], uint32(len(b)))
		if _, err := h.Write(append(f, b...)); err != nil {
			t.Fatal(err)
		}
	}
	send(0, spec)
	send(8, []byte{0, 100, 0, 30})
	var out []byte
	typed := false
	time.AfterFunc(20*time.Second, func() { h.Close() })
	for {
		head := make([]byte, 5)
		if _, err := io.ReadFull(h, head); err != nil {
			t.Fatalf("the run ended without its code: %v, %q", err, out)
		}
		data := make([]byte, binary.BigEndian.Uint32(head[1:]))
		if _, err := io.ReadFull(h, data); err != nil {
			t.Fatal(err)
		}
		if head[0] == 3 {
			if !strings.Contains(string(data), `"code":7`) {
				t.Fatalf("code: %s, screen %q", data, out)
			}
			return
		}
		out = append(out, data...)
		if !typed && strings.Contains(string(out), "ready") {
			typed = true
			send(1, []byte(line))
		}
	}
}
