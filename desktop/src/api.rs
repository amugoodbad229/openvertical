//! The local engineering service: what it returns, how the app talks to it, and starting it when it is not running.

use std::fs::File;
use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Mutex, OnceLock};
use std::time::Duration;

use rune_http::{Client, ClientConfig, Method, ProxyConfig, Request};
use serde::{Deserialize, Serialize};
use serde::de::DeserializeOwned;
use serde_json::{Map, Value};

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq, Hash)]
#[serde(rename_all = "lowercase")]
pub enum Stage {
    Design,
    Simulate,
    Verify,
    Audit,
}

impl Stage {
    pub const ALL: [Stage; 4] = [Stage::Design, Stage::Simulate, Stage::Verify, Stage::Audit];

    pub fn label(self) -> &'static str {
        ["Design", "Simulate", "Verify", "Audit"][self as usize]
    }
    pub fn doing(self) -> &'static str {
        ["Designing", "Simulating", "Verifying", "Auditing"][self as usize]
    }
    pub fn does(self) -> &'static str {
        ["Geometry and sizing", "Physics and loads", "Results against limits", "Independent review"]
            [self as usize]
    }
    pub fn named(name: &str) -> Option<Stage> {
        Stage::ALL.into_iter().find(|s| s.label().eq_ignore_ascii_case(name))
    }
}

/// One measured or audited line. Agents write these files, so every field is optional and loosely typed.
#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct Row {
    pub name: Value,
    pub text: Value,
    pub measured: Value,
    pub limit: Value,
    pub unit: Value,
    pub pass: Value,
    pub reason: Value,
    pub status: Value,
    /// Which requirement it is about, and which simulation it comes from.
    pub requirement: Value,
    pub step: Value,
}

#[derive(Clone, Copy, PartialEq)]
pub enum Outcome {
    Failed,
    Untested,
    Passed,
}

impl Row {
    pub fn outcome(&self) -> Outcome {
        match &self.pass {
            Value::Bool(true) => Outcome::Passed,
            Value::Null => Outcome::Untested,
            _ => Outcome::Failed,
        }
    }
    /// "Tip deflection: 2.1 mm, needs <= 1.5"
    pub fn why(&self) -> String {
        let limit = show(&self.limit);
        if limit.is_empty() {
            return show(&self.name);
        }
        format!("{}: {}, needs {limit}", show(&self.name), self.value())
    }
    pub fn value(&self) -> String {
        format!("{} {}", show(&self.measured), show(&self.unit)).trim().to_owned()
    }
}

/// A value as people read it: numbers to four significant digits, nothing for null.
pub fn show(value: &Value) -> String {
    match value {
        Value::Null => String::new(),
        Value::String(s) => s.clone(),
        Value::Number(n) => n.as_f64().map_or_else(|| n.to_string(), number),
        other => other.to_string(),
    }
}

pub fn number(v: f64) -> String {
    if v == 0.0 || !v.is_finite() {
        return if v == 0.0 { "0".into() } else { "none".into() };
    }
    let size = v.abs().log10().floor() as i32;
    if !(-4..9).contains(&size) {
        return format!("{v:.3e}");
    }
    let text = format!("{v:.*}", (3 - size).max(0) as usize);
    if text.contains('.') { text.trim_end_matches('0').trim_end_matches('.').to_owned() } else { text }
}

#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct Attempt {
    pub stage: Option<Stage>,
    pub attempt: u32,
    pub status: String,
    pub phase: String,
    pub at: String,
    pub ended: Option<String>,
    pub worked: bool,
    pub rows: Vec<Row>,
    /// The simulations of this attempt, each running on its own.
    pub parts: Vec<Part>,
    pub changed: Map<String, Value>,
    pub moved: Vec<String>,
    pub sent_to: std::collections::BTreeMap<String, Vec<Row>>,
    pub search: Option<Search>,
}

/// Many sizes simulated at once, and the one that was built.
#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct Search {
    /// Each size with its lowest and highest value.
    pub vary: Map<String, Value>,
    pub aim: Option<Aim>,
    pub designs: Vec<Try>,
    pub best: Option<u32>,
}
#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct Aim {
    pub name: String,
    pub want: String,
}
#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct Try {
    pub id: u32,
    pub params: Map<String, Value>,
    pub status: String,
    pub at: String,
    pub ended: Option<String>,
    pub results: Map<String, Value>,
    /// The simulations that left a picture.
    pub fields: Vec<String>,
}
/// What a script works with, and which numbers of the design it reads.
#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct Wiring {
    pub tool: String,
    pub uses: Vec<String>,
    /// Solvers from the goal's own evolve folder.
    pub evolved: Vec<String>,
}

/// A solver that improves itself against a fixed reference, trial by trial.
#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct Evolved {
    pub name: String,
    pub what: String,
    pub source: String,
    pub target: String,
    pub error: String,
    pub control: String,
    pub passed: bool,
    pub best: Option<u32>,
    pub rounds: Vec<Round>,
}
#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct Round {
    pub n: u32,
    pub why: String,
    pub error: String,
    pub control: String,
    pub passed: bool,
    pub better: bool,
    pub note: String,
}

#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct Part {
    pub step: String,
    pub title: String,
    pub status: String,
    pub at: String,
    pub ended: Option<String>,
}

/// One way of building it, when several are tried side by side.
#[derive(Clone, Default, PartialEq, Deserialize)]
#[serde(default)]
pub struct Concept {
    pub name: String,
    pub idea: String,
}

impl Attempt {
    pub fn is(&self, stage: Stage) -> bool {
        self.stage == Some(stage)
    }
    pub fn sent(&self, stage: Stage) -> bool {
        self.sent_to.keys().any(|k| Stage::named(k) == Some(stage))
    }
}

#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct Step {
    pub id: Value,
    /// What it is about, such as "heat" or "electronics".
    pub field: Value,
    pub title: Value,
    pub kind: Value,
    pub status: Value,
    pub depends_on: Vec<Value>,
}

/// Something the agent has to know before it can plan well. Its own pick comes first.
#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct Question {
    pub text: String,
    pub options: Vec<String>,
}

/// Learn's own talk, for pages without a goal.
pub const HOME: &str = "00000000000000000000000000000000";

/// One question asked while learning, and its answer.
#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct Lesson {
    pub ask: String,
    pub answer: Option<String>,
    pub status: String,
    pub by: By,
    pub error: Option<String>,
}

/// Who did a piece of work, as people know it: the model's name and the company that makes it.
#[derive(Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct By {
    pub label: String,
    pub maker: Option<String>,
}

/// One model that one of the agents can use.
#[derive(Clone, Default, Serialize, Deserialize)]
#[serde(default)]
pub struct Model {
    pub agent: String,
    /// Empty when the agent could not list its models: then it picks one itself.
    pub id: String,
    /// The provider, for agents that reach the same model through several.
    pub from: String,
    /// What this person uses by default in that agent.
    pub default: bool,
    /// Listed before anything is searched for.
    pub top: bool,
    /// Its reasoning levels, lightest first.
    pub efforts: Vec<String>,
    /// The usual one. Empty when the agent does not say.
    pub effort: String,
    /// What it offers beside the level: "fast", "ultracode".
    pub modes: Vec<String>,
    #[serde(flatten)]
    pub by: By,
}
impl Model {
    pub fn key(&self) -> String {
        format!("{}|{}", self.agent, self.id)
    }
}

/// One of the engineering tools that arrive by themselves, and how far it is.
#[derive(Clone, Default, PartialEq, Deserialize)]
#[serde(default)]
pub struct Tool {
    pub id: String,
    pub title: String,
    /// What it is for.
    pub label: String,
    /// In full: the version, or everything that is in it.
    pub name: String,
    pub state: String,
    pub done: u64,
    /// Zero while the size is not known.
    pub total: u64,
    pub note: String,
    /// Megabytes it takes once it is installed.
    pub disk: u64,
    /// The version its makers have, when it is newer than this one.
    pub newer: String,
}

impl Tool {
    /// The list that ships with the app, so the names are there before the service is.
    pub fn all() -> Vec<Tool> {
        parse(include_bytes!("../../backend/toolbox.json")).unwrap_or_default()
    }
    pub fn is(&self, state: &str) -> bool {
        self.state == state
    }
    /// Still on its way: neither here nor given up on.
    pub fn coming(&self) -> bool {
        self.state.is_empty() || self.is("waiting") || self.is("working")
    }
    /// How much of it has arrived, from 0 to 1, when that is known. All of it is not the end: it is unpacked after that.
    pub fn part(&self) -> Option<f32> {
        (self.done < self.total && self.is("working")).then(|| self.done as f32 / self.total as f32)
    }
}

/// "String World and Kelvin": the tools whose makers have something newer.
pub fn newer(tools: &[Tool]) -> String {
    let names: Vec<&str> = tools.iter().filter(|t| !t.newer.is_empty()).map(|t| t.title.as_str()).collect();
    match names.split_last() {
        Some((last, [])) => (*last).into(),
        Some((last, rest)) => format!("{} and {last}", rest.join(", ")),
        None => String::new(),
    }
}

/// A newer version of this app.
#[derive(Clone, Deserialize)]
pub struct Update {
    pub version: String,
    pub url: String,
}

#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct Entry {
    pub stage: String,
    pub tool: Option<String>,
    pub text: String,
    pub turn: Option<i64>,
    pub parallel: bool,
    pub by: By,
}

/// One recorded CAD/CAM/assembly build step for frame-by-frame replay.
#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct BuildFrame {
    pub file: String,
    pub label: String,
    pub at: u64,
}

#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct Run {
    pub id: String,
    pub agent: String,
    pub model: Option<String>,
    pub effort: Option<String>,
    pub by: By,
    pub fixes: u32,
    pub signed_out: Option<bool>,
    /// The subscription is used up: the run goes on by itself then (seconds since 1970).
    pub resumes_at: Option<f64>,
    pub exhausted: Option<bool>,
    pub infeasible: Option<String>,
    /// Set when the message was a question: this is the whole result.
    pub answer: Option<String>,
    pub thread: String,
    pub number: u32,
    pub goal: String,
    pub message: String,
    pub concept: Option<Concept>,
    /// Names of the files that went with the message, kept in the run's `attachments` folder.
    pub attachments: Vec<String>,
    pub title: String,
    pub status: String,
    pub stage: Option<String>,
    pub stage_at: Option<String>,
    pub created_at: String,
    pub error: Option<String>,
    pub cost_usd: Option<f64>,
    pub steps: Vec<Step>,
    pub checks: Vec<Row>,
    pub params: Map<String, Value>,
    #[serde(rename = "loop")]
    pub attempts: Vec<Attempt>,
    pub activity: Vec<Entry>,
    /// It waits for answers, not for a yes to its plan.
    pub asks: bool,
    /// The skills the agents opened, by stage.
    pub skills: std::collections::BTreeMap<String, Vec<String>>,
    // Only on the opened run.
    pub estimate: Value,
    pub concepts: Vec<Concept>,
    pub questions: Vec<Question>,
    pub lessons: Vec<Lesson>,
    pub requirements: Vec<Map<String, Value>>,
    pub review: Vec<Row>,
    pub findings: Vec<Value>,
    pub runs: Vec<Run>,
    pub files: Vec<String>,
    /// When each model and drawing was last written, so what is on screen follows the work.
    pub versions: std::collections::HashMap<String, u64>,
    /// Recorded CAD/CAM/assembly build keyframes for frame-by-frame replay.
    pub build_history: std::collections::HashMap<String, Vec<BuildFrame>>,
    /// The picture of each simulation, by its step, and when it was last written.
    pub fields: std::collections::BTreeMap<String, u64>,
    pub changed: Vec<String>,
    pub sweep: Vec<Map<String, Value>>,
    pub wiring: std::collections::BTreeMap<String, Wiring>,
    pub evolved: Vec<Evolved>,
    pub report: Option<String>,
}

impl Run {
    /// An answer to a question is being written.
    pub fn teaching(&self) -> bool {
        self.lessons.last().is_some_and(|l| l.status == "running")
    }
    /// "Run 2", or "Run 2 · Milled" when it is one of several ways.
    pub fn called(&self) -> String {
        format!("Run {}{}", self.number, self.concept.as_ref().map(|c| format!(" · {}", c.name)).unwrap_or_default())
    }
    /// The run a new message is about: the way that is open, or else the newest run.
    pub fn latest(&self) -> Option<&Run> {
        if self.concept.is_some() { Some(self) } else { self.runs.last() }
    }
    pub fn busy(&self) -> bool {
        self.status == "running" || self.status == "queued"
    }
    pub fn name(&self) -> &str {
        if self.title.is_empty() { &self.goal } else { &self.title }
    }
    pub fn signed_out(&self) -> bool {
        self.signed_out == Some(true)
    }
    pub fn status_label(&self) -> String {
        if self.status == "waiting" {
            return if self.asks { "Question" } else { "Approve" }.into();
        }
        if self.status == "partial" {
            return "Partly verified".into();
        }
        if self.signed_out() {
            return "Signed out".into();
        }
        if self.resumes_at.is_some() {
            return "Paused".into();
        }
        let stage = self.stage.as_deref().unwrap_or(&self.status);
        Stage::named(stage).map_or_else(|| upper(stage), |s| s.doing().into())
    }
    /// What the word for its state leaves out: what fails, what nothing here could test, and how often work was sent back.
    pub fn note(&self) -> String {
        let of = |outcome| self.checks.iter().filter(|c| c.outcome() == outcome).count();
        let (all, failed, open) = (self.checks.len(), of(Outcome::Failed), of(Outcome::Untested));
        let why = if self.busy() || all == 0 { String::new() }
            else if failed > 0 { format!("{failed} of {} failed", count(all, "check")) }
            else if open > 0 { format!("{open} untested") }
            else if self.status == "failed" { "audit failed".into() }
            else if self.status == "partial" { "audit has gaps".into() }
            else { count(all, "check") };
        [why, fixes(self.fixes)].into_iter().filter(|x| !x.is_empty()).collect::<Vec<_>>().join(", ")
    }
    pub fn summary(&self) -> (String, &'static str) {
        let failed = self.checks.iter().filter(|c| c.outcome() == Outcome::Failed).count();
        let open = self.checks.iter().filter(|c| c.outcome() == Outcome::Untested).count();
        if failed > 0 {
            return (format!("Fails {failed} check{}", if failed > 1 { "s" } else { "" }), "failed");
        }
        // Passing checks are not enough: the independent audit can still reject the work.
        let (text, tone) = if self.checks.is_empty() {
            ("No checks yet", "")
        } else if self.status == "failed" {
            ("Fails the audit", "failed")
        } else if self.busy() {
            ("Passes, audit running", "")
        } else if open > 0 {
            return (format!("Passes, {open} untested"), "partial");
        } else if self.status == "partial" {
            ("Passes, audit has gaps", "partial")
        } else {
            ("Passes", "verified")
        };
        (text.into(), tone)
    }
}

pub fn count(n: usize, one: &str) -> String {
    format!("{n} {one}{}", if n == 1 { "" } else { "s" })
}
fn fixes(n: u32) -> String {
    match n { 0 => String::new(), 1 => "1 fix".into(), n => format!("{n} fixes") }
}
/// A goal in one line: its runs and the fixes in all of them, and what is being worked on right now.
pub fn goal_note(runs: &[&Run]) -> (String, String) {
    let live: Vec<&&Run> = runs.iter().filter(|r| r.busy()).collect();
    let mut all = vec![count(runs.len(), "run")];
    if live.len() > 1 { all.push(format!("{} at work", live.len())); }
    all.extend(Some(fixes(runs.iter().map(|r| r.fixes).sum())).filter(|x| !x.is_empty()));
    let mut doing: Vec<&str> = Vec::new();
    for step in live.iter().flat_map(|r| &r.steps).filter(|x| x.status == "running") {
        doing.extend(step.title.as_str().filter(|t| !t.is_empty() && !doing.contains(t)));
    }
    (all.join(", "), doing.join(", "))
}

pub fn upper(text: &str) -> String {
    let mut chars = text.chars();
    chars.next().map_or_else(String::new, |c| c.to_uppercase().collect::<String>() + chars.as_str())
}

#[derive(Deserialize)]
struct Runs {
    runs: Vec<Run>,
}
#[derive(Deserialize)]
struct Models {
    models: Vec<Model>,
}
#[derive(Deserialize)]
struct Tools {
    tools: Vec<Tool>,
}
#[derive(Deserialize)]
struct Updates {
    update: Option<Update>,
}

/// Where the service listens. `OPENVERTICAL_URL` points the app at one that is already running elsewhere.
pub fn base() -> &'static str {
    static BASE: OnceLock<String> = OnceLock::new();
    BASE.get_or_init(|| std::env::var("OPENVERTICAL_URL").unwrap_or_else(|_| "http://127.0.0.1:8000".into()).trim_end_matches('/').to_owned())
}

pub fn file_url(run: &str, name: &str, kind: &str) -> String {
    let name: Vec<String> = name.split('/').map(escape).collect();
    format!("{}/api/goal-runs/{run}/{kind}/{}", base(), name.join("/"))
}

pub fn escape(part: &str) -> String {
    part.bytes().map(|b| if b.is_ascii_alphanumeric() || b"-_.~".contains(&b) { (b as char).to_string() } else { format!("%{b:02X}") }).collect()
}

fn client() -> &'static Client {
    static CLIENT: OnceLock<Client> = OnceLock::new();
    // The service is on this machine: a system proxy must never see these requests.
    CLIENT.get_or_init(|| Client::with_config(ClientConfig::new().proxy(ProxyConfig::None).timeout(Some(Duration::from_secs(60)))))
}

pub fn get_bytes(url: &str) -> Result<Vec<u8>, String> {
    read(Request::get(url))
}

fn read(request: Request) -> Result<Vec<u8>, String> {
    let response = client().send(&request).map_err(|_| "The service is not responding.".to_owned())?;
    let status = response.status();
    let body = response.read_to_end_limited(256 << 20).map_err(|e| e.to_string())?;
    if (200..300).contains(&status) {
        return Ok(body);
    }
    let said = serde_json::from_slice::<Value>(&body).ok();
    let said = said.as_ref().and_then(|v| v.get("message").or(v.get("detail"))).and_then(Value::as_str);
    Err(said.unwrap_or("The request failed.").to_owned())
}

/// The next picture of a camera after that number, and its own number. Nothing if there is none.
pub fn camera(place: &str, after: u64) -> Option<(u64, Vec<u8>)> {
    let response = client().send(&Request::get(format!("{}/api/cameras/{place}/picture?after={after}", base()))).ok()?;
    let number = response.header("X-Number")?.parse().ok()?;
    Some((number, response.read_to_end_limited(32 << 20).ok()?))
}

pub fn get<T: DeserializeOwned>(path: &str) -> Result<T, String> {
    parse(&get_bytes(&format!("{}{path}", base()))?)
}

pub fn parse<T: DeserializeOwned>(body: &[u8]) -> Result<T, String> {
    serde_json::from_slice(body).map_err(|e| format!("The service sent something unexpected: {e}"))
}

pub fn post(path: &str, body: &Value) -> Result<Value, String> {
    let request = Request::new(Method::Post, format!("{}{path}", base()))
        .header("Content-Type", "application/json")
        .body(body.to_string().into_bytes());
    parse(&read(request)?)
}

/// The service takes no larger file.
pub const MAX_FILE: u64 = 100 << 20;

/// Hands a file to the service. Returns the id that a message refers to it by.
pub fn upload(name: &str, content: Vec<u8>) -> Result<String, String> {
    let sent = read(Request::new(Method::Post, format!("{}/api/attachments?name={}", base(), escape(name))).body(content))?;
    Ok(show(&parse::<Value>(&sent)?["id"]))
}

/// Hands a film to the service piece by piece, as it may be too large to hold. Returns its id.
pub fn film(to: &str, what: &str, path: &Path) -> Result<String, String> {
    let lost = |_| "The file could not be handed over.".to_owned();
    let mut film = File::open(path).map_err(|_| "The file could not be read.".to_owned())?;
    let size = film.metadata().map_err(lost)?.len();
    if size > 2_000_000_000 { return Err("The file is larger than 2 GB.".into()); }
    let (name, host) = (path.file_name().unwrap_or_default().to_string_lossy(), to.trim_start_matches("http://"));
    let mut line = TcpStream::connect(host).map_err(|_| "The service is not responding.".to_owned())?;
    write!(line, "POST {what}name={} HTTP/1.1\r\nHost: {host}\r\nContent-Length: {size}\r\nConnection: close\r\n\r\n", escape(&name)).map_err(lost)?;
    // The service may say no before it has everything: what it said counts then.
    let sent = std::io::copy(&mut (&mut film).take(size), &mut line);
    let mut said = String::new();
    let heard = line.read_to_string(&mut said);
    let answer: Value = said.split_once('{').and_then(|(_, rest)| serde_json::from_str(&format!("{{{}}}", rest.rsplit_once('}')?.0)).ok()).unwrap_or_default();
    if let Some(id) = answer["id"].as_str() { return Ok(id.to_owned()); }
    if let Some(why) = answer["message"].as_str() { return Err(why.to_owned()); }
    sent.and(heard.map(|n| n as u64)).map_err(lost)?;
    Err("The file could not be handed over.".into())
}

pub fn runs(body: &[u8]) -> Result<Vec<Run>, String> {
    Ok(parse::<Runs>(body)?.runs)
}
pub fn models(agent: &str) -> Result<Vec<Model>, String> {
    Ok(get::<Models>(&format!("/api/agents/{agent}/models"))?.models)
}

pub fn toolbox() -> Result<Vec<Tool>, String> {
    Ok(get::<Tools>("/api/toolbox")?.tools)
}

pub fn update() -> Option<Update> {
    get::<Updates>("/api/update").ok()?.update
}

fn answers() -> bool {
    get_bytes(&format!("{}/api/goal-runs", base())).is_ok()
}

/// The service this app started, if it did. Stopped again when the app closes, but only while no run is going.
#[derive(Default)]
pub struct Service(Mutex<Option<Child>>, Mutex<()>);

impl Service {
    /// Whether the service this app started is still there.
    fn alive(&self) -> bool {
        self.0.lock().unwrap().as_mut().is_some_and(|child| matches!(child.try_wait(), Ok(None)))
    }

    /// Makes sure something answers, starting the service again if it has gone. Returns what went wrong in words when nothing can.
    pub fn ensure(&self) -> Result<(), String> {
        if answers() {
            return Ok(());
        }
        let _one = self.1.lock().unwrap(); // a message and the reader may both find it gone
        if answers() {
            return Ok(());
        }
        if !self.alive() {
            self.start()?;
        }
        // The first start fetches Python and the solvers, which can take minutes on a slow connection.
        for _ in 0..1200 {
            std::thread::sleep(Duration::from_millis(500));
            if answers() {
                return Ok(());
            }
            if !self.alive() {
                let log = home().join(".openvertical/service.log");
                let said = std::fs::read(&log).map(|b| String::from_utf8_lossy(&b).into_owned()).unwrap_or_default();
                let last = said.lines().rfind(|l| !l.trim().is_empty()).unwrap_or("It gave no reason.").trim().to_owned();
                return Err(format!("The engineering service could not start: {last} (all of it is in {})", log.display()));
            }
        }
        Err("The engineering service did not start in ten minutes.".into())
    }

    fn start(&self) -> Result<(), String> {
        let port = base().rsplit(':').next().unwrap_or("8000").to_owned();
        if TcpStream::connect(format!("127.0.0.1:{port}")).is_ok() {
            return Err(format!("Port {port} is in use by another program."));
        }
        let root = root().ok_or("The engineering service was not found next to this app.")?;
        let logs = home().join(".openvertical");
        std::fs::create_dir_all(&logs).ok();
        let log = std::fs::File::create(logs.join("service.log")).map_err(|e| e.to_string())?;
        // The package brings its own uv, which then fetches Python and the solvers: nothing has to be installed first.
        let bin = root.join("bin");
        let own = bin.join(if cfg!(windows) { "uv.exe" } else { "uv" });
        let mut command = Command::new(if own.is_file() { own.as_os_str() } else { "uv".as_ref() });
        command.args(["run", "--locked", "--python", "3.14", "--project", "backend", "uvicorn", "backend.server:app", "--host", "127.0.0.1", "--port", &port])
            .current_dir(&root)
            .env("PYTHONPATH", &root)
            .env("PYTHONDONTWRITEBYTECODE", "1")
            .stdin(Stdio::null())
            .stdout(log.try_clone().map_err(|e| e.to_string())?)
            .stderr(log);
        if root.ends_with(PACKAGED) {
            command.env("OPENVERTICAL_VERSION", env!("CARGO_PKG_VERSION")); // lets it notice a newer one
            // Installed programs are often read-only, so nothing may be written beside them. Everything
            // that is fetched stays in one folder, which `setup::uninstall` empties again.
            command.env("UV_PROJECT_ENVIRONMENT", logs.join("service")).env("OPENVERTICAL_STUDIES", logs.join("studies"))
                .env("UV_CACHE_DIR", logs.join("uv-cache")).env("UV_PYTHON_INSTALL_DIR", logs.join("python")).env("UV_TOOL_DIR", logs.join("tools"))
                .env("UV_PYTHON_PREFERENCE", "only-managed").env("UV_PYTHON_INSTALL_BIN", "0").env("UV_PYTHON_INSTALL_REGISTRY", "0");
        }
        let mut path = crate::here::path();
        if own.is_file() {
            path = std::env::join_paths(std::iter::once(bin).chain(std::env::split_paths(&path))).unwrap_or(path); // the agents call uv too
        }
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x0800_0000 | 0x0000_0200); // no console window, own process group
        }
        #[cfg(unix)]
        {
            use std::os::unix::process::CommandExt;
            command.process_group(0);
        }
        command.env("PATH", path);
        let child = command.spawn().map_err(|e| {
            if e.kind() == std::io::ErrorKind::NotFound { "uv is not installed. The engineering service needs it: https://docs.astral.sh/uv".into() } else { e.to_string() }
        })?;
        *self.0.lock().unwrap() = Some(child);
        Ok(())
    }

    pub fn stop(&self) {
        let Some(mut child) = self.0.lock().unwrap().take() else { return };
        // `uv` runs the service as its own child, so the whole tree goes, by process id.
        #[cfg(windows)]
        Command::new("taskkill").args(["/F", "/T", "/PID", &child.id().to_string()]).stdout(Stdio::null()).stderr(Stdio::null()).status().ok();
        #[cfg(unix)]
        Command::new("kill").args(["-TERM", "--", &format!("-{}", child.id())]).status().ok();
        #[cfg(windows)]
        child.kill().ok();
        child.wait().ok();
    }
}

pub fn home() -> PathBuf {
    std::env::var_os("USERPROFILE").or_else(|| std::env::var_os("HOME")).map_or_else(PathBuf::new, PathBuf::from)
}

/// The folder the package puts the service in: beside the program on Windows, in `Resources` on macOS, in `share` on Linux.
const PACKAGED: &str = "service";

/// The folder holding `backend/`: the packaged one, or a parent of the program in a checkout.
fn root() -> Option<PathBuf> {
    if let Some(set) = std::env::var_os("OPENVERTICAL_ROOT") {
        return Some(set.into());
    }
    let program = std::env::current_exe().ok()?;
    program.ancestors().skip(1).flat_map(|dir| [dir.join(PACKAGED), dir.join("Resources").join(PACKAGED), dir.join("share/openvertical").join(PACKAGED), dir.to_path_buf()]).find(|dir| dir.join("backend/server.py").is_file())
}

/// What a person deletes to be rid of this app, when it is a packaged one that is here to stay.
#[cfg(unix)]
pub fn packaged() -> Option<PathBuf> {
    root().filter(|root| root.ends_with(PACKAGED))?;
    let program = std::env::var_os("APPIMAGE").map(PathBuf::from).or_else(|| std::env::current_exe().ok())?;
    let app = program.ancestors().find(|p| p.extension().is_some_and(|e| e == "app")).unwrap_or(&program).to_owned();
    // macOS runs a freshly downloaded app from a passing place, and a disk image goes away by itself.
    (!app.starts_with("/Volumes") && !app.components().any(|c| c.as_os_str() == "AppTranslocation")).then_some(app)
}

/// Choices that survive a restart.
#[derive(Clone, Deserialize)]
#[serde(default)]
pub struct Saved {
    pub agent: String,
    /// Empty: the agent's default.
    pub model: String,
    pub welcomed: bool,
    /// The reasoning level chosen for a model, by its key.
    pub levels: std::collections::BTreeMap<String, String>,
    /// What is on beside the level, by the same key.
    pub modes: std::collections::BTreeMap<String, Vec<String>>,
    /// Models kept at hand, by their keys.
    pub stars: Vec<String>,
    /// The model of the last work, shown until its agent has listed them.
    pub last: Option<Model>,
}

impl Default for Saved {
    fn default() -> Saved {
        Saved { agent: String::new(), model: String::new(), welcomed: false, levels: Default::default(), modes: Default::default(), stars: Vec::new(), last: None }
    }
}

impl Saved {
    fn path() -> PathBuf {
        home().join(".openvertical/desktop.json")
    }
    pub fn load() -> Saved {
        let mut text = String::new();
        std::fs::File::open(Self::path()).and_then(|mut f| f.read_to_string(&mut text)).ok();
        serde_json::from_str(&text).unwrap_or_default()
    }
    pub fn store(&self) {
        let path = Self::path();
        path.parent().map(std::fs::create_dir_all);
        let body = serde_json::json!({ "agent": self.agent, "model": self.model, "welcomed": self.welcomed, "levels": self.levels, "modes": self.modes, "stars": self.stars, "last": self.last }).to_string();
        std::fs::File::create(path).and_then(|mut f| f.write_all(body.as_bytes())).ok();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn numbers_read_like_the_web_interface() {
        for (value, text) in [(0.0, "0"), (4.938457, "4.938"), (12.0, "12"), (0.00042, "0.00042"), (123456.0, "123456"), (2.1e-12, "2.100e-12")] {
            assert_eq!(number(value), text);
        }
    }

    #[test]
    fn files_the_agent_wrote_loosely_still_load() {
        let run: Run = parse(br#"{"id":"a","status":"running","stage":"design","checks":[{"name":3,"pass":"yes"},{"pass":null},{"pass":true}],
            "loop":[{"stage":"audit","status":"failed","sent_to":{"design":[{"name":"x"}]}}],"report":null}"#).unwrap();
        assert_eq!(run.status_label(), "Designing");
        assert_eq!(run.summary(), ("Fails 1 check".into(), "failed"));
        let runs: Vec<Run> = serde_json::from_str(r#"[{"status":"partial","fixes":2,"checks":[{"pass":true},{"pass":null}]},{"status":"running","steps":[{"title":"Heat","status":"running"},{"title":"Case","status":"done"}]},{"status":"running","steps":[{"title":"Heat","status":"running"},{"title":"Sound","status":"running"}]}]"#).unwrap();
        assert_eq!(runs[0].note(), "1 untested, 2 fixes");
        assert_eq!(goal_note(&runs.iter().collect::<Vec<_>>()), ("3 runs, 2 at work, 2 fixes".into(), "Heat, Sound".into()));
        assert!(run.attempts[0].sent(Stage::Design) && !run.attempts[0].sent(Stage::Verify));
    }

    #[test]
    fn a_film_goes_over_piece_by_piece_and_a_no_is_heard() {
        let path = std::env::temp_dir().join(format!("a film & {}.mp4", std::process::id()));
        std::fs::write(&path, vec![7u8; 300_000]).unwrap();
        let service = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let to = format!("http://{}", service.local_addr().unwrap());
        let other = std::thread::spawn(move || ["202 Accepted\r\n\r\n{\"id\":\"abc\"}", "422 No\r\n\r\n{\"message\":\"Not yet.\"}"].map(|answer| {
            let (mut line, mut got) = (service.accept().unwrap().0, Vec::new());
            let mut part = [0; 65536];
            while !got.windows(4).any(|w| w == b"\r\n\r\n") || got.iter().filter(|b| **b == 7).count() < 300_000 {
                let n = line.read(&mut part).unwrap();
                got.extend(&part[..n]);
            }
            write!(line, "HTTP/1.1 {answer}").unwrap();
            String::from_utf8_lossy(&got[..60]).into_owned()
        }));
        assert_eq!((film(&to, "/api/motions?", &path), film(&to, "/api/motions?", &path)), (Ok("abc".into()), Err("Not yet.".into())));
        assert!(other.join().unwrap()[0].starts_with("POST /api/motions?name=a%20film%20%26%20"));
        std::fs::remove_file(path).unwrap();
        assert!(film("http://127.0.0.1:9", "/api/motions?", Path::new("missing.mp4")).is_err());
    }

    #[test]
    fn a_tool_says_how_far_it_is() {
        let names: std::collections::HashSet<_> = Tool::all().into_iter().map(|t| t.title).collect();
        assert_eq!(names.len(), Tool::all().len());
        assert!(names.len() > 1 && Tool::all().iter().all(|t| !t.title.is_empty() && !t.label.is_empty() && t.coming()));
        let tool = |state: &str, done, total| Tool { state: state.into(), done, total, ..Tool::default() };
        assert_eq!(tool("working", 1, 4).part(), Some(0.25));
        assert_eq!((tool("working", 1, 0).part(), tool("working", 4, 4).part(), tool("failed", 1, 4).part()), (None, None, None));
        let newer_one = |title: &str| Tool { title: title.into(), newer: "2".into(), ..Tool::default() };
        assert_eq!((newer(&[Tool::default()]), newer(&[newer_one("A")]), newer(&[newer_one("A"), Tool::default(), newer_one("B")])), (String::new(), "A".into(), "A and B".into()));
        assert!(!tool("ready", 0, 0).coming() && !tool("failed", 0, 0).coming() && !tool("unsupported", 0, 0).coming());
    }

    #[test]
    fn file_names_are_escaped_but_folders_kept() {
        assert!(file_url("r", "plots/a b.html", "files").ends_with("/r/files/plots/a%20b.html"));
    }
}
