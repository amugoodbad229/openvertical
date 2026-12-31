//! Reads a GLB and draws it to pixels.
//!
//! Hardware rasterization for opaque geometry. The software path retains layered transparency.

use std::cell::RefCell;
use std::collections::HashMap;
use std::sync::{Arc, LazyLock};

use serde_json::Value;

use crate::teardown::{Pose, Unit, Way};

type V3 = [f32; 3];

fn add(a: V3, b: V3) -> V3 {
    [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
}
fn sub(a: V3, b: V3) -> V3 {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}
fn mul(a: V3, k: f32) -> V3 {
    [a[0] * k, a[1] * k, a[2] * k]
}
fn dot(a: V3, b: V3) -> f32 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}
fn cross(a: V3, b: V3) -> V3 {
    [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
}
fn unit_of(a: V3) -> V3 {
    let l = dot(a, a).sqrt();
    if l > 0.0 { mul(a, 1.0 / l) } else { [0.0, 0.0, 1.0] }
}

pub struct Part {
    pub name: String,
    pub color: V3,
    // glTF factors and baked ambient occlusion at each textured corner.
    finish:[f32;2],
    occlusion:Vec<f32>,
    clear: bool,
    /// What it moves with, in a file with a motion. Its points are then measured from there.
    node: Option<usize>,
    /// Corner positions and normals, three per triangle.
    points: Vec<V3>,
    normals: Vec<V3>,
    /// The picture on it, such as the copper and print of a board, and where in it each corner lies.
    skin: Option<Arc<Skin>>,
    uvs: Vec<[f32; 2]>,
    /// Which of the model's units it belongs to.
    unit: usize,
    /// Still being made while the motion runs: from each moment on, how many of its corners are there.
    grows: Option<(Vec<f32>, Vec<u32>)>,
}
impl Part {
    /// How many corners there are at a moment.
    fn made(&self, at: f32) -> usize {
        self.grows.as_ref().map_or(self.points.len(), |(times, counts)| times.partition_point(|t| *t <= at + 1e-6).checked_sub(1).map_or(0, |i| (counts[i] as usize).min(self.points.len()) / 3 * 3))
    }
    /// Where the motion was meant to be, beside where it went.
    pub fn reference(&self) -> bool {
        self.node.is_some() && self.name.starts_with("Reference ")
    }
}

/// Something measured along the motion, such as the tracking error, with the limit it has to keep.
pub struct Signal {
    pub name: String,
    pub limit: String,
    pub unit: String,
    /// The stream it is one value of.
    pub of: String,
    pub times: Vec<f32>,
    pub values: Vec<Option<f32>>,
}
/// The pictures of one camera, by their moments.
pub struct Shots {
    pub name: String,
    pub times: Vec<f32>,
    pub files: Vec<String>,
}
/// Lines of text, each with its moment and how serious it is.
pub struct Log {
    pub name: String,
    pub times: Vec<f32>,
    pub levels: Vec<String>,
    pub texts: Vec<String>,
}
/// What a recording tells besides its shapes and values.
#[derive(Default)]
pub struct Film {
    pub images: Vec<Shots>,
    pub logs: Vec<Log>,
    pub facts: Vec<(String, Value)>,
    pub hidden: Vec<String>,
    pub missing: Vec<String>,
    /// Counted in steps instead of seconds: how many to a second, and the first.
    pub steps: Option<(f32, f32)>,
}
impl Film {
    fn of(told: &Value) -> Film {
        let list = |v: &Value| -> Vec<Value> { v.as_array().cloned().unwrap_or_default() };
        let words = |v: &Value| -> Vec<String> { list(v).iter().map(|v| v.as_str().unwrap_or_default().to_owned()).collect() };
        let name = |v: &Value| v["name"].as_str().unwrap_or("Stream").to_owned();
        Film {
            images: list(&told["images"]).iter().map(|v| Shots { name: name(v), times: numbers(&v["times"]), files: words(&v["files"]) }).filter(|s| s.times.len() == s.files.len()).collect(),
            logs: list(&told["logs"]).iter().map(|v| Log { name: name(v), times: numbers(&v["times"]), levels: words(&v["levels"]), texts: words(&v["texts"]) }).filter(|l| l.times.len() == l.texts.len() && l.times.len() == l.levels.len()).collect(),
            facts: told["facts"].as_object().into_iter().flatten().map(|(k, v)| (k.clone(), v.clone())).collect(),
            hidden: words(&told["hidden"]), missing: words(&told["missing"]),
            steps: told["steps"]["rate"].as_f64().map(|rate| (rate as f32, told["steps"]["first"].as_f64().unwrap_or(0.0) as f32)),
        }
    }
}
fn numbers(value: &Value) -> Vec<f32> {
    value.as_array().into_iter().flatten().filter_map(|v| v.as_f64().map(|v| v as f32)).collect()
}
struct Track {
    node: usize,
    turns: bool,
    grows: bool,
    step: bool,
    times: Vec<f32>,
    values: Vec<[f32; 4]>,
}
/// A node at rest: where it is, how it is turned and how large.
#[derive(Clone, Copy)]
struct Rest {
    at: V3,
    turn: [f32; 4],
    size: V3,
    matrix: Option<M4>,
}
pub struct Motion {
    pub length: f32,
    pub signals: Vec<Signal>,
    pub film: Film,
    tracks: Vec<Track>,
    rest: Vec<Rest>,
    /// Every node after the one it hangs on.
    order: Vec<(usize, Option<usize>)>,
}

/// Which two of `times` `t` lies between, and how far.
fn between(times: &[f32], t: f32) -> (usize, f32) {
    let i = times.partition_point(|v| *v <= t).saturating_sub(1).min(times.len().saturating_sub(2));
    let (a, b) = (times[i], times.get(i + 1).copied().unwrap_or(times[i]));
    (i, if b > a { ((t - a) / (b - a)).clamp(0.0, 1.0) } else { 0.0 })
}

impl Motion {
    fn places(&self, t: f32) -> Vec<M4> {
        let mut now = self.rest.clone();
        for track in &self.tracks {
            let (i, k) = between(&track.times, t);
            let a = track.values[i];
            let mut b = track.values.get(i + 1).copied().unwrap_or(a);
            // The two signs of a quaternion are the same turn, but only one of them is the short way.
            if track.turns && a.iter().zip(b).map(|(a, b)| a * b).sum::<f32>() < 0.0 { b = b.map(|v| -v); }
            let k = if track.step { k.floor() } else { k };
            let v: [f32; 4] = std::array::from_fn(|n| a[n] + (b[n] - a[n]) * k);
            let node = &mut now[track.node];
            if track.turns {
                let l = v.iter().map(|v| v * v).sum::<f32>().sqrt().max(1e-9);
                node.turn = v.map(|v| v / l);
            } else if track.grows { node.size = [v[0], v[1], v[2]]; } else { node.at = [v[0], v[1], v[2]]; }
        }
        let mut out = vec![ONE; now.len()];
        for (node, above) in &self.order {
            let own = now[*node].place();
            out[*node] = above.map_or(own, |a| times(&out[a], &own));
        }
        out
    }
}

/// A picture and its smaller versions, each half the last, so that it stays calm when it is drawn small.
struct Skin(Vec<(usize, usize, Vec<u8>)>);
static LINEAR: LazyLock<[f32; 256]> = LazyLock::new(|| std::array::from_fn(|i| { let v = i as f32 / 255.0; if v <= 0.040_45 { v / 12.92 } else { ((v + 0.055) / 1.055).powf(2.4) } }));
impl Skin {
    fn new(width: usize, height: usize, rgba: Vec<u8>) -> Skin {
        let mut levels = vec![(width, height, rgba)];
        while let Some((w, h, from)) = levels.last().filter(|(w, h, _)| *w > 1 && *h > 1) {
            let (w2, h2) = (w / 2, h / 2);
            let next = (0..w2 * h2 * 4).map(|i| {
                let at = i / 4 / w2 * 2 * w + i / 4 % w2 * 2;
                ([at, at + 1, at + w, at + w + 1].iter().map(|p| u32::from(from[p * 4 + i % 4])).sum::<u32>() / 4) as u8
            }).collect();
            levels.push((w2, h2, next));
        }
        Skin(levels)
    }
    /// The version whose dots are about as large as those on screen, for a triangle covering `area` of them.
    fn level(&self, [a, b, c]: [[f32; 2]; 3], area: f32) -> usize {
        let (w, h, _) = &self.0[0];
        let own = ((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])).abs() * (w * h) as f32;
        ((own / area.abs()).log2() / 2.0).round().clamp(0.0, (self.0.len() - 1) as f32) as usize
    }
    fn at(&self, level: usize, [u, v]: [f32; 2]) -> V3 {
        let (w, h, dots) = &self.0[level];
        let (x, y) = ((u * *w as f32 - 0.5).clamp(0.0, (w - 1) as f32), (v * *h as f32 - 0.5).clamp(0.0, (h - 1) as f32));
        let (x0, y0) = (x as usize, y as usize);
        let (x1, y1, kx, ky) = ((x0 + 1).min(w - 1), (y0 + 1).min(h - 1), x.fract(), y.fract());
        let dot = |x: usize, y: usize, i: usize| LINEAR[dots[(y * w + x) * 4 + i] as usize];
        [0, 1, 2].map(|i| (dot(x0, y0, i) * (1.0 - kx) + dot(x1, y0, i) * kx) * (1.0 - ky) + (dot(x0, y1, i) * (1.0 - kx) + dot(x1, y1, i) * kx) * ky)
    }
}

/// Where a unit is while the model is taken apart, and how it is turned.
#[derive(Clone, Copy)]
pub struct Stand {
    at: V3,
    turn: [f32; 4],
}
impl From<&Pose> for Stand {
    fn from(pose: &Pose) -> Stand {
        let [x, y, z] = pose.turn;
        // No pose is a half turn, for which this would divide by nothing.
        let w = (1.0 + x[0] + y[1] + z[2]).sqrt() / 2.0;
        Stand { at: pose.at, turn: [(y[2] - z[1]) / (4.0 * w), (z[0] - x[2]) / (4.0 * w), (x[1] - y[0]) / (4.0 * w), w] }
    }
}
impl Stand {
    pub fn height(self) -> f32 {
        self.at[1]
    }
    /// `lift` raises it half way, so that it goes over the others and not through them.
    pub fn towards(self, to: Stand, k: f32, lift: f32) -> Stand {
        let same = if self.turn.iter().zip(to.turn).map(|(a, b)| a * b).sum::<f32>() < 0.0 { -1.0 } else { 1.0 };
        let turn: [f32; 4] = std::array::from_fn(|i| self.turn[i] + (to.turn[i] * same - self.turn[i]) * k);
        let long = turn.iter().map(|v| v * v).sum::<f32>().sqrt().max(1e-9);
        let up = if self.at == to.at { 0.0 } else { (std::f32::consts::PI * k).sin() * lift };
        Stand { at: add(add(mul(self.at, 1.0 - k), mul(to.at, k)), [0.0, up, 0.0]), turn: turn.map(|v| v / long) }
    }
    fn place(self, middle: V3) -> M4 {
        let mut back = ONE;
        (back[12], back[13], back[14]) = (-middle[0], -middle[1], -middle[2]);
        times(&Rest { at: self.at, turn: self.turn, size: [1.0; 3], matrix: None }.place(), &back)
    }
}

/// What is in the middle of the picture, and how much fits in it.
#[derive(Clone, Copy, Default)]
pub struct Look {
    pub center: V3,
    pub reach: f32,
    /// How much of the width something else covers at the right.
    pub aside: [f32; 2],
}
impl Look {
    pub fn towards(self, to: Look, k: f32) -> Look {
        Look { center: add(mul(self.center, 1.0 - k), mul(to.center, k)), reach: self.reach + (to.reach - self.reach) * k, aside: to.aside }
    }
    fn scale(self, zoom: f32, [w, h]: [f32; 2]) -> f32 {
        (w * (1.0 - self.aside[0] - self.aside[1])).min(h) * 0.46 * zoom / self.reach
    }
    /// Where a point of the model is on a picture of this size.
    pub fn spot(self, eye: Eye, size: [f32; 2], p: V3) -> [f32; 2] {
        let ([x, y], k) = (eye.flat(sub(p, self.center)), self.scale(eye.zoom, size));
        [size[0] * (1.0 + self.aside[0] - self.aside[1]) / 2.0 + x * k, size[1] / 2.0 - y * k]
    }
}

#[path="render.rs"]
mod render;
pub struct Model {
    id: u64,
    pub parts: Vec<Part>,
    pub motion: Option<Motion>,
    /// What comes apart. A model that moves stays in one piece.
    pub units: Vec<Unit>,
    center: V3,
    /// From the middle to a corner of the box around it.
    half: V3,
    radius: f32,
    /// Its first node turns it from the axes that it was recorded in.
    upright: bool,
}

/// Column-major 4x4, as glTF stores it.
type M4 = [f32; 16];
const ONE: M4 = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0];

fn times(a: &M4, b: &M4) -> M4 {
    std::array::from_fn(|i| (0..4).map(|k| a[k * 4 + i % 4] * b[i / 4 * 4 + k]).sum())
}
fn direction(m: &M4, v: V3) -> V3 {
    std::array::from_fn(|i| m[i] * v[0] + m[4 + i] * v[1] + m[8 + i] * v[2])
}
fn point(m: &M4, v: V3) -> V3 {
    add(direction(m, v), [m[12], m[13], m[14]])
}

fn floats<const N: usize>(value: &Value) -> Option<[f32; N]> {
    let list = value.as_array().filter(|l| l.len() == N)?;
    Some(std::array::from_fn(|i| list[i].as_f64().unwrap_or(0.0) as f32))
}

impl Rest {
    fn of(node: &Value) -> Rest {
        Rest {
            at: floats::<3>(&node["translation"]).unwrap_or_default(), turn: floats::<4>(&node["rotation"]).unwrap_or([0.0, 0.0, 0.0, 1.0]),
            size: floats::<3>(&node["scale"]).unwrap_or([1.0; 3]), matrix: floats::<16>(&node["matrix"]),
        }
    }
    fn place(&self) -> M4 {
        let (t, [x, y, z, w], s) = (self.at, self.turn, self.size);
        self.matrix.unwrap_or([
            (1.0 - 2.0 * (y * y + z * z)) * s[0], 2.0 * (x * y + z * w) * s[0], 2.0 * (x * z - y * w) * s[0], 0.0,
            2.0 * (x * y - z * w) * s[1], (1.0 - 2.0 * (x * x + z * z)) * s[1], 2.0 * (y * z + x * w) * s[1], 0.0,
            2.0 * (x * z + y * w) * s[2], 2.0 * (y * z - x * w) * s[2], (1.0 - 2.0 * (x * x + y * y)) * s[2], 0.0,
            t[0], t[1], t[2], 1.0,
        ])
    }
}

struct Reader<'a> {
    doc: Value,
    bin: &'a [u8],
    skins: RefCell<HashMap<usize, Option<Arc<Skin>>>>,
}
/// What was found on the way through the file.
struct Found {
    parts: Vec<Part>,
    motion: Option<Motion>,
    units: Vec<Unit>,
}
/// What a node hands down to the ones that hang on it.
#[derive(Clone, Copy)]
struct Above<'a> {
    place: &'a M4,
    name: &'a str,
    /// The circuit board it belongs to, when several files were joined.
    board: Option<&'a str>,
    facts: &'a Value,
    node: Option<usize>,
}

/// "Screw M2 3" and "Screw M2 (4)" are both a "Screw M2".
fn unnumbered(name: &str) -> &str {
    let bare = name.strip_suffix(')').unwrap_or(name);
    let short = bare.trim_end_matches(|c: char| c.is_ascii_digit());
    if short.len() == bare.len() { return name; }
    let short = if bare.len() < name.len() { let Some(s) = short.strip_suffix('(') else { return name }; s } else { short };
    short.trim_end_matches([' ', '_', '-'])
}

fn index(value: &Value) -> Option<usize> {
    value.as_u64().map(|v| v as usize)
}

/// The table of a part that is made along the way.
fn growing(told: &Value) -> Option<(Vec<f32>, Vec<u32>)> {
    let at: Vec<f32> = told["at"].as_array()?.iter().map(|v| v.as_f64().map(|v| v as f32)).collect::<Option<_>>()?;
    let count: Vec<u32> = told["count"].as_array()?.iter().map(|v| v.as_u64().and_then(|v| v.try_into().ok())).collect::<Option<_>>()?;
    (at.len() == count.len() && at.is_sorted()).then_some((at, count))
}

impl Reader<'_> {
    /// Calls `each` with the bytes of every element. Out-of-range data ends the read instead of panicking.
    fn elements(&self, accessor: usize, size: usize, mut each: impl FnMut(&[u8])) -> Option<()> {
        let a = &self.doc["accessors"][accessor];
        let view = &self.doc["bufferViews"][index(&a["bufferView"])?];
        let start = index(&view["byteOffset"]).unwrap_or(0) + index(&a["byteOffset"]).unwrap_or(0);
        let stride = index(&view["byteStride"]).unwrap_or(size).max(1);
        for i in 0..index(&a["count"])? {
            let at = start + i * stride;
            each(self.bin.get(at..at + size)?);
        }
        Some(())
    }

    /// The picture on a material, read once however many parts wear it.
    fn skin(&self, material: &Value) -> Option<Arc<Skin>> {
        self.texture(&material["pbrMetallicRoughness"]["baseColorTexture"])
    }
    fn texture(&self, slot:&Value)->Option<Arc<Skin>>{
        let texture=index(&slot["index"])?;
        let source = index(&self.doc["textures"][texture]["source"])?;
        self.skins.borrow_mut().entry(source).or_insert_with(|| {
            let view = &self.doc["bufferViews"][index(&self.doc["images"][source]["bufferView"])?];
            let start = index(&view["byteOffset"]).unwrap_or(0);
            let picture = rune::image::png_rgba8(self.bin.get(start..start.checked_add(index(&view["byteLength"])?)?)?).ok()?;
            let (w, h) = picture.dimensions();
            Some(Arc::new(Skin::new(w as usize, h as usize, picture.into_raw())))
        }).clone()
    }

    fn vectors<const N: usize>(&self, accessor: &Value) -> Option<Vec<[f32; N]>> {
        let accessor = index(accessor)?;
        if self.doc["accessors"][accessor]["componentType"] != 5126 {
            return None;
        }
        let mut out = Vec::new();
        self.elements(accessor, N * 4, |b| out.push(std::array::from_fn(|i| f32::from_le_bytes([b[i * 4], b[i * 4 + 1], b[i * 4 + 2], b[i * 4 + 3]]))))?;
        Some(out)
    }

    fn indices(&self, accessor: &Value) -> Option<Vec<u32>> {
        let accessor = index(accessor)?;
        let size = match self.doc["accessors"][accessor]["componentType"].as_u64()? {
            5121 => 1,
            5123 => 2,
            5125 => 4,
            _ => return None,
        };
        let mut out = Vec::new();
        self.elements(accessor, size, |b| out.push(b.iter().rev().fold(0, |v, b| v << 8 | u32::from(*b))))?;
        Some(out)
    }

    /// Numbers of an animation, `width` to a step. A curve through its points (three values each) is played as straight lines.
    fn steps(&self, accessor: &Value, width: usize, curved: bool) -> Option<Vec<[f32; 4]>> {
        let accessor = index(accessor)?;
        if self.doc["accessors"][accessor]["componentType"] != 5126 {
            return None;
        }
        let mut out = Vec::new();
        self.elements(accessor, width * 4, |b| {
            let mut v = [0.0; 4];
            b.chunks_exact(4).zip(&mut v).for_each(|(b, v)| *v = f32::from_le_bytes([b[0], b[1], b[2], b[3]]));
            out.push(v);
        })?;
        Some(if curved { out.into_iter().skip(1).step_by(3).collect() } else { out })
    }

    fn motion(&self) -> Option<Motion> {
        let film = &self.doc["animations"][0];
        let rest: Vec<Rest> = self.doc["nodes"].as_array()?.iter().map(Rest::of).collect();
        let tracks: Vec<Track> = film["channels"].as_array()?.iter().filter_map(|channel| {
            let sampler = &film["samplers"][index(&channel["sampler"])?];
            let (turns, grows) = match channel["target"]["path"].as_str()? { "rotation" => (true, false), "translation" => (false, false), "scale" => (false, true), _ => return None };
            let way = sampler["interpolation"].as_str().unwrap_or("LINEAR");
            let times: Vec<f32> = self.steps(&sampler["input"], 1, false)?.into_iter().map(|v| v[0]).collect();
            let values = self.steps(&sampler["output"], if turns { 4 } else { 3 }, way == "CUBICSPLINE")?;
            let node = index(&channel["target"]["node"]).filter(|n| *n < rest.len())?;
            (!times.is_empty() && times.len() == values.len()).then_some(Track { node, turns, grows, step: way == "STEP", times, values })
        }).collect();
        let length = tracks.iter().filter_map(|t| t.times.last()).fold(0.0f32, |a, b| a.max(*b));
        if !(length > 0.0 && length.is_finite()) {
            return None;
        }
        let number = |v: &Value| v.as_f64().map(|v| v as f32);
        let shared = numbers(&film["extras"]["times"]);
        let signals = film["extras"]["signals"].as_array().into_iter().flatten().filter_map(|signal| {
            let values: Vec<Option<f32>> = signal["values"].as_array()?.iter().map(number).collect();
            let words = |key: &str| signal[key].as_str().unwrap_or_default().to_owned();
            let times = if signal["times"].is_array() { numbers(&signal["times"]) } else { shared.clone() };
            let name = signal["name"].as_str().unwrap_or("Signal").to_owned();
            let unit = signal["unit"].as_str().or_else(|| name.strip_suffix(')')?.rsplit_once('(').map(|(_, unit)| unit)).unwrap_or_default().to_owned();
            let told = values.len() == times.len() && !times.is_empty() && values.iter().any(Option::is_some);
            told.then(|| Signal { name, limit: words("limit"), unit, of: words("of"), times, values })
        }).collect();
        Some(Motion { length, signals, film: Film::of(&film["extras"]), tracks, rest, order: Vec::new() })
    }

    /// Whether it carries electronic parts.
    fn populated(&self, at: usize, depth: u8) -> bool {
        let node = &self.doc["nodes"][at];
        node["extras"]["reference"].is_string() || depth < 32 && node["children"].as_array().into_iter().flatten().filter_map(index).any(|child| self.populated(child, depth + 1))
    }

    fn walk(&self, at: usize, above: Above, depth: u8, found: &mut Found) {
        let node = &self.doc["nodes"][at];
        let moving = found.motion.is_some();
        if let Some(motion) = found.motion.as_mut().filter(|m| at < m.rest.len()) { motion.order.push((at, above.node)); }
        // What moves is placed when it is drawn.
        let m = if moving { ONE } else { times(above.place, &Rest::of(node).place()) };
        let own = node["name"].as_str().filter(|n| !n.is_empty()).unwrap_or(above.name);
        let facts = if node["extras"]["reference"].is_string() { &node["extras"] } else { above.facts };
        // A populated board stays whole inside a product, and comes apart when it is looked at alone.
        let whole = node["extras"]["file"].as_str().filter(|file| *file == "pcb.glb" || self.populated(at, depth)).map(|_| if own == "pcb" { "Circuit board" } else { own }).or(above.board);
        let (board, key) = (whole.is_some(), whole.unwrap_or(own));
        if let Some(mesh) = index(&node["mesh"]) {
            for primitive in self.doc["meshes"][mesh]["primitives"].as_array().into_iter().flatten() {
                if primitive["mode"].as_u64().unwrap_or(4) != 4 {
                    continue;
                }
                let Some(points) = self.vectors::<3>(&primitive["attributes"]["POSITION"]) else { continue };
                let normals = self.vectors::<3>(&primitive["attributes"]["NORMAL"]).filter(|n| n.len() == points.len());
                let order = self.indices(&primitive["indices"]).unwrap_or_else(|| (0..points.len() as u32).collect());
                let material = index(&primitive["material"]).map_or(&Value::Null, |i| &self.doc["materials"][i]);
                let color = floats::<4>(&material["pbrMetallicRoughness"]["baseColorFactor"]).map_or([0.62, 0.66, 0.72], |c| [c[0], c[1], c[2]]);
                let uvs = self.vectors::<2>(&primitive["attributes"]["TEXCOORD_0"]).filter(|n| n.len() == points.len());
                let skin = uvs.as_ref().and_then(|_| self.skin(material));
                let unit = found.units.iter().position(|u| u.key == key).unwrap_or_else(|| {
                    let told = |name: &str| facts[name].as_str().filter(|_| !board);
                    let same = told("reference").map_or(String::new(), |_| format!("{} {}", told("value").unwrap_or_default(), told("footprint").unwrap_or_default()));
                    found.units.push(Unit { key: key.to_owned(), label: told("value").unwrap_or(key).to_owned(), same, min: [f32::MAX; 3], max: [f32::MIN; 3] });
                    found.units.len() - 1
                });
                let pbr=&material["pbrMetallicRoughness"];
                let finish=[pbr["metallicFactor"].as_f64().unwrap_or(0.) as f32,pbr["roughnessFactor"].as_f64().unwrap_or(0.55) as f32].map(|x|x.clamp(0.,1.));
                let ao=&material["occlusionTexture"];
                let ao_tex=uvs.as_ref().filter(|_|ao["texCoord"].as_u64().unwrap_or(0)==0).and_then(|_|self.texture(ao));
                let strength=ao["strength"].as_f64().unwrap_or(1.).clamp(0.,1.) as f32;
                let mut part = Part { name: own.to_owned(), color, finish, occlusion:Vec::new(), clear: material["alphaMode"] == "BLEND", node: moving.then_some(at), points: Vec::new(), normals: Vec::new(), skin, uvs: Vec::new(), unit, grows: moving.then(|| growing(&node["extras"]["grows"])).flatten() };
                for t in order.chunks_exact(3) {
                    let Some(corners) = t.iter().map(|i| points.get(*i as usize).map(|p| point(&m, *p))).collect::<Option<Vec<_>>>() else { continue };
                    let face = unit_of(cross(sub(corners[1], corners[0]), sub(corners[2], corners[0])));
                    for (i, corner) in t.iter().zip(corners) {
                        part.points.push(corner);
                        part.normals.push(normals.as_ref().map_or(face, |n| unit_of(direction(&m, n[*i as usize]))));
                        if let (Some(s),Some(uv))=(&ao_tex,&uvs){
                            let red=encode(s.at(0,uv[*i as usize])[0]) as f32/255.;
                            part.occlusion.push(1.+strength*(red-1.));
                        }
                        if part.skin.is_some() { part.uvs.extend(uvs.as_ref().map(|n| n[*i as usize])); }
                    }
                }
                // A solid exported face by face is still one part to the reader.
                match found.parts.last_mut().filter(|p| p.name == part.name && p.color == part.color && p.finish==part.finish && p.clear==part.clear && p.occlusion.is_empty() && part.occlusion.is_empty() && p.node == part.node && p.unit == part.unit && p.skin.is_none() && part.skin.is_none()) {
                    Some(last) => {
                        last.points.append(&mut part.points);
                        last.normals.append(&mut part.normals);
                    }
                    None => found.parts.push(part),
                }
            }
        }
        // A file can name a parent as its own child; nothing real nests this deep.
        if depth < 64 {
            for child in node["children"].as_array().into_iter().flatten().filter_map(index) {
                self.walk(child, Above { place: &m, name: own, board: whole, facts, node: Some(at) }, depth + 1, found);
            }
        }
    }
}

/// What the view has to hold. Where something moves, a floor or a table under it does not count for how near the view is.
fn framed(boxes: &[(V3, V3)], moves: bool) -> (V3, V3) {
    let sum = |some: &mut dyn Iterator<Item = &(V3, V3)>| some.copied().reduce(|(a, b), (c, d)| (std::array::from_fn(|i| a[i].min(c[i])), std::array::from_fn(|i| b[i].max(d[i]))));
    let Some(all) = sum(&mut boxes.iter()) else { return ([-1.0; 3], [1.0; 3]) };
    let whole = sub(all.1, all.0);
    let floor = |(low, high): &(V3, V3)| { let a = sub(*high, *low); a[1] < 0.04 * a[0].max(a[2]) && a[0] * a[2] > 0.5 * whole[0] * whole[2] };
    sum(&mut boxes.iter().filter(|b| !moves || !floor(b))).unwrap_or(all)
}

pub fn read(bytes: &[u8]) -> Result<Model, String> {
    let bad = || "This model file could not be read.".to_owned();
    if bytes.get(..4) != Some(b"glTF") {
        return Err(bad());
    }
    let (mut at, mut doc, mut bin) = (12, Value::Null, &[][..]);
    while let Some(head) = bytes.get(at..at + 8) {
        let size = u32::from_le_bytes([head[0], head[1], head[2], head[3]]) as usize;
        let body = bytes.get(at + 8..at + 8 + size).ok_or_else(bad)?;
        match &head[4..] {
            b"JSON" => doc = serde_json::from_slice(body).map_err(|_| bad())?,
            b"BIN\0" => bin = body,
            _ => {}
        }
        at += 8 + size;
    }
    let reader = Reader { doc, bin, skins: RefCell::default() };
    let scene = index(&reader.doc["scene"]).unwrap_or(0);
    let mut found = Found { parts: Vec::new(), motion: reader.motion(), units: Vec::new() };
    for root in reader.doc["scenes"][scene]["nodes"].as_array().into_iter().flatten().filter_map(index) {
        reader.walk(root, Above { place: &ONE, name: "Part", board: None, facts: &Value::Null, node: None }, 0, &mut found);
    }
    let upright = found.motion.as_ref().and_then(|m| m.order.first()).is_some_and(|(top, _)| reader.doc["nodes"][*top]["name"] == "Scene");
    let Found { mut parts, motion, mut units } = found;
    parts.retain(|p| !p.points.is_empty());
    // A recording can be all values, pictures and words.
    let told = motion.as_ref().is_some_and(|m| !m.signals.is_empty() || !m.film.images.is_empty() || !m.film.logs.is_empty());
    if parts.is_empty() && !told {
        return Err("This model has no surfaces to show.".into());
    }
    let mut boxes: Vec<(V3, V3)> = Vec::new();
    // The whole way of a moving part has to fit in the view: the corners of its box, at moments along the motion.
    let moments: Vec<Vec<M4>> = motion.as_ref().map_or(vec![Vec::new()], |m| (0..=24).map(|i| m.places(m.length * i as f32 / 24.0)).collect());
    for part in &parts {
        let (mut a, mut b) = ([f32::MAX; 3], [f32::MIN; 3]);
        for p in &part.points {
            for i in 0..3 { (a[i], b[i]) = (a[i].min(p[i]), b[i].max(p[i])); }
        }
        let own = &mut units[part.unit];
        for i in 0..3 { (own.min[i], own.max[i]) = (own.min[i].min(a[i]), own.max[i].max(b[i])); }
        let (mut low, mut high) = ([f32::MAX; 3], [f32::MIN; 3]);
        for places in &moments {
            for corner in 0..8 {
                let p = [0, 1, 2].map(|i| if corner >> i & 1 == 0 { a[i] } else { b[i] });
                let p = part.node.map_or(p, |n| point(&places[n], p));
                for i in 0..3 { (low[i], high[i]) = (low[i].min(p[i]), high[i].max(p[i])); }
            }
        }
        boxes.push((low, high));
    }
    let (low, high) = framed(&boxes, motion.is_some());
    let size = sub(high, low);
    for u in units.iter_mut().filter(|u| u.same.is_empty()) {
        let mut size: Vec<String> = (0..3).map(|i| format!("{:.1e}", u.max[i] - u.min[i])).collect();
        size.sort();
        u.same = format!("{} {}", unnumbered(&u.key), size.join(" "));
    }
    if motion.is_some() { units.clear(); }
    Ok(Model { id: render::id(), units, center: mul(add(low, high), 0.5), half: mul(size, 0.5), radius: (dot(size, size).sqrt() / 2.0).max(f32::MIN_POSITIVE), parts, motion, upright })
}

#[derive(Clone, Copy, PartialEq)]
pub struct Eye {
    pub turn: f32,
    pub tilt: f32,
    pub zoom: f32,
}

impl Default for Eye {
    fn default() -> Self {
        Eye { turn: 0.7, tilt: 0.5, zoom: 1.0 }
    }
}

impl Eye {
    /// Right, up and toward-the-viewer. glTF is Y-up.
    fn axes(self) -> [V3; 3] {
        let ((st, ct), (sp, cp)) = (self.turn.sin_cos(), self.tilt.sin_cos());
        let back = [st * cp, sp, ct * cp];
        let right = [ct, 0.0, -st];
        [right, cross(back, right), back]
    }
    /// Where a direction points on screen, right and up.
    pub fn flat(self, axis: V3) -> [f32; 2] {
        let [right, up, _] = self.axes();
        [dot(axis, right), dot(axis, up)]
    }
}

fn encode(v: f32) -> u8 {
    let v = v.clamp(0.0, 1.0);
    (if v <= 0.003_130_8 { v * 12.92 } else { 1.055 * v.powf(1.0 / 2.4) - 0.055 }).mul_add(255.0, 0.5) as u8
}

/// One picture of a model.
#[derive(Clone, Copy)]
pub struct Shot<'a> {
    pub eye: Eye,
    pub look: Look,
    /// Where each unit is, for a model that does not move.
    pub stands: &'a [Stand],
    pub width: usize,
    pub height: usize,
    pub wire: bool,
    /// Seconds into the motion.
    pub at: f32,
    /// Keep the motion centered.
    pub follow: bool,
    /// Names of the parts with a contour.
    pub lit: &'a [String],
    /// Everything around them is glass.
    pub xray: bool,
    /// How many pixels of the picture make one of the screen.
    pub dense: f32,
}
impl Shot<'_> {
    fn shines(&self, name: &str) -> bool { self.lit.iter().any(|n| n == name) }
    fn glazes(&self, part: &Part) -> bool { self.xray && !self.lit.is_empty() && !part.reference() && !self.shines(&part.name) }
}
const CONTOUR: V3 = [1.0, 0.14413, 0.66539];

struct Corner {
    section:f32,
    x: f32,
    y: f32,
    z: f32,
    light: f32,
    shine: f32,
    uv: [f32; 2],
}

impl Model {
    /// All of it, seen by `eye` on a picture of this size. In one piece it can be turned without leaving the picture.
    pub fn look(&self, way: Way, poses: &[Pose], eye: Eye, [w, h]: [f32; 2]) -> Look {
        let whole = way == Way::Together || self.units.is_empty();
        if whole && self.motion.is_none() {
            return Look { center: self.center, reach: self.radius, aside: [0.0; 2] };
        }
        // What moves is looked at from where it starts, so it may fill the picture.
        let (mut low, mut high) = if whole { (sub(self.center, self.half), add(self.center, self.half)) } else { ([f32::MAX; 3], [f32::MIN; 3]) };
        for (a, b) in self.units.iter().zip(poses).map(|(u, p)| u.placed(p)) {
            for i in 0..3 { (low[i], high[i]) = (low[i].min(a[i]), high[i].max(b[i])); }
        }
        if way == Way::Flat && !whole { // room for the names and the switch
            let deep = high[2] - low[2];
            (low[2], high[2]) = (low[2] - deep * 0.08, high[2] + deep * 0.14);
        }
        let (center, half) = (mul(add(low, high), 0.5), mul(sub(high, low), 0.5));
        let [right, up, _] = eye.axes();
        let far = |axis: V3| (0..3).map(|i| (axis[i] * half[i]).abs()).sum::<f32>();
        Look { center, reach: (w.min(h) * 0.46 * (far(right) / (w * 0.44)).max(far(up) / (h * 0.44))).max(f32::MIN_POSITIVE), aside: [0.0; 2] }
    }

    pub fn triangles(&self) -> usize {
        self.parts.iter().map(|p| p.points.len() / 3).sum()
    }

    /// A surface with a colour from `ramp` at every point. It is framed by `rest`, so that it stays in place while it moves.
    pub fn coloured(rest: &[V3], points: &[V3], normals: &[V3], order: &[u32], uvs: &[[f32; 2]], ramp: Vec<u8>) -> Option<Model> {
        let (mut low, mut high) = ([f32::MAX; 3], [f32::MIN; 3]);
        for p in rest { for i in 0..3 { (low[i], high[i]) = (low[i].min(p[i]), high[i].max(p[i])); } }
        let size = sub(high, low);
        let part = Part {
            name: String::new(), grows: None, finish:[0.,0.55], occlusion:Vec::new(), color: [1.0; 3], clear: false, node: None, unit: 0, skin: Some(Arc::new(Skin::new(256, ramp.len() / 1024, ramp))),
            points: order.iter().map(|i| points[*i as usize]).collect(), normals: order.iter().map(|i| normals[*i as usize]).collect(), uvs: order.iter().map(|i| uvs[*i as usize]).collect(),
        };
        (!part.points.is_empty()).then(|| Model { id: render::id(), parts: vec![part], motion: None, units: Vec::new(), center: mul(add(low, high), 0.5), half: mul(size, 0.5), radius: (dot(size, size).sqrt() / 2.0).max(f32::MIN_POSITIVE), upright: false })
    }

    #[cfg(test)]
    pub fn first_corner(&self) -> (V3, [f32; 2]) { (self.parts[0].points[0], self.parts[0].uvs[0]) }

    pub fn is_clear(&self, part: usize) -> bool {
        self.parts.get(part).is_some_and(|p| p.clear)
    }

    /// The same with a plain grey body in it.
    pub fn around(mut self, points: &[V3], normals: &[V3], order: &[u32]) -> Model {
        self.parts.push(Part {
            name: String::new(), grows: None, finish:[0.,0.55], occlusion:Vec::new(), color: [0.27, 0.3, 0.34], clear: false, node: None, unit: 0, skin: None, uvs: Vec::new(),
            points: order.iter().map(|i| points[*i as usize]).collect(), normals: order.iter().map(|i| normals[*i as usize]).collect(),
        });
        self
    }

    /// Translucent reference shell around an interior view (critical cells, isosurface, vectors).
    pub fn ghost(mut self, points: &[V3], normals: &[V3], order: &[u32]) -> Model {
        self.parts.push(Part {
            name: String::new(), grows: None, finish:[0.,0.7], occlusion:Vec::new(), color: [0.38, 0.42, 0.48], clear: true, node: None, unit: 0, skin: None, uvs: Vec::new(),
            points: order.iter().map(|i| points[*i as usize]).collect(), normals: order.iter().map(|i| normals[*i as usize]).collect(),
        });
        self
    }

    /// The middle of everything that moves. A ghost does not count: it goes the same way.
    fn heart(&self, places: &[M4]) -> Option<V3> {
        let motion = self.motion.as_ref()?;
        let spots: Vec<V3> = self.parts.iter().filter(|p| !p.reference()).filter_map(|p| p.node).filter(|n| motion.tracks.iter().any(|t| t.node == *n)).map(|n| point(&places[n], [0.0; 3])).collect();
        (!spots.is_empty()).then(|| mul(spots.iter().fold([0.0; 3], |a, b| add(a, *b)), 1.0 / spots.len() as f32))
    }

    /// Frontmost displayed hit with barycentrically interpolated field coordinate.
    pub fn pick(&self, shot:Shot,xy:[f32;2],hidden:&dyn Fn(usize)->bool,plane:[f32;4])->Option<(V3,usize,f32)> {
        let places=self.motion.as_ref().map(|m|m.places(shot.at)).unwrap_or_default();
        let mut look=shot.look;
        if shot.follow {look.center=self.heart(&places).unwrap_or(look.center)}
        let stood:Vec<M4>=self.units.iter().zip(shot.stands).map(|(u,s)|s.place(u.middle())).collect();
        let back=shot.eye.axes()[2];
        let mut best=None;
        let mut depth=f32::MIN;
        for (i,part) in self.parts.iter().enumerate().filter(|(i,_)|!hidden(*i)){
            let place=part.node.map(|n|&places[n]).or_else(||stood.get(part.unit)).unwrap_or(&ONE);
            for (j,t) in part.points[..part.made(shot.at)].chunks_exact(3).enumerate(){
                let p=[0,1,2].map(|n|point(place,t[n]));
                let [a,b,c]=p.map(|v|look.spot(shot.eye,[shot.width as f32,shot.height as f32],v));
                let det=|a:[f32;2],b:[f32;2],c:[f32;2]|(a[0]-c[0])*(b[1]-c[1])-(a[1]-c[1])*(b[0]-c[0]);
                let area=det(a,b,c);
                if area.abs()<1e-10 {continue}
                let weights=[det(b,c,xy)/area,det(c,a,xy)/area,det(a,b,xy)/area];
                if weights.iter().any(|&x|x<0.){continue}
                let hit=std::array::from_fn(|k|(0..3).map(|n|p[n][k]*weights[n]).sum());
                let d=dot(hit,back);
                if d>depth && dot(hit,[plane[0],plane[1],plane[2]])+plane[3]<=0.{
                    let value=(0..3).map(|n|part.uvs.get(j*3+n).map_or(0.,|uv|uv[0])*weights[n]).sum();
                    depth=d;best=Some((hit,i,value));
                }
            }
        }
        best
    }
    /// The middle and the size of a part that stands still, in metres with z up.
    pub fn built(&self, name: &str) -> Option<[V3; 2]> {
        if self.motion.is_some() { return None; }
        let (low, high) = self.parts.iter().filter(|p| p.name == name).flat_map(|p| &p.points).fold(([f32::MAX; 3], [f32::MIN; 3]), |(a, b), p| (std::array::from_fn(|i| a[i].min(p[i])), std::array::from_fn(|i| b[i].max(p[i]))));
        let [x, y, z] = std::array::from_fn(|i| (low[i] + high[i]) / 2.0);
        (low[0] <= high[0]).then(|| [[x, -z, y], [high[0] - low[0], high[2] - low[2], high[1] - low[1]]])
    }
    /// Where a part is at a moment, how it is turned and how large it is, in the axes that its file was written in: metres and degrees.
    pub fn stands(&self, name: &str, at: f32) -> Option<[V3; 3]> {
        let motion = self.motion.as_ref()?;
        let own: Vec<&Part> = self.parts.iter().filter(|p| p.name == name).collect();
        let places = motion.places(at);
        let (first, top) = (places[own.first()?.node?], motion.order.first()?.0);
        // A recording stands on a node that turns it upright; any other file is Y-up, which CAD calls Z.
        let back = if self.upright { let m = places[top]; [[m[0], m[1], m[2]], [m[4], m[5], m[6]], [m[8], m[9], m[10]]].map(unit_of) } else { [[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]] };
        let told = |v: V3| back.map(|axis| dot(axis, v));
        let across = [0, 4, 8].map(|i| [first[i], first[i + 1], first[i + 2]]);
        let [x, y, z] = across.map(|v| told(unit_of(v)));
        let turn = if x[2].abs() < 0.999_999 { [y[2].atan2(z[2]), (-x[2]).clamp(-1.0, 1.0).asin(), x[1].atan2(x[0])] } else { [0.0, (-x[2]).clamp(-1.0, 1.0).asin(), (-y[0]).atan2(y[1])] };
        let (low, high) = own.iter().flat_map(|p| &p.points).fold(([f32::MAX; 3], [f32::MIN; 3]), |(a, b), p| (std::array::from_fn(|i| a[i].min(p[i])), std::array::from_fn(|i| b[i].max(p[i]))));
        Some([told([first[12], first[13], first[14]]), turn.map(f32::to_degrees), std::array::from_fn(|i| (high[i] - low[i]) * dot(across[i], across[i]).sqrt())])
    }
    /// Straight-alpha RGBA, `width` by `height`.
    pub fn draw(&self, hidden: &dyn Fn(usize) -> bool, shot: Shot) -> Vec<u8> {
        self.section(hidden,shot,[0.;4])
    }
    pub fn section(&self, hidden: &dyn Fn(usize) -> bool, shot: Shot, plane:[f32;4]) -> Vec<u8> {
        let Shot { eye, look, stands, width, height, wire, at, follow, .. } = shot;
        let places = self.motion.as_ref().map(|m| m.places(at)).unwrap_or_default();
        let center = if follow { self.heart(&places).unwrap_or(look.center) } else { look.center };
        // What is left of the width has its middle further left.
        let center = add(center, mul(eye.axes()[0], (look.aside[1] - look.aside[0]) * width as f32 / 2.0 / look.scale(eye.zoom, [width as f32, height as f32])));
        let stood: Vec<M4> = self.units.iter().zip(stands).map(|(u, s)| s.place(u.middle())).collect();
        if let Some(pixels) = render::draw(self, shot, &places, &stood, center, plane, hidden) {
            return pixels;
        }
        let [right, up, back] = eye.axes();
        let scale = look.scale(eye.zoom, [width as f32, height as f32]);
        let (mx, my) = (width as f32 / 2.0, height as f32 / 2.0);
        let key = unit_of(add(add(mul(right, -0.45), mul(up, 0.75)), mul(back, 0.8)));
        let fill = unit_of(add(add(mul(right, 0.9), mul(up, -0.1)), mul(back, 0.45)));
        let half = unit_of(add(key, back));
        let mut shown: Vec<(&Part, V3, Vec<Corner>)> = self.parts.iter().enumerate().filter(|(i, _)| !hidden(*i)).map(|(_, part)| {
            let place = part.node.map(|n| &places[n]).or_else(|| stood.get(part.unit));
            // shortcut: without a graphics card a picked part is tinted, with no line around it and no glass; draw both here once somebody works that way.
            let tint = if shot.shines(&part.name) { add(mul(part.color, 0.4), mul(CONTOUR, 0.6)) } else { part.color };
            let corners = part.points[..part.made(at)].iter().zip(&part.normals).enumerate().map(|(i, (p, n))| {
                let d = sub(place.map_or(*p, |m| point(m, *p)), center);
                let n = &place.map_or(*n, |m| unit_of(direction(m, *n))); // a place can also make it larger
                // Both sides are lit; opaque interior faces step down slightly for depth separation.
                let front = dot(*n, back) >= 0.0;
                let n = if front { *n } else { mul(*n, -1.0) };
                let side = if front || part.clear { 1.0 } else { 0.58 };
                Corner {
                    section: dot([plane[0],plane[1],plane[2]],add(d,center))+plane[3],
                    x: mx + dot(d, right) * scale,
                    y: my - dot(d, up) * scale,
                    // A reference ghost in the same place as the real part stays behind it instead of flickering through.
                    z: dot(d, back) - if part.clear && part.reference() { self.radius * 0.004 } else { 0.0 },
                    light: (0.28 + 0.62 * dot(n, key).max(0.0) + 0.24 * dot(n, fill).max(0.0)) * side,
                    shine: 0.22 * dot(n, half).max(0.0).powi(36) * side,
                    uv: part.uvs.get(i).copied().unwrap_or_default(),
                }
            }).collect();
            (part, tint, corners)
        }).collect();
        shown.sort_by_key(|(part, ..)| part.clear);

        let mut out = vec![0u8; width * height * 4];
        let threads = std::thread::available_parallelism().map_or(4, |n| n.get()).min(8);
        let rows = height.div_ceil(threads).max(1);
        std::thread::scope(|scope| {
            for (band, pixels) in out.chunks_mut(rows * width * 4).enumerate() {
                let shown = &shown;
                scope.spawn(move || {
                    let (top, count) = (band * rows, pixels.len() / width / 4);
                    let mut depth = vec![f32::MIN; width * count];
                    let paint = |clear: bool, pixels: &mut [u8], depth: &mut [f32]| for (part, tint, corners) in shown.iter().filter(|(p, ..)| p.clear == clear) {
                        for t in corners.chunks_exact(3) {
                            triangle(t, part, *tint, wire, top, count, width, pixels, depth);
                        }
                    };
                    paint(false, pixels, &mut depth);
                    // What you can see through is one layer over the rest, however many surfaces it has.
                    if shown.last().is_some_and(|(p, ..)| p.clear) {
                        let mut over = vec![0u8; pixels.len()];
                        paint(true, &mut over, &mut depth);
                        for (under, over) in pixels.chunks_exact_mut(4).zip(over.chunks_exact(4)).filter(|(_, o)| o[3] > 0) {
                            let k = if under[3] == 0 { 255 } else { CLEAR };
                            for i in 0..3 { under[i] = ((under[i] as u32 * (255 - k) + over[i] as u32 * k) / 255) as u8; }
                            under[3] = under[3].max(CLEAR as u8);
                        }
                    }
                });
            }
        });
        out
    }
}

/// How solid something see-through is, out of 255.
const CLEAR: u32 = 90;

#[allow(clippy::too_many_arguments)]
fn triangle(t: &[Corner], part: &Part, tint: V3, wire: bool, top: usize, count: usize, width: usize, pixels: &mut [u8], depth: &mut [f32]) {
    let [a, b, c] = [&t[0], &t[1], &t[2]];
    let area = (b.x - a.x) * (c.y - a.y) - (c.x - a.x) * (b.y - a.y);
    if area == 0.0 || !area.is_finite() {
        return;
    }
    let low = |f: fn(&Corner) -> f32| f(a).min(f(b)).min(f(c));
    let high = |f: fn(&Corner) -> f32| f(a).max(f(b)).max(f(c));
    let (x0, x1) = (low(|p| p.x).floor().max(0.0) as usize, (high(|p| p.x).ceil().max(0.0) as usize).min(width));
    let (y0, y1) = (low(|p| p.y).floor().max(top as f32) as usize, (high(|p| p.y).ceil().max(0.0) as usize).min(top + count));
    let edges = [(b, c), (c, a), (a, b)].map(|(p, q)| ((q.x - p.x).hypot(q.y - p.y)).max(1e-6));
    let skin = part.skin.as_deref().map(|s| (s, s.level([a.uv, b.uv, c.uv], area)));
    for y in y0..y1 {
        for x in x0..x1 {
            let (px, py) = (x as f32 + 0.5, y as f32 + 0.5);
            let u = ((b.x - px) * (c.y - py) - (c.x - px) * (b.y - py)) / area;
            let v = ((c.x - px) * (a.y - py) - (a.x - px) * (c.y - py)) / area;
            let w = 1.0 - u - v;
            if u < 0.0 || v < 0.0 || w < 0.0 || a.section*u+b.section*v+c.section*w>0. {
                continue;
            }
            // Distance to the nearest edge in pixels: a barycentric weight times its height.
            if wire && [u, v, w].iter().zip(edges).all(|(k, edge)| k * area.abs() / edge > 0.8) {
                continue;
            }
            let at = (y - top) * width + x;
            let z = u * a.z + v * b.z + w * c.z;
            if z <= depth[at] {
                continue;
            }
            depth[at] = z;
            let light = u * a.light + v * b.light + w * c.light;
            let shine = u * a.shine + v * b.shine + w * c.shine;
            let pixel = &mut pixels[at * 4..at * 4 + 4];
            let under = skin.map_or([1.0; 3], |(s, level)| s.at(level, [0, 1].map(|i| u * a.uv[i] + v * b.uv[i] + w * c.uv[i])));
            for i in 0..3 {
                pixel[i] = encode(tint[i] * under[i] * light + shine);
            }
            pixel[3] = 255;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const FRONT: Shot = Shot { eye: Eye { turn: 0.0, tilt: 0.0, zoom: 1.0 }, look: Look { center: [0.0; 3], reach: 1.0, aside: [0.0; 2] }, stands: &[], width: 64, height: 64, wire: false, at: 0.0, follow: false, lit: &[], xray: false, dense: 1.0 };

    /// One triangle facing +Z under a node that moves and doubles it.
    fn glb(extra: &str) -> Vec<u8> {
        film(extra, "")
    }
    /// The same with more in the file, such as a motion: seconds 0 and 2 are number 2, the way 0 to 4 along X is number 3.
    fn film(extra: &str, more: &str) -> Vec<u8> {
        let mut bin = Vec::new();
        for v in [[0.0f32, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]] {
            v.iter().for_each(|f| bin.extend(f.to_le_bytes()));
        }
        for i in [0u16, 1, 2, 0] {
            bin.extend(i.to_le_bytes());
        }
        for v in [0.0f32, 2.0, 0.0, 0.0, 0.0, 4.0, 0.0, 0.0] {
            bin.extend(v.to_le_bytes());
        }
        let mut json = format!(r#"{{"scene":0,"scenes":[{{"nodes":[0]}}],"nodes":[{{"name":"plate","children":[1],"translation":[10,0,0]}},{{"mesh":0,"scale":[2,2,2]{extra}}}],
            "meshes":[{{"primitives":[{{"attributes":{{"POSITION":0}},"indices":1}}]}}],
            "accessors":[{{"bufferView":0,"componentType":5126,"count":3}},{{"bufferView":1,"componentType":5123,"count":3}},
                {{"bufferView":2,"componentType":5126,"count":2}},{{"bufferView":3,"componentType":5126,"count":2}}],
            "bufferViews":[{{"byteLength":36}},{{"byteOffset":36,"byteLength":8}},{{"byteOffset":44,"byteLength":8}},{{"byteOffset":52,"byteLength":24}}]{more}}}"#).into_bytes();
        while json.len() % 4 != 0 {
            json.push(b' ');
        }
        let mut out = b"glTF\x02\0\0\0\0\0\0\0".to_vec();
        for (kind, body) in [(b"JSON", &json), (b"BIN\0", &bin)] {
            out.extend((body.len() as u32).to_le_bytes());
            out.extend(kind);
            out.extend(body);
        }
        out
    }

    #[test]
    fn parts_keep_their_place_and_name() {
        let model = read(&glb("")).unwrap();
        assert_eq!((model.parts.len(), model.triangles(), model.parts[0].name.as_str()), (1, 1, "plate"));
        assert_eq!(model.parts[0].points, [[10.0, 0.0, 0.0], [12.0, 0.0, 0.0], [10.0, 2.0, 0.0]]);
    }

    #[test]
    fn a_part_is_there_once_it_is_made_and_the_chosen_one_stands_out() {
        let way = r#","animations":[{"channels":[{"sampler":0,"target":{"node":0,"path":"translation"}}],"samplers":[{"input":2,"output":3}]}]"#;
        let m = read(&film(r#","extras":{"grows":{"at":[1.0],"count":[3]}}"#, way)).unwrap();
        let picked = ["plate".to_owned()];
        let shot = Shot { look: m.look(Way::Together, &[], FRONT.eye, [64.0; 2]), follow: true, ..FRONT };
        let seen = |shot: Shot| m.draw(&|_| false, shot).chunks_exact(4).filter(|p| p[3] > 0).count();
        assert_eq!((m.parts[0].made(0.5), m.parts[0].made(1.0)), (0, 3));
        assert!(seen(shot) == 0 && seen(Shot { at: 1.5, ..shot }) > 0);
        let color = |lit| m.draw(&|_| false, Shot { at: 1.5, lit, ..shot }).chunks_exact(4).find(|p| p[3] == 255).map(|p| [p[0], p[1]]).unwrap();
        let ([red, _], [r, g]) = (color(&[]), color(&picked));
        assert!(r > g && r > red, "{red} {r} {g}");
    }

    /// Pictures of a film: OV_FILM=print.glb OV_TIMES=0,5.5,12 [OV_LIT="Outer wall"] [OV_EYE=turn,tilt,zoom] [OV_HIDE=a,b], next to the file.
    #[test]
    #[ignore = "Provide OV_FILM"]
    fn film_frames() {
        let told = |name: &str| std::env::var(name).unwrap_or_default();
        let list = |name: &str| told(name).split(',').filter(|v| !v.is_empty()).map(str::to_owned).collect::<Vec<_>>();
        let (file, lit, hide) = (std::path::PathBuf::from(told("OV_FILM")), list("OV_LIT"), list("OV_HIDE"));
        let begun = std::time::Instant::now();
        let m = read(&std::fs::read(&file).unwrap()).unwrap();
        println!("read in {:.2?}, {} triangles in {} parts", begun.elapsed(), m.triangles(), m.parts.len());
        let mut eye = Eye::default();
        if let [turn, tilt, zoom] = list("OV_EYE").iter().map(|v| v.parse().unwrap()).collect::<Vec<f32>>()[..] { eye = Eye { turn, tilt, zoom }; }
        for at in list("OV_TIMES") {
            let shot = Shot { eye, look: m.look(Way::Together, &[], eye, [1600.0, 1000.0]), width: 1600, height: 1000, at: at.parse().unwrap(), lit: &lit, ..FRONT };
            let hidden = |i: usize| hide.contains(&m.parts[i].name);
            m.draw(&hidden, shot);
            let begun = std::time::Instant::now();
            let mut rgba = m.draw(&hidden, shot);
            println!("{at} s drawn in {:.2?}", begun.elapsed());
            for p in rgba.chunks_exact_mut(4) { let k = u32::from(p[3]); for (c, ground) in p.iter_mut().zip([23u32, 24, 27]) { *c = ((u32::from(*c) * k + ground * (255 - k)) / 255) as u8; } p[3] = 255; }
            let out = file.with_extension(format!("{at}.png"));
            let _ = std::fs::remove_file(&out);
            crate::capture::write(&out, 1, |_| Some((1600, 1000, rgba.clone()))).unwrap();
        }
    }

    #[test]
    fn picking_and_sections_share_the_camera(){
        let m=read(&glb("")).unwrap();
        let shot=Shot{look:m.look(Way::Together,&[],FRONT.eye,[64.;2]),..FRONT};
        let hit=[10.7,0.3,0.];
        let xy=shot.look.spot(shot.eye,[64.;2],hit);
        let (p,i,_)=m.pick(shot,xy,&|_|false,[0.;4]).unwrap();
        assert_eq!(i,0);
        assert!(dot(sub(p,hit),sub(p,hit))<1e-9);
        assert!(m.pick(shot,xy,&|_|true,[0.;4]).is_none());
        let plane=[1.,0.,0.,-10.5];
        assert!(m.pick(shot,xy,&|_|false,plane).is_none());
        let pixels=m.section(&|_|false,shot,plane);
        let n=pixels.chunks_exact(4).filter(|p|p[3]>0).count();
        assert!((350..450).contains(&n),"section covers {n} pixels");
        assert_eq!(pixels,m.section(&|_|false,shot,plane));
    }

    #[test]
    fn it_draws_what_faces_the_viewer_and_hides_on_request() {
        let model = read(&glb("")).unwrap();
        let look = model.look(Way::Together, &[], FRONT.eye, [64.0; 2]);
        let covered = |hidden: bool| model.draw(&|_| hidden, Shot { look, ..FRONT }).chunks(4).filter(|p| p[3] > 0).count();
        // Its legs are 2 / 1.4142 * 0.46 * 64 = 41.6 pixels and cross 42 pixel centres: 42 + 41 + ... + 1.
        assert_eq!(covered(false), 42 * 43 / 2);
        assert_eq!(covered(true), 0);
    }

    const MOVES: &str = r#","animations":[{"channels":[{"sampler":0,"target":{"node":1,"path":"translation"}}],"samplers":[{"input":2,"output":3}],
        "extras":{"times":[0,2],"signals":[{"name":"Error (mm)","values":[1,null],"limit":"<= 5"},{"name":"Cut short","values":[1]}]}}]"#;

    #[test]
    fn a_motion_moves_its_part_and_brings_its_signals() {
        let model = read(&film("", MOVES)).unwrap();
        let motion = model.motion.as_ref().unwrap();
        assert_eq!((motion.length, motion.signals.len(), motion.signals[0].limit.as_str()), (2.0, 1, "<= 5"));
        // Half way: 10 from the plate, 2 of the 4 along the way.
        assert_eq!(point(&motion.places(1.0)[1], [1.0, 0.0, 0.0]), [14.0, 0.0, 0.0]);
        assert_eq!(motion.places(9.0)[1][12], 14.0);
        // From 10 to 14 + 2 wide, so the whole way is in the view; following it keeps it still.
        assert_eq!(model.center[0], 13.0);
        let front = Shot { look: model.look(Way::Together, &[], FRONT.eye, [64.0; 2]), ..FRONT };
        assert_ne!(model.draw(&|_| false, front), model.draw(&|_| false, Shot { at: 2.0, ..front }));
        assert_eq!(model.draw(&|_| false, Shot { follow: true, ..front }), model.draw(&|_| false, Shot { follow: true, at: 2.0, ..front }));
    }

    #[test]
    fn a_recording_tells_each_stream_at_its_own_moments() {
        let more = MOVES.replace(r#""extras":{"#, r#""extras":{"images":[{"name":"camera","times":[0,1],"files":["a.jpg","b.jpg"]},{"name":"cut","times":[0],"files":[]}],
            "logs":[{"name":"events","times":[1],"levels":["WARN"],"texts":["Slip"]}],"facts":{"mass_g":48},"steps":{"name":"step","rate":10,"first":5},"#)
            .replace(r#"{"name":"Cut short""#, r#"{"name":"torque/1","of":"torque","unit":"Nm","times":[0,1,2],"values":[1,2,3]},{"name":"Cut short""#);
        let model = read(&film("", &more)).unwrap();
        let motion = model.motion.as_ref().unwrap();
        assert_eq!(motion.signals.iter().map(|s| (s.unit.as_str(), s.times.len())).collect::<Vec<_>>(), [("mm", 2), ("Nm", 3)]);
        assert_eq!((motion.film.images.len(), motion.film.logs[0].texts[0].as_str(), motion.film.steps, motion.film.facts.len()), (1, "Slip", Some((10.0, 5.0)), 1));
        // Y-up in the file, Z-up as told: the leg along Y is the height.
        let [spot, turn, size] = model.stands("plate", 1.0).unwrap();
        assert_eq!((spot, size), ([12.0, 0.0, 0.0], [2.0, 2.0, 0.0]));
        assert!((turn[0].abs() - 90.0).abs() < 1e-3 && turn[1].abs() < 1e-3 && turn[2].abs() < 1e-3, "{turn:?}");
    }

    #[test]
    fn a_part_stands_where_its_pose_puts_it() {
        let model = read(&glb("")).unwrap();
        // Laid flat, the plate in the X-Y plane is turned to lie on the table, seen from above.
        let poses = crate::teardown::poses(&model.units, Way::Flat, 1.0);
        let place = Stand::from(&poses[0]).place(model.units[0].middle());
        let at: Vec<V3> = model.parts[0].points.iter().map(|p| point(&place, *p)).collect();
        assert!(at.iter().all(|p| p[1].abs() < 1e-5 && p[0].abs() < 1.0 + 1e-5 && p[2].abs() < 1.0 + 1e-5), "{at:?}");
        // On the way there it starts and ends exactly, and never shrinks.
        let from = Stand::from(&crate::teardown::poses(&model.units, Way::Together, 1.0)[0]);
        let to = Stand::from(&poses[0]);
        for (k, end) in [(0.0, from), (1.0, to)] { let now = from.towards(to, k, 3.0); assert!((0..3).all(|i| (now.at[i] - end.at[i]).abs() < 1e-5) && (0..4).all(|i| (now.turn[i] - end.turn[i]).abs() < 1e-5)); }
        assert!((from.towards(to, 0.5, 3.0).turn.iter().map(|v| v * v).sum::<f32>() - 1.0).abs() < 1e-5);
        let eye = Eye { turn: 0.0, tilt: 1.48, zoom: 1.0 };
        let look = model.look(Way::Flat, &poses, eye, [200.0, 100.0]);
        for p in at { let [x, y] = look.spot(eye, [200.0, 100.0], p); assert!((0.0..200.0).contains(&x) && (0.0..100.0).contains(&y)); }
    }

    #[test]
    fn equal_parts_share_a_name() {
        for (name, bare) in [("Screw M2x9 3", "Screw M2x9"), ("Screw (12)", "Screw"), ("Foot_2", "Foot"), ("Lid", "Lid"), ("Case (top)", "Case (top)")] { assert_eq!(unnumbered(name), bare); }
    }

    #[test]
    fn a_picture_is_read_where_it_lies() {
        let skin = Skin::new(2, 2, [[255, 0, 0, 255], [0, 255, 0, 255], [0, 0, 255, 255], [255; 4]].concat());
        assert_eq!((skin.at(0, [0.0, 0.0]), skin.at(0, [1.0, 0.0]), skin.at(0, [0.0, 1.0])), ([1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]));
        assert_eq!((skin.0.len(), &skin.0[1].2[..]), (2, &[127, 127, 127, 255][..]));
    }

    #[test]
    fn broken_files_are_refused_not_crashed_on() {
        let whole = glb("");
        for cut in 0..whole.len() {
            let _ = read(&whole[..cut]);
        }
        let whole = film("", MOVES);
        for cut in (0..whole.len()).step_by(3) {
            let _ = read(&whole[..cut]);
        }
        assert!(read(b"not a model").is_err());
        assert!(read(&glb(r#","children":[0]"#)).is_ok());
    }

    #[test]
    fn translucent_ghost_renders_with_opaque_inside() {
        let model = read(&glb("")).unwrap();
        let pts = model.parts[0].points.clone();
        let norms = model.parts[0].normals.clone();
        // Put a larger translucent ghost behind/around the opaque triangle.
        let ghost_pts: Vec<V3> = pts.iter().map(|p| [p[0] + 0.5, p[1], p[2] + 0.1]).collect();
        let model = model.ghost(&ghost_pts, &norms, &[0, 1, 2]);
        assert!(model.is_clear(1));
        let look = model.look(Way::Together, &[], FRONT.eye, [64.0; 2]);
        let px = model.draw(&|_| false, Shot { look, ..FRONT });
        let translucent = px.chunks_exact(4).filter(|p| p[3] > 20 && p[3] < 200).count();
        let opaque = px.chunks_exact(4).filter(|p| p[3] == 255).count();
        assert!(translucent > 50, "expected translucent ghost pixels, got {translucent}");
        assert!(opaque > 50, "expected opaque interior pixels, got {opaque}");
    }
}
