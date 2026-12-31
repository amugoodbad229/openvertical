//! What is on this computer: the agents with their sign-ins, and what it computes with (OS, CPU, GPU across NVIDIA/AMD/Intel/Apple, RAM).
//! The app looks for itself, because the service needs a minute to get ready on the first start and the opening screen must not wait for it.
//! The service asks the same questions for the browser version, in backend/hardware.py and backend/agents.py.

use std::ffi::OsString;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use crate::api::home;

#[derive(Clone)]
pub struct Agent {
    pub id: &'static str,
    pub label: &'static str,
    pub install: &'static str,
    /// What its own command line calls signing in. Pi and DeepSeek ask for it when they are opened.
    login: &'static [&'static str],
    pub state: State,
}

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum State { Checking, Ready, SignedOut, Missing }

impl Agent {
    pub fn ready(&self) -> bool {
        self.state == State::Ready
    }
    pub fn command(&self) -> String {
        [&[self.id], self.login].concat().join(" ")
    }
}

/// What this computer is and computes with, ready for the single-line summary and hover tooltips.
#[derive(Clone, Debug, PartialEq)]
pub struct Machine {
    pub os: String,
    pub os_full: String,
    pub cpu: String,
    pub cpu_full: String,
    pub gpu: String,
    pub gpu_full: String,
    pub gpu_found: bool,
    pub ram: String,
    pub ram_full: String,
}

#[derive(Clone, Debug, PartialEq)]
struct Gpu {
    vendor: &'static str,
    model: String,
    short: String,
    vram_gb: f64,
    discrete: bool,
    backend: &'static str,
}

/// Every agent the app can work with. Whether one is installed is known at once, whether it is signed in is not.
pub fn agents() -> Vec<Agent> {
    let all: [(_, _, _, &[&str]); 6] = [
        ("claude", "Claude Code", "https://code.claude.com/docs/en/setup", &["auth", "login"]),
        ("codex", "Codex", "https://developers.openai.com/codex/cli", &["login"]),
        ("opencode", "OpenCode", "https://opencode.ai/docs/", &["auth", "login"]),
        ("pi", "Pi", "https://pi.dev", &[]),
        ("agy", "Antigravity", "https://antigravity.google/cli", &["login"]),
        ("dsh", "DeepSeek", "https://github.com/deepseek-ai/deepseek-harness", &[]),
    ];
    all.map(|(id, label, install, login)| Agent { id, label, install, login, state: if find(id).is_some() { State::Checking } else { State::Missing } }).into()
}

/// Asks one agent whether it is signed in. Account details in its answer go nowhere.
pub fn state(id: &str) -> State {
    let Some(program) = find(id) else { return State::Missing };
    let ready = match id {
        "claude" => ask(&program, &["auth", "status", "--json"]).is_some_and(|(_, said)| claude_ready(&said)),
        "codex" => ask(&program, &["login", "status"]).is_some_and(|(fine, said)| fine && !denies(&said)),
        "agy" => ask(&program, &["models"]).is_some_and(|(fine, said)| fine && !denies(&said)),
        "pi" => saved(&[".pi/agent/auth.json"]) || key("_API_KEY"),
        "dsh" => saved(&[".dsh/.credentials.yaml", ".dsh/settings.yaml"]) || key("DEEPSEEK_API_KEY"),
        _ => true, // OpenCode has free models that need no sign-in
    };
    if ready { State::Ready } else { State::SignedOut }
}

fn claude_ready(said: &str) -> bool {
    said.find('{').and_then(|at| serde_json::Deserializer::from_str(&said[at..]).into_iter::<serde_json::Value>().next()?.ok()).is_some_and(|v| v["loggedIn"] == true)
}
fn denies(said: &str) -> bool {
    let said = said.to_lowercase();
    ["not logged in", "not signed in", "please log in", "please sign in"].iter().any(|no| said.contains(no))
}
/// Whether a sign-in was saved: more in the file than "{}".
fn saved(files: &[&str]) -> bool {
    files.iter().any(|f| std::fs::read_to_string(home().join(f)).is_ok_and(|s| s.trim().len() > 2))
}
fn key(ending: &str) -> bool {
    std::env::vars_os().any(|(k, v)| !v.is_empty() && k.to_string_lossy().ends_with(ending))
}

/// Opens the agent's own sign-in in a terminal window. False: the person has to run the command.
pub fn sign_in(agent: &Agent) -> Result<bool, String> {
    let program = find(agent.id).ok_or("That agent is not installed.")?;
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        clean(&program).args(agent.login).creation_flags(0x10).spawn().map_err(|e| e.to_string())?; // its own console
        Ok(true)
    }
    #[cfg(not(windows))]
    { let _ = program; Ok(false) }
}

fn arch_tag() -> &'static str {
    match std::env::consts::ARCH {
        "aarch64" => "arm64",
        "x86_64" => "x64",
        other => other,
    }
}

fn rounded_ram_gb(bytes: u64) -> u64 {
    if bytes == 0 {
        return 0;
    }
    let gib = bytes as f64 / 1_073_741_824.0;
    if gib - gib.floor() >= 0.125 { gib.ceil() as u64 } else { (gib.floor() as u64).max(1) }
}

fn format_vram(gb: f64) -> String {
    if gb <= 0.0 {
        return String::new();
    }
    if (gb - gb.round()).abs() < 0.15 || gb >= 2.0 {
        format!("{:.0} GB", gb)
    } else {
        format!("{gb:.1} GB")
    }
}

fn short_cpu(model: &str) -> String {
    let mut s = model.replace("(R)", "").replace("(TM)", "").replace("(tm)", "").replace("(r)", "");
    for cut in [" with ", " With ", " w/ ", " @ "] {
        if let Some(at) = s.find(cut) {
            s.truncate(at);
        }
    }
    let mut words: Vec<&str> = s.split_whitespace().collect();
    if words.len() >= 2 && words[1].eq_ignore_ascii_case("gen") && words[0].chars().next().is_some_and(|c| c.is_ascii_digit()) {
        words.drain(..2);
    }
    if words.first().is_some_and(|w| w.eq_ignore_ascii_case("amd") || w.eq_ignore_ascii_case("intel")) {
        words.remove(0);
    }
    if words.len() >= 2 && words[0].eq_ignore_ascii_case("core") && words[1].starts_with(['i', 'I']) && words[1].contains('-') {
        words.remove(0);
    }
    words.retain(|w| {
        let low = w.to_ascii_lowercase();
        !matches!(low.as_str(), "cpu" | "processor" | "mobile" | "desktop" | "apu") && !low.ends_with("-core")
    });
    let out = words.join(" ");
    if out.is_empty() { "CPU".into() } else { out }
}

fn strip_prefix_ci<'a>(text: &'a str, prefix: &str) -> Option<&'a str> {
    text.get(..prefix.len()).filter(|head| head.eq_ignore_ascii_case(prefix)).map(|_| text[prefix.len()..].trim_start())
}

fn short_gpu(name: &str) -> String {
    let mut s = name.replace("(R)", "").replace("(TM)", "").replace("(tm)", "").replace("(r)", "");
    let mut t = s.trim();
    for prefix in ["NVIDIA ", "GeForce ", "AMD "] {
        if let Some(rest) = strip_prefix_ci(t, prefix) {
            t = rest;
        }
    }
    if let Some(rest) = strip_prefix_ci(t, "Radeon ") {
        if rest.len() >= 2 && rest[..2].eq_ignore_ascii_case("rx") {
            t = rest;
        }
    }
    if let Some(rest) = strip_prefix_ci(t, "Intel ") {
        if ["arc", "iris", "uhd", "hd"].iter().any(|p| rest.to_ascii_lowercase().starts_with(p)) {
            t = rest;
        }
    }
    s = t.replace(" Laptop GPU", "");
    for suffix in [" Graphics", " Series"] {
        if let Some(head) = s.strip_suffix(suffix) {
            s = head.trim_end().to_owned();
        }
    }
    s.split_whitespace().collect::<Vec<_>>().join(" ")
}

fn vendor_from(text: &str) -> &'static str {
    let low = text.to_ascii_lowercase();
    if low.contains("nvidia") || low.contains("ven_10de") || low.contains("0x10de") || low.contains("rtx") || low.contains("gtx") || low.contains("quadro") {
        "nvidia"
    } else if low.contains("amd") || low.contains("radeon") || low.contains("ven_1002") || low.contains("0x1002") || low.contains("instinct") {
        "amd"
    } else if low.contains("apple") {
        "apple"
    } else if low.contains("intel") || low.contains("ven_8086") || low.contains("0x8086") {
        "intel"
    } else if low.contains("moore threads") || low.contains("ven_1ed5") || low.contains("0x1ed5") || low.contains("mtt s") {
        "moore"
    } else {
        "unknown"
    }
}

fn backend_for(vendor: &str) -> &'static str {
    if cfg!(target_os = "macos") {
        return match vendor { "apple" | "amd" | "intel" => "Metal", _ => "CPU" };
    }
    match vendor {
        "nvidia" => "Vulkan / CUDA",
        "amd" => if cfg!(target_os = "linux") { "Vulkan / HIP" } else { "Vulkan / OpenCL" },
        "intel" | "moore" => "Vulkan / OpenCL",
        _ => "CPU",
    }
}

fn is_virtual_gpu(name: &str) -> bool {
    let low = name.to_ascii_lowercase();
    ["microsoft basic", "virtual", "remote", "parsec", "citrix", "iddcx", "meta ", "mirror"].iter().any(|k| low.contains(k))
}

fn looks_discrete(name: &str, vram_gb: f64) -> bool {
    if vram_gb >= 2.0 {
        return true;
    }
    let low = name.to_ascii_lowercase();
    ["rtx", "gtx", "quadro", "tesla", "titan", "rx ", "radeon pro", "instinct", "arc ", "apple m"].iter().any(|k| low.contains(k))
}

fn parse_nvidia_smi(said: &str) -> Vec<Gpu> {
    let mut out = Vec::new();
    for line in said.lines() {
        let Some((name, memory)) = line.rsplit_once(',') else { continue };
        let Ok(mib) = memory.trim().parse::<f64>() else { continue };
        let model = name.trim().to_owned();
        out.push(Gpu {
            vendor: "nvidia",
            short: short_gpu(&model),
            model,
            vram_gb: (mib / 1024.0 * 10.0).round() / 10.0,
            discrete: true,
            backend: backend_for("nvidia"),
        });
    }
    out
}

fn pick_primary(gpus: &[Gpu]) -> Option<&Gpu> {
    let rank = |v: &str| match v { "nvidia" | "amd" | "apple" | "moore" => 3u8, "intel" => 2, _ => 1 };
    gpus.iter().max_by(|a, b| {
        a.discrete.cmp(&b.discrete)
            .then_with(|| a.vram_gb.total_cmp(&b.vram_gb))
            .then_with(|| rank(a.vendor).cmp(&rank(b.vendor)))
    })
}

#[cfg(windows)]
mod win {
    use super::*;
    use std::ffi::OsStr;
    use std::os::windows::ffi::OsStrExt;

    const HKEY_LOCAL_MACHINE: isize = -2147483646; // 0x80000002
    const KEY_READ: u32 = 0x20019;
    const REG_SZ: u32 = 1;
    const REG_BINARY: u32 = 3;
    const REG_DWORD: u32 = 4;
    const REG_QWORD: u32 = 11;

    #[repr(C)]
    struct MemoryStatusEx {
        length: u32,
        memory_load: u32,
        total_phys: u64,
        avail_phys: u64,
        total_page_file: u64,
        avail_page_file: u64,
        total_virtual: u64,
        avail_virtual: u64,
        avail_extended_virtual: u64,
    }

    #[repr(C)]
    struct SystemLogicalProcessorInfo {
        processor_mask: usize,
        relationship: u32,
        _pad: [u64; 2],
    }

    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn GlobalMemoryStatusEx(buf: *mut MemoryStatusEx) -> i32;
        fn GetLogicalProcessorInformation(buf: *mut SystemLogicalProcessorInfo, len: *mut u32) -> i32;
    }

    #[link(name = "advapi32")]
    unsafe extern "system" {
        fn RegOpenKeyExW(hkey: isize, sub: *const u16, opts: u32, sam: u32, out: *mut isize) -> i32;
        fn RegQueryValueExW(hkey: isize, name: *const u16, reserved: *mut u32, kind: *mut u32, data: *mut u8, len: *mut u32) -> i32;
        fn RegEnumKeyExW(hkey: isize, index: u32, name: *mut u16, len: *mut u32, reserved: *mut u32, class: *mut u16, class_len: *mut u32, ft: *mut u64) -> i32;
        fn RegCloseKey(hkey: isize) -> i32;
    }

    fn wide(s: &str) -> Vec<u16> {
        OsStr::new(s).encode_wide().chain(Some(0)).collect()
    }

    fn open_hklm(path: &str) -> Option<isize> {
        let mut h = 0isize;
        let w = wide(path);
        if unsafe { RegOpenKeyExW(HKEY_LOCAL_MACHINE, w.as_ptr(), 0, KEY_READ, &mut h) } == 0 { Some(h) } else { None }
    }

    fn read_str(hkey: isize, name: &str) -> Option<String> {
        let w = wide(name);
        let (mut kind, mut len) = (0u32, 0u32);
        if unsafe { RegQueryValueExW(hkey, w.as_ptr(), std::ptr::null_mut(), &mut kind, std::ptr::null_mut(), &mut len) } != 0 || kind != REG_SZ || len < 2 {
            return None;
        }
        let mut buf = vec![0u16; (len as usize + 1) / 2];
        if unsafe { RegQueryValueExW(hkey, w.as_ptr(), std::ptr::null_mut(), &mut kind, buf.as_mut_ptr() as *mut u8, &mut len) } != 0 {
            return None;
        }
        while buf.last() == Some(&0) { buf.pop(); }
        Some(String::from_utf16_lossy(&buf).trim().to_owned())
    }

    fn read_u64(hkey: isize, name: &str) -> Option<u64> {
        let w = wide(name);
        let (mut kind, mut len) = (0u32, 8u32);
        let mut buf = [0u8; 8];
        if unsafe { RegQueryValueExW(hkey, w.as_ptr(), std::ptr::null_mut(), &mut kind, buf.as_mut_ptr(), &mut len) } != 0 {
            return None;
        }
        match (kind, len) {
            (REG_QWORD, 8) | (REG_BINARY, 8) => Some(u64::from_le_bytes(buf)),
            (REG_DWORD, 4) | (REG_BINARY, 4) => Some(u32::from_le_bytes([buf[0], buf[1], buf[2], buf[3]]) as u64),
            _ => None,
        }
    }

    pub fn os_info() -> (String, String) {
        let arch = arch_tag();
        if let Some(h) = open_hklm(r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") {
            let product = read_str(h, "ProductName").unwrap_or_else(|| "Windows".into());
            let build: u32 = read_str(h, "CurrentBuildNumber").and_then(|s| s.parse().ok()).unwrap_or(0);
            let disp = read_str(h, "DisplayVersion").unwrap_or_default();
            unsafe { RegCloseKey(h); }
            let base = if build >= 22000 {
                "Windows 11".to_owned()
            } else {
                product.trim_start_matches("Microsoft ").split(" Home").next().unwrap_or("Windows").split(" Pro").next().unwrap_or("Windows").to_owned()
            };
            let full = if !disp.is_empty() && build > 0 {
                format!("{base} {disp} (Build {build}, {arch})")
            } else if build > 0 {
                format!("{base} (Build {build}, {arch})")
            } else {
                format!("{base} {arch}")
            };
            return (format!("{base} {arch}"), full);
        }
        (format!("Windows {arch}"), format!("Windows {arch}"))
    }

    pub fn cpu_model() -> String {
        if let Some(h) = open_hklm(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") {
            let name = read_str(h, "ProcessorNameString");
            unsafe { RegCloseKey(h); }
            if let Some(n) = name.filter(|s| !s.is_empty()) {
                return n;
            }
        }
        "Processor".into()
    }

    pub fn physical_cores() -> Option<usize> {
        let mut len = 0u32;
        unsafe { GetLogicalProcessorInformation(std::ptr::null_mut(), &mut len); }
        let stride = std::mem::size_of::<SystemLogicalProcessorInfo>();
        if len == 0 || (len as usize) % stride != 0 {
            return None;
        }
        let count = len as usize / stride;
        let mut buf: Vec<SystemLogicalProcessorInfo> = Vec::with_capacity(count);
        if unsafe { GetLogicalProcessorInformation(buf.as_mut_ptr(), &mut len) } == 0 {
            return None;
        }
        unsafe { buf.set_len(len as usize / stride); }
        let cores = buf.iter().filter(|info| info.relationship == 0).count();
        (cores > 0).then_some(cores)
    }

    pub fn ram_bytes() -> u64 {
        let mut stat = MemoryStatusEx {
            length: std::mem::size_of::<MemoryStatusEx>() as u32,
            memory_load: 0, total_phys: 0, avail_phys: 0, total_page_file: 0, avail_page_file: 0,
            total_virtual: 0, avail_virtual: 0, avail_extended_virtual: 0,
        };
        if unsafe { GlobalMemoryStatusEx(&mut stat) } != 0 { stat.total_phys } else { 0 }
    }

    pub fn registry_gpus() -> Vec<Gpu> {
        let base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}";
        let Some(root) = open_hklm(base) else { return Vec::new() };
        let mut out = Vec::new();
        for idx in 0..64u32 {
            let mut name_buf = [0u16; 64];
            let mut len = name_buf.len() as u32;
            let rc = unsafe { RegEnumKeyExW(root, idx, name_buf.as_mut_ptr(), &mut len, std::ptr::null_mut(), std::ptr::null_mut(), std::ptr::null_mut(), std::ptr::null_mut()) };
            if rc != 0 { break; }
            let sub = String::from_utf16_lossy(&name_buf[..len as usize]);
            if !sub.chars().all(|c| c.is_ascii_digit()) { continue; }
            let Some(hk) = open_hklm(&format!(r"{base}\{sub}")) else { continue };
            let desc = read_str(hk, "DriverDesc").unwrap_or_default();
            let match_id = read_str(hk, "MatchingDeviceId").unwrap_or_default();
            let vram_bytes = read_u64(hk, "HardwareInformation.qwMemorySize")
                .or_else(|| read_u64(hk, "HardwareInformation.MemorySize"))
                .unwrap_or(0);
            unsafe { RegCloseKey(hk); }
            if desc.is_empty() || is_virtual_gpu(&desc) { continue; }
            let vendor = vendor_from(&format!("{match_id} {desc}"));
            let vram_gb = (vram_bytes as f64 / 1_073_741_824.0 * 10.0).round() / 10.0;
            out.push(Gpu {
                vendor,
                short: short_gpu(&desc),
                discrete: looks_discrete(&desc, vram_gb),
                model: desc,
                vram_gb,
                backend: backend_for(vendor),
            });
        }
        unsafe { RegCloseKey(root); }
        out
    }
}

#[cfg(any(target_os = "linux", test))]
fn parse_os_release(text: &str, arch: &str) -> (String, String) {
    let mut name = String::new();
    let mut version = String::new();
    let mut pretty = String::new();
    for line in text.lines() {
        let Some((k, v)) = line.split_once('=') else { continue };
        let v = v.trim().trim_matches('"');
        match k.trim() {
            "NAME" => name = v.to_owned(),
            "VERSION_ID" => version = v.to_owned(),
            "PRETTY_NAME" => pretty = v.to_owned(),
            _ => {}
        }
    }
    let short_name = if !name.is_empty() && !version.is_empty() && !name.contains(&version) {
        format!("{name} {version}")
    } else if !pretty.is_empty() {
        pretty.clone()
    } else if !name.is_empty() {
        name
    } else {
        "Linux".into()
    };
    let full = if pretty.is_empty() { format!("{short_name} {arch}") } else { format!("{pretty} ({arch})") };
    (format!("{short_name} {arch}"), full)
}

fn detect_os() -> (String, String) {
    #[cfg(windows)]
    { win::os_info() }
    #[cfg(target_os = "macos")]
    {
        let arch = arch_tag();
        let ver = find("sw_vers").and_then(|p| ask(&p, &["-productVersion"])).map(|(_, s)| s.trim().to_owned()).unwrap_or_default();
        let major = ver.split('.').next().unwrap_or("");
        let short = if major.is_empty() { format!("macOS {arch}") } else { format!("macOS {major} {arch}") };
        let full = if ver.is_empty() { short.clone() } else { format!("macOS {ver} ({arch})") };
        (short, full)
    }
    #[cfg(target_os = "linux")]
    {
        let arch = arch_tag();
        std::fs::read_to_string("/etc/os-release").map_or_else(|_| (format!("Linux {arch}"), format!("Linux {arch}")), |s| parse_os_release(&s, arch))
    }
    #[cfg(not(any(windows, target_os = "macos", target_os = "linux")))]
    {
        let arch = arch_tag();
        (format!("{} {arch}", std::env::consts::OS), format!("{} {arch}", std::env::consts::OS))
    }
}

fn detect_cpu() -> (String, String) {
    let threads = std::thread::available_parallelism().map_or(1, |n| n.get());
    #[cfg(windows)]
    let (model, cores) = (win::cpu_model(), win::physical_cores().unwrap_or(threads));
    #[cfg(target_os = "macos")]
    let (model, cores) = {
        let model = find("sysctl").and_then(|p| ask(&p, &["-n", "machdep.cpu.brand_string"])).map(|(_, s)| s.trim().to_owned()).unwrap_or_else(|| "Apple Silicon".into());
        let cores = find("sysctl").and_then(|p| ask(&p, &["-n", "hw.physicalcpu"])).and_then(|(_, s)| s.trim().parse().ok()).unwrap_or(threads);
        (model, cores)
    };
    #[cfg(target_os = "linux")]
    let (model, cores) = {
        let info = std::fs::read_to_string("/proc/cpuinfo").unwrap_or_default();
        let model = info.lines()
            .find_map(|l| l.split_once(':').filter(|(k, _)| matches!(k.trim(), "model name" | "Model")).map(|(_, v)| v.trim().to_owned()))
            .unwrap_or_else(|| "Processor".into());
        let mut seen = std::collections::HashSet::new();
        let (mut phys, mut core) = (String::new(), String::new());
        for line in info.lines() {
            if let Some((k, v)) = line.split_once(':') {
                match k.trim() {
                    "physical id" => phys = v.trim().to_owned(),
                    "core id" => core = v.trim().to_owned(),
                    _ => {}
                }
            } else if line.trim().is_empty() && !core.is_empty() {
                seen.insert((phys.clone(), core.clone()));
                core.clear();
            }
        }
        if !core.is_empty() { seen.insert((phys, core)); }
        let cores = if seen.is_empty() { threads } else { seen.len() };
        (model, cores)
    };
    #[cfg(not(any(windows, target_os = "macos", target_os = "linux")))]
    let (model, cores) = ("Processor".to_owned(), threads);

    let short = short_cpu(&model);
    let count = if cores != threads { format!("{cores}c/{threads}t") } else { format!("{cores}c") };
    let full = format!("{model} — {cores} cores, {threads} threads");
    (format!("{short} {count}"), full)
}

fn detect_ram() -> (u64, String, String) {
    #[cfg(windows)]
    let bytes = win::ram_bytes();
    #[cfg(target_os = "macos")]
    let bytes = find("sysctl").and_then(|p| ask(&p, &["-n", "hw.memsize"])).and_then(|(_, s)| s.trim().parse::<u64>().ok()).unwrap_or(0);
    #[cfg(target_os = "linux")]
    let bytes = std::fs::read_to_string("/proc/meminfo").ok()
        .and_then(|s| s.lines().find(|l| l.starts_with("MemTotal:"))?.split_whitespace().nth(1)?.parse::<u64>().ok())
        .map_or(0, |kb| kb * 1024);
    #[cfg(not(any(windows, target_os = "macos", target_os = "linux")))]
    let bytes = 0u64;

    let gb = rounded_ram_gb(bytes);
    let gib = bytes as f64 / 1_073_741_824.0;
    if gb == 0 {
        (0, String::new(), String::new())
    } else {
        (gb, format!("{gb} GB RAM"), format!("{gb} GB RAM ({gib:.1} GiB usable)"))
    }
}

fn detect_gpus(ram_gb: u64) -> Vec<Gpu> {
    let mut found = find("nvidia-smi")
        .and_then(|smi| ask(&smi, &["--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]))
        .map(|(_, said)| parse_nvidia_smi(&said))
        .unwrap_or_default();
    let extra: Vec<Gpu>;
    #[cfg(windows)]
    { extra = win::registry_gpus(); }
    #[cfg(target_os = "macos")]
    {
        extra = {
            let mut list = Vec::new();
            if let Some((_, raw)) = find("system_profiler").and_then(|p| ask(&p, &["SPDisplaysDataType", "-json"])) {
                if let Ok(val) = serde_json::from_str::<serde_json::Value>(&raw) {
                    for item in val["SPDisplaysDataType"].as_array().into_iter().flatten() {
                        let model = item["sppci_model"].as_str().or(item["_name"].as_str()).unwrap_or("").trim().to_owned();
                        if model.is_empty() { continue; }
                        let vendor = vendor_from(&format!("{} {model}", item["spdisplays_vendor"].as_str().unwrap_or("")));
                        let vram_str = item["spdisplays_vram"].as_str().or(item["spdisplays_vram_shared"].as_str()).unwrap_or("");
                        let vram_gb = parse_vram_text(vram_str).unwrap_or(if vendor == "apple" { ram_gb as f64 } else { 0.0 });
                        list.push(Gpu {
                            vendor,
                            short: short_gpu(&model),
                            discrete: vendor == "apple" || looks_discrete(&model, vram_gb),
                            model,
                            vram_gb,
                            backend: backend_for(vendor),
                        });
                    }
                }
            }
            list
        };
    }
    #[cfg(target_os = "linux")]
    {
        let _ = ram_gb;
        let lspci = find("lspci").and_then(|p| ask(&p, &["-nn"])).map(|(_, s)| s).unwrap_or_default();
        let mut list = Vec::new();
        if let Ok(entries) = std::fs::read_dir("/sys/class/drm") {
            for entry in entries.flatten() {
                let name = entry.file_name().to_string_lossy().into_owned();
                if !name.starts_with("card") || name.contains('-') { continue; }
                let dev = entry.path().join("device");
                let Ok(vhex) = std::fs::read_to_string(dev.join("vendor")) else { continue };
                let vendor = vendor_from(&vhex);
                if vendor == "unknown" { continue; }
                let slot = std::fs::canonicalize(&dev).ok()
                    .and_then(|p| p.file_name().map(|n| n.to_string_lossy().trim_start_matches("0000:").to_owned()))
                    .unwrap_or_default();
                let model = if !slot.is_empty() {
                    lspci.lines().find(|l| l.to_ascii_lowercase().starts_with(&slot.to_ascii_lowercase()))
                        .and_then(|l| l.split_once(": ").map(|(_, rest)| rest.split(" [").next().unwrap_or(rest).trim().to_owned()))
                } else { None }.unwrap_or_else(|| format!("{} GPU", vendor.to_ascii_uppercase()));
                let vram_gb = std::fs::read_to_string(dev.join("mem_info_vram_total")).ok()
                    .and_then(|s| s.trim().parse::<u64>().ok())
                    .map_or(0.0, |b| (b as f64 / 1_073_741_824.0 * 10.0).round() / 10.0);
                list.push(Gpu {
                    vendor,
                    short: short_gpu(&model),
                    discrete: looks_discrete(&model, vram_gb),
                    model,
                    vram_gb,
                    backend: backend_for(vendor),
                });
            }
        }
        extra = list;
    }
    #[cfg(not(any(windows, target_os = "macos", target_os = "linux")))]
    { extra = Vec::new(); }
    let _ = ram_gb;
    let has_nvidia = found.iter().any(|g| g.vendor == "nvidia");
    for g in extra {
        if (g.vendor == "nvidia" && has_nvidia) || found.iter().any(|x| x.short.eq_ignore_ascii_case(&g.short)) {
            continue;
        }
        found.push(g);
    }
    found
}

#[cfg(any(target_os = "macos", test))]
fn parse_vram_text(text: &str) -> Option<f64> {
    let mut parts = text.split_whitespace();
    let n: f64 = parts.next()?.parse().ok()?;
    let unit = parts.next()?.to_ascii_uppercase();
    match unit.as_str() {
        "GB" => Some(n),
        "MB" => Some((n / 1024.0 * 10.0).round() / 10.0),
        _ => None,
    }
}

/// Instant machine info for the first frame (OS, CPU, RAM) before the GPU probe finishes.
pub fn machine_fast() -> Machine {
    let (os, os_full) = detect_os();
    let (cpu, cpu_full) = detect_cpu();
    let (_, ram, ram_full) = detect_ram();
    Machine {
        os, os_full, cpu, cpu_full,
        gpu: String::new(),
        gpu_full: "Detecting graphics card".into(),
        gpu_found: false,
        ram, ram_full,
    }
}

/// Complete machine info including primary GPU (NVIDIA, AMD, Intel or Apple Silicon).
pub fn machine() -> Machine {
    let (os, os_full) = detect_os();
    let (cpu, cpu_full) = detect_cpu();
    let (ram_gb, ram, ram_full) = detect_ram();
    let gpus = detect_gpus(ram_gb);
    let (gpu, gpu_full, gpu_found) = if let Some(g) = pick_primary(&gpus) {
        let vram = format_vram(g.vram_gb);
        let short = if vram.is_empty() { g.short.clone() } else { format!("{} {vram}", g.short) };
        let full = if vram.is_empty() {
            format!("{} ({})", g.model, g.backend)
        } else {
            format!("{} — {vram} ({})", g.model, g.backend)
        };
        (short, full, true)
    } else {
        ("CPU only".into(), "No dedicated GPU detected — runs on processor".into(), false)
    };
    Machine { os, os_full, cpu, cpu_full, gpu, gpu_full, gpu_found, ram, ram_full }
}

/// Where programs are looked for.
pub fn path() -> OsString {
    let path = std::env::var_os("PATH").unwrap_or_default();
    // An app opened from the desktop does not get the terminal's PATH, where uv and the agents usually live.
    #[cfg(unix)]
    let path = format!("{}:{}:/opt/homebrew/bin:/usr/local/bin", path.to_string_lossy(), home().join(".local/bin").display()).into();
    path
}

fn find(name: &str) -> Option<PathBuf> {
    let endings: &[&str] = if cfg!(windows) { &[".exe", ".cmd", ".bat"] } else { &[""] };
    std::env::split_paths(&path()).flat_map(|dir| endings.iter().map(move |e| dir.join(format!("{name}{e}")))).find(|p| p.is_file())
}

fn clean(program: &Path) -> Command {
    let mut command = Command::new(program);
    command.env("PATH", path());
    for name in ["VIRTUAL_ENV", "PYTHONPATH", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "PWD", "OLDPWD"] {
        command.env_remove(name);
    }
    command
}

/// Runs a short question and returns whether it went well and what was said. Nothing after 30 seconds.
fn ask(program: &Path, words: &[&str]) -> Option<(bool, String)> {
    let mut command = clean(program);
    command.args(words).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000); // no console window
    }
    let mut child = command.spawn().ok()?;
    let (out, err) = (child.stdout.take()?, child.stderr.take()?);
    let read = |mut from: Box<dyn Read + Send>| std::thread::spawn(move || { let mut said = Vec::new(); from.read_to_end(&mut said).ok(); String::from_utf8_lossy(&said).into_owned() });
    let (out, err) = (read(Box::new(out)), read(Box::new(err)));
    let since = Instant::now();
    loop {
        if let Some(status) = child.try_wait().ok()? {
            return Some((status.success(), out.join().ok()? + &err.join().ok()?));
        }
        if since.elapsed() > Duration::from_secs(30) {
            child.kill().ok();
            child.wait().ok();
            return None;
        }
        std::thread::sleep(Duration::from_millis(30));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sign_ins_are_read_from_what_the_agents_say() {
        for (said, ready) in [("{\"loggedIn\": true, \"email\": \"x\"}\n", true), ("note\n{\"loggedIn\":false}", false), ("{} later", false), ("", false)] {
            assert_eq!(claude_ready(said), ready, "{said}");
        }
        assert!(denies("Not logged in\n") && denies("Please sign in to continue") && !denies("Logged in using ChatGPT"));
    }

    #[test]
    fn hardware_names_are_shortened_across_vendors() {
        assert_eq!(short_cpu("AMD Ryzen 5 5600H with Radeon Graphics"), "Ryzen 5 5600H");
        assert_eq!(short_cpu("12th Gen Intel(R) Core(TM) i7-12700H"), "i7-12700H");
        assert_eq!(short_cpu("AMD Ryzen 9 7950X 16-Core Processor"), "Ryzen 9 7950X");
        assert_eq!(short_cpu("Apple M3 Max"), "Apple M3 Max");

        assert_eq!(short_gpu("NVIDIA GeForce RTX 3060 Laptop GPU"), "RTX 3060");
        assert_eq!(short_gpu("AMD Radeon(TM) RX 7900 XTX"), "RX 7900 XTX");
        assert_eq!(short_gpu("Intel(R) Arc(TM) A770 Graphics"), "Arc A770");
        assert_eq!(short_gpu("Apple M3 Max"), "Apple M3 Max");
    }

    #[test]
    fn primary_gpu_prefers_discrete_amd_or_nvidia_over_igpu() {
        let gpus = vec![
            Gpu { vendor: "amd", model: "AMD Radeon(TM) Graphics".into(), short: "Radeon".into(), vram_gb: 0.5, discrete: false, backend: "Vulkan / OpenCL" },
            Gpu { vendor: "nvidia", model: "NVIDIA GeForce RTX 3060 Laptop GPU".into(), short: "RTX 3060".into(), vram_gb: 6.0, discrete: true, backend: "Vulkan / CUDA" },
        ];
        assert_eq!(pick_primary(&gpus).unwrap().short, "RTX 3060");
        let amd_only = vec![
            Gpu { vendor: "amd", model: "AMD Radeon RX 7900 XTX".into(), short: "RX 7900 XTX".into(), vram_gb: 24.0, discrete: true, backend: "Vulkan / OpenCL" },
        ];
        assert_eq!(pick_primary(&amd_only).unwrap().short, "RX 7900 XTX");
        assert_eq!(parse_nvidia_smi("NVIDIA GeForce RTX 3060 Laptop GPU, 6144\n")[0].vram_gb, 6.0);
        assert!(parse_nvidia_smi("NVIDIA-SMI has failed").is_empty());
        assert_eq!(parse_vram_text("16 GB"), Some(16.0));
        assert_eq!(rounded_ram_gb(16_487_870_464), 16);
        assert_eq!(parse_os_release("NAME=\"Ubuntu\"\nVERSION_ID=\"24.04\"\nPRETTY_NAME=\"Ubuntu 24.04.1 LTS\"\n", "x64").0, "Ubuntu 24.04 x64");
    }

    #[test]
    fn a_missing_program_is_not_found() {
        assert!(find("no-such-agent-here").is_none());
        assert_eq!(state("no-such-agent-here"), State::Missing);
    }
}
