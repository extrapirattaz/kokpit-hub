package main

// A harness on this computer ({"t":"stream","kind":"run"}, the Terminal function): the server says how to start the
// coding agent installed here, in a folder of this computer, and gets what it prints as if it ran there. The models
// stay on the server: the harness is pointed at a port of 127.0.0.1 opened here for the time of the run, and every
// connection to it goes through this same stream to what the server put behind it (its model server, one of its MCP
// servers: `harness-link connect PORT` is the program the harness starts for that one).
//
// The stream carries frames, both ways: 1 byte type, uint32 big-endian length, the bytes.
//   server -> here   0 start (runSpec), 1 its input, 2 the end of its input, 3 interrupt (Ctrl+C), 5 a skill (runSkill),
//                    6 every skill asked for was sent, 7 files for its folder {rel: base64}
//   here -> server   1 its output, 2 its errors, 3 exit {"code","error"}, 4 the skills missing here ["name"]
//   both             10 connection open (uint32 n, uint16 which of `ports`; here only), 11 its bytes (uint32 n, bytes), 12 closed
// What the server cannot know is written {{kokpit:...}} in all it sends: filled in here (start), in the input too (a
// mark is never cut between two frames).
// The end of the stream kills the harness and what it started. A connection made to one of those ports by any other program
// of this computer is closed at once: only the harness and what it started may use what is behind it.

import (
	"context"
	"encoding/binary"
	"encoding/json"
	"errors"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"
)

const (
	runFrameMax = 128 << 20 // one frame: a skill with its files
	runPortsMax = 200
	runQueueMax = 64 << 20 // bytes waiting for a slow reader (the harness's input, one connection): more = it is cut
)

type runSpec struct {
	Home   string            `json:"home"`   // its own folder here, by name: what it keeps between two runs
	Files  map[string][]byte `json:"files"`  // written there before it starts
	Skills map[string]string `json:"skills"` // name -> digest of the skills it may read (claude/skills)
	Argv   []string          `json:"argv"`
	Env    map[string]string `json:"env"`
	Unset  []string          `json:"unset"` // beginnings of the names of this computer's variables it must not see
	Cwd    string            `json:"cwd"`
	Ports  int               `json:"ports"` // how many ports to open here for what is on the server
	Pty    []int             `json:"pty"`   // [columns, rows]: on a terminal, for its own interface
}

func (s *runSpec) dir() string { return filepath.Join(harnessDir(), "homes", s.Home) }

type runSkill struct {
	Name   string            `json:"name"`
	Digest string            `json:"digest"`
	Files  map[string][]byte `json:"files"`
}

var plainName = regexp.MustCompile(`\A[A-Za-z0-9][A-Za-z0-9._-]{0,99}\z`)

// harnessDir holds the harnesses installed by Kokpit, their homes and the skills.
func harnessDir() string { return filepath.Join(workDir(), "harness") }

// bytesQueue hands bytes to a slow reader without holding the stream up.
type bytesQueue struct {
	mu   sync.Mutex
	cond *sync.Cond
	l    [][]byte
	n    int
	end  bool
}

func newBytesQueue() *bytesQueue {
	q := &bytesQueue{}
	q.cond = sync.NewCond(&q.mu)
	return q
}

func (q *bytesQueue) put(b []byte) bool {
	q.mu.Lock()
	defer q.mu.Unlock()
	if q.end || q.n+len(b) > runQueueMax {
		return false
	}
	q.l, q.n = append(q.l, append([]byte(nil), b...)), q.n+len(b)
	q.cond.Signal()
	return true
}

func (q *bytesQueue) close() {
	q.mu.Lock()
	q.end = true
	q.cond.Signal()
	q.mu.Unlock()
}

// drain writes what comes to w until the queue is closed, then closes w. fill, when given, sees each piece first.
func (q *bytesQueue) drain(w io.WriteCloser, fill func([]byte) []byte) {
	defer w.Close()
	for {
		q.mu.Lock()
		for len(q.l) == 0 && !q.end {
			q.cond.Wait()
		}
		if len(q.l) == 0 {
			q.mu.Unlock()
			return
		}
		b := q.l[0]
		q.l, q.n = q.l[1:], q.n-len(b)
		q.mu.Unlock()
		if fill != nil {
			b = fill(b)
		}
		if _, err := w.Write(b); err != nil {
			q.close()
			return
		}
	}
}

// harnessRun is the local side of the stream (endpoint of relay.go).
type harnessRun struct {
	say    func(lineKind, string)
	out    *io.PipeReader
	pw     *io.PipeWriter
	wmu    sync.Mutex
	buf    []byte
	spec   *runSpec
	stdin  *bytesQueue
	ctx    context.Context
	cancel context.CancelFunc

	mu    sync.Mutex
	cmd   *exec.Cmd
	term  terminal
	group *runGroup     // the harness and what it started
	begun chan struct{} // closed once group is known
	conns map[uint32]*bytesQueue
	next  uint32
	lns   []net.Listener
	once  sync.Once
}

func newHarnessRun(say func(lineKind, string)) *harnessRun {
	pr, pw := io.Pipe()
	ctx, cancel := context.WithCancel(context.Background())
	return &harnessRun{say: say, out: pr, pw: pw, stdin: newBytesQueue(), ctx: ctx, cancel: cancel,
		begun: make(chan struct{}), conns: map[uint32]*bytesQueue{}}
}

func (h *harnessRun) Read(b []byte) (int, error) { return h.out.Read(b) }

func (h *harnessRun) Close() error {
	h.once.Do(func() {
		h.cancel() // kills the harness and what it started
		h.stdin.close()
		h.mu.Lock()
		if h.term != nil {
			go h.term.Close()
		}
		for _, l := range h.lns {
			l.Close()
		}
		for _, q := range h.conns {
			q.close()
		}
		h.mu.Unlock()
		h.pw.Close()
		h.out.Close()
	})
	return nil
}

func (h *harnessRun) frame(kind byte, parts ...[]byte) error {
	b := make([]byte, 5)
	b[0] = kind
	for _, p := range parts {
		b = append(b, p...)
	}
	binary.BigEndian.PutUint32(b[1:5], uint32(len(b)-5))
	h.wmu.Lock()
	defer h.wmu.Unlock()
	_, err := h.pw.Write(b)
	return err
}

// Write takes the server's bytes; a frame is run once whole.
func (h *harnessRun) Write(b []byte) (int, error) {
	h.buf = append(h.buf, b...)
	for len(h.buf) >= 5 {
		n := int(binary.BigEndian.Uint32(h.buf[1:5]))
		if n > runFrameMax {
			return 0, errors.New("frame too large")
		}
		if len(h.buf) < 5+n {
			break
		}
		kind, data := h.buf[0], h.buf[5:5+n]
		if err := h.on(kind, data); err != nil {
			h.exit(-1, err)
		}
		h.buf = h.buf[5+n:]
	}
	if len(h.buf) == 0 {
		h.buf = nil // a large skill's memory goes with it
	}
	return len(b), nil
}

func (h *harnessRun) on(kind byte, data []byte) error {
	switch kind {
	case 0:
		if h.spec != nil {
			return nil
		}
		h.spec = &runSpec{}
		if err := json.Unmarshal(data, h.spec); err != nil {
			return err
		}
		if len(h.spec.Skills) > 0 {
			dropSkills(h.spec.Skills)
		}
		if missing := missingSkills(h.spec.Skills); len(missing) > 0 {
			l, _ := json.Marshal(missing)
			go h.frame(4, l)
			return nil
		}
		return h.start()
	case 1:
		if !h.stdin.put(data) {
			return errors.New("the harness does not read its input")
		}
	case 2:
		h.stdin.close()
	case 3:
		h.mu.Lock()
		c, t := h.cmd, h.term
		h.mu.Unlock()
		if t != nil {
			go t.Close()
		} else if c != nil && c.Process != nil {
			go interruptRun(c)
		}
	case 5:
		var s runSkill
		if err := json.Unmarshal(data, &s); err != nil {
			return err
		}
		return s.write()
	case 6:
		return h.start()
	case 7:
		files := map[string][]byte{}
		if err := json.Unmarshal(data, &files); err != nil {
			return err
		}
		if h.spec == nil || !plainName.MatchString(h.spec.Home) {
			return errors.New("no folder for these files")
		}
		return writeUnder(h.spec.dir(), files, nil)
	case 8:
		if len(data) != 4 || h.spec == nil {
			return nil
		}
		cols, rows := int(binary.BigEndian.Uint16(data)), int(binary.BigEndian.Uint16(data[2:]))
		h.mu.Lock()
		t := h.term
		h.mu.Unlock()
		if t != nil {
			_ = t.Resize(clampSize(cols, 100), clampSize(rows, 30))
		} else if len(h.spec.Pty) == 2 { // it waits for a skill: opened at this size
			h.spec.Pty = []int{cols, rows}
		}
	case 11, 12:
		if len(data) < 4 {
			return nil
		}
		h.mu.Lock()
		q := h.conns[binary.BigEndian.Uint32(data)]
		h.mu.Unlock()
		if q != nil && (kind == 12 || !q.put(data[4:])) {
			q.close()
		}
	}
	return nil
}

func (h *harnessRun) exit(code int, err error) {
	said := map[string]any{"code": code}
	if err != nil {
		said["error"] = err.Error()
	}
	b, _ := json.Marshal(said)
	go func() { // never from the goroutine that takes the server's bytes: it may wait for one of them
		_ = h.frame(3, b)
		h.pw.Close() // the stream ends once this was read
	}()
}

// skillsDir is where the Claude Code started here finds them by itself (its home, claude); the others are told the paths.
func skillsDir() string { return filepath.Join(harnessDir(), "homes", "claude", "skills") }

// dropSkills removes the copies of skills the server no longer has.
func dropSkills(want map[string]string) {
	l, _ := os.ReadDir(skillsDir())
	for _, e := range l {
		dir := filepath.Join(skillsDir(), e.Name())
		if _, wanted := want[e.Name()]; !wanted {
			if _, err := os.Stat(filepath.Join(dir, ".kokpit")); err == nil { // ours: written by runSkill.write
				_ = os.RemoveAll(dir)
			}
		}
	}
}

func missingSkills(want map[string]string) []string {
	var out []string
	for name, digest := range want {
		if !plainName.MatchString(name) {
			continue
		}
		if b, _ := os.ReadFile(filepath.Join(skillsDir(), name, ".kokpit")); string(b) != digest {
			out = append(out, name)
		}
	}
	return out
}

func (s *runSkill) write() error {
	if !plainName.MatchString(s.Name) {
		return errors.New("bad skill name")
	}
	dir := filepath.Join(skillsDir(), s.Name)
	if err := os.RemoveAll(dir); err != nil { // a copy of the server's, made here only by this function
		return err
	}
	if err := writeUnder(dir, s.Files, nil); err != nil {
		return err
	}
	return os.WriteFile(filepath.Join(dir, ".kokpit"), []byte(s.Digest), 0o600)
}

// writeUnder writes files (rel -> bytes, `/` between folders) inside dir, never outside.
func writeUnder(dir string, files map[string][]byte, fill func([]byte) []byte) error {
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	for rel, data := range files {
		if !filepath.IsLocal(filepath.FromSlash(rel)) {
			return errors.New("bad path " + strconv.Quote(rel))
		}
		p := filepath.Join(dir, filepath.FromSlash(rel))
		if err := os.MkdirAll(filepath.Dir(p), 0o700); err != nil {
			return err
		}
		if fill != nil {
			data = fill(data)
		}
		if err := os.WriteFile(p, data, 0o600); err != nil {
			return err
		}
	}
	return nil
}

// start opens the ports, fills the server's marks with what they are here, and starts the harness.
func (h *harnessRun) start() error {
	s := h.spec
	if s == nil || len(s.Argv) == 0 || !plainName.MatchString(s.Home) || s.Ports < 0 || s.Ports > runPortsMax {
		return errors.New("nothing to start")
	}
	if st, err := os.Stat(s.Cwd); err != nil || !st.IsDir() {
		return errors.New("the folder " + s.Cwd + " is not on this computer")
	}
	home := s.dir()
	marks := []string{"{{kokpit:home}}", filepath.ToSlash(home), "{{kokpit:cwd}}", filepath.ToSlash(s.Cwd),
		"{{kokpit:skills}}", filepath.ToSlash(skillsDir()), "{{kokpit:harness}}", filepath.ToSlash(harnessDir())}
	if exe, err := os.Executable(); err == nil {
		marks = append(marks, "{{kokpit:link}}", filepath.ToSlash(exe))
	}
	for i := range s.Ports {
		l, err := net.Listen("tcp", "127.0.0.1:0")
		if err != nil {
			return err
		}
		h.mu.Lock()
		h.lns = append(h.lns, l)
		h.mu.Unlock()
		marks = append(marks, "{{kokpit:port:"+strconv.Itoa(i)+"}}", strconv.Itoa(l.Addr().(*net.TCPAddr).Port))
		go h.accept(l, uint16(i))
	}
	r := strings.NewReplacer(marks...)
	fill := func(b []byte) []byte { return []byte(r.Replace(string(b))) }
	if err := writeUnder(home, s.Files, fill); err != nil {
		return err
	}
	argv := make([]string, len(s.Argv))
	for i, a := range s.Argv {
		argv[i] = r.Replace(a)
	}
	env := runEnv(os.Environ(), s, filepath.Dir(argv[0]), r)
	if len(s.Pty) == 2 {
		return h.screen(argv, env)
	}
	c := exec.CommandContext(h.ctx, argv[0], argv[1:]...)
	c.Dir = s.Cwd
	c.Env = env
	killTree(c)
	c.WaitDelay = time.Second // what it left running may keep its outputs open: the turn ends with the harness, not with them
	ownConsole(c)
	in, err := c.StdinPipe()
	if err != nil {
		return err
	}
	c.Stdout, c.Stderr = frameWriter{h, 1}, frameWriter{h, 2}
	if err := c.Start(); err != nil {
		return err
	}
	h.mu.Lock()
	h.cmd = c
	h.mu.Unlock()
	h.started(c.Process.Pid)
	h.say(lClaude, "Harness started in "+clean(s.Cwd)+": "+clean(filepath.Base(argv[0])))
	go h.stdin.drain(in, fill)
	go func() {
		err := c.Wait()
		code := c.ProcessState.ExitCode()
		if errors.Is(err, exec.ErrWaitDelay) || code >= 0 {
			err = nil // it ended; its code says how
		}
		h.exit(code, err)
	}()
	return nil
}

// screen starts the harness's own interface on a terminal: what is typed comes as its input, what it draws goes out.
func (h *harnessRun) screen(argv, env []string) error {
	t, err := startPtyOf(argv, h.spec.Cwd, env, clampSize(h.spec.Pty[0], 100), clampSize(h.spec.Pty[1], 30))
	if err != nil {
		return err
	}
	h.mu.Lock()
	h.term = t
	h.mu.Unlock()
	h.started(t.pid())
	h.say(lClaude, "Harness opened in a terminal in "+clean(h.spec.Cwd)+": "+clean(filepath.Base(argv[0])))
	go h.stdin.drain(typed{t}, nil)
	go func() {
		_, _ = io.Copy(frameWriter{h, 1}, t) // until it ends
		h.exit(t.wait(), nil)
	}()
	return nil
}

// started opens the ports to the harness that has just begun.
func (h *harnessRun) started(pid int) {
	g, err := newRunGroup(pid)
	if err != nil {
		h.say(lErr, "The harness cannot reach the server: "+shortErr(err))
	}
	h.group = g
	close(h.begun)
}

// typed is the terminal as bytesQueue.drain writes to it: the end of the input does not close it.
type typed struct{ terminal }

func (typed) Close() error { return nil }

type frameWriter struct {
	h    *harnessRun
	kind byte
}

func (w frameWriter) Write(b []byte) (int, error) {
	if err := w.h.frame(w.kind, b); err != nil {
		return 0, err
	}
	return len(b), nil
}

// runEnv is this computer's environment without the names s.Unset, with the server's, and the harness's own folder
// first on the PATH (the `node` it was installed with).
func runEnv(own []string, s *runSpec, bin string, r *strings.Replacer) []string {
	var out []string
	path := bin
	for _, kv := range own {
		k, v, _ := strings.Cut(kv, "=")
		up := strings.ToUpper(k)
		if up == "PATH" {
			path += string(os.PathListSeparator) + v
			continue
		}
		_, again := s.Env[k]
		for _, p := range s.Unset {
			again = again || p != "" && strings.HasPrefix(up, p)
		}
		if !again {
			out = append(out, kv)
		}
	}
	for k, v := range s.Env {
		out = append(out, k+"="+r.Replace(v))
	}
	return append(out, "PATH="+path)
}

// accept carries each connection made here to what the server put behind that port.
func (h *harnessRun) accept(l net.Listener, which uint16) {
	for {
		c, err := l.Accept()
		if err != nil {
			return
		}
		select {
		case <-h.begun:
		case <-h.ctx.Done():
		}
		if h.ctx.Err() != nil || !h.group.has(c) {
			c.Close()
			continue
		}
		q := newBytesQueue()
		h.mu.Lock()
		h.next++
		n := h.next
		h.conns[n] = q
		h.mu.Unlock()
		id := binary.BigEndian.AppendUint32(nil, n)
		if h.frame(10, id, binary.BigEndian.AppendUint16(nil, which)) != nil {
			c.Close()
			return
		}
		go q.drain(c, nil) // the server's bytes, then its end: the connection closes
		go func() {
			buf := make([]byte, relayChunk)
			for {
				k, err := c.Read(buf)
				if k > 0 && h.frame(11, id, buf[:k]) != nil {
					break
				}
				if err != nil {
					break
				}
			}
			_ = h.frame(12, id)
			q.close()
			h.mu.Lock()
			delete(h.conns, n)
			h.mu.Unlock()
		}()
	}
}

// connectPort joins this program's input and output to a port of this computer (`harness-link connect PORT`): how a
// harness here talks to an MCP server that runs on the server.
func connectPort(port string) int {
	c, err := net.Dial("tcp", net.JoinHostPort("127.0.0.1", port))
	if err != nil {
		os.Stderr.WriteString(err.Error() + "\n")
		return 1
	}
	go func() {
		_, _ = io.Copy(c, os.Stdin)
		c.Close()
	}()
	_, _ = io.Copy(os.Stdout, c)
	return 0
}
