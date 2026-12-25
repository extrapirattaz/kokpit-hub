//go:build windows

package main

import (
	"errors"
	"os"
	"sync"
	"unsafe"

	"golang.org/x/sys/windows"
)

// conPty is a program on a Windows pseudo console (ConPTY, Windows 10 1809+).
type conPty struct {
	hpc  windows.Handle
	in   *os.File // what we write: the console's input
	out  *os.File // what we read: the console's output
	once sync.Once
	end  sync.Once

	mu   sync.Mutex
	proc windows.Handle // 0 once the program ended
	code int
	done chan struct{}
	closed bool // the console: no longer resized
}

// startPty is PowerShell in the home folder.
func startPty(cols, rows int) (endpoint, error) {
	return startPtyOf([]string{"powershell.exe", "-NoLogo"}, homeDir(), os.Environ(), cols, rows)
}

func startPtyOf(argv []string, dir string, env []string, cols, rows int) (terminal, error) {
	fail := func(err error) (terminal, error) {
		return nil, &opError{"failed", "cannot open a terminal: " + shortErr(err)}
	}
	var inR, inW, outR, outW windows.Handle
	if err := windows.CreatePipe(&inR, &inW, nil, 0); err != nil {
		return fail(err)
	}
	if err := windows.CreatePipe(&outR, &outW, nil, 0); err != nil {
		windows.CloseHandle(inR)
		windows.CloseHandle(inW)
		return fail(err)
	}
	closeAll := func() {
		for _, h := range []windows.Handle{inR, inW, outR, outW} {
			windows.CloseHandle(h)
		}
	}
	var hpc windows.Handle
	if err := windows.CreatePseudoConsole(windows.Coord{X: int16(cols), Y: int16(rows)}, inR, outW, 0, &hpc); err != nil {
		closeAll()
		return fail(err)
	}
	attrs, err := windows.NewProcThreadAttributeList(1)
	if err != nil {
		windows.ClosePseudoConsole(hpc)
		closeAll()
		return fail(err)
	}
	defer attrs.Delete()
	if err := attrs.Update(windows.PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE, *(*unsafe.Pointer)(unsafe.Pointer(&hpc)), unsafe.Sizeof(hpc)); err != nil {
		windows.ClosePseudoConsole(hpc)
		closeAll()
		return fail(err)
	}
	si := windows.StartupInfoEx{ProcThreadAttributeList: attrs.List()}
	si.Cb = uint32(unsafe.Sizeof(si))
	si.Flags = windows.STARTF_USESTDHANDLES // none: else a program started by one whose output is a pipe writes there
	cmdline, err1 := windows.UTF16PtrFromString(windows.ComposeCommandLine(argv))
	cwd, err2 := windows.UTF16PtrFromString(dir)
	block, err3 := envBlock(env)
	if err := errors.Join(err1, err2, err3); err != nil {
		windows.ClosePseudoConsole(hpc)
		closeAll()
		return fail(err)
	}
	var pi windows.ProcessInformation
	if err := windows.CreateProcess(nil, cmdline, nil, nil, false,
		windows.EXTENDED_STARTUPINFO_PRESENT|windows.CREATE_UNICODE_ENVIRONMENT, block, cwd, &si.StartupInfo, &pi); err != nil {
		windows.ClosePseudoConsole(hpc)
		closeAll()
		return fail(err)
	}
	windows.CloseHandle(pi.Thread)
	windows.CloseHandle(inR) // the console holds its own copies
	windows.CloseHandle(outW)
	p := &conPty{hpc: hpc, in: os.NewFile(uintptr(inW), "pty-in"), out: os.NewFile(uintptr(outR), "pty-out"),
		proc: pi.Process, done: make(chan struct{})}
	go p.watch()
	return p, nil
}

// envBlock is an environment as CreateProcess takes it: NAME=value, each ended by a zero, one more at the end.
func envBlock(env []string) (*uint16, error) {
	var b []uint16
	for _, kv := range env {
		u, err := windows.UTF16FromString(kv)
		if err != nil {
			return nil, err
		}
		b = append(b, u...)
	}
	b = append(b, 0, 0)
	return &b[0], nil
}

// watch closes the console once its program ended: the reader gets what it wrote last, then the end.
func (p *conPty) watch() {
	_, _ = windows.WaitForSingleObject(p.proc, windows.INFINITE)
	var code uint32
	p.mu.Lock()
	_ = windows.GetExitCodeProcess(p.proc, &code)
	windows.CloseHandle(p.proc)
	p.proc, p.code = 0, int(int32(code))
	p.mu.Unlock()
	close(p.done)
	p.closeConsole()
}

func (p *conPty) closeConsole() {
	p.end.Do(func() {
		p.mu.Lock()
		p.closed = true
		p.mu.Unlock()
		windows.ClosePseudoConsole(p.hpc)
	})
}

// wait says the program's exit code once it ended.
func (p *conPty) wait() int {
	<-p.done
	return p.code
}

func (p *conPty) pid() int {
	p.mu.Lock()
	defer p.mu.Unlock()
	n, _ := windows.GetProcessId(p.proc)
	return int(n)
}

func (p *conPty) Read(b []byte) (int, error)  { return p.out.Read(b) }
func (p *conPty) Write(b []byte) (int, error) { return p.in.Write(b) }

func (p *conPty) Resize(cols, rows int) error {
	p.mu.Lock()
	defer p.mu.Unlock()
	if p.closed {
		return nil
	}
	return windows.ResizePseudoConsole(p.hpc, windows.Coord{X: int16(cols), Y: int16(rows)})
}

func (p *conPty) Close() error {
	p.once.Do(func() {
		p.mu.Lock()
		if p.proc != 0 {
			_ = windows.TerminateProcess(p.proc, 1)
		}
		p.mu.Unlock()
		p.closeConsole() // ends the output pipe: the reader returns
		p.in.Close()
		p.out.Close()
	})
	return nil
}
