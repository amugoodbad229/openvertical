//! Films of the vortices, drawn on the graphics card out of the running flow: one ray for every point of the picture, through every cell, to the first
//! place where the air turns more strongly than a level (Q criterion). Nothing is smoothed, thinned out or left out. The way of drawing is the one of
//! PhantomGaze, which Autodesk's XLB uses for its films.

use std::collections::HashMap;
use std::sync::mpsc;

use bytemuck::{Pod, Zeroable};
use wgpu::util::DeviceExt;

use crate::gpu::{GpuContext, Solver};
use crate::mesh::Tri;

pub const WIDE: u32 = 1280;
pub const HIGH: u32 = 800;
/// Rays for every point of the picture, along each side.
const FINE: u32 = 2;
/// Layers of cells that are looked at in one piece, and lines of the picture that are drawn in one: a small card must not be busy for seconds.
const LAYERS: u32 = 16;
const LINES: u32 = 100;
/// The first bin of the tally is Q = 1/16, and there are four for every doubling.
const BINS: usize = 128;
const HALF_VIEW: f32 = 0.2493; // tan of 14 degrees

#[repr(C)]
#[derive(Copy, Clone, Pod, Zeroable)]
struct Piece {
    low: [u32; 3],
    row: u32,
    size: [u32; 3],
    unit: f32,
    speed: f32,
    _pad: [f32; 3],
}

#[repr(C)]
#[derive(Copy, Clone, Pod, Zeroable)]
struct View {
    eye: [f32; 4],
    ahead: [f32; 4],
    right: [f32; 4],
    up: [f32; 4],
    low: [f32; 4],
    size: [f32; 4],
    ground: [f32; 4],
    colors: [[f32; 4]; 9],
}

pub struct Film {
    pieces: Vec<(wgpu::BindGroup, u32)>,
    cut: wgpu::BindGroup,
    none: wgpu::BindGroup,
    slab: wgpu::Buffer,
    line: wgpu::Buffer,
    tally: wgpu::Buffer,
    space: wgpu::Texture,
    low: [u32; 3],
    size: [u32; 3],
    row: u32,
    body: (wgpu::Buffer, u32),
    /// What the picture is framed on, in cells.
    scene: [[f32; 3]; 2],
    p_turning: wgpu::ComputePipeline,
    p_cut: wgpu::ComputePipeline,
    p_body: wgpu::RenderPipeline,
    p_rays: wgpu::RenderPipeline,
    normals: wgpu::Texture,
    depth: wgpu::Texture,
    picture: wgpu::Texture,
    view: wgpu::Buffer,
    b_body: wgpu::BindGroup,
    b_rays: wgpu::BindGroup,
    read: wgpu::Buffer,
}

/// What a film needs to know about the case.
pub struct Set<'a> {
    pub tris: &'a [Tri],
    pub keep: u32,
    pub through: bool,
    /// The speed far ahead, and the size that Q is measured in: in cells, for each step.
    pub speed: f32,
    pub across: f32,
    /// The layer that is cut.
    pub middle: u32,
}

fn minus(a: [f32; 3], b: [f32; 3]) -> [f32; 3] { std::array::from_fn(|i| a[i] - b[i]) }
fn dot(a: [f32; 3], b: [f32; 3]) -> f32 { a[0] * b[0] + a[1] * b[1] + a[2] * b[2] }
fn cross(a: [f32; 3], b: [f32; 3]) -> [f32; 3] { [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]] }
fn unit(a: [f32; 3]) -> [f32; 3] { let l = dot(a, a).sqrt().max(1e-30); a.map(|v| v / l) }

/// Corners and normals of the body: round where faces meet at less than 40 degrees, with an edge where they do not.
fn rounded(tris: &[Tri]) -> Vec<[[f32; 3]; 2]> {
    let key = |p: [f32; 3]| p.map(|v| (v * 1024.0).round() as i64);
    let faces: Vec<_> = tris.iter().map(|t| cross(minus(t.b, t.a), minus(t.c, t.a))).collect();
    let mut round: HashMap<[i64; 3], Vec<usize>> = HashMap::new();
    for (i, t) in tris.iter().enumerate() { for p in [t.a, t.b, t.c] { round.entry(key(p)).or_default().push(i); } }
    tris.iter().zip(&faces).flat_map(|(t, own)| [t.a, t.b, t.c].map(|p| {
        let near = round[&key(p)].iter().map(|i| faces[*i]).filter(|f| dot(unit(*f), unit(*own)) > 0.766);
        [p, unit(near.fold([0.0; 3], |a, f| std::array::from_fn(|i| a[i] + f[i])))]
    })).collect()
}

/// Where the camera stands, so that all corners of the scene are in the picture and touch its edge.
fn stand(scene: [[f32; 3]; 2], turn: f32, tilt: f32) -> [[f32; 3]; 4] {
    let ahead = [-turn.sin() * tilt.cos(), turn.cos() * tilt.cos(), -tilt.sin()];
    let right = unit(cross(ahead, [0.0, 0.0, 1.0]));
    let up = cross(right, ahead);
    let middle: [f32; 3] = std::array::from_fn(|i| 0.5 * (scene[0][i] + scene[1][i]));
    let corners: Vec<[f32; 3]> = (0..8).map(|k| { let p = minus(std::array::from_fn(|i| scene[k >> i & 1][i]), middle); [dot(p, right), dot(p, up), dot(p, ahead)] }).collect();
    let room = [0.94 * HALF_VIEW * WIDE as f32 / HIGH as f32, 0.94 * HALF_VIEW];
    // For each side the corner that needs the most room says how far back and how far aside to go.
    let (mut back, mut aside) = (0.0f32, [0.0f32; 2]);
    for i in 0..2 {
        let one = corners.iter().map(|c| c[i] / room[i] - c[2]).fold(f32::MIN, f32::max);
        let two = corners.iter().map(|c| -c[i] / room[i] - c[2]).fold(f32::MIN, f32::max);
        back = back.max(0.5 * (one + two));
        aside[i] = 0.5 * (one - two) * room[i];
    }
    [std::array::from_fn(|i| middle[i] - back * ahead[i] + aside[0] * right[i] + aside[1] * up[i]), ahead, right, up]
}

impl Film {
    pub fn new(solver: &Solver, set: Set) -> Result<Film, String> {
        let GpuContext { device, .. } = &solver.ctx;
        let grid = [solver.nx, solver.ny, solver.nz];
        let fold = |f: fn(f32, f32) -> f32, from: f32| std::array::from_fn::<f32, 3, _>(|i| set.tris.iter().flat_map(|t| [t.a[i], t.b[i], t.c[i]]).fold(from, f));
        let (near, far) = (fold(f32::min, f32::MAX), fold(f32::max, f32::MIN));
        let long = far[0] - near[0];
        let behind = (2.5 * if set.through { far[2] - near[2] } else { (far[1] - near[1]).max(far[2] - near[2]) }).max(long);
        // What flows in and out at the borders is not the flow's own, and on the ground there is its skin.
        let rim = [4, if set.through { 0 } else { 4 }, 4];
        let mut low: [u32; 3] = rim;
        low[0] = low[0].max((near[0] - 0.25 * behind).max(0.0) as u32);
        let end = [set.keep.min(grid[0] - 4), grid[1] - rim[1], grid[2] - 4];
        let size: [u32; 3] = std::array::from_fn(|i| end[i].saturating_sub(low[i]).max(1));
        if size.iter().any(|n| *n > device.limits().max_texture_dimension_3d) { return Err("The room is too long for a film on this graphics card.".into()); }
        // A wake grows wider than its body.
        let more = [0.05, if set.through { 0.0 } else { 0.12 }, 0.12].map(|v| v * behind);
        let scene = [
            std::array::from_fn(|i| (near[i] - more[i]).max(low[i] as f32)),
            std::array::from_fn(|i| (far[i] + if i == 0 { behind } else { more[i] }).min(end[i] as f32)),
        ];
        let row = size[0].next_multiple_of(64); // a line of a texture is copied in steps of 256 bytes

        let storage = |label, bytes: u64| device.create_buffer(&wgpu::BufferDescriptor { label: Some(label), size: bytes, usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC | wgpu::BufferUsages::COPY_DST, mapped_at_creation: false });
        let slab = storage("slab", u64::from(row) * u64::from(size[1]) * u64::from(LAYERS) * 4);
        let line = storage("cut", u64::from(grid[0]) * u64::from(grid[2]) * 4);
        let tally = storage("tally", BINS as u64 * 4);
        let entry = |binding, visibility, ty| wgpu::BindGroupLayoutEntry { binding, visibility, ty, count: None };
        let uniform = wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None };
        let write = wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Storage { read_only: false }, has_dynamic_offset: false, min_binding_size: None };
        let layout = |entries: &[_]| device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor { label: None, entries });
        let l_piece = layout(&[entry(0, wgpu::ShaderStages::COMPUTE, uniform), entry(1, wgpu::ShaderStages::COMPUTE, write), entry(2, wgpu::ShaderStages::COMPUTE, write)]);
        let group = |layout: &_, resources: &[wgpu::BindingResource]| device.create_bind_group(&wgpu::BindGroupDescriptor { label: None, layout,
            entries: &resources.iter().enumerate().map(|(i, r)| wgpu::BindGroupEntry { binding: i as u32, resource: r.clone() }).collect::<Vec<_>>() });
        let piece = |low: [u32; 3], size: [u32; 3], row: u32, to: &wgpu::Buffer| {
            let of = Piece { low, row, size, unit: (set.across / set.speed).powi(2), speed: 1.0 / set.speed, _pad: [0.0; 3] };
            let of = device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: None, contents: bytemuck::bytes_of(&of), usage: wgpu::BufferUsages::UNIFORM });
            group(&l_piece, &[of.as_entire_binding(), to.as_entire_binding(), tally.as_entire_binding()])
        };
        let pieces = (0..size[2].div_ceil(LAYERS)).map(|k| {
            let deep = LAYERS.min(size[2] - k * LAYERS);
            (piece([low[0], low[1], low[2] + k * LAYERS], [size[0], size[1], deep], row, &slab), deep)
        }).collect();
        let cut = piece([0, set.middle, 0], [grid[0], 1, grid[2]], grid[0], &line);
        let l_none = layout(&[]);
        let pl = device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: None, bind_group_layouts: &[&solver.bgl0, &l_none, &l_piece], push_constant_ranges: &[] });
        let compute = |name| device.create_compute_pipeline(&wgpu::ComputePipelineDescriptor { label: Some(name), layout: Some(&pl), module: &solver.module, entry_point: Some(name), compilation_options: Default::default(), cache: None });

        let texture = |size: [u32; 3], dimension, format, usage| device.create_texture(&wgpu::TextureDescriptor { label: None, size: wgpu::Extent3d { width: size[0], height: size[1], depth_or_array_layers: size[2] },
            mip_level_count: 1, sample_count: 1, dimension, format, usage, view_formats: &[] });
        use wgpu::{TextureDimension as D, TextureFormat as F, TextureUsages as U};
        let space = texture(size, D::D3, F::Rg16Float, U::COPY_DST | U::TEXTURE_BINDING);
        let fine = [WIDE * FINE, HIGH * FINE, 1];
        // The fourth part of a normal is unused; how far away the body is, is the depth.
        let normals = texture(fine, D::D2, F::Rgba16Float, U::RENDER_ATTACHMENT | U::TEXTURE_BINDING);
        let depth = texture(fine, D::D2, F::Depth32Float, U::RENDER_ATTACHMENT | U::TEXTURE_BINDING);
        let picture = texture([WIDE, HIGH, 1], D::D2, F::Rgba8Unorm, U::RENDER_ATTACHMENT | U::COPY_SRC);

        let shader = device.create_shader_module(wgpu::ShaderModuleDescriptor { label: Some("film"), source: wgpu::ShaderSource::Wgsl(RAYS.into()) });
        let view = device.create_buffer(&wgpu::BufferDescriptor { label: Some("view"), size: std::mem::size_of::<View>() as u64, usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST, mapped_at_creation: false });
        let both = wgpu::ShaderStages::VERTEX_FRAGMENT;
        let image = |sample_type, view_dimension| wgpu::BindingType::Texture { sample_type, view_dimension, multisampled: false };
        let l_body = layout(&[entry(0, both, uniform)]);
        let l_rays = layout(&[
            entry(0, both, uniform),
            entry(1, both, image(wgpu::TextureSampleType::Float { filterable: true }, wgpu::TextureViewDimension::D3)),
            entry(2, both, wgpu::BindingType::Sampler(wgpu::SamplerBindingType::Filtering)),
            entry(3, both, image(wgpu::TextureSampleType::Float { filterable: false }, wgpu::TextureViewDimension::D2)),
            entry(4, both, image(wgpu::TextureSampleType::Depth, wgpu::TextureViewDimension::D2)),
        ]);
        let smooth = device.create_sampler(&wgpu::SamplerDescriptor { mag_filter: wgpu::FilterMode::Linear, min_filter: wgpu::FilterMode::Linear, ..Default::default() });
        let seen = |t: &wgpu::Texture| t.create_view(&Default::default());
        let b_body = group(&l_body, &[view.as_entire_binding()]);
        let b_rays = group(&l_rays, &[view.as_entire_binding(), wgpu::BindingResource::TextureView(&seen(&space)), wgpu::BindingResource::Sampler(&smooth), wgpu::BindingResource::TextureView(&seen(&normals)), wgpu::BindingResource::TextureView(&seen(&depth))]);
        let render = |layout: &_, vertex, fragment, buffers: &[wgpu::VertexBufferLayout], format, depth_stencil| {
            let layout = device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: None, bind_group_layouts: &[layout], push_constant_ranges: &[] });
            device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
                label: Some(fragment), layout: Some(&layout), primitive: Default::default(), depth_stencil, multisample: Default::default(), multiview: None, cache: None,
                vertex: wgpu::VertexState { module: &shader, entry_point: Some(vertex), compilation_options: Default::default(), buffers },
                fragment: Some(wgpu::FragmentState { module: &shader, entry_point: Some(fragment), compilation_options: Default::default(), targets: &[Some(wgpu::ColorTargetState { format, blend: None, write_mask: wgpu::ColorWrites::ALL })] }),
            })
        };
        let corners = rounded(set.tris);
        Ok(Film {
            p_turning: compute("turning"),
            p_cut: compute("cut"),
            p_body: render(&l_body, "corner", "skin", &[wgpu::VertexBufferLayout { array_stride: 24, step_mode: wgpu::VertexStepMode::Vertex, attributes: &wgpu::vertex_attr_array![0 => Float32x3, 1 => Float32x3] }], F::Rgba16Float,
                Some(wgpu::DepthStencilState { format: F::Depth32Float, depth_write_enabled: true, depth_compare: wgpu::CompareFunction::Greater, stencil: Default::default(), bias: Default::default() })),
            p_rays: render(&l_rays, "whole", "rays", &[], F::Rgba8Unorm, None),
            body: (device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: Some("body"), contents: bytemuck::cast_slice(&corners), usage: wgpu::BufferUsages::VERTEX }), corners.len() as u32),
            read: device.create_buffer(&wgpu::BufferDescriptor { label: Some("picture"), size: u64::from(WIDE * HIGH * 4), usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ, mapped_at_creation: false }),
            none: group(&l_none, &[]), pieces, cut, slab, line, tally, space, low, size, row, scene, normals, depth, picture, view, b_body, b_rays,
        })
    }

    /// Looks at the flow as it is now, after an even step. Returns how many cells turn how strongly, for `level`.
    pub fn take(&self, solver: &Solver) -> Vec<u32> {
        assert!(solver.steps & 1 == 0);
        let GpuContext { device, queue, .. } = &solver.ctx;
        queue.write_buffer(&self.tally, 0, &[0; BINS * 4]);
        for (k, (piece, deep)) in self.pieces.iter().enumerate() {
            let mut enc = device.create_command_encoder(&Default::default());
            {
                let mut pass = enc.begin_compute_pass(&Default::default());
                pass.set_pipeline(&self.p_turning);
                pass.set_bind_group(0, &solver.bg0, &[0]);
                pass.set_bind_group(1, &self.none, &[]);
                pass.set_bind_group(2, piece, &[]);
                pass.dispatch_workgroups(self.size[0].div_ceil(64), self.size[1], *deep);
            }
            enc.copy_buffer_to_texture(
                wgpu::TexelCopyBufferInfo { buffer: &self.slab, layout: wgpu::TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(self.row * 4), rows_per_image: Some(self.size[1]) } },
                wgpu::TexelCopyTextureInfo { texture: &self.space, mip_level: 0, origin: wgpu::Origin3d { x: 0, y: 0, z: k as u32 * LAYERS }, aspect: wgpu::TextureAspect::All },
                wgpu::Extent3d { width: self.size[0], height: self.size[1], depth_or_array_layers: *deep },
            );
            queue.submit(Some(enc.finish()));
        }
        bytemuck::cast_slice(&fetch(&solver.ctx, &self.tally)).to_vec()
    }

    /// Speeds in the upright plane through the middle of the body.
    pub fn cut(&self, solver: &Solver) -> Vec<f32> {
        let mut enc = solver.ctx.device.create_command_encoder(&Default::default());
        {
            let mut pass = enc.begin_compute_pass(&Default::default());
            pass.set_pipeline(&self.p_cut);
            pass.set_bind_group(0, &solver.bg0, &[0]);
            pass.set_bind_group(1, &self.none, &[]);
            pass.set_bind_group(2, &self.cut, &[]);
            pass.dispatch_workgroups(solver.nx.div_ceil(64), 1, solver.nz);
        }
        solver.ctx.queue.submit(Some(enc.finish()));
        bytemuck::cast_slice(&fetch(&solver.ctx, &self.line)).to_vec()
    }

    /// The picture from one side, in red, green and blue.
    pub fn draw(&self, ctx: &GpuContext, level: f32, fastest: f32, colors: &[[f32; 3]; 9], ground: [f32; 3], turn: f32, tilt: f32) -> Vec<u8> {
        let [eye, ahead, right, up] = stand(self.scene, turn, tilt);
        let wide = |v: [f32; 3], w: f32| [v[0], v[1], v[2], w];
        let view = View {
            eye: wide(eye, level), ahead: wide(ahead, fastest), right: wide(right, HALF_VIEW * WIDE as f32 / HIGH as f32), up: wide(up, HALF_VIEW),
            low: wide(self.low.map(|v| v as f32), 0.0), size: wide(self.size.map(|v| v as f32), 0.0), ground: wide(ground, 1.0), colors: colors.map(|c| wide(c, 1.0)),
        };
        ctx.queue.write_buffer(&self.view, 0, bytemuck::bytes_of(&view));
        let [normals, depth, picture] = [&self.normals, &self.depth, &self.picture].map(|t| t.create_view(&Default::default()));
        let mut enc = ctx.device.create_command_encoder(&Default::default());
        {
            let mut pass = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                color_attachments: &[Some(wgpu::RenderPassColorAttachment { view: &normals, depth_slice: None, resolve_target: None, ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color::TRANSPARENT), store: wgpu::StoreOp::Store } })],
                depth_stencil_attachment: Some(wgpu::RenderPassDepthStencilAttachment { view: &depth, depth_ops: Some(wgpu::Operations { load: wgpu::LoadOp::Clear(0.0), store: wgpu::StoreOp::Store }), stencil_ops: None }),
                ..Default::default()
            });
            pass.set_pipeline(&self.p_body);
            pass.set_bind_group(0, &self.b_body, &[]);
            pass.set_vertex_buffer(0, self.body.0.slice(..));
            pass.draw(0..self.body.1, 0..1);
        }
        for k in 0..HIGH.div_ceil(LINES) {
            {
                let mut pass = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                    color_attachments: &[Some(wgpu::RenderPassColorAttachment { view: &picture, depth_slice: None, resolve_target: None, ops: wgpu::Operations { load: if k == 0 { wgpu::LoadOp::Clear(wgpu::Color::BLACK) } else { wgpu::LoadOp::Load }, store: wgpu::StoreOp::Store } })],
                    ..Default::default()
                });
                pass.set_scissor_rect(0, k * LINES, WIDE, LINES.min(HIGH - k * LINES));
                pass.set_pipeline(&self.p_rays);
                pass.set_bind_group(0, &self.b_rays, &[]);
                pass.draw(0..3, 0..1);
            }
            ctx.queue.submit(Some(std::mem::replace(&mut enc, ctx.device.create_command_encoder(&Default::default())).finish()));
        }
        enc.copy_texture_to_buffer(
            wgpu::TexelCopyTextureInfo { texture: &self.picture, mip_level: 0, origin: wgpu::Origin3d::ZERO, aspect: wgpu::TextureAspect::All },
            wgpu::TexelCopyBufferInfo { buffer: &self.read, layout: wgpu::TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(WIDE * 4), rows_per_image: Some(HIGH) } },
            wgpu::Extent3d { width: WIDE, height: HIGH, depth_or_array_layers: 1 },
        );
        ctx.queue.submit(Some(enc.finish()));
        mapped(&ctx.device, &self.read).chunks_exact(4).flat_map(|p| [p[0], p[1], p[2]]).collect()
    }
}

fn mapped(device: &wgpu::Device, from: &wgpu::Buffer) -> Vec<u8> {
    let (tx, rx) = mpsc::channel();
    from.slice(..).map_async(wgpu::MapMode::Read, move |r| { let _ = tx.send(r); });
    let _ = device.poll(wgpu::PollType::wait_indefinitely());
    rx.recv().unwrap().unwrap();
    let out = from.slice(..).get_mapped_range().to_vec();
    from.unmap();
    out
}
fn fetch(ctx: &GpuContext, from: &wgpu::Buffer) -> Vec<u8> {
    let to = ctx.device.create_buffer(&wgpu::BufferDescriptor { label: None, size: from.size(), usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ, mapped_at_creation: false });
    let mut enc = ctx.device.create_command_encoder(&Default::default());
    enc.copy_buffer_to_buffer(from, 0, &to, 0, from.size());
    ctx.queue.submit(Some(enc.finish()));
    mapped(&ctx.device, &to)
}

/// The level that this share of the cells that turn at all is above: the same density of vortices for every body and any number of cells.
pub fn level(tally: &[u32], share: f64) -> f32 {
    let all: f64 = tally.iter().skip(16).map(|n| f64::from(*n)).sum(); // from Q = 1 upwards
    let mut above = 0.0;
    for (i, n) in tally.iter().enumerate().rev() {
        above += f64::from(*n);
        if above > 0.0 && above >= share * all { return (i as f32 / 4.0 - 4.0).exp2().max(1.0); }
    }
    1.0
}

const RAYS: &str = r#"
struct View { eye: vec4<f32>, ahead: vec4<f32>, right: vec4<f32>, up: vec4<f32>, low: vec4<f32>, size: vec4<f32>, ground: vec4<f32>, colors: array<vec4<f32>, 9> };
@group(0) @binding(0) var<uniform> V: View;
@group(0) @binding(1) var space: texture_3d<f32>;
@group(0) @binding(2) var smooth_: sampler;
@group(0) @binding(3) var normals: texture_2d<f32>;
@group(0) @binding(4) var depth: texture_depth_2d;

struct Corner { @builtin(position) at: vec4<f32>, @location(0) normal: vec3<f32> };

// The depth is one over the distance along the view: near is large.
@vertex fn corner(@location(0) p: vec3<f32>, @location(1) n: vec3<f32>) -> Corner {
    let d = p - V.eye.xyz;
    let far = dot(d, V.ahead.xyz);
    return Corner(vec4<f32>(dot(d, V.right.xyz) / V.right.w, dot(d, V.up.xyz) / V.up.w, 1.0, far), n);
}
@fragment fn skin(c: Corner) -> @location(0) vec4<f32> { return vec4<f32>(normalize(c.normal), 1.0); }

@vertex fn whole(@builtin(vertex_index) i: u32) -> @builtin(position) vec4<f32> { return vec4<f32>(f32(i & 1u) * 4.0 - 1.0, f32(i >> 1u) * 4.0 - 1.0, 0.0, 1.0); }

fn at(p: vec3<f32>) -> vec2<f32> { return textureSampleLevel(space, smooth_, (p - V.low.xyz + 0.5) / V.size.xyz, 0.0).xy; }
fn color(v: f32) -> vec3<f32> {
    let k = clamp(v, 0.0, 1.0) * 8.0;
    let i = min(u32(k), 7u);
    return mix(V.colors[i].rgb, V.colors[i + 1u].rgb, k - f32(i));
}

const STEP: f32 = 0.7;
fn ray(spot: vec2<u32>) -> vec3<f32> {
    let wide = vec2<f32>(textureDimensions(normals));
    let s = (vec2<f32>(spot) + 0.5) / wide * 2.0 - 1.0;
    let along = V.ahead.xyz + V.right.xyz * (s.x * V.right.w) - V.up.xyz * (s.y * V.up.w);
    let long = length(along);
    let d = along / long;
    let one = (V.low.xyz - V.eye.xyz) / d;
    let two = (V.low.xyz + V.size.xyz - 1.0 - V.eye.xyz) / d;
    let first = min(one, two); let last = max(one, two);
    var t = max(0.0, max(first.x, max(first.y, first.z)));
    let z = textureLoad(depth, spot, 0);
    let body = select(1e9, long / max(z, 1e-9), z > 0.0);
    let end = min(body, min(last.x, min(last.y, last.z)));
    var before = 0.0;
    loop {
        if t >= end { break; }
        let v = at(V.eye.xyz + d * t).x;
        if v > V.eye.w {
            var a = t - STEP; var b = t;
            for (var i = 0; i < 4; i++) { let m = 0.5 * (a + b); if at(V.eye.xyz + d * m).x > V.eye.w { b = m; } else { a = m; } }
            let p = V.eye.xyz + d * b;
            let e = vec2<f32>(0.8, 0.0);
            let n = vec3<f32>(at(p + e.xyy).x - at(p - e.xyy).x, at(p + e.yxy).x - at(p - e.yxy).x, at(p + e.yyx).x - at(p - e.yyx).x);
            let light = abs(dot(n, d)) / max(length(n), 1e-20);
            return color(at(p).y / V.ahead.w) * (0.12 + 0.88 * light);
        }
        before = v;
        t += STEP;
    }
    if z > 0.0 { return vec3<f32>(0.16 + 0.66 * abs(dot(textureLoad(normals, spot, 0).xyz, d))); }
    return V.ground.rgb;
}
@fragment fn rays(@builtin(position) at: vec4<f32>) -> @location(0) vec4<f32> {
    let spot = vec2<u32>(at.xy) * 2u;
    return vec4<f32>(0.25 * (ray(spot) + ray(spot + vec2<u32>(1u, 0u)) + ray(spot + vec2<u32>(0u, 1u)) + ray(spot + 1u)), 1.0);
}
"#;

#[cfg(test)]
mod tests {
    use super::*;

    /// Every corner of the scene is in the picture, and one touches each of two opposite edges, from any side.
    #[test]
    fn everything_is_in_the_picture() {
        let scene = [[10.0, 5.0, 3.0], [150.0, 60.0, 40.0]];
        for turn in 0..12 {
            let [eye, ahead, right, up] = stand(scene, turn as f32 * 0.5236, 0.35);
            let seen: Vec<[f32; 2]> = (0..8).map(|k| { let p = minus(std::array::from_fn(|i| scene[k >> i & 1][i]), eye); let far = dot(p, ahead); [dot(p, right) / far / (HALF_VIEW * 1.6), dot(p, up) / far / HALF_VIEW] }).collect();
            let most = seen.iter().flatten().fold(0.0f32, |a, v| a.max(v.abs()));
            assert!((most - 0.94).abs() < 1e-3, "{turn} {most}");
        }
    }

    #[test]
    fn a_level_leaves_the_share_that_was_asked_for() {
        let mut tally = vec![0u32; BINS];
        for n in &mut tally[16..56] { *n = 100; }
        assert_eq!(level(&tally, 0.1), 2.0f32.powf(52.0 / 4.0 - 4.0));
        assert_eq!(level(&[0; BINS], 0.1), 1.0);
    }

    /// Eddies in a box whose strongest turning is known: (speed / size)^2, with the size of the box over 2 pi. Needs a graphics card.
    #[test]
    fn turning_and_speed_are_measured_and_drawn() {
        let Ok(ctx) = GpuContext::init("auto", false) else { return };
        let (n, fast) = (64u32, 0.05f32);
        let mut solver = Solver::new(ctx, n, n, n, 1.9, 0.0, 0.0, fast, &vec![0; (n * n * n) as usize], &[], &[], &[], &[], &[], None, 2).unwrap();
        solver.init_tgv();
        let tris = [Tri { a: [20.0, 20.0, 20.0], b: [30.0, 20.0, 20.0], c: [20.0, 30.0, 30.0] }];
        let film = Film::new(&solver, Set { tris: &tris, keep: n, through: false, speed: fast, across: 4.0 * n as f32 / std::f32::consts::TAU, middle: 0 }).unwrap();
        let tally = film.take(&solver);
        // Sixteen, a little less for the size of the cells: the last bin below it.
        assert_eq!(tally.iter().rposition(|n| *n > 0), Some(31), "{tally:?}");
        let most = film.cut(&solver).iter().fold(0.0f32, |a, v| a.max(*v));
        assert!((most / fast - 1.0).abs() < 0.01, "{most}");
        let picture = |level| film.draw(&solver.ctx, level, 1.0, &[[1.0, 0.0, 0.0]; 9], [0.0; 3], 0.5, 0.4);
        let red = |rgb: Vec<u8>| rgb.chunks_exact(3).filter(|p| p[0] > 30 && p[1] == 0).count();
        assert!(red(picture(8.0)) > 1000 && red(picture(20.0)) == 0);
    }

    #[test]
    fn a_box_keeps_its_edges_and_a_roof_is_round() {
        let t = |a, b, c| Tri { a, b, c };
        let flat = rounded(&[t([0.0; 3], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]), t([0.0; 3], [0.0, 0.0, 1.0], [1.0, 0.0, 0.0])]);
        assert_eq!((flat[0][1], flat[3][1]), ([0.0, 0.0, 1.0], [0.0, 1.0, 0.0]));
        let bent = rounded(&[t([0.0; 3], [1.0, 0.0, 0.1], [0.0, 1.0, 0.0]), t([0.0; 3], [0.0, 1.0, 0.0], [-1.0, 0.0, 0.1])]);
        assert!(bent[0][1][0].abs() < 1e-6 && bent[0][1][2] > 0.999);
    }
}
