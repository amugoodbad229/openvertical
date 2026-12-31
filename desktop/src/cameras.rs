//! The cameras of a real robot, live: one on each wrist and one above both arms, and recording them as a run.

use std::collections::HashMap;
use std::sync::Arc;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::Duration;

use rune::{El, Pixels, SurfaceFit, TextStyle, col, el, row, text};
use rune_kit::{Select, SelectState};
use serde::Deserialize;
use serde_json::{Value, json};

use crate::look::*;
use crate::ui::*;
use crate::{App, Tab, api, motion, recording, usage};

#[derive(Clone, Default, Deserialize)]
#[serde(default)]
struct Device {
    id: String,
    name: String,
}
/// One place on the robot, and the camera that is there.
#[derive(Clone, Default, Deserialize)]
#[serde(default)]
pub struct Place {
    pub id: String,
    pub name: String,
    device: Option<String>,
    camera: Option<String>,
    rotate: i64,
    /// Exposure, gain and white balance stay as they are.
    fixed: bool,
    error: Option<String>,
    state: String,
    /// Pictures a second.
    rate: u32,
}
#[derive(Clone, Default, Deserialize)]
#[serde(default)]
struct Take {
    /// Nothing while it is being prepared.
    seconds: Option<f64>,
    missed: u64,
}
#[derive(Default, Deserialize)]
#[serde(default)]
struct Told {
    /// Nothing until they were looked for.
    devices: Option<Vec<Device>>,
    places: Vec<Place>,
    take: Option<Take>,
}

#[derive(Default)]
pub struct Room {
    /// The page is on screen, instead of a goal.
    pub here: bool,
    told: Option<Told>,
    error: String,
    pictures: HashMap<String, Pixels>,
    menus: [SelectState; 3],
    /// Which visit this is, so that an earlier one stops asking.
    beat: Arc<AtomicU64>,
}
impl Room {
    /// The places that have a camera.
    pub fn places(&self) -> impl Iterator<Item = &Place> {
        self.told.iter().flat_map(|t| &t.places).filter(|p| p.device.is_some())
    }
}

pub fn enter(s: &mut App) {
    if s.motion.here { motion::leave(s); }
    if s.usage.here { usage::leave(s); }
    s.results.leave();
    s.cameras.here = true;
    look(s);
    s.look();
    crate::results::sync(s);
}
pub fn leave(s: &mut App) {
    s.cameras.beat.fetch_add(1, Ordering::Relaxed);
    (s.cameras.here, s.cameras.error) = (false, String::new());
    s.cameras.pictures.clear();
}
/// Whether there are cameras, without switching them on.
pub fn glance(s: &App) {
    s.away(|| api::get::<Told>("/api/cameras"), |s, told| if let Ok(told) = told { s.cameras.told = Some(told) });
}
fn wanted(s: &App) -> bool {
    s.cameras.here || s.results.record.live && s.tab != Tab::Data && recording::here(s)
}
/// Shows them for as long as somebody looks. The service switches them off when nobody asks any more.
pub fn look(s: &mut App) {
    let beat = s.cameras.beat.fetch_add(1, Ordering::Relaxed) + 1;
    follow(s, beat, 0);
    let Some(handle) = s.handle.clone() else { return };
    for place in ["left", "overhead", "right"] {
        let (handle, now) = (handle.clone(), s.cameras.beat.clone());
        std::thread::spawn(move || {
            let mut seen = 0;
            while now.load(Ordering::Relaxed) == beat {
                let Some((number, picture)) = picture(place, seen) else { seen = 0; std::thread::sleep(Duration::from_millis(200)); continue };
                seen = number;
                handle.update(move |s, _| if s.cameras.beat.load(Ordering::Relaxed) == beat { s.cameras.pictures.insert(place.into(), picture); });
            }
        });
    }
}
fn picture(place: &str, after: u64) -> Option<(u64, Pixels)> {
    let (number, bytes) = api::camera(place, after)?;
    let image = rune_jpeg::decode_rgba8(&bytes, Default::default()).ok()?;
    Some((number, Pixels::from_rgba(image.info.width as u32, image.info.height as u32, image.pixels)))
}
fn follow(s: &App, beat: u64, wait: u64) {
    s.away(move || { std::thread::sleep(Duration::from_millis(wait)); ask("watch", &json!({})) }, move |s, told| {
        if s.cameras.beat.load(Ordering::Relaxed) != beat { return; }
        if !wanted(s) { s.results.record.live = false; return leave(s); }
        if let Ok(told) = told { s.cameras.told = Some(told); }
        follow(s, beat, 500);
    });
}
fn ask(what: &str, body: &Value) -> Result<Told, String> {
    serde_json::from_value(api::post(&format!("/api/cameras/{what}"), body)?).map_err(|e| e.to_string())
}
fn tell(s: &mut App, what: String, body: Value) {
    s.cameras.error.clear();
    s.away(move || ask(&what, &body), |s, told| match told {
        Ok(told) => s.cameras.told = Some(told),
        Err(e) => s.cameras.error = e,
    });
}
/// Ends the recording and opens it.
fn stop(s: &mut App) {
    s.cameras.error.clear();
    s.away(|| api::post("/api/cameras/record", &json!({ "on": false })), |s, answer| match answer {
        Ok(answer) => s.show(&api::show(&answer["run"]), Some(Tab::Viewer)),
        Err(e) => s.cameras.error = e,
    });
}

/// What a camera sees now.
pub fn live(s: &App, place: &Place) -> El {
    let (on, whole) = (place.state == "live", || el().pin(Some(0.0), Some(0.0), Some(0.0), Some(0.0)).inert());
    el().w_full().h_full().role("image").label(format!("{}, live", place.name)).children(s.cameras.pictures.get(&place.id).map(|p| whole().pixels_fit(p, SurfaceFit::Fit).opacity(if on { 1.0 } else { 0.25 })))
        .children((!on).then(|| whole().center().child(if place.state == "lost" { text("Not connected").font(TextStyle::new(12.0, 600.0)).color(FAIL) } else { say("Starting", 12.0, INK_3) })))
}

/// Cameras of the same make are told apart by a number.
fn names(devices: &[Device]) -> Vec<String> {
    devices.iter().enumerate().map(|(i, d)| if devices.iter().filter(|o| o.name == d.name).count() > 1 { format!("{} {}", d.name, 1 + devices[..i].iter().filter(|o| o.name == d.name).count()) } else { d.name.clone() }).collect()
}
const NONE: &str = "No camera";
fn spot(s: &App, told: &Told, slot: usize, layer: &mut Vec<El>) -> El {
    let place = &told.places[slot];
    let (devices, on) = (told.devices.clone().unwrap_or_default(), place.device.is_some());
    let mut called = names(&devices);
    let now = place.device.as_ref().map(|id| devices.iter().position(|d| d.id == *id).map_or_else(|| place.camera.clone().unwrap_or_default(), |i| called[i].clone()));
    if on { called.push(NONE.into()); }
    let mut head = row().w_full().h(40.0).pl(12.0).pr(6.0).gap(4.0).center_y().child(text(place.name.clone()).font(TextStyle::new(13.0, 600.0)).color(INK).truncate().grow(1.0).min_w(0.0))
        .children((place.state == "live").then(|| mono(format!("{}/s", place.rate), 11.0, INK_4).px(4.0).help("Pictures a second")));
    let to = place.id.clone();
    head = head.child(if told.take.is_some() { say(now.unwrap_or_default(), 12.0, INK_3) } else {
        Select::new(format!("camera-{to}"), &called).label(format!("Camera for {}", place.name)).placeholder("Choose a camera").current(now.as_deref()).open_state(&s.cameras.menus[slot], move |s: &mut App| &mut s.cameras.menus[slot])
            .on_choose(move |s: &mut App, name, _| { let id = names(&devices).iter().position(|n| *n == name).map(|i| devices[i].id.clone()); tell(s, to.clone(), json!({ "device": id })); }).build(kit(), layer)
    });
    if on {
        let (turn, hold, rotate, fixed) = (place.id.clone(), place.id.clone(), (place.rotate + 90) % 360, place.fixed);
        head = head.child(icon_button(&REFRESH, "Turn the picture").on_press(move |s: &mut App| tell(s, turn.clone(), json!({ "rotate": rotate }))));
        let lock = icon_button(&LOCK, "Hold exposure and colour").a11y_selected(fixed).help("Holds exposure, gain and white balance where they are now, so that the pictures a policy learns from stay alike").fill(if fixed { SURFACE_3 } else { SURFACE_1 });
        head = head.child(if place.state == "live" { lock.on_press(move |s: &mut App| tell(s, hold.clone(), json!({ "fixed": !fixed }))) } else { lock.opacity(0.4) });
    }
    let view = if on { live(s, place) } else {
        let (above, words) = match place.id.as_str() { "left" => (false, "On the left wrist, looking along the fingers."), "right" => (false, "On the right wrist, looking along the fingers."), _ => (true, "On a stand above both arms, looking down at the work.") };
        col().w_full().h_full().center().gap(20.0).padding(16.0).children(above.then(|| motion::sketch(s, include_bytes!("../../ui/public/cameras/setup.svg"), 512.0, 223.0).role("image").label("Two robot arms at a table, a camera on each wrist and one on a stand between them that looks down")))
            .child(say(words, 12.0, INK_3))
    };
    col().key(place.id.clone()).w_full().h_full().clip_rounded(12.0).radius(12.0).fill(SURFACE_1).border(1.0, LINE).child(head)
        .child(el().w_full().grow(1.0).min_h(0.0).fill(GROUND).child(view).children(place.error.as_ref().map(|e| row().pin(Some(0.0), None, Some(0.0), Some(0.0)).px(12.0).py(6.0).fill(GROUND.alpha(0.8)).role("alert").child(say(e.clone(), 12.0, WARN).wrap()))))
}

pub fn page(s: &App, layer: &mut Vec<El>) -> El {
    let (told, take) = (s.cameras.told.as_ref(), s.cameras.told.as_ref().and_then(|t| t.take.as_ref()));
    let note = match told.and_then(|t| t.devices.as_ref()) {
        None => "Looking for cameras",
        Some(all) if all.is_empty() => "No camera found. Plug in a USB camera.",
        Some(_) if s.cameras.places().next().is_none() => "Three USB cameras, such as the Arducam of Flash ALOHA or a Logitech C922.",
        Some(_) => "",
    };
    let mut bar = row().w_full().h(48.0).px(16.0).gap(12.0).center_y().border_sides([0.0, 0.0, 1.0, 0.0], LINE).child(text("Cameras").font(TextStyle::new(14.0, 600.0)).color(INK))
        .child(if s.cameras.error.is_empty() { say(note, 12.0, INK_3) } else { say(s.cameras.error.clone(), 12.0, FAIL).role("alert") }.truncate().grow(1.0).min_w(0.0));
    if let Some(take) = take {
        bar = bar.children((take.missed > 0).then(|| say(format!("{} pictures missed", take.missed), 12.0, WARN)))
            .child(match take.seconds { Some(t) => mono(format!("{}:{:02}", t as u64 / 60, t as u64 % 60), 12.0, INK_2), None => say("Getting ready", 12.0, INK_2) });
    }
    let (words, ready) = (if take.is_some() { "Stop" } else { "Record" }, take.is_some() || s.cameras.places().any(|p| p.state == "live"));
    let button = row().key("record").h(32.0).px(14.0).gap(8.0).center().radius(8.0).role("button").label(words).fill(INK).child(el().size(10.0, 10.0).radius(if take.is_some() { 2.0 } else { 5.0 }).fill(FAIL)).child(text(words).font(TextStyle::new(12.0, 500.0)).color(GROUND));
    bar = bar.child(if !ready { button.opacity(0.4).disabled(true) } else if take.is_some() { button.hover_fill(INK_2).on_press(stop) } else { button.hover_fill(INK_2).on_press(|s: &mut App| tell(s, "record".into(), json!({ "on": true }))) });

    let mut body = row().w_full().grow(1.0).min_h(0.0).padding(8.0).gap(8.0);
    if let Some(told) = told {
        let mut at = |id: &str| told.places.iter().position(|p| p.id == id).map(|i| spot(s, told, i, layer));
        let half = |one: Option<El>| el().w_full().flex_basis(0.0).grow(1.0).min_h(0.0).children(one);
        body = body.child(el().h_full().flex_basis(0.0).grow(2.0).min_w(0.0).children(at("overhead"))).child(col().h_full().flex_basis(0.0).grow(1.0).min_w(0.0).gap(8.0).child(half(at("left"))).child(half(at("right"))));
    }
    col().w_full().h_full().child(bar).child(body)
}

/// For headless pictures.
#[cfg(debug_assertions)]
pub fn stand(s: &mut App) {
    // They need a moment to start.
    for _ in 0..40 {
        s.cameras.told = ask("watch", &json!({})).ok();
        if s.cameras.told.as_ref().is_some_and(|t| t.devices.is_some()) && s.cameras.places().all(|p| p.state != "starting") { break; }
        std::thread::sleep(Duration::from_millis(100));
    }
    s.cameras.pictures = ["left", "overhead", "right"].into_iter().filter_map(|p| Some((p.to_owned(), picture(p, 0)?.1))).collect();
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_the_service_says_is_read_and_equal_cameras_get_a_number() {
        let told: Told = serde_json::from_value(json!({ "on": true, "devices": [{ "id": "a", "name": "Arducam" }, { "id": "b", "name": "C922" }, { "id": "c", "name": "Arducam" }],
            "places": [{ "id": "left", "name": "Left wrist", "device": "a", "camera": "Arducam", "rotate": 90, "fixed": true, "error": null, "state": "live", "rate": 30 }, { "id": "right", "name": "Right wrist", "device": null, "camera": null, "rotate": 0, "fixed": false, "error": null, "state": "none", "rate": 0 }],
            "take": { "run": "x", "seconds": null, "missed": 0 } })).unwrap();
        assert_eq!(names(told.devices.as_ref().unwrap()), ["Arducam 1", "C922", "Arducam 2"]);
        assert!(told.take.as_ref().is_some_and(|t| t.seconds.is_none()));
        let room = Room { told: Some(told), ..Room::default() };
        assert_eq!(room.places().map(|p| p.id.as_str()).collect::<Vec<_>>(), ["left"]);
    }

    /// `OPENVERTICAL_URL` names a service with three cameras (backend/tests/fake_cameras.py).
    #[test]
    #[ignore = "needs a service with cameras"]
    fn three_cameras_keep_their_pace() {
        let watch = || ask("watch", &json!({})).unwrap();
        while watch().places.iter().any(|p| p.state != "live") { std::thread::sleep(Duration::from_millis(200)); }
        let count = |place: &'static str| std::thread::spawn(move || { let (from, mut seen, mut n) = (std::time::Instant::now(), 0, 0); while from.elapsed().as_secs() < 4 { if let Some((number, _)) = picture(place, seen) { (seen, n) = (number, n + 1); } } n as f32 / 4.0 });
        let rates = ["left", "overhead", "right"].map(count).map(|t| t.join().unwrap());
        println!("{rates:?} pictures a second");
        assert!(rates.iter().all(|r| *r > 25.0));
    }
}
