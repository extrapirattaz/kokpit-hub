//! The only `unsafe` of the program: sockets inherited from the launcher, the start of the Python child, what keeps the
//! memory of an Infinite conversation closed, and the system calls of the reader of a conversation (turn.rs).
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

// ---- turn.rs: one thread, one `poll`, one child it did not start itself (the program before it did) ------------------

pub fn adopt(fd: RawFd) -> io::Result<std::os::fd::OwnedFd> {
    owned(fd)
}

pub fn monotonic() -> f64 {
    let mut t = libc::timespec { tv_sec: 0, tv_nsec: 0 };
    // SAFETY: fills the struct given; this clock always exists. The same one as Python's time.monotonic().
    unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut t) };
    t.tv_sec as f64 + t.tv_nsec as f64 / 1e9
}

pub fn nonblocking(fd: &impl AsRawFd, on: bool) -> io::Result<()> {
    // SAFETY: flags of an open descriptor.
    let done = unsafe {
        let flags = libc::fcntl(fd.as_raw_fd(), libc::F_GETFL);
        flags >= 0 && libc::fcntl(fd.as_raw_fd(), libc::F_SETFL, if on { flags | libc::O_NONBLOCK } else { flags & !libc::O_NONBLOCK }) == 0
    };
    if done { Ok(()) } else { Err(io::Error::last_os_error()) }
}

/// Waits until one of these is ready, `ms` at most; which ones are (closed by the other end counts).
pub fn poll(what: &[(RawFd, bool)], ms: i32) -> Vec<bool> {
    let mut fds: Vec<libc::pollfd> = what.iter()
        .map(|(fd, write)| libc::pollfd { fd: *fd, events: if *write { libc::POLLOUT } else { libc::POLLIN }, revents: 0 }).collect();
    // SAFETY: as many entries as said.
    let n = unsafe { libc::poll(fds.as_mut_ptr(), fds.len() as libc::nfds_t, ms) };
    fds.iter().map(|f| n > 0 && f.revents != 0).collect()
}

/// The signals of a conversation, read instead of received: they are blocked (the launcher did it before this program
/// began), so none is lost nor kills it.
pub struct Signals(std::fs::File);

impl Signals {
    pub fn new(which: &[i32]) -> io::Result<Self> {
        // SAFETY: a set filled here, then a new descriptor owned by the file.
        unsafe {
            let mut set: libc::sigset_t = std::mem::zeroed();
            libc::sigemptyset(&mut set);
            which.iter().for_each(|s| { libc::sigaddset(&mut set, *s); });
            if libc::sigprocmask(libc::SIG_BLOCK, &set, std::ptr::null_mut()) < 0 {
                return Err(io::Error::last_os_error());
            }
            let fd = libc::signalfd(-1, &set, libc::SFD_CLOEXEC | libc::SFD_NONBLOCK);
            if fd < 0 { Err(io::Error::last_os_error()) } else { Ok(Self(std::fs::File::from_raw_fd(fd))) }
        }
    }

    pub fn fd(&self) -> RawFd {
        self.0.as_raw_fd()
    }

    pub fn next(&mut self) -> Option<i32> {
        let mut raw = [0u8; std::mem::size_of::<libc::signalfd_siginfo>()];
        self.0.read_exact(&mut raw).ok()?;
        Some(i32::from_ne_bytes([raw[0], raw[1], raw[2], raw[3]])) // ssi_signo
    }
}

/// How the child ended, None while it runs: its code, or minus the signal that killed it.
pub fn ended(pid: i32) -> Option<i32> {
    let mut status = 0;
    // SAFETY: fills the integer given.
    match unsafe { libc::waitpid(pid, &mut status, libc::WNOHANG) } {
        0 => None,
        p if p == pid && libc::WIFSIGNALED(status) => Some(-libc::WTERMSIG(status)),
        p if p == pid => Some(libc::WEXITSTATUS(status)),
        _ => Some(0), // not a child any more: its end was read already
    }
}

fn new_fd(fd: libc::c_long) -> Option<std::os::fd::OwnedFd> {
    // SAFETY: just made by the kernel for this call, owned by nobody else.
    RawFd::try_from(fd).ok().filter(|fd| *fd >= 0).map(|fd| unsafe { std::os::fd::OwnedFd::from_raw_fd(fd) })
}

/// Ready once the process ended (None: a kernel before 5.3).
pub fn pidfd(pid: i32) -> Option<std::os::fd::OwnedFd> {
    // SAFETY: plain system call.
    new_fd(unsafe { libc::syscall(libc::SYS_pidfd_open, pid, 0) })
}

/// Ready when a file of the folder is replaced or removed.
pub fn watch(dir: &std::path::Path) -> Option<std::os::fd::OwnedFd> {
    use std::os::unix::ffi::OsStrExt;
    let path = std::ffi::CString::new(dir.as_os_str().as_bytes()).ok()?;
    // SAFETY: plain system calls on a path that outlives them.
    let fd = new_fd(unsafe { libc::inotify_init1(libc::IN_NONBLOCK | libc::IN_CLOEXEC) }.into())?;
    let ok = unsafe { libc::inotify_add_watch(fd.as_raw_fd(), path.as_ptr(), libc::IN_MOVED_TO | libc::IN_DELETE) } >= 0;
    ok.then_some(fd)
}

/// Empties a descriptor of notices; how much was read, 0 when nothing is left.
pub fn drain(fd: &impl AsRawFd, into: &mut [u8]) -> usize {
    // SAFETY: as many bytes as the buffer has.
    usize::try_from(unsafe { libc::read(fd.as_raw_fd(), into.as_mut_ptr().cast(), into.len()) }).unwrap_or(0)
}

/// This process becomes `argv` + the number of a descriptor that holds `state`; `fds` go with it. Returns only if it failed.
pub fn turn_into(argv: &[String], state: &[u8], fds: &[RawFd]) -> io::Error {
    use std::io::{Seek, Write};
    // SAFETY: a name with its end; the descriptors are open ones of this process.
    let Some(mem) = new_fd(unsafe { libc::memfd_create(c"kokpit-turn".as_ptr(), 0) }.into()) else { return io::Error::last_os_error() };
    let mut mem = std::fs::File::from(mem);
    if let Err(e) = mem.write_all(state).and_then(|()| mem.rewind()) {
        return e;
    }
    fds.iter().for_each(|fd| { unsafe { libc::fcntl(*fd, libc::F_SETFD, 0) }; });
    let Some((program, args)) = argv.split_first() else { return io::ErrorKind::InvalidInput.into() };
    std::process::Command::new(program).args(args).arg(mem.as_raw_fd().to_string()).exec()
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
