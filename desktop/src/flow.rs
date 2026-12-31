//! The workflow as cards and wires: what every piece of work reads, what it computes with, and what came out. The web interface draws
//! the same (ui/src/lib/flow.ts), so a change here belongs there too.

use serde_json::{Map, Value};

use crate::api::{Attempt, Evolved, Outcome, Row, Run, Search, Stage, Step, Try, show};
use crate::canvas::step_stage;
use crate::ui::seconds;

pub const W: f32 = 1040.0;
pub const CARD: f32 = 200.0;
/// How high the line of the loop lies, how large the box of a stage on it is, and where the cards that hang on it begin.
pub const LINE: f32 = 196.0;
pub const NODE: [f32; 2] = [132.0, 120.0];
const TOP: f32 = LINE + NODE[1] / 2.0 + 36.0;
/// What a card is called before anybody has planned it.
const USUAL: [&str; 4] = ["Design", "Simulation", "Measure again", "Second opinion"];
pub const HEAD: f32 = 46.0;
pub const ROW: f32 = 21.0;
pub const PER_LINE: usize = 8;

pub fn place(stage: Stage) -> f32 {
    [176.0, 406.0, 636.0, 866.0][stage as usize]
}

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub enum Mark {
    Passed,
    Failed,
    Open,
    Running,
    Waiting,
    #[default]
    None,
}
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Line {
    pub key: String,
    pub name: String,
    pub value: String,
    pub mark: Mark,
    /// Something goes out here.
    pub out: bool,
    pub changed: bool,
    pub full: String,
}
pub struct Tried {
    pub mark: Mark,
    pub best: bool,
    pub words: String,
}
pub struct Card {
    pub key: String,
    pub stage: Stage,
    pub title: String,
    pub tool: String,
    pub time: String,
    pub mark: Mark,
    pub lines: Vec<Line>,
    pub more: usize,
    pub tries: Vec<Tried>,
    pub x: f32,
    pub y: f32,
    pub h: f32,
}
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Flow {
    Idle,
    Done,
    Live,
}
pub struct Wire {
    pub from: [f32; 2],
    pub to: [f32; 2],
    pub state: Flow,
    pub ends: [String; 2],
    pub stage: Stage,
}
pub struct Work {
    pub cards: Vec<Card>,
    pub wires: Vec<Wire>,
    pub height: f32,
}

fn unit(word: &str) -> Option<&'static str> {
    const UNITS: [(&str, &str); 37] = [("mm", "mm"), ("cm", "cm"), ("m", "m"), ("um", "µm"), ("deg", "°"), ("kg", "kg"), ("g", "g"), ("n", "N"), ("nm", "Nm"), ("mpa", "MPa"), ("gpa", "GPa"), ("pa", "Pa"), ("bar", "bar"),
        ("hz", "Hz"), ("khz", "kHz"), ("mhz", "MHz"), ("ghz", "GHz"), ("w", "W"), ("v", "V"), ("mv", "mV"), ("a", "A"), ("ma", "mA"), ("ohm", "Ω"), ("c", "°C"), ("k", "K"), ("s", "s"), ("ms", "ms"), ("rpm", "rpm"), ("pct", "%"),
        ("mm2", "mm²"), ("mm3", "mm³"), ("pf", "pF"), ("nf", "nF"), ("uf", "µF"), ("uh", "µH"), ("j", "J"), ("db", "dB")];
    UNITS.iter().find(|(k, _)| word.eq_ignore_ascii_case(k)).map(|(_, u)| *u)
}
/// "plate_mm" -> "Plate" in "mm".
pub fn named(key: &str) -> (String, &'static str) {
    let (words, unit) = key.rsplit_once('_').and_then(|(before, last)| Some((before, unit(last)?))).unwrap_or((key, ""));
    (crate::api::upper(&words.replace('_', " ")), unit)
}
pub fn sized(key: &str, value: &Value) -> String {
    let (unit, said) = (named(key).1, show(value));
    if said.is_empty() || unit.is_empty() { said } else { format!("{said}{}{unit}", if unit == "°" || unit == "%" { "" } else { " " }) }
}
/// 1s to 59s, then 1m, 2m, then 1h 5m.
pub fn lasted(gone: i64) -> String {
    match gone.max(0) { s @ 0..60 => format!("{s}s"), s @ 60..3600 => format!("{}m", s / 60), s => format!("{}h {}m", s / 3600, s / 60 % 60) }
}
/// How many seconds until that reads differently.
pub fn changes(gone: i64) -> i64 {
    if gone < 60 { 1 } else { 60 - gone % 60 }
}
pub fn now() -> i64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map_or(0, |d| d.as_secs() as i64)
}
pub fn spent(at: &str, ended: Option<&str>) -> String {
    ended.and_then(seconds).zip(seconds(at)).map_or_else(String::new, |(to, from)| lasted(to - from))
}

fn marked(r: &Row) -> Mark {
    match r.outcome() { Outcome::Passed => Mark::Passed, Outcome::Untested => Mark::Open, Outcome::Failed => Mark::Failed }
}
fn result(r: &Row) -> Line {
    let full = if r.limit.is_null() { format!("{}: {}", show(&r.name), r.value()) } else { r.why() };
    Line { key: show(&r.requirement), name: show(&r.name), value: r.value(), mark: marked(r), full, ..Line::default() }
}
/// What fails is what matters: it comes first when there is no room for all of it.
fn cut(rows: Vec<Line>, room: usize) -> Vec<Line> {
    if rows.len() <= room { return rows; }
    let (mut first, rest): (Vec<_>, Vec<_>) = rows.into_iter().partition(|r| r.mark == Mark::Failed);
    first.extend(rest);
    first.truncate(room);
    first
}
fn ended(mark: &str, live: bool) -> Mark {
    match mark { "running" if live => Mark::Running, "passed" => Mark::Passed, "failed" => Mark::Failed, _ => Mark::Waiting }
}

pub fn sizes(params: &Map<String, Value>) -> String {
    params.iter().map(|(k, v)| format!("{} {}", named(k).0, sized(k, v))).collect::<Vec<_>>().join(", ")
}
/// One design that was tried, in a line, and what came out below it.
pub fn try_words(d: &Try) -> String {
    let found: Vec<String> = d.results.iter().map(|(k, v)| format!("{k}: {}", show(v))).collect();
    let rest = if !found.is_empty() { found.join("\n") } else { match d.status.as_str() { "waiting" => "Waiting", "running" => "Running", "skipped" => "Not tried", "error" => "Could not be computed", _ => "" }.into() };
    format!("Design {}: {}{}{rest}", d.id + 1, sizes(&d.params), if rest.is_empty() { "" } else { "\n" })
}

/// Something before this stage ran again since, so its last answer is about an older design.
pub fn stale(run: &Run, stage: Stage) -> bool {
    run.attempts.iter().rposition(|a| a.is(stage)).is_some_and(|i| run.attempts[i + 1..].iter().any(|a| a.stage.is_some_and(|s| (s as u8) < stage as u8)))
}

/// The check results that count now: those of the finished run, or while it works the latest of each, what failed first. And whether the design has changed since.
pub fn standing(run: &Run) -> (Vec<&Row>, bool) {
    let found = |a: &Attempt| (a.is(Stage::Simulate) || a.is(Stage::Verify)) && !a.rows.is_empty();
    let mut rows: Vec<&Row> = run.checks.iter().collect();
    if rows.is_empty() {
        for r in run.attempts.iter().rev().filter(|a| found(a)).flat_map(|a| &a.rows) { if !rows.iter().any(|o| o.name == r.name) { rows.push(r); } }
    }
    rows.sort_by_key(|r| r.outcome() as u8);
    let old = run.checks.is_empty() && run.attempts.iter().rposition(found).is_some_and(|i| run.attempts[i..].iter().any(|a| a.is(Stage::Design)));
    (rows, old)
}

fn add(cards: &mut Vec<Card>, mut card: Card) {
    let y = cards.iter().rfind(|c| c.stage == card.stage).map_or(TOP, |c| c.y + c.h + 10.0);
    let tries = if card.tries.is_empty() { 0.0 } else { 6.0 + 20.0 * card.tries.len().div_ceil(PER_LINE) as f32 };
    let h = HEAD + ROW * card.lines.len() as f32 + if card.more > 0 { ROW } else { 0.0 } + tries + if card.lines.is_empty() && card.tries.is_empty() { 0.0 } else { 8.0 };
    (card.x, card.y, card.h) = (place(card.stage) - CARD / 2.0, y, h);
    cards.push(card);
}

fn searched(search: &Search) -> Card {
    let of = |status: &str| search.designs.iter().filter(|d| d.status == status).count();
    let (hold, done, busy) = (of("passed"), of("passed") + of("failed"), of("running") > 0);
    let mut lines: Vec<Line> = search.aim.iter().map(|a| Line { key: "aim".into(), name: a.name.clone(), value: if a.want == "least" { "Least" } else { "Most" }.into(), ..Line::default() }).collect();
    lines.extend(search.vary.iter().take(4).map(|(k, range)| Line { key: format!("vary-{k}"), name: named(k).0, value: format!("{} to {}", show(&range[0]), sized(k, &range[1])), ..Line::default() }));
    Card { key: "search".into(), stage: Stage::Design, title: "Search".into(), tool: if busy { format!("{done} of {} done", search.designs.len()) } else { format!("{hold} of {done} hold every limit") }, time: String::new(),
        mark: if busy { Mark::Running } else if hold > 0 { Mark::Passed } else { Mark::Failed }, lines, more: 0, x: 0.0, y: 0.0, h: 0.0,
        tries: search.designs.iter().map(|d| Tried { best: search.best == Some(d.id), words: try_words(d), mark: if d.status == "error" { Mark::Failed } else { ended(&d.status, true) } }).collect() }
}

fn evolving(e: &Evolved, live: bool) -> Card {
    let line = |key: &str, name: &str, value: &str, full: String| Line { key: key.into(), name: name.into(), value: value.into(), full, ..Line::default() };
    let count = e.rounds.len();
    Card { key: format!("evolve_{}", e.name), stage: Stage::Simulate, title: named(&e.name.replace('-', "_")).0, tool: "Evolves its own solver".into(), time: format!("{count} {}", if count == 1 { "round" } else { "rounds" }),
        mark: if e.passed { Mark::Passed } else if live { Mark::Running } else { Mark::Failed }, more: 0, x: 0.0, y: 0.0, h: 0.0,
        lines: vec![line("error", "Error", &e.error, format!("{}\nAgainst: {}", e.what, e.source)), line("control", "Control case", &e.control, "A case it is never improved on".into()), line("target", "Target", &e.target, String::new())],
        tries: e.rounds.iter().map(|r| Tried { best: e.best == Some(r.n), mark: if r.passed { Mark::Passed } else if r.better { Mark::Open } else { Mark::Failed },
            words: format!("Round {}: {}\nError {}, control {}\n{}", r.n, r.why, r.error, r.control, r.note).trim_end().into() }).collect() }
}

pub fn flow(run: &Run, now: i64) -> Work {
    let live = run.busy();
    let last = |stage: Stage| run.attempts.iter().rfind(|a| a.is(stage));
    let state = |a: Option<&Attempt>| a.filter(|a| !a.stage.is_some_and(|s| stale(run, s))).map_or(Mark::Waiting, |a| ended(&a.status, live));
    let time = |at: &str, end: Option<&str>, status: &str| if end.is_none() && live && status == "running" { seconds(at).map_or_else(String::new, |from| lasted(now - from)) } else { spent(at, end) };
    let took = |a: Option<&Attempt>| a.map_or_else(String::new, |a| time(&a.at, a.ended.as_deref(), &a.status));
    let of = |stage: Stage| run.steps.iter().filter(move |s| step_stage(&s.kind) == stage).collect::<Vec<&Step>>();
    let titled = |stage: Stage, usual: &str| { let all: Vec<String> = of(stage).iter().map(|s| show(&s.title)).collect(); if all.is_empty() { usual.to_owned() } else { all.join(", ") } };
    let tool = |key: &str| run.wiring.get(key).map_or_else(String::new, |w| w.tool.clone());
    let card = |key: &str, stage: Stage, title: String| Card { key: key.into(), stage, title, tool: tool(key), time: took(last(stage)), mark: state(last(stage)), lines: Vec::new(), more: 0, tries: Vec::new(), x: 0.0, y: 0.0, h: 0.0 };
    let mut cards = Vec::new();

    // The design and its numbers. Those that changed or that a simulation reads come first.
    let used = |key: &str| run.wiring.iter().any(|(k, w)| k.starts_with("simulate") && w.uses.iter().any(|u| u == key));
    let changed = run.attempts.iter().rfind(|a| !a.changed.is_empty()).map(|a| &a.changed);
    let search = run.attempts.iter().rev().find_map(|a| a.search.as_ref());
    let was = |key: &str| changed.and_then(|c| c.get(key));
    let mut keys: Vec<&String> = run.params.iter().filter(|(_, v)| v.is_number() || v.is_string()).map(|(k, _)| k).collect();
    keys.sort_by_key(|k| if was(k).is_some() { 0 } else if search.is_some_and(|s| s.vary.contains_key(*k)) { 1 } else if used(k) { 2 } else { 3 });
    let mut design = card("design", Stage::Design, titled(Stage::Design, "Design"));
    design.more = keys.len().saturating_sub(6);
    design.lines = keys.iter().take(6).map(|k| {
        let value = sized(k, &run.params[*k]);
        Line { key: (*k).clone(), name: named(k).0, out: used(k), changed: was(k).is_some(), full: format!("{k}: {}", show(&run.params[*k])), mark: Mark::None,
            value: match was(k) { Some(pair) => format!("{} → {value}", crate::ui::listed(&pair[0])), None => value } }
    }).collect();
    add(&mut cards, design);
    if let Some(search) = search { add(&mut cards, searched(search)); }

    // Solvers of its own that a simulation computes with, and every round they took.
    for e in &run.evolved { add(&mut cards, evolving(e, live && run.stage.as_deref() == Some("simulate"))); }

    // Every simulation, with what it reads and what it found.
    let (sim, sims, old) = (last(Stage::Simulate), of(Stage::Simulate), stale(run, Stage::Simulate));
    let alone = Step { title: "Simulation".into(), ..Step::default() };
    for step in if sims.is_empty() { vec![&alone] } else { sims.clone() } {
        let id = show(&step.id);
        let key = format!("simulate_{id}");
        let wire = run.wiring.get(&key).or_else(|| run.wiring.get("simulate").filter(|_| sims.len() < 2));
        let part = sim.and_then(|a| a.parts.iter().find(|p| p.step == id));
        let found: Vec<Line> = sim.filter(|_| !old).map_or(&[][..], |a| &a.rows).iter().filter(|r| sims.len() < 2 || show(&r.step) == id).map(|r| Line { out: true, ..result(r) }).collect();
        let needs: Vec<String> = step.depends_on.iter().filter_map(|d| sims.iter().find(|s| s.id == *d)).map(|s| show(&s.title)).collect();
        let reads: Vec<String> = wire.map_or(&[][..], |w| &w.uses).iter().map(|k| named(k).0).collect();
        let mut one = card(&key, Stage::Simulate, show(&step.title));
        one.tool = wire.map_or_else(String::new, |w| w.tool.clone());
        one.time = part.map_or_else(|| if sims.len() < 2 { took(sim) } else { String::new() }, |p| time(&p.at, p.ended.as_deref(), &p.status));
        one.mark = if sim.is_none() || old { Mark::Waiting } else if let Some(p) = part { ended(&p.status, live) } else if found.iter().any(|r| r.mark == Mark::Failed) { Mark::Failed } else { state(sim) };
        for (name, all, full) in [("Reads", reads, "Reads"), ("Needs", needs, "Waits for")] {
            if !all.is_empty() { one.lines.push(Line { key: name.to_lowercase(), name: name.into(), full: format!("{full} {}", all.join(", ")), value: all.join(", "), ..Line::default() }); }
        }
        let count = found.len();
        let some = cut(found, if sims.len() > 3 { 2 } else { 3 });
        one.more = count - some.len();
        one.lines.extend(some);
        add(&mut cards, one);
    }

    let tests: Vec<Line> = last(Stage::Verify).filter(|_| !stale(run, Stage::Verify)).map_or(&[][..], |a| &a.rows).iter().map(result).collect();
    let mut check = card("verify", Stage::Verify, titled(Stage::Verify, "Measure again"));
    check.more = tests.len().saturating_sub(8);
    check.lines = cut(tests, 8);
    // In the order of the simulations, so that their wires do not cross.
    let order: Vec<&String> = cards.iter().filter(|c| c.stage == Stage::Simulate).flat_map(|c| c.lines.iter().map(|l| &l.key)).collect();
    check.lines.sort_by_key(|l| order.iter().position(|k| **k == l.key).unwrap_or(order.len()));
    add(&mut cards, check);
    let said: Vec<Line> = if stale(run, Stage::Audit) { Vec::new() } else { run.review.iter().map(|r| Line { name: show(&r.text), full: format!("{}\n{}", show(&r.text), show(&r.reason)).trim_end().into(),
        mark: match show(&r.status).as_str() { "verified" => Mark::Passed, "failed" => Mark::Failed, _ => Mark::Open }, ..Line::default() }).collect() };
    let mut audit = card("audit", Stage::Audit, "Second opinion".into());
    audit.more = said.len().saturating_sub(8);
    audit.lines = cut(said, 8);
    add(&mut cards, audit);

    let mut wires = wires(run, &cards);
    // A card with nothing on it yet says no more than the box it hangs on.
    cards.retain(|c| c.mark != Mark::Waiting || !c.lines.is_empty() || !c.tries.is_empty() || !c.tool.is_empty() || !USUAL.contains(&&c.title[..]));
    wires.retain(|w| w.ends.iter().all(|key| cards.iter().any(|c| c.key == *key)));
    Work { height: cards.iter().map(|c| c.y + c.h).fold(LINE + 76.0, f32::max) + 14.0, wires, cards }
}

fn wires(run: &Run, cards: &[Card]) -> Vec<Wire> {
    let y = |c: &Card, line: Option<usize>| line.map_or(c.y + 23.0, |i| c.y + HEAD + ROW * (i as f32 + 0.5));
    let into = |c: &Card| match c.mark { Mark::Running => Flow::Live, Mark::Waiting => Flow::Idle, _ => Flow::Done };
    let join = |a: &Card, i: Option<usize>, b: &Card, j: Option<usize>| Wire { from: [a.x + CARD, y(a, i)], to: [b.x, y(b, j)], state: into(b), ends: [a.key.clone(), b.key.clone()], stage: b.stage };
    let one = |key: &str| cards.iter().find(|c| c.key == key).unwrap();
    let (design, check, mut out) = (one("design"), one("verify"), Vec::new());
    // The search sets these sizes. Its wires run along the left edge of the column.
    if let Some(trying) = cards.iter().find(|c| c.key == "search") {
        for (j, l) in trying.lines.iter().enumerate() {
            let Some(i) = design.lines.iter().position(|o| l.key.strip_prefix("vary-") == Some(&o.key)) else { continue };
            out.push(Wire { from: [trying.x, y(trying, Some(j))], to: [design.x, y(design, Some(i))], state: if trying.mark == Mark::Running { Flow::Live } else { Flow::Done }, ends: ["search".into(), "design".into()], stage: Stage::Design });
        }
    }
    for card in cards.iter().filter(|c| c.key.starts_with("simulate")) {
        let wire = run.wiring.get(&card.key).or_else(|| run.wiring.get("simulate"));
        let uses = wire.map_or(&[][..], |w| &w.uses);
        for by in cards.iter().filter(|c| c.key.strip_prefix("evolve_").is_some_and(|name| wire.is_some_and(|w| w.evolved.iter().any(|e| e == name)))) {
            out.push(Wire { from: [by.x, y(by, None)], to: [card.x, y(card, None)], state: into(card), ends: [by.key.clone(), card.key.clone()], stage: Stage::Simulate });
        }
        let reads = card.lines.iter().position(|l| l.key == "reads");
        let from: Vec<usize> = design.lines.iter().enumerate().filter(|(_, l)| uses.contains(&l.key)).map(|(i, _)| i).collect();
        if from.is_empty() { out.push(join(design, None, card, None)); }
        out.extend(from.into_iter().map(|i| join(design, Some(i), card, reads)));
        let pairs: Vec<(usize, usize)> = card.lines.iter().enumerate().filter(|(_, l)| l.out && !l.key.is_empty())
            .flat_map(|(i, l)| check.lines.iter().enumerate().filter(move |(_, c)| c.key == l.key).map(move |(k, _)| (i, k))).collect();
        if pairs.is_empty() { out.push(join(card, None, check, None)); }
        out.extend(pairs.into_iter().map(|(i, k)| join(card, Some(i), check, Some(k))));
    }
    out.push(join(check, None, one("audit"), None));
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(json: &str) -> Run {
        crate::api::parse(json.as_bytes()).unwrap()
    }

    #[test]
    fn names_units_and_times_are_short() {
        assert_eq!((named("plate_mm"), named("wall_thickness_mm").0, named("ribs")), (("Plate".into(), "mm"), "Wall thickness".into(), ("Ribs".into(), "")));
        assert_eq!(([59, 760, 3900].map(lasted), [changes(3), changes(760)], sized("angle_deg", &5.into()), sized("plate_mm", &8.02.into())), (["59s", "12m", "1h 5m"].map(String::from), [1, 20], "5°".into(), "8.02 mm".into()));
        assert_eq!(spent("2026-01-01T00:00:00Z", None), "");
    }

    #[test]
    fn the_checks_on_screen_are_the_latest_of_each_what_failed_first() {
        let looped = |more: &str| run(&format!(r#"{{"loop":[{{"stage":"simulate","rows":[{{"name":"Tip","pass":true}},{{"name":"Hottest","pass":true}}]}},{{"stage":"verify","rows":[{{"name":"Hottest","pass":false}}]}}{more}]}}"#));
        let (one, two) = (looped(""), looped(r#",{"stage":"design"}"#));
        assert_eq!(standing(&one).0.iter().map(|r| show(&r.name)).collect::<Vec<_>>(), ["Hottest", "Tip"]);
        assert_eq!((standing(&one).1, standing(&two).1), (false, true));
    }

    #[test]
    fn wires_run_from_the_number_that_is_read_to_the_check_that_measures_it() {
        let rows = r#"[{"requirement":"R1","name":"Tip","step":"bend","measured":1,"unit":"mm","limit":"<= 0.5","pass":false},{"requirement":"R2","name":"Hottest","step":"heat","measured":1,"unit":"mm","limit":"<= 2","pass":true}]"#;
        let w = flow(&run(&format!(r#"{{"status":"running","params":{{"reach_mm":120,"plate_mm":6}},"wiring":{{"simulate_heat":{{"tool":"OpenFOAM","uses":["plate_mm"]}}}},
            "steps":[{{"id":"shape","title":"Arm","kind":"design"}},{{"id":"heat","title":"Heat","kind":"simulate"}},{{"id":"bend","title":"Bending","kind":"simulate","depends_on":["heat"]}}],
            "loop":[{{"stage":"design","status":"passed"}},{{"stage":"simulate","status":"passed","rows":{rows}}},{{"stage":"verify","status":"passed","rows":{rows}}}]}}"#)), 0);
        let of = |key: &str| w.cards.iter().find(|c| c.key == key).unwrap();
        let names = |c: &Card| c.lines.iter().map(|l| format!("{} {}", l.name, l.value)).collect::<Vec<_>>();
        assert_eq!(names(of("design")), ["Plate 6 mm", "Reach 120 mm"]);
        assert_eq!(names(of("simulate_bend")), ["Needs Heat", "Tip 1 mm"]);
        assert_eq!(names(of("verify")), ["Hottest 1 mm", "Tip 1 mm"]);
        assert_eq!((of("simulate_heat").mark, of("simulate_bend").mark), (Mark::Passed, Mark::Failed));
        assert_eq!(w.wires.iter().find(|w| w.ends[1] == "simulate_heat").unwrap().from, [of("design").x + CARD, of("design").y + HEAD + ROW / 2.0]);
        assert!(of("simulate_bend").y >= of("simulate_heat").y + of("simulate_heat").h);
    }

    #[test]
    fn a_solver_that_evolved_is_wired_to_the_simulation_that_uses_it() {
        let w = flow(&run(r#"{"status":"running","stage":"simulate","steps":[{"id":"heat","title":"Heat","kind":"simulate"}],"wiring":{"simulate_heat":{"tool":"Own solver","evolved":["warm-rod"]}},
            "evolved":[{"name":"warm-rod","error":"9 → 0.5 %","passed":true,"best":2,"rounds":[{"n":1,"why":"First","error":"9 %","control":"8 %","better":true},{"n":2,"passed":true,"better":true}]}]}"#), 0);
        let own = w.cards.iter().find(|c| c.key.contains("warm-rod")).unwrap();
        assert_eq!((own.title.as_str(), own.time.as_str(), own.lines[0].value.as_str(), own.tries[0].mark, own.tries[1].best), ("Warm rod", "2 rounds", "9 → 0.5 %", Mark::Open, true));
        assert_eq!(own.tries[0].words, "Round 1: First\nError 9 %, control 8 %");
        assert_eq!(w.wires.iter().filter(|w| w.ends.contains(&own.key)).map(|w| w.ends[1].as_str()).collect::<Vec<_>>(), ["simulate_heat"]);
    }

    #[test]
    fn a_search_sets_the_sizes_and_an_old_answer_is_not_shown() {
        let w = flow(&run(r#"{"status":"verified","params":{"plate_mm":8},"loop":[{"stage":"design","status":"passed"},{"stage":"simulate","status":"passed","changed":{"plate_mm":[6,8]},"search":
            {"vary":{"plate_mm":[3,12]},"aim":{"name":"Mass","want":"least"},"best":1,"designs":[{"id":0,"params":{"plate_mm":3},"status":"failed"},{"id":1,"params":{"plate_mm":8},"status":"passed","results":{"Mass (g)":490.2}}]}}]}"#), 0);
        assert_eq!((w.cards[1].tool.as_str(), w.cards[1].tries[1].best, w.cards[1].tries[1].words.as_str()), ("1 of 2 hold every limit", true, "Design 2: Plate 8 mm\nMass (g): 490.2"));
        assert_eq!(w.cards[0].lines[0].value, "6 → 8 mm");
        assert!(w.wires.iter().any(|w| w.ends[0] == "search" && w.from[0] == w.to[0]));
        let old = flow(&run(r#"{"status":"running","loop":[{"stage":"design","status":"passed"},{"stage":"simulate","status":"failed","rows":[{"name":"Tip","pass":false}]},{"stage":"design","status":"running"}]}"#), 0);
        assert_eq!(old.cards.iter().map(|c| c.mark).collect::<Vec<_>>(), [Mark::Running]); // the others have nothing to say yet
        assert!(old.cards[0].lines.is_empty() && old.wires.is_empty());
        let bare = flow(&run("{}"), 0);
        assert!(bare.cards.is_empty() && bare.height > LINE && bare.height < LINE + 100.0);
    }
}
