//go:build windows

package main

import (
	"encoding/binary"
	"errors"
	"net"
	"syscall"
	"unsafe"

	"golang.org/x/sys/windows"
)

// runGroup is a harness and everything it starts: a Windows job. It ends with this program, however it ends.
type runGroup struct{ job windows.Handle }

var (
	isProcessInJob      = windows.NewLazySystemDLL("kernel32.dll").NewProc("IsProcessInJob")
	getExtendedTCPTable = windows.NewLazySystemDLL("iphlpapi.dll").NewProc("GetExtendedTcpTable")
)

func newRunGroup(pid int) (*runGroup, error) {
	job, err := windows.CreateJobObject(nil, nil)
	if err != nil {
		return nil, err
	}
	info := windows.JOBOBJECT_EXTENDED_LIMIT_INFORMATION{}
	info.BasicLimitInformation.LimitFlags = windows.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
	_, err = windows.SetInformationJobObject(job, windows.JobObjectExtendedLimitInformation, uintptr(unsafe.Pointer(&info)), uint32(unsafe.Sizeof(info)))
	var p windows.Handle
	if err == nil {
		p, err = windows.OpenProcess(windows.PROCESS_SET_QUOTA|windows.PROCESS_TERMINATE, false, uint32(pid))
	}
	if err == nil {
		err = windows.AssignProcessToJobObject(job, p)
		windows.CloseHandle(p)
	}
	if err != nil {
		windows.CloseHandle(job)
		return nil, err
	}
	// shortcut: the handle stays open until this program ends (closing it would kill what the harness left running, a
	// development server for instance): one handle a run, close it once the job is empty if that ever counts
	return &runGroup{job}, nil
}

// has says whether the program at the other end of c, a connection on this computer, belongs to the group.
func (g *runGroup) has(c net.Conn) bool {
	if g == nil {
		return false
	}
	pid, err := ownerOf(c.RemoteAddr().(*net.TCPAddr), c.LocalAddr().(*net.TCPAddr))
	if err != nil {
		return false
	}
	p, err := windows.OpenProcess(windows.PROCESS_QUERY_LIMITED_INFORMATION, false, pid)
	if err != nil {
		return false
	}
	defer windows.CloseHandle(p)
	var in int32
	ok, _, _ := isProcessInJob.Call(uintptr(p), uintptr(g.job), uintptr(unsafe.Pointer(&in)))
	return ok != 0 && in != 0
}

// ownerOf is the process that holds the connection from -> to, in the system's table.
func ownerOf(from, to *net.TCPAddr) (uint32, error) {
	const (
		ownerPidAll = 5
		rowSize     = 24 // state, local address, local port, remote address, remote port, process: 4 bytes each
	)
	size := uint32(64 << 10)
	for range 8 { // the table grows between two calls
		b := make([]byte, size)
		r, _, _ := getExtendedTCPTable.Call(uintptr(unsafe.Pointer(&b[0])), uintptr(unsafe.Pointer(&size)), 0, windows.AF_INET, ownerPidAll, 0)
		if syscall.Errno(r) == windows.ERROR_INSUFFICIENT_BUFFER {
			size += 16 << 10
			continue
		}
		if r != 0 {
			return 0, syscall.Errno(r)
		}
		n := int(binary.LittleEndian.Uint32(b))
		for i := 0; i < n && 4+(i+1)*rowSize <= len(b); i++ {
			row := b[4+i*rowSize:]
			if binary.BigEndian.Uint16(row[8:]) == uint16(from.Port) && binary.BigEndian.Uint16(row[16:]) == uint16(to.Port) &&
				from.IP.Equal(net.IP(row[4:8])) && to.IP.Equal(net.IP(row[12:16])) {
				return binary.LittleEndian.Uint32(row[20:]), nil
			}
		}
		return 0, errors.New("connection not found")
	}
	return 0, windows.ERROR_INSUFFICIENT_BUFFER
}
