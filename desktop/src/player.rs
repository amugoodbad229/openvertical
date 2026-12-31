//! Plays the motion in a model: a time line, and under it everything that was measured along the way against its limit.

use std::time::{Duration, Instant};

use rune::{Color, Cursor, Drag, El, Key, LineCap, Phase, ScrollSpec, Shape, StrokeStyle, canvas, canvas_with, col, el, icon, row, text, TextStyle};

use crate::api;
use crate::bots::STILL;
use crate::look::*;
use crate::model::{Model, Motion, Signal};
use crate::recording::{checkpoints, scored};
use crate::ui::*;
use crate::App;

pub struct Player {
    /// Seconds into the motion.
    pub at: f32,
    pub playing: bool,
    pub ghost: bool,
    pub follow: bool,
    loops: bool,
    speed: f32,
    /// Which press of play this is, so that an earlier one stops.
    beat: u64,
    last: Option<Instant>,
    /// It was playing before the time line was taken hold of.
    held: bool,
    /// Somebody chose what to look at.
    touched: bool,
}
impl Default for Player {
    fn default() -> Self {
        Player { at: 0.0, playing: false, ghost: true, follow: false, loops: true, speed: 1.0, beat: 0, last: None, held: false, touched: false }
    }
}
impl Player {
    /// A headless picture shows one chosen moment.
    pub fn stand(&mut self) {
        self.at = std::env::var("OPENVERTICAL_T").ok().and_then(|t| t.parse().ok()).unwrap_or(0.0);
    }
    /// Moves on by `passed` seconds. False when it has reached the end.
    fn step(&mut self, passed: f32, length: f32, live: bool) -> bool {
        self.at += passed * self.speed;
        if self.at < length { return true; }
        let again = self.loops && !live;
        self.at = if again { self.at % length } else { length };
        again
    }
}

pub fn play(s: &mut App) {
    if STILL.load(std::sync::atomic::Ordering::Relaxed) && s.results.player.beat == 0 {
        s.results.player.beat = 1; // less motion was asked for: it waits for the button
        return;
    }
    let length = s.results.motion().map_or(0.0, |m| m.length);
    let play = &mut s.results.player;
    if play.at >= length { play.at = 0.0; }
    (play.playing, play.beat, play.last) = (true, play.beat + 1, Some(Instant::now()));
    let beat = play.beat;
    next(s, beat);
}
/// It is still being recorded, and is followed.
pub fn live(s: &App) -> bool {
    !s.results.player.touched && crate::recording::here(s) && s.run.as_ref().is_some_and(|r| r.busy())
}
pub fn flip(s: &mut App) {
    if s.results.player.playing { pause(s) } else { play_pressed(s) }
}
fn pause(s: &mut App) {
    s.results.player.touched = true;
    s.results.player.playing = false;
    s.results.paint(true);
}
fn next(s: &App, beat: u64) {
    s.away(|| std::thread::sleep(Duration::from_millis(30)), move |s, ()| {
        if s.results.player.beat != beat || !s.results.player.playing { return; }
        let Some(length) = s.results.motion().map(|m| m.length) else { return };
        if !s.motion.here && !crate::recording::here(s) && (!s.tab.views() || !s.results.modelled(s.run.as_ref())) {
            s.results.player.playing = false;
            return;
        }
        let live = live(s);
        let play = &mut s.results.player;
        let passed = play.last.replace(Instant::now()).map_or(0.0, |t| t.elapsed().as_secs_f32().min(0.25));
        play.playing = play.step(passed, length, live);
        let goes_on = play.playing;
        crate::recording::beat(s);
        s.results.paint(!goes_on);
        if goes_on { next(s, beat); }
    });
}
fn go(s: &mut App, at: f32) {
    let length = s.results.motion().map_or(0.0, |m| m.length);
    (s.results.player.at, s.results.player.touched) = (at.clamp(0.0, length), true);
    crate::recording::beat(s);
}
/// Stands still at a moment.
pub fn seek(s: &mut App, at: f32) {
    s.results.player.playing = false;
    go(s, at);
    s.results.paint(true);
}
/// Dragging over something that is `d.w` wide for the whole motion.
pub fn drag(s: &mut App, d: &Drag) {
    let length = s.results.motion().map_or(0.0, |m| m.length);
    if d.phase == Phase::Down { (s.results.player.held, s.results.player.playing) = (s.results.player.playing, false); }
    go(s, d.x / d.w.max(1.0) * length);
    s.results.paint(false);
    if d.phase == Phase::Up { if s.results.player.held { play_pressed(s) } else { s.results.paint(true) } }
}

/// Whether a value keeps a limit such as "<= 5" or "between 2 and 4". Words that name no number keep nothing from passing.
pub fn keeps(value: f32, limit: &str) -> bool {
    let (lines, v) = (crate::results::limits(limit), f64::from(value));
    match lines[..] {
        [] => true,
        [a, b, ..] => v >= a.min(b) && v <= a.max(b),
        [a] => if limit.trim_start().starts_with(['>', '≥']) { v >= a } else { v <= a },
    }
}

const NAME: f32 = 148.0;
const VALUE: f32 = 96.0;
const LANE: f32 = 30.0;

/// One signal over the whole motion. Where it breaks its limit it is red.
fn lane(motion: &Motion, signal: &Signal, w: f32) -> Shape {
    let lines = crate::results::limits(&signal.limit);
    let seen = signal.values.iter().flatten().copied().chain(lines.iter().map(|v| *v as f32));
    let (low, high) = seen.fold((f32::MAX, f32::MIN), |(a, b), v| (a.min(v), b.max(v)));
    let y = |v: f32| LANE - 5.0 - (v - low) / (high - low).max(1e-12) * (LANE - 10.0);
    let x = |t: f32| t / motion.length * w;
    let mut shape = Shape::new();
    for v in &lines {
        shape = shape.stroke_styled(vec![[0.0, y(*v as f32)], [w, y(*v as f32)]], false, 1.0, StrokeStyle::new().with_dash_array([3.0, 3.0]), WARN.alpha(0.7));
    }
    trace(signal.times.iter().zip(&signal.values).map(|(t, v)| v.map(|v| ([x(*t), y(v)], keeps(v, &signal.limit)))))
        .into_iter().fold(shape, |shape, (fine, line)| shape.stroke_with(line, false, 1.6, LineCap::Round, if fine { DESIGN } else { FAIL }))
}
/// One line for as long as nothing changes: a step to or from a value past the limit is one of its own.
pub fn trace(points: impl Iterator<Item = Option<([f32; 2], bool)>>) -> Vec<(bool, Vec<[f32; 2]>)> {
    let mut lines: Vec<(bool, Vec<[f32; 2]>)> = Vec::new();
    let mut before: Option<([f32; 2], bool)> = None;
    for here in points {
        if let (Some((a, was)), Some((b, is))) = (before, here) {
            match lines.last_mut().filter(|(fine, line)| *fine == (was && is) && line.last() == Some(&a)) {
                Some((_, line)) => line.push(b),
                None => lines.push((was && is, vec![a, b])),
            }
        }
        before = here;
    }
    lines
}

fn switch(words: &str, on: bool, help: &str, flip: fn(&mut Player)) -> El {
    row().key(words.to_owned()).h(24.0).px(9.0).radius(7.0).center().role("switch").a11y_selected(on).label(words).help(help).fill(if on { SURFACE_3 } else { SURFACE_0 }).hover_fill(SURFACE_2)
        .child(text(words.to_owned()).font(TextStyle::new(11.0, 500.0)).color(if on { INK } else { INK_4 }))
        .on_press(move |s: &mut App| { flip(&mut s.results.player); s.results.paint(true); })
}

/// How high the controls are, for what has to stay off them.
pub fn height(s: &App) -> f32 {
    let own = crate::recording::here(s);
    s.results.motion().filter(|_| own || s.results.modelled(s.run.as_ref())).map_or(0.0, |m| if own { controls(s.results.width) + { let flags = checkpoints(&m.film.logs); strip(s.results.width, &flags, scored(&flags, &m.signals).is_some()).map_or(0.0, |(_, _, high)| high + 8.0) } } else { 59.0 + if m.signals.is_empty() { 16.0 } else { LANE * m.signals.len() as f32 } })
}
/// The controls of a recording: in one row with its time line where there is room.
fn controls(width: f32) -> f32 { if width >= WIDE { 51.0 } else { 75.0 } }
/// How many checkpoints stand beside each other, each with its full name, and how high all of them are. After three rows the list scrolls.
fn strip(width: f32, flags: &[(f32, String)], score: bool) -> Option<(usize, f32, f32)> {
    let one = (22.0 + 7.0 * flags.iter().map(|f| f.1.chars().count()).max()? as f32).clamp(64.0, 220.0);
    let room = width - 28.0 - if score && width >= HEADED { SCORE + 12.0 } else { 0.0 };
    let across = ((room / one) as usize).clamp(1, flags.len());
    let rows = flags.len().div_ceil(across).min(3) as f32;
    Some((across, (room + 4.0) / across as f32 - 4.0, rows * if score { 40.0 } else { 24.0 } + (rows - 1.0) * 4.0))
}
const HEADED: f32 = 672.0;
const SCORE: f32 = 104.0;
/// Every checkpoint with its full name and how it did, so that nobody has to go through them one by one. A press goes there.
fn all_checkpoints(s: &App, motion: &Motion, width: f32, flags: &[(f32, String)]) -> Option<El> {
    let score = scored(flags, &motion.signals);
    let (across, wide, high) = strip(width, flags, score.is_some())?;
    let here = flags.iter().rposition(|(at, _)| s.results.player.at >= at - 1e-5);
    let one = |k: usize| {
        let ((at, words), on) = (&flags[k], here == Some(k));
        let (at, ink) = (*at, if on { INK } else { INK_3 });
        let result = score.map(|s| {
            let v = s.times.iter().position(|t| (t - at).abs() < 1e-4).and_then(|i| s.values[i]);
            mono(v.map_or("–".into(), |v| api::number(f64::from(v))), 11.0, if v.is_some_and(|v| !s.limit.is_empty() && keeps(v, &s.limit)) { PASS } else { ink })
        });
        col().key(format!("flag-{k}")).w(wide).h_full().px(6.0).pt(3.0).label(words.clone()).help(words.clone()).a11y_selected(on).border_sides([2.0, 0.0, 0.0, 0.0], if on { DESIGN } else { LINE_STRONG }).fill(if on { SURFACE_3 } else { SURFACE_0 }).hover_fill(if on { SURFACE_3 } else { SURFACE_2 })
            .child(text(words.clone()).font(TextStyle::new(12.0, 700.0)).color(ink).truncate()).children(result)
            .on_press(move |s: &mut App| seek(s, at))
    };
    let list = col().key("checkpoints").role("list").label("Checkpoints").grow(1.0).min_w(0.0).h(high).gap(4.0).scroll(ScrollSpec { stick_bottom: false }).children((0..flags.len()).step_by(across).map(|from| {
        let to = (from + across).min(flags.len());
        row().key(format!("flags-{from}")).w_full().h(if score.is_some() { 40.0 } else { 24.0 }).gap(4.0).children((from..to).map(one))
    }));
    let head = score.filter(|_| width >= HEADED).map(|s| {
        let name = s.name.split('/').filter(|w| !matches!(w.to_lowercase().as_str(), "checkpoint" | "checkpoints")).collect::<Vec<_>>().join("/");
        col().w(SCORE).pt(3.0).child(say("Checkpoint", 11.0, INK_4)).child(say(format!("{} {}", if name.is_empty() { &s.name } else { &name }, s.limit.replace("<=", "≤").replace(">=", "≥")), 11.0, INK_4).truncate().help(s.name.clone()))
    });
    Some(row().w_full().h(high).gap(12.0).children(head).child(list).on_layout(|s: &mut App, _| crate::recording::keep_flag_in_sight(s)))
}
const WIDE: f32 = 896.0;

/// The time line of a recording, whose values have views of their own.
pub struct Line<'a> {
    pub width: f32,
    /// Moments that something went wrong.
    pub marks: Vec<(f32, Color)>,
    /// Checkpoints: each holds until the next one.
    pub flags: Vec<(f32, String)>,
    pub clock: &'a dyn Fn(f32) -> String,
    pub unit: &'a str,
}

/// The time line by itself. Each checkpoint has a tick in it.
fn rail(s: &App, motion: &Motion, marks: Vec<(f32, Color)>, flags: Vec<f32>) -> El {
    let (now, length) = (s.results.player.at, motion.length);
    let share = now / length;
    let line = canvas_with(move |[w, _], _| {
        let mut line = Shape::new().line([2.0, 8.0], [w - 2.0, 8.0], 3.0, LineCap::Round, SURFACE_3).line([2.0, 8.0], [(share * w).clamp(2.0, (w - 2.0).max(2.0)), 8.0], 3.0, LineCap::Round, DESIGN);
        for at in &flags { let x = at / length * w; line = line.line([x, 3.0], [x, 13.0], 1.0, LineCap::Butt, INK_4); }
        for (at, color) in &marks { let x = at / length * w; line = line.line([x, 3.0], [x, 13.0], 2.0, LineCap::Butt, *color); }
        line.line([share * w, 0.0], [share * w, 16.0], 1.5, LineCap::Butt, INK)
    });
    grip(s, motion).w_full().h(16.0).child(line.w_full().h(16.0).inert())
}
/// Whatever stands for the whole motion is the time line: press anywhere to look at that moment.
fn grip(s: &App, motion: &Motion) -> El {
    el().key("time").focusable(true).role("slider").label("Time").a11y_value(format!("{:.2} of {:.2} seconds", s.results.player.at, motion.length)).cursor(Cursor::ResizeEw)
        .on_drag(|s: &mut App, d: &mut Drag, _| drag(s, d))
        .on_key(|s: &mut App, e, _| {
            let (at, step) = (s.results.player.at, s.results.motion().map_or(0.0, |m| m.length) / 50.0);
            let to = match e.key { Key::Left => -1.0, Key::Right => 1.0, _ => return false };
            let next = if crate::recording::here(s) { crate::recording::neighbour(s, to > 0.0) } else { Some(at + to * step) };
            if let Some(next) = next { go(s, next); s.results.paint(true); }
            true
        })
}

/// The controls under the 3D view, for a model that moves.
pub fn dock(s: &App, model: &Model, own: Option<Line>) -> Option<El> {
    let motion = model.motion.as_ref()?;
    let play = &s.results.player;
    let width = own.as_ref().map_or(s.results.pane[0], |o| o.width);
    let (now, whole) = own.as_ref().map_or_else(|| (format!("{:.2}", play.at), format!("/ {:.2} s", motion.length)), |o| ((o.clock)(play.at), format!("/ {} {}", (o.clock)(motion.length), o.unit)));
    let w = (width - 28.0 - NAME - VALUE - 24.0).max(80.0);
    let go_on = el().key("play").size(30.0, 30.0).radius(15.0).center().fill(INK).hover_fill(INK_2).label(if play.playing { "Pause" } else { "Play" })
        .child(icon(if play.playing { &PAUSE } else { &PLAY }, 14.0).color(GROUND))
        .on_press(flip);
    let mut speeds = row().h(24.0);
    for (words, speed) in [("0.25×", 0.25), ("0.5×", 0.5), ("1×", 1.0), ("2×", 2.0)] {
        let on = play.speed == speed;
        speeds = speeds.child(row().key(words).h_full().px(8.0).center().radius(6.0).a11y_selected(on).label(format!("Speed {words}")).fill(if on { SURFACE_3 } else { SURFACE_0 }).hover_fill(SURFACE_2)
            .child(mono(words, 10.0, if on { INK } else { INK_4 })).on_press(move |s: &mut App| s.results.player.speed = speed));
    }
    let mut bar = row().w_full().gap(8.0).center_y().child(go_on)
        .child(icon_button(&RESTART, "Restart").on_press(|s: &mut App| { go(s, 0.0); s.results.paint(true); }))
        .child(mono(now, 12.0, INK)).child(mono(whole, 12.0, INK_4));
    let bare = own.is_some() || motion.signals.is_empty();
    let level = own.is_some() && width >= WIDE;
    let (marks, flags) = own.map_or_else(Default::default, |o| (o.marks, o.flags));
    let strip = all_checkpoints(s, motion, width, &flags);
    let mut time = bare.then(|| rail(s, motion, marks, flags.iter().map(|f| f.0).collect()));
    bar = bar.child(el().grow(1.0).min_w(0.0).children(time.take_if(|_| level).map(|t| t.px(12.0)))).children((width >= 460.0).then_some(speeds));
    if model.parts.iter().any(|p| p.reference()) {
        bar = bar.child(switch("Reference", play.ghost, "Show target motion", |p| p.ghost = !p.ghost));
    }
    if !model.parts.is_empty() && !s.results.unseen { bar = bar.child(switch("Follow", play.follow, "Keep the motion centered", |p| p.follow = !p.follow)); }
    bar = bar.child(switch("Loop", play.loops, "Repeat", |p| p.loops = !p.loops));

    let deck = |body: Option<El>| col().key("player").w_full().px(14.0).pt(10.0).pb(10.0).gap(8.0).fill(SURFACE_0).border_sides([1.0, 0.0, 0.0, 0.0], LINE).children(strip).child(bar).children(body);
    if bare { return Some(deck(time)); }
    let head = play.at / motion.length * w;
    let mut lanes = col().w_full();
    for signal in &motion.signals {
        let i = signal.times.partition_point(|t| *t <= play.at + 1e-4).saturating_sub(1);
        let value = signal.values.get(i).copied().flatten();
        let ink = if value.is_some_and(|v| !keeps(v, &signal.limit)) { FAIL } else { INK };
        lanes = lanes.child(row().key(signal.name.clone()).w_full().h(LANE).gap(12.0).center_y()
            .child(say(signal.name.clone(), 11.0, INK_3).truncate().help(signal.name.clone()).w(NAME))
            .child(canvas(lane(motion, signal, w)).size(w, LANE).inert())
            .child(row().w(VALUE).gap(6.0).center_y().child(mono(value.map_or("none".into(), |v| api::number(f64::from(v))), 11.0, ink)).child(mono(signal.limit.replace("<=", "≤").replace(">=", "≥"), 10.0, INK_4).truncate())));
    }
    let (left, high) = (NAME + 12.0, LANE * motion.signals.len() as f32);
    let line = Shape::new().line([head, 0.0], [head, high], 1.5, LineCap::Butt, INK);
    Some(deck(Some(el().w_full().h(high).child(lanes).child(grip(s, motion).w(w).h(high).absolute(left, 0.0).child(canvas(line).absolute(0.0, 0.0).size(w, high).inert())))))
}
fn play_pressed(s: &mut App) {
    s.results.player.touched = true;
    s.results.player.beat += 1;
    play(s);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn checkpoints_wrap_instead_of_being_cut() {
        let flags = |n: usize| (0..n).map(|i| (i as f32, format!("Round {i}"))).collect::<Vec<_>>();
        assert_eq!(strip(1200.0, &[], true), None);
        assert_eq!(strip(1200.0, &flags(5), true).map(|(across, _, high)| (across, high)), Some((5, 40.0)));
        let (across, wide, high) = strip(900.0, &flags(100), true).unwrap();
        assert!(wide >= 70.0 && across as f32 * (wide + 4.0) <= 900.0 - 28.0 - SCORE - 12.0 + 4.1);
        assert_eq!(high, 128.0); // three rows, the rest scrolls
    }

    #[test]
    fn it_starts_again_or_stops_at_the_end() {
        let mut p = Player { at: 1.75, speed: 0.5, ..Player::default() };
        assert!(p.step(1.0, 2.0, false));
        assert_eq!(p.at, 0.25);
        p.loops = false;
        assert!(!p.step(9.0, 2.0, false));
        assert_eq!(p.at, 2.0);
        // While it is recorded it waits at the end for more.
        p.loops = true;
        assert!(!p.step(9.0, 2.0, true));
        assert_eq!(p.at, 2.0);
    }

    #[test]
    fn a_value_is_held_against_its_limit() {
        for (value, limit, fine) in [(4.0, "<= 5", true), (6.0, "<= 5", false), (-0.01, ">= 0", false), (0.0, "≥ 0", true), (3.0, "between 2 and 4", true), (5.0, "between 2 and 4", false), (5.0, "", true)] {
            assert_eq!(keeps(value, limit), fine, "{value} {limit}");
        }
    }
}
