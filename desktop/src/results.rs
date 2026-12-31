//! Everything a run produced: geometry, plots, numbers, checks, files and the report.

use std::collections::{BTreeMap, HashMap, HashSet};
use std::sync::Arc;

use rune::{Color, El, Image, ImageCache, LineCap, Pixels, ScrollSpec, Shape, StrokeStyle, TextStyle, canvas, col, el, row, text};
use rune_kit::{Markdown, MissingImage, Select, SelectState};
use serde_json::Value;

use crate::api::{self, Outcome, Row, Run, show};
use crate::look::*;
use crate::model::{Eye, Model};

use crate::player;
use crate::teardown::Way;
use crate::ui::*;
use crate::{App, Tab, canvas as graph, recording, viewer};

#[derive(Default)]
pub struct Results {
    /// Read on the spot instead of in the background, for headless pictures.
    pub wait: bool,
    pub cache: Option<ImageCache>,
    pub view: Option<String>,
    /// The plots and films are listed, instead of a model.
    pub listed: bool,
    /// How the model is laid out, and which step of the board is on screen.
    pub lay: viewer::Lay,
    pub board: viewer::Board,
    pub prints: crate::prints::Room,
    file: Option<String>,
    whole: bool,
    /// What was asked for, so nothing is read twice. Holds the newest key for each address.
    pub asked: HashMap<String, String>,
    pub model: Option<(String, Result<Arc<Model>, String>)>,
    pub images: HashMap<String, Result<Image, String>>,
    pub decoding: Vec<Image>,
    pub texts: HashMap<String, Arc<Vec<String>>>,
    pub eye: Eye,
    pub player: player::Player,
    /// How a recording is looked at.
    pub record: crate::recording::Room,
    pub graphs: crate::graphs::Room,
    /// Which values are read in Data. It stays from run to run.
    pub about: String,
    /// Nothing in 3D is on screen, so nothing is drawn.
    pub unseen: bool,
    /// Names of parts that are not drawn.
    pub hidden: HashSet<String>,
    pub wire: bool,
    /// What stands around a picked part stays as it is, instead of turning to glass.
    pub plain: bool,
    pub pane: [f32; 2],
    /// How much of the lessons can be seen at once.
    pub room: f32,
    /// The viewer is one pane of the overview: less room, and the simulations come first.
    pub beside: bool,
    /// How wide the open tab is, so the charts can share it out.
    pub width: f32,
    /// The simulations side by side.
    pub wall: crate::wall::Wall,
    pub pixels: Option<Pixels>,
    axes: [String; 3],
    menus: [SelectState; 3],
    note: (String, String),
}

pub fn ends(name: &str, kinds: &[&str]) -> bool {
    name.rsplit_once('.').is_some_and(|(_, kind)| kinds.contains(&kind.to_lowercase().as_str()))
}
pub const PICTURES: [&str; 5] = ["png", "jpg", "jpeg", "gif", "svg"];
pub const FILMS: [&str; 2] = ["mp4", "webm"];
/// Pictures that can be shown small beside a message.
pub fn pictured(name: &str) -> bool {
    ends(name, &["png", "jpg", "jpeg", "gif", "webp"])
}
fn binary(name: &str) -> bool {
    ends(name, &["glb", "stl", "step", "stp", "zip", "msh", "npz", "npy", "html", "png", "jpg", "jpeg", "gif"]) || ends(name, &FILMS)
}

impl Results {
    /// Whether a picture became ready, so that the text around it is laid out again.
    pub fn landed(&mut self) -> bool {
        let before = self.decoding.len();
        self.decoding.retain(|i| !i.is_ready() && i.error().is_none());
        self.decoding.len() < before
    }
    #[cfg(debug_assertions)]
    pub fn pending(&mut self) -> bool {
        self.landed();
        !self.decoding.is_empty()
    }
    /// The 3D view is what is on screen, not a plot or a picture.
    pub fn modelled(&self, run: Option<&Run>) -> bool {
        run.and_then(|r| viewer::shown(self, r)).is_some_and(|n| ends(&n, &["glb"]))
    }
    pub fn motion(&self) -> Option<&crate::model::Motion> {
        self.model.as_ref()?.1.as_ref().ok()?.motion.as_ref()
    }

    /// Another run is being opened: nothing picked or loaded for this one applies.
    pub fn leave(&mut self) {
        *self = Results { wait: self.wait, cache: self.cache.take(), pane: self.pane, width: self.width, axes: std::mem::take(&mut self.axes), about: std::mem::take(&mut self.about), ..Results::default() };
    }

    fn file<'a>(&'a self, run: &'a Run) -> Option<&'a str> {
        self.file.as_ref().filter(|f| run.files.contains(f)).or_else(|| run.changed.iter().find(|n| n.ends_with(".py")))
            .or_else(|| run.files.iter().find(|n| *n == "verify.py")).or_else(|| run.files.first()).map(String::as_str)
    }
}

pub fn load<T: Send + 'static>(s: &mut App, work: impl FnOnce() -> T + Send + 'static, then: impl FnOnce(&mut App, T) + Send + 'static) {
    if s.results.wait {
        let answer = work();
        then(s, answer);
    } else {
        s.away(work, then);
    }
}

/// `![alt](source)` in a report, as written.
fn report_images(report: &str) -> Vec<String> {
    report.split("![").skip(1).filter_map(|rest| rest.split_once("](")?.1.split_once(')').map(|(src, _)| src.split_whitespace().next().unwrap_or_default().to_owned())).filter(|s| !s.is_empty()).collect()
}

/// A file keeps its name while the loop rewrites it: a model or drawing is read again as soon as it changed, the rest with each step of the loop.
fn mark(run: &Run, name: &str) -> String {
    run.versions.get(name).map_or_else(|| format!("{}{}", run.attempts.len(), run.status), u64::to_string)
}

pub fn paged(name: &str) -> bool {
    ends(name, &["html"]) || ends(name, &FILMS)
}

/// The plot or animation on screen: its address, and which version of it.
pub fn page(s: &App) -> Option<(String, String)> {
    let run = s.run.as_ref().filter(|_| s.tab.views() && !s.composing() && !s.aside())?;
    viewer::shown(&s.results, run).filter(|n| paged(n)).map(|n| (api::file_url(&run.id, &n, "files"), mark(run, &n)))
}

/// Reads a model, unless this version of it is here already.
pub fn solid(s: &mut App, url: String, mark: String) {
    if s.results.asked.get(&url) == Some(&mark) {
        return;
    }
    // Only one model is kept, so an earlier one is read again when it comes back.
    s.results.asked.retain(|k, _| !k.ends_with(".glb"));
    s.results.asked.insert(url.clone(), mark);
    let key = url.clone();
    load(s, move || api::get_bytes(&url).and_then(|b| crate::model::read(&b)).map(Arc::new), move |s, model| {
        if !s.results.asked.contains_key(&key) { return; }
        let turned = s.results.model.as_ref().is_some_and(|(k, _)| crate::prints::same_scene(k, &key));
        let same = turned || s.results.model.as_ref().is_some_and(|(k, _)| *k == key);
        if !same {
            s.results.hidden.clear();
            if !s.results.wait { s.results.lay.way = Way::default(); } // a picture was told how
            s.results.player = player::Player::default();
            s.results.record.leave();
        }
        if let (false, Ok(model)) = (same, &model) { s.results.hidden.extend(model.motion.iter().flat_map(|m| m.film.hidden.iter().cloned())); }
        s.results.pixels = None;
        let was = if same { s.results.motion().map_or(0.0, |m| m.length) } else { f32::MAX };
        let before = s.results.model.replace((key, model)).filter(|_| !turned && (same || s.results.lay.steps()));
        s.results.settle(!same);
        if let Some((_, Ok(model))) = &s.results.model { s.results.lay.on.retain(|name| model.parts.iter().any(|p| p.name == *name)); }
        s.results.lay.fresh.clear();
        if let Some((_, Ok(before))) = before { viewer::news(s, &before); }
        if s.results.wait { s.results.player.stand(); }
        // While it is recorded the newest is shown, and what comes in is played, until somebody looks at another moment.
        let (live, length) = (player::live(s) && !s.results.wait, s.results.motion().map_or(0.0, |m| m.length));
        if live { s.results.player.at = s.results.player.at.max(was).min(length); }
        crate::recording::beat(s);
        s.results.paint(true);
        let more = if live { !s.results.player.playing && s.results.player.at < length } else { !same };
        if more && length > 0.0 && !s.results.wait { player::play(s); }
    });
}

/// Reads what the open screen needs and does not have yet.
pub fn sync(s: &mut App) {
    if s.learning {
        let run = s.pupil();
        let shown = run.lessons.iter().filter_map(|l| l.answer.as_deref()).flat_map(report_images).filter(|n| ends(n, &PICTURES)).map(|n| (link_target(&run.thread, &n), mark(run, &n), n)).collect();
        fetch(s, shown, false);
    }
    if s.motion.here { return crate::motion::sync(s); }
    if s.aside() { return; }
    s.results.beside = s.tab == Tab::Overview;
    let unseen = s.tab == Tab::Data;
    if std::mem::replace(&mut s.results.unseen, unseen) && !unseen { s.results.paint(true); }
    crate::wall::sync(s);
    let Some(run) = &s.run else { return };
    if crate::prints::shown(s, run) { return crate::prints::sync(s); }
    let id = run.id.clone();
    let mut wanted: Vec<(String, String)> = Vec::new(); // address, name
    match s.tab {
        Tab::Overview | Tab::Viewer => wanted.extend(viewer::shown(&s.results, run).filter(|n| !paged(n)).map(|n| (api::file_url(&id, &n, "files"), n))),
        Tab::Data => wanted.extend(crate::recording::read(&s.results, run).map(str::to_owned).into_iter().chain(crate::graphs::needs(&s.results, run)).map(|n| (api::file_url(&id, &n, "files"), n))),
        Tab::Files => wanted.extend(s.results.file(run).filter(|n| !binary(n)).map(|n| {
            let kind = if run.changed.iter().any(|c| c == n) && !s.results.whole { "diff" } else { "files" };
            (api::file_url(&id, n, kind), n.to_owned())
        })),
        Tab::Report => wanted.extend(report_images(run.report.as_deref().unwrap_or_default()).into_iter().filter(|n| ends(n, &PICTURES)).map(|n| (link_target(&id, &n), n))),
        _ => {}
    }
    let wanted = wanted.into_iter().map(|(url, name)| (url, mark(run, &name), name)).collect();
    fetch(s, wanted, s.tab == Tab::Files);
}
/// Loads files that are not here yet, or are here in an older version: address, version, name. `words`: pictures too are read as text.
fn fetch(s: &mut App, wanted: Vec<(String, String, String)>, words: bool) {
    for (url, mark, name) in wanted {
        if ends(&name, &["glb"]) {
            solid(s, url, mark);
            continue;
        }
        if s.results.asked.get(&url) == Some(&mark) {
            continue;
        }
        s.results.asked.insert(url.clone(), mark);
        let (from, key) = (url.clone(), url);
        if ends(&name, &PICTURES) && !words {
            load(s, move || api::get_bytes(&from), move |s, bytes| {
                let Some(cache) = &s.results.cache else { return };
                // A drawing says how many millimetres it is, not how large it is looked at.
                let image = bytes.map(|b| if ends(&name, &["svg"]) { cache.svg(b, 1200.0, 2.0) } else { cache.load(b) });
                s.results.decoding.extend(image.as_ref().ok().cloned());
                s.results.images.insert(key, image);
            });
        } else {
            load(s, move || api::get_bytes(&from), move |s, bytes| {
                let words = bytes.map_or_else(|e| e, |b| String::from_utf8_lossy(&b).into_owned());
                s.results.texts.insert(key, Arc::new(words.lines().map(|l| l.replace('\t', "    ")).collect()));
            });
        }
    }
}

pub fn check_color(outcome: Outcome) -> Color {
    match outcome {
        Outcome::Passed => PASS,
        Outcome::Failed => FAIL,
        Outcome::Untested => WARN,
    }
}

pub fn stage(s: &App, run: &Run, layer: &mut Vec<El>) -> El {
    let mut bar = row().w_full().h(40.0).px(8.0).gap(2.0).center_y().border_sides([0.0, 0.0, 1.0, 0.0], LINE).role("tablist");
    for tab in Tab::ALL {
        let on = s.tab == tab;
        let name = format!("{tab:?}");
        bar = bar.child(row().key(name.clone()).h(26.0).px(12.0).center().radius(8.0).role("tab").a11y_selected(on).label(name.clone()).fill(if on { SURFACE_3 } else { GROUND }).hover_fill(if on { SURFACE_3 } else { SURFACE_2 })
            .child(text(name).font(TextStyle::new(12.0, if on { 500.0 } else { 400.0 })).color(if on { INK } else { INK_3 })).on_press(move |s: &mut App, tx: &mut rune::Tx| { s.tab = tab; s.zoom = Default::default(); sync(s); tx.scroll_to_x("history", f32::MAX); }));
    }
    let body = match s.tab {
        Tab::Overview => overview(s, run, layer),
        Tab::Workflow => graph::workflow(s, run, false),
        Tab::Viewer => viewer::viewer(s, run, layer),
        Tab::Data => data(s, run, layer),
        Tab::Checks => checks(run),
        Tab::Files => files(s, run),
        Tab::Report => report(s, run),
    };
    let page = col().key(format!("{}-{:?}", run.id, s.tab)).w_full().grow(1.0).min_h(0.0).child(body);
    col().child(bar).child(if s.tab == Tab::Overview { page } else { page.on_layout(measured) })
}
fn measured(s: &mut App, [_, _, w, _]: [f32; 4]) {
    s.results.width = w;
}

/// The simulations, the checks and the workflow at once: nothing has to be opened to see how a run stands.
fn overview(s: &App, run: &Run, layer: &mut Vec<El>) -> El {
    let (seen, (rows, old)) = (viewer::any(run), crate::flow::standing(run));
    let shown = seen || !rows.is_empty();
    let mut top = row().key("seen").w_full().min_h(0.0);
    if seen { top = top.flex_basis(0.0).grow(1.15); }
    if seen { top = top.child(col().key("views").grow(1.0).min_w(0.0).h_full().on_layout(measured).child(viewer::viewer(s, run, layer))); }
    if !rows.is_empty() {
        let mut list = col().key("results").h_full().px(14.0).py(4.0).scroll(ScrollSpec { stick_bottom: false }).label("Checks");
        let across = if seen { 1 } else { 3 };
        list = if seen { list.w(240.0).border_sides([0.0, 0.0, 0.0, 1.0], LINE) } else { list.w_full().max_h(260.0) };
        if old { list = list.child(say("Before the change being made now", 12.0, INK_3).py(10.0)); }
        let mut cells: Vec<El> = rows.into_iter().enumerate().map(|(i, r)| {
            let word = match r.outcome() { Outcome::Passed => "passed", Outcome::Failed => "failed", Outcome::Untested => "needs_physical_test" };
            col().key(format!("result-{i}")).grow(1.0).flex_basis(0.0).min_w(0.0).py(10.0).gap(5.0).border_sides([0.0, 0.0, 1.0, 0.0], LINE).layer_opacity(if old { 0.6 } else { 1.0 })
                .child(row().w_full().gap(8.0).items_start().child(say(show(&r.name), 12.0, INK_2).wrap().grow(1.0).min_w(0.0)).child(result_pill(word, None)))
                .child(row().w_full().gap(8.0).center_y().child(mono(r.value(), 13.0, INK).selectable(true)).child(mono(show(&r.limit), 11.0, INK_3).wrap().align(rune::Align::End).grow(1.0).min_w(0.0)))
        }).collect();
        while cells.len() % across > 0 { cells.push(el().grow(1.0).flex_basis(0.0)); }
        let mut cells = cells.into_iter();
        while cells.len() > 0 { list = list.child(row().w_full().gap(24.0).children(cells.by_ref().take(across).collect::<Vec<_>>())); }
        top = top.child(list);
    }
    col().w_full().h_full().children(shown.then_some(top)).child(col().key("flow").border_sides([if shown { 1.0 } else { 0.0 }, 0.0, 0.0, 0.0], LINE).w_full().grow(1.0).flex_basis(0.0).min_h(0.0).child(graph::workflow(s, run, true)))
}

pub fn names<'a>(list: impl Iterator<Item = &'a String>, open: &str, changed: &[String], width: f32, pick: fn(&mut App, String)) -> El {
    col().key("names").w(width).h_full().padding(8.0).gap(2.0).border_sides([0.0, 1.0, 0.0, 0.0], LINE).scroll(ScrollSpec { stick_bottom: false }).children(list.map(|name| {
        let (on, own) = (name == open, name.clone());
        let mut line = row().key(name.clone()).w_full().h(24.0).px(8.0).gap(5.0).center_y().radius(5.0).label(name.clone()).help(name.clone()).fill(if on { SURFACE_3 } else { GROUND }).hover_fill(if on { SURFACE_3 } else { SURFACE_2 });
        if changed.contains(name) {
            line = line.child(dot(COPPER, 6.0));
        }
        line.child(mono(name.clone(), 11.0, if on { INK } else { INK_3 }).truncate().elide_middle().grow(1.0).min_w(0.0)).on_press(move |s: &mut App| pick(s, own.clone()))
    }))
}

// ---------------------------------------------------------------- Data

struct Point {
    x: f64,
    y: f64,
    color: Color,
    tag: String,
    current: bool,
    note: String,
    run: Option<String>,
}

/// "<= 1.5" gives 1.5; "between 2 and 4" gives both. Words such as "physical test" give no line.
pub fn limits(text: &str) -> Vec<f64> {
    let text = text.trim().to_lowercase();
    if !["<", ">", "≤", "≥", "between"].iter().any(|start| text.starts_with(start)) {
        return Vec::new();
    }
    text.split(|c: char| !(c.is_ascii_digit() || ".-+e".contains(c))).filter(|t| t.contains(|c: char| c.is_ascii_digit())).filter_map(|t| t.trim_end_matches(['.', '-', 'e']).parse().ok()).collect()
}

/// Round numbers spanning `low..high`, about `count` of them.
pub fn ticks(low: f64, high: f64, count: f64) -> Vec<f64> {
    let raw = (high - low) / count;
    if !raw.is_finite() || raw <= 0.0 {
        return Vec::new();
    }
    let unit = 10f64.powf(raw.log10().floor());
    let step = [1.0, 2.0, 5.0, 10.0].into_iter().map(|m| m * unit).find(|s| *s >= raw).unwrap_or(raw);
    ((low / step).ceil() as i64..=(high / step).floor() as i64).map(|i| i as f64 * step).collect()
}

const CHART: f32 = 220.0;

/// As many charts side by side as stay readable, sharing the whole width.
fn chart_width(width: f32) -> f32 {
    let room = width.max(380.0) - 24.0;
    let across = ((room + 12.0) / (340.0 + 12.0)).floor().max(1.0);
    ((room + 12.0) / across).floor() - 12.0
}

fn scatter(s: &App, width: f32, name: &str, points: Vec<Point>, x_label: &str, limit: &str, whole: bool) -> El {
    let (w, h) = (chart_width(width) - 18.0, CHART);
    let (l, r, t, b) = (52.0, w - 12.0, 10.0, h - 34.0);
    let lines = limits(limit);
    let span = |values: &mut dyn Iterator<Item = f64>| {
        let (low, high) = values.fold((f64::MAX, f64::MIN), |(a, b), v| (a.min(v), b.max(v)));
        let gap = if high > low { high - low } else if low != 0.0 { low.abs() } else { 1.0 } * 0.12;
        (low - gap, high + gap)
    };
    let (x0, x1) = span(&mut points.iter().map(|p| p.x));
    let (y0, y1) = span(&mut points.iter().map(|p| p.y).chain(lines.iter().copied()));
    let px = |v: f64| l + ((v - x0) / (x1 - x0)) as f32 * (r - l);
    let py = |v: f64| b - ((v - y0) / (y1 - y0)) as f32 * (b - t);
    let mut shape = Shape::new();
    let mut marks = Vec::new();
    for v in ticks(y0, y1, 5.0) {
        shape = shape.line([l, py(v)], [r, py(v)], 1.0, LineCap::Butt, LINE);
        marks.push(mono(api::number(v), 9.0, INK_4).align(rune::Align::End).absolute(0.0, py(v) - 6.0).w(l - 6.0));
    }
    for v in ticks(x0, x1, 5.0).into_iter().filter(|v| !whole || v.fract() == 0.0) {
        marks.push(mono(if whole { format!("#{v}") } else { api::number(v) }, 9.0, INK_4).align(rune::Align::Center).absolute(px(v) - 24.0, b + 5.0).w(48.0));
    }
    for v in lines {
        shape = shape.stroke_styled(vec![[l, py(v)], [r, py(v)]], false, 1.0, StrokeStyle::new().with_dash_array([5.0, 4.0]), FAIL);
    }
    for (i, p) in points.into_iter().enumerate() {
        let size = if p.current { 12.0 } else { 8.0 };
        let (x, y) = (px(p.x), py(p.y));
        if !p.tag.is_empty() {
            marks.push(mono(p.tag.clone(), 9.0, INK_3).absolute(x + 8.0, y - 14.0));
        }
        // The target is larger than the mark, so a point is easy to rest on.
        let (chart, note) = (name.to_owned(), p.note.clone());
        let mut mark = dot(p.color, size);
        if p.current {
            mark = mark.border(1.5, INK);
        }
        let mut target = el().key(format!("point-{i}")).size(18.0, 18.0).center().absolute(x - 9.0, y - 9.0).label(p.note).child(mark)
            .on_hover_change(move |s: &mut App, over, _| s.results.note = if over { (chart.clone(), note.clone()) } else { Default::default() });
        if let Some(run) = p.run {
            target = target.on_press(move |s: &mut App| s.show(&run, None));
        }
        marks.push(target);
    }
    let note = if s.results.note.0 == name { s.results.note.1.clone() } else { x_label.to_owned() };
    col().key(name.to_owned()).w(w + 18.0).padding(8.0).gap(4.0).radius(8.0).fill(SURFACE_0).border(1.0, LINE).label(format!("{name} against {x_label}"))
        .child(say(name, 12.0, INK_2).truncate().help(name).w_full())
        .child(el().size(w, h - 14.0).child(canvas(shape).absolute(0.0, 0.0).size(w, h).inert()).children(marks))
        .child(mono(note, 10.0, INK_3).truncate().align(rune::Align::Center).w_full())
}

fn picker(s: &App, which: usize, words: &str, keys: &[String], current: &str, layer: &mut Vec<El>) -> El {
    row().gap(8.0).center_y().child(say(words, 12.0, INK_3)).child(Select::new(format!("axis-{which}"), keys).label(words).current(Some(current)).open_state(&s.results.menus[which], move |s: &mut App| &mut s.results.menus[which])
        .on_choose(move |s: &mut App, key, _| s.results.axes[which] = key.to_owned()).build(kit(), layer))
}

fn numeric<'a>(rows: impl Iterator<Item = &'a serde_json::Map<String, Value>>) -> Vec<String> {
    let mut keys: Vec<String> = Vec::new();
    for (k, v) in rows.flatten() {
        if v.is_number() && !keys.contains(k) {
            keys.push(k.clone());
        }
    }
    keys
}

/// What this run measured, its graphs and pictures, and how the runs of the goal stand against each other.
fn data(s: &App, run: &Run, layer: &mut Vec<El>) -> El {
    let Some(name) = recording::read(&s.results, run) else { return crate::graphs::shelf(s, run, layer, |width, layer| compare(s, run, width, layer)) };
    let other = crate::graphs::page(&s.results, run).map(|_| crate::graphs::wall(s, run, layer).unwrap_or_else(|| compare(s, run, s.results.width - recording::SIDE, layer)));
    recording::readings(s, run, &api::file_url(&run.id, name, "files"), other)
}

fn compare(s: &App, run: &Run, width: f32, layer: &mut Vec<El>) -> El {
    let mut out = col().key("data").w_full().h_full().padding(12.0).gap(12.0).scroll(ScrollSpec { stick_bottom: false });
    let mut keys = numeric(run.sweep.iter());
    // An axis that never changes shows nothing.
    let varies = |k: &String| { let mut all = run.sweep.iter().filter_map(|r| r.get(k)); let first = all.next(); all.any(|v| Some(v) != first) };
    if keys.iter().any(varies) {
        keys.retain(varies);
    }
    if let (Some(first), Some(end)) = (keys.first(), keys.last()) {
        let [_, x, y] = &s.results.axes;
        let (x, y) = (keys.iter().find(|k| *k == x).unwrap_or(first), keys.iter().find(|k| *k == y).unwrap_or(end));
        let points: Vec<Point> = run.sweep.iter().filter_map(|r| Some(Point {
            x: r.get(x)?.as_f64()?, y: r.get(y)?.as_f64()?, tag: String::new(), current: false, run: None,
            color: check_color(Row { pass: r.get("pass").cloned().unwrap_or_default(), ..Row::default() }.outcome()),
            note: r.iter().map(|(k, v)| format!("{k} {}", show(v))).collect::<Vec<_>>().join(", "),
        })).collect();
        out = out.child(row().gap(6.0).child(strong(format!("{} designs evaluated in this run", run.sweep.len()), 12.0)).child(say(if run.attempts.iter().any(|a| a.search.is_some()) { "sizes searched by the app" } else { "as reported by the agent" }, 12.0, INK_4)))
            .child(row().gap(16.0).child(picker(s, 2, "Y", &keys, y, layer)).child(picker(s, 1, "X", &keys, x, layer)));
        if !points.is_empty() {
            out = out.child(scatter(s, width, &format!("{y} against {x}"), points, x, "", false));
        }
    }
    let mut axes = vec!["Run number".to_owned()];
    axes.extend(numeric(run.runs.iter().map(|r| &r.params)));
    let axis = axes.iter().find(|a| **a == s.results.axes[0]).unwrap_or(&axes[0]).clone();
    let mut order: Vec<String> = Vec::new();
    let mut charts: BTreeMap<String, (String, Vec<Point>)> = BTreeMap::new();
    for item in &run.runs {
        for check in &item.checks {
            let x = if axis == axes[0] { Some(f64::from(item.number)) } else { item.params.get(&axis).and_then(Value::as_f64) };
            let (Some(x), Some(y)) = (x, check.measured.as_f64()) else { continue };
            let name = show(&check.name);
            if !order.contains(&name) {
                order.push(name.clone());
            }
            let chart = charts.entry(name).or_default();
            chart.0 = show(&check.limit);
            chart.1.push(Point { x, y, color: check_color(check.outcome()), tag: format!("#{}", item.number), current: item.id == run.id, run: Some(item.id.clone()),
                note: format!("{}: {} (limit {})", item.called(), check.value(), show(&check.limit)) });
        }
    }
    out = out.child(picker(s, 0, "Checks across runs, X axis", &axes, &axis, layer));
    if order.is_empty() {
        return out.child(say("No results yet.", 12.0, INK_3));
    }
    let label = if axis == axes[0] { "Run" } else { &axis };
    out.child(row().w_full().gap(12.0).flex_wrap().items_start().children(order.into_iter().filter_map(|name| charts.remove(&name).map(|(limit, points)| scatter(s, width, &name, points, label, &limit, axis == axes[0])))))
}

// ---------------------------------------------------------------- Checks, files, report

/// A table whose first column takes the room the others leave.
fn table(head: &[(&str, f32)], rows: Vec<Vec<El>>) -> El {
    let line = |cells: Vec<El>| row().w_full().px(12.0).py(7.0).gap(14.0).items_start().children(cells.into_iter().zip(head).map(|(cell, (_, w))| if *w > 0.0 { cell.w(*w) } else { cell.grow(1.0).min_w(0.0) }));
    let mut out = col().w_full().radius(8.0).border(1.0, LINE).clip_rounded(8.0).child(line(head.iter().map(|(name, _)| say(*name, 12.0, INK_3)).collect()).fill(SURFACE_1));
    for cells in rows {
        out = out.child(rule()).child(line(cells));
    }
    out
}

fn checks(run: &Run) -> El {
    let cell = |v: &Value, color: Color| say(show(v), 12.0, color).wrap_anywhere().selectable(true);
    let mut out = col().key("checks").w_full().h_full().padding(16.0).gap(14.0).scroll(ScrollSpec { stick_bottom: false })
        .child(row().gap(10.0).center_y().child(strong(format!("Checks of run {}", run.number), 14.0)).child(check_status(run)));
    if !run.checks.is_empty() {
        let mut sorted: Vec<&Row> = run.checks.iter().collect();
        sorted.sort_by_key(|c| c.outcome() as u8);
        out = out.child(table(&[("Output", 0.0), ("Limit", 150.0), ("Value", 150.0), ("Result", 100.0)], sorted.into_iter().map(|c| {
            let word = match c.outcome() { Outcome::Passed => "passed", Outcome::Failed => "failed", Outcome::Untested => "needs_physical_test" };
            vec![cell(&c.name, INK), mono(show(&c.limit), 12.0, INK_2).wrap(), mono(c.value(), 12.0, INK).wrap(), row().child(result_pill(word, None))]
        }).collect()));
    }
    if !run.review.is_empty() {
        out = out.child(strong("Independent audit", 14.0)).child(table(&[("Requirement", 0.0), ("Result", 100.0), ("Why", 380.0)], run.review.iter().map(|r| {
            vec![cell(&r.text, INK), row().child(result_pill(&show(&r.status), None)), cell(&r.reason, INK_2)]
        }).collect()));
    } else if !run.requirements.is_empty() {
        let get = |r: &serde_json::Map<String, Value>, k: &str| r.get(k).cloned().unwrap_or_default();
        out = out.child(strong("Requirements", 14.0)).child(table(&[("Requirement", 0.0), ("Source", 120.0)], run.requirements.iter().map(|r| vec![cell(&get(r, "text"), INK), cell(&get(r, "source"), INK_3)]).collect()));
    }
    out.children(run.findings.iter().map(|f| row().w_full().gap(8.0).items_start().child(say("•", 12.0, INK_3)).child(cell(f, INK_2).grow(1.0).min_w(0.0))))
}

pub fn save(s: &mut App, url: &str, name: &str, tx: &mut rune::Tx) {
    let (url, name) = (url.to_owned(), name.rsplit('/').next().unwrap_or(name).to_owned());
    let options = rune::FileDialogOptions { file_name: Some(name), ..Default::default() };
    s.trouble = None;
    tx.save_file(options, move |s: &mut App, picked, _| {
        let Ok(Some(path)) = picked else { return };
        s.away(move || api::get_bytes(&url).and_then(|b| std::fs::write(path, b).map_err(|e| e.to_string())), |s, done| s.trouble = done.err().map(|e| format!("The file was not saved: {e}")));
    });
}

fn files(s: &App, run: &Run) -> El {
    let Some(open) = s.results.file(run) else { return empty("No files yet.") };
    let changed = !binary(open) && run.changed.iter().any(|c| c == open);
    let diff = changed && !s.results.whole;
    let (url, name) = (api::file_url(&run.id, open, "files"), open.to_owned());
    let link = |words: &str| row().key(words.to_owned()).child(say(words, 12.0, COPPER));
    let mut head = row().w_full().h(34.0).px(12.0).gap(14.0).center_y().border_sides([0.0, 0.0, 1.0, 0.0], LINE).child(mono(open, 11.0, INK_3).truncate().grow(1.0).min_w(0.0));
    if changed {
        head = head.child(link(if diff { "Show whole file" } else { "Show changes" }).on_press(|s: &mut App| { s.results.whole = !s.results.whole; sync(s); }));
    }
    head = head.child(link("Save a copy").on_press(move |s: &mut App, tx: &mut rune::Tx| save(s, &url, &name, tx)));
    let address = api::file_url(&run.id, open, if diff { "diff" } else { "files" });
    let body = match s.results.texts.get(&address) {
        _ if binary(open) => empty("No preview for this file type."),
        None => empty("Loading"),
        Some(lines) => {
            // Only the lines in view are built, so a long log opens at once.
            let lines = lines.clone();
            col().key(address).w_full().h_full().py(10.0).scroll(ScrollSpec { stick_bottom: false }).child(col().key("lines").w_full().growth(rune::GrowthSpec::default()).virtual_rows(lines.len(), 17.0,
                |_: &App, i| i.to_string().into(),
                move |_: &App, i| {
                    let line = &lines[i];
                    let (ink, fill) = if !diff { (INK_2, None) } else if line.starts_with('+') && !line.starts_with("+++") { (PASS, Some(PASS.alpha(0.08))) }
                        else if line.starts_with('-') && !line.starts_with("---") { (FAIL, Some(FAIL.alpha(0.08))) } else if line.starts_with("@@") { (COPPER, None) } else { (INK_3, None) };
                    let shown = text(if line.is_empty() { " ".to_owned() } else { line.clone() }).font(TextStyle::new(11.0, 400.0).mono().lh(17.0)).color(ink).wrap_anywhere().w_full().px(12.0).selectable(true);
                    match fill { Some(c) => shown.fill(c), None => shown }
                }))
        }
    };
    row().w_full().h_full().child(names(run.files.iter(), open, &run.changed, 208.0, |s, name| { s.results.file = Some(name); sync(s); }))
        .child(col().grow(1.0).min_w(0.0).h_full().child(head).child(col().w_full().grow(1.0).min_h(0.0).child(body)))
}

/// Text by an agent, with the pictures that lie in the folder of `id`.
pub fn written(s: &App, words: &str, id: &str) -> El {
    let images: HashMap<String, Image> = s.results.images.iter().filter_map(|(k, v)| Some((k.clone(), v.as_ref().ok()?.clone()))).collect();
    let (id, own) = (id.to_owned(), id.to_owned());
    Markdown::new(words.to_owned()).selectable(true).wrap_anywhere(true).missing_image(MissingImage::AltText).images(move |src| images.get(&link_target(&id, src)).cloned())
        .on_link(move |s: &mut App, link| s.pending_link = Some(link_target(&own, link))).build(kit()).w_full()
}

fn report(s: &App, run: &Run) -> El {
    let Some(words) = run.report.as_deref().filter(|r| !r.is_empty()) else { return empty("The report appears when the run ends.") };
    let body = written(s, words, &run.id);
    col().key("report").w_full().h_full().padding(24.0).items_center().scroll(ScrollSpec { stick_bottom: false }).child(col().w_full().max_w(768.0).child(body))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn limits_come_from_words() {
        assert_eq!(limits("<= 1.5"), [1.5]);
        assert_eq!(limits("between 2 and -4.5e-1 mm"), [2.0, -0.45]);
        assert_eq!(limits("≥ 10"), [10.0]);
        assert!(limits("physical test of 3 parts").is_empty());
    }

    #[test]
    fn ticks_are_round_and_inside() {
        assert_eq!(ticks(0.0, 10.0, 5.0), [0.0, 2.0, 4.0, 6.0, 8.0, 10.0]);
        assert!(ticks(3.0, 3.0, 5.0).is_empty() && ticks(f64::NAN, 1.0, 5.0).is_empty());
    }

    #[test]
    fn charts_share_the_width() {
        for width in [380.0f32, 700.0, 840.0, 1300.0] {
            let one = chart_width(width);
            let across = ((width - 12.0) / (one + 12.0)).round();
            assert!(one >= 340.0 && one * across + 12.0 * (across - 1.0) <= width - 24.0, "{width}: {one}");
        }
    }

    #[test]
    fn report_pictures_are_found() {
        assert_eq!(report_images("a ![x](p/a.png) b ![](b.svg \"t\") ![broken](c"), ["p/a.png", "b.svg"]);
    }
}
