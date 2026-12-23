//! Live updates: `/api/stream` for every open page, from the one feed Python sends; and how many streams may be open.

use std::collections::{BTreeSet, HashMap};
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::Duration;

use bytes::Bytes;
use tokio::sync::{mpsc, watch, Notify};

use crate::auth::{Auth, Checker};

const PING: Duration = Duration::from_secs(15);
// as streamcap.py
const PER_SIGNIN: usize = 24;
const TOTAL: usize = 96;

fn lock<T>(m: &Mutex<T>) -> MutexGuard<'_, T> {
    m.lock().unwrap_or_else(|e| e.into_inner())
}

#[derive(Default)]
struct Page {
    topics: Mutex<BTreeSet<String>>, // merged while the page is slow: never more than there are topics
    closed: Mutex<bool>,
    wake: Notify,
}

pub struct Live {
    pages: Mutex<Vec<Arc<Page>>>,
    slots: Mutex<HashMap<String, usize>>,
    /// Pages open now, for Python (`bus.browser_count`).
    pub count: watch::Sender<usize>,
}

/// One open stream of a sign-in, given back when dropped.
pub struct Slot {
    live: Arc<Live>,
    key: String,
}

impl Drop for Slot {
    fn drop(&mut self) {
        let mut slots = lock(&self.live.slots);
        if let Some(n) = slots.get_mut(&self.key) {
            *n -= 1;
            if *n == 0 {
                slots.remove(&self.key);
            }
        }
    }
}

struct Open(Arc<Live>, Arc<Page>);

impl Drop for Open {
    fn drop(&mut self) {
        let mut pages = lock(&self.0.pages);
        pages.retain(|p| !Arc::ptr_eq(p, &self.1));
        self.0.count.send_replace(pages.len());
    }
}

impl Live {
    pub fn new() -> Arc<Self> {
        Arc::new(Self { pages: Mutex::default(), slots: Mutex::default(), count: watch::Sender::new(0) })
    }

    pub fn slot(self: &Arc<Self>, key: String) -> Option<Slot> {
        let mut slots = lock(&self.slots);
        if slots.values().sum::<usize>() >= TOTAL || slots.get(&key).is_some_and(|n| *n >= PER_SIGNIN) {
            return None;
        }
        *slots.entry(key.clone()).or_default() += 1;
        Some(Slot { live: self.clone(), key })
    }

    pub fn publish(&self, topics: &[String]) {
        for p in lock(&self.pages).iter() {
            lock(&p.topics).extend(topics.iter().cloned());
            p.wake.notify_one();
        }
    }

    /// Python went away: what changed meanwhile is unknown, every page connects again and reads everything.
    pub fn close_all(&self) {
        for p in lock(&self.pages).iter() {
            *lock(&p.closed) = true;
            p.wake.notify_one();
        }
    }

    /// The frames of one page. The sign-in is checked again before each of them.
    pub fn open(self: &Arc<Self>, auth: Arc<Checker>, cookie: String, slot: Slot) -> mpsc::Receiver<Bytes> {
        let page = Arc::new(Page::default());
        {
            let mut pages = lock(&self.pages);
            pages.push(page.clone());
            self.count.send_replace(pages.len());
        }
        let open = Open(self.clone(), page);
        let (tx, rx) = mpsc::channel(4);
        tokio::spawn(async move {
            let _slot = slot;
            let mut frame = Bytes::from_static(b"retry: 3000\n\n");
            loop {
                if tx.send(frame).await.is_err() {
                    return;
                }
                tokio::select! {
                    _ = open.1.wake.notified() => {}
                    _ = tokio::time::sleep(PING) => {}
                    _ = tx.closed() => return,
                }
                if *lock(&open.1.closed) || auth.check(Some(&cookie)) != Auth::Yes {
                    return;
                }
                let topics = std::mem::take(&mut *lock(&open.1.topics));
                frame = if topics.is_empty() {
                    Bytes::from_static(b": ping\n\n")
                } else {
                    format!("event: invalidate\ndata: {}\n\n", serde_json::json!({ "topics": topics })).into()
                };
            }
        });
        rx
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_sign_in_and_the_server_have_a_limit_and_a_closed_stream_gives_its_place_back() {
        let live = Live::new();
        let mut held: Vec<_> = (0..PER_SIGNIN).map(|_| live.slot("a".into()).unwrap()).collect();
        assert!(live.slot("a".into()).is_none());
        held.pop();
        held.push(live.slot("a".into()).unwrap());
        for i in 0..(TOTAL - PER_SIGNIN) {
            held.push(live.slot(format!("s{i}")).unwrap());
        }
        assert!(live.slot("new".into()).is_none());
        drop(held);
        assert!(lock(&live.slots).is_empty());
    }
}
