//! `ovair` — Native cross-platform GPU aerodynamics solver (Rust + wgpu: Vulkan / Metal / DX12).
//!
//! Subcommands:
//!   ovair info                                     Print detected GPU, backend, f16 support
//!   ovair bench [--n 128] [--steps 200]            Measure D3Q27 K17 MLUPS and VRAM bytes/cell
//!   ovair tgv [--n 128]                            Taylor-Green vortex Re=1600 validation (exact: 0.0127 at t=9.0)
//!   ovair square [--d 16] [--passages 80]          Square cylinder Re=22,000 validation (drag ~2.1, swing ~1.3, St ~0.132)
//!   ovair run <case_dir>                           Run general CAD case (case.json, body.stl, wind.bin, look.bin)

mod film;
mod gpu;
mod mesh;
mod shader;

use std::env;
use std::fs::{self, File};
use std::io::{BufWriter, Write};
use std::path::Path;
use std::time::Instant;

use rayon::prelude::*;
use serde::Deserialize;

use crate::film::{Film, HIGH, Set, WIDE, level};
use crate::gpu::{GpuContext, Solver};
use crate::mesh::MeshBvh;

const BODY: u8 = 1;
const ROAD: u8 = 2;
const FLOOR: u8 = 3;
const OPEN: u8 = 4;

fn arg_val(args: &[String], flag: &str, default: &str) -> String {
    args.windows(2)
        .find(|w| w[0] == flag)
        .map(|w| w[1].clone())
        .unwrap_or_else(|| default.to_string())
}

fn has_flag(args: &[String], flag: &str) -> bool {
    args.iter().any(|a| a == flag)
}

/// Smooth initial velocity damping near solid surfaces (prevents startup acoustic shock).
fn smooth_calm_cpu(nx: usize, ny: usize, nz: usize, kind: &[u8], iters: usize) -> Vec<f32> {
    let n = nx * ny * nz;
    let mut a = vec![1.0f32; n];
    let mut b = vec![1.0f32; n];
    for (i, &k) in kind.iter().enumerate() {
        let of = k & 3;
        if of == 1 || of == 3 {
            a[i] = 0.0;
        }
    }
    let stride_z = nx * ny;
    for _ in 0..iters {
        b.par_chunks_mut(stride_z).enumerate().for_each(|(z, slice)| {
            let zm = if z == 0 { nz - 1 } else { z - 1 } * stride_z;
            let z0 = z * stride_z;
            let zp = if z + 1 == nz { 0 } else { z + 1 } * stride_z;
            for y in 0..ny {
                let ym = if y == 0 { ny - 1 } else { y - 1 } * nx;
                let y0 = y * nx;
                let yp = if y + 1 == ny { 0 } else { y + 1 } * nx;
                for x in 0..nx {
                    let idx = y0 + x;
                    let gidx = z0 + idx;
                    let of = kind[gidx] & 3;
                    if of == 1 || of == 3 {
                        slice[idx] = 0.0;
                    } else {
                        let xm = if x == 0 { nx - 1 } else { x - 1 };
                        let xp = if x + 1 == nx { 0 } else { x + 1 };
                        slice[idx] = (a[z0 + y0 + xm]
                            + a[z0 + y0 + xp]
                            + a[z0 + ym + x]
                            + a[z0 + yp + x]
                            + a[zm + y0 + x]
                            + a[zp + y0 + x])
                            * (1.0 / 6.0);
                    }
                }
            }
        });
        std::mem::swap(&mut a, &mut b);
    }
    a
}

fn cmd_info(backend: &str, force_f32: bool) -> Result<(), String> {
    let ctx = GpuContext::init(backend, force_f32)?;
    println!(
        "GPU: {} | Backend: {} | f16: {} | MaxStorageBinding: {:.1} MB",
        ctx.adapter_name,
        ctx.backend_name,
        ctx.use_f16,
        ctx.max_storage_binding as f64 / 1e6
    );
    Ok(())
}

fn cmd_bench(args: &[String], backend: &str, force_f32: bool) -> Result<(), String> {
    let n: u32 = arg_val(args, "--n", "128").parse().unwrap_or(128);
    let steps: u32 = arg_val(args, "--steps", "200").parse().unwrap_or(200);
    let ctx = GpuContext::init(backend, force_f32)?;
    let gpu_name = ctx.adapter_name.clone();
    let backend_name = ctx.backend_name.clone();
    let f16_on = ctx.use_f16;

    let total_cells = (n as usize) * (n as usize) * (n as usize);
    let kind = vec![0u8; total_cells];
    let wind = vec![[0.0f32; 4]; n as usize];
    let batch = 50u32.min(steps);
    let mut solver = Solver::new(ctx, n, n, n, 1.98, 0.0, 0.0, 0.08, &kind, &wind, &[], &[], &[], &[], None, batch)?;
    solver.init_tgv();

    // Warmup
    solver.run_batch(10.min(batch), false);

    let t0 = Instant::now();
    let mut done = 0u32;
    while done < steps {
        let chunk = (steps - done).min(batch);
        solver.run_batch(chunk, false);
        done += chunk;
    }
    let secs = t0.elapsed().as_secs_f64();
    let mlups = (total_cells as f64) * (steps as f64) / secs / 1e6;
    println!(
        "GPU: {} ({}) | f16: {} | Grid: {}^3 ({:.2}M cells) | {:.1} B/cell ({:.1} MB) | {} steps in {:.3}s => {:.0} MLUPS",
        gpu_name,
        backend_name,
        f16_on,
        n,
        total_cells as f64 / 1e6,
        solver.bytes_per_cell,
        solver.vram_bytes as f64 / 1e6,
        steps,
        secs,
        mlups
    );
    Ok(())
}

fn cmd_tgv(args: &[String], backend: &str, force_f32: bool) -> Result<(), String> {
    let n: u32 = arg_val(args, "--n", "128").parse().unwrap_or(128);
    let fast: f32 = 0.08;
    let size = (n as f64) / (2.0 * std::f64::consts::PI);
    let nu = (fast as f64) * size / 1600.0;
    let rate = (1.0 / (3.0 * nu + 0.5)) as f32;

    let ctx = GpuContext::init(backend, force_f32)?;
    let gpu_name = ctx.adapter_name.clone();
    let backend_name = ctx.backend_name.clone();
    let f16_on = ctx.use_f16;

    let total_cells = (n as usize) * (n as usize) * (n as usize);
    let kind = vec![0u8; total_cells];
    let wind = vec![[0.0f32; 4]; n as usize];
    let step_chunk = (2 * ((0.05 * size / (fast as f64)) as u32).max(1)).min(200);

    let mut solver = Solver::new(ctx, n, n, n, rate, 0.0, 0.0, fast, &kind, &wind, &[], &[], &[], &[], None, step_chunk)?;
    solver.init_tgv();

    let t0 = Instant::now();
    let mut times = Vec::new();
    let mut energy = Vec::new();
    let scale_e = (total_cells as f64) * (fast as f64) * (fast as f64);

    while (solver.steps as f64) * (fast as f64) / size < 11.0 {
        let t = (solver.steps as f64) * (fast as f64) / size;
        let ke = solver.total_kinetic_energy() / scale_e;
        times.push(t);
        energy.push(ke);
        solver.run_batch(step_chunk, false);
    }
    let secs = t0.elapsed().as_secs_f64();
    let mlups = (total_cells as f64) * (solver.steps as f64) / secs / 1e6;

    let mut best_loss = -1.0f64;
    let mut best_t = 0.0f64;
    for i in 2..energy.len().saturating_sub(2) {
        let loss = -(energy[i + 1] - energy[i - 1]) / (times[i + 1] - times[i - 1]);
        if loss > best_loss {
            best_loss = loss;
            best_t = times[i];
        }
    }
    println!(
        "TGV Re=1600 ({}^3, {} {}, f16={}): peak dissipation = {:.5} (known 0.0127) at t = {:.2} (known 9.0) | {} steps in {:.2}s ({:.0} MLUPS, {:.1} B/cell)",
        n, gpu_name, backend_name, f16_on, best_loss, best_t, solver.steps, secs, mlups, solver.bytes_per_cell
    );
    Ok(())
}

fn dominant_freq(vals: &[f64], dt: f64) -> f64 {
    let n = vals.len();
    if n < 8 { return 0.0; }
    let mean = vals.iter().sum::<f64>() / n as f64;
    // Direct DFT over Strouhal search band (0.04..0.30 in physical units) with Hann window
    let windowed: Vec<f64> = vals
        .iter()
        .enumerate()
        .map(|(i, &v)| {
            let w = 0.5 * (1.0 - (2.0 * std::f64::consts::PI * i as f64 / (n - 1) as f64).cos());
            (v - mean) * w
        })
        .collect();
    let f_nyq = 0.5 / dt;
    let f_min = 1.0 / (n as f64 * dt);
    let n_bins = 2000usize;
    let f_max = (f_nyq * 0.5).max(f_min * 2.0);
    let mut best_f = 0.0;
    let mut best_p = -1.0;
    for b in 1..n_bins {
        let f = f_min + (f_max - f_min) * (b as f64) / (n_bins as f64);
        let w = 2.0 * std::f64::consts::PI * f * dt;
        let (mut re, mut im) = (0.0, 0.0);
        for (i, &x) in windowed.iter().enumerate() {
            let ang = w * i as f64;
            re += x * ang.cos();
            im -= x * ang.sin();
        }
        let p = re * re + im * im;
        if p > best_p {
            best_p = p;
            best_f = f;
        }
    }
    best_f
}

fn cmd_square(args: &[String], backend: &str, force_f32: bool) -> Result<(), String> {
    let d: usize = arg_val(args, "--d", "16").parse().unwrap_or(16);
    let passages: f64 = arg_val(args, "--passages", "80").parse().unwrap_or(80.0);
    let fast: f32 = 0.075;
    let nx = 22 * d;
    let ny = 14 * d;
    let nz = 4 * d;
    let stride_z = nx * ny;
    let mut kind = vec![0u8; nx * ny * nz];
    for z in 0..nz {
        for y in 0..ny {
            kind[0 + y * nx + z * stride_z] = OPEN;
            kind[(nx - 1) + y * nx + z * stride_z] = OPEN;
        }
    }
    let y0 = (13 * d) / 2;
    for z in 0..nz {
        for y in y0..(y0 + d) {
            for x in (6 * d)..(7 * d) {
                kind[x + y * nx + z * stride_z] = BODY;
            }
        }
    }
    let empty_bvh = MeshBvh::build(Vec::new());
    let (near_at, near_far, near_skin) = empty_bvh.build_near(nx, ny, nz, &mut kind, false);
    let wind = vec![[fast, 0.0, 0.0, 0.0]; nz];
    let nu = (fast as f64) * (d as f64) / 22000.0;
    let rate = (1.0 / (3.0 * nu + 0.5)) as f32;

    let ctx = GpuContext::init(backend, force_f32)?;
    let gpu_name = ctx.adapter_name.clone();
    let backend_name = ctx.backend_name.clone();
    let f16_on = ctx.use_f16;

    let calm = smooth_calm_cpu(nx, ny, nz, &kind, 80);
    let batch = 200u32;
    let mut solver = Solver::new(
        ctx, nx as u32, ny as u32, nz as u32, rate, (3 * d) as f32, 0.0, 0.02,
        &kind, &wind, &near_at, &near_far, &near_skin, &[], Some(&calm), batch,
    )?;
    solver.init_wind();

    let total_steps = ((passages * d as f64 / fast as f64) as u32 / 2) * 2;
    let t0 = Instant::now();
    let mut forces = Vec::with_capacity(total_steps as usize);
    let mut done = 0u32;
    while done < total_steps {
        let chunk = (total_steps - done).min(batch);
        let f = solver.run_batch(chunk, false);
        forces.extend_from_slice(&f);
        done += chunk;
    }
    let secs = t0.elapsed().as_secs_f64();
    let mlups = (nx * ny * nz) as f64 * (total_steps as f64) / secs / 1e6;

    let norm = 0.5 * (fast as f64).powi(2) * (4 * d * d) as f64;
    let pairs: Vec<[f64; 3]> = forces
        .chunks_exact(2)
        .map(|c| [
            0.5 * (c[0][0] + c[1][0]) as f64 / norm,
            0.5 * (c[0][1] + c[1][1]) as f64 / norm,
            0.5 * (c[0][2] + c[1][2]) as f64 / norm,
        ])
        .collect();
    let late = &pairs[pairs.len() / 3..];
    let drag: f64 = late.iter().map(|v| v[0]).sum::<f64>() / late.len() as f64;
    let ly: Vec<f64> = late.iter().map(|v| v[1]).collect();
    let mean_ly = ly.iter().sum::<f64>() / ly.len() as f64;
    let swing = (ly.iter().map(|v| (v - mean_ly).powi(2)).sum::<f64>() / ly.len() as f64).sqrt();
    let st = dominant_freq(&ly, 2.0 * fast as f64 / d as f64);

    println!(
        "Square column Re=22k (D={}, {}x{}x{}, {} {}, f16={}): drag={:.3} (known 2.05-2.2), lift_swing={:.3} (known 1.2-1.5), St={:.4} (known 0.132) | {} steps in {:.2}s ({:.0} MLUPS, {:.1} B/cell)",
        d, nx, ny, nz, gpu_name, backend_name, f16_on, drag, swing, st, total_steps, secs, mlups, solver.bytes_per_cell
    );
    Ok(())
}

#[derive(Deserialize)]
struct CaseConfig {
    nx: u32,
    ny: u32,
    nz: u32,
    viscosity: f64,
    steps: u32,
    every: u32,
    from: u32,
    through: bool,
    floor: u32,      // 0: open, 1: stationary floor, 2: moving road
    curved: bool,
    friction: f32,
    sponge: f32,
    #[serde(default = "default_uneven")]
    uneven: f32,
    film: Option<FilmConfig>,
}

#[derive(Deserialize)]
struct FilmConfig {
    /// Pictures of the vortices: how many, how many steps apart, and how many from all round the last one, line by line.
    shots: u32,
    gap: u32,
    round: u32,
    tilts: Vec<f32>,
    /// Where the camera stands the rest of the time.
    turn: f32,
    tilt: f32,
    /// A cut through the air is kept in every so many of them.
    cuts: u32,
    /// The layer of cells it goes through.
    middle: u32,
    /// The size of the body in cells and the speed of the wind.
    across: f32,
    speed: f32,
    /// The share of the turning air that is shown.
    share: f64,
    /// Colours from still air to `fastest` winds, and behind everything.
    fastest: f32,
    colors: [[f32; 3]; 9],
    ground: [f32; 3],
}

fn default_uneven() -> f32 { 0.02 }

fn read_bin_f32(path: &Path) -> Result<Vec<f32>, String> {
    let bytes = fs::read(path).map_err(|e| format!("Cannot read {}: {e}", path.display()))?;
    if bytes.len() % 4 != 0 { return Err(format!("{} size not multiple of 4", path.display())); }
    Ok(bytes.chunks_exact(4).map(|c| f32::from_le_bytes([c[0], c[1], c[2], c[3]])).collect())
}

fn read_bin_u32(path: &Path) -> Result<Vec<u32>, String> {
    if !path.exists() { return Ok(Vec::new()); }
    let bytes = fs::read(path).map_err(|e| format!("Cannot read {}: {e}", path.display()))?;
    if bytes.len() % 4 != 0 { return Err(format!("{} size not multiple of 4", path.display())); }
    Ok(bytes.chunks_exact(4).map(|c| u32::from_le_bytes([c[0], c[1], c[2], c[3]])).collect())
}

fn jpeg(rgb: &[u8]) -> Result<Vec<u8>, String> {
    let mut out = Vec::new();
    jpeg_encoder::Encoder::new(&mut out, 82).encode(rgb, WIDE as u16, HIGH as u16, jpeg_encoder::ColorType::Rgb).map_err(|e| e.to_string())?;
    Ok(out)
}

/// One picture of a film: its step, its length, itself.
fn keep(to: &mut impl Write, step: u32, picture: &[u8]) -> Result<(), String> {
    to.write_all(bytemuck::cast_slice(&[step, picture.len() as u32])).and_then(|()| to.write_all(picture)).map_err(|e| e.to_string())
}

fn cmd_run(case_dir: &Path, backend: &str, force_f32: bool) -> Result<(), String> {
    let t_start = Instant::now();
    let cfg_text = fs::read_to_string(case_dir.join("case.json"))
        .map_err(|e| format!("Cannot read case.json: {e}"))?;
    let cfg: CaseConfig = serde_json::from_str(&cfg_text)
        .map_err(|e| format!("Invalid case.json: {e}"))?;

    let nx = cfg.nx as usize;
    let ny = cfg.ny as usize;
    let nz = cfg.nz as usize;
    let stride_z = nx * ny;

    let wind_x = read_bin_f32(&case_dir.join("wind.bin"))?;
    if wind_x.len() != nz {
        return Err(format!("wind.bin has {} entries, expected nz={}", wind_x.len(), nz));
    }
    let wind: Vec<[f32; 4]> = wind_x.iter().map(|&u| [u, 0.0, 0.0, 0.0]).collect();

    let look_coords = read_bin_u32(&case_dir.join("look.bin"))?;
    if look_coords.len() % 3 != 0 {
        return Err("look.bin must contain triples (x, y, z)".into());
    }
    let look_at: Vec<u32> = look_coords
        .chunks_exact(3)
        .map(|c| c[0] + cfg.nx * (c[1] + cfg.ny * c[2]))
        .collect();

    let bvh = MeshBvh::load_binary_stl(&case_dir.join("body.stl"))?;
    let mut kind = vec![0u8; nx * ny * nz];
    let solid_count = bvh.voxelize(nx, ny, nz, &mut kind);
    if solid_count == 0 {
        return Err("The body is thinner than a cell.".into());
    }

    // Set outer domain boundaries
    for z in 0..nz {
        for y in 0..ny {
            for x in 0..nx {
                let idx = x + y * nx + z * stride_z;
                if z == 0 && cfg.floor > 0 {
                    kind[idx] = if cfg.floor == 2 { ROAD } else { FLOOR };
                } else if z == 0 || z == nz - 1 || (!cfg.through && (y == 0 || y == ny - 1)) {
                    kind[idx] = OPEN;
                } else if (x == 0 || x == nx - 1) && (kind[idx] & 3) == 0 {
                    kind[idx] = OPEN;
                }
            }
        }
    }

    let (near_at, near_far, near_skin) = bvh.build_near(nx, ny, nz, &mut kind, cfg.curved);
    let calm = smooth_calm_cpu(nx, ny, nz, &kind, 80);

    let rate = (1.0 / (3.0 * cfg.viscosity + 0.5)) as f32;
    let ctx = GpuContext::init(backend, force_f32)?;
    let gpu_name = ctx.adapter_name.clone();
    let backend_name = ctx.backend_name.clone();
    let f16_on = ctx.use_f16;

    // Ensure every is even and batch fits nicely
    let every = ((cfg.every.max(2) + 1) / 2) * 2;
    let total = ((cfg.steps + 1) / 2) * 2;
    let batch_cap = every.min(200);

    let mut solver = Solver::new(
        ctx, cfg.nx, cfg.ny, cfg.nz, rate, cfg.sponge, cfg.friction, cfg.uneven,
        &kind, &wind, &near_at, &near_far, &near_skin, &look_at, Some(&calm), batch_cap,
    )?;
    solver.init_wind();

    let fcsv = File::create(case_dir.join("force.csv"))
        .map_err(|e| format!("Cannot create force.csv: {e}"))?;
    let mut out = BufWriter::new(fcsv);
    writeln!(out, "step,x,y,z").map_err(|e| e.to_string())?;

    let mut seen: u64 = 0;
    let mut since_sample: u32 = 0;
    let mut done: u32 = 0;
    let mut last_flush = Instant::now();
    // The last shot is the last step; all are at even steps.
    let shots = cfg.film.as_ref().map_or(0, |f| f.shots.max(1));
    let gap = cfg.film.as_ref().map_or(2, |f| f.gap / 2 * 2).min(total / shots.max(1) / 2 * 2).max(2);
    let first = total.saturating_sub(gap * shots.saturating_sub(1));
    let mut film = match &cfg.film {
        Some(f) => {
            let set = Set { tris: &bvh.tris, keep: cfg.nx - cfg.sponge as u32, through: cfg.through, speed: f.speed, across: f.across, middle: f.middle };
            let to = |name| File::create(case_dir.join(name)).map(BufWriter::new).map_err(|e| e.to_string());
            Some((f, Film::new(&solver, set)?, to("film.bin")?, to("cuts.bin")?))
        }
        None => None,
    };
    let mut shown = None;
    let mut last_live = Instant::now();

    while done < total {
        let step_target = (done + every).min(total);
        let mut sum_f = [0.0f64; 3];
        let mut n_f = 0usize;
        while done < step_target {
            let next = if shots == 0 { total } else if done < first { first } else { first + ((done - first) / gap + 1) * gap };
            let chunk = (step_target - done).min(batch_cap).min(next.max(done + 2) - done);
            let want_look = done + chunk == step_target
                && !look_at.is_empty()
                && step_target >= cfg.from
                && (since_sample % 8 == 0 || step_target == total);
            let batch_f = solver.run_batch(chunk, want_look);
            for f in &batch_f {
                if !f[0].is_finite() || !f[1].is_finite() || !f[2].is_finite() {
                    return Err(format!("The flow blew up at step {}.", solver.steps));
                }
                sum_f[0] += f[0] as f64;
                sum_f[1] += f[1] as f64;
                sum_f[2] += f[2] as f64;
                n_f += 1;
            }
            if want_look {
                seen += 1;
            }
            done += chunk;
            let Some((f, film, frames, cuts)) = film.as_mut() else { continue };
            let draw = |level: f32, turn: f32, tilt: f32| jpeg(&film.draw(&solver.ctx, level, f.fastest, &f.colors, f.ground, turn, tilt));
            if done >= first && (done - first) % gap == 0 {
                let tally = film.take(&solver);
                let level = *shown.get_or_insert_with(|| level(&tally, f.share));
                keep(frames, done, &draw(level, f.turn, f.tilt)?)?;
                if (total - done) / gap % f.cuts.max(1) == 0 {
                    cuts.write_all(bytemuck::cast_slice(&film.cut(&solver))).map_err(|e| e.to_string())?;
                }
                if done == total {
                    for tilt in &f.tilts {
                        for i in 0..f.round {
                            keep(frames, done, &draw(level, f.turn + std::f32::consts::TAU * i as f32 / f.round as f32, *tilt)?)?;
                        }
                    }
                }
            } else if done < first && done % 2 == 0 && last_live.elapsed().as_secs() >= 5 {
                // Something to watch while it still computes.
                last_live = Instant::now();
                let level = level(&film.take(&solver), f.share);
                let new = case_dir.join("now.new");
                let mut file = BufWriter::new(File::create(&new).map_err(|e| e.to_string())?);
                keep(&mut file, done, &draw(level, f.turn, f.tilt)?)?;
                file.into_inner().map_err(|e| e.to_string())?;
                let _ = fs::rename(&new, case_dir.join("now.bin")); // while it is being read, the next one will do
            }
        }
        since_sample += 1;
        let avg = [sum_f[0] / n_f as f64, sum_f[1] / n_f as f64, sum_f[2] / n_f as f64];
        writeln!(out, "{},{:.7e},{:.7e},{:.7e}", done, avg[0], avg[1], avg[2])
            .map_err(|e| e.to_string())?;
        let _ = out.flush();

        if !look_at.is_empty() && seen > 0 && (last_flush.elapsed().as_secs() >= 10 || done == total) {
            last_flush = Instant::now();
            let acc = solver.read_look_accum();
            let inv = 1.0 / (seen as f32);
            let mut raw = Vec::with_capacity(acc.len() * 16);
            for v in acc {
                // Store (rho = 1 + r_pert, ux, uy, uz) matching ovair.py mean.bin layout
                let row = [1.0 + v[0] * inv, v[1] * inv, v[2] * inv, v[3] * inv];
                raw.extend_from_slice(bytemuck::cast_slice(&row));
            }
            let tmp = case_dir.join("mean.new");
            let dst = case_dir.join("mean.bin");
            fs::write(&tmp, &raw).map_err(|e| e.to_string())?;
            let _ = fs::remove_file(&dst);
            fs::rename(&tmp, &dst).map_err(|e| e.to_string())?;
        }
    }

    if let Some((_, _, mut frames, mut cuts)) = film {
        frames.flush().and_then(|()| cuts.flush()).map_err(|e| e.to_string())?;
        println!("level {:e}", shown.unwrap_or(1.0));
    }
    let secs = t_start.elapsed().as_secs_f64();
    let mlups = (nx * ny * nz) as f64 * (total as f64) / secs / 1e6;
    println!(
        "ovair done: {} ({}) f16={} | {}x{}x{} ({} body, {} near) | {} steps in {:.2}s ({:.0} MLUPS, {:.1} B/cell)",
        gpu_name, backend_name, f16_on, nx, ny, nz, solid_count, near_at.len(), total, secs, mlups, solver.bytes_per_cell
    );
    Ok(())
}

fn main() {
    let args: Vec<String> = env::args().collect();
    let backend = arg_val(&args, "--backend", "auto");
    let force_f32 = has_flag(&args, "--f32");

    let res = match args.get(1).map(|s| s.as_str()) {
        Some("info") => cmd_info(&backend, force_f32),
        Some("bench") => cmd_bench(&args[2..], &backend, force_f32),
        Some("tgv") => cmd_tgv(&args[2..], &backend, force_f32),
        Some("square") => cmd_square(&args[2..], &backend, force_f32),
        Some("run") => {
            let dir = args.get(2).map(Path::new).unwrap_or_else(|| Path::new("."));
            cmd_run(dir, &backend, force_f32)
        }
        _ => {
            eprintln!("Usage: ovair <info|bench|tgv|square|run <dir>> [--backend auto|vulkan|dx12|metal] [--f32]");
            std::process::exit(2);
        }
    };
    if let Err(e) = res {
        eprintln!("Error: {e}");
        std::process::exit(1);
    }
}
