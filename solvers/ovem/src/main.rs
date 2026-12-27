//! `ovem` — Native cross-platform GPU Electromagnetics Engine (Rust + wgpu: Vulkan / Metal / DX12).
//!
//! Subcommands:
//!   ovem info                  Print detected GPU adapter and backend
//!   ovem wires <case_dir>      GPU exact 3D Biot-Savart B & A, Neumann self/mutual inductance L_ij, and 3D Lorentz force/torque
//!   ovem mag3d <case_dir>      GPU 3D magnetostatics with real currents J(x) + ferromagnetic iron cores & nonlinear B-H saturation
//!   ovem fdtd <case_dir>       GPU 3D full-wave Maxwell Yee FDTD (dielectrics, PEC, PML/Mur ABC, sources & probes)
//!   ovem estat <case_dir>      GPU 3D heterogeneous electrostatics & capacitance extraction

use std::env;
use std::fs;
use std::path::Path;
use std::time::Instant;

use bytemuck::{Pod, Zeroable};
use serde::{Deserialize, Serialize};
use wgpu::util::DeviceExt;

const MU0: f64 = 4.0e-7 * std::f64::consts::PI;
const EPS0: f64 = 8.8541878128e-12;
const C0: f64 = 299_792_458.0;

struct Gpu {
    device: wgpu::Device,
    queue: wgpu::Queue,
    adapter_name: String,
    backend_name: String,
    max_binding: u64,
}

impl Gpu {
    fn init() -> Result<Self, String> {
        let instance = wgpu::Instance::new(&wgpu::InstanceDescriptor {
            backends: wgpu::Backends::VULKAN | wgpu::Backends::METAL | wgpu::Backends::DX12,
            ..Default::default()
        });
        let adapters: Vec<_> = instance.enumerate_adapters(
            wgpu::Backends::VULKAN | wgpu::Backends::METAL | wgpu::Backends::DX12,
        );
        let adapter = adapters
            .into_iter()
            .max_by_key(|a| {
                let info = a.get_info();
                let d = match info.device_type {
                    wgpu::DeviceType::DiscreteGpu => 100,
                    wgpu::DeviceType::IntegratedGpu => 50,
                    wgpu::DeviceType::VirtualGpu => 20,
                    _ => 1,
                };
                let b = match info.backend {
                    wgpu::Backend::Vulkan | wgpu::Backend::Metal => 10,
                    wgpu::Backend::Dx12 => 5,
                    _ => 1,
                };
                d + b
            })
            .ok_or("No wgpu GPU adapter found")?;

        let info = adapter.get_info();
        let limits = adapter.limits();
        let mut req = wgpu::Limits::default();
        req.max_storage_buffer_binding_size = limits.max_storage_buffer_binding_size;
        req.max_buffer_size = limits.max_buffer_size;
        req.max_storage_buffers_per_shader_stage = limits.max_storage_buffers_per_shader_stage.min(16);

        let (device, queue) = pollster::block_on(adapter.request_device(&wgpu::DeviceDescriptor {
            label: Some("ovem"),
            required_features: wgpu::Features::empty(),
            required_limits: req,
            ..Default::default()
        }))
        .map_err(|e| format!("request_device failed: {e}"))?;

        Ok(Self {
            device,
            queue,
            adapter_name: info.name,
            backend_name: format!("{:?}", info.backend),
            max_binding: limits.max_storage_buffer_binding_size as u64,
        })
    }

    fn read_buf<T: Pod>(&self, buf: &wgpu::Buffer, count: usize) -> Vec<T> {
        let byte_len = (count * std::mem::size_of::<T>()) as u64;
        let stage = self.device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("readback"),
            size: byte_len.max(4),
            usage: wgpu::BufferUsages::MAP_READ | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        let mut enc = self.device.create_command_encoder(&Default::default());
        enc.copy_buffer_to_buffer(buf, 0, &stage, 0, byte_len);
        self.queue.submit(Some(enc.finish()));
        let slice = stage.slice(..byte_len);
        let (tx, rx) = std::sync::mpsc::channel();
        slice.map_async(wgpu::MapMode::Read, move |r| { let _ = tx.send(r); });
        let _ = self.device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None });
        rx.recv().unwrap().unwrap();
        let data = slice.get_mapped_range();
        let out: Vec<T> = bytemuck::cast_slice(&data).to_vec();
        drop(data);
        stage.unmap();
        out
    }
}

fn read_f32_bin(p: &Path) -> Result<Vec<f32>, String> {
    let b = fs::read(p).map_err(|e| format!("read {}: {e}", p.display()))?;
    Ok(bytemuck::cast_slice::<u8, f32>(&b).to_vec())
}

// =================================================================================================
// 1. REAL 3D CURRENT-CARRYING WIRES & COILS (GPU Biot-Savart, Neumann Inductance, Lorentz Force)
// =================================================================================================

#[derive(Deserialize)]
struct WiresMeta {
    n_segs: u32,
    n_probes: u32,
    n_coils: u32,
    #[serde(default)]
    compute_inductance: bool,
    #[serde(default)]
    compute_force: bool,
    #[serde(default)]
    b_ext: [f32; 3],
    #[serde(default)]
    torque_origin: [f32; 3],
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct WireParams {
    n_segs: u32,
    n_probes: u32,
    n_coils: u32,
    _pad: u32,
    b_ext: [f32; 4],
    origin: [f32; 4],
}

// Segment binary layout: 12 floats per segment: [x0, y0, z0, current_I, x1, y1, z1, radius_a, coil_id_f32, 0, 0, 0]
const WIRES_WGSL: &str = r#"
struct WireParams {
    n_segs: u32,
    n_probes: u32,
    n_coils: u32,
    _pad: u32,
    b_ext: vec4<f32>,
    origin: vec4<f32>,
}

struct Seg {
    p0_i: vec4<f32>,   // xyz = p0, w = current I (A)
    p1_r: vec4<f32>,   // xyz = p1, w = wire radius a (m)
    tag: vec4<f32>,    // x = coil_id as f32
}

@group(0) @binding(0) var<uniform> wp: WireParams;
@group(0) @binding(1) var<storage, read> segs: array<Seg>;
@group(0) @binding(2) var<storage, read> probes: array<vec4<f32>>;
@group(0) @binding(3) var<storage, read_write> out_b: array<vec4<f32>>;
@group(0) @binding(4) var<storage, read_write> out_a: array<vec4<f32>>;
@group(0) @binding(5) var<storage, read_write> seg_l: array<f32>;      // n_segs * n_coils partial L rows
@group(0) @binding(6) var<storage, read_write> seg_force: array<vec4<f32>>;
@group(0) @binding(7) var<storage, read_write> seg_torque: array<vec4<f32>>;

const MU0_4PI: f32 = 1.0e-7;

// Exact finite-segment Biot-Savart with solid round-wire interior Ampère law regularization
fn seg_b(pos: vec3<f32>, s: Seg) -> vec3<f32> {
    let L = s.p1_r.xyz - s.p0_i.xyz;
    let len2 = dot(L, L);
    if (len2 < 1e-24) { return vec3<f32>(0.0); }
    let len = sqrt(len2);
    let rw = max(s.p1_r.w, 1e-7);
    let a = pos - s.p0_i.xyz;
    let b = pos - s.p1_r.xyz;
    let la = max(length(a), rw);
    let lb = max(length(b), rw);
    let cr = cross(L, a);
    let d2 = dot(cr, cr) / len2;
    let denom = len * max(d2, rw * rw);
    let cos1 = dot(L, a) / (len * la);
    let cos2 = dot(L, b) / (len * lb);
    return (MU0_4PI * s.p0_i.w * (cos1 - cos2) / denom) * cr;
}

// Exact finite-segment magnetic vector potential A(pos)
fn seg_a(pos: vec3<f32>, s: Seg) -> vec3<f32> {
    let L = s.p1_r.xyz - s.p0_i.xyz;
    let len = length(L);
    if (len < 1e-12) { return vec3<f32>(0.0); }
    let rw = max(s.p1_r.w, 1e-7);
    let ra = length(pos - s.p0_i.xyz);
    let rb = length(pos - s.p1_r.xyz);
    let gmd = 0.77880078 * rw;
    let num = ra + rb + len;
    let den = max(ra + rb - len, 2.0 * gmd * gmd / max(len, gmd));
    let log_term = log(max(num / den, 1.0));
    return (MU0_4PI * s.p0_i.w * log_term / len) * L;
}

@compute @workgroup_size(256)
fn eval_field(@builtin(global_invocation_id) gid: vec3<u32>) {
    let idx = gid.x;
    if (idx >= wp.n_probes) { return; }
    let pos = probes[idx].xyz;
    var b_sum = wp.b_ext.xyz;
    var a_sum = vec3<f32>(0.0);
    for (var k = 0u; k < wp.n_segs; k = k + 1u) {
        let s = segs[k];
        b_sum = b_sum + seg_b(pos, s);
        a_sum = a_sum + seg_a(pos, s);
    }
    out_b[idx] = vec4<f32>(b_sum, length(b_sum));
    out_a[idx] = vec4<f32>(a_sum, length(a_sum));
}

// 3-point Gauss-Legendre Neumann integral of segment p against all segments q, accumulated per coil c_q
@compute @workgroup_size(128)
fn eval_inductance(@builtin(global_invocation_id) gid: vec3<u32>) {
    let p = gid.x;
    if (p >= wp.n_segs) { return; }
    let sp = segs[p];
    let Lp = sp.p1_r.xyz - sp.p0_i.xyz;
    let lp = length(Lp);
    if (lp < 1e-12) { return; }
    let rp = max(sp.p1_r.w, 1e-7);
    let cp = u32(sp.tag.x + 0.5);

    // 3-point Gauss-Legendre nodes & weights on [0, 1]
    let xi = array<f32, 3>(0.11270167, 0.5, 0.88729833);
    let wi = array<f32, 3>(0.27777778, 0.44444444, 0.27777778);

    for (var c = 0u; c < wp.n_coils; c = c + 1u) {
        seg_l[p * wp.n_coils + c] = 0.0;
    }

    for (var q = 0u; q < wp.n_segs; q = q + 1u) {
        let sq = segs[q];
        let cq = u32(sq.tag.x + 0.5);
        var contrib: f32 = 0.0;
        if (p == q) {
            // Exact Rosa/Grover self-inductance of straight solid round wire segment (includes internal flux +0.25)
            contrib = 2.0 * MU0_4PI * lp * (log(max(2.0 * lp / rp, 1.001)) - 0.75);
        } else {
            let Lq = sq.p1_r.xyz - sq.p0_i.xyz;
            let lq = length(Lq);
            if (lq > 1e-12) {
                let d = dot(Lp, Lq) / lq; // |Lp| cos(theta)
                if (abs(d) > 1e-16) {
                    let gmd = 0.77880078 * max(rp, sq.p1_r.w);
                    var integ: f32 = 0.0;
                    for (var g = 0u; g < 3u; g = g + 1u) {
                        let pt = sp.p0_i.xyz + xi[g] * Lp;
                        let ra = length(pt - sq.p0_i.xyz);
                        let rb = length(pt - sq.p1_r.xyz);
                        let num = ra + rb + lq;
                        let den = max(ra + rb - lq, 2.0 * gmd * gmd / max(lq, gmd));
                        integ = integ + wi[g] * log(max(num / den, 1.0));
                    }
                    contrib = MU0_4PI * d * integ;
                }
            }
        }
        seg_l[p * wp.n_coils + cq] = seg_l[p * wp.n_coils + cq] + contrib;
    }
    let _unused = cp;
}

// 3-point Gauss-Legendre Lorentz force & torque on each segment p from all other coils + B_ext
@compute @workgroup_size(128)
fn eval_force(@builtin(global_invocation_id) gid: vec3<u32>) {
    let p = gid.x;
    if (p >= wp.n_segs) { return; }
    let sp = segs[p];
    let Lp = sp.p1_r.xyz - sp.p0_i.xyz;
    let cp = u32(sp.tag.x + 0.5);
    let ip = sp.p0_i.w;

    let xi = array<f32, 3>(0.11270167, 0.5, 0.88729833);
    let wi = array<f32, 3>(0.27777778, 0.44444444, 0.27777778);

    var f_tot = vec3<f32>(0.0);
    var t_tot = vec3<f32>(0.0);
    for (var g = 0u; g < 3u; g = g + 1u) {
        let pt = sp.p0_i.xyz + xi[g] * Lp;
        var b_here = wp.b_ext.xyz;
        for (var q = 0u; q < wp.n_segs; q = q + 1u) {
            let sq = segs[q];
            if (u32(sq.tag.x + 0.5) != cp) {
                b_here = b_here + seg_b(pt, sq);
            }
        }
        let df = (wi[g] * ip) * cross(Lp, b_here);
        f_tot = f_tot + df;
        t_tot = t_tot + cross(pt - wp.origin.xyz, df);
    }
    seg_force[p] = vec4<f32>(f_tot, 0.0);
    seg_torque[p] = vec4<f32>(t_tot, 0.0);
}
"#;

#[derive(Serialize)]
struct WiresOut {
    ok: bool,
    n_segs: u32,
    n_probes: u32,
    n_coils: u32,
    inductance_matrix: Vec<Vec<f64>>,
    forces: Vec<[f64; 3]>,
    torques: Vec<[f64; 3]>,
    gpu_ms: f64,
    total_ms: f64,
    gpu: String,
    backend: String,
}

fn cmd_wires(dir: &Path) -> Result<(), String> {
    let t_total = Instant::now();
    let meta: WiresMeta = serde_json::from_str(&fs::read_to_string(dir.join("meta.json")).map_err(|e| e.to_string())?)
        .map_err(|e| e.to_string())?;
    let segs_raw = read_f32_bin(&dir.join("segs.bin"))?;
    let probes_raw = if meta.n_probes > 0 { read_f32_bin(&dir.join("probes.bin"))? } else { vec![0.0f32; 4] };
    if segs_raw.len() != (meta.n_segs as usize) * 12 {
        return Err("segs.bin length mismatch (expected 12 f32 per segment)".into());
    }

    let gpu = Gpu::init()?;
    let shader = gpu.device.create_shader_module(wgpu::ShaderModuleDescriptor {
        label: Some("wires"),
        source: wgpu::ShaderSource::Wgsl(WIRES_WGSL.into()),
    });
    let bgl = gpu.device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
        label: None,
        entries: &[
            wgpu::BindGroupLayoutEntry { binding: 0, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 1, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: true }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 2, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: true }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 3, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 4, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 5, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 6, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 7, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
        ],
    });
    let pl = gpu.device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: None, bind_group_layouts: &[&bgl], push_constant_ranges: &[] });
    let mk_pipe = |entry: &str| {
        gpu.device.create_compute_pipeline(&wgpu::ComputePipelineDescriptor {
            label: Some(entry), layout: Some(&pl), module: &shader, entry_point: Some(entry), compilation_options: Default::default(), cache: None,
        })
    };
    let pipe_field = mk_pipe("eval_field");
    let pipe_ind = mk_pipe("eval_inductance");
    let pipe_force = mk_pipe("eval_force");

    let wp = WireParams {
        n_segs: meta.n_segs,
        n_probes: meta.n_probes,
        n_coils: meta.n_coils.max(1),
        _pad: 0,
        b_ext: [meta.b_ext[0], meta.b_ext[1], meta.b_ext[2], 0.0],
        origin: [meta.torque_origin[0], meta.torque_origin[1], meta.torque_origin[2], 0.0],
    };
    let n_probes_alloc = (meta.n_probes as usize).max(1);
    let n_segs_alloc = (meta.n_segs as usize).max(1);
    let n_coils = (meta.n_coils as usize).max(1);

    let buf_wp = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::bytes_of(&wp), usage: wgpu::BufferUsages::UNIFORM });
    let buf_segs = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&segs_raw), usage: wgpu::BufferUsages::STORAGE });
    let buf_probes = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&probes_raw), usage: wgpu::BufferUsages::STORAGE });
    let buf_b = gpu.device.create_buffer(&wgpu::BufferDescriptor { label: None, size: (n_probes_alloc * 16) as u64, usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC, mapped_at_creation: false });
    let buf_a = gpu.device.create_buffer(&wgpu::BufferDescriptor { label: None, size: (n_probes_alloc * 16) as u64, usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC, mapped_at_creation: false });
    let l_len = if meta.compute_inductance { n_segs_alloc * n_coils } else { 1 };
    let buf_l = gpu.device.create_buffer(&wgpu::BufferDescriptor { label: None, size: (l_len * 4) as u64, usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC, mapped_at_creation: false });
    let f_len = if meta.compute_force { n_segs_alloc } else { 1 };
    let buf_f = gpu.device.create_buffer(&wgpu::BufferDescriptor { label: None, size: (f_len * 16) as u64, usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC, mapped_at_creation: false });
    let buf_t = gpu.device.create_buffer(&wgpu::BufferDescriptor { label: None, size: (f_len * 16) as u64, usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC, mapped_at_creation: false });

    let bg = gpu.device.create_bind_group(&wgpu::BindGroupDescriptor {
        label: None, layout: &bgl,
        entries: &[
            wgpu::BindGroupEntry { binding: 0, resource: buf_wp.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 1, resource: buf_segs.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 2, resource: buf_probes.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 3, resource: buf_b.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 4, resource: buf_a.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 5, resource: buf_l.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 6, resource: buf_f.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 7, resource: buf_t.as_entire_binding() },
        ],
    });

    let t_gpu = Instant::now();
    let mut enc = gpu.device.create_command_encoder(&Default::default());
    if meta.n_probes > 0 {
        let mut pass = enc.begin_compute_pass(&Default::default());
        pass.set_pipeline(&pipe_field);
        pass.set_bind_group(0, &bg, &[]);
        pass.dispatch_workgroups((meta.n_probes + 255) / 256, 1, 1);
    }
    if meta.compute_inductance && meta.n_segs > 0 {
        let mut pass = enc.begin_compute_pass(&Default::default());
        pass.set_pipeline(&pipe_ind);
        pass.set_bind_group(0, &bg, &[]);
        pass.dispatch_workgroups((meta.n_segs + 127) / 128, 1, 1);
    }
    if meta.compute_force && meta.n_segs > 0 {
        let mut pass = enc.begin_compute_pass(&Default::default());
        pass.set_pipeline(&pipe_force);
        pass.set_bind_group(0, &bg, &[]);
        pass.dispatch_workgroups((meta.n_segs + 127) / 128, 1, 1);
    }
    gpu.queue.submit(Some(enc.finish()));
    let _ = gpu.device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None });
    let gpu_ms = t_gpu.elapsed().as_secs_f64() * 1e3;

    if meta.n_probes > 0 {
        let b_out = gpu.read_buf::<f32>(&buf_b, (meta.n_probes as usize) * 4);
        let a_out = gpu.read_buf::<f32>(&buf_a, (meta.n_probes as usize) * 4);
        fs::write(dir.join("B.bin"), bytemuck::cast_slice(&b_out)).map_err(|e| e.to_string())?;
        fs::write(dir.join("A.bin"), bytemuck::cast_slice(&a_out)).map_err(|e| e.to_string())?;
    }

    let mut l_mat = vec![vec![0.0f64; n_coils]; n_coils];
    if meta.compute_inductance && meta.n_segs > 0 {
        let seg_l = gpu.read_buf::<f32>(&buf_l, (meta.n_segs as usize) * n_coils);
        for p in 0..(meta.n_segs as usize) {
            let cp = (segs_raw[p * 12 + 8] + 0.5) as usize;
            if cp < n_coils {
                for cq in 0..n_coils {
                    l_mat[cp][cq] += seg_l[p * n_coils + cq] as f64;
                }
            }
        }
    }

    let mut forces = vec![[0.0f64; 3]; n_coils];
    let mut torques = vec![[0.0f64; 3]; n_coils];
    if meta.compute_force && meta.n_segs > 0 {
        let sf = gpu.read_buf::<f32>(&buf_f, (meta.n_segs as usize) * 4);
        let st = gpu.read_buf::<f32>(&buf_t, (meta.n_segs as usize) * 4);
        for p in 0..(meta.n_segs as usize) {
            let cp = (segs_raw[p * 12 + 8] + 0.5) as usize;
            if cp < n_coils {
                for k in 0..3 {
                    forces[cp][k] += sf[p * 4 + k] as f64;
                    torques[cp][k] += st[p * 4 + k] as f64;
                }
            }
        }
    }

    let out = WiresOut {
        ok: true,
        n_segs: meta.n_segs,
        n_probes: meta.n_probes,
        n_coils: meta.n_coils,
        inductance_matrix: l_mat,
        forces,
        torques,
        gpu_ms,
        total_ms: t_total.elapsed().as_secs_f64() * 1e3,
        gpu: gpu.adapter_name,
        backend: gpu.backend_name,
    };
    println!("{}", serde_json::to_string(&out).unwrap());
    Ok(())
}

// =================================================================================================
// 2. 3D FERROMAGNETIC IRON-CORE MAGNETOSTATICS ON GPU (Exact Two-Step Reduced Scalar Potential + PCG)
// =================================================================================================

#[derive(Deserialize)]
struct Mag3dMeta {
    nx: u32,
    ny: u32,
    nz: u32,
    dx: f32,
    steps: u32,
    #[serde(default = "default_sor_omega")]
    omega: f32,
    #[serde(default)]
    nonlinear_iters: u32,
    #[serde(default = "default_bsat")]
    b_sat: f32,
    #[serde(default)]
    has_hs_file: bool,
}
fn default_sor_omega() -> f32 { 1.80 }
fn default_bsat() -> f32 { 1.85 }

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct MagParams {
    nx: u32,
    ny: u32,
    nz: u32,
    n_tot: u32,
    dx: f32,
    omega: f32,
    b_sat: f32,
    flag: u32, // parity for SOR, or do_sat flag for B/saturation pass
}

const MAG3D_WGSL: &str = r#"
struct MagParams {
    nx: u32,
    ny: u32,
    nz: u32,
    n_tot: u32,
    dx: f32,
    omega: f32,
    b_sat: f32,
    flag: u32,
}
@group(0) @binding(0) var<uniform> mp: MagParams;
@group(0) @binding(1) var<storage, read> j_src: array<vec4<f32>>;        // (Jx, Jy, Jz, mu_r0)
@group(0) @binding(2) var<storage, read_write> mu_cur: array<f32>;       // current relative permeability mu_r(r)
@group(0) @binding(3) var<storage, read_write> a_vec: array<vec4<f32>>;  // air vector potential A_s
@group(0) @binding(4) var<storage, read_write> h_src: array<vec4<f32>>;  // source field H_s = curl(A_s)/mu0 (or wire Biot-Savart)
@group(0) @binding(5) var<storage, read_write> b_vec: array<vec4<f32>>;  // total B = (Bx, By, Bz, |B|)

const MU0: f32 = 1.2566370614e-6;

fn idx3(x: u32, y: u32, z: u32) -> u32 {
    return (z * mp.ny + y) * mp.nx + x;
}

// Step 1a: Uniform-air Red-Black SOR for -laplacian(A_s) = mu0 * J (fast O(N) convergence since mu_r = 1 everywhere)
@compute @workgroup_size(8, 8, 4)
fn air_sor(@builtin(global_invocation_id) g: vec3<u32>) {
    if (g.x == 0u || g.y == 0u || g.z == 0u || g.x + 1u >= mp.nx || g.y + 1u >= mp.ny || g.z + 1u >= mp.nz) {
        return;
    }
    if (((g.x + g.y + g.z) & 1u) != mp.flag) { return; }
    let id = idx3(g.x, g.y, g.z);
    let sum_nbr = a_vec[idx3(g.x - 1u, g.y, g.z)].xyz + a_vec[idx3(g.x + 1u, g.y, g.z)].xyz
                + a_vec[idx3(g.x, g.y - 1u, g.z)].xyz + a_vec[idx3(g.x, g.y + 1u, g.z)].xyz
                + a_vec[idx3(g.x, g.y, g.z - 1u)].xyz + a_vec[idx3(g.x, g.y, g.z + 1u)].xyz;
    let a_gs = (sum_nbr + (MU0 * mp.dx * mp.dx) * j_src[id].xyz) * (1.0 / 6.0);
    let a_old = a_vec[id].xyz;
    a_vec[id] = vec4<f32>(a_old + mp.omega * (a_gs - a_old), 0.0);
}

// Step 1b: H_s = curl(A_s) / mu0 and air B = mu0 * H_s
@compute @workgroup_size(8, 8, 4)
fn curl_air_hs(@builtin(global_invocation_id) g: vec3<u32>) {
    if (g.x == 0u || g.y == 0u || g.z == 0u || g.x + 1u >= mp.nx || g.y + 1u >= mp.ny || g.z + 1u >= mp.nz) {
        return;
    }
    let id = idx3(g.x, g.y, g.z);
    let inv2dx = 0.5 / mp.dx;
    let apx = a_vec[idx3(g.x + 1u, g.y, g.z)].xyz;
    let amx = a_vec[idx3(g.x - 1u, g.y, g.z)].xyz;
    let apy = a_vec[idx3(g.x, g.y + 1u, g.z)].xyz;
    let amy = a_vec[idx3(g.x, g.y - 1u, g.z)].xyz;
    let apz = a_vec[idx3(g.x, g.y, g.z + 1u)].xyz;
    let amz = a_vec[idx3(g.x, g.y, g.z - 1u)].xyz;

    let bx = (apy.z - amy.z - (apz.y - amz.y)) * inv2dx;
    let by = (apz.x - amz.x - (apx.z - amx.z)) * inv2dx;
    let bz = (apx.y - amx.y - (apy.x - amy.x)) * inv2dx;
    let b = vec3<f32>(bx, by, bz);
    h_src[id] = vec4<f32>(b / MU0, 0.0);
    b_vec[id] = vec4<f32>(b, length(b));
}
"#;

// Step 2: Zero-sync GPU Jacobi-PCG for exact 3D reduced magnetic scalar potential:
// -div(mu_r * grad(phi_m)) = -div((mu_r - 1) * H_s)  (conservative harmonic face permeability!)
const MAG_PCG_WGSL: &str = r#"
struct MagParams {
    nx: u32,
    ny: u32,
    nz: u32,
    n_tot: u32,
    dx: f32,
    omega: f32,
    b_sat: f32,
    flag: u32,
}
@group(0) @binding(0) var<uniform> mp: MagParams;
@group(0) @binding(1) var<storage, read> j_src: array<vec4<f32>>;         // .w = mu_r0
@group(0) @binding(2) var<storage, read_write> mu_cur: array<f32>;        // current mu_r
@group(0) @binding(3) var<storage, read> h_src: array<vec4<f32>>;         // H_s
@group(0) @binding(4) var<storage, read_write> phi: array<f32>;           // scalar potential phi_m
@group(0) @binding(5) var<storage, read_write> r_vec: array<f32>;         // residual r
@group(0) @binding(6) var<storage, read_write> z_vec: array<f32>;         // preconditioned z = r / diag
@group(0) @binding(7) var<storage, read_write> p_vec: array<f32>;         // search direction p
@group(0) @binding(8) var<storage, read_write> ap_vec: array<f32>;        // A * p
@group(0) @binding(9) var<storage, read_write> diag_v: array<f32>;        // diagonal of A
@group(0) @binding(10) var<storage, read_write> partials: array<f32>;     // workgroup dot partials
@group(0) @binding(11) var<storage, read_write> scalars: array<f32>;      // [0]=rz_old, [1]=alpha, [2]=beta, [3]=rz_new
@group(0) @binding(12) var<storage, read_write> b_vec: array<vec4<f32>>;  // total B = (Bx, By, Bz, |B|)

const MU0: f32 = 1.2566370614e-6;

fn idx3(x: u32, y: u32, z: u32) -> u32 {
    return (z * mp.ny + y) * mp.nx + x;
}

fn harm(a: f32, b: f32) -> f32 {
    return 2.0 * a * b / max(a + b, 1e-12);
}

fn is_interior(x: u32, y: u32, z: u32) -> bool {
    return x > 0u && y > 0u && z > 0u && x + 1u < mp.nx && y + 1u < mp.ny && z + 1u < mp.nz;
}

fn apply_a(id: u32, x: u32, y: u32, z: u32, v: f32, use_phi: bool) -> f32 {
    let mc = mu_cur[id];
    let ixm = idx3(x - 1u, y, z); let ixp = idx3(x + 1u, y, z);
    let iym = idx3(x, y - 1u, z); let iyp = idx3(x, y + 1u, z);
    let izm = idx3(x, y, z - 1u); let izp = idx3(x, y, z + 1u);
    let cxm = harm(mc, mu_cur[ixm]); let cxp = harm(mc, mu_cur[ixp]);
    let cym = harm(mc, mu_cur[iym]); let cyp = harm(mc, mu_cur[iyp]);
    let czm = harm(mc, mu_cur[izm]); let czp = harm(mc, mu_cur[izp]);
    if (use_phi) {
        return (cxm + cxp + cym + cyp + czm + czp) * v
             - cxm * phi[ixm] - cxp * phi[ixp]
             - cym * phi[iym] - cyp * phi[iyp]
             - czm * phi[izm] - czp * phi[izp];
    }
    return (cxm + cxp + cym + cyp + czm + czp) * v
         - cxm * p_vec[ixm] - cxp * p_vec[ixp]
         - cym * p_vec[iym] - cyp * p_vec[iyp]
         - czm * p_vec[izm] - czp * p_vec[izp];
}

// Initialize r = rhs - A*phi, z = r / diag, p = z, and diagonal
@compute @workgroup_size(8, 8, 4)
fn pcg_init(@builtin(global_invocation_id) g: vec3<u32>) {
    if (g.x >= mp.nx || g.y >= mp.ny || g.z >= mp.nz) { return; }
    let id = idx3(g.x, g.y, g.z);
    if (!is_interior(g.x, g.y, g.z)) {
        phi[id] = 0.0; r_vec[id] = 0.0; z_vec[id] = 0.0; p_vec[id] = 0.0; diag_v[id] = 1.0;
        return;
    }
    let mc = mu_cur[id];
    let ixm = idx3(g.x - 1u, g.y, g.z); let ixp = idx3(g.x + 1u, g.y, g.z);
    let iym = idx3(g.x, g.y - 1u, g.z); let iyp = idx3(g.x, g.y + 1u, g.z);
    let izm = idx3(g.x, g.y, g.z - 1u); let izp = idx3(g.x, g.y, g.z + 1u);

    let cxm = harm(mc, mu_cur[ixm]); let cxp = harm(mc, mu_cur[ixp]);
    let cym = harm(mc, mu_cur[iym]); let cyp = harm(mc, mu_cur[iyp]);
    let czm = harm(mc, mu_cur[izm]); let czp = harm(mc, mu_cur[izp]);

    let d = cxm + cxp + cym + cyp + czm + czp;
    diag_v[id] = max(d, 1e-12);

    let hc = h_src[id].xyz;
    let rhs = mp.dx * (
        cxm * 0.5 * (hc.x + h_src[ixm].x) - cxp * 0.5 * (hc.x + h_src[ixp].x)
      + cym * 0.5 * (hc.y + h_src[iym].y) - cyp * 0.5 * (hc.y + h_src[iyp].y)
      + czm * 0.5 * (hc.z + h_src[izm].z) - czp * 0.5 * (hc.z + h_src[izp].z)
    );
    let ap0 = apply_a(id, g.x, g.y, g.z, phi[id], true);
    let r0 = rhs - ap0;
    let z0 = r0 / max(d, 1e-12);
    r_vec[id] = r0;
    z_vec[id] = z0;
    p_vec[id] = z0;
}

var<workgroup> wg_sum: array<f32, 256>;

// Dot product reduction kernel: flag=0 -> r.z into scalars[0], flag=1 -> p.Ap -> alpha, flag=2 -> r.z -> beta
@compute @workgroup_size(256)
fn dot_reduce(@builtin(global_invocation_id) gid: vec3<u32>, @builtin(local_invocation_id) lid: vec3<u32>, @builtin(workgroup_id) wid: vec3<u32>) {
    let i = gid.x;
    var val: f32 = 0.0;
    if (i < mp.n_tot) {
        if (mp.flag == 1u) {
            val = p_vec[i] * ap_vec[i];
        } else {
            val = r_vec[i] * z_vec[i];
        }
    }
    wg_sum[lid.x] = val;
    workgroupBarrier();
    var stride = 128u;
    loop {
        if (stride == 0u) { break; }
        if (lid.x < stride) {
            wg_sum[lid.x] = wg_sum[lid.x] + wg_sum[lid.x + stride];
        }
        workgroupBarrier();
        stride = stride >> 1u;
    }
    if (lid.x == 0u) {
        partials[wid.x] = wg_sum[0];
    }
}

@compute @workgroup_size(256)
fn finalize_scalar(@builtin(local_invocation_id) lid: vec3<u32>) {
    let n_groups = (mp.n_tot + 255u) / 256u;
    var acc: f32 = 0.0;
    var k = lid.x;
    loop {
        if (k >= n_groups) { break; }
        acc = acc + partials[k];
        k = k + 256u;
    }
    wg_sum[lid.x] = acc;
    workgroupBarrier();
    var stride = 128u;
    loop {
        if (stride == 0u) { break; }
        if (lid.x < stride) {
            wg_sum[lid.x] = wg_sum[lid.x] + wg_sum[lid.x + stride];
        }
        workgroupBarrier();
        stride = stride >> 1u;
    }
    if (lid.x == 0u) {
        let total = wg_sum[0];
        if (mp.flag == 0u) {
            scalars[0] = total; // rz_old
            scalars[1] = 0.0;
            scalars[2] = 0.0;
        } else if (mp.flag == 1u) {
            let rz = scalars[0];
            scalars[1] = select(0.0, rz / total, abs(total) > 1e-30 && rz > 1e-30);
        } else {
            let rz_old = scalars[0];
            let rz_new = total;
            scalars[2] = select(0.0, rz_new / rz_old, abs(rz_old) > 1e-30);
            scalars[0] = rz_new;
            scalars[3] = rz_new;
        }
    }
}

@compute @workgroup_size(8, 8, 4)
fn pcg_spmv(@builtin(global_invocation_id) g: vec3<u32>) {
    if (g.x >= mp.nx || g.y >= mp.ny || g.z >= mp.nz) { return; }
    let id = idx3(g.x, g.y, g.z);
    if (!is_interior(g.x, g.y, g.z)) { ap_vec[id] = 0.0; return; }
    ap_vec[id] = apply_a(id, g.x, g.y, g.z, p_vec[id], false);
}

@compute @workgroup_size(256)
fn pcg_update_xr(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    if (i >= mp.n_tot) { return; }
    let alpha = scalars[1];
    phi[i] = phi[i] + alpha * p_vec[i];
    let rn = r_vec[i] - alpha * ap_vec[i];
    r_vec[i] = rn;
    z_vec[i] = rn / diag_v[i];
}

@compute @workgroup_size(256)
fn pcg_update_p(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    if (i >= mp.n_tot) { return; }
    let beta = scalars[2];
    p_vec[i] = z_vec[i] + beta * p_vec[i];
}

// Compute exact face-conservative total B = mu0 * mu_f * (H_s - grad(phi_m)) and optional nonlinear B-H saturation update
@compute @workgroup_size(8, 8, 4)
fn eval_b_and_sat(@builtin(global_invocation_id) g: vec3<u32>) {
    if (g.x >= mp.nx || g.y >= mp.ny || g.z >= mp.nz) { return; }
    let id = idx3(g.x, g.y, g.z);
    if (!is_interior(g.x, g.y, g.z)) { b_vec[id] = vec4<f32>(0.0); return; }

    let mc = mu_cur[id];
    let pc = phi[id];
    let hc = h_src[id].xyz;
    let invdx = 1.0 / mp.dx;

    let ixm = idx3(g.x - 1u, g.y, g.z); let ixp = idx3(g.x + 1u, g.y, g.z);
    let iym = idx3(g.x, g.y - 1u, g.z); let iyp = idx3(g.x, g.y + 1u, g.z);
    let izm = idx3(g.x, g.y, g.z - 1u); let izp = idx3(g.x, g.y, g.z + 1u);

    let bxp = MU0 * harm(mc, mu_cur[ixp]) * (0.5 * (hc.x + h_src[ixp].x) - (phi[ixp] - pc) * invdx);
    let bxm = MU0 * harm(mc, mu_cur[ixm]) * (0.5 * (hc.x + h_src[ixm].x) - (pc - phi[ixm]) * invdx);
    let byp = MU0 * harm(mc, mu_cur[iyp]) * (0.5 * (hc.y + h_src[iyp].y) - (phi[iyp] - pc) * invdx);
    let bym = MU0 * harm(mc, mu_cur[iym]) * (0.5 * (hc.y + h_src[iym].y) - (pc - phi[iym]) * invdx);
    let bzp = MU0 * harm(mc, mu_cur[izp]) * (0.5 * (hc.z + h_src[izp].z) - (phi[izp] - pc) * invdx);
    let bzm = MU0 * harm(mc, mu_cur[izm]) * (0.5 * (hc.z + h_src[izm].z) - (pc - phi[izm]) * invdx);

    let b = vec3<f32>(0.5 * (bxp + bxm), 0.5 * (byp + bym), 0.5 * (bzp + bzm));
    let bmag = length(b);
    b_vec[id] = vec4<f32>(b, bmag);

    // Exact inverted Froehlich steel saturation: B = mu0*H + B_sat * chi0*mu0*H / (B_sat + chi0*mu0*H)
    // Solving quadratic for x = mu0*H(B) gives rock-solid convergence in 5-6 Picard rounds!
    let mur0 = j_src[id].w;
    if (mp.flag == 1u && mur0 > 1.5 && mp.b_sat > 0.05) {
        let chi0 = mur0 - 1.0;
        let bs = mp.b_sat;
        let p = bs * mur0 - chi0 * bmag;
        let disc = sqrt(max(p * p + 4.0 * chi0 * bs * bmag, 0.0));
        let x = select((-p + disc) / (2.0 * chi0), (2.0 * bs * bmag) / max(p + disc, 1e-12), p > 0.0);
        let mu_new = clamp(bmag / max(x, 1e-12), 1.0, mur0);
        let nu_old = 1.0 / max(mc, 1.0);
        let nu_new = 1.0 / max(mu_new, 1.0);
        mu_cur[id] = 1.0 / (0.45 * nu_old + 0.55 * nu_new);
    }
}
"#;

fn cmd_mag3d(dir: &Path) -> Result<(), String> {
    let t0 = Instant::now();
    let meta: Mag3dMeta = serde_json::from_str(&fs::read_to_string(dir.join("meta.json")).map_err(|e| e.to_string())?)
        .map_err(|e| e.to_string())?;
    let n = (meta.nx as usize) * (meta.ny as usize) * (meta.nz as usize);
    let j_src = read_f32_bin(&dir.join("j_mur.bin"))?; // 4 f32 per cell: (Jx, Jy, Jz, mu_r0)
    if j_src.len() != 4 * n {
        return Err("j_mur.bin size mismatch".into());
    }
    let mu_init: Vec<f32> = (0..n).map(|i| j_src[4 * i + 3].max(1.0)).collect();
    let has_ferro = mu_init.iter().any(|&m| m > 1.001);
    let hs_init = if meta.has_hs_file && dir.join("hs.bin").is_file() {
        read_f32_bin(&dir.join("hs.bin"))?
    } else {
        vec![0.0f32; 4 * n]
    };

    let gpu = Gpu::init()?;
    let (gx, gy, gz) = ((meta.nx + 7) / 8, (meta.ny + 7) / 8, (meta.nz + 3) / 4);
    let g1d = ((n as u32) + 255) / 256;

    let buf_j = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&j_src), usage: wgpu::BufferUsages::STORAGE });
    let buf_mu = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&mu_init), usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC });
    let buf_a = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&vec![0.0f32; 4 * n]), usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC });
    let buf_hs = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&hs_init), usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC });
    let buf_b = gpu.device.create_buffer(&wgpu::BufferDescriptor { label: None, size: (4 * n * 4) as u64, usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC, mapped_at_creation: false });

    let mk_mp = |flag: u32| MagParams { nx: meta.nx, ny: meta.ny, nz: meta.nz, n_tot: n as u32, dx: meta.dx, omega: meta.omega, b_sat: meta.b_sat, flag };
    let buf_p0 = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::bytes_of(&mk_mp(0)), usage: wgpu::BufferUsages::UNIFORM });
    let buf_p1 = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::bytes_of(&mk_mp(1)), usage: wgpu::BufferUsages::UNIFORM });
    let buf_p2 = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::bytes_of(&mk_mp(2)), usage: wgpu::BufferUsages::UNIFORM });

    let t_gpu = Instant::now();

    // Step 1: Compute air source field H_s from J (unless pre-supplied from real 3D wires!)
    if !meta.has_hs_file {
        let sh1 = gpu.device.create_shader_module(wgpu::ShaderModuleDescriptor { label: Some("mag3d_air"), source: wgpu::ShaderSource::Wgsl(MAG3D_WGSL.into()) });
        let bgl1 = gpu.device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: None,
            entries: &[
                wgpu::BindGroupLayoutEntry { binding: 0, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None }, count: None },
                wgpu::BindGroupLayoutEntry { binding: 1, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: true }, has_dynamic_offset: false, min_binding_size: None }, count: None },
                wgpu::BindGroupLayoutEntry { binding: 2, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
                wgpu::BindGroupLayoutEntry { binding: 3, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
                wgpu::BindGroupLayoutEntry { binding: 4, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
                wgpu::BindGroupLayoutEntry { binding: 5, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            ],
        });
        let pl1 = gpu.device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: None, bind_group_layouts: &[&bgl1], push_constant_ranges: &[] });
        let pipe_air = gpu.device.create_compute_pipeline(&wgpu::ComputePipelineDescriptor { label: Some("air_sor"), layout: Some(&pl1), module: &sh1, entry_point: Some("air_sor"), compilation_options: Default::default(), cache: None });
        let pipe_hs = gpu.device.create_compute_pipeline(&wgpu::ComputePipelineDescriptor { label: Some("curl_air_hs"), layout: Some(&pl1), module: &sh1, entry_point: Some("curl_air_hs"), compilation_options: Default::default(), cache: None });
        let mk_bg1 = |bp: &wgpu::Buffer| gpu.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: None, layout: &bgl1,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: bp.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 1, resource: buf_j.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 2, resource: buf_mu.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 3, resource: buf_a.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 4, resource: buf_hs.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 5, resource: buf_b.as_entire_binding() },
            ],
        });
        let bg1_0 = mk_bg1(&buf_p0);
        let bg1_1 = mk_bg1(&buf_p1);
        let air_sweeps = meta.steps.clamp(220, 600);
        let mut done = 0u32;
        while done < air_sweeps {
            let chunk = (air_sweeps - done).min(100);
            let mut enc = gpu.device.create_command_encoder(&Default::default());
            for _ in 0..chunk {
                let mut pass = enc.begin_compute_pass(&Default::default());
                pass.set_pipeline(&pipe_air);
                pass.set_bind_group(0, &bg1_0, &[]);
                pass.dispatch_workgroups(gx, gy, gz);
                pass.set_bind_group(0, &bg1_1, &[]);
                pass.dispatch_workgroups(gx, gy, gz);
            }
            gpu.queue.submit(Some(enc.finish()));
            let _ = gpu.device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None });
            done += chunk;
        }
        let mut enc = gpu.device.create_command_encoder(&Default::default());
        {
            let mut pass = enc.begin_compute_pass(&Default::default());
            pass.set_pipeline(&pipe_hs);
            pass.set_bind_group(0, &bg1_0, &[]);
            pass.dispatch_workgroups(gx, gy, gz);
        }
        gpu.queue.submit(Some(enc.finish()));
        let _ = gpu.device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None });
    }

    // Step 2: Exact ferromagnetic core magnetization via GPU Jacobi-PCG on reduced scalar potential phi_m
    if has_ferro {
        let sh2 = gpu.device.create_shader_module(wgpu::ShaderModuleDescriptor { label: Some("mag_pcg"), source: wgpu::ShaderSource::Wgsl(MAG_PCG_WGSL.into()) });
        let ro_entry = |b: u32| wgpu::BindGroupLayoutEntry { binding: b, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: true }, has_dynamic_offset: false, min_binding_size: None }, count: None };
        let rw_entry = |b: u32| wgpu::BindGroupLayoutEntry { binding: b, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None };
        let bgl2 = gpu.device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: None,
            entries: &[
                wgpu::BindGroupLayoutEntry { binding: 0, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None }, count: None },
                ro_entry(1), rw_entry(2), ro_entry(3), rw_entry(4), rw_entry(5), rw_entry(6),
                rw_entry(7), rw_entry(8), rw_entry(9), rw_entry(10), rw_entry(11), rw_entry(12),
            ],
        });
        let pl2 = gpu.device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: None, bind_group_layouts: &[&bgl2], push_constant_ranges: &[] });
        let mk_p = |entry: &str| gpu.device.create_compute_pipeline(&wgpu::ComputePipelineDescriptor { label: Some(entry), layout: Some(&pl2), module: &sh2, entry_point: Some(entry), compilation_options: Default::default(), cache: None });
        let pipe_init = mk_p("pcg_init");
        let pipe_dot = mk_p("dot_reduce");
        let pipe_fin = mk_p("finalize_scalar");
        let pipe_spmv = mk_p("pcg_spmv");
        let pipe_xr = mk_p("pcg_update_xr");
        let pipe_up = mk_p("pcg_update_p");
        let pipe_bsat = mk_p("eval_b_and_sat");

        let zeros_n = vec![0.0f32; n];
        let mk_f32_buf = |sz: usize| gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&vec![0.0f32; sz.max(4)]), usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC });
        let buf_phi = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&zeros_n), usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC });
        let buf_r = mk_f32_buf(n);
        let buf_z = mk_f32_buf(n);
        let buf_p = mk_f32_buf(n);
        let buf_ap = mk_f32_buf(n);
        let buf_diag = mk_f32_buf(n);
        let buf_part = mk_f32_buf(g1d as usize);
        let buf_scal = mk_f32_buf(4);

        let mk_bg2 = |bp: &wgpu::Buffer| gpu.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: None, layout: &bgl2,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: bp.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 1, resource: buf_j.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 2, resource: buf_mu.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 3, resource: buf_hs.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 4, resource: buf_phi.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 5, resource: buf_r.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 6, resource: buf_z.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 7, resource: buf_p.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 8, resource: buf_ap.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 9, resource: buf_diag.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 10, resource: buf_part.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 11, resource: buf_scal.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 12, resource: buf_b.as_entire_binding() },
            ],
        });
        let bg2_0 = mk_bg2(&buf_p0);
        let bg2_1 = mk_bg2(&buf_p1);
        let bg2_2 = mk_bg2(&buf_p2);

        let rounds = meta.nonlinear_iters.max(1);
        let pcg_iters = if rounds > 1 { (meta.steps / rounds).clamp(180, 500) } else { meta.steps.clamp(250, 1200) };

        for r in 0..rounds {
            // Init residual r = rhs - A*phi and rz_old
            let mut enc = gpu.device.create_command_encoder(&Default::default());
            {
                let mut pass = enc.begin_compute_pass(&Default::default());
                pass.set_pipeline(&pipe_init);
                pass.set_bind_group(0, &bg2_0, &[]);
                pass.dispatch_workgroups(gx, gy, gz);
                pass.set_pipeline(&pipe_dot);
                pass.set_bind_group(0, &bg2_0, &[]);
                pass.dispatch_workgroups(g1d, 1, 1);
                pass.set_pipeline(&pipe_fin);
                pass.set_bind_group(0, &bg2_0, &[]);
                pass.dispatch_workgroups(1, 1, 1);
            }
            gpu.queue.submit(Some(enc.finish()));

            // Batched zero-sync GPU PCG iterations!
            let mut done = 0u32;
            while done < pcg_iters {
                let chunk = (pcg_iters - done).min(50);
                let mut enc = gpu.device.create_command_encoder(&Default::default());
                for _ in 0..chunk {
                    let mut pass = enc.begin_compute_pass(&Default::default());
                    pass.set_pipeline(&pipe_spmv);
                    pass.set_bind_group(0, &bg2_0, &[]);
                    pass.dispatch_workgroups(gx, gy, gz);

                    pass.set_pipeline(&pipe_dot);
                    pass.set_bind_group(0, &bg2_1, &[]);
                    pass.dispatch_workgroups(g1d, 1, 1);

                    pass.set_pipeline(&pipe_fin);
                    pass.set_bind_group(0, &bg2_1, &[]);
                    pass.dispatch_workgroups(1, 1, 1);

                    pass.set_pipeline(&pipe_xr);
                    pass.set_bind_group(0, &bg2_0, &[]);
                    pass.dispatch_workgroups(g1d, 1, 1);

                    pass.set_pipeline(&pipe_dot);
                    pass.set_bind_group(0, &bg2_2, &[]);
                    pass.dispatch_workgroups(g1d, 1, 1);

                    pass.set_pipeline(&pipe_fin);
                    pass.set_bind_group(0, &bg2_2, &[]);
                    pass.dispatch_workgroups(1, 1, 1);

                    pass.set_pipeline(&pipe_up);
                    pass.set_bind_group(0, &bg2_0, &[]);
                    pass.dispatch_workgroups(g1d, 1, 1);
                }
                gpu.queue.submit(Some(enc.finish()));
                let _ = gpu.device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None });
                done += chunk;
            }

            // Compute exact face-averaged total B and optionally update nonlinear steel permeability mu_r(|H|)
            let mut enc = gpu.device.create_command_encoder(&Default::default());
            {
                let mut pass = enc.begin_compute_pass(&Default::default());
                pass.set_pipeline(&pipe_bsat);
                pass.set_bind_group(0, if meta.nonlinear_iters > 0 && r + 1 < rounds { &bg2_1 } else { &bg2_0 }, &[]);
                pass.dispatch_workgroups(gx, gy, gz);
            }
            gpu.queue.submit(Some(enc.finish()));
            let _ = gpu.device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None });
        }
    }
    let gpu_ms = t_gpu.elapsed().as_secs_f64() * 1e3;

    let b_out = gpu.read_buf::<f32>(&buf_b, 4 * n);
    let mu_out = gpu.read_buf::<f32>(&buf_mu, n);
    let a_out = gpu.read_buf::<f32>(&buf_a, 4 * n);
    fs::write(dir.join("B.bin"), bytemuck::cast_slice(&b_out)).map_err(|e| e.to_string())?;
    fs::write(dir.join("A.bin"), bytemuck::cast_slice(&a_out)).map_err(|e| e.to_string())?;

    // Compute total magnetic energy Wm = 0.5 * sum(B^2 / (mu0 * mu_r)) * dx^3 and peak |B|
    let dv = (meta.dx as f64).powi(3);
    let mut wm = 0.0f64;
    let mut b_max = 0.0f64;
    for i in 0..n {
        let bm = b_out[4 * i + 3] as f64;
        if bm > b_max { b_max = bm; }
        wm += 0.5 * bm * bm / (MU0 * (mu_out[i] as f64).max(1.0)) * dv;
    }
    println!(
        "{{\"ok\":true,\"cells\":{},\"energy_j\":{:.9e},\"b_max_t\":{:.6},\"gpu_ms\":{:.2},\"total_ms\":{:.2},\"gpu\":{:?},\"backend\":{:?}}}",
        n, wm, b_max, gpu_ms, t0.elapsed().as_secs_f64() * 1e3, gpu.adapter_name, gpu.backend_name
    );
    Ok(())
}

// =================================================================================================
// 3. 3D FULL-WAVE MAXWELL YEE FDTD ENGINE ON GPU (Dielectrics, Tangential PEC, Local Mur ABC)
// =================================================================================================

fn de_pec_walls<'de, D>(deserializer: D) -> Result<u32, D::Error>
where
    D: serde::Deserializer<'de>,
{
    #[derive(Deserialize)]
    #[serde(untagged)]
    enum BoolOrU32 { B(bool), U(u32) }
    match BoolOrU32::deserialize(deserializer)? {
        BoolOrU32::B(true) => Ok(7),
        BoolOrU32::B(false) => Ok(0),
        BoolOrU32::U(v) => Ok(v),
    }
}

#[derive(Deserialize)]
struct FdtdMeta {
    nx: u32,
    ny: u32,
    nz: u32,
    dx: f32,
    dt: f32,
    steps: u32,
    #[serde(default, deserialize_with = "de_pec_walls")]
    pec_walls: u32, // bitmask: 1=PEC x-walls, 2=PEC y-walls, 4=PEC z-walls (7=closed cavity, 3=XY waveguide, 0=open Mur ABC)
    source_pos: [u32; 3],
    source_axis: u32, // 0=Ex, 1=Ey, 2=Ez
    source_kind: String, // "gaussian" or "sine" or "ricker"
    source_freq: f32,
    source_t0: f32,
    source_spread: f32,
    #[serde(default = "default_amp")]
    source_amp: f32,
    probes: Vec<[u32; 3]>,
    #[serde(default = "default_slice_axis")]
    slice_axis: i32,   // -1=disabled, 0=X(yz), 1=Y(xz), 2=Z(xy)
    #[serde(default)]
    slice_index: u32,
    #[serde(default)]
    slice_frames: u32,
}
fn default_amp() -> f32 { 1.0 }
fn default_slice_axis() -> i32 { -1 }

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct FdtdParams {
    nx: u32,
    ny: u32,
    nz: u32,
    step: u32,
    dx: f32,
    dt: f32,
    db: f32,       // dt / (mu0 * dx)
    mur_c: f32,    // fallback vacuum Mur coeff
    src_x: u32,
    src_y: u32,
    src_z: u32,
    src_axis: u32,
    src_val: f32,
    pec_walls: u32,
    n_probes: u32,
    _pad: u32,
}

const FDTD_WGSL: &str = r#"
struct FdtdParams {
    nx: u32,
    ny: u32,
    nz: u32,
    step: u32,
    dx: f32,
    dt: f32,
    db: f32,
    mur_c: f32,
    src_x: u32,
    src_y: u32,
    src_z: u32,
    src_axis: u32,
    src_val: f32,
    pec_walls: u32,
    n_probes: u32,
    _pad: u32,
}
// mat: vec4(ca, cb, is_pec, local_mur_c) where E_new = ca * E_old + cb * curl(H)
@group(0) @binding(0) var<uniform> fp: FdtdParams;
@group(0) @binding(1) var<storage, read> mat: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read_write> e_fld: array<vec4<f32>>;
@group(0) @binding(3) var<storage, read_write> h_fld: array<vec4<f32>>;
@group(0) @binding(4) var<storage, read_write> e_prev: array<vec4<f32>>;
@group(0) @binding(5) var<storage, read> probe_idx: array<u32>;
@group(0) @binding(6) var<storage, read_write> probe_out: array<vec4<f32>>;

fn idx3(x: u32, y: u32, z: u32) -> u32 {
    return (z * fp.ny + y) * fp.nx + x;
}

@compute @workgroup_size(8, 8, 4)
fn update_h(@builtin(global_invocation_id) g: vec3<u32>) {
    if (g.x + 1u >= fp.nx || g.y + 1u >= fp.ny || g.z + 1u >= fp.nz) { return; }
    let id = idx3(g.x, g.y, g.z);
    let e0 = e_fld[id].xyz;
    let ex1 = e_fld[idx3(g.x + 1u, g.y, g.z)].xyz;
    let ey1 = e_fld[idx3(g.x, g.y + 1u, g.z)].xyz;
    let ez1 = e_fld[idx3(g.x, g.y, g.z + 1u)].xyz;

    let curl_e_x = (ey1.z - e0.z) - (ez1.y - e0.y);
    let curl_e_y = (ez1.x - e0.x) - (ex1.z - e0.z);
    let curl_e_z = (ex1.y - e0.y) - (ey1.x - e0.x);

    let h0 = h_fld[id].xyz;
    h_fld[id] = vec4<f32>(h0 - fp.db * vec3<f32>(curl_e_x, curl_e_y, curl_e_z), 0.0);
}

// Exact Yee staggered E update: tangential PEC zeros ONLY tangential components while normal components remain free!
@compute @workgroup_size(8, 8, 4)
fn update_e(@builtin(global_invocation_id) g: vec3<u32>) {
    if (g.x >= fp.nx || g.y >= fp.ny || g.z >= fp.nz) { return; }
    let id = idx3(g.x, g.y, g.z);
    let old_e = e_fld[id];
    e_prev[id] = old_e;

    let m = mat[id];
    if (m.z > 0.5) {
        e_fld[id] = vec4<f32>(0.0);
        return;
    }

    let h0 = h_fld[id].xyz;
    let hxm = select(vec3<f32>(0.0), h_fld[idx3(g.x - 1u, g.y, g.z)].xyz, g.x > 0u);
    let hym = select(vec3<f32>(0.0), h_fld[idx3(g.x, g.y - 1u, g.z)].xyz, g.y > 0u);
    let hzm = select(vec3<f32>(0.0), h_fld[idx3(g.x, g.y, g.z - 1u)].xyz, g.z > 0u);

    let pec_x = (fp.pec_walls & 1u) != 0u;
    let pec_y = (fp.pec_walls & 2u) != 0u;
    let pec_z = (fp.pec_walls & 4u) != 0u;

    var en = old_e.xyz;

    // Ex lives on (x+0.5, y, z): tangential on y=0, ny-1 and z=0, nz-1
    if (g.y == 0u || g.y + 1u == fp.ny) {
        if (pec_y) { en.x = 0.0; }
    } else if (g.z == 0u || g.z + 1u == fp.nz) {
        if (pec_z) { en.x = 0.0; }
    } else if (g.x + 1u < fp.nx && (g.x > 0u || pec_x)) {
        let curl_h_x = (h0.z - hym.z) - (h0.y - hzm.y);
        en.x = m.x * old_e.x + m.y * curl_h_x;
    }

    // Ey lives on (x, y+0.5, z): tangential on x=0, nx-1 and z=0, nz-1
    if (g.x == 0u || g.x + 1u == fp.nx) {
        if (pec_x) { en.y = 0.0; }
    } else if (g.z == 0u || g.z + 1u == fp.nz) {
        if (pec_z) { en.y = 0.0; }
    } else if (g.y + 1u < fp.ny && (g.y > 0u || pec_y)) {
        let curl_h_y = (h0.x - hzm.x) - (h0.z - hxm.z);
        en.y = m.x * old_e.y + m.y * curl_h_y;
    }

    // Ez lives on (x, y, z+0.5): tangential on x=0, nx-1 and y=0, ny-1
    if (g.x == 0u || g.x + 1u == fp.nx) {
        if (pec_x) { en.z = 0.0; }
    } else if (g.y == 0u || g.y + 1u == fp.ny) {
        if (pec_y) { en.z = 0.0; }
    } else if (g.z + 1u < fp.nz && (g.z > 0u || pec_z)) {
        let curl_h_z = (h0.y - hxm.y) - (h0.x - hym.x);
        en.z = m.x * old_e.z + m.y * curl_h_z;
    }

    if (g.x == fp.src_x && g.y == fp.src_y && g.z == fp.src_z) {
        if (fp.src_axis == 0u) { en.x = en.x + fp.src_val; }
        else if (fp.src_axis == 1u) { en.y = en.y + fp.src_val; }
        else { en.z = en.z + fp.src_val; }
    }
    e_fld[id] = vec4<f32>(en, 0.0);
}

@compute @workgroup_size(8, 8, 4)
fn apply_mur(@builtin(global_invocation_id) g: vec3<u32>) {
    if (fp.pec_walls == 7u) { return; }
    if (g.x >= fp.nx || g.y >= fp.ny || g.z >= fp.nz) { return; }
    let id = idx3(g.x, g.y, g.z);
    if (mat[id].z > 0.5) { return; }

    let open_x = (fp.pec_walls & 1u) == 0u;
    let open_y = (fp.pec_walls & 2u) == 0u;
    let open_z = (fp.pec_walls & 4u) == 0u;

    var in_x = g.x;
    var in_y = g.y;
    var in_z = g.z;
    var is_bdy = false;
    if (open_x && g.x == 0u) { in_x = 1u; is_bdy = true; } else if (open_x && g.x + 1u == fp.nx) { in_x = fp.nx - 2u; is_bdy = true; }
    if (open_y && g.y == 0u) { in_y = 1u; is_bdy = true; } else if (open_y && g.y + 1u == fp.ny) { in_y = fp.ny - 2u; is_bdy = true; }
    if (open_z && g.z == 0u) { in_z = 1u; is_bdy = true; } else if (open_z && g.z + 1u == fp.nz) { in_z = fp.nz - 2u; is_bdy = true; }
    if (!is_bdy) { return; }

    let iid = idx3(in_x, in_y, in_z);
    let mc = mat[id].w;
    var e_new = e_prev[iid].xyz + mc * (e_fld[iid].xyz - e_prev[id].xyz);

    // Keep tangential PEC zero on any closed walls intersecting this open face (e.g. waveguide ends!)
    if (!open_x && (g.x == 0u || g.x + 1u == fp.nx)) { e_new.y = 0.0; e_new.z = 0.0; }
    if (!open_y && (g.y == 0u || g.y + 1u == fp.ny)) { e_new.x = 0.0; e_new.z = 0.0; }
    if (!open_z && (g.z == 0u || g.z + 1u == fp.nz)) { e_new.x = 0.0; e_new.y = 0.0; }
    e_fld[id] = vec4<f32>(e_new, 0.0);
}

@compute @workgroup_size(64)
fn sample_probes(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    if (i >= fp.n_probes) { return; }
    let cell = probe_idx[i];
    let e = e_fld[cell].xyz;
    let h = h_fld[cell].xyz;
    probe_out[fp.step * fp.n_probes + i] = vec4<f32>(e.x, e.y, e.z, length(h));
}
"#;

fn cmd_fdtd(dir: &Path) -> Result<(), String> {
    let t0 = Instant::now();
    let meta: FdtdMeta = serde_json::from_str(&fs::read_to_string(dir.join("meta.json")).map_err(|e| e.to_string())?)
        .map_err(|e| e.to_string())?;
    let n = (meta.nx as usize) * (meta.ny as usize) * (meta.nz as usize);
    // eps_sigma_pec.bin: 4 f32 per cell [eps_r, sigma, is_pec, 0]
    let raw_mat = read_f32_bin(&dir.join("mat.bin"))?;
    if raw_mat.len() != 4 * n {
        return Err("fdtd mat.bin size mismatch".into());
    }
    let dt = meta.dt as f64;
    let dx = meta.dx as f64;
    let mut mat_coeff = vec![0.0f32; 4 * n];
    for i in 0..n {
        let eps_r = (raw_mat[4 * i].max(1.0)) as f64;
        let eps = eps_r * EPS0;
        let sig = raw_mat[4 * i + 1].max(0.0) as f64;
        let pec = raw_mat[4 * i + 2];
        let denom = 1.0 + sig * dt / (2.0 * eps);
        let ca = (1.0 - sig * dt / (2.0 * eps)) / denom;
        let cb = (dt / (eps * dx)) / denom;
        let v_loc = C0 / eps_r.sqrt();
        let mur_loc = (v_loc * dt - dx) / (v_loc * dt + dx);
        mat_coeff[4 * i] = ca as f32;
        mat_coeff[4 * i + 1] = cb as f32;
        mat_coeff[4 * i + 2] = pec;
        mat_coeff[4 * i + 3] = mur_loc as f32;
    }

    let n_probes = meta.probes.len().max(1);
    let probe_indices: Vec<u32> = if meta.probes.is_empty() {
        vec![0]
    } else {
        meta.probes.iter().map(|&[x, y, z]| (z * meta.ny + y) * meta.nx + x).collect()
    };

    let gpu = Gpu::init()?;
    let shader = gpu.device.create_shader_module(wgpu::ShaderModuleDescriptor { label: Some("fdtd"), source: wgpu::ShaderSource::Wgsl(FDTD_WGSL.into()) });
    let bgl = gpu.device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
        label: None,
        entries: &[
            wgpu::BindGroupLayoutEntry { binding: 0, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 1, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: true }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 2, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 3, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 4, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 5, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: true }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 6, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
        ],
    });
    let pl = gpu.device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: None, bind_group_layouts: &[&bgl], push_constant_ranges: &[] });
    let mk_pipe = |entry: &str| {
        gpu.device.create_compute_pipeline(&wgpu::ComputePipelineDescriptor { label: Some(entry), layout: Some(&pl), module: &shader, entry_point: Some(entry), compilation_options: Default::default(), cache: None })
    };
    let pipe_h = mk_pipe("update_h");
    let pipe_e = mk_pipe("update_e");
    let pipe_mur = mk_pipe("apply_mur");
    let pipe_prb = mk_pipe("sample_probes");

    let db = (dt / (MU0 * dx)) as f32;
    let cdt = C0 * dt;
    let mur_c = ((cdt - dx) / (cdt + dx)) as f32;

    let zeros = vec![0.0f32; 4 * n];
    let p_init = FdtdParams {
        nx: meta.nx, ny: meta.ny, nz: meta.nz, step: 0, dx: meta.dx, dt: meta.dt, db, mur_c,
        src_x: meta.source_pos[0], src_y: meta.source_pos[1], src_z: meta.source_pos[2],
        src_axis: meta.source_axis, src_val: 0.0, pec_walls: meta.pec_walls,
        n_probes: meta.probes.len() as u32, _pad: 0,
    };
    let buf_p = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::bytes_of(&p_init), usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST });
    let buf_mat = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&mat_coeff), usage: wgpu::BufferUsages::STORAGE });
    let buf_e = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&zeros), usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC });
    let buf_h = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&zeros), usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC });
    let buf_ep = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&zeros), usage: wgpu::BufferUsages::STORAGE });
    let buf_pi = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&probe_indices), usage: wgpu::BufferUsages::STORAGE });
    let prb_total = (meta.steps as usize) * n_probes;
    let buf_po = gpu.device.create_buffer(&wgpu::BufferDescriptor { label: None, size: ((prb_total * 16) as u64).max(16), usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC, mapped_at_creation: false });

    let bg = gpu.device.create_bind_group(&wgpu::BindGroupDescriptor {
        label: None, layout: &bgl,
        entries: &[
            wgpu::BindGroupEntry { binding: 0, resource: buf_p.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 1, resource: buf_mat.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 2, resource: buf_e.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 3, resource: buf_h.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 4, resource: buf_ep.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 5, resource: buf_pi.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 6, resource: buf_po.as_entire_binding() },
        ],
    });

    let (gx, gy, gz) = ((meta.nx + 7) / 8, (meta.ny + 7) / 8, (meta.nz + 3) / 4);
    let gp = ((meta.probes.len() as u32) + 63) / 64;

    let mut slice_buf: Vec<f32> = Vec::new();
    let mut slice_steps: Vec<u32> = Vec::new();
    if meta.slice_frames > 0 && (0..=2).contains(&meta.slice_axis) {
        let nf = meta.slice_frames.min(meta.steps);
        for f in 0..nf {
            let st = if nf <= 1 { meta.steps - 1 } else { (f * (meta.steps - 1)) / (nf - 1) };
            slice_steps.push(st);
        }
    }
    let mut next_slice = 0usize;

    let t_gpu = Instant::now();
    for s in 0..meta.steps {
        let t = (s as f64) * dt;
        let t_off = t - meta.source_t0 as f64;
        let tau = (meta.source_spread as f64).max(1e-18);
        let src_val = match meta.source_kind.as_str() {
            "sine" => {
                let ramp = (t / (3.0 * tau)).min(1.0);
                (meta.source_amp as f64) * ramp * (2.0 * std::f64::consts::PI * (meta.source_freq as f64) * t).sin()
            }
            "ricker" => {
                let arg = std::f64::consts::PI * (meta.source_freq as f64) * t_off;
                let a2 = arg * arg;
                (meta.source_amp as f64) * (1.0 - 2.0 * a2) * (-a2).exp()
            }
            _ => {
                let env = (-(t_off / tau).powi(2)).exp();
                let carrier = if meta.source_freq > 0.0 {
                    (2.0 * std::f64::consts::PI * (meta.source_freq as f64) * t_off).cos()
                } else {
                    1.0
                };
                (meta.source_amp as f64) * env * carrier
            }
        } as f32;

        let prm = FdtdParams { step: s, src_val, ..p_init };
        gpu.queue.write_buffer(&buf_p, 0, bytemuck::bytes_of(&prm));
        let mut enc = gpu.device.create_command_encoder(&Default::default());
        {
            let mut pass = enc.begin_compute_pass(&Default::default());
            pass.set_pipeline(&pipe_h);
            pass.set_bind_group(0, &bg, &[]);
            pass.dispatch_workgroups(gx, gy, gz);

            pass.set_pipeline(&pipe_e);
            pass.set_bind_group(0, &bg, &[]);
            pass.dispatch_workgroups(gx, gy, gz);

            if meta.pec_walls != 7 {
                pass.set_pipeline(&pipe_mur);
                pass.set_bind_group(0, &bg, &[]);
                pass.dispatch_workgroups(gx, gy, gz);
            }
            if !meta.probes.is_empty() {
                pass.set_pipeline(&pipe_prb);
                pass.set_bind_group(0, &bg, &[]);
                pass.dispatch_workgroups(gp, 1, 1);
            }
        }
        gpu.queue.submit(Some(enc.finish()));
        while next_slice < slice_steps.len() && slice_steps[next_slice] == s {
            let e_all = gpu.read_buf::<f32>(&buf_e, 4 * n);
            let comp = (meta.source_axis as usize).min(2);
            let (nx, ny, nz) = (meta.nx as usize, meta.ny as usize, meta.nz as usize);
            match meta.slice_axis {
                0 => {
                    let x = (meta.slice_index as usize).min(nx - 1);
                    for z in 0..nz { for y in 0..ny { slice_buf.push(e_all[4 * ((z * ny + y) * nx + x) + comp]); } }
                }
                1 => {
                    let y = (meta.slice_index as usize).min(ny - 1);
                    for z in 0..nz { for x in 0..nx { slice_buf.push(e_all[4 * ((z * ny + y) * nx + x) + comp]); } }
                }
                _ => {
                    let z = (meta.slice_index as usize).min(nz - 1);
                    for y in 0..ny { for x in 0..nx { slice_buf.push(e_all[4 * ((z * ny + y) * nx + x) + comp]); } }
                }
            }
            next_slice += 1;
        }
    }
    let _ = gpu.device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None });
    let gpu_ms = t_gpu.elapsed().as_secs_f64() * 1e3;

    if !meta.probes.is_empty() {
        let po = gpu.read_buf::<f32>(&buf_po, (meta.steps as usize) * meta.probes.len() * 4);
        fs::write(dir.join("probes_out.bin"), bytemuck::cast_slice(&po)).map_err(|e| e.to_string())?;
    }
    if !slice_buf.is_empty() {
        fs::write(dir.join("slice_out.bin"), bytemuck::cast_slice(&slice_buf)).map_err(|e| e.to_string())?;
    }
    let mcells_s = (n as f64) * (meta.steps as f64) / (gpu_ms * 1e-3) / 1e6;
    println!(
        "{{\"ok\":true,\"cells\":{},\"steps\":{},\"gpu_ms\":{:.2},\"total_ms\":{:.2},\"mcells_s\":{:.1},\"gpu\":{:?},\"backend\":{:?}}}",
        n, meta.steps, gpu_ms, t0.elapsed().as_secs_f64() * 1e3, mcells_s, gpu.adapter_name, gpu.backend_name
    );
    Ok(())
}

// =================================================================================================
// 4. 3D ELECTROSTATICS & CAPACITANCE EXTRACTION ON GPU (div(eps_r * grad(phi)) = -rho/eps0)
// =================================================================================================

#[derive(Deserialize)]
struct EstatMeta {
    nx: u32,
    ny: u32,
    nz: u32,
    dx: f32,
    steps: u32,
    #[serde(default = "default_sor_omega")]
    omega: f32,
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct EstatParams {
    nx: u32,
    ny: u32,
    nz: u32,
    parity: u32,
    dx: f32,
    omega: f32,
    _p0: f32,
    _p1: f32,
}

const ESTAT_WGSL: &str = r#"
struct EstatParams {
    nx: u32,
    ny: u32,
    nz: u32,
    parity: u32,
    dx: f32,
    omega: f32,
    _p0: f32,
    _p1: f32,
}
// props: vec4(eps_r, rho_over_eps0, fixed_val, is_fixed)
@group(0) @binding(0) var<uniform> ep: EstatParams;
@group(0) @binding(1) var<storage, read> props: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read_write> phi: array<f32>;

fn idx3(x: u32, y: u32, z: u32) -> u32 {
    return (z * ep.ny + y) * ep.nx + x;
}
fn harm(a: f32, b: f32) -> f32 { return 2.0 * a * b / max(a + b, 1e-12); }

@compute @workgroup_size(8, 8, 4)
fn sor_step(@builtin(global_invocation_id) g: vec3<u32>) {
    if (g.x >= ep.nx || g.y >= ep.ny || g.z >= ep.nz) { return; }
    if (((g.x + g.y + g.z) & 1u) != ep.parity) { return; }
    let id = idx3(g.x, g.y, g.z);
    let pr = props[id];
    if (pr.w > 0.5) { phi[id] = pr.z; return; }

    let ec = pr.x;
    var num: f32 = pr.y * ep.dx * ep.dx;
    var den: f32 = 0.0;
    let dirs = array<vec3<i32>, 6>(
        vec3<i32>(-1,0,0), vec3<i32>(1,0,0),
        vec3<i32>(0,-1,0), vec3<i32>(0,1,0),
        vec3<i32>(0,0,-1), vec3<i32>(0,0,1)
    );
    for (var d = 0u; d < 6u; d = d + 1u) {
        let nx_i = i32(g.x) + dirs[d].x;
        let ny_i = i32(g.y) + dirs[d].y;
        let nz_i = i32(g.z) + dirs[d].z;
        if (nx_i >= 0 && nx_i < i32(ep.nx) && ny_i >= 0 && ny_i < i32(ep.ny) && nz_i >= 0 && nz_i < i32(ep.nz)) {
            let nid = idx3(u32(nx_i), u32(ny_i), u32(nz_i));
            let c = harm(ec, props[nid].x);
            num = num + c * phi[nid];
            den = den + c;
        }
    }
    if (den > 1e-12) {
        let p_gs = num / den;
        phi[id] = phi[id] + ep.omega * (p_gs - phi[id]);
    }
}
"#;

fn cmd_estat(dir: &Path) -> Result<(), String> {
    let t0 = Instant::now();
    let meta: EstatMeta = serde_json::from_str(&fs::read_to_string(dir.join("meta.json")).map_err(|e| e.to_string())?)
        .map_err(|e| e.to_string())?;
    let n = (meta.nx as usize) * (meta.ny as usize) * (meta.nz as usize);
    let props = read_f32_bin(&dir.join("props.bin"))?;
    let phi_init: Vec<f32> = (0..n).map(|i| if props[4 * i + 3] > 0.5 { props[4 * i + 2] } else { 0.0 }).collect();

    let gpu = Gpu::init()?;
    let shader = gpu.device.create_shader_module(wgpu::ShaderModuleDescriptor { label: Some("estat"), source: wgpu::ShaderSource::Wgsl(ESTAT_WGSL.into()) });
    let bgl = gpu.device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
        label: None,
        entries: &[
            wgpu::BindGroupLayoutEntry { binding: 0, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 1, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: true }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 2, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
        ],
    });
    let pl = gpu.device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: None, bind_group_layouts: &[&bgl], push_constant_ranges: &[] });
    let pipe = gpu.device.create_compute_pipeline(&wgpu::ComputePipelineDescriptor { label: Some("sor"), layout: Some(&pl), module: &shader, entry_point: Some("sor_step"), compilation_options: Default::default(), cache: None });

    let ep0 = EstatParams { nx: meta.nx, ny: meta.ny, nz: meta.nz, parity: 0, dx: meta.dx, omega: meta.omega, _p0: 0.0, _p1: 0.0 };
    let ep1 = EstatParams { parity: 1, ..ep0 };
    let buf_p0 = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::bytes_of(&ep0), usage: wgpu::BufferUsages::UNIFORM });
    let buf_p1 = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::bytes_of(&ep1), usage: wgpu::BufferUsages::UNIFORM });
    let buf_props = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&props), usage: wgpu::BufferUsages::STORAGE });
    let buf_phi = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&phi_init), usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC });

    let mk_bg = |bp: &wgpu::Buffer| {
        gpu.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: None, layout: &bgl,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: bp.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 1, resource: buf_props.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 2, resource: buf_phi.as_entire_binding() },
            ],
        })
    };
    let bg0 = mk_bg(&buf_p0);
    let bg1 = mk_bg(&buf_p1);
    let (gx, gy, gz) = ((meta.nx + 7) / 8, (meta.ny + 7) / 8, (meta.nz + 3) / 4);

    let t_gpu = Instant::now();
    let mut done = 0u32;
    while done < meta.steps {
        let chunk = (meta.steps - done).min(100);
        let mut enc = gpu.device.create_command_encoder(&Default::default());
        for _ in 0..chunk {
            let mut pass = enc.begin_compute_pass(&Default::default());
            pass.set_pipeline(&pipe);
            pass.set_bind_group(0, &bg0, &[]);
            pass.dispatch_workgroups(gx, gy, gz);
            pass.set_bind_group(0, &bg1, &[]);
            pass.dispatch_workgroups(gx, gy, gz);
        }
        gpu.queue.submit(Some(enc.finish()));
        let _ = gpu.device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None });
        done += chunk;
    }
    let gpu_ms = t_gpu.elapsed().as_secs_f64() * 1e3;
    let phi = gpu.read_buf::<f32>(&buf_phi, n);
    fs::write(dir.join("phi.bin"), bytemuck::cast_slice(&phi)).map_err(|e| e.to_string())?;

    // Compute total electrostatic energy We = 0.5 * sum(eps0 * eps_r * |grad phi|^2) * dx^3
    let (nx, ny, nz) = (meta.nx as usize, meta.ny as usize, meta.nz as usize);
    let dx = meta.dx as f64;
    let mut we = 0.0f64;
    for z in 0..nz {
        for y in 0..ny {
            for x in 0..nx {
                let id = (z * ny + y) * nx + x;
                let ec = props[4 * id] as f64;
                if x + 1 < nx {
                    let id2 = id + 1;
                    let ef = 2.0 * ec * (props[4 * id2] as f64) / (ec + props[4 * id2] as f64).max(1e-12);
                    let d = (phi[id2] as f64 - phi[id] as f64) / dx;
                    we += 0.5 * EPS0 * ef * d * d * dx.powi(3);
                }
                if y + 1 < ny {
                    let id2 = id + nx;
                    let ef = 2.0 * ec * (props[4 * id2] as f64) / (ec + props[4 * id2] as f64).max(1e-12);
                    let d = (phi[id2] as f64 - phi[id] as f64) / dx;
                    we += 0.5 * EPS0 * ef * d * d * dx.powi(3);
                }
                if z + 1 < nz {
                    let id2 = id + nx * ny;
                    let ef = 2.0 * ec * (props[4 * id2] as f64) / (ec + props[4 * id2] as f64).max(1e-12);
                    let d = (phi[id2] as f64 - phi[id] as f64) / dx;
                    we += 0.5 * EPS0 * ef * d * d * dx.powi(3);
                }
            }
        }
    }
    println!(
        "{{\"ok\":true,\"cells\":{},\"energy_j\":{:.9e},\"gpu_ms\":{:.2},\"total_ms\":{:.2},\"gpu\":{:?},\"backend\":{:?}}}",
        n, we, gpu_ms, t0.elapsed().as_secs_f64() * 1e3, gpu.adapter_name, gpu.backend_name
    );
    Ok(())
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 2 {
        eprintln!("Usage: ovem info | wires <dir> | mag3d <dir> | fdtd <dir> | estat <dir>");
        std::process::exit(1);
    }
    let res = match args[1].as_str() {
        "info" => Gpu::init().map(|g| {
            println!("GPU: {} | Backend: {} | MaxStorageBinding: {:.1} MB", g.adapter_name, g.backend_name, g.max_binding as f64 / 1e6);
        }),
        "wires" if args.len() >= 3 => cmd_wires(Path::new(&args[2])),
        "mag3d" if args.len() >= 3 => cmd_mag3d(Path::new(&args[2])),
        "fdtd" if args.len() >= 3 => cmd_fdtd(Path::new(&args[2])),
        "estat" if args.len() >= 3 => cmd_estat(Path::new(&args[2])),
        _ => Err("Unknown subcommand. Use: info | wires | mag3d | fdtd | estat".into()),
    };
    if let Err(e) = res {
        eprintln!("ovem error: {e}");
        std::process::exit(1);
    }
}
