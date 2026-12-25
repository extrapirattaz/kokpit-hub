//go:build windows

package main

import (
	"os"
	"os/exec"
	"strconv"
	"syscall"
	"time"

	"golang.org/x/sys/windows"
)

// killTree kills c and its children when its context ends (taskkill /T), without a console window of its own.
func killTree(c *exec.Cmd) {
	c.SysProcAttr = &syscall.SysProcAttr{HideWindow: true}
	c.Cancel = func() error {
		if c.Process == nil {
			return nil
		}
		k := exec.Command("taskkill", "/T", "/F", "/PID", strconv.Itoa(c.Process.Pid))
		k.SysProcAttr = &syscall.SysProcAttr{HideWindow: true}
		if err := k.Run(); err != nil {
			return c.Process.Kill()
		}
		return nil
	}
	c.WaitDelay = killGrace
}

// ownConsole gives c a console of its own, without a window: Ctrl+C pressed there reaches c and what it started only.
func ownConsole(c *exec.Cmd) {
	// a program that started this one with Ctrl+C ignored hands that down to c, which would never see it
	windows.NewLazySystemDLL("kernel32.dll").NewProc("SetConsoleCtrlHandler").Call(0, 0)
	c.SysProcAttr.CreationFlags |= windows.CREATE_NO_WINDOW
}

// interruptRun is Ctrl+C for c and what it started: only a program attached to that console can press it, so this one
// is started again for it (`harness-link ctrl-c PID`).
func interruptRun(c *exec.Cmd) {
	exe, err := os.Executable()
	if err != nil {
		return
	}
	k := exec.Command(exe, "ctrl-c", strconv.Itoa(c.Process.Pid))
	k.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: windows.CREATE_NO_WINDOW}
	_ = k.Run()
}

func pressCtrlC(pid int) error {
	k := windows.NewLazySystemDLL("kernel32.dll")
	k.NewProc("FreeConsole").Call()
	if ok, _, err := k.NewProc("AttachConsole").Call(uintptr(pid)); ok == 0 {
		return err
	}
	k.NewProc("SetConsoleCtrlHandler").Call(0, 1) // not for this program
	if err := windows.GenerateConsoleCtrlEvent(windows.CTRL_C_EVENT, 0); err != nil {
		return err
	}
	time.Sleep(100 * time.Millisecond) // it is handed over by a thread of the system: gone with this program otherwise
	return nil
}
