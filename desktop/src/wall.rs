//! Every simulation of a run side by side, or one of them in every run: seen from the same side, on the same scale, at the same moment.

use std::collections::HashMap;
use std::sync::Arc;
use std::time::{Duration, Instant};

use rune::{Drag, El, Phase, Pixels, ScrollSpec, SurfaceFit, TextStyle, col, el, icon, row, text};
use rune_kit::Checkbox;
use serde::Deserialize;
use serde_json::Value;

use crate::api::{self, Run, Stage, show};
use crate::bots::STILL;
use crate::look::*;
use crate::model::{Eye, Model, Shot};
use crate::results::load;
use crate::teardown::Way;
use crate::ui::*;
use crate::App;

/// What a simulation says about its picture (ovfield.py).
#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct Fact {
    name: String,
    unit: String,
    low: f32,
    high: f32,
    times: Vec<f32>,
    note: String,
    tool: String,
    method: String,
    magnify: Option<f32>,
    /// The most a point moves along one axis in a second, which 127 stands for.
    fastest: f32,
    /// Of a film: the colours it was drawn in, how many pictures go all round, and the angles above the horizon they were taken from.
    colors: Vec<String>,
    around: Option<Vec<f32>>,
}
pub struct Field {
    fact: Fact,
    points: Vec<[f32; 3]>,
    normals: Vec<[f32; 3]>,
    order: Vec<u32>,
    values: Vec<Vec<f32>>,
    moves: Vec<Vec<[f32; 3]>>,
    shapes: Vec<Shape>,
    /// Pictures the solver has drawn itself, as they are in the file: one for every time, then the last moment from all round.
    film: Vec<std::ops::Range<usize>>,
    bytes: Vec<u8>,
}
/// A surface with a shape of its own in one moment, left as it is in the file: place, value, normal, shade and velocity of a point in `step` bytes. Older files have twelve, without the last.
struct Shape {
    step: usize,
    points: std::ops::Range<usize>,
    order: std::ops::Range<usize>,
    start: [f32; 3],
    size: [f32; 3],
}

/// Domain-standard researcher colormaps: ParaView Coolwarm (signed), Inferno (thermal), FEA Rainbow (stress/deflection), CFD Turbo (Mach/velocity/pressure), Viridis (fallback).
const AMOUNT: [[u8; 3]; 7] = [[0x3b, 0x52, 0x8b], [0x2c, 0x72, 0x8e], [0x21, 0x91, 0x8c], [0x28, 0xae, 0x80], [0x5e, 0xc9, 0x62], [0xad, 0xdc, 0x30], [0xfd, 0xe7, 0x25]];
const SIGNED: [[u8; 3]; 5] = [[0x21, 0x66, 0xac], [0x67, 0xa9, 0xcf], [0xd8, 0xdc, 0xe2], [0xef, 0x8a, 0x62], [0xb2, 0x18, 0x2b]];
const THERMAL: [[u8; 3]; 5] = [[0x1b, 0x0c, 0x41], [0x78, 0x1c, 0x6d], [0xcf, 0x44, 0x46], [0xfb, 0x9a, 0x06], [0xfc, 0xff, 0xa4]];
const FEA: [[u8; 3]; 5] = [[0x1d, 0x4e, 0xd8], [0x02, 0x84, 0xc7], [0x10, 0xb9, 0x81], [0xea, 0xb3, 0x08], [0xef, 0x44, 0x44]];
const CFD: [[u8; 3]; 7] = [[0x24, 0x29, 0x82], [0x1e, 0x6b, 0xd6], [0x1c, 0xb8, 0xe0], [0x2d, 0xe0, 0x94], [0xa8, 0xee, 0x3b], [0xf8, 0xa6, 0x23], [0xdc, 0x34, 0x14]];

fn palette_for(name: &str, unit: &str) -> &'static [[u8; 3]] {
    let n = name.to_ascii_lowercase();
    let u = unit.trim().to_ascii_lowercase();
    if n.contains("temp") || n.contains("heat") || n.contains("thermal") || matches!(u.as_str(), "k" | "°c" | "c") {
        &THERMAL
    } else if n.contains("stress") || n.contains("strain") || n.contains("deflect") || n.contains("displace") || n.contains("mode") || matches!(u.as_str(), "mpa" | "gpa" | "mm") {
        &FEA
    } else if n.contains("mach") || n.contains("speed") || n.contains("vel") || n.contains("flow") || n.contains("press") || matches!(u.as_str(), "m/s" | "pa" | "kpa") {
        &CFD
    } else {
        &AMOUNT
    }
}

/// Zero has to be in the middle of a scale that goes both ways, and an amount that almost starts at zero does so there.
fn scale_for(low: f32, high: f32, name: &str, unit: &str) -> (f32, f32, &'static [[u8; 3]]) {
    if low < 0.0 && high > 0.0 && (-low).min(high) > 0.05 * (high - low) {
        let most = (-low).max(high);
        return (-most, most, &SIGNED);
    }
    (if low > 0.0 && low < 0.05 * high { 0.0 } else { low }, if high > low { high } else { low + 1.0 }, palette_for(name, unit))
}
#[cfg(test)]
fn scale(low: f32, high: f32) -> (f32, f32, &'static [[u8; 3]]) {
    scale_for(low, high, "", "")
}
/// The colours of a scale from left to right, and downwards the same ones in ever deeper shade.
fn ramp(colors: &[[u8; 3]]) -> Vec<u8> {
    let line: Vec<u8> = (0..256).flat_map(|i| {
        let at = i as f32 / 255.0 * (colors.len() - 1) as f32;
        let k = (at as usize).min(colors.len() - 2);
        let mix = |c: usize| (f32::from(colors[k][c]) + (f32::from(colors[k + 1][c]) - f32::from(colors[k][c])) * (at - k as f32)) as u8;
        [mix(0), mix(1), mix(2), 255]
    }).collect();
    (0..SHADES).flat_map(|k| line.iter().enumerate().map(move |(i, v)| if i % 4 == 3 { *v } else { shaded(*v, 1.0 - k as f32 / (SHADES - 1) as f32) })).collect()
}

const SHADES: usize = 16;
/// Where in the picture of `ramp` a shade from 0 to 1 is.
fn shade(k: f32) -> f32 { (0.5 + k * (SHADES - 1) as f32) / SHADES as f32 }
/// A share of the light, which is not the same share of the number on the screen.
fn shaded(v: u8, k: f32) -> u8 { (f32::from(v) * k.powf(1.0 / 2.2)) as u8 }

/// The two solver samples around a position on the shared timeline.
fn interval(times: &[f32], t: f32) -> (usize, usize, f32, f32) {
    let last = times.len() - 1;
    let now = times[0] + (times[last] - times[0]) * t.clamp(0.0, 1.0);
    let i = times.partition_point(|v| *v <= now).saturating_sub(1).min(last.saturating_sub(1));
    let j = (i + 1).min(last);
    let k = if times[j] > times[i] { ((now - times[i]) / (times[j] - times[i])).clamp(0.0, 1.0) } else { 0.0 };
    (i, j, k, now)
}

fn sample_step(times: &[f32], at: f32, forward: bool) -> f32 {
    let last = times.len() - 1;
    let duration = times[last] - times[0];
    if duration <= 0.0 { return 0.0; }
    let (i, j, k, _) = interval(times, at);
    let next = if forward { if k > 1.0 - 1e-4 { (j + 1).min(last) } else { j } }
        else if k < 1e-4 { i.saturating_sub(1) } else { i };
    (times[next] - times[0]) / duration
}

impl Field {
    fn read(bytes: Vec<u8>) -> Option<Field> {
        let size = u32::from_le_bytes(bytes.get(12..16)?.try_into().ok()?) as usize;
        let doc: Value = serde_json::from_slice(bytes.get(20..20usize.checked_add(size)?)?).ok()?;
        let part = |i: &Value| -> Option<std::ops::Range<usize>> {
            let view = &doc["bufferViews"][i.as_u64()? as usize];
            let at = (28 + size).checked_add(view["byteOffset"].as_u64()? as usize)?;
            let end = at.checked_add(view["byteLength"].as_u64()? as usize)?;
            (end <= bytes.len()).then_some(at..end)
        };
        let range = |i: &Value| part(&doc["accessors"][i.as_u64()? as usize]["bufferView"]);
        let words = |i: &Value| -> Option<Vec<[u8; 4]>> { Some(bytes[range(i)?].chunks_exact(4).map(|b| [b[0], b[1], b[2], b[3]]).collect()) };
        let floats = |i: &Value| Some(words(i)?.into_iter().map(f32::from_le_bytes).collect::<Vec<_>>());
        let spots = |i: &Value| Some(floats(i)?.chunks_exact(3).map(|p| [p[0], p[1], p[2]]).collect::<Vec<_>>());
        let made = &doc["meshes"][0]["primitives"][0];
        let of = &made["attributes"];
        let fact: Fact = serde_json::from_value(doc["asset"]["extras"]["field"].clone()).ok()?;
        let count = fact.times.len();
        if count == 0 || fact.times.windows(2).any(|t| t[1] < t[0]) || fact.colors.len() == 1 { return None; }
        if let Some(a) = &fact.around {
            if a.len() < 2 || a[0] < 1.0 || a[0].fract() != 0.0 || a[0] > doc["images"].as_array()?.len() as f32 { return None; }
        }
        let three = |v: &Value| -> Option<[f32; 3]> { let v = v.as_array().filter(|v| v.len() == 3)?; Some(std::array::from_fn(|i| v[i].as_f64().unwrap_or(0.0) as f32)) };
        let shapes = doc["nodes"].as_array()?.iter().skip(1).map(|node| {
            let own = &doc["meshes"][node["mesh"].as_u64()? as usize]["primitives"][0];
            let step = doc["bufferViews"][doc["accessors"][own["attributes"]["POSITION"].as_u64()? as usize]["bufferView"].as_u64()? as usize]["byteStride"].as_u64().unwrap_or(12) as usize;
            let shape = Shape { step: Some(step).filter(|s| matches!(s, 12 | 16))?, points: range(&own["attributes"]["POSITION"])?, order: range(&own["indices"])?, start: three(&node["translation"])?, size: three(&node["scale"])? };
            let n = shape.points.len() / step;
            bytes[shape.order.clone()].chunks_exact(4).all(|b| (u32::from_le_bytes([b[0], b[1], b[2], b[3]]) as usize) < n).then_some(shape)
        }).collect::<Option<Vec<_>>>()?;
        let film = doc["images"].as_array().into_iter().flatten().map(|i| part(&i["bufferView"])).collect::<Option<Vec<_>>>()?;
        let mut field = Field {
            shapes, film, bytes: Vec::new(),
            points: spots(&of["POSITION"])?, normals: spots(&of["NORMAL"])?, order: words(&made["indices"])?.into_iter().map(u32::from_le_bytes).collect(),
            values: (0..count).map_while(|i| floats(&of[format!("_FIELD_{i}")])).collect(), moves: (0..count).map_while(|i| spots(&of[format!("_MOVE_{i}")])).collect(), fact,
        };
        let n = field.points.len();
        let shown = if !field.film.is_empty() { field.film.len() - field.fact.around.as_deref().map_or(0, |a| a.first().map_or(0, |n| *n as usize * (a.len() - 1))).min(field.film.len()) }
            else if field.shapes.is_empty() { field.values.len() } else { field.shapes.len() };
        let fits = n > 0 && count > 0 && field.normals.len() == n && shown == count && field.values.iter().all(|v| v.len() == n) && field.order.iter().all(|i| (*i as usize) < n)
            && (field.moves.is_empty() || field.moves.len() == count && field.moves.iter().all(|m| m.len() == n));
        if !field.shapes.is_empty() || !field.film.is_empty() { field.bytes = bytes; }
        fits.then_some(field)
    }
    /// The moment at `t`, 0 to 1, coloured from `low` to `high`. `less` takes movement back that was drawn too large.
    fn at(&self, t: f32, (low, high, colors): (f32, f32, &[[u8; 3]]), less: f32) -> Option<Model> {
        let times = &self.fact.times;
        let (i, j, k, now) = interval(times, t);
        // There is nothing between two shapes, so it is always the nearest one, carried along by its own air.
        let which = if k >= 0.5 { j } else { i };
        if let Some(shape) = self.shapes.get(which) {
            let since = (now - times[which]) * self.fact.fastest / 127.0;
            let part = |b: &[u8], i: usize| f32::from(u16::from_le_bytes([b[i], b[i + 1]])) / 65535.0;
            let data = &self.bytes[shape.points.clone()];
            let points: Vec<[f32; 3]> = data.chunks_exact(shape.step).map(|b| std::array::from_fn(|i| shape.start[i] + part(b, i * 2) * shape.size[i] + b.get(12 + i).map_or(0.0, |v| f32::from(*v as i8) * since))).collect();
            let normals: Vec<[f32; 3]> = data.chunks_exact(shape.step).map(|b| std::array::from_fn(|i| f32::from(b[8 + i] as i8) / 127.0)).collect();
            let own = |v: f32| self.fact.low + v * (self.fact.high - self.fact.low);
            let amounts: Vec<[f32; 2]> = data.chunks_exact(shape.step).map(|b| [((own(part(b, 6)) - low) / (high - low)).clamp(0.002, 0.998), shade(f32::from(b[11]) / 127.0)]).collect();
            let order: Vec<u32> = self.bytes[shape.order.clone()].chunks_exact(4).map(|b| u32::from_le_bytes([b[0], b[1], b[2], b[3]])).collect();
            return Model::coloured(&self.frame(), &points, &normals, &order, &amounts, ramp(colors)).map(|m| m.around(&self.points, &self.normals, &self.order));
        }
        let mix = |a: f32, b: f32| a + (b - a) * k;
        let lit = shade(0.0);
        let amounts: Vec<[f32; 2]> = self.values[i].iter().zip(&self.values[j]).map(|(a, b)| [((mix(*a, *b) - low) / (high - low)).clamp(0.002, 0.998), lit]).collect();
        let moved: Option<Vec<[f32; 3]>> = self.moves.get(i).zip(self.moves.get(j)).map(|(a, b)|
            self.points.iter().zip(a.iter().zip(b)).map(|(p, (a, b))| std::array::from_fn(|n| p[n] + mix(a[n], b[n]) * less)).collect());
        Model::coloured(&self.points, moved.as_deref().unwrap_or(&self.points), &self.normals, &self.order, &amounts, ramp(colors))
    }
    /// Which picture of a film is seen: the one at `t`, or with a `look` the last moment from the side that is nearest to it.
    fn taken(&self, t: f32, look: Option<Eye>) -> usize {
        let count = self.fact.times.len();
        let (Some(eye), Some([many, tilts @ ..])) = (look, self.fact.around.as_deref()) else {
            let (i, j, k, _) = interval(&self.fact.times, t);
            return if k >= 0.5 { j } else { i };
        };
        let near = |v: f32| (v - 0.4 - eye.tilt).abs();
        let line = (0..tilts.len()).min_by(|a, b| near(tilts[*a]).total_cmp(&near(tilts[*b]))).unwrap_or(0);
        count + line * *many as usize + ((eye.turn / std::f32::consts::TAU * many).round() as i64).rem_euclid(*many as i64) as usize
    }
    /// That picture, or its middle when somebody has come closer.
    fn still(&self, which: usize, zoom: f32) -> Option<(u32, u32, Vec<u8>)> {
        let image = rune_jpeg::decode_rgba8(&self.bytes[self.film.get(which)?.clone()], Default::default()).ok()?;
        let (wide, high, mut rgba) = (image.info.width as u32, image.info.height as u32, image.pixels);
        if zoom <= 1.0 { return Some((wide, high, rgba)); }
        let [w, h] = [wide, high].map(|n| ((n as f32 / zoom.max(1.0)) as u32).max(1));
        let (left, top) = ((wide - w) / 2, (high - h) / 2);
        for y in 0..h {
            let at = (((top + y) * wide + left) * 4) as usize;
            rgba.copy_within(at..at + w as usize * 4, (y * w * 4) as usize);
        }
        rgba.truncate((w * h * 4) as usize);
        Some((w, h, rgba))
    }
    /// The colours of its scale.
    fn colors(&self, others: &[[u8; 3]]) -> Vec<[u8; 3]> {
        if self.fact.colors.is_empty() { return others.to_vec(); }
        self.fact.colors.iter().map(|c| std::array::from_fn(|i| c.get(1 + 2 * i..3 + 2 * i).and_then(|v| u8::from_str_radix(v, 16).ok()).unwrap_or(0))).collect()
    }
    /// What a picture is framed on: the body, and as much behind it as shows what it does to the air.
    fn frame(&self) -> [[f32; 3]; 2] {
        let low: [f32; 3] = std::array::from_fn(|i| self.points.iter().fold(f32::MAX, |a, p| a.min(p[i])));
        let high: [f32; 3] = std::array::from_fn(|i| self.points.iter().fold(f32::MIN, |a, p| a.max(p[i])));
        let Some(last) = self.shapes.last() else { return [low, high] };
        let long = (0..3).fold(0.0f32, |a, i| a.max(high[i] - low[i]));
        [std::array::from_fn(|i| low[i].min(last.start[i].max(low[i] - 0.1 * long))),
         std::array::from_fn(|i| high[i].max((last.start[i] + last.size[i]).min(high[i] + if i == 0 { 1.2 } else { 0.1 } * long)))]
    }
    /// A slice is looked at straight on, whichever way it lies.
    fn home(&self) -> Eye {
        let [low, high] = self.frame();
        let size: [f32; 3] = std::array::from_fn(|i| high[i] - low[i]);
        let thin = 0.01 * size.iter().map(|v| v * v).sum::<f32>().sqrt();
        let (turn, tilt) = if size[2] < thin { (0.0, 0.0) } else if size[0] < thin { (std::f32::consts::FRAC_PI_2, 0.0) } else if size[1] < thin { (0.0, 1.55) } else if !self.shapes.is_empty() || !self.film.is_empty() { (-0.6, 0.4) } else { (0.75, 0.45) };
        Eye { turn, tilt, zoom: 1.0 }
    }
}

/// One simulation of one run, and the picture it has written so far.
struct Tile {
    key: String,
    title: String,
    status: String,
    at: String,
    ended: Option<String>,
    /// Address and version of its picture.
    file: Option<(String, u64)>,
}

/// Only the latest image is retained. Time cannot invalidate a steady pressure map.
#[derive(Clone, Copy, PartialEq)]
enum Picture {
    Film { index: usize, zoom: f32 },
    Surface { at: f32, size: [usize; 2], look: Eye, low: f32, high: f32, less: f32 },
}

impl Picture {
    fn draw(self, field: &Field) -> Option<(u32, u32, Vec<u8>)> {
        match self {
            Self::Film { index, zoom } => field.still(index, zoom),
            Self::Surface { at, size: [w, h], look, low, high, less } => {
                let model = field.at(at, scale_for(low, high, &field.fact.name, &field.fact.unit), less)?;
                let home = field.home();
                let eye = Eye { turn: home.turn + look.turn, tilt: (home.tilt + look.tilt).clamp(-1.55, 1.55), zoom: look.zoom * 1.12 };
                let rgba = model.draw(&|_| false, Shot { eye, look: model.look(Way::Together, &[], eye, [w as f32, h as f32]), stands: &[], width: w, height: h, wire: false, at: 0.0, follow: false });
                Some((w as u32, h as u32, rgba))
            }
        }
    }
}

#[derive(Default)]
pub struct Wall {
    /// Which simulation is compared in every run; `None` shows all of this run.
    across: Option<String>,
    /// Then in every size that was tried in this run, instead of in every run.
    tries: bool,
    large: Option<String>,
    /// Films show their last moment from the side they were turned to, until time goes on.
    turned: bool,
    /// Every pane is turned by itself, or shares a scale with matching quantities.
    alone: bool,
    same_scale: bool,
    asked: HashMap<String, u64>,
    fields: HashMap<String, Result<Arc<Field>, String>>,
    panes: HashMap<String, [f32; 2]>,
    /// How everybody looks at their picture, measured from where it starts. The one without a name is shared.
    looks: HashMap<String, Eye>,
    pixels: HashMap<String, (Picture, Option<Pixels>)>,
    /// How far through their times they all are, 0 to 1.
    at: f32,
    playing: bool,
    started: bool,
    last: Option<Instant>,
    busy: bool,
    scheduled: bool,
    again: bool,
}
const STILLNESS: Eye = Eye { turn: 0.0, tilt: 0.0, zoom: 1.0 };
const TRIP: f32 = 5.0;

struct Work {
    step: String,
    title: String,
    status: String,
    at: String,
    ended: Option<String>,
}
/// What a run simulates: as planned, then as it is going, then whatever else has left a picture.
fn simulations(run: &Run) -> Vec<Work> {
    let parts = run.attempts.iter().rev().find(|a| a.stage == Some(Stage::Simulate) && !a.parts.is_empty()).map(|a| &a.parts);
    let mut found: Vec<Work> = match parts {
        Some(parts) => parts.iter().map(|p| Work { step: p.step.clone(), title: p.title.clone(), status: p.status.clone(), at: p.at.clone(), ended: p.ended.clone() }).collect(),
        None => run.steps.iter().filter(|s| s.kind == "simulate").map(|s| Work { step: show(&s.id), title: show(&s.title), status: s.status.as_str().unwrap_or("waiting").into(), at: String::new(), ended: None }).collect(),
    };
    for step in run.fields.keys() {
        // A single simulation writes simulation.glb, whatever its step is called.
        if step.is_empty() && found.len() == 1 {
            found[0].step.clear();
        } else if !found.iter().any(|f| f.step == *step) {
            // Another view of a planned simulation shares its result. Nothing has checked any other picture, so it claims none.
            let of = found.iter().find_map(|f| step.strip_prefix(&f.step).and_then(|s| s.strip_prefix('_')).filter(|_| !f.step.is_empty()).map(|view| (format!("{}: {}", f.title, view.replace('_', " ")), f.status.clone())));
            let (title, status) = of.unwrap_or_else(|| (if step.is_empty() { "Simulation".into() } else { step[..1].to_uppercase() + &step[1..].replace('_', " ") }, String::new()));
            found.push(Work { step: step.clone(), title, status, at: String::new(), ended: None });
        }
    }
    found
}
/// The opened run as the list of all runs has it: only there the pictures are named.
fn own(run: &Run) -> &Run {
    run.runs.iter().find(|r| r.id == run.id).unwrap_or(run)
}
pub fn picture(name: &str) -> bool {
    name.strip_prefix("simulation").and_then(|n| n.strip_suffix(".glb")).is_some_and(|n| n.is_empty() || n.starts_with('_'))
}
pub fn working(run: &Run) -> bool {
    run.status == "running" && run.stage.as_deref() == Some("simulate")
}
pub fn any(run: &Run) -> bool {
    (working(run) || !own(run).fields.is_empty()) && !simulations(own(run)).is_empty()
}

/// The sizes that were tried in this run and left pictures, the one that was built first.
fn tried(run: &Run) -> Vec<(&crate::api::Try, bool)> {
    let Some(search) = run.attempts.iter().rev().find_map(|a| a.search.as_ref()) else { return Vec::new() };
    let mut all: Vec<_> = search.designs.iter().filter(|d| !d.fields.is_empty()).map(|d| (d, search.best == Some(d.id))).collect();
    all.sort_by_key(|(_, built)| !built);
    all
}

fn tiles(w: &Wall, run: &Run) -> Vec<Tile> {
    let tile = |from: &Run, s: Work, title: String| {
        let name = if s.step.is_empty() { "simulation.glb".into() } else { format!("simulation_{}.glb", s.step) };
        Tile { key: format!("{}/{}", from.id, s.step), title, status: s.status, at: s.at, ended: s.ended, file: from.fields.get(&s.step).map(|v| (api::file_url(&from.id, &name, "files"), *v)) }
    };
    match &w.across {
        None => simulations(own(run)).into_iter().map(|s| { let title = s.title.clone(); tile(own(run), s, title) }).collect(),
        Some(step) if w.tries => tried(run).into_iter().filter(|(d, _)| d.fields.contains(step)).map(|(d, built)| Tile {
            key: format!("{}/{}/{step}", run.id, d.id), title: format!("{}: {}", if built { "Built".into() } else { format!("Design {}", d.id + 1) }, crate::flow::sizes(&d.params)), status: d.status.clone(), at: d.at.clone(), ended: d.ended.clone(),
            file: Some((api::file_url(&run.id, &format!("designs/{}/simulation{}{step}.glb", d.id, if step.is_empty() { "" } else { "_" }), "files"), d.ended.as_deref().and_then(seconds).unwrap_or(0) as u64)),
        }).collect(),
        Some(step) => run.runs.iter().flat_map(|r| simulations(r).into_iter().filter(|s| s.step == *step).map(|s| {
            tile(r, s, r.concept.as_ref().map_or(format!("Run {}", r.number), |c| format!("Run {}, {}", r.number, c.name)))
        }).collect::<Vec<_>>()).collect(),
    }
}
fn shown(w: &Wall, run: &Run) -> Vec<Tile> {
    let mut all = tiles(w, run);
    if let Some(i) = all.iter().position(|t| w.large.as_ref() == Some(&t.key)) { all = vec![all.swap_remove(i)]; }
    all
}
fn field<'a>(w: &'a Wall, t: &Tile) -> Option<&'a Arc<Field>> {
    t.file.as_ref()?;
    w.fields.get(&t.key)?.as_ref().ok()
}
/// The same quantity has the same scale in every pane, and its movement is enlarged alike, so that they can be compared.
fn alike(w: &Wall, all: &[Tile], fact: &Fact) -> (f32, f32, f32) {
    let mut out = (fact.low, fact.high, fact.magnify.unwrap_or(1.0));
    // The colours of a film are what they are.
    if !fact.colors.is_empty() { return out; }
    for f in all.iter().filter(|_| w.same_scale).filter_map(|t| field(w, t)).map(|f| &f.fact).filter(|f| f.colors.is_empty() && f.name == fact.name && f.unit == fact.unit) {
        out = (out.0.min(f.low), out.1.max(f.high), out.2.min(f.magnify.unwrap_or(out.2)));
    }
    out
}

fn here(s: &App) -> Option<&Run> {
    s.run.as_ref().filter(|r| !s.motion.here && s.tab.views() && crate::viewer::walled(&s.results, r))
}

/// Reads the pictures that are new, however many come at once.
pub fn sync(s: &mut App) {
    let Some(run) = here(s) else { return };
    for t in tiles(&s.results.wall, run) {
        let Some((url, mark)) = t.file else { continue };
        if s.results.wall.asked.insert(t.key.clone(), mark) == Some(mark) { continue; }
        load(s, move || api::get_bytes(&url).and_then(|b| Field::read(b).ok_or_else(|| "This result could not be read.".into())).map(Arc::new), move |s, found| {
            let w = &mut s.results.wall;
            if w.asked.get(&t.key) != Some(&mark) { return; }
            // A half-solved one that cannot be read is not worth losing the last good one for.
            if found.is_ok() || !w.fields.contains_key(&t.key) {
                w.pixels.remove(&t.key);
                w.fields.insert(t.key, found);
            }
            if !w.started && w.fields.values().flatten().any(|f| f.fact.times.len() > 1) {
                (w.started, w.playing, w.last) = (true, !s.results.wait && !STILL.load(std::sync::atomic::Ordering::Relaxed), None);
            }
            paint(s);
        });
    }
}

fn advance(s: &mut App) {
    let w = &mut s.results.wall;
    if !w.playing || w.scheduled { return; }
    w.scheduled = true;
    s.away(|| std::thread::sleep(Duration::from_millis(12)), |s, ()| {
        let w = &mut s.results.wall;
        w.scheduled = false;
        if !w.playing { return; }
        let passed = w.last.replace(Instant::now()).map_or(0.0, |t| t.elapsed().as_secs_f32().min(0.25));
        w.at = (w.at + passed / TRIP).fract();
        paint(s);
    });
}

/// Draws all panes beside the interface, at the same time, and the next moment as soon as these are there.
fn paint(s: &mut App) {
    if s.results.wall.busy {
        s.results.wall.again = true;
        return;
    }
    let Some(run) = here(s) else { s.results.wall.last = None; return };
    let w = &s.results.wall;
    let all = shown(w, run);
    let jobs: Vec<_> = all.iter().filter_map(|t| {
        let pane = w.panes.get(&t.key).copied().filter(|p| p[0] > 4.0 && p[1] > 4.0).or_else(|| s.results.wait.then_some([640.0, 260.0]))?;
        let field = field(w, t)?.clone();
        let look = w.looks.get(if w.alone { t.key.as_str() } else { "" }).copied().unwrap_or(STILLNESS);
        let picture = if field.film.is_empty() {
            let (low, high, most) = alike(w, &all, &field.fact);
            let less = most / field.fact.magnify.unwrap_or(1.0);
            let size = pane.map(|v| (v * if w.playing { 1.0 } else { 2.0 }).min(4096.0) as usize);
            let at = if field.fact.times.len() == 1 { 0.0 } else { w.at };
            Picture::Surface { at, size, look, low, high, less }
        } else {
            Picture::Film { index: field.taken(w.at, w.turned.then_some(look)), zoom: look.zoom.max(1.0) }
        };
        if w.pixels.get(&t.key).is_some_and(|(old, _)| *old == picture) { return None; }
        Some((t.key.clone(), field, picture))
    }).collect();
    if jobs.is_empty() {
        if all.iter().filter_map(|t| field(w, t)).any(|f| f.fact.times.len() > 1) { advance(s); }
        else { s.results.wall.last = None; }
        return;
    }
    s.results.wall.busy = true;
    load(s, move || std::thread::scope(|scope| {
        let hands: Vec<_> = jobs.into_iter().map(|(key, field, picture)| scope.spawn(move || {
            let image = picture.draw(&field);
            (key, field, picture, image)
        })).collect();
        hands.into_iter().filter_map(|h| h.join().ok()).collect::<Vec<_>>()
    }), |s, done| {
        let w = &mut s.results.wall;
        for (key, source, picture, image) in done {
            if w.fields.get(&key).is_some_and(|f| f.as_ref().is_ok_and(|current| Arc::ptr_eq(current, &source))) {
                w.pixels.insert(key, (picture, image.map(|(width, height, rgba)| Pixels::from_rgba(width, height, rgba))));
            }
        }
        w.busy = false;
        if std::mem::take(&mut w.again) { paint(s); } else { advance(s); }
    });
}

fn chip(words: &str, on: bool) -> El {
    row().key(words.to_owned()).h(26.0).px(12.0).center().radius(13.0).role("button").a11y_selected(on).label(words.to_owned()).fill(if on { SURFACE_3 } else { GROUND }).hover_fill(if on { SURFACE_3 } else { SURFACE_2 })
        .child(text(words.to_owned()).font(TextStyle::new(12.0, if on { 500.0 } else { 400.0 })).color(if on { INK } else { INK_3 }))
}

pub fn wall(s: &App, run: &Run) -> El {
    let w = &s.results.wall;
    let (every, all) = (tiles(w, run).len(), shown(w, run));
    let several = run.runs.iter().filter(|r| !r.fields.is_empty()).count() > 1;
    let mut steps: Vec<(String, String)> = Vec::new();
    for s in run.runs.iter().flat_map(simulations) { if !steps.iter().any(|(step, _)| *step == s.step) { steps.push((s.step, s.title)); } }
    let pick = |across: Option<String>, tries: bool| move |s: &mut App| { let w = &mut s.results.wall; (w.across, w.tries, w.large, w.same_scale) = (across.clone(), tries, None, across.is_some()); sync(s); paint(s); };
    let mut bar = row().w_full().min_h(42.0).px(12.0).gap(4.0).center_y();
    let (first, sizes) = (w.across.clone().or_else(|| steps.first().map(|s| s.0.clone())), tried(run).len());
    if several || sizes > 0 { bar = bar.child(chip("This run", w.across.is_none()).on_press(pick(None, false))); }
    if sizes > 0 { bar = bar.child(chip(&format!("{sizes} sizes tried"), w.across.is_some() && w.tries).on_press(pick(first.clone(), true))); }
    if several { bar = bar.child(chip("All runs", w.across.is_some() && !w.tries).on_press(pick(first, false))); }
    bar = bar.child(el().grow(1.0));
    if every > 1 {
        bar = bar.child(Checkbox::new(!w.alone).label("Turn together").on_toggle(|s: &mut App| { s.results.wall.alone ^= true; paint(s); }).build(kit()))
            .child(el().w(8.0)).child(Checkbox::new(w.same_scale).label("Same scale").on_toggle(|s: &mut App| { s.results.wall.same_scale ^= true; paint(s); }).build(kit()));
    }
    let which = w.across.as_ref().map(|now| row().key("which").w_full().h(34.0).px(12.0).pb(8.0).gap(4.0).center_y().scroll_x().children(steps.iter().map(|(step, title)| chip(title, now == step).on_press(pick(Some(step.clone()), w.tries)))));
    let across = if all.len() == 1 { 1 } else { ((s.results.width - 16.0) / if s.results.beside { 200.0 } else { 320.0 }).floor().clamp(1.0, 4.0).min(all.len() as f32) as usize };
    // Four belong in a square, not three above one.
    let across = if all.len() == 4 && across == 3 { 2 } else { across };
    let mut grid = col().w_full().grow(1.0).min_h(0.0).px(12.0).pb(12.0).gap(8.0).scroll(ScrollSpec { stick_bottom: false });
    for (n, line) in all.chunks(across).enumerate() {
        let last = (n + 1) * across >= all.len();
        let mut lane = row().w_full().grow(1.0).min_h(236.0).gap(8.0);
        for (i, t) in line.iter().enumerate() { lane = lane.child(window(s, &all, t, every > 1, last && i + 1 == across && !s.results.beside)); }
        grid = grid.child(lane.children((line.len()..across).map(|_| el().grow(1.0).flex_basis(0.0))));
    }
    let samples = all.iter().rev().filter_map(|t| field(w, t)).map(|f| &f.fact.times).filter(|t| t.len() > 1).max_by_key(|t| t.len());
    col().w_full().h_full().child(bar).children(which).child(grid).children(samples.map(|times| time(w, times)))
}

fn clock(t: &Tile) -> String {
    seconds(&t.at).map_or_else(String::new, |from| crate::flow::lasted(t.ended.as_deref().and_then(seconds).unwrap_or_else(crate::flow::now) - from))
}

/// `corner`: the bot of Learn sits there.
fn window(s: &App, all: &[Tile], t: &Tile, several: bool, corner: bool) -> El {
    let w = &s.results.wall;
    let found = t.file.as_ref().and_then(|_| w.fields.get(&t.key));
    let large = w.large.is_some();
    let key = t.key.clone();
    let (body_title, test_title) = match t.title.split_once(" · ").or_else(|| t.title.split_once(": ")) {
        Some((b, rest)) => (b.to_owned(), rest.to_owned()),
        None => (t.title.clone(), String::new()),
    };
    let head = col().w_full().pl(12.0).pr(6.0).py(6.0).gap(2.0)
        .child(row().w_full().gap(4.0).center_y()
            .child(text(body_title).font(TextStyle::new(if large { 14.0 } else { 12.0 }, 600.0)).color(INK).truncate().min_w(0.0).grow(1.0))
            .child(row().gap(1.0).center_y()
                .children((!t.status.is_empty()).then(|| if s.results.beside && all.len() > 1 { result_mark(&t.status, clock(t)) } else { result_time(&t.status, clock(t)) }))
                .children(several.then(|| icon_button(if large { &GRID } else { &EXPAND }, if large { "Show all" } else { "Enlarge" })
                    .on_press(move |s: &mut App| { let w = &mut s.results.wall; w.large = if w.large.is_some() { None } else { Some(key.clone()) }; paint(s); })))))
        .children((!test_title.is_empty()).then(|| text(test_title).font(TextStyle::new(if large { 12.0 } else { 11.0 }, 400.0)).color(INK_3).truncate().min_w(0.0)));
    let (own, one, two) = (t.key.clone(), t.key.clone(), t.key.clone());
    let mut pane = el().key("pane").w_full().grow(1.0).min_h(0.0).clip_soft(0.0).label(format!("{}. Drag to turn it, scroll to zoom.", t.title))
        .on_layout(move |s: &mut App, [_, _, wide, high]| if s.results.wall.panes.insert(own.clone(), [wide, high]) != Some([wide, high]) { paint(s); });
    match found {
        Some(Ok(_)) => {
            let films = all.iter().filter(|other| !w.alone || other.key == t.key).filter_map(|t| field(w, t)).any(|f| f.fact.around.is_some());
            let look = |w: &Wall, key: &str| w.looks.get(if w.alone { key } else { "" }).copied().unwrap_or(STILLNESS);
            let put = |s: &mut App, key: &str, eye: Eye| { let w = &mut s.results.wall; w.looks.insert(if w.alone { key.to_owned() } else { String::new() }, eye); paint(s); };
            pane = pane.cursor(rune::Cursor::Grab).on_drag(move |s: &mut App, d: &mut Drag, _: &mut rune::Tx| {
                let eye = look(&s.results.wall, &one);
                match d.phase {
                    Phase::Down => d.data_xy = [eye.turn, eye.tilt],
                    Phase::Move => { if films { let w = &mut s.results.wall; (w.turned, w.playing, w.at) = (true, false, 1.0); } put(s, &one, Eye { turn: d.data_xy[0] - d.dx * 0.009, tilt: (d.data_xy[1] + d.dy * 0.009).clamp(-3.0, 3.0), ..eye }) }
                    Phase::Up => {}
                }
            }).on_wheel(move |s: &mut App, e, _| { let eye = look(&s.results.wall, &two); put(s, &two, Eye { zoom: (eye.zoom * (e.dy * 0.002).exp()).clamp(0.3, 20.0), ..eye }); true })
                .children(w.pixels.get(&t.key).map(|(_, p)| {
                    let area = el().pin(Some(0.0), Some(0.0), Some(0.0), Some(0.0)).inert();
                    if let Some(p) = p { area.pixels_fit(p, SurfaceFit::Fit) }
                    else { area.center().child(say("Frame unavailable", 12.0, FAIL)) }
                }));
        }
        Some(Err(e)) => pane = pane.center().child(say(e.clone(), 12.0, FAIL)),
        None => pane = pane.center().child(say(match t.status.as_str() { _ if t.file.is_some() => "Loading", "running" => "Solving", "waiting" => "Waits for its turn", _ => "It left no picture." }, 12.0, INK_4)),
    }
    let foot = found.and_then(|f| f.as_ref().ok()).map(|f| {
        let fact = &f.fact;
        let (low, high, most) = alike(w, all, fact);
        let (low, high, colors) = if fact.colors.is_empty() { scale_for(low, high, &fact.name, &fact.unit) } else { (low, high, &AMOUNT[..]) };
        let colors = f.colors(colors);
        let number = |v: f32| mono(if v.abs() < 1e-6 * (high - low).abs().max(1.0) { "0".into() } else { api::number(f64::from(v)) }, 10.0, INK_3);
        let line = (0..48).map(|i| {
            let at = i as f32 / 47.0 * (colors.len() - 1) as f32;
            let k = (at as usize).min(colors.len() - 2);
            let c: [u8; 3] = std::array::from_fn(|n| (f32::from(colors[k][n]) + (f32::from(colors[k + 1][n]) - f32::from(colors[k][n])) * (at - k as f32)) as u8);
            let band = el().grow(1.0).h_full().fill(rune::Color::srgb_u8(c[0], c[1], c[2]));
            let is_zero = low < 0.0 && high > 0.0 && i == (-low / (high - low) * 48.0).round() as usize;
            let is_tick = if large { matches!(i, 12 | 24 | 36) } else { i == 24 };
            if is_zero {
                band.border_sides([0.0, 0.0, 0.0, 2.0], INK).help(format!("0 {}", fact.unit))
            } else if is_tick {
                band.border_sides([0.0, 0.0, 0.0, 2.0], INK)
            } else { band }
        });
        let stamp = (!w.playing && fact.times.len() > 1 && matches!(fact.unit.as_str(), "m/s" | "Pa")).then(|| {
            let now = if f.film.is_empty() { interval(&fact.times, w.at).3 } else { fact.times[f.taken(w.at, None)] };
            format!("{} s", api::number(f64::from(now)))
        });
        let ticks: Vec<f32> = if large { (0..5).map(|i| low + (high - low) * i as f32 / 4.0).collect() } else { vec![low, 0.5 * (low + high), high] };
        let mut tick_row = row().w_full().center_y();
        for (i, v) in ticks.iter().enumerate() {
            if i > 0 { tick_row = tick_row.child(el().grow(1.0)); }
            tick_row = tick_row.child(number(*v));
        }
        let unit_lbl = if fact.unit.is_empty() { String::new() } else { format!("({})", fact.unit) };
        let short_cond = (!fact.note.is_empty() && fact.note.len() <= 28 && !fact.note.contains("step ") && !fact.note.contains("points")).then(|| fact.note.clone());
        let more: Vec<String> = [stamp.clone(), short_cond, Some(most).filter(|m| fact.magnify.is_some() && *m != 1.0).map(|m| format!("×{}", api::number(f64::from(m))))].into_iter().flatten().collect();
        let small = s.results.beside && all.len() > 1;
        let detail = large.then(|| {
            let tool = if fact.tool.is_empty() { "OpenVertical Solver" } else { &fact.tool };
            let method = if fact.method.is_empty() { &fact.note } else { &fact.method };
            col().w_full().mt(4.0).px(10.0).py(7.0).gap(3.0).radius(8.0).fill(SURFACE_2).border(1.0, LINE)
                .child(row().w_full().gap(8.0).child(say("Solver:", 10.0, INK_4)).child(say(tool, 11.0, INK)))
                .children((!method.is_empty()).then(|| row().w_full().gap(8.0).child(say("Method:", 10.0, INK_4)).child(say(method, 11.0, INK_2).min_w(0.0).grow(1.0))))
        });
        col().w_full().pl(12.0).pr(if corner { 72.0 } else { 12.0 }).pt(5.0).pb(9.0).gap(4.0)
            .child(row().w_full().h(7.0).radius(3.5).clip_rounded(3.5).children(line))
            .child(tick_row)
            .child(row().w_full().gap(5.0).center_y().child(say(fact.name.clone(), 11.0, INK_2)).children((!unit_lbl.is_empty()).then(|| mono(unit_lbl, 10.0, INK_4)))
                .child(el().grow(1.0)).children((!small && !large).then(|| say(more.join(" · "), 10.0, INK_4))))
            .children(detail)
    });
    col().key(t.key.clone()).grow(1.0).flex_basis(0.0).min_w(0.0).h_full().radius(12.0).clip_rounded(12.0).fill(SURFACE_1).border(1.0, LINE).child(head).child(pane).children(foot)
}

/// One time line for all panes: each goes through its own times from first to last.
fn time(w: &Wall, times: &[f32]) -> El {
    let (i, j, k, _) = interval(times, w.at);
    let current = if k >= 0.5 { j } else { i };
    let label = if w.turned { "Final view".to_owned() } else { format!("{} / {}", current + 1, times.len()) };
    let back = sample_step(times, w.at, false);
    let ahead = sample_step(times, w.at, true);
    let step = move |s: &mut App, forward| {
        let w = &mut s.results.wall;
        (w.at, w.playing, w.turned) = (if forward { ahead } else { back }, false, false);
        paint(s);
    };
    let play = el().key("play").size(30.0, 30.0).radius(15.0).center().fill(INK).hover_fill(INK_2).label(if w.playing { "Pause" } else { "Play" }).child(icon(if w.playing { &PAUSE } else { &PLAY }, 14.0).color(GROUND))
        .on_press(|s: &mut App| { let w = &mut s.results.wall; (w.playing, w.last, w.turned) = (!w.playing, None, false); paint(s); });
    let line = row().key("time").grow(1.0).min_w(0.0).h(24.0).center_y().cursor(rune::Cursor::ResizeEw).focusable(true).role("slider").label("Time, from the first to the last moment of every simulation").a11y_value(format!("{:.0} percent", w.at * 100.0))
        .on_drag(|s: &mut App, d: &mut Drag, _| { let w = &mut s.results.wall; (w.at, w.playing, w.turned) = ((d.x / d.w.max(1.0)).clamp(0.0, 1.0), false, false); paint(s); })
        .on_key(move |s: &mut App, e, _| {
            let forward = match e.key { rune::Key::Left => false, rune::Key::Right => true, _ => return false };
            step(s, forward);
            true
        })
        .child(row().w_full().h(4.0).radius(2.0).clip_rounded(2.0).fill(SURFACE_3).child(el().h_full().grow(w.at.max(0.001)).flex_basis(0.0).fill(COPPER)).child(el().grow((1.0 - w.at).max(0.001)).flex_basis(0.0)));
    row().w_full().h(48.0).px(14.0).gap(8.0).center_y().fill(SURFACE_0).border_sides([1.0, 0.0, 0.0, 0.0], LINE).child(play)
        .child(icon_button(&CHEVRON_LEFT, "Previous sample").on_press(move |s: &mut App| step(s, false)))
        .child(icon_button(&CHEVRON_RIGHT, "Next sample").on_press(move |s: &mut App| step(s, true)))
        .child(line).children((!w.playing).then(|| mono(label, 11.0, INK_3)))
}

/// For headless pictures: `OPENVERTICAL_VIEW=simulations,all` compares the runs, and OPENVERTICAL_T is the moment, 0 to 1.
#[cfg(debug_assertions)]
pub fn picked(w: &mut Wall, how: Option<&str>) {
    // "simulations,tried:heat" compares the sizes that were tried.
    w.tries = how.is_some_and(|h| h.starts_with("tried:"));
    w.across = how.filter(|h| !h.is_empty()).map(|h| h.trim_start_matches("tried:").to_owned());
    w.at = std::env::var("OPENVERTICAL_T").ok().and_then(|t| t.parse().ok()).unwrap_or(1.0);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn scales_start_where_they_mean_something() {
        assert_eq!((scale(0.01, 3.0).0, scale(25.0, 45.0).0, scale(2.0, 2.0).1), (0.0, 25.0, 3.0));
        let both = scale(-2.2, 1.0);
        assert_eq!((both.0, both.1, both.2.len()), (-2.2, 2.2, 5));
        assert_eq!(scale(-0.001, 5.0).2.len(), 7);
    }

    #[test]
    fn irregular_solver_steps_are_reachable_in_both_directions() {
        let times = [2.0, 2.25, 3.5, 4.0];
        assert_eq!(sample_step(&times, 0.0, false), 0.0);
        assert_eq!(sample_step(&times, 0.0, true), 0.125);
        assert_eq!(sample_step(&times, 0.125, true), 0.75);
        assert_eq!(sample_step(&times, 0.75, false), 0.125);
        assert_eq!(sample_step(&times, 1.0, true), 1.0);
        assert_eq!(sample_step(&times, 1.0, false), 0.75);
        assert_eq!(sample_step(&[1.0], 1.0, true), 0.0);
        let mut field = Field::read(changing(None)).unwrap();
        field.fact.times = times.to_vec();
        assert_eq!(field.taken(0.1, None), 1);
        assert_eq!(field.taken(0.8, None), 2);
    }

    /// As ovfield.shapes writes it: a still body, then in every moment another surface around it. Without `step` as older files are.
    fn changing(step: Option<usize>) -> Vec<u8> {
        let mut body: Vec<u8> = [[0f32; 3], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]].iter().chain(&[[0.0, 0.0, 1.0]; 3]).flatten().flat_map(|v| v.to_le_bytes()).collect();
        body.extend([0u32, 1, 2].iter().flat_map(|v| v.to_le_bytes()));
        for (x, y, v) in [(0u16, 0u16, 0u16), (65535, 0, 65535), (0, 65535, 65535)] {
            body.extend([x, y, 0, v].iter().flat_map(|v| v.to_le_bytes()));
            body.extend([0u8, 0, 127, if step.is_some() { 127 } else { 0 }]);
            if step.is_some() { body.extend([127u8, 0, 0, 0]); }
        }
        let own = |mesh: u8, x: f32| serde_json::json!({"mesh": mesh, "translation": [x, 0.0, 0.0], "scale": [2.0, 1.0, 1.0]});
        let doc = serde_json::json!({"asset": {"extras": {"field": {"name": "Speed", "low": 0.0, "high": 4.0, "times": [0.0, 1.0], "shapes": true, "fastest": 2.0}}},
            "nodes": [{"mesh": 0}, own(1, 1.0), own(1, 3.0)], "accessors": [{"bufferView": 0}, {"bufferView": 1}, {"bufferView": 2}, {"bufferView": 3}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": 2}]}, {"primitives": [{"attributes": {"POSITION": 3}, "indices": 2}]}],
            "bufferViews": [{"byteOffset": 0, "byteLength": 36}, {"byteOffset": 36, "byteLength": 36}, {"byteOffset": 72, "byteLength": 12}, {"byteOffset": 84, "byteLength": 3 * step.unwrap_or(12), "byteStride": step}]}).to_string();
        let mut file = vec![0u8; 12];
        file.extend((doc.len() as u32).to_le_bytes());
        file.extend([0; 4]);
        file.extend(doc.bytes());
        file.extend([0; 8]);
        file.extend(&body);
        file
    }
    #[test]
    fn surfaces_that_change_are_read_and_drawn() {
        let mut file = changing(None);
        let field = Field::read(file.clone()).unwrap();
        assert_eq!((field.shapes.len(), field.frame()), (2, [[0.0, 0.0, 0.0], [2.2, 1.0, 0.1]]));
        assert_eq!(field.at(0.9, scale(0.0, 4.0), 1.0).unwrap().parts.len(), 2);
        file.truncate(file.len() - 4);
        assert!(Field::read(file).is_none());
    }

    /// A quarter of a second after the first moment, at 2 m/s, everything is half a metre further.
    #[test]
    fn surfaces_move_with_their_air_and_have_shade() {
        let field = Field::read(changing(Some(16))).unwrap();
        let at = |t: f32| field.at(t, scale(0.0, 4.0), 1.0).unwrap().first_corner();
        assert_eq!((at(0.0), at(0.25)), (([1.0, 0.0, 0.0], [0.002, 1.0 - 0.5 / 16.0]), ([1.5, 0.0, 0.0], [0.002, 1.0 - 0.5 / 16.0])));
        let dark = ramp(&AMOUNT);
        assert!(dark.len() == 256 * SHADES * 4 && dark[dark.len() - 4..] == [0, 0, 0, 255] && dark[..3] == [0x3b, 0x52, 0x8b]);
    }

    /// Two moments and then the last one from four sides at two heights. The smallest JPEG there is stands for each.
    #[test]
    fn a_film_is_seen_in_time_and_from_all_round() {
        let mut file = changing(None);
        let size = u32::from_le_bytes(file[12..16].try_into().unwrap()) as usize;
        let mut doc: Value = serde_json::from_slice(&file[20..20 + size]).unwrap();
        doc["nodes"].as_array_mut().unwrap().truncate(1);
        doc["images"] = vec![serde_json::json!({"bufferView": 0, "mimeType": "image/jpeg"}); 10].into();
        doc["asset"]["extras"]["field"]["around"] = serde_json::json!([4, 0.4, 1.3]);
        doc["asset"]["extras"]["field"]["colors"] = serde_json::json!(["#00007f", "#7f0000"]);
        let told = doc.to_string();
        file.splice(12..20 + size, (told.len() as u32).to_le_bytes().into_iter().chain([0; 4]).chain(told.bytes()));
        let field = Field::read(file.clone()).unwrap();
        let eye = |turn, tilt| Some(Eye { turn, tilt, zoom: 1.0 });
        assert_eq!([field.taken(0.0, None), field.taken(1.0, None), field.taken(0.0, eye(0.0, 0.0)), field.taken(0.0, eye(-1.5, 0.1)), field.taken(0.0, eye(1.6, 0.9))], [0, 1, 2, 5, 7]);
        assert_eq!((field.colors(&AMOUNT), field.still(0, 1.0).is_none()), (vec![[0, 0, 127], [127, 0, 0]], true));
        doc["images"].as_array_mut().unwrap().pop();
        let told = doc.to_string();
        let size = u32::from_le_bytes(file[12..16].try_into().unwrap()) as usize;
        file.splice(12..20 + size, (told.len() as u32).to_le_bytes().into_iter().chain([0; 4]).chain(told.bytes()));
        assert!(Field::read(file).is_none());
    }

    /// Exercise the same JPEG decoder the viewer uses, without checking in a 45 MB fixture.
    #[test]
    #[ignore = "Generate the XLB wing with envs/xlb/wing.py first"]
    fn xlb_wing_replay() {
        let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../runs/run_xlb_wing/120/simulation_wing.glb");
        let field = Field::read(std::fs::read(path).unwrap()).expect("read XLB film");
        assert_eq!(field.fact.unit, "m/s");
        assert_eq!((field.fact.times.len(), field.film.len()), (180, 288));
        assert!(field.fact.times.windows(2).all(|ts| ts[0] < ts[1]));
        assert_eq!(field.taken(1.0, None), 179);
        let (_, _, full) = field.still(0, 1.0).unwrap();
        let (w, h, crop) = field.still(0, 2.0).unwrap();
        assert_eq!((w, h, crop.len()), (640, 360, 640 * 360 * 4));
        for (y, row) in crop.chunks_exact(640 * 4).enumerate() {
            let begin = ((180 + y) * 1280 + 320) * 4;
            assert_eq!(row, &full[begin..begin + 640 * 4]);
        }
        for i in 0..field.film.len() {
            let (width, height, pixels) = field.still(i, 1.0).expect("decode XLB frame");
            assert_eq!((width, height), (1280, 720));
            assert!(pixels.chunks_exact(4).any(|p| p[2] > 128), "empty frame {i}");
        }
    }

    #[test]
    fn a_simulation_is_found_before_it_has_left_anything_and_after() {
        let run: Run = serde_json::from_str(r#"{"id":"a","status":"running","stage":"simulate","steps":[{"id":"heat","title":"Heat","kind":"simulate"},{"id":"x","title":"Part","kind":"design"}],"runs":[
            {"id":"a","number":1,"steps":[{"id":"heat","title":"Heat","kind":"simulate"}],"fields":{"air_flow":7}},{"id":"b","number":2,"steps":[],"fields":{"heat":9},"concept":{"name":"Thin"}}],
            "loop":[{"stage":"simulate","search":{"best":1,"designs":[{"id":0,"params":{"plate_mm":3},"status":"failed","fields":["heat"]},{"id":1,"params":{"plate_mm":8},"status":"passed","fields":["heat"]},{"id":2}]}}]}"#).unwrap();
        let mut w = Wall::default();
        let told = |w: &Wall| tiles(w, &run).iter().map(|t| (t.title.clone(), t.file.as_ref().map(|f| f.1))).collect::<Vec<_>>();
        assert!(any(&run));
        assert_eq!(told(&w), [("Heat".to_owned(), None), ("Air flow".to_owned(), Some(7))]);
        assert_eq!(tiles(&w, &run)[1].status, "", "a picture nobody planned or checked is not passed");
        w.across = Some("heat".into());
        assert_eq!(told(&w), [("Run 1".to_owned(), None), ("Run 2, Thin".to_owned(), Some(9))]);
        w.tries = true;
        assert_eq!(tiles(&w, &run).iter().map(|t| t.title.as_str()).collect::<Vec<_>>(), ["Built: Plate 8 mm", "Design 1: Plate 3 mm"]);
        assert!(picture("simulation_heat.glb") && picture("simulation.glb") && !picture("simulations.glb") && !picture("cad.glb"));
    }
}
