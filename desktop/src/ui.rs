//! The few pieces every screen shares.

use std::collections::BTreeMap;
use std::sync::Mutex;

use rune::{Beat, Color, Easing, El, Icon, Sequence, SurfaceFit, TextStyle, col, el, icon, row, text};
use rune_kit::{Kit, Markdown, MarkdownStyle, PaletteSeed};
use serde_json::Value;

use crate::App;
use crate::api::{self, By, Run, Stage};
use crate::look::*;

/// The component kit in the app's own palette.
pub fn kit() -> &'static Kit {
    thread_local!(static KIT: &'static Kit = Box::leak(Box::new(Kit::from_palette(PaletteSeed { bg: GROUND, fg: INK, accent: INK }))));
    KIT.with(|k| *k)
}

pub fn say(words: impl Into<String>, size: f32, color: rune::Color) -> El {
    text(words.into()).font(TextStyle::new(size, 400.0)).color(color)
}
pub fn strong(words: impl Into<String>, size: f32) -> El {
    text(words.into()).font(TextStyle::new(size, 600.0)).color(INK)
}
pub fn mono(words: impl Into<String>, size: f32, color: rune::Color) -> El {
    text(words.into()).font(TextStyle::new(size, 400.0).mono()).color(color)
}

fn button(words: &str, ink: rune::Color) -> El {
    row().key(words.to_owned()).h(28.0).px(11.0).radius(8.0).center().label(words)
        .child(text(words.to_owned()).font(TextStyle::new(12.0, 500.0)).color(ink))
}
/// The one action a screen is about.
pub fn primary(words: &str) -> El {
    button(words, GROUND).fill(INK).hover_fill(INK_2)
}
pub fn quiet(words: &str) -> El {
    button(words, INK_2).border(1.0, LINE_STRONG).hover_fill(SURFACE_3)
}
pub fn icon_button(which: &'static Icon, name: &str) -> El {
    el().key(name.to_owned()).size(28.0, 28.0).radius(8.0).center().label(name).help(name).hover_fill(SURFACE_2)
        .child(icon(which, 15.0).color(INK_3))
}
pub fn dot(color: rune::Color, size: f32) -> El {
    el().size(size, size).radius(size / 2.0).fill(color)
}
pub fn rule() -> El {
    el().w_full().h(1.0).fill(LINE)
}
pub fn empty(words: &str) -> El {
    col().w_full().h_full().padding(24.0).child(say(words, 12.0, INK_3).wrap())
}

/// The same colour language everywhere: green passed, red failed, amber needs a yes, pink has a question.
fn look(status: &str) -> (Color, &'static Icon) {
    match status {
        "verified" | "done" | "passed" => (PASS, &CHECK),
        "partial" | "not_verified" | "needs_physical_test" => (WARN, &HALF),
        "asks" => (ASK, &QUESTION),
        "waiting" => (WARN, &HAND),
        "signed_out" => (WARN, &KEY),
        "paused" => (WARN, &PAUSE),
        "failed" => (FAIL, &X),
        "error" => (FAIL, &ALERT),
        "answered" => (COPPER, &MESSAGE),
        "stopped" => (INK_3, &PAUSE),
        _ => (INK_3, &CLOCK),
    }
}
pub fn tone(status: &str) -> Color {
    look(status).0
}

pub const LAND: &[Beat] = &[Beat::new(0.0).opacity(0.0).translate(0.0, -10.0).scale(0.86), Beat::new(0.2).opacity(1.0).translate(0.0, 1.5).scale(1.02).easing(Easing::EASE_OUT), Beat::new(0.32).opacity(1.0).scale(1.0).easing(Easing::EASE_IN_OUT)];

pub fn land(one: El) -> El {
    one.sequence(Sequence::new(LAND))
}

/// The same icon with thicker lines, to stand beside bold words.
pub fn bold(mark: &'static Icon) -> &'static Icon {
    static MADE: Mutex<BTreeMap<&str, &'static Icon>> = Mutex::new(BTreeMap::new());
    MADE.lock().unwrap().entry(mark.name).or_insert_with(|| {
        let leak = |s: String| -> &'static str { Box::leak(s.into_boxed_str()) };
        Box::leak(Box::new(Icon { name: leak(format!("{}-bold", mark.name)), body: leak(mark.body.replace("stroke-width=\"2\"", "stroke-width=\"3\"")), ..*mark }))
    })
}
/// A state: its icon and its word, bold, in its colour.
pub fn pill(color: Color, mark: &'static Icon, words: impl Into<String>) -> El {
    row().gap(5.0).center_y().child(icon(bold(mark), 13.0).color(color)).child(text(words.into()).font(TextStyle::new(12.0, 700.0)).color(color))
}

/// How long it has been so, or how long it took, behind the word in the same colour.
fn timed(pill: El, color: Color, time: String) -> El {
    if time.is_empty() { pill } else { pill.child(text(time).font(TextStyle::new(12.0, 700.0)).color(color)) }
}

/// Its icon and the time alone, where there is no room for the word.
pub fn result_mark(status: &str, time: String) -> El {
    let (color, mark) = match status { "running" => (SIMULATE, &ACTIVITY), "waiting" | "skipped" => (INK_3, &CLOCK), "passed" | "needs_physical_test" => look(status), _ => look("failed") };
    let word = api::upper(&status.replace('_', " "));
    timed(row().gap(5.0).center_y().child(icon(bold(mark), 13.0).color(color)), color, time).role("image").label(word.clone()).help(word)
}

/// Where a run stands, and since when it works on that.
pub fn run_status(run: &Run) -> El {
    let stage = run.stage.as_deref().filter(|_| run.busy());
    let working = stage.and_then(Stage::named).map(|s| (stage_color(s), stage_icon(s))).or_else(|| (stage == Some("planning")).then_some((COPPER, &LIST)));
    let status = if run.signed_out() { "signed_out" } else if run.resumes_at.is_some() { "paused" } else if run.asks && run.status == "waiting" { "asks" } else { run.status.as_str() };
    let (color, mark) = working.unwrap_or_else(|| look(status));
    let since = run.stage_at.as_deref().filter(|_| run.status == "running").and_then(seconds);
    timed(pill(color, mark, run.status_label()), color, since.map_or_else(String::new, |from| crate::flow::lasted(crate::flow::now() - from)))
}

/// What the checks say, in the same language.
pub fn check_status(run: &Run) -> El {
    let (words, status) = run.summary();
    let (color, mark) = look(status);
    pill(color, mark, words)
}

/// The result of one simulation and the time it took.
pub fn result_time(status: &str, time: String) -> El {
    timed(result_pill(status, None), match status { "running" => SIMULATE, "waiting" | "skipped" => INK_3, "passed" | "needs_physical_test" => tone(status), _ => FAIL }, time)
}

/// One result: a check, an audited requirement, or with `stage` one pass through a stage of the loop.
pub fn result_pill(status: &str, stage: Option<Stage>) -> El {
    match (status, stage) {
        ("running", Some(stage)) => return pill(stage_color(stage), stage_icon(stage), "Running"),
        // One simulation among several.
        ("running", None) => return pill(SIMULATE, &ACTIVITY, "Running"),
        ("waiting" | "skipped", None) => return pill(INK_3, &CLOCK, if status == "waiting" { "Waiting" } else { "Skipped" }),
        ("failed", Some(_)) => return pill(FAIL, &UNDO, "Sent back"),
        _ => {}
    }
    let known = ["passed", "verified", "stopped", "needs_physical_test", "not_verified"].contains(&status);
    let (color, mark) = look(if known { status } else { "failed" });
    pill(color, mark, match status { "needs_physical_test" => "Physical test needed".into(), _ if known => api::upper(&status.replace('_', " ")), _ => "Failed".into() })
}

pub fn stage_icon(stage: Stage) -> &'static Icon {
    [&COMPASS, &ACTIVITY, &MICROSCOPE, &SHIELD][stage as usize]
}

pub fn stage_color(stage: Stage) -> rune::Color {
    [DESIGN, SIMULATE, VERIFY, AUDIT][stage as usize]
}

/// The logo of the company that makes the model, or of the agent when the company is not known.
pub fn maker(s: &App, by: &By, agent: &str, size: f32) -> El {
    let own = match agent { "claude" => "anthropic", "codex" => "openai", "agy" => "google", "dsh" => "deepseek", other => other };
    logo(s, by.maker.as_deref().unwrap_or(own), size)
}

/// The agents that worked here, stacked left-to-right with the latest agent bright and on top (rightmost). Under the pointer they step aside.
#[allow(dead_code)]
pub fn crew(s: &App, ids: &[String]) -> El {
    const SIZE: f32 = 22.0;
    let over = s.crew;
    // `ids` is passed newest-first; reverse so oldest draws first on the left and latest draws last on top on the right.
    let ordered: Vec<&String> = ids.iter().rev().collect();
    let len = ordered.len();
    let mut out = row().key("crew").h(SIZE + 4.0).center_y().on_hover_change(|s: &mut App, over, _| if !over { s.crew = None } else if s.crew.is_none() { s.crew = Some(usize::MAX) });
    for (pos, id) in ordered.into_iter().enumerate() {
        let at = over.filter(|n| *n < len);
        let turn = match at { Some(n) if pos > n => 0.16, Some(n) if pos < n => -0.16, _ => 0.0 };
        let newest = pos + 1 == len;
        let face = el().key("face").size(SIZE + 3.0, SIZE + 3.0).absolute(-1.5, -1.5).center().rotate(turn).scale(if at == Some(pos) { 1.2 } else { 1.0 })
            .opacity(if newest || over.is_some() { 1.0 } else { 0.6 })
            .children(outlined(id, 1.4 / SIZE).map(|p| el().size(SIZE + 3.0, SIZE + 3.0).pixels_fit(&p, SurfaceFit::Fit)));
        let room = if newest { SIZE } else if over.is_some() { SIZE + 7.0 + if at == Some(pos) || at == Some(pos + 1) { 3.0 } else { 0.0 } } else { SIZE - 8.0 };
        out = out.child(el().key(id.clone()).h(SIZE).animated_width(room, rune::Spring::SNAPPY).label(s.agent_label(id)).help(s.agent_label(id)).child(face)
            .on_hover_change(move |s: &mut App, over, _| if over { s.crew = Some(pos) } else if s.crew == Some(pos) { s.crew = Some(usize::MAX) }));
    }
    out
}

/// Compact overlapping agent logos for a sidebar goal card: older agents recessed to the left, latest bright on top to the right.
pub fn mini_crew(s: &App, ids: &[String]) -> El {
    const SIZE: f32 = 18.0;
    let ordered: Vec<&String> = ids.iter().rev().collect();
    let len = ordered.len();
    let mut out = row().key("goal-crew").h(SIZE + 2.0).center_y();
    for (pos, id) in ordered.into_iter().enumerate() {
        let newest = pos + 1 == len;
        let face = el().size(SIZE + 2.0, SIZE + 2.0).absolute(-1.0, -1.0).center()
            .opacity(if newest { 1.0 } else { 0.58 })
            .children(outlined(id, 1.4 / SIZE).map(|p| el().size(SIZE + 2.0, SIZE + 2.0).pixels_fit(&p, SurfaceFit::Fit)));
        let room = if newest { SIZE } else { SIZE - 6.0 };
        out = out.child(el().key(id.clone()).size(room, SIZE).label(s.agent_label(id)).help(s.agent_label(id)).child(face));
    }
    out
}
/// A logo with an edge in the colour of the sidebar around its own shape, so logos on top of each other stay apart. `edge` is a part of its width.
fn outlined(name: &str, edge: f32) -> Option<rune::Pixels> {
    thread_local!(static DONE: std::cell::RefCell<std::collections::HashMap<String, rune::Pixels>> = Default::default());
    if let Some(done) = DONE.with_borrow(|d| d.get(name).cloned()) { return Some(done); }
    let (w, h, from) = rune::svg_rgba_with_options(source(name)?, &rune::SvgRasterOptions::new(88)).ok()?;
    let (r, ground) = ((w.max(h) as f32 * edge).ceil() as i32, SURFACE_0);
    let (wide, high) = (w as i32 + 2 * r, h as i32 + 2 * r);
    let at = |x: i32, y: i32| if x < 0 || y < 0 || x >= w as i32 || y >= h as i32 { [0; 4] } else { let i = (y as usize * w as usize + x as usize) * 4; [from[i], from[i + 1], from[i + 2], from[i + 3]] };
    let round: Vec<(i32, i32)> = (-r..=r).flat_map(|y| (-r..=r).map(move |x| (x, y))).filter(|(x, y)| x * x + y * y <= r * r).collect();
    let mut out = Vec::with_capacity((wide * high * 4) as usize);
    for y in 0..high {
        for x in 0..wide {
            let [red, green, blue, a] = at(x - r, y - r);
            let under = round.iter().map(|(dx, dy)| at(x - r + dx, y - r + dy)[3]).max().unwrap_or(0) as f32 / 255.0;
            let a = a as f32 / 255.0;
            let all = a + under * (1.0 - a);
            let mix = |c: u8, g: f32| if all > 0.0 { ((c as f32 * a + g * 255.0 * under * (1.0 - a)) / all).round() as u8 } else { 0 };
            out.extend([mix(red, ground.r), mix(green, ground.g), mix(blue, ground.b), (all * 255.0).round() as u8]);
        }
    }
    let done = rune::Pixels::from_rgba(wide as u32, high as u32, out);
    DONE.with_borrow_mut(|d| d.insert(name.to_owned(), done.clone()));
    Some(done)
}

/// An agent's or a company's own logo. The files are shared with the browser version.
pub fn logo(s: &App, name: &str, size: f32) -> El {
    let spot = el().size(size, size);
    match drawing(s, name) {
        Some(pixels) => spot.pixels_fit(&pixels, SurfaceFit::Fit),
        None => spot,
    }
}
pub fn drawing(s: &App, name: &str) -> Option<rune::Pixels> {
    Some(s.results.cache.as_ref()?.svg(source(name)?, 64.0, 2.0).pixels().clone())
}
fn source(name: &str) -> Option<&'static [u8]> {
    Some(match name {
        "anthropic" => include_bytes!("../../ui/public/makers/anthropic.svg"),
        "openai" => include_bytes!("../../ui/public/makers/openai.svg"),
        "google" => include_bytes!("../../ui/public/makers/google.svg"),
        "deepseek" => include_bytes!("../../ui/public/makers/deepseek.svg"),
        "qwen" => include_bytes!("../../ui/public/makers/qwen.svg"),
        "zai" => include_bytes!("../../ui/public/makers/zai.svg"),
        "moonshot" => include_bytes!("../../ui/public/makers/moonshot.svg"),
        "minimax" => include_bytes!("../../ui/public/makers/minimax.svg"),
        "mistral" => include_bytes!("../../ui/public/makers/mistral.svg"),
        "meta" => include_bytes!("../../ui/public/makers/meta.svg"),
        "xai" => include_bytes!("../../ui/public/makers/xai.svg"),
        "xiaomi" => include_bytes!("../../ui/public/makers/xiaomi.svg"),
        "nvidia" => include_bytes!("../../ui/public/makers/nvidia.svg"),
        "amazon" => include_bytes!("../../ui/public/makers/amazon.svg"),
        "claude" => include_bytes!("../../ui/public/agents/claude.svg"),
        "codex" => include_bytes!("../../ui/public/agents/codex.svg"),
        "agy" => include_bytes!("../../ui/public/agents/agy.svg"),
        "opencode" => include_bytes!("../../ui/public/agents/opencode.svg"),
        "pi" => include_bytes!("../../ui/public/agents/pi.svg"),
        "dsh" => include_bytes!("../../ui/public/agents/dsh.svg"),
        _ => return None,
    })
}

/// Text an agent wrote, with its links opened outside and its file links pointed at the run.
pub fn prose(source: &str, run: &str) -> El {
    thread_local!(static SMALL: MarkdownStyle = MarkdownStyle::from_kit(kit()).body_font(TextStyle::new(13.0, 400.0).lh(20.0)).heading_font(1, TextStyle::new(15.0, 600.0).lh(22.0)).heading_font(2, TextStyle::new(14.0, 600.0).lh(21.0)));
    let run = run.to_owned();
    let words = Markdown::new(source.to_owned()).selectable(true).wrap_anywhere(true).on_link(move |s: &mut App, link| s.pending_link = Some(link_target(&run, link)));
    SMALL.with(|style| words.render(style)).w_full()
}
pub fn link_target(run: &str, link: &str) -> String {
    if link.contains("://") || link.starts_with("mailto:") { link.to_owned() } else { api::file_url(run, link.trim_start_matches("./"), "files") }
}

/// Seconds since 1970 for an ISO time as the service writes it.
pub fn seconds(iso: &str) -> Option<i64> {
    let n = |from: usize, to: usize| iso.get(from..to)?.parse::<i64>().ok();
    let (y, m, d) = (n(0, 4)?, n(5, 7)?, n(8, 10)?);
    let (y, m) = if m <= 2 { (y - 1, m + 9) } else { (y, m - 3) };
    let day = 365 * y + y.div_euclid(4) - y.div_euclid(100) + y.div_euclid(400) + (153 * m + 2) / 5 + d - 1 - 719_468;
    let zone = iso.get(19..).and_then(|rest| rest.find(['+', '-']).map(|i| &rest[i..]));
    let zone = zone.and_then(|z| Some((if z.starts_with('-') { -1 } else { 1 }) * (z.get(1..3)?.parse::<i64>().ok()? * 60 + z.get(4..6)?.parse::<i64>().ok()?))).unwrap_or(0);
    Some(day * 86_400 + n(11, 13)? * 3600 + n(14, 16)? * 60 + n(17, 19)? - zone * 60)
}

pub fn listed(value: &Value) -> String {
    let text = api::show(value);
    if text.is_empty() { "none".into() } else { text }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn times_are_read_with_their_zone() {
        assert_eq!(seconds("1970-01-01T00:00:00Z"), Some(0));
        assert_eq!(seconds("2026-12-22T16:59:52+00:00"), Some(1_797_958_792));
        assert_eq!(seconds("2026-12-22T22:59:52.123456+06:00"), Some(1_797_958_792));
        assert_eq!(seconds("soon"), None);
    }

    #[test]
    fn report_links_stay_on_the_run() {
        assert_eq!(link_target("r", "https://a.b/c"), "https://a.b/c");
        assert!(link_target("r", "./plots/x.html").ends_with("/api/goal-runs/r/files/plots/x.html"));
    }
}
