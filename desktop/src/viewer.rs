//! What a run made, to look at: every model by itself and all of them together, whole, exploded or laid out, and the board step by step.

use std::time::{Duration, Instant};

use rune::{Drag, El, LineCap, LoopSpec, Phase, Pixels, ScrollSpec, Shape, SurfaceFit, TextStyle, canvas, col, el, icon, row, text};
use serde_json::Value;

use crate::api::{self, Run, show};
use crate::bots::STILL;
use crate::look::*;
use crate::model::{Eye, Look, Model, Shot, Stand};
use crate::results::{FILMS, PICTURES, Results, ends, names, paged, sync, viewable};
use crate::teardown::{Way, labels, poses};
use crate::ui::*;
use crate::{App, player, prints, recording, wall};

/// What a goal can make, by the names its files have. The whole product comes first.
const MODELS: [(&str, &str); 14] = [("assembly.glb", "Assembly"), ("cad.glb", "CAD"), ("print.glb", "3D print"), ("cam.glb", "CNC"), ("cam_right.glb", "CNC, right"), ("cam_left.glb", "CNC, left"), ("cam_front.glb", "CNC, front"), ("cam_back.glb", "CNC, back"), ("cam_underside.glb", "CNC, underside"), ("laser.glb", "Laser cut"), ("pcb.glb", "PCB"), ("touch.glb", "Touch sensor"), ("motion.glb", "Motion"), ("recording.glb", "Recording")];
const BOARD: &str = "pcb.glb";

/// There is something to look at.
pub fn any(run: &Run) -> bool {
    wall::any(run) || !models(run).is_empty() || !others(run).is_empty()
}
fn boarded(run: &Run) -> bool {
    run.files.iter().any(|n| n.starts_with("view/pcb/"))
}
/// A second board or any other model the agent made comes after these, under its own name.
fn models(run: &Run) -> Vec<(String, String)> {
    let own = MODELS.into_iter().filter(|(file, _)| run.files.iter().any(|n| n == file) || *file == BOARD && boarded(run)).map(|(file, words)| (file.to_owned(), words.to_owned()));
    let more = run.files.iter().filter(|n| ends(n, &["glb"]) && !n.contains('/') && !wall::picture(n) && !MODELS.iter().any(|(file, _)| file == n)).map(|n| {
        let words = n[..n.len() - 4].replace(['_', '-'], " ");
        let mut letters = words.chars();
        (n.clone(), letters.next().into_iter().flat_map(char::to_uppercase).chain(letters).collect())
    });
    own.chain(more).collect()
}
fn others(run: &Run) -> Vec<&String> {
    let own = models(run);
    run.files.iter().filter(|n| viewable(n) && !wall::picture(n) && !n.starts_with("view/") && !own.iter().any(|(file, _)| file == *n)).collect()
}
/// The file that is picked, and whether it is one of the plots.
fn chosen(r: &Results, run: &Run) -> Option<(String, bool)> {
    let (own, others) = (models(run), others(run));
    if !r.listed && !own.is_empty() {
        let file = &own.iter().find(|(file, _)| r.view.as_ref() == Some(file)).unwrap_or(&own[0]).0;
        return Some((file.clone(), false));
    }
    let file = others.iter().find(|n| r.view.as_ref() == Some(n)).or_else(|| others.iter().find(|n| ends(n, &["glb"]))).or(others.first())?;
    Some(((*file).clone(), true))
}
const WALL: &str = "simulations";
/// The simulations are on screen: picked, or because they are what is going on.
pub fn walled(r: &Results, run: &Run) -> bool {
    wall::any(run) && !r.listed && (r.view.as_deref() == Some(WALL) || r.view.is_none() && (r.beside || wall::working(run) || models(run).is_empty()))
}
/// The file on screen: the picked one, or the one of the board's step.
pub fn shown(r: &Results, run: &Run) -> Option<String> {
    let (file, _) = chosen(r, run).filter(|_| !walled(r, run))?;
    if file != BOARD || !boarded(run) {
        if let Some(idx) = r.lay.history_idx
            && let Some(frame) = run.build_history.get(&file).and_then(|h| h.get(idx))
        {
            return Some(frame.file.clone());
        }
        return Some(file);
    }
    Some(match r.board.step(run) {
        SCHEMATIC => "view/pcb/schematic.svg",
        LAYOUT_ if r.board.back => "view/pcb/layout-back.svg",
        LAYOUT_ => "view/pcb/layout.svg",
        SOLID => BOARD,
        REVIEW => "view/pcb/review.json",
        ASSEMBLY => "assembly.glb",
        _ => return None,
    }.to_owned())
}

pub fn viewer(s: &App, run: &Run, layer: &mut Vec<El>) -> El {
    let walled = walled(&s.results, run);
    let Some((file, plots)) = chosen(&s.results, run).map(|(file, plots)| (file, plots && !walled)).or(walled.then(Default::default)) else { return empty("No models or plots yet.") };
    let (own, others) = (models(run), others(run));
    let chip = |key: &str, words: &str, on: bool, mark: Option<&'static rune::Icon>| row().key(key.to_owned()).h(26.0).px(12.0).gap(5.0).center().radius(13.0).role("button").a11y_selected(on).label(words.to_owned())
        .fill(if on { SURFACE_3 } else { GROUND }).hover_fill(if on { SURFACE_3 } else { SURFACE_2 }).children(mark.map(|m| icon(m, 13.0).color(if on { INK } else { INK_3 }))).child(text(words.to_owned()).font(TextStyle::new(12.0, if on { 500.0 } else { 400.0 })).color(if on { INK } else { INK_3 }));
    // Toolpaths, boards and films are not parts to print.
    let solid = !walled && !plots && !MODELS[2..].iter().any(|(name, _)| *name == file) && !file.starts_with("laser_");
    let printing = solid && prints::here(s, &file);
    // With a single thing to see there is nothing to choose.
    let bar = (solid || usize::from(wall::any(run)) + own.len() + usize::from(!others.is_empty()) > 1).then(|| {
        let mut bar = row().key("models").w_full().h(40.0).px(12.0).gap(4.0).center_y().border_sides([0.0, 0.0, 1.0, 0.0], LINE);
        if wall::any(run) {
            bar = bar.child(chip(WALL, "Simulations", walled, None).on_press(|s: &mut App| { (s.results.view, s.results.listed) = (Some(WALL.into()), false); prints::leave(s); sync(s); }));
        }
        for (name, words) in &own {
            let to = name.clone();
            bar = bar.child(chip(name, words, !walled && !plots && file == *name, None).on_press(move |s: &mut App| { (s.results.view, s.results.listed) = (Some(to.clone()), false); prints::leave(s); sync(s); }));
        }
        if !others.is_empty() {
            bar = bar.child(chip("plots", "Plots", plots, None).child(text(others.len().to_string()).font(TextStyle::new(12.0, 400.0)).color(INK_4)).on_press(|s: &mut App| { (s.results.view, s.results.listed) = (None, true); prints::leave(s); sync(s); }));
        }
        if solid {
            let to = file.clone();
            bar = bar.child(el().grow(1.0)).child(chip("print", "Print", printing, Some(&PRINTER)).on_press(move |s: &mut App| if prints::here(s, &to) { prints::leave(s); sync(s) } else { prints::enter(s, to.clone()) }));
        }
        bar
    });
    if walled { return col().w_full().h_full().children(bar).child(col().w_full().grow(1.0).min_h(0.0).child(wall::wall(s, run))); }
    if printing { return col().w_full().h_full().children(bar).child(el().w_full().grow(1.0).min_h(0.0).child(prints::page(s, layer))); }
    let list = plots.then(|| names(others.into_iter(), &file, &[], 176.0, |s, name| { s.results.view = Some(name); sync(s); }));
    let body = if !plots && file == BOARD && boarded(run) { board(s, run) } else { open(s, run, &file, false) };
    col().w_full().h_full().children(bar).child(row().w_full().grow(1.0).min_h(0.0).children(list).child(el().grow(1.0).min_w(0.0).h_full().fill(SURFACE_1).child(body)))
}

/// The model at an address, once it is here.
pub fn solid(s: &App, url: &str) -> El {
    let whole = || el().w_full().h_full().center();
    match &s.results.model {
        Some((key, Ok(model))) if key == url => scene(s, model),
        Some((key, Err(e))) if key == url => whole().child(say(e.clone(), 12.0, FAIL)),
        _ => whole().child(say("Loading", 12.0, INK_3)),
    }
}

fn open(s: &App, run: &Run, name: &str, paper: bool) -> El {
    let url = api::file_url(&run.id, name, "files");
    let whole = || el().w_full().h_full();
    let failed = |e: &str| whole().center().child(say(e, 12.0, FAIL));
    let loading = || whole().center().child(say("Loading", 12.0, INK_3));
    if recording::told(name) {
        return recording::page(s, run, &url);
    }
    if ends(name, &["glb"]) {
        return solid(s, &url);
    }
    if ends(name, &PICTURES) {
        return match s.results.images.get(&url) {
            Some(Ok(image)) if image.error().is_some() => failed("This picture could not be read."),
            Some(Ok(image)) => {
                let picture = whole().role("image").label(name).pixels_fit(image.pixels(), SurfaceFit::Fit);
                whole().padding(if paper { 24.0 } else { 12.0 }).child(if paper { whole().radius(12.0).padding(20.0).fill(CHALK).child(picture) } else { picture })
            }
            Some(Err(e)) => failed(e),
            None => loading(),
        };
    }
    if let Some(page) = s.page.view(&url).filter(|_| paged(name)) {
        return row().w_full().h_full().pr(crate::learn::aside(s)).child(page);
    }
    let words = if ends(name, &FILMS) { "Play the animation" } else { "Open the interactive plot" };
    whole().center().child(primary(words).on_press(move |s: &mut App| s.pending_link = Some(url.clone())))
}

// ---------------------------------------------------------------- Models

/// Where every unit of the model stands, and how it is seen.
#[derive(Default)]
pub struct Lay {
    pub way: Way,
    stands: Vec<Stand>,
    section: Option<(usize,i32)>,
    /// Parts that were clicked, the last one at the end. Another click takes a part out again.
    pub on: Vec<String>,
    /// Parts that were not there in the version before.
    pub fresh: Vec<String>,
    isolate: bool,
    copper: bool,
    history_idx: Option<usize>,
    anchor: Option<[f32;3]>,
    message: String,
    exporting: bool,
    look: Look,
    flight: Option<Flight>,
    /// Which flight this is, so that an earlier one stops.
    beat: u64,
}
impl Lay {
    /// What has a contour: the parts that were clicked, or what was just built.
    pub fn lit(&self)->&[String]{
        if self.on.is_empty(){&self.fresh}else{&self.on}
    }
    fn clip(&self)->[f32;4]{
        let mut plane=[0.;4];
        if let Some((axis,level))=self.section {
            plane[axis]=if axis==2{-1.}else{1.};
            plane[3]=-self.look.center[axis]*plane[axis]-level as f32*self.look.reach/100.;
        }
        plane
    }
    /// Lights these parts, or puts them out when all of them are lit already.
    pub fn toggle(&mut self, parts: &[String]) {
        let out = parts.iter().all(|p| self.on.contains(p));
        self.on.retain(|p| !parts.contains(p));
        if !out { self.on.extend_from_slice(parts); }
    }
    /// An older step of the build is on screen.
    pub fn steps(&self)->bool{self.history_idx.is_some()}
    /// A part that is not drawn. What is lit is always there to see.
    fn filtered(&self,hidden:&std::collections::HashSet<String>,name:&str)->bool {
        let on=self.on.iter().any(|p|p==name);
        if hidden.contains(name)&&!on||self.isolate&&!self.on.is_empty()&&!on{return true}
        if self.copper{
            let n=name.to_ascii_lowercase();
            return ![".cu","copper","trace","pad","via"].iter().any(|s|n.contains(s))
        }
        false
    }
}
struct Flight {
    from: (Vec<Stand>, Look, Eye),
    to: (Vec<Stand>, Look, Eye),
    /// Seconds until each unit leaves. The highest go first.
    wait: Vec<f32>,
    start: Instant,
    /// Whoever takes the model in hand keeps their view.
    held: bool,
}
fn home(way: Way) -> Eye {
    match way {
        Way::Together => Eye::default(),
        Way::Apart => Eye { turn: 0.785, tilt: 0.31, zoom: 1.0 },
        Way::Flat => Eye { turn: 0.0, tilt: 1.48, zoom: 1.0 },
    }
}
fn ease(t: f32) -> f32 {
    let t = t.clamp(0.0, 1.0);
    if t < 0.5 { 4.0 * t * t * t } else { 1.0 - (2.0 - 2.0 * t).powi(3) / 2.0 }
}
const TRIP: f32 = 0.85;
const STAGGER: f32 = 0.5;
const PAN: f32 = 1.1;

impl Results {
    fn target(&self) -> Option<(Vec<Stand>, Look, Eye)> {
        let Some((_, Ok(model))) = &self.model else { return None };
        let [w, h] = self.pane.map(|v| v.max(1.0));
        let (way, eye) = (self.lay.way, home(self.lay.way));
        let poses = poses(&model.units, way, w / h);
        let aside = if self.prints.setting() { [0.0; 2] } else { recording::beside(model, &self.record, w) };
        let look = Look { aside, ..model.look(way, &poses, eye, [w * (1.0 - aside[0] - aside[1]), h]) };
        Some((poses.iter().map(Stand::from).collect(), look, eye))
    }
    /// Everything is where it belongs at once. `fresh`: seen from where that view starts.
    pub fn settle(&mut self, fresh: bool) {
        let Some((stands, look, eye)) = self.target() else { return };
        (self.lay.stands, self.lay.look, self.lay.flight) = (stands, look, None);
        if fresh {
            self.eye=eye;
            self.lay.section=None;
            self.lay.anchor=None;
            self.lay.on.clear();
            self.lay.isolate=false;
            self.lay.copper=false;
            self.lay.message.clear();
        }
    }
    /// Draws the model at the pane's size: twice as dense at rest, so its edges are smooth.
    pub fn paint(&mut self, resting: bool) {
        let Some((_, Ok(model))) = &self.model else { return };
        if model.parts.is_empty() || self.unseen { return }
        let dense = if resting && !self.player.playing && self.lay.flight.is_none() { 2.0 } else { 1.0 };
        let [w, h] = self.pane.map(|v| (v * dense).clamp(1.0, 4096.0) as usize);
        let play = &self.player;
        let hidden = |i: usize| self.lay.filtered(&self.hidden, &model.parts[i].name) || !play.ghost && model.parts[i].reference();
        let rgba = model.section(&hidden, Shot { eye: self.eye, look: self.lay.look, stands: &self.lay.stands, width: w, height: h, wire: self.wire, at: play.at, follow: play.follow, lit: self.lay.lit(), xray: self.glazes(), dense },self.lay.clip());
        self.pixels = Some(Pixels::from_rgba(w as u32, h as u32, rgba));
    }
    /// A part was picked, so what stands around it turns to glass. What was just built only gets its contour.
    fn glazes(&self) -> bool { !self.plain && !self.lay.on.is_empty() }
    fn fly(&mut self, t: f32) {
        let Some(f) = &self.lay.flight else { return };
        let k = ease(t / PAN);
        let lift = if self.lay.way == Way::Apart { 0.0 } else { f.to.1.reach * 0.1 };
        self.lay.stands = f.from.0.iter().zip(&f.to.0).zip(&f.wait).map(|((a, b), wait)| a.towards(*b, ease((t - wait) / TRIP), lift)).collect();
        self.lay.look = f.from.1.towards(f.to.1, k);
        if !f.held {
            let (a, b) = (f.from.2, f.to.2);
            self.eye = Eye { turn: a.turn + (b.turn - a.turn) * k, tilt: a.tilt + (b.tilt - a.tilt) * k, zoom: a.zoom + (b.zoom - a.zoom) * k };
        }
        if t >= PAN.max(STAGGER + TRIP) { self.settle(false); }
    }
    fn hold(&mut self) {
        if let Some(f) = &mut self.lay.flight { f.held = true; }
    }
}

fn arrange(s: &mut App, way: Way) {
    let r = &mut s.results;
    r.lay.way = way;
    let Some(to) = r.target() else { return };
    if r.wait || STILL.load(std::sync::atomic::Ordering::Relaxed) || r.lay.stands.len() != to.0.len() {
        r.settle(true);
        r.paint(true);
        return;
    }
    let Some((_, Ok(model))) = &r.model else { return };
    let high = |i: usize| to.0[i].height();
    let mut order: Vec<usize> = (0..to.0.len()).collect();
    order.sort_by(|a, b| high(*b).total_cmp(&high(*a)));
    let mut wait = vec![0.0; order.len()];
    for (n, i) in order.iter().enumerate() { wait[*i] = n as f32 / model.units.len().max(12) as f32 * STAGGER; }
    // The shorter way round, however often it was turned.
    let mut eye = r.eye;
    eye.turn = (eye.turn + std::f32::consts::PI).rem_euclid(std::f32::consts::TAU) - std::f32::consts::PI;
    r.lay.flight = Some(Flight { from: (r.lay.stands.clone(), r.lay.look, eye), to, wait, start: Instant::now(), held: false });
    r.lay.beat += 1;
    let beat = r.lay.beat;
    glide(s, beat);
}
fn glide(s: &App, beat: u64) {
    s.away(|| std::thread::sleep(Duration::from_millis(12)), move |s, ()| {
        let Some(f) = s.results.lay.flight.as_ref().filter(|_| s.results.lay.beat == beat) else { return };
        let t = f.start.elapsed().as_secs_f32();
        s.results.fly(t);
        let done = s.results.lay.flight.is_none();
        s.results.paint(done);
        if !done { glide(s, beat); }
    });
}

const WAYS: [(Way, &str, &rune::Icon); 3] = [(Way::Together, "Assembled", &BOX), (Way::Apart, "Exploded", &UNFOLD), (Way::Flat, "Laid out", &LAYOUT)];

/// One of a few, side by side in a round frame at the bottom of the picture.
fn choice(key: &str, w: f32, left: f32, options: impl Iterator<Item = El>) -> El {
    row().key(key.to_owned()).pin(Some(left), None, Some(0.0), Some(12.0)).center().child(row().h(36.0).w(w).padding(4.0).gap(2.0).radius(18.0).fill(SURFACE_0.alpha(0.92)).border(1.0, LINE).children(options))
}
fn option(words: &str, on: bool, mark: Option<&'static rune::Icon>) -> El {
    row().key(words.to_owned()).h_full().grow(1.0).gap(6.0).center().radius(14.0).role("button").a11y_selected(on).label(words.to_owned()).fill(if on { INK } else { SURFACE_0 }).hover_fill(if on { INK } else { SURFACE_2 })
        .children(mark.map(|m| icon(m, 13.0).color(if on { GROUND } else { INK_3 }))).child(text(words.to_owned()).font(TextStyle::new(11.0, 500.0)).color(if on { GROUND } else { INK_3 }))
}

/// Shows for a moment what a new version of the model has that the one before did not.
pub fn news(s: &mut App, before: &Model) {
    let Some((_, Ok(model))) = &s.results.model else { return };
    if before.motion.is_some() || model.motion.is_some() { return }
    let mut fresh: Vec<String> = model.parts.iter().map(|p| &p.name).filter(|n| !before.parts.iter().any(|p| p.name == **n)).cloned().collect();
    fresh.dedup();
    if fresh.is_empty() { return }
    s.results.lay.fresh = fresh.clone();
    s.away(|| std::thread::sleep(Duration::from_millis(2500)), move |s, ()| if s.results.lay.fresh == fresh { s.results.lay.fresh.clear(); s.results.paint(true); });
}

/// The part under the pointer, and where on it, in metres.
pub fn under(r:&Results,at:[f32;2],[w,h]:[f32;2])->Option<([f32;3],String)>{
    let Some((_,Ok(m)))=&r.model else{return None};
    let shot=Shot{eye:r.eye,look:r.lay.look,stands:&r.lay.stands,width:w.round() as usize,height:h.round() as usize,wire:r.wire,at:r.player.at,follow:r.player.follow,lit:&[],xray:false,dense:1.};
    let hide=|i:usize|r.lay.filtered(&r.hidden,&m.parts[i].name)||!r.player.ghost&&m.parts[i].reference();
    m.pick(shot,at,&hide,r.lay.clip()).map(|(p,i,_)|(p,m.parts[i].name.clone()))
}
fn measure(r:&mut Results,d:&Drag){
    if let Some((p,name))=under(r,[d.x,d.y],[d.w,d.h]){
        r.player.playing=false;
        r.lay.message=if let Some(a)=r.lay.anchor.take(){
            let mm=(0..3).map(|j|(p[j]-a[j]).powi(2)).sum::<f32>().sqrt()*1000.;
            format!("{name} · distance {mm:.4} mm")
        }else{
            r.lay.anchor=Some(p);
            format!("{name} · ({:.3}, {:.3}, {:.3}) mm",p[0]*1000.,-p[2]*1000.,p[1]*1000.)
        };
        r.lay.toggle(&[name]);
    }else{r.lay.anchor=None;r.lay.on.clear();r.lay.isolate=false;r.lay.message.clear();}
}
fn command(s:&mut App,key:&str)->bool{
    let r=&mut s.results;
    let Some((_,Ok(model)))=&r.model else{return false};
    let glass=r.glazes();
    let lay=&mut r.lay;
    match key {
        "x"|"y"|"z"=>lay.section=Some((match key{"x"=>0,"y"=>2,_=>1},0)),
        "["|"]"=>if let Some((_,k))=&mut lay.section{*k=(*k+if key=="["{-5}else{5}).clamp(-100,100)}else{return false},
        "i" if !lay.on.is_empty()=>{lay.isolate=!lay.isolate;lay.copper=false},
        "c"=>{
            lay.copper=!lay.copper;lay.isolate=false;
            if lay.copper && model.parts.iter().all(|p|lay.filtered(&r.hidden,&p.name)){
                lay.copper=false;
                lay.message="No separate copper geometry in this model".into();
                return true
            }
        }
        "0"=>{lay.section=None;lay.isolate=false;lay.copper=false;lay.on.clear();if lay.history_idx.take().is_some(){sync(s);return true}}
        "s"|"m"=>{
            if lay.exporting{return true}
            let video=key=="m";
            let model=model.clone();
            let (eye,look,stands,clip)=(r.eye,lay.look,lay.stands.clone(),lay.clip());
            let lit=lay.lit().to_vec();
            let (at,follow,wire,xray)=(r.player.at,r.player.follow,r.wire,glass);
            let dense=if video{1.}else{2.};
            let [width,height]=r.pane.map(|v|(v*dense).clamp(1.,4096.) as usize);
            let hidden=model.parts.iter().map(|p|lay.filtered(&r.hidden,&p.name)||!r.player.ghost&&p.reference()).collect::<Vec<_>>();
            lay.exporting=true;
            lay.message="Exporting…".into();
            crate::results::load(s,move||{
                let path=crate::capture::output(video)?;
                crate::capture::write(&path,if video{150}else{1},|j|{
                    let mut frame=Shot{eye,look,stands:&stands,width,height,wire,at,follow,lit:&lit,xray,dense};
                    if video {
                        let t=j as f32/149.;
                        if let Some(motion)=&model.motion {frame.at=motion.length*t}
                        else {frame.eye.turn+=std::f32::consts::TAU*t}
                    }
                    Some((width as u32,height as u32,model.section(&|i|hidden[i],frame,clip)))
                })?;
                Ok::<_,String>(format!("Saved {}",path.display()))
            },|s,result|{let lay=&mut s.results.lay;lay.exporting=false;lay.message=result.unwrap_or_else(|e|e);});
            return true
        }
        _=>return false,
    }
    lay.anchor=None;lay.message.clear();r.paint(true);true
}
/// The picture of the model, which can be turned, zoomed, measured and cut.
pub fn pane(s: &App) -> El {
    let turn = |s: &mut App, d: &mut Drag, _: &mut rune::Tx| {
        s.results.hold();
        let eye = &mut s.results.eye;
        match d.phase {
            Phase::Down => d.data_xy = [eye.turn, eye.tilt],
            Phase::Move => {
                eye.turn = d.data_xy[0] - d.dx * 0.009;
                eye.tilt = (d.data_xy[1] + d.dy * 0.009).clamp(-1.55, 1.55);
                s.results.paint(false);
            }
            Phase::Up => {
                if !d.cancelled && d.dx.hypot(d.dy)<3. {
                    if s.results.prints.setting() { if let Some((spot,part))=under(&s.results,[d.x,d.y],[d.w,d.h]) { prints::touch(s,&part,spot) } } else if recording::here(s) { recording::touched(s, under(&s.results,[d.x,d.y],[d.w,d.h]).map(|hit| hit.1)) } else { measure(&mut s.results,d); let r=&mut s.results; r.record.last(r.lay.on.last()); if !r.lay.on.is_empty() { recording::reveal(s) } }
                }
                s.results.paint(true)
            },
        }
    };
    let r = &s.results;
    let mut pane = el().key("model").w_full().h_full().clip_soft(0.0).label("3D model. Drag to turn it, scroll to zoom.").cursor(rune::Cursor::Grab)
        .on_layout(|s: &mut App, [_, _, w, h]| if s.results.pane != [w, h] { s.results.pane = [w, h]; s.results.settle(false); s.results.paint(true); })
        .focusable(true).on_key(|s:&mut App,e,_|match &e.key{
            _ if s.results.prints.file.is_some()=>false,
            rune::Key::Text(c)=>command(s,&c.to_ascii_lowercase()),
            rune::Key::Escape=>{ let done=command(s,"0"); s.results.record.dark(); done }
            rune::Key::Left | rune::Key::Right => {
                let forward = matches!(e.key, rune::Key::Right);
                let Some(run) = s.run.clone() else { return false };
                let Some((file, _)) = chosen(&s.results, &run) else { return false };
                let Some(frames) = run.build_history.get(&file).filter(|h| h.len() > 1) else { return false };
                let cur = s.results.lay.history_idx.unwrap_or(frames.len() - 1);
                let next = if forward { (cur + 1).min(frames.len() - 1) } else { cur.saturating_sub(1) };
                s.results.lay.history_idx = (next + 1 < frames.len()).then_some(next);
                s.results.lay.message = format!("Step {} / {} · {}", next + 1, frames.len(), frames[next].label);
                sync(s);
                true
            }
            _=>false
        }).on_drag(turn).on_wheel(|s: &mut App, e, _| { s.results.hold(); let eye = &mut s.results.eye; eye.zoom = (eye.zoom * (e.dy * 0.002).exp()).clamp(0.2, 20.0); s.results.paint(true); true });
    if let Some(pixels) = &r.pixels {
        pane = pane.child(el().pin(Some(0.0), Some(0.0), Some(0.0), Some(0.0)).pixels(pixels).inert());
    }
    if !r.lay.message.is_empty(){
        pane=pane.child(row().pin(Some(0.),Some(12.),Some(0.),None).center().inert().child(say(r.lay.message.clone(),11.,INK_2)));
    }
    pane
}
fn scene(s: &App, model: &Model) -> El {
    let (r, mut pane) = (&s.results, pane(s));
    if r.prints.setting() { return pane; }
    if r.lay.way == Way::Flat && r.lay.flight.is_none() {
        let poses = poses(&model.units, Way::Flat, r.pane[0].max(1.0) / r.pane[1].max(1.0));
        for l in labels(&model.units, &poses).into_iter().filter(|l| !l.units.iter().all(|i| r.hidden.contains(&model.units[*i].key))) {
            let [x, y] = r.lay.look.spot(r.eye, r.pane, l.spot());
            let more = (l.count > 1).then(|| say(format!("×{}", l.count), 10.0, INK_4));
            pane = pane.child(land(row().key(format!("name-{}", l.units[0])).absolute(x - 60.0, y + 4.0).w(120.0).gap(4.0).center().inert().child(say(l.words, 10.0, INK_2).truncate()).children(more)));
        }
    }
    let glyph = |mark, words: &str, on: bool| el().key(words.to_owned()).size(28.0, 28.0).radius(8.0).center().role("button").a11y_selected(on).label(words.to_owned()).help(words.to_owned()).fill(if on { SURFACE_3 } else { SURFACE_0 }).hover_fill(SURFACE_2).child(icon(mark, 14.0).color(if on { INK } else { INK_3 }));
    let options = row().key("view").padding(2.0).gap(2.0).radius(10.0).fill(SURFACE_0.alpha(0.94)).border(1.0, LINE)
        .child(glyph(&GRID, "Wireframe", r.wire).on_press(|s: &mut App| { s.results.wire = !s.results.wire; s.results.paint(true); }))
        .child(glyph(&REFRESH, "Reset the view", false).on_press(|s: &mut App| { s.results.settle(true); s.results.record.dark(); s.results.paint(true); }));
    let ways = (model.units.len() > 1).then(|| choice("ways", 312.0, r.lay.look.aside[0] * r.pane[0], WAYS.into_iter().map(|(way, words, mark)| option(words, r.lay.way == way, Some(mark)).on_press(move |s: &mut App| arrange(s, way)))));
    let view = el().w_full().grow(1.0).min_h(0.0).child(pane).child(axes(r.eye).pin(Some(14.0), None, None, Some(14.0)))
        .children((model.parts.len() > 1).then(|| recording::tools(s, model, r.pane[0], (r.pane[1] - 24.0).max(120.0)))).child(options.pin(None, Some(12.0), Some(12.0), None)).children(ways);
    col().w_full().h_full().child(view).children(player::dock(s, model, None))
}

/// Which way is up. Files are Y-up, while CAD calls that direction Z.
pub fn axes(eye: Eye) -> El {
    let mut shape = Shape::new();
    let mut labels = Vec::new();
    for (name, axis, color) in [("X", [1.0, 0.0, 0.0], FAIL), ("Y", [0.0, 0.0, -1.0], PASS), ("Z", [0.0, 1.0, 0.0], DESIGN)] {
        let [x, y] = eye.flat(axis);
        shape = shape.line([32.0, 32.0], [32.0 + x * 20.0, 32.0 - y * 20.0], 2.0, LineCap::Round, color);
        labels.push(mono(name, 10.0, color).absolute(29.0 + x * 27.0, 26.0 - y * 27.0));
    }
    el().size(64.0, 64.0).inert().child(canvas(shape).absolute(0.0, 0.0).size(64.0, 64.0)).children(labels)
}

// ---------------------------------------------------------------- Board

const STEPS: [&str; 7] = ["Prompt", "Schematic", "Layout", "3D", "Review", "Assembly", "Change"];
const PROMPT: usize = 0;
const SCHEMATIC: usize = 1;
const LAYOUT_: usize = 2;
const SOLID: usize = 3;
const REVIEW: usize = 4;
const ASSEMBLY: usize = 5;
const STAY: u64 = 5;

/// The board from the first sentence to the last change, one step after the other.
#[derive(Default)]
pub struct Board {
    /// The step that was picked. Until then the newest one comes up by itself.
    picked: Option<usize>,
    back: bool,
    playing: bool,
    beat: u64,
}
fn ready(run: &Run, step: usize) -> bool {
    let has = |name: &str| run.files.iter().any(|n| n == name);
    match step {
        PROMPT => true,
        SCHEMATIC => has("view/pcb/schematic.svg"),
        LAYOUT_ => has("view/pcb/layout.svg"),
        SOLID => has(BOARD),
        REVIEW => has("view/pcb/review.json"),
        ASSEMBLY => has("assembly.glb"),
        _ => !run.busy(),
    }
}
impl Board {
    fn step(&self, run: &Run) -> usize {
        let newest = || (0..STEPS.len()).rev().find(|i| *i != REVIEW && ready(run, *i)).unwrap_or(PROMPT);
        self.picked.filter(|i| ready(run, *i)).unwrap_or_else(|| if !run.busy() && ready(run, SOLID) { SOLID } else { newest() })
    }
}
fn turn_page(s: &App, beat: u64) {
    s.away(|| std::thread::sleep(Duration::from_secs(STAY)), move |s, ()| {
        let Some(run) = s.run.as_ref().filter(|_| s.results.board.playing && s.results.board.beat == beat) else { return };
        if !s.tab.views() || !chosen(&s.results, run).is_some_and(|(file, _)| file == BOARD) {
            s.results.board.playing = false;
            return;
        }
        let now = s.results.board.step(run);
        s.results.board.picked = (1..=STEPS.len()).map(|n| (now + n) % STEPS.len()).find(|i| ready(run, *i));
        sync(s);
        turn_page(s, beat);
    });
}

fn board(s: &App, run: &Run) -> El {
    let (own, step) = (&s.results.board, s.results.board.step(run));
    let file = shown(&s.results, run);
    let show = |paper: bool| open(s, run, file.as_deref().unwrap_or(BOARD), paper);
    let body = match step {
        PROMPT => el().w_full().h_full().center().padding(32.0).child(text(run.goal.clone()).font(TextStyle::new(20.0, 400.0).lh(32.0)).color(INK).align(rune::Align::Center).wrap().w_full().max_w(640.0)),
        SCHEMATIC => show(true),
        LAYOUT_ => el().w_full().h_full().child(show(false)).child(choice("side", 148.0, 0.0, [(false, "Front"), (true, "Back")].into_iter()
            .map(|(back, words)| option(words, own.back == back, None).on_press(move |s: &mut App| { s.results.board.back = back; sync(s); })))),
        REVIEW => review(s, run),
        SOLID | ASSEMBLY => show(false),
        _ => changes(run),
    };
    let play = el().key("play").size(32.0, 32.0).radius(16.0).center().fill(INK).hover_fill(INK_2).label(if own.playing { "Pause" } else { "Play the steps" }).child(icon(if own.playing { &PAUSE } else { &PLAY }, 14.0).color(GROUND))
        .on_press(|s: &mut App| { let b = &mut s.results.board; (b.playing, b.beat) = (!b.playing, b.beat + 1); let (on, beat) = (b.playing, b.beat); if on { turn_page(s, beat); } });
    let mut steps = row().grow(1.0).min_w(0.0).gap(8.0);
    for (i, words) in STEPS.into_iter().enumerate() {
        let (on, there) = (i == step, ready(run, i));
        let line = el().w_full().h(3.0).radius(1.5).clip_rounded(1.5).fill(if on && !own.playing { INK } else if there && i < step { INK_4 } else { SURFACE_3 })
            .children((on && own.playing).then(|| el().key(format!("line-{}-{i}", own.beat)).w_full().h_full().radius(1.5).fill(INK).looping(LoopSpec::slide(STAY as f64, [-1.0, 0.0], [0.0, 0.0]))));
        let mut one = col().key(words).grow(1.0).flex_basis(0.0).min_w(0.0).gap(7.0).px(4.0).py(5.0).radius(6.0).role("button").a11y_selected(on).label(words)
            .child(text(words).font(TextStyle::new(12.0, if on { 500.0 } else { 400.0 })).color(if on { INK } else if there { INK_3 } else { INK_4.alpha(0.5) }).truncate()).child(line);
        if there {
            one = one.hover_fill(SURFACE_2).on_press(move |s: &mut App| { let b = &mut s.results.board; (b.picked, b.playing) = (Some(i), false); sync(s); });
        }
        steps = steps.child(one);
    }
    col().w_full().h_full().child(land(el().key(format!("step-{step}")).w_full().grow(1.0).min_h(0.0).child(body)))
        .child(row().w_full().h(56.0).px(12.0).gap(12.0).center_y().fill(SURFACE_0).border_sides([1.0, 0.0, 0.0, 0.0], LINE).child(play).child(steps))
}

fn card() -> El {
    col().w_full().padding(16.0).gap(8.0).radius(12.0).fill(SURFACE_0).border(1.0, LINE)
}

fn review(s: &App, run: &Run) -> El {
    let url = api::file_url(&run.id, "view/pcb/review.json", "files");
    let Some(found) = s.results.texts.get(&url).and_then(|lines| serde_json::from_str::<Value>(&lines.join("\n")).ok()) else { return el() };
    let parts = [("schematic", "Electrical rules"), ("board", "Design rules")].map(|(part, title)| {
        let rows = found[part].as_array();
        let mild = |r: &Value| r["severity"] == "warning";
        let errors = rows.map_or(0, |r| r.iter().filter(|r| !mild(r)).count());
        let words = match rows { None => "Not checked yet".into(), Some(_) if errors > 0 => format!("{errors} to fix"), Some(r) if !r.is_empty() => format!("No errors, {} to look at", r.len()), _ => "Nothing found".into() };
        let color = if errors > 0 { FAIL } else { PASS };
        let mark = rows.map(|_| el().size(24.0, 24.0).radius(12.0).center().fill(color.alpha(0.15)).child(icon(if errors > 0 { &ALERT } else { &CHECK }, 14.0).color(color)));
        let list = rows.into_iter().flatten().take(40).map(|r| {
            let at: Vec<&str> = r["items"].as_array().into_iter().flatten().filter_map(|x| x["description"].as_str()).take(2).collect();
            row().w_full().gap(8.0).child(el().pt(5.0).child(dot(if mild(r) { WARN } else { FAIL }, 6.0)))
                .child(col().grow(1.0).min_w(0.0).gap(2.0).child(say(show(&r["description"]), 12.0, INK_2).wrap_anywhere().w_full()).children((!at.is_empty()).then(|| say(at.join(", "), 12.0, INK_4).wrap_anywhere().w_full())))
        });
        card().key(part).flex_basis(0.0).grow(1.0).min_w(0.0).max_h(420.0).scroll(ScrollSpec { stick_bottom: false }).child(row().w_full().gap(8.0).center_y().child(strong(title, 14.0)).child(el().grow(1.0)).children(mark)).child(say(words, 12.0, INK_3)).children(list)
    });
    el().w_full().h_full().center().padding(24.0).child(row().w_full().max_w(760.0).gap(16.0).children(parts))
}

/// What went back to the design and what was changed because of it.
fn changes(run: &Run) -> El {
    let rounds: Vec<El> = run.attempts.iter().enumerate().filter(|(_, a)| a.stage == Some(api::Stage::Design) && a.attempt > 1).map(|(i, a)| {
        let why = run.attempts[..i].iter().rev().find_map(|b| b.sent_to.get("design")).into_iter().flatten().map(|w| row().w_full().gap(12.0).child(say(show(&w.name), 12.0, INK).wrap().min_w(0.0).grow(1.0))
            .child(mono(format!("{} {}", w.value(), show(&w.unit)), 12.0, FAIL)).child(mono(show(&w.limit), 12.0, INK_4)));
        let changed = a.changed.iter().map(|(name, v)| row().w_full().gap(6.0).child(say(name.clone(), 12.0, INK_3).wrap_anywhere().min_w(0.0).grow(1.0)).child(mono(format!("{} →", show(&v[0])), 12.0, INK_3)).child(mono(show(&v[1]), 12.0, INK)));
        card().key(format!("round-{i}")).children(why).children(changed)
    }).collect();
    let words = format!("{}Write it in the chat, and the board is designed again from there.", if rounds.is_empty() { "Nothing had to be changed. " } else { "Want something different? " });
    el().w_full().h_full().center().padding(24.0).child(col().w_full().max_w(560.0).max_h(520.0).gap(12.0).scroll(ScrollSpec { stick_bottom: false }).children(rounds).child(say(words, 12.0, INK_3).align(rune::Align::Center).wrap().w_full()))
}

/// For headless pictures: `OPENVERTICAL_VIEW=pcb.glb,flat,3` names the model, how it lies and the board's step.
#[cfg(debug_assertions)]
pub fn picked(r: &mut Results) {
    let Ok(wanted) = std::env::var("OPENVERTICAL_VIEW") else { return };
    let mut words = wanted.split(',');
    r.view = words.next().map(str::to_owned);
    if r.view.as_deref() == Some(WALL) { return wall::picked(&mut r.wall, words.next()); }
    r.lay.way = match words.next() { Some("apart") => Way::Apart, Some("flat") => Way::Flat, _ => Way::Together };
    r.board.picked = words.next().and_then(|n| n.parse().ok());
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(status: &str, files: &[&str]) -> Run {
        Run { status: status.into(), files: files.iter().map(|f| (*f).into()).collect(), ..Run::default() }
    }

    #[test]
    fn the_whole_product_comes_first_and_plots_are_kept_apart() {
        let all = run("verified", &["cad.glb", "pcb.glb", "assembly.glb", "plot.html", "view/pcb/layout.svg", "touch_pad.glb", "parts/lid.glb", "verify.py"]);
        let mut r = Results::default();
        assert_eq!(models(&all).iter().map(|m| m.1.clone()).collect::<Vec<_>>(), ["Assembly", "CAD", "PCB", "Touch pad"]);
        assert_eq!((shown(&r, &all).as_deref(), others(&all).len()), (Some("assembly.glb"), 2));
        r.listed = true;
        assert_eq!(shown(&r, &all).as_deref(), Some("parts/lid.glb"));
        assert_eq!(shown(&Results::default(), &run("running", &["verify.py"])), None);
    }

    #[test]
    fn the_newest_step_of_the_board_comes_up_until_one_is_picked() {
        let mut r = Results::default();
        r.view = Some(BOARD.into());
        let at = |r: &Results, status: &str, files: &[&str]| STEPS[r.board.step(&run(status, files))];
        let (drawn, laid) = (["view/pcb/schematic.svg"], ["view/pcb/schematic.svg", "view/pcb/layout.svg", "view/pcb/review.json"]);
        assert_eq!((at(&r, "running", &drawn), at(&r, "running", &laid), at(&r, "verified", &["pcb.glb", "assembly.glb"])), ("Schematic", "Layout", "3D"));
        r.board.picked = Some(SCHEMATIC);
        assert_eq!(shown(&r, &run("running", &laid)).as_deref(), Some("view/pcb/schematic.svg"));
        r.board.picked = Some(ASSEMBLY); // not there yet
        assert_eq!(at(&r, "running", &laid), "Layout");
    }
}
