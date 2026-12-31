//! Offscreen GPU rasterizer. Rune currently consumes straight RGBA on this path.
use super::*;
use std::collections::VecDeque;
use std::sync::{
    Mutex, OnceLock,
    atomic::{AtomicU64, Ordering},
};
use wgpu::{self as g, util::DeviceExt};

#[path = "../../solvers/hardware.rs"]
mod hardware;
const COLOR: g::TextureFormat = g::TextureFormat::Rgba8UnormSrgb;
const DEPTH: g::TextureFormat = g::TextureFormat::Depth32Float;
const SHAPE: g::TextureFormat = g::TextureFormat::R8Unorm;
const BUDGET: usize = 192 << 20;
static GPU: OnceLock<Option<Mutex<Renderer>>> = OnceLock::new();
pub(super) fn id() -> u64 {
    static NEXT: AtomicU64 = AtomicU64::new(1);
    NEXT.fetch_add(1, Ordering::Relaxed)
}
struct Drawing {
    id: u64,
    bytes: usize,
    objects: g::Buffer,
    opaque: g::RenderBundle,
    clear: Option<(g::RenderBundle, g::RenderBundle)>,
    glass: g::RenderBundle,
    shape: g::RenderBundle,
}
struct Frame {
    size: g::Extent3d,
    color: g::Texture,
    msaa: Option<g::TextureView>,
    depth: g::TextureView,
    /// Where the picked parts are, and the same with every sample.
    shape: g::TextureView,
    shape_msaa: Option<g::TextureView>,
    stage: g::Buffer,
    stride: u32,
}
struct Renderer {
    device: g::Device,
    queue: g::Queue,
    layout: g::BindGroupLayout,
    opaque: g::RenderPipeline,
    clear_depth: g::RenderPipeline,
    clear_color: g::RenderPipeline,
    glass: g::RenderPipeline,
    shape: g::RenderPipeline,
    contour: g::RenderPipeline,
    sampler: g::Sampler,
    samples: u32,
    cache: VecDeque<Drawing>,
    frame: Option<Frame>,
    timer: Option<(g::QuerySet, g::Buffer)>,
    indirect: bool,
}
pub(super) fn draw(
    model: &Model,
    shot: Shot,
    places: &[M4],
    stood: &[M4],
    center: V3,
    plane: [f32; 4],
    hidden: &dyn Fn(usize) -> bool,
) -> Option<Vec<u8>> {
    let gpu = GPU
        .get_or_init(|| match Renderer::new() {
            Ok(g) => Some(Mutex::new(g)),
            Err(e) => {
                eprintln!("Viewer GPU unavailable. {e}");
                None
            }
        })
        .as_ref()?;
    gpu.lock()
        .ok()?
        .paint(model, shot, places, stood, center, plane, hidden)
}
impl Renderer {
    fn new() -> Result<Self, String> {
        let adapter = hardware::select("auto", 1, 1)?;
        let samples = if [COLOR, DEPTH].iter().all(|&format| {
            adapter
                .get_texture_format_features(format)
                .flags
                .sample_count_supported(4)
        }) {
            4
        } else {
            1
        };
        let mut features = adapter.features() & g::Features::INDIRECT_FIRST_INSTANCE;
        if std::env::var_os("OV_VIEW_TIMING").is_some() {
            features |= adapter.features() & g::Features::TIMESTAMP_QUERY;
        }
        let (device, queue) = pollster::block_on(adapter.request_device(&g::DeviceDescriptor {
            required_features: features,
            ..Default::default()
        }))
        .map_err(|e| e.to_string())?;
        let shader = device.create_shader_module(g::include_wgsl!("surface.wgsl"));
        let layout = device.create_bind_group_layout(&g::BindGroupLayoutDescriptor {
            label: Some("Engineering surface bindings"),
            entries: &[
                g::BindGroupLayoutEntry {
                    binding: 0,
                    visibility: g::ShaderStages::VERTEX,
                    ty: g::BindingType::Buffer {
                        ty: g::BufferBindingType::Storage { read_only: true },
                        has_dynamic_offset: false,
                        min_binding_size: None,
                    },
                    count: None,
                },
                g::BindGroupLayoutEntry {
                    binding: 1,
                    visibility: g::ShaderStages::FRAGMENT,
                    ty: g::BindingType::Texture {
                        sample_type: g::TextureSampleType::Float { filterable: true },
                        view_dimension: g::TextureViewDimension::D2,
                        multisampled: false,
                    },
                    count: None,
                },
                g::BindGroupLayoutEntry {
                    binding: 2,
                    visibility: g::ShaderStages::FRAGMENT,
                    ty: g::BindingType::Sampler(g::SamplerBindingType::Filtering),
                    count: None,
                },
            ],
        });
        let pipe_layout = device.create_pipeline_layout(&g::PipelineLayoutDescriptor {
            label: Some("Engineering surface layout"),
            bind_group_layouts: &[&layout],
            push_constant_ranges: &[],
        });
        let vbuf = [g::VertexBufferLayout {
            array_stride: 36,
            step_mode: g::VertexStepMode::Vertex,
            attributes: &g::vertex_attr_array![0 => Float32x3, 1 => Float32x3, 2 => Float32x2, 3 => Float32],
        }];
        let make = |label, frag, depth: Option<(bool, g::CompareFunction)>, target| {
            device.create_render_pipeline(&g::RenderPipelineDescriptor {
                label: Some(label),
                layout: Some(&pipe_layout),
                vertex: g::VertexState {
                    module: &shader,
                    entry_point: Some("project"),
                    compilation_options: Default::default(),
                    buffers: &vbuf,
                },
                primitive: Default::default(),
                multisample: g::MultisampleState { count: samples, ..Default::default() },
                depth_stencil: depth.map(|(depth_write_enabled, depth_compare)| g::DepthStencilState {
                    format: DEPTH,
                    depth_write_enabled,
                    depth_compare,
                    stencil: Default::default(),
                    bias: Default::default(),
                }),
                fragment: Some(g::FragmentState {
                    module: &shader,
                    entry_point: Some(frag),
                    compilation_options: Default::default(),
                    targets: &[Some(target)],
                }),
                multiview: None,
                cache: None,
            })
        };
        let opaque = make("Engineering surfaces", "paint", Some((true, g::CompareFunction::Less)), COLOR.into());
        let over = g::ColorTargetState { format: COLOR, blend: Some(g::BlendState::ALPHA_BLENDING), write_mask: g::ColorWrites::ALL };
        let clear_depth = make(
            "Translucent depth pre-pass",
            "mask",
            Some((true, g::CompareFunction::Less)),
            g::ColorTargetState { format: COLOR, blend: None, write_mask: g::ColorWrites::empty() },
        );
        let clear_color = make(
            "Translucent surfaces",
            "paint",
            Some((false, g::CompareFunction::LessEqual)),
            over.clone(),
        );
        let glass = make("Glass around a picked part", "glass", Some((false, g::CompareFunction::Less)), over.clone());
        let shape = make("Picked parts", "shape", None, SHAPE.into());
        let contour = device.create_render_pipeline(&g::RenderPipelineDescriptor {
            label: Some("Contour"),
            layout: Some(&pipe_layout),
            vertex: g::VertexState { module: &shader, entry_point: Some("sheet"), compilation_options: Default::default(), buffers: &[] },
            primitive: Default::default(),
            multisample: Default::default(),
            depth_stencil: None,
            fragment: Some(g::FragmentState { module: &shader, entry_point: Some("contour"), compilation_options: Default::default(), targets: &[Some(over)] }),
            multiview: None,
            cache: None,
        });
        let sampler = device.create_sampler(&g::SamplerDescriptor {
            mag_filter: g::FilterMode::Linear,
            min_filter: g::FilterMode::Linear,
            mipmap_filter: g::FilterMode::Linear,
            ..Default::default()
        });
        eprintln!(
            "Viewer on {} ({:?}, {}x MSAA)",
            adapter.get_info().name,
            adapter.get_info().backend,
            samples,
        );
        let timer = features.contains(g::Features::TIMESTAMP_QUERY).then(|| {
            (
                device.create_query_set(&g::QuerySetDescriptor {
                    label: None,
                    ty: g::QueryType::Timestamp,
                    count: 2,
                }),
                device.create_buffer(&g::BufferDescriptor {
                    label: None,
                    size: 16,
                    usage: g::BufferUsages::QUERY_RESOLVE | g::BufferUsages::COPY_SRC,
                    mapped_at_creation: false,
                }),
            )
        });
        Ok(Self {
            device,
            queue,
            layout,
            opaque,
            clear_depth,
            clear_color,
            glass,
            shape,
            contour,
            sampler,
            samples,
            cache: VecDeque::new(),
            frame: None,
            timer,
            indirect: features.contains(g::Features::INDIRECT_FIRST_INSTANCE),
        })
    }
    fn prepare(&mut self, m: &Model) -> Option<()> {
        if let Some(i) = self.cache.iter().position(|x| x.id == m.id) {
            let hit = self.cache.remove(i)?;
            self.cache.push_back(hit);
            return Some(());
        }
        let bytes: usize = m
            .parts
            .iter()
            .map(|p| {
                p.points.len() * 36
                    + 176
                    + p.skin
                        .as_ref()
                        .map_or(4, |s| s.0.iter().map(|l| l.2.len()).sum())
            })
            .sum();
        if bytes > BUDGET
            || m.parts.is_empty()
            || m.parts.len() * 176 > self.device.limits().max_storage_buffer_binding_size as usize
        {
            return None;
        }
        while self.cache.len() >= 8
            || self.cache.iter().map(|b| b.bytes).sum::<usize>() + bytes > BUDGET
        {
            self.cache.pop_front()?;
        }
        let device = &self.device;
        let objects = device.create_buffer(&g::BufferDescriptor {
            label: None,
            size: m.parts.len() as u64 * 176,
            usage: g::BufferUsages::STORAGE | g::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        let mut opaque_draws = Vec::new();
        let mut clear_draws = Vec::new();
        let white = Skin::new(1, 1, vec![255; 4]);
        let mut textures = std::collections::HashMap::new();
        for (i, p) in m.parts.iter().enumerate() {
            if p.points.is_empty() {
                continue;
            }
            let skin = p.skin.as_deref().unwrap_or(&white);
            let (w, h, _) = &skin.0[0];
            if *w.max(h) > device.limits().max_texture_dimension_2d as usize {
                return None;
            }
            let group = textures.entry(skin as *const Skin).or_insert_with(|| {
                let texture = device.create_texture(&g::TextureDescriptor {
                    label: None,
                    size: g::Extent3d {
                        width: *w as u32,
                        height: *h as u32,
                        depth_or_array_layers: 1,
                    },
                    mip_level_count: skin.0.len() as u32,
                    sample_count: 1,
                    dimension: g::TextureDimension::D2,
                    format: COLOR,
                    usage: g::TextureUsages::TEXTURE_BINDING | g::TextureUsages::COPY_DST,
                    view_formats: &[],
                });
                for (level, (w, h, rgba)) in skin.0.iter().enumerate() {
                    self.queue.write_texture(
                        g::TexelCopyTextureInfo {
                            mip_level: level as u32,
                            ..texture.as_image_copy()
                        },
                        rgba,
                        g::TexelCopyBufferLayout {
                            bytes_per_row: Some(*w as u32 * 4),
                            ..Default::default()
                        },
                        g::Extent3d {
                            width: *w as u32,
                            height: *h as u32,
                            depth_or_array_layers: 1,
                        },
                    );
                }
                device.create_bind_group(&g::BindGroupDescriptor {
                    label: None,
                    layout: &self.layout,
                    entries: &[
                        g::BindGroupEntry {
                            binding: 0,
                            resource: objects.as_entire_binding(),
                        },
                        g::BindGroupEntry {
                            binding: 1,
                            resource: g::BindingResource::TextureView(
                                &texture.create_view(&Default::default()),
                            ),
                        },
                        g::BindGroupEntry {
                            binding: 2,
                            resource: g::BindingResource::Sampler(&self.sampler),
                        },
                    ],
                })
            });
            let target = if p.clear { &mut clear_draws } else { &mut opaque_draws };
            // Repeated geometry under consecutive poses in the same pass can share a single draw.
            if i > 0 {
                let prev = &m.parts[i - 1];
                if prev.clear == p.clear
                    && prev.points == p.points
                    && prev.normals == p.normals
                    && prev.uvs == p.uvs
                    && prev.occlusion == p.occlusion
                    && std::ptr::eq(prev.skin.as_deref().unwrap_or(&white), skin)
                    && let Some((_, _, _, end)) = target.last_mut()
                    && *end == i
                {
                    *end = i + 1;
                    continue;
                }
            }
            let mut vertices = Vec::with_capacity(p.points.len() * 9);
            for (j, (pos, n)) in p.points.iter().zip(&p.normals).enumerate() {
                vertices.extend_from_slice(pos);
                vertices.extend_from_slice(n);
                vertices.extend_from_slice(p.uvs.get(j).unwrap_or(&[0.; 2]));
                vertices.push(p.occlusion.get(j).copied().unwrap_or(1.));
            }
            let buf = device.create_buffer_init(&g::util::BufferInitDescriptor {
                label: None,
                usage: g::BufferUsages::VERTEX,
                contents: bytemuck::cast_slice(&vertices),
            });
            target.push((i, buf, group.clone(), i + 1));
        }
        let record = |pipeline: &g::RenderPipeline, list: &[(usize, g::Buffer, g::BindGroup, usize)], format: g::TextureFormat| {
            let indirect = (self.indirect && list.len() > 1).then(|| {
                let args: Vec<[u32; 4]> = list
                    .iter()
                    .map(|(i, _, _, end)| [m.parts[*i].points.len() as u32, (end - i) as u32, 0, *i as u32])
                    .collect();
                device.create_buffer_init(&g::util::BufferInitDescriptor {
                    label: Some("Scene draws"),
                    usage: g::BufferUsages::INDIRECT,
                    contents: bytemuck::cast_slice(&args),
                })
            });
            let mut enc = device.create_render_bundle_encoder(&g::RenderBundleEncoderDescriptor {
                label: None,
                color_formats: &[Some(format)],
                depth_stencil: (format == COLOR).then_some(g::RenderBundleDepthStencil {
                    format: DEPTH,
                    depth_read_only: false,
                    stencil_read_only: true,
                }),
                sample_count: self.samples,
                multiview: None,
            });
            enc.set_pipeline(pipeline);
            for (j, (i, buf, group, end)) in list.iter().enumerate() {
                let i = *i;
                enc.set_bind_group(0, group, &[]);
                enc.set_vertex_buffer(0, buf.slice(..));
                if let Some(buf) = &indirect {
                    enc.draw_indirect(buf, 16 * j as u64);
                } else {
                    enc.draw(0..m.parts[i].points.len() as u32, i as u32..*end as u32);
                }
            }
            enc.finish(&Default::default())
        };
        let opaque = record(&self.opaque, &opaque_draws, COLOR);
        let clear = (!clear_draws.is_empty()).then(|| (record(&self.clear_depth, &clear_draws, COLOR), record(&self.clear_color, &clear_draws, COLOR)));
        opaque_draws.append(&mut clear_draws);
        let (glass, shape) = (record(&self.glass, &opaque_draws, COLOR), record(&self.shape, &opaque_draws, SHAPE));
        self.cache.push_back(Drawing {
            id: m.id,
            bytes,
            objects,
            opaque,
            clear,
            glass,
            shape,
        });
        Some(())
    }
    fn paint(
        &mut self,
        m: &Model,
        s: Shot,
        places: &[M4],
        stood: &[M4],
        center: V3,
        plane: [f32; 4],
        hidden: &dyn Fn(usize) -> bool,
    ) -> Option<Vec<u8>> {
        if s.width == 0
            || s.height == 0
            || s.width.max(s.height) > 4096
            || s.width * s.height > 9_000_000
        {
            return None;
        }
        self.prepare(m)?;
        let draw = self.cache.back()?;
        let [x, y, z] = s.eye.axes();
        let (w, h) = (s.width as u32, s.height as u32);
        let k = s.look.scale(s.eye.zoom, [w as f32, h as f32]) * 2.;
        let mut uniforms = Vec::with_capacity(m.parts.len() * 44);
        for (i, p) in m.parts.iter().enumerate() {
            uniforms.extend_from_slice(
                p.node
                    .map(|n| &places[n])
                    .or_else(|| stood.get(p.unit))
                    .unwrap_or(&ONE),
            );
            let flags = if hidden(i) {
                -1.
            } else {
                ((s.wire as u32) | ((p.clear as u32) << 1) | (((p.clear && p.reference()) as u32) << 2) | ((s.shines(&p.name) as u32) << 3) | ((s.glazes(p) as u32) << 4)) as f32
            };
            for (v, a) in [
                (p.color, flags),
                (
                    center,
                    (p.finish[0] * 255.).round() + (p.finish[1] * 255.).round() * 256.,
                ),
                (x, k / w as f32),
                (y, k / h as f32),
                (z, 0.02 / s.look.reach.max(m.radius)),
            ] {
                uniforms.extend_from_slice(&v);
                uniforms.push(a);
            }
            uniforms.extend_from_slice(&plane);
            uniforms.extend_from_slice(&[p.made(s.at) as f32, 0., 0., 0.]);
        }
        self.queue
            .write_buffer(&draw.objects, 0, bytemuck::cast_slice(&uniforms));
        let size = g::Extent3d {
            width: w,
            height: h,
            depth_or_array_layers: 1,
        };
        let device = &self.device;
        if self.frame.as_ref().is_none_or(|f| f.size != size) {
            self.frame = None;
            let tex = |format, samples, uses| {
                device.create_texture(&g::TextureDescriptor {
                    label: None,
                    size,
                    mip_level_count: 1,
                    sample_count: samples,
                    dimension: g::TextureDimension::D2,
                    format,
                    usage: g::TextureUsages::RENDER_ATTACHMENT | uses,
                    view_formats: &[],
                })
            };
            let stride = (w * 4).next_multiple_of(256);
            self.frame = Some(Frame {
                size,
                color: tex(COLOR, 1, g::TextureUsages::COPY_SRC),
                msaa: (self.samples > 1)
                    .then(|| tex(COLOR, self.samples, g::TextureUsages::empty()).create_view(&Default::default())),
                depth: tex(DEPTH, self.samples, g::TextureUsages::empty()).create_view(&Default::default()),
                shape: tex(SHAPE, 1, g::TextureUsages::TEXTURE_BINDING).create_view(&Default::default()),
                shape_msaa: (self.samples > 1).then(|| tex(SHAPE, self.samples, g::TextureUsages::empty()).create_view(&Default::default())),
                stride,
                stage: device.create_buffer(&g::BufferDescriptor {
                    label: None,
                    size: u64::from(stride * h) + 16,
                    usage: g::BufferUsages::MAP_READ | g::BufferUsages::COPY_DST,
                    mapped_at_creation: false,
                }),
            });
        }
        let f = self.frame.as_ref()?;
        let mut enc = device.create_command_encoder(&Default::default());
        {
            let view = f.color.create_view(&Default::default());
            let mut pass = enc.begin_render_pass(&g::RenderPassDescriptor {
                timestamp_writes: self.timer.as_ref().map(|(set, _)| {
                    g::RenderPassTimestampWrites {
                        query_set: set,
                        beginning_of_pass_write_index: Some(0),
                        end_of_pass_write_index: Some(1),
                    }
                }),
                color_attachments: &[Some(g::RenderPassColorAttachment {
                    view: f.msaa.as_ref().unwrap_or(&view),
                    depth_slice: None,
                    resolve_target: f.msaa.is_some().then_some(&view),
                    ops: g::Operations {
                        load: g::LoadOp::Clear(g::Color::TRANSPARENT),
                        store: if f.msaa.is_some() { g::StoreOp::Discard } else { g::StoreOp::Store },
                    },
                })],
                depth_stencil_attachment: Some(g::RenderPassDepthStencilAttachment {
                    view: &f.depth,
                    depth_ops: Some(g::Operations {
                        load: g::LoadOp::Clear(1.),
                        store: g::StoreOp::Discard,
                    }),
                    stencil_ops: None,
                }),
                ..Default::default()
            });
            pass.execute_bundles([&draw.opaque]);
            if let Some((depth, color)) = &draw.clear {
                pass.execute_bundles([depth, color]);
            }
            if s.xray && !s.lit.is_empty() { pass.execute_bundles([&draw.glass]); }
        }
        if !s.lit.is_empty() {
            let flat = |view, resolve, load, store| g::RenderPassColorAttachment { view, depth_slice: None, resolve_target: resolve, ops: g::Operations { load, store } };
            let nothing = g::LoadOp::Clear(g::Color::TRANSPARENT);
            enc.begin_render_pass(&g::RenderPassDescriptor {
                color_attachments: &[Some(flat(f.shape_msaa.as_ref().unwrap_or(&f.shape), f.shape_msaa.is_some().then_some(&f.shape), nothing, if f.shape_msaa.is_some() { g::StoreOp::Discard } else { g::StoreOp::Store }))],
                ..Default::default()
            }).execute_bundles([&draw.shape]);
            let group = device.create_bind_group(&g::BindGroupDescriptor {
                label: None,
                layout: &self.layout,
                entries: &[
                    g::BindGroupEntry { binding: 0, resource: draw.objects.as_entire_binding() },
                    g::BindGroupEntry { binding: 1, resource: g::BindingResource::TextureView(&f.shape) },
                    g::BindGroupEntry { binding: 2, resource: g::BindingResource::Sampler(&self.sampler) },
                ],
            });
            let view = f.color.create_view(&Default::default());
            let mut pass = enc.begin_render_pass(&g::RenderPassDescriptor { color_attachments: &[Some(flat(&view, None, g::LoadOp::Load, g::StoreOp::Store))], ..Default::default() });
            pass.set_pipeline(&self.contour);
            pass.set_bind_group(0, &group, &[]);
            let dense = s.dense.round().max(1.) as u32;
            pass.draw(0..3, dense..dense + 1);
        }
        enc.copy_texture_to_buffer(
            f.color.as_image_copy(),
            g::TexelCopyBufferInfo {
                buffer: &f.stage,
                layout: g::TexelCopyBufferLayout {
                    bytes_per_row: Some(f.stride),
                    ..Default::default()
                },
            },
            size,
        );
        let pixels = u64::from(f.stride * h);
        if let Some((set, buf)) = &self.timer {
            enc.resolve_query_set(set, 0..2, buf, 0);
            enc.copy_buffer_to_buffer(buf, 0, &f.stage, pixels, 16);
        }
        let index = self.queue.submit([enc.finish()]);
        let slice = f.stage.slice(..);
        let (tx, rx) = std::sync::mpsc::channel();
        slice.map_async(g::MapMode::Read, move |r| {
            let _ = tx.send(r);
        });
        device
            .poll(g::PollType::Wait {
                submission_index: Some(index),
                timeout: None,
            })
            .ok()?;
        rx.recv().ok()?.ok()?;
        let mut out = Vec::with_capacity(s.width * s.height * 4);
        {
            let data = slice.get_mapped_range();
            let (image, stamp) = data.split_at(pixels as usize);
            for row in image.chunks_exact(f.stride as usize) {
                out.extend_from_slice(&row[..s.width * 4]);
            }
            if self.timer.is_some() {
                let stamps: &[u64] = bytemuck::cast_slice(stamp);
                eprintln!(
                    "GPU surface pass {:.3} ms",
                    stamps[1].saturating_sub(stamps[0]) as f64
                        * self.queue.get_timestamp_period() as f64
                        / 1e6
                );
            }
        }
        f.stage.unmap();
        // Resolve averages linear samples over transparent black. Rune expects straight alpha.
        for p in out.chunks_exact_mut(4).filter(|p| p[3] != 0 && p[3] != 255) {
            for j in 0..3 {
                p[j] = encode(LINEAR[p[j] as usize] * 255. / f32::from(p[3]));
            }
        }
        Some(out)
    }
}
