//! System notifications for the Hub's page (op "notify" of features/notify/useNewsNotifier.ts): a balloon of the
//! app's icon in the notification area, which Windows shows as a toast (a banner: it is not kept in the notification
//! centre). The window's WebView2 refuses the web `Notification`, and a toast of its own would need an installed
//! app identity.
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::OnceLock;
use windows::core::PCWSTR;
use windows::Win32::Foundation::{HINSTANCE, HWND, LPARAM, LRESULT, WPARAM};
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::UI::Shell::{
    DefSubclassProc, SetWindowSubclass, Shell_NotifyIconW, NIF_ICON, NIF_INFO, NIF_MESSAGE, NIF_TIP, NIIF_USER, NIM_ADD,
    NIM_DELETE, NIM_MODIFY, NIN_BALLOONUSERCLICK, NOTIFYICONDATAW,
};
use windows::Win32::UI::WindowsAndMessaging::{LoadIconW, WM_APP, WM_LBUTTONUP};

/// What the icon sends to the window: a click on it or on one of its balloons.
const CALLBACK: u32 = WM_APP + 7;
static ON_CLICK: OnceLock<Box<dyn Fn() + Send + Sync>> = OnceLock::new();
static ADDED: AtomicBool = AtomicBool::new(false);

/// `text` into a fixed UTF-16 field, cut to fit (never half a character) and ended by a 0.
fn fill(field: &mut [u16], text: &str) {
    let mut units: Vec<u16> = text.encode_utf16().take(field.len() - 1).collect();
    if units.last().is_some_and(|u| (0xD800..0xDC00).contains(u)) {
        units.pop();
    }
    field[..units.len()].copy_from_slice(&units);
}

fn icon(hwnd: isize) -> NOTIFYICONDATAW {
    NOTIFYICONDATAW { cbSize: std::mem::size_of::<NOTIFYICONDATAW>() as u32, hWnd: HWND(hwnd as _), uID: 1, ..Default::default() }
}

unsafe extern "system" fn watch(hwnd: HWND, msg: u32, wparam: WPARAM, lparam: LPARAM, _: usize, _: usize) -> LRESULT {
    if msg == CALLBACK && matches!(lparam.0 as u32 & 0xFFFF, NIN_BALLOONUSERCLICK | WM_LBUTTONUP) {
        if let Some(f) = ON_CLICK.get() {
            f();
        }
    }
    unsafe { DefSubclassProc(hwnd, msg, wparam, lparam) }
}

/// `on_click` runs when the icon or one of its notifications is clicked (the window's messages, sent or posted).
pub fn listen(hwnd: isize, on_click: impl Fn() + Send + Sync + 'static) {
    let _ = ON_CLICK.set(Box::new(on_click));
    unsafe {
        let _ = SetWindowSubclass(HWND(hwnd as _), Some(watch), 1, 0);
    }
}

/// Shows `title` and `body`; the icon (`tip` on hover) appears with the first one and stays until `remove`.
pub fn show(hwnd: isize, tip: &str, title: &str, body: &str) {
    unsafe {
        if !ADDED.load(Ordering::Relaxed) {
            let mut d = icon(hwnd);
            d.uFlags = NIF_ICON | NIF_TIP | NIF_MESSAGE;
            d.uCallbackMessage = CALLBACK;
            // the .exe's own icon (resource 1, build.rs)
            d.hIcon = GetModuleHandleW(None).and_then(|m| LoadIconW(Some(HINSTANCE::from(m)), PCWSTR(1 as _))).unwrap_or_default();
            fill(&mut d.szTip, tip);
            ADDED.store(Shell_NotifyIconW(NIM_ADD, &d).as_bool(), Ordering::Relaxed);
        }
        let mut d = icon(hwnd);
        d.uFlags = NIF_INFO;
        d.dwInfoFlags = NIIF_USER;
        fill(&mut d.szInfoTitle, title);
        fill(&mut d.szInfo, if body.trim().is_empty() { " " } else { body }); // an empty text shows nothing
        let _ = Shell_NotifyIconW(NIM_MODIFY, &d);
    }
}

/// Takes the icon away (the window closes): it would stay in the notification area until hovered.
pub fn remove(hwnd: isize) {
    if ADDED.swap(false, Ordering::Relaxed) {
        unsafe {
            let _ = Shell_NotifyIconW(NIM_DELETE, &icon(hwnd));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::fill;

    #[test]
    fn a_long_text_is_cut_to_its_field_and_ended() {
        let mut f = [0u16; 5];
        fill(&mut f, "abcdefgh");
        assert_eq!(String::from_utf16_lossy(&f[..4]), "abcd");
        assert_eq!(f[4], 0);
        let mut g = [0u16; 4];
        fill(&mut g, "ab😀"); // the emoji needs 2 units, only 1 is left: it is dropped whole
        assert_eq!(&g, &[97, 98, 0, 0]);
    }
}
