//! The opening screen: which agents are here, what this computer computes with, and the tools arriving.

use rune::{El, Icon, LoopSpec, ScrollSpec, Spring, TextStyle, Transition, col, el, icon, row, text};

use crate::App;
use crate::api::Tool;
use crate::here::{Agent, State};
use crate::look::*;
use crate::bots::{self, Scene, team};
use crate::clikit;
use crate::ui::*;

pub fn spinner(size: f32) -> El {
    el().center().child(icon(&LOADER, size).color(INK_3)).looping(LoopSpec::rotation(1.0).essential(true))
}
fn done(name: &str) -> El {
    land(el().key("done").size(18.0, 18.0).radius(9.0).center().fill(PASS.alpha(0.16)).label(name).child(icon(&CHECK, 11.0).color(PASS)))
}

/// One part of the screen: its name on the left, its rows on the right.
fn band(name: &str, rows: impl IntoIterator<Item = El>) -> El {
    row().key(name.to_owned()).w_full().py(5.0).border_sides([1.0, 0.0, 0.0, 0.0], LINE)
        .child(el().w(152.0).h(32.0).center_y().child(say(name, 13.0, INK_3)))
        .child(col().grow(1.0).min_w(0.0).role("list").label(name).children(rows))
}

fn agent(s: &App, a: &Agent) -> El {
    let id = a.id;
    let end = match a.state {
        State::Checking => spinner(14.0).key("checking").label(format!("Checking {}", a.label)),
        State::Ready => done(&format!("{} is ready", a.label)),
        State::SignedOut => primary("Sign in").label(format!("Sign in to {}", a.label)).on_press(move |s: &mut App| s.sign_in(id)),
        State::Missing => { let link = a.install; quiet("Install").label(format!("Install {}", a.label)).on_press(move |s: &mut App| s.pending_link = Some(link.into())) }
    };
    let here = a.state != State::Missing;
    let line = row().w_full().h(36.0).gap(12.0).center_y().child(logo(s, id, 20.0).opacity(if here { 1.0 } else { 0.4 }))
        .child(text(a.label).font(TextStyle::new(14.0, 500.0)).color(if here { INK } else { INK_4 }).grow(1.0).min_w(0.0)).child(end);
    let mut out = col().key(id).role("listitem").w(CELL).child(line);
    if let Some(note) = s.notes.get(id).filter(|_| !a.ready()) {
        out = out.child(say(note.clone(), 12.0, INK_3).wrap().w_full().pl(32.0).pb(8.0).role("status"));
    }
    out
}

/// One hardware item on the single-line "This computer" bar: icon + model/number, full detail on hover.
fn spec(mark: &'static Icon, key: &str, value: El, tip: String, shrink: bool) -> El {
    let item = row().key(key.to_owned()).role("listitem").gap(5.0).center_y().help(tip)
        .child(icon(mark, 13.5).color(INK_3))
        .child(value);
    if shrink { item.shrink().min_w(0.0) } else { item }
}

/// The whole machine in one clean horizontal line: OS, CPU model & cores/threads, GPU model & VRAM, and RAM.
fn computer(s: &App) -> El {
    let m = &s.machine;
    let sep = || el().size(1.0, 12.0).fill(LINE);
    let gpu_val = if !s.gpu_checked {
        row().gap(5.0).center_y().child(spinner(12.0)).child(say("GPU", 12.5, INK_3))
    } else {
        say(m.gpu.clone(), 12.5, if m.gpu_found { INK } else { INK_3 }).truncate().shrink().min_w(0.0)
    };
    let mut line = row().key("specs").w_full().h(36.0).gap(10.0).center_y()
        .child(spec(&LAPTOP, "os", say(m.os.clone(), 12.5, INK_2), m.os_full.clone(), false))
        .child(sep())
        .child(spec(&CPU, "cpu", say(m.cpu.clone(), 12.5, INK_2).truncate().shrink().min_w(0.0), m.cpu_full.clone(), true))
        .child(sep())
        .child(spec(&MONITOR, "gpu", gpu_val, m.gpu_full.clone(), true));
    if !m.ram.is_empty() {
        line = line.child(sep()).child(spec(&MEMORY, "ram", say(m.ram.clone(), 12.5, INK_2), m.ram_full.clone(), false));
    }
    line
}

const CELL: f32 = (bots::WIDTH - 152.0 - 24.0) / 2.0;

/// One tool of the toolbox. A line under its name fills while it arrives.
fn tool(t: &Tool) -> El {
    let (end, help) = match t.state.as_str() {
        "ready" => (done(&format!("{} is ready", t.title)), t.name.clone()),
        "failed" => (icon(&ALERT, 14.0).color(WARN), format!("{}: {}", t.name, t.note)),
        "unsupported" => (icon(&X, 14.0).color(INK_4), format!("{}: {}", t.name, t.note)),
        "working" => (t.part().map_or_else(|| spinner(13.0), |part| mono(format!("{:.0}%", part * 100.0), 11.0, INK_3)), format!("Setting up {}", t.name)),
        _ => (el(), format!("{} comes next", t.name)),
    };
    let ready = t.is("ready");
    // Tools of an unknown size show light passing over the line instead.
    let line = if t.is("working") && t.part().is_none() {
        el().key("line").size(CELL, 2.0).clip_rounded(1.0).fill(SURFACE_3).child(el().key("sweep").size(CELL, 2.0)
            .linear_gradient(1.571, [(0.2, COPPER.alpha(0.0)), (0.5, COPPER), (0.8, COPPER.alpha(0.0))]).looping(LoopSpec::slide(1.4, [-1.0, 0.0], [1.0, 0.0])))
    } else {
        el().key("line").size(CELL, 2.0).clip_rounded(1.0).fill(SURFACE_3)
            .child(el().key("filled").h(2.0).fill(if ready { PASS.alpha(0.7) } else { COPPER }).animated_width(if ready { CELL } else { CELL * t.part().unwrap_or(0.0) }, Spring::SMOOTH))
    };
    col().key(t.id.clone()).role("listitem").w(CELL).h(41.0).help(help)
        .child(row().w_full().h(34.0).gap(6.0).center_y().child(col().grow(1.0).min_w(0.0).gap(1.0).child(say(t.title.clone(), 13.0, if ready { INK } else { INK_3 }).truncate().w_full())
            .child(say(t.label.clone(), 11.0, INK_4).truncate().w_full())).child(end)).child(line)
}

/// Active tool shown in the one-by-one cli-kit stage: pinned tool first, else actively installing tool, else auto-cycling slot.
fn active_tool(s: &App) -> usize {
    if s.tools.is_empty() { return 0; }
    if let Some(i) = s.tool_pick { return i % s.tools.len(); }
    if let Some(i) = s.tools.iter().position(|t| t.is("working")) { return i; }
    s.tool_slot % s.tools.len()
}

/// Compact, lively one-by-one OpenVertical x cli-kit animated showcase for the Toolbox band.
fn toolbox_stage(s: &App) -> Vec<El> {
    if s.tools.is_empty() {
        return vec![row().h(36.0).gap(8.0).center_y().child(spinner(14.0)).child(say("Loading toolbox", 13.0, INK_3))];
    }
    let total = s.tools.len();
    let idx = active_tool(s);
    let t = &s.tools[idx];
    let theme = clikit::theme_for(&t.id);
    let ready_count = s.tools.iter().filter(|x| x.is("ready")).count();
    let working = t.is("working");
    let ready = t.is("ready");
    let failed = t.is("failed");
    let part = t.part();

    let badge = match t.state.as_str() {
        "ready" => el().size(18.0, 18.0).radius(9.0).center().fill(PASS.alpha(0.16)).label(format!("{} is ready", t.title)).child(icon(&CHECK, 11.0).color(PASS)),
        "failed" => icon(&ALERT, 14.0).color(WARN),
        "unsupported" => icon(&X, 14.0).color(INK_4),
        "working" => clikit::spinner_canvas(16.0, COPPER),
        _ => clikit::spinner_canvas(16.0, INK_3),
    };
    let status_text = match t.state.as_str() {
        "ready" => "Ready".into(),
        "working" => part.map_or_else(|| "Installing".into(), |p| format!("{:.0}%", p * 100.0)),
        "failed" => "Retry queued".into(),
        "unsupported" => "Skipped".into(),
        _ => "Queued".into(),
    };
    let status_color = if ready { PASS } else if working { COPPER } else if failed { WARN } else { INK_3 };

    let prev = el().key("tool-prev").size(22.0, 22.0).radius(6.0).center().fill(SURFACE_2).hover_fill(SURFACE_3).border(1.0, LINE_STRONG)
        .label("Previous tool").child(icon(&CHEVRON_LEFT, 11.0).color(INK_2))
        .on_press(move |s: &mut App| {
            let n = s.tools.len().max(1);
            let cur = active_tool(s);
            s.tool_pick = Some((cur + n - 1) % n);
        });
    let next = el().key("tool-next").size(22.0, 22.0).radius(6.0).center().fill(SURFACE_2).hover_fill(SURFACE_3).border(1.0, LINE_STRONG)
        .label("Next tool").child(icon(&CHEVRON_RIGHT, 11.0).color(INK_2))
        .on_press(move |s: &mut App| {
            let n = s.tools.len().max(1);
            let cur = active_tool(s);
            s.tool_pick = Some((cur + 1) % n);
        });

    let head = row().w_full().gap(8.0).center_y()
        .child(badge)
        .child(col().grow(1.0).min_w(0.0).gap(2.0)
            .child(row().gap(8.0).center_y()
                .child(text(t.title.clone()).font(TextStyle::new(14.0, 600.0)).color(INK).truncate())
                .child(el().px(6.0).py(1.5).radius(5.0).fill(SURFACE_2).child(mono(theme.tag, 10.5, INK_3).truncate())))
            .child(say(t.label.clone(), 11.5, INK_3).truncate().w_full()))
        .child(mono(format!("{:02}/{:02}", idx + 1, total), 11.0, INK_4))
        .child(row().gap(4.0).child(prev).child(next));

    let toy_w = 264.0;
    let bar_w = 196.0;
    let stage = row().w_full().gap(14.0).center_y()
        .child(el().key(format!("toy-{}", t.id)).radius(8.0).px(8.0).py(6.0).fill(GROUND).border(1.0, LINE)
            .child(clikit::toy_canvas(&t.id, toy_w, 46.0, working, part.unwrap_or(if ready { 1.0 } else { 0.4 }))))
        .child(col().grow(1.0).min_w(0.0).gap(7.0)
            .child(row().w_full().center_y()
                .child(mono(status_text, 11.0, status_color).grow(1.0))
                .child(mono(if working { "cli-kit live" } else { "verified" }, 10.0, INK_4)))
            .child(clikit::bar_canvas(&t.id, bar_w, 12.0, &t.state, part)));

    let card = col().key(format!("tool-stage-{}", t.id)).w_full().padding(12.0).gap(10.0).radius(10.0).fill(SURFACE_1).border(1.0, LINE)
        .child(head).child(stage);

    // Interactive pill strip: one tiny capsule per tool, clickable to jump straight to its animation.
    let mut pills = row().gap(4.0).center_y().grow(1.0);
    for (i, item) in s.tools.iter().enumerate() {
        let on = i == idx;
        let it_theme = clikit::theme_for(&item.id);
        let fill = if on {
            if item.is("working") { COPPER } else { it_theme.accent }
        } else if item.is("ready") {
            PASS.alpha(0.45)
        } else if item.is("working") {
            COPPER.alpha(0.65)
        } else if item.is("failed") {
            WARN.alpha(0.65)
        } else {
            SURFACE_3
        };
        pills = pills.child(
            el().key(format!("pill-{}", item.id)).h(6.0).radius(3.0).fill(fill)
                .animated_width(if on { 22.0 } else { 8.0 }, Spring::SNAPPY)
                .label(item.title.clone()).help(format!("{}: {}", item.title, item.label))
                .on_press(move |s: &mut App| { s.tool_pick = Some(i); }),
        );
    }

    let disk: u64 = s.tools.iter().map(|x| x.disk).sum();
    let meta = if disk > 0 { format!("{ready_count}/{total} ready · {:.1} GB", disk as f64 / 1000.0) } else { format!("{ready_count}/{total} ready") };
    let toggle = el().key("tools-toggle").px(9.0).py(3.0).radius(8.0).fill(SURFACE_2).hover_fill(SURFACE_3).border(1.0, LINE)
        .label("Show all tools")
        .child(say(format!("All {total}"), 11.5, INK_2))
        .on_press(|s: &mut App| { s.tools_expanded = true; });
    let rail = row().w_full().pt(8.0).gap(10.0).center_y().child(pills).child(say(meta, 11.5, INK_4)).child(toggle);

    vec![card, rail]
}

/// Who does the engineering and what this computer computes with. Every start opens here.
pub fn bench(s: &App) -> El {
    let ready = s.usable().len();
    let (bright, muted) = match ready {
        0 if s.looking() => ("Meet your team.", "Finding your agents.".into()),
        0 => ("Connect an agent.", "Use your own subscription.".into()),
        n => ("Your team is ready.", format!("{n} agent{} connected.", if n == 1 { "" } else { "s" })),
    };
    let title = |words: String, color| text(words).font(TextStyle::new(24.0, 600.0)).color(color);
    // The ones that are here come first. That is known at once, so nothing moves about later.
    let mut agents: Vec<&Agent> = s.agents.iter().collect();
    agents.sort_by_key(|a| a.state == State::Missing);
    let pairs = |cells: Vec<El>| {
        let mut cells = cells.into_iter();
        std::iter::from_fn(move || cells.next().map(|one| [Some(one), cells.next()])).enumerate().map(|(i, two)| row().key(i.to_string()).gap(24.0).children(two.into_iter().flatten())).collect::<Vec<El>>()
    };
    let mut tools = if s.tools_expanded {
        let mut rows = pairs(s.tools.iter().map(tool).collect());
        let disk: u64 = s.tools.iter().map(|t| t.disk).sum();
        let meta = if disk > 0 { format!("{:.1} GB on disk. Removed on uninstall.", disk as f64 / 1000.0) } else { String::new() };
        let collapse = el().key("tools-collapse").px(8.0).py(3.0).radius(6.0).hover_fill(SURFACE_2)
            .label("Compact animated view")
            .child(say("Animated view", 11.5, INK_3))
            .on_press(|s: &mut App| { s.tools_expanded = false; });
        rows.push(row().w_full().pt(4.0).pb(4.0).center_y().child(say(meta, 12.0, INK_4).grow(1.0)).child(collapse));
        rows
    } else {
        toolbox_stage(s)
    };
    let failed = s.tools.iter().find(|t| t.is("failed")).map(|t| format!("{} could not be set up: {} Retrying every five minutes.", t.title, t.note));
    if let Some(trouble) = s.trouble.clone().filter(|_| s.runs.is_none()).or(failed) {
        tools.push(say(trouble, 12.0, WARN).wrap().w_full().pt(8.0).pb(4.0).role("alert"));
    }
    let parts = [computer(s)];
    let mut foot = row().w_full().pt(14.0).gap(8.0).center_y().border_sides([1.0, 0.0, 0.0, 0.0], LINE)
        .child(row().grow(1.0).min_w(0.0).gap(10.0).center_y().role("status").children(s.installing().into_iter().flat_map(|words| [spinner(13.0), say(words, 12.0, INK_3)])));
    // Results stay readable without an agent. With no goals yet there would be nothing to see.
    if ready == 0 && s.runs.as_ref().is_some_and(|runs| !runs.is_empty()) {
        foot = foot.child(quiet("View goals").h(36.0).px(16.0).radius(18.0).border(0.0, LINE).on_press(App::enter));
    }
    let go = primary(if s.entered { "Done" } else { "Start" }).key("start").h(36.0).px(22.0).radius(18.0);
    foot = foot.child(if ready > 0 { go.on_press(App::enter) } else { go.opacity(0.35).disabled(true) });
    let agents = band("Agents", pairs(agents.into_iter().map(|a| agent(s, a)).collect()));
    let line = |name: &str, end: El| row().key(name.to_owned()).role("listitem").w_full().h(36.0).gap(12.0).center_y().child(say(name, 14.0, INK).grow(1.0)).child(end);
    let page = if s.entered {
        let version = match s.update.clone() {
            Some(update) => primary(&format!("Get {}", update.version)).on_press(move |s: &mut App| s.pending_link = Some(update.url.clone())),
            None => say(env!("CARGO_PKG_VERSION"), 13.0, INK_3),
        };
        let goals = crate::api::home().join(".openvertical").join("runs").display().to_string();
        col().w(bots::WIDTH).child(title("Settings".into(), INK).pb(12.0)).child(agents).child(band("This computer", parts)).child(band("Toolbox", tools))
            .child(band("OpenVertical", [line("Version", version), line("Your goals", say(goals, 13.0, INK_3))]))
    } else {
        col().w(bots::WIDTH)
        .child(team("opening", if ready > 0 { Scene::Found } else { Scene::Looking }, 60.0))
        .child(row().w_full().pt(20.0).pb(16.0).gap(8.0).center().role("status").child(title(bright.into(), INK)).child(title(muted, INK_4)))
        .child(agents).child(band("This computer", parts)).child(band("Toolbox", tools))
    }.child(foot);
    col().key("bench").pin(Some(0.0), Some(0.0), Some(0.0), Some(0.0)).fill(GROUND).padding(20.0).items_center().scroll(ScrollSpec { stick_bottom: false })
        .role("dialog").label(if s.entered { "Settings" } else { "Your bench" }).modal(true, |_: &mut App| {}).transition(Transition::asymmetric(Transition::identity(), Transition::opacity()))
        .child(col().w_full().grow(1.0).items_center().justify_center().child(page))
}
