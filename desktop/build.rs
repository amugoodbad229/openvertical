//! Puts the icon in the Windows program, where Explorer and the taskbar read it.

fn main() {
    println!("cargo::rerun-if-changed=assets/icon.ico");
    #[cfg(windows)]
    if std::env::var("CARGO_CFG_TARGET_OS").is_ok_and(|os| os == "windows") {
        winresource::WindowsResource::new().set_icon_with_id("assets/icon.ico", "1").compile().unwrap();
    }
}
