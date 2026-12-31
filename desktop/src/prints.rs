//! Print: from a part to a print. The printer, the part on its bed, for optimized infill its loads, and the finished program with the film of it.

use std::collections::BTreeMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::Duration;

use rune::{Color, El, Icon, ScrollSpec, TextEdit, TextStyle, col, el, icon, row, text, text_input};
use rune_kit::{Checkbox, NumberField, NumberFieldState, Progress, SegmentedControl, Select, SelectAppearance, SelectState};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::api::{self, Run};
use crate::look::*;
use crate::ui::*;
use crate::{App, Tab, dialogs, results, viewer};

#[derive(Deserialize)]
struct Known {
    ready: bool,
    #[serde(default)]
    note: String,
    #[serde(default)]
    printers: Vec<String>,
    #[serde(default)]
    choice: Wish,
    /// The connected printers by name.
    #[serde(default)]
    links: BTreeMap<String, Value>,
}
/// One way to reach a printer: what it is called, its usual port, what its key is called, and whether there must be one.
#[derive(Clone, Deserialize)]
struct Way {
    id: String,
    title: String,
    port: String,
    key: String,
    must: bool,
}
/// What the connected printer is doing.
#[derive(Deserialize)]
struct Now {
    state: String,
    percent: Option<f64>,
    left_s: Option<f64>,
    nozzle: Option<f64>,
    bed: Option<f64>,
    problems: Vec<String>,
}
#[derive(Clone, Deserialize)]
#[serde(default)]
struct Wish {
    printer: String,
    material: String,
    quality: String,
    plate: String,
    copies: u32,
    part: String,
    /// Percent.
    scale: u32,
}
impl Default for Wish {
    fn default() -> Self {
        Wish { printer: String::new(), material: "PLA".into(), quality: "normal".into(), plate: String::new(), copies: 1, part: String::new(), scale: 100 }
    }
}
#[derive(Deserialize)]
struct Setup {
    printer: String,
    ways: Vec<Way>,
    strength_percent: f64,
    key: String,
    part: String,
    parts: Vec<String>,
    materials: Vec<String>,
    plate: String,
    plates: Vec<String>,
    part_mm: Vec<f64>,
    layer_mm: f64,
    infill_percent: f64,
    turn: Vec<f64>,
    fits: bool,
    why_not: Option<String>,
    overhang_mm2: f64,
}
#[derive(Deserialize)]
struct Job {
    status: String,
    error: Option<String>,
    result: Option<Made>,
}
#[derive(Clone, Deserialize)]
struct Made {
    seconds: f64,
    grams: f64,
    meters: f64,
    layers: u64,
    warnings: Vec<String>,
}
/// A push or a pull on one face, as the service tells it.
#[derive(Clone, Deserialize, Serialize)]
struct Force {
    face: usize,
    click: [f64; 3],
    spot: bool,
    direction: String,
    flat: bool,
    newtons: f64,
}
#[derive(Deserialize)]
struct Loads {
    held: Vec<usize>,
    forces: Vec<Force>,
    safety: f64,
    version: String,
}
#[derive(Clone, Deserialize)]
struct Scale {
    low: f64,
    high: f64,
    colors: Vec<String>,
    #[serde(default)]
    limit: f64,
    #[serde(default)]
    larger: f64,
}
#[derive(Clone, Deserialize)]
struct Scales {
    stress: Scale,
    infill: Scale,
}
#[derive(Clone, Deserialize)]
struct Zone {
    infill: f64,
    share: f64,
}
/// What the stress analysis found. `…_holds`: how many times the load.
#[derive(Clone, Deserialize)]
struct Infill {
    zones: Vec<Zone>,
    mean_infill: f64,
    infill_holds: f64,
    walls_hold: f64,
    even_infill_holds: f64,
    even_walls_hold: f64,
    scales: Scales,
}
#[derive(Deserialize)]
struct Study {
    status: String,
    #[serde(default)]
    stage: String,
    #[serde(default)]
    share: f64,
    error: Option<String>,
    result: Option<Infill>,
}
struct How {
    supports: &'static str,
    /// Percent. None: what the quality brings.
    infill: Option<u32>,
    brim: &'static str,
    smooth: bool,
    /// Dense where the load goes, instead of the same everywhere.
    optimized: bool,
}
impl Default for How {
    fn default() -> Self {
        How { supports: "needed", infill: None, brim: "auto", smooth: false, optimized: false }
    }
}

/// The connection to the chosen printer, and what is asked before something moves.
#[derive(Default)]
struct Machine {
    /// Which look is the newest. 0: nobody looks.
    beat: u64,
    now: Option<Now>,
    /// The form to connect it is open.
    open: bool,
    asks: Option<Ask>,
    busy: bool,
    error: String,
    kind: String,
    host: TextEdit,
    port: TextEdit,
    key: TextEdit,
    serial: TextEdit,
}
#[derive(Clone, Copy, PartialEq)]
enum Ask { Start, Stop }

#[derive(Default)]
pub struct Room {
    /// The model that is being set up. None: this page is closed.
    pub file: Option<String>,
    ready: bool,
    note: String,
    printers: Vec<String>,
    links: BTreeMap<String, Value>,
    machine: Machine,
    /// The first step is open although there is a printer.
    choosing: bool,
    /// Which way up was asked for: "strong", "best", or neither once it was turned by hand.
    up: String,
    wish: Wish,
    setup: Option<Setup>,
    how: How,
    /// The step with the loads is open.
    loading: bool,
    loads: Option<Loads>,
    /// A click pushes instead of holding.
    push: bool,
    study: Option<Study>,
    /// The infill is on screen instead of the stress.
    dense: bool,
    job: Option<Job>,
    error: String,
    /// The part is being turned or put on another bed.
    busy: bool,
    more: bool,
    /// How high the buttons at the bottom are.
    pub foot: f32,
    /// Which question is the newest, so that an answer to an earlier one is dropped.
    beat: u64,
    search: TextEdit,
    menus: [SelectState; 6],
    copies: NumberFieldState,
    size: NumberFieldState,
    /// One of each per force, as many as the service takes.
    newtons: [NumberFieldState; 20],
    ways: [SelectState; 20],
}
impl Room {
    fn running(&self) -> bool {
        self.job.as_ref().is_some_and(|j| j.status == "running")
    }
    fn made(&self) -> Option<&Made> {
        self.job.as_ref().filter(|j| j.status == "done")?.result.as_ref()
    }
    fn solving(&self) -> bool {
        self.study.as_ref().is_some_and(|j| j.status == "running")
    }
    fn found(&self) -> Option<&Infill> {
        self.study.as_ref().filter(|j| j.status == "done")?.result.as_ref()
    }
    /// The scene on screen: the part on the bed, what was clicked on it, what was computed, or the film once it is sliced.
    fn scene(&self) -> Option<&'static str> {
        self.setup.as_ref()?;
        match self.step() {
            Step::Print => Some("print.glb"),
            Step::Loads if self.found().is_some() => Some(if self.dense { "infill_map.glb" } else { "infill_stress.glb" }),
            Step::Loads => self.loads.as_ref().map(|_| "loads.glb"),
            _ => Some("print_setup.glb"),
        }
    }
    fn step(&self) -> Step {
        if self.made().is_some() { Step::Print } else if self.choosing || self.wish.printer.is_empty() { Step::Printer } else if self.loading && self.how.optimized { Step::Loads } else { Step::Setup }
    }
    /// A click on the part means something here: it turns the part, or holds or pushes a face.
    pub fn setting(&self) -> bool {
        self.file.is_some() && matches!(self.scene(), Some("print_setup.glb" | "loads.glb"))
    }
}
#[derive(Clone, Copy, PartialEq, PartialOrd, Debug)]
enum Step { Printer, Setup, Loads, Print }
fn beat() -> u64 {
    static COUNT: AtomicU64 = AtomicU64::new(0);
    COUNT.fetch_add(1, Ordering::Relaxed) + 1
}
fn path(s: &App, tail: &str) -> Option<String> {
    let key = &s.results.prints.setup.as_ref()?.key;
    Some(format!("/api/goal-runs/{}/print/{key}{tail}", s.run.as_ref()?.id))
}
/// Another turn of the same part keeps the view, and so does another picture of it.
pub fn same_scene(a: &str, b: &str) -> bool {
    let one = |of: &[&str]| [a, b].iter().all(|url| of.iter().any(|name| url.ends_with(name)));
    one(&["/print_setup.glb", "/loads.glb"]) || one(&["/infill_stress.glb", "/infill_map.glb"])
}

pub fn enter(s: &mut App, file: String) {
    s.results.prints = Room { file: Some(file), beat: beat(), up: "strong".into(), ..Room::default() };
    s.tab = Tab::Viewer; // it needs the room
    let mine = s.results.prints.beat;
    look(s, mine, 0);
}
pub fn leave(s: &mut App) {
    s.results.prints = Room::default();
}

/// Asks for the printers until the slicer is there.
fn look(s: &mut App, mine: u64, wait: u64) {
    results::load(s, move || { std::thread::sleep(Duration::from_millis(wait)); api::get::<Known>("/api/printers") }, move |s, told| {
        let p = &mut s.results.prints;
        if p.beat != mine { return; }
        match told {
            Err(e) => { p.error = e; }
            Ok(told) if !told.ready => { p.error.clear(); p.note = told.note; }
            Ok(told) => {
                p.error.clear();
                (p.ready, p.wish) = (true, told.choice);
                p.copies = NumberFieldState::new(Some(f64::from(p.wish.copies)));
                p.size = NumberFieldState::new(Some(f64::from(p.wish.scale)));
                (p.printers, p.links) = (told.printers, told.links);
                place(s, json!({ "then": "strong" }));
                return watch(s);
            }
        }
        if !s.results.wait { look(s, mine, 3000); }
    });
}

/// Puts the part on the bed as wished. `more` says how it is turned.
fn place(s: &mut App, more: Value) {
    let Some(run) = s.run.as_ref().map(|r| r.id.clone()) else { return };
    let p = &mut s.results.prints;
    p.job = None;
    p.error.clear();
    if p.wish.printer.is_empty() { return; }
    (p.busy, p.beat) = (true, beat());
    let (mine, w) = (p.beat, &p.wish);
    let mut body = json!({ "file": p.file, "printer": w.printer, "material": w.material, "quality": w.quality, "plate": w.plate, "copies": w.copies, "part": w.part, "scale": w.scale });
    if let (Value::Object(body), Value::Object(more)) = (&mut body, more) { body.extend(more); }
    results::load(s, move || api::post(&format!("/api/goal-runs/{run}/print"), &body).and_then(|v| serde_json::from_value::<Setup>(v).map_err(|e| e.to_string())), move |s, told| {
        let p = &mut s.results.prints;
        if p.beat != mine { return; }
        p.busy = false;
        match told {
            Ok(told) => (p.setup, p.loads, p.study) = (Some(told), None, None),
            Err(e) => p.error = e,
        }
        sync(s);
    });
}
/// The same part, still turned as it is.
fn again(s: &mut App) {
    let told = s.results.prints.setup.as_ref().map_or_else(|| json!({ "then": "strong" }), |t| json!({ "turn": t.turn }));
    place(s, told);
}
fn turn(s: &mut App, then: &str) {
    let p = &mut s.results.prints;
    p.up = if then.len() > 1 { then.to_owned() } else { String::new() };
    let now = p.setup.as_ref().map(|t| t.turn.clone());
    place(s, json!({ "turn": now, "then": then }));
}
/// A face was clicked: it goes down on the plate, or it is held or pushed. `spot` is in metres, Y up.
pub fn touch(s: &mut App, part: &str, spot: [f32; 3]) {
    let p = &mut s.results.prints;
    if p.step() == Step::Loads {
        if !p.solving() && part.starts_with("Face ") {
            let kind = if p.push { "force" } else { "held" };
            load(s, json!({ "touch": { "part": part, "at": spot, "as": kind } }));
        }
        return;
    }
    if p.busy || p.running() || !["Part", "Overhang"].contains(&part) { return; }
    p.up.clear();
    let now = p.setup.as_ref().map(|t| t.turn.clone());
    place(s, json!({ "turn": now, "face": spot }));
}
/// Reads the scene that belongs on screen.
pub fn sync(s: &mut App) {
    let Some(url) = s.results.prints.scene().and_then(|name| path(s, &format!("/{name}"))) else { return };
    let mark = s.results.prints.loads.as_ref().filter(|_| !url.ends_with("/print_setup.glb") && !url.ends_with("/print.glb")).map_or_else(String::new, |l| l.version.clone());
    results::solid(s, format!("{}{url}", api::base()), mark);
}

/// Changes what holds and pushes the part. What was computed before no longer applies.
fn load(s: &mut App, more: Value) {
    let Some(to) = path(s, "/loads") else { return };
    let p = &mut s.results.prints;
    (p.study, p.beat) = (None, beat());
    p.error.clear();
    let mine = p.beat;
    results::load(s, move || api::post(&to, &more).and_then(|v| serde_json::from_value::<Loads>(v).map_err(|e| e.to_string())), move |s, told| {
        let p = &mut s.results.prints;
        if p.beat != mine { return; }
        match told {
            Ok(told) => {
                for (field, f) in p.newtons.iter_mut().zip(&told.forces) { *field = NumberFieldState::new(Some(f.newtons)); }
                p.loads = Some(told);
            }
            Err(e) => p.error = e,
        }
        sync(s);
    });
}
/// Changes the force `i`, or takes it away.
fn push(s: &mut App, i: usize, change: impl FnOnce(&mut Force) -> bool) {
    let Some(mut forces) = s.results.prints.loads.as_ref().map(|l| l.forces.clone()) else { return };
    let Some(f) = forces.get_mut(i) else { return };
    if !change(f) { forces.remove(i); }
    load(s, json!({ "forces": forces }));
}
/// Finds how dense the inside has to be.
fn optimize(s: &mut App) {
    let Some(to) = path(s, "/infill") else { return };
    let p = &mut s.results.prints;
    p.error.clear();
    p.study = Some(Study { status: "running".into(), stage: "Starting".into(), share: 0.0, error: None, result: None });
    let mine = p.beat;
    results::load(s, move || api::post(&to, &json!({})), move |s, answer| {
        if s.results.prints.beat != mine { return; }
        match answer {
            Ok(_) => wait(s, mine),
            Err(e) => (s.results.prints.study, s.results.prints.error) = (None, e),
        }
    });
}
fn wait(s: &mut App, mine: u64) {
    let Some(from) = path(s, "/infill") else { return };
    results::load(s, move || { std::thread::sleep(Duration::from_millis(500)); api::get::<Study>(&from) }, move |s, told| {
        let p = &mut s.results.prints;
        if p.beat != mine || !p.solving() { return; }
        if let Ok(told) = told { p.study = Some(told); }
        if p.solving() { wait(s, mine) } else { sync(s) }
    });
}

fn slice(s: &mut App) {
    let Some(to) = path(s, "") else { return };
    let p = &mut s.results.prints;
    p.error.clear();
    p.job = Some(Job { status: "running".into(), error: None, result: None });
    let (mine, h) = (p.beat, &p.how);
    let body = json!({ "supports": h.supports, "infill": h.infill, "brim": h.brim, "smooth": h.smooth, "optimized": h.optimized });
    results::load(s, move || api::post(&to, &body), move |s, answer| {
        if s.results.prints.beat != mine { return; }
        match answer {
            Ok(_) => follow(s, mine),
            Err(e) => (s.results.prints.job, s.results.prints.error) = (None, e),
        }
    });
}
fn follow(s: &mut App, mine: u64) {
    let Some(from) = path(s, "") else { return };
    results::load(s, move || { std::thread::sleep(Duration::from_millis(500)); api::get::<Job>(&from) }, move |s, told| {
        let p = &mut s.results.prints;
        if p.beat != mine || !p.running() { return; }
        if let Ok(told) = told { p.job = Some(told); }
        if p.running() { follow(s, mine) } else { sync(s) }
    });
}
/// Another setting: what was sliced before no longer applies.
fn set(s: &mut App, change: impl FnOnce(&mut How)) {
    change(&mut s.results.prints.how);
    s.results.prints.job = None;
    sync(s);
}

/// Another step, back from where it is.
fn step(s: &mut App, to: Step) {
    let p = &mut s.results.prints;
    (p.choosing, p.loading, p.job) = (to == Step::Printer, to == Step::Loads, None);
    p.error.clear();
    if to == Step::Loads && p.loads.is_none() { return load(s, json!({})); }
    sync(s);
}
fn choose(s: &mut App, name: &str) {
    let p = &mut s.results.prints;
    p.choosing = true;
    if p.wish.printer == name && p.setup.is_some() { return; }
    (p.wish.printer, p.wish.plate, p.machine) = (name.to_owned(), String::new(), Machine::default());
    again(s);
    watch(s);
}

/// Looks at the connected printer every few seconds, for as long as this page is open.
fn watch(s: &mut App) {
    let p = &mut s.results.prints;
    p.machine.beat = if p.links.contains_key(&p.wish.printer) { beat() } else { 0 };
    let mine = p.machine.beat;
    if mine > 0 { see(s, mine, 0); }
}
fn see(s: &mut App, mine: u64, wait: u64) {
    let from = format!("/api/printers/state?printer={}", s.results.prints.wish.printer.bytes().map(|b| if b.is_ascii_alphanumeric() { char::from(b).to_string() } else { format!("%{b:02X}") }).collect::<String>());
    results::load(s, move || { std::thread::sleep(Duration::from_millis(wait)); api::get::<Now>(&from) }, move |s, told| {
        if s.results.prints.machine.beat != mine { return; }
        s.results.prints.machine.now = Some(told.unwrap_or_else(|e| Now { state: "offline".into(), percent: None, left_s: None, nozzle: None, bed: None, problems: vec![e] }));
        if !s.results.wait { see(s, mine, 4000); }
    });
}
/// Asks something of the printer. What was typed and asked is done with once it worked.
fn ask(s: &mut App, to: String, body: Value) {
    let m = &mut s.results.prints.machine;
    if m.busy { return; }
    (m.busy, m.error) = (true, String::new());
    let mine = s.results.prints.wish.printer.clone();
    results::load(s, move || api::post(&to, &body).and_then(|_| api::get::<Known>("/api/printers")), move |s, told| {
        let p = &mut s.results.prints;
        if p.wish.printer != mine { return; }
        p.machine.busy = false;
        match told {
            Ok(told) => { (p.links, p.machine) = (told.links, Machine::default()); watch(s); }
            Err(e) => p.machine.error = e,
        }
    });
}
fn join(s: &mut App) {
    let p = &s.results.prints;
    let (m, Some(way)) = (&p.machine, way(p)) else { return };
    let body = json!({ "printer": p.wish.printer, "kind": way.id, "host": m.host.text, "port": m.port.text, "key": m.key.text, "serial": m.serial.text });
    ask(s, "/api/printers/link".into(), body);
}
/// The way that is picked to reach the printer, or the likeliest one.
fn way(p: &Room) -> Option<&Way> {
    let ways = &p.setup.as_ref()?.ways;
    ways.iter().find(|w| w.id == p.machine.kind).or_else(|| ways.first())
}

fn time(seconds: f64) -> String {
    let m = (seconds / 60.0).round().max(1.0) as u64;
    if m < 60 { format!("{m} min") } else { format!("{} h {} min", m / 60, m % 60) }
}

fn thousands(n: f64) -> String {
    let n = n as u64;
    if n < 1000 { n.to_string() } else { format!("{},{:03}", thousands((n / 1000) as f64), n % 1000) }
}

fn line(name: &str, control: El) -> El {
    row().key(name.to_owned()).w_full().gap(8.0).center_y().child(say(name, 12.0, INK_3).w(72.0)).child(el().grow(1.0).min_w(0.0).child(control))
}
/// A setting with a few answers, each an id and its words.
fn pick(s: &App, slot: usize, name: &'static str, now: &str, options: Vec<(String, String)>, layer: &mut Vec<El>, on: fn(&mut App, String)) -> El {
    line(name, menu(name.into(), name, now, options, &s.results.prints.menus[slot], move |s| &mut s.results.prints.menus[slot], layer, on))
}
#[allow(clippy::too_many_arguments)]
fn menu(key: String, name: &'static str, now: &str, options: Vec<(String, String)>, open: &SelectState, at: impl Fn(&mut App) -> &mut SelectState + Clone + 'static, layer: &mut Vec<El>, on: impl Fn(&mut App, String) + Clone + 'static) -> El {
    let words: Vec<String> = options.iter().map(|o| o.1.clone()).collect();
    let current = options.iter().find(|o| o.0 == now).map_or(now, |o| &o.1).to_owned();
    Select::new(key, &words).label(name).current(Some(&current)).appearance(SelectAppearance::Field).fill().open_state(open, at)
        .on_choose(move |s: &mut App, chosen, _| if let Some((id, _)) = options.iter().find(|o| o.1 == chosen) { on(s, id.clone()) }).build(kit(), layer)
}
fn same(names: &[String]) -> Vec<(String, String)> {
    names.iter().map(|n| (n.clone(), n.clone())).collect()
}
fn few<const N: usize>(names: [(&str, &str); N]) -> Vec<(String, String)> {
    names.map(|(id, words)| (id.into(), words.into())).to_vec()
}
/// The one of these that has this id.
fn known(id: &str, all: [&'static str; 3]) -> &'static str {
    all.into_iter().find(|a| *a == id).unwrap_or(all[0])
}

pub fn page(s: &App, layer: &mut Vec<El>) -> El {
    let p = &s.results.prints;
    let failed = || p.job.as_ref().and_then(|j| j.error.clone()).or_else(|| p.study.as_ref().and_then(|j| j.error.clone()));
    let wrong = if p.error.is_empty() { failed().unwrap_or_default() } else { p.error.clone() };
    let scene = match p.scene().and_then(|name| path(s, &format!("/{name}"))) {
        Some(url) => viewer::solid(s, &format!("{}{url}", api::base())),
        None if !wrong.is_empty() || p.ready && p.wish.printer.is_empty() => el(),
        None => el().w_full().h_full().center().child(say(if !p.ready && !p.note.is_empty() { &p.note } else { "Loading" }, 12.0, INK_3)),
    };
    let form = col().key(format!("print-form-{:?}", p.step())).w_full().grow(1.0).min_h(0.0).padding(12.0);
    let mut form = match (p.step(), &p.setup) {
        (Step::Printer, _) if p.ready => form.gap(10.0).children(printers(p)),
        (Step::Setup, Some(t)) => form.gap(16.0).scroll(ScrollSpec { stick_bottom: false }).children(settings(s, t, layer)),
        (Step::Loads, _) => form.gap(16.0).scroll(ScrollSpec { stick_bottom: false }).children(match (&p.loads, p.found()) { (Some(l), Some(f)) => found(p, l, f), (Some(l), None) => clicked(p, l, layer), _ => Vec::new() }),
        (Step::Print, Some(t)) => form.gap(14.0).scroll(ScrollSpec { stick_bottom: false }).children(made(p, t)),
        _ => form,
    };
    if p.running() || p.solving() { form = form.opacity(0.5).inert(); }
    let panel = col().key("print").w(320.0).h_full().fill(SURFACE_0).border_sides([0.0, 0.0, 0.0, 1.0], LINE).label("Print").child(steps(p)).child(form).child(foot(s, wrong, layer));
    row().w_full().h_full().child(el().grow(1.0).min_w(0.0).h_full().fill(SURFACE_1).child(scene)).child(panel)
}

/// The steps. Those behind can be opened again.
fn steps(p: &Room) -> El {
    let here = p.step();
    let mut out = row().key("steps").w_full().h(48.0).px(10.0).gap(1.0).center_y().border_sides([0.0, 0.0, 1.0, 0.0], LINE);
    for (i, at) in [Step::Printer, Step::Setup, Step::Loads, Step::Print].into_iter().filter(|a| *a != Step::Loads || p.how.optimized).enumerate() {
        let name = format!("{at:?}");
        if i > 0 { out = out.child(icon(&CHEVRON_RIGHT, 12.0).color(INK_4)); }
        let ink = if at == here { GROUND } else if at < here { INK_2 } else { INK_4 };
        let badge = el().size(20.0, 20.0).radius(10.0).center().fill(if at == here { INK } else { SURFACE_3 })
            .child(if at < here { icon(bold(&CHECK), 11.0).color(ink) } else { text((i + 1).to_string()).font(TextStyle::new(11.0, 500.0)).color(ink) });
        let mut one = row().key(name.clone()).h(28.0).px(3.0).gap(5.0).center_y().radius(8.0).label(name.clone()).child(badge)
            .child(text(name).font(TextStyle::new(12.0, if at == here { 600.0 } else { 400.0 })).color(if at == here { INK } else { ink }));
        if at < here && !p.running() && !p.solving() { one = one.role("button").hover_fill(SURFACE_2).on_press(move |s: &mut App| step(s, at)); }
        out = out.child(one);
    }
    out
}

/// The printers by name. The chosen one and the connected ones come first.
fn printers(p: &Room) -> Vec<El> {
    let typed = p.search.text.to_lowercase();
    let words: Vec<&str> = typed.split_whitespace().collect();
    let first = |n: &str| words.is_empty() && (n == p.wish.printer || p.links.contains_key(n));
    let mut found: Vec<&String> = p.printers.iter().filter(|n| { let n = n.to_lowercase(); words.iter().all(|w| n.contains(w)) }).collect();
    found.sort_by_key(|n| (!first(n), first(n) && **n != p.wish.printer));
    let mut list = col().key("printers").role("list").label("Printers").w_full().grow(1.0).min_h(0.0).gap(1.0).scroll(ScrollSpec { stick_bottom: false });
    if found.is_empty() { list = list.child(say("No printer has this name.", 12.0, INK_3)); }
    for name in found.into_iter().take(60) {
        let (on, to) = (*name == p.wish.printer, name.clone());
        let mut one = row().key(name.clone()).w_full().h(32.0).px(10.0).gap(8.0).center_y().radius(8.0).role("button").label(name.clone()).hover_fill(if on { SURFACE_3 } else { SURFACE_2 })
            .child(text(name.clone()).font(TextStyle::new(12.0, if on { 500.0 } else { 400.0 })).color(if on { INK } else { INK_2 }).truncate().grow(1.0).min_w(0.0));
        if on { one = one.fill(SURFACE_3); }
        if p.links.contains_key(name) { one = one.child(icon(&WIFI, 13.0).color(PASS).label("Connected")); }
        if on { one = one.child(icon(bold(&CHECK), 13.0).color(INK)); }
        list = list.child(one.on_press(move |s: &mut App| choose(s, &to)));
    }
    let find = row().key("find").w_full().h(34.0).px(10.0).gap(8.0).center_y().radius(8.0).border(1.0, LINE_STRONG).fill(SURFACE_1).child(icon(&SEARCH, 14.0).color(INK_3))
        .child(text_input(&p.search, TextStyle::new(12.0, 400.0)).key("printer-search").label("Search printers").placeholder(format!("Search {} printers", thousands(p.printers.len() as f64)), INK_4).color(INK).grow(1.0).min_w(0.0).on_edit(|s: &mut App| &mut s.results.prints.search));
    vec![find, list]
}

/// A heading with what it comes to on the right, over its control.
fn part(name: &str, side: Option<El>, inside: Vec<El>) -> El {
    col().key(name.to_owned()).w_full().gap(8.0).child(row().w_full().center_y().child(text(name.to_owned()).font(TextStyle::new(12.0, 500.0)).color(INK)).child(el().grow(1.0)).children(side)).children(inside)
}
/// A few answers side by side: (id, words, what it means).
fn choice<const N: usize>(name: &str, now: &str, options: [(&'static str, &str, &str); N], on: fn(&mut App, &'static str)) -> El {
    let mut out = SegmentedControl::new(&options.map(|o| o.1), options.iter().position(|o| o.0 == now)).key(name.to_owned()).label(name.to_owned()).width(None);
    for (i, o) in options.iter().enumerate() {
        if !o.2.is_empty() { out = out.help(i, o.2); }
    }
    let ids = options.map(|o| o.0);
    out.on_pick(move |s: &mut App, i, _| on(s, ids[i])).build(kit())
}

fn settings(s: &App, t: &Setup, layer: &mut Vec<El>) -> Vec<El> {
    let p = &s.results.prints;
    let side = |words: String| say(words, 12.0, INK_3);
    let mut first = col().key("what").w_full().gap(10.0).child(say(p.wish.printer.clone(), 12.0, INK_3).truncate());
    if t.parts.len() > 1 { first = first.child(pick(s, 0, "Part", &t.part, same(&t.parts), layer, |s, id| { let p = &mut s.results.prints; p.wish.part = id; let then = if p.up.is_empty() { "strong".to_owned() } else { p.up.clone() }; place(s, json!({ "then": then })); })); }
    let mut turns = row().key("turns").w_full().gap(6.0).center_y().child(say("Or click a face to lay it down.", 12.0, INK_4).grow(1.0).min_w(0.0));
    for (axis, words) in [("x", "X"), ("y", "Y"), ("z", "Z")] {
        turns = turns.child(row().key(axis).h(28.0).px(7.0).gap(4.0).center().radius(8.0).border(1.0, LINE_STRONG).hover_fill(SURFACE_3).role("button").label(format!("Turn 90° about {words}")).help(format!("Turn 90° about {words}")).opacity(if p.busy { 0.5 } else { 1.0 })
            .child(icon(&ROTATE, 11.0).color(INK_2)).child(text(words).font(TextStyle::new(12.0, 500.0)).color(INK_2)).on_press(move |s: &mut App| if !s.results.prints.busy { turn(s, axis) }));
    }
    let size = t.part_mm.iter().map(|v| api::number(v.round())).collect::<Vec<_>>().join(" × ");
    let mut rows = col().key("rows").w_full().gap(8.0)
        .child(line("Size", row().w_full().gap(8.0).center_y().child(el().grow(1.0).min_w(60.0).child(NumberField::new(&p.size).label("Size in percent").integer().range(1.0..=1000.0).stepper(false).width(None).on_edit(|s: &mut App| &mut s.results.prints.size).on_commit(|s: &mut App, n| {
            let n = n.map_or(100, |n| n as u32);
            if n != s.results.prints.wish.scale { s.results.prints.wish.scale = n; again(s); }
        }).build(kit()))).child(say(format!("% · {size} mm"), 12.0, INK_3))));
    rows = rows.child(pick(s, 1, "Material", &p.wish.material, same(&t.materials), layer, |s, id| { s.results.prints.wish.material = id; again(s); }))
        .child(line("Copies", NumberField::new(&p.copies).label("Copies").integer().range(1.0..=200.0).stepper(true).width(None).on_edit(|s: &mut App| &mut s.results.prints.copies).on_commit(|s: &mut App, n| {
            let n = n.map_or(1, |n| n as u32);
            if n != s.results.prints.wish.copies { s.results.prints.wish.copies = n; again(s); }
        }).build(kit())));
    let mut more = col().key("others").w_full().gap(10.0)
        .child(row().key("more").w_full().gap(4.0).center_y().label("More").child(icon(if p.more { &CHEVRON } else { &CHEVRON_RIGHT }, 12.0).color(INK_4)).child(say("More", 12.0, INK_3)).on_press(|s: &mut App| s.results.prints.more ^= true));
    if p.more {
        let own = t.infill_percent.round() as u32;
        let mut infill = vec![(String::new(), format!("{own}%"))];
        infill.extend([5, 10, 15, 25, 40, 60, 100].into_iter().filter(|n| *n != own).map(|n: u32| (n.to_string(), format!("{n}%"))));
        if !p.how.optimized { more = more.child(pick(s, 2, "Density", &p.how.infill.map_or_else(String::new, |n| n.to_string()), infill, layer, |s, id| set(s, |h| h.infill = id.parse().ok()))); }
        if t.plates.len() > 1 { more = more.child(pick(s, 3, "Plate", &t.plate, same(&t.plates), layer, |s, id| { s.results.prints.wish.plate = id; again(s); })); }
        more = more.child(pick(s, 4, "Brim", p.how.brim, few([("auto", "Auto"), ("on", "On"), ("off", "Off")]), layer, |s, id| set(s, |h| h.brim = known(&id, ["auto", "on", "off"]))))
            .child(Checkbox::new(p.how.smooth).label("Smooth top").on_toggle(|s: &mut App| set(s, |h| h.smooth ^= true)).build(kit()));
    }
    vec![
        first,
        part("Orientation", Some(side(format!("Strength {}%", api::number(t.strength_percent))).help("How much of the solid part's strength is left when it is printed this way up.")), vec![
            choice("Orientation", &p.up, [("strong", "Strongest", "Layers lie so that they are pulled apart the least"), ("best", "Least support", "The way up that needs the least support")], |s, id| if !s.results.prints.busy { turn(s, id) }), turns]),
        part("Supports", None, vec![choice("Supports", p.how.supports, [("needed", "As needed", "Thin walls under what hangs over"), ("waves", "Waves", "Prints what hangs over in the air, in waves, without supports"), ("none", "None", "")], |s, id| set(s, |h| h.supports = id))]),
        part("Infill", Some(side(if p.how.optimized { "Dense where the load goes".into() } else { format!("{}%", p.how.infill.unwrap_or(t.infill_percent.round() as u32)) })), vec![choice("Infill", if p.how.optimized { "optimized" } else { "normal" },
            [("normal", "Normal", "The same everywhere"), ("optimized", "Optimized", "You click where the part is held and pushed. A stress analysis finds how dense the inside has to be.")], |s, id| set(s, |h| h.optimized = id == "optimized"))]),
        part("Quality", Some(side(format!("{} mm layers", api::number(t.layer_mm)))), vec![choice("Quality", &p.wish.quality, [("draft", "Draft", ""), ("normal", "Normal", ""), ("fine", "Fine", "")], |s, id| { s.results.prints.wish.quality = id.into(); again(s); })]),
        rows, more,
    ]
}

const HELD: u32 = 0x14b8a6;
const PUSHED: u32 = 0xef4444;
/// The faces that are held and the forces, as they were clicked in the model.
fn clicked(p: &Room, loads: &Loads, layer: &mut Vec<El>) -> Vec<El> {
    let away = |name: String| el().key("away").size(20.0, 20.0).radius(5.0).center().role("button").label(name).hover_fill(SURFACE_3).child(icon(&X, 11.0).color(INK_4));
    let hint = if p.push { "Click the face that is pushed or pulled." } else { "Click the faces that cannot move: screw holes, or the side on the wall." };
    let mut out = vec![part(if p.push { "Where does the force act?" } else { "Where is the part held?" }, None, vec![
        choice("What a click sets", if p.push { "force" } else { "held" }, [("held", "Held", ""), ("force", "Force", "")], |s, id| s.results.prints.push = id == "force"), say(hint, 12.0, INK_3).wrap().w_full()])];
    if !loads.held.is_empty() {
        let mut faces = row().key("held").w_full().gap(6.0).wrap();
        for k in loads.held.clone() {
            faces = faces.child(row().key(k.to_string()).h(28.0).pl(8.0).pr(4.0).gap(6.0).center_y().radius(8.0).border(1.0, LINE_STRONG).child(dot(Color::srgb(HELD), 8.0)).child(say(format!("Face {}", k + 1), 12.0, INK))
                .child(away(format!("Remove face {}", k + 1)).on_press(move |s: &mut App| { let held: Vec<usize> = s.results.prints.loads.iter().flat_map(|l| l.held.iter().copied()).filter(|h| *h != k).collect(); load(s, json!({ "held": held })); })));
        }
        out.push(part("Held", None, vec![faces]));
    }
    for (i, f) in loads.forces.iter().enumerate().take(p.newtons.len()) {
        let mut ways = if f.flat { few([("in", "Press in"), ("out", "Pull out")]) } else { Vec::new() };
        ways.extend(few([("-z", "Down"), ("+z", "Up"), ("-x", "Left"), ("+x", "Right"), ("-y", "To the front"), ("+y", "To the back")]));
        let name = format!("Force on face {}", f.face + 1);
        out.push(col().key(name.clone()).w_full().padding(8.0).gap(8.0).radius(8.0).border(1.0, LINE_STRONG)
            .child(row().w_full().gap(6.0).center_y().child(dot(Color::srgb(PUSHED), 8.0)).child(text(name.clone()).font(TextStyle::new(12.0, 500.0)).color(INK).grow(1.0)).child(away(format!("Remove {name}")).on_press(move |s: &mut App| push(s, i, |_| false))))
            .child(row().w_full().gap(8.0).center_y()
                .child(el().grow(1.0).min_w(0.0).child(NumberField::new(&p.newtons[i]).label("Force in newton").integer().range(1.0..=1_000_000.0).stepper(false).width(None).on_edit(move |s: &mut App| &mut s.results.prints.newtons[i])
                    .on_commit(move |s: &mut App, n| if let Some(n) = n { let now = s.results.prints.loads.as_ref().and_then(|l| l.forces.get(i)).map(|f| f.newtons); if now != Some(n) { push(s, i, |f| { f.newtons = n; true }) } }).build(kit())))
                .child(say("N", 12.0, INK_3).help("10 N is the weight of 1 kg"))
                .child(el().w(132.0).child(menu(format!("way-{i}"), "Direction", &f.direction, ways, &p.ways[i], move |s| &mut s.results.prints.ways[i], layer, move |s, id| push(s, i, |f| { f.direction = id; true })))))
            .child(SegmentedControl::new(&["Whole face", "Where I clicked"], Some(usize::from(f.spot))).key(format!("spot-{i}")).label("Where on the face").width(None).on_pick(move |s: &mut App, on, _| push(s, i, |f| { f.spot = on == 1; true })).build(kit())));
    }
    out.push(part("Safety", None, vec![choice("Safety", &api::number(loads.safety), [("2", "2×", ""), ("3", "3×", ""), ("4", "4×", "")], |s, id| load(s, json!({ "safety": id.parse::<f64>().unwrap_or(3.0) })))]));
    out
}

/// The colour of a value on its scale.
fn shade(scale: &Scale, value: f64) -> Color {
    let colors: Vec<[u8; 3]> = scale.colors.iter().filter_map(|c| u32::from_str_radix(c.trim_start_matches('#'), 16).ok()).map(|c| { let [_, r, g, b] = c.to_be_bytes(); [r, g, b] }).collect();
    if colors.len() < 2 { return INK_3; }
    let at = ((value - scale.low) / (scale.high - scale.low).max(1e-9)).clamp(0.0, 1.0) * (colors.len() - 1) as f64;
    let i = (at as usize).min(colors.len() - 2);
    let c: [u8; 3] = std::array::from_fn(|n| (f64::from(colors[i][n]) + (f64::from(colors[i + 1][n]) - f64::from(colors[i][n])) * (at - i as f64)).round() as u8);
    Color::srgb_u8(c[0], c[1], c[2])
}
/// What the stress analysis found: the scale of the picture on screen, how much holds, and the zones.
fn found(p: &Room, loads: &Loads, f: &Infill) -> Vec<El> {
    let (scale, unit) = if p.dense { (&f.scales.infill, "%") } else { (&f.scales.stress, " MPa") };
    let bar = row().w_full().h(8.0).radius(4.0).clip_soft(0.0).children((0..64).map(|i| el().grow(1.0).h_full().fill(shade(scale, scale.low + (scale.high - scale.low) * f64::from(i) / 63.0))));
    let mut picture = col().key("film").w_full().gap(8.0)
        .child(choice("Film", if p.dense { "infill" } else { "stress" }, [("stress", "Stress", ""), ("infill", "Infill", "")], |s, id| { s.results.prints.dense = id == "infill"; sync(s); }))
        .child(bar).child(row().w_full().child(say(format!("{}{unit}", api::number(scale.low)), 12.0, INK_3)).child(el().grow(1.0)).child(say(format!("{}{unit}", api::number(scale.high)), 12.0, INK_3)));
    if !p.dense {
        let larger = if scale.larger > 1.0 { format!(" Bending is drawn {}× larger.", api::number(scale.larger)) } else { String::new() };
        picture = picture.child(say(format!("The plastic gives at {} MPa.{larger}", api::number(scale.limit)), 12.0, INK_4).wrap().w_full());
    }
    let enough = 0.9 * loads.safety;
    let cells = |a: El, b: El, c: El| row().w_full().center_y().child(a.grow(1.0)).child(row().w(76.0).child(el().grow(1.0)).child(b)).child(row().w(76.0).child(el().grow(1.0)).child(c));
    let mut table = col().key("holds").w_full().child(cells(say("Holds the load", 12.0, INK_3), say("Optimized", 12.0, INK_3), say("Even infill", 12.0, INK_3).help("The same plastic, spread evenly")).pb(6.0));
    for (name, now, even) in [("Infill", f.infill_holds, f.even_infill_holds), ("Walls", f.walls_hold, f.even_walls_hold)] {
        let color = if now >= enough { PASS } else if now >= 1.0 { WARN } else { FAIL };
        table = table.child(cells(say(name, 12.0, INK_2), text(format!("{now:.1}×")).font(TextStyle::new(12.0, 600.0)).color(color), say(format!("{even:.1}×"), 12.0, INK_3)).py(6.0).border_sides([1.0, 0.0, 0.0, 0.0], LINE));
    }
    let mut out = vec![picture, table];
    if f.walls_hold < enough { out.push(say("The walls give first. More infill does not help there: make the part thicker where it is red.", 12.0, WARN).wrap().w_full()); }
    else if f.infill_holds < enough { out.push(say("Even the densest infill is not enough here. Make the part thicker.", 12.0, WARN).wrap().w_full()); }
    let zones = f.zones.iter().map(|z| row().key(z.infill.to_string()).w_full().gap(8.0).center_y().child(say(format!("{}%", z.infill.round()), 12.0, INK).w(36.0))
        .child(el().grow(1.0).child(el().w((190.0 * z.share as f32).max(4.0)).h(8.0).radius(4.0).fill(shade(&f.scales.infill, z.infill)))).child(say(format!("{}%", (100.0 * z.share).round()), 12.0, INK_3).help("Share of the inside")));
    out.push(part("Zones", Some(say(format!("{}% on average", f.mean_infill.round()), 12.0, INK_3)), vec![col().w_full().gap(6.0).children(zones)]));
    out.push(say("Computed, not tested on a printed part.", 12.0, INK_4));
    out
}

/// What was sliced: how long, how much, and on what.
fn made(p: &Room, t: &Setup) -> Vec<El> {
    let Some(m) = p.made() else { return Vec::new() };
    let fact = |name: &str, words: &str| row().key(name.to_owned()).w_full().gap(8.0).child(say(name, 12.0, INK_3).w(76.0)).child(say(words, 12.0, INK).grow(1.0).min_w(0.0).wrap());
    let mut out = vec![
        col().w_full().gap(2.0).child(strong(time(m.seconds), 24.0)).child(say(format!("{:.1} g · {} m · {} layers", m.grams, api::number(m.meters), m.layers), 12.0, INK_3)),
        col().w_full().gap(6.0).child(fact("Printer", &t.printer)).child(fact("Material", &p.wish.material)).child(fact("Plate", &t.plate)),
    ];
    out.extend(m.warnings.iter().map(|w| say(w.clone(), 12.0, WARN).wrap().w_full()));
    out
}

/// The connected printer: what it is doing and, with a sliced part, the start. Before that, how to reach it.
fn machine(s: &App, t: &Setup, start: bool, layer: &mut Vec<El>) -> Vec<El> {
    let (p, m) = (&s.results.prints, &s.results.prints.machine);
    let wide = |b: El| b.h(34.0).w_full();
    let half = |b: El| b.h(34.0).grow(1.0);
    let lead = |words: &str| if start { primary(words) } else { quiet(words) };
    let wrong = (!m.error.is_empty()).then(|| say(m.error.clone(), 12.0, FAIL).wrap().w_full());
    if !p.links.contains_key(&p.wish.printer) {
        let Some(way) = way(p) else { return vec![say("This printer can't be started from here yet. Save the G-code instead.", 12.0, INK_3).wrap().w_full()] };
        if !m.open { return vec![wide(lead("Connect printer")).on_press(|s: &mut App, tx: &mut rune::Tx| { s.results.prints.machine.open = true; tx.focus_when_shown("address", false); })]; }
        type At = fn(&mut App) -> &mut TextEdit;
        let field = |key: &str, name: &str, hint: String, edit: &TextEdit, at: At, secret: bool| {
            let mut input = text_input(edit, TextStyle::new(12.0, 400.0)).key(key.to_owned()).label(name.to_owned()).placeholder(hint, INK_4).color(INK).grow(1.0).min_w(0.0).on_edit(at).on_submit(|s: &mut App, _: &mut rune::Tx| join(s));
            if secret { input = input.secure(); }
            line(name, row().w_full().h(32.0).px(10.0).center_y().radius(8.0).border(1.0, LINE_STRONG).fill(SURFACE_1).child(input))
        };
        let mut out = Vec::new();
        if t.ways.len() > 1 { out.push(pick(s, 5, "Type", &way.id, t.ways.iter().map(|w| (w.id.clone(), w.title.clone())).collect(), layer, |s, id| { let m = &mut s.results.prints.machine; (m.kind, m.port) = (id, TextEdit::default()); })); }
        out.push(field("address", "Address", "192.168.1.20".into(), &m.host, |s| &mut s.results.prints.machine.host, false));
        if !way.port.is_empty() { out.push(field("port", "Port", way.port.clone(), &m.port, |s| &mut s.results.prints.machine.port, false)); }
        out.push(field("key", &way.key, if way.must { "" } else { "Only if it has one" }.into(), &m.key, |s| &mut s.results.prints.machine.key, true));
        if way.id == "bambu" { out.push(field("serial", "Serial no.", String::new(), &m.serial, |s| &mut s.results.prints.machine.serial, false)); }
        out.extend(wrong);
        out.push(row().key("join").w_full().gap(6.0).child(half(lead(if m.busy { "Connecting" } else { "Connect" })).opacity(if m.busy { 0.5 } else { 1.0 }).on_press(join)).child(half(quiet("Cancel")).on_press(|s: &mut App| s.results.prints.machine = Machine::default())));
        out.push(say("The key stays on this computer.", 12.0, INK_4));
        return out;
    }

    let state = m.now.as_ref().map_or("", |n| n.state.as_str());
    let (word, color, mark): (String, Color, &'static Icon) = match state {
        "" => ("Looking".into(), INK_3, &CLOCK), "idle" | "cancelled" => ("Ready".into(), PASS, &CHECK), "finished" => ("Finished".into(), PASS, &CHECK), "printing" => ("Printing".into(), COPPER, &PRINTER), "paused" => ("Paused".into(), WARN, &PAUSE),
        "failed" => ("Failed".into(), FAIL, &ALERT), "offline" => ("Not reachable".into(), FAIL, &WIFI_OFF), other => (api::upper(other), INK_3, &CLOCK),
    };
    let works = matches!(state, "printing" | "paused");
    let mut head = row().key("state").w_full().center_y().child(pill(color, mark, word)).child(el().grow(1.0));
    let mut out = Vec::new();
    if let (true, Some(n)) = (works, &m.now) {
        let done = n.percent.unwrap_or(0.0);
        head = head.child(say(format!("{}%{}", done.round(), n.left_s.filter(|l| *l > 0.0).map_or_else(String::new, |l| format!(" · {} left", time(l)))), 12.0, INK_3));
        out.extend([head, Progress::new(Some(done as f32 / 100.0)).height(6.0).color(COPPER).track_color(SURFACE_3).build(kit())]);
    } else {
        if !start { head = head.child(row().key("unlink").role("button").label("Disconnect").child(say("Disconnect", 12.0, INK_4)).on_press(|s: &mut App| { let body = json!({ "printer": s.results.prints.wish.printer }); ask(s, "/api/printers/unlink".into(), body); })); }
        out.push(head);
    }
    if let Some(n) = &m.now {
        if n.nozzle.is_some() || n.bed.is_some() { out.push(say(format!("Nozzle {} °C · Bed {} °C", n.nozzle.unwrap_or(0.0).round(), n.bed.unwrap_or(0.0).round()), 12.0, INK_3)); }
        out.extend(n.problems.iter().map(|w| say(w.clone(), 12.0, WARN).wrap().w_full()));
    }
    out.extend(wrong);
    match m.asks {
        Some(what) => {
            let (question, yes, no) = match what { Ask::Start => (format!("Is the plate empty, and is it the {}?", t.plate), "Yes, start", "Not yet"), Ask::Stop => ("Stop this print? It can't go on afterwards.".into(), "Stop print", "Keep printing") };
            out.push(text(question).font(TextStyle::new(12.0, 500.0)).color(INK).wrap().w_full());
            out.push(row().key("asks").w_full().gap(6.0).child(half(primary(yes)).opacity(if m.busy { 0.5 } else { 1.0 }).on_press(move |s: &mut App| match what {
                Ask::Start => if let Some(to) = path(s, "/send") { ask(s, to, json!({})) },
                Ask::Stop => { let body = json!({ "printer": s.results.prints.wish.printer }); ask(s, "/api/printers/stop".into(), body) }
            })).child(half(quiet(no)).on_press(|s: &mut App| { let m = &mut s.results.prints.machine; (m.asks, m.error) = (None, String::new()); })));
        }
        None if works => out.push(wide(quiet("Stop")).on_press(|s: &mut App| s.results.prints.machine.asks = Some(Ask::Stop))),
        None if start => {
            let can = !matches!(state, "" | "offline");
            let mut go = wide(primary("Print")).key("start").opacity(if can { 1.0 } else { 0.5 });
            if can { go = go.on_press(|s: &mut App| s.results.prints.machine.asks = Some(Ask::Start)); }
            out.push(go);
        }
        None => {}
    }
    out
}

/// The one thing to do next, and what stands in its way.
fn foot(s: &App, wrong: String, layer: &mut Vec<El>) -> El {
    let p = &s.results.prints;
    let words = |words: String, color| say(words, 12.0, color).wrap().w_full();
    let wide = |b: El| b.h(34.0).w_full();
    let mut out = Vec::new();
    let step_ = p.step();
    if let (Step::Setup, Some(t), true) = (step_, &p.setup, wrong.is_empty()) {
        if !t.fits { out.push(words(t.why_not.clone().unwrap_or_default(), FAIL)); }
        else if p.how.supports == "none" && t.overhang_mm2 >= 1.0 { out.push(words(format!("{} mm² hang over without support.", thousands(t.overhang_mm2.round())), WARN)); }
    }
    if !wrong.is_empty() { out.push(words(wrong.clone(), FAIL)); }
    match (step_, &p.setup) {
        (Step::Printer, Some(t)) if wrong.is_empty() && t.printer == p.wish.printer => {
            out.extend(machine(s, t, false, layer));
            out.push(wide(primary("Next")).on_press(|s: &mut App| step(s, Step::Setup)));
        }
        (Step::Printer, _) if p.busy => out.push(row().gap(8.0).center_y().child(dialogs::spinner(13.0)).child(say("Loading", 12.0, INK_3))),
        (Step::Setup | Step::Loads, Some(_)) if p.running() || p.busy => out.push(row().h(34.0).w_full().gap(8.0).center().child(dialogs::spinner(13.0)).child(say(if p.running() { "Slicing" } else { "Placing" }, 12.0, INK_3))),
        (Step::Loads, Some(_)) if p.solving() => {
            let (share, stage) = p.study.as_ref().map_or((0.0, ""), |j| (j.share, j.stage.as_str()));
            out.extend([Progress::new(Some(share as f32)).height(6.0).color(COPPER).track_color(SURFACE_3).build(kit()), say(stage, 12.0, INK_3)]);
        }
        (Step::Loads, Some(_)) if p.found().is_none() => {
            let (held, pushed) = p.loads.as_ref().map_or((false, false), |l| (!l.held.is_empty(), !l.forces.is_empty()));
            let next = !p.push && !pushed;
            let can = held && (next || pushed);
            let mut go = wide(primary(if next { "Next" } else { "Optimize infill" })).opacity(if can { 1.0 } else { 0.5 });
            if can { go = go.on_press(move |s: &mut App| if next { s.results.prints.push = true } else { optimize(s) }); }
            out.push(go);
        }
        (Step::Setup | Step::Loads, Some(t)) => {
            let can = t.fits && p.error.is_empty();
            let next = p.how.optimized && step_ == Step::Setup;
            let mut go = wide(primary(if next { "Next" } else { "Slice" })).opacity(if can { 1.0 } else { 0.5 });
            if can { go = go.on_press(move |s: &mut App| if next { step(s, Step::Loads) } else { slice(s) }); }
            out.push(go);
            if step_ == Step::Loads { out.push(wide(quiet("Change loads")).on_press(|s: &mut App| { let p = &mut s.results.prints; (p.study, p.job) = (None, None); sync(s); })); }
        }
        (Step::Print, Some(t)) => {
            out.extend(machine(s, t, true, layer));
            let name = format!("{}.gcode", t.part);
            out.push(wide(quiet("Save G-code")).on_press(move |s: &mut App, tx: &mut rune::Tx| if let Some(url) = path(s, "/print.gcode") { results::save(s, &format!("{}{url}", api::base()), &name, tx) }));
        }
        _ => {}
    }
    if out.is_empty() { return el().key("print-foot").on_layout(|s: &mut App, _| s.results.prints.foot = 0.0); }
    col().key("print-foot").w_full().padding(12.0).gap(10.0).border_sides([1.0, 0.0, 0.0, 0.0], LINE).on_layout(|s: &mut App, [_, _, _, h]| s.results.prints.foot = h).children(out)
}

/// Whether this page stands in place of the model `file`.
pub fn here(s: &App, file: &str) -> bool {
    s.tab == Tab::Viewer && s.results.prints.file.as_deref() == Some(file)
}
pub fn shown(s: &App, run: &Run) -> bool {
    viewer::shown(&s.results, run).is_some_and(|f| here(s, &f))
}

/// For headless pictures: `OPENVERTICAL_VIEW=assembly.glb,print` sets it up, `…,print,slice` slices it, `…,print,printer` opens the first step and `…,connect` the form in it. `…,print,loads` shows the loads the part has, `…,infill` computes with them, and `…,map` shows the infill.
#[cfg(debug_assertions)]
pub fn stand(s: &mut App) {
    let wanted = std::env::var("OPENVERTICAL_VIEW").unwrap_or_default();
    let words: Vec<&str> = wanted.split(',').collect();
    if words.get(1) != Some(&"print") { return; }
    s.results.pane = [420.0, 620.0];
    enter(s, words[0].to_owned());
    s.results.prints.more = words.contains(&"more");
    (s.results.prints.choosing, s.results.prints.machine.open) = (words.contains(&"printer"), words.contains(&"connect"));
    let p = &mut s.results.prints;
    (p.how.optimized, p.push, p.dense) = (["loads", "optimized"].iter().any(|w| words.contains(w)), words.contains(&"push"), words.contains(&"map"));
    if words.contains(&"loads") { step(s, Step::Loads); }
    if words.contains(&"infill") { optimize(s); }
    if words.contains(&"slice") { slice(s); }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_setup_is_read_and_the_film_takes_its_place() {
        let told: Setup = serde_json::from_value(json!({ "key": "k", "part": "Lid", "parts": ["Lid"], "materials": ["PLA"], "plate": "A", "plates": ["A"], "part_mm": [1.0, 2.0, 3.0], "layer_mm": 0.2,
            "infill_percent": 15, "strength_percent": 91, "ways": [{ "id": "octoprint", "title": "OctoPrint", "port": "80", "key": "API key", "must": true }], "turn": [1, 0, 0, 0, 1, 0, 0, 0, 1], "fits": true, "why_not": null, "overhang_mm2": 0, "printer": "P", "bed_mm": [256, 256, 256] })).unwrap();
        let mut p = Room { file: Some("cad.glb".into()), setup: Some(told), ..Room::default() };
        assert!(p.setting());
        p.job = serde_json::from_value(json!({ "status": "running", "error": null, "result": null })).unwrap();
        assert!(p.setting() && p.running());
        p.job = serde_json::from_value(json!({ "status": "done", "error": null, "result": { "seconds": 4080, "grams": 29.2, "meters": 9.63, "layers": 143, "warnings": [], "before": "" } })).unwrap();
        assert_eq!((p.scene(), p.setting(), p.made().map(|m| time(m.seconds))), (Some("print.glb"), false, Some("1 h 8 min".into())));
        // Optimized infill puts its step in between: what was clicked, then what was computed.
        (p.job, p.how.optimized, p.loading, p.wish.printer) = (None, true, true, "P".into());
        assert_eq!((p.step(), p.scene(), p.setting()), (Step::Loads, None, false));
        p.loads = serde_json::from_value(json!({ "held": [2], "forces": [{ "face": 4, "click": [1, 2, 3], "spot": false, "direction": "in", "flat": true, "newtons": 50, "at": [1, 2, 3], "way": [0, 0, -1], "into": true }], "safety": 3, "version": "a" })).unwrap();
        assert_eq!((p.scene(), p.setting()), (Some("loads.glb"), true));
        let scale = json!({ "low": 0, "high": 10, "colors": ["#000000", "#ffffff"] });
        p.study = serde_json::from_value(json!({ "status": "done", "error": null, "result": { "zones": [{ "infill": 10, "share": 0.8 }], "mean_infill": 14.2, "infill_holds": 3.1, "walls_hold": 5, "even_infill_holds": 1.2, "even_walls_hold": 5, "scales": { "stress": scale, "infill": scale } } })).unwrap();
        assert_eq!((p.scene(), p.setting()), (Some("infill_stress.glb"), false));
        let grey = shade(&p.found().unwrap().scales.stress, 5.0);
        assert_eq!((grey, shade(&p.found().unwrap().scales.stress, 99.0)), (Color::srgb_u8(128, 128, 128), Color::srgb_u8(255, 255, 255)));
        assert!(same_scene("a/print_setup.glb", "a/loads.glb") && same_scene("a/infill_map.glb", "a/infill_stress.glb") && !same_scene("a/print.glb", "a/loads.glb"));
        assert_eq!((time(20.0), time(3540.0), time(3600.0)), ("1 min".into(), "59 min".into(), "1 h 0 min".into()));
        assert_eq!((thousands(20.0), thousands(1248.0), thousands(1002003.0)), ("20".into(), "1,248".into(), "1,002,003".into()));
    }

    /// From two clicks to a sliced part with its infill where the load goes, against a running service like the test below.
    #[test]
    #[ignore = "Provide OPENVERTICAL_URL and OPENVERTICAL_RUN"]
    fn faces_are_clicked_and_the_infill_follows_the_load() {
        let mut s = App { run: api::get(&format!("/api/goal-runs/{}", std::env::var("OPENVERTICAL_RUN").unwrap())).ok(), tab: Tab::Viewer, ..App::default() };
        let file = std::env::var("OPENVERTICAL_VIEW").unwrap_or_else(|_| "assembly.glb".into());
        (s.results.wait, s.results.pane, s.results.view) = (true, [400.0, 600.0], Some(file.clone()));
        enter(&mut s, file);
        set(&mut s, |h| h.optimized = true);
        step(&mut s, Step::Loads);
        load(&mut s, json!({ "held": [], "forces": [] }));
        let seen = |s: &App| s.results.model.as_ref().map(|(url, m)| { assert!(m.is_ok()); url.rsplit('/').next().unwrap().to_owned() }).unwrap();
        assert_eq!((seen(&s), s.results.prints.error.as_str()), ("loads.glb".into(), ""));
        let hits: Vec<_> = (0..60).flat_map(|y| (0..40).map(move |x| [x as f32 * 10.0, y as f32 * 10.0])).filter_map(|at| viewer::under(&s.results, at, [400.0, 600.0])).filter(|h| h.1.starts_with("Face ")).collect();
        let low = hits.iter().min_by(|a, b| a.0[0].total_cmp(&b.0[0])).unwrap();
        let high = hits.iter().filter(|h| h.1 != low.1).max_by(|a, b| a.0[0].total_cmp(&b.0[0])).unwrap();
        touch(&mut s, &low.1, low.0);
        s.results.prints.push = true;
        touch(&mut s, &high.1, high.0);
        push(&mut s, 0, |f| { f.newtons = 80.0; f.direction = "-z".into(); true });
        let l = s.results.prints.loads.as_ref().unwrap();
        assert_eq!((l.held.len(), l.forces.len(), l.forces[0].newtons), (1, 1, 80.0));
        optimize(&mut s);
        assert_eq!((seen(&s), s.results.prints.error.as_str()), ("infill_stress.glb".into(), ""));
        let f = s.results.prints.found().unwrap();
        assert!(f.infill_holds >= f.even_infill_holds && !f.zones.is_empty(), "{} {}", f.infill_holds, f.even_infill_holds);
        slice(&mut s);
        assert_eq!((seen(&s), s.results.prints.step()), ("print.glb".into(), Step::Print));
        step(&mut s, Step::Loads);
        assert_eq!(seen(&s), "infill_stress.glb", "going back does not compute again");
        push(&mut s, 0, |_| false);
        assert_eq!((seen(&s), s.results.prints.found().is_none(), s.results.prints.loads.as_ref().unwrap().forces.len()), ("loads.glb".into(), true, 0));
    }

    /// The way through the page, against a running service: `OPENVERTICAL_URL`, and `OPENVERTICAL_RUN` with an `assembly.glb`.
    #[test]
    #[ignore = "Provide OPENVERTICAL_URL and OPENVERTICAL_RUN"]
    fn a_part_is_turned_sliced_and_set_up_again() {
        let mut s = App { run: api::get(&format!("/api/goal-runs/{}", std::env::var("OPENVERTICAL_RUN").unwrap())).ok(), tab: Tab::Viewer, ..App::default() };
        (s.results.wait, s.results.pane, s.results.view) = (true, [400.0, 600.0], Some("assembly.glb".into()));
        let on_screen = |s: &App| { let (url, model) = s.results.model.as_ref().unwrap(); assert!(model.is_ok()); url.rsplit('/').next().unwrap().to_owned() };
        results::sync(&mut s);
        assert_eq!(on_screen(&s), "assembly.glb");

        enter(&mut s, "assembly.glb".into());
        assert_eq!((on_screen(&s), s.results.prints.error.as_str()), ("print_setup.glb".into(), ""));
        s.results.eye.turn = 1.0;
        let hit = (0..60).flat_map(|y| (0..40).map(move |x| [x as f32 * 10.0, y as f32 * 10.0])).filter_map(|at| viewer::under(&s.results, at, [400.0, 600.0])).collect::<Vec<_>>();
        let was = s.results.prints.setup.as_ref().unwrap().turn.clone();
        let (bed, _) = hit.iter().find(|h| h.1 == "Build plate").map(|h| (h.0, 0)).unwrap();
        touch(&mut s, "Build plate", bed);
        assert_eq!(s.results.prints.setup.as_ref().unwrap().turn, was);
        let side = hit.iter().find(|h| h.1 == "Part").unwrap().0;
        touch(&mut s, "Part", side);
        assert_ne!(s.results.prints.setup.as_ref().unwrap().turn, was);
        assert_eq!((s.results.eye.turn, on_screen(&s)), (1.0, "print_setup.glb".into()), "the view stays while the part turns");

        let facts = |s: &App| { let p = &s.results.prints; assert_eq!(p.error, ""); let t = p.setup.as_ref().unwrap(); (t.part_mm.clone(), t.layer_mm, t.strength_percent) };
        assert!(s.results.prints.up.is_empty(), "a face was clicked, so it is neither the strongest nor the one with the least support");
        turn(&mut s, "x");
        let tilted = facts(&s);
        turn(&mut s, "strong");
        let best = facts(&s);
        assert!(best.2 >= tilted.2 && s.results.prints.up == "strong", "{best:?} {tilted:?}");
        s.results.prints.wish.scale = 50;
        s.results.prints.wish.quality = "fine".into();
        again(&mut s);
        let small = facts(&s);
        assert!((small.0[0] * 2.0 - best.0[0]).abs() < 0.1 && small.1 < best.1, "{small:?} {best:?}");

        s.results.prints.wish.copies = 3;
        again(&mut s);
        slice(&mut s);
        assert_eq!((on_screen(&s), s.results.prints.made().is_some_and(|m| m.grams > 0.0)), ("print.glb".into(), true));
        // Only a printer that is simulated on this computer is started by a test.
        let at_home = |s: &App| s.results.prints.links.get(&s.results.prints.wish.printer).is_some_and(|l| l["host"] == "127.0.0.1");
        let doing = |s: &mut App| { std::thread::sleep(Duration::from_secs(3)); watch(s); s.results.prints.machine.now.as_ref().unwrap().state.clone() };
        if at_home(&s) {
            let to = path(&s, "/send").unwrap();
            ask(&mut s, to.clone(), json!({}));
            assert_eq!(s.results.prints.machine.error, "");
            assert_eq!(doing(&mut s), "printing");
            ask(&mut s, to, json!({}));
            assert_ne!(s.results.prints.machine.error, "", "a printer that is printing takes no second job");
            let printer = s.results.prints.wish.printer.clone();
            ask(&mut s, "/api/printers/stop".into(), json!({ "printer": printer }));
            assert_eq!(s.results.prints.machine.error, "");
            assert_ne!(doing(&mut s), "printing");
        }
        set(&mut s, |h| h.brim = "on");
        assert_eq!(on_screen(&s), "print_setup.glb");
        leave(&mut s);
        results::sync(&mut s);
        assert_eq!(on_screen(&s), "assembly.glb");
    }
}
