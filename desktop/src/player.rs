//! Plays the motion in a model: a time line, and under it everything that was measured along the way against its limit.

use std::time::{Duration, Instant};

use rune::{Cursor, Drag, El, Key, LineCap, Phase, Shape, StrokeStyle, canvas, col, el, icon, row, text, TextStyle};

use crate::api;
use crate::bots::STILL;
use crate::look::*;
use crate::model::{Model, Motion, Signal};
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
}
impl Default for Player {
    fn default() -> Self {
        Player { at: 0.0, playing: false, ghost: true, follow: false, loops: true, speed: 1.0, beat: 0, last: None, held: false }
    }
}
impl Player {
    /// A headless picture shows one chosen moment.
    pub fn stand(&mut self) {
        self.at = std::env::var("OPENVERTICAL_T").ok().and_then(|t| t.parse().ok()).unwrap_or(0.0);
    }
    /// Moves on by `passed` seconds. False when it has reached the end.
    fn step(&mut self, passed: f32, length: f32) -> bool {
        self.at += passed * self.speed;
        if self.at < length { return true; }
        self.at = if self.loops { self.at % length } else { length };
        self.loops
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
fn pause(s: &mut App) {
    s.results.player.playing = false;
    s.results.paint(true);
}
fn next(s: &App, beat: u64) {
    s.away(|| std::thread::sleep(Duration::from_millis(30)), move |s, ()| {
        if s.results.player.beat != beat || !s.results.player.playing { return; }
        let Some(length) = s.results.motion().map(|m| m.length) else { return };
        if !s.motion.here && (!s.tab.views() || !s.results.modelled(s.run.as_ref())) {
            s.results.player.playing = false;
            return;
        }
        let play = &mut s.results.player;
        let passed = play.last.replace(Instant::now()).map_or(0.0, |t| t.elapsed().as_secs_f32().min(0.25));
        play.playing = play.step(passed, length);
        let goes_on = play.playing;
        s.results.paint(!goes_on);
        if goes_on { next(s, beat); }
    });
}
fn go(s: &mut App, at: f32) {
    let length = s.results.motion().map_or(0.0, |m| m.length);
    s.results.player.at = at.clamp(0.0, length);
}

/// Whether a value keeps a limit such as "<= 5" or "between 2 and 4". Words that name no number keep nothing from passing.
fn keeps(value: f32, limit: &str) -> bool {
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
    // One line for as long as nothing changes: a step to or from a value past the limit is red.
    let mut lines: Vec<(bool, Vec<[f32; 2]>)> = Vec::new();
    let mut before: Option<([f32; 2], bool)> = None;
    for (t, v) in motion.times.iter().zip(&signal.values) {
        let here = v.map(|v| ([x(*t), y(v)], keeps(v, &signal.limit)));
        if let (Some((a, was)), Some((b, is))) = (before, here) {
            match lines.last_mut().filter(|(fine, line)| *fine == (was && is) && line.last() == Some(&a)) {
                Some((_, line)) => line.push(b),
                None => lines.push((was && is, vec![a, b])),
            }
        }
        before = here;
    }
    lines.into_iter().fold(shape, |shape, (fine, line)| shape.stroke_with(line, false, 1.6, LineCap::Round, if fine { DESIGN } else { FAIL }))
}

fn switch(words: &str, on: bool, help: &str, flip: fn(&mut Player)) -> El {
    row().key(words.to_owned()).h(24.0).px(9.0).radius(7.0).center().role("switch").a11y_selected(on).label(words).help(help).fill(if on { SURFACE_3 } else { SURFACE_0 }).hover_fill(SURFACE_2)
        .child(text(words.to_owned()).font(TextStyle::new(11.0, 500.0)).color(if on { INK } else { INK_4 }))
        .on_press(move |s: &mut App| { flip(&mut s.results.player); s.results.paint(true); })
}

/// How high the controls are, for what has to stay off them.
pub fn height(s: &App) -> f32 {
    s.results.motion().filter(|_| s.results.modelled(s.run.as_ref())).map_or(0.0, |m| 59.0 + if m.signals.is_empty() { 16.0 } else { LANE * m.signals.len() as f32 })
}

/// The controls under the 3D view, for a model that moves.
pub fn dock(s: &App, model: &Model) -> Option<El> {
    let motion = model.motion.as_ref()?;
    let play = &s.results.player;
    let w = (s.results.pane[0] - 28.0 - NAME - VALUE - 24.0).max(80.0);
    let go_on = el().key("play").size(30.0, 30.0).radius(15.0).center().fill(INK).hover_fill(INK_2).label(if play.playing { "Pause" } else { "Play" })
        .child(icon(if play.playing { &PAUSE } else { &PLAY }, 14.0).color(GROUND))
        .on_press(|s: &mut App| if s.results.player.playing { pause(s) } else { play_pressed(s) });
    let mut speeds = row().h(24.0);
    for (words, speed) in [("0.25×", 0.25), ("0.5×", 0.5), ("1×", 1.0), ("2×", 2.0)] {
        let on = play.speed == speed;
        speeds = speeds.child(row().key(words).h_full().px(8.0).center().radius(6.0).a11y_selected(on).label(format!("Speed {words}")).fill(if on { SURFACE_3 } else { SURFACE_0 }).hover_fill(SURFACE_2)
            .child(mono(words, 10.0, if on { INK } else { INK_4 })).on_press(move |s: &mut App| s.results.player.speed = speed));
    }
    let mut bar = row().w_full().gap(8.0).center_y().child(go_on)
        .child(icon_button(&RESTART, "Restart").on_press(|s: &mut App| { go(s, 0.0); s.results.paint(true); }))
        .child(mono(format!("{:.2}", play.at), 12.0, INK)).child(mono(format!("/ {:.2} s", motion.length), 12.0, INK_4))
        .child(el().grow(1.0)).child(speeds);
    if model.parts.iter().any(|p| p.reference()) {
        bar = bar.child(switch("Reference", play.ghost, "Show target motion", |p| p.ghost = !p.ghost));
    }
    bar = bar.child(switch("Follow", play.follow, "Keep the motion centered", |p| p.follow = !p.follow)).child(switch("Loop", play.loops, "Repeat", |p| p.loops = !p.loops));

    let head = play.at / motion.length * w;
    let mut lanes = col().w_full();
    for signal in &motion.signals {
        let i = motion.times.partition_point(|t| *t <= play.at + 1e-4).saturating_sub(1);
        let value = signal.values.get(i).copied().flatten();
        let ink = if value.is_some_and(|v| !keeps(v, &signal.limit)) { FAIL } else { INK };
        lanes = lanes.child(row().key(signal.name.clone()).w_full().h(LANE).gap(12.0).center_y()
            .child(say(signal.name.clone(), 11.0, INK_3).truncate().help(signal.name.clone()).w(NAME))
            .child(canvas(lane(motion, signal, w)).size(w, LANE).inert())
            .child(row().w(VALUE).gap(6.0).center_y().child(mono(value.map_or("none".into(), |v| api::number(f64::from(v))), 11.0, ink)).child(mono(signal.limit.replace("<=", "≤").replace(">=", "≥"), 10.0, INK_4).truncate())));
    }
    let bare = motion.signals.is_empty();
    let (left, high) = if bare { (0.0, 16.0) } else { (NAME + 12.0, LANE * motion.signals.len() as f32) };
    let wide = if bare { s.results.pane[0] - 28.0 } else { w };
    let head = if bare { play.at / motion.length * wide } else { head };
    let mut line = Shape::new();
    if bare {
        line = line.line([2.0, 8.0], [wide - 2.0, 8.0], 3.0, LineCap::Round, SURFACE_3).line([2.0, 8.0], [head.clamp(2.0, wide - 2.0), 8.0], 3.0, LineCap::Round, DESIGN);
    }
    line = line.line([head, 0.0], [head, high], 1.5, LineCap::Butt, INK);
    // The whole height of the lanes is the time line: press anywhere to look at that moment.
    let grip = el().key("time").w(wide).h(high).absolute(left, 0.0).focusable(true).role("slider").label("Time").a11y_value(format!("{:.2} of {:.2} seconds", play.at, motion.length)).cursor(Cursor::ResizeEw)
        .child(canvas(line).absolute(0.0, 0.0).size(wide, high).inert())
        .on_drag(|s: &mut App, d: &mut Drag, _| {
            let length = s.results.motion().map_or(0.0, |m| m.length);
            if d.phase == Phase::Down { (s.results.player.held, s.results.player.playing) = (s.results.player.playing, false); }
            go(s, d.x / d.w.max(1.0) * length);
            s.results.paint(false);
            if d.phase == Phase::Up { if s.results.player.held { play_pressed(s) } else { s.results.paint(true) } }
        })
        .on_key(|s: &mut App, e, _| {
            let step = s.results.motion().map_or(0.0, |m| m.length) / 50.0;
            match e.key { Key::Left => go(s, s.results.player.at - step), Key::Right => go(s, s.results.player.at + step), _ => return false }
            s.results.paint(true);
            true
        });
    Some(col().key("player").w_full().px(14.0).pt(10.0).pb(10.0).gap(8.0).fill(SURFACE_0).border_sides([1.0, 0.0, 0.0, 0.0], LINE).child(bar)
        .child(el().w_full().h(high).child(lanes).child(grip)))
}
fn play_pressed(s: &mut App) {
    s.results.player.beat += 1;
    play(s);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn it_starts_again_or_stops_at_the_end() {
        let mut p = Player { at: 1.75, speed: 0.5, ..Player::default() };
        assert!(p.step(1.0, 2.0));
        assert_eq!(p.at, 0.25);
        p.loops = false;
        assert!(!p.step(9.0, 2.0));
        assert_eq!(p.at, 2.0);
    }

    #[test]
    fn a_value_is_held_against_its_limit() {
        for (value, limit, fine) in [(4.0, "<= 5", true), (6.0, "<= 5", false), (-0.01, ">= 0", false), (0.0, "≥ 0", true), (3.0, "between 2 and 4", true), (5.0, "between 2 and 4", false), (5.0, "", true)] {
            assert_eq!(keeps(value, limit), fine, "{value} {limit}");
        }
    }
}
