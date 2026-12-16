// The icon of the .exe (Explorer, shortcuts): icon.ico, drawn by make_icon.py from the Android app's icon.
fn main() {
    println!("cargo:rerun-if-changed=icon.ico");
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows") {
        let mut res = winresource::WindowsResource::new();
        res.set_icon("icon.ico");
        res.compile().expect("the icon could not be put in the .exe");
    }
}
