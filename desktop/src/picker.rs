//! Every model of every agent in one place, and how hard it should think. Any of them can take the next turn.

use rune::{Drag, El, Icon, Key, KeyEvent, LoopSpec, ScrollSpec, Spring, TextEdit, TextStyle, Tx, col, el, icon, row, text, text_input};
use rune_kit::{Placement, Popover};

use crate::api::{By, Model};
use crate::look::*;
use crate::ui::*;
use crate::App;

#[derive(Default)]
pub struct Picker {
    pub open: bool,
    pub words: TextEdit,
    /// One agent, or "*" for what is starred. Empty: all of them.
    only: String,
    at: usize,
}

/// A reasoning level in words: its name, and when it is the right one.
pub fn level(id: &str) -> (&'static str, &'static str) {
    match id {
        "minimal" => ("Minimal", "Fastest. For questions."),
        "low" => ("Low", "Fast. For small changes."),
        "medium" => ("Medium", "Balanced. For most goals."),
        "high" => ("High", "Thorough. For demanding goals."),
        "xhigh" => ("Extra high", "Extensive. For conflicting limits."),
        "max" => ("Max", "Maximum depth. High usage."),
        "ultra" => ("Ultra", "Deepest available. Slow, highest usage."),
        "persistent" => ("Persistent", "Keeps at it until it is done."),
        _ => ("Auto", "Set by the model."),
    }
}

/// What an agent offers beside the level: its name, its sign, and what it costs.
fn mode(id: &str, agent: &str) -> (&'static str, &'static Icon, &'static str) {
    match id {
        "ultracode" => ("Ultracode", &WORKFLOW, "Several agents share the work. High usage."),
        _ => ("Fast", &BOLT, if agent == "claude" { "Up to 2.5x speed. Billed to usage credits." } else { "Up to 2x speed. Uses more of your plan." }),
    }
}

const TRACK: f32 = 376.0;
const KNOB: f32 = 82.0;
fn spot(i: usize, all: usize) -> f32 {
    KNOB / 2.0 + (TRACK - KNOB) * i as f32 / (all.max(2) - 1) as f32
}
/// The levels on one track. The knob carries the name and is dragged, clicked or moved with the arrow keys.
fn slide(all: &[String], at: &str, flow: bool) -> El {
    let (lit, n) = (all.iter().position(|e| e == at), all.len());
    let mut track = el().key("levels").role("slider").label(format!("Reasoning: {}", level(at).0)).focusable(true).size(TRACK, 32.0).radius(16.0).clip_rounded(16.0).fill(SURFACE_2)
        .on_drag(move |s: &mut App, d: &mut Drag, _| {
            let last = (n.max(2) - 1) as f32;
            s.step_to(((d.x - KNOB / 2.0) / (TRACK - KNOB) * last).round().clamp(0.0, last) as usize);
        })
        .on_key(|s: &mut App, e, _| match e.key {
            Key::Right | Key::Up => { s.step(1); true }
            Key::Left | Key::Down => { s.step(-1); true }
            _ => false,
        });
    if let Some(i) = lit {
        let mut fill = el().key("fill").absolute(0.0, 0.0).h(32.0).inert().clip_rounded(0.0).animated_width(spot(i, n), Spring::SMOOTH).linear_gradient(1.571, [(0.0, COPPER.alpha(0.05)), (1.0, COPPER.alpha(0.4))]);
        if flow { // several of them at work
            fill = fill.child(el().key("stream").pin(Some(0.0), Some(0.0), Some(0.0), Some(0.0)).linear_gradient(1.571, [(0.3, COPPER.alpha(0.0)), (0.5, COPPER.alpha(0.5)), (0.7, COPPER.alpha(0.0))]).looping(LoopSpec::slide(1.6, [-1.0, 0.0], [1.0, 0.0])));
        }
        track = track.child(fill);
    }
    track = track.children((0..n).map(|k| el().key(format!("dot-{k}")).absolute(spot(k, n) - 2.0, 14.0).size(4.0, 4.0).radius(2.0).inert().fill(if lit.is_some_and(|i| k <= i) { COPPER } else { INK_4 })));
    if let Some(i) = lit {
        track = track.child(row().key("knob").absolute(0.0, 3.0).inert().child(el().key("way").h(26.0).animated_width(spot(i, n) - KNOB / 2.0 + 3.0, Spring::SMOOTH))
            .child(el().size(KNOB - 6.0, 26.0).radius(13.0).center().fill(COPPER).child(text(level(at).0).font(TextStyle::new(12.0, 600.0)).color(GROUND))));
    }
    track
}
/// One of the things that are on or off.
fn switch(id: &str, agent: &str, on: bool) -> El {
    let ((title, mark, about), own) = (mode(id, agent), id.to_owned());
    row().key(format!("mode-{id}")).role("switch").checked(on).label(title).w_full().h(28.0).gap(8.0).center_y().child(icon(mark, 14.0).color(if on { COPPER } else { INK_3 })).child(text(title).font(TextStyle::new(12.0, 500.0)).color(INK))
        .child(say(about, 12.0, INK_3).truncate().grow(1.0).flex_basis(0.0).min_w(0.0))
        .child(row().size(32.0, 18.0).radius(9.0).padding(2.0).fill(if on { COPPER } else { SURFACE_3 }).child(el().key("way").h(14.0).animated_width(if on { 14.0 } else { 0.0 }, Spring::SMOOTH)).child(el().size(14.0, 14.0).radius(7.0).fill(if on { GROUND } else { INK_3 })))
        .on_press(move |s: &mut App| s.toggle(&own))
}

/// Every word must be in the name, the agent or the provider. Without words: what is starred, then the short list.
fn matching<'a>(models: &'a [Model], stars: &[String], only: &str, label: impl Fn(&str) -> String, words: &str) -> Vec<&'a Model> {
    let words = words.to_lowercase();
    let starred = |m: &&Model| stars.contains(&m.key());
    let here = models.iter().filter(|m| match only { "" => true, "*" => starred(m), agent => m.agent == agent });
    if words.trim().is_empty() {
        return if only == "*" { here.collect() } else { here.clone().filter(starred).chain(here.filter(|m| m.top && !starred(m))).collect() };
    }
    here.filter(|m| { let all = format!("{} {} {}", m.by.label, label(&m.agent), m.id).to_lowercase(); words.split_whitespace().all(|w| all.contains(w)) }).collect()
}

impl App {
    /// What the picker lists now. shortcut: a hundred rows, more words find the rest.
    fn listed(&self) -> Vec<&Model> {
        let mut found = matching(&self.models, &self.saved.stars, &self.picker.only, |a| self.agent_label(a), &self.picker.words.text);
        found.truncate(100);
        found
    }
    fn step(&mut self, by: isize) {
        let efforts = self.model().map(|m| m.efforts.clone()).unwrap_or_default();
        let at = efforts.iter().position(|e| *e == self.effort()).map_or(if by > 0 { 0 } else { efforts.len() as isize - 1 }, |i| i as isize + by);
        if let Some(next) = efforts.get(at.clamp(0, (efforts.len() as isize - 1).max(0)) as usize).cloned() {
            self.think(&next);
        }
    }
    fn step_to(&mut self, i: usize) {
        let next = self.model().and_then(|m| m.efforts.get(i)).filter(|e| **e != self.effort()).cloned();
        if let Some(next) = next { self.think(&next); }
    }
    fn keys(&mut self, e: &KeyEvent, tx: &mut Tx) -> bool {
        let empty = self.picker.words.text.is_empty();
        match e.key {
            Key::Enter => {
                let picked = self.listed().get(self.picker.at).map(|m| (m.agent.clone(), m.id.clone()));
                if let Some((agent, model)) = picked { self.choose_model(&agent, &model); }
                self.picker = Picker::default();
                tx.focus_when_shown("goal", false);
            }
            Key::Down => self.picker.at = (self.picker.at + 1).min(self.listed().len().saturating_sub(1)),
            Key::Up => self.picker.at = self.picker.at.saturating_sub(1),
            Key::Right if empty => self.step(1),
            Key::Left if empty => self.step(-1),
            _ => return false,
        }
        if let Some(m) = self.listed().get(self.picker.at) { tx.scroll_into_view(format!("model-{}", m.key())); }
        true
    }
}

pub fn picker(s: &App, layer: &mut Vec<El>) -> El {
    let by = s.by();
    let (agent, model) = s.worker();
    let (efforts, effort) = (s.model().map(|m| m.efforts.clone()).unwrap_or_default(), s.effort());
    let (offered, on) = (s.model().map(|m| m.modes.clone()).unwrap_or_default(), s.modes());
    let has = |mode: &str| on.iter().any(|m| m == mode);
    let (ultra, fast) = (has("ultracode"), has("fast"));
    let name = if ultra { "Ultracode" } else { level(&effort).0 };
    let mut said = format!("Model: {}", by.label);
    if !efforts.is_empty() { said += &format!(", reasoning {name}"); }
    if fast { said += ", fast"; }
    let mut trigger = row().shrink().min_w(0.0).h(32.0).px(10.0).gap(7.0).center_y().radius(16.0).fill(if s.picker.open { SURFACE_3 } else { SURFACE_1 }).hover_fill(SURFACE_3)
        .label(said).child(maker(s, &by, &agent, 16.0)).child(say(by.label.trim_start_matches("Claude ").to_owned(), 12.0, INK_2).truncate().max_w(180.0).shrink().min_w(0.0));
    if !efforts.is_empty() { trigger = trigger.child(say(name, 12.0, INK_3)); }
    if fast { trigger = trigger.child(icon(&BOLT, 13.0).color(WARN)); }
    let trigger = trigger.on_press(|s: &mut App, tx: &mut Tx| {
        s.picker = Picker { open: !s.picker.open, ..Picker::default() };
        if s.picker.open { tx.focus_when_shown("models-search", false); }
    });
    let pop = Popover::new("models").trigger(trigger).open(s.picker.open).label("Model and reasoning").anchor_key("composer-bar").focus_return_key("models-trigger").placement(Placement::TopStart).gutter(0.0).padding(0.0).width(400.0).surface_fill(SURFACE_1)
        .on_close(|s: &mut App| s.picker = Picker::default());
    if !s.picker.open {
        return pop.build(kit(), layer);
    }
    let search = row().w_full().h(40.0).px(12.0).gap(8.0).center_y().child(icon(&SEARCH, 14.0).color(INK_3))
        .child(text_input(&s.picker.words, TextStyle::new(13.0, 400.0)).key("models-search").label("Search models").placeholder(format!("Search {} models", s.models.len()), INK_3).color(INK).grow(1.0).min_w(0.0)
            .on_edit(|s: &mut App| { s.picker.at = 0; &mut s.picker.words }).on_key_preview(|s: &mut App, e, tx| s.keys(e, tx)));
    let filter = |id: &str, name: String, mark: El| {
        let (on, id) = (s.picker.only == id, id.to_owned());
        el().key(format!("only-{id}")).size(28.0, 28.0).radius(8.0).center().label(name.clone()).help(name).checked(on).fill(if on { SURFACE_3 } else { SURFACE_1 }).hover_fill(if on { SURFACE_3 } else { SURFACE_2 })
            .child(mark.opacity(if on { 1.0 } else { 0.65 }))
            .on_press(move |s: &mut App, tx: &mut Tx| { s.picker.only = if s.picker.only == id { String::new() } else { id.clone() }; s.picker.at = 0; tx.focus_when_shown("models-search", false); })
    };
    let star = if s.picker.only == "*" { icon(&STARRED, 15.0).color(COPPER) } else { icon(&STAR, 15.0).color(INK) };
    let filters = row().w_full().px(8.0).pb(8.0).gap(4.0).border_sides([0.0, 0.0, 1.0, 0.0], LINE).child(filter("*", "Starred".into(), star))
        .children(s.usable().into_iter().map(|a| filter(a.id, a.label.into(), logo(s, a.id, 16.0))));

    let found = s.listed();
    let mut list = col().key("models-list").role("listbox").label("Models").w_full().h(256.0).shrink().min_h(96.0).padding(4.0).scroll(ScrollSpec { stick_bottom: false });
    if found.is_empty() {
        list = list.child(say(if s.picker.only == "*" && s.picker.words.text.is_empty() { "Starred models appear here" } else { "No matching model" }, 12.0, INK_3).px(8.0).py(12.0));
    }
    for (i, m) in found.into_iter().enumerate() {
        let (mine, kept, key) = (m.agent == agent && m.id == model, s.saved.stars.contains(&m.key()), m.key());
        let through = if m.from.is_empty() { s.agent_label(&m.agent) } else { format!("{}, {}", s.agent_label(&m.agent), m.from) };
        let (to_agent, to_model) = (m.agent.clone(), m.id.clone());
        let By { label, .. } = &m.by;
        let mut line = row().key(format!("model-{key}")).role("option").a11y_selected(mine).label(label.clone()).w_full().h(32.0).px(8.0).gap(8.0).center_y().radius(8.0)
            .fill(if i == s.picker.at { SURFACE_3 } else if mine { SURFACE_2 } else { SURFACE_1 }).hover_fill(SURFACE_3)
            .child(maker(s, &m.by, &m.agent, 16.0)).child(say(label.clone(), 13.0, INK).truncate().shrink()).child(say(through, 12.0, INK_3).truncate().grow(1.0).flex_basis(0.0).min_w(40.0));
        if mine { line = line.child(icon(&CHECK, 13.0).color(COPPER)); }
        list = list.child(line.child(el().key("star").size(24.0, 24.0).radius(6.0).center().label(format!("{} {label}", if kept { "Unstar" } else { "Star" })).hover_fill(SURFACE_2)
            .child(icon(if kept { &STARRED } else { &STAR }, 13.0).color(if kept { COPPER } else { LINE_STRONG })).on_press(move |s: &mut App| s.star(&key)))
            .on_press(move |s: &mut App| s.choose_model(&to_agent, &to_model)));
    }
    let mut pop = pop.child(search).child(filters).child(list);
    if !efforts.is_empty() || !offered.is_empty() {
        let mut foot = col().w_full().px(12.0).pt(12.0).pb(12.0).gap(8.0).fill(SURFACE_0).border_sides([1.0, 0.0, 0.0, 0.0], LINE).corners([0.0, 0.0, 12.0, 12.0]);
        if !efforts.is_empty() {
            foot = foot.child(row().w_full().gap(8.0).center_y().child(text("Reasoning").font(TextStyle::new(12.0, 500.0)).color(INK)).child(say(level(&effort).1, 12.0, INK_3).truncate().align(rune::Align::End).grow(1.0).flex_basis(0.0).min_w(0.0)))
                .child(slide(&efforts, &effort, ultra));
        }
        pop = pop.child(foot.children(offered.iter().map(|id| switch(id, &agent, on.contains(id)))));
    }
    pop.build(kit(), layer)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_search_finds_models_by_name_agent_and_provider() {
        let model = |agent: &str, id: &str, label: &str, top| Model { agent: agent.into(), id: id.into(), top, by: By { label: label.into(), maker: None }, ..Model::default() };
        let models = [model("claude", "claude-opus-5-6", "Claude Opus 5.6", true), model("pi", "openrouter/qwen/qwen4-max", "Qwen4 Max", false)];
        let stars = [models[1].key()];
        let find = |stars: &[String], only: &str, words: &str| matching(&models, stars, only, |a| if a == "pi" { "Pi".into() } else { "Claude Code".into() }, words).iter().map(|m| m.agent.clone()).collect::<Vec<_>>();
        for (kept, only, words, found) in [(&[][..], "", "", vec!["claude"]), (&[], "", "opus 5.6", vec!["claude"]), (&[], "", "PI qwen", vec!["pi"]), (&[], "", "nothing", vec![]), (&[], "pi", "opus", vec![]),
            (&stars, "", "", vec!["pi", "claude"]), (&stars, "*", "", vec!["pi"])] {
            assert_eq!(find(kept, only, words), found, "{only} {words}");
        }
    }
}
