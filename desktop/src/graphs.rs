//! The graphs and the pictures of a run, and which page of Data is open.

use rune::{Align, Cursor, El, LineCap, ScrollSpec, Shape, StrokeStyle, SurfaceFit, TextStyle, canvas, col, el, row, text};
use rune_kit::{Placement, Popover};
use serde::Deserialize;

use crate::App;
use crate::api::{self, Run};
use crate::look::*;
use crate::recording::SIDE;
use crate::results::{self, PICTURES, Results, ends, ticks};
use crate::ui::*;

/// One line, or the points measured for one. Written by ovplot.graph.
#[derive(Deserialize)]
struct Line {
    name: String,
    x: Vec<f64>,
    y: Vec<f64>,
    error: Option<Vec<f64>>,
    points: bool,
    color: usize,
    miss: Option<Miss>,
}
#[derive(Deserialize)]
struct Miss {
    percent: f64,
}
#[derive(Deserialize)]
struct Graph {
    title: String,
    x: String,
    y: String,
    #[serde(default)]
    log: String,
    lines: Vec<Line>,
}

#[derive(Default)]
pub struct Room {
    size: [f32; 2],
    /// The one that fills the page.
    large: String,
    /// The one whose files are listed.
    files: String,
    /// Which graph is read, and where.
    over: Option<(String, f64)>,
}

pub const GRAPHS: &str = "Graphs";
pub const PICTURES_: &str = "Pictures";
pub const COMPARE: &str = "Compare runs";
const GAP: f32 = 8.0;
const HEAD: f32 = 32.0;

fn stem(name: &str) -> &str {
    name.rsplit_once('.').map_or(name, |(own, _)| own)
}
fn words(name: &str) -> String {
    let own = stem(name).rsplit('/').next().unwrap_or(name).replace(['_', '-'], " ");
    let mut letters = own.chars();
    letters.next().into_iter().flat_map(char::to_uppercase).chain(letters).collect()
}
/// The graphs and the pictures a run left. What belongs to a graph is not a picture of its own.
fn figures(run: &Run) -> [Vec<&String>; 2] {
    let graphs: Vec<&String> = run.files.iter().filter(|n| n.strip_prefix("graphs/").is_some_and(|n| ends(n, &["json"]) && !n.contains('/'))).collect();
    let pictures = run.files.iter().filter(|n| (ends(n, &PICTURES) || ends(n, &["html"])) && !n.starts_with("view/") && !graphs.iter().any(|g| stem(g) == stem(n))).collect();
    [graphs, pictures]
}
/// What there is to read beside the values, with how much of it.
pub fn pages(run: &Run) -> Vec<(&'static str, String)> {
    let [graphs, pictures] = figures(run).map(|f| f.len());
    [(GRAPHS, graphs), (PICTURES_, pictures)].into_iter().filter(|(_, n)| *n > 0).map(|(name, n)| (name, n.to_string())).chain([(COMPARE, String::new())]).collect()
}
/// The page that is open. With a recording its values come first.
pub fn page(r: &Results, run: &Run) -> Option<&'static str> {
    let all = pages(run);
    all.iter().find(|(name, _)| *name == r.about).or(all.first().filter(|_| crate::recording::read(r, run).is_none())).map(|(name, _)| *name)
}
/// The files that page needs.
pub fn needs(r: &Results, run: &Run) -> Vec<String> {
    let [graphs, pictures] = figures(run);
    match page(r, run) {
        Some(GRAPHS) => graphs,
        Some(PICTURES_) => pictures,
        _ => return Vec::new(),
    }.into_iter().filter(|n| !results::paged(n)).cloned().collect()
}

pub fn entry(name: &str, count: String, on: bool) -> El {
    let to = name.to_owned();
    row().key(format!("about-{name}")).w_full().h(28.0).px(10.0).gap(8.0).center_y().radius(8.0).role("button").a11y_selected(on).label(name.to_owned()).fill(if on { SURFACE_3 } else { SURFACE_0 }).hover_fill(if on { SURFACE_3 } else { SURFACE_2 })
        .child(text(name.to_owned()).font(TextStyle::new(12.0, if on { 500.0 } else { 400.0 })).color(if on { INK } else { INK_2 }).truncate().grow(1.0).min_w(0.0)).child(say(count, 12.0, INK_4))
        .on_press(move |s: &mut App| { s.results.about.clone_from(&to); results::sync(s); })
}

/// Data without a recording: the same list at the side, unless there is only one thing to read.
pub fn shelf(s: &App, run: &Run, layer: &mut Vec<El>, compare: impl FnOnce(f32, &mut Vec<El>) -> El) -> El {
    let all = pages(run);
    if all.len() == 1 {
        return compare(s.results.width, layer);
    }
    let open = page(&s.results, run);
    let side = col().key("about").w(SIDE).h_full().padding(8.0).gap(2.0).fill(SURFACE_0).border_sides([0.0, 1.0, 0.0, 0.0], LINE).role("navigation").label("Data").children(all.into_iter().map(|(name, count)| entry(name, count, open == Some(name))));
    let body = wall(s, run, layer).unwrap_or_else(|| compare(s.results.width - SIDE, layer));
    row().w_full().h_full().child(side).child(el().grow(1.0).min_w(0.0).h_full().child(body))
}

/// The graphs or the pictures, as many side by side as stay readable, or one of them filling the page.
pub fn wall(s: &App, run: &Run, layer: &mut Vec<El>) -> Option<El> {
    let [graphs, pictures] = figures(run);
    let names = match page(&s.results, run)? { GRAPHS => graphs, PICTURES_ => pictures, _ => return None };
    let room = &s.results.graphs;
    let [width, height] = [if room.size[0] > 0.0 { room.size[0] } else { (s.results.width - SIDE).max(600.0) }, room.size[1].max(300.0)].map(|v| v - 2.0 * GAP);
    let large = names.iter().find(|n| ***n == room.large).copied().or((names.len() == 1).then(|| names[0]));
    let across = if large.is_some() || width < 768.0 { 1.0 } else if width < 1280.0 { 2.0 } else { 3.0 };
    let size = [((width - GAP * (across - 1.0)) / across).floor(), if large.is_some() { height } else { 270.0 }];
    let several = names.len() > 1;
    let shown = large.map_or(names, |one| vec![one]);
    Some(col().key("wall").w_full().h_full().fill(GROUND).scroll(ScrollSpec { stick_bottom: false }).on_layout(|s: &mut App, [_, _, w, h]| if s.results.graphs.size != [w, h] { s.results.graphs.size = [w, h]; })
        .child(row().w_full().padding(GAP).gap(GAP).flex_wrap().items_start().children(shown.into_iter().map(|name| card(s, run, name, size, large.is_some(), several, layer)))))
}

fn card(s: &App, run: &Run, name: &str, [w, h]: [f32; 2], large: bool, several: bool, layer: &mut Vec<El>) -> El {
    let url = api::file_url(&run.id, name, "files");
    let inner = [w - 2.0, h - HEAD - 2.0];
    let whole = || el().w_full().h_full();
    let read = ends(name, &["json"]).then(|| s.results.texts.get(&url).map(|t| serde_json::from_str::<Graph>(&t.concat()).ok().filter(sound)));
    let title = read.as_ref().and_then(|r| r.as_ref()?.as_ref()).map_or_else(|| words(name), |g| g.title.clone());
    let body = match read {
        Some(Some(Some(graph))) => chart(s, &graph, name, inner),
        Some(Some(None)) => whole().center().child(say("This graph could not be read.", 12.0, INK_4)),
        Some(None) => whole().center().child(say("Loading", 12.0, INK_3)),
        None if results::paged(name) => { let link = url.clone(); whole().center().child(primary("Open the interactive plot").on_press(move |s: &mut App| s.pending_link = Some(link.clone()))) }
        None => match s.results.images.get(&url) {
            Some(Ok(image)) if image.error().is_none() => whole().padding(8.0).child(whole().role("image").label(title.clone()).pixels_fit(image.pixels(), SurfaceFit::Fit)),
            Some(_) => whole().center().child(say("This picture could not be read.", 12.0, FAIL)),
            None => whole().center().child(say("Loading", 12.0, INK_3)),
        },
    };
    let files = downloads(run, name);
    let get = (!files.is_empty()).then(|| {
        let (own, open) = (name.to_owned(), s.results.graphs.files == name);
        let button = icon_button(&DOWNLOAD, &format!("Download {title}")).on_press(move |s: &mut App| s.results.graphs.files = if s.results.graphs.files == own { String::new() } else { own.clone() });
        let list = col().children(files.into_iter().map(|(kind, file)| { let url = api::file_url(&run.id, &file, "files"); row().key(kind).w_full().h(22.0).center().radius(4.0).hover_fill(SURFACE_3).label(kind).child(say(kind, 11.0, INK_2))
            .on_press(move |s: &mut App, tx: &mut rune::Tx| { s.results.graphs.files.clear(); results::save(s, &url, &file, tx) }) }));
        Popover::new(format!("get-{name}")).trigger(button).open(open).label(format!("Download {title}")).placement(Placement::Bottom).gutter(4.0).padding(2.0).width(40.0).surface_fill(SURFACE_2)
            .on_close(|s: &mut App| s.results.graphs.files.clear()).child(list).build(kit(), layer)
    });
    let own = name.to_owned();
    let turn = several.then(|| icon_button(if large { &GRID } else { &EXPAND }, if large { "Show all" } else { "Enlarge" }).on_press(move |s: &mut App| s.results.graphs.large = if s.results.graphs.large == own { String::new() } else { own.clone() }));
    col().key(name.to_owned()).size(w, h).clip_rounded(12.0).radius(12.0).fill(SURFACE_1).border(1.0, LINE).label(title.clone())
        .child(row().w_full().h(HEAD).pl(12.0).pr(4.0).gap(2.0).center_y().border_sides([0.0, 0.0, 1.0, 0.0], LINE.alpha(0.6))
            .child(text(title.clone()).font(TextStyle::new(11.5, 500.0)).color(INK_2).truncate().help(title.clone()).grow(1.0).min_w(0.0)).children(get).children(turn))
        .child(el().w_full().grow(1.0).min_h(0.0).child(body))
}

/// The files a paper needs, as far as they are there.
fn downloads(run: &Run, name: &str) -> Vec<(&'static str, String)> {
    ["pdf", "png", "svg", "csv"].map(|kind| (kind, format!("{}.{kind}", stem(name)))).into_iter().filter(|(_, file)| run.files.contains(file)).collect()
}

/// Everything in it can be drawn.
fn sound(g: &Graph) -> bool {
    let [log_x, log_y] = ['x', 'y'].map(|c| g.log.contains(c));
    !g.lines.is_empty() && g.lines.iter().all(|l| !l.x.is_empty() && l.x.len() == l.y.len() && l.error.as_ref().is_none_or(|e| e.len() == l.x.len())
        && (!log_x || l.x.iter().all(|v| *v > 0.0)) && (!log_y || l.y.iter().all(|v| *v > 0.0)))
}

/// What a line says at x: between two of its points along the line, for measured points the one right there.
fn reads(line: &Line, x: f64, near: f64) -> Option<f64> {
    if line.points {
        return line.x.iter().zip(&line.y).map(|(a, y)| ((a - x).abs(), *y)).filter(|(d, _)| *d <= near).min_by(|a, b| a.0.total_cmp(&b.0)).map(|(_, y)| y);
    }
    line.x.windows(2).zip(line.y.windows(2)).find(|(x_, _)| x_[0] != x_[1] && x >= x_[0].min(x_[1]) && x <= x_[0].max(x_[1])).map(|(a, b)| b[0] + (b[1] - b[0]) * (x - a[0]) / (a[1] - a[0]))
}

/// One axis: from, to, and where the numbers stand. On a logarithmic one all three are powers of ten.
fn axis(values: impl Iterator<Item = f64>, log: bool, count: f64) -> (f64, f64, Vec<f64>) {
    let (low, high) = values.map(|v| if log { v.log10() } else { v }).filter(|v| v.is_finite()).fold((f64::MAX, f64::MIN), |(a, b), v| (a.min(v), b.max(v)));
    let gap = if high > low { high - low } else { low.abs().max(1.0) } * 0.05;
    let (low, high) = (low - gap, high + gap);
    if !log { return (low, high, ticks(low, high, count)); }
    let tens: Vec<f64> = (low.ceil() as i32..=high.floor() as i32).map(f64::from).collect();
    let marks = if tens.len() > 1 { let every = tens.len().div_ceil(count.max(1.0) as usize); tens.into_iter().step_by(every).collect() }
        else { (low.floor() as i32..=high.floor() as i32).flat_map(|p| [1.0f64, 2.0, 5.0].map(|m| m.log10() + f64::from(p))).filter(|v| *v >= low && *v <= high).collect() };
    (low, high, marks)
}

fn chart(s: &App, g: &Graph, key: &str, [w, h]: [f32; 2]) -> El {
    let [log_x, log_y] = ['x', 'y'].map(|c| g.log.contains(c));
    let over = s.results.graphs.over.as_ref().filter(|(on, _)| on == key).map(|(_, at)| *at);
    let color = |l: &Line| LINES[l.color % LINES.len()];
    let dash = |l: &Line| [&[][..], &[7.0, 4.0], &[8.0, 3.0, 2.0, 3.0], &[2.0, 4.0]][l.color % 4].to_vec();
    let (x0, x1, across) = axis(g.lines.iter().flat_map(|l| l.x.iter().copied()), log_x, f64::from(w / 80.0).clamp(2.0, 10.0));
    let (left, wide) = (54.0, (w - 68.0).max(20.0));
    let place = |v: f64| if log_x { 10f64.powf(v) } else { v };
    let x = |v: f64| (((if log_x { v.log10() } else { v }) - x0) / (x1 - x0)) as f32 * wide;
    // The names, as many to a line as fit.
    let mut lines: Vec<(f32, Vec<El>)> = Vec::new();
    for l in &g.lines {
        let value = over.and_then(|at| reads(l, at, (x1 - x0) * 1e-6 * if log_x { at } else { 1.0 })).map(api::number);
        let off = l.miss.as_ref().filter(|_| over.is_none()).map(|m| format!("{:.1} % off", m.percent));
        let used = 38.0 + l.name.chars().count() as f32 * 6.0 + value.as_ref().or(off.as_ref()).map_or(0.0, |v| 6.0 + v.len() as f32 * 6.6);
        let mark = if l.points { el().size(16.0, 8.0).center().child(dot(SURFACE_1, 7.0).border(1.6, color(l))) }
            else { el().size(16.0, 8.0).child(canvas(Shape::new().stroke_styled(vec![[0.0, 4.0], [16.0, 4.0]], false, 2.0, StrokeStyle::new().with_dash_array(dash(l)), color(l))).size(16.0, 8.0).inert()) };
        let one = row().key(l.name.clone()).h(18.0).gap(6.0).center_y().child(mark).child(say(l.name.clone(), 11.0, INK_3).truncate().max_w(w - 80.0)).children(value.map(|v| mono(v, 11.0, INK))).children(off.map(|v| say(v, 11.0, INK_2)
            .help("Typical distance of the computed line from these points (root mean square), in % of the largest of them")));
        match lines.last_mut().filter(|(so_far, _)| so_far + used <= w - 24.0) { Some((so_far, all)) => { *so_far += used; all.push(one) } None => lines.push((used, vec![one])) }
    }
    let legend = (lines.len() as f32 * 18.0).min((h * 0.4 / 18.0).floor().max(1.0) * 18.0);
    let names = col().key("names").w_full().h(legend).px(12.0).scroll(ScrollSpec { stick_bottom: false }).children(lines.into_iter().enumerate().map(|(n, (_, all))| row().key(format!("names-{n}")).h(18.0).gap(16.0).children(all)));

    let high = (h - 6.0 - legend - 8.0 - 38.0).max(16.0);
    let ends_ = |l: &Line| l.y.iter().enumerate().flat_map(|(i, y)| { let e = l.error.as_ref().map_or(0.0, |e| e[i]); [y - e, y + e] }).collect::<Vec<_>>();
    let (y0, y1, up) = axis(g.lines.iter().flat_map(ends_).filter(|v| !log_y || *v > 0.0), log_y, f64::from(high / 28.0).clamp(2.0, 10.0));
    let y = |v: f64| ((y1 - if log_y { v.max(1e-300).log10() } else { v }) / (y1 - y0)) as f32 * high;
    let (mut shape, mut marks) = (Shape::new(), Vec::new());
    for v in up {
        let real = if log_y { 10f64.powf(v) } else { v };
        shape = shape.line([0.0, y(real)], [wide, y(real)], if v == 0.0 && !log_y { 2.0 } else { 1.0 }, LineCap::Butt, LINE);
        marks.push(mono(api::number(real), 9.5, INK_4).align(Align::End).absolute(0.0, y(real) - 7.0).w(left - 8.0));
    }
    shape = shape.line([0.0, high], [wide, high], 1.0, LineCap::Butt, LINE_STRONG);
    for l in g.lines.iter().filter(|l| !l.points) {
        shape = shape.stroke_styled(l.x.iter().zip(&l.y).map(|(a, b)| [x(*a), y(*b)]).collect::<Vec<_>>(), false, 2.0, StrokeStyle::new().with_dash_array(dash(l)), color(l));
    }
    let mut points = Vec::new();
    for l in g.lines.iter().filter(|l| l.points) {
        for (i, (a, b)) in l.x.iter().zip(&l.y).enumerate() {
            if let Some(e) = l.error.as_ref().map(|e| e[i]) { shape = shape.line([x(*a), y(b + e)], [x(*a), if log_y && *b <= e { high } else { y(b - e) }], 1.0, LineCap::Butt, color(l).alpha(0.35)); }
            points.push(dot(SURFACE_1, 7.5).border(1.6, color(l)).absolute(x(*a) - 3.75, y(*b) - 3.75).inert());
        }
    }
    let foot = |at: f64, ink| mono(api::number(at), 9.5, ink).align(Align::Center).absolute(left + x(at) - 34.0, high + 5.0).w(68.0);
    match over {
        Some(at) => { shape = shape.line([x(at), 0.0], [x(at), high], 1.0, LineCap::Butt, INK_3); marks.push(foot(at, INK)); }
        None => marks.extend(across.into_iter().map(|v| foot(place(v), INK_4))),
    }
    marks.push(say(g.x.clone(), 10.5, INK_3).align(Align::Center).truncate().absolute(left, high + 20.0).w(wide));
    marks.push(say(g.y.clone(), 10.5, INK_3).align(Align::Center).truncate().absolute(6.0 - high / 2.0, high / 2.0 - 7.0).w(high).h(14.0).rotate(-std::f32::consts::FRAC_PI_2).inert());
    // Beside a measured point the marker goes to it, so that both numbers are for the same place.
    let near: Vec<(f32, f64)> = g.lines.iter().filter(|l| l.points).flat_map(|l| l.x.iter().map(|v| (x(*v), *v))).collect();
    let own = key.to_owned();
    col().size(w, h).pt(6.0).gap(8.0).child(names).child(el().w_full().h(high + 38.0).children(marks)
        .child(el().key("plot").absolute(left, 0.0).size(wide, high).cursor(Cursor::Crosshair).child(canvas(shape).absolute(0.0, 0.0).size(wide, high).inert()).children(points)
            .on_pointer_move_local(move |s: &mut App, e, _| {
                let at = near.iter().map(|(px, v)| ((px - e.x).abs(), *v)).filter(|(d, _)| *d < 9.0).min_by(|a, b| a.0.total_cmp(&b.0)).map_or_else(|| { let v = x0 + (x1 - x0) * f64::from((e.x / e.w.max(1.0)).clamp(0.0, 1.0)); if log_x { 10f64.powf(v) } else { v } }, |(_, v)| v);
                s.results.graphs.over = Some((own.clone(), at));
            })
            .on_hover_change(|s: &mut App, over, _| if !over { s.results.graphs.over = None })))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_graph_is_one_thing_and_its_files_are_not_pictures() {
        let run = Run { files: ["graphs/lift.json", "graphs/lift.pdf", "graphs/lift.png", "graphs/lift.csv", "graphs/flow.png", "graphs/flow.pdf", "stress.html", "view/pcb/layout.svg", "params.json"].map(String::from).to_vec(), ..Run::default() };
        assert_eq!(pages(&run), [(GRAPHS, "1".into()), (PICTURES_, "2".into()), (COMPARE, String::new())]);
        assert_eq!(downloads(&run, "graphs/lift.json").iter().map(|f| f.0).collect::<Vec<_>>(), ["pdf", "png", "csv"]);
        let mut r = Results::default();
        assert_eq!((page(&r, &run), needs(&r, &run)), (Some(GRAPHS), vec!["graphs/lift.json".to_owned()]));
        r.about = PICTURES_.into();
        assert_eq!(needs(&r, &run), ["graphs/flow.png"]); // a page is opened, not read
        assert_eq!(page(&Results::default(), &Run::default()), Some(COMPARE));
    }

    #[test]
    fn a_line_is_read_between_its_points_and_measured_points_where_they_are() {
        let g: Graph = serde_json::from_str(r#"{"title":"Lift","x":"Angle","y":"CL","log":"","lines":[{"name":"a","points":false,"of":null,"x":[20,10,0],"y":[1.5,1,0],"color":0},{"name":"b","points":true,"of":"a","x":[5],"y":[0.6],"error":[0.1],"color":0,"miss":{"percent":16.7,"points":1,"all":1}}]}"#).unwrap();
        assert!(sound(&g));
        assert_eq!((reads(&g.lines[0], 15.0, 0.1), reads(&g.lines[0], 21.0, 0.1), reads(&g.lines[1], 5.0, 0.1), reads(&g.lines[1], 6.0, 0.1)), (Some(1.25), None, Some(0.6), None));
        assert!(!sound(&Graph { log: "x".into(), ..g })); // zero has no place on a logarithmic axis
    }

    #[test]
    fn a_logarithmic_axis_has_numbers_for_any_width() {
        assert_eq!(axis([1.0, 10000.0].into_iter(), true, 5.0).2, [0.0, 1.0, 2.0, 3.0, 4.0]);
        assert!(axis([2.0, 6.0].into_iter(), true, 5.0).2.len() >= 2);
    }
}
