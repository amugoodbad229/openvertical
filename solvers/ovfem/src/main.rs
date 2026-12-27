//! `ovfem` — Native cross-platform GPU sparse linear solver & 3D thermal engine (Rust + wgpu: Vulkan / Metal / DX12).
//!
//! Subcommands:
//!   ovfem info                    Print detected GPU adapter and backend
//!   ovfem cg <case_dir>           Mixed-precision GPU CSR Preconditioned Conjugate Gradient (f32 GPU SpMV + f64 outer refinement)
//!   ovfem heat3d <case_dir>       GPU 3D steady/transient heterogeneous thermal conduction + convection + heat sources

use std::env;
use std::fs;
use std::path::Path;
use std::time::Instant;

use bytemuck::{Pod, Zeroable};
use rayon::prelude::*;
use serde::{Deserialize, Serialize};
use wgpu::util::DeviceExt;

const WG_SIZE: u32 = 256;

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
        // Prefer discrete Vulkan/Metal GPU over integrated display GPU
        let adapters: Vec<_> = instance.enumerate_adapters(wgpu::Backends::VULKAN | wgpu::Backends::METAL | wgpu::Backends::DX12);
        let adapter = adapters
            .into_iter()
            .max_by_key(|a| {
                let info = a.get_info();
                let dev_score = match info.device_type {
                    wgpu::DeviceType::DiscreteGpu => 100,
                    wgpu::DeviceType::IntegratedGpu => 50,
                    wgpu::DeviceType::VirtualGpu => 20,
                    _ => 1,
                };
                let be_score = match info.backend {
                    wgpu::Backend::Vulkan | wgpu::Backend::Metal => 10,
                    wgpu::Backend::Dx12 => 5,
                    _ => 1,
                };
                dev_score + be_score
            })
            .ok_or("No wgpu GPU adapter found")?;

        let info = adapter.get_info();
        let limits = adapter.limits();
        let mut req = wgpu::Limits::default();
        req.max_storage_buffer_binding_size = limits.max_storage_buffer_binding_size;
        req.max_buffer_size = limits.max_buffer_size;
        req.max_storage_buffers_per_shader_stage = limits.max_storage_buffers_per_shader_stage.min(10);

        let (device, queue) = pollster::block_on(adapter.request_device(&wgpu::DeviceDescriptor {
            label: Some("ovfem"),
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
        let mut enc = self.device.create_command_encoder(&wgpu::CommandEncoderDescriptor { label: None });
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

fn read_u32_bin(p: &Path) -> Result<Vec<u32>, String> {
    let b = fs::read(p).map_err(|e| format!("read {}: {e}", p.display()))?;
    Ok(bytemuck::cast_slice::<u8, u32>(&b).to_vec())
}

fn read_f64_bin(p: &Path) -> Result<Vec<f64>, String> {
    let b = fs::read(p).map_err(|e| format!("read {}: {e}", p.display()))?;
    Ok(bytemuck::cast_slice::<u8, f64>(&b).to_vec())
}

fn read_f32_bin(p: &Path) -> Result<Vec<f32>, String> {
    let b = fs::read(p).map_err(|e| format!("read {}: {e}", p.display()))?;
    Ok(bytemuck::cast_slice::<u8, f32>(&b).to_vec())
}

#[derive(Deserialize)]
struct CgMeta {
    n: usize,
    nnz: usize,
    #[serde(default = "default_tol")]
    tol: f64,
    #[serde(default = "default_max_iter")]
    max_iter: usize,
    #[serde(default = "default_outer")]
    max_outer: usize,
}
fn default_tol() -> f64 { 1e-9 }
fn default_max_iter() -> usize { 4000 }
fn default_outer() -> usize { 6 }

#[derive(Serialize)]
struct CgStats {
    ok: bool,
    n: usize,
    nnz: usize,
    iterations: usize,
    outer_refinements: usize,
    residual: f64,
    gpu_ms: f64,
    total_ms: f64,
    gpu: String,
    backend: String,
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct CgParams {
    n: u32,
    n_groups: u32,
    alpha: f32,
    beta: f32,
}

const CG_WGSL: &str = r#"
struct Params {
    n: u32,
    n_groups: u32,
    alpha: f32,
    beta: f32,
}

@group(0) @binding(0) var<uniform> params: Params;
@group(0) @binding(1) var<storage, read> row_ptr: array<u32>;
@group(0) @binding(2) var<storage, read> col_idx: array<u32>;
@group(0) @binding(3) var<storage, read> vals: array<f32>;
@group(0) @binding(4) var<storage, read> inv_diag: array<f32>;
@group(0) @binding(5) var<storage, read_write> vec_x: array<f32>;
@group(0) @binding(6) var<storage, read_write> vec_r: array<f32>;
@group(0) @binding(7) var<storage, read_write> vec_p: array<f32>;
@group(0) @binding(8) var<storage, read_write> vec_ap: array<f32>;
@group(0) @binding(9) var<storage, read_write> partials: array<f32>;

var<workgroup> sh: array<f32, 256>;

// SpMV: vec_ap = A * vec_p, and simultaneously reduce partial dot(vec_p, vec_ap)
@compute @workgroup_size(256)
fn spmv_dot(@builtin(global_invocation_id) gid: vec3<u32>, @builtin(local_invocation_id) lid: vec3<u32>, @builtin(workgroup_id) wid: vec3<u32>) {
    let i = gid.x;
    var prod: f32 = 0.0;
    if (i < params.n) {
        let s = row_ptr[i];
        let e = row_ptr[i + 1u];
        var acc: f32 = 0.0;
        for (var k = s; k < e; k = k + 1u) {
            acc = acc + vals[k] * vec_p[col_idx[k]];
        }
        vec_ap[i] = acc;
        prod = vec_p[i] * acc;
    }
    sh[lid.x] = prod;
    workgroupBarrier();
    var stride = 128u;
    loop {
        if (stride == 0u) { break; }
        if (lid.x < stride) { sh[lid.x] = sh[lid.x] + sh[lid.x + stride]; }
        workgroupBarrier();
        stride = stride >> 1u;
    }
    if (lid.x == 0u) {
        partials[wid.x] = sh[0];
    }
}

// Update x += alpha*p, r -= alpha*ap, and reduce partial (r*inv_diag*r, r*r)
@compute @workgroup_size(256)
fn update_xr_dot(@builtin(global_invocation_id) gid: vec3<u32>, @builtin(local_invocation_id) lid: vec3<u32>, @builtin(workgroup_id) wid: vec3<u32>) {
    let i = gid.x;
    var rz: f32 = 0.0;
    var rr: f32 = 0.0;
    if (i < params.n) {
        let a = params.alpha;
        vec_x[i] = vec_x[i] + a * vec_p[i];
        let ri = vec_r[i] - a * vec_ap[i];
        vec_r[i] = ri;
        rz = ri * inv_diag[i] * ri;
        rr = ri * ri;
    }
    sh[lid.x] = rz;
    workgroupBarrier();
    var stride = 128u;
    loop {
        if (stride == 0u) { break; }
        if (lid.x < stride) { sh[lid.x] = sh[lid.x] + sh[lid.x + stride]; }
        workgroupBarrier();
        stride = stride >> 1u;
    }
    if (lid.x == 0u) { partials[wid.x] = sh[0]; }
    workgroupBarrier();
    sh[lid.x] = rr;
    workgroupBarrier();
    stride = 128u;
    loop {
        if (stride == 0u) { break; }
        if (lid.x < stride) { sh[lid.x] = sh[lid.x] + sh[lid.x + stride]; }
        workgroupBarrier();
        stride = stride >> 1u;
    }
    if (lid.x == 0u) { partials[params.n_groups + wid.x] = sh[0]; }
}

// Update p = inv_diag * r + beta * p
@compute @workgroup_size(256)
fn update_p(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    if (i < params.n) {
        vec_p[i] = inv_diag[i] * vec_r[i] + params.beta * vec_p[i];
    }
}
"#;

/// Parallel double-precision CSR SpMV on CPU for exact outer defect-correction residuals.
fn spmv_f64(row_ptr: &[u32], col_idx: &[u32], vals: &[f64], x: &[f64], out: &mut [f64]) {
    out.par_iter_mut().enumerate().for_each(|(i, y)| {
        let s = row_ptr[i] as usize;
        let e = row_ptr[i + 1] as usize;
        let mut acc = 0.0f64;
        for k in s..e {
            acc += vals[k] * x[col_idx[k] as usize];
        }
        *y = acc;
    });
}

fn cmd_cg(dir: &Path) -> Result<(), String> {
    let t_total = Instant::now();
    let meta: CgMeta = serde_json::from_str(&fs::read_to_string(dir.join("meta.json")).map_err(|e| e.to_string())?)
        .map_err(|e| e.to_string())?;
    let row_ptr = read_u32_bin(&dir.join("row_ptr.bin"))?;
    let col_idx = read_u32_bin(&dir.join("col_idx.bin"))?;
    let vals_f64 = read_f64_bin(&dir.join("vals.bin"))?;
    let rhs_f64 = read_f64_bin(&dir.join("rhs.bin"))?;
    let n = meta.n;
    if row_ptr.len() != n + 1 || vals_f64.len() != meta.nnz || rhs_f64.len() != n {
        return Err("CSR array dimensions do not match meta.json".into());
    }

    // Build Jacobi scaling D^{-1/2} so even poorly-scaled elasticity/thermal matrices stay strictly within f32 dynamic range!
    let mut inv_sqrt_d = vec![1.0f64; n];
    inv_sqrt_d.par_iter_mut().enumerate().for_each(|(i, d)| {
        let s = row_ptr[i] as usize;
        let e = row_ptr[i + 1] as usize;
        let mut diag = 1.0f64;
        for k in s..e {
            if col_idx[k] as usize == i {
                diag = vals_f64[k].abs();
                break;
            }
        }
        *d = if diag > 1e-30 { 1.0 / diag.sqrt() } else { 1.0 };
    });

    // Symmetrically scaled matrix A_hat = D^{-1/2} A D^{-1/2} has unit diagonal (condition number dramatically better for f32 GPU!)
    let vals_f32: Vec<f32> = (0..n)
        .into_par_iter()
        .flat_map(|i| {
            let s = row_ptr[i] as usize;
            let e = row_ptr[i + 1] as usize;
            let di = inv_sqrt_d[i];
            (s..e)
                .map(|k| (di * vals_f64[k] * inv_sqrt_d[col_idx[k] as usize]) as f32)
                .collect::<Vec<f32>>()
        })
        .collect();
    let inv_diag_f32 = vec![1.0f32; n];

    let gpu = Gpu::init()?;
    let n_groups = ((n as u32) + WG_SIZE - 1) / WG_SIZE;

    let shader = gpu.device.create_shader_module(wgpu::ShaderModuleDescriptor {
        label: Some("cg"),
        source: wgpu::ShaderSource::Wgsl(CG_WGSL.into()),
    });

    let bgl = gpu.device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
        label: Some("cg_bgl"),
        entries: &[
            wgpu::BindGroupLayoutEntry { binding: 0, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 1, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: true }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 2, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: true }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 3, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: true }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 4, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: true }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 5, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 6, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 7, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 8, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 9, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
        ],
    });
    let pl = gpu.device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: None, bind_group_layouts: &[&bgl], push_constant_ranges: &[] });
    let mk_pipe = |entry: &str| {
        gpu.device.create_compute_pipeline(&wgpu::ComputePipelineDescriptor {
            label: Some(entry), layout: Some(&pl), module: &shader, entry_point: Some(entry), compilation_options: Default::default(), cache: None,
        })
    };
    let pipe_spmv = mk_pipe("spmv_dot");
    let pipe_xr = mk_pipe("update_xr_dot");
    let pipe_p = mk_pipe("update_p");

    let params_init = CgParams { n: n as u32, n_groups, alpha: 0.0, beta: 0.0 };
    let buf_params = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::bytes_of(&params_init), usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST });
    let buf_row = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&row_ptr), usage: wgpu::BufferUsages::STORAGE });
    let buf_col = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&col_idx), usage: wgpu::BufferUsages::STORAGE });
    let buf_val = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&vals_f32), usage: wgpu::BufferUsages::STORAGE });
    let buf_inv = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&inv_diag_f32), usage: wgpu::BufferUsages::STORAGE });

    let zeros = vec![0.0f32; n];
    let buf_x = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&zeros), usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::COPY_SRC });
    let buf_r = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&zeros), usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_DST });
    let buf_p = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&zeros), usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_DST });
    let buf_ap = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&zeros), usage: wgpu::BufferUsages::STORAGE });
    let partials_init = vec![0.0f32; (2 * n_groups) as usize];
    let buf_part = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&partials_init), usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC });

    let bg = gpu.device.create_bind_group(&wgpu::BindGroupDescriptor {
        label: None,
        layout: &bgl,
        entries: &[
            wgpu::BindGroupEntry { binding: 0, resource: buf_params.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 1, resource: buf_row.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 2, resource: buf_col.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 3, resource: buf_val.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 4, resource: buf_inv.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 5, resource: buf_x.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 6, resource: buf_r.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 7, resource: buf_p.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 8, resource: buf_ap.as_entire_binding() },
            wgpu::BindGroupEntry { binding: 9, resource: buf_part.as_entire_binding() },
        ],
    });

    let b_norm = rhs_f64.par_iter().map(|v| v * v).sum::<f64>().sqrt().max(1e-30);
    let mut x_f64 = vec![0.0f64; n];
    let mut ax_f64 = vec![0.0f64; n];
    let mut r_f64 = rhs_f64.clone();
    let mut total_iters = 0usize;
    let mut outer_done = 0usize;
    let mut rel_res = 1.0f64;

    let t_gpu = Instant::now();
    for outer in 0..meta.max_outer {
        outer_done = outer + 1;
        // Scale outer residual r_hat = D^{-1/2} * r_f64 and normalize to unit L2 norm for maximum f32 precision!
        let r_hat_f64: Vec<f64> = r_f64.par_iter().zip(&inv_sqrt_d).map(|(&ri, &di)| ri * di).collect();
        let scale = r_hat_f64.par_iter().map(|v| v * v).sum::<f64>().sqrt();
        if scale < 1e-30 {
            rel_res = 0.0;
            break;
        }
        let r0_f32: Vec<f32> = r_hat_f64.par_iter().map(|&v| (v / scale) as f32).collect();
        gpu.queue.write_buffer(&buf_x, 0, bytemuck::cast_slice(&zeros));
        gpu.queue.write_buffer(&buf_r, 0, bytemuck::cast_slice(&r0_f32));
        gpu.queue.write_buffer(&buf_p, 0, bytemuck::cast_slice(&r0_f32));

        let mut rz_old: f64 = r0_f32.iter().map(|&v| (v as f64) * (v as f64)).sum();
        let inner_tol = 1e-5f64; // inner f32 target; outer f64 defect correction drives true residual down to < 1e-10!
        let inner_budget = meta.max_iter.saturating_sub(total_iters);

        for _ in 0..inner_budget {
            // 1. SpMV + dot(p, Ap)
            let mut enc = gpu.device.create_command_encoder(&Default::default());
            {
                let mut pass = enc.begin_compute_pass(&Default::default());
                pass.set_pipeline(&pipe_spmv);
                pass.set_bind_group(0, &bg, &[]);
                pass.dispatch_workgroups(n_groups, 1, 1);
            }
            gpu.queue.submit(Some(enc.finish()));
            let p1 = gpu.read_buf::<f32>(&buf_part, n_groups as usize);
            let pap: f64 = p1.iter().map(|&v| v as f64).sum();
            if pap <= 1e-30 { break; }
            let alpha = (rz_old / pap) as f32;

            // 2. Update x, r + dot(r, z) & dot(r, r)
            let prm = CgParams { n: n as u32, n_groups, alpha, beta: 0.0 };
            gpu.queue.write_buffer(&buf_params, 0, bytemuck::bytes_of(&prm));
            let mut enc = gpu.device.create_command_encoder(&Default::default());
            {
                let mut pass = enc.begin_compute_pass(&Default::default());
                pass.set_pipeline(&pipe_xr);
                pass.set_bind_group(0, &bg, &[]);
                pass.dispatch_workgroups(n_groups, 1, 1);
            }
            gpu.queue.submit(Some(enc.finish()));
            let p2 = gpu.read_buf::<f32>(&buf_part, (2 * n_groups) as usize);
            let rz_new: f64 = p2[..n_groups as usize].iter().map(|&v| v as f64).sum();
            let rr_new: f64 = p2[n_groups as usize..].iter().map(|&v| v as f64).sum();
            total_iters += 1;
            if rr_new.sqrt() < inner_tol { break; }

            let beta = (rz_new / rz_old.max(1e-30)) as f32;
            let prm2 = CgParams { n: n as u32, n_groups, alpha, beta };
            gpu.queue.write_buffer(&buf_params, 0, bytemuck::bytes_of(&prm2));
            let mut enc = gpu.device.create_command_encoder(&Default::default());
            {
                let mut pass = enc.begin_compute_pass(&Default::default());
                pass.set_pipeline(&pipe_p);
                pass.set_bind_group(0, &bg, &[]);
                pass.dispatch_workgroups(n_groups, 1, 1);
            }
            gpu.queue.submit(Some(enc.finish()));
            rz_old = rz_new;
        }

        // Pull f32 increment back, unscale, and accumulate in f64!
        let dx_hat = gpu.read_buf::<f32>(&buf_x, n);
        x_f64.par_iter_mut().enumerate().for_each(|(i, xi)| {
            *xi += (dx_hat[i] as f64) * scale * inv_sqrt_d[i];
        });
        spmv_f64(&row_ptr, &col_idx, &vals_f64, &x_f64, &mut ax_f64);
        r_f64.par_iter_mut().enumerate().for_each(|(i, ri)| {
            *ri = rhs_f64[i] - ax_f64[i];
        });
        rel_res = r_f64.par_iter().map(|v| v * v).sum::<f64>().sqrt() / b_norm;
        if rel_res < meta.tol || total_iters >= meta.max_iter {
            break;
        }
    }
    let gpu_ms = t_gpu.elapsed().as_secs_f64() * 1e3;

    fs::write(dir.join("sol.bin"), bytemuck::cast_slice(&x_f64)).map_err(|e| e.to_string())?;
    let stats = CgStats {
        ok: rel_res < meta.tol.max(1e-6),
        n,
        nnz: meta.nnz,
        iterations: total_iters,
        outer_refinements: outer_done,
        residual: rel_res,
        gpu_ms,
        total_ms: t_total.elapsed().as_secs_f64() * 1e3,
        gpu: gpu.adapter_name,
        backend: gpu.backend_name,
    };
    println!("{}", serde_json::to_string(&stats).unwrap());
    Ok(())
}

// =================================================================================================
// 3D GPU Thermal Solver (Heterogeneous k(x,y,z), Volumetric Heat q(x,y,z), Dirichlet & Robin BCs)
// =================================================================================================

#[derive(Deserialize)]
struct HeatMeta {
    nx: u32,
    ny: u32,
    nz: u32,
    dx: f32,
    dt: f32,
    steps: u32,
    #[serde(default)]
    steady: bool,
    #[serde(default = "default_omega")]
    omega: f32,
    #[serde(default = "default_t_amb")]
    t_amb: f32,
}
fn default_omega() -> f32 { 1.75 }
fn default_t_amb() -> f32 { 25.0 }

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
struct HeatParams {
    nx: u32,
    ny: u32,
    nz: u32,
    parity: u32,
    dx: f32,
    dt: f32,
    omega: f32,
    t_amb: f32,
}

const HEAT_WGSL: &str = r#"
struct HeatParams {
    nx: u32,
    ny: u32,
    nz: u32,
    parity: u32,
    dx: f32,
    dt: f32,
    omega: f32,
    t_amb: f32,
}
// cell_props: vec4(k_W_mK, rho_cp_J_m3K, q_W_m3, bc_val)
// cell_kind: 0=solid interior, 1=Dirichlet fixed T=bc_val, 2=Robin convection h=bc_val to t_amb on exposed faces, 3=air/inactive (T=t_amb)
@group(0) @binding(0) var<uniform> hp: HeatParams;
@group(0) @binding(1) var<storage, read> props: array<vec4<f32>>;
@group(0) @binding(2) var<storage, read> kind: array<u32>;
@group(0) @binding(3) var<storage, read_write> t_a: array<f32>;
@group(0) @binding(4) var<storage, read_write> t_b: array<f32>;

fn idx3(x: u32, y: u32, z: u32) -> u32 {
    return (z * hp.ny + y) * hp.nx + x;
}

fn harm(a: f32, b: f32) -> f32 {
    let s = a + b;
    return select(0.0, 2.0 * a * b / s, s > 1e-12);
}

// Transient explicit forward-Euler step (substepped cleanly on GPU)
@compute @workgroup_size(8, 8, 4)
fn step_transient(@builtin(global_invocation_id) g: vec3<u32>) {
    if (g.x >= hp.nx || g.y >= hp.ny || g.z >= hp.nz) { return; }
    let id = idx3(g.x, g.y, g.z);
    let kd = kind[id];
    let pr = props[id];
    if (kd == 1u) { t_b[id] = pr.w; return; }
    if (kd == 3u) { t_b[id] = hp.t_amb; return; }
    let tc = t_a[id];
    let kc = pr.x;
    let dx = hp.dx;
    let inv_dx2 = 1.0 / (dx * dx);
    var flux_sum: f32 = pr.z;

    let dirs = array<vec3<i32>, 6>(
        vec3<i32>(-1,0,0), vec3<i32>(1,0,0),
        vec3<i32>(0,-1,0), vec3<i32>(0,1,0),
        vec3<i32>(0,0,-1), vec3<i32>(0,0,1)
    );
    for (var d = 0u; d < 6u; d = d + 1u) {
        let nx_i = i32(g.x) + dirs[d].x;
        let ny_i = i32(g.y) + dirs[d].y;
        let nz_i = i32(g.z) + dirs[d].z;
        let oob = nx_i < 0 || nx_i >= i32(hp.nx) || ny_i < 0 || ny_i >= i32(hp.ny) || nz_i < 0 || nz_i >= i32(hp.nz);
        if (oob) {
            if (kd == 2u && pr.w > 0.0) {
                flux_sum = flux_sum + pr.w * (hp.t_amb - tc) / dx;
            }
        } else {
            let nid = idx3(u32(nx_i), u32(ny_i), u32(nz_i));
            let nkd = kind[nid];
            if (nkd == 3u) {
                if (kd == 2u && pr.w > 0.0) {
                    flux_sum = flux_sum + pr.w * (hp.t_amb - tc) / dx;
                }
            } else {
                let keff = harm(kc, props[nid].x);
                flux_sum = flux_sum + keff * (t_a[nid] - tc) * inv_dx2;
            }
        }
    }
    t_b[id] = tc + (hp.dt / max(pr.y, 1.0)) * flux_sum;
}

// Steady-state Red-Black SOR on GPU in-place in t_a
@compute @workgroup_size(8, 8, 4)
fn step_sor(@builtin(global_invocation_id) g: vec3<u32>) {
    if (g.x >= hp.nx || g.y >= hp.ny || g.z >= hp.nz) { return; }
    if (((g.x + g.y + g.z) & 1u) != hp.parity) { return; }
    let id = idx3(g.x, g.y, g.z);
    let kd = kind[id];
    let pr = props[id];
    if (kd == 1u) { t_a[id] = pr.w; return; }
    if (kd == 3u) { t_a[id] = hp.t_amb; return; }
    let kc = pr.x;
    let dx = hp.dx;
    let inv_dx2 = 1.0 / (dx * dx);
    var num: f32 = pr.z;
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
        let oob = nx_i < 0 || nx_i >= i32(hp.nx) || ny_i < 0 || ny_i >= i32(hp.ny) || nz_i < 0 || nz_i >= i32(hp.nz);
        if (oob) {
            if (kd == 2u && pr.w > 0.0) {
                let c = pr.w / dx;
                num = num + c * hp.t_amb;
                den = den + c;
            }
        } else {
            let nid = idx3(u32(nx_i), u32(ny_i), u32(nz_i));
            let nkd = kind[nid];
            if (nkd == 3u) {
                if (kd == 2u && pr.w > 0.0) {
                    let c = pr.w / dx;
                    num = num + c * hp.t_amb;
                    den = den + c;
                }
            } else {
                let c = harm(kc, props[nid].x) * inv_dx2;
                num = num + c * t_a[nid];
                den = den + c;
            }
        }
    }
    if (den > 1e-12) {
        let t_gs = num / den;
        t_a[id] = t_a[id] + hp.omega * (t_gs - t_a[id]);
    }
}
"#;

fn cmd_heat3d(dir: &Path) -> Result<(), String> {
    let t0 = Instant::now();
    let meta: HeatMeta = serde_json::from_str(&fs::read_to_string(dir.join("meta.json")).map_err(|e| e.to_string())?)
        .map_err(|e| e.to_string())?;
    let n = (meta.nx as usize) * (meta.ny as usize) * (meta.nz as usize);
    let props = read_f32_bin(&dir.join("props.bin"))?;
    let kind = read_u32_bin(&dir.join("kind.bin"))?;
    let t_init = read_f32_bin(&dir.join("t0.bin"))?;
    if props.len() != 4 * n || kind.len() != n || t_init.len() != n {
        return Err("heat3d buffer size mismatch".into());
    }
    let gpu = Gpu::init()?;
    let shader = gpu.device.create_shader_module(wgpu::ShaderModuleDescriptor { label: Some("heat3d"), source: wgpu::ShaderSource::Wgsl(HEAT_WGSL.into()) });
    let bgl = gpu.device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
        label: None,
        entries: &[
            wgpu::BindGroupLayoutEntry { binding: 0, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 1, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: true }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 2, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: true }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 3, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
            wgpu::BindGroupLayoutEntry { binding: 4, visibility: wgpu::ShaderStages::COMPUTE, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None }, count: None },
        ],
    });
    let pl = gpu.device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: None, bind_group_layouts: &[&bgl], push_constant_ranges: &[] });
    let entry = if meta.steady { "step_sor" } else { "step_transient" };
    let pipe = gpu.device.create_compute_pipeline(&wgpu::ComputePipelineDescriptor { label: Some(entry), layout: Some(&pl), module: &shader, entry_point: Some(entry), compilation_options: Default::default(), cache: None });

    let hp0 = HeatParams { nx: meta.nx, ny: meta.ny, nz: meta.nz, parity: 0, dx: meta.dx, dt: meta.dt, omega: meta.omega, t_amb: meta.t_amb };
    let hp1 = HeatParams { parity: 1, ..hp0 };
    let buf_p0 = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::bytes_of(&hp0), usage: wgpu::BufferUsages::UNIFORM });
    let buf_p1 = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::bytes_of(&hp1), usage: wgpu::BufferUsages::UNIFORM });
    let buf_props = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&props), usage: wgpu::BufferUsages::STORAGE });
    let buf_kind = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&kind), usage: wgpu::BufferUsages::STORAGE });
    let buf_a = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&t_init), usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC });
    let buf_b = gpu.device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::cast_slice(&t_init), usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC });

    let mk_bg = |bp: &wgpu::Buffer, a: &wgpu::Buffer, b: &wgpu::Buffer| {
        gpu.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: None, layout: &bgl,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: bp.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 1, resource: buf_props.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 2, resource: buf_kind.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 3, resource: a.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 4, resource: b.as_entire_binding() },
            ],
        })
    };
    let bg0 = mk_bg(&buf_p0, &buf_a, &buf_b);
    let bg1 = if meta.steady { mk_bg(&buf_p1, &buf_a, &buf_b) } else { mk_bg(&buf_p0, &buf_b, &buf_a) };
    let (gx, gy, gz) = ((meta.nx + 7) / 8, (meta.ny + 7) / 8, (meta.nz + 3) / 4);

    let t_gpu = Instant::now();
    let batch = 100u32;
    let mut done = 0u32;
    while done < meta.steps {
        let chunk = (meta.steps - done).min(batch);
        let mut enc = gpu.device.create_command_encoder(&Default::default());
        for s in 0..chunk {
            let mut pass = enc.begin_compute_pass(&Default::default());
            pass.set_pipeline(&pipe);
            if meta.steady {
                pass.set_bind_group(0, &bg0, &[]);
                pass.dispatch_workgroups(gx, gy, gz);
                pass.set_bind_group(0, &bg1, &[]);
                pass.dispatch_workgroups(gx, gy, gz);
            } else {
                pass.set_bind_group(0, if ((done + s) & 1) == 0 { &bg0 } else { &bg1 }, &[]);
                pass.dispatch_workgroups(gx, gy, gz);
            }
        }
        gpu.queue.submit(Some(enc.finish()));
        let _ = gpu.device.poll(wgpu::PollType::Wait { submission_index: None, timeout: None });
        done += chunk;
    }
    let gpu_ms = t_gpu.elapsed().as_secs_f64() * 1e3;
    let out_buf = if !meta.steady && (meta.steps & 1) == 1 { &buf_b } else { &buf_a };
    let field = gpu.read_buf::<f32>(out_buf, n);
    fs::write(dir.join("T.bin"), bytemuck::cast_slice(&field)).map_err(|e| e.to_string())?;
    let mcells_s = (n as f64) * (meta.steps as f64) / (gpu_ms * 1e-3) / 1e6;
    println!(
        "{{\"ok\":true,\"cells\":{},\"steps\":{},\"gpu_ms\":{:.2},\"total_ms\":{:.2},\"mcells_s\":{:.1},\"gpu\":{:?},\"backend\":{:?}}}",
        n, meta.steps, gpu_ms, t0.elapsed().as_secs_f64() * 1e3, mcells_s, gpu.adapter_name, gpu.backend_name
    );
    Ok(())
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 2 {
        eprintln!("Usage: ovfem info | cg <case_dir> | heat3d <case_dir>");
        std::process::exit(1);
    }
    let res = match args[1].as_str() {
        "info" => Gpu::init().map(|g| {
            println!("GPU: {} | Backend: {} | MaxStorageBinding: {:.1} MB", g.adapter_name, g.backend_name, g.max_binding as f64 / 1e6);
        }),
        "cg" if args.len() >= 3 => cmd_cg(Path::new(&args[2])),
        "heat3d" if args.len() >= 3 => cmd_heat3d(Path::new(&args[2])),
        _ => Err("Unknown subcommand. Use: info | cg <dir> | heat3d <dir>".into()),
    };
    if let Err(e) = res {
        eprintln!("ovfem error: {e}");
        std::process::exit(1);
    }
}
