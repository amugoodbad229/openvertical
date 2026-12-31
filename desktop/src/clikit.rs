//! OpenVertical x cli-kit animations: 44x8 dot-matrix physics toys, character-inspired vector progress bars,
//! and live spinners for the one-by-one Toolbox showcase.
//!
//! Inspired by Ben Gordon's (@benjix) MIT-licensed `cli-kit` (see backend/CLI-KIT-LICENSE.txt),
//! re-crafted on Rune's vector canvas so every dot and bar renders crisply at 60 fps on every OS
//! regardless of font glyph coverage.

use std::f32::consts::{PI, TAU};

use rune::{Color, El, LineCap, Shape};

use crate::bots;
use crate::look::*;

/// Which physics/engineering animation belongs to each tool id.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Toy {
    Grains,    // string: MPM granular fountain & splashing wave
    Vortex,    // openfoam: Karman vortex street behind cylinder
    GpuWave,   // foamwin: parallel GPU wavefront over body
    Eddies,    // ovair: 3D LBM swinging wake eddies
    GpuStress, // ovfem: GPU structural FEA stress & thermal wave
    MagField,  // ovem: GPU real current-carrying wire coil & magnetic flux loops
    Shock,     // su2: supersonic airfoil + oblique Mach shock cone
    Spectral,  // pyfr: high-order spectral slinky wave
    Beam,      // calculix: cantilever beam modal bending
    CadCube,   // agentcad: rotating 3D wireframe B-rep cube
    Caliper,   // runout: clearance tolerance bounce gauge
    Mesh,      // mechanics: adaptive FEA mesh subdivision
    Circuit,   // kelvin: PCB trace pulses & vias
    TouchPad,  // opentac: tactile force-pad indentation ripple
    Cradle,    // solvers: coupled Newton's cradle / rotors
    Walker,    // motion: articulated humanoid robot gait
    Raytrace,  // bob: studio GPU path-tracing rays & specular sphere
}

/// Which cli-kit progress bar style pairs with each tool.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum BarStyle {
    Water,
    Bricks,
    Snake,
    Train,
    Domino,
    Zip,
    Lights,
    Fuse,
    Pacman,
    Pong,
    Decode,
    Disco,
    Battery,
    Popcorn,
}

#[derive(Clone, Copy)]
pub struct Theme {
    pub toy: Toy,
    pub bar: BarStyle,
    pub tag: &'static str,
    pub accent: Color,
}

pub fn theme_for(id: &str) -> Theme {
    match id {
        "string" => Theme { toy: Toy::Grains, bar: BarStyle::Popcorn, tag: "MPM grains & liquid", accent: SIMULATE },
        "openfoam" => Theme { toy: Toy::Vortex, bar: BarStyle::Water, tag: "CFD wake & heat", accent: DESIGN },
        "foamwin" => Theme { toy: Toy::GpuWave, bar: BarStyle::Disco, tag: "CUDA AMG GPU RANS", accent: PASS },
        "ovair" => Theme { toy: Toy::Eddies, bar: BarStyle::Snake, tag: "Vulkan/Metal D3Q27 LBM", accent: COPPER },
        "ovfem" => Theme { toy: Toy::GpuStress, bar: BarStyle::Decode, tag: "GPU FEA & 3D thermal", accent: VERIFY },
        "ovem" => Theme { toy: Toy::MagField, bar: BarStyle::Lights, tag: "Wires, coils and waves", accent: DESIGN },
        "ngsolve" => Theme { toy: Toy::MagField, bar: BarStyle::Lights, tag: "Magnets, iron and pull", accent: DESIGN },
        "su2" => Theme { toy: Toy::Shock, bar: BarStyle::Fuse, tag: "Mach shocks & wings", accent: WARN },
        "pyfr" => Theme { toy: Toy::Spectral, bar: BarStyle::Disco, tag: "High-order GPU flux", accent: AUDIT },
        "calculix" => Theme { toy: Toy::Beam, bar: BarStyle::Bricks, tag: "Nonlinear FEA stress", accent: COPPER },
        "agentcad" => Theme { toy: Toy::CadCube, bar: BarStyle::Zip, tag: "Parametric B-rep", accent: DESIGN },
        "runout" => Theme { toy: Toy::Caliper, bar: BarStyle::Pong, tag: "Swept clearance check", accent: PASS },
        "mechanics" => Theme { toy: Toy::Mesh, bar: BarStyle::Decode, tag: "GD&T & mesh GCI", accent: VERIFY },
        "kelvin" => Theme { toy: Toy::Circuit, bar: BarStyle::Lights, tag: "Schematic, PCB & DRC", accent: WARN },
        "opentac" => Theme { toy: Toy::TouchPad, bar: BarStyle::Domino, tag: "Elastomer force field", accent: AUDIT },
        "solvers" => Theme { toy: Toy::Cradle, bar: BarStyle::Battery, tag: "Multi-physics core", accent: DESIGN },
        "motion" => Theme { toy: Toy::Walker, bar: BarStyle::Train, tag: "Physics robot gait", accent: SIMULATE },
        "bob" => Theme { toy: Toy::Raytrace, bar: BarStyle::Disco, tag: "GPU path-traced CAD & PCB", accent: WARN },
        "infill" => Theme { toy: Toy::Mesh, bar: BarStyle::Bricks, tag: "Loads to infill density", accent: PASS },
        "sprue" => Theme { toy: Toy::CadCube, bar: BarStyle::Bricks, tag: "3D print, CNC & laser", accent: PASS },
        _ => Theme { toy: Toy::Cradle, bar: BarStyle::Pacman, tag: "Engineering tool", accent: COPPER },
    }
}

/// 44x8 dot-matrix canvas (identical logical resolution to cli-kit's 22x2 braille strips).
const COLS: usize = 44;
const ROWS: usize = 8;

#[derive(Clone, Copy, PartialEq, Eq)]
enum Dot {
    Off,
    Dim,
    Bright,
    Accent,
    Hot,
}

struct Strip {
    cells: [Dot; COLS * ROWS],
}

impl Strip {
    fn new() -> Self {
        Self { cells: [Dot::Off; COLS * ROWS] }
    }
    fn set(&mut self, x: f32, y: f32, dot: Dot) {
        let (ix, iy) = ((x + 0.5).floor() as isize, (y + 0.5).floor() as isize);
        if (0..COLS as isize).contains(&ix) && (0..ROWS as isize).contains(&iy) {
            let idx = iy as usize * COLS + ix as usize;
            // Brighter/accent dots override dimmer dots.
            if (dot as u8) >= (self.cells[idx] as u8) {
                self.cells[idx] = dot;
            }
        }
    }
    fn line(&mut self, x0: f32, y0: f32, x1: f32, y1: f32, dot: Dot) {
        let steps = (x1 - x0).abs().max((y1 - y0).abs()).ceil().max(1.0) as i32;
        for i in 0..=steps {
            let k = i as f32 / steps as f32;
            self.set(x0 + (x1 - x0) * k, y0 + (y1 - y0) * k, dot);
        }
    }
    fn disc(&mut self, cx: f32, cy: f32, r: f32, dot: Dot) {
        let (x0, x1) = ((cx - r).floor() as i32, (cx + r).ceil() as i32);
        let (y0, y1) = ((cy - r).floor() as i32, (cy + r).ceil() as i32);
        for y in y0..=y1 {
            for x in x0..=x1 {
                let (dx, dy) = (x as f32 - cx, y as f32 - cy);
                if dx * dx + dy * dy <= r * r + 0.25 {
                    self.set(x as f32, y as f32, dot);
                }
            }
        }
    }
}

fn hash01(a: f32, b: f32) -> f32 {
    let s = (a * 127.1 + b * 311.7).sin() * 43_758.547;
    s - s.floor()
}

fn draw_toy(s: &mut Strip, toy: Toy, t: f32, p: f32) {
    match toy {
        Toy::Grains => {
            // Splashing floor wave + parabolic MPM granular particles bouncing off the bed.
            for x in 0..COLS {
                let xf = x as f32;
                let h = 5.9 + 0.9 * (xf * 0.28 - t * 4.2).sin() + 0.45 * (xf * 0.55 + t * 2.6).cos();
                for y in (h.round() as i32).clamp(0, 7)..8 {
                    s.set(xf, y as f32, if y == h.round() as i32 { Dot::Accent } else { Dot::Dim });
                }
            }
            for i in 0..14 {
                let phase = (t * (0.85 + 0.08 * (i % 4) as f32) + hash01(i as f32, 3.0)).fract();
                let x = 4.0 + hash01(i as f32, 7.0) * 34.0 + (phase - 0.5) * 9.0;
                let y = 5.6 - 5.2 * (4.0 * phase * (1.0 - phase));
                s.set(x, y, if phase < 0.5 { Dot::Bright } else { Dot::Hot });
            }
        }
        Toy::Vortex => {
            // Cylinder at x=8 shedding a Karman vortex street downstream.
            s.disc(8.0, 3.5, 1.9, Dot::Bright);
            for lane in 0..4 {
                let y0 = 1.0 + lane as f32 * 2.0;
                for x in 0..8 {
                    let phase = ((x as f32 - t * 14.0).rem_euclid(5.0)) < 2.5;
                    if phase { s.set(x as f32, y0, Dot::Dim); }
                }
            }
            for x in 11..COLS {
                let dx = (x - 11) as f32;
                let amp = (dx * 0.14).min(2.6);
                let y = 3.5 + amp * (dx * 0.48 - t * 6.5).sin();
                s.set(x as f32, y, Dot::Accent);
                s.set(x as f32, (7.0 - y).clamp(0.0, 7.0), Dot::Dim);
            }
            // Swirling vortex cores traveling downstream
            for k in 0..4 {
                let cx = 12.0 + ((t * 11.0 + k as f32 * 8.5) % 33.0);
                let sign = if k % 2 == 0 { 1.0 } else { -1.0 };
                let cy = 3.5 + sign * 1.7 * (1.0 - (cx - 12.0) / 55.0);
                let a = t * 8.0 * sign + k as f32;
                s.set(cx, cy, Dot::Hot);
                s.set(cx + a.cos() * 1.3, cy + a.sin() * 1.1, Dot::Bright);
                s.set(cx - a.cos() * 1.3, cy - a.sin() * 1.1, Dot::Accent);
            }
        }
        Toy::GpuWave => {
            // Parallel GPU wavefront sweeping streamlines & CUDA core tiles.
            let front = (t * 16.0) % (COLS as f32 + 12.0) - 6.0;
            for x in 0..COLS {
                let xf = x as f32;
                let dist = (xf - front).abs();
                for row in 0..4 {
                    let y = 0.7 + row as f32 * 2.0 + 0.55 * (xf * 0.35 - t * 5.0 + row as f32 * 0.8).sin();
                    let dot = if dist < 1.8 { Dot::Hot } else if dist < 5.0 { Dot::Accent } else if (x + row) % 3 == 0 { Dot::Dim } else { Dot::Off };
                    if dot != Dot::Off { s.set(xf, y, dot); }
                }
            }
            // Streamlined car/body silhouette near x=13..21
            s.line(13.0, 5.0, 21.0, 5.0, Dot::Bright);
            s.line(14.0, 3.0, 19.0, 3.0, Dot::Bright);
            s.line(13.0, 5.0, 14.0, 3.0, Dot::Bright);
            s.line(19.0, 3.0, 21.0, 4.0, Dot::Bright);
            s.line(21.0, 4.0, 21.0, 5.0, Dot::Bright);
        }
        Toy::Eddies => {
            // Square bluff column + swinging unsteady lift eddies (ovair LBM).
            for y in 2..=5 {
                for x in 7..=10 {
                    s.set(x as f32, y as f32, Dot::Bright);
                }
            }
            for k in 0..6 {
                let age = (t * 1.4 + k as f32 * 0.17).fract();
                let cx = 12.0 + age * 31.0;
                let side = if k % 2 == 0 { 1.0 } else { -1.0 };
                let cy = 3.5 + side * (0.8 + 1.8 * age) * (age * 4.5 - t * 3.0).cos().abs().max(0.4);
                let r = 1.0 + 1.3 * age;
                for i in 0..6 {
                    let ang = i as f32 * TAU / 6.0 + t * 7.0 * side;
                    s.set(cx + r * ang.cos(), cy + r * 0.75 * ang.sin(), if age < 0.45 { Dot::Accent } else { Dot::Dim });
                }
                s.set(cx, cy, Dot::Hot);
            }
        }
        Toy::GpuStress => {
            // GPU structural FEA bending lattice + thermal heat pulse sweeping from hot end to cold end (ovfem).
            let bend = 1.6 * (t * 3.8).sin();
            let front = 4.0 + ((t * 14.0) % 36.0);
            for x in 4..40 {
                let u = (x - 4) as f32 / 35.0;
                let dy = bend * (u * u);
                let dist = (x as f32 - front).abs();
                let dot = if dist < 2.2 { Dot::Hot } else if (x as f32) < front { Dot::Accent } else { Dot::Bright };
                s.set(x as f32, (2.0 + dy).clamp(0.0, 7.0), dot);
                s.set(x as f32, (5.0 + dy).clamp(0.0, 7.0), if (x % 3) == 0 { Dot::Bright } else { Dot::Dim });
                if (x - 4) % 5 == 0 {
                    s.line(x as f32, (2.0 + dy).clamp(0.0, 7.0), x as f32, (5.0 + dy).clamp(0.0, 7.0), Dot::Dim);
                }
            }
            for y in 1..=6 { s.set(3.0, y as f32, Dot::Bright); }
        }
        Toy::MagField => {
            // Real 3D copper solenoid coil at center + pulsing dipolar magnetic flux loops & EM wave (ovem).
            for turn in 0..5 {
                let cx = 17.0 + turn as f32 * 2.5;
                s.line(cx, 2.0, cx, 5.0, Dot::Bright);
                s.set(cx, 2.0, Dot::Hot);
                s.set(cx, 5.0, Dot::Accent);
            }
            // Sweeping closed dipolar B-field arcs above and below the coil
            for loop_i in 0..2 {
                let rx = 9.0 + loop_i as f32 * 6.0;
                let ry = 2.2 + loop_i as f32 * 1.1;
                for k in 0..16 {
                    let ang = k as f32 * TAU / 16.0 + t * 2.8 * if loop_i == 0 { 1.0 } else { -1.0 };
                    let px = 22.0 + rx * ang.cos();
                    let py = 3.5 + ry * ang.sin();
                    let hot = ((k as f32 - t * 9.0).rem_euclid(8.0)) < 1.8;
                    s.set(px, py, if hot { Dot::Hot } else if loop_i == 0 { Dot::Accent } else { Dot::Dim });
                }
            }
        }
        Toy::Shock => {
            // Supersonic airfoil wedge + oblique Mach shock cone & pulsing shock front.
            let nose_x = 13.0;
            let nose_y = 3.5;
            // Incoming supersonic streaks
            for k in 0..6 {
                let x = (t * 26.0 + k as f32 * 3.7) % nose_x;
                let y = 0.8 + (k as f32 * 1.25) % 6.5;
                s.set(x, y, Dot::Dim);
                s.set(x + 1.0, y, Dot::Dim);
            }
            // Oblique Mach cone rays
            let cone = 0.24 + 0.03 * (t * 5.0).sin();
            for step in 0..28 {
                let dx = step as f32;
                let pulse = ((dx - t * 18.0).rem_euclid(7.0)) < 2.2;
                let dot = if step < 3 { Dot::Hot } else if pulse { Dot::Bright } else { Dot::Accent };
                s.set(nose_x + dx, nose_y - dx * cone, dot);
                s.set(nose_x + dx, nose_y + dx * cone, dot);
            }
            // Diamond airfoil inside the shock cone
            s.line(nose_x + 1.0, nose_y, nose_x + 8.0, nose_y - 1.5, Dot::Bright);
            s.line(nose_x + 1.0, nose_y, nose_x + 8.0, nose_y + 1.5, Dot::Bright);
            s.line(nose_x + 8.0, nose_y - 1.5, nose_x + 15.0, nose_y, Dot::Bright);
            s.line(nose_x + 8.0, nose_y + 1.5, nose_x + 15.0, nose_y, Dot::Bright);
        }
        Toy::Spectral => {
            // cli-kit slinky coil + high-order spectral traveling wave (PyFR).
            for i in 0..140 {
                let u = i as f32 / 139.0;
                let x = 1.5 + u * 40.5 + 2.3 * (TAU * (u * 2.4 - t * 1.1)).sin() * (PI * u).sin();
                let y = 3.5 + 3.1 * (TAU * 8.5 * u).sin();
                let crest = (TAU * (u * 2.4 - t * 1.1)).cos() > 0.45;
                s.set(x, y, if crest { Dot::Accent } else { Dot::Bright });
            }
        }
        Toy::Beam => {
            // Clamped cantilever beam oscillating in bending mode with root stress glow.
            for y in 0..ROWS {
                s.set(3.0, y as f32, Dot::Dim);
                s.set(4.0, y as f32, Dot::Bright);
            }
            let amp = 2.6 * (t * 4.6).sin();
            for x in 5..39 {
                let u = (x - 5) as f32 / 33.0;
                let defl = amp * (1.5 * u * u - 0.5 * u * u * u);
                let y = 3.5 + defl;
                let dot = if u < 0.22 && amp.abs() > 1.2 { Dot::Hot } else if u > 0.75 { Dot::Accent } else { Dot::Bright };
                s.set(x as f32, y, dot);
                s.set(x as f32, y + 1.0, if u < 0.25 { Dot::Accent } else { Dot::Dim });
            }
            // Tip load arrow
            let tip_y = 3.5 + amp;
            s.line(38.0, (tip_y - 2.5).clamp(0.0, 7.0), 38.0, tip_y, Dot::Hot);
        }
        Toy::CadCube => {
            // 3D wireframe cube rotating smoothly in isometric projection (AgentCAD).
            let (ay, ax) = (t * 1.5, 0.52 + 0.22 * (t * 0.9).sin());
            let (sy, cy) = ay.sin_cos();
            let (sx, cx) = ax.sin_cos();
            let corners = [
                [-1.0, -1.0, -1.0], [1.0, -1.0, -1.0], [1.0, 1.0, -1.0], [-1.0, 1.0, -1.0],
                [-1.0, -1.0,  1.0], [1.0, -1.0,  1.0], [1.0, 1.0,  1.0], [-1.0, 1.0,  1.0],
            ];
            let proj: Vec<[f32; 3]> = corners.iter().map(|&[x, y, z]| {
                let (rx, rz) = (x * cy - z * sy, x * sy + z * cy);
                let (ry, rz2) = (y * cx - rz * sx, y * sx + rz * cx);
                [21.5 + rx * 6.2, 3.5 + ry * 2.4, rz2]
            }).collect();
            let edges = [(0,1),(1,2),(2,3),(3,0),(4,5),(5,6),(6,7),(7,4),(0,4),(1,5),(2,6),(3,7)];
            for &(a, b) in &edges {
                let front = proj[a][2] + proj[b][2] > 0.0;
                s.line(proj[a][0], proj[a][1], proj[b][0], proj[b][1], if front { Dot::Bright } else { Dot::Dim });
            }
            for pt in &proj {
                if pt[2] > 0.2 { s.set(pt[0], pt[1], Dot::Accent); }
            }
            // Orbiting dimension rails on sides
            let scan = (t * 12.0).sin() * 2.5 + 3.5;
            s.line(5.0, 1.0, 5.0, 6.0, Dot::Dim);
            s.set(5.0, scan, Dot::Accent);
            s.line(38.0, 1.0, 38.0, 6.0, Dot::Dim);
            s.set(38.0, 7.0 - scan, Dot::Accent);
        }
        Toy::Caliper => {
            // Clearance pong / mating walls probing gap tolerance (Runout).
            let wall_l = 8.0 + 3.0 * (t * 1.4).sin().abs();
            let wall_r = 35.0 - 3.0 * (t * 1.4).sin().abs();
            for y in 0..ROWS {
                s.set(wall_l, y as f32, Dot::Bright);
                s.set(wall_r, y as f32, Dot::Bright);
                s.set(wall_l - 1.0, y as f32, Dot::Dim);
                s.set(wall_r + 1.0, y as f32, Dot::Dim);
            }
            let span = (wall_r - wall_l - 3.0).max(2.0);
            let q = (t * 18.0) % (2.0 * span);
            let bx = wall_l + 1.5 + if q < span { q } else { 2.0 * span - q };
            let by = 3.5 + 2.2 * (t * 5.2).sin();
            s.line(wall_l + 1.0, 3.5, wall_r - 1.0, 3.5, Dot::Dim);
            s.disc(bx, by, 1.0, Dot::Accent);
            s.set(bx, by, Dot::Hot);
        }
        Toy::Mesh => {
            // Coarse-to-fine adaptive mesh refinement + GCI convergence ticks (BaratiLab).
            let level = ((t * 0.9) % 3.0) as i32;
            let step = match level { 0 => 8, 1 => 4, _ => 2 };
            for x in (2..42).step_by(step) {
                s.line(x as f32, 0.0, x as f32, 7.0, Dot::Dim);
            }
            for y in (0..8).step_by(if level >= 2 { 2 } else { 4 }) {
                s.line(2.0, y as f32, 41.0, y as f32, Dot::Dim);
            }
            // Sweeping refinement focus box
            let fx = 8.0 + 24.0 * (0.5 + 0.5 * (t * 1.8).sin());
            s.line(fx - 5.0, 1.0, fx + 5.0, 1.0, Dot::Accent);
            s.line(fx - 5.0, 6.0, fx + 5.0, 6.0, Dot::Accent);
            s.line(fx - 5.0, 1.0, fx - 5.0, 6.0, Dot::Accent);
            s.line(fx + 5.0, 1.0, fx + 5.0, 6.0, Dot::Accent);
            for dx in (-4..=4).step_by(2) {
                s.set(fx + dx as f32, 3.5, Dot::Bright);
            }
        }
        Toy::Circuit => {
            // PCB traces with racing signal pulses & via pads (Kelvin).
            let tracks = [(1.0, 0.0), (3.0, 1.3), (6.0, 2.7)];
            for &(y, off) in &tracks {
                s.line(2.0, y, 41.0, y, Dot::Dim);
                for via in [10.0, 22.0, 34.0] {
                    s.set(via, y, Dot::Bright);
                }
                let px = 2.0 + ((t * 20.0 + off * 9.0) % 40.0);
                s.set(px, y, Dot::Hot);
                s.set(px - 1.0, y, Dot::Accent);
                s.set(px - 2.0, y, Dot::Accent);
            }
            s.line(10.0, 1.0, 10.0, 3.0, Dot::Dim);
            s.line(22.0, 3.0, 22.0, 6.0, Dot::Dim);
            s.line(34.0, 1.0, 34.0, 6.0, Dot::Dim);
        }
        Toy::TouchPad => {
            // Elastomer surface dimpling under oscillating touch force + pressure ripples (OpenTac).
            let press = 0.5 + 0.5 * (t * 3.4).sin();
            let cx = 21.5 + 7.0 * (t * 0.9).sin();
            let depth = 3.2 * press;
            for x in 1..43 {
                let dx = x as f32 - cx;
                let sag = depth * (-dx * dx / 36.0).exp();
                let y = 3.0 + sag;
                let dot = if dx.abs() < 4.5 && press > 0.55 { Dot::Hot } else if dx.abs() < 9.0 { Dot::Accent } else { Dot::Bright };
                s.set(x as f32, y, dot);
                s.set(x as f32, 7.0, Dot::Dim);
            }
            // Finger/indenter tip above center
            s.disc(cx, (1.0 + depth * 0.55).min(4.2), 1.1, Dot::Bright);
        }
        Toy::Cradle => {
            // cli-kit jinglebells / Newton's cradle: 5 coupled pendulums swinging!
            let th = 0.72 * (t * TAU / 1.35).sin();
            s.line(9.0, 0.0, 34.0, 0.0, Dot::Dim);
            for (i, x) in [13.5, 17.5, 21.5, 25.5, 29.5].into_iter().enumerate() {
                let a = if (i == 0 && th < 0.0) || (i == 4 && th > 0.0) { th } else { 0.0 };
                let (bx, by) = (x + 5.6 * a.sin(), 5.6 * a.cos());
                s.line(x, 1.0, bx, (by - 1.5).max(1.0), Dot::Dim);
                s.disc(bx, by, 1.35, if a.abs() > 0.12 { Dot::Accent } else { Dot::Bright });
            }
        }
        Toy::Walker => {
            // Articulated humanoid stick-robot walking across the floor (MimicDuo).
            s.line(0.0, 7.0, 43.0, 7.0, Dot::Dim);
            let x = 4.0 + ((t * 10.0) % 36.0);
            let stride = (t * 8.5).sin();
            let bob = 0.45 * stride.abs();
            // Head & torso
            s.set(x, 1.0 - bob, Dot::Hot);
            s.line(x, 2.0 - bob, x, 4.4 - bob, Dot::Bright);
            // Swinging arms
            s.line(x, 2.5 - bob, x + 2.2 * stride, 4.0 - bob, Dot::Accent);
            s.line(x, 2.5 - bob, x - 2.2 * stride, 4.0 - bob, Dot::Dim);
            // Striding legs
            s.line(x, 4.4 - bob, x + 2.4 * stride, 6.7, Dot::Bright);
            s.line(x, 4.4 - bob, x - 2.4 * stride, 6.7, Dot::Accent);
            // Footprint trail behind
            for k in 1..4 {
                let fx = x - k as f32 * 4.5;
                if fx >= 1.0 { s.set(fx, 7.0, Dot::Accent); }
            }
            let _ = p;
        }
        Toy::Raytrace => {
            // Full-width studio GPU path-tracer: studio softbox left, rotating faceted 3D CAD gem center, bouncing rays right!
            s.line(2.0, 7.0, 41.0, 7.0, Dot::Dim);    // full studio cyclorama sweep floor
            s.line(12.0, 0.0, 31.0, 0.0, Dot::Bright); // overhead studio softbox
            // Studio key lamp emitter on far left (x=2..5)
            s.disc(4.0, 2.0, 1.3, Dot::Hot);
            s.line(2.0, 4.0, 5.0, 6.0, Dot::Dim);
            // Rotating 3D faceted CAD prism centered symmetrically at x=21.5
            let cx = 21.5;
            let cy = 3.7;
            let spin = t * 1.6;
            let w = 4.6 + 1.0 * spin.cos();
            let top = [cx, cy - 2.4];
            let bot = [cx, cy + 2.4];
            let lft = [cx - w, cy];
            let rgt = [cx + w, cy];
            let mid = [cx + 2.4 * spin.sin(), cy];
            for &(a, b) in &[(top, lft), (top, rgt), (bot, lft), (bot, rgt), (lft, rgt), (top, mid), (bot, mid)] {
                s.line(a[0], a[1], b[0], b[1], Dot::Bright);
            }
            s.set(mid[0], cy - 0.8, Dot::Hot);
            // Sweeping golden path-traced rays: lamp -> center gem -> bounced caustics fanning across right half (x=27..41)
            for k in 0..3 {
                let ph = (t * 1.7 + k as f32 * 0.33).fract();
                let hy = cy - 1.5 + k as f32 * 1.5;
                let hx = cx - w + 0.5;
                s.line(5.0, 2.0, hx, hy, Dot::Dim);
                let px = 5.0 + (hx - 5.0) * (ph * 2.0).min(1.0);
                let py = 2.0 + (hy - 2.0) * (ph * 2.0).min(1.0);
                s.set(px, py, Dot::Accent);
                s.set(px + 1.0, py, Dot::Hot);
                let (tx, ty) = match k { 0 => (40.0, 1.0), 1 => (41.0, 3.8), _ => (39.0, 6.4) };
                s.line(cx + w, hy, tx, ty, Dot::Dim);
                let b = ((ph - 0.35).rem_euclid(1.0)).min(1.0);
                let bx = cx + w + (tx - cx - w) * b;
                let by = hy + (ty - hy) * b;
                s.set(bx, by, Dot::Accent);
                s.set((bx + 1.0).min(42.0), by, Dot::Hot);
                s.set(tx, ty, Dot::Bright);
            }
            let _ = p;
        }
    }
}

/// Renders the live 44x8 dot-matrix cli-kit physics animation on a native Rune vector canvas.
pub fn toy_canvas(id: &str, width: f32, height: f32, active: bool, progress: f32) -> El {
    let theme = theme_for(id);
    bots::moving(width, height, move |mut shape, t| {
        let mut strip = Strip::new();
        draw_toy(&mut strip, theme.toy, t, progress);
        let dx = width / COLS as f32;
        let dy = height / ROWS as f32;
        let r_on = (dx.min(dy) * 0.36).clamp(1.1, 2.4);
        let r_off = (r_on * 0.55).clamp(0.7, 1.25);
        let accent = if active { COPPER } else { theme.accent };
        for row in 0..ROWS {
            for col in 0..COLS {
                let cx = (col as f32 + 0.5) * dx;
                let cy = (row as f32 + 0.5) * dy;
                let (r, color) = match strip.cells[row * COLS + col] {
                    Dot::Off => (r_off, LINE.alpha(0.32)),
                    Dot::Dim => (r_on * 0.78, INK_3.alpha(0.65)),
                    Dot::Bright => (r_on, INK),
                    Dot::Accent => (r_on * 1.05, accent),
                    Dot::Hot => (r_on * 1.18, if active { WARN } else { PASS.mix(INK, 0.25) }),
                };
                shape = circle(shape, cx, cy, r, color);
            }
        }
        shape
    })
}

/// Renders a live cli-kit-inspired vector progress bar (14 distinct cli-kit bar personalities, 0 font glitches!).
pub fn bar_canvas(id: &str, width: f32, height: f32, state: &str, known_part: Option<f32>) -> El {
    let theme = theme_for(id);
    let working = state == "working";
    let ready = state == "ready";
    let failed = state == "failed";
    bots::moving(width, height, move |mut shape, t| {
        let cells = 28usize;
        let cw = width / cells as f32;
        // Real download fraction when known; 100% full glowing bar when ready/verified so it never contradicts "Ready".
        let p = match (working, known_part, ready) {
            (true, Some(k), _) => k.clamp(0.0, 1.0),
            (true, None, _) => ((t * 0.42).fract() / 0.85).min(1.0),
            (false, _, true) => 1.0,
            _ => 0.0,
        };
        let fill_color = if failed { WARN } else if working { COPPER } else if ready { PASS.mix(theme.accent, 0.35) } else { INK_4 };
        let dim_color = SURFACE_3;
        let head = p * cells as f32;

        match theme.bar {
            BarStyle::Water | BarStyle::Disco => {
                for i in 0..cells {
                    let frac = i as f32 / cells as f32;
                    let on = (i as f32) < head;
                    let wave = if matches!(theme.bar, BarStyle::Water) {
                        0.35 + 0.65 * (0.5 + 0.5 * (i as f32 * 0.55 - t * 5.0).sin())
                    } else {
                        0.25 + 0.75 * (0.5 + 0.5 * (t * 6.5 + i as f32 * 1.6).sin())
                    };
                    let bh = if on { (height * (0.28 + 0.72 * wave)).max(2.0) } else { 2.0 };
                    let x = i as f32 * cw + 1.0;
                    shape = rect(shape, x, height - bh, (cw - 2.0).max(1.5), bh, if on { fill_color.mix(INK, (1.0 - frac) * 0.15) } else { dim_color });
                }
            }
            BarStyle::Bricks => {
                let blocks = cells / 2;
                let q = p * blocks as f32;
                let locked = (q.floor() as usize).min(blocks);
                let rem = q - locked as f32;
                let bw = cw * 2.0 - 2.5;
                for k in 0..blocks {
                    let x = k as f32 * cw * 2.0 + 1.0;
                    if k < locked {
                        shape = rect(shape, x, 2.0, bw, height - 4.0, fill_color);
                    } else {
                        shape = rect(shape, x, height - 3.0, bw, 2.0, dim_color);
                    }
                }
                if locked < blocks {
                    let start = (blocks - 1) as f32 * cw * 2.0 + 1.0;
                    let target = locked as f32 * cw * 2.0 + 1.0;
                    let slide = start + (target - start) * (rem * 1.25).min(1.0).powi(2);
                    shape = rect(shape, slide, 2.0, bw, height - 4.0, INK);
                }
            }
            BarStyle::Snake | BarStyle::Train => {
                let x_head = (p * (cells - 1) as f32).floor() as usize;
                for i in 0..cells {
                    let cx = (i as f32 + 0.5) * cw;
                    if i < x_head {
                        let y = if matches!(theme.bar, BarStyle::Snake) {
                            height * 0.5 + 2.4 * ((i as f32 + t * 8.0) * 0.9).sin()
                        } else {
                            height * 0.5
                        };
                        shape = rect(shape, i as f32 * cw + 1.0, y - 2.0, (cw - 1.5).max(1.5), 4.0, fill_color);
                    } else if i == x_head {
                        shape = circle(shape, cx, height * 0.5, 3.2, INK);
                    } else if i % 2 == 1 {
                        shape = circle(shape, cx, height * 0.5, 1.3, dim_color);
                    }
                }
            }
            BarStyle::Domino => {
                let x = p * (cells as f32 + 2.0);
                for i in 0..cells {
                    let cx = (i as f32 + 0.5) * cw;
                    let d = x - i as f32;
                    if d >= 2.0 {
                        shape = rect(shape, i as f32 * cw + 1.0, height - 3.5, (cw - 1.5).max(1.5), 2.5, fill_color);
                    } else if d > 0.0 {
                        let tilt = (d / 2.0) * 1.2;
                        shape = shape.stroke_with(
                            vec![[cx, height - 1.5], [cx + tilt * 5.0, 2.0 + tilt * 4.0]],
                            false, 2.0, LineCap::Round, INK,
                        );
                    } else {
                        shape = rect(shape, cx - 1.0, 2.0, 2.0, height - 3.5, dim_color);
                    }
                }
            }
            BarStyle::Lights => {
                let lamps = cells / 2;
                let on = (p * lamps as f32).floor() as usize;
                shape = rect(shape, 4.0, height * 0.5 - 0.6, width - 8.0, 1.2, dim_color);
                for i in 0..lamps {
                    let cx = (i as f32 + 0.5) * (width / lamps as f32);
                    let blink = p >= 0.99 && ((i + (t * 8.0) as usize) % 3 == 0);
                    let col = if i < on { if blink { INK } else { fill_color } } else { SURFACE_3 };
                    shape = circle(shape, cx, height * 0.5, if i < on { 3.0 } else { 2.0 }, col);
                }
            }
            BarStyle::Fuse => {
                let x = (p * (width - 10.0)) + 4.0;
                shape = rect(shape, x, height * 0.5 - 0.8, (width - 6.0 - x).max(0.0), 1.6, dim_color);
                shape = rect(shape, 4.0, height * 0.5 - 1.2, (x - 4.0).max(0.0), 2.4, fill_color);
                let r = 2.6 + 1.2 * (t * 24.0).sin().abs();
                shape = circle(shape, x, height * 0.5, r, WARN);
                shape = circle(shape, x, height * 0.5, 1.5, INK);
            }
            BarStyle::Pacman => {
                let px = 4.0 + p * (width - 12.0);
                for i in 0..cells {
                    let cx = (i as f32 + 0.5) * cw;
                    if cx < px - 3.0 {
                        shape = rect(shape, cx - 1.5, height * 0.5 - 0.6, 3.0, 1.2, fill_color.alpha(0.45));
                    } else if cx > px + 4.0 && i % 2 == 0 {
                        shape = circle(shape, cx, height * 0.5, 1.6, INK_3);
                    }
                }
                let chomp = 0.15 + 0.55 * (t * 12.0).sin().abs();
                shape = pac(shape, px, height * 0.5, 4.4, chomp, fill_color);
            }
            BarStyle::Pong => {
                let wall = p * (width - 14.0);
                shape = rect(shape, 0.0, 2.0, wall, height - 4.0, fill_color);
                shape = rect(shape, width - 3.0, 1.0, 2.5, height - 2.0, INK);
                let room = (width - 10.0 - wall).max(4.0);
                let q = (t * 55.0) % (2.0 * room);
                let bx = wall + 4.0 + if q < room { q } else { 2.0 * room - q };
                shape = circle(shape, bx, height * 0.5, 2.5, INK);
            }
            BarStyle::Zip => {
                let x = p * (width - 8.0) + 4.0;
                for i in 0..cells {
                    let cx = (i as f32 + 0.5) * cw;
                    if cx < x - 2.0 {
                        shape = rect(shape, cx - 1.5, height * 0.5 - 2.2, 3.0, 4.4, fill_color);
                    } else if cx > x + 2.0 {
                        shape = rect(shape, cx - 1.0, 1.5, 2.0, 2.0, dim_color);
                        shape = rect(shape, cx - 1.0, height - 3.5, 2.0, 2.0, dim_color);
                    }
                }
                shape = diamond(shape, x, height * 0.5, 4.2, INK);
            }
            BarStyle::Decode => {
                for i in 0..cells {
                    let x = i as f32 * cw + 1.0;
                    if (i as f32) < head {
                        shape = rect(shape, x, 2.5, (cw - 2.0).max(1.5), height - 5.0, fill_color);
                    } else {
                        let jitter = hash01(i as f32, (t * 14.0).floor());
                        let h = 2.0 + jitter * (height - 4.0);
                        shape = rect(shape, x, (height - h) * 0.5, (cw - 2.0).max(1.5), h, INK_4.alpha(0.55));
                    }
                }
            }
            BarStyle::Battery => {
                let segs = 10usize;
                let sw = (width - 8.0) / segs as f32;
                let filled = (p * segs as f32).floor() as usize;
                for i in 0..segs {
                    let blink = i == filled && ((t * 5.0) as usize) % 2 == 0 && p < 0.99;
                    let col = if i < filled { fill_color } else if blink { fill_color.alpha(0.5) } else { dim_color };
                    shape = rect(shape, 1.0 + i as f32 * sw, 2.0, (sw - 3.0).max(2.0), height - 4.0, col);
                }
                shape = rect(shape, width - 5.0, height * 0.3, 4.0, height * 0.4, INK_3);
            }
            BarStyle::Popcorn => {
                let n = (p * cells as f32).floor() as usize;
                for i in 0..cells {
                    let rank = ((hash01(i as f32, 4.0) * cells as f32) as usize).min(cells - 1);
                    let cx = (i as f32 + 0.5) * cw;
                    if rank < n {
                        let big = hash01(i as f32, 9.0) > 0.45;
                        let hop = if rank + 1 == n && p < 0.99 { 2.0 * (t * 20.0).sin().abs() } else { 0.0 };
                        shape = circle(shape, cx, height * 0.5 - hop, if big { 3.1 } else { 2.2 }, if hop > 0.5 { INK } else { fill_color });
                    } else {
                        shape = circle(shape, cx, height - 2.5, 1.1, dim_color);
                    }
                }
            }
        }
        shape
    })
}

/// Live cli-kit orbital / pulse spinner for active tool status (14x14 crisp vector).
pub fn spinner_canvas(size: f32, color: Color) -> El {
    bots::moving(size, size, move |mut shape, t| {
        let c = size * 0.5;
        let r = size * 0.36;
        for i in 0..6 {
            let a = t * 5.2 + i as f32 * TAU / 6.0;
            let k = (i as f32 + 1.0) / 6.0;
            shape = circle(shape, c + r * a.cos(), c + r * a.sin(), 1.1 + 0.9 * k, color.alpha(0.2 + 0.8 * k));
        }
        shape
    })
}

fn rect(shape: Shape, x: f32, y: f32, w: f32, h: f32, color: Color) -> Shape {
    if w <= 0.1 || h <= 0.1 { return shape; }
    shape.fill(vec![[x, y], [x + w, y], [x + w, y + h], [x, y + h]], color)
}

fn circle(shape: Shape, cx: f32, cy: f32, r: f32, color: Color) -> Shape {
    let pts: Vec<[f32; 2]> = (0..10).map(|i| {
        let a = i as f32 * TAU / 10.0;
        [cx + r * a.cos(), cy + r * a.sin()]
    }).collect();
    shape.fill(pts, color)
}

fn diamond(shape: Shape, cx: f32, cy: f32, r: f32, color: Color) -> Shape {
    shape.fill(vec![[cx, cy - r], [cx + r, cy], [cx, cy + r], [cx - r, cy]], color)
}

fn pac(shape: Shape, cx: f32, cy: f32, r: f32, mouth: f32, color: Color) -> Shape {
    let mut pts = Vec::with_capacity(14);
    pts.push([cx, cy]);
    for i in 0..=12 {
        let a = mouth + (TAU - 2.0 * mouth) * i as f32 / 12.0;
        pts.push([cx + r * a.cos(), cy + r * a.sin()]);
    }
    shape.fill(pts, color)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_tool_theme_draws_dots_across_time() {
        let ids = ["string", "openfoam", "foamwin", "ovair", "ovfem", "ovem", "ngsolve", "su2", "pyfr", "calculix", "agentcad", "runout", "mechanics", "kelvin", "opentac", "solvers", "motion", "bob"];
        for id in ids {
            let th = theme_for(id);
            for step in 0..10 {
                let mut strip = Strip::new();
                draw_toy(&mut strip, th.toy, step as f32 * 0.4, step as f32 / 10.0);
                let lit = strip.cells.iter().filter(|d| **d != Dot::Off).count();
                assert!(lit >= 8, "tool {id} ({:?}) had too few lit dots: {lit}", th.toy);
            }
        }
    }
}
