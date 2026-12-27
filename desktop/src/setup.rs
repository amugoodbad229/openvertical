//! Installing and removing the app. Removing takes along everything the app fetched for itself.

use std::path::Path;
use std::time::Duration;

use crate::api::home;

/// What the app and its service keep in `~/.openvertical`, without what is the person's own.
const FETCHED: [&str; 14] = ["service", "toolbox", "cache", "cleanup.sh", "studies", "uv-cache", "python", "tools", "tmp", "home", "inbox", "webview", "service.log", "desktop.json"];
/// The person's goals with their results, motions and robots, and the solvers their goals evolved.
const OWN: [&str; 3] = ["runs", "motions", "methods"];

/// Handles being started as an installer or uninstaller, and then does not return.
pub fn run_if_asked() {
    let asked = |flag: &str| std::env::args().any(|a| a == flag);
    if std::env::args().nth(1).as_deref() == Some("--uninstall") {
        uninstall(asked("--quiet"), asked("--purge"));
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let me = std::env::current_exe().unwrap_or_default();
        if std::env::args().count() == 1 && matches!(rune_update::win_install::read_overlay_from_path(&me), Ok(Some(_))) {
            // The setup file was double-clicked. It works in a second process, so that a failure can be shown.
            let done = std::process::Command::new(&me).args(["--install-windows", "--no-launch"]).creation_flags(0x0800_0000).output();
            let why = match &done {
                Ok(o) if o.status.success() => {
                    let app = rune_update::win_install::installed_root(&product()).map(|root| root.join("openvertical.exe"));
                    app.and_then(|app| std::process::Command::new(app).current_dir(home()).spawn().ok());
                    std::process::exit(0)
                }
                Ok(o) => String::from_utf8_lossy(&o.stderr).into_owned(),
                Err(e) => e.to_string(),
            };
            ask(&format!("OpenVertical could not be installed.\n\n{why}"), 0x10);
            std::process::exit(1);
        }
        if std::env::args().nth(1).as_deref() == Some("--uninstall-cleanup") {
            // The last step runs from a copy in the temp folder, which cannot delete itself: this waits for it to end.
            let line = format!("/c for /l %i in (1,1,60) do (del /q \"{0}\" 2>nul & if not exist \"{0}\" (exit 0) else ping -n 2 127.0.0.1 >nul)", me.display());
            std::process::Command::new("cmd").raw_arg(line).creation_flags(0x0800_0000).spawn().ok();
        }
        rune_update::win_install::run_if_asked_with_product(|| Some(product()), || None);
    }
}

#[cfg(windows)]
fn product() -> rune_update::win_install::ProductSpec {
    let mut product = rune_update::win_install::ProductSpec::new("OpenVertical", "com.openvertical.desktop", "openvertical.exe", env!("CARGO_PKG_VERSION"));
    product.scheme.clear();
    product
}

/// Compiled shaders, kept by the window toolkit outside the app's folder. Any other app sharing them builds them again.
fn shaders() -> Option<std::path::PathBuf> {
    let base: Option<std::path::PathBuf> = if cfg!(windows) {
        std::env::var_os("LOCALAPPDATA").map(Into::into)
    } else if cfg!(target_os = "macos") {
        Some(home().join("Library/Caches"))
    } else {
        Some(std::env::var_os("XDG_CACHE_HOME").filter(|v| !v.is_empty()).map_or_else(|| home().join(".cache"), Into::into))
    };
    base.map(|b| b.join("rune"))
}
fn clear_shaders() {
    if let Some(folder) = shaders() {
        std::fs::remove_dir_all(folder.join("pipeline-cache")).ok();
        std::fs::remove_dir(folder).ok();
    }
}

/// Deletes a folder. The tools are tens of thousands of small files, so several threads share them.
fn remove(folder: &Path) -> std::io::Result<()> {
    let inside = |p: &Path| p.read_dir().into_iter().flatten().flatten().filter(|e| e.file_type().is_ok_and(|t| t.is_dir())).map(|e| e.path()).collect::<Vec<_>>();
    let parts: Vec<_> = inside(folder).iter().flat_map(|p| inside(p)).flat_map(|p| { let deeper = inside(&p); if deeper.is_empty() { vec![p] } else { deeper } }).collect();
    let next = std::sync::atomic::AtomicUsize::new(0);
    std::thread::scope(|all| for _ in 0..8 {
        all.spawn(|| while let Some(part) = parts.get(next.fetch_add(1, std::sync::atomic::Ordering::Relaxed)) {
            std::fs::remove_dir_all(part).ok(); // what is left is met again below
        });
    });
    std::fs::remove_dir_all(folder)
}

/// Empties the app's folder. Goals and results stay unless `goals` is set. Returns what could not be removed.
fn clear(folder: &Path, goals: bool) -> Vec<String> {
    let mut left = Vec::new();
    for name in FETCHED.into_iter().chain(OWN.into_iter().filter(|_| goals)) {
        let path = folder.join(name);
        // A program that was just closed can hold its files for a moment longer.
        for wait in 0..20 {
            let gone = match std::fs::symlink_metadata(&path) {
                Err(_) => true,
                Ok(m) if m.is_dir() => remove(&path).is_ok(),
                Ok(_) => std::fs::remove_file(&path).is_ok(),
            };
            if gone {
                break;
            }
            if wait == 19 {
                left.push(path.display().to_string());
            }
            std::thread::sleep(Duration::from_millis(500));
        }
    }
    std::fs::remove_dir(folder).ok(); // only when nothing of the person's is left in it
    left
}

#[cfg(windows)]
fn uninstall(quiet: bool, mut goals: bool) {
    use rune_update::win_install::{close_running, installed_root, running_under};
    let folder = home().join(".openvertical");
    if !quiet && !goals && OWN.iter().any(|name| folder.join(name).read_dir().is_ok_and(|mut d| d.next().is_some())) {
        // Yes, No, Cancel, with No chosen: keeping is the answer that can be undone.
        goals = match ask(&format!("Also delete your goals, motions and evolved solvers?\n\nThey are in {}. Choose No to keep them.", folder.display()), 0x3 | 0x20 | 0x100) {
            6 => true,
            7 => false,
            _ => std::process::exit(1),
        };
    }
    if let Some(root) = installed_root(&product()) {
        close_running(&root, Duration::from_secs(10));
    }
    for process in running_under(&folder) {
        // The service goes with the agents it started, by process id.
        std::process::Command::new("taskkill").args(["/F", "/T", "/PID", &process.to_string()]).stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null()).status().ok();
    }
    let left = clear(&folder, goals);
    clear_shaders();
    if !quiet && !left.is_empty() {
        ask(&format!("Some files are still in use. Delete them after a restart:\n\n{}", left.join("\n")), 0x30);
    }
    if installed_root(&product()).is_none() {
        // Unpacked from the zip: Windows knows nothing about it, so the folder is all that is left.
        if !quiet {
            ask("Everything OpenVertical fetched is removed. Delete its folder to finish.", 0x40);
        }
        std::process::exit(0);
    }
}

#[cfg(windows)]
fn ask(words: &str, kind: u32) -> i32 {
    #[link(name = "user32")]
    unsafe extern "system" {
        fn MessageBoxW(window: *mut std::ffi::c_void, text: *const u16, title: *const u16, kind: u32) -> i32;
    }
    let wide = |s: &str| s.encode_utf16().chain([0]).collect::<Vec<u16>>();
    let (words, title) = (wide(words), wide("OpenVertical"));
    // SAFETY: both strings end in zero and outlive the call.
    unsafe { MessageBoxW(std::ptr::null_mut(), words.as_ptr(), title.as_ptr(), kind | 0x1_0000) }
}

#[cfg(unix)]
fn uninstall(_quiet: bool, goals: bool) {
    let folder = home().join(".openvertical");
    stop_watching();
    std::process::Command::new("pkill").args(["-TERM", "-f", &programs(&folder)]).status().ok();
    let live = std::io::IsTerminal::is_terminal(&std::io::stdout());
    let work = std::thread::spawn({
        let folder = folder.clone();
        move || {
            let left = clear(&folder, goals);
            clear_shaders();
            left
        }
    });
    // The "undoing" frames of CLI kit (MIT, Copyright (c) 2026 Ben Gordon).
    for frame in ["···◀", "··◀◀", "·◀◀·", "◀◀··", "◀···"].iter().cycle().take_while(|_| live && !work.is_finished()) {
        print!("\r  {frame} Removing what OpenVertical fetched");
        std::io::Write::flush(&mut std::io::stdout()).ok();
        std::thread::sleep(Duration::from_millis(100));
    }
    let left = work.join().unwrap_or_default();
    let mark = |mark: &str, color: u8| if live { format!("\r\x1b[K  \x1b[38;5;{color}m{mark}\x1b[39m    ") } else { String::new() };
    println!("{}Everything OpenVertical fetched is removed.", mark("✔", 114));
    if folder.exists() {
        println!("{}Your goals, motions and evolved solvers are kept in {}. Add --purge to delete them too.", mark("✔", 114), folder.display());
    }
    println!("{}Now remove the app itself: sudo apt remove openvertical, or delete it.", mark("○", 180));
    for path in &left {
        eprintln!("{}Still in use: {path}", mark("✘", 210));
    }
    std::process::exit(i32::from(!left.is_empty()));
}

/// Matches what runs out of the app's own folder, and not a person's script that lies in `runs`.
#[cfg(unix)]
fn programs(folder: &Path) -> String {
    let plain: String = folder.to_string_lossy().chars().map(|c| if c.is_alphanumeric() || "/_-".contains(c) { c } else { '.' }).collect();
    format!("^{plain}/(service|toolbox|python|tools)/")
}

// Windows runs our uninstaller. macOS and most Linux packages only take the program away, so there the system is asked
// to watch it: once it is gone and stays gone, `cleanup.sh` removes the rest and then itself.

#[cfg(unix)]
fn quoted(text: &str) -> String {
    format!("'{}'", text.replace('\'', "'\\''"))
}

#[cfg(unix)]
const WATCHER: &str = "openvertical-cleanup";

/// Where the system finds the watcher.
#[cfg(unix)]
fn watcher() -> Vec<std::path::PathBuf> {
    if cfg!(target_os = "macos") {
        return vec![home().join("Library/LaunchAgents/com.openvertical.desktop.cleanup.plist")];
    }
    let units = std::env::var_os("XDG_CONFIG_HOME").filter(|v| !v.is_empty()).map_or_else(|| home().join(".config"), Into::into).join("systemd/user");
    [format!("{WATCHER}.path"), format!("{WATCHER}.service"), format!("default.target.wants/{WATCHER}.path"), format!("default.target.wants/{WATCHER}.service")].map(|name| units.join(name)).into()
}

/// What is left to do when the app has been deleted. An update takes it away for a moment, and one that
/// was moved writes a new script when it starts, so this looks twice.
#[cfg(unix)]
fn script(app: &Path, folder: &Path, shaders: &Path, wait: u32) -> String {
    let q = |p: &Path| quoted(&p.to_string_lossy());
    let fetched: String = FETCHED.iter().map(|name| format!(" {}", q(&folder.join(name)))).collect();
    let watcher: String = watcher().iter().map(|p| format!(" {}", q(p))).collect();
    let mark = format!("# {}", app.to_string_lossy());
    let (app, own) = (q(app), quoted(&programs(folder)));
    // On macOS this comes last, because it ends the script as well.
    let end = if cfg!(target_os = "macos") { "launchctl remove com.openvertical.desktop.cleanup".to_owned() } else { format!("systemctl --user stop {WATCHER}.path\nsystemctl --user daemon-reload") };
    format!("#!/bin/sh\n{mark}\n# Written by OpenVertical. Removes what it fetched after the app itself was deleted. Goals and results stay.\n\
        [ -e {app} ] && exit 0\nsleep {wait}\n[ -e {app} ] && exit 0\ngrep -qxF {} {} || exit 0\n\
        pkill -TERM -f {own}\nsleep 2\npkill -KILL -f {own}\n\
        rm -rf{fetched} {}\nrmdir {} {} 2>/dev/null\nrm -f{watcher}\n{end}\nexit 0\n",
        quoted(&mark), q(&folder.join("cleanup.sh")), q(&shaders.join("pipeline-cache")), q(shaders), q(folder))
}

/// Asks the system to clean up once this app is deleted. Only for the packaged app, and written anew at every start, in case it moved.
#[cfg(unix)]
pub fn watch_for_removal() {
    let Some(app) = crate::api::packaged() else { return };
    let folder = home().join(".openvertical");
    let Some(shaders) = shaders() else { return };
    let file = folder.join("cleanup.sh");
    let script_text = script(&app, &folder, &shaders, 60);
    let paths = watcher();
    let units = if cfg!(target_os = "macos") {
        let plain = |p: &Path| p.to_string_lossy().replace('&', "&amp;").replace('<', "&lt;");
        vec![format!("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n\
            <plist version=\"1.0\"><dict><key>Label</key><string>com.openvertical.desktop.cleanup</string><key>ProgramArguments</key><array><string>/bin/sh</string><string>{}</string></array>\
            <key>WatchPaths</key><array><string>{}</string></array><key>RunAtLoad</key><true/></dict></plist>\n", plain(&file), plain(&app))]
    } else {
        // `%` starts a placeholder in a unit file.
        let plain = |p: &Path| p.to_string_lossy().replace('%', "%%");
        vec![format!("[Unit]\nDescription=Notices when OpenVertical is deleted\n\n[Path]\nPathChanged={}\n\n[Install]\nWantedBy=default.target\n", plain(&app)),
            format!("[Unit]\nDescription=Removes what OpenVertical fetched, once the app is deleted\n\n[Service]\nType=exec\nExecStart=/bin/sh \"{}\"\n\n[Install]\nWantedBy=default.target\n", plain(&file))]
    };
    let same = |path: &Path, text: &str| std::fs::read_to_string(path).is_ok_and(|old| old == text);
    let run = |program: &str, words: &[&str]| std::process::Command::new(program).args(words).stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null()).status().ok();
    if same(&file, &script_text) && paths.iter().zip(&units).all(|(path, text)| same(path, text)) {
        if !cfg!(target_os = "macos") {
            run("systemctl", &["--user", "start", &format!("{WATCHER}.path")]); // the start that wrote them may have been cut short
        }
        return;
    }
    // Put in place whole: the old script may be running.
    let write = |path: &Path, text: &str| {
        let new = path.with_extension("new");
        path.parent().map_or(Ok(()), std::fs::create_dir_all).and_then(|()| std::fs::write(&new, text)).and_then(|()| std::fs::rename(&new, path))
    };
    if write(&file, &script_text).is_err() || paths.iter().zip(&units).any(|(path, text)| write(path, text).is_err()) {
        return; // `openvertical --uninstall` still does it
    }
    if cfg!(target_os = "macos") {
        let plist = paths[0].to_string_lossy();
        run("launchctl", &["unload", &plist]);
        run("launchctl", &["load", &plist]);
    } else {
        run("systemctl", &["--user", "daemon-reload"]);
        run("systemctl", &["--user", "enable", &format!("{WATCHER}.service"), &format!("{WATCHER}.path")]);
        run("systemctl", &["--user", "restart", &format!("{WATCHER}.path")]);
    }
}

/// Takes the watcher away again, for the uninstaller that is asked for by name.
#[cfg(unix)]
fn stop_watching() {
    let paths = watcher();
    if !paths.iter().any(|p| p.exists()) {
        return;
    }
    let run = |program: &str, words: &[&str]| std::process::Command::new(program).args(words).stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null()).status().ok();
    if cfg!(target_os = "macos") {
        run("launchctl", &["unload", &paths[0].to_string_lossy()]);
    } else {
        run("systemctl", &["--user", "stop", &format!("{WATCHER}.path")]);
    }
    for path in &paths {
        std::fs::remove_file(path).ok();
    }
    if !cfg!(target_os = "macos") {
        run("systemctl", &["--user", "daemon-reload"]);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(unix)]
    #[test]
    fn a_deleted_app_takes_its_tools_along_but_not_the_goals() {
        let root = std::env::temp_dir().join(format!("openvertical it's-{}", std::process::id()));
        let (app, folder, shaders) = (root.join("app"), root.join(".openvertical"), root.join("rune"));
        for name in ["runs/a", "toolbox/kelvin", "service/x"] { std::fs::create_dir_all(folder.join(name)).unwrap(); }
        std::fs::create_dir_all(shaders.join("pipeline-cache")).unwrap();
        std::fs::write(&app, "").unwrap();
        // Without the lines that reach the real computer.
        let text: String = script(&app, &folder, &shaders, 0).lines().filter(|l| !l.starts_with("rm -f ") && !l.contains("ctl ")).map(|l| format!("{l}\n")).collect();
        let run = || assert!(std::process::Command::new("sh").args(["-c", &text]).status().unwrap().success());
        let here = |app: &Path| std::fs::write(folder.join("cleanup.sh"), script(app, &folder, &shaders, 0)).unwrap();
        here(&app);
        run();
        assert!(folder.join("toolbox/kelvin").exists()); // the app is still there
        std::fs::remove_file(&app).unwrap();
        here(&root.join("moved"));
        run();
        assert!(folder.join("toolbox/kelvin").exists()); // it was started from another place since
        here(&app);
        run();
        assert_eq!(folder.read_dir().unwrap().map(|e| e.unwrap().file_name()).collect::<Vec<_>>(), ["runs"]);
        assert!(!shaders.exists());
        std::fs::remove_dir_all(&root).unwrap();
    }

    #[test]
    fn goals_are_kept_unless_asked() {
        let folder = std::env::temp_dir().join(format!("openvertical-setup-{}", std::process::id()));
        let fill = || for name in ["runs/a", "methods/b", "service/x/deep/er/still", "python/y"] { std::fs::create_dir_all(folder.join(name)).unwrap() };
        fill();
        std::fs::write(folder.join("desktop.json"), "{}").unwrap();
        assert!(clear(&folder, false).is_empty());
        let mut kept: Vec<_> = folder.read_dir().unwrap().map(|e| e.unwrap().file_name()).collect();
        kept.sort();
        assert_eq!(kept, ["methods", "runs"]);
        fill();
        std::fs::write(folder.join("mine.txt"), "x").unwrap();
        assert!(clear(&folder, true).is_empty());
        assert_eq!(folder.read_dir().unwrap().count(), 1); // a file the app does not know is never touched
        std::fs::remove_dir_all(&folder).unwrap();
    }
}
