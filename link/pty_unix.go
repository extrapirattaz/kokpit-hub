//go:build !windows

package main

import (
	"os"
	"os/exec"
	"path/filepath"
	"sync"
	"syscall"

	"github.com/creack/pty"
)

// ptyShell is the person's login shell on a pseudo-terminal, in their home folder (the Terminal function).
type ptyShell struct {
	f    *os.File
	cmd  *exec.Cmd
	once sync.Once
	done chan struct{} // closed once the program ended
}

func startPty(cols, rows int) (endpoint, error) {
	sh := os.Getenv("SHELL")
	if sh == "" || !filepath.IsAbs(sh) {
		sh = "/bin/sh"
	}
	return startPtyOf([]string{sh, "-l"}, homeDir(), append(os.Environ(), "TERM=xterm-256color", "HARNESS_LINK=1"), cols, rows)
}

func startPtyOf(argv []string, dir string, env []string, cols, rows int) (terminal, error) {
	c := exec.Command(argv[0], argv[1:]...)
	c.Dir, c.Env = dir, env
	f, err := pty.StartWithSize(c, &pty.Winsize{Cols: uint16(cols), Rows: uint16(rows)})
	if err != nil {
		return nil, &opError{"failed", "cannot open a terminal: " + shortErr(err)}
	}
	p := &ptyShell{f: f, cmd: c, done: make(chan struct{})}
	go func() {
		_ = c.Wait()
		close(p.done)
	}()
	return p, nil
}

// wait says the program's exit code once it ended.
func (p *ptyShell) pid() int { return p.cmd.Process.Pid }

func (p *ptyShell) wait() int {
	<-p.done
	return p.cmd.ProcessState.ExitCode()
}

func (p *ptyShell) Read(b []byte) (int, error)  { return p.f.Read(b) }
func (p *ptyShell) Write(b []byte) (int, error) { return p.f.Write(b) }

func (p *ptyShell) Resize(cols, rows int) error {
	return pty.Setsize(p.f, &pty.Winsize{Cols: uint16(cols), Rows: uint16(rows)})
}

// Close ends the shell and what it started (its session: the shell is the leader of a new one).
func (p *ptyShell) Close() error {
	p.once.Do(func() {
		if p.cmd.Process != nil {
			_ = syscall.Kill(-p.cmd.Process.Pid, syscall.SIGHUP)
			_ = p.cmd.Process.Kill()
		}
		p.f.Close()
	})
	return nil
}
