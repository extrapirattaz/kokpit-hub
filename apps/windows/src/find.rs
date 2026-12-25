//! Looks for a Hub on the home network, so that nobody types an address: one question sent to every machine
//! (server/maxxing/kokpit_lan.py answers it, only when the Hub was installed with the network access).

use std::net::{IpAddr, Ipv4Addr, SocketAddr, ToSocketAddrs, UdpSocket};
use std::time::{Duration, Instant};

const ASK: &[u8] = b"KOKPIT?1";
const PORT: u16 = 8787;
const WAIT: Duration = Duration::from_millis(1500);

/// `{name, url}` of an answer. The address must be the one that answered: a machine cannot send us to another one.
fn read(answer: &[u8], from: IpAddr) -> Option<serde_json::Value> {
    let v: serde_json::Value = serde_json::from_slice(answer).ok()?;
    let (url, name) = (v["url"].as_str()?, v["name"].as_str()?);
    let host = crate::origin(url)?.split_once("://")?.1.rsplit_once(':')?.0.to_string();
    (v["kokpit"] == 1 && host == from.to_string() && name.len() <= 80).then(|| serde_json::json!({"name": name, "url": url}))
}

fn ask(from: Ipv4Addr, to: SocketAddr, wait: Duration) -> Vec<serde_json::Value> {
    let Ok(socket) = UdpSocket::bind((from, 0)) else { return vec![] };
    let ready = socket.set_broadcast(true).and_then(|_| socket.set_read_timeout(Some(Duration::from_millis(200))));
    if ready.is_err() || socket.send_to(ASK, to).is_err() {
        return vec![];
    }
    let (end, mut found, mut buffer) = (Instant::now() + wait, vec![], [0u8; 1024]);
    while Instant::now() < end {
        if let Ok((n, who)) = socket.recv_from(&mut buffer) {
            found.extend(read(&buffer[..n], who.ip()));
        }
    }
    found
}

/// The Hubs that answer, asked on each network of this computer at the same time (a broadcast leaves by one only).
pub fn hubs() -> Vec<serde_json::Value> {
    let name = std::env::var("COMPUTERNAME").unwrap_or_default();
    let mine: Vec<Ipv4Addr> = (name.as_str(), 0).to_socket_addrs().map(|a| a.filter_map(|a| match a.ip() {
        IpAddr::V4(ip) if ip.is_private() => Some(ip),
        _ => None,
    }).collect()).unwrap_or_default();
    let asked: Vec<_> = mine.into_iter().map(|ip| std::thread::spawn(move || ask(ip, (Ipv4Addr::BROADCAST, PORT).into(), WAIT))).collect();
    let mut found: Vec<serde_json::Value> = asked.into_iter().filter_map(|t| t.join().ok()).flatten().collect();
    found.dedup();
    found
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_hub_is_found_and_an_answer_for_another_address_is_not() {
        let hub = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let to = hub.local_addr().unwrap();
        std::thread::spawn(move || {
            let mut b = [0u8; 64];
            let (n, who) = hub.recv_from(&mut b).unwrap();
            assert_eq!(&b[..n], ASK);
            for url in ["http://127.0.0.1:8787", "http://192.168.1.66:8787", "https://evil.example"] {
                hub.send_to(serde_json::json!({"kokpit": 1, "name": "delta", "url": url}).to_string().as_bytes(), who).unwrap();
            }
            hub.send_to(b"noise", who).unwrap();
        });
        let found = ask(Ipv4Addr::LOCALHOST, to, Duration::from_millis(500));
        assert_eq!(found, vec![serde_json::json!({"name": "delta", "url": "http://127.0.0.1:8787"})]);
    }
}
