//! The conversation: what was asked, what the agents did, and what needs an answer.

use rune::{Beat, Easing, El, FileDialogOptions, Key, LoopSpec, ScrollSpec, Sequence, SurfaceFit, TextStyle, Tx, col, el, icon, row, text};
use rune_kit::TextArea;
use serde_json::json;

use crate::api::{self, By, Entry, Run, Stage, show};
use crate::look::*;
use crate::bots::{Acts, Mood, bot as worker, still as mini_bot};
use crate::picker::{level, picker};
use crate::ui::*;
use crate::{App, Tab};

/// Codex records the whole shell call; people want the command inside it.
fn command(text: &str) -> &str {
    let end = match text.strip_prefix('"') {
        Some(rest) => rest.find('"').map(|i| i + 2),
        None => text.find(".exe").map(|i| i + 4).or_else(|| text.find(' ')),
    };
    let Some(end) = end else { return text };
    let program = text[..end].trim_matches('"').rsplit(['/', '\\']).next().unwrap_or_default().to_lowercase();
    if !["pwsh", "powershell", "bash", "sh", "cmd"].contains(&program.trim_end_matches(".exe")) {
        return text;
    }
    let mut rest = text[end..].trim_start();
    while rest.starts_with(['-', '/']) {
        let (flag, after) = rest.split_once(char::is_whitespace).unwrap_or((rest, ""));
        rest = after.trim_start();
        if ["-command", "-c", "-lc", "/c"].contains(&flag.to_lowercase().as_str()) {
            return match rest.chars().next().filter(|c| *c == '"' || *c == '\'') {
                Some(quote) => rest[1..].strip_suffix(quote).unwrap_or(&rest[1..]),
                None => rest,
            };
        }
    }
    text
}

enum Part<'a> {
    Say(&'a str),
    Steps(Vec<&'a Entry>),
}

/// One block per agent turn. Consecutive tool calls fold into one line; what the agent says stays readable.
fn turns(entries: &[Entry]) -> Vec<(&str, &By, Vec<Part<'_>>)> {
    let mut out: Vec<(&str, Option<i64>, &By, Vec<Part>)> = Vec::new();
    for e in entries {
        if out.last().is_none_or(|(stage, turn, ..)| *stage != e.stage || *turn != e.turn) {
            out.push((&e.stage, e.turn, &e.by, Vec::new()));
        }
        let parts = &mut out.last_mut().unwrap().3;
        match (&e.tool, parts.last_mut()) {
            (None, _) => parts.push(Part::Say(&e.text)),
            (Some(_), Some(Part::Steps(steps))) => steps.push(e),
            _ => parts.push(Part::Steps(vec![e])),
        }
    }
    out.into_iter().map(|(stage, _, by, parts)| (stage, by, parts)).collect()
}

fn steps(s: &App, key: String, stage: Option<Stage>, steps: &[&Entry]) -> El {
    let open = s.unfolded.contains(&key);
    let name = |e: &Entry| e.tool.clone().unwrap_or_default();
    let mut title = match steps {
        [one] => Some(command(&one.text)).filter(|t| !t.is_empty()).map_or_else(|| name(one), str::to_owned),
        many => format!("{} steps", many.len()),
    };
    if steps.iter().any(|e| e.parallel) {
        title += ", in parallel";
    }
    let mut fold = row().key("fold").w_full().gap(5.0).center_y().label(title.clone())
        .child(icon(if open { &CHEVRON } else { &CHEVRON_RIGHT }, 12.0).color(INK_4));
    if let Some(st) = stage {
        fold = fold.child(mini_bot(st, 14.0));
    }
    let mut out = col().key(key.clone()).w_full().gap(4.0).child(
        fold.child(say(title.replace('\n', " "), 12.0, INK_4).truncate().grow(1.0).min_w(0.0))
            .on_press(move |s: &mut App| if !s.unfolded.remove(&key) { s.unfolded.insert(key.clone()); }),
    );
    if open {
        out = out.child(col().w_full().pl(12.0).ml(6.0).gap(5.0).border_sides([0.0, 0.0, 0.0, 1.0], LINE).children(steps.iter().map(|e| {
            col().w_full().child(say(name(e), 12.0, INK_2)).child(mono(command(&e.text), 11.0, INK_4).wrap_anywhere().w_full().selectable(true))
        })));
    }
    out
}

fn message(s: &App, run: &Run, again: bool) -> El {
    let mut out = col().w_full().gap(16.0);
    if !again && !run.attachments.is_empty() {
        out = out.child(row().w_full().gap(8.0).flex_wrap().children(run.attachments.iter().map(|name| {
            let link = api::file_url(&run.id, &format!("attachments/{name}"), "files");
            file_card(name, kind(name), INK_4, None).key(name.clone()).label(name.clone()).hover_fill(SURFACE_3).on_press(move |s: &mut App| s.pending_link = Some(link.clone()))
        })));
    }
    if !again {
        out = out.child(col().w_full().px(12.0).py(10.0).radius(16.0).fill(SURFACE_3)
            .child(text(run.message.clone()).font(TextStyle::new(13.0, 400.0).lh(20.0)).color(INK).wrap_anywhere().w_full().selectable(true)));
    }
    if let Some(answer) = &run.answer {
        return out.child(prose(answer, &run.id).key("answer"));
    }
    for (i, (stage, by, parts)) in turns(&run.activity).into_iter().enumerate() {
        let known = Stage::named(stage);
        let mut head = row().gap(6.0).center_y();
        if let Some(st) = known {
            head = head.child(mini_bot(st, 18.0));
        }
        head = head.child(text(known.map_or_else(|| crate::api::upper(stage), |s| s.label().into())).font(TextStyle::new(12.0, 500.0)).color(known.map_or(INK, stage_color)));
        if !by.label.is_empty() {
            head = head.child(row().gap(5.0).center_y().child(maker(s, by, &run.agent, 12.0)).child(say(by.label.clone(), 12.0, INK_4)));
        }
        let mut block = col().key(format!("turn-{i}")).w_full().gap(8.0).child(head);
        for (j, part) in parts.into_iter().enumerate() {
            block = block.child(match part {
                Part::Say(words) => prose(words, &run.id).key(format!("say-{j}")),
                Part::Steps(list) => steps(s, format!("{}-{i}-{j}", run.id), known, &list),
            });
        }
        out = out.child(block);
    }
    out
}

/// What work in one stage is about: of the simulations, only the `live` ones. The audit goes over all of it.
fn acts(run: &Run, stage: Stage, live: &[&str]) -> Acts {
    let steps = run.steps.iter().filter(|x| (stage == Stage::Audit || crate::canvas::step_stage(&x.kind) == stage) && (live.is_empty() || x.id.as_str().is_some_and(|id| live.contains(&id))));
    Acts::of(steps.filter_map(|x| x.field.as_str()))
}

/// How the worker of one stage feels about where the run stands.
pub fn mood(run: &Run, stage: Stage) -> Mood {
    let Some(last) = run.attempts.iter().rfind(|a| a.is(stage)) else { return Mood::Asleep };
    match last.status.as_str() {
        "running" if run.busy() => Mood::Work(acts(run, stage, &last.parts.iter().filter(|p| p.status == "running").map(|p| p.step.as_str()).collect::<Vec<_>>())),
        "passed" | "partial" => Mood::Done,
        "failed" | "error" => Mood::Oops,
        _ => Mood::Idle,
    }
}

/// The one worker of a run, and on what. Simulations run side by side: it goes from one to the next for as long as they run.
/// Between and after work it shows how the run went.
pub fn at_work(run: &Run) -> (Stage, Mood, String) {
    if run.status != "running" {
        let mood = match run.status.as_str() { "verified" | "partial" | "answered" => Mood::Done, "failed" | "error" => Mood::Oops, "stopped" => Mood::Asleep, _ => Mood::Idle };
        return (run.attempts.last().and_then(|a| a.stage).unwrap_or(Stage::Design), mood, String::new());
    }
    let Some((stage, a)) = run.attempts.iter().rfind(|a| a.status == "running").and_then(|a| Some((a.stage?, a))) else { return (Stage::Design, Mood::Work(Acts::USUAL), "Planning".into()) };
    let live: Vec<&str> = a.parts.iter().filter(|p| p.status == "running").map(|p| p.title.as_str()).collect();
    (stage, mood(run, stage), if live.is_empty() { stage.doing().into() } else { live.join(", ") })
}

fn run_card(s: &App, run: &Run, selected: bool) -> El {
    let id = run.id.clone();
    let own = s.agent_label(&run.agent);
    let (stage, mood, what) = at_work(run);
    let mut state = row().key("work").child(worker(&format!("card-{}", run.id), stage, mood, 34.0));
    if run.status == "running" {
        state = state.role("status").label(what.clone()).help(what);
    }
    let active_run = s.run.as_ref().filter(|r| selected && !r.steps.is_empty());
    let line = |words: String, color| say(words, 12.0, color).wrap_anywhere().w_full();

    let mut actions: Vec<El> = Vec::new();
    if run.signed_out() {
        let agent = run.agent.clone();
        actions.push(primary(&format!("Sign in to {own}")).on_press(move |s: &mut App| s.sign_in(&agent)));
    }
    if run.status == "error" || run.status == "stopped" || (run.status == "failed" && !run.attempts.is_empty()) {
        let words = if run.status == "failed" { "Keep going" } else if run.resumes_at.is_some() { "Continue now" } else { "Continue" };
        let id = id.clone();
        actions.push(if run.signed_out() { quiet(words) } else { primary(words) }.on_press(move |s: &mut App| s.tell(&id, "resume", json!({}))));
    }
    if run.resumes_at.is_some() {
        let id = id.clone();
        actions.push(quiet("Stop").on_press(move |s: &mut App| s.tell(&id, "stop", json!({}))));
    }
    let effort = s.effort();
    let picked = s.model().filter(|m| m.agent != run.agent || Some(&m.id) != run.model.as_ref() || *run.effort.as_ref().unwrap_or(&m.effort) != effort);
    let mine = picked.is_some() && !effort.is_empty();
    let other = || s.models.iter().find(|m| run.status == "error" && m.default && m.agent != run.agent);
    if let Some(m) = picked.or_else(other).filter(|_| ["error", "stopped", "failed"].contains(&run.status.as_str())) {
        let (id, agent, model) = (id.clone(), m.agent.clone(), m.id.clone());
        let words = if mine { format!("Continue with {}, {} reasoning", m.by.label, level(&effort).0.to_lowercase()) } else { format!("Continue with {}", m.by.label) };
        actions.push(quiet(&words).on_press(move |s: &mut App| {
            s.choose_model(&agent, &model);
            let effort = s.effort();
            s.tell(&id, "resume", json!({ "agent": agent, "model": model, "effort": effort, "modes": s.modes() }));
        }));
    }
    if !selected {
        let open_id = id.clone();
        actions.push(quiet(&format!("Open run {}", run.number)).on_press(move |s: &mut App| s.show(&open_id, Some(Tab::Overview))));
    }

    let mut facts = row().w_full().gap(4.0).flex_wrap().justify_between();
    if let Some(r) = active_run {
        facts = facts.child(plan(s, r));
    }
    let note = run.note();
    if !note.is_empty() {
        let id = id.clone();
        let words = row().key("checks").child(say(note, 12.0, INK_3));
        facts = facts.child(if run.checks.is_empty() { words } else { words.on_press(move |s: &mut App| s.show(&id, Some(Tab::Checks))) });
    }
    // The worker stands at the head of the card, everything about its run beside it.
    let about = col().grow(1.0).min_w(0.0).gap(4.0)
        .child(row().w_full().gap(8.0).center_y()
            .child(strong(run.called(), 12.5).truncate().help(run.called()).grow(1.0).min_w(0.0))
            .child(run_status(run)))
        .child(row().w_full().gap(6.0).center_y()
            .child(maker(s, &run.by, &run.agent, 13.0))
            .child(say(run.effort.as_ref().map_or_else(|| run.by.label.clone(), |e| format!("{}, {}", run.by.label, level(e).0.to_lowercase())), 12.0, INK_4).truncate().shrink().min_w(0.0)))
        .child(facts);
    let top = row().w_full().gap(10.0);
    let top = if active_run.is_some_and(|r| s.unfolded.contains(&format!("plan-{}", r.id))) { top.items_start() } else { top.center_y() };
    let mut card = col().key("card").w_full().padding(10.0).gap(8.0).radius(12.0).fill(SURFACE_1).border(1.0, if selected { LINE_STRONG } else { LINE })
        .child(top.child(state).child(about));
    if run.exhausted == Some(true) {
        card = card.child(line(format!("Still failing after {} fixes. Keep going, or change the goal.", run.fixes), WARN));
    }
    if let Some(why) = &run.infeasible {
        card = card.child(col().w_full().padding(8.0).gap(4.0).radius(8.0).fill(SURFACE_2).child(line("The agent found no feasible design".into(), WARN)).child(prose(why, &run.id)));
    }
    if let Some(error) = &run.error {
        card = card.child(line(error.clone(), if run.resumes_at.is_some() { WARN } else { FAIL }));
    }
    for note in [s.notes.get(&run.id), s.notes.get(&run.agent).filter(|_| run.signed_out())].into_iter().flatten() {
        card = card.child(line(note.clone(), INK_3).role("status"));
    }
    if actions.is_empty() { card } else { card.child(row().w_full().gap(6.0).center_y().flex_wrap().children(actions)) }
}

/// What the agent set out to do, folded: the estimate, what it assumed, and the skills it opened.
fn plan(s: &App, run: &Run) -> El {
    let key = format!("plan-{}", run.id);
    let open = s.unfolded.contains(&key);
    let mut skills: Vec<String> = run.skills.values().flatten().map(|name| name.replace(['-', '_'], " ")).collect();
    skills.sort();
    skills.dedup();
    let count = |n: usize, what: &str| format!("{n} {what}{}", if n == 1 { "" } else { "s" });
    let mut title = format!("Plan: {}", count(run.steps.len(), "step"));
    if !skills.is_empty() {
        title += &format!(", {}", count(skills.len(), "skill"));
    }
    let own = key.clone();
    let mut out = col().key("plan").gap(6.0).child(row().key("fold").gap(5.0).center_y().label(title.clone()).child(icon(if open { &CHEVRON } else { &CHEVRON_RIGHT }, 12.0).color(INK_4)).child(say(title, 12.0, INK_3))
        .on_press(move |s: &mut App| if !s.unfolded.remove(&own) { s.unfolded.insert(own.clone()); }));
    if open {
        out = out.w_full().child(col().w_full().pl(12.0).pr(8.0).ml(6.0).gap(8.0).border_sides([0.0, 0.0, 0.0, 1.0], LINE)
            .children(Some(show(&run.estimate)).filter(|e| !e.is_empty()).map(|e| say(e, 12.0, INK_2).wrap().w_full()))
            .children(assumptions(run))
            .children((!skills.is_empty()).then(|| col().w_full().gap(4.0).child(head("Skills")).child(say(skills.join(", "), 12.0, INK_3).wrap().w_full()))));
    }
    out
}
fn head(words: &str) -> El {
    text(words.to_owned()).font(TextStyle::new(12.0, 500.0)).color(INK).wrap().w_full()
}
fn assumptions(run: &Run) -> Option<El> {
    let assumed: Vec<_> = run.requirements.iter().filter(|r| r.get("source").is_some_and(|v| v == "assumed")).collect();
    (!assumed.is_empty()).then(|| col().w_full().gap(4.0).child(head("Assumptions")).children(assumed.into_iter().map(|r| row().w_full().gap(8.0).items_start().child(say("•", 12.0, INK_3))
        .child(say(r.get("text").map(show).unwrap_or_default(), 12.0, INK_3).wrap().grow(1.0).min_w(0.0)))))
}

/// What the agent needs to know, as the upper part of the message box. One question at a time; the answer in the person's own words is
/// written where every message is written.
fn asks(s: &App, run: &Run) -> El {
    let mut top = col().key(format!("asks-{}", s.asked_at)).w_full().max_h(320.0).px(8.0).pt(12.0).pb(8.0).gap(8.0).border_sides([0.0, 0.0, 1.0, 0.0], LINE).scroll(ScrollSpec { stick_bottom: false });
    let line = |tick: El, words: El, on: bool| row().w_full().px(8.0).py(6.0).gap(10.0).items_start().radius(8.0).checked(on).hover_fill(SURFACE_2).child(tick).child(words.grow(1.0).min_w(0.0));
    if let Some(q) = run.questions.get(s.asked_at) {
        let mut head = row().w_full().px(8.0).gap(12.0).items_start().child(say(q.text.clone(), 13.0, INK).wrap().grow(1.0).min_w(0.0));
        if s.asked_at > 0 {
            head = head.child(el().key("Back").radius(4.0).label("Back").hover_fill(SURFACE_3).child(say("Back", 12.0, INK_3)).on_press(|s: &mut App| s.asked_at -= 1));
        }
        if run.questions.len() > 1 {
            head = head.child(mono(format!("{}/{}", s.asked_at + 1, run.questions.len()), 12.0, INK_3));
        }
        let answer = s.answer(&q.text);
        let mut list = col().w_full().role("radiogroup").label(q.text.clone());
        for o in &q.options {
            let (on, text, own) = (answer == *o, q.text.clone(), o.clone());
            let tick = el().size(14.0, 14.0).mt(1.5).radius(7.0).center().border(1.0, if on { COPPER } else { LINE_STRONG }).child(el().size(6.0, 6.0).radius(3.0).fill(if on { COPPER } else { SURFACE_1 }));
            list = list.child(line(tick, say(o.clone(), 13.0, if on { INK } else { INK_2 }).wrap(), on).key(o.clone()).role("radio").label(o.clone()).on_press(move |s: &mut App| {
                s.own.remove(&text);
                s.picks.insert(text.clone(), own.clone());
                s.go_on();
            }));
        }
        return top.child(head).child(list);
    }
    top = top.child(strong("Approve this plan?", 13.0).px(8.0));
    let estimate = show(&run.estimate);
    if !estimate.is_empty() {
        top = top.child(say(estimate, 12.0, INK_2).wrap().w_full().px(8.0));
    }
    for c in &run.concepts {
        let (on, name) = (!s.dropped.contains(&c.name), c.name.clone());
        let tick = el().size(16.0, 16.0).radius(4.0).center().fill(if on { COPPER } else { SURFACE_1 }).border(1.0, if on { COPPER } else { LINE_STRONG });
        let words = col().gap(2.0).child(strong(c.name.clone(), 12.0)).child(say(c.idea.clone(), 12.0, INK_3).wrap().w_full());
        top = top.child(line(if on { tick.child(icon(&CHECK, 11.0).color(GROUND)) } else { tick }, words, on).key(format!("way-{name}")).role("checkbox").label(name.clone())
            .on_press(move |s: &mut App| if !s.dropped.remove(&name) { s.dropped.insert(name.clone()); }));
    }
    top.children(assumptions(run).map(|list| list.px(8.0)))
}

fn kind(name: &str) -> String {
    name.rsplit_once('.').map_or("FILE".into(), |(_, kind)| kind.chars().take(5).collect::<String>().to_uppercase())
}

/// A file beside a message: its picture or an icon, its name, and a line about it.
fn file_card(name: &str, note: String, tint: rune::Color, picture: Option<El>) -> El {
    row().max_w(224.0).h(50.0).px(7.0).gap(8.0).center_y().radius(12.0).fill(SURFACE_2).border(1.0, LINE)
        .child(picture.unwrap_or_else(|| el().size(36.0, 36.0).radius(8.0).center().fill(SURFACE_3).child(icon(&FILE, 17.0).color(INK_2))))
        .child(col().shrink().min_w(0.0).pr(4.0).gap(1.0).child(text(name.to_owned()).font(TextStyle::new(12.0, 500.0)).color(INK).truncate()).child(say(note, 11.0, tint).truncate()))
}

/// The files waiting to go with the next message.
fn tray(s: &App) -> El {
    row().w_full().px(12.0).pt(12.0).gap(8.0).flex_wrap().role("list").label("Attached files").children(s.files.iter().map(|f| {
        let key = f.key;
        let picture = match (&f.id, &f.picture) {
            (Ok(None), _) => Some(el().size(36.0, 36.0).radius(8.0).center().fill(SURFACE_3).child(el().center().child(icon(&LOADER, 16.0).color(INK_2)).looping(LoopSpec::rotation(1.0).essential(true)))),
            (_, Some(image)) if image.error().is_none() => Some(el().size(36.0, 36.0).radius(8.0).clip_rounded(8.0).pixels_fit(image.pixels(), SurfaceFit::Fill)),
            _ => None,
        };
        let (note, tint) = match &f.id { Err(why) => (why.clone(), FAIL), _ => (format!("{} · {}", kind(&f.name), f.size), INK_4) };
        land(file_card(&f.name, note, tint, picture).key(format!("file-{key}")).child(el().key("remove").size(20.0, 20.0).radius(10.0).center().label(format!("Remove {}", f.name)).hover_fill(SURFACE_3)
            .child(icon(&X, 12.0).color(INK_3)).on_press(move |s: &mut App| s.files.retain(|f| f.key != key))))
    }))
}

/// Files over the window: marching dashes, and an icon that catches them.
pub fn drop_here(words: &str) -> El {
    const CATCH: &[Beat] = &[Beat::new(0.0).translate(0.0, 3.0), Beat::new(0.9).translate(0.0, -3.0).easing(Easing::EASE_IN_OUT), Beat::new(1.8).translate(0.0, 3.0).easing(Easing::EASE_IN_OUT)];
    row().key("drop").pin(Some(-1.0), Some(-1.0), Some(-1.0), Some(-1.0)).center().gap(10.0).radius(20.0).inert()
        .fill(SURFACE_1.mix(COPPER, 0.035)).border(1.75, COPPER).border_dash(7.0, 6.0).looping(LoopSpec::dash_phase(0.7))
        .child(el().size(36.0, 36.0).radius(18.0).center().fill(COPPER).child(icon(&UPLOAD, 18.0).color(GROUND)).sequence(Sequence::new(CATCH).repeating()))
        .child(text(words.to_owned()).font(TextStyle::new(13.0, 500.0)).color(INK))
}

/// Where a goal, or a change to one, is written.
pub fn composer(s: &App, latest: Option<&Run>, layer: &mut Vec<El>) -> El {
    let working = latest.is_some_and(Run::busy);
    let locked = latest.is_some_and(|r| r.status == "waiting");
    let change = latest.and_then(|r| r.concept.as_ref()).map_or_else(|| "Ask for a change".to_owned(), |c| format!("Ask for a change to {}", c.name));
    let asking = s.waiting().filter(|_| latest.is_some());
    let hint = if let Some(run) = asking { if run.questions.is_empty() { "Changes (optional)" } else { "Or type your own answer" } } else if locked { "The newest run waits for your answer" } else if working { "Change something while it works" } else if latest.is_some() { &change }
        else { match s.place() { "cameras" => "What should it learn?", "motion" => "What should it do?", "usage" => "What are we building?", _ => "Function, loads, dimensions, limits, materials" } };
    let ready = !locked && !s.sending && !s.goal.text.trim().is_empty() && s.files.iter().all(|f| matches!(f.id, Ok(Some(_))));
    let round = |name: &'static str, mark, on: bool| el().key(name).size(32.0, 32.0).radius(16.0).center().label(name).help(name).fill(if on { INK } else { SURFACE_3 }).child(icon(mark, 16.0).color(if on { GROUND } else { INK_4 }));
    let mut bar = row().key("composer-bar").w_full().h(48.0).px(8.0).gap(4.0).center_y();
    if !locked {
        bar = bar.child(el().key("attach").size(32.0, 32.0).radius(16.0).center().label("Attach files").help("Attach files, or drop them anywhere").hover_fill(SURFACE_3).child(icon(&PAPERCLIP, 16.0).color(INK_2))
            .on_press(|_: &mut App, tx: &mut Tx| tx.open_files(FileDialogOptions { title: "Attach files".into(), ..Default::default() }, |s: &mut App, picked, _| match picked {
                Ok(Some(paths)) => s.attach_files(&paths),
                Ok(None) => {}
                Err(e) => { s.notes.insert("goal".into(), e.to_string()); }
            })));
    }
    if !s.usable().is_empty() {
        bar = bar.child(picker(s, layer).shrink().min_w(0.0));
    }
    bar = bar.child(el().grow(1.0));
    bar = match latest.filter(|_| working && s.goal.text.trim().is_empty()) {
        _ if asking.is_some() => {
            let run = asking.unwrap();
            let id = run.id.clone();
            let picked = run.concepts.iter().filter(|c| !s.dropped.contains(&c.name)).count();
            let (more, none) = (s.asked_at + 1 < run.questions.len(), picked == 0 && !run.concepts.is_empty());
            let words = match run.questions.get(s.asked_at) {
                Some(q) if s.answer(&q.text).is_empty() => "You decide".into(),
                Some(_) => if more { "Next" } else { "Submit" }.to_owned(),
                None if picked > 1 => format!("Build {picked}"),
                None => "Approve".into(),
            };
            bar.child(round("Don't run", &STOP, false).on_press(move |s: &mut App| s.tell(&id, "stop", json!({}))))
                .child(primary(&words).h(32.0).px(14.0).radius(16.0).opacity(if none { 0.4 } else { 1.0 }).disabled(none).on_press(App::go_on))
        }
        Some(run) => {
            let id = run.id.clone();
            bar.child(round("Stop", &STOP, true).on_press(move |s: &mut App| s.tell(&id, "stop", json!({}))))
        }
        None => bar.child(round("Send", &ARROW_UP, ready).disabled(!ready).on_press(|s: &mut App| s.send())),
    };
    let rows = if latest.is_some() || s.aside() { (1, 8) } else { (4, 12) };
    // Enter sends, Shift+Enter starts a new line, as in every chat.
    let (own, none) = (asking.map(|r| r.questions.get(s.asked_at).map_or(String::new(), |q| q.text.clone())), Default::default());
    let (words, key) = own.as_ref().map_or((&s.goal, "goal".to_owned()), |q| (s.own.get(q).unwrap_or(&none), format!("own-{q}")));
    let field = TextArea::new(words).label(if own.is_some() { "Your answer" } else if latest.is_some() { "Message the agent" } else { "Your goal" }).placeholder(hint).plain().auto_grow(if own.is_some() { 1 } else { rows.0 }, rows.1)
        .on_edit(move |s: &mut App| match &own { Some(q) => s.own.entry(q.clone()).or_default(), None => &mut s.goal })
        .on_key_preview(|s: &mut App, e, _| { let sends = e.key == Key::Enter && !e.mods.shift; if sends { s.send(); } sends })
        .on_input_paste(|s: &mut App, content, _| s.paste(content))
        .build(kit()).key(key).w_full();
    let dropping = s.dropping && !s.motion.here; // a film dropped there is for that page
    let mut shell = col().key("shell").w_full().radius(20.0).fill(SURFACE_1).border(1.0, LINE_STRONG).scale(if dropping { 1.012 } else { 1.0 });
    if let Some(run) = asking {
        shell = shell.clip_rounded(20.0).child(asks(s, run));
    } else if !s.files.is_empty() {
        shell = shell.child(tray(s));
    }
    shell = shell.child(col().w_full().px(8.0).pt(6.0).child(field)).child(bar);
    if dropping {
        shell = shell.child(drop_here("Drop to attach"));
    }
    let mut out = col().w_full().gap(6.0).child(shell);
    if let Some(note) = s.notes.get("goal").or_else(|| s.notes.get(&asking?.id)) {
        out = out.child(say(note.clone(), 12.0, FAIL).wrap().w_full().role("alert"));
    }
    out
}

pub fn chat(s: &App, run: &Run, layer: &mut Vec<El>) -> El {
    let mut list = col().key(format!("chat-{}", run.thread)).w_full().grow(1.0).min_h(0.0).padding(12.0).gap(12.0).scroll(ScrollSpec::stick_bottom());
    for (i, item) in run.runs.iter().enumerate() {
        // Several ways to build one goal share the message that asked for them.
        let again = item.concept.is_some() && i > 0 && run.runs[i - 1].concept.is_some() && run.runs[i - 1].message == item.message;
        let mut one = col().key(item.id.clone()).w_full().gap(12.0).children((!again || item.answer.is_some() || !item.activity.is_empty()).then(|| message(s, item, again)));
        // What it waits for is asked in the message box.
        if item.answer.is_none() && !(item.status == "waiting" && item.id == run.id) {
            one = one.child(run_card(s, item, item.id == run.id));
        }
        list = list.child(one);
    }
    col().h_full().border_sides([0.0, 1.0, 0.0, 0.0], LINE).child(list)
        .child(col().w_full().px(12.0).pb(12.0).child(composer(s, run.latest(), layer)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn one_worker_goes_through_everything_that_runs() {
        let run = |json: &str| serde_json::from_str::<Run>(json).unwrap();
        let r = run(r#"{"status":"running","steps":[{"id":"h","kind":"simulate","field":"heat"},{"id":"s","kind":"simulate","field":"sound"},{"id":"x","kind":"simulate","field":"motion"}],"loop":[{"stage":"design","status":"passed"},{"stage":"simulate","status":"running","parts":[{"step":"h","title":"Heat","status":"running"},{"step":"s","title":"Sound","status":"running"},{"step":"x","title":"Modes","status":"passed"}]}]}"#);
        assert!(at_work(&r) == (Stage::Simulate, Mood::Work(Acts::of(["heat", "sound"].into_iter())), "Heat, Sound".to_owned()));
        assert_eq!(at_work(&run(r#"{"status":"running"}"#)).2, "Planning");
    }

    #[test]
    fn shell_wrappers_are_removed() {
        for (raw, clean) in [
            (r#""C:\Program Files\PowerShell\7\pwsh.exe" -NoProfile -Command 'uv run verify.py'"#, "uv run verify.py"),
            (r#""C:\Program Files\PowerShell\7\pwsh.exe" -Command "Get-Content a.py | sel"#, "Get-Content a.py | sel"),
            ("bash -lc 'ls -la'", "ls -la"),
            ("cmd /c dir", "dir"),
            ("uv run --with x verify.py", "uv run --with x verify.py"),
            ("bash build.sh", "bash build.sh"),
            ("", ""),
            ("\"", "\""),
        ] {
            assert_eq!(command(raw), clean);
        }
    }

    #[test]
    fn tool_calls_fold_and_turns_split() {
        let e = |stage: &str, tool: Option<&str>, turn| Entry { stage: stage.into(), tool: tool.map(Into::into), text: "x".into(), turn: Some(turn), parallel: false, by: By::default() };
        let entries = [e("design", None, 1), e("design", Some("Bash"), 1), e("design", Some("Edit"), 1), e("design", None, 1), e("design", None, 2), e("audit", None, 2)];
        let t = turns(&entries);
        assert_eq!(t.iter().map(|(s, _, p)| (*s, p.len())).collect::<Vec<_>>(), [("design", 3), ("design", 1), ("audit", 1)]);
        assert!(matches!(&t[0].2[1], Part::Steps(list) if list.len() == 2));
    }
}
