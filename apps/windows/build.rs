// The icon of the .exe (Explorer, shortcuts): icon.ico, drawn by make_icon.py from the Android app's icon.
// Harness Link (link/build.sh) goes inside the owner edition (src/harness.rs): a release cannot be made without it.
const LINK: &str = "../../link/dist/harness-link-windows-amd64.exe";

fn main() {
    println!("cargo:rerun-if-changed={LINK}");
    let member = std::env::var_os("CARGO_FEATURE_MEMBER").is_some();
    let link = if member { Vec::new() } else { std::fs::read(LINK).unwrap_or_default() };
    assert!(member || !link.is_empty() || std::env::var("PROFILE").as_deref() != Ok("release"), "{LINK} is missing: run link/build.sh first");
    std::fs::write(std::path::Path::new(&std::env::var("OUT_DIR").unwrap()).join("harness-link.exe"), link).unwrap();
    println!("cargo:rerun-if-changed=icon.ico");
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows") {
        let mut res = winresource::WindowsResource::new();
        res.set_icon("icon.ico");
        res.compile().expect("the icon could not be put in the .exe");
    }
}
