//! The loop as one line from the goal to the result. What fails goes back above it; the work itself hangs below it as cards (flow.rs).

use rune::{Color, El, Icon, LineCap, LoopSpec, Path, ScrollSpec, Shape, TextStyle, Tx, canvas, col, el, icon, row, text};
use rune_kit::{Canvas, ZoomPan, zoom_pan::ZoomPanView};
use serde_json::Value;

use crate::App;
use crate::api::{Attempt, Outcome, Row, Run, Stage, show};
use crate::bots;
use crate::flow::{self, CARD, Card, Flow, HEAD, LINE as Y, Mark, NODE, PER_LINE, ROW, W, Wire, named, place, sized, spent, stale, try_words};
use crate::look::*;
use crate::ui::*;

/// Where the line begins and ends.
const GOAL: f32 = 46.0;
const RESULT: f32 = W - GOAL;
const GATE: f32 = 56.0;
const WIDE: f32 = NODE[0];
const HIGH: f32 = NODE[1];
fn edge() -> Color { INK.alpha(0.18) }
fn wire() -> Color { INK_4.alpha(0.8) }

/// One way back in the loop, and whether work has taken it.
#[derive(Debug, PartialEq)]
struct Back {
    from: Stage,
    to: Stage,
    count: usize,
    live: bool,
    fixed: bool,
}

fn last(run: &Run, stage: Stage) -> Option<usize> {
    run.attempts.iter().rposition(|a| a.is(stage))
}
fn passed(run: &Run, stage: Stage) -> bool {
    last(run, stage).is_some_and(|i| run.attempts[i].status == "passed")
}
fn backs(run: &Run) -> Vec<Back> {
    let mut out = Vec::new();
    for from in Stage::ALL {
        for to in Stage::ALL.into_iter().filter(|to| *to as u8 <= from as u8) {
            let taken = |a: &Attempt| a.is(from) && a.sent(to);
            let count = run.attempts.iter().filter(|a| taken(a)).count();
            if count == 0 {
                continue;
            }
            let latest = run.attempts.iter().rposition(taken);
            let live = latest.is_some_and(|i| i + 2 == run.attempts.len()) && run.attempts.last().is_some_and(|a| a.status == "running" && a.is(to));
            out.push(Back { from, to, count, live, fixed: passed(run, from) && last(run, from) > latest });
        }
    }
    out
}

/// The way back over one stage or more runs above the boxes: up, along and down. Each has a height of its own, so that no two lie on each other.
/// Its points, and where its note sits.
fn arch(from: Stage, to: Stage) -> (Vec<[f32; 2]>, [f32; 2]) {
    const R: f32 = 14.0;
    let (hops, top) = (from as u8 - to as u8, Y - HIGH / 2.0);
    let side = 46.0 - 13.0 * f32::from(hops);
    let (x1, x2) = (place(from) - side, place(to) + side);
    let y = top + 2.0 - 28.0 * f32::from(match hops { 1 => 1, 3 => 4, _ => 2 + to as u8 });
    let turn = |x: f32, from: f32| (0..=8).map(move |i| { let a = from + std::f32::consts::FRAC_PI_2 * i as f32 / 8.0; [x + R * a.cos(), y + R - R * a.sin()] });
    let mut line = vec![[x1, top]];
    line.extend(turn(x1 - R, 0.0));
    line.extend(turn(x2 + R, std::f32::consts::FRAC_PI_2));
    line.push([x2, top - 6.0]);
    (line, [(x1 + x2) / 2.0, y])
}
fn bent([a, b, c, d]: [[f32; 2]; 4]) -> Vec<[f32; 2]> {
    (0..=96).map(|i| { let t = i as f32 / 96.0; let u = 1.0 - t; [0, 1].map(|k| u * u * u * a[k] + 3.0 * u * u * t * b[k] + 3.0 * u * t * t * c[k] + t * t * t * d[k]) }).collect()
}
/// Pieces of a line, `on` long with `off` between them, `ahead` along the way.
fn dashes(mut shape: Shape, points: &[[f32; 2]], (on, off, ahead): (f32, f32, f32), width: f32, color: Color) -> Shape {
    // Every point with how far along the line it is.
    let mut line = vec![(0.0, points[0])];
    for p in &points[1..] {
        let (gone, q) = line[line.len() - 1];
        line.push((gone + (p[0] - q[0]).hypot(p[1] - q[1]), *p));
    }
    let long = line[line.len() - 1].0;
    let spot = |s: f32| {
        let i = line.partition_point(|(gone, _)| *gone < s).clamp(1, line.len() - 1);
        let ((from, p), (to, q)) = (line[i - 1], line[i]);
        let k = (s - from) / (to - from).max(1e-6);
        [p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k]
    };
    let mut start = ahead.rem_euclid(on + off) - on - off;
    while start < long {
        let (from, to) = (start.max(0.0), (start + on).min(long));
        if to > from { shape = shape.stroke_with(vec![spot(from), spot((from + to) / 2.0), spot(to)], false, width, LineCap::Butt, color); }
        start += on + off;
    }
    shape
}

/// At work: a light that runs around the box, as on a running n8n node.
fn spinning([w, h]: [f32; 2], radius: f32, color: Color) -> El {
    el().size(w, h).radius(radius).conic_gradient([0.5, 0.5], 0.0, [(0.0, color), (0.22, color), (0.38, color.alpha(0.3)), (0.68, color.alpha(0.3)), (0.9, color), (1.0, color)]).looping(LoopSpec::conic_angle(1.5))
}
/// Where the line enters or leaves a box.
fn handle(x: f32, y: f32) -> El {
    el().absolute(x - 5.5, y - 5.5).size(11.0, 11.0).radius(5.5).inert().fill(SURFACE_3).border(1.5, INK_4)
}

/// One worker in its box. The border says how it went, and a light runs around it while it works. `held`: its work hangs below it.
fn station(s: &App, run: &Run, stage: Stage, held: bool) -> El {
    let at = last(run, stage);
    let item = at.map(|i| &run.attempts[i]);
    let busy = item.is_some_and(|a| a.status == "running") && run.busy();
    let old = stale(run, stage);
    let status = item.map_or("", |a| a.status.as_str());
    let note = match item {
        Some(a) if busy => if a.attempt > 1 { format!("Round {}", a.attempt) } else { "Running".into() },
        _ if old => "Reruns next".into(),
        Some(a) if !a.rows.is_empty() => format!("{} of {} {}", share(a).0, share(a).1, if stage == Stage::Audit { "accepted" } else { "pass" }),
        Some(_) if status == "passed" => "Done".into(),
        Some(_) if status == "failed" => "Sent back".into(),
        Some(_) if status == "stopped" => "Stopped".into(),
        _ => stage.does().into(),
    };
    let ended = !busy && !old && ["passed", "failed"].contains(&status);
    // Some of what passed could not be tested here.
    let (color, sign) = if status != "passed" { (FAIL, &UNDO) } else if item.map(share).is_some_and(|(good, all)| good < all) { (WARN, &HALF) } else { (PASS, &CHECK) };
    let count = run.attempts.iter().filter(|a| a.is(stage)).count();
    let mut node = el().key(stage.label()).absolute(place(stage) - WIDE / 2.0, Y - HIGH / 2.0).size(WIDE, HIGH).label(format!("{}: {note}", stage.label()));
    if s.stage == Some(stage) { node = node.child(el().absolute(-7.0, -7.0).size(WIDE + 14.0, HIGH + 14.0).radius(19.0).inert().fill(INK.alpha(0.1))); }
    if busy { node = node.child(spinning([WIDE + 6.0, HIGH + 6.0], 15.0, stage_color(stage)).absolute(-3.0, -3.0)); }
    let face = el().size(WIDE, HIGH).radius(12.0).clip_rounded(12.0).fill(SURFACE_2)
        .child(el().absolute(0.0, 0.0).size(WIDE, 78.0).center().child(bots::bot(&format!("node-{}", stage.label()), stage, if old { bots::Mood::Idle } else { crate::chat::mood(run, stage) }, 50.0)))
        .child(col().absolute(4.0, HIGH - 45.0).w(WIDE - 8.0).items_center().gap(1.0).child(strong(stage.label(), 14.0)).child(say(note, 11.5, INK_3).truncate().align(rune::Align::Center).w_full()));
    node = node.child(if busy { face } else if ended { face.border(2.0, color) } else { face.border(1.5, edge()) });
    let mark = row().absolute(WIDE - 48.0, 7.0).size(40.0, 15.0).gap(4.0).center_y().justify_end().children((count > 1).then(|| mono(count.to_string(), 11.0, if ended { color } else { INK_3 }).help(format!("{count} rounds"))))
        .children(ended.then(|| land(icon(bold(sign), 14.0).color(color)).key(format!("ended-{at:?}"))));
    node = node.child(mark).child(handle(0.0, HIGH / 2.0)).child(handle(WIDE, HIGH / 2.0));
    if held {
        let points = vec![[7.0, 1.0], [13.0, 7.0], [7.0, 13.0], [1.0, 7.0]];
        node = node.child(canvas(Shape::new().fill_path(&Path::new().polygon(points.clone()), SURFACE_3).stroke_with(points, true, 1.5, LineCap::Round, INK_4)).absolute(WIDE / 2.0 - 7.0, HIGH - 7.0).size(14.0, 14.0).inert());
    }
    node.on_press(move |s: &mut App| { s.stage = Some(stage); s.open = at; })
}

fn share(a: &Attempt) -> (usize, usize) {
    (a.rows.iter().filter(|r| r.outcome() == Outcome::Passed).count(), a.rows.len())
}

/// What starts the line, round at its left and with a bolt before it, and what ends it.
fn gate(title: &'static str, sub: &'static str, which: &'static Icon, accent: Color, active: bool, start: bool, x: f32) -> El {
    let cap = col().absolute(GATE / 2.0 - 46.0, GATE + 10.0).w(92.0).items_center().gap(1.0).child(strong(title, 13.5)).child(say(sub, 11.5, if active { accent } else { INK_3 }).truncate().align(rune::Align::Center).w_full());
    el().key(title).absolute(x - GATE / 2.0, Y - GATE / 2.0).size(GATE, GATE).corners(if start { [28.0, 12.0, 12.0, 28.0] } else { [12.0; 4] }).center().fill(SURFACE_2).border(if active { 2.0 } else { 1.5 }, if active { accent } else { edge() })
        .child(icon(which, 22.0).color(if active { accent } else { INK_2 })).child(handle(if start { GATE } else { 0.0 }, GATE / 2.0))
        .children(start.then(|| el().absolute(-17.0, GATE / 2.0 - 6.0).size(12.0, 12.0).child(icon(&BOLT, 12.0).color(COPPER)))).child(cap)
}

pub fn step_stage(kind: &Value) -> Stage {
    match kind.as_str() {
        Some("simulate") => Stage::Simulate,
        Some("verify" | "test") => Stage::Verify,
        _ => Stage::Design,
    }
}

/// Where a wire ends on a card.
fn port(x: f32, y: f32, on: bool) -> El {
    el().absolute(x - 3.5, y - 3.5).size(7.0, 7.0).radius(3.5).inert().fill(if on { INK } else { SURFACE_3 }).border(1.0, if on { INK_2 } else { LINE_STRONG })
}
fn ink(mark: Mark) -> Color {
    match mark { Mark::Passed => PASS, Mark::Failed => FAIL, Mark::Open => WARN, _ => INK_4 }
}

/// One piece of work: what it reads, what it computes with, and what came out.
fn work(s: &App, run: &Run, card: &Card, wires: &[Wire], faded: bool) -> El {
    let (color, busy, waits) = (stage_color(card.stage), card.mark == Mark::Running, card.mark == Mark::Waiting);
    let sign = match card.mark { Mark::Passed => Some(&CHECK), Mark::Failed => Some(&X), Mark::Open => Some(&HALF), _ => None };
    let state = if busy { Some(el().size(12.0, 12.0).child(spinning([12.0, 12.0], 6.0, color)).child(el().absolute(2.0, 2.0).size(8.0, 8.0).radius(4.0).fill(SURFACE_2))) } else { sign.map(|i| land(icon(bold(i), 13.0).color(ink(card.mark))).key(format!("{:?}", card.mark))) };
    let mut out = col().key(card.key.clone()).absolute(card.x, card.y).size(CARD, card.h).radius(8.0).fill(SURFACE_2).border(1.0, if busy { color } else if waits { LINE } else { LINE_STRONG }).hover_border(if busy { color } else { INK_4 }).label(format!("{}: {:?}", card.title, card.mark))
        .child(col().w_full().h(HEAD).px(10.0).gap(3.0).justify_center()
            .child(row().w_full().gap(6.0).center_y().child(text(card.title.clone()).font(TextStyle::new(12.0, 600.0)).color(if waits { INK_3 } else { INK }).truncate().grow(1.0).min_w(0.0)).children(state))
            .children((!card.tool.is_empty() || !card.time.is_empty()).then(|| row().w_full().gap(8.0).center_y().child(say(card.tool.clone(), 11.0, INK_4).truncate().grow(1.0).min_w(0.0)).child(mono(card.time.clone(), 11.0, if busy { color } else { INK_4 })))));
    if !card.lines.is_empty() { out = out.child(el().absolute(0.0, HEAD).size(CARD, 1.0).fill(LINE)); }
    for (i, l) in card.lines.iter().enumerate() {
        let words = matches!(l.key.as_str(), "reads" | "needs");
        let color = if l.mark == Mark::Failed { FAIL } else if l.changed { COPPER } else { INK };
        let value = if l.value.contains(|c: char| c.is_ascii_digit()) { mono(l.value.clone(), 11.0, color) } else { say(l.value.clone(), 11.5, color) }.truncate();
        let name = say(l.name.clone(), 11.5, if l.value.is_empty() { INK_2 } else { INK_3 });
        out = out.child(row().key(format!("line-{i}")).w_full().h(ROW).px(10.0).gap(8.0).center_y().help(if l.full.is_empty() { format!("{} {}", l.name, l.value) } else { l.full.clone() })
            .children((l.mark != Mark::None).then(|| dot(ink(l.mark), 6.0)))
            .child(if words { name } else { name.truncate().grow(1.0).min_w(0.0) })
            .children((!l.value.is_empty()).then(|| if words { row().grow(1.0).min_w(0.0).child(value.grow(1.0).min_w(0.0).align(rune::Align::End)) } else { row().max_w(136.0).child(value) })));
    }
    for (n, line) in card.tries.chunks(PER_LINE).enumerate() {
        out = out.child(row().key(format!("tries-{n}")).w_full().px(10.0).pt(if n == 0 { 6.0 } else { 0.0 }).pb(5.0).gap(5.0).children(line.iter().enumerate().map(|(i, t)| {
            let fill = match t.mark { Mark::Running => color, Mark::Waiting => SURFACE_3, Mark::Failed => FAIL.alpha(0.55), mark => ink(mark) };
            let one = el().key(format!("try-{i}")).size(15.0, 15.0).help(if t.best { format!("{}\nBuilt", t.words) } else { t.words.clone() });
            let one = one.child(if t.mark == Mark::Running { bots::moving(15.0, 15.0, move |shape, t| shape.rounded_rect([0.0, 0.0, 15.0, 15.0], 4.0, fill.alpha(0.65 + 0.35 * (t * 3.1).sin()))) } else { el().size(15.0, 15.0).radius(4.0).fill(fill) });
            if t.best { one.child(el().absolute(-2.5, -2.5).size(20.0, 20.0).radius(6.0).inert().border(1.5, INK)) } else { one }
        })));
    }
    if card.more > 0 { out = out.child(row().h(ROW).px(10.0).center_y().child(say(format!("{} more", card.more), 11.0, INK_4))); }
    let mut seen: Vec<([f32; 2], bool)> = Vec::new();
    for w in wires {
        for (spot, _) in [(w.from, &w.ends[0]), (w.to, &w.ends[1])].into_iter().filter(|(_, key)| **key == card.key) {
            if !seen.iter().any(|(at, _)| *at == spot) { seen.push((spot, w.state != Flow::Idle)); }
        }
    }
    let (key, stage, at) = (card.key.clone(), card.stage, last(run, card.stage));
    out.children(seen.into_iter().map(|([x, y], on)| port(x - card.x, y - card.y, on))).layer_opacity(if faded { 0.4 } else { 1.0 })
        .on_hover_change(move |s: &mut App, on, _| if on { s.over.clone_from(&key) } else if s.over == key { s.over.clear() })
        .on_press(move |s: &mut App| { s.stage = Some(stage); s.open = at; }).a11y_selected(s.stage == Some(stage))
}

fn curve(w: &Wire) -> [[f32; 2]; 4] {
    let ([x1, y1], [x2, y2]) = (w.from, w.to);
    let mid = if x1 == x2 { x1 - 10.0 } else { (x1 + x2) / 2.0 };
    [[x1, y1], [mid, y1], [mid, y2], [x2, y2]]
}

/// The drawing, and how much of its upper edge nothing is on.
fn graph(s: &App, run: &Run, work_: &flow::Work) -> (El, f32) {
    let flow::Work { cards, wires, height } = work_;
    let done = run.status == "verified" || run.status == "partial";
    let (end_title, end_sub, end_icon, end_color, end_active) = match run.status.as_str() {
        "verified" => ("Verified", "Delivered", &CHECK, PASS, true),
        "partial" => ("Partly ok", "Review", &HALF, WARN, true),
        "stopped" => ("Stopped", "Halted", &STOP, FAIL, true),
        _ if run.resumes_at.is_some() => ("Paused", "Goes on", &CLOCK, WARN, true),
        "failed" | "error" => ("Not met", "Stopped", &STOP, FAIL, true),
        _ => ("Finish", "Stop", &PACKAGE, INK_3, false),
    };
    let running = |stage: Stage| run.busy() && run.attempts.last().is_some_and(|a| a.is(stage) && a.status == "running");
    // What a correction started does not come along the line.
    let came_back = run.attempts.iter().rev().nth(1).is_some_and(|a| !a.sent_to.is_empty());
    let mut still = Shape::new();
    let mut live = Vec::new();
    for n in 0..5 {
        let into = Stage::ALL.get(n).copied();
        let x1 = if n == 0 { GOAL + GATE / 2.0 } else { place(Stage::ALL[n - 1]) + WIDE / 2.0 };
        let wide = into.map_or(RESULT - GATE / 2.0, |stage| place(stage) - WIDE / 2.0) - x1;
        let on = match (n, into) {
            (0, _) => !run.attempts.is_empty(),
            (_, Some(into)) => { let before = Stage::ALL[n - 1]; passed(run, before) && last(run, into) > last(run, before) && !stale(run, into) }
            _ => done,
        };
        match into.filter(|stage| running(*stage) && !came_back) {
            Some(stage) => {
                let (before, color) = (if n == 0 { INK_3 } else { stage_color(Stage::ALL[n - 1]) }, stage_color(stage));
                // Work arrives in small packets.
                live.push(el().absolute(x1, Y - 1.0).size(wide, 2.0).linear_gradient(1.571, [(0.0, before), (1.0, color)]));
                live.push(bots::moving(wide, 7.0, move |shape, t| {
                    (0..3).fold(shape, |shape, k| {
                        let way = (t / 1.5 + k as f32 / 3.0).fract();
                        let seen = (way / 0.15).min((1.0 - way) / 0.15).min(1.0);
                        shape.rounded_rect([2.0 + (wide - 11.0) * way, 0.0, 7.0, 7.0], 3.5, color.alpha(seen))
                    })
                }).absolute(x1, Y - 3.5));
            }
            None => still = still.line([x1, Y], [x1 + wide, Y], 2.0, LineCap::Butt, if on { PASS } else { wire() }),
        }
    }
    // What a stage works with hangs on it. The cards cover the line where they stand.
    for stage in Stage::ALL {
        if let Some(c) = cards.iter().rfind(|c| c.stage == stage) { still = dashes(still, &[[place(stage), Y + HIGH / 2.0 + 6.0], [place(stage), c.y]], (5.0, 5.0, 5.0), 1.5, wire()); }
    }
    let mut top = Y - HIGH / 2.0;
    let mut pills = Vec::new();
    for back in backs(run) {
        let color = if back.live { WARN } else if back.fixed { PASS } else { FAIL };
        // Fixing its own work: the note alone, below its box.
        let (mut note, mut room) = ([place(back.from), Y + HIGH / 2.0 + 19.0], 196.0f32);
        if back.from != back.to {
            let (way, middle) = arch(back.from, back.to);
            (note, top) = (middle, top.min(middle[1]));
            let [x, y] = way[way.len() - 1];
            room = room.min(way[0][0] - x - 36.0);
            still = still.fill_path(&Path::new().polygon([[x, y + 5.0], [x - 5.0, y - 3.0], [x + 5.0, y - 3.0]]), color);
            if back.live { live.push(bots::moving(W, Y, move |shape, t| dashes(shape, &way, (6.0, 6.0, t * 20.0), 2.0, color)).absolute(0.0, 0.0)); } else { still = still.stroke_with(way, false, 2.0, LineCap::Butt, color); }
        }
        let sent = run.attempts.iter().rfind(|a| a.is(back.from) && a.sent(back.to));
        if let Some(first) = sent.and_then(|a| a.sent_to.iter().find(|(to, _)| Stage::named(to) == Some(back.to))).map(|(_, rows)| rows.first()) {
            let name = first.map(|r| show(&r.name)).filter(|n| !n.is_empty()).unwrap_or_else(|| "Sent back".into());
            let mut pill = row().max_w(room).h(22.0).px(8.0).gap(4.0).center_y().radius(6.0).fill(GROUND).border(1.0, color).child(icon(if back.fixed { &CHECK } else { &UNDO }, 11.0).color(color))
                .child(text(name).font(TextStyle::new(12.0, 500.0)).color(color).truncate().shrink().min_w(0.0));
            if back.count > 1 { pill = pill.child(mono(format!("×{}", back.count), 11.0, color)); }
            if let Some(r) = first { pill = pill.help(r.why()); }
            pills.push(row().absolute(note[0] - 104.0, note[1] - 11.0).size(208.0, 22.0).center().child(pill));
        }
    }
    // Work that is going on runs along its wires, and the card under the pointer shows its own.
    let mine = |w: &Wire| w.ends.contains(&s.over);
    let near = |key: &String| s.over.is_empty() || *key == s.over || wires.iter().any(|w| mine(w) && w.ends.contains(key));
    let mut runs = Vec::new();
    for w in wires.iter() {
        let color = if w.state == Flow::Live || mine(w) { stage_color(w.stage) } else if w.state == Flow::Done { INK_4 } else { LINE }.alpha(if s.over.is_empty() || mine(w) { 1.0 } else { 0.25 });
        let [a, b, c, d] = curve(w);
        if w.state == Flow::Live { runs.push((bent([a, b, c, d]), color)); } else { still = still.stroke_path(&Path::new().move_to(a).cubic_to(b, c, d), if mine(w) { 1.75 } else { 1.25 }, LineCap::Round, color); }
    }
    if !runs.is_empty() {
        live.push(bots::moving(W, *height, move |shape, t| runs.iter().fold(shape, |shape, (way, color)| dashes(shape, way, (6.0, 6.0, t * 20.0), 1.5, *color))).absolute(0.0, 0.0));
    }
    let all = el().child(canvas(still).absolute(0.0, 0.0).size(W, *height).inert()).children(live)
        .child(gate("Goal", "Start", &TARGET, DESIGN, !run.attempts.is_empty() || run.busy(), true, GOAL))
        .child(gate(end_title, end_sub, end_icon, end_color, end_active, false, RESULT))
        .children(Stage::ALL.map(|stage| station(s, run, stage, cards.iter().any(|c| c.stage == stage)))).children(cards.iter().map(|c| work(s, run, c, wires, !near(&c.key)))).children(pills);
    (all, top - 20.0)
}

fn change(name: &str, pair: &Value) -> String {
    let to = sized(name, &pair[1]);
    format!("{} {} → {}", named(name).0, listed(&pair[0]), if to.is_empty() { "none" } else { &to })
}
fn more(n: usize) -> String {
    if n > 0 { format!(" (+{n} more)") } else { String::new() }
}

fn headline(a: &Attempt) -> String {
    if a.status == "running" && a.phase == "search" {
        return "Trying sizes".into();
    }
    let failed: Vec<&Row> = a.sent_to.values().flatten().collect();
    if let Some(first) = failed.first() {
        return first.why() + &more(failed.len() - 1);
    }
    if !a.changed.is_empty() {
        let some: Vec<String> = a.changed.iter().take(2).map(|(k, v)| change(k, v)).collect();
        return some.join(", ") + &more(a.changed.len().saturating_sub(2));
    }
    if !a.rows.is_empty() {
        return format!("{} of {} {}", share(a).0, share(a).1, if a.is(Stage::Audit) { "requirements accepted" } else { "checks pass" });
    }
    if a.status == "running" && !a.parts.is_empty() {
        let now: Vec<&str> = a.parts.iter().filter(|p| p.status == "running").map(|p| p.title.as_str()).collect();
        return format!("{} of {} done{}{}", a.parts.iter().filter(|p| p.ended.is_some()).count(), a.parts.len(), if now.is_empty() { "" } else { ", now " }, now.join(", "));
    }
    match a.status.as_str() {
        "running" if a.phase == "service" => "Running",
        "running" => "Agent at work",
        _ if a.worked => "First version",
        _ => "",
    }.into()
}

fn attempt_card(a: &Attempt, stage: Stage, at: usize, open: bool) -> El {
    let back: Vec<&str> = Stage::ALL.into_iter().filter(|s| a.sent(*s)).map(Stage::label).collect();
    let foot = if !back.is_empty() {
        row().gap(4.0).center_y().child(icon(&UNDO, 11.0).color(FAIL)).child(say(format!("to {}", back.join(" and ")), 12.0, FAIL))
    } else {
        say(if matches!(stage, Stage::Simulate | Stage::Verify) && a.status != "running" && !a.worked { "Rerun" } else { "" }, 12.0, INK_4)
    };
    col().key(format!("attempt-{at}")).w(208.0).h(100.0).padding(10.0).gap(6.0).radius(12.0).label(format!("{} {}", stage.label(), a.attempt))
        .fill(if open { SURFACE_2 } else { SURFACE_1 }).border(1.0, if open { INK_3 } else { LINE }).hover_fill(SURFACE_2)
        .child(row().w_full().gap(6.0).center_y().child(bots::still(stage, 18.0)).child(strong(stage.label(), 12.0)).child(say(a.attempt.to_string(), 12.0, INK_4)).child(el().grow(1.0)).child(result_pill(&a.status, Some(stage))))
        .child(text(headline(a)).font(TextStyle::new(12.0, 400.0).lh(16.0)).color(INK_2).max_lines(2).w_full()).child(el().grow(1.0))
        .child(row().w_full().justify_between().child(foot).child(say(spent(&a.at, a.ended.as_deref()), 12.0, INK_4)))
        .on_press(move |s: &mut App| s.open = if s.open == Some(at) { None } else { Some(at) })
}

fn detail(a: &Attempt, stage: Stage) -> El {
    let section = |title: &str, color: Color| col().w_full().gap(6.0).child(text(title.to_owned()).font(TextStyle::new(12.0, 500.0)).color(color));
    let line = |words: String, color: Color| say(words, 12.0, color).wrap_anywhere().w_full().selectable(true);
    let (mut left, mut right) = (col().grow(1.0).min_w(0.0).gap(14.0), col().grow(1.0).min_w(0.0).gap(14.0));
    for (to, rows) in &a.sent_to {
        let to = Stage::named(to).map_or(to.as_str(), |s| s.label());
        left = left.child(section(&format!("Sent back to {to}"), FAIL).children(rows.iter().map(|r| {
            let mut one = col().w_full().padding(8.0).gap(4.0).radius(8.0).fill(SURFACE_2).child(line(r.why(), INK_2));
            let reason = show(&r.reason);
            if !reason.is_empty() {
                one = one.child(line(reason, INK_3));
            }
            one
        })));
    }
    if !a.changed.is_empty() {
        left = left.child(section("Changed", INK).children(a.changed.iter().map(|(k, v)| mono(change(k, v), 11.0, INK_3).wrap_anywhere().w_full())));
    }
    if !a.moved.is_empty() {
        left = left.child(section("Changed limits", WARN).children(a.moved.iter().map(|m| line(m.clone(), INK_3))));
    }
    if let Some(search) = &a.search {
        left = left.child(section(&format!("{} sizes tried at once", search.designs.len()), INK).children(search.designs.iter().enumerate().map(|(i, d)| {
            let words = try_words(d);
            let color = if search.best == Some(d.id) { INK } else { INK_3 };
            row().key(format!("try-{i}")).w_full().gap(8.0).pb(5.0).center_y().border_sides([0.0, 0.0, 1.0, 0.0], LINE).child(line(words.lines().next().unwrap_or_default().to_owned(), color).grow(1.0).min_w(0.0)).help(words)
                .children((search.best == Some(d.id)).then(|| strong("Built", 12.0))).child(result_pill(if d.status == "error" { "failed" } else { &d.status }, None))
        })));
    }
    if !a.parts.is_empty() {
        left = left.child(section("Parallel simulations", INK).children(a.parts.iter().map(|p| row().w_full().gap(8.0).pb(5.0).center_y().border_sides([0.0, 0.0, 1.0, 0.0], LINE)
            .child(line(p.title.clone(), INK_2).grow(1.0).min_w(0.0)).child(result_time(&p.status, spent(&p.at, p.ended.as_deref()))))));
    }
    if !a.rows.is_empty() {
        let audit = stage == Stage::Audit;
        right = right.child(section(if audit { "Audit findings" } else { "Measurements" }, INK).children(a.rows.iter().map(|r| {
            let (word, color) = match r.outcome() { Outcome::Passed => ("verified", PASS), Outcome::Failed => ("failed", FAIL), Outcome::Untested => ("not_verified", WARN) };
            let mut said = col().grow(1.0).min_w(0.0).gap(2.0).child(line(show(&r.name), INK_3));
            if audit && !r.reason.is_null() {
                said = said.child(line(show(&r.reason), INK_4));
            }
            row().w_full().gap(12.0).pb(5.0).items_start().border_sides([0.0, 0.0, 1.0, 0.0], LINE).child(said)
                .child(col().max_w(170.0).items_end().child(if audit { result_pill(word, None) } else { mono(r.value(), 11.0, color).wrap() }).child(mono(show(&r.limit), 11.0, INK_4).wrap()))
        })));
    }
    if a.sent_to.is_empty() && a.changed.is_empty() && a.moved.is_empty() && a.rows.is_empty() && a.parts.is_empty() {
        left = left.child(line("No measurements.".into(), INK_3));
    }
    col().key("attempt").w_full().h(230.0).fill(SURFACE_1).border_sides([1.0, 0.0, 0.0, 0.0], LINE).label(format!("{} attempt {}", stage.label(), a.attempt))
        .child(row().w_full().px(12.0).py(6.0).gap(8.0).center_y().child(bots::still(stage, 22.0)).child(strong(format!("{} {}", stage.label(), a.attempt), 14.0))
            .child(result_pill(&a.status, Some(stage))).child(el().grow(1.0)).child(icon_button(&X, "Close").on_press(|s: &mut App| s.open = None)))
        .child(row().key("attempt-body").w_full().grow(1.0).min_h(0.0).px(12.0).pb(12.0).gap(24.0).items_start().scroll(ScrollSpec { stick_bottom: false }).child(left).child(right))
}

fn dots([w, h]: [f32; 2]) -> Shape {
    let along = |to: f32| (0..(to / 22.0) as usize + 1).map(|i| i as f32 * 22.0 + 11.0);
    along(w.min(4000.0)).flat_map(|x| along(h.min(3000.0)).map(move |y| (x, y))).fold(Shape::new(), |shape, (x, y)| shape.rounded_rect([x - 0.75, y - 0.75, 1.5, 1.5], 0.75, SURFACE_2))
}

/// As small as the pane allows and at the upper edge, where a loop that is higher than its pane begins.
pub fn from_the_top() -> ZoomPan {
    let mut zoom = ZoomPan::new();
    zoom.set_view(ZoomPanView::Held { scale: 0.0, pan: [0.0, 1e6] }, &mut Tx::default());
    zoom
}

/// `brief`: one pane of the overview, without the history of the loop.
pub fn workflow(s: &App, run: &Run, brief: bool) -> El {
    // As large as the pane is wide. A long column may be moved up rather than shrink everything to nothing.
    let (all, fit) = (flow::flow(run, flow::now()), ((s.pane[0] - 28.0) / W).max(0.35));
    let (drawn, top) = graph(s, run, &all);
    let high = all.height - top;
    let drawn = el().size(W, high).child(drawn.absolute(0.0, -top).size(W, all.height));
    let pane = Canvas::new(|s: &mut App| &mut s.zoom, [W, high], drawn).key("loop").label("The loop").padding(12.0).min_scale(fit.min(((s.pane[1] - 16.0) / high).max(0.7 * fit)).clamp(0.3, 1.3)).max_scale(2.0).build(&s.zoom, s.pane);
    let button = |which: &'static Icon, name: &str| el().key(name.to_owned()).size(28.0, 28.0).radius(6.0).center().label(name).help(name).fill(SURFACE_1).border(1.0, LINE_STRONG).hover_fill(SURFACE_3).child(icon(which, 14.0).color(INK_3));
    let zoom = row().key("zoom").pin(Some(12.0), None, None, Some(12.0)).gap(6.0).child(button(&FIT, "Fit to view").on_press(|s: &mut App| s.zoom = from_the_top()))
        .child(button(&PLUS, "Zoom in").on_press(|s: &mut App, tx: &mut Tx| s.zoom.zoom_by(1.25, tx))).child(button(&MINUS, "Zoom out").on_press(|s: &mut App, tx: &mut Tx| s.zoom.zoom_by(0.8, tx)));
    let mut out = col().w_full().h_full().child(col().key("pane").w_full().grow(1.0).min_h(0.0).clip_soft(0.0).on_layout(|s: &mut App, [_, _, w, h]| s.pane = [w, h]).child(canvas(dots(s.pane)).absolute(0.0, 0.0).size(s.pane[0], s.pane[1]).inert()).child(pane).child(zoom));
    if let Some((a, stage)) = s.open.and_then(|i| run.attempts.get(i)).and_then(|a| Some((a, a.stage?))) {
        out = out.child(detail(a, stage));
    }
    if brief { return out; }
    if run.attempts.is_empty() {
        if !run.busy() && run.status != "waiting" && run.answer.is_none() {
            out = out.child(el().key("note").w_full().px(12.0).py(8.0).border_sides([1.0, 0.0, 0.0, 0.0], LINE).child(say("Older run: only its plan was recorded.", 12.0, INK_3)));
        }
        return out;
    }
    let count = match run.fixes { 0 => "No fixes yet".into(), 1 => "1 fix".into(), n => format!("{n} fixes") };
    let mut head = row().w_full().h(30.0).px(12.0).gap(8.0).center_y().child(strong("Loop", 12.0)).child(say(count, 12.0, INK_3)).child(el().grow(1.0));
    if s.stage.is_some() {
        head = head.child(say("All stages", 12.0, INK_3).key("every").on_press(|s: &mut App| s.stage = None));
    }
    let cards = run.attempts.iter().enumerate().filter_map(|(i, a)| Some((i, a, a.stage?))).filter(|(_, _, stage)| s.stage.is_none_or(|only| only == *stage))
        .map(|(i, a, stage)| attempt_card(a, stage, i, s.open == Some(i)));
    out.child(col().key("attempts").w_full().fill(SURFACE_0).border_sides([1.0, 0.0, 0.0, 0.0], LINE).child(head)
        .child(row().key("history").w_full().h(116.0).px(12.0).pb(12.0).gap(8.0).scroll_x().children(cards)))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(json: &str) -> Run {
        crate::api::parse(json.as_bytes()).unwrap()
    }

    #[test]
    fn work_sent_back_is_live_then_fixed() {
        let sent = r#"{"stage":"design","status":"passed"},{"stage":"simulate","status":"failed","sent_to":{"design":[{"name":"deflection"}]}}"#;
        let live = run(&format!(r#"{{"status":"running","loop":[{sent},{{"stage":"design","status":"running"}}]}}"#));
        let first = |r: &Run| backs(r).into_iter().find(|b| b.from == Stage::Simulate).unwrap();
        assert_eq!(first(&live), Back { from: Stage::Simulate, to: Stage::Design, count: 1, live: true, fixed: false });
        assert!(stale(&live, Stage::Simulate));
        let fixed = run(&format!(r#"{{"status":"running","loop":[{sent},{{"stage":"design","status":"passed"}},{{"stage":"simulate","status":"passed"}}]}}"#));
        assert_eq!(first(&fixed), Back { from: Stage::Simulate, to: Stage::Design, count: 1, live: false, fixed: true });
        assert!(!stale(&fixed, Stage::Simulate));
    }

    #[test]
    fn simulations_that_run_together_are_named() {
        let r = run(r#"{"concept":{"name":"Milled"},"number":2,"loop":[{"stage":"simulate","status":"running","phase":"service","parts":[{"title":"Heat","status":"passed","ended":"x"},{"title":"Stress","status":"running"},{"title":"Modes","status":"running"}]}]}"#);
        assert_eq!(headline(&r.attempts[0]), "1 of 3 done, now Stress, Modes");
        assert_eq!(r.called(), "Run 2 · Milled");
    }

    #[test]
    fn every_way_back_ends_at_the_stage_that_fixes_and_no_two_run_at_the_same_height_where_they_meet() {
        let mut seen: Vec<[f32; 3]> = Vec::new();
        for from in Stage::ALL {
            for to in Stage::ALL.into_iter().filter(|to| (*to as u8) < from as u8) {
                let (way, [_, y]) = arch(from, to);
                let (x1, x2) = (way[0][0], way[way.len() - 1][0]);
                assert!((x1 - place(from)).abs() < 60.0 && (x2 - place(to)).abs() < 60.0 && y >= 20.0 && y < Y - HIGH / 2.0 - 20.0, "{from:?} to {to:?}");
                assert!(seen.iter().all(|[a1, a2, at]| *at != y || *a1 < x2 || x1 < *a2));
                seen.push([x1, x2, y]);
            }
        }
        let (way, _) = arch(Stage::Simulate, Stage::Design);
        assert!(way.windows(2).all(|p| (p[0][0] - p[1][0]).abs() < 0.01 || p[1][0] < p[0][0])); // it never doubles back
    }

    #[test]
    fn ways_back_appear_only_when_taken() {
        assert!(backs(&run("{}")).is_empty());
        let odd = run(r#"{"loop":[{"stage":"audit","status":"failed","sent_to":{"simulate":[{"name":"x"}]}}]}"#);
        assert!(backs(&odd).iter().any(|b| b.from == Stage::Audit && b.to == Stage::Simulate && b.count == 1));
        assert_eq!(backs(&odd).len(), 1);
        let own = run(r#"{"loop":[{"stage":"simulate","status":"failed","sent_to":{"simulate":[{"name":"mesh"}]}},{"stage":"simulate","status":"running"}]}"#);
        assert!(backs(&own).iter().any(|b| b.from == Stage::Simulate && b.to == Stage::Simulate && b.live));
    }
}
