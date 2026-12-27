//! How the four workers and the one you learn with move. A pose is a pure function of time, so moods blend into each other, a body squashes when it lands,
//! and the same moment always looks the same. The technique (a face on a soft body, sampled per frame) is learned from Bloub, see
//! THIRD_PARTY_NOTICES.md. The browser version plays the same poses (ui/src/lib/bots.ts).

use std::f32::consts::{PI, TAU};
use std::sync::LazyLock;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering::Relaxed};
use std::time::{Duration, Instant};
use std::{cell::RefCell, collections::HashMap};

use rune::{Color, El, LineCap, LiveRev, Shape, el};

use crate::api::Stage;
use crate::look::*;
use crate::ui::stage_color;

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Mood {
    Idle,
    /// Each worker does its own work: draws, shakes, looks closely, hammers. What it is about changes how.
    Work(Acts),
    Done,
    /// Its work was sent back.
    Oops,
    /// Not its turn yet.
    Asleep,
    /// Looking around for the agents.
    Seek,
}

/// What a piece of work is about, one bit each, because several simulations run at the same time. They are shown in turn.
#[derive(Clone, Copy, PartialEq, Debug)]
pub struct Acts(u16);
impl Acts {
    pub const USUAL: Acts = Acts(1);
    const HEAT: Acts = Acts(2);
    const FLOW: Acts = Acts(4);
    const SOUND: Acts = Acts(8);
    const ELECTRIC: Acts = Acts(16);
    pub const MOTION: Acts = Acts(32);
    const MAGNET: Acts = Acts(64);
    const RADIO: Acts = Acts(128);
    const GRAINS: Acts = Acts(256);
    const MIX: Acts = Acts(512);
    const TOUCH: Acts = Acts(1024);
    /// The one you learn with reads the files, listens while a question is written, and tells what it found.
    pub const READ: Acts = Acts(2048);
    pub const LISTEN: Acts = Acts(4096);
    pub const TELL: Acts = Acts(8192);
    /// It points at a picture or a formula in its answer, and waits after it has asked something back.
    pub const SHOW: Acts = Acts(16384);
    pub const ASK: Acts = Acts(32768);
    pub fn and(self, other: Acts) -> Acts { Acts(self.0 | other.0) }
    pub fn of<'a>(fields: impl Iterator<Item = &'a str>) -> Acts {
        let all = fields.fold(0, |all, field| all | match field {
            "heat" => Acts::HEAT,
            "chemistry" => Acts::MIX,
            "flow" => Acts::FLOW,
            "grains" => Acts::GRAINS,
            "sound" => Acts::SOUND,
            "electronics" => Acts::ELECTRIC,
            "magnetics" => Acts::MAGNET,
            "radio" => Acts::RADIO,
            "motion" => Acts::MOTION,
            "touch" => Acts::TOUCH,
            _ => Acts::USUAL,
        }.0);
        if all == 0 { Acts::USUAL } else { Acts(all) }
    }
    /// Whose turn it is after `t` seconds, how long it has been, and how far its tool is out.
    fn now(self, t: f32) -> (Acts, f32, f32) {
        let n = self.0.count_ones();
        if n <= 1 { return (self, t, ease(t / 0.3)); }
        let turn = (t / TURN).max(0.0) as u32 % n;
        let one = (0..16).filter(|bit| self.0 & (1 << bit) != 0).nth(turn as usize).unwrap_or(0);
        let own = t.max(0.0) % TURN;
        (Acts(1 << one), own, ease(own / 0.3) * ease((TURN - own) / 0.3))
    }
}
const TURN: f32 = 5.2;
const FLAME: Color = Color { r: 1.0, g: 0.0685, b: 0.0212, a: 1.0 }; // #ff4a28
const GLOW: Color = Color { r: 1.0, g: 0.6445, b: 0.0685, a: 1.0 }; // #ffd24a

const SAND: [Color; 2] = [Color { r: 0.6939, g: 0.4342, b: 0.1441, a: 1.0 }, Color { r: 0.8714, g: 0.6105, b: 0.2542, a: 1.0 }]; // #d9b06a #f0cd8a

/// The one you learn with, after the four stages.
const LEARN: usize = 4;
fn tint(who: usize) -> Color {
    Stage::ALL.get(who).map_or(CHALK, |s| stage_color(*s))
}

const WHITE: Color = Color { r: 1.0, g: 1.0, b: 1.0, a: 1.0 };
type P = [f32; 2];

/// What one frame of a worker looks like, in the 48 by 48 units it is drawn in.
#[derive(Clone, Copy, Debug, PartialEq)]
struct Pose {
    at: P,
    /// 1 is its own height. Shorter is wider, as with anything soft.
    tall: f32,
    lean: f32,
    wobble: f32,
    turn: f32,
    gaze: P,
    /// Eyes: 1 open, 0 closed.
    open: f32,
    /// One eye alone, for a wink.
    wink: f32,
    smile: f32,
    /// Brows: 1 worried, -1 stern.
    brow: f32,
    /// How far the tool of its trade is out.
    tool: f32,
    zzz: f32,
    seen: f32,
}
const REST: Pose = Pose { at: [0.0; 2], tall: 1.0, lean: 0.0, wobble: 0.0, turn: 0.0, gaze: [0.0; 2], open: 1.0, wink: 0.0, smile: 0.0, brow: 0.0, tool: 0.0, zzz: 0.0, seen: 1.0 };

impl Pose {
    fn mix(self, to: Pose, k: f32) -> Pose {
        let m = |a: f32, b: f32| a + (b - a) * k;
        let two = |a: P, b: P| [m(a[0], b[0]), m(a[1], b[1])];
        Pose {
            at: two(self.at, to.at), tall: m(self.tall, to.tall), lean: m(self.lean, to.lean), wobble: m(self.wobble, to.wobble), turn: m(self.turn, to.turn),
            gaze: two(self.gaze, to.gaze), open: m(self.open, to.open), wink: m(self.wink, to.wink), smile: m(self.smile, to.smile), brow: m(self.brow, to.brow),
            tool: m(self.tool, to.tool), zzz: m(self.zzz, to.zzz), seen: m(self.seen, to.seen),
        }
    }
}

fn ease(t: f32) -> f32 {
    let t = t.clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}
/// Up and down again once while `t` goes from 0 to 1.
fn bump(t: f32) -> f32 {
    if (0.0..1.0).contains(&t) { (t * PI).sin() } else { 0.0 }
}
/// What is left of a knock `t` seconds after it: a soft body rings.
fn ring(t: f32) -> f32 {
    if t < 0.0 { 0.0 } else { ease(t / 0.06) * (-6.0 * t).exp() * (15.0 * t).cos() }
}
/// The same "random" number for the same question, from 0 to 1.
fn chance(a: u32, b: u32) -> f32 {
    let mut x = a.wrapping_mul(0x9E37_79B1) ^ b.wrapping_mul(0x85EB_CA77);
    x = (x ^ (x >> 15)).wrapping_mul(0x2C1B_3C6D);
    x = (x ^ (x >> 12)).wrapping_mul(0x297A_2D39);
    ((x ^ (x >> 15)) >> 8) as f32 / 16_777_216.0
}

fn blink(who: u32, t: f32) -> f32 {
    let slot = (t / 3.1).floor();
    let start = slot * 3.1 + chance(who, slot as u32) * 2.4;
    let twice = if chance(who + 9, slot as u32) > 0.75 { bump((t - start - 0.24) / 0.15) } else { 0.0 };
    1.0 - bump((t - start) / 0.15).max(twice)
}
/// Eyes rest on something, then jump to the next thing.
fn drift(who: u32, t: f32) -> P {
    let (slot, now) = ((t / 1.55).floor(), (t / 1.55).fract() * 1.55);
    let spot = |n: f32| { let n = n.max(0.0) as u32; if chance(who + 3, n) < 0.38 { [0.0, 0.0] } else { [chance(who + 5, n) * 1.8 - 0.9, chance(who + 7, n) * 1.2 - 0.6] } };
    let (a, b, k) = (spot(slot - 1.0), spot(slot), ease(now / 0.16));
    [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k]
}

const TRICK: f32 = 5.4;
fn idle(who: u32, t: f32) -> Pose {
    // Expressive Bloub/Grok-style jelly breathe and soft ambient sway.
    let mut p = Pose {
        tall: 1.0 + 0.034 * (t * TAU / 2.6 + who as f32 * 1.1).sin(),
        lean: 1.3 * (t * TAU / 4.2 + who as f32 * 0.9).sin(),
        gaze: drift(who, t),
        open: blink(who, t),
        ..REST
    };
    // Now and then it does something playful for the fun of it. Each has its own moment.
    let own = t + who as f32 * 1.7;
    let (slot, now) = ((own / TRICK).floor(), (own / TRICK).fract() * TRICK - 3.0);
    match (chance(who + 11, slot as u32) * 5.0) as u32 {
        0 => {
            p.at[1] -= 8.4 * bump((now - 0.15) / 0.38) + 4.0 * bump((now - 0.6) / 0.26);
            p.tall += 0.10 * bump((now - 0.15) / 0.38) - 0.15 * bump(now / 0.15) - 0.16 * ring(now - 0.53);
            p.smile = ease((now - 0.1) / 0.15) * ease((1.1 - now) / 0.2);
        }
        1 => { let k = ease(now / 0.18) * ease((1.35 - now) / 0.2); p.wink = k; p.lean += 3.6 * k; p.tall += 0.04 * k; }
        2 => { let k = ease(now / 0.22) * ease((1.85 - now) / 0.25); p.gaze = [(now * 3.6).sin() * k, -0.25 * k]; p.lean += (now * 3.6).sin() * 4.2 * k; p.at[1] -= 1.8 * (now * 7.2).sin().abs() * k; }
        3 => { let k = ease(now / 0.5) * ease((1.85 - now) / 0.32); p.tall += 0.16 * k - 0.14 * ring(now - 1.85); p.open *= 1.0 - k; p.brow = 0.45 * k; }
        _ => { p.wobble = 2.8 * ring(now) + if now > 0.0 { 1.5 * (-2.0 * now).exp() } else { 0.0 }; p.smile = ease(now / 0.15) * ease((1.5 - now) / 0.2); p.at[1] -= 3.0 * bump(now / 0.34); }
    }
    p
}

/// One round of the hammer: how far it is raised, and the seconds since it hit.
const SWING: f32 = 1.05;
fn hammer(t: f32) -> (f32, f32) {
    let now = t.rem_euclid(SWING);
    let raised = if now < 0.62 { ease(now / 0.62) } else { 1.0 - ((now - 0.62) / 0.1).min(1.0).powi(2) };
    (raised, if now >= 0.72 { now - 0.72 } else if t >= SWING { now + SWING - 0.72 } else { -1.0 })
}
/// The drawing of a part appears on the blue one's belly, line by line.
const DRAWN: f32 = 1.9;
/// What a kind of work is about, in one line: Design draws it, Verify looks at it closely, Audit hammers on it.
fn sketch(act: Acts) -> Vec<P> {
    let round = |n: usize, f: &dyn Fn(usize) -> (f32, f32)| (0..=n).map(|i| { let (r, a) = f(i); [24.0 + r * a.cos(), 34.4 + r * a.sin()] }).collect::<Vec<P>>();
    match act {
        Acts::ELECTRIC => vec![[14.0, 32.0], [18.0, 32.0], [18.0, 29.0], [30.0, 29.0], [30.0, 32.0], [34.0, 32.0], [30.0, 32.0], [30.0, 37.0], [34.0, 37.0], [30.0, 37.0], [30.0, 40.0], [18.0, 40.0], [18.0, 37.0], [14.0, 37.0], [18.0, 37.0], [18.0, 32.0]] /* a chip with its legs */,
        Acts::TOUCH => vec![[17.0, 27.0], [31.0, 27.0], [31.0, 38.0], [26.0, 38.0], [26.0, 41.5], [22.0, 41.5], [22.0, 38.0], [17.0, 38.0], [17.0, 27.0], [21.7, 27.0], [21.7, 38.0], [26.3, 38.0], [26.3, 27.0], [31.0, 27.0], [31.0, 32.5], [17.0, 32.5]] /* a sensing pad with its cable */,
        Acts::HEAT => vec![[16.0, 41.0], [32.0, 41.0], [32.0, 37.5], [31.0, 37.5], [31.0, 28.0], [28.6, 28.0], [28.6, 37.5], [25.2, 37.5], [25.2, 28.0], [22.8, 28.0], [22.8, 37.5], [19.4, 37.5], [19.4, 28.0], [17.0, 28.0], [17.0, 37.5], [16.0, 37.5], [16.0, 41.0]] /* a heat sink */,
        Acts::FLOW => vec![[14.0, 34.6], [15.0, 32.0], [18.0, 30.2], [22.0, 30.0], [27.0, 31.8], [34.5, 36.4], [27.0, 36.6], [20.0, 37.4], [16.0, 37.0], [14.0, 34.6]] /* a wing */,
        Acts::SOUND => vec![[16.0, 31.4], [20.0, 31.4], [27.0, 26.8], [27.0, 42.0], [20.0, 37.4], [16.0, 37.4], [16.0, 31.4], [20.0, 31.4], [20.0, 37.4]] /* a loudspeaker */,
        Acts::MOTION => round(32, &|i| (if i % 4 < 2 { 7.8 } else { 5.6 }, i as f32 * TAU / 32.0)) /* a gear */,
        Acts::MAGNET => [[17.0, 41.0]].into_iter().chain(arc([24.0, 34.0], 7.0, PI, TAU)).chain([[31.0, 41.0], [27.6, 41.0]]).chain(arc([24.0, 34.0], 3.6, TAU, PI)).chain([[20.4, 41.0], [17.0, 41.0]]).collect(),
        Acts::RADIO => vec![[18.0, 41.5], [24.0, 27.0], [30.0, 41.5], [20.6, 35.6], [27.4, 35.6], [18.0, 41.5]] /* a mast */,
        Acts::GRAINS => vec![[15.0, 28.0], [33.0, 28.0], [26.4, 36.0], [26.4, 41.0], [21.6, 41.0], [21.6, 36.0], [15.0, 28.0]] /* a hopper */,
        Acts::MIX => vec![[21.6, 27.0], [21.6, 31.5], [15.5, 40.0], [17.0, 42.0], [31.0, 42.0], [32.5, 40.0], [26.4, 31.5], [26.4, 27.0], [21.6, 27.0]] /* a flask */,
        _ => { // a block
            let corner = |i: usize| { let a = i as f32 * PI / 3.0 - PI / 2.0; [24.0 + 7.6 * a.cos(), 34.4 + 7.6 * a.sin()] };
            let middle = [24.0, 34.4];
            vec![corner(1), corner(2), corner(3), corner(4), corner(5), corner(0), corner(1), middle, corner(3), middle, corner(5)]
        }
    }
}
/// The first `part` of a line, and where the pencil is.
fn along(line: &[P], part: f32) -> (Vec<P>, P) {
    let far = |a: P, b: P| (a[0] - b[0]).hypot(a[1] - b[1]);
    let mut left = line.windows(2).map(|w| far(w[0], w[1])).sum::<f32>() * part.clamp(0.0, 1.0);
    let mut out = vec![line[0]];
    for w in line.windows(2) {
        let d = far(w[0], w[1]);
        let k = (left / d).min(1.0);
        out.push([w[0][0] + (w[1][0] - w[0][0]) * k, w[0][1] + (w[1][1] - w[0][1]) * k]);
        left -= d;
        if left <= 0.0 { break; }
    }
    let tip = *out.last().unwrap();
    (out, tip)
}
/// What is drawn of the part so far, and the pencil, which goes back to the start for the next round.
fn drawing(act: Acts, t: f32) -> (Vec<P>, P) {
    let (part, now) = (sketch(act), t.rem_euclid(DRAWN));
    let (line, tip) = along(&part, now / (DRAWN - 0.5));
    let back = ease((now - DRAWN + 0.45) / 0.45);
    (line, [tip[0] + (part[0][0] - tip[0]) * back, tip[1] + (part[0][1] - tip[1]) * back])
}
/// Where the lens is. With something to look at it moves over that, otherwise it looks at you.
fn lens(act: Acts, t: f32) -> P {
    [24.2 + 8.5 * (t * 1.9).sin(), if act == Acts::USUAL { 20.5 } else { 34.0 } + 2.5 * (t * 3.8).sin()]
}
/// The pieces of a line that lie in a circle.
fn within(line: &[P], c: P, r: f32) -> Vec<Vec<P>> {
    let mut out = vec![vec![]];
    for w in line.windows(2) {
        for i in 0..=8 {
            let p = [0, 1].map(|k| w[0][k] + (w[1][k] - w[0][k]) * i as f32 / 8.0);
            if (p[0] - c[0]).hypot(p[1] - c[1]) < r { out.last_mut().unwrap().push(p); } else if !out.last().unwrap().is_empty() { out.push(vec![]); }
        }
    }
    out.retain(|piece| piece.len() > 1);
    out
}

const TAP: f32 = 0.9;
/// Where a finger presses on the sensor, how hard, and where the eyes are on their way there.
fn press(t: f32) -> (P, f32, P) {
    let (n, now) = ((t / TAP).floor().max(0.0), (t / TAP).max(0.0).fract());
    let spot = |n: f32| { let n = n.max(0.0) as u32; [19.0 + 5.0 * (chance(n, 61) * 3.0).floor(), 31.5 + 4.5 * (chance(n, 62) * 2.0).floor()] };
    let (a, b, k) = (spot(n - 1.0), spot(n), ease(now / 0.22));
    (b, ease(now / 0.25) * ease((0.85 - now) / 0.25), [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k])
}
fn work(who: usize, acts: Acts, t: f32) -> Pose {
    let (act, t, out) = acts.now(t);
    let rest = Pose { open: blink(who as u32, t), ..REST };
    let mut p = Pose { tool: out, ..rest };
    match (who, act) {
        (0, _) => {
            let tip = drawing(act, t).1;
            p.gaze = [(tip[0] - 24.0) / 9.0, 0.95];
            p.lean = (tip[0] - 24.0) * 0.16;
            p.tall = 1.0 + 0.05 * bump((t.rem_euclid(DRAWN) - DRAWN + 0.45) / 0.4);
        }
        // Hot feet.
        (1, Acts::HEAT) => {
            let hop = bump(t.rem_euclid(1.3) / 0.36);
            p.at[1] = -5.0 * hop;
            p.tall = 0.96 + 0.06 * hop - 0.12 * ring(t.rem_euclid(1.3) - 0.36);
            p.wobble = 0.7;
            p.gaze = [0.3 * (t * 1.7).sin(), 0.7 - 0.6 * hop];
            p.brow = 0.8;
        }
        // Aerodynamic breeze: leans into the gentle airflow, watching its spinning anemometer pinwheel.
        (1, Acts::FLOW) => {
            let gust = 0.5 + 0.5 * (t * 2.4).sin();
            p.lean = -2.8 - 1.3 * gust;
            p.at[1] = -1.4 * gust;
            p.tall = 1.0 + 0.035 * (t * 2.4).cos();
            p.wobble = 0.55 * (0.6 + 0.4 * gust);
            p.gaze = [0.65, -0.15 - 0.12 * gust];
            p.smile = 0.25 + 0.45 * ease((gust - 0.55) / 0.35);
        }
        // It listens, and moves with the beat.
        (1, Acts::SOUND) => {
            let beat = (t * 1.9 * PI).sin().abs();
            p.at[1] = -2.6 * beat;
            p.tall = 0.96 + 0.06 * beat;
            p.lean = 4.0 * (t * 0.95 * PI).sin();
            p.smile = 1.0;
        }
        (1, Acts::ELECTRIC) => {
            let hit = spark(t);
            p.at[0] = 0.9 * hit * (t * 60.0).sin();
            p.tall = 1.0 + 0.1 * hit;
            p.wobble = 1.8 * hit;
            p.open = (p.open + 0.25 * hit).max(hit);
            p.gaze = [0.0, 0.8 - 1.5 * hit];
        }
        (1, Acts::MOTION) => {
            p.lean = 3.4 * (t * 2.6).sin();
            p.at[1] = -1.4 * (t * 2.6).sin().abs();
            p.gaze = [0.55 * (t * 2.6).sin(), 0.75];
        }
        (1, Acts::MAGNET) => {
            let pull = 0.5 + 0.5 * (t * 2.4).sin();
            p.tall = 0.84 + 0.05 * pull;
            p.wobble = 1.1 * pull;
            p.gaze = [0.2 * (t * 1.3).sin(), -1.0];
            p.open = p.open.max(0.3) + 0.12 * pull;
        }
        (1, Acts::RADIO) => {
            p.lean = 4.5 * (t * 1.5).sin();
            p.gaze = [0.8 * (t * 1.5).sin(), -0.7];
            p.tall = 0.88 + 0.03 * (t * 6.0).sin();
        }
        (1, Acts::GRAINS) => {
            p.tall = 0.9 + 0.012 * (t * 23.0).sin();
            p.open = p.open.min(0.42);
            p.gaze = [0.3 * (t * 1.1).sin(), 0.5];
            p.brow = 0.6;
            p.lean = 1.6 * (t * 1.6).sin();
        }
        (1, Acts::MIX) => {
            p.lean = 4.0 * (t * 3.4).sin();
            p.gaze = [0.4 * (t * 3.4).sin(), 0.85];
            p.tall = 1.0 + 0.03 * (t * 6.8).sin();
            p.smile = ease((t.rem_euclid(4.0) - 3.0) / 0.2) * ease((3.9 - t.rem_euclid(4.0)) / 0.2);
        }
        (1, Acts::TOUCH) => {
            let (spot, hard, look) = press(t);
            p.gaze = [(look[0] - 24.0) / 7.0, 0.9];
            p.tall = 1.0 - 0.07 * hard;
            p.smile = ease((hard - 0.55) / 0.3);
            p.lean = (24.0 - spot[0]) * 0.25 * hard;
        }
        (1, _) => {
            // Shaken, then pressed, then let go.
            let now = t.rem_euclid(2.6);
            let shaken = ease(now / 0.2) * ease((1.35 - now) / 0.25);
            let pressed = ease((now - 1.4) / 0.3) * ease((2.02 - now) / 0.06);
            p.at[0] = 1.5 * shaken * (t * 34.0).sin();
            p.wobble = 2.8 * shaken + 2.0 * ring(now - 2.02);
            p.tall = 1.0 - 0.24 * pressed + 0.2 * ring(now - 2.02) * if now > 2.02 { 1.0 } else { 0.0 };
            p.gaze = [0.35 * (t * 34.0).cos() * shaken, 0.25 * pressed];
            p.open = p.open.min(1.0 - 0.75 * pressed) + 0.15 * shaken;
        }
        (2, _) => {
            let l = lens(act, t);
            p.gaze = [(l[0] - 24.2) / 9.0, ((l[1] - 19.0) / 9.0).min(0.95)];
            p.lean = (l[0] - 24.2) * if act == Acts::USUAL { 0.42 } else { 0.2 };
            p.at[1] = -0.8 * (t * 3.8).sin().abs();
        }
        // It leans towards the person, and nods along.
        (LEARN, Acts::LISTEN) => {
            p.lean = 2.6 + 0.6 * (t * 1.3).sin();
            p.gaze = [0.35, 0.85];
            p.tall = 1.02 - 0.035 * (t * 3.1).sin().max(0.0);
        }
        // It has it: up it hops, and explains with its whole body.
        (LEARN, Acts::TELL) => {
            p.gaze = [0.6 * (t * 2.4).sin(), 0.1 * (t * 4.8).sin()];
            p.lean = 5.0 * (t * 2.4).sin() * ease((t - 0.7) / 0.3);
            p.tall = 1.0 + 0.05 * (t * 7.2).sin() - 0.14 * bump(t / 0.2) + 0.1 * bump((t - 0.2) / 0.5) - 0.14 * ring(t - 0.7);
            p.at[1] = -11.0 * bump((t - 0.2) / 0.5);
            p.smile = 1.0;
        }
        // It bends down to its answer, then checks that you saw it.
        (LEARN, Acts::SHOW) => {
            let now = t.rem_euclid(3.2);
            let up = ease(now / 0.3) * ease((2.0 - now) / 0.3);
            p.gaze = [0.5 * up, 1.1 * up];
            p.lean = 5.0 * up;
            p.tall = 1.0 - 0.08 * up;
            p.at[1] = -5.0 * bump((now - 0.25) / 0.4);
            p.smile = ease((now - 2.2) / 0.2) * ease((3.1 - now) / 0.2);
        }
        // Its head to one side, it waits for your answer.
        (LEARN, Acts::ASK) => {
            let k = ease(t / 0.35);
            p.lean = 5.0 * k + 0.6 * (t * 1.4).sin();
            p.gaze = [0.1, -0.25 * k];
            p.brow = 0.5 * k;
            p.at[1] = -4.0 * bump((t.rem_euclid(4.2) - 3.4) / 0.3);
        }
        // It reads line by line, and looks up to think it over.
        (LEARN, _) => {
            let now = t.rem_euclid(7.6);
            let line = now.rem_euclid(1.1);
            let (reads, thinks) = (ease(now / 0.3) * ease((4.4 - now) / 0.3), ease((now - 4.4) / 0.3) * ease((7.6 - now) / 0.3));
            let over = if line < 0.86 { line / 0.86 } else { 1.0 - ease((line - 0.86) / 0.24) };
            let round = ((now - 4.4) * 1.9).sin();
            p.gaze = [reads * (1.5 * over - 0.75) + 0.8 * thinks * round, 0.8 * reads - 0.95 * thinks];
            p.lean = 1.6 * reads * (2.0 * over - 1.0) + 4.0 * thinks * round;
            p.tall = 1.0 - 0.03 * reads + 0.05 * thinks;
            p.brow = 0.35 * thinks;
        }
        _ => {
            let (raised, hit) = hammer(t);
            p.brow = -1.0;
            p.gaze = [0.8, 0.55 - 0.7 * raised];
            p.lean = 3.2 - 5.5 * raised;
            p.at[0] = -4.0;
            p.tall = 1.0 + 0.05 * raised - 0.09 * ring(hit);
            p.open = p.open.min(0.72);
        }
    }
    rest.mix(p, out)
}
/// How strong the current is right now: a flash every so often.
fn spark(t: f32) -> f32 {
    let now = t.rem_euclid(1.3) - 0.5;
    if now < 0.0 { 0.0 } else { ease(now / 0.05) * ease((0.42 - now) / 0.2) }
}

fn pose(one: usize, mood: Mood, t: f32, since: f32) -> Pose {
    let who = one as u32;
    match mood {
        // It was asleep before: it wakes with a start.
        Mood::Idle if one == LEARN => {
            let p = idle(who, t);
            Pose { at: [p.at[0], p.at[1] - 9.0 * bump((since - 0.1) / 0.4)], tall: p.tall - 0.16 * bump(since / 0.14) - 0.16 * ring(since - 0.5), ..p }
        }
        Mood::Idle => idle(who, t),
        Mood::Work(acts) => work(one, acts, since),
        Mood::Done => {
            // A cheerful backflip, then bouncy joyful hops and sway.
            let air = ((since - 0.16) / 0.6).clamp(0.0, 1.0);
            let hop_now = (t + who as f32 * 1.4).rem_euclid(4.0);
            let hop = (bump(hop_now / 0.34) + 0.45 * bump((hop_now - 0.38) / 0.24)) * ease((since - 2.2) / 0.8);
            Pose {
                at: [0.0, -10.5 * bump(air) - 4.8 * hop], turn: if air < 1.0 { -TAU * ease(air) } else { 0.0 },
                tall: 1.0 - 0.2 * bump(since / 0.18) + 0.11 * bump(air) - 0.2 * ring(since - 0.76) + 0.05 * hop + 0.026 * (t * 2.4 + who as f32).sin(),
                lean: 2.5 * (t * 2.0 + who as f32).sin() * ease(since - 1.0), smile: ease(since / 0.15), ..REST
            }
        }
        Mood::Oops => {
            let no = (since * 21.0).sin() * (-2.6 * since).exp();
            let low = ease((since - 0.35) / 0.4);
            Pose { lean: 9.0 * no, gaze: [no, 0.75 * low], tall: 1.0 - 0.09 * low + 0.018 * (t * 1.9).sin(), brow: ease(since / 0.2), open: blink(who, t) * (1.0 - 0.25 * low), ..REST }
        }
        Mood::Asleep => Pose { tall: 0.93 + 0.036 * (t * TAU / 4.2 + who as f32).sin(), lean: 1.5 + 0.4 * (t * TAU / 4.2).cos(), open: 0.0, zzz: 1.0, ..REST },
        Mood::Seek => {
            let turn = (since * 2.3 + who as f32 * 1.3).sin();
            let bob = (since * 4.6 + who as f32 * 2.6).sin().max(0.0);
            Pose { gaze: [turn * 1.1, -0.3], lean: turn * 5.4, at: [0.0, -3.0 * bob], tall: 1.0 + 0.045 * bob, open: blink(who, t) * 1.1, ..REST }
        }
    }
}

/// Draws in the units of one worker, wherever and however large it is.
struct Brush {
    shape: Shape,
    from: P,
    scale: f32,
    seen: f32,
    /// How far from the middle anything was drawn.
    #[cfg(test)]
    reach: f32,
}
impl Brush {
    fn to(&self, p: P) -> P {
        [self.from[0] + p[0] * self.scale, self.from[1] + p[1] * self.scale]
    }
    fn draw(&mut self, f: impl FnOnce(Shape) -> Shape) {
        self.shape = f(std::mem::take(&mut self.shape));
    }
    fn fill(&mut self, points: &[P], color: Color) {
        #[cfg(test)]
        for p in points { if color.a > 0.0 { self.reach = self.reach.max((p[0] - 24.0).hypot(p[1] - 24.0)); } }
        let (points, color) = (points.iter().map(|p| self.to(*p)).collect::<Vec<_>>(), color.alpha(color.a * self.seen));
        self.draw(|s| s.fill(points, color));
    }
    fn line(&mut self, points: &[P], width: f32, color: Color) {
        #[cfg(test)]
        for p in points { if color.a > 0.0 { self.reach = self.reach.max((p[0] - 24.0).hypot(p[1] - 24.0) + width / 2.0); } }
        let (points, color, width) = (points.iter().map(|p| self.to(*p)).collect::<Vec<_>>(), color.alpha(color.a * self.seen), width * self.scale);
        self.draw(|s| s.stroke_with(points, false, width, LineCap::Round, color));
    }
    fn oval(&mut self, c: P, rx: f32, ry: f32, color: Color) {
        self.fill(&oval(c, rx, ry), color);
    }
}
fn oval(c: P, rx: f32, ry: f32) -> [P; 32] {
    std::array::from_fn(|i| { let a = i as f32 * TAU / 32.0; [c[0] + rx * a.cos(), c[1] + ry * a.sin()] })
}
fn arc(c: P, r: f32, from: f32, to: f32) -> [P; 13] {
    std::array::from_fn(|i| { let a = from + (to - from) * i as f32 / 12.0; [c[0] + r * a.cos(), c[1] + r * a.sin()] })
}

/// The body at rest, the same for all of them: 168 dense cubic-Bezier points so every silhouette renders SVG-smooth with zero ridges.
static BODY: LazyLock<Vec<P>> = LazyLock::new(|| {
    const SEG: usize = 28;
    // The right half: three smooth curves from the top down to the floor.
    let curves: [[P; 3]; 3] = [[[33.6, 4.0], [38.4, 11.0], [39.4, 19.6]], [[40.0, 24.6], [44.0, 28.2], [44.0, 34.2]], [[44.0, 41.6], [36.0, 44.0], [24.0, 44.0]]];
    let (mut at, mut out) = ([24.0, 4.0], Vec::with_capacity(SEG * 6));
    for [b, c, d] in curves {
        for i in 1..=SEG {
            let (t, u) = (i as f32 / SEG as f32, 1.0 - i as f32 / SEG as f32);
            out.push([0, 1].map(|k| u * u * u * at[k] + 3.0 * u * u * t * b[k] + 3.0 * u * t * t * c[k] + t * t * t * d[k]));
        }
        at = d;
    }
    for i in (0..(SEG * 3 - 1)).rev() { let [x, y] = out[i]; out.push([48.0 - x, y]); }
    out.push([24.0, 4.0]);
    out
});

/// Where a point of the resting body is in this pose.
fn bend(p: P, pose: &Pose, t: f32) -> P {
    let up = (44.0 - p[1]) / 40.0;
    let x = 24.0 + (p[0] - 24.0) / pose.tall.max(0.3).sqrt() + pose.lean * up * up + pose.wobble * (up * 4.5 - t * 19.0).sin() * up;
    let y = 44.0 - (44.0 - p[1]) * pose.tall;
    let (sin, cos) = pose.turn.sin_cos();
    [24.0 + (x - 24.0) * cos - (y - 26.0) * sin + pose.at[0], 26.0 + (x - 24.0) * sin + (y - 26.0) * cos + pose.at[1]]
}

const RINGS: usize = 36;
fn body(b: &mut Brush, color: Color, pose: &Pose, t: f32) {
    let points: Vec<P> = BODY.iter().map(|p| bend(*p, pose, t)).collect();
    // Smooth SVG-grade radial shading using full-resolution outer rings so no polygonal chord cuts inside the bright silhouette edge.
    let lit = bend([17.0, 11.0], pose, t);
    let edge = color.mix(GROUND, 0.42);
    // Feathered anti-aliased outer edge strokes eliminate 1x raster stair-stepping on Rune's Shape canvas.
    let mut closed = points.clone();
    if let Some(first) = points.first() { closed.push(*first); }
    b.line(&closed, 1.35, edge.alpha(0.36));
    b.fill(&points, edge);
    for i in (0..RINGS).rev() {
        let far = (i as f32 + 0.5) / RINGS as f32 * 0.94;
        let shade = if far < 0.45 { color.mix(WHITE, 0.36 * (1.0 - far / 0.45)) } else { color.mix(GROUND, 0.46 * (far - 0.45) / 0.55) };
        let reach = 42.0 * 0.94 * (i + 1) as f32 / RINGS as f32;
        let step = if i >= RINGS / 2 { 1 } else { 2 };
        let ring: Vec<P> = points.iter().step_by(step).map(|p| {
            let d = [p[0] - lit[0], p[1] - lit[1]];
            let k = (reach / d[0].hypot(d[1])).min(1.0);
            [lit[0] + d[0] * k, lit[1] + d[1] * k]
        }).collect();
        b.fill(&ring, shade);
    }
    b.line(&closed, 0.75, color.mix(GROUND, 0.28).alpha(0.55));
}

fn face(b: &mut Brush, pose: &Pose, t: f32) {
    let on = |p: P| bend(p, pose, t);
    // The eyes lie on a round head: near its edge they come closer together and get narrower.
    let [gx, gy] = pose.gaze;
    let middle = [24.25 + gx * 4.2, 19.5 + gy * 3.2];
    for side in [-1.0f32, 1.0] {
        let turned = (1.0 - 0.22 * (gx * side).max(0.0)).max(0.5);
        let c = [middle[0] + side * 5.25 * (1.0 - 0.1 * gx.abs()), middle[1]];
        let open = pose.open * if side > 0.0 { 1.0 - pose.wink } else { 1.0 };
        let smile = pose.smile.max(if side > 0.0 { pose.wink } else { 0.0 });
        let curve = |deep: f32| [-1.0f32, -0.6, -0.25, 0.0, 0.25, 0.6, 1.0].map(|x| on([c[0] + 3.3 * turned * x, c[1] + 1.4 - deep * (1.0 - x * x)]));
        if smile > 0.5 {
            b.line(&curve(3.6 * (smile * 2.0 - 1.0)), 2.3, GROUND);
            // Soft rosy blush tucked under happy smiling eyes.
            let blush = on([c[0] + side * 1.4 * turned, c[1] + 4.2]);
            b.oval(blush, 2.1 * turned, 1.15, FAIL.mix(WHITE, 0.25).alpha(0.32 * ease((smile - 0.5) / 0.35)));
        } else if open < 0.12 {
            b.line(&curve(-1.8 * pose.zzz), 2.0, GROUND);
        } else {
            let (rx, ry) = (2.6 * turned, 3.8 * open * (1.0 - smile));
            let at = on(c);
            b.oval(at, rx, ry, GROUND);
            if open > 0.5 { b.oval([at[0] + 0.9 * turned, at[1] - 1.5 * open], 0.9, 0.9, WHITE); }
        }
        if pose.brow.abs() > 0.05 {
            let tilt = pose.brow * side * 1.5;
            let y = c[1] - 5.6;
            b.line(&[on([c[0] - 2.7, y - tilt]), on([c[0] + 2.7, y + tilt])], 1.7, GROUND.alpha(pose.brow.abs().min(1.0)));
        }
    }
}
/// One pair of glasses: two lenses in one frame, a bridge, and handles that run back to the ears. `worn` 0: in the air above it, folded.
fn glasses(b: &mut Brush, pose: &Pose, t: f32, worn: f32) {
    if worn <= 0.01 { return; }
    let [gx, gy] = pose.gaze;
    let (lands, folds, seen) = (ease(worn / 0.8), ease((worn - 0.35) / 0.5), ease(worn / 0.25));
    let (up, tilt) = (26.0 * (1.0 - lands), -0.5 * (1.0 - lands) + 0.13 * bump((worn - 0.7) / 0.3));
    let mid = [24.25 + gx * 4.2, 19.3 + gy * 3.2 + slipped(pose, t) * folds];
    let on = |x: f32, y: f32| bend([mid[0] + x * tilt.cos() - y * tilt.sin(), mid[1] - up + x * tilt.sin() + y * tilt.cos()], pose, t);
    for side in [-1.0f32, 1.0] {
        // The far side of a turned head is seen at a slant.
        let w = 5.1 * (1.0 - 0.16 * (gx * side).max(0.0)).max(0.6);
        let x = side * (0.9 + w);
        let round = |v: f32| v.signum() * v.abs().powf(0.72);
        let rim: Vec<P> = (0..=40).map(|i| { let (sin, cos) = (i as f32 * TAU / 40.0).sin_cos(); on(x + w * round(cos), 5.0 * round(sin) - if sin > 0.0 { 0.35 * cos.abs() } else { 0.0 }) }).collect();
        b.fill(&rim, WHITE.alpha(0.3 * seen));
        b.line(&rim, 1.35, dark().alpha(seen));
        // The brow of the frame is its strongest part.
        b.line(&[on(x - side * w * 0.95, -4.5), on(x + side * w * 0.55, -5.0), on(x + side * (w + 0.5), -3.9)], 2.3, dark().alpha(seen));
        // The handle: tucked neatly along the white temple contour so it never juts awkwardly into the dark background.
        let (hinge, ear) = (x + side * (w + 0.3), side * 14.1 - gx * 3.6);
        let reach = |k: f32, y: f32| on(hinge + (ear - hinge) * k * folds, y);
        b.line(&[reach(0.0, -3.5), reach(0.6, -3.2), reach(1.0, -2.5)], 1.65, dark().alpha(seen));
        b.line(&[reach(1.0, -2.5), reach(1.02, -0.8), reach(0.96, 1.0)], 1.75, dark().alpha(seen * folds));
        // Light runs over the lenses now and then.
        let shine = (t.rem_euclid(6.0) - 4.6 - 0.12 * side) / 0.6;
        let s = x - 4.0 + 8.0 * shine.clamp(0.0, 1.0);
        b.line(&[on(s + 1.3, -2.8), on(s - 1.3, 2.8)], 1.6, WHITE.alpha(0.9 * bump(shine) * seen));
        b.line(&[on(x - w * 0.55, -1.4), on(x - w * 0.2, -3.0)], 1.0, WHITE.alpha(0.55 * seen));
    }
    b.line(&[on(-1.3, -1.6), on(-0.6, -2.5), on(0.6, -2.5), on(1.3, -1.6)], 1.7, dark().alpha(seen));
}
fn dark() -> Color { GROUND.mix(CHALK, 0.03) }
/// How far the glasses have slid down its face. They creep, and are pushed up again; asleep they hang low.
fn slipped(pose: &Pose, t: f32) -> f32 {
    let now = t.rem_euclid(11.0);
    (2.4 * ease((now - 3.0) / 5.0) * ease((9.0 - now) / 0.18)).max(3.0 * pose.zzz)
}

/// What it works with. `t` counts from the start of the work.
fn tool(b: &mut Brush, who: usize, acts: Acts, pose: &Pose, t: f32) {
    let k = pose.tool;
    if k < 0.02 || who == LEARN { return; } // that one has nothing but its glasses
    let (act, t, _) = acts.now(t);
    let color = tint(who);
    let on = |p: P| bend(p, pose, t);
    match (who, act) {
        (0, _) => {
            let now = t.rem_euclid(DRAWN);
            let (line, tip) = drawing(act, t);
            let line: Vec<P> = line.into_iter().map(on).collect();
            b.line(&line, 1.5, WHITE.alpha(0.95 * k * ease((DRAWN - now) / 0.18)));
            let tip = on(tip);
            let far = |d: f32| [tip[0] + d * 0.62 * k, tip[1] - d * 0.78 * k];
            b.line(&[far(3.4), far(16.0)], 4.2, WARN);
            b.line(&[far(16.0), far(18.2)], 4.2, FAIL);
            b.line(&[far(1.0), far(3.2)], 2.0, INK);
        }
        (1, Acts::HEAT) => {
            for (i, x) in [12.0f32, 24.0, 36.0].into_iter().enumerate() {
                let own = i as f32 * 1.9;
                let high = k * (9.5 + 2.6 * (t * 11.0 + own).sin() + if i == 1 { 2.5 } else { 0.0 });
                let sway = 1.3 * (t * 7.0 + own).sin();
                let flame = |w: f32, h: f32| [[x - w, 47.0], [x - w * 1.05, 47.0 - h * 0.32], [x - w * 0.45 + sway * 0.4, 47.0 - h * 0.62], [x + sway, 47.0 - h], [x + w * 0.55 + sway * 0.4, 47.0 - h * 0.55], [x + w * 1.05, 47.0 - h * 0.28], [x + w, 47.0]];
                b.fill(&flame(4.6 * k, high), FLAME);
                b.fill(&flame(2.3 * k, high * 0.55), GLOW);
            }
            // A drop of sweat runs down.
            let down = (t * 0.7).fract();
            let c = on([37.5 + 2.0 * down, 9.0 + 15.0 * down]);
            let drop = DESIGN.mix(WHITE, 0.45).alpha(k * bump(down).sqrt());
            b.oval(c, 1.7, 2.1, drop);
            b.fill(&[[c[0] - 1.4, c[1] - 0.9], [c[0], c[1] - 4.4], [c[0] + 1.4, c[1] - 0.9]], drop);
        }
        (1, Acts::FLOW) => {
            // Crisp aerodynamic wind-tunnel animation: two graceful spiral-curl wind ribbons sweeping above the crown
            // (completely clear of the face and bottom silhouette) + spinning 4-blade pinwheel anemometer on the right flank.
            let breeze = DESIGN.mix(WHITE, 0.55);
            for (n, (base_y, curl_dir, len, speed, x_off)) in [(1.5f32, -1.0f32, 18.0f32, 0.55f32, 4.0f32), (6.5, -1.0, 12.0, 0.72, 1.0)].into_iter().enumerate() {
                let phase = (t * speed + n as f32 * 0.48).fract();
                let seen = k * bump(phase).sqrt();
                if seen < 0.02 { continue; }
                let x0 = x_off + phase * (20.0 - n as f32 * 4.0);
                let mut ribbon: Vec<P> = Vec::with_capacity(22);
                for i in 0..=11 {
                    let u = i as f32 / 11.0;
                    let x = x0 + u * len;
                    let y = base_y + 0.9 * (u * PI * 1.4 - t * 4.0 + n as f32).sin();
                    ribbon.push([x, y]);
                }
                let tip = *ribbon.last().unwrap();
                let r0 = 2.4 - 0.35 * n as f32;
                let center = [tip[0], tip[1] + curl_dir * r0];
                for j in 1..=10 {
                    let u = j as f32 / 10.0;
                    let a = -curl_dir * (PI / 2.0) + curl_dir * u * PI * 1.55;
                    let r = r0 * (1.0 - 0.55 * u);
                    ribbon.push([center[0] + r * a.cos(), center[1] + r * a.sin()]);
                }
                b.line(&ribbon, 1.55, breeze.alpha(0.88 * seen));
            }
            // Three gentle drifting air motes sweeping overhead.
            for i in 0..3u32 {
                let p = (t * 0.8 + chance(i, 91)).fract();
                let x = 5.0 + p * 35.0;
                let y = -1.5 + i as f32 * 2.8 + 1.0 * (p * TAU + i as f32).sin();
                b.oval([x, y], 0.85 * k, 0.85 * k, WHITE.alpha(0.68 * k * bump(p)));
            }
            // Crisp spinning 4-blade aerodynamic pinwheel held beside the right flank (clear of the face).
            let base = on([38.0, 42.0]);
            let hub = on([40.0, 27.5]);
            b.line(&[base, hub], 1.65 * k, INK_2.alpha(0.92 * k));
            let spin = t * 5.8 + 0.55 * (t * 2.4).sin();
            for j in 0..4 {
                let a = spin + j as f32 * (PI / 2.0);
                let (sa, ca) = a.sin_cos();
                let (px, py) = (-sa, ca);
                let r = 6.4 * k;
                let vane = [
                    hub,
                    [hub[0] + ca * r * 0.42 + px * r * 0.36, hub[1] + sa * r * 0.42 + py * r * 0.36],
                    [hub[0] + ca * r + px * r * 0.16, hub[1] + sa * r + py * r * 0.16],
                    [hub[0] + ca * r * 0.55 - px * r * 0.12, hub[1] + sa * r * 0.55 - py * r * 0.12],
                ];
                let shade = if j % 2 == 0 { breeze } else { INK };
                b.fill(&vane, shade.alpha(0.96 * k));
            }
            b.oval(hub, 1.55 * k, 1.55 * k, COPPER.alpha(k));
        }
        (1, Acts::SOUND) => {
            for n in 0..2 {
                let out = (t * 0.95 + n as f32 * 0.5).fract();
                let tint = color.mix(WHITE, 0.3).alpha(k * bump(out).sqrt());
                b.line(&arc([24.0, 22.0], 19.0 + 11.0 * out, -0.5, 0.5), 1.9, tint);
                b.line(&arc([24.0, 22.0], 19.0 + 11.0 * out, PI - 0.5, PI + 0.5), 1.9, tint);
            }
            let band: Vec<P> = (0..=12).map(|i| { let a = PI * i as f32 / 12.0; on([24.0 + 16.0 * a.cos(), 19.0 - (17.6 + 6.0 * (1.0 - k)) * a.sin()]) }).collect();
            b.line(&band, 2.6 * k, INK);
            for x in [8.4, 39.6] { b.oval(on([x, 20.0]), 3.3 * k, 5.4 * k, INK_2); }
        }
        (1, Acts::ELECTRIC) => {
            let hit = spark(t);
            b.fill(&[[18.0, 30.0], [30.0, 30.0], [30.0, 40.0], [18.0, 40.0]].map(on), GROUND.mix(color, 0.12).alpha(k));
            for y in [32.0, 35.0, 38.0] { for x in [16.0, 30.6] { b.line(&[on([x, y]), on([x + 1.4, y])], 1.4, INK_2.alpha(k)); } }
            b.oval(on([24.0, 35.0]), 1.7 + 0.8 * hit, 1.7 + 0.8 * hit, WARN.mix(WHITE, 0.6 * hit).alpha(k * (0.35 + 0.65 * hit)));
            for side in [-1.0f32, 1.0] {
                let bolt = [[17.5, 4.0], [21.0, 0.5], [20.0, -1.0], [25.0, -6.5]].map(|p: P| [24.0 + side * p[0], p[1] + 10.0]);
                b.line(&bolt, 2.2, WARN.mix(WHITE, 0.4).alpha(k * hit));
            }
        }
        (1, Acts::MOTION) => {
            // A pair of wheels that drive each other.
            let mut wheel = |c: P, r: f32, teeth: usize, a: f32, tint: Color| {
                let rim: Vec<P> = (0..teeth * 4).map(|i| { let (sin, cos) = (a + i as f32 * TAU / (teeth * 4) as f32).sin_cos(); let far = r * if i % 4 < 2 { 1.2 } else { 0.88 }; on([c[0] + far * cos, c[1] + far * sin]) }).collect();
                b.fill(&rim, tint.alpha(k));
                b.oval(on(c), r * 0.34, r * 0.34, GROUND.mix(color, 0.25).alpha(k));
            };
            wheel([18.4, 35.4], 5.8 * k, 9, t * 2.2, INK);
            wheel([28.9, 32.2], 4.3 * k, 7, 0.35 - t * 2.2 * 9.0 / 7.0, DESIGN.mix(WHITE, 0.35));
        }
        (1, Acts::MAGNET) => {
            let pull = 0.5 + 0.5 * (t * 2.4).sin();
            let y = -0.8 - 3.0 * (1.0 - k) + 0.6 * (t * 2.4).sin();
            let shoe: Vec<P> = [[18.8, y + 3.4]].into_iter().chain(arc([24.0, y], 5.2, PI, TAU)).chain([[29.2, y + 3.4]]).collect();
            b.line(&shoe, 3.6, FAIL.alpha(k));
            for x in [18.8, 29.2] { b.line(&[[x, y + 3.4], [x, y + 4.6]], 3.6, INK.alpha(k)); }
            for i in 0..7u32 { // filings leap up to it
                let up = (t * 0.9 + chance(i, 71)).fract();
                let from = 4.0 + 40.0 * chance(i, 72);
                let at = [from + (if i % 2 == 1 { 18.8 } else { 29.2 } - from) * up * up, 18.0 + (y - 11.0) * up * up];
                b.line(&[[at[0] - 0.9, at[1] + 1.1], [at[0] + 0.9, at[1] - 1.1]], 1.5, INK_2.alpha(k * bump(up).sqrt() * (0.4 + 0.6 * pull)));
            }
        }
        (1, Acts::RADIO) => {
            let foot = on([24.0, 4.5]);
            let top = [foot[0] + pose.lean * 0.25, foot[1] - 6.5 * k];
            b.line(&[foot, top], 1.8, INK_2.alpha(k));
            b.oval(top, 2.1 * k, 2.1 * k, FAIL);
            for n in 0..3 {
                let out = (t * 0.8 + n as f32 / 3.0).fract();
                let tint = AUDIT.mix(WHITE, 0.35).alpha(k * bump(out).sqrt());
                b.line(&arc(top, 4.0 + 9.0 * out, -0.6, 0.6), 1.7, tint);
                b.line(&arc(top, 4.0 + 9.0 * out, PI - 0.6, PI + 0.6), 1.7, tint);
            }
        }
        (1, Acts::GRAINS) => {
            // Sand runs over it, and piles up at its feet.
            b.fill(&[[1.0, 46.0], [9.0, 43.6 - k], [24.0, 42.6 - 1.6 * k], [39.0, 43.6 - k], [47.0, 46.0]], SAND[0].alpha(k));
            for i in 0..26u32 {
                let (down, side, off) = ((t * 0.75 + chance(i, 81)).fract(), if i % 2 == 1 { 1.0 } else { -1.0 }, chance(i, 82));
                let c = if down < 0.4 { [24.0 + (off - 0.5) * 7.0, -7.5 + (13.5 + off) * (down / 0.4).powi(2)] } else {
                    let s = (down - 0.4) / 0.6;
                    let q = on([24.0 + side * (3.0 + 17.0 * s.sqrt()), 3.5 + 39.0 * s.powf(1.6)]);
                    [q[0] + side * (0.8 + 2.0 * off), q[1]]
                };
                b.oval(c, 1.15, 1.15, SAND[(off > 0.5) as usize].alpha(k * ease(down / 0.06) * ease((1.0 - down) / 0.08)));
            }
        }
        (1, Acts::MIX) => {
            let (slosh, tint) = (1.3 * (t * 3.4 + 1.0).sin(), PASS.mix(AUDIT, 0.5 + 0.5 * (t * 0.8).sin()));
            let flask = [[21.4, 26.0], [21.4, 30.4], [15.0, 40.4], [16.4, 42.0], [31.6, 42.0], [33.0, 40.4], [26.6, 30.4], [26.6, 26.0]].map(on);
            b.fill(&flask, WHITE.alpha(0.25 * k));
            b.fill(&[[18.2 - slosh * 0.3, 35.6 + slosh], [15.0, 40.4], [16.4, 42.0], [31.6, 42.0], [33.0, 40.4], [29.8 - slosh * 0.3, 35.6 - slosh]].map(on), tint.alpha(k));
            b.line(&flask, 1.4, INK.alpha(k));
            b.line(&[on([20.2, 26.0]), on([27.8, 26.0])], 1.9, INK.alpha(k));
            for i in 0..5 {
                let up = (t * 0.7 + i as f32 * 0.21).fract();
                let x = 24.0 + 2.2 * (up * 9.0 + i as f32 * 2.0).sin() + (i as f32 - 2.0) * 1.6 * (1.0 - ease(up * 3.0));
                b.oval(on([x, 40.0 - 26.0 * up]), 0.8 + 0.9 * up, 0.8 + 0.9 * up, tint.mix(WHITE, 0.45).alpha(0.9 * k * bump(up).sqrt()));
            }
        }
        (1, Acts::TOUCH) => {
            let (spot, hard, _) = press(t);
            b.fill(&[[15.8, 28.6], [32.2, 28.6], [32.2, 39.0], [15.8, 39.0]].map(on), GROUND.mix(color, 0.1).alpha(k));
            for x in [19.0f32, 24.0, 29.0] { for y in [31.5f32, 36.0] {
                let near = hard * (-((x - spot[0]) / 4.0).powi(2) - ((y - spot[1]) / 4.0).powi(2)).exp();
                b.fill(&[[x - 1.9, y - 1.6], [x + 1.9, y - 1.6], [x + 1.9, y + 1.6], [x - 1.9, y + 1.6]].map(on), GROUND.mix(color, 0.45).mix(PASS, near).alpha(k));
            } }
            let (tip, far) = (on(spot), 4.0 * (1.0 - hard) + 3.0 * (1.0 - k));
            b.line(&[[tip[0] + 1.6 + far, tip[1] + 1.8 + far * 0.6], [tip[0] + 9.5 + far, tip[1] + 7.4 + far * 0.6]], 5.2, INK.alpha(k)); // the finger
        }
        (1, _) => {
            // What is measured runs over the belly, and the shaking goes out into the air.
            let now = t.rem_euclid(2.6);
            let strong = ease(now / 0.2) * ease((1.35 - now) / 0.25);
            let trace: [P; 15] = std::array::from_fn(|i| { let x = i as f32 / 14.0; on([14.0 + 20.0 * x, 34.5 + (1.2 + 3.4 * strong) * (x * 13.0 - t * 11.0).sin() * (x * PI).sin()]) });
            b.line(&trace, 1.8, WHITE.alpha(0.95 * k));
            for n in 0..2 {
                let out = (t * 1.6 + n as f32 * 0.5).fract();
                let tint = color.mix(WHITE, 0.25).alpha(strong * k * (1.0 - out));
                b.line(&arc([24.0, 27.0], 22.0 + 10.0 * out, -0.42, 0.42), 1.9, tint);
                b.line(&arc([24.0, 27.0], 22.0 + 10.0 * out, PI - 0.42, PI + 0.42), 1.9, tint);
            }
            let pressed = ease((now - 1.3) / 0.3) * ease((2.2 - now) / 0.12);
            if pressed > 0.02 {
                let y = on([24.0, 4.0])[1] - 2.4 - 6.0 * (1.0 - pressed);
                b.line(&[[13.0, y], [35.0, y]], 3.0, INK.alpha(pressed * k));
            }
        }
        (2, _) => {
            let looks = act != Acts::USUAL;
            let (c, r) = (lens(act, t), if looks { 7.4 } else { 8.6 } * k);
            let part: Vec<P> = if looks { sketch(act).into_iter().map(on).collect() } else { vec![] };
            if looks { b.line(&part, 1.3, WHITE.alpha(0.9 * k)); }
            b.line(&[[c[0] + r * 0.72, c[1] + r * 0.72], [c[0] + r * 1.55, c[1] + r * 1.55]], 3.6, INK_2);
            b.oval(c, r, r, color.mix(WHITE, 0.5));
            if looks { // the part, larger
                let near: Vec<P> = part.iter().map(|p| [c[0] + (p[0] - c[0]) * 1.6, c[1] + (p[1] - c[1]) * 1.6]).collect();
                for piece in within(&near, c, r - 0.8) { b.line(&piece, 2.1, GROUND.alpha(k)); }
            } else {
                for side in [-1.0f32, 1.0] {
                    let eye = on([24.25 + pose.gaze[0] * 4.2 + side * 5.0, 19.5 + pose.gaze[1] * 3.2]);
                    let d = [(eye[0] - c[0]) * 1.25, (eye[1] - c[1]) * 1.25];
                    let fits = (1.0 - (d[0].hypot(d[1]) / r).powi(3)).clamp(0.0, 1.0);
                    if fits > 0.15 {
                        let at = [c[0] + d[0] * 0.8, c[1] + d[1] * 0.8];
                        b.oval(at, 3.9 * fits, 5.6 * fits * pose.open.max(0.12), GROUND);
                        b.oval([at[0] + 1.3 * fits, at[1] - 2.1 * fits], 1.4 * fits, 1.4 * fits, WHITE);
                    }
                }
            }
            let ring: Vec<P> = arc(c, r, 0.0, PI).into_iter().chain(arc(c, r, PI, TAU)).collect();
            b.line(&ring, 2.2, INK);
            b.line(&arc(c, r * 0.68, -2.6, -1.9), 1.4, WHITE.alpha(0.9));
        }
        _ => {
            let (raised, hit) = hammer(t);
            // The part that has to stand it.
            let give = 1.0 - 0.22 * ring(hit);
            if act == Acts::USUAL {
                block(b, [44.5, 44.0 - 5.0 * give * k], 5.6 * k, give, 0.0, INK_2);
            } else { // what is tested, on a plate
                let at = |x: f32, y: f32| [44.5 + x * k, 45.5 - (5.8 - y) * give * k];
                b.fill(&[at(-5.0, -5.8), at(5.0, -5.8), at(5.8, -5.0), at(5.8, 5.0), at(5.0, 5.8), at(-5.0, 5.8), at(-5.8, 5.0), at(-5.8, -5.0)], INK_2);
                let part: Vec<P> = sketch(act).into_iter().map(|p| at((p[0] - 24.0) * 0.52, (p[1] - 34.4) * 0.52)).collect();
                b.line(&part, 1.2, GROUND.alpha(k));
            }
            let hand = [34.0 + pose.lean * 0.3, 27.0];
            let a = -0.12 - 1.5 * raised;
            let end = [hand[0] + 11.5 * k * a.cos(), hand[1] + 11.5 * k * a.sin()];
            b.line(&[hand, end], 2.6, WARN.mix(GROUND, 0.25));
            let (hx, hy) = (-a.sin() * 5.0 * k, a.cos() * 5.0 * k);
            b.line(&[[end[0] - hx, end[1] - hy], [end[0] + hx * 0.7, end[1] + hy * 0.7]], 5.4 * k, INK);
            if (0.0..0.22).contains(&hit) {
                let out = hit / 0.22;
                for i in 0..5 {
                    let a = -PI * (0.1 + 0.2 * i as f32);
                    let ray = |d: f32| [45.0 + d * a.cos(), 32.0 + d * a.sin()];
                    b.line(&[ray(4.0 + 2.0 * out), ray(6.0 + 4.0 * out)], 1.6, color.mix(WHITE, 0.4).alpha(1.0 - out));
                }
            }
        }
    }
}

/// The part they all work on: a small block, `turned` around while it flies.
fn block(b: &mut Brush, c: P, r: f32, tall: f32, turned: f32, color: Color) {
    let at = |i: usize| { let a = i as f32 * PI / 3.0 - PI / 2.0 + turned; [c[0] + r * a.cos(), c[1] + r * a.sin() * tall] };
    b.fill(&[at(5), at(0), at(1), c], color.mix(WHITE, 0.35));
    b.fill(&[at(1), at(2), at(3), c], color);
    b.fill(&[at(3), at(4), at(5), c], color.mix(GROUND, 0.4));
}

fn extras(b: &mut Brush, who: usize, mood: Mood, pose: &Pose, t: f32, since: f32) {
    if pose.zzz > 0.1 {
        for n in 0..2 {
            let up = (t * 0.32 + n as f32 * 0.5 + who as f32 * 0.21).fract();
            let (x, y, s) = (36.0 + 4.0 * up + 1.2 * (up * 7.0).sin(), 9.0 - 9.5 * up, 1.6 + 0.9 * up);
            b.line(&[[x - s, y - s], [x + s, y - s], [x - s, y + s], [x + s, y + s]], 1.4, INK_3.alpha(pose.zzz * bump(up)));
        }
    }
    if mood == Mood::Done && (0.3..1.7).contains(&since) {
        let now = since - 0.3;
        for i in 0..12u32 {
            let (a, fast) = (-PI * (0.12 + 0.76 * chance(i, 40)), 70.0 + 45.0 * chance(i, 41));
            let at = [24.0 + a.cos() * (12.0 + fast * now), 14.0 + a.sin() * (12.0 + fast * now) + 75.0 * now * now];
            let (sin, cos) = (now * 9.0 + i as f32).sin_cos();
            let tint = [tint(who), WHITE, WARN, PASS][i as usize % 4].alpha(ease((1.4 - now) / 0.4));
            b.line(&[[at[0] - 1.5 * cos, at[1] - 1.5 * sin], [at[0] + 1.5 * cos, at[1] + 1.5 * sin]], 1.8, tint);
        }
    }
}

/// `since` counts from the start of the mood, and `busy` from the start of the last work, whose tool may still be on its way back.
fn worker(b: &mut Brush, (who, color): (usize, Color), mood: Mood, pose: &Pose, t: f32, since: f32, (acts, busy): (Acts, f32)) {
    b.seen = pose.seen;
    body(b, color, pose, t);
    // The rings of the body lie on top of each other, so it is there sooner than one layer would be.
    b.seen = 1.0 - (1.0 - pose.seen).powi(6);
    face(b, pose, t);
    tool(b, who, acts, pose, busy);
    extras(b, who, mood, pose, t, since);
    b.seen = 1.0;
}

// Time. Only what is on screen asks for the next frame, and slow moods ask for fewer of them.

static PULSE: LazyLock<LiveRev> = LazyLock::new(|| {
    let rev = LiveRev::new();
    let own = rev.clone();
    std::thread::spawn(move || loop {
        let ago = |last: &AtomicU64| (clock() * 1000.0) as u64 - last.load(Relaxed).min((clock() * 1000.0) as u64);
        std::thread::sleep(Duration::from_millis(if ago(&LIVELY) < 200 { 16 } else if ago(&CALM) < 300 { 33 } else { 500 }));
        if !STILL.load(Relaxed) { own.bump(); }
    });
    rev
});
static LIVELY: AtomicU64 = AtomicU64::new(0);
static CALM: AtomicU64 = AtomicU64::new(0);
/// The person asked their computer for less motion.
pub static STILL: AtomicBool = AtomicBool::new(false);

fn clock() -> f64 {
    static START: LazyLock<Instant> = LazyLock::new(Instant::now);
    START.elapsed().as_secs_f64()
}
fn now() -> f64 {
    #[cfg(debug_assertions)] // a picture shows one chosen moment
    if let Some(t) = std::env::var("OPENVERTICAL_T").ok().and_then(|t| t.parse().ok()) { return t; }
    clock()
}
fn ask(lively: bool) {
    (if lively { &LIVELY } else { &CALM }).store((clock() * 1000.0) as u64, Relaxed);
}

/// What each worker on screen was doing, so that a new mood grows out of the last one, and another worker can take over.
struct Life {
    who: usize,
    mood: Mood,
    before: (usize, Mood, f64),
    since: f64,
    painted: f64,
}
thread_local!(static LIVES: RefCell<HashMap<String, Life>> = RefCell::default());

/// Seconds in which a scene or a mood that was already there when it came on screen counts as long gone.
const LONG: f64 = 100.0;

/// One worker, `size` high in the layout. What it holds and throws may reach out of that. `key` tells it from the others on screen:
/// under the same key, the next worker takes over from the last with a spin.
pub fn bot(key: &str, stage: Stage, mood: Mood, size: f32) -> El {
    let (key, who) = (format!("bot-{key}"), stage as usize);
    let t = now();
    LIVES.with_borrow_mut(|lives| {
        lives.retain(|k, life| *k == key || t - life.painted < 60.0);
        match lives.get_mut(&key).filter(|life| t - life.painted < 2.0) {
            Some(life) if life.mood != mood || life.who != who => (life.before, life.who, life.mood, life.since) = ((life.who, life.mood, life.since), who, mood, t),
            Some(_) => {}
            // Work starts at its beginning; whatever else it does, it has been doing for a while.
            None => { lives.insert(key.clone(), Life { who, mood, before: (who, mood, t - LONG), since: t - if matches!(mood, Mood::Work(_)) { 1.0 } else { LONG }, painted: t }); }
        }
    });
    let out = size * 0.45;
    let paint = key.clone();
    el().key(key).size(size, size).a11y_hidden().child(el().size(size + 2.0 * out, size + 2.0 * out).absolute(-out, -out).inert().shape_with_live(&PULSE, move |_, _, shape| {
        let t = now();
        let (who, mood, since, (was, old, old_since)) = LIVES.with_borrow_mut(|lives| lives.get_mut(&paint).map_or((who, mood, t - LONG, (who, mood, t - LONG)), |life| { life.painted = t; (life.who, life.mood, life.since, life.before) }));
        let (gone, long) = ((t - since) as f32, (t - old_since) as f32);
        ask(matches!(mood, Mood::Work(_) | Mood::Seek) || gone < 3.0);
        let (own, k) = (pose(who, mood, t as f32, gone), ease(gone / 0.3));
        let mut p = pose(was, old, t as f32, long).mix(own, k);
        if was != who && gone < 0.7 {
            p.turn += TAU * (1.0 - ease(gone / 0.55));
            p.at[1] -= 13.0 * bump(gone / 0.6);
            p.tall -= 0.16 * ring(gone - 0.55);
        }
        let mut b = Brush { shape, from: [out, out], scale: size / 48.0, seen: 1.0, #[cfg(test)] reach: 0.0 };
        p.tool = if matches!(mood, Mood::Work(_)) { own.tool } else { 0.0 };
        worker(&mut b, (who, tint(was).mix(tint(who), k)), mood, &p, t as f32, gone, (acts(mood), gone));
        // The old tool goes back while the new one comes out.
        if matches!(old, Mood::Work(_)) && k < 1.0 { tool(&mut b, was, acts(old), &Pose { tool: 1.0 - k, ..p }, long); }
        b.shape
    }))
}
/// One worker that holds still, for small places.
pub fn still(stage: Stage, size: f32) -> El {
    let (who, mut b) = (stage as usize, Brush { shape: Shape::new(), from: [0.0; 2], scale: size / 48.0, seen: 1.0, #[cfg(test)] reach: 0.0 });
    body(&mut b, tint(who), &REST, 0.0);
    face(&mut b, &REST, 0.0);
    rune::canvas(b.shape).size(size, size)
}
fn acts(mood: Mood) -> Acts {
    if let Mood::Work(acts) = mood { acts } else { Acts::USUAL }
}

/// Something else that moves for as long as it is on screen, drawn anew on every frame. `t` is in seconds.
pub fn moving(width: f32, height: f32, paint: impl Fn(Shape, f32) -> Shape + 'static) -> El {
    el().size(width, height).inert().a11y_hidden().shape_with_live(&PULSE, move |_, _, shape| {
        ask(true);
        paint(shape, if STILL.load(Relaxed) { 0.4 } else { now() as f32 })
    })
}

// The one you learn with

/// Width of the floating Learn hover chathead popover and the smaller SVG-smooth glasses bot.
pub const WINDOW: f32 = 368.0;
pub const HEAD: f32 = 46.0;
/// Seconds until it has its glasses on.
const FULL: f32 = 0.5;

struct Learner { q: f32, over: f32, low: f32, mood: Mood, since: f64, before: (Mood, f64), painted: f64 }
thread_local!(static LEARNER: RefCell<Option<Learner>> = const { RefCell::new(None) });

/// Asleep in the bottom-right corner (`16` from `right`, `low` above the floor). Asked, it puts its glasses on and hops cleanly
/// onto the top-left chathead badge of its floating hover popover (`pop_h` tall, inset `16` from the bottom-right corner).
pub fn learn(open: bool, mood: Mood, low: f32, right: f32, height: f32, pop_h: f32) -> El {
    let edge = 16.0;
    let width = WINDOW + right + edge * 2.0;
    el().key("learn-bot").size(width, height).inert().a11y_hidden().shape_with_live(&PULSE, move |_, _, shape| {
        let t = now();
        let (q, over, low, mood, since, (old, old_since)) = LEARNER.with_borrow_mut(|life| {
            let m = life.get_or_insert(Learner { q: if open { FULL } else { 0.0 }, over: open as u8 as f32, low, mood, since: t - LONG, before: (mood, t - LONG), painted: t });
            let step = ((t - m.painted) as f32).clamp(0.0, 0.05);
            m.painted = t;
            if m.mood != mood { (m.before, m.mood, m.since) = ((m.mood, m.since), mood, t); }
            m.q = if STILL.load(Relaxed) { if open { FULL } else { 0.0 } } else { (m.q + if open { step } else { -step }).clamp(0.0, FULL) };
            m.over = if STILL.load(Relaxed) { open as u8 as f32 } else { (m.over + if open { step } else { -step } / 0.62).clamp(0.0, 1.0) };
            #[cfg(debug_assertions)] // a picture shows one chosen moment
            if let Some(q) = std::env::var("OPENVERTICAL_Q").ok().and_then(|q| q.parse::<f32>().ok()) { (m.q, m.over) = (q, (q / FULL).min(1.0)); }
            m.low = if STILL.load(Relaxed) { low } else { m.low + (low - m.low) * (step * 9.0).min(1.0) };
            (m.q, m.over, m.low, m.mood, m.since, m.before)
        });
        let gone = (t - since) as f32;
        ask(matches!(mood, Mood::Work(_)) || gone < 3.0 || (0.001..FULL).contains(&q) || (0.001..1.0).contains(&over));
        let mut p = pose(LEARN, old, t as f32, (t - old_since) as f32).mix(pose(LEARN, mood, t as f32, gone), ease(gone / 0.3));
        let part = q / FULL;
        // On the way it leans and hops gracefully onto the floating chathead badge.
        let (way, go) = (if open { -1.0 } else { 1.0 }, ease(over));
        p.lean += 8.0 * way * bump(over);
        p.tall += 0.14 * bump(over) - 0.12 * bump((over - 0.8) / 0.2);
        let closed_x = width - right - edge - HEAD;
        let closed_y = height - low - HEAD;
        let open_x = width - right - edge - WINDOW + 12.0;
        let open_y = height - edge - pop_h + 10.0;
        let from = [closed_x * (1.0 - go) + open_x * go, closed_y * (1.0 - go) + open_y * go - 10.0 * bump(over)];
        let mut b = Brush { shape, from, scale: HEAD / 48.0, seen: 1.0, #[cfg(test)] reach: 0.0 };
        let t = t as f32;
        body(&mut b, CHALK, &p, t);
        face(&mut b, &p, t);
        glasses(&mut b, &p, t, part);
        extras(&mut b, LEARN, mood, &p, t, gone);
        b.shape
    })
}

// The team

#[derive(Clone, Copy, PartialEq, Debug)]
pub enum Scene {
    /// They look around while the app is looking for the agents.
    Looking,
    /// The agents are here, and one after the other cheers.
    Found,
    /// What the loop does, as a game of catch: Design throws the part on, Verify finds something wrong and throws it all the way
    /// back, the second time it passes, and Audit hammers on it before everybody celebrates.
    Story,
}

pub const WIDTH: f32 = 672.0;

struct Throw { at: f32, lands: f32, from: usize, to: usize, high: f32, bad: bool }
const fn throw(at: f32, lands: f32, from: usize, to: usize, high: f32, bad: bool) -> Throw { Throw { at, lands, from, to, high, bad } }
const THROWS: [Throw; 6] = [throw(2.9, 3.6, 0, 1, 30.0, false), throw(5.6, 6.3, 1, 2, 30.0, false), throw(8.3, 9.4, 2, 0, 40.0, true),
    throw(11.2, 11.9, 0, 1, 30.0, false), throw(13.2, 13.9, 1, 2, 30.0, false), throw(15.7, 16.4, 2, 3, 30.0, false)];
const PASSED: f32 = 18.6;

/// What each of them does in a scene: (from when, mood).
fn part(scene: Scene, i: usize) -> Vec<(f32, Mood)> {
    use Mood::{Done, Idle, Oops, Seek};
    #[allow(non_upper_case_globals)]
    const Work: Mood = Mood::Work(Acts::USUAL);
    match (scene, i) {
        (Scene::Looking, _) => vec![(0.0, Idle), (0.8, Seek)],
        (Scene::Found, i) => vec![(0.0, Idle), (0.75 + 0.28 * i as f32, Done)],
        (_, 0) => vec![(0.0, Idle), (1.0, Work), (2.75, Idle), (9.5, Work), (11.05, Idle), (PASSED + 0.24, Done), (23.0, Idle)],
        (_, 1) => vec![(0.0, Idle), (3.7, Work), (5.45, Idle), (12.0, Work), (13.05, Idle), (PASSED + 0.16, Done), (23.3, Idle)],
        (_, 2) => vec![(0.0, Idle), (6.4, Work), (7.4, Oops), (8.9, Idle), (14.0, Work), (15.5, Idle), (PASSED + 0.08, Done), (23.6, Idle)],
        _ => vec![(0.0, Idle), (16.5, Work), (PASSED - 0.05, Done), (23.9, Idle)],
    }
}
fn middle(i: usize, count: usize, unit: f32) -> f32 {
    (WIDTH / count as f32) * (i as f32 + 0.5) / unit
}

fn acting(scene: Scene, i: usize, count: usize, t: f32, clock: f32, unit: f32) -> (Pose, Mood, f32, f32) {
    let acts = part(scene, i);
    let n = acts.iter().rposition(|a| t >= a.0).unwrap_or(0);
    let (from, mood) = acts[n];
    let mut p = pose(i, mood, clock, t - from);
    if n > 0 {
        let (old, was) = acts[n - 1];
        p = pose(i, was, clock, t - old).mix(p, ease((t - from) / 0.3));
    }
    // They drop in, one after the other.
    let fall = ((t - 0.12 * i as f32) / 0.3).clamp(0.0, 1.0);
    p.at[1] -= 40.0 * (1.0 - fall * fall);
    p.seen = fall;
    p.tall -= 0.24 * ring(t - 0.12 * i as f32 - 0.3);
    if scene == Scene::Story {
        for throw in &THROWS {
            if throw.from == i {
                p.tall -= 0.16 * bump((t - throw.at + 0.24) / 0.24) - 0.18 * ring(t - throw.at) * if t > throw.at { 1.0 } else { 0.0 };
                p.at[1] -= 7.0 * bump((t - throw.at) / 0.3);
            }
            if throw.to == i {
                p.tall -= 0.24 * ring(t - throw.lands);
                p.wobble += 1.6 * ring(t - throw.lands);
            }
            // Everybody who is not at work watches it fly.
            let watching = ease((t - throw.at + 0.1) / 0.15) * ease((throw.lands + 0.15 - t) / 0.15);
            if watching > 0.0 && !matches!(mood, Mood::Work(_)) {
                let c = flight(throw, t, unit);
                let look = [((c[0] - middle(i, count, unit)) / 30.0).clamp(-1.1, 1.1), ((c[1] - 20.0) / 24.0).clamp(-1.0, 0.8)];
                p.gaze = [p.gaze[0] + (look[0] - p.gaze[0]) * watching, p.gaze[1] + (look[1] - p.gaze[1]) * watching];
            }
        }
    }
    (p, mood, t - from, t - if matches!(mood, Mood::Work(_)) || n == 0 { from } else { acts[n - 1].0 })
}
/// Where the thrown part is, in units of the whole row.
fn flight(throw: &Throw, t: f32, unit: f32) -> P {
    let k = ((t - throw.at) / (throw.lands - throw.at)).clamp(0.0, 1.0);
    let (a, b) = (middle(throw.from, Stage::ALL.len(), unit), middle(throw.to, Stage::ALL.len(), unit));
    [a + (b - a) * k, 6.0 - throw.high * bump(k)]
}

/// The team in a row, `size` high. Opening scenes show all 5 bots (including the glasses tutor bot); the story scene shows the 4 workflow stages.
pub fn team(name: &str, scene: Scene, size: f32) -> El {
    let key = format!("team-{name}-{scene:?}");
    let (unit, over) = (size / 48.0, size);
    let count = if scene == Scene::Story { Stage::ALL.len() } else { LEARN + 1 };
    el().key(key.clone()).size(WIDTH, size).a11y_hidden().child(el().size(WIDTH, size * 1.3 + over).absolute(0.0, -over).inert().shape_with_live(&PULSE, move |_, _, shape| {
        let clock = now();
        let t = LIVES.with_borrow_mut(|lives| {
            let life = lives.entry(key.clone()).or_insert(Life { who: 0, mood: Mood::Idle, before: (0, Mood::Idle, 0.0), since: clock, painted: clock });
            if clock - life.painted > 1.5 { life.since = clock; }
            life.painted = clock;
            if STILL.load(Relaxed) { LONG as f32 } else if cfg!(debug_assertions) && std::env::var_os("OPENVERTICAL_T").is_some() { clock as f32 } else { (clock - life.since) as f32 }
        });
        ask(scene != Scene::Story || t < 24.0);
        let mut b = Brush { shape, from: [0.0, over], scale: unit, seen: 1.0, #[cfg(test)] reach: 0.0 };
        for i in 0..count {
            let (p, mood, since, busy) = acting(scene, i, count, t, clock as f32, unit);
            b.from[0] = (middle(i, count, unit) - 24.0) * unit;
            worker(&mut b, (i, tint(i)), mood, &p, clock as f32, since, (Acts::USUAL, busy));
            if i == LEARN {
                glasses(&mut b, &p, clock as f32, ease((t - 0.12 * i as f32) / 0.55));
            }
        }
        b.from[0] = 0.0;
        if scene == Scene::Story {
            for throw in THROWS.iter().filter(|x| (x.at..x.lands).contains(&t)) {
                let k = (t - throw.at) / (throw.lands - throw.at);
                let way = if throw.bad { -1.0 } else { 1.0 };
                for n in 1..4 {
                    let ghost = flight(throw, t - 0.035 * n as f32, unit);
                    b.oval(ghost, 5.0 - n as f32, 5.0 - n as f32, (if throw.bad { FAIL } else { INK_3 }).alpha(0.22 / n as f32));
                }
                block(&mut b, flight(throw, t, unit), 7.5 * (0.6 + 0.4 * bump(k).sqrt()), 1.0, way * 7.0 * k, if throw.bad { FAIL } else { INK_2 });
            }
            // It passed: up it goes, green, over the one who tried to break it.
            let shown = ease((t - PASSED) / 0.25) * ease((PASSED + 3.2 - t) / 0.4);
            if shown > 0.01 {
                let c = [middle(3, Stage::ALL.len(), unit) - 1.0, -13.0 - 9.0 * ease((t - PASSED) / 0.5)];
                b.oval(c, 8.0 * shown, 8.0 * shown, PASS);
                b.line(&[[c[0] - 3.6 * shown, c[1] + 0.2], [c[0] - 0.9 * shown, c[1] + 2.9 * shown], [c[0] + 3.8 * shown, c[1] - 2.7 * shown]], 2.0 * shown, GROUND);
            }
        }
        b.shape
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    const MOODS: [Mood; 22] = [Mood::Work(Acts::SHOW), Mood::Work(Acts::ASK), Mood::Work(Acts::MOTION), Mood::Work(Acts::MAGNET), Mood::Work(Acts::RADIO), Mood::Work(Acts::GRAINS), Mood::Work(Acts::MIX), Mood::Work(Acts::TOUCH), Mood::Work(Acts::READ), Mood::Work(Acts::LISTEN), Mood::Work(Acts::TELL), Mood::Work(Acts::HEAT), Mood::Work(Acts::FLOW), Mood::Work(Acts::SOUND), Mood::Work(Acts::ELECTRIC), Mood::Work(Acts(2047)), Mood::Idle, Mood::Work(Acts::USUAL), Mood::Done, Mood::Oops, Mood::Asleep, Mood::Seek];

    fn far(a: &Pose, b: &Pose) -> f32 {
        let d = |a: P, b: P| (a[0] - b[0]).abs().max((a[1] - b[1]).abs());
        d(a.at, b.at).max((a.tall - b.tall).abs() * 40.0).max((a.lean - b.lean).abs()).max(d(a.gaze, b.gaze) * 4.0)
    }

    #[test]
    fn nobody_jumps_from_one_frame_to_the_next() {
        for who in 0..=LEARN {
            for mood in MOODS {
                for i in 0..3600 {
                    let t = i as f32 / 60.0;
                    let (a, b) = (pose(who, mood, t, t), pose(who, mood, t + 1.0 / 60.0, t + 1.0 / 60.0));
                    assert!(far(&a, &b) < 5.5, "{who} {mood:?} at {t}: {}", far(&a, &b));
                    assert!((0.5..1.6).contains(&b.tall) && b.at[1] <= 0.01 && b.at[1] > -25.0, "{who} {mood:?} at {t}: {b:?}");
                }
            }
        }
    }

    #[test]
    fn what_is_thrown_is_caught_by_who_works_next() {
        for throw in &THROWS {
            let doing = |i: usize, t: f32| part(Scene::Story, i).into_iter().rfind(|a| t >= a.0).unwrap().1;
            assert_eq!(doing(throw.to, throw.lands + 0.15), Mood::Work(Acts::USUAL));
            assert_ne!(doing(throw.from, throw.at), Mood::Work(Acts::USUAL));
            assert!((flight(throw, throw.lands, 1.0)[0] - middle(throw.to, Stage::ALL.len(), 1.0)).abs() < 0.01);
        }
        assert!((0..4).all(|i| part(Scene::Story, i).last().unwrap().1 == Mood::Idle));
    }

    #[test]
    fn what_they_do_stays_in_their_round_place() {
        let mut out = vec![];
        for who in 0..LEARN {
            for mood in (0..11).map(|bit| Mood::Work(Acts(1 << bit))).chain([Mood::Idle, Mood::Asleep, Mood::Oops]) {
                let far = (0..1200).map(|i| {
                    let t = 0.5 + i as f32 / 60.0;
                    let mut b = Brush { shape: Shape::new(), from: [0.0; 2], scale: 1.0, seen: 1.0, reach: 0.0 };
                    worker(&mut b, (who, WHITE), mood, &pose(who, mood, t, t), t, t, (acts(mood), t));
                    b.reach
                }).fold(0.0, f32::max);
                if far > 34.5 { out.push(format!("{who} {mood:?}: {far}")); } // the disc in the loop is 36 px around a worker of 50 px
            }
        }
        assert!(out.is_empty(), "{out:#?}");
    }
}
