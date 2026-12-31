//! Hardware-only adapter policy shared by the native flow solvers.
use wgpu::{Backend, Backends, DeviceType};

fn priority(kind: DeviceType, vendor: u32, backend: Backend) -> Option<(u8, bool, bool)> {
    let class = match kind {
        DeviceType::DiscreteGpu => 0,
        DeviceType::IntegratedGpu => 1,
        _ => return None,
    };
    Some((class, vendor != 0x10de, backend == Backend::Dx12))
}

pub fn select(request: &str, storage: u32, tile: u32) -> Result<wgpu::Adapter, String> {
    let api = if request == "auto" {
        std::env::var("OV_BACKEND").unwrap_or_else(|_| "auto".into())
    } else {
        request.to_owned()
    };
    let backends = match api.to_lowercase().as_str() {
        "vulkan" => Backends::VULKAN,
        "dx12" => Backends::DX12,
        "metal" => Backends::METAL,
        "auto" => Backends::VULKAN | Backends::METAL | Backends::DX12,
        _ => return Err(format!("Unsupported OV_BACKEND {api}. Choose auto, vulkan, dx12 or metal.")),
    };
    let filter = std::env::var("OV_DEVICE").unwrap_or_default().trim().to_lowercase();
    let instance = wgpu::Instance::new(&wgpu::InstanceDescriptor { backends, ..Default::default() });
    let mut seen = Vec::new();
    instance.enumerate_adapters(backends).into_iter().filter_map(|a| {
        let info = a.get_info();
        let l = a.limits();
        seen.push(format!("{} {:?} {:?} ({} bindings)", info.name, info.backend,
                          info.device_type, l.max_storage_buffers_per_shader_stage));
        let rank = priority(info.device_type, info.vendor, info.backend)?;
        if !info.name.to_lowercase().contains(&filter)
            || l.max_storage_buffers_per_shader_stage < storage
            || l.max_compute_invocations_per_workgroup < tile*tile
            || l.max_compute_workgroup_size_x < 64
            || l.max_compute_workgroup_size_y < tile
            || !a.get_downlevel_capabilities().flags.contains(wgpu::DownlevelFlags::COMPUTE_SHADERS)
        {
            return None;
        }
        Some((rank, a))
    }).min_by_key(|(rank, _)| *rank).map(|(_, a)| a).ok_or_else(|| format!(
        "No compatible physical GPU for backend {api}, OV_DEVICE={filter:?}, {storage} storage buffers. Detected {seen:?}. CPU fallback disabled."
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn physical_adapters_only() {
        for kind in [DeviceType::Cpu, DeviceType::Other, DeviceType::VirtualGpu] {
            assert!(priority(kind, 0x10de, Backend::Vulkan).is_none());
        }
        let rank = |kind, vendor, api| priority(kind, vendor, api).unwrap();
        let nv = rank(DeviceType::DiscreteGpu, 0x10de, Backend::Vulkan);
        let amd = rank(DeviceType::DiscreteGpu, 0x1002, Backend::Vulkan);
        assert!(nv < amd);
        assert!(nv < rank(DeviceType::DiscreteGpu, 0x10de, Backend::Dx12));
        assert!(amd < rank(DeviceType::IntegratedGpu, 0x8086, Backend::Vulkan));
        assert!(priority(DeviceType::IntegratedGpu, 0x106b, Backend::Metal).is_some());
    }
}
