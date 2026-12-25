//go:build !windows

package main

import "net"

// runGroup: harnesses are installed and run on Windows computers only (server/maxxing/devices/runs.py).
// shortcut: no check of who connects here, to write before another system runs harnesses.
type runGroup struct{}

func newRunGroup(int) (*runGroup, error) { return &runGroup{}, nil }

func (g *runGroup) has(net.Conn) bool { return g != nil }
