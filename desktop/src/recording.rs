//! Everything a robot, a test or a training run reported, on one time line: in the Viewer what it did, in Data what was measured.

use std::collections::{HashMap, HashSet};

use rune::{Align, Color, Cursor, Drag, El, Key, LineCap, ScrollSpec, Shape, StrokeStyle, SurfaceFit, TextEdit, TextStyle, canvas, col, el, icon, row, text, text_input};

use crate::api::{self, Run};
use crate::look::*;
use crate::model::{Film, Log, Model, Motion, Shots, Signal};
use crate::player::{self, keeps};
use crate::results::{Results, limits, load, sync, ticks};
use crate::ui::*;
use crate::cameras::{self, Place};
use crate::{App, Tab, viewer};

/// How it is looked at.
#[derive(Default)]
pub struct Room {
    pub size: [f32; 2],
    /// The value that is picked in Data.
    picked: String,
    /// The part, or the group of parts, that was lit last.
    part: String,
    /// The camera that is shown over the 3D view.
    large: String,
    /// The real cameras are shown, instead of what was recorded.
    pub live: bool,
    /// Somebody opened or folded the list of the parts.
    listed: Option<bool>,
    words: TextEdit,
    unfolded: HashMap<String, bool>,
    /// The row of a list under the pointer.
    near: String,
    /// The plot under the pointer, and the moment there.
    over: Option<(String, f32)>,
    /// The line of the log that was said last.
    said: Option<usize>,
    /// The checkpoint of this moment.
    flag: Option<usize>,
    /// Lists that have to bring a row into sight.
    pub scroll: Vec<(&'static str, String)>,
}

impl Room {
    /// No part is lit any more.
    pub fn dark(&mut self) { self.part.clear(); }
    /// This part was lit last.
    pub fn last(&mut self, part: Option<&String>) { self.part = part.cloned().unwrap_or_default(); }
    /// Another film is opened.
    pub fn leave(&mut self) {
        *self = Room { size: self.size, ..Room::default() };
    }
}

/// Films with a time line of their own.
pub fn told(name: &str) -> bool {
    matches!(name, "motion.glb" | "recording.glb")
}
/// Such a film is what is on screen.
pub fn here(s: &App) -> bool {
    !s.aside() && s.run.as_ref().is_some_and(|run| if s.tab == Tab::Data { read(&s.results, run).is_some() } else { s.tab.views() && viewer::shown(&s.results, run).is_some_and(|n| told(&n)) })
}
/// The films with values to read in Data: the recording comes first, then the motion.
fn films(run: &Run) -> impl Iterator<Item = &'static str> {
    ["recording.glb", "motion.glb"].into_iter().filter(|n| run.files.iter().any(|f| f == n))
}
pub fn read(r: &Results, run: &Run) -> Option<&'static str> {
    films(run).find(|n| r.view.as_deref() == Some(n)).or_else(|| films(run).next())
}

/// What a value is about, for the list beside the plots: what a training run is judged by first, anything else by where it was measured.
const TOPICS: [(&str, &[&str], &[&str]); 3] = [("Rewards", &["reward", "return", "score"], &[]), ("Policy", &["policy", "action", "entropy", "noise"], &["std", "kl"]), ("Learning", &["loss", "value_f", "valuef", "learning", "gradient", "train"], &[])];
fn topic(name: &str) -> String {
    let about = |word: &str| {
        // A word starts where a capital does: "strain" is not about training, "criticTrain" is.
        let mut plain = String::new();
        for c in word.chars() { if c.is_uppercase() && plain.ends_with(char::is_lowercase) { plain.push('_'); } plain.extend(c.to_lowercase()); }
        TOPICS.iter().find(|(_, starts, whole)| starts.iter().any(|w| plain.match_indices(w).any(|(i, _)| !plain[..i].ends_with(char::is_alphabetic))) || plain.split('_').any(|w| whole.contains(&w))).map(|t| t.0.to_owned())
    };
    let name = name.rsplit_once(" (").filter(|(_, unit)| unit.ends_with(')')).map_or(name, |(words, _)| words);
    let first = name.split('/').next().unwrap_or(name);
    about(first).or_else(|| about(last(name))).unwrap_or_else(|| {
        api::upper(&first.replace('_', " "))
    })
}
fn topics(signals: &[Signal]) -> Vec<(String, Vec<usize>)> {
    let mut found: Vec<(String, Vec<usize>)> = TOPICS.iter().map(|t| (t.0.to_owned(), Vec::new())).collect();
    for (i, s) in signals.iter().enumerate() {
        let title = topic(&s.name);
        match found.iter_mut().find(|(t, _)| *t == title) { Some((_, all)) => all.push(i), None => found.push((title, vec![i])) }
    }
    found.retain(|(_, all)| !all.is_empty());
    found
}
/// The checkpoints of a run, from the text stream that is called that.
pub fn checkpoints(logs: &[Log]) -> Vec<(f32, String)> {
    let mut all: Vec<_> = logs.iter().filter(|l| matches!(last(&l.name).to_lowercase().as_str(), "checkpoint" | "checkpoints")).flat_map(|l| l.times.iter().zip(&l.texts).map(|(at, words)| (*at, words.lines().next().unwrap_or_default().to_owned()))).collect();
    all.sort_by(|a, b| a.0.total_cmp(&b.0));
    all
}
/// What says how each checkpoint did: measured at the checkpoints and nowhere else, first of all what has to keep a limit, then a reward.
pub fn scored<'a>(flags: &[(f32, String)], signals: &'a [Signal]) -> Option<&'a Signal> {
    let worth = |s: &Signal| if s.limit.is_empty() { 0 } else { 2 } + usize::from(topic(&s.name) == "Rewards");
    // The newest checkpoint can be there before its value.
    let fits = |s: &Signal| s.times.len() > 1 && s.times.len() + 1 >= flags.len() && s.times.iter().all(|t| flags.iter().any(|(at, _)| (at - t).abs() < 1e-4));
    signals.iter().filter(|s| worth(s) > 0 && fits(s)).rev().max_by_key(|s| worth(s))
}
/// How wide the pictures of the cameras are, which stand on the 3D view at its right.
fn tiles(width: f32) -> f32 { (width * 0.2).clamp(120.0, 300.0) }
const LIST: f32 = 240.0;
/// The parts are listed on the 3D view, unless there is no room for it or somebody folded the list.
fn listed(r: &Room, width: f32) -> bool { r.listed.unwrap_or(width >= 700.0) }
/// How much of the width the list at the left and the cameras at the right cover.
pub fn beside(model: &Model, r: &Room, width: f32) -> [f32; 2] {
    let cameras = !model.parts.is_empty() && model.motion.as_ref().is_some_and(|m| r.live || !m.film.images.is_empty());
    [if listed(r, width) && parts(model).len() > 1 { ((LIST + 12.0) / width).min(0.4) } else { 0.0 }, if cameras { ((tiles(width) + 24.0) / width).min(0.4) } else { 0.0 }]
}

/// The last of rising `times` that has passed at `t`.
fn latest(times: &[f32], t: f32) -> Option<usize> {
    times.partition_point(|v| *v <= t + 1e-5).checked_sub(1)
}
fn last(path: &str) -> &str {
    path.rsplit('/').next().unwrap_or(path)
}

const LINES_: usize = 5;
struct Plot {
    key: String,
    title: String,
    unit: String,
    signals: Vec<usize>,
}
/// Values that belong in one plot: those of one stream, or the same quantity in several places. Never two units on one axis.
fn plots(signals: &[Signal], wanted: impl Iterator<Item = usize>) -> Vec<Plot> {
    let mut groups: Vec<(&str, &str, Vec<usize>)> = Vec::new();
    for i in wanted {
        let s = &signals[i];
        let name = if s.of.is_empty() { last(&s.name) } else { &s.of };
        match groups.iter_mut().find(|(n, u, _)| *n == name && *u == s.unit) { Some((.., all)) => all.push(i), None => groups.push((name, &s.unit, vec![i])) }
    }
    groups.into_iter().flat_map(|(name, unit, all)| {
        let many = all.len() > LINES_;
        all.chunks(LINES_).enumerate().map(|(n, some)| {
            let title = if some.len() == 1 && signals[some[0]].of.is_empty() { &signals[some[0]].name } else { name };
            let title = title.strip_suffix(&format!(" ({unit})")).unwrap_or(title);
            Plot { key: format!("{name}|{unit}{n}"), title: if many { format!("{title} {}", n + 1) } else { title.to_owned() }, unit: unit.to_owned(), signals: some.to_vec() }
        }).collect::<Vec<_>>()
    }).collect()
}
/// What tells the lines of one plot apart: the part of their names that differs.
fn short(at: usize, all: &[usize], signals: &[Signal]) -> String {
    let s = &signals[at];
    if !s.of.is_empty() { return s.name.get(s.of.len() + 1..).unwrap_or(&s.name).to_owned(); }
    let differs: Vec<&str> = s.name.split('/').enumerate().filter(|(i, word)| all.iter().any(|o| signals[*o].name.split('/').nth(*i) != Some(word))).map(|(_, word)| word).collect();
    if differs.is_empty() { last(&s.name).to_owned() } else { differs.join("/") }
}

#[derive(Default)]
struct Branch {
    path: String,
    label: String,
    /// There is a part of this very name.
    own: bool,
    leaves: Vec<String>,
    children: Vec<Branch>,
}
/// The parts by their paths. A way with a single thing in it is one line.
fn tree(all: &[String]) -> Vec<Branch> {
    fn put(at: &mut Branch, rest: &str) {
        let (word, more) = rest.split_once('/').map_or((rest, None), |(a, b)| (a, Some(b)));
        let path = if at.path.is_empty() { word.to_owned() } else { format!("{}/{word}", at.path) };
        let i = at.children.iter().position(|c| c.path == path).unwrap_or_else(|| { at.children.push(Branch { path, label: word.to_owned(), ..Branch::default() }); at.children.len() - 1 });
        let next = &mut at.children[i];
        match more { Some(more) => put(next, more), None => next.own = true }
    }
    fn close(mut b: Branch) -> Branch {
        b.children = b.children.into_iter().map(close).collect();
        if !b.own && b.children.len() == 1 {
            let only = b.children.remove(0);
            return Branch { label: format!("{}/{}", b.label, only.label), ..only };
        }
        b.leaves = b.own.then(|| b.path.clone()).into_iter().chain(b.children.iter().flat_map(|c| c.leaves.iter().cloned())).collect();
        b
    }
    let mut root = Branch::default();
    for path in all { put(&mut root, path); }
    root.children.into_iter().map(close).collect()
}
fn find<'a>(list: &'a [Branch], path: &str) -> Option<&'a Branch> {
    list.iter().find_map(|b| if b.path == path { Some(b) } else { find(&b.children, path) })
}

fn parts(model: &Model) -> Vec<String> {
    let mut seen = HashSet::new();
    model.parts.iter().filter(|p| !p.reference() && seen.insert(p.name.as_str())).map(|p| p.name.clone()).collect()
}

fn loud(level: &str) -> Option<(Color, &'static str)> {
    if ["ERR", "CRIT", "FATAL"].iter().any(|w| level.contains(w)) { Some((FAIL, "Error")) } else if level.contains("WARN") { Some((WARN, "Warning")) } else { None }
}
/// One line of the log: its moment, how serious it is, its words and the stream it came from.
type Said<'a> = (f32, &'a str, &'a str, &'a str);
fn said<'a>(film: &'a Film, hidden: &HashSet<String>) -> Vec<Said<'a>> {
    let mut all: Vec<Said> = film.logs.iter().filter(|l| !hidden.contains(&l.name)).flat_map(|l| l.times.iter().zip(&l.levels).zip(&l.texts).map(|((at, level), text)| (*at, level.as_str(), text.as_str(), l.name.as_str()))).collect();
    all.sort_by(|a, b| a.0.total_cmp(&b.0));
    all
}

/// The time moved: the pictures of this moment and the next ones are fetched, and the log follows.
pub fn beat(s: &mut App) {
    if !here(s) { return }
    let (Some(run), Some((_, Ok(model)))) = (&s.run, &s.results.model) else { return };
    let (id, model) = (run.id.clone(), model.clone());
    let Some(motion) = &model.motion else { return };
    let (at, ahead) = (s.results.player.at, if s.results.wait { 1 } else { 10 });
    let near = |back: usize, on: usize| -> Vec<String> {
        motion.film.images.iter().filter(|i| !s.results.hidden.contains(&i.name)).flat_map(|i| { let n = latest(&i.times, at).unwrap_or(0); i.files.iter().skip(n.saturating_sub(back)).take(back.min(n) + on) }).map(|f| api::file_url(&id, f, "files")).collect()
    };
    let (wanted, kept) = (near(0, ahead), near(12, 40).into_iter().collect::<HashSet<_>>());
    let gone = |url: &String| url.contains("/files/recording/") && !kept.contains(url);
    s.results.images.retain(|url, _| !gone(url));
    s.results.asked.retain(|url, _| !gone(url));
    for url in wanted {
        if s.results.asked.contains_key(&url) { continue; }
        s.results.asked.insert(url.clone(), String::new());
        let key = url.clone();
        load(s, move || api::get_bytes(&url), move |s, bytes| {
            let Some(cache) = &s.results.cache else { return };
            let image = bytes.map(|b| cache.load(b));
            s.results.decoding.extend(image.as_ref().ok().cloned());
            s.results.images.insert(key, image);
        });
    }
    let flag = checkpoints(&motion.film.logs).iter().rposition(|(on, _)| *on <= at + 1e-5);
    if flag != s.results.record.flag {
        s.results.record.flag = flag;
        keep_flag_in_sight(s);
    }
    let times: Vec<f32> = said(&motion.film, &s.results.hidden).iter().map(|l| l.0).collect();
    let now = latest(&times, at);
    if now != s.results.record.said {
        s.results.record.said = now;
        s.results.record.scroll.push(("log", format!("line-{}", now.unwrap_or(0))));
    }
}

/// Brings the checkpoint of this moment into sight, where there are too many for the list.
pub fn keep_flag_in_sight(s: &mut App) { s.results.record.scroll.push(("checkpoints", format!("flag-{}", s.results.record.flag.unwrap_or(0)))); }

/// The next moment with something new in it, of what is picked or of everything.
pub fn neighbour(s: &App, forward: bool) -> Option<f32> {
    let (motion, at, picked) = (s.results.motion()?, s.results.player.at, &s.results.record.picked);
    let all: Vec<(&str, &[f32])> = motion.signals.iter().map(|s| (s.name.as_str(), &s.times[..])).chain(motion.film.images.iter().map(|i| (i.name.as_str(), &i.times[..]))).chain(motion.film.logs.iter().map(|l| (l.name.as_str(), &l.times[..]))).collect();
    let own: Vec<_> = all.iter().filter(|(name, _)| name == picked).copied().collect();
    let found = (if own.is_empty() { all } else { own }).into_iter().filter_map(|(_, times)| if forward { times.get(times.partition_point(|t| *t <= at + 1e-5)) } else { times[..times.partition_point(|t| *t < at - 1e-5)].last() }).copied();
    if forward { found.min_by(f32::total_cmp) } else { found.max_by(f32::total_cmp) }
}

fn pick(s: &mut App, path: &str) {
    let r = &mut s.results;
    r.record.picked = if r.record.picked == path { String::new() } else { path.to_owned() };
    let Some(motion) = r.motion() else { return };
    let view = plots(&motion.signals, 0..motion.signals.len()).into_iter().find(|p| p.signals.iter().any(|i| motion.signals[*i].name == r.record.picked));
    if let Some(view) = view { r.record.scroll.push(("views", format!("view-{}", view.key))); }
}
/// Lights a part with everything below it, or puts it out. All else is glass.
fn light(s: &mut App, path: &str) {
    let r = &mut s.results;
    let Some((_, Ok(model))) = &r.model else { return };
    let under = format!("{path}/");
    let own: Vec<String> = parts(model).into_iter().filter(|p| p == path || p.starts_with(&under)).collect();
    r.lay.toggle(&own);
    r.record.part = if own.last().is_some_and(|p| r.lay.on.contains(p)) { path.to_owned() } else { r.lay.on.last().cloned().unwrap_or_default() };
    r.paint(true);
}
/// A part was clicked in the 3D view, or nothing was.
pub fn touched(s: &mut App, part: Option<String>) {
    let Some(part) = part else { s.results.lay.on.clear(); s.results.record.dark(); return };
    light(s, &part);
    reveal(s);
}
/// The part that was lit last is brought into sight in the list.
pub fn reveal(s: &mut App) {
    s.results.record.scroll.push(("parts", format!("part-{}", s.results.record.part)));
}
fn hide(s: &mut App, paths: &[String], gone: bool) {
    for p in paths { if gone { s.results.hidden.insert(p.clone()); } else { s.results.hidden.remove(p); } }
    s.results.paint(true);
    beat(s);
}

const HEAD: f32 = 32.0;
const GAP: f32 = 8.0;

/// One view under its name.
fn pane(key: &str, title: &str, unit: &str, [w, h]: [f32; 2], body: El) -> El {
    col().key(format!("view-{key}")).size(w, h).clip_rounded(12.0).radius(12.0).fill(SURFACE_1).border(1.0, LINE).label(title.to_owned())
        .child(row().w_full().h(HEAD).pl(12.0).pr(4.0).gap(8.0).center_y().border_sides([0.0, 0.0, 1.0, 0.0], LINE.alpha(0.6))
            .child(text(title.to_owned()).font(TextStyle::new(11.5, 500.0)).color(INK_2).truncate().help(title.to_owned()).shrink().min_w(0.0)).children((!unit.is_empty()).then(|| say(unit.to_owned(), 11.5, INK_4))))
        .child(el().w_full().grow(1.0).min_h(0.0).child(body))
}

/// At most two points to a step of the screen, so that a peak is never lost.
fn thin(signal: &Signal, w: f32) -> Vec<(f32, Option<f32>)> {
    let all = || signal.times.iter().copied().zip(signal.values.iter().copied());
    let step = signal.times.len().div_ceil(w.max(1.0) as usize);
    if step <= 2 { return all().collect(); }
    let mut out = Vec::new();
    for some in all().collect::<Vec<_>>().chunks(step) {
        let told = || some.iter().filter_map(|(t, v)| v.map(|v| (*t, v)));
        let (Some(low), Some(high)) = (told().min_by(|a, b| a.1.total_cmp(&b.1)), told().max_by(|a, b| a.1.total_cmp(&b.1))) else { out.push((some[0].0, None)); continue };
        let (first, second) = if low.0 <= high.0 { (low, high) } else { (high, low) };
        out.extend([(first.0, Some(first.1)), (second.0, Some(second.1))]);
    }
    out
}

fn plot(s: &App, motion: &Motion, group: &Plot, clock: &dyn Fn(f32) -> String, [w, h]: [f32; 2]) -> El {
    let (r, signals) = (&s.results.record, &motion.signals);
    let shown: Vec<(usize, usize)> = group.signals.iter().copied().enumerate().filter(|(_, i)| !s.results.hidden.contains(&signals[*i].name)).collect();
    let over = r.over.as_ref().filter(|(key, _)| *key == group.key).map(|(_, at)| *at);
    let (now, single) = (s.results.player.at, group.signals.len() == 1);
    let marked = shown.iter().any(|(_, i)| signals[*i].name == r.picked);

    // The names with their values, as many to a line as fit.
    let mut lines: Vec<(f32, Vec<El>)> = Vec::new();
    for (n, i) in &shown {
        let signal = &signals[*i];
        let value = latest(&signal.times, over.unwrap_or(now)).and_then(|k| signal.values[k]);
        let words = value.map_or("none".into(), |v| api::number(f64::from(v)));
        let name = if single { String::new() } else { short(*i, &group.signals, signals) };
        let limit = if single { signal.limit.replace("<=", "≤").replace(">=", "≥") } else { String::new() };
        let (own, on) = (signal.name.clone(), signal.name == r.picked);
        let wide = 16.0 + if single { 0.0 } else { 24.0 + name.chars().count().min(24) as f32 * 6.2 } + words.len() as f32 * 6.8 + limit.chars().count() as f32 * 6.4;
        let one = row().key(own.clone()).h(18.0).gap(6.0).center_y().a11y_selected(on).label(own.clone()).help(own.clone())
            .children((!single).then(|| el().size(12.0, 2.0).radius(1.0).fill(LINES[*n])))
            .children((!single).then(|| text(name).font(TextStyle::new(11.0, if on { 600.0 } else { 400.0 })).color(if on { INK } else { INK_3 }).truncate().max_w(150.0)))
            .child(mono(words, 11.0, if value.is_some_and(|v| !keeps(v, &signal.limit)) { FAIL } else { INK })).children((!limit.is_empty()).then(|| mono(limit, 10.0, INK_4)))
            .on_press(move |s: &mut App| pick(s, &own));
        match lines.last_mut().filter(|(used, _)| used + wide <= w - 24.0) { Some((used, all)) => { *used += wide; all.push(one) } None => lines.push((wide, vec![one])) }
    }
    let legend = (lines.len() as f32 * 18.0).min(((h - 6.0) * 0.45 / 18.0).floor().max(1.0) * 18.0);
    let names = col().key("names").w_full().h(legend).px(12.0).scroll(ScrollSpec { stick_bottom: false }).children(lines.into_iter().enumerate().map(|(n, (_, all))| row().key(format!("names-{n}")).h(18.0).gap(16.0).children(all)));

    let (left, wide, high) = (48.0, (w - 60.0).max(20.0), (h - 6.0 - legend - 8.0 - 20.0).max(16.0));
    let mut bounds: Vec<f64> = Vec::new();
    for v in shown.iter().flat_map(|(_, i)| limits(&signals[*i].limit)) { if !bounds.contains(&v) { bounds.push(v); } }
    let (low, top) = shown.iter().flat_map(|(_, i)| signals[*i].values.iter().flatten().map(|v| f64::from(*v))).chain(bounds.iter().copied()).fold((f64::MAX, f64::MIN), |(a, b), v| (a.min(v), b.max(v)));
    let gap = if top > low { top - low } else { low.abs().max(1.0) } * 0.08;
    let (low, top) = (low - gap, top + gap);
    let (x, y) = (|t: f32| t / motion.length * wide, |v: f64| ((top - v) / (top - low)) as f32 * high);
    let (mut shape, mut marks) = (Shape::new(), Vec::new());
    for v in ticks(low, top, f64::from(high / 28.0).clamp(1.0, 5.0)) {
        shape = shape.line([0.0, y(v)], [wide, y(v)], 1.0, LineCap::Butt, LINE);
        marks.push(mono(api::number(v), 9.5, INK_4).align(Align::End).absolute(0.0, y(v) - 7.0).w(left - 8.0));
    }
    for v in &bounds { shape = shape.stroke_styled(vec![[0.0, y(*v)], [wide, y(*v)]], false, 1.0, StrokeStyle::new().with_dash_array([4.0, 4.0]), WARN.alpha(0.7)); }
    for (n, i) in &shown {
        let signal = &signals[*i];
        let on = signal.name == r.picked;
        let fade = if marked && !on { 0.35 } else { 1.0 };
        let points = thin(signal, wide);
        for (fine, line) in player::trace(points.iter().map(|(t, v)| v.map(|v| ([x(*t), y(f64::from(v))], keeps(v, &signal.limit))))) {
            shape = shape.stroke_with(line, false, if on { 2.5 } else { 1.6 }, LineCap::Round, if fine { LINES[*n] } else { FAIL }.alpha(fade));
        }
    }
    shape = shape.line([x(now), 0.0], [x(now), high], 1.5, LineCap::Butt, INK);
    let foot = |at: f32, ink| mono(clock(at), 9.5, ink).align(Align::Center).absolute(left + x(at) - 30.0, high + 5.0).w(60.0);
    match over {
        Some(at) => { shape = shape.line([x(at), 0.0], [x(at), high], 1.0, LineCap::Butt, INK_3); marks.push(foot(at, INK)); }
        None => marks.extend(ticks(0.0, f64::from(motion.length), f64::from(wide / 48.0).clamp(1.0, 6.0)).into_iter().map(|t| foot(t as f32, INK_4))),
    }
    let (key, length) = (group.key.clone(), motion.length);
    col().size(w, h).pt(6.0).gap(8.0).child(names).child(el().w_full().h(high + 20.0).children(marks)
        .child(el().key("plot").absolute(left, 0.0).size(wide, high).cursor(Cursor::ResizeEw).child(canvas(shape).absolute(0.0, 0.0).size(wide, high).inert())
            .on_pointer_move_local(move |s: &mut App, e, _| s.results.record.over = Some((key.clone(), (e.x / e.w.max(1.0) * length).clamp(0.0, length))))
            .on_hover_change(|s: &mut App, over, _| if !over { s.results.record.over = None })
            .on_drag(|s: &mut App, d: &mut Drag, _| player::drag(s, d))))
}

fn picture(s: &App, run: &Run, shots: &Shots) -> El {
    let whole = || el().w_full().h_full();
    let Some(now) = latest(&shots.times, s.results.player.at) else { return whole().padding(12.0).child(say("Nothing yet at this moment", 12.0, INK_4)) };
    // Until this one is unpacked, the last one stays.
    let ready = (now.saturating_sub(12)..=now).rev().find_map(|i| s.results.images.get(&api::file_url(&run.id, &shots.files[i], "files"))?.as_ref().ok().filter(|i| i.is_ready()));
    whole().role("image").label(format!("{}, picture {} of {}", shots.name, now + 1, shots.files.len())).children(ready.map(|i| whole().inert().pixels_fit(i.pixels(), SurfaceFit::Fit)))
}

const SHOWN: usize = 400;
fn words(s: &App, film: &Film, clock: &dyn Fn(f32) -> String) -> El {
    let all = said(film, &s.results.hidden);
    let now = all.partition_point(|l| l.0 <= s.results.player.at + 1e-5).checked_sub(1);
    // shortcut: only the lines around this moment are listed; list them all once someone has to search a long log.
    let from = now.unwrap_or(0).saturating_sub(SHOWN / 2).min(all.len().saturating_sub(SHOWN));
    col().key("log").w_full().h_full().py(4.0).scroll(ScrollSpec { stick_bottom: false }).children(all.iter().enumerate().skip(from).take(SHOWN).map(|(i, (at, level, words, name))| {
        let (on, later, at) = (Some(i) == now, Some(i) > now, *at);
        row().key(format!("line-{i}")).w_full().px(12.0).py(4.0).gap(10.0).items_start().a11y_selected(on).label((*words).to_owned()).fill(if on { SURFACE_3 } else { SURFACE_1 }).hover_fill(if on { SURFACE_3 } else { SURFACE_2 })
            .child(mono(clock(at), 11.0, INK_4)).children(loud(level).map(|(color, word)| text(word).font(TextStyle::new(11.5, 600.0)).color(color)))
            .child(say((*words).to_owned(), 11.5, if on { INK } else if later { INK_4 } else { INK_2 }).wrap().grow(1.0).min_w(0.0)).children((film.logs.len() > 1).then(|| say(last(name).to_owned(), 11.5, INK_4)))
            .on_press(move |s: &mut App| player::seek(s, at))
    }))
}

fn rows(s: &App, list: &[Branch], depth: usize, wanted: &str, out: &mut Vec<El>) {
    let (r, lit) = (&s.results.record, s.results.lay.lit());
    for b in list {
        if !wanted.is_empty() && !b.leaves.iter().any(|p| p.to_lowercase().contains(wanted)) { continue; }
        let (many, some) = (!b.children.is_empty(), b.leaves.iter().any(|p| lit.contains(p)));
        let on = some && b.leaves.iter().all(|p| lit.contains(p));
        let small = depth == 0 && list.len() <= 6 && b.children.len() <= 12;
        let open = many && (!wanted.is_empty() || r.unfolded.get(&b.path).copied().unwrap_or(small || some && !on));
        let dim = if lit.is_empty() { b.leaves.iter().all(|p| s.results.hidden.contains(p)) } else { !some };
        let (fold, path) = (b.path.clone(), b.path.clone());
        let mut line = row().key(format!("part-{}", b.path)).w_full().h(24.0).pr(8.0).gap(2.0).center_y().radius(6.0).pl(4.0 + depth as f32 * 12.0).role("treeitem").a11y_selected(on).label(b.path.clone())
            .fill(if on { SURFACE_3 } else { SURFACE_0 }).hover_fill(if on { SURFACE_3 } else { SURFACE_2 });
        let turn = el().size(16.0, 16.0).center();
        line = line.child(if many { turn.key("fold").label(if open { "Fold" } else { "Unfold" }).child(icon(if open { &CHEVRON } else { &CHEVRON_RIGHT }, 11.0).color(INK_4)).on_press(move |s: &mut App| { s.results.record.unfolded.insert(fold.clone(), !open); }) } else { turn });
        line = line.child(row().key("name").h_full().grow(1.0).min_w(0.0).gap(6.0).center_y().help(b.path.clone())
            .child(say(b.label.clone(), 11.5, if on { INK } else if dim { INK_4 } else { INK_2 }).truncate().shrink().min_w(0.0)).children((many && !open).then(|| say(b.leaves.len().to_string(), 11.5, INK_4)))
            .on_press(move |s: &mut App| light(s, &path)));
        if some { line = line.child(el().size(8.0, 8.0).radius(4.0).border(1.0, CONTOUR).fill(if on { CONTOUR } else { SURFACE_0 })); }
        out.push(line);
        if open { rows(s, &b.children, depth + 1, wanted, out); }
    }
}

/// Shows or hides what has these names.
fn eye(words: &str, names: Vec<String>, away: bool) -> El {
    el().key("eye").size(20.0, 20.0).center().radius(4.0).label(format!("{} {words}", if away { "Show" } else { "Hide" })).hover_fill(SURFACE_3).child(icon(if away { &EYE_OFF } else { &EYE }, 12.0).color(INK_3)).on_press(move |s: &mut App| hide(s, &names, !away))
}

struct Sum { low: f32, low_at: f32, high: f32, high_at: f32, mean: f32, count: usize, out: usize, first: Option<f32> }
/// A signal in numbers, with the first moment it left its limit.
fn sum(s: &Signal) -> Sum {
    let mut all = Sum { low: f32::MAX, low_at: 0.0, high: f32::MIN, high_at: 0.0, mean: 0.0, count: 0, out: 0, first: None };
    let mut total = 0.0f64;
    for (t, v) in s.times.iter().zip(&s.values).filter_map(|(t, v)| v.map(|v| (*t, v))) {
        if v < all.low { (all.low, all.low_at) = (v, t); }
        if v > all.high { (all.high, all.high_at) = (v, t); }
        total += f64::from(v);
        all.count += 1;
        if !keeps(v, &s.limit) { all.out += 1; all.first = all.first.or(Some(t)); }
    }
    all.mean = (total / all.count.max(1) as f64) as f32;
    all
}

fn fact(name: &str, value: String, ink: Color, to: Option<f32>) -> El {
    let mut line = row().key(name.to_owned()).w_full().gap(12.0).items_start().child(say(name.to_owned(), 11.5, INK_4)).child(mono(value, 11.5, ink).wrap().align(Align::End).grow(1.0).min_w(0.0));
    if let Some(at) = to { line = line.help("Go there").hover_fill(SURFACE_2).radius(4.0).on_press(move |s: &mut App| player::seek(s, at)); }
    line
}
/// Where a part is at this moment, how it is turned and how large it is.
fn place(s: &App, model: &Model, path: &str) -> Vec<El> {
    let number = |v: f32| api::number(f64::from(v));
    let mm = |v: f32| number(if v.abs() < 5e-7 { 0.0 } else { v * 1000.0 });
    let Some([spot, turn, size]) = model.stands(path, s.results.player.at) else {
        // CAD stands still: its middle and its size as it was built, however it is laid out now.
        return model.built(path).map_or_else(Vec::new, |[mid, size]| vec![fact("Centre", format!("{} mm", mid.map(mm).join(", ")), INK_2, None), fact("Size", format!("{} mm", size.map(mm).join(" × ")), INK_2, None)]);
    };
    vec![fact("x, y, z", format!("{} mm", spot.map(mm).join(", ")), INK_2, None), fact("Turn", format!("{}°", turn.map(|v| number((v * 10.0).round() / 10.0)).join(", ")), INK_2, None), fact("Size", format!("{} mm", size.map(mm).join(" × ")), INK_2, None)]
}
/// One value in numbers, with a way to the moments that matter.
fn numbers(s: &App, signal: &Signal, clock: &dyn Fn(f32) -> String, unit: &str) -> El {
    let number = |v: f32| api::number(f64::from(v));
    let (all, now, times) = (sum(signal), latest(&signal.times, s.results.player.at).and_then(|i| signal.values[i]), &signal.times);
    let span = times.last().unwrap_or(&0.0) - times.first().unwrap_or(&0.0);
    let mut out = col().w_full().gap(7.0).child(fact("Now", now.map_or("none".into(), |v| format!("{} {}", number(v), signal.unit)), if now.is_some_and(|v| !keeps(v, &signal.limit)) { FAIL } else { INK }, None))
        .children((!signal.limit.is_empty()).then(|| fact("Limit", signal.limit.replace("<=", "≤").replace(">=", "≥"), INK_2, None)))
        .child(fact("Lowest", number(all.low), INK_2, Some(all.low_at))).child(fact("Highest", number(all.high), INK_2, Some(all.high_at))).child(fact("Mean", number(all.mean), INK_2, None)).child(fact("Samples", all.count.to_string(), INK_2, None))
        .children((times.len() > 2 && unit == "s" && span > 0.0).then(|| fact("Rate", format!("{} per second", number((times.len() - 1) as f32 / span)), INK_2, None)));
    if !limits(&signal.limit).is_empty() {
        out = out.child(match all.first { None => fact("Outside", "never".into(), INK_2, None), Some(first) => fact("Outside", format!("{} %, first at {} {unit}", number(100.0 * all.out as f32 / all.count as f32), clock(first)), FAIL, Some(first)) });
    }
    out
}

/// The moment as it is told: in seconds, or in the steps of a training run.
fn clock(motion: &Motion) -> (impl Fn(f32) -> String + '_, &'static str) {
    let (digits, steps) = (if motion.length < 1.0 { 3 } else { 2 }, motion.film.steps);
    (move |at: f32| steps.map_or_else(|| format!("{at:.digits$}"), |(rate, first)| format!("{}", (at * rate).round() + first)), if steps.is_some() { "steps" } else { "s" })
}
fn root() -> El {
    col().key("recording").w_full().h_full().fill(GROUND).on_layout(|s: &mut App, [_, _, w, h]| if s.results.record.size != [w, h] { s.results.record.size = [w, h]; })
        .on_key(|s: &mut App, e, _| if matches!(&e.key, Key::Text(c) if c == " ") { player::flip(s); true } else { false })
}
fn dock(s: &App, model: &Model, motion: &Motion, width: f32) -> Option<El> {
    let film = &motion.film;
    let marks = film.logs.iter().flat_map(|l| l.times.iter().zip(&l.levels).filter_map(|(at, level)| loud(level).map(|(color, _)| (*at, color)))).take(500).collect();
    let (clock, unit) = clock(motion);
    player::dock(s, model, Some(player::Line { width, marks, flags: checkpoints(&film.logs), clock: &clock, unit }))
}
/// Its parts, size, and the film itself, once it is here.
fn ready<'a>(s: &'a App, url: &str) -> Option<(&'a Model, &'a Motion, [f32; 2])> {
    let (_, Ok(model)) = s.results.model.as_ref().filter(|(key, _)| key == url)? else { return None };
    Some((model, model.motion.as_ref()?, if s.results.record.size[0] > 0.0 { s.results.record.size } else { [900.0, 640.0] }))
}
/// What stands on the 3D view.
fn float() -> El { col().radius(12.0).fill(SURFACE_0.alpha(0.94)).border(1.0, LINE) }

/// The parts of a model, listed on its 3D view, and where the one that was lit last is. The same for a recording and for CAD.
pub fn tools(s: &App, model: &Model, width: f32, high: f32) -> El {
    let (r, all) = (&s.results.record, parts(model));
    let branches = tree(&all);
    let (picked, listed) = (find(&branches, &r.part), all.len() > 1 && listed(r, width));
    let mut tools = col().key("tools").pin(Some(12.0), Some(12.0), None, None).w(LIST).gap(8.0).items_start();
    if all.len() > 1 {
        let knob = |mark, words: &str, on: bool| row().key(words.to_owned()).h(28.0).px(9.0).gap(6.0).center_y().radius(8.0).role("button").a11y_selected(on).label(words.to_owned()).fill(if on { SURFACE_3 } else { SURFACE_0 }).hover_fill(if on { SURFACE_3 } else { SURFACE_2 }).child(icon(mark, 13.0).color(if on { INK } else { INK_3 })).child(say(words.to_owned(), 12.0, if on { INK } else { INK_2 }));
        let head = row().padding(4.0).gap(2.0).child(knob(if listed { &CHEVRON } else { &CHEVRON_RIGHT }, "Parts", false).child(say(all.len().to_string(), 12.0, INK_4)).on_press(move |s: &mut App| { s.results.record.listed = Some(!listed); s.results.settle(false); s.results.paint(true); }))
            .children(listed.then(|| el().grow(1.0)))
            .child(knob(&XRAY, "X-ray", !s.results.plain).help("Everything around the picked parts is glass").on_press(|s: &mut App| { s.results.plain = !s.results.plain; s.results.paint(true); }));
        let mut list = float().key("list").child(if listed { head.w_full() } else { head });
        if listed { // the axes stay free below it
            let (mut lines, long) = (Vec::new(), all.len() > 12);
            rows(s, &branches, 0, &r.words.text.trim().to_lowercase(), &mut lines);
            let (rows, room) = (lines.len() as f32 * 24.0 + 6.0, high - 116.0 - if long { 32.0 } else { 0.0 } - if picked.is_some() { 140.0 } else { 0.0 });
            list = list.w_full().children(long.then(|| row().w_full().h(32.0).px(12.0).gap(8.0).center_y().child(icon(&SEARCH, 12.0).color(INK_4)).child(text_input(&r.words, TextStyle::new(11.5, 400.0)).key("find").label("Search parts").placeholder("Search", INK_4).color(INK).grow(1.0).min_w(0.0).on_edit(|s: &mut App| &mut s.results.record.words))))
                .child(col().key("parts").w_full().h(rows.min(room.max(72.0))).px(6.0).pb(6.0).scroll(ScrollSpec { stick_bottom: false }).children(lines));
        }
        tools = tools.child(list);
    }
    if let Some(b) = picked {
        tools = tools.child(float().key("picked").w_full().padding(12.0).gap(7.0).child(row().w_full().gap(8.0).center_y().child(el().size(10.0, 10.0).radius(5.0).border(2.0, CONTOUR)).child(text(last(&b.path).to_owned()).font(TextStyle::new(12.0, 500.0)).color(INK).truncate().help(b.path.clone()).grow(1.0).min_w(0.0))
            .child(el().key("done").size(20.0, 20.0).center().radius(4.0).label("Clear the selection").help("Clear the selection").hover_fill(SURFACE_3).child(icon(&X, 12.0).color(INK_3)).on_press(|s: &mut App| { s.results.lay.on.clear(); s.results.record.dark(); s.results.paint(true); })))
            .children((b.leaves.len() > 1).then(|| fact("Parts", b.leaves.len().to_string(), INK_2, None))).children(place(s, model, &b.path)));
    }
    tools
}

/// One picture on the page: what was recorded, or a camera that is there now.
struct Sight<'a> {
    name: &'a str,
    shots: Option<&'a Shots>,
    place: Option<&'a Place>,
}
fn sights<'a>(shots: &'a [Shots], rig: &[&'a Place]) -> Vec<Sight<'a>> {
    let at = |name: &str| rig.iter().copied().find(|p| p.id == last(name));
    let own = shots.iter().map(|one| Sight { name: &one.name, shots: Some(one), place: at(&one.name) });
    own.chain(rig.iter().filter(|p| !shots.iter().any(|one| last(&one.name) == p.id)).map(|p| Sight { name: &p.id, shots: None, place: Some(p) })).collect()
}
fn sight(s: &App, run: &Run, one: &Sight) -> El {
    match (one.place, one.shots) { (Some(place), _) => cameras::live(s, place), (_, Some(shots)) => picture(s, run, shots), _ => el() }
}
fn live(s: &mut App, on: bool) {
    s.results.record.live = on;
    if on { cameras::look(s) } else { cameras::leave(s) }
    s.results.settle(false);
    s.results.paint(true);
}

/// What a machine did: its 3D view fills the page, what its cameras saw stands on it, and all its checkpoints are above the time line.
pub fn page(s: &App, run: &Run, url: &str) -> El {
    let Some((model, motion, [width, height])) = ready(s, url) else { return root().child(viewer::solid(s, url)) };
    let (r, rig) = (&s.results.record, s.cameras.places().collect::<Vec<_>>());
    let shots = sights(&motion.film.images, if r.live { &rig } else { &[] });
    let (all, large) = (parts(model), shots.iter().find(|i| i.name == r.large));
    let body = if !all.is_empty() {
        let high = (height - player::height(s) - 24.0).max(120.0);
        let mut body = el().w_full().h_full().child(viewer::pane(s)).child(viewer::axes(s.results.eye).pin(Some(14.0), None, None, Some(14.0)));
        body = body.child(tools(s, model, width, high));
        if !shots.is_empty() {
            let (wide, top) = (tiles(width), if rig.is_empty() { 0.0 } else { 32.0 + GAP });
            body = body.children((!rig.is_empty()).then(|| row().key("which").pin(None, Some(12.0), Some(12.0), None).w(wide).h(32.0).padding(2.0).gap(2.0).radius(8.0).fill(SURFACE_0.alpha(0.94)).border(1.0, LINE).children([("Recorded", false), ("Live", true)].map(|(words, to)| {
                let on = r.live == to;
                row().key(words).grow(1.0).h_full().center().radius(6.0).role("button").a11y_selected(on).label(words).fill(if on { SURFACE_3 } else { SURFACE_0 }).hover_fill(if on { SURFACE_3 } else { SURFACE_2 }).child(say(words, 12.0, if on { INK } else { INK_3 })).on_press(move |s: &mut App| live(s, to))
            }))));
            let tile = |one: &Sight, w: f32| {
                let (on, own) = (large.is_some_and(|l| l.name == one.name), one.name.to_owned());
                el().key(one.name.to_owned()).size(w, w * 0.75).clip_rounded(12.0).radius(12.0).fill(GROUND).border(1.0, if on { INK_3 } else { LINE }).role("button").a11y_selected(on).label(format!("{} {}", if on { "Make smaller:" } else { "Enlarge" }, one.name))
                    // Black, as a simulated camera sees where nothing is, becomes the colour behind the 3D view. The pictures stay as they are.
                    .child(el().w_full().h_full().blend_mode(rune::BlendMode::Lighten).child(sight(s, run, one)))
                    .child(el().pin(Some(6.0), Some(6.0), None, None).px(6.0).py(2.0).radius(6.0).fill(GROUND.alpha(0.75)).inert().child(text(last(one.name).to_owned()).font(TextStyle::new(11.0, 500.0)).color(INK_2)))
                    .on_press(move |s: &mut App| s.results.record.large = if on { String::new() } else { own.clone() })
            };
            // One camera can be looked at larger. It still floats, so that the 3D view beside it can be turned at any time.
            let fits = (high - top - 76.0 - (shots.len() - 1) as f32 * (wide * 0.75 + GAP)) / 0.75; // the others stay in sight below it, above the bot that teaches
            let big = large.map(|one| (one, fits.min(width * 0.42).min(640.0).max((wide * 1.6).min((high - top) / 0.75)).max(wide)));
            let under = 12.0 + top + big.map_or(0.0, |(_, w)| w * 0.75 + GAP);
            body = body.children(big.map(|(one, w)| tile(one, w).pin(None, Some(12.0 + top), Some(12.0), None)));
            let few: Vec<_> = shots.iter().filter(|one| big.is_none_or(|(l, _)| l.name != one.name)).collect();
            body = body.child(col().key("cameras").pin(None, Some(under), Some(12.0), None).w(wide).h((high + 12.0 - under).min(few.len() as f32 * (wide * 0.75 + GAP) - GAP).max(0.0)).gap(GAP).scroll(ScrollSpec { stick_bottom: false }).children(few.into_iter().map(|one| tile(one, wide))));
        }
        else if !rig.is_empty() { body = body.child(quiet("Live cameras").pin(None, Some(12.0), Some(12.0), None).fill(SURFACE_0.alpha(0.94)).on_press(|s: &mut App| live(s, true))); }
        body
    } else if shots.len() == 3 {
        // The view from above is the large one, the wrists stand beside it.
        let (main, high) = (shots.iter().position(|one| last(one.name) == "overhead").unwrap_or(0), height - player::height(s) - 2.0 * GAP);
        let (wide, low) = ((width - 3.0 * GAP) / 3.0, (high - GAP) / 2.0);
        let one = |i: usize, size| pane(shots[i].name, last(shots[i].name), "", size, sight(s, run, &shots[i]));
        row().w_full().h_full().padding(GAP).gap(GAP).child(one(main, [wide * 2.0, high])).child(col().gap(GAP).children((0..3).filter(|i| *i != main).map(|i| one(i, [wide, low]))))
    } else if !shots.is_empty() {
        let across = (shots.len() as f32).sqrt().ceil() as usize;
        let down = shots.len().div_ceil(across) as f32;
        let one = [(width - GAP * (across + 1) as f32) / across as f32, (height - player::height(s) - GAP * (down + 1.0)) / down];
        col().w_full().h_full().padding(GAP).gap(GAP).children(shots.chunks(across).enumerate().map(|(n, some)| row().key(format!("cameras-{n}")).gap(GAP).children(some.iter().map(|shots| pane(shots.name, last(shots.name), "", one, sight(s, run, shots))))))
    } else {
        col().w_full().h_full().center().gap(12.0).child(say("This run recorded values only.", 12.0, INK_3)).child(primary("Open Data").on_press(|s: &mut App| { s.tab = Tab::Data; sync(s); }))
    };
    root().child(el().w_full().grow(1.0).min_h(0.0).clip_soft(0.0).child(body)).children(dock(s, model, motion, width))
}

pub const SIDE: f32 = 192.0;
const COMPARE: &str = "Compare runs";
/// How the runs stand against each other is what is asked for.
pub fn compares(s: &App) -> bool { s.results.about == COMPARE }

/// Everything that was measured, by what it is about. `compare`: how the runs of the goal stand against each other.
pub fn readings(s: &App, run: &Run, url: &str, compare: Option<El>) -> El {
    let Some((model, motion, [width, height])) = ready(s, url) else { return root().child(viewer::solid(s, url)) };
    let (r, film, signals, hidden) = (&s.results.record, &motion.film, &motion.signals, &s.results.hidden);
    let (clock, unit) = clock(motion);
    let about = topics(signals);
    let wanted = about.iter().find(|(title, _)| *title == s.results.about);
    let log = s.results.about == "Log" && !film.logs.is_empty();
    let item = |name: &str, count: String, on: bool| { let to = name.to_owned(); row().key(format!("about-{name}")).w_full().h(28.0).px(10.0).gap(8.0).center_y().radius(8.0).role("button").a11y_selected(on).label(name.to_owned()).fill(if on { SURFACE_3 } else { SURFACE_0 }).hover_fill(if on { SURFACE_3 } else { SURFACE_2 })
        .child(text(name.to_owned()).font(TextStyle::new(12.0, if on { 500.0 } else { 400.0 })).color(if on { INK } else { INK_2 }).truncate().grow(1.0).min_w(0.0)).child(say(count, 12.0, INK_4)).on_press(move |s: &mut App| s.results.about.clone_from(&to)) };

    let mut side = col().key("about").w(SIDE).h_full().padding(8.0).gap(2.0).fill(SURFACE_0).border_sides([0.0, 1.0, 0.0, 0.0], LINE).scroll(ScrollSpec { stick_bottom: false }).role("navigation").label("Data");
    let (all, open): (Vec<_>, _) = (films(run).collect(), read(&s.results, run));
    if all.len() > 1 {
        side = side.child(row().w_full().padding(2.0).gap(2.0).radius(8.0).fill(SURFACE_2).children(all.into_iter().map(|name| { let (on, words) = (Some(name) == open, if name == "motion.glb" { "Motion" } else { "Recording" }); row().key(name).grow(1.0).h(22.0).center().radius(6.0).role("button").a11y_selected(on).label(words).fill(if on { SURFACE_3 } else { SURFACE_2 }).child(say(words, 11.0, if on { INK } else { INK_3 })).on_press(move |s: &mut App| { s.results.view = Some(name.into()); sync(s); }) }))).child(el().h(6.0));
    }
    side = side.child(item("All values", signals.len().to_string(), wanted.is_none() && !log && compare.is_none()));
    for (title, own) in &about {
        let on = wanted.is_some_and(|w| w.0 == *title);
        side = side.child(item(title, own.len().to_string(), on));
        if !on || own.len() < 2 { continue; }
        side = side.child(col().key("signals").w_full().pl(10.0).children(own.iter().map(|i| {
            let name = &signals[*i].name;
            let (away, on, to, near) = (hidden.contains(name), r.picked == *name, name.clone(), name.clone());
            let line = row().key(name.clone()).w_full().h(24.0).pl(8.0).pr(2.0).gap(4.0).center_y().radius(6.0).label(name.clone()).help(name.clone()).a11y_selected(on).fill(if on { SURFACE_2 } else { SURFACE_0 }).hover_fill(SURFACE_2)
                .on_hover_change(move |s: &mut App, over, _| if over { s.results.record.near.clone_from(&near) } else if s.results.record.near == near { s.results.record.near.clear() })
                .child(say(name.split_once('/').map_or(&name[..], |(_, rest)| rest).to_owned(), 11.5, if on { INK } else if away { INK_4 } else { INK_3 }).truncate().grow(1.0).min_w(0.0));
            (if away || r.near == *name { line.child(eye(name, vec![name.clone()], away)) } else { line }).on_press(move |s: &mut App| pick(s, &to))
        })));
    }
    if !film.logs.is_empty() { side = side.child(item("Log", film.logs.iter().map(|l| l.texts.len()).sum::<usize>().to_string(), log)); }
    side = side.child(el().w_full().px(10.0).py(6.0).child(rule())).child(item(COMPARE, String::new(), compare.is_some()));

    let line = row().w_full().grow(1.0).min_h(0.0).child(side);
    if let Some(compare) = compare { return root().child(line.child(el().grow(1.0).min_w(0.0).h_full().child(compare))); }
    let foot = dock(s, model, motion, width);
    if log { return root().child(line.child(el().grow(1.0).min_w(0.0).h_full().child(words(s, film, &clock)))).children(foot); }

    let picked = signals.iter().find(|s| s.name == r.picked);
    let mut groups = wanted.map_or_else(|| plots(signals, 0..signals.len()), |(_, some)| plots(signals, some.iter().copied()));
    let none = if groups.is_empty() { "No values were recorded." } else { "Every value here is hidden." };
    groups.retain(|g| g.signals.iter().any(|i| !hidden.contains(&signals[*i].name)));
    let room = [(width - SIDE - if picked.is_some() { 240.0 } else { 0.0 } - 2.0 * GAP).max(160.0), (height - player::height(s) - 2.0 * GAP).max(160.0)];
    let across = if groups.len() > 2 && room[0] >= 768.0 { 2 } else { 1 };
    let down = groups.len().div_ceil(across).max(1) as f32;
    let high = ((room[1] - GAP * (down - 1.0)) / down).max(240.0);
    let mut grid = col().key("views").grow(1.0).min_w(0.0).h_full().padding(GAP).gap(GAP).scroll(ScrollSpec { stick_bottom: false });
    if groups.is_empty() { grid = grid.center().child(say(none, 12.0, INK_4)); }
    for some in groups.chunks(across) {
        let own = ((room[0] - GAP * (some.len() - 1) as f32) / some.len() as f32).floor();
        grid = grid.child(row().key(format!("row-{}", some[0].key)).h(high).gap(GAP).children(some.iter().map(|g| pane(&g.key, &g.title, &g.unit, [own, high], plot(s, motion, g, &clock, [own, high - HEAD])))));
    }
    let told = picked.map(|signal| { let name = signal.name.clone(); col().key("details").w(240.0).h_full().padding(12.0).gap(12.0).fill(SURFACE_0).border_sides([0.0, 0.0, 0.0, 1.0], LINE).scroll(ScrollSpec { stick_bottom: false }).role("complementary").label("Details")
        .child(row().w_full().gap(8.0).items_start().child(text(name.clone()).font(TextStyle::new(12.0, 500.0)).color(INK).wrap_anywhere().grow(1.0).min_w(0.0)).child(el().key("done").size(20.0, 20.0).center().radius(4.0).label("Done").hover_fill(SURFACE_3).child(icon(&X, 12.0).color(INK_3)).on_press(move |s: &mut App| pick(s, &name))))
        .child(numbers(s, signal, &clock, unit)) });
    root().child(line.child(grid).children(told)).children(foot)
}

/// For headless pictures: `OPENVERTICAL_PICK=torque/joint 2` names what is picked.
#[cfg(debug_assertions)]
pub fn stand(s: &mut App) {
    if let Ok(size) = std::env::var("OPENVERTICAL_ROOM") { let size: Vec<f32> = size.split('x').filter_map(|v| v.parse().ok()).collect(); if let [w, h] = size[..] { s.results.record.size = [w, h]; } }
    if let Ok(large) = std::env::var("OPENVERTICAL_LARGE") { s.results.record.large = large; }
    if let Ok(about) = std::env::var("OPENVERTICAL_ABOUT") { s.results.about = about; }
    if let Ok(path) = std::env::var("OPENVERTICAL_PICK") { if s.results.motion().is_some_and(|m| m.signals.iter().any(|v| v.name == path)) { pick(s, &path) } else { for one in path.split(',') { light(s, one); } } }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn signal(name: &str, of: &str, unit: &str) -> Signal {
        Signal { name: name.into(), limit: "<= 5".into(), unit: unit.into(), of: of.into(), times: vec![0.0, 1.0, 2.0], values: vec![Some(1.0), Some(6.0), None] }
    }

    #[test]
    fn one_plot_holds_one_quantity_in_one_unit() {
        let mut all: Vec<Signal> = (1..=7).map(|i| signal(&format!("torque/joint {i}"), "torque", "Nm")).collect();
        all.extend([signal("left/error", "", "mm"), signal("right/error", "", "mm"), signal("top/error", "", "deg")]);
        let found = plots(&all, 0..all.len());
        assert_eq!(found.iter().map(|p| (p.title.as_str(), p.unit.as_str(), p.signals.len())).collect::<Vec<_>>(), [("torque 1", "Nm", 5), ("torque 2", "Nm", 2), ("error", "mm", 2), ("top/error", "deg", 1)]);
        assert_eq!((short(7, &found[2].signals, &all), short(0, &found[0].signals, &all)), ("left".into(), "joint 1".into()));
    }

    #[test]
    fn a_way_with_a_single_thing_in_it_is_one_line() {
        let found = tree(&["robot/arm/link", "robot/arm/hand", "table"].map(String::from));
        assert_eq!((found[0].label.as_str(), found[0].leaves.len(), found[1].label.as_str()), ("robot/arm", 2, "table"));
        assert!(find(&found, "robot/arm/hand").is_some_and(|b| b.own));
    }

    #[test]
    fn values_are_listed_by_what_they_are_about() {
        for (name, about) in [("reward/alive", "Rewards"), ("Episode_Reward/track", "Rewards"), ("episodeReturn", "Rewards"), ("Policy/mean_std", "Policy"), ("train/kl", "Learning"), ("loss/critic", "Learning"), ("Loss/value_function", "Learning"),
            ("robot/reaction", "Robot"), ("strain/gauge 1", "Strain"), ("torque/joint 1", "Torque"), ("joint_error (deg)", "Joint error"), ("speed", "Speed"), ("Speed (rad/s)", "Speed")] { assert_eq!(topic(name), about, "{name}"); }
        let found = topics(&[signal("torque/joint 1", "", "Nm"), signal("reward", "", ""), signal("torque/joint 2", "", "Nm")]);
        assert_eq!(found, [("Rewards".to_owned(), vec![1]), ("Torque".to_owned(), vec![0, 2])]);
    }

    #[test]
    fn a_click_lights_a_part_and_another_one_puts_it_out() {
        let (mut lay, arm) = (viewer::Lay::default(), ["arm/link", "arm/hand"].map(String::from));
        lay.toggle(&arm[1..]);
        lay.toggle(&arm); // one of them is still out, so all of them light up
        assert_eq!(lay.on, arm);
        lay.toggle(&arm[..1]);
        assert_eq!(lay.on, arm[1..]);
        lay.toggle(&arm[1..]);
        assert!(lay.on.is_empty());
    }

    #[test]
    fn a_checkpoint_is_judged_by_what_was_measured_at_the_checkpoints() {
        let flags: Vec<_> = (0..3).map(|i| (i as f32, format!("Round {i}"))).collect();
        let one = |name: &str, times: &[f32], limit: &str| Signal { name: name.into(), limit: limit.into(), unit: String::new(), of: String::new(), times: times.to_vec(), values: vec![Some(1.0); times.len()] };
        let all = [one("reward/step", &[0.0, 0.5, 1.0, 2.0], ">= 1"), one("gain", &[0.0, 1.0, 2.0], ""), one("time upright", &[0.0, 1.0, 2.0], ">= 5"), one("reward/checkpoint", &[0.0, 1.0], ">= 4")];
        assert_eq!(scored(&flags, &all).map(|s| &s.name[..]), Some("reward/checkpoint"));
        assert!(scored(&flags, &[one("gain", &[0.0, 1.0, 2.0], ""), one("start", &[0.0], "<= 1")]).is_none());
    }

    #[test]
    fn checkpoints_come_from_the_stream_of_that_name() {
        let log = |name: &str, times: &[f32], texts: &[&str]| Log { name: name.into(), times: times.to_vec(), levels: vec![String::new(); times.len()], texts: texts.iter().map(|t| (*t).to_owned()).collect() };
        assert_eq!(checkpoints(&[log("robot events", &[0.5], &["no"]), log("run/Checkpoints", &[3.0, 1.0], &["Lift\nslowly", "Reach"])]), [(1.0, "Reach".to_owned()), (3.0, "Lift".to_owned())]);
    }

    #[test]
    fn a_signal_in_numbers_and_thinned_out() {
        let mut one = signal("a", "", "");
        let all = sum(&one);
        assert_eq!((all.low, all.high, all.high_at, all.count, all.out, all.first), (1.0, 6.0, 1.0, 2, 1, Some(1.0)));
        assert_eq!([-1.0, 0.0, 0.5, 9.0].map(|t| latest(&one.times, t)), [None, Some(0), Some(0), Some(2)]);
        (one.times, one.values) = ((0..1000).map(|i| i as f32).collect(), (0..1000).map(|i| Some(if i == 501 { 99.0 } else { 0.0 })).collect());
        let few = thin(&one, 100.0);
        assert!(few.len() <= 200 && few.iter().any(|(t, v)| (*t, *v) == (501.0, Some(99.0))) && few.is_sorted_by(|a, b| a.0 <= b.0));
    }
}
