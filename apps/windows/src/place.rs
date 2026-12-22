//! Where the main window was: its place, its size and whether it filled the screen, kept from one opening to the next.
use serde_json::{json, Value};
use std::{fs, path::Path};
use tao::{dpi::{PhysicalPosition, PhysicalSize}, window::Window};

const LEAST: (u32, u32) = (360, 480);
/// A strip of the title bar must stay on a screen, or the window could not be moved back.
const GRIP: i32 = 80;

type Screen = (i32, i32, u32, u32);

fn on_a_screen(x: i32, y: i32, w: u32, screens: &[Screen]) -> bool {
    screens.iter().any(|&(sx, sy, sw, sh)| {
        let right = sx.saturating_add_unsigned(sw);
        let bottom = sy.saturating_add_unsigned(sh);
        x.saturating_add_unsigned(w) >= sx + GRIP && x <= right - GRIP && y >= sy - GRIP / 8 && y <= bottom - GRIP
    })
}

pub fn restore(window: &Window, file: &Path) {
    let v: Value = fs::read_to_string(file).ok().and_then(|t| serde_json::from_str(&t).ok()).unwrap_or_default();
    let int = |k: &str| v[k].as_i64().and_then(|n| i32::try_from(n).ok());
    if let (Some(x), Some(y), Some(w), Some(h)) = (int("x"), int("y"), int("w"), int("h")) {
        let (w, h) = (u32::try_from(w).unwrap_or(0).max(LEAST.0), u32::try_from(h).unwrap_or(0).max(LEAST.1));
        let screens: Vec<Screen> = window.available_monitors().map(|m| (m.position().x, m.position().y, m.size().width, m.size().height)).collect();
        if on_a_screen(x, y, w, &screens) {
            window.set_outer_position(PhysicalPosition::new(x, y));
            window.set_inner_size(PhysicalSize::new(w, h));
        }
    }
    if v["max"] == true {
        window.set_maximized(true);
    }
}

/// Called when the window closes. A maximized or minimized window keeps the place it had before.
pub fn save(window: &Window, file: &Path) {
    let mut v: Value = fs::read_to_string(file).ok().and_then(|t| serde_json::from_str(&t).ok()).filter(Value::is_object).unwrap_or_else(|| json!({}));
    if !window.is_minimized() {
        v["max"] = json!(window.is_maximized());
        if let (false, Ok(p)) = (window.is_maximized(), window.outer_position()) {
            let s = window.inner_size();
            (v["x"], v["y"], v["w"], v["h"]) = (json!(p.x), json!(p.y), json!(s.width), json!(s.height));
        }
    }
    let _ = fs::write(file, v.to_string());
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_window_whose_screen_is_gone_is_not_put_back_there() {
        let one: [Screen; 1] = [(0, 0, 1920, 1080)];
        assert!(on_a_screen(100, 100, 1100, &one) && on_a_screen(-8, -8, 1100, &one));
        for (x, y) in [(2500, 100), (100, 1070), (-1090, 100), (100, -500)] {
            assert!(!on_a_screen(x, y, 1100, &one), "{x},{y}");
        }
        assert!(on_a_screen(2500, 100, 1100, &[one[0], (1920, 0, 1920, 1080)]));
    }
}
