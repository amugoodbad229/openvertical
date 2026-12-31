//! Usage: what is left of the agents' plans, and what was used. The browser version has the same rules in ui/src/lib/usage.ts.

use std::time::{Duration, SystemTime, UNIX_EPOCH};

use rune::{Color, Cx, El, ScrollSpec, TextStyle, col, el, row, text};
use serde::Deserialize;

use crate::api::{self, By};
use crate::look::*;
use crate::ui::*;
use crate::{App, dialogs, motion};

/// One limit of a plan.
#[derive(Clone, Default, Deserialize)]
#[serde(default)]
struct Window {
    name: String,
    /// Percent of it that is left.
    left: f64,
    resets: Option<String>,
    minutes: f64,
}
#[derive(Default, Deserialize)]
#[serde(default)]
struct Plan {
    id: String,
    label: String,
    windows: Vec<Window>,
    note: String,
}
#[derive(Default, Deserialize)]
#[serde(default)]
struct Plans {
    agents: Vec<Plan>,
}
#[derive(Default, Deserialize)]
#[serde(default)]
struct Used {
    id: String,
    label: String,
    sessions: u64,
    tokens: f64,
    cost: f64,
    token_line: Vec<f64>,
    cost_line: Vec<f64>,
}
#[derive(Default, Deserialize)]
#[serde(default)]
struct Row {
    agent: String,
    by: By,
    tokens: f64,
    cost: f64,
}
#[derive(Default, Deserialize)]
#[serde(default)]
struct Kinds {
    fresh: f64,
    cached: f64,
    written: f64,
    output: f64,
    thinking: f64,
}
impl Kinds {
    fn named(&self) -> [(&'static str, f64); 4] {
        [("Read from cache", self.cached), ("New input", self.fresh), ("Written to cache", self.written), ("Output", self.output)]
    }
}
#[derive(Default, Deserialize)]
#[serde(default)]
struct Told {
    /// The logs are being read for the first time.
    reading: bool,
    days: u32,
    times: Vec<String>,
    agents: Vec<Used>,
    models: Vec<Row>,
    tokens: Kinds,
    types: Kinds,
    cost: f64,
    saved: f64,
    /// Models without a public price.
    unlisted: Vec<String>,
}

#[derive(Clone, Copy, Default, PartialEq)]
pub enum Tab {
    #[default]
    Limits,
    Cost,
    Tokens,
}
#[derive(Default)]
pub struct Room {
    /// It is on screen, instead of a goal.
    pub here: bool,
    tab: Tab,
    /// 0 stands for the usual 30.
    days: u32,
    plans: Option<Plans>,
    told: Option<Told>,
    offline: bool,
    /// Every model is listed, not only the first ones.
    all: bool,
    /// The bar under the pointer.
    over: Option<usize>,
    /// Which question this is, so that an earlier one stops asking.
    beat: u64,
}
impl Room {
    fn days(&self) -> u32 {
        if self.days == 0 { 30 } else { self.days }
    }
}

pub fn enter(s: &mut App) {
    if s.motion.here { motion::leave(s); }
    if s.cameras.here { crate::cameras::leave(s); }
    s.results.leave();
    s.usage.here = true;
    ask(s);
    s.look();
    crate::results::sync(s);
}
pub fn leave(s: &mut App) {
    s.usage = Room { beat: s.usage.beat + 1, ..Room::default() };
}
fn ask(s: &mut App) {
    s.usage.beat += 1;
    s.usage.over = None;
    follow(s, s.usage.beat, 0);
}
/// Asks again for as long as the page is open.
fn follow(s: &App, beat: u64, wait: u64) {
    let (limits, days) = (s.usage.tab == Tab::Limits, s.usage.days());
    let work = move || {
        std::thread::sleep(Duration::from_millis(wait));
        if limits { api::get("/api/usage/limits").map(|p| (Some(p), None)) } else { api::get(&format!("/api/usage?days={days}")).map(|t| (None, Some(t))) }
    };
    s.away(work, move |s, answer: Result<(Option<Plans>, Option<Told>), String>| {
        if s.usage.beat != beat || !s.usage.here { return; }
        s.usage.offline = answer.is_err();
        let wait = match answer {
            Err(_) => 2_000,
            Ok((plans, told)) => {
                let reading = told.as_ref().is_some_and(|t| t.reading);
                if plans.is_some() { s.usage.plans = plans; }
                if told.is_some() { s.usage.told = told; }
                if limits { 60_000 } else if reading { 1_500 } else { 30_000 }
            }
        };
        follow(s, beat, wait);
    });
}

/// "2h 24m", "3d 4h", "5m".
fn span(minutes: f64) -> String {
    let m = (minutes.round() as i64).max(1);
    let two = |a: i64, x, b: i64, y| if b > 0 { format!("{a}{x} {b}{y}") } else { format!("{a}{x}") };
    if m >= 1440 { two(m / 1440, 'd', m % 1440 / 60, 'h') } else if m >= 60 { two(m / 60, 'h', m % 60, 'm') } else { format!("{m}m") }
}

#[derive(Debug, PartialEq)]
enum Going {
    Fine,
    Short,
    Empty,
}
struct Pace {
    /// What would be left if it were used evenly.
    even: Option<f64>,
    resets: String,
    words: String,
    going: Going,
}
/// How a limit is going, `now` in seconds since 1970.
fn pace(w: &Window, now: f64) -> Pace {
    let rest = w.resets.as_deref().and_then(seconds).map(|at| (at as f64 - now) / 60.0);
    let resets = rest.map_or(String::new(), |rest| if rest <= 0.0 { "Resets now".into() } else { format!("Resets in {}", span(rest)) });
    let of = |even, words: String, going| Pace { even, resets: resets.clone(), words, going };
    if w.left <= 0.0 { return of(None, "Used up".into(), Going::Empty); }
    let Some(rest) = rest.filter(|rest| *rest > 0.0 && w.minutes > 0.0 && *rest <= w.minutes) else { return of(None, String::new(), Going::Fine) };
    let (gone, used, even) = (w.minutes - rest, 100.0 - w.left, Some(100.0 * rest / w.minutes));
    // The first minutes say nothing about the rest.
    if used <= 0.0 || gone < w.minutes * 0.05 { return of(even, String::new(), Going::Fine); }
    let lasts = w.left * gone / used;
    if lasts < rest { of(even, format!("Gone in {} at this pace", span(lasts)), Going::Short) } else { of(even, "On pace".into(), Going::Fine) }
}

fn grouped(n: u64) -> String {
    let digits = n.to_string();
    digits.chars().enumerate().flat_map(|(i, c)| [(i > 0 && (digits.len() - i) % 3 == 0).then_some(','), Some(c)]).flatten().collect()
}
fn dollars(v: f64) -> String {
    if v > 0.0 && v < 0.01 { return "<$0.01".into(); }
    let cents = (v * 100.0).round() as u64;
    format!("${}.{:02}", grouped(cents / 100), cents % 100)
}
fn tokens(v: f64) -> String {
    for (size, unit) in [(1e9, "B"), (1e6, "M"), (1e3, "K")] {
        if v >= size * 0.9995 {
            let n = v / size;
            return format!("{n:.*}{unit}", if n < 10.0 { 2 } else if n < 99.95 { 1 } else { 0 });
        }
    }
    format!("{v:.0}")
}
/// "2026-12-25" is "25 Dec", "2026-12-25T14" is "14:00".
fn when(time: &str) -> String {
    if let Some(hour) = time.get(11..) { return format!("{hour}:00"); }
    let n = |from: usize, to: usize| time.get(from..to).and_then(|n| n.parse::<usize>().ok()).unwrap_or(1);
    format!("{} {}", n(8, 10), ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][(n(5, 7).max(1) - 1) % 12])
}
/// A round number at or a little above `v`, for the top of the chart.
fn roof(v: f64) -> f64 {
    if v <= 0.0 { return 1.0; }
    let unit = 10f64.powf(v.log10().floor());
    [1.0, 1.5, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0].map(|m| m * unit).into_iter().find(|m| *m >= v * 0.9999).unwrap_or(v)
}

/// In the order they are stacked. Neighbours stay apart for people who are colour blind, too.
const COLOR: [(&str, u32); 6] = [("claude", 0xe76624), ("codex", 0x338ced), ("opencode", 0x00a888), ("pi", 0x9887ef), ("agy", 0xd28e05), ("dsh", 0xe24d8b)];
fn color(agent: &str) -> Color {
    COLOR.iter().find(|c| c.0 == agent).map_or(INK_3, |c| Color::srgb(c.1))
}

fn switch<T: Copy + PartialEq + 'static>(label: &str, items: &[(T, &'static str)], now: T, pick: fn(&mut App, T)) -> El {
    row().key(label.to_owned()).role("group").label(label).h(32.0).px(2.0).center_y().radius(8.0).fill(SURFACE_1).children(items.iter().map(|&(item, words)| {
        let on = item == now;
        row().key(words).h(28.0).px(12.0).center().radius(6.0).a11y_selected(on).label(words).fill(if on { SURFACE_3 } else { SURFACE_1 }).hover_fill(if on { SURFACE_3 } else { SURFACE_2 })
            .child(text(words).font(TextStyle::new(12.0, 500.0)).color(if on { INK } else { INK_3 })).on_press(move |s: &mut App| { pick(s, item); ask(s); })
    }))
}

const PARTS: usize = 48;
fn gauge(w: &Window, now: f64, width: f32) -> El {
    let Pace { even, resets, words, going } = pace(w, now);
    let lit = if w.left > 0.0 { ((w.left / 100.0 * PARTS as f64).round() as usize).max(1) } else { 0 };
    let (tone, ink) = match going { Going::Fine => (INK_2, INK_3), Going::Short => (WARN, WARN), Going::Empty => (FAIL, FAIL) };
    let part = (width - 2.0 * (PARTS as f32 - 1.0)) / PARTS as f32;
    let mut bar = el().size(width, 28.0).label(format!("{}, {:.0}% left", w.name, w.left))
        .child(row().absolute(0.0, 8.0).gap(2.0).children((0..PARTS).map(|i| el().size(part, 20.0).radius(1.0).fill(if i < lit { tone } else { SURFACE_3 }))));
    if let Some(even) = even {
        bar = bar.child(el().key("even").absolute(even as f32 / 100.0 * width - 1.0, 0.0).size(2.0, 28.0).radius(1.0).fill(COPPER));
    }
    col().key(w.name.clone()).w(width).child(say(w.name.clone(), 13.0, INK_3))
        .child(row().pt(2.0).gap(6.0).items_end().child(text(format!("{:.0}%", w.left)).font(TextStyle::new(28.0, 600.0)).color(INK)).child(say("left", 13.0, INK_3).pb(5.0)))
        .child(bar.mt(4.0)).child(row().w_full().pt(8.0).justify_between().child(say(words, 12.0, ink)).child(say(resets, 12.0, INK_3)))
}

fn wait(offline: bool, words: &str) -> El {
    row().w_full().py(64.0).gap(10.0).center().role("status").child(dialogs::spinner(14.0)).child(say(if offline { "Service not responding" } else { words }, 13.0, INK_3))
}
fn nothing(words: &str) -> El {
    say(words, 13.0, INK_3).align(rune::Align::Center).wrap().w_full().py(64.0)
}

fn limits(s: &App, width: f32) -> El {
    let Some(plans) = &s.usage.plans else { return wait(s.usage.offline, "Asking your agents") };
    if plans.agents.is_empty() { return nothing("Sign in to Claude Code, Codex or Antigravity to see what is left of your plan."); }
    let now = SystemTime::now().duration_since(UNIX_EPOCH).map_or(0.0, |d| d.as_secs_f64());
    let mut out = col().w_full().gap(12.0);
    for plan in &plans.agents {
        let mut card = col().key(plan.id.clone()).w_full().padding(20.0).gap(24.0).radius(16.0).fill(SURFACE_0).border(1.0, LINE).label(plan.label.clone())
            .child(row().w_full().gap(10.0).center_y().child(logo(s, &plan.id, 20.0)).child(text(plan.label.clone()).font(TextStyle::new(14.0, 500.0)).color(INK).grow(1.0)).child(say(plan.note.clone(), 12.0, INK_4)));
        for two in plan.windows.chunks(2) {
            card = card.child(row().gap(40.0).children(two.iter().map(|w| gauge(w, now, (width - 82.0) / 2.0))));
        }
        out = out.child(card);
    }
    out.child(row().pt(4.0).gap(8.0).center_y().child(el().size(2.0, 12.0).radius(1.0).fill(COPPER)).child(say("What even use would leave by now", 12.0, INK_4)))
}

const TALL: f32 = 176.0;
/// The stacked bars, by the day or by the hour, and a line above them for the one under the pointer.
fn chart(s: &App, told: &Told, width: f32, line: fn(&Used) -> &[f64], show: fn(f64) -> String) -> El {
    let at = |a: &Used, i: usize| line(a).get(i).copied().unwrap_or(0.0);
    let stack: Vec<&Used> = COLOR.iter().filter_map(|c| told.agents.iter().find(|a| a.id == c.0)).collect();
    let sums: Vec<f64> = (0..told.times.len()).map(|i| stack.iter().map(|a| at(a, i)).sum()).collect();
    let top = roof(sums.iter().copied().fold(0.0, f64::max));
    let over = s.usage.over.filter(|i| *i < sums.len());
    let words = over.map_or_else(|| if told.days == 1 { "By the hour".into() } else { "By the day".into() }, |i| format!("{}  {}", when(&told.times[i]), show(sums[i])));
    let mut names = row().w_full().h(24.0).gap(16.0).center_y().child(say(words, 12.0, INK));
    for a in stack.iter().filter(|a| over.is_none_or(|i| at(a, i) > 0.0)) {
        names = names.child(row().key(a.id.clone()).gap(6.0).center_y().child(el().size(8.0, 8.0).radius(2.0).fill(color(&a.id)))
            .child(say(over.map_or_else(|| a.label.clone(), |i| format!("{} {}", a.label, show(at(a, i)))), 12.0, INK_3)));
    }
    const LEFT: f32 = 56.0;
    let slot = (width - LEFT) / sums.len().max(1) as f32;
    let mut plot = el().size(width, TALL + 22.0);
    for share in [1.0, 0.5, 0.0] {
        plot = plot.child(el().absolute(0.0, (1.0 - share) * TALL).size(width, 1.0).fill(LINE));
        if share > 0.0 { plot = plot.child(mono(show(top * share as f64), 10.0, INK_4).absolute(0.0, (1.0 - share) * TALL + 4.0)); }
    }
    let every = sums.len().div_ceil(7).max(1);
    for (i, sum) in sums.iter().enumerate() {
        let (thick, mut foot) = ((slot - 2.0).clamp(1.0, 24.0), TALL);
        let mut bars = Vec::new();
        for a in stack.iter().filter(|a| at(a, i) > 0.0) {
            // Two points of the ground stay between two agents.
            let whole = (at(a, i) / top) as f32 * TALL;
            let high = (whole - 2.0).max(1.0);
            foot -= high + if bars.is_empty() { 0.0 } else { 2.0 };
            bars.push(el().absolute((slot - thick) / 2.0, foot).size(thick, high).fill(color(&a.id)));
        }
        if let Some(last) = bars.pop() { bars.push(last.radius(2.0)); }
        let x = LEFT + i as f32 * slot;
        plot = plot.child(el().key(format!("bar-{i}")).absolute(x, 0.0).size(slot, TALL).label(format!("{}: {}", when(&told.times[i]), show(*sum)))
            .fill(if over == Some(i) { SURFACE_2 } else { SURFACE_2.alpha(0.0) }).children(bars)
            .on_hover_change(move |s: &mut App, over, _| if over { s.usage.over = Some(i) } else if s.usage.over == Some(i) { s.usage.over = None }));
        if i % every == every / 2 {
            plot = plot.child(mono(when(&told.times[i]), 10.0, INK_4).align(rune::Align::Center).absolute(x + slot / 2.0 - 30.0, TALL + 7.0).w(60.0));
        }
    }
    col().w_full().pt(28.0).gap(12.0).child(names).child(plot)
}

/// One row of a list: what it is, how much of the whole, and the number.
fn share(width: f32, mark: Option<El>, name: &str, note: Option<String>, part: f64, color: Color, value: String) -> El {
    let room = width - 144.0 - 80.0 - 24.0 - if mark.is_some() { 28.0 } else { 0.0 } - if note.is_some() { 108.0 } else { 0.0 };
    row().w_full().h(36.0).gap(12.0).center_y().role("listitem").children(mark).child(say(name, 13.0, INK).truncate().help(name).w(144.0))
        .child(el().size(room, 6.0).radius(3.0).fill(SURFACE_3).child(el().size(if part > 0.0 { (room * part as f32).max(3.0) } else { 0.0 }, 6.0).radius(3.0).fill(color)))
        .children(note.map(|note| say(note, 12.0, INK_4).align(rune::Align::End).w(96.0))).child(mono(value, 12.0, INK).align(rune::Align::End).w(80.0))
}
fn part(name: &str, rows: impl IntoIterator<Item = El>) -> El {
    col().key(name.to_owned()).w_full().pt(32.0).child(text(name.to_owned()).font(TextStyle::new(13.0, 500.0)).color(INK).pb(8.0)).child(col().w_full().role("list").label(name).children(rows))
}
fn sessions(n: u64) -> String {
    format!("{} session{}", grouped(n), if n == 1 { "" } else { "s" })
}

fn spent(s: &App, width: f32) -> El {
    let Some(told) = s.usage.told.as_ref().filter(|t| !t.reading || !t.agents.is_empty()) else { return wait(s.usage.offline, "Reading your agents' logs") };
    if told.agents.is_empty() { return nothing("Nothing used in this time."); }
    let money = s.usage.tab == Tab::Cost;
    let show: fn(f64) -> String = if money { dollars } else { tokens };
    let of = |cost: f64, tokens: f64| if money { cost } else { tokens };
    let sum: f64 = told.agents.iter().map(|a| of(a.cost, a.tokens)).sum();
    let whole = if sum > 0.0 { sum } else { 1.0 };
    let mut agents: Vec<&Used> = told.agents.iter().collect();
    agents.sort_by(|a, b| of(b.cost, b.tokens).total_cmp(&of(a.cost, a.tokens)));
    let mut models: Vec<&Row> = told.models.iter().filter(|m| of(m.cost, m.tokens) > 0.0).collect();
    models.sort_by(|a, b| of(b.cost, b.tokens).total_cmp(&of(a.cost, a.tokens)));
    let named = |id: &str| told.agents.iter().find(|a| a.id == id).map_or(String::new(), |a| a.label.clone());
    let kinds = if money { &told.types } else { &told.tokens };
    let all: f64 = kinds.named().iter().map(|k| k.1).sum::<f64>().max(f64::MIN_POSITIVE);

    let mut under = row().pt(8.0).gap(8.0).center_y().child(say(format!("{}{}", sessions(told.agents.iter().map(|a| a.sessions).sum()), if money { ", what this would cost at API prices" } else { "" }), 13.0, INK_3));
    if told.reading { under = under.child(dialogs::spinner(13.0)); }
    let mut list = part("Models", models.iter().take(if s.usage.all { usize::MAX } else { 8 }).map(|m| {
        share(width, Some(maker(s, &m.by, &m.agent, 16.0)), &m.by.label, Some(named(&m.agent)), of(m.cost, m.tokens) / whole, color(&m.agent), show(of(m.cost, m.tokens))).key(format!("{}{}", m.agent, m.by.label))
    }));
    if models.len() > 8 {
        let words = if s.usage.all { "Show fewer".to_owned() } else { format!("Show all {}", models.len()) };
        list = list.child(row().w_full().child(row().key("all").h(28.0).px(8.0).center().radius(8.0).label(words.clone()).hover_fill(SURFACE_2).child(say(words, 12.0, INK_3)).on_press(|s: &mut App| s.usage.all = !s.usage.all)));
    }
    let mut last = Vec::new();
    if money && told.saved >= 0.01 { last.push(format!("The cache saved {}.", dollars(told.saved))); }
    if money && !told.unlisted.is_empty() { last.push(format!("No public price, so not in the cost: {}.", told.unlisted.join(", "))); }
    if !money && told.tokens.thinking > 0.0 { last.push(format!("{} of the output was thinking.", tokens(told.tokens.thinking))); }
    col().w_full().child(text(show(sum)).font(TextStyle::new(40.0, 600.0)).color(INK)).child(under)
        .child(chart(s, told, width, if money { |a| &a.cost_line } else { |a| &a.token_line }, show))
        .child(part("Agents", agents.iter().map(|a| share(width, Some(logo(s, &a.id, 16.0)), &a.label, Some(sessions(a.sessions)), of(a.cost, a.tokens) / whole, color(&a.id), show(of(a.cost, a.tokens))).key(a.id.clone()))))
        .child(list)
        .child(part("Kind", kinds.named().map(|(name, v)| share(width, None, name, None, v / all, INK_3, show(v)).key(name))))
        .child(say(last.join(" "), 12.0, INK_4).wrap().w_full().pt(24.0))
}

pub fn page(s: &App, cx: &Cx<App>, side: f32) -> El {
    let width = (cx.window_width() - side - 48.0).min(760.0);
    let mut head = row().w_full().gap(12.0).center_y().child(text("Usage").font(TextStyle::new(24.0, 600.0)).color(INK).grow(1.0));
    if s.usage.tab != Tab::Limits {
        head = head.child(switch("Time", &[(1, "24 h"), (7, "7 days"), (30, "30 days"), (90, "90 days")], s.usage.days(), |s, days| s.usage.days = days));
    }
    head = head.child(switch("Show", &[(Tab::Limits, "Limits"), (Tab::Cost, "Cost"), (Tab::Tokens, "Tokens")], s.usage.tab, |s, tab| s.usage.tab = tab));
    col().key("usage").w_full().h_full().padding(24.0).items_center().scroll(ScrollSpec { stick_bottom: false })
        .child(col().w(width).pt(16.0).pb(40.0).gap(28.0).child(head).child(if s.usage.tab == Tab::Limits { limits(s, width) } else { spent(s, width) }))
}

/// For headless pictures.
#[cfg(debug_assertions)]
pub fn stand(s: &mut App, tab: Tab) {
    (s.usage.here, s.usage.tab) = (true, tab);
    s.usage.plans = api::get("/api/usage/limits").ok();
    s.usage.days = std::env::var("OPENVERTICAL_DAYS").ok().and_then(|d| d.parse().ok()).unwrap_or(0);
    s.usage.told = api::get(&format!("/api/usage?days={}", s.usage.days())).ok();
    s.usage.over = std::env::var("OPENVERTICAL_OVER").ok().and_then(|d| d.parse().ok());
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_limit_says_how_it_is_going() {
        let now = seconds("2026-12-25T12:00:00Z").unwrap() as f64;
        let of = |left, resets: &str| pace(&Window { name: String::new(), left, resets: Some(resets.into()), minutes: 300.0 }, now);
        let short = of(20.0, "2026-12-25T14:30:00Z");
        assert_eq!((short.even, short.resets.as_str(), short.words.as_str(), short.going), (Some(50.0), "Resets in 2h 30m", "Gone in 38m at this pace", Going::Short));
        let fine = of(60.0, "2026-12-25T14:30:00Z");
        assert_eq!((fine.words.as_str(), fine.going), ("On pace", Going::Fine));
        assert_eq!(of(0.0, "2026-12-25T14:30:00Z").words, "Used up");
        assert_eq!(of(99.0, "2026-12-25T16:59:00Z").words, ""); // too early to tell
        assert_eq!(of(50.0, "2026-12-25T11:00:00Z").resets, "Resets now");
        assert_eq!(pace(&Window { left: 50.0, ..Window::default() }, now).resets, "");
    }

    #[test]
    fn numbers_read_like_the_browser_version() {
        assert_eq!([5.0, 144.0, 4560.0, 1440.0].map(span), ["5m", "2h 24m", "3d 4h", "1d"]);
        assert_eq!([0.0, 0.004, 1915.64, 1_234_567.891].map(dollars), ["$0.00", "<$0.01", "$1,915.64", "$1,234,567.89"]);
        assert_eq!([950.0, 6_520_000.0, 48_700_000.0, 336_000_000.0, 2.5e9].map(tokens), ["950", "6.52M", "48.7M", "336M", "2.50B"]);
        assert_eq!([when("2026-12-05"), when("2026-12-25T14")], ["5 Dec", "14:00"]);
        assert_eq!([0.0, 228.0, 45.0, 1000.0].map(roof), [1.0, 300.0, 50.0, 1000.0]);
    }
}
