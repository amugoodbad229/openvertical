//! Cross-platform `wgpu` compute engine (Vulkan / Metal / DX12) for `ovair`.

use bytemuck::{Pod, Zeroable};
use wgpu::util::DeviceExt;

use crate::shader;

#[repr(C)]
#[derive(Copy, Clone, Debug, Pod, Zeroable)]
pub struct Params {
    pub nx: u32,
    pub ny: u32,
    pub nz: u32,
    pub n_cells: u32,
    pub rate: f32,
    pub sponge: f32,
    pub friction: f32,
    pub uneven: f32,
    pub n_near: u32,
    pub n_look: u32,
    pub step_slot: u32,
    pub wg_count: u32,
    pub bc_flags: u32,
    pub _pad0: u32,
    pub _pad1: u32,
    pub _pad2: u32,
}

pub struct GpuContext {
    pub device: wgpu::Device,
    pub queue: wgpu::Queue,
    pub adapter_name: String,
    pub backend_name: String,
    pub use_f16: bool,
    pub max_storage_binding: u32,
    pub uniform_align: u32,
}

impl GpuContext {
    pub fn init(backend_choice: &str, force_f32: bool) -> Result<Self, String> {
        let backends = match backend_choice {
            "vulkan" => wgpu::Backends::VULKAN,
            "dx12" => wgpu::Backends::DX12,
            "metal" => wgpu::Backends::METAL,
            _ => {
                // Prefer Vulkan on Windows/Linux (faster SPIR-V->PTX on NVIDIA & AMD), Metal on macOS; fallback to DX12.
                if cfg!(target_os = "macos") {
                    wgpu::Backends::METAL
                } else {
                    wgpu::Backends::VULKAN | wgpu::Backends::DX12
                }
            }
        };

        let instance = wgpu::Instance::new(&wgpu::InstanceDescriptor {
            backends,
            ..Default::default()
        });

        let adapter = pollster::block_on(async {
            if backend_choice == "auto" && cfg!(target_os = "windows") {
                // Explicitly try Vulkan first on Windows, then DX12
                let vk_inst = wgpu::Instance::new(&wgpu::InstanceDescriptor {
                    backends: wgpu::Backends::VULKAN,
                    ..Default::default()
                });
                if let Ok(a) = vk_inst
                    .request_adapter(&wgpu::RequestAdapterOptions {
                        power_preference: wgpu::PowerPreference::HighPerformance,
                        force_fallback_adapter: false,
                        compatible_surface: None,
                    })
                    .await
                {
                    return Ok(a);
                }
            }
            if let Ok(a) = instance
                .request_adapter(&wgpu::RequestAdapterOptions {
                    power_preference: wgpu::PowerPreference::HighPerformance,
                    force_fallback_adapter: false,
                    compatible_surface: None,
                })
                .await
            {
                return Ok(a);
            }
            // Software fallback (WARP on Windows, llvmpipe on Linux) when no hardware GPU is present
            instance
                .request_adapter(&wgpu::RequestAdapterOptions {
                    power_preference: wgpu::PowerPreference::LowPower,
                    force_fallback_adapter: true,
                    compatible_surface: None,
                })
                .await
        })
        .map_err(|e| format!("No GPU adapter found (Vulkan / Metal / DX12): {e}"))?;

        let info = adapter.get_info();
        let supported = adapter.features();
        let use_f16 = !force_f32 && supported.contains(wgpu::Features::SHADER_F16);
        let required_features = if use_f16 { wgpu::Features::SHADER_F16 } else { wgpu::Features::empty() };

        let mut limits = adapter.limits();
        // Clamp only to sensible values if adapter reports gigantic limits
        limits.max_storage_buffers_per_shader_stage = limits.max_storage_buffers_per_shader_stage.max(10);

        let (device, queue) = pollster::block_on(adapter.request_device(&wgpu::DeviceDescriptor {
            label: Some("ovair"),
            required_features,
            required_limits: limits.clone(),
            memory_hints: wgpu::MemoryHints::Performance,
            experimental_features: wgpu::ExperimentalFeatures::disabled(),
            trace: wgpu::Trace::Off,
        }))
        .map_err(|e| format!("Failed to create GPU device: {e}"))?;

        Ok(Self {
            device,
            queue,
            adapter_name: info.name,
            backend_name: format!("{:?}", info.backend),
            use_f16,
            max_storage_binding: limits.max_storage_buffer_binding_size,
            uniform_align: limits.min_uniform_buffer_offset_alignment.max(256),
        })
    }
}

pub struct Solver {
    pub ctx: GpuContext,
    pub nx: u32,
    pub ny: u32,
    pub nz: u32,
    pub n_near: u32,
    pub n_look: u32,
    pub wg_near: u32,
    pub steps: u64,
    pub bytes_per_cell: f64,
    pub vram_bytes: u64,

    batch_cap: u32,
    force_out_buf: wgpu::Buffer,
    force_read_buf: wgpu::Buffer,
    look_accum_buf: wgpu::Buffer,
    look_read_buf: wgpu::Buffer,
    aux_b_buf: wgpu::Buffer,
    energy_wg: u32,
    energy_read_buf: wgpu::Buffer,

    /// For the pictures of film.rs.
    pub module: wgpu::ShaderModule,
    pub bgl0: wgpu::BindGroupLayout,
    pub bg0: wgpu::BindGroup,
    bg1: wgpu::BindGroup,

    p_step_even: wgpu::ComputePipeline,
    p_step_odd: wgpu::ComputePipeline,
    p_beside_even: wgpu::ComputePipeline,
    p_beside_odd: wgpu::ComputePipeline,
    p_reduce_force: wgpu::ComputePipeline,
    p_init_wind: wgpu::ComputePipeline,
    p_init_tgv: wgpu::ComputePipeline,
    p_look: wgpu::ComputePipeline,
    p_energy: wgpu::ComputePipeline,
}

impl Solver {
    #[allow(clippy::too_many_arguments)]
    pub fn new(
        ctx: GpuContext,
        nx: u32,
        ny: u32,
        nz: u32,
        rate: f32,
        sponge: f32,
        friction: f32,
        uneven: f32,
        kind: &[u8],
        wind: &[[f32; 4]],
        near_at: &[u32],
        near_far: &[u32],
        near_skin: &[[f32; 4]],
        look_at: &[u32],
        calm: Option<&[f32]>,
        batch_cap: u32,
    ) -> Result<Self, String> {
        let n_cells = (nx as u64) * (ny as u64) * (nz as u64);
        if n_cells > u32::MAX as u64 {
            return Err("Grid exceeds 4B cells.".into());
        }
        let n_cells = n_cells as u32;
        let elem_bytes: u64 = if ctx.use_f16 { 2 } else { 4 };
        // WebGPU/Vulkan storage buffer bindings require 4-byte aligned byte lengths (even when n_cells is odd in f16).
        let f_buf_bytes = (9u64 * (n_cells as u64) * elem_bytes).div_ceil(4) * 4;
        if f_buf_bytes > ctx.max_storage_binding as u64 {
            return Err(format!(
                "Grid requires {:.1} MB per buffer, exceeding GPU max_storage_buffer_binding_size ({:.1} MB).",
                f_buf_bytes as f64 / 1e6,
                ctx.max_storage_binding as f64 / 1e6
            ));
        }

        let wgsl_src = shader::build_wgsl(ctx.use_f16);
        let module = ctx.device.create_shader_module(wgpu::ShaderModuleDescriptor {
            label: Some("ovair_wgsl"),
            source: wgpu::ShaderSource::Wgsl(wgsl_src.into()),
        });

        let n_near = near_at.len() as u32;
        let wg_near = n_near.div_ceil(64).max(1);
        let n_look = look_at.len() as u32;
        let align = ctx.uniform_align as usize;

        // Pre-fill dynamic uniform buffer for slots 0..batch_cap
        let mut params_bytes = vec![0u8; align * (batch_cap as usize)];
        for slot in 0..batch_cap {
            let p = Params {
                nx,
                ny,
                nz,
                n_cells,
                rate,
                sponge,
                friction,
                uneven,
                n_near,
                n_look,
                step_slot: slot,
                wg_count: wg_near,
                bc_flags: 0,
                _pad0: 0,
                _pad1: 0,
                _pad2: 0,
            };
            let off = (slot as usize) * align;
            params_bytes[off..off + std::mem::size_of::<Params>()].copy_from_slice(bytemuck::bytes_of(&p));
        }
        let params_buf = ctx.device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
            label: Some("params"),
            contents: &params_bytes,
            usage: wgpu::BufferUsages::UNIFORM,
        });

        let mk_f = |label| {
            ctx.device.create_buffer(&wgpu::BufferDescriptor {
                label: Some(label),
                size: f_buf_bytes,
                usage: wgpu::BufferUsages::STORAGE,
                mapped_at_creation: false,
            })
        };
        let f0 = mk_f("f0");
        let f1 = mk_f("f1");
        let f2 = mk_f("f2");

        // Pack kind bytes into u32 words (4 cells / u32)
        let n_words = (n_cells as usize).div_ceil(4).max(1);
        let mut kind_u32 = vec![0u32; n_words];
        for (i, chunk) in kind.chunks(4).enumerate() {
            let mut b = [0u8; 4];
            b[..chunk.len()].copy_from_slice(chunk);
            kind_u32[i] = u32::from_le_bytes(b);
        }
        let kind_buf = ctx.device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
            label: Some("kind"),
            contents: bytemuck::cast_slice(&kind_u32),
            usage: wgpu::BufferUsages::STORAGE,
        });

        let wind_data: Vec<[f32; 4]> = if wind.is_empty() { vec![[0.0; 4]; nz as usize] } else { wind.to_vec() };
        let wind_buf = ctx.device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
            label: Some("wind"),
            contents: bytemuck::cast_slice(&wind_data),
            usage: wgpu::BufferUsages::STORAGE,
        });

        let dummy_u32 = [0u32; 1];
        let dummy_vec4 = [[0.0f32; 4]; 1];

        let near_at_buf = ctx.device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
            label: Some("near_at"),
            contents: bytemuck::cast_slice(if near_at.is_empty() { &dummy_u32 } else { near_at }),
            usage: wgpu::BufferUsages::STORAGE,
        });
        let near_far_buf = ctx.device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
            label: Some("near_far"),
            contents: bytemuck::cast_slice(if near_far.is_empty() { &dummy_u32 } else { near_far }),
            usage: wgpu::BufferUsages::STORAGE,
        });
        let near_skin_buf = ctx.device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
            label: Some("near_skin"),
            contents: bytemuck::cast_slice(if near_skin.is_empty() { &dummy_vec4 } else { near_skin }),
            usage: wgpu::BufferUsages::STORAGE,
        });

        let wg_force_buf = ctx.device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("wg_force"),
            size: (wg_near as u64) * 16,
            usage: wgpu::BufferUsages::STORAGE,
            mapped_at_creation: false,
        });
        let force_bytes = (batch_cap as u64) * 16;
        let force_out_buf = ctx.device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("force_out"),
            size: force_bytes,
            usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC,
            mapped_at_creation: false,
        });
        let force_read_buf = ctx.device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("force_read"),
            size: force_bytes,
            usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ,
            mapped_at_creation: false,
        });

        let look_at_buf = ctx.device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
            label: Some("look_at"),
            contents: bytemuck::cast_slice(if look_at.is_empty() { &dummy_u32 } else { look_at }),
            usage: wgpu::BufferUsages::STORAGE,
        });
        let look_bytes = (n_look.max(1) as u64) * 16;
        let look_accum_buf = ctx.device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("look_accum"),
            size: look_bytes,
            usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC | wgpu::BufferUsages::COPY_DST,
            mapped_at_creation: false,
        });
        let look_read_buf = ctx.device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("look_read"),
            size: look_bytes,
            usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ,
            mapped_at_creation: false,
        });

        let energy_wg = n_cells.div_ceil(64).max(1);
        let default_calm = [1.0f32; 1];
        let aux_a_slice: &[f32] = match calm {
            Some(c) if c.len() == n_cells as usize => c,
            _ => &default_calm,
        };
        let aux_a_buf = ctx.device.create_buffer_init(&wgpu::util::BufferInitDescriptor {
            label: Some("aux_a"),
            contents: bytemuck::cast_slice(aux_a_slice),
            usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC,
        });
        let aux_b_buf = ctx.device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("aux_b"),
            size: (energy_wg as u64) * 4,
            usage: wgpu::BufferUsages::STORAGE | wgpu::BufferUsages::COPY_SRC,
            mapped_at_creation: false,
        });
        let energy_read_buf = ctx.device.create_buffer(&wgpu::BufferDescriptor {
            label: Some("energy_read"),
            size: (energy_wg as u64) * 4,
            usage: wgpu::BufferUsages::COPY_DST | wgpu::BufferUsages::MAP_READ,
            mapped_at_creation: false,
        });

        // Core permanent VRAM (excluding temporary init relaxation buffers)
        let vram_bytes = 3 * f_buf_bytes
            + (n_words as u64) * 4
            + (n_near as u64) * (4 + 28 + 16)
            + look_bytes;
        let bytes_per_cell = vram_bytes as f64 / (n_cells as f64);

        let bgl0 = ctx.device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("bgl0"),
            entries: &[
                wgpu::BindGroupLayoutEntry {
                    binding: 0,
                    visibility: wgpu::ShaderStages::COMPUTE,
                    ty: wgpu::BindingType::Buffer {
                        ty: wgpu::BufferBindingType::Uniform,
                        has_dynamic_offset: true,
                        min_binding_size: wgpu::BufferSize::new(std::mem::size_of::<Params>() as u64),
                    },
                    count: None,
                },
                sbe(1, false),
                sbe(2, false),
                sbe(3, false),
                sbe(4, true),
                sbe(5, true),
            ],
        });

        let bgl1 = ctx.device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: Some("bgl1"),
            entries: &[
                sbe(0, true),
                sbe(1, true),
                sbe(2, true),
                sbe(3, false),
                sbe(4, false),
                sbe(5, true),
                sbe(6, false),
                sbe(7, false),
                sbe(8, false),
            ],
        });

        let bg0 = ctx.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("bg0"),
            layout: &bgl0,
            entries: &[
                wgpu::BindGroupEntry {
                    binding: 0,
                    resource: wgpu::BindingResource::Buffer(wgpu::BufferBinding {
                        buffer: &params_buf,
                        offset: 0,
                        size: wgpu::BufferSize::new(std::mem::size_of::<Params>() as u64),
                    }),
                },
                wgpu::BindGroupEntry { binding: 1, resource: f0.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 2, resource: f1.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 3, resource: f2.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 4, resource: kind_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 5, resource: wind_buf.as_entire_binding() },
            ],
        });

        let bg1 = ctx.device.create_bind_group(&wgpu::BindGroupDescriptor {
            label: Some("bg1"),
            layout: &bgl1,
            entries: &[
                wgpu::BindGroupEntry { binding: 0, resource: near_at_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 1, resource: near_far_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 2, resource: near_skin_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 3, resource: wg_force_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 4, resource: force_out_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 5, resource: look_at_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 6, resource: look_accum_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 7, resource: aux_a_buf.as_entire_binding() },
                wgpu::BindGroupEntry { binding: 8, resource: aux_b_buf.as_entire_binding() },
            ],
        });

        let pl = ctx.device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor {
            label: Some("pl"),
            bind_group_layouts: &[&bgl0, &bgl1],
            push_constant_ranges: &[],
        });

        let mk_pipe = |entry: &str| {
            ctx.device.create_compute_pipeline(&wgpu::ComputePipelineDescriptor {
                label: Some(entry),
                layout: Some(&pl),
                module: &module,
                entry_point: Some(entry),
                compilation_options: Default::default(),
                cache: None,
            })
        };

        Ok(Self {
            p_step_even: mk_pipe("step_even"),
            p_step_odd: mk_pipe("step_odd"),
            p_beside_even: mk_pipe("beside_even"),
            p_beside_odd: mk_pipe("beside_odd"),
            p_reduce_force: mk_pipe("reduce_force"),
            p_init_wind: mk_pipe("init_wind"),
            p_init_tgv: mk_pipe("init_tgv"),
            p_look: mk_pipe("look_sample"),
            p_energy: mk_pipe("kinetic_energy"),
            ctx,
            nx,
            ny,
            nz,
            n_near,
            n_look,
            wg_near,
            steps: 0,
            bytes_per_cell,
            vram_bytes,
            batch_cap,
            force_out_buf,
            force_read_buf,
            look_accum_buf,
            look_read_buf,
            aux_b_buf,
            energy_wg,
            energy_read_buf,
            module,
            bgl0,
            bg0,
            bg1,
        })
    }

    pub fn init_wind(&mut self) {
        let mut enc = self.ctx.device.create_command_encoder(&Default::default());
        let gx = self.nx.div_ceil(64);
        {
            let mut pass = enc.begin_compute_pass(&Default::default());
            pass.set_pipeline(&self.p_init_wind);
            pass.set_bind_group(0, &self.bg0, &[0]);
            pass.set_bind_group(1, &self.bg1, &[]);
            pass.dispatch_workgroups(gx, self.ny, self.nz);
        }
        self.ctx.queue.submit(Some(enc.finish()));
        let _ = self.ctx.device.poll(wgpu::PollType::wait_indefinitely());
    }

    pub fn init_tgv(&mut self) {
        let mut enc = self.ctx.device.create_command_encoder(&Default::default());
        let gx = self.nx.div_ceil(64);
        {
            let mut pass = enc.begin_compute_pass(&Default::default());
            pass.set_pipeline(&self.p_init_tgv);
            pass.set_bind_group(0, &self.bg0, &[0]);
            pass.set_bind_group(1, &self.bg1, &[]);
            pass.dispatch_workgroups(gx, self.ny, self.nz);
        }
        self.ctx.queue.submit(Some(enc.finish()));
        let _ = self.ctx.device.poll(wgpu::PollType::wait_indefinitely());
    }

    /// Run `count` steps in a single GPU submission (up to `batch_cap`), returning force per step `[fx, fy, fz]`.
    pub fn run_batch(&mut self, count: u32, sample_look_at_end: bool) -> Vec<[f32; 3]> {
        assert!(count <= self.batch_cap);
        let mut enc = self.ctx.device.create_command_encoder(&Default::default());
        let gx = self.nx.div_ceil(64);
        let align = self.ctx.uniform_align;

        {
            let mut pass = enc.begin_compute_pass(&Default::default());
            for s in 0..count {
                let odd = (self.steps & 1) == 1;
                pass.set_pipeline(if odd { &self.p_step_odd } else { &self.p_step_even });
                pass.set_bind_group(0, &self.bg0, &[0]);
                pass.set_bind_group(1, &self.bg1, &[]);
                pass.dispatch_workgroups(gx, self.ny, self.nz);

                if self.n_near > 0 {
                    pass.set_pipeline(if odd { &self.p_beside_odd } else { &self.p_beside_even });
                    pass.set_bind_group(0, &self.bg0, &[0]);
                    pass.set_bind_group(1, &self.bg1, &[]);
                    pass.dispatch_workgroups(self.wg_near, 1, 1);

                    pass.set_pipeline(&self.p_reduce_force);
                    pass.set_bind_group(0, &self.bg0, &[s * align]);
                    pass.set_bind_group(1, &self.bg1, &[]);
                    pass.dispatch_workgroups(1, 1, 1);
                }
                self.steps += 1;
            }
            if sample_look_at_end && self.n_look > 0 && (self.steps & 1) == 0 {
                pass.set_pipeline(&self.p_look);
                pass.set_bind_group(0, &self.bg0, &[0]);
                pass.set_bind_group(1, &self.bg1, &[]);
                pass.dispatch_workgroups(self.n_look.div_ceil(64), 1, 1);
            }
        }

        let copy_bytes = (count as u64) * 16;
        if self.n_near > 0 {
            enc.copy_buffer_to_buffer(&self.force_out_buf, 0, &self.force_read_buf, 0, copy_bytes);
        }
        self.ctx.queue.submit(Some(enc.finish()));

        if self.n_near == 0 {
            let _ = self.ctx.device.poll(wgpu::PollType::wait_indefinitely());
            return vec![[0.0; 3]; count as usize];
        }

        let slice = self.force_read_buf.slice(0..copy_bytes);
        let (tx, rx) = std::sync::mpsc::channel();
        slice.map_async(wgpu::MapMode::Read, move |r| { let _ = tx.send(r); });
        let _ = self.ctx.device.poll(wgpu::PollType::wait_indefinitely());
        rx.recv().unwrap().unwrap();
        let data = slice.get_mapped_range();
        let vals: &[[f32; 4]] = bytemuck::cast_slice(&data);
        let out: Vec<[f32; 3]> = vals.iter().map(|v| [v[0], v[1], v[2]]).collect();
        drop(data);
        self.force_read_buf.unmap();
        out
    }

    pub fn read_look_accum(&self) -> Vec<[f32; 4]> {
        if self.n_look == 0 { return Vec::new(); }
        let bytes = (self.n_look as u64) * 16;
        let mut enc = self.ctx.device.create_command_encoder(&Default::default());
        enc.copy_buffer_to_buffer(&self.look_accum_buf, 0, &self.look_read_buf, 0, bytes);
        self.ctx.queue.submit(Some(enc.finish()));
        let slice = self.look_read_buf.slice(0..bytes);
        let (tx, rx) = std::sync::mpsc::channel();
        slice.map_async(wgpu::MapMode::Read, move |r| { let _ = tx.send(r); });
        let _ = self.ctx.device.poll(wgpu::PollType::wait_indefinitely());
        rx.recv().unwrap().unwrap();
        let data = slice.get_mapped_range();
        let out: Vec<[f32; 4]> = bytemuck::cast_slice(&data).to_vec();
        drop(data);
        self.look_read_buf.unmap();
        out
    }

    pub fn total_kinetic_energy(&self) -> f64 {
        let bytes = (self.energy_wg as u64) * 4;
        let mut enc = self.ctx.device.create_command_encoder(&Default::default());
        {
            let mut pass = enc.begin_compute_pass(&Default::default());
            pass.set_pipeline(&self.p_energy);
            pass.set_bind_group(0, &self.bg0, &[0]);
            pass.set_bind_group(1, &self.bg1, &[]);
            pass.dispatch_workgroups(self.energy_wg, 1, 1);
        }
        enc.copy_buffer_to_buffer(&self.aux_b_buf, 0, &self.energy_read_buf, 0, bytes);
        self.ctx.queue.submit(Some(enc.finish()));
        let slice = self.energy_read_buf.slice(0..bytes);
        let (tx, rx) = std::sync::mpsc::channel();
        slice.map_async(wgpu::MapMode::Read, move |r| { let _ = tx.send(r); });
        let _ = self.ctx.device.poll(wgpu::PollType::wait_indefinitely());
        rx.recv().unwrap().unwrap();
        let data = slice.get_mapped_range();
        let vals: &[f32] = bytemuck::cast_slice(&data);
        let total: f64 = vals.iter().map(|&v| v as f64).sum();
        drop(data);
        self.energy_read_buf.unmap();
        total
    }
}

fn sbe(binding: u32, read_only: bool) -> wgpu::BindGroupLayoutEntry {
    wgpu::BindGroupLayoutEntry {
        binding,
        visibility: wgpu::ShaderStages::COMPUTE,
        ty: wgpu::BindingType::Buffer {
            ty: wgpu::BufferBindingType::Storage { read_only },
            has_dynamic_offset: false,
            min_binding_size: None,
        },
        count: None,
    }
}
