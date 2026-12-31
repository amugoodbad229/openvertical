//! Motion: a film of a person becomes the motion of a robot, tested in physics.

use std::collections::{HashMap, HashSet};
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use rune::{Cx, El, FileDialogOptions, ScrollSpec, SurfaceFit, TextStyle, Tx, col, el, icon, row, text};
use rune_kit::{Select, SelectState};
use serde::Deserialize;
use serde_json::json;

use crate::api::{self, Stage};
use crate::bots::{Acts, Mood, bot};
use crate::chat::drop_here;
use crate::look::*;
use crate::ui::*;
use crate::{App, cameras, dialogs, results, usage, viewer};

#[derive(Clone, Default, Deserialize)]
#[serde(default)]
struct Outcome {
    fell: bool,
    held: f32,
    seconds: f32,
    speed: f32,
    notes: Vec<String>,
    off_mm: f32,
    drift_mm: f32,
    /// Nothing when the robot's model does not say what its motors give.
    motor: Option<f32>,
    robot_notes: Vec<String>,
    pictures: usize,
    /// Seconds of the film between two pictures.
    every: f32,
}
/// One film of a person, and what became of it.
#[derive(Clone, Default, Deserialize)]
#[serde(default)]
struct Item {
    id: String,
    name: String,
    robot: String,
    status: String,
    step: String,
    share: f32,
    error: Option<String>,
    result: Option<Outcome>,
    /// How many pictures with the skeleton there are so far.
    pictures: usize,
}
impl Item {
    fn busy(&self) -> bool {
        self.status == "queued" || self.status == "running"
    }
    fn done(&self) -> Option<&Outcome> {
        self.result.as_ref().filter(|_| self.status == "done")
    }
    fn file(&self, name: &str) -> String {
        format!("{}/api/motions/{}/files/{name}", api::base(), self.id)
    }
    fn picture(&self, n: usize) -> String {
        self.file(&format!("seen/{n:04}.jpg"))
    }
}
#[derive(Clone, Default, Deserialize)]
#[serde(default)]
struct Robot {
    id: String,
    name: String,
}
#[derive(Default, Deserialize)]
#[serde(default)]
struct Told {
    ready: bool,
    note: String,
    motions: Vec<Item>,
    robots: Vec<Robot>,
}

#[derive(Default)]
pub struct Room {
    /// It is on screen, instead of a goal.
    pub here: bool,
    told: Option<Told>,
    chosen: String,
    error: String,
    adding: usize,
    /// The robot for the next film. Empty: the first one.
    robot: String,
    robots: SelectState,
    /// A robot file that is being looked at.
    checking: bool,
    /// Delete was pressed once.
    sure: bool,
    /// Which visit this is, so that an earlier one stops asking.
    beat: u64,
    /// The pictures as they came, by their addresses. Only the ones on screen are unpacked.
    pictures: HashMap<String, Arc<[u8]>>,
    asked: HashSet<String>,
}
impl Room {
    fn open(&self) -> Option<&Item> {
        self.told.as_ref()?.motions.iter().find(|m| m.id == self.chosen)
    }
    pub fn takes_films(&self) -> bool {
        self.told.as_ref().is_some_and(|t| t.ready) && self.open().is_none()
    }
}

pub fn enter(s: &mut App) {
    if s.usage.here { usage::leave(s); }
    if s.cameras.here { cameras::leave(s); }
    s.motion.here = true;
    pick(s, String::new());
    ask(s);
    s.look();
}
pub fn leave(s: &mut App) {
    s.motion = Room { beat: s.motion.beat + 1, ..Room::default() };
    s.results.leave();
}
fn pick(s: &mut App, id: String) {
    (s.motion.chosen, s.motion.sure) = (id, false);
    s.motion.error.clear();
    s.results.leave();
    results::sync(s); // and what Learn shows
}
fn ask(s: &mut App) {
    s.motion.beat += 1;
    follow(s, s.motion.beat, 0);
}
/// Asks how the films are coming along, for as long as the page is open.
fn follow(s: &App, beat: u64, wait: u64) {
    s.away(move || { std::thread::sleep(Duration::from_millis(wait)); api::get::<Told>("/api/motions") }, move |s, told| {
        if s.motion.beat != beat || !s.motion.here { return; }
        if let Ok(told) = told { arrived(s, told); }
        let quick = s.motion.told.as_ref().is_none_or(|t| !t.ready || t.motions.iter().any(Item::busy));
        follow(s, beat, if quick { 1000 } else { 4000 });
    });
}
fn arrived(s: &mut App, told: Told) {
    let old = s.motion.told.replace(told);
    // A film that is worked on again gets new pictures and a new model under the same names.
    for item in old.into_iter().flat_map(|t| t.motions).filter(|m| !m.busy()) {
        if s.motion.told.iter().flat_map(|t| &t.motions).any(|m| m.id == item.id && m.busy()) {
            let own = format!("/{}/", item.id);
            s.motion.pictures.retain(|url, _| !url.contains(&own));
            s.motion.asked.retain(|url| !url.contains(&own));
            if s.motion.chosen == item.id { s.results.leave(); }
        }
    }
    sync(s);
}

/// Reads the pictures and the model that the page needs and does not have yet.
pub fn sync(s: &mut App) {
    let Some(told) = &s.motion.told else { return };
    let mut wanted = Vec::new();
    let mut model = None;
    if let Some(item) = s.motion.open() {
        if let Some(done) = item.done() {
            wanted.extend((0..done.pictures).map(|n| item.picture(n)));
            model = Some(item.file("motion.glb"));
        } else if item.pictures > 0 {
            wanted.push(item.picture(item.pictures - 1));
        }
    } else {
        wanted.extend(told.motions.iter().filter(|m| m.pictures > 0 && !m.busy()).map(|m| m.picture(m.pictures / 2)));
    }
    wanted.retain(|url| s.motion.asked.insert(url.clone()));
    for some in wanted.chunks(60) {
        let some = some.to_vec();
        results::load(s, move || some.into_iter().filter_map(|url| Some((api::get_bytes(&url).ok()?, url))).collect::<Vec<_>>(), |s, got| s.motion.pictures.extend(got.into_iter().map(|(bytes, url)| (url, bytes.into()))));
    }
    if let Some(url) = model { results::solid(s, url, String::new()); }
}

pub fn add(s: &mut App, films: &[PathBuf]) {
    s.dropping = false;
    s.motion.error.clear();
    for film in films {
        let film = film.clone();
        s.motion.adding += 1;
        let to = format!("/api/motions?robot={}&", api::escape(robot(s)));
        s.away(move || api::film(api::base(), &to, &film), |s, answer| {
            s.motion.adding = s.motion.adding.saturating_sub(1);
            if !s.motion.here { return; }
            match answer {
                Ok(id) => { pick(s, id); ask(s); }
                Err(e) => s.motion.error = e,
            }
        });
    }
}
fn robot(s: &App) -> &str {
    match s.motion.open() {
        Some(item) => &item.robot,
        None if s.motion.robot.is_empty() => "unitree_g1",
        None => &s.motion.robot,
    }
}
/// For the open film it starts over with that robot, or else it is the one for the next film.
fn take(s: &mut App, robot: String) {
    if s.motion.open().is_none() { s.motion.robot = robot; return; }
    let path = format!("/api/motions/{}/again", s.motion.chosen);
    s.away(move || api::post(&path, &json!({ "robot": robot })), |s, answer| match answer {
        Ok(_) => ask(s),
        Err(e) => s.motion.error = e,
    });
}
fn add_robot(s: &mut App, model: PathBuf) {
    s.motion.checking = true;
    s.motion.error.clear();
    s.away(move || api::film(api::base(), "/api/motion-robots?", &model), |s, answer| {
        s.motion.checking = false;
        match answer {
            Ok(id) => { take(s, id); ask(s); }
            Err(e) => s.motion.error = e,
        }
    });
}
const OWN: &str = "Add your robot…";
/// Which robot does the move. Any humanoid with a model file can be added.
fn robots(s: &App, layer: &mut Vec<El>) -> El {
    if s.motion.checking { return row().gap(8.0).center_y().child(dialogs::spinner(13.0)).child(say("Checking the robot", 12.0, INK_3)); }
    let all: Vec<Robot> = s.motion.told.iter().flat_map(|t| t.robots.clone()).collect();
    let now = all.iter().find(|r| r.id == robot(s)).map_or_else(|| robot(s).to_owned(), |r| r.name.clone());
    let names: Vec<String> = all.iter().map(|r| r.name.clone()).chain([OWN.to_owned()]).collect();
    Select::new("robots", &names).label("Robot").current(Some(&now)).open_state(&s.motion.robots, |s: &mut App| &mut s.motion.robots).on_choose(move |s: &mut App, name, tx| {
        if name == OWN {
            tx.open_files(FileDialogOptions { title: "Choose a robot".into(), filters: vec![("Robots".into(), ["zip", "xml", "urdf"].map(String::from).to_vec())], ..Default::default() }, |s: &mut App, picked, _| match picked {
                Ok(Some(paths)) => if let Some(model) = paths.into_iter().next() { add_robot(s, model) },
                Ok(None) => {}
                Err(e) => s.motion.error = e.to_string(),
            });
        } else if let Some(robot) = all.iter().find(|r| r.name == name) {
            take(s, robot.id.clone());
        }
    }).build(kit(), layer)
}

fn tell(s: &mut App, what: &'static str) {
    let path = format!("/api/motions/{}/{what}", s.motion.chosen);
    s.motion.sure = false;
    s.away(move || api::post(&path, &json!({})), move |s, answer| match answer {
        Ok(_) => { if what == "delete" { pick(s, String::new()); } ask(s); }
        Err(e) => s.motion.error = e,
    });
}

fn state(item: &Item) -> El {
    match item.status.as_str() {
        "done" if item.done().is_some_and(|d| !d.fell) => pill(PASS, &CHECK, "Stays up"),
        "done" => pill(FAIL, &X, "Falls"),
        "running" => pill(SIMULATE, &ACTIVITY, "Working"),
        "queued" => pill(INK_3, &CLOCK, "Queued"),
        "stopped" => pill(INK_3, &PAUSE, "Stopped"),
        _ => pill(FAIL, &ALERT, "Error"),
    }
}
fn picture(s: &App, url: &str) -> Option<rune::Image> {
    Some(s.results.cache.as_ref()?.load(s.motion.pictures.get(url)?.clone()))
}
fn whole(image: &rune::Image, fit: SurfaceFit) -> El {
    el().pin(Some(0.0), Some(0.0), Some(0.0), Some(0.0)).inert().pixels_fit(image.pixels(), fit)
}

/// The film with the skeleton that was read from it, at the moment that the robot plays.
fn film(s: &App, item: &Item, done: &Outcome) -> El {
    let at = shown(s.results.player.at, done);
    // The next ones are unpacked ahead of time, and until this one is, the last one stays.
    let ahead: Vec<_> = (at..done.pictures.min(at + 5)).filter_map(|n| picture(s, &item.picture(n))).collect();
    let ready = ahead.first().filter(|i| i.is_ready()).cloned().or_else(|| (at.saturating_sub(6)..at).rev().filter_map(|n| picture(s, &item.picture(n))).find(rune::Image::is_ready));
    el().w_full().h_full().role("image").label("The film with the skeleton that was read from it").children(ready.or(ahead.first().cloned()).map(|i| whole(&i, SurfaceFit::Fit)))
}
/// Which picture belongs to a moment of the motion, which may run slower than the film.
fn shown(at: f32, done: &Outcome) -> usize {
    ((at * done.speed / done.every.max(1e-3)).round() as usize).min(done.pictures.saturating_sub(1))
}

const STEPS: [(&str, &str); 3] = [("watch", "Read the person"), ("fit", "Fit to the robot"), ("test", "Test in physics")];

fn open(s: &App, item: &Item, layer: &mut Vec<El>) -> El {
    let act = |mark, words: &str| quiet(words).gap(6.0).child(icon(mark, 13.0).color(INK_2));
    let get = |mark, words: &str, file: &str| { let url = item.file(file); act(mark, words).on_press(move |s: &mut App| s.pending_link = Some(url.clone())) };
    let mut bar = row().w_full().h(48.0).px(12.0).gap(8.0).center_y().border_sides([0.0, 0.0, 1.0, 0.0], LINE)
        .child(icon_button(&ARROW_LEFT, "All motions").on_press(|s: &mut App| pick(s, String::new())))
        .child(text(item.name.clone()).font(TextStyle::new(13.0, 500.0)).color(INK).truncate().shrink().min_w(0.0)).child(state(item)).child(el().grow(1.0));
    if !s.motion.error.is_empty() { bar = bar.child(say(s.motion.error.clone(), 12.0, FAIL)); }
    if !item.busy() { bar = bar.child(robots(s, layer)); }
    if item.done().is_some() {
        bar = bar.child(get(&DOWNLOAD, "Motion", "motion.csv").help("50 rows a second: position, turn and joint angles")).child(get(&DOWNLOAD, "3D", "motion.glb"));
    }
    bar = bar.child(if item.busy() { act(&PAUSE, "Stop").on_press(|s: &mut App| tell(s, "stop")) } else { act(&REFRESH, "Again").on_press(|s: &mut App| tell(s, "again")) });
    let gone = if s.motion.sure { quiet("Delete for good?").border(1.0, FAIL) } else { quiet("Delete") };
    bar = bar.child(gone.key("delete").help("Deletes the film and everything made from it").on_press(|s: &mut App| if s.motion.sure { tell(s, "delete") } else { s.motion.sure = true }));

    let body = if let Some(done) = item.done() {
        let facts = [("On its feet", "How long the robot stayed up", format!("{:.1} of {:.1} s", done.held, done.seconds)), ("Off the plan", "How far its body was from the planned pose, on average", format!("{} mm", done.off_mm)),
            ("Drift", "How far it ended from where the person stood", format!("{} mm", done.drift_mm)), ("Hardest motor", if done.motor.is_some() { "The highest share of what a motor can give" } else { "This robot's model does not say what its motors give" }, done.motor.map_or("unknown".into(), |m| format!("{m}%"))), ("Speed", "Slower than the film when it would fall otherwise", format!("{}×", done.speed))];
        let mut foot = row().w_full().px(20.0).py(14.0).gap(32.0).border_sides([1.0, 0.0, 0.0, 0.0], LINE)
            .children(facts.map(|(name, means, value)| col().key(name).gap(3.0).help(means).child(say(name, 12.0, INK_3)).child(mono(value, 13.0, INK))));
        for (title, notes) in [("For the next take", &done.notes), ("About this robot", &done.robot_notes)].into_iter().filter(|(_, notes)| !notes.is_empty()) {
            foot = foot.child(col().key(title).grow(1.0).flex_basis(0.0).min_w(0.0).gap(3.0).child(say(title, 12.0, INK_3)).children(notes.iter().map(|n| say(n.clone(), 12.0, INK_2).wrap().w_full())));
        }
        col().w_full().grow(1.0).min_h(0.0)
            .child(row().w_full().grow(1.0).min_h(0.0)
                .child(el().flex_basis(0.0).grow(2.0).min_w(0.0).h_full().border_sides([0.0, 1.0, 0.0, 0.0], LINE).child(film(s, item, done)))
                .child(el().flex_basis(0.0).grow(3.0).min_w(0.0).h_full().fill(SURFACE_1).child(viewer::solid(s, &item.file("motion.glb")))))
            .child(foot)
    } else {
        let seen = item.pictures.checked_sub(1).and_then(|n| picture(s, &item.picture(n)));
        let above = match seen {
            Some(image) => el().w_full().max_w(760.0).h(380.0).child(whole(&image, SurfaceFit::Fit)),
            None => bot("motion", Stage::Simulate, if item.busy() { Mood::Work(Acts::MOTION) } else if item.status == "error" { Mood::Oops } else { Mood::Idle }, 84.0),
        };
        let now = STEPS.iter().position(|(id, _)| *id == item.step);
        let below = if item.busy() {
            row().gap(24.0).children(STEPS.iter().enumerate().map(|(i, (_, label))| {
                let part = if now.is_none_or(|n| i < n) { 1.0 } else if now == Some(i) { item.share.clamp(0.0, 1.0) } else { 0.0 };
                col().key(*label).w(160.0).gap(8.0).child(row().gap(6.0).center_y().children((part == 1.0).then(|| icon(&CHECK, 13.0).color(PASS))).child(say(*label, 13.0, if now == Some(i) { INK } else { INK_3 })))
                    .child(el().w_full().h(4.0).radius(2.0).fill(SURFACE_3).child(el().w(160.0 * part).h(4.0).radius(2.0).fill(if part == 1.0 { PASS } else { SIMULATE })))
            }))
        } else {
            row().children(item.error.as_ref().map(|e| say(e.clone(), 13.0, FAIL).align(rune::Align::Center).wrap().max_w(440.0)))
        };
        col().w_full().grow(1.0).min_h(0.0).center().padding(24.0).gap(28.0).child(above).child(below)
    };
    col().w_full().h_full().child(bar).child(body)
}

const RULES: [(&str, &str); 4] = [("Whole body in view", "Head to feet, with room for every step."), ("Camera still", "On something solid, hip high, 3 to 6 m away."),
    ("One take", "5 to 30 seconds. Start and end standing still."), ("Clear to see", "Even light, flat floor, fitted clothes, 30 fps or more.")];

/// The drawings are shared with the browser version.
pub fn sketch(s: &App, svg: &'static [u8], w: f32, h: f32) -> El {
    let spot = el().size(w, h);
    match &s.results.cache { Some(cache) => spot.pixels_fit(cache.svg(svg, w, 2.0).pixels(), SurfaceFit::Fit), None => spot }
}

fn start(s: &App, room: f32, layer: &mut Vec<El>) -> El {
    let told = s.motion.told.as_ref();
    let (ready, adding) = (told.is_some_and(|t| t.ready), s.motion.adding > 0);
    let mut choose = row().key("choose").h(40.0).px(22.0).gap(8.0).radius(20.0).center().fill(if ready { INK } else { SURFACE_3 }).label("Choose a film")
        .children(adding.then(|| dialogs::spinner(14.0))).child(text(if adding { "Adding" } else { "Choose a film" }).font(TextStyle::new(14.0, 500.0)).color(if ready { GROUND } else { INK_4 }));
    if ready && !adding {
        let films = ["mp4", "mov", "m4v", "webm", "mkv", "avi", "ogv"].map(String::from).to_vec();
        choose = choose.hover_fill(INK_2).on_press(move |_: &mut App, tx: &mut Tx| tx.open_files(FileDialogOptions { title: "Choose a film".into(), filters: vec![("Films".into(), films.clone())], ..Default::default() }, |s: &mut App, picked, _| match picked {
            Ok(Some(paths)) => add(s, &paths),
            Ok(None) => {}
            Err(e) => s.motion.error = e.to_string(),
        }));
    }
    let note = told.filter(|t| !t.ready).map_or("Or drop it here. MP4, MOV or WebM. It stays on this computer.", |t| &t.note);
    let drop = col().w_full().py(34.0).gap(12.0).items_center().radius(20.0).fill(SURFACE_1).border(1.0, LINE_STRONG)
        .child(icon(&FILM, 26.0).color(INK_2)).child(row().gap(12.0).center_y().child(robots(s, layer)).child(choose)).child(say(note, 12.0, INK_3)).children((s.dropping && ready).then(|| drop_here("Drop the film")));

    let wide = room > 860.0;
    let rules = col().gap(14.0).children(RULES.map(|(name, why)| col().key(name).gap(3.0).child(row().gap(8.0).center_y().child(icon(&CHECK, 13.0).color(PASS)).child(text(name).font(TextStyle::new(13.0, 500.0)).color(INK)))
        .child(el().pl(21.0).child(say(why, 12.0, INK_3)))));
    let setup = sketch(s, include_bytes!("../../ui/public/motion/setup.svg"), 480.0, 209.0).role("image").label("A camera on a tripod at hip height, 3 to 6 metres from one person who fits in the picture from head to feet");
    let guide = if wide { row().gap(40.0) } else { col().gap(24.0) }.w_full().center().child(setup).child(rules);
    let avoid = [(&include_bytes!("../../ui/public/motion/cut.svg")[..], "Feet cut off"), (include_bytes!("../../ui/public/motion/shaky.svg"), "Moving camera"), (include_bytes!("../../ui/public/motion/crowd.svg"), "Other people"), (include_bytes!("../../ui/public/motion/hold.svg"), "Holding things")]
        .map(|(svg, words)| col().key(words).grow(1.0).flex_basis(0.0).gap(6.0).items_center().child(sketch(s, svg, 144.0, 105.0)).child(say(words, 12.0, INK_3)));

    let mut page = col().w_full().max_w(896.0).gap(28.0).py(16.0)
        .child(col().w_full().gap(8.0).child(text("Move like you").font(TextStyle::new(34.0, 600.0)).color(INK).align(rune::Align::Center).w_full())
            .child(say("Film a person. A robot copies the move and has to stay on its feet in physics.", 13.0, INK_3).align(rune::Align::Center).wrap().w_full()))
        .child(drop).children((!s.motion.error.is_empty()).then(|| say(s.motion.error.clone(), 12.0, FAIL).align(rune::Align::Center).wrap().w_full()))
        .child(guide).child(row().w_full().gap(16.0).children(avoid));
    if let Some(told) = told.filter(|t| !t.motions.is_empty()) {
        page = page.child(col().w_full().gap(12.0).child(strong("Your motions", 13.0)).child(row().w_full().gap(12.0).flex_wrap().children(told.motions.iter().map(|m| {
            let id = m.id.clone();
            let still = picture(s, &m.picture(m.pictures / 2)).filter(|_| m.pictures > 0);
            let top = el().w_full().h(163.0).center().clip_rounded(11.0).child(match still { Some(image) => whole(&image, SurfaceFit::Fill), None => icon(&FILM, 20.0).color(INK_4) });
            col().key(m.id.clone()).w(290.0).radius(12.0).fill(SURFACE_1).hover_fill(SURFACE_2).border(1.0, LINE).label(m.name.clone()).child(top)
                .child(row().w_full().padding(10.0).gap(8.0).center_y().justify_between().child(say(m.name.clone(), 13.0, INK).truncate().shrink().min_w(0.0)).child(state(m)))
                .on_press(move |s: &mut App| pick(s, id.clone()))
        }))));
    }
    col().key("motions").w_full().h_full().padding(24.0).items_center().scroll(ScrollSpec { stick_bottom: false }).child(page)
}

pub fn page(s: &App, cx: &Cx<App>, side: f32, layer: &mut Vec<El>) -> El {
    match s.motion.open() {
        Some(item) => open(s, item, layer).key(format!("motion-{}", item.id)),
        None => start(s, cx.window_width() - side, layer),
    }
}

/// For headless pictures: the list, or with `OPENVERTICAL_RUN` as a name, that film.
#[cfg(debug_assertions)]
pub fn stand(s: &mut App, open: bool) {
    s.motion.here = true;
    s.motion.told = api::get("/api/motions").ok();
    let name = std::env::var("OPENVERTICAL_FILM").unwrap_or_default();
    s.motion.chosen = s.motion.told.iter().flat_map(|t| &t.motions).find(|m| open && m.name == name).map(|m| m.id.clone()).unwrap_or_default();
    s.results.leave();
    sync(s);
    let all: Vec<_> = s.motion.pictures.keys().filter_map(|url| picture(s, url)).collect();
    while all.iter().any(|i| !i.is_ready() && i.error().is_none()) { std::thread::sleep(Duration::from_millis(5)); }
    std::mem::forget(all); // they stay unpacked until the picture is taken
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_film_keeps_step_with_the_robot() {
        let done = Outcome { speed: 0.5, every: 0.1, pictures: 20, ..Outcome::default() };
        assert_eq!([0.0, 1.0, 2.0, 99.0].map(|at| shown(at, &done)), [0, 5, 10, 19]);
        assert_eq!(shown(1.0, &Outcome::default()), 0);
    }

    #[test]
    fn a_row_of_the_service_is_understood() {
        let told: Told = serde_json::from_str(r#"{"ready":true,"note":"","motions":[{"id":"a","name":"Kata","status":"done","step":"save","share":1,"created_at":"x","error":null,"result":{"fell":false,"held":4.94,"seconds":4.94,"speed":1.0,"notes":["n"],"off_mm":38,"drift_mm":1000,"motor":null,"pictures":75,"every":0.0667},"pictures":75}]}"#).unwrap();
        assert!(told.motions[0].done().is_some_and(|d| d.pictures == 75) && !told.motions[0].busy());
    }
}
