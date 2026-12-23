//! The only `unsafe` of the program: sockets inherited from the launcher, the start of the Python child, and what keeps
//! the memory of an Infinite conversation closed.
#![allow(unsafe_code)]

use std::alloc::{GlobalAlloc, Layout, System};
use std::io::{self, Read};
use std::os::fd::{AsRawFd, FromRawFd, RawFd};
use std::os::unix::process::CommandExt;
use std::sync::atomic::{AtomicBool, Ordering};

/// Takes over a descriptor this process inherited; refused when it is not an open one.
fn owned(fd: RawFd) -> io::Result<std::os::fd::OwnedFd> {
    // SAFETY: fcntl on any number is defined; it fails on a closed descriptor. CLOEXEC: the child must not get it.
    if fd < 3 || unsafe { libc::fcntl(fd, libc::F_SETFD, libc::FD_CLOEXEC) } < 0 {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, format!("descriptor {fd} is not open")));
    }
    // SAFETY: open (checked above), and named once in the launcher's spec: nothing else here owns it.
    Ok(unsafe { std::os::fd::OwnedFd::from_raw_fd(fd) })
}

pub fn listener(fd: RawFd) -> io::Result<std::net::TcpListener> {
    let l = std::net::TcpListener::from(owned(fd)?);
    l.local_addr()?; // a TCP socket, or an error
    l.set_nonblocking(true)?;
    Ok(l)
}

pub fn read_all(fd: RawFd) -> io::Result<Vec<u8>> {
    let mut out = Vec::new();
    std::fs::File::from(owned(fd)?).read_to_end(&mut out)?;
    Ok(out)
}

/// As many descriptors as the system allows (systemd gives 1024 at first: fewer than the connections accepted here).
/// Returns the limit before, for the child: `select` in what it starts does not go past 1024.
pub fn raise_files() -> io::Result<libc::rlimit> {
    let mut old = libc::rlimit { rlim_cur: 0, rlim_max: 0 };
    // SAFETY: both calls only read or write the struct given.
    unsafe {
        if libc::getrlimit(libc::RLIMIT_NOFILE, &mut old) < 0 {
            return Err(io::Error::last_os_error());
        }
        let new = libc::rlimit { rlim_cur: old.rlim_max.min(65_536).max(old.rlim_cur), rlim_max: old.rlim_max };
        if libc::setrlimit(libc::RLIMIT_NOFILE, &new) < 0 {
            return Err(io::Error::last_os_error());
        }
    }
    Ok(old)
}

/// The local time, as "20261223-141500".
pub fn stamp() -> String {
    // SAFETY: `time` takes a null pointer; localtime_r fills the struct given, or fails and leaves it zeroed.
    let t = unsafe {
        let now = libc::time(std::ptr::null_mut());
        let mut t: libc::tm = std::mem::zeroed();
        libc::localtime_r(&now, &mut t);
        t
    };
    format!("{:04}{:02}{:02}-{:02}{:02}{:02}", t.tm_year + 1900, t.tm_mon + 1, t.tm_mday, t.tm_hour, t.tm_min, t.tm_sec)
}

/// Every piece of memory is cleared as it is given back, once `wipe` was called: nothing said in an Infinite conversation
/// waits in a freed block. A block that grows is copied then cleared, never left behind by the system's realloc.
pub struct Memory;

static WIPE: AtomicBool = AtomicBool::new(false);

pub fn wipe() {
    WIPE.store(true, Ordering::Relaxed);
}

// SAFETY: the system's allocator, given the same layouts; what is cleared is still this program's until the call after.
unsafe impl GlobalAlloc for Memory {
    unsafe fn alloc(&self, l: Layout) -> *mut u8 {
        System.alloc(l)
    }

    unsafe fn dealloc(&self, p: *mut u8, l: Layout) {
        if WIPE.load(Ordering::Relaxed) {
            libc::explicit_bzero(p.cast(), l.size());
        }
        System.dealloc(p, l);
    }

    unsafe fn realloc(&self, p: *mut u8, l: Layout, size: usize) -> *mut u8 {
        if !WIPE.load(Ordering::Relaxed) {
            return System.realloc(p, l, size);
        }
        let new = System.alloc(Layout::from_size_align_unchecked(size, l.align()));
        if !new.is_null() {
            std::ptr::copy_nonoverlapping(p, new, l.size().min(size));
            self.dealloc(p, l);
        }
        new
    }
}

/// (no core dump nor debugger of the same account, all memory locked out of swap): what holds.
pub fn close_memory() -> (bool, bool) {
    let none = libc::rlimit { rlim_cur: 0, rlim_max: 0 };
    let mut lock = none;
    // SAFETY: plain system calls; the structs outlive them.
    unsafe {
        let core = libc::setrlimit(libc::RLIMIT_CORE, &none) == 0;
        let dump = libc::prctl(libc::PR_SET_DUMPABLE, 0, 0, 0, 0) == 0;
        // with a small limit, locking would make the next allocation fail
        let locked = libc::getrlimit(libc::RLIMIT_MEMLOCK, &mut lock) == 0
            && lock.rlim_max == libc::RLIM_INFINITY
            && libc::setrlimit(libc::RLIMIT_MEMLOCK, &lock) == 0
            && libc::mlockall(libc::MCL_CURRENT | libc::MCL_FUTURE) == 0;
        (core && dump, locked)
    }
}

/// The child keeps `socket` open under the same number, has the `files` limit, and is told to stop when this process dies, however it dies.
/// To be spawned from the main thread: Linux watches the thread that forked, not the process.
pub fn prepare_child(cmd: &mut std::process::Command, socket: &impl AsRawFd, files: libc::rlimit) {
    let fd = socket.as_raw_fd();
    let parent = std::process::id();
    // SAFETY: only async-signal-safe calls between fork and exec.
    unsafe {
        cmd.pre_exec(move || {
            if libc::fcntl(fd, libc::F_SETFD, 0) < 0
                || libc::setrlimit(libc::RLIMIT_NOFILE, &files) < 0
                || libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGTERM) < 0
            {
                return Err(io::Error::last_os_error());
            }
            if libc::getppid() as u32 != parent {
                return Err(io::Error::from_raw_os_error(libc::ESRCH)); // the parent died meanwhile
            }
            Ok(())
        });
    }
}

pub fn terminate(pid: u32) {
    if let Ok(pid) = i32::try_from(pid) {
        // SAFETY: a plain system call; `pid` is a child not waited for yet, so the number is still its own.
        unsafe { libc::kill(pid, libc::SIGTERM) };
    }
}
