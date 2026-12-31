//! OpenVertical native cross-vendor GPU Compressible Euler / Navier-Stokes / SA-neg RANS solver.
//! Uses `wgpu` (Vulkan / Metal / DX12) to run 100% GPU-resident on NVIDIA, AMD, Intel, and Apple Silicon.

use bytemuck::{Pod, Zeroable};
use serde::{Deserialize, Serialize};
use std::fs;
use std::path::PathBuf;
use std::time::Instant;
use wgpu::util::DeviceExt;
#[path = "../../hardware.rs"]
mod hardware;

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct Params {
    ni: u32,
    nj: u32,
    ni_pad: u32,
    nj_pad: u32,
    i_wall_start: u32,
    i_wall_end: u32,
    bc_bottom: u32,
    bc_top: u32,
    bc_left: u32,
    bc_right: u32,
    viscous: u32,
    wall_slip: u32,
    flux_kind: u32,
    limiter_on: u32,
    axisym: u32,
    ds_zero: f32,

    gamma: f32,
    mach: f32,
    u_inf: f32,
    v_inf: f32,
    p_inf: f32,
    mu_inf: f32,
    prandtl: f32,
    prandtl_t: f32,
    suth_s: f32,
    nu_inf_ratio: f32,
    cfl: f32,
    venkat_k: f32,
    p0_in: f32,
    t0_in: f32,
    p_out: f32,
    relax_max: f32,
    rk_alpha: f32,
    gamma_vort: f32,
    u_inf_lo: f32,
    v_inf_lo: f32,
}

#[derive(Deserialize)]
struct CaseConfig {
    ni: u32,
    nj: u32,
    i_wall_start: u32,
    i_wall_end: u32,
    bc_bottom: u32,
    bc_top: u32,
    bc_left: u32,
    bc_right: u32,
    viscous: u32,
    #[serde(default)]
    wall_slip: u32,
    #[serde(default)]
    flux_kind: u32,
    #[serde(default = "one_u32")]
    limiter_on: u32,
    #[serde(default)]
    axisym: u32,
    #[serde(default = "default_gamma")]
    gamma: f32,
    mach: f32,
    angle_deg: f32,
    reynolds: f32,
    #[serde(default = "default_pr")]
    prandtl: f32,
    #[serde(default = "default_prt")]
    prandtl_t: f32,
    #[serde(default = "default_suth")]
    suth_s: f32,
    #[serde(default = "default_nu_ratio")]
    nu_inf_ratio: f32,
    #[serde(default = "default_cfl_start")]
    cfl_start: f32,
    #[serde(default = "default_cfl_max")]
    cfl_max: f32,
    #[serde(default = "default_venkat")]
    venkat_k: f32,
    #[serde(default)]
    p0_in: f32,
    #[serde(default = "one_f32")]
    t0_in: f32,
    #[serde(default)]
    p_out: f32,
    #[serde(default = "default_relax")]
    relax_max: f32,
    #[serde(default = "default_iters")]
    iters: u32,
    #[serde(default = "default_tol")]
    tol: f32,
    #[serde(default = "one_f32")]
    ref_chord: f32,
    #[serde(default)]
    point_vortex: bool,
    #[serde(default)]
    init_bin: Option<String>,
    grid_bin: String,
    out_dir: String,
}

fn one_u32() -> u32 { 1 }
fn one_f32() -> f32 { 1.0 }
fn default_gamma() -> f32 { 1.4 }
fn default_pr() -> f32 { 0.72 }
fn default_prt() -> f32 { 0.90 }
fn default_suth() -> f32 { 110.4 / 288.15 }
fn default_nu_ratio() -> f32 { 3.0 }
fn default_cfl_start() -> f32 { 5.0 }
fn default_cfl_max() -> f32 { 400.0 }
fn default_venkat() -> f32 { 5.0 }
fn default_relax() -> f32 { 0.25 }
fn default_iters() -> u32 { 2500 }
fn default_tol() -> f32 { 1e-6 }

#[derive(Serialize)]
struct SolveResult {
    lift: f64,
    drag: f64,
    drag_p: f64,
    drag_v: f64,
    moment: f64,
    y_plus: f64,
    residual_rel: f64,
    equation_ratios: std::collections::BTreeMap<&'static str, f64>,
    max_static_to_inlet_total: f64,
    cells_above_inlet_total: usize,
    peak_cell_ij: [usize; 2],
    steps: u32,
    settled: bool,
    cells: u32,
    gpu: String,
    backend: String,
    vram_mb: f64,
    seconds: f64,
}

fn split_ds(x: f64) -> [f32; 2] {
    let hi = x as f32;
    let lo = (x - hi as f64) as f32;
    [hi, lo]
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() < 2 {
        eprintln!("Usage: ovflow <case.json> | info");
        std::process::exit(2);
    }
    let adapter = hardware::select("auto", 12, 16).unwrap_or_else(|err| {
        eprintln!("{err}");
        std::process::exit(1);
    });
    let info = adapter.get_info();
    if args[1] == "info" {
        println!("{}", serde_json::json!({"device":info.name, "backend":format!("{:?}", info.backend),
            "type":format!("{:?}", info.device_type), "storage_buffers":adapter.limits().max_storage_buffers_per_shader_stage}));
        return;
    }
    let cfg: CaseConfig = serde_json::from_str(&fs::read_to_string(&args[1]).expect("read case.json"))
        .expect("parse case.json");
    assert!(cfg.nj <= 256, "nj must be <= 256 for thread-private Thomas line solver");
    assert!(cfg.iters > 0 && cfg.ni >= 2 && cfg.nj >= 2 && cfg.mach > 0.0 && cfg.tol > 0.0,
            "Invalid grid, Mach, iteration count or tolerance");

    let t0 = Instant::now();
    let ni = cfg.ni as usize;
    let nj = cfg.nj as usize;
    let ni_pad = ni + 4;
    let nj_pad = nj + 4;

    // Load binary grid: (ni+1)*(nj+1) pairs of f64 [x, y]
    let raw = fs::read(&cfg.grid_bin).expect("read grid.bin");
    let expected_pts = (ni + 1) * (nj + 1);
    assert_eq!(raw.len(), expected_pts * 16, "grid.bin size mismatch");
    let pts: Vec<[f64; 2]> = raw
        .chunks_exact(16)
        .map(|c| [
            f64::from_le_bytes(c[0..8].try_into().unwrap()),
            f64::from_le_bytes(c[8..16].try_into().unwrap()),
        ])
        .collect();
    let pt = |i: usize, j: usize| pts[i * (nj + 1) + j];

    // Compute cell centers, areas, and exact double-single face area vectors (S_i pointing +i, S_j pointing +j)
    let mut geom = vec![[0.0f32; 4]; ni_pad * nj_pad];
    let mut s_i_f64 = vec![[0.0f64; 2]; (ni + 1) * nj];
    let mut s_j_f64 = vec![[0.0f64; 2]; ni * (nj + 1)];

    // i-faces: segment from (i, j) to (i, j+1), right-hand normal pointing +i: (dy, -dx)
    for i in 0..=ni {
        for j in 0..nj {
            let a = pt(i, j);
            let b = pt(i, j + 1);
            let dx = b[0] - a[0];
            let dy = b[1] - a[1];
            s_i_f64[i * nj + j] = [dy, -dx];
        }
    }
    // j-faces: segment from (i, j) to (i+1, j), normal pointing +j: (-dy, dx)
    for i in 0..ni {
        for j in 0..=nj {
            let a = pt(i, j);
            let b = pt(i + 1, j);
            let dx = b[0] - a[0];
            let dy = b[1] - a[1];
            s_j_f64[i * (nj + 1) + j] = [-dy, dx];
        }
    }

    // Collect wall face centers for exact wall distance
    let mut wall_pts: Vec<[f64; 2]> = Vec::new();
    for i in 0..ni {
        let on_wall = cfg.bc_bottom == 1 || (cfg.bc_bottom == 4 && i >= cfg.i_wall_start as usize && i < cfg.i_wall_end as usize);
        if on_wall {
            let a = pt(i, 0);
            let b = pt(i + 1, 0);
            wall_pts.push([0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1])]);
        }
        if cfg.bc_top == 1 {
            let a = pt(i, nj);
            let b = pt(i + 1, nj);
            wall_pts.push([0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1])]);
        }
    }

    // Check global mesh orientation (ensure positive cell area & outward normals)
    let mut flip_sign = 1.0f64;
    {
        let p00 = pt(0, 0); let p10 = pt(1, 0); let p11 = pt(1, 1); let p01 = pt(0, 1);
        let area2 = (p11[0] - p00[0]) * (p01[1] - p10[1]) - (p11[1] - p00[1]) * (p01[0] - p10[0]);
        if area2 < 0.0 {
            flip_sign = -1.0;
            for v in &mut s_i_f64 { v[0] = -v[0]; v[1] = -v[1]; }
            for v in &mut s_j_f64 { v[0] = -v[0]; v[1] = -v[1]; }
        }
    }
    // Pack exact f64 face vectors as double-single vec4<f32>: [sx_hi, sy_hi, sx_lo, sy_lo]
    let s_i: Vec<[f32; 4]> = s_i_f64.iter().map(|v| {
        let sx = split_ds(v[0]);
        let sy = split_ds(v[1]);
        [sx[0], sy[0], sx[1], sy[1]]
    }).collect();
    let s_j: Vec<[f32; 4]> = s_j_f64.iter().map(|v| {
        let sx = split_ds(v[0]);
        let sy = split_ds(v[1]);
        [sx[0], sy[0], sx[1], sy[1]]
    }).collect();

    for i in 0..ni {
        for j in 0..nj {
            let p00 = pt(i, j); let p10 = pt(i + 1, j); let p11 = pt(i + 1, j + 1); let p01 = pt(i, j + 1);
            let cx = 0.25 * (p00[0] + p10[0] + p11[0] + p01[0]);
            let cy = 0.25 * (p00[1] + p10[1] + p11[1] + p01[1]);
            let area = 0.5 * flip_sign * ((p11[0] - p00[0]) * (p01[1] - p10[1]) - (p11[1] - p00[1]) * (p01[0] - p10[0]));
            let mut dmin = 1e6f64;
            for w in &wall_pts {
                let d2 = (cx - w[0]).powi(2) + (cy - w[1]).powi(2);
                if d2 < dmin { dmin = d2; }
            }
            let d = if wall_pts.is_empty() { 1.0 } else { dmin.sqrt().max(1e-8) };
            geom[(i + 2) * nj_pad + (j + 2)] = [cx as f32, cy as f32, area.abs().max(1e-18) as f32, d as f32];
        }
    }
    // Mirror ghost cell centers across boundaries so face dx vectors are accurate
    for i in 0..ni {
        let ip = i + 2;
        // Bottom
        let a = pt(i, 0); let b = pt(i + 1, 0);
        let fx = 0.5 * (a[0] + b[0]) as f32; let fy = 0.5 * (a[1] + b[1]) as f32;
        let c0 = geom[ip * nj_pad + 2]; let c1 = geom[ip * nj_pad + 3];
        if cfg.bc_bottom == 4 && (i < cfg.i_wall_start as usize || i >= cfg.i_wall_end as usize) {
            let im = (ni - 1 - i) + 2;
            geom[ip * nj_pad + 1] = geom[im * nj_pad + 2];
            geom[ip * nj_pad + 0] = geom[im * nj_pad + 3];
        } else {
            geom[ip * nj_pad + 1] = [2.0 * fx - c0[0], 2.0 * fy - c0[1], c0[2], c0[3]];
            geom[ip * nj_pad + 0] = [2.0 * fx - c1[0], 2.0 * fy - c1[1], c1[2], c1[3]];
        }
        // Top
        let at = pt(i, nj); let bt = pt(i + 1, nj);
        let tx = 0.5 * (at[0] + bt[0]) as f32; let ty = 0.5 * (at[1] + bt[1]) as f32;
        let ct0 = geom[ip * nj_pad + nj + 1]; let ct1 = geom[ip * nj_pad + nj];
        geom[ip * nj_pad + nj + 2] = [2.0 * tx - ct0[0], 2.0 * ty - ct0[1], ct0[2], ct0[3]];
        geom[ip * nj_pad + nj + 3] = [2.0 * tx - ct1[0], 2.0 * ty - ct1[1], ct1[2], ct1[3]];
    }
    for j in 0..nj {
        let jp = j + 2;
        if cfg.bc_left == 3 {
            geom[1 * nj_pad + jp] = geom[(ni + 1) * nj_pad + jp];
            geom[0 * nj_pad + jp] = geom[ni * nj_pad + jp];
            geom[(ni + 2) * nj_pad + jp] = geom[2 * nj_pad + jp];
            geom[(ni + 3) * nj_pad + jp] = geom[3 * nj_pad + jp];
        } else {
            let a = pt(0, j); let b = pt(0, j + 1);
            let fx = 0.5 * (a[0] + b[0]) as f32; let fy = 0.5 * (a[1] + b[1]) as f32;
            let c0 = geom[2 * nj_pad + jp]; let c1 = geom[3 * nj_pad + jp];
            geom[1 * nj_pad + jp] = [2.0 * fx - c0[0], 2.0 * fy - c0[1], c0[2], c0[3]];
            geom[0 * nj_pad + jp] = [2.0 * fx - c1[0], 2.0 * fy - c1[1], c1[2], c1[3]];

            let ar = pt(ni, j); let br = pt(ni, j + 1);
            let rx = 0.5 * (ar[0] + br[0]) as f32; let ry = 0.5 * (ar[1] + br[1]) as f32;
            let cr0 = geom[(ni + 1) * nj_pad + jp]; let cr1 = geom[ni * nj_pad + jp];
            geom[(ni + 2) * nj_pad + jp] = [2.0 * rx - cr0[0], 2.0 * ry - cr0[1], cr0[2], cr0[3]];
            geom[(ni + 3) * nj_pad + jp] = [2.0 * rx - cr1[0], 2.0 * ry - cr1[1], cr1[2], cr1[3]];
        }
    }

    // Initialize double-single conservative perturbation state dU = U - U_inf (exact zero in freestream!)
    let alpha = (cfg.angle_deg as f64).to_radians();
    let u_inf_f64 = cfg.mach as f64 * alpha.cos();
    let v_inf_f64 = cfg.mach as f64 * alpha.sin();
    let [u_inf, u_inf_lo] = split_ds(u_inf_f64);
    let [v_inf, v_inf_lo] = split_ds(v_inf_f64);
    let p_inf = 1.0 / cfg.gamma;
    let eg_inf_f64 = 0.5 * (u_inf_f64 * u_inf_f64 + v_inf_f64 * v_inf_f64); // p_gauge = 0
    let nu_init_f64 = if cfg.viscous == 2 { cfg.nu_inf_ratio as f64 } else { 0.0 };
    let u_inf_vec = [1.0f64, u_inf_f64, v_inf_f64, eg_inf_f64, nu_init_f64];

    let mut u_init = vec![[0.0f32; 2]; ni_pad * nj_pad * 5];
    if let Some(ref init_path) = cfg.init_bin {
        let raw_u = fs::read(init_path).expect("read init_bin");
        assert_eq!(raw_u.len(), ni * nj * 5 * 4, "init_bin size mismatch");
        let u_in: &[f32] = bytemuck::cast_slice(&raw_u);
        for i in 0..ni {
            for j in 0..nj {
                let src = (i * nj + j) * 5;
                let dst = ((i + 2) * nj_pad + (j + 2)) * 5;
                for k in 0..5 {
                    u_init[dst + k] = split_ds(u_in[src + k] as f64 - u_inf_vec[k]);
                }
            }
        }
    }

    let mut params = Params {
        ni: cfg.ni, nj: cfg.nj, ni_pad: ni_pad as u32, nj_pad: nj_pad as u32,
        i_wall_start: cfg.i_wall_start, i_wall_end: cfg.i_wall_end,
        bc_bottom: cfg.bc_bottom, bc_top: cfg.bc_top, bc_left: cfg.bc_left, bc_right: cfg.bc_right,
        viscous: cfg.viscous, wall_slip: cfg.wall_slip, flux_kind: cfg.flux_kind,
        limiter_on: cfg.limiter_on, axisym: cfg.axisym, ds_zero: 0.0,
        gamma: cfg.gamma, mach: cfg.mach, u_inf, v_inf, p_inf,
        mu_inf: if cfg.reynolds > 0.0 { cfg.mach / cfg.reynolds } else { 0.0 },
        prandtl: cfg.prandtl, prandtl_t: cfg.prandtl_t, suth_s: cfg.suth_s,
        nu_inf_ratio: cfg.nu_inf_ratio, cfl: cfg.cfl_start, venkat_k: cfg.venkat_k,
        p0_in: if cfg.p0_in > 0.0 { cfg.p0_in } else { p_inf },
        t0_in: cfg.t0_in,
        p_out: if cfg.p_out > 0.0 { cfg.p_out } else { p_inf },
        relax_max: cfg.relax_max,
        rk_alpha: 1.0,
        gamma_vort: 0.0,
        u_inf_lo,
        v_inf_lo,
    };

    // Initialize cross-platform wgpu GPU device (Vulkan / Metal / DX12)
    let (device, queue) = pollster::block_on(adapter.request_device(&wgpu::DeviceDescriptor {
        label: Some("ovflow-gpu"),
        required_features: wgpu::Features::empty(),
        required_limits: adapter.limits(),
        ..Default::default()
    })).expect("request_device failed");

    let pad_cells = ni_pad * nj_pad;
    let int_cells = ni * nj;

    let buf_params = device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
        label: Some("params"), contents: bytemuck::bytes_of(&params),
        usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
    });
    let buf_geom = device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
        label: Some("geom"), contents: bytemuck::cast_slice(&geom), usage: wgpu::BufferUsages::STORAGE,
    });
    let buf_si = device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
        label: Some("s_i"), contents: bytemuck::cast_slice(&s_i), usage: wgpu::BufferUsages::STORAGE,
    });
    let buf_sj = device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
        label: Some("s_j"), contents: bytemuck::cast_slice(&s_j), usage: wgpu::BufferUsages::STORAGE,
    });
    let buf_u = device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
        label: Some("U"), contents: bytemuck::cast_slice(&u_init),
        usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC,
    });
    let buf_u0 = device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
        label: Some("U0"), contents: bytemuck::cast_slice(&u_init),
        usage: wgpu::BufferUsages::STORAGE,
    });
    let buf_prim = device.create_buffer(&wgpu::BufferDescriptor {
        label: Some("prim"), size: (pad_cells * 16) as u64,
        usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC, mapped_at_creation: false,
    });
    let buf_prim_nu = device.create_buffer(&wgpu::BufferDescriptor {
        label: Some("prim_nu"), size: (pad_cells * 8) as u64,
        usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC, mapped_at_creation: false,
    });
    let buf_grad = device.create_buffer(&wgpu::BufferDescriptor {
        label: Some("grad"), size: (pad_cells * 5 * 8) as u64,
        usage: wgpu::BufferUsages::STORAGE, mapped_at_creation: false,
    });
    let buf_lim = device.create_buffer(&wgpu::BufferDescriptor {
        label: Some("lim"), size: (pad_cells * 5 * 4) as u64,
        usage: wgpu::BufferUsages::STORAGE, mapped_at_creation: false,
    });
    let buf_res = device.create_buffer(&wgpu::BufferDescriptor {
        label: Some("res"), size: (int_cells * 5 * 4) as u64,
        usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC, mapped_at_creation: false,
    });
    let buf_diag = device.create_buffer(&wgpu::BufferDescriptor {
        label: Some("diag"), size: (int_cells * 16) as u64,
        usage: wgpu::BufferUsages::STORAGE, mapped_at_creation: false,
    });
    const LINE_WIDTH: usize = 13;
    let line_bytes = (ni * LINE_WIDTH * 4) as u64;
    let buf_line = device.create_buffer(&wgpu::BufferDescriptor {
        label: Some("line_out"), size: line_bytes,
        usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC, mapped_at_creation: false,
    });
    let buf_line_read = device.create_buffer(&wgpu::BufferDescriptor {
        label: Some("line_read"), size: line_bytes,
        usage: wgpu::BufferUsages::MAP_READ | wgpu::BufferUsages::COPY_DST, mapped_at_creation: false,
    });

    let vram_bytes = pad_cells * (16 + 40 + 40 + 16 + 8 + 40 + 20) + int_cells * (20 + 16) + ((ni + 1) * nj + ni * (nj + 1)) * 16 + ni * LINE_WIDTH * 4;
    let vram_mb = vram_bytes as f64 / (1024.0 * 1024.0);

    let shader = device.create_shader_module(wgpu::ShaderModuleDescriptor {
        label: Some("ovflow-wgsl"),
        source: wgpu::ShaderSource::Wgsl(include_str!("shader.wgsl").into()),
    });

    let bgl = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
        label: Some("ovflow-bgl"),
        entries: &(0..13u32).map(|b| wgpu::BindGroupLayoutEntry {
            binding: b,
            visibility: wgpu::ShaderStages::COMPUTE,
            ty: if b == 0 {
                wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None }
            } else {
                wgpu::BindingType::Buffer {
                    ty: wgpu::BufferBindingType::Storage { read_only: b <= 3 },
                    has_dynamic_offset: false, min_binding_size: None,
                }
            },
            count: None,
        }).collect::<Vec<_>>(),
    });
    // 4-stage Jameson-Swanson-Turkel optimal upwind RK coefficients + wake-coupled symmetric IRS
    let stage_codes: [f32; 4] = [0.1084, 0.2602, 0.5052, 1.0];
    let stage_param_bufs: Vec<wgpu::Buffer> = stage_codes.iter().map(|&a| {
        let mut sp = params;
        sp.rk_alpha = a;
        device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
            label: Some("params_stage"), contents: bytemuck::bytes_of(&sp),
            usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST,
        })
    }).collect();
    let stage_bgs: Vec<wgpu::BindGroup> = stage_param_bufs.iter().map(|pbuf| {
        device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("ovflow-bg"),
            layout: &bgl,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: pbuf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 1, resource: buf_geom.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 2, resource: buf_si.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 3, resource: buf_sj.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 4, resource: buf_u.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 5, resource: buf_prim.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 6, resource: buf_prim_nu.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 7, resource: buf_grad.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 8, resource: buf_lim.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 9, resource: buf_res.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 10, resource: buf_diag.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 11, resource: buf_line.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 12, resource: buf_u0.as_entire_binding() },
            ],
        })
    }).collect();
    let _ = buf_params;
    let layout = device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor {
        label: Some("ovflow-pl"), bind_group_layouts: &[&bgl], push_constant_ranges: &[],
    });
    let mk = |entry: &str| device.create_compute_pipeline(&wgpu::ComputePipelineDescriptor {
        label: Some(entry), layout: Some(&layout), module: &shader, entry_point: Some(entry),
        compilation_options: Default::default(), cache: None,
    });
    let p_copy = mk("pass_copy_u0");
    let p_prim = mk("pass_prim_interior");
    let p_bc_bt = mk("pass_bc_bottom_top");
    let p_bc_lr = mk("pass_bc_left_right");
    let p_grad = mk("pass_gradients");
    let p_bc_gw = mk("pass_bc_grad_wake");
    let p_res = mk("pass_residual");
    let p_line = mk("pass_line_implicit");

    let wx = (cfg.ni + 15) / 16;
    let wy = (cfg.nj + 15) / 16;
    let wi = (cfg.ni + 63) / 64;
    let wj = (cfg.nj + 63) / 64;

    let batch = 50u32;
    let mut r0_norm: Option<f64> = None;
    let mut eq0_norm: Option<[f64; 5]> = None;
    let mut equation_ratios = std::collections::BTreeMap::new();
    let mut prev_rn: Option<f64> = None;
    let mut last_rel = 1.0f64;
    let mut last_cl = 0.0f64;
    let mut last_cd = 0.0f64;
    let mut last_cdp = 0.0f64;
    let mut last_cdv = 0.0f64;
    let mut last_cm = 0.0f64;
    let mut last_yp = 0.0f64;
    let mut prev_cd = 0.0f64;
    let mut prev_cl = 0.0f64;
    let mut settled = false;
    let mut settled_streak = 0u32;
    let mut done_steps = 0u32;
    // Record every existing batch reduction, without additional GPU transfers.
    let mut history = String::from("iteration,residual_rel,lift,drag,moment,y_plus,mass,momentum_x,momentum_y,energy,sa,sampled_clipped_cells\n");

    let q_dyn = 0.5 * (cfg.mach as f64).powi(2) * (cfg.ref_chord as f64);
    let ca = alpha.cos();
    let sa = alpha.sin();

    // Adaptive CFL for 4-stage JST upwind RK + wake-coupled symmetric j-line IRS
    let cfl_cap: f32 = cfg.cfl_max.clamp(0.5, 3.0);
    let mut cfl_now: f32 = cfg.cfl_start.clamp(0.2, cfl_cap);
    let debug_mode = std::env::var("OVFLOW_DEBUG").is_ok();

    while done_steps < cfg.iters {
        let run_now = batch.min(cfg.iters - done_steps);
        params.cfl = cfl_now;
        for (s_idx, &a) in stage_codes.iter().enumerate() {
            let mut sp = params;
            sp.rk_alpha = a;
            queue.write_buffer(&stage_param_bufs[s_idx], 0, bytemuck::bytes_of(&sp));
        }

        let mut enc = device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("batch") });
        for _ in 0..run_now {
            let mut pass = enc.begin_compute_pass(&wgpu::ComputePassDescriptor { label: None, timestamp_writes: None });
            pass.set_bind_group(0, &stage_bgs[0], &[]);
            pass.set_pipeline(&p_copy); pass.dispatch_workgroups(wx, wy, 1);
            for s_idx in 0..4usize {
                pass.set_bind_group(0, &stage_bgs[s_idx], &[]);
                pass.set_pipeline(&p_prim); pass.dispatch_workgroups(wx, wy, 1);
                pass.set_pipeline(&p_bc_bt); pass.dispatch_workgroups(wi, 1, 1);
                pass.set_pipeline(&p_bc_lr); pass.dispatch_workgroups(wj, 1, 1);
                pass.set_pipeline(&p_grad); pass.dispatch_workgroups(wx, wy, 1);
                pass.set_pipeline(&p_bc_gw); pass.dispatch_workgroups(wi, 1, 1);
                pass.set_pipeline(&p_res); pass.dispatch_workgroups(wx, wy, 1);
                pass.set_pipeline(&p_line); pass.dispatch_workgroups(wi, 1, 1);
            }
        }
        enc.copy_buffer_to_buffer(&buf_line, 0, &buf_line_read, 0, line_bytes);
        queue.submit(Some(enc.finish()));
        done_steps += run_now;

        let slice = buf_line_read.slice(..);
        let (tx, rx) = std::sync::mpsc::channel();
        slice.map_async(wgpu::MapMode::Read, move |r| { let _ = tx.send(r); });
        let _ = device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None });
        rx.recv().unwrap().unwrap();
        let data = slice.get_mapped_range();
        let vals: &[f32] = bytemuck::cast_slice(&data);

        let mut fxp = 0.0f64; let mut fyp = 0.0f64;
        let mut fxv = 0.0f64; let mut fyv = 0.0f64;
        let mut mz = 0.0f64; let mut res2 = 0.0f64; let mut yp_max = 0.0f64;
        let mut equation = [0.0f64; 5];
        let mut clipped = 0u64;
        for i in 0..ni {
            let b = i * LINE_WIDTH;
            fxp += vals[b] as f64;
            fyp += vals[b + 1] as f64;
            fxv += vals[b + 2] as f64;
            fyv += vals[b + 3] as f64;
            mz += vals[b + 4] as f64;
            res2 += vals[b + 5] as f64;
            yp_max = yp_max.max(vals[b + 6] as f64);
            for (j, sum) in equation.iter_mut().enumerate() {
                *sum += vals[b + 7 + j] as f64;
            }
            clipped += vals[b + 12] as u64;
        }
        drop(data);
        buf_line_read.unmap();

        let rn = res2.sqrt();
        if !rn.is_finite() || !equation.iter().all(|v| v.is_finite())
            || ![fxp, fyp, fxv, fyv, mz, yp_max].iter().all(|v| v.is_finite()) {
            let out_dir = PathBuf::from(&cfg.out_dir);
            let _ = fs::create_dir_all(&out_dir);
            let _ = fs::write(out_dir.join("history.csv"), &history);
            eprintln!("ovflow diverged at step {done_steps} (cfl={cfl_now:.2})");
            std::process::exit(1);
        }
        let r0 = *r0_norm.get_or_insert(rn.max(1e-30));
        last_rel = rn / r0;

        let dp = (fxp * ca + fyp * sa) / q_dyn;
        let dv = (fxv * ca + fyv * sa) / q_dyn;
        let cd = dp + dv;
        let cl = (-(fxp + fxv) * sa + (fyp + fyv) * ca) / q_dyn;
        let cm = mz / (q_dyn * cfg.ref_chord as f64);
        let [mass, mx, my, energy, sa_eq] = equation.map(f64::sqrt);
        let eq_cur = [mass, mx, my, energy, sa_eq];
        let eq0 = *eq0_norm.get_or_insert(eq_cur.map(|v| v.max(1e-30)));
        let n_eq = if cfg.viscous == 2 { 5 } else { 4 };
        for (k, key) in ["mass", "momentum_x", "momentum_y", "energy", "sa"]
            .into_iter().take(n_eq).enumerate() {
            equation_ratios.insert(key, eq_cur[k] / eq0[k]);
        }
        let max_eq_rel = equation_ratios.values().copied().fold(0.0f64, f64::max);
        history.push_str(&format!("{done_steps},{last_rel},{cl},{cd},{cm},{yp_max},{mass},{mx},{my},{energy},{sa_eq},{clipped}\n"));
        if debug_mode && (done_steps <= 200 || done_steps % 500 == 0) {
            eprintln!("STEP {done_steps:5} cfl={cfl_now:5.2} mass={mass:.2e} mx={mx:.2e} my={my:.2e} e={energy:.2e} sa={sa_eq:.2e} CL={cl:.6} CD={cd:.6} clip={clipped}");
        }

        let d_cd = (cd - prev_cd).abs();
        let d_cl = (cl - prev_cl).abs();
        prev_cd = cd; prev_cl = cl;
        last_cl = cl; last_cd = cd; last_cdp = dp; last_cdv = dv; last_cm = cm; last_yp = yp_max;
        if cfg.point_vortex && done_steps >= 100 && (d_cl > 1e-5 || done_steps < 1000) {
            let target_g = (0.5 * (cfg.mach as f64) * (cfg.ref_chord as f64) * cl).clamp(-2.0, 2.0) as f32;
            params.gamma_vort = 0.8 * params.gamma_vort + 0.2 * target_g;
        }

        // Smooth CFL ramp for 4-stage JST RK + IRS
        let prev_r = prev_rn.unwrap_or(rn);
        if clipped > 0 || rn > 1.35 * prev_r {
            cfl_now = (cfl_now * 0.7).max(0.3);
        } else if rn <= 1.05 * prev_r {
            cfl_now = (cfl_now * 1.15).min(cfl_cap);
        }
        prev_rn = Some(rn);

        let tol_eq = (cfg.tol as f64).min(1e-4);
        let batch_ok = done_steps >= 200
            && clipped == 0
            && max_eq_rel < tol_eq
            && d_cd < 2e-5
            && d_cl < 1e-4;
        if batch_ok {
            settled_streak += 1;
            if settled_streak >= 10 {
                settled = true;
                break;
            }
        } else {
            settled_streak = 0;
        }
    }

    // Read back final primitive field once for surface.csv and field visualization
    let out_dir = PathBuf::from(&cfg.out_dir);
    fs::create_dir_all(&out_dir).expect("mkdir out_dir");
    fs::write(out_dir.join("history.csv"), history).expect("write history.csv");

    let buf_prim_read = device.create_buffer(&wgpu::BufferDescriptor {
        label: Some("prim_read"), size: (pad_cells * 16) as u64,
        usage: wgpu::BufferUsages::MAP_READ | wgpu::BufferUsages::COPY_DST, mapped_at_creation: false,
    });
    let mut enc = device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("final_read") });
    {
        let mut pass = enc.begin_compute_pass(&wgpu::ComputePassDescriptor { label: None, timestamp_writes: None });
        pass.set_bind_group(0, &stage_bgs[3], &[]);
        pass.set_pipeline(&p_prim); pass.dispatch_workgroups(wx, wy, 1);
    }
    enc.copy_buffer_to_buffer(&buf_prim, 0, &buf_prim_read, 0, (pad_cells * 16) as u64);
    queue.submit(Some(enc.finish()));
    let slice = buf_prim_read.slice(..);
    let (tx, rx) = std::sync::mpsc::channel();
    slice.map_async(wgpu::MapMode::Read, move |r| { let _ = tx.send(r); });
    let _ = device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None });
    rx.recv().unwrap().unwrap();
    let pdata = slice.get_mapped_range();
    let pvals: &[[f32; 4]] = bytemuck::cast_slice(&pdata);

    // Write surface.csv along bottom wall (prim stores perturbation [drho, du, dv, pg])
    let mut csv = String::from("x,y,Cp,Mach,rho,p_gauge\n");
    for i in 0..ni {
        let on_wall = cfg.bc_bottom == 1 || cfg.bc_bottom == 2 || (cfg.bc_bottom == 4 && i >= cfg.i_wall_start as usize && i < cfg.i_wall_end as usize);
        if on_wall {
            let p = (i + 2) * nj_pad + 2;
            let g = geom[p];
            let dq = pvals[p];
            let rho = (1.0 + dq[0] as f64).max(1e-4);
            let vx = u_inf_f64 + dq[1] as f64;
            let vy = v_inf_f64 + dq[2] as f64;
            let pg = dq[3] as f64;
            let cp = pg / (0.5 * (cfg.mach as f64).powi(2));
            let a = ((cfg.gamma as f64 * (p_inf as f64 + pg)) / rho).sqrt();
            let m = vx.hypot(vy) / a;
            csv.push_str(&format!("{:.6},{:.6},{:.6},{:.6},{:.6},{:.6}\n", g[0], g[1], cp, m, rho, pg));
        }
    }
    fs::write(out_dir.join("surface.csv"), csv).expect("write surface.csv");

    // Write compact interior total primitive field [rho, u, v, p_gauge] (ni * nj * 16 bytes)
    let mut field_bytes: Vec<u8> = Vec::with_capacity(int_cells * 16);
    for i in 0..ni {
        for j in 0..nj {
            let dq = pvals[(i + 2) * nj_pad + (j + 2)];
            let q = [
                (1.0 + dq[0] as f64) as f32,
                (u_inf_f64 + dq[1] as f64) as f32,
                (v_inf_f64 + dq[2] as f64) as f32,
                dq[3],
            ];
            field_bytes.extend_from_slice(bytemuck::bytes_of(&q));
        }
    }
    fs::write(out_dir.join("field.bin"), field_bytes).expect("write field.bin");
    drop(pdata);
    buf_prim_read.unmap();

    // Also dump interior total conservative U [ni * nj * 5 f32] for Full Multigrid (FMG) grid sequencing
    let buf_u_read = device.create_buffer(&wgpu::BufferDescriptor {
        label: Some("u_read"), size: (pad_cells * 5 * 8) as u64,
        usage: wgpu::BufferUsages::MAP_READ | wgpu::BufferUsages::COPY_DST, mapped_at_creation: false,
    });
    let mut enc2 = device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("u_dump") });
    enc2.copy_buffer_to_buffer(&buf_u, 0, &buf_u_read, 0, (pad_cells * 5 * 8) as u64);
    queue.submit(Some(enc2.finish()));
    let uslice = buf_u_read.slice(..);
    let (tx2, rx2) = std::sync::mpsc::channel();
    uslice.map_async(wgpu::MapMode::Read, move |r| { let _ = tx2.send(r); });
    let _ = device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None });
    rx2.recv().unwrap().unwrap();
    let udata = uslice.get_mapped_range();
    let uvals: &[[f32; 2]] = bytemuck::cast_slice(&udata);
    let mut u_bytes: Vec<u8> = Vec::with_capacity(int_cells * 20);
    // Check exactly the same exported state as the offline audit. Gauge energy
    // excludes the constant freestream internal energy. Never clip pressure.
    let p0 = (1.0 + 0.2 * (cfg.mach as f64).powi(2)).powf(3.5) / 1.4;
    let mut max_static_to_inlet_total = 0.0;
    let mut peak_cell_ij = [0, 0];
    let mut cells_above_inlet_total = 0;
    for i in 0..ni {
        for j in 0..nj {
            let b = ((i + 2) * nj_pad + (j + 2)) * 5;
            let mut u_tot = [0.0f32; 5];
            for k in 0..5 {
                u_tot[k] = (u_inf_vec[k] + uvals[b + k][0] as f64 + uvals[b + k][1] as f64) as f32;
            }
            let [rho, mx, my, energy, _] = u_tot.map(f64::from);
            let pressure = 1.0 / 1.4 + 0.4 * (energy - (mx*mx + my*my) / (2.0*rho));
            if !u_tot.iter().all(|v| v.is_finite()) || rho <= 0.0 || pressure <= 0.0 {
                eprintln!("Nonphysical exported state at ({i},{j})");
                std::process::exit(1);
            }
            if pressure > p0 { cells_above_inlet_total += 1; }
            if pressure / p0 > max_static_to_inlet_total {
                max_static_to_inlet_total = pressure / p0;
                peak_cell_ij = [i, j];
            }
            u_bytes.extend_from_slice(bytemuck::cast_slice(&u_tot));
        }
    }
    fs::write(out_dir.join("state_u.bin"), u_bytes).expect("write state_u.bin");
    drop(udata);
    buf_u_read.unmap();

    if std::env::var("OVFLOW_DEBUG").is_ok() {
        // Re-evaluate true PDE residual at final state before reading back buf_res (since pass_irs_j/i reuse res in-place)
        let mut enc_r = device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: Some("r_eval") });
        {
            let mut pass = enc_r.begin_compute_pass(&wgpu::ComputePassDescriptor { label: None, timestamp_writes: None });
            pass.set_bind_group(0, &stage_bgs[3], &[]);
            pass.set_pipeline(&p_prim); pass.dispatch_workgroups(wx, wy, 1);
            pass.set_pipeline(&p_bc_bt); pass.dispatch_workgroups(wi, 1, 1);
            pass.set_pipeline(&p_bc_lr); pass.dispatch_workgroups(wj, 1, 1);
            pass.set_pipeline(&p_grad); pass.dispatch_workgroups(wx, wy, 1);
            pass.set_pipeline(&p_bc_gw); pass.dispatch_workgroups(wi, 1, 1);
            pass.set_pipeline(&p_res); pass.dispatch_workgroups(wx, wy, 1);
        }
        let buf_r_read = device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("res_read"), size: (int_cells * 5 * 4) as u64,
            usage: wgpu::BufferUsages::MAP_READ | wgpu::BufferUsages::COPY_DST, mapped_at_creation: false,
        });
        enc_r.copy_buffer_to_buffer(&buf_res, 0, &buf_r_read, 0, (int_cells * 5 * 4) as u64);
        queue.submit(Some(enc_r.finish()));
        let rslice = buf_r_read.slice(..);
        let (tx3, rx3) = std::sync::mpsc::channel();
        rslice.map_async(wgpu::MapMode::Read, move |r| { let _ = tx3.send(r); });
        let _ = device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None });
        rx3.recv().unwrap().unwrap();
        let rdata = rslice.get_mapped_range();
        let rvals: &[f32] = bytemuck::cast_slice(&rdata);
        let names = ["mass", "mx", "my", "energy", "sa"];
        for k in 0..5 {
            let mut max_v = 0.0f32;
            let mut bi = 0usize;
            let mut bj = 0usize;
            let mut sum2 = 0.0f64;
            for i in 0..ni {
                for j in 0..nj {
                    let v = rvals[(i * nj + j) * 5 + k];
                    sum2 += (v as f64) * (v as f64);
                    if v.abs() > max_v {
                        max_v = v.abs(); bi = i; bj = j;
                    }
                }
            }
            let g = geom[(bi + 2) * nj_pad + (bj + 2)];
            eprintln!("DEBUG_RES {}: L2={:.3e} peak={:.3e} at (i={},j={}) xy=({:.5},{:.5}) area={:.2e} d={:.2e} wall=[{},{}]",
                names[k], sum2.sqrt(), max_v, bi, bj, g[0], g[1], g[2], g[3], cfg.i_wall_start, cfg.i_wall_end);
            if k == 4 {
                let mut pairs: Vec<(f32, usize, usize)> = Vec::with_capacity(int_cells);
                for i in 0..ni {
                    for j in 0..nj {
                        pairs.push((rvals[(i * nj + j) * 5 + 4], i, j));
                    }
                }
                pairs.sort_by(|a, b| b.0.abs().partial_cmp(&a.0.abs()).unwrap());
                for &(val, ii, jj) in pairs.iter().take(12) {
                    let gg = geom[(ii + 2) * nj_pad + (jj + 2)];
                    eprintln!("  SA_TOP ({:3},{:2}) r4={:+.4e} xy=({:.4},{:.5}) area={:.2e}", ii, jj, val, gg[0], gg[1], gg[2]);
                }
            }
        }
        drop(rdata);
        buf_r_read.unmap();
    }

    let res = SolveResult {
        lift: last_cl, drag: last_cd, drag_p: last_cdp, drag_v: last_cdv, moment: last_cm,
        y_plus: last_yp, residual_rel: last_rel, steps: done_steps, settled,
        equation_ratios, max_static_to_inlet_total, cells_above_inlet_total, peak_cell_ij,
        cells: int_cells as u32,
        gpu: info.name,
        backend: format!("{:?}", info.backend),
        vram_mb: (vram_mb * 100.0).round() / 100.0,
        seconds: (t0.elapsed().as_secs_f64() * 1000.0).round() / 1000.0,
    };
    let out_json = serde_json::to_string_pretty(&res).unwrap();
    fs::write(out_dir.join("result.json"), &out_json).expect("write result.json");
    println!("{out_json}");
}
