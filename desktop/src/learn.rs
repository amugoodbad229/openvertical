//! Learn: a small bot that sleeps over the work. Asked, it puts its glasses on and takes its place at the head of a panel next to it.

use rune::{Cx, El, Key, ScrollSpec, TextStyle, Tx, col, el, icon, row, text};
use rune_kit::TextArea;

use crate::api::{HOME, Run};
use crate::bots::{Acts, HEAD, Mood, WINDOW, learn as bot};
use crate::chat::at_work;
use crate::look::*;
use crate::results::written;
use crate::ui::*;
use crate::{App, Tab};

/// The room a web page has to leave free: the system draws it over everything else in the window.
pub fn aside(s: &App) -> f32 {
    if s.learning { WINDOW + 28.0 } else { HEAD + 26.0 }
}

/// What it says before anybody has asked, and what one could ask.
fn opening(s: &App, run: &Run) -> (String, [&'static str; 3]) {
    if run.id == HOME {
        let (hello, starters) = match s.place() {
            "cameras" => ("Ask me about the cameras, or how a robot learns from them.", ["Where do they go?", "How does it learn?", "How much to record?"]),
            "motion" => ("Ask me how a film becomes a robot's motion.", ["How does it work?", "Why do robots fall?", "How to film well?"]),
            "usage" => ("Ask me what these numbers mean.", ["What is a token?", "What costs the most?", "How to use less?"]),
            _ => ("Ask me about any idea, or the physics behind it.", ["What can I build?", "How is it tested?", "Show physics"]),
        };
        return (hello.into(), starters);
    }
    if !run.busy() {
        return ("Ask me about this design, or the physics behind it.".into(), ["Explain design", "Show physics", "What to change?"]);
    }
    (format!("Working on now: {}. Ask me why, or how it works.", at_work(run).2), ["What's running?", "Why this step?", "Show physics"])
}

fn toggle(s: &mut App, tx: &mut Tx) {
    s.learning = !s.learning;
    crate::results::sync(s);
    if s.learning {
        tx.scroll_to_y("lessons", f32::MAX);
        tx.focus_when_shown("ask", false);
    }
}

/// It tells a new answer for about as long as it takes to read, in milliseconds.
fn telling(answer: &str) -> u128 {
    (answer.chars().count() as u128 * 30).clamp(4000, 14000)
}
/// Whether there is a picture, a formula or a table in an answer.
fn shows(answer: &str) -> bool {
    answer.contains("![") || answer.contains('`') || answer.lines().any(|l| l.starts_with('|'))
}
/// Whether it ends by asking something back.
fn asks(answer: &str) -> bool {
    answer.trim().lines().last().is_some_and(|l| l.contains('?'))
}

/// Floating hover chathead popover when asked, with the smaller smooth glasses bot perched on its top-left badge.
pub fn panel(s: &App, run: &Run, cx: &mut Cx<App>) -> Vec<El> {
    let busy = run.teaching();
    let last = run.lessons.last();
    let told = last.and_then(|l| l.answer.as_deref()).unwrap_or_default();
    let left = s.told.map_or(0, |t| telling(told).saturating_sub(t.elapsed().as_millis()));
    if left > 0 { cx.wake_at_unix(cx.unix_ms() + left as i64); }
    let mood = if busy { Mood::Work(Acts::READ) }
        else if s.learning && last.is_some_and(|l| l.status == "error") { Mood::Oops }
        else if left > 0 { Mood::Work(if shows(told) { Acts::TELL.and(Acts::SHOW) } else { Acts::TELL }) }
        else if !s.learning { Mood::Asleep }
        else if !s.question.text.trim().is_empty() { Mood::Work(Acts::LISTEN) }
        else if asks(told) { Mood::Work(Acts::ASK) } else { Mood::Idle };
    // It stands off the newest card of the loop, and off the controls under a model.
    let low = match s.tab { _ if s.composing() => 16.0, Tab::Workflow if !run.attempts.is_empty() => 160.0, Tab::Viewer | Tab::Data => 64.0f32.max(crate::player::height(s).max(s.results.prints.foot) + 8.0), _ => 16.0 };
    let high = (cx.window_height() - 48.0 - if s.trouble.is_some() { 32.0 } else { 0.0 }).max(340.0);
    // Compact floating prompt-chathead height when empty; expands cleanly once conversation begins.
    let pop_h = if run.lessons.is_empty() { 268.0 } else { (high - 36.0).clamp(320.0, 468.0) };
    let edge = 16.0;
    let head = el().key("learn").label(if s.learning { "Close Learn" } else { "Learn" }).size(HEAD, HEAD).radius(HEAD / 2.0).on_press(toggle);
    let head = if s.learning {
        head.pin(None, None, Some(edge + WINDOW - 12.0 - HEAD), Some(edge + pop_h - 10.0 - HEAD))
    } else {
        head.pin(None, None, Some(edge), Some(low))
    };
    let picture = bot(s.learning, mood, low, high, pop_h).pin(None, None, Some(0.0), Some(0.0));
    if !s.learning {
        return vec![picture, head.help("Learn")];
    }

    let (hello, starters) = opening(s, run);
    let mut page = col().key("lessons").w_full().grow(1.0).min_h(0.0).px(14.0).py(12.0).gap(14.0).scroll(ScrollSpec { stick_bottom: false }).on_layout(|s: &mut App, [_, _, _, h]| s.results.room = h);
    if run.lessons.is_empty() {
        page = page.child(say(hello, 12.5, INK_2).wrap().w_full());
    }
    for (i, l) in run.lessons.iter().enumerate() {
        let mut one = col().key(format!("lesson-{i}")).w_full().gap(12.0).child(row().w_full().pl(40.0).justify_end().child(el().px(12.0).py(8.0).corners([16.0, 16.0, 6.0, 16.0]).fill(SURFACE_3).shrink().min_w(0.0)
            .child(text(l.ask.clone()).font(TextStyle::new(12.5, 400.0).lh(19.0)).color(INK).wrap_anywhere().selectable(true))));
        one = match (l.status.as_str(), &l.answer) {
            (_, Some(words)) => one.child(written(s, words, &run.thread)),
            ("running", _) => one, // its head says so
            ("stopped", _) => one.child(say("Stopped", 12.5, INK_3)),
            _ => one.child(say(l.error.clone().unwrap_or_else(|| "No answer came.".into()), 12.5, FAIL).wrap().w_full()),
        };
        page = page.child(if i + 1 == run.lessons.len() { one.min_h((s.results.room - 24.0).max(0.0)) } else { one });
    }

    let ready = !busy && !s.question.text.trim().is_empty();
    let id = run.id.clone();
    let round = |name: &'static str, mark, on: bool| el().key(name).size(28.0, 28.0).radius(14.0).center().label(name).help(name).fill(if on { INK } else { SURFACE_3 }).child(icon(mark, 14.0).color(if on { GROUND } else { INK_4 }));
    let go = if busy { round("Stop", &STOP, true).on_press(move |s: &mut App| s.tell(&id, "hush", serde_json::json!({}))) }
        else { round("Ask", &ARROW_UP, ready).disabled(!ready).on_press(|s: &mut App| { let words = s.question.text.to_string(); s.learn(&words); }) };
    let field = TextArea::new(&s.question).label("Your question").placeholder(if run.id == HOME { "Ask about anything here..." } else { "Ask about this design or physics..." }).plain().auto_grow(1, 4).on_edit(|s: &mut App| &mut s.question)
        .on_key_preview(|s: &mut App, e, tx| match e.key {
            Key::Enter if !e.mods.shift => { let words = s.question.text.to_string(); s.learn(&words); true }
            Key::Escape => { toggle(s, tx); true }
            _ => false,
        }).build(kit()).key("ask").grow(1.0).min_w(0.0);
    let mut foot = col().w_full().px(12.0).pb(12.0).pt(6.0).gap(8.0)
        .child(row().w_full().gap(6.0).flex_wrap().children(starters.map(|words| {
            row().key(words).h(26.0).px(10.0).center().radius(999.0).role("button").label(words)
                .fill(SURFACE_2).hover_fill(SURFACE_3).border(1.0, LINE)
                .opacity(if busy { 0.4 } else { 1.0 }).disabled(busy)
                .child(say(words, 11.5, INK_2))
                .on_press(move |s: &mut App| s.learn(words))
        })));
    if let Some(note) = s.notes.get(&run.id) {
        foot = foot.child(say(note.clone(), 12.0, FAIL).wrap().w_full().role("alert"));
    }
    foot = foot.child(row().w_full().pl(10.0).pr(6.0).py(5.0).gap(6.0).items_end().radius(16.0).fill(GROUND).border(1.0, LINE_STRONG).child(field).child(go));

    let doing = match mood {
        Mood::Work(Acts::READ) => "Reading the files",
        Mood::Work(Acts::LISTEN) => "Listening",
        Mood::Work(Acts::ASK) => "Your turn",
        Mood::Work(_) => "Explaining",
        _ => "Engineering tutor",
    };
    let title = col().grow(1.0).min_w(0.0).gap(1.0)
        .child(strong("Learn", 14.0))
        .child(say(doing, 11.5, if matches!(mood, Mood::Work(_)) { COPPER } else { INK_3 }).role("status"));
    let panel = col().key("learn-panel").w(WINDOW).h(pop_h).radius(20.0).clip_rounded(20.0).fill(SURFACE_2).border(1.5, LINE_STRONG).role("complementary").label("Learn")
        .child(row().w_full().h(66.0).pl(12.0 + HEAD + 10.0).pr(10.0).center_y().border_sides([0.0, 0.0, 1.0, 0.0], LINE)
            .child(title).child(icon_button(&X, "Close").on_press(toggle)))
        .child(page).child(foot)
        .pin(None, None, Some(edge), Some(edge));
    vec![panel, picture, head]
}
