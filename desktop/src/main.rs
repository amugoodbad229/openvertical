//! OpenVertical as a desktop app: one window over the local engineering service.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod api;
mod bots;
mod cameras;
mod canvas;
mod chat;
mod clikit;
mod dialogs;
mod flow;
mod graphs;
mod here;
mod learn;
mod look;
mod capture;
mod model;
mod motion;
mod prints;
mod recording;
mod picker;
mod player;
mod results;
mod setup;
mod teardown;
mod ui;
mod usage;
mod viewer;
mod wall;
mod web;

use std::collections::{HashMap, HashSet};
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;

use api::{By, Model, Run, Saved, Service, Stage};
use here::{Agent, State};
use look::*;
use rune::{AppHandle, AppSpec, ClipboardContent, Cx, El, Image, ScrollSpec, TextEdit, TextStyle, col, el, icon, row, text, text_input};
use rune_kit::{Placement, Popover, ZoomPan};
use serde_json::{Value, json};
use ui::*;

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Tab {
    /// The simulations, the checks and the workflow at once.
    #[default]
    Overview,
    Workflow,
    Viewer,
    Data,
    Checks,
    Files,
    Report,
}
impl Tab {
    pub const ALL: [Tab; 7] = [Tab::Overview, Tab::Workflow, Tab::Viewer, Tab::Data, Tab::Checks, Tab::Files, Tab::Report];
    /// Models, simulations and plots are on screen.
    pub fn views(self) -> bool {
        matches!(self, Tab::Overview | Tab::Viewer)
    }
}

/// What the background reader should be reading, shared with the window.
#[derive(Default)]
struct Watch {
    wanted: Mutex<Wanted>,
    changed: Condvar,
}
#[derive(Clone, Default, PartialEq)]
struct Wanted {
    run: String,
    agents: bool,
}

/// A file waiting to go with the next message. It is sent to the service at once, so sending the message is instant.
pub struct Attached {
    pub key: u64,
    pub name: String,
    pub size: String,
    /// None until the service has it; Err says in words why it never will.
    pub id: Result<Option<String>, String>,
    pub picture: Option<Image>,
}

fn size(bytes: u64) -> String {
    if bytes < 1_000_000 { format!("{} KB", (bytes / 1000).max(1)) } else { format!("{:.1} MB", bytes as f64 / 1e6) }
}

pub struct App {
    handle: Option<AppHandle<App>>,
    watch: Arc<Watch>,
    service: Arc<Service>,
    pub trouble: Option<String>,
    pub runs: Option<Vec<Run>>,
    /// The open run. Empty: writing a new goal.
    selected: String,
    pub run: Option<Run>,
    /// Learn's own talk, while no goal is on screen.
    pub home: Run,
    pub agents: Vec<Agent>,
    /// What every agent offers, in the order it is listed: the short list first, then what a search also finds.
    pub models: Vec<Model>,
    /// The engineering tools, which install themselves while the app is already in use.
    pub tools: Vec<api::Tool>,
    /// One-by-one animated Toolbox showcase state: manual pin, auto-cycle slot, and optional full-grid toggle.
    pub tool_pick: Option<usize>,
    pub tool_slot: usize,
    pub tools_expanded: bool,
    asked: HashSet<String>,
    pub update: Option<api::Update>,
    /// The tools that were asked to update.
    pub updating: bool,
    /// What this computer is and computes with (OS, CPU, GPU, RAM).
    pub machine: here::Machine,
    pub gpu_checked: bool,
    pub saved: Saved,
    pub tab: Tab,
    /// Which of the stacked agents the pointer is on.
    pub crew: Option<usize>,
    sidebar: bool,
    run_list: bool,
    setup: bool,
    /// Past the opening screen, which shows the agents and the computer at every start.
    pub entered: bool,
    /// It was there long enough to read.
    seen: bool,
    search: TextEdit,
    pub goal: TextEdit,
    /// Ways to build it that the person does not want tried.
    pub dropped: HashSet<String>,
    /// The answers picked so far, by their questions.
    pub picks: HashMap<String, String>,
    /// The ones in the person's own words. They count more. `""` is what to change about a plan.
    pub own: HashMap<String, TextEdit>,
    /// Which of the questions is on screen.
    pub asked_at: usize,
    /// Whether the window for questions about the work is open, what is written there, and when the last answer came.
    pub learning: bool,
    pub told: Option<std::time::Instant>,
    pub question: TextEdit,
    pub files: Vec<Attached>,
    next_file: u64,
    pub dropping: bool,
    pub sending: bool,
    pub notes: HashMap<String, String>,
    pub unfolded: HashSet<String>,
    pub picker: picker::Picker,
    pub pending_link: Option<String>,
    // Workflow
    pub zoom: ZoomPan,
    pub pane: [f32; 2],
    pub stage: Option<Stage>,
    pub open: Option<usize>,
    /// The card of the workflow under the pointer.
    pub over: String,
    pub results: results::Results,
    pub page: web::Page,
    pub motion: motion::Room,
    pub usage: usage::Room,
    pub cameras: cameras::Room,
}

impl Default for App {
    fn default() -> Self {
        App {
            handle: None, watch: Arc::default(), service: Arc::default(), trouble: None, runs: None, selected: String::new(), run: None, home: Run { id: api::HOME.into(), status: "answered".into(), ..Run::default() }, agents: here::agents(), models: Vec::new(), tools: api::Tool::all(), tool_pick: None, tool_slot: 0, tools_expanded: false, asked: HashSet::new(), update: None, updating: false, machine: here::machine_fast(), gpu_checked: false,
            saved: Saved::load(), tab: Tab::default(), crew: None, sidebar: true, run_list: false, setup: false, entered: false, seen: false,
            search: TextEdit::default(), goal: TextEdit::default(), files: Vec::new(), next_file: 0, dropping: false, sending: false,
            notes: HashMap::new(), unfolded: HashSet::new(), picker: picker::Picker::default(), pending_link: None, dropped: HashSet::new(), picks: HashMap::new(), own: HashMap::new(), asked_at: 0, learning: false, told: None, question: TextEdit::default(), zoom: canvas::from_the_top(),
            pane: [680.0, 520.0], stage: None, open: None, over: String::new(), results: results::Results::default(), page: web::Page::default(), motion: motion::Room::default(), usage: usage::Room::default(), cameras: cameras::Room::default(),
        }
    }
}

impl App {
    /// What is written now starts a new goal.
    pub fn composing(&self) -> bool {
        self.selected.is_empty() || self.aside()
    }
    /// The page that is not about a goal, as the service calls it.
    pub fn place(&self) -> &'static str {
        if self.motion.here { "motion" } else if self.usage.here { "usage" } else if self.cameras.here { "cameras" } else { "" }
    }
    /// A page that is not about a goal is on screen.
    pub fn aside(&self) -> bool {
        !self.place().is_empty()
    }
    pub fn usable(&self) -> Vec<&Agent> {
        self.agents.iter().filter(|a| a.ready()).collect()
    }
    /// Whether an agent may still turn up.
    pub fn looking(&self) -> bool {
        self.agents.iter().any(|a| a.state == State::Checking)
    }
    /// How the installation is going, until it is over.
    pub fn installing(&self) -> Option<String> {
        if self.trouble.is_some() || !self.tools.iter().any(api::Tool::coming) {
            return None;
        }
        let wanted = self.tools.iter().filter(|t| !t.is("unsupported")).count();
        let ready = self.tools.iter().filter(|t| t.is("ready")).count();
        Some(if self.runs.is_none() { "Starting the service".into() } else { format!("Setting up tools, {ready} of {wanted}") })
    }
    pub fn agent(&self) -> String {
        let mut own = self.agents.iter().filter(|a| a.id == self.saved.agent && (a.ready() || a.state == State::Checking));
        own.next().or(self.usable().first().copied()).map_or("claude", |a| a.id).to_owned()
    }
    pub fn agent_label(&self, id: &str) -> String {
        self.agents.iter().find(|a| a.id == id).map_or("The agent", |a| a.label).to_owned()
    }
    /// The model that does the next piece of work, as far as it is known yet.
    pub fn model(&self) -> Option<&Model> {
        let agent = self.agent();
        let mut own = self.models.iter().filter(|m| m.agent == agent);
        // Until the agent has listed its models, the last one it worked with.
        own.clone().find(|m| m.id == self.saved.model).or_else(|| own.find(|m| m.default)).or(self.saved.last.as_ref().filter(|m| m.agent == agent))
    }
    /// Who does the next piece of work, for the service. An empty model leaves it to the agent.
    pub fn worker(&self) -> (String, String) {
        let agent = self.agent();
        // Before the list has arrived, the model saved last time still counts.
        let saved = if agent == self.saved.agent { self.saved.model.clone() } else { String::new() };
        self.model().map_or((agent, saved), |m| (m.agent.clone(), m.id.clone()))
    }
    pub fn by(&self) -> By {
        self.model().map_or_else(|| By { label: "Finding models".into(), maker: None }, |m| m.by.clone())
    }
    /// The opening screen: always there at the start, and again when asked for.
    fn asking(&self) -> bool {
        self.setup || !self.entered
    }
    pub fn choose_model(&mut self, agent: &str, model: &str) {
        (self.saved.agent, self.saved.model) = (agent.to_owned(), model.to_owned());
        self.remember();
    }
    /// How hard the next piece of work is thought about. Empty leaves it to the model.
    pub fn effort(&self) -> String {
        let Some(m) = self.model() else { return String::new() };
        if self.modes().iter().any(|m| m == "ultracode") {
            return "xhigh".into(); // it runs at one level only
        }
        self.saved.levels.get(&m.key()).filter(|e| m.efforts.contains(e)).unwrap_or(&m.effort).clone()
    }
    /// The level belongs to the model: each one remembers its own.
    pub fn think(&mut self, effort: &str) {
        if let Some(key) = self.model().map(Model::key) {
            if let Some(on) = self.saved.modes.get_mut(&key) { on.retain(|m| m != "ultracode"); }
            self.saved.levels.insert(key, effort.to_owned());
            self.saved.store();
        }
    }
    /// What is on beside the level, of what the model offers.
    pub fn modes(&self) -> Vec<String> {
        let Some(m) = self.model() else { return Vec::new() };
        self.saved.modes.get(&m.key()).into_iter().flatten().filter(|id| m.modes.contains(id)).cloned().collect()
    }
    pub fn toggle(&mut self, mode: &str) {
        let Some(key) = self.model().map(Model::key) else { return };
        let on = self.saved.modes.entry(key).or_default();
        if on.iter().any(|m| m == mode) { on.retain(|m| m != mode) } else { on.push(mode.to_owned()) }
        self.saved.store();
    }
    pub fn star(&mut self, key: &str) {
        if self.saved.stars.iter().any(|k| k == key) { self.saved.stars.retain(|k| k != key) } else { self.saved.stars.push(key.to_owned()) }
        self.saved.store();
    }
    pub fn enter(&mut self, tx: &mut rune::Tx) {
        (self.setup, self.entered) = (false, true);
        if !self.usable().is_empty() && !self.saved.welcomed {
            self.saved.welcomed = true;
            self.saved.store();
        }
        if self.composing() {
            tx.focus_when_shown("goal", false);
        }
        self.look();
    }

    /// An agent has said whether it is signed in. A new one is asked for its models.
    fn heard(&mut self, id: &'static str, state: State, tx: &mut rune::Tx) {
        let Some(agent) = self.agents.iter_mut().find(|a| a.id == id) else { return };
        agent.state = state;
        if state == State::Ready && self.asked.insert(id.into()) {
            let service = self.service.clone();
            let ask = move || service.ensure().and_then(|()| api::models(id));
            self.away(move || ask().or_else(|_| { std::thread::sleep(std::time::Duration::from_secs(3)); ask() }), move |s, answer| match answer {
                Ok(models) => s.offer(models),
                Err(_) => { s.asked.remove(id); }
            });
        }
        self.move_on(tx);
    }
    /// The first start waits for its button. Later ones go to the work by themselves.
    fn move_on(&mut self, tx: &mut rune::Tx) {
        if self.seen && !self.entered && !self.setup && self.saved.welcomed && !self.usable().is_empty() {
            self.enter(tx);
        }
    }
    fn remember(&mut self) {
        self.saved.last = self.model().cloned();
        self.saved.store();
    }
    fn offer(&mut self, models: Vec<Model>) {
        self.models.extend(models);
        let place = |id: &str| self.agents.iter().position(|a| a.id == id);
        self.models.sort_by_key(|m| (!m.top, place(&m.agent)));
        self.remember();
    }

    pub fn show(&mut self, id: &str, tab: Option<Tab>) {
        if self.motion.here { motion::leave(self); }
        if self.usage.here { usage::leave(self); }
        if self.cameras.here { cameras::leave(self); }
        cameras::glance(self);
        if self.selected != id {
            self.stage = None;
            self.open = None;
            self.asked_at = 0;
            self.zoom = canvas::from_the_top();
            self.results.leave();
            if self.run.as_ref().is_some_and(|r| r.id != id) {
                // Another run of the same goal keeps the conversation on screen while it loads.
                let same = self.run.as_ref().is_some_and(|r| r.runs.iter().any(|other| other.id == id));
                if !same {
                    self.run = None;
                }
            }
        }
        self.selected = id.to_owned();
        if let Some(tab) = tab {
            self.tab = tab;
        }
        self.look();
        results::sync(self);
    }

    /// Tells the reader what is on screen now, and wakes it if that changed.
    pub fn look(&self) {
        let wanted = Wanted { run: if self.composing() { api::HOME.into() } else { self.selected.clone() }, agents: self.asking() || self.run.as_ref().is_some_and(Run::signed_out) };
        let mut held = self.watch.wanted.lock().unwrap();
        if *held != wanted {
            *held = wanted;
            self.watch.changed.notify_all();
        }
    }

    /// Runs `work` away from the window and hands its answer back.
    pub fn away<T: Send + 'static>(&self, work: impl FnOnce() -> T + Send + 'static, then: impl FnOnce(&mut App, T) + Send + 'static) {
        let Some(handle) = self.handle.clone() else { return };
        std::thread::spawn(move || {
            let answer = work();
            handle.update(move |s, _| then(s, answer));
        });
    }

    /// Posts to a run and shows what went wrong beside it.
    pub fn tell(&mut self, run: &str, action: &str, body: Value) {
        let (id, path) = (run.to_owned(), format!("/api/goal-runs/{run}/{action}"));
        self.notes.remove(run);
        let watch = self.watch.clone();
        self.away(move || api::post(&path, &body), move |s, answer| {
            if let Err(e) = answer {
                s.notes.insert(id, e);
            }
            watch.changed.notify_all();
        });
    }

    pub fn sign_in(&mut self, id: &str) {
        let Some(agent) = self.agents.iter().find(|a| a.id == id) else { return };
        let note = match here::sign_in(agent) {
            Ok(true) => "Finish signing in in the new window.".into(),
            Ok(false) => format!("Run \"{}\" in a terminal to sign in.", agent.command()),
            Err(e) => e,
        };
        self.notes.insert(id.into(), note);
    }

    fn attach(&mut self, name: String, bytes: u64, read: impl FnOnce() -> Result<Vec<u8>, String> + Send + 'static) {
        self.next_file += 1;
        let (key, sent) = (self.next_file, name.clone());
        self.files.push(Attached { key, name, size: size(bytes), id: Ok(None), picture: None });
        self.away(move || {
            let content = read()?;
            let picture = results::pictured(&sent).then(|| content.clone());
            Ok((api::upload(&sent, content)?, picture))
        }, move |s, answer: Result<_, String>| {
            let picture = answer.as_ref().ok().and_then(|(_, picture)| Some(s.results.cache.as_ref()?.load(picture.clone()?)));
            if let Some(f) = s.files.iter_mut().find(|f| f.key == key) {
                f.picture = picture;
                f.id = answer.map(|(id, _)| Some(id));
            }
        });
    }
    pub fn attach_files(&mut self, paths: &[std::path::PathBuf]) {
        self.dropping = false;
        for path in paths {
            let path = path.clone();
            let bytes = std::fs::metadata(&path).map_or(0, |m| m.len());
            self.attach(path.file_name().map_or("file".into(), |n| n.to_string_lossy().into_owned()), bytes, move || {
                if bytes > api::MAX_FILE { Err("Larger than 100 MB".into()) } else { std::fs::read(&path).map_err(|_| "Could not be read".into()) }
            });
        }
    }
    /// Takes copied files and pictures; plain text stays with the text field.
    pub fn paste(&mut self, content: &ClipboardContent) -> bool {
        if !content.files().is_empty() {
            self.attach_files(content.files());
        } else if let Some(image) = content.image().filter(|_| content.text().is_empty()) {
            let png = image.png().to_vec();
            self.attach("pasted.png".into(), png.len() as u64, move || Ok(png));
        } else {
            return false;
        }
        true
    }

    /// The open run, when it waits for the person. The message box then takes the answer.
    pub fn waiting(&self) -> Option<&Run> {
        self.run.as_ref().filter(|r| !self.composing() && r.status == "waiting")
    }
    /// The next question, or the work when that was the last one. An answer left empty is up to the agent.
    pub fn go_on(&mut self) {
        let Some(run) = self.waiting() else { return };
        let (id, asked) = (run.id.clone(), run.questions.iter().map(|q| q.text.clone()).collect::<Vec<_>>());
        let concepts: Vec<String> = run.concepts.iter().map(|c| c.name.clone()).filter(|name| !self.dropped.contains(name)).collect();
        if concepts.is_empty() && !run.concepts.is_empty() {
            return;
        }
        if self.asked_at + 1 < asked.len() {
            self.asked_at += 1;
            return;
        }
        let answers: Vec<String> = asked.iter().map(|q| self.answer(q)).collect();
        let (change, (agent, model)) = (self.answer(""), self.worker());
        self.own.clear();
        self.picks.clear();
        self.dropped.clear();
        self.asked_at = 0;
        self.tell(&id, "approve", json!({ "answers": answers, "change": change, "agent": agent, "model": model, "effort": self.effort(), "modes": self.modes(), "concepts": concepts }));
    }
    pub fn answer(&self, question: &str) -> String {
        let own = self.own.get(question).map_or("", |t| t.text.trim());
        if own.is_empty() { self.picks.get(question).cloned().unwrap_or_default() } else { own.to_owned() }
    }

    pub fn send(&mut self) {
        if self.waiting().is_some() {
            return self.go_on();
        }
        let goal = self.goal.text.trim().to_owned();
        let latest = if self.composing() { None } else { self.run.as_ref().and_then(Run::latest) };
        if goal.is_empty() || self.sending || latest.is_some_and(|r| r.status == "waiting") {
            return;
        }
        let Some(files) = self.files.iter().map(|f| f.id.clone().ok().flatten()).collect::<Option<Vec<String>>>() else { return };
        let (agent, model) = self.worker();
        let body = json!({ "goal": goal, "parent": latest.map(|r| r.id.clone()), "agent": agent, "model": model, "effort": self.effort(), "modes": self.modes(), "attachments": files, "page": self.place() });
        self.sending = true;
        self.notes.remove("goal");
        let service = self.service.clone();
        // A message sent while the service is starting waits for it.
        self.away(move || service.ensure().and_then(|()| api::post("/api/goal-runs", &body)), |s, answer| {
            s.sending = false;
            match answer {
                Ok(started) => {
                    s.goal = TextEdit::default();
                    s.files.clear();
                    s.show(started["id"].as_str().unwrap_or_default(), Some(Tab::Overview));
                }
                Err(e) => {
                    s.notes.insert("goal".into(), e);
                }
            }
        });
    }

    /// What Learn talks about: the open run, or anything while there is none.
    pub fn pupil(&self) -> &Run {
        self.run.as_ref().filter(|_| !self.composing()).unwrap_or(&self.home)
    }
    /// Asks Learn. The model picked in the chat answers.
    pub fn learn(&mut self, words: &str) {
        let run = self.pupil();
        if run.teaching() || words.trim().is_empty() { return; }
        let (id, (agent, model)) = (run.id.clone(), self.worker());
        self.tell(&id, "teach", json!({ "ask": words.trim(), "page": self.place(), "agent": agent, "model": model, "effort": self.effort(), "modes": self.modes() }));
        self.question = TextEdit::default();
    }

    fn arrived(&mut self, run: Run, tx: &mut rune::Tx) {
        // The reader may have been asked for another run while this answer was on its way.
        let home = run.id == api::HOME;
        if !home && run.id != self.selected {
            return;
        }
        // The newest attempt is the one to see.
        if !home && self.run.as_ref().is_none_or(|old| old.id != run.id || old.attempts.len() != run.attempts.len()) {
            tx.scroll_to_x("history", f32::MAX);
        }
        // A new question goes to the top, and its answer grows below it.
        // What was said before the app started is not news: until then there is no thread.
        let old = if home { Some(&self.home) } else { self.run.as_ref() }.filter(|old| old.id == run.id && old.thread == run.thread);
        if old.is_some_and(|old| old.lessons.len() < run.lessons.len()) {
            tx.scroll_to_y("lessons", f32::MAX);
        }
        let answers = |r: &Run| r.lessons.iter().filter(|l| l.answer.is_some()).count();
        if old.is_some_and(|old| answers(old) < answers(&run)) {
            self.told = Some(std::time::Instant::now());
        }
        if home { self.home = run } else { self.run = Some(run) }
        self.look();
        results::sync(self);
    }
}

/// Reads the service for as long as the window is open, and starts it again if it stops. The window is only touched when something changed.
fn reader(handle: AppHandle<App>, watch: Arc<Watch>, service: Arc<Service>) {
    let tell = |trouble: Option<String>| handle.update_if(move |s, _| { let new = s.trouble != trouble; s.trouble = trouble; new });
    let (mut list, mut detail) = (Vec::new(), (String::new(), Vec::new()));
    let mut checked = false;
    let mut active_busy = false;
    loop {
        let wanted = watch.wanted.lock().unwrap().clone();
        match api::get_bytes(&format!("{}/api/goal-runs", api::base())) {
            Ok(body) if body != list => {
                match api::runs(&body) {
                    Ok(runs) => handle.update(move |s, _| { s.trouble = None; s.runs = Some(runs); }),
                    Err(e) => tell(Some(e)),
                }
                list = body;
            }
            Ok(_) => tell(None),
            Err(_) => {
                if !list.is_empty() {
                    tell(Some("The service stopped. Restarting.".into()));
                }
                match service.ensure() {
                    Ok(()) => tell(None),
                    // The reason stays on screen. What was in the way may go away by itself, so this keeps trying.
                    Err(e) => { tell(Some(e)); wait(&watch, &wanted, Duration::from_secs(5)); }
                }
                continue;
            }
        }
        if !checked {
            checked = true;
            let handle = handle.clone();
            std::thread::spawn(move || if let Some(update) = api::update() { handle.update(move |s, _| s.update = Some(update)); });
        }
        if !wanted.run.is_empty()
            && let Ok(body) = api::get_bytes(&format!("{}/api/goal-runs/{}", api::base(), wanted.run))
            && (detail.0 != wanted.run || detail.1 != body)
        {
            match api::parse::<Run>(&body) {
                Ok(run) => {
                    active_busy = run.busy();
                    handle.update(move |s, tx| s.arrived(run, tx));
                }
                Err(e) => tell(Some(e)),
            }
            detail = (wanted.run.clone(), body);
        } else if wanted.run.is_empty() {
            active_busy = false;
        }
        wait(&watch, &wanted, if active_busy { Duration::from_millis(250) } else { Duration::from_secs(2) });
    }
}

/// Asks every agent whether it is signed in, side by side, and again while someone may be signing in.
fn scout(handle: AppHandle<App>, watch: Arc<Watch>) {
    let card = handle.clone();
    std::thread::spawn(move || { let found = here::machine(); card.update(move |s, _| { s.machine = found; s.gpu_checked = true; }); });
    let mut open = here::agents();
    loop {
        std::thread::scope(|all| for agent in &mut open {
            let handle = &handle;
            all.spawn(move || {
                let (id, state) = (agent.id, here::state(agent.id));
                agent.state = state;
                handle.update(move |s, tx| s.heard(id, state, tx));
            });
        });
        // Only the ones that may still change are asked again, until the screen has been away.
        open.retain(|a| !a.ready());
        let mut held = watch.wanted.lock().unwrap();
        while !held.agents {
            open = here::agents();
            held = watch.changed.wait(held).unwrap();
        }
        drop(held);
        std::thread::sleep(Duration::from_secs(4));
    }
}

/// Follows the tools while they install, and looks in now and then afterwards: a failed one is tried again by itself.
fn fitter(handle: AppHandle<App>) {
    let ticker = handle.clone();
    std::thread::spawn(move || loop {
        std::thread::sleep(Duration::from_millis(3600));
        ticker.update_if(|s, _| {
            if !s.asking() || s.tools_expanded || s.tool_pick.is_some() || s.tools.is_empty() {
                return false;
            }
            s.tool_slot = (s.tool_slot + 1) % s.tools.len();
            true
        });
    });
    loop {
        let found = api::toolbox();
        let pause = match &found {
            Ok(tools) if tools.iter().any(api::Tool::coming) => 600,
            Ok(_) => 20_000,
            Err(_) => 1500, // the service is still starting
        };
        if let Ok(tools) = found {
            handle.update_if(move |s, _| { let new = s.tools != tools; s.tools = tools; s.updating &= s.tools.iter().any(|t| !t.newer.is_empty()); new });
        }
        std::thread::sleep(Duration::from_millis(pause));
    }
}

/// Waits, but not when the window wants something else by now.
fn wait(watch: &Watch, seen: &Wanted, span: Duration) {
    let held = watch.wanted.lock().unwrap();
    if *held == *seen {
        drop(watch.changed.wait_timeout(held, span).unwrap());
    }
}

/// Every run, the newest first.
fn newest(s: &App) -> Vec<&Run> {
    let mut runs: Vec<&Run> = s.runs.iter().flatten().collect();
    runs.sort_by(|a, b| b.created_at.cmp(&a.created_at));
    runs
}

fn sidebar(s: &App) -> El {
    let nav = row().key("new").w_full().h(34.0).px(10.0).gap(9.0).center_y().radius(8.0).label("New goal")
        .fill(if s.composing() && !s.aside() { SURFACE_2 } else { SURFACE_0 }).hover_fill(SURFACE_2)
        .child(icon(&PEN, 15.0).color(INK)).child(text("New goal").font(TextStyle::new(13.0, 500.0)).color(INK))
        .on_press(|s: &mut App, tx: &mut rune::Tx| { s.show("", None); s.run = None; tx.focus_when_shown("goal", false); });
    let moves = row().key("motion").w_full().h(34.0).px(10.0).gap(9.0).center_y().radius(8.0).label("Motion").fill(if s.motion.here { SURFACE_2 } else { SURFACE_0 }).hover_fill(SURFACE_2)
        .child(icon(&WALK, 15.0).color(INK)).child(text("Motion").font(TextStyle::new(13.0, 500.0)).color(INK)).on_press(motion::enter);
    let eyes = row().key("cameras").w_full().h(34.0).px(10.0).gap(9.0).center_y().radius(8.0).label("Cameras").fill(if s.cameras.here { SURFACE_2 } else { SURFACE_0 }).hover_fill(SURFACE_2)
        .child(icon(&CAMERA, 15.0).color(INK)).child(text("Cameras").font(TextStyle::new(13.0, 500.0)).color(INK)).on_press(cameras::enter);
    let find = row().w_full().h(32.0).px(10.0).gap(9.0).center_y().radius(8.0).child(icon(&SEARCH, 15.0).color(INK_3))
        .child(text_input(&s.search, TextStyle::new(13.0, 400.0)).key("search").label("Search goals").placeholder("Search", INK_3).color(INK).grow(1.0).min_w(0.0)
            .on_edit(|s: &mut App| &mut s.search));

    // One entry per goal, described by its newest run, or by one still at work.
    let mut threads: Vec<&Run> = Vec::new();
    let mut runs = newest(s);
    runs.sort_by_key(|r| !r.busy());
    let wanted = s.search.text.to_lowercase();
    for r in runs {
        if !threads.iter().any(|t| t.thread == r.thread) {
            threads.push(r);
        }
    }
    threads.sort_by(|a, b| b.created_at.cmp(&a.created_at));
    let here = if s.composing() || s.aside() { None } else { s.run.as_ref().map(|r| r.thread.as_str()) };
    let mut list = col().key("goals").role("list").w_full().grow(1.0).min_h(0.0).px(8.0).pb(8.0).gap(2.0).scroll(ScrollSpec { stick_bottom: false });
    for r in threads.into_iter().filter(|r| format!("{} {}", r.title, r.goal).to_lowercase().contains(&wanted)) {
        let id = r.id.clone();
        let on = here == Some(r.thread.as_str());
        let mut group: Vec<&Run> = s.runs.iter().flatten().filter(|x| x.thread == r.thread).collect();
        group.sort_by(|a, b| b.created_at.cmp(&a.created_at));
        let (count, doing) = api::goal_note(&group);
        // Agents that worked on this goal, newest first (mini_crew draws latest on top to the right).
        let mut goal_agents: Vec<String> = Vec::new();
        for x in &group {
            if !x.agent.is_empty() && !goal_agents.contains(&x.agent) && goal_agents.len() < 4 {
                goal_agents.push(x.agent.clone());
            }
        }
        let sub = if doing.is_empty() { count } else { doing.clone() };
        list = list.child(col().key(r.thread.clone()).w_full().padding(9.0).gap(5.0).items_start().radius(8.0).label(r.name())
            .fill(if on { SURFACE_3 } else { SURFACE_0 }).hover_fill(if on { SURFACE_3 } else { SURFACE_2 })
            .child(row().w_full().gap(8.0).center_y().child(say(r.name(), 13.0, INK).truncate().help(r.name()).grow(1.0).min_w(0.0)).child(run_status(r)))
            .child(row().w_full().gap(8.0).center_y()
                .child(say(sub.clone(), 11.5, INK_3).truncate().help(sub).grow(1.0).min_w(0.0))
                .children((!goal_agents.is_empty()).then(|| mini_crew(s, &goal_agents))))
            .on_press(move |s: &mut App| s.show(&id, None)));
    }
    let usable = s.usable();
    let bench = if usable.is_empty() {
        let (mark, words) = if s.looking() { (LINE_STRONG, "Looking for agents") } else { (FAIL, "No agent signed in") };
        row().gap(10.0).center_y().child(dot(mark, 8.0)).child(say(words, 12.0, INK))
    } else {
        row()
    };
    col().w(240.0).h_full().fill(SURFACE_0).border_sides([0.0, 1.0, 0.0, 0.0], LINE)
        .child(col().w_full().px(8.0).py(8.0).gap(3.0).child(nav).child(moves).child(eyes).child(find))
        .child(list)
        .child(row().w_full().h(52.0).pl(14.0).pr(8.0).center_y().border_sides([1.0, 0.0, 0.0, 0.0], LINE).child(bench.grow(1.0).min_w(0.0))
            .children(updates(s)).child(icon_button(&CHART, "Usage").fill(if s.usage.here { SURFACE_2 } else { SURFACE_0 }).on_press(usage::enter))
            .child(icon_button(&SETTINGS, "Settings").on_press(|s: &mut App| { s.setup = true; s.look(); })))
}

/// Only there when the app or one of its tools has a newer version. The app comes first: it brings its tools along.
fn updates(s: &App) -> Option<El> {
    let spot = |name: String| el().key("update").size(28.0, 28.0).radius(8.0).center().label(name.clone()).help(name);
    let mark = || icon(&DOWNLOAD, 15.0).color(COPPER);
    if let Some(update) = &s.update {
        let url = update.url.clone();
        return Some(spot(format!("Get version {}", update.version)).role("button").hover_fill(SURFACE_2).child(mark()).on_press(move |s: &mut App| s.pending_link = Some(url.clone())));
    }
    let names = api::newer(&s.tools);
    if names.is_empty() {
        None
    } else if s.updating {
        Some(spot(format!("Updating {names}. Waits for runs to finish.")).child(dialogs::spinner(15.0)))
    } else {
        Some(spot(format!("Update {names}")).role("button").hover_fill(SURFACE_2).child(mark()).on_press(move |s: &mut App| {
            s.updating = true;
            s.away(|| api::post("/api/toolbox/update", &json!({})), |s, told| if told.is_err() { s.updating = false });
        }))
    }
}

fn header(s: &App, layer: &mut Vec<El>) -> El {
    let run = if s.composing() || s.aside() { None } else { s.run.as_ref() };
    let mut bar = row().w_full().h(48.0).px(12.0).gap(8.0).center_y().border_sides([0.0, 0.0, 1.0, 0.0], LINE)
        .child(icon_button(&PANEL, "Goal list").on_press(|s: &mut App| s.sidebar = !s.sidebar))
        .child(text(run.map_or(String::new(), |r| r.name().to_owned())).font(TextStyle::new(13.0, 500.0)).color(INK).truncate().grow(1.0).min_w(0.0));
    if let Some(r) = run {
        if let Some(cost) = r.cost_usd.filter(|c| *c > 0.0) {
            bar = bar.child(mono(format!("${cost:.2}"), 12.0, INK_3).help("Estimated cost at API prices"));
        }
    }
    if let Some(run) = run {
        let which = run.runs.iter().find(|r| r.id == run.id).map_or(1, |r| r.number);
        let runs = row().h(28.0).px(8.0).gap(6.0).center_y().radius(8.0).label("Runs").fill(if s.run_list { SURFACE_2 } else { GROUND }).hover_fill(SURFACE_2).child(say(format!("Run {which} of {}", run.runs.len()), 12.0, INK_2)).child(icon(&CHEVRON, 13.0).color(INK_3)).on_press(|s: &mut App| s.run_list = !s.run_list);
        let mut pop = Popover::new("runs").trigger(runs).open(s.run_list).label("Runs").placement(Placement::BottomEnd).padding(8.0).width(256.0).surface_fill(SURFACE_0).on_close(|s: &mut App| s.run_list = false);
        if s.run_list { pop = pop.child(run_cards(s, run)); }
        bar = bar.child(pop.build(kit(), layer));
    }
    bar
}

fn new_goal(s: &App, layer: &mut Vec<El>) -> El {
    let stages = Stage::ALL.into_iter().map(|stage| col().grow(1.0).flex_basis(0.0).min_w(0.0).items_center()
        .child(text(stage.label()).font(TextStyle::new(13.0, 500.0)).color(INK))
        .child(say(stage.does(), 12.0, INK_3).wrap().align(rune::Align::Center).max_w(128.0).pt(2.0)));
    // A goal can be sent at once. It starts when the service is there, with the tools that have arrived by then.
    let (mark, words) = match s.installing() {
        Some(words) => (dialogs::spinner(13.0), words),
        None if s.runs.is_none() && s.trouble.is_none() => (dialogs::spinner(13.0), "Starting the service".into()),
        None => (icon(&UNDO, 13.0).color(INK_3), "Failures go back to their source and rerun until they pass.".to_owned()),
    };
    col().key("new-goal").grow(1.0).min_w(0.0).h_full().padding(24.0).items_center().scroll(ScrollSpec { stick_bottom: false })
        .child(col().w_full().max_w(672.0).grow(1.0).justify_center()
            .child(text("What are we building?").font(TextStyle::new(34.0, 600.0)).color(INK).align(rune::Align::Center).w_full().pb(24.0))
            .child(chat::composer(s, None, layer))
            .child(el().w_full().center().pt(48.0).child(bots::team(if s.asking() { "waiting" } else { "goal" }, bots::Scene::Story, 52.0)))
            .child(row().w_full().pt(8.0).children(stages))
            .child(row().w_full().pt(24.0).gap(8.0).center().child(mark).child(say(words, 12.0, INK_3).wrap())))
}

/// Every run of the goal, the newest first.
fn run_cards(s: &App, run: &Run) -> El {
    let mut list = col().key("run-cards").w_full().max_h(460.0).gap(6.0).scroll(ScrollSpec { stick_bottom: false });
    for item in run.runs.iter().rev() {
        let on = item.id == run.id;
        let id = item.id.clone();
        let (stage, mood, _) = chat::at_work(item);
        let mut bar = row().w_full().h(6.0).gap(1.0).radius(3.0).fill(SURFACE_3).clip_rounded(3.0);
        for c in &item.checks {
            bar = bar.child(el().grow(1.0).h(6.0).fill(results::check_color(c.outcome())));
        }
        list = list.child(col().key(item.id.clone()).w_full().padding(10.0).gap(6.0).radius(12.0).label(format!("Run {}", item.number))
            .border(1.0, if on { LINE_STRONG } else { LINE }).fill(if on { SURFACE_2 } else { GROUND }).hover_fill(SURFACE_2)
            .child(row().w_full().h(24.0).pr(4.0).justify_between().center_y().child(strong(item.called(), 12.0).truncate().shrink().min_w(0.0)).child(bots::bot(&format!("rail-{}", item.id), stage, mood, 24.0)))
            .child(bar).child(row().w_full().justify_between().center_y().child(run_status(item)).child(maker(s, &item.by, &item.agent, 14.0).help(item.by.label.clone())))
            .on_press(move |s: &mut App| { s.run_list = false; s.show(&id, None) }));
    }
    list
}

fn view(s: &App, cx: &mut Cx<App>) -> El {
    bots::STILL.store(cx.is_reduced_motion(), std::sync::atomic::Ordering::Relaxed);
    // Everything at work shows its time.
    let live = |a: &api::Attempt| a.parts.iter().filter(|p| p.status == "running").map(|p| p.at.clone()).chain((a.status == "running").then(|| a.at.clone())).collect::<Vec<_>>();
    let starts = s.runs.iter().flatten().filter(|r| r.status == "running").filter_map(|r| r.stage_at.clone()).chain(s.run.iter().filter(|r| r.status == "running").flat_map(|r| r.attempts.iter().flat_map(live)));
    let now = flow::now();
    if let Some(wait) = starts.filter_map(|at| Some(flow::changes(now - seconds(&at)?))).min() { cx.wake_at_unix((now + wait) * 1000); }
    let mut layer = Vec::new();
    let mut main = row().key("main").w_full().grow(1.0).min_h(0.0);
    let talk = (cx.window_width() * 0.17).clamp(248.0, 272.0);
    let side = talk + if s.sidebar { 240.0 } else { 0.0 };
    if s.aside() {
        main = main.child(col().key("beside").w(talk).h_full().px(12.0).pb(12.0).justify_end().border_sides([0.0, 1.0, 0.0, 0.0], LINE).child(chat::composer(s, None, &mut layer)));
    }
    if s.motion.here {
        main = main.child(motion::page(s, cx, side, &mut layer).grow(1.0).min_w(0.0));
    } else if s.usage.here {
        main = main.child(usage::page(s, cx, side).grow(1.0).min_w(0.0));
    } else if s.cameras.here {
        main = main.child(cameras::page(s, &mut layer).grow(1.0).min_w(0.0));
    } else if s.composing() {
        main = main.child(new_goal(s, &mut layer));
    } else if let Some(run) = &s.run {
        main = main.child(chat::chat(s, run, &mut layer).w(talk)).child(results::stage(s, run, &mut layer).grow(1.0).min_w(0.0).h_full());
    } else {
        main = main.child(empty("Loading"));
    }
    // Learn floats over the bottom-right corner of every page.
    main = main.children(learn::panel(s, s.pupil(), cx));
    let mut page = col().grow(1.0).min_w(0.0).h_full().child(header(s, &mut layer));
    if let Some(trouble) = &s.trouble {
        page = page.child(row().key("trouble").w_full().px(16.0).py(8.0).fill(SURFACE_1).border_sides([0.0, 0.0, 1.0, 0.0], LINE).role("alert").child(say(trouble.clone(), 12.0, WARN).wrap()));
    }
    let mut body = row().w_full().h_full().fill(GROUND);
    if s.sidebar {
        body = body.child(sidebar(s));
    }
    body = body.child(page.child(main));
    if s.asking() {
        layer.push(dialogs::bench(s));
    }
    // Files can be dropped anywhere while there is a message to add them to.
    body = body.on_drop_files(|s: &mut App, paths, _| if s.motion.here { motion::add(s, paths) } else { s.attach_files(paths) }).on_drop_hover(|s: &mut App, over, _| s.dropping = over)
        .accepts_drag(|s: &App, _| !s.asking() && if s.motion.here { s.motion.takes_films() } else { s.composing() || s.run.is_some() });
    rune_kit::root(body, layer)
}

/// What only works outside a handler: the web view follows the open file, and links in the agent's text open.
fn poll(s: &mut App, _: f64, tx: &mut rune::Tx) -> bool {
    let page = results::page(s);
    if !s.page.show(page) {
        tx.wake_after(Duration::from_millis(50));
    }
    let landed = s.results.landed();
    for (list, row) in s.results.record.scroll.drain(..) { tx.scroll_into_view_in(list, row); }
    let Some(link) = s.pending_link.take() else { return landed };
    if let Err(e) = tx.open_url(&link) {
        s.trouble = Some(format!("The link could not be opened: {e}"));
    }
    true
}

/// Real data for headless pictures: `openvertical --snap a.png --scene viewer`, with `OPENVERTICAL_RUN` naming the run.
#[cfg(debug_assertions)]
fn scene(s: &mut App, tab: Tab) {
    s.saved = Saved { welcomed: true, ..Saved::default() };
    s.entered = true;
    s.runs = api::get_bytes(&format!("{}/api/goal-runs", api::base())).ok().and_then(|b| api::runs(&b).ok());
    for agent in &mut s.agents {
        agent.state = here::state(agent.id);
    }
    for id in s.usable().iter().map(|a| a.id).filter(|_| std::env::var_os("OPENVERTICAL_FAST").is_none()).collect::<Vec<_>>() {
        s.models.extend(api::models(id).unwrap_or_default());
    }
    s.machine = here::machine();
    s.gpu_checked = true;
    s.tools.iter_mut().for_each(|t| t.state = "ready".into());
    s.selected = std::env::var("OPENVERTICAL_RUN").ok().or_else(|| s.runs.as_ref()?.first().map(|r| r.id.clone())).unwrap_or_default();
    s.run = api::get(&format!("/api/goal-runs/{}", s.selected)).ok();
    s.tab = tab;
    s.pane = if tab == Tab::Overview { [680.0, 290.0] } else { [680.0, 520.0] };
    s.results.wait = true;
    s.results.pane = [680.0, 620.0];
    viewer::picked(&mut s.results);
    s.results.cache.get_or_insert_with(|| rune::ImageCache::new(Arc::new(|| {}))); // pictures skip the setup
    results::sync(s);
    prints::stand(s);
    recording::stand(s);
    while s.results.pending() { std::thread::sleep(Duration::from_millis(5)); }
}

fn main() {
    setup::run_if_asked();
    #[cfg(windows)]
    rune::set_app_icon_resource(1);
    #[cfg(unix)]
    std::thread::spawn(setup::watch_for_removal);
    let service = Arc::new(Service::default());
    let mut spec = AppSpec::new("OpenVertical", (1280.0, 760.0), App::default, view);
    spec.fonts = &[include_bytes!("../assets/Geist.ttf"), include_bytes!("../assets/GeistMono.ttf")];
    spec.families = ("Geist", "Geist Mono");
    spec.min_size = Some((960.0, 600.0));
    spec.poll = Some(poll);
    spec.setup = Some(|s, waker| s.results.cache = Some(rune::ImageCache::new(waker)));
    #[cfg(debug_assertions)]
    {
        spec.scenes = &[
            ("opening", |_| {}),
            ("found", |s| {
                s.agents.iter_mut().filter(|a| a.state == State::Checking).for_each(|a| a.state = State::Ready);
                s.machine = here::machine();
                s.gpu_checked = true;
                s.tools.iter_mut().for_each(|t| t.state = "ready".into());
                if let Some(i) = std::env::var("OPENVERTICAL_TOOL_INDEX").ok().and_then(|v| v.parse::<usize>().ok()) {
                    s.tool_pick = Some(i);
                }
            }),
            ("installing", |s| {
                scene(s, Tab::Workflow);
                (s.setup, s.selected) = (true, String::new());
                for (t, (state, done)) in s.tools.iter_mut().zip([("working", 62), ("ready", 0), ("working", 0), ("failed", 0)]) {
                    (t.state, t.done, t.total) = (state.into(), done, if done > 0 { 100 } else { 0 });
                    if state == "failed" { t.note = "no connection.".into(); }
                }
            }),
            ("installing-chat", |s| { scene(s, Tab::Workflow); s.selected.clear(); s.tools[3].state = "working".into(); }),
            ("sign-in", |s| {
                s.agents[0].state = State::SignedOut;
                s.agents.iter_mut().skip(1).for_each(|a| a.state = State::Missing);
                s.notes.insert("claude".into(), "Finish signing in in the new window.".into());
                s.trouble = Some("Port 8000 is in use by another program.".into());
            }),
            ("trouble", |s| s.trouble = Some("Port 8000 is in use by another program.".into())),
            ("new", |s| { scene(s, Tab::Workflow); s.selected.clear(); }),
            ("update", |s| { scene(s, Tab::Workflow); s.run_list = true; s.update = Some(api::Update { version: "0.2.0".into(), url: String::new() }); }),
            ("newer", |s| { scene(s, Tab::Workflow); s.tools[0].newer = "2026-12-25".into(); }),
            ("models", |s| { scene(s, Tab::Workflow); s.selected.clear(); s.picker.open = true; }),
            ("drop", |s| { scene(s, Tab::Workflow); s.selected.clear(); s.dropping = true; }),
            ("files-attached", |s| {
                scene(s, Tab::Workflow);
                s.selected.clear();
                let file = |key, name: &str, id| Attached { key, name: name.into(), size: size(48_200 * key), id, picture: None };
                s.files = vec![file(1, "wall plate.pdf", Ok(Some("a".into()))), file(20, "photo of the bracket on the wall.jpg", Ok(None)), file(3, "old.step", Err("Could not be read".into()))];
            }),
            ("bench", |s| { scene(s, Tab::Workflow); s.setup = true; }),
            ("overview", |s| scene(s, Tab::Overview)),
            ("workflow", |s| scene(s, Tab::Workflow)),
            ("attempt", |s| { scene(s, Tab::Workflow); s.open = s.run.as_ref().and_then(|r| r.attempts.iter().rposition(|a| !a.sent_to.is_empty())); }),
            ("viewer", |s| scene(s, Tab::Viewer)),
            ("data", |s| scene(s, Tab::Data)),
            ("checks", |s| scene(s, Tab::Checks)),
            ("files", |s| scene(s, Tab::Files)),
            ("report", |s| scene(s, Tab::Report)),
            ("motions", |s| { scene(s, Tab::Workflow); motion::stand(s, false); }),
            ("motion", |s| { scene(s, Tab::Workflow); motion::stand(s, true); }),
            ("cameras", |s| { scene(s, Tab::Workflow); s.cameras.here = true; cameras::stand(s); }),
            ("learn-cameras", |s| { scene(s, Tab::Workflow); s.cameras.here = true; cameras::stand(s); s.home = api::get(&format!("/api/goal-runs/{}", api::HOME)).unwrap_or_default(); s.learning = true; results::sync(s); }),
            ("live", |s| { cameras::stand(s); scene(s, Tab::Viewer); s.results.record.live = true; }),
            ("limits", |s| { scene(s, Tab::Workflow); usage::stand(s, usage::Tab::Limits); }),
            ("cost", |s| { scene(s, Tab::Workflow); usage::stand(s, usage::Tab::Cost); }),
            ("tokens", |s| { scene(s, Tab::Workflow); usage::stand(s, usage::Tab::Tokens); }),
            ("learn", |s| { s.learning = true; scene(s, Tab::Workflow); }),
            ("flow-demo", |s| {
                scene(s, Tab::Workflow);
                if let Some(r) = &mut s.run {
                    let sim_attempt = api::Attempt { stage: Some(api::Stage::Simulate), attempt: 1, status: "running".into(), phase: "Simulating airflow".into(), ..Default::default() };
                    let flow_step = api::Step { id: serde_json::json!("aero"), kind: "simulate".into(), title: serde_json::json!("Simulate airflow wake"), field: serde_json::json!("flow"), ..Default::default() };
                    r.status = "running".into();
                    r.stage = Some("simulate".into());
                    for a in &mut r.attempts { if a.sent_to.is_empty() { a.status = "passed".into(); } }
                    r.attempts.push(sim_attempt.clone());
                    r.steps = vec![flow_step.clone()];
                    if let Some(item) = r.runs.last_mut() {
                        item.status = "running".into();
                        item.stage = Some("simulate".into());
                        for a in &mut item.attempts { if a.sent_to.is_empty() { a.status = "passed".into(); } }
                        item.attempts.push(sim_attempt);
                        item.steps = vec![flow_step];
                    }
                }
            }),
            ("plan", |s| { scene(s, Tab::Workflow); let key = format!("plan-{}", s.selected); s.unfolded.insert(key); }),
        ];
    }
    let app = rune::App::new(spec);
    let handle = app.handle();
    let (own, started) = (handle.clone(), service.clone());
    // It opens filling the screen; the size above is for when it is made smaller, and fits a laptop.
    app.maximized(true).init(move || App { handle: Some(own), service: started, ..App::default() })
        .on_ready(move |_| {
            let inner = handle.clone();
            handle.update(move |s, _| {
                let (watch, service, looks) = (s.watch.clone(), s.service.clone(), inner.clone());
                let (seen, again, tools) = (inner.clone(), watch.clone(), inner.clone());
                std::thread::spawn(move || fitter(tools));
                std::thread::spawn(move || scout(looks, again));
                std::thread::spawn(move || {
                    std::thread::sleep(Duration::from_millis(3200)); // the last worker has hopped and the names can be read
                    seen.update(|s, tx| { s.seen = true; s.move_on(tx); });
                });
                std::thread::spawn(move || reader(inner, watch, service));
            });
        })
        // A run that is still going keeps its service; the next start finds it again.
        .on_quit(|s: &mut App, _| if !s.runs.iter().flatten().any(Run::busy) { s.service.stop(); })
        .run();
}
