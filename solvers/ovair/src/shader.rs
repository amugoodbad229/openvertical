//! WGSL compute shader generator for the D3Q27 Geier K17 cumulant LBM solver.
//!
//! Memory layout:
//! - Three storage buffers `f0`, `f1`, `f2` holding 9 directions each (q=0..8, 9..17, 18..26),
//!   each in Structure-of-Arrays layout `buf[local_q * N + idx]` with `x` fastest for 100% coalesced warps.
//! - Uses native `f16` (54 bytes/cell) when supported by the GPU (Vulkan/DX12/Metal), falling back to `f32`.
//! - AA-pattern single-buffer streaming: zero double buffering, zero full-grid rho/u/F arrays.
//! - Bulk interior cells run in `step_even`/`step_odd` with zero boundary branches;
//!   sparse wall-adjacent fluid cells run in `beside_even`/`beside_odd` with Yu-Mei-Shyy curved wall
//!   bounce-back and Werner-Wengle turbulent wall model.

pub fn build_wgsl(use_f16: bool) -> String {
    let prefix = if use_f16 {
        "enable f16;\nalias FStore = f16;\n"
    } else {
        "alias FStore = f32;\n"
    };
    let pack_fn = if use_f16 {
        // f16() may cut off instead of round (AMD does), and that one-way loss piles up over thousands of steps:
        // take the next number up or down when it is closer.
        "fn pack_f(v: f32) -> FStore {\n\
             let x = clamp(v * 32768.0, -65504.0, 65504.0);\n\
             let near = f16(x);\n\
             let rest = x - f32(near);\n\
             let other = f16(clamp(x + rest, -65504.0, 65504.0));\n\
             return select(near, other, abs(x - f32(other)) < abs(rest));\n\
         }\n\
         fn unpack_f(v: FStore) -> f32 { return f32(v) * (1.0 / 32768.0); }\n"
    } else {
        "fn pack_f(v: f32) -> FStore { return v; }\n\
         fn unpack_f(v: FStore) -> f32 { return v; }\n"
    };

    format!("{prefix}{pack_fn}{BODY}")
}

const BODY: &str = r#"
struct Params {
    nx: u32,
    ny: u32,
    nz: u32,
    n_cells: u32,
    rate: f32,
    sponge: f32,
    friction: f32,
    uneven: f32,
    n_near: u32,
    n_look: u32,
    step_slot: u32,
    wg_count: u32,
    bc_flags: u32,
    _pad0: u32,
    _pad1: u32,
    _pad2: u32,
};

@group(0) @binding(0) var<uniform> P: Params;
@group(0) @binding(1) var<storage, read_write> f0: array<FStore>;
@group(0) @binding(2) var<storage, read_write> f1: array<FStore>;
@group(0) @binding(3) var<storage, read_write> f2: array<FStore>;
@group(0) @binding(4) var<storage, read> kind_buf: array<u32>;
@group(0) @binding(5) var<storage, read> wind_buf: array<vec4<f32>>;

// Group 1: sparse near-wall geometry, force reduction, probes & init helpers
@group(1) @binding(0) var<storage, read> near_at: array<u32>;
@group(1) @binding(1) var<storage, read> near_far: array<u32>;
@group(1) @binding(2) var<storage, read> near_skin: array<vec4<f32>>;
@group(1) @binding(3) var<storage, read_write> wg_force: array<vec4<f32>>;
@group(1) @binding(4) var<storage, read_write> force_out: array<vec4<f32>>;
@group(1) @binding(5) var<storage, read> look_at: array<u32>;
@group(1) @binding(6) var<storage, read_write> look_accum: array<vec4<f32>>;
@group(1) @binding(7) var<storage, read_write> aux_a: array<f32>;
@group(1) @binding(8) var<storage, read_write> aux_b: array<f32>;

const LIMIT: f32 = 0.01;
const W0: f32 = 8.0 / 27.0;
const WS: f32 = 2.0 / 27.0;
const WE: f32 = 1.0 / 54.0;
const WC: f32 = 1.0 / 216.0;

fn weight_of(q: u32) -> f32 {
    switch q {
        case 13u: { return W0; }
        case 4u, 10u, 12u, 14u, 16u, 22u: { return WS; }
        case 1u, 3u, 5u, 7u, 9u, 11u, 15u, 17u, 19u, 21u, 23u, 25u: { return WE; }
        default: { return WC; }
    }
}

fn read_kind(idx: u32) -> u32 {
    return (kind_buf[idx >> 2u] >> ((idx & 3u) * 8u)) & 0xFFu;
}

fn read_far(i: u32, q: u32) -> u32 {
    // 27 bytes per near cell packed into 7 u32s (28 bytes)
    let word = near_far[i * 7u + (q >> 2u)];
    return (word >> ((q & 3u) * 8u)) & 0xFFu;
}

fn load_q(q: u32, idx: u32) -> f32 {
    let n = P.n_cells;
    if q < 9u {
        return unpack_f(f0[q * n + idx]);
    } else if q < 18u {
        return unpack_f(f1[(q - 9u) * n + idx]);
    } else {
        return unpack_f(f2[(q - 18u) * n + idx]);
    }
}

fn store_q(q: u32, idx: u32, val: f32) {
    let n = P.n_cells;
    let pv = pack_f(val);
    if q < 9u {
        f0[q * n + idx] = pv;
    } else if q < 18u {
        f1[(q - 9u) * n + idx] = pv;
    } else {
        f2[(q - 18u) * n + idx] = pv;
    }
}

fn wrap_dec(a: u32, n: u32) -> u32 {
    return select(a - 1u, n - 1u, a == 0u);
}

fn wrap_inc(a: u32, n: u32) -> u32 {
    let ap = a + 1u;
    return select(ap, 0u, ap == n);
}

fn back3(m0: f32, m1: f32, m2: f32, v: f32) -> vec3<f32> {
    let vv = v * v;
    return vec3<f32>(
        0.5 * (m0 * (vv - v) + m1 * (2.0 * v - 1.0) + m2),
        m0 * (1.0 - vv) - 2.0 * v * m1 - m2,
        0.5 * (m0 * (vv + v) + m1 * (2.0 * v + 1.0) + m2),
    );
}

fn calm(rate: f32, part: f32, r: f32) -> f32 {
    let s = abs(part);
    let keep = 1.0 - rate;
    return part * (keep - keep * s / (LIMIT * r + s));
}

fn calmed(x: u32) -> f32 {
    if P.sponge <= 0.0 {
        return P.rate;
    }
    let s = clamp((f32(x) - (f32(P.nx) - P.sponge)) / P.sponge, 0.0, 1.0);
    return 1.0 / (1.0 / P.rate + 0.6 * s * s);
}

struct Pop27 {
    v00: f32, v01: f32, v02: f32, v03: f32, v04: f32, v05: f32, v06: f32, v07: f32, v08: f32,
    v09: f32, v10: f32, v11: f32, v12: f32, v13: f32, v14: f32, v15: f32, v16: f32, v17: f32,
    v18: f32, v19: f32, v20: f32, v21: f32, v22: f32, v23: f32, v24: f32, v25: f32, v26: f32,
};

fn shares_from_moments(
    r: f32,
    xx: f32, yy: f32, zz: f32, xy: f32, xz: f32, yz: f32,
    xxy: f32, xxz: f32, xyy: f32, yyz: f32, xzz: f32, yzz: f32, xyz: f32,
    four: vec3<f32>, mixed: vec3<f32>,
    u: vec3<f32>,
) -> Pop27 {
    let inv_r = 1.0 / r;
    let k24 = (xx * yy + 2.0 * xy * xy) * inv_r + four.z;
    let k20 = (xx * zz + 2.0 * xz * xz) * inv_r + four.y;
    let k08 = (yy * zz + 2.0 * yz * yz) * inv_r + four.x;
    let k22 = (xx * yz + 2.0 * xy * xz) * inv_r + mixed.x;
    let k16 = (yy * xz + 2.0 * xy * yz) * inv_r + mixed.y;
    let k14 = (zz * xy + 2.0 * xz * yz) * inv_r + mixed.z;
    let k25 = (xx * yyz + yy * xxz + 4.0 * xy * xyz + 2.0 * (xz * xyy + yz * xxy)) * inv_r;
    let k23 = (xx * yzz + zz * xxy + 4.0 * xz * xyz + 2.0 * (xy * xzz + yz * xxz)) * inv_r;
    let k17 = (yy * xzz + zz * xyy + 4.0 * yz * xyz + 2.0 * (xy * yzz + xz * yyz)) * inv_r;
    let k26 = (xx * yy * zz + 2.0 * (xx * yz * yz + yy * xz * xz + zz * xy * xy) + 8.0 * xy * xz * yz) * inv_r * inv_r
        + (xx * four.x + yy * four.y + zz * four.z
           + 4.0 * (yz * mixed.x + xz * mixed.y + xy * mixed.z)
           + 4.0 * xyz * xyz + 2.0 * (xxy * yzz + xxz * yyz + xyy * xzz)) * inv_r;

    // Pass 1: transform along x (9 triples, a = 0..8)
    let ux = u.x;
    let tx0 = back3(r,   0.0, xx,  ux);
    let tx1 = back3(0.0, xz,  xxz, ux);
    let tx2 = back3(zz,  xzz, k20, ux);
    let tx3 = back3(0.0, xy,  xxy, ux);
    let tx4 = back3(yz,  xyz, k22, ux);
    let tx5 = back3(yzz, k14, k23, ux);
    let tx6 = back3(yy,  xyy, k24, ux);
    let tx7 = back3(yyz, k16, k25, ux);
    let tx8 = back3(k08, k17, k26, ux);

    // Pass 2: transform along y (9 triples, ix in 0..2, c in 0..2)
    let uy = u.y;
    let ty00 = back3(tx0.x, tx3.x, tx6.x, uy);
    let ty01 = back3(tx1.x, tx4.x, tx7.x, uy);
    let ty02 = back3(tx2.x, tx5.x, tx8.x, uy);

    let ty10 = back3(tx0.y, tx3.y, tx6.y, uy);
    let ty11 = back3(tx1.y, tx4.y, tx7.y, uy);
    let ty12 = back3(tx2.y, tx5.y, tx8.y, uy);

    let ty20 = back3(tx0.z, tx3.z, tx6.z, uy);
    let ty21 = back3(tx1.z, tx4.z, tx7.z, uy);
    let ty22 = back3(tx2.z, tx5.z, tx8.z, uy);

    // Pass 3: transform along z (9 triples) and subtract rest weights
    let uz = u.z;
    let tz0 = back3(ty00.x, ty01.x, ty02.x, uz);
    let tz1 = back3(ty00.y, ty01.y, ty02.y, uz);
    let tz2 = back3(ty00.z, ty01.z, ty02.z, uz);

    let tz3 = back3(ty10.x, ty11.x, ty12.x, uz);
    let tz4 = back3(ty10.y, ty11.y, ty12.y, uz);
    let tz5 = back3(ty10.z, ty11.z, ty12.z, uz);

    let tz6 = back3(ty20.x, ty21.x, ty22.x, uz);
    let tz7 = back3(ty20.y, ty21.y, ty22.y, uz);
    let tz8 = back3(ty20.z, ty21.z, ty22.z, uz);

    return Pop27(
        tz0.x - WC, tz0.y - WE, tz0.z - WC,
        tz1.x - WE, tz1.y - WS, tz1.z - WE,
        tz2.x - WC, tz2.y - WE, tz2.z - WC,
        tz3.x - WE, tz3.y - WS, tz3.z - WE,
        tz4.x - WS, tz4.y - W0, tz4.z - WS,
        tz5.x - WE, tz5.y - WS, tz5.z - WE,
        tz6.x - WC, tz6.y - WE, tz6.z - WC,
        tz7.x - WE, tz7.y - WS, tz7.z - WE,
        tz8.x - WC, tz8.y - WE, tz8.z - WC,
    );
}

fn eq_pop(r: f32, u: vec3<f32>) -> Pop27 {
    let e = r * (1.0 / 3.0);
    return shares_from_moments(
        r, e, e, e, 0.0, 0.0, 0.0,
        0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
        vec3<f32>(0.0), vec3<f32>(0.0), u,
    );
}

fn collide_k17(g: Pop27, w1: f32, sharp: bool) -> Pop27 {
    // Separable Pass 1 along z (9 triples)
    let z00_0 = g.v00 + g.v01 + g.v02; let z00_1 = g.v02 - g.v00; let z00_2 = g.v00 + g.v02;
    let z01_0 = g.v03 + g.v04 + g.v05; let z01_1 = g.v05 - g.v03; let z01_2 = g.v03 + g.v05;
    let z02_0 = g.v06 + g.v07 + g.v08; let z02_1 = g.v08 - g.v06; let z02_2 = g.v06 + g.v08;

    let z10_0 = g.v09 + g.v10 + g.v11; let z10_1 = g.v11 - g.v09; let z10_2 = g.v09 + g.v11;
    let z11_0 = g.v12 + g.v13 + g.v14; let z11_1 = g.v14 - g.v12; let z11_2 = g.v12 + g.v14;
    let z12_0 = g.v15 + g.v16 + g.v17; let z12_1 = g.v17 - g.v15; let z12_2 = g.v15 + g.v17;

    let z20_0 = g.v18 + g.v19 + g.v20; let z20_1 = g.v20 - g.v18; let z20_2 = g.v18 + g.v20;
    let z21_0 = g.v21 + g.v22 + g.v23; let z21_1 = g.v23 - g.v21; let z21_2 = g.v21 + g.v23;
    let z22_0 = g.v24 + g.v25 + g.v26; let z22_1 = g.v26 - g.v24; let z22_2 = g.v24 + g.v26;

    // Separable Pass 2 along y
    let y0_00 = z00_0 + z01_0 + z02_0; let y0_10 = z02_0 - z00_0; let y0_20 = z00_0 + z02_0;
    let y0_01 = z00_1 + z01_1 + z02_1; let y0_11 = z02_1 - z00_1; let y0_21 = z00_1 + z02_1;
    let y0_02 = z00_2 + z01_2 + z02_2; let y0_12 = z02_2 - z00_2;

    let y1_00 = z10_0 + z11_0 + z12_0; let y1_10 = z12_0 - z10_0; let y1_20 = z10_0 + z12_0;
    let y1_01 = z10_1 + z11_1 + z12_1; let y1_11 = z12_1 - z10_1; let y1_21 = z10_1 + z12_1;
    let y1_02 = z10_2 + z11_2 + z12_2; let y1_12 = z12_2 - z10_2;

    let y2_00 = z20_0 + z21_0 + z22_0; let y2_10 = z22_0 - z20_0; let y2_20 = z20_0 + z22_0;
    let y2_01 = z20_1 + z21_1 + z22_1; let y2_11 = z22_1 - z20_1; let y2_21 = z20_1 + z22_1;
    let y2_02 = z20_2 + z21_2 + z22_2; let y2_12 = z22_2 - z20_2;

    // Separable Pass 3 along x: 17 raw moments
    let r_pert = y0_00 + y1_00 + y2_00;
    let jx = y2_00 - y0_00;
    let jy = y0_10 + y1_10 + y2_10;
    let jz = y0_01 + y1_01 + y2_01;

    let sxx = y0_00 + y2_00;
    let syy = y0_20 + y1_20 + y2_20;
    let szz = y0_02 + y1_02 + y2_02;
    let sxy = y2_10 - y0_10;
    let sxz = y2_01 - y0_01;
    let syz = y0_11 + y1_11 + y2_11;

    let txxy = y0_10 + y2_10;
    let txxz = y0_01 + y2_01;
    let txyy = y2_20 - y0_20;
    let tyyz = y0_21 + y1_21 + y2_21;
    let txzz = y2_02 - y0_02;
    let tyzz = y0_12 + y1_12 + y2_12;
    let txyz = y2_11 - y0_11;

    let third = 1.0 / 3.0;
    let r = 1.0 + r_pert;
    let inv_r = 1.0 / r;
    let ux = jx * inv_r;
    let uy = jy * inv_r;
    let uz = jz * inv_r;

    let mxx = sxx + third;
    let myy = syy + third;
    let mzz = szz + third;
    let xx = mxx - r * ux * ux;
    let yy = myy - r * uy * uy;
    let zz = mzz - r * uz * uz;
    let xy = sxy - r * ux * uy;
    let xz = sxz - r * ux * uz;
    let yz = syz - r * uy * uz;

    let xxy = txxy - uy * mxx - 2.0 * ux * sxy + 2.0 * r * ux * ux * uy;
    let xxz = txxz - uz * mxx - 2.0 * ux * sxz + 2.0 * r * ux * ux * uz;
    let xyy = txyy - ux * myy - 2.0 * uy * sxy + 2.0 * r * uy * uy * ux;
    let yyz = tyyz - uz * myy - 2.0 * uy * syz + 2.0 * r * uy * uy * uz;
    let xzz = txzz - ux * mzz - 2.0 * uz * sxz + 2.0 * r * uz * uz * ux;
    let yzz = tyzz - uy * mzz - 2.0 * uz * syz + 2.0 * r * uz * uz * uy;
    let xyz = txyz - ux * syz - uy * sxz - uz * sxy + 2.0 * r * ux * uy * uz;

    var w3: f32 = 1.0;
    var w4: f32 = 1.0;
    var w5: f32 = 1.0;
    var A: f32 = 0.0;
    var BB: f32 = 0.0;
    if w1 > 1.65 && sharp {
        w3 = 8.0 * (w1 - 2.0) * (-1.0 - 2.0 * w1) / (8.0 * (5.0 - 2.0 * w1) * w1 + 8.0 + w1 * (9.0 * w1 - 26.0));
        w4 = 8.0 * (w1 - 2.0) * (4.0 * w1 - 7.0) / (56.0 - 50.0 * w1 + 9.0 * w1 * w1);
        w5 = 24.0 * (w1 - 2.0) * (2.0 + 7.0 * w1 - 3.0 * w1 * w1)
            / (16.0 * w1 * w1 * (w1 - 6.0) - 2.0 * w1 * (216.0 + 5.0 * w1 * (9.0 * w1 - 46.0))
               + w1 * (3.0 * w1 - 10.0) * (15.0 * w1 - 28.0) - 48.0);
        let den = (w1 - 1.0) * (2.0 - 5.0 * w1);
        A = (4.0 * w1 * w1 + 2.0 * w1 * (w1 - 6.0) + w1 * (10.0 - 3.0 * w1) - 4.0) / den;
        BB = (4.0 * w1 * (9.0 * w1 - 16.0) - 4.0 * w1 * w1 - 2.0 * (2.0 + 9.0 * w1 * (w1 - 2.0))) / (3.0 * den);
    }

    let dx = -0.5 * w1 * inv_r * (2.0 * xx - yy - zz) - 0.5 * inv_r * (xx + yy + zz - r);
    let dy = dx + 1.5 * w1 * inv_r * (xx - yy);
    let dz = dx + 1.5 * w1 * inv_r * (xx - zz);
    let part = (1.0 / w1 - 0.5) * r * third;
    let c1 = 2.0 * part * A * (dx - 2.0 * dy + dz);
    let c2 = 2.0 * part * A * (dx + dy - 2.0 * dz);
    let c3 = -4.0 * part * A * (dx + dy + dz);
    let h = 3.0 * w1 * inv_r * part * BB;
    let four = vec3<f32>((c3 - c2) * third, (c3 - c1) * third, (c1 + c2 + c3) * third);
    let mixed = vec3<f32>(h * yz, h * xz, h * xy);

    let keep = 1.0 - w1;
    let mean = (xx + yy + zz) * third;
    let eq = r * third;
    let a1 = calm(w3, xyy + xzz, r); let a2 = calm(w4, xyy - xzz, r);
    let b1 = calm(w3, xxy + yzz, r); let b2 = calm(w4, xxy - yzz, r);
    let c4 = calm(w3, xxz + yyz, r); let c5 = calm(w4, xxz - yyz, r);

    return shares_from_moments(
        r,
        eq + keep * (xx - mean), eq + keep * (yy - mean), eq + keep * (zz - mean),
        keep * xy, keep * xz, keep * yz,
        0.5 * (b1 + b2), 0.5 * (c4 + c5), 0.5 * (a1 + a2),
        0.5 * (c4 - c5), 0.5 * (a1 - a2), 0.5 * (b1 - b2),
        calm(w5, xyz, r),
        four, mixed,
        vec3<f32>(ux, uy, uz),
    );
}

// ---------- Bulk interior kernels (even & odd AA-pattern) ----------

@compute @workgroup_size(64, 1, 1)
fn step_even(@builtin(global_invocation_id) gid: vec3<u32>) {
    let x = gid.x;
    let y = gid.y;
    let z = gid.z;
    if x >= P.nx || y >= P.ny || z >= P.nz { return; }
    let idx = x + P.nx * (y + P.ny * z);
    let is_ = read_kind(idx);
    if (is_ & 11u) != 0u { return; } // skip BODY/ROAD/FLOOR (bits 0..1) and NEAR (bit 3)

    let n = P.n_cells;
    var p: Pop27;
    if (is_ & 4u) != 0u {
        p = eq_pop(1.0, wind_buf[z].xyz);
    } else {
        let g = Pop27(
            unpack_f(f0[0u * n + idx]), unpack_f(f0[1u * n + idx]), unpack_f(f0[2u * n + idx]),
            unpack_f(f0[3u * n + idx]), unpack_f(f0[4u * n + idx]), unpack_f(f0[5u * n + idx]),
            unpack_f(f0[6u * n + idx]), unpack_f(f0[7u * n + idx]), unpack_f(f0[8u * n + idx]),
            unpack_f(f1[0u * n + idx]), unpack_f(f1[1u * n + idx]), unpack_f(f1[2u * n + idx]),
            unpack_f(f1[3u * n + idx]), unpack_f(f1[4u * n + idx]), unpack_f(f1[5u * n + idx]),
            unpack_f(f1[6u * n + idx]), unpack_f(f1[7u * n + idx]), unpack_f(f1[8u * n + idx]),
            unpack_f(f2[0u * n + idx]), unpack_f(f2[1u * n + idx]), unpack_f(f2[2u * n + idx]),
            unpack_f(f2[3u * n + idx]), unpack_f(f2[4u * n + idx]), unpack_f(f2[5u * n + idx]),
            unpack_f(f2[6u * n + idx]), unpack_f(f2[7u * n + idx]), unpack_f(f2[8u * n + idx]),
        );
        p = collide_k17(g, calmed(x), true);
    }

    // Store inverted: slot (26 - q) gets p[q]
    f2[8u * n + idx] = pack_f(p.v00); f2[7u * n + idx] = pack_f(p.v01); f2[6u * n + idx] = pack_f(p.v02);
    f2[5u * n + idx] = pack_f(p.v03); f2[4u * n + idx] = pack_f(p.v04); f2[3u * n + idx] = pack_f(p.v05);
    f2[2u * n + idx] = pack_f(p.v06); f2[1u * n + idx] = pack_f(p.v07); f2[0u * n + idx] = pack_f(p.v08);
    f1[8u * n + idx] = pack_f(p.v09); f1[7u * n + idx] = pack_f(p.v10); f1[6u * n + idx] = pack_f(p.v11);
    f1[5u * n + idx] = pack_f(p.v12); f1[4u * n + idx] = pack_f(p.v13); f1[3u * n + idx] = pack_f(p.v14);
    f1[2u * n + idx] = pack_f(p.v15); f1[1u * n + idx] = pack_f(p.v16); f1[0u * n + idx] = pack_f(p.v17);
    f0[8u * n + idx] = pack_f(p.v18); f0[7u * n + idx] = pack_f(p.v19); f0[6u * n + idx] = pack_f(p.v20);
    f0[5u * n + idx] = pack_f(p.v21); f0[4u * n + idx] = pack_f(p.v22); f0[3u * n + idx] = pack_f(p.v23);
    f0[2u * n + idx] = pack_f(p.v24); f0[1u * n + idx] = pack_f(p.v25); f0[0u * n + idx] = pack_f(p.v26);
}

@compute @workgroup_size(64, 1, 1)
fn step_odd(@builtin(global_invocation_id) gid: vec3<u32>) {
    let x = gid.x;
    let y = gid.y;
    let z = gid.z;
    if x >= P.nx || y >= P.ny || z >= P.nz { return; }
    let nx = P.nx;
    let ny = P.ny;
    let nz = P.nz;
    let stride_z = nx * ny;
    let idx = x + nx * y + stride_z * z;
    let is_ = read_kind(idx);
    if (is_ & 11u) != 0u { return; }

    let xm = wrap_dec(x, nx); let xp = wrap_inc(x, nx);
    let ym = wrap_dec(y, ny) * nx; let y0 = y * nx; let yp = wrap_inc(y, ny) * nx;
    let zm = wrap_dec(z, nz) * stride_z; let z0 = z * stride_z; let zp = wrap_inc(z, nz) * stride_z;

    let yz_mm = ym + zm; let yz_m0 = ym + z0; let yz_mp = ym + zp;
    let yz_0m = y0 + zm; let yz_00 = y0 + z0; let yz_0p = y0 + zp;
    let yz_pm = yp + zm; let yz_p0 = yp + z0; let yz_pp = yp + zp;

    let n = P.n_cells;
    var p: Pop27;
    if (is_ & 4u) != 0u {
        p = eq_pop(1.0, wind_buf[z].xyz);
    } else {
        // Pull g[q] from slot (26 - q) at neighbor (x - cx, y - cy, z - cz)
        // For q=0..8 (cx=-1): x-cx = xp; slot 26-q is f2[8..0]
        // For q=9..17 (cx=0): x-cx = x;  slot 26-q is f1[8..0]
        // For q=18..26 (cx=+1): x-cx = xm; slot 26-q is f0[8..0]
        let g = Pop27(
            unpack_f(f2[8u * n + xp + yz_pp]), unpack_f(f2[7u * n + xp + yz_p0]), unpack_f(f2[6u * n + xp + yz_pm]),
            unpack_f(f2[5u * n + xp + yz_0p]), unpack_f(f2[4u * n + xp + yz_00]), unpack_f(f2[3u * n + xp + yz_0m]),
            unpack_f(f2[2u * n + xp + yz_mp]), unpack_f(f2[1u * n + xp + yz_m0]), unpack_f(f2[0u * n + xp + yz_mm]),

            unpack_f(f1[8u * n + x  + yz_pp]), unpack_f(f1[7u * n + x  + yz_p0]), unpack_f(f1[6u * n + x  + yz_pm]),
            unpack_f(f1[5u * n + x  + yz_0p]), unpack_f(f1[4u * n + x  + yz_00]), unpack_f(f1[3u * n + x  + yz_0m]),
            unpack_f(f1[2u * n + x  + yz_mp]), unpack_f(f1[1u * n + x  + yz_m0]), unpack_f(f1[0u * n + x  + yz_mm]),

            unpack_f(f0[8u * n + xm + yz_pp]), unpack_f(f0[7u * n + xm + yz_p0]), unpack_f(f0[6u * n + xm + yz_pm]),
            unpack_f(f0[5u * n + xm + yz_0p]), unpack_f(f0[4u * n + xm + yz_00]), unpack_f(f0[3u * n + xm + yz_0m]),
            unpack_f(f0[2u * n + xm + yz_mp]), unpack_f(f0[1u * n + xm + yz_m0]), unpack_f(f0[0u * n + xm + yz_mm]),
        );
        p = collide_k17(g, calmed(x), true);
    }

    // Push p[q] into slot q at neighbor (x + cx, y + cy, z + cz)
    f0[0u * n + xm + yz_mm] = pack_f(p.v00); f0[1u * n + xm + yz_m0] = pack_f(p.v01); f0[2u * n + xm + yz_mp] = pack_f(p.v02);
    f0[3u * n + xm + yz_0m] = pack_f(p.v03); f0[4u * n + xm + yz_00] = pack_f(p.v04); f0[5u * n + xm + yz_0p] = pack_f(p.v05);
    f0[6u * n + xm + yz_pm] = pack_f(p.v06); f0[7u * n + xm + yz_p0] = pack_f(p.v07); f0[8u * n + xm + yz_pp] = pack_f(p.v08);

    f1[0u * n + x  + yz_mm] = pack_f(p.v09); f1[1u * n + x  + yz_m0] = pack_f(p.v10); f1[2u * n + x  + yz_mp] = pack_f(p.v11);
    f1[3u * n + x  + yz_0m] = pack_f(p.v12); f1[4u * n + x  + yz_00] = pack_f(p.v13); f1[5u * n + x  + yz_0p] = pack_f(p.v14);
    f1[6u * n + x  + yz_pm] = pack_f(p.v15); f1[7u * n + x  + yz_p0] = pack_f(p.v16); f1[8u * n + x  + yz_pp] = pack_f(p.v17);

    f2[0u * n + xp + yz_mm] = pack_f(p.v18); f2[1u * n + xp + yz_m0] = pack_f(p.v19); f2[2u * n + xp + yz_mp] = pack_f(p.v20);
    f2[3u * n + xp + yz_0m] = pack_f(p.v21); f2[4u * n + xp + yz_00] = pack_f(p.v22); f2[5u * n + xp + yz_0p] = pack_f(p.v23);
    f2[6u * n + xp + yz_pm] = pack_f(p.v24); f2[7u * n + xp + yz_p0] = pack_f(p.v25); f2[8u * n + xp + yz_pp] = pack_f(p.v26);
}

// ---------- Sparse near-wall kernels (curved bounce-back + Werner-Wengle wall model + force reduction) ----------

var<workgroup> wg_f: array<vec3<f32>, 64>;

fn beside_common(i: u32, lid: u32, wid: u32, is_odd: bool) {
    var push = vec3<f32>(0.0);
    if i < P.n_near {
        let idx = near_at[i];
        let nx = P.nx;
        let ny = P.ny;
        let nz = P.nz;
        let x = idx % nx;
        let t = idx / nx;
        let y = t % ny;
        let z = t / ny;
        let is_ = read_kind(idx);

        var g_arr: array<f32, 27>;
        var come: array<f32, 27>;
        for (var q: u32 = 0u; q < 27u; q = q + 1u) {
            let cx = i32(q / 9u) - 1;
            let cy = i32((q / 3u) % 3u) - 1;
            let cz = i32(q % 3u) - 1;
            let ax = u32((i32(x) - cx + i32(nx)) % i32(nx));
            let ay = u32((i32(y) - cy + i32(ny)) % i32(ny));
            let az = u32((i32(z) - cz + i32(nz)) % i32(nz));
            let nidx = ax + nx * (ay + ny * az);
            var v: f32;
            if !is_odd {
                v = load_q(q, idx);
            } else if (read_kind(nidx) & 3u) != 0u {
                v = load_q(q, idx);
            } else {
                v = load_q(26u - q, nidx);
            }
            g_arr[q] = v;
            come[q] = v;
        }

        // Yu-Mei-Shyy (2003) curved wall second part on arrival
        for (var q: u32 = 0u; q < 27u; q = q + 1u) {
            let fq = read_far(i, q);
            if fq != 0u && read_far(i, 26u - q) == 0u {
                let w = f32(fq) * (1.0 / 255.0);
                g_arr[26u - q] = g_arr[26u - q] + (1.0 - w) / (1.0 + w) * come[q];
            }
        }

        let g = Pop27(
            g_arr[0], g_arr[1], g_arr[2], g_arr[3], g_arr[4], g_arr[5], g_arr[6], g_arr[7], g_arr[8],
            g_arr[9], g_arr[10], g_arr[11], g_arr[12], g_arr[13], g_arr[14], g_arr[15], g_arr[16], g_arr[17],
            g_arr[18], g_arr[19], g_arr[20], g_arr[21], g_arr[22], g_arr[23], g_arr[24], g_arr[25], g_arr[26],
        );

        // 2026 Cumulant-LBM Wall-Modeled LES (Exact Reichardt shear-matched wall eddy viscosity, stationary no-slip wall):
        // Equating LBM wall shear rho*(nu + nu_t)*u_t/d = rho*u_tau^2 gives nu_t = max(0, u_tau^2 * d / u_t - nu).
        // Zero artificial slip-belt forcing, unconditionally stable (w_use in (0.5, 2.0)), exact in viscous sublayer & log-layer.
        var w_use = calmed(x);

        if P.friction > 0.0 && (is_ & 4u) == 0u {
            let sk = near_skin[i];
            let d = sk.w;
            if d > 0.0 {
                var r_loc: f32 = 0.0;
                var jx: f32 = 0.0; var jy: f32 = 0.0; var jz: f32 = 0.0;
                for (var q: u32 = 0u; q < 27u; q = q + 1u) {
                    let gv = g_arr[q];
                    r_loc += gv;
                    jx += f32(i32(q / 9u) - 1) * gv;
                    jy += f32(i32((q / 3u) % 3u) - 1) * gv;
                    jz += f32(i32(q % 3u) - 1) * gv;
                }
                let rho_loc = max(1.0 + r_loc, 0.2);
                let u_loc = vec3<f32>(jx, jy, jz) / rho_loc;
                let nvec = sk.xyz;
                let along = u_loc - dot(u_loc, nvec) * nvec;
                let spd = length(along);
                let nu = max((1.0 / P.rate - 0.5) / 3.0, 1.0e-7);
                let d_eff = max(d, 0.25);
                if spd > 1.0e-6 && spd * d_eff / nu > 25.0 {
                    // 6 Newton iterations on smooth Reichardt law of the wall (valid y+ = 0 .. 10,000):
                    // u+(y+) = ln(1 + 0.41*y+)/0.41 + 7.8*(1 - exp(-y+/11) - (y+/11)*exp(-y+/3))
                    var u_tau = max(sqrt(nu * spd / d_eff), 0.045 * spd);
                    for (var it: u32 = 0u; it < 6u; it = it + 1u) {
                        let yp = max(u_tau * d_eff / nu, 1.0e-4);
                        let e11 = exp(-yp / 11.0);
                        let e3 = exp(-yp / 3.0);
                        let up = log(1.0 + 0.41 * yp) / 0.41 + 7.8 * (1.0 - e11 - (yp / 11.0) * e3);
                        let dup = 1.0 / (1.0 + 0.41 * yp) + 7.8 * (e11 / 11.0 - (e3 / 11.0) * (1.0 - yp / 3.0));
                        let f = u_tau * up - spd;
                        let df = max(up + yp * dup, 1.0e-4);
                        u_tau = clamp(u_tau - f / df, 1.0e-6, spd);
                    }
                    // Shear-consistent turbulent eddy viscosity: tau_w = rho * (nu + nu_t) * (spd / d_eff) = rho * u_tau^2
                    let nu_t = clamp((u_tau * u_tau * d_eff) / spd - nu, 0.0, 0.25);
                    let w_wm = 1.0 / (3.0 * (nu + P.friction * nu_t) + 0.5);
                    w_use = min(w_use, w_wm);
                }
            }
        }

        var p_pop: Pop27;
        if (is_ & 4u) != 0u {
            p_pop = eq_pop(1.0, wind_buf[z].xyz);
        } else {
            // Simple third-order rates (sharp=false) in the 1-cell wall layer prevents step-to-step flicker
            p_pop = collide_k17(g, w_use, false);
        }

        var p_arr: array<f32, 27>;
        p_arr[0] = p_pop.v00; p_arr[1] = p_pop.v01; p_arr[2] = p_pop.v02;
        p_arr[3] = p_pop.v03; p_arr[4] = p_pop.v04; p_arr[5] = p_pop.v05;
        p_arr[6] = p_pop.v06; p_arr[7] = p_pop.v07; p_arr[8] = p_pop.v08;
        p_arr[9] = p_pop.v09; p_arr[10] = p_pop.v10; p_arr[11] = p_pop.v11;
        p_arr[12] = p_pop.v12; p_arr[13] = p_pop.v13; p_arr[14] = p_pop.v14;
        p_arr[15] = p_pop.v15; p_arr[16] = p_pop.v16; p_arr[17] = p_pop.v17;
        p_arr[18] = p_pop.v18; p_arr[19] = p_pop.v19; p_arr[20] = p_pop.v20;
        p_arr[21] = p_pop.v21; p_arr[22] = p_pop.v22; p_arr[23] = p_pop.v23;
        p_arr[24] = p_pop.v24; p_arr[25] = p_pop.v25; p_arr[26] = p_pop.v26;

        let slide = vec3<f32>(0.0);

        let wind_x = wind_buf[z].x;
        for (var q: u32 = 0u; q < 27u; q = q + 1u) {
            let cx = i32(q / 9u) - 1;
            let cy = i32((q / 3u) % 3u) - 1;
            let cz = i32(q % 3u) - 1;
            let ax = u32((i32(x) + cx + i32(nx)) % i32(nx));
            let ay = u32((i32(y) + cy + i32(ny)) % i32(ny));
            let az = u32((i32(z) + cz + i32(nz)) % i32(nz));
            let nidx = ax + nx * (ay + ny * az);
            let e = vec3<f32>(f32(cx), f32(cy), f32(cz));
            let wq = weight_of(q);
            var v = p_arr[q];
            let wall = read_kind(nidx) & 3u;
            if wall == 2u {
                v -= 6.0 * wq * e.x * wind_x;
            }
            if wall == 1u {
                let gone = v;
                var back_ = v;
                let fq = read_far(i, q);
                if fq != 0u && read_far(i, 26u - q) == 0u {
                    let w = f32(fq) * (1.0 / 255.0);
                    v = w * (gone + p_arr[26u - q]) / (1.0 + w);
                    back_ = v + (1.0 - w) / (1.0 + w) * come[q];
                }
                let dv = 6.0 * wq * dot(e, slide);
                v -= dv;
                push += (gone + back_ - dv) * e;
            }
            if !is_odd || wall != 0u {
                store_q(26u - q, idx, v);
            } else {
                store_q(q, nidx, v);
            }
        }
        if (is_ & 4u) != 0u {
            push = vec3<f32>(0.0);
        }
    }

    wg_f[lid] = push;
    workgroupBarrier();
    if lid < 32u { wg_f[lid] += wg_f[lid + 32u]; } workgroupBarrier();
    if lid < 16u { wg_f[lid] += wg_f[lid + 16u]; } workgroupBarrier();
    if lid < 8u  { wg_f[lid] += wg_f[lid + 8u];  } workgroupBarrier();
    if lid < 4u  { wg_f[lid] += wg_f[lid + 4u];  } workgroupBarrier();
    if lid < 2u  { wg_f[lid] += wg_f[lid + 2u];  } workgroupBarrier();
    if lid == 0u {
        wg_force[wid] = vec4<f32>(wg_f[0] + wg_f[1], 0.0);
    }
}

@compute @workgroup_size(64, 1, 1)
fn beside_even(
    @builtin(global_invocation_id) gid: vec3<u32>,
    @builtin(local_invocation_id) lid: vec3<u32>,
    @builtin(workgroup_id) wid: vec3<u32>,
) {
    beside_common(gid.x, lid.x, wid.x, false);
}

@compute @workgroup_size(64, 1, 1)
fn beside_odd(
    @builtin(global_invocation_id) gid: vec3<u32>,
    @builtin(local_invocation_id) lid: vec3<u32>,
    @builtin(workgroup_id) wid: vec3<u32>,
) {
    beside_common(gid.x, lid.x, wid.x, true);
}

@compute @workgroup_size(64, 1, 1)
fn reduce_force(@builtin(local_invocation_id) lid: vec3<u32>) {
    var acc = vec3<f32>(0.0);
    var k = lid.x;
    while k < P.wg_count {
        acc += wg_force[k].xyz;
        k += 64u;
    }
    wg_f[lid.x] = acc;
    workgroupBarrier();
    if lid.x < 32u { wg_f[lid.x] += wg_f[lid.x + 32u]; } workgroupBarrier();
    if lid.x < 16u { wg_f[lid.x] += wg_f[lid.x + 16u]; } workgroupBarrier();
    if lid.x < 8u  { wg_f[lid.x] += wg_f[lid.x + 8u];  } workgroupBarrier();
    if lid.x < 4u  { wg_f[lid.x] += wg_f[lid.x + 4u];  } workgroupBarrier();
    if lid.x < 2u  { wg_f[lid.x] += wg_f[lid.x + 2u];  } workgroupBarrier();
    if lid.x == 0u {
        force_out[P.step_slot] = vec4<f32>(wg_f[0] + wg_f[1], 0.0);
    }
}

// ---------- Initialization, relaxation, probes & energy ----------

fn hash_f32(seed: u32) -> f32 {
    var x = seed * 747796405u + 2891336453u;
    x = ((x >> ((x >> 28u) + 4u)) ^ x) * 277803737u;
    x = (x >> 22u) ^ x;
    return f32(x) * (1.0 / 4294967296.0) - 0.5;
}

@compute @workgroup_size(64, 1, 1)
fn spread_calm(@builtin(global_invocation_id) gid: vec3<u32>) {
    let x = gid.x; let y = gid.y; let z = gid.z;
    if x >= P.nx || y >= P.ny || z >= P.nz { return; }
    let nx = P.nx; let ny = P.ny; let nz = P.nz;
    let stride_z = nx * ny;
    let idx = x + nx * y + stride_z * z;
    let of_ = read_kind(idx) & 3u;
    if of_ == 1u || of_ == 3u {
        aux_b[idx] = 0.0;
        return;
    }
    let xm = wrap_dec(x, nx); let xp = wrap_inc(x, nx);
    let ym = wrap_dec(y, ny) * nx; let y0 = y * nx; let yp = wrap_inc(y, ny) * nx;
    let zm = wrap_dec(z, nz) * stride_z; let z0 = z * stride_z; let zp = wrap_inc(z, nz) * stride_z;
    aux_b[idx] = (aux_a[xm + y0 + z0] + aux_a[xp + y0 + z0]
                + aux_a[x + ym + z0] + aux_a[x + yp + z0]
                + aux_a[x + y0 + zm] + aux_a[x + y0 + zp]) * (1.0 / 6.0);
}

@compute @workgroup_size(64, 1, 1)
fn init_wind(@builtin(global_invocation_id) gid: vec3<u32>) {
    let x = gid.x; let y = gid.y; let z = gid.z;
    if x >= P.nx || y >= P.ny || z >= P.nz { return; }
    let idx = x + P.nx * (y + P.ny * z);
    let w = wind_buf[z].xyz;
    let spd = length(w);
    let noise = vec3<f32>(
        hash_f32(idx * 3u + 1u),
        hash_f32(idx * 3u + 2u),
        hash_f32(idx * 3u + 3u),
    ) * (2.0 * P.uneven * spd);
    let u = aux_a[idx] * (w + noise);
    let p = eq_pop(1.0, u);
    let n = P.n_cells;
    f0[0u * n + idx] = pack_f(p.v00); f0[1u * n + idx] = pack_f(p.v01); f0[2u * n + idx] = pack_f(p.v02);
    f0[3u * n + idx] = pack_f(p.v03); f0[4u * n + idx] = pack_f(p.v04); f0[5u * n + idx] = pack_f(p.v05);
    f0[6u * n + idx] = pack_f(p.v06); f0[7u * n + idx] = pack_f(p.v07); f0[8u * n + idx] = pack_f(p.v08);
    f1[0u * n + idx] = pack_f(p.v09); f1[1u * n + idx] = pack_f(p.v10); f1[2u * n + idx] = pack_f(p.v11);
    f1[3u * n + idx] = pack_f(p.v12); f1[4u * n + idx] = pack_f(p.v13); f1[5u * n + idx] = pack_f(p.v14);
    f1[6u * n + idx] = pack_f(p.v15); f1[7u * n + idx] = pack_f(p.v16); f1[8u * n + idx] = pack_f(p.v17);
    f2[0u * n + idx] = pack_f(p.v18); f2[1u * n + idx] = pack_f(p.v19); f2[2u * n + idx] = pack_f(p.v20);
    f2[3u * n + idx] = pack_f(p.v21); f2[4u * n + idx] = pack_f(p.v22); f2[5u * n + idx] = pack_f(p.v23);
    f2[6u * n + idx] = pack_f(p.v24); f2[7u * n + idx] = pack_f(p.v25); f2[8u * n + idx] = pack_f(p.v26);
}

@compute @workgroup_size(64, 1, 1)
fn init_tgv(@builtin(global_invocation_id) gid: vec3<u32>) {
    let x = gid.x; let y = gid.y; let z = gid.z;
    if x >= P.nx || y >= P.ny || z >= P.nz { return; }
    let idx = x + P.nx * (y + P.ny * z);
    let inv_size = 6.283185307179586 / f32(P.nx);
    let xx = (f32(x) + 0.5) * inv_size;
    let yy = (f32(y) + 0.5) * inv_size;
    let zz = (f32(z) + 0.5) * inv_size;
    let fast = P.uneven;
    let u = vec3<f32>(
        fast * sin(xx) * cos(yy) * cos(zz),
        -fast * cos(xx) * sin(yy) * cos(zz),
        0.0,
    );
    let rho = 1.0 + 3.0 * fast * fast / 16.0 * (cos(2.0 * xx) + cos(2.0 * yy)) * (cos(2.0 * zz) + 2.0);
    let p = eq_pop(rho, u);
    let n = P.n_cells;
    f0[0u * n + idx] = pack_f(p.v00); f0[1u * n + idx] = pack_f(p.v01); f0[2u * n + idx] = pack_f(p.v02);
    f0[3u * n + idx] = pack_f(p.v03); f0[4u * n + idx] = pack_f(p.v04); f0[5u * n + idx] = pack_f(p.v05);
    f0[6u * n + idx] = pack_f(p.v06); f0[7u * n + idx] = pack_f(p.v07); f0[8u * n + idx] = pack_f(p.v08);
    f1[0u * n + idx] = pack_f(p.v09); f1[1u * n + idx] = pack_f(p.v10); f1[2u * n + idx] = pack_f(p.v11);
    f1[3u * n + idx] = pack_f(p.v12); f1[4u * n + idx] = pack_f(p.v13); f1[5u * n + idx] = pack_f(p.v14);
    f1[6u * n + idx] = pack_f(p.v15); f1[7u * n + idx] = pack_f(p.v16); f1[8u * n + idx] = pack_f(p.v17);
    f2[0u * n + idx] = pack_f(p.v18); f2[1u * n + idx] = pack_f(p.v19); f2[2u * n + idx] = pack_f(p.v20);
    f2[3u * n + idx] = pack_f(p.v21); f2[4u * n + idx] = pack_f(p.v22); f2[5u * n + idx] = pack_f(p.v23);
    f2[6u * n + idx] = pack_f(p.v24); f2[7u * n + idx] = pack_f(p.v25); f2[8u * n + idx] = pack_f(p.v26);
}

@compute @workgroup_size(64, 1, 1)
fn look_sample(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    if i >= P.n_look { return; }
    let idx = look_at[i];
    var r: f32 = 0.0;
    var jx: f32 = 0.0; var jy: f32 = 0.0; var jz: f32 = 0.0;
    for (var q: u32 = 0u; q < 27u; q = q + 1u) {
        let v = load_q(q, idx);
        r += v;
        jx += f32(i32(q / 9u) - 1) * v;
        jy += f32(i32((q / 3u) % 3u) - 1) * v;
        jz += f32(i32(q % 3u) - 1) * v;
    }
    let inv_r = 1.0 / (1.0 + r);
    look_accum[i] += vec4<f32>(r, jx * inv_r, jy * inv_r, jz * inv_r);
}

/// Velocity of a cell between two whole pairs of steps; still inside a body.
fn velocity(idx: u32) -> vec3<f32> {
    let k = read_kind(idx) & 3u;
    if k == 1u || k == 3u { return vec3<f32>(0.0); }
    var r: f32 = 1.0;
    var j = vec3<f32>(0.0);
    for (var q: u32 = 0u; q < 27u; q = q + 1u) {
        let v = load_q(q, idx);
        r += v;
        j += vec3<f32>(f32(i32(q / 9u) - 1), f32(i32((q / 3u) % 3u) - 1), f32(i32(q % 3u) - 1)) * v;
    }
    return j / r;
}

// ---------- What a film is made of (film.rs) ----------

struct Piece { low: vec3<u32>, row: u32, size: vec3<u32>, unit: f32, speed: f32 };
@group(2) @binding(0) var<uniform> F: Piece;
@group(2) @binding(1) var<storage, read_write> slab: array<u32>;
@group(2) @binding(2) var<storage, read_write> tally: array<atomic<u32>>;

fn cell_of(at: vec3<u32>, way: vec3<i32>) -> u32 {
    let n = vec3<i32>(i32(P.nx), i32(P.ny), i32(P.nz));
    let p = (vec3<i32>(at) + way + n) % n;
    return u32(p.x + n.x * (p.y + n.y * p.z));
}
fn solid(idx: u32) -> bool { let k = read_kind(idx) & 3u; return k == 1u || k == 3u; }

/// How strongly the air turns (Q criterion, in (speed / size)^2) and how fast it is (in speeds of the wind). The two layers of cells on the body are left out: the drag of its skin is no vortex.
@compute @workgroup_size(64, 1, 1)
fn turning(@builtin(global_invocation_id) gid: vec3<u32>) {
    if any(gid >= F.size) { return; }
    let at = F.low + gid;
    let x = vec3<i32>(1, 0, 0); let y = vec3<i32>(0, 1, 0); let z = vec3<i32>(0, 0, 1);
    let own = cell_of(at, vec3<i32>(0));
    var q = 0.0;
    if !(solid(own) || solid(cell_of(at, 2 * x)) || solid(cell_of(at, -2 * x)) || solid(cell_of(at, 2 * y)) || solid(cell_of(at, -2 * y)) || solid(cell_of(at, 2 * z)) || solid(cell_of(at, -2 * z)) || (read_kind(own) & 8u) != 0u) {
        let dx = 0.5 * (velocity(cell_of(at, x)) - velocity(cell_of(at, -x)));
        let dy = 0.5 * (velocity(cell_of(at, y)) - velocity(cell_of(at, -y)));
        let dz = 0.5 * (velocity(cell_of(at, z)) - velocity(cell_of(at, -z)));
        q = F.unit * (-0.5 * (dx.x * dx.x + dy.y * dy.y + dz.z * dz.z) - dy.x * dx.y - dz.x * dx.z - dz.y * dy.z);
        if q > 0.0625 { atomicAdd(&tally[min(u32(4.0 * (log2(q) + 4.0)), 127u)], 1u); }
    }
    slab[gid.x + F.row * (gid.y + F.size.y * gid.z)] = pack2x16float(vec2<f32>(clamp(q, 0.0, 60000.0), F.speed * length(velocity(own))));
}

@compute @workgroup_size(64, 1, 1)
fn cut(@builtin(global_invocation_id) gid: vec3<u32>) {
    if any(gid >= F.size) { return; }
    slab[gid.x + F.row * gid.z] = bitcast<u32>(length(velocity(cell_of(F.low + gid, vec3<i32>(0)))));
}

var<workgroup> wg_e: array<f32, 64>;

@compute @workgroup_size(64, 1, 1)
fn kinetic_energy(
    @builtin(global_invocation_id) gid: vec3<u32>,
    @builtin(local_invocation_id) lid: vec3<u32>,
    @builtin(workgroup_id) wid: vec3<u32>,
) {
    let idx = gid.x;
    var ke: f32 = 0.0;
    if idx < P.n_cells {
        var r: f32 = 0.0;
        var jx: f32 = 0.0; var jy: f32 = 0.0; var jz: f32 = 0.0;
        for (var q: u32 = 0u; q < 27u; q = q + 1u) {
            let v = load_q(q, idx);
            r += v;
            jx += f32(i32(q / 9u) - 1) * v;
            jy += f32(i32((q / 3u) % 3u) - 1) * v;
            jz += f32(i32(q % 3u) - 1) * v;
        }
        ke = 0.5 * (jx * jx + jy * jy + jz * jz) / (1.0 + r);
    }
    wg_e[lid.x] = ke;
    workgroupBarrier();
    if lid.x < 32u { wg_e[lid.x] += wg_e[lid.x + 32u]; } workgroupBarrier();
    if lid.x < 16u { wg_e[lid.x] += wg_e[lid.x + 16u]; } workgroupBarrier();
    if lid.x < 8u  { wg_e[lid.x] += wg_e[lid.x + 8u];  } workgroupBarrier();
    if lid.x < 4u  { wg_e[lid.x] += wg_e[lid.x + 4u];  } workgroupBarrier();
    if lid.x < 2u  { wg_e[lid.x] += wg_e[lid.x + 2u];  } workgroupBarrier();
    if lid.x == 0u {
        aux_b[wid.x] = wg_e[0] + wg_e[1];
    }
}
"#;
