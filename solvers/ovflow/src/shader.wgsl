// OpenVertical native cross-vendor GPU Compressible Euler / Navier-Stokes / Spalart-Allmaras RANS solver.
// Runs 100% GPU-resident on Vulkan, Metal, and DX12 (NVIDIA, AMD, Intel, Apple Silicon).
//
// Structured 2D cell-centered FVM on (ni, nj) grids with 2-cell halo:
//   Total padded grid: (ni + 4) x (nj + 4), interior cells: i in [2..ni+2), j in [2..nj+2).
//   State per cell (5 double-single vec2<f32> = 48-bit mantissa precision on every GPU!):
//     dU = U - U_inf = [d_rho, d_rhou, d_rhov, d_Eg, d_rnu]
//     where E_gauge = (p - p_inf)/(gamma - 1) + 0.5 * rho * (u^2 + v^2)
//     and nu_hat = nu_tilde / nu_inf (scaled O(1), freestream = 3.0).
//   Face vectors s_i, s_j are stored as double-single vec4<f32>(sx_hi, sy_hi, sx_lo, sy_lo) for ~1e-14 geometric closure.
//   Inviscid fluxes are evaluated in exact perturbation form dF = (F(Q) - F(Q_inf)) . S and summed in double-single,
//   eliminating both low-Mach f32 freestream cancellation and f32 face-closure roundoff floors.
//
// Boundary codes:
//   0 = FARFIELD (Riemann characteristic + optional Thomas-Salas point vortex)
//   1 = WALL_NOSLIP (adiabatic no-slip, nu_hat = 0)
//   2 = WALL_SLIP (inviscid Euler wall)
//   3 = PERIODIC (O-grid wraparound in i)
//   4 = CGRID_BOTTOM (wake cut outside [i_wall_start, i_wall_end), wall inside)
//   5 = INLET_SUBSONIC_TOTAL (total p0, T0, flow angle)
//   6 = OUTLET_PRESSURE (fixed back pressure p_out, or supersonic extrapolation)
//   7 = SYMMETRY (zero normal velocity, zero normal gradient)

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
    viscous: u32,      // 0 = Euler, 1 = Laminar NS, 2 = SA-neg RANS
    wall_slip: u32,    // 1 if bottom wall is slip (Euler)
    flux_kind: u32,    // 0 = Roe + Rieper low-Mach fix, 1 = HLLC
    limiter_on: u32,   // 0 = unlimited MUSCL, 1 = Venkatakrishnan
    axisym: u32,       // 0 = planar 2D, 1 = axisymmetric (y = radius)
    ds_zero: f32,      // runtime 0.0 uniform: prevents shader fast-math from folding Knuth TwoSum error terms to 0

    gamma: f32,
    mach: f32,
    u_inf: f32,
    v_inf: f32,
    p_inf: f32,        // 1 / gamma
    mu_inf: f32,       // M / Re
    prandtl: f32,      // 0.72
    prandtl_t: f32,    // 0.90
    suth_s: f32,       // S / T_inf (110.4 / 288.15 = 0.38313, or <=0 for constant mu)
    nu_inf_ratio: f32, // 3.0 for SA
    cfl: f32,
    venkat_k: f32,     // Venkatakrishnan K (e.g. 5.0)
    p0_in: f32,        // inlet total pressure (nondim)
    t0_in: f32,        // inlet total temperature (nondim)
    p_out: f32,        // outlet static pressure (nondim)
    relax_max: f32,    // max fractional change per step (e.g. 0.25)
    rk_alpha: f32,     // Jameson 4-stage RK coefficient [0.25, 1/3, 0.5, 1.0]
    gamma_vort: f32,   // Point-vortex circulation Gamma = 0.5 * M * c * CL for farfield BC
    u_inf_lo: f32,     // double-single low part of u_inf
    v_inf_lo: f32,     // double-single low part of v_inf
};

@group(0) @binding(0) var<uniform> P: Params;
// Cell geometry: [cx, cy, area, wall_dist] per padded cell (4 f32)
@group(0) @binding(1) var<storage, read> geom: array<vec4<f32>>;
// Double-single i-faces: (ni + 1) * nj, normal pointing +i: vec4(Sx_hi, Sy_hi, Sx_lo, Sy_lo)
@group(0) @binding(2) var<storage, read> s_i: array<vec4<f32>>;
// Double-single j-faces: ni * (nj + 1), normal pointing +j: vec4(Sx_hi, Sy_hi, Sx_lo, Sy_lo)
@group(0) @binding(3) var<storage, read> s_j: array<vec4<f32>>;
// Double-single conservative perturbation state dU = U - U_inf: 5 vec2<f32> per padded cell
@group(0) @binding(4) var<storage, read_write> U: array<vec2<f32>>;
// Perturbation primitives:
//   prim[idx] = vec4(drho, du, dv, p_gauge), prim_nu[idx] = dnu = nu_hat - nu_inf
@group(0) @binding(5) var<storage, read_write> prim: array<vec4<f32>>;
@group(0) @binding(6) var<storage, read_write> prim_nu: array<vec2<f32>>;
// Gradients of [drho, du, dv, p_gauge, dnu]: 5 vec2<f32> per padded cell
@group(0) @binding(7) var<storage, read_write> grad: array<vec2<f32>>;
// Limiters of [drho, du, dv, p_gauge, dnu]: 5 f32 per padded cell
@group(0) @binding(8) var<storage, read_write> lim: array<f32>;
// Residuals R: 5 f32 per interior cell (ni * nj * 5)
@group(0) @binding(9) var<storage, read_write> res: array<f32>;
// Spectral radii & viscous diag: vec4(lam_i, lam_j, visc_j, sa_diag) per interior cell (ni * nj)
@group(0) @binding(10) var<storage, read_write> diag: array<vec4<f32>>;
// Per-column loads, legacy residual, y+, five squared equation residuals and clipping count.
@group(0) @binding(11) var<storage, read_write> line_out: array<f32>;
// Saved start-of-step double-single conservative perturbation state dU0 for Jameson 4-stage RK
@group(0) @binding(12) var<storage, read_write> U0: array<vec2<f32>>;

// --- Double-Single (48-bit mantissa) exact error-free arithmetic in pure WGSL ---
// Adding runtime uniform P.ds_zero (= 0.0) prevents Vulkan/DX12/Metal compilers from folding TwoSum to 0.
fn no_fold(x: f32) -> f32 {
    return x + P.ds_zero;
}

fn two_sum(a: f32, b: f32) -> vec2<f32> {
    let s = no_fold(a + b);
    let bb = no_fold(s - a);
    let e = no_fold(a - no_fold(s - bb)) + no_fold(b - bb);
    return vec2<f32>(s, e);
}

fn ds_add(a: vec2<f32>, b: vec2<f32>) -> vec2<f32> {
    let s = two_sum(a.x, b.x);
    let t = no_fold(s.y + a.y) + b.y;
    return two_sum(s.x, t);
}

fn ds_sub(a: vec2<f32>, b: vec2<f32>) -> vec2<f32> {
    return ds_add(a, vec2<f32>(-b.x, -b.y));
}

fn two_prod(a: f32, b: f32) -> vec2<f32> {
    let p = no_fold(a * b);
    let e = fma(a, b, -p);
    return vec2<f32>(p, e);
}

fn ds_mul(a: vec2<f32>, b: vec2<f32>) -> vec2<f32> {
    let p = two_prod(a.x, b.x);
    let e = p.y + a.x * b.y + a.y * b.x;
    return two_sum(p.x, e);
}

fn ds_mul_f(a: vec2<f32>, b: f32) -> vec2<f32> {
    let p = two_prod(a.x, b);
    return two_sum(p.x, p.y + a.y * b);
}

fn ds_div(a: vec2<f32>, b: vec2<f32>) -> vec2<f32> {
    let q1 = a.x / b.x;
    let r = ds_sub(a, ds_mul_f(b, q1));
    let q2 = (r.x + r.y) / b.x;
    return two_sum(q1, q2);
}

fn ds_to_f32(a: vec2<f32>) -> f32 {
    return a.x + a.y;
}

fn nu_inf_val() -> f32 {
    return select(0.0, P.nu_inf_ratio, P.viscous == 2u);
}

fn pidx(i: u32, j: u32) -> u32 {
    return i * P.nj_pad + j;
}

fn cidx(i: u32, j: u32) -> u32 {
    return i * P.nj + j;
}

fn load_du(p: u32) -> array<vec2<f32>, 5> {
    let b = p * 5u;
    return array<vec2<f32>, 5>(U[b], U[b + 1u], U[b + 2u], U[b + 3u], U[b + 4u]);
}

fn store_du(p: u32, v: array<vec2<f32>, 5>) {
    let b = p * 5u;
    U[b] = v[0];
    U[b + 1u] = v[1];
    U[b + 2u] = v[2];
    U[b + 3u] = v[3];
    U[b + 4u] = v[4];
}

fn load_du0(p: u32) -> array<vec2<f32>, 5> {
    let b = p * 5u;
    return array<vec2<f32>, 5>(U0[b], U0[b + 1u], U0[b + 2u], U0[b + 3u], U0[b + 4u]);
}

fn load_dprim(p: u32) -> array<f32, 5> {
    let v = prim[p];
    return array<f32, 5>(v.x, v.y, v.z, v.w, ds_to_f32(prim_nu[p]));
}

fn dcons_to_dnu_ds(du_ds: array<vec2<f32>, 5>) -> vec2<f32> {
    let drho = max(ds_to_f32(du_ds[0]), -0.9999);
    let rho_ds = ds_add(vec2<f32>(1.0, 0.0), select(du_ds[0], vec2<f32>(drho, 0.0), ds_to_f32(du_ds[0]) < -0.9999));
    let nu0 = nu_inf_val();
    let num_nu = ds_sub(du_ds[4], ds_mul_f(du_ds[0], nu0));
    return ds_div(num_nu, rho_ds);
}

// Convert double-single conservative perturbation dU = U - U_inf -> perturbation primitives dq = [drho, du, dv, pg, dnu]
fn dcons_to_dprim(du_ds: array<vec2<f32>, 5>) -> array<f32, 5> {
    let u_inf_ds = vec2<f32>(P.u_inf, P.u_inf_lo);
    let v_inf_ds = vec2<f32>(P.v_inf, P.v_inf_lo);
    let drho = max(ds_to_f32(du_ds[0]), -0.9999);
    let rho = max(1.0 + drho, 1e-4);
    let inv_rho = 1.0 / rho;

    // du = (d_rhou - drho * u_inf) / rho  (evaluated in ds to avoid cancellation!)
    let num_u = ds_sub(du_ds[1], ds_mul(du_ds[0], u_inf_ds));
    let num_v = ds_sub(du_ds[2], ds_mul(du_ds[0], v_inf_ds));
    let du = ds_to_f32(num_u) * inv_rho;
    let dv = ds_to_f32(num_v) * inv_rho;

    // d_ke = 0.5 * drho * q2_inf + rho * (u_inf * du + v_inf * dv + 0.5 * (du^2 + dv^2))
    let q2_inf_ds = ds_add(ds_mul(u_inf_ds, u_inf_ds), ds_mul(v_inf_ds, v_inf_ds));
    let term1 = ds_mul_f(ds_mul(du_ds[0], q2_inf_ds), 0.5);
    let lin_uv = ds_add(ds_mul_f(u_inf_ds, du), ds_mul_f(v_inf_ds, dv));
    let quad_uv = vec2<f32>(0.5 * (du * du + dv * dv), 0.0);
    let rho_ds = ds_add(vec2<f32>(1.0, 0.0), du_ds[0]);
    let dke_ds = ds_add(term1, ds_mul(rho_ds, ds_add(lin_uv, quad_uv)));
    let d_int_ds = ds_sub(du_ds[3], dke_ds);
    let pg = max((P.gamma - 1.0) * ds_to_f32(d_int_ds), -0.95 * P.p_inf);

    let nu0 = nu_inf_val();
    let num_nu = ds_sub(du_ds[4], ds_mul_f(du_ds[0], nu0));
    let dnu = ds_to_f32(num_nu) * inv_rho;
    return array<f32, 5>(drho, du, dv, pg, dnu);
}

fn suth_mu(rho: f32, pg: f32) -> f32 {
    if (P.suth_s <= 0.0) {
        return P.mu_inf;
    }
    let p_abs = max(P.p_inf + pg, 0.05 * P.p_inf);
    let t = clamp(P.gamma * p_abs / max(rho, 1e-4), 0.1, 20.0);
    return P.mu_inf * t * sqrt(t) * (1.0 + P.suth_s) / (t + P.suth_s);
}

fn sa_fv1(chi: f32) -> f32 {
    let c3 = chi * chi * chi;
    return c3 / (c3 + 357.911); // 7.1^3 = 357.911
}

fn sa_mu_t(rho: f32, nu_hat: f32, mu_l: f32) -> f32 {
    if (P.viscous < 2u || nu_hat <= 0.0) {
        return 0.0;
    }
    let nu_t = nu_hat * P.mu_inf;
    let nu_l = mu_l / max(rho, 1e-4);
    let chi = nu_t / max(nu_l, 1e-12);
    return rho * nu_t * sa_fv1(chi);
}

fn sa_fn(nu_hat: f32, rho: f32, mu_l: f32) -> f32 {
    if (nu_hat >= 0.0) {
        return 1.0;
    }
    let chi = (nu_hat * P.mu_inf) / max(mu_l / max(rho, 1e-4), 1e-12);
    let c3 = chi * chi * chi;
    return (16.0 + c3) / max(16.0 - c3, 1e-4);
}

// Cancellation-free isentropic perturbation: given da2 = a^2 - 1 and ds = s_ratio - 1, returns vec2(drho, pg).
fn isentropic_pert(da2: f32, ds: f32) -> vec2<f32> {
    let gm1 = P.gamma - 1.0;
    let k = 1.0 / gm1;
    let denom = max(1.0 + ds, 1e-4);
    let eps = (da2 - ds) / denom;
    var drho: f32;
    if (abs(eps) < 1e-3) {
        drho = k * eps * (1.0 + 0.5 * (k - 1.0) * eps + (1.0 / 6.0) * (k - 1.0) * (k - 2.0) * eps * eps);
    } else {
        drho = pow(max(1.0 + eps, 1e-4), k) - 1.0;
    }
    let rho = max(1.0 + drho, 1e-4);
    // rho * (1 + da2) - 1 = drho + rho * da2 (exact, zero cancellation!)
    let pg = (drho + rho * da2) / P.gamma;
    return vec2<f32>(drho, pg);
}

// Riemann farfield BC returning perturbation dq = [drho, du, dv, pg, dnu] (exact zero in uniform freestream!)
fn riemann_farfield(dq_in: array<f32, 5>, n: vec2<f32>, pos: vec2<f32>) -> array<f32, 5> {
    let gm1 = P.gamma - 1.0;
    let drho_i = dq_in[0];
    let rho_i = max(1.0 + drho_i, 1e-4);
    let du_i = dq_in[1];
    let dv_i = dq_in[2];
    let pg_i = dq_in[3];
    let p_i = max(P.p_inf + pg_i, 0.05 * P.p_inf);
    let a2_i = max(P.gamma * p_i / rho_i, 1e-4);
    let a_i = sqrt(a2_i);
    // Exact cancellation-free da_i = a_i - 1 = (gamma*pg_i - drho_i) / (rho_i * (a_i + 1))
    let da_i = (P.gamma * pg_i - drho_i) / (rho_i * (a_i + 1.0));
    let vn_inf = P.u_inf * n.x + P.v_inf * n.y;
    let dvn_i = du_i * n.x + dv_i * n.y;
    let vn_i = vn_inf + dvn_i;

    // Thomas & Salas (1986) compressible point-vortex farfield perturbation around quarter-chord (0.25, 0)
    var du_e = 0.0;
    var dv_e = 0.0;
    var da_e = 0.0;
    var drho_e = 0.0;
    var pg_e = 0.0;
    if (abs(P.gamma_vort) > 1e-6 && P.mach < 0.95) {
        let rx = pos.x - 0.25;
        let ry = pos.y;
        let beta = sqrt(max(1.0 - P.mach * P.mach, 0.05));
        let u_dir = P.u_inf / max(P.mach, 1e-4);
        let v_dir = P.v_inf / max(P.mach, 1e-4);
        let x_s = rx * u_dir + ry * v_dir;
        let y_s = -rx * v_dir + ry * u_dir;
        let denom = max(x_s * x_s + (beta * y_s) * (beta * y_s), 1.0);
        let fac = (P.gamma_vort * beta) / (6.2831853 * denom);
        du_e = fac * ry;
        dv_e = -fac * rx;
        let dq2 = 2.0 * (P.u_inf * du_e + P.v_inf * dv_e) + du_e * du_e + dv_e * dv_e;
        let da2_e = max(-0.5 * gm1 * dq2, -0.8);
        let a_e = sqrt(1.0 + da2_e);
        da_e = da2_e / (a_e + 1.0);
        let rp_e = isentropic_pert(da2_e, 0.0);
        drho_e = rp_e.x;
        pg_e = rp_e.y;
    }
    let dvn_e = du_e * n.x + dv_e * n.y;

    // Supersonic inflow / outflow check
    if (vn_i <= -a_i) {
        return array<f32, 5>(drho_e, du_e, dv_e, pg_e, 0.0);
    }
    if (vn_i >= a_i) {
        return dq_in;
    }

    // Perturbation Riemann invariants: exact zero when dq_in == 0 and gamma_vort == 0!
    let drp = dvn_i + 2.0 * da_i / gm1;
    let drm = dvn_e - 2.0 * da_e / gm1;
    let dvn_b = 0.5 * (drp + drm);
    let da_b = max(0.25 * gm1 * (drp - drm), -0.9);
    let vn_b = vn_inf + dvn_b;
    let da2_b = da_b * (2.0 + da_b);

    var du_b: f32;
    var dv_b: f32;
    var drho_b: f32;
    var pg_b: f32;
    var dnu_b: f32;
    if (vn_b >= 0.0) {
        // Outflow: tangential velocity & cancellation-free interior entropy perturbation ds_i = s_ratio - 1
        du_b = du_i + (dvn_b - dvn_i) * n.x;
        dv_b = dv_i + (dvn_b - dvn_i) * n.y;
        var rho_g_m1: f32;
        if (abs(drho_i) < 1e-3) {
            rho_g_m1 = P.gamma * drho_i * (1.0 + 0.5 * (P.gamma - 1.0) * drho_i + (1.0 / 6.0) * (P.gamma - 1.0) * (P.gamma - 2.0) * drho_i * drho_i);
        } else {
            rho_g_m1 = pow(rho_i, P.gamma) - 1.0;
        }
        let ds_i = (P.gamma * pg_i - rho_g_m1) / max(1.0 + rho_g_m1, 1e-4);
        let rp_b = isentropic_pert(da2_b, ds_i);
        drho_b = rp_b.x;
        pg_b = rp_b.y;
        dnu_b = dq_in[4];
    } else {
        // Inflow: tangential velocity & isentropic freestream entropy (ds == 0.0)
        du_b = du_e + (dvn_b - dvn_e) * n.x;
        dv_b = dv_e + (dvn_b - dvn_e) * n.y;
        let rp_b = isentropic_pert(da2_b, 0.0);
        drho_b = rp_b.x;
        pg_b = rp_b.y;
        dnu_b = 0.0;
    }
    return array<f32, 5>(drho_b, du_b, dv_b, pg_b, dnu_b);
}

fn reflect_wall(dq_in: array<f32, 5>, n: vec2<f32>, slip: bool) -> array<f32, 5> {
    let u = P.u_inf + dq_in[1];
    let v = P.v_inf + dq_in[2];
    if (slip) {
        let vn = u * n.x + v * n.y;
        return array<f32, 5>(dq_in[0], dq_in[1] - 2.0 * vn * n.x, dq_in[2] - 2.0 * vn * n.y, dq_in[3], dq_in[4]);
    }
    let nu0 = nu_inf_val();
    let nu_h = nu0 + dq_in[4];
    // Adiabatic no-slip wall: mirror total velocity (-u, -v), same p & rho, mirror nu_hat (-nu_hat)
    return array<f32, 5>(dq_in[0], -u - P.u_inf, -v - P.v_inf, dq_in[3], -nu_h - nu0);
}

fn subsonic_inlet(dq_in: array<f32, 5>, n_in: vec2<f32>) -> array<f32, 5> {
    let gm1 = P.gamma - 1.0;
    let p_i = max(P.p_inf + dq_in[3], 0.05 * P.p_inf);
    let p_b = clamp(p_i, 0.05 * P.p0_in, 0.999 * P.p0_in);
    let pr = P.p0_in / p_b;
    let m2 = max(2.0 / gm1 * (pow(pr, gm1 / P.gamma) - 1.0), 1e-4);
    let t_b = P.t0_in / (1.0 + 0.5 * gm1 * m2);
    let a_b = sqrt(max(t_b, 0.05));
    let spd = sqrt(m2) * a_b;
    let rho_b = P.gamma * p_b / max(t_b, 0.05);
    return array<f32, 5>(rho_b - 1.0, spd * n_in.x - P.u_inf, spd * n_in.y - P.v_inf, p_b - P.p_inf, 0.0);
}

fn outlet_bc(dq_in: array<f32, 5>, n_out: vec2<f32>) -> array<f32, 5> {
    let rho = max(1.0 + dq_in[0], 1e-4);
    let p_i = max(P.p_inf + dq_in[3], 0.05 * P.p_inf);
    let a_i = sqrt(P.gamma * p_i / rho);
    let vn = (P.u_inf + dq_in[1]) * n_out.x + (P.v_inf + dq_in[2]) * n_out.y;
    if (vn >= a_i) {
        return dq_in; // supersonic extrapolation
    }
    return array<f32, 5>(dq_in[0], dq_in[1], dq_in[2], P.p_out - P.p_inf, dq_in[4]);
}

@compute @workgroup_size(16, 16)
fn pass_copy_u0(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    let j = gid.y;
    if (i >= P.ni || j >= P.nj) { return; }
    let p = pidx(i + 2u, j + 2u);
    let b = p * 5u;
    U0[b] = U[b];
    U0[b + 1u] = U[b + 1u];
    U0[b + 2u] = U[b + 2u];
    U0[b + 3u] = U[b + 3u];
    U0[b + 4u] = U[b + 4u];
}

// Pass 1: Convert interior double-single perturbation dU -> perturbation prim + 48-bit prim_nu
@compute @workgroup_size(16, 16)
fn pass_prim_interior(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    let j = gid.y;
    if (i >= P.ni || j >= P.nj) { return; }
    let p = pidx(i + 2u, j + 2u);
    let du_ds = load_du(p);
    let dq = dcons_to_dprim(du_ds);
    prim[p] = vec4<f32>(dq[0], dq[1], dq[2], dq[3]);
    prim_nu[p] = dcons_to_dnu_ds(du_ds);
}

@compute @workgroup_size(64)
fn pass_bc_bottom_top(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    if (i >= P.ni) { return; }
    let ip = i + 2u;

    // --- BOTTOM boundary (j = 0 -> ghosts j_pad = 1, 0) ---
    let p_in0 = pidx(ip, 2u);
    let p_in1 = pidx(ip, 3u);
    let q0 = load_dprim(p_in0);
    let q1 = load_dprim(p_in1);
    let s0 = s_j[i * (P.nj + 1u) + 0u].xy;
    let slen = max(length(s0), 1e-20);
    let n_out = -s0 / slen; // s_j points +j (into domain), so outward is -s0

    var gb0 = q0;
    var gb1 = q1;
    var gb0_nu = prim_nu[p_in0];
    var gb1_nu = prim_nu[p_in1];
    let nu0_ds = vec2<f32>(nu_inf_val(), 0.0);
    if (P.bc_bottom == 4u) {
        if (i >= P.i_wall_start && i < P.i_wall_end) {
            let slip = (P.viscous == 0u || P.wall_slip == 1u);
            gb0 = reflect_wall(q0, n_out, slip);
            gb1 = reflect_wall(q1, n_out, slip);
            if (!slip) {
                gb0_nu = ds_sub(vec2<f32>(-2.0 * nu0_ds.x, 0.0), prim_nu[p_in0]);
                gb1_nu = ds_sub(vec2<f32>(-2.0 * nu0_ds.x, 0.0), prim_nu[p_in1]);
            }
        } else {
            let im = (P.ni - 1u - i) + 2u;
            let pm0 = pidx(im, 2u);
            let pm1 = pidx(im, 3u);
            gb0 = load_dprim(pm0);
            gb1 = load_dprim(pm1);
            gb0_nu = prim_nu[pm0];
            gb1_nu = prim_nu[pm1];
        }
    } else if (P.bc_bottom == 1u || P.bc_bottom == 2u) {
        let slip = (P.bc_bottom == 2u || P.viscous == 0u);
        gb0 = reflect_wall(q0, n_out, slip);
        gb1 = reflect_wall(q1, n_out, slip);
        if (!slip) {
            gb0_nu = ds_sub(vec2<f32>(-2.0 * nu0_ds.x, 0.0), prim_nu[p_in0]);
            gb1_nu = ds_sub(vec2<f32>(-2.0 * nu0_ds.x, 0.0), prim_nu[p_in1]);
        }
    } else if (P.bc_bottom == 7u) {
        gb0 = reflect_wall(q0, n_out, true);
        gb1 = reflect_wall(q1, n_out, true);
    } else {
        gb0 = riemann_farfield(q0, n_out, geom[p_in0].xy);
        gb1 = gb0;
        gb0_nu = select(vec2<f32>(0.0, 0.0), prim_nu[p_in0], gb0[4] != 0.0);
        gb1_nu = gb0_nu;
    }
    let pb0 = pidx(ip, 1u);
    let pb1 = pidx(ip, 0u);
    prim[pb0] = vec4<f32>(gb0[0], gb0[1], gb0[2], gb0[3]); prim_nu[pb0] = gb0_nu;
    prim[pb1] = vec4<f32>(gb1[0], gb1[1], gb1[2], gb1[3]); prim_nu[pb1] = gb1_nu;

    // --- TOP boundary (j = nj - 1 -> ghosts j_pad = nj + 2, nj + 3) ---
    let pt_in0 = pidx(ip, P.nj + 1u);
    let pt_in1 = pidx(ip, P.nj);
    let qt0 = load_dprim(pt_in0);
    let qt1 = load_dprim(pt_in1);
    let st = s_j[i * (P.nj + 1u) + P.nj].xy;
    let nt_out = st / max(length(st), 1e-20);

    var gt0 = qt0;
    var gt1 = qt1;
    var gt0_nu = prim_nu[pt_in0];
    var gt1_nu = prim_nu[pt_in1];
    if (P.bc_top == 1u || P.bc_top == 2u) {
        let slip = (P.bc_top == 2u || P.viscous == 0u);
        gt0 = reflect_wall(qt0, nt_out, slip);
        gt1 = reflect_wall(qt1, nt_out, slip);
        if (!slip) {
            gt0_nu = ds_sub(vec2<f32>(-2.0 * nu0_ds.x, 0.0), prim_nu[pt_in0]);
            gt1_nu = ds_sub(vec2<f32>(-2.0 * nu0_ds.x, 0.0), prim_nu[pt_in1]);
        }
    } else if (P.bc_top == 7u) {
        gt0 = reflect_wall(qt0, nt_out, true);
        gt1 = reflect_wall(qt1, nt_out, true);
    } else {
        gt0 = riemann_farfield(qt0, nt_out, geom[pt_in0].xy);
        gt1 = gt0;
        gt0_nu = select(vec2<f32>(0.0, 0.0), prim_nu[pt_in0], gt0[4] != 0.0);
        gt1_nu = gt0_nu;
    }
    let pt0 = pidx(ip, P.nj + 2u);
    let pt1 = pidx(ip, P.nj + 3u);
    prim[pt0] = vec4<f32>(gt0[0], gt0[1], gt0[2], gt0[3]); prim_nu[pt0] = gt0_nu;
    prim[pt1] = vec4<f32>(gt1[0], gt1[1], gt1[2], gt1[3]); prim_nu[pt1] = gt1_nu;
}

@compute @workgroup_size(64)
fn pass_bc_left_right(@builtin(global_invocation_id) gid: vec3<u32>) {
    let j = gid.x;
    if (j >= P.nj) { return; }
    let jp = j + 2u;

    // --- LEFT boundary (i = 0 -> ghosts i_pad = 1, 0) ---
    let pl_in0 = pidx(2u, jp);
    let pl_in1 = pidx(3u, jp);
    let ql0 = load_dprim(pl_in0);
    let ql1 = load_dprim(pl_in1);
    let sl = s_i[0u * P.nj + j].xy;
    let nl_in = sl / max(length(sl), 1e-20);

    var gl0 = ql0;
    var gl1 = ql1;
    var gl0_nu = prim_nu[pl_in0];
    var gl1_nu = prim_nu[pl_in1];
    if (P.bc_left == 3u) {
        let pm0 = pidx(P.ni + 1u, jp);
        let pm1 = pidx(P.ni, jp);
        gl0 = load_dprim(pm0);
        gl1 = load_dprim(pm1);
        gl0_nu = prim_nu[pm0];
        gl1_nu = prim_nu[pm1];
    } else if (P.bc_left == 5u) {
        gl0 = subsonic_inlet(ql0, nl_in);
        gl1 = gl0;
        gl0_nu = vec2<f32>(0.0, 0.0);
        gl1_nu = vec2<f32>(0.0, 0.0);
    } else if (P.bc_left == 6u) {
        gl0 = outlet_bc(ql0, -nl_in);
        gl1 = gl0;
        gl1_nu = gl0_nu;
    } else if (P.bc_left == 7u) {
        gl0 = reflect_wall(ql0, -nl_in, true);
        gl1 = reflect_wall(ql1, -nl_in, true);
    } else {
        gl0 = riemann_farfield(ql0, -nl_in, geom[pl_in0].xy);
        gl1 = gl0;
        gl0_nu = select(vec2<f32>(0.0, 0.0), prim_nu[pl_in0], gl0[4] != 0.0);
        gl1_nu = gl0_nu;
    }
    let pl0 = pidx(1u, jp);
    let pl1 = pidx(0u, jp);
    prim[pl0] = vec4<f32>(gl0[0], gl0[1], gl0[2], gl0[3]); prim_nu[pl0] = gl0_nu;
    prim[pl1] = vec4<f32>(gl1[0], gl1[1], gl1[2], gl1[3]); prim_nu[pl1] = gl1_nu;

    // --- RIGHT boundary (i = ni - 1 -> ghosts i_pad = ni + 2, ni + 3) ---
    let pr_in0 = pidx(P.ni + 1u, jp);
    let pr_in1 = pidx(P.ni, jp);
    let qr0 = load_dprim(pr_in0);
    let qr1 = load_dprim(pr_in1);
    let sr = s_i[P.ni * P.nj + j].xy;
    let nr_out = sr / max(length(sr), 1e-20);

    var gr0 = qr0;
    var gr1 = qr1;
    var gr0_nu = prim_nu[pr_in0];
    var gr1_nu = prim_nu[pr_in1];
    if (P.bc_right == 3u) {
        let pm0 = pidx(2u, jp);
        let pm1 = pidx(3u, jp);
        gr0 = load_dprim(pm0);
        gr1 = load_dprim(pm1);
        gr0_nu = prim_nu[pm0];
        gr1_nu = prim_nu[pm1];
    } else if (P.bc_right == 6u) {
        gr0 = outlet_bc(qr0, nr_out);
        gr1 = gr0;
        gr1_nu = gr0_nu;
    } else if (P.bc_right == 7u) {
        gr0 = reflect_wall(qr0, nr_out, true);
        gr1 = reflect_wall(qr1, nr_out, true);
    } else {
        gr0 = riemann_farfield(qr0, nr_out, geom[pr_in0].xy);
        gr1 = gr0;
        gr0_nu = select(vec2<f32>(0.0, 0.0), prim_nu[pr_in0], gr0[4] != 0.0);
        gr1_nu = gr0_nu;
    }
    let pr0 = pidx(P.ni + 2u, jp);
    let pr1 = pidx(P.ni + 3u, jp);
    prim[pr0] = vec4<f32>(gr0[0], gr0[1], gr0[2], gr0[3]); prim_nu[pr0] = gr0_nu;
    prim[pr1] = vec4<f32>(gr1[0], gr1[1], gr1[2], gr1[3]); prim_nu[pr1] = gr1_nu;
}

// Pass 2: Green-Gauss gradients of perturbation primitives + consistent stretched-grid Venkatakrishnan limiters
fn venkat(du_max: f32, du_min: f32, delta: f32, eps2: f32) -> f32 {
    if (abs(delta) < 1e-12) { return 1.0; }
    let dm = select(du_min, du_max, delta > 0.0);
    let dm2 = dm * dm;
    let d2 = delta * delta;
    return ((dm2 + eps2) * delta + 2.0 * d2 * dm) / (delta * (dm2 + 2.0 * d2 + dm * delta + eps2));
}

@compute @workgroup_size(16, 16)
fn pass_gradients(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    let j = gid.y;
    if (i >= P.ni || j >= P.nj) { return; }
    let ip = i + 2u;
    let jp = j + 2u;
    let p = pidx(ip, jp);

    let qc = load_dprim(p);
    let p_im = pidx(ip - 1u, jp);
    let p_ip = pidx(ip + 1u, jp);
    let p_jm = pidx(ip, jp - 1u);
    let p_jp = pidx(ip, jp + 1u);
    let qim = load_dprim(p_im);
    let qip = load_dprim(p_ip);
    let qjm = load_dprim(p_jm);
    let qjp = load_dprim(p_jp);

    let area = max(geom[p].z, 1e-20);
    let si_l = s_i[i * P.nj + j].xy;
    let si_r = s_i[(i + 1u) * P.nj + j].xy;
    let sj_b = s_j[i * (P.nj + 1u) + j].xy;
    let sj_t = s_j[i * (P.nj + 1u) + j + 1u].xy;

    let xc = geom[p].xy;
    let d_im = geom[p_im].xy - xc;
    let d_ip = geom[p_ip].xy - xc;
    let d_jm = geom[p_jm].xy - xc;
    let d_jp = geom[p_jp].xy - xc;

    // Exact shared-face normal-width weights h_c / (h_c + h_nb) = area_c / (area_c + area_nb),
    // clamped against >2:1 coarse wake-relaxation jumps where cells become diverging trapezoids.
    let w_im = clamp(area / max(area + max(geom[p_im].z, 1e-20), 1e-20), 0.35, 0.65);
    let w_ip = clamp(area / max(area + max(geom[p_ip].z, 1e-20), 1e-20), 0.35, 0.65);
    let w_jm = clamp(area / max(area + max(geom[p_jm].z, 1e-20), 1e-20), 0.35, 0.65);
    let w_jp = clamp(area / max(area + max(geom[p_jp].z, 1e-20), 1e-20), 0.35, 0.65);

    // Bounded Venkatakrishnan length scale: lifts thin BL cells off minmod without disabling limiting in the far wake
    let h_iso = clamp(max(sqrt(area), 0.25 * (length(d_ip) + length(d_im))), 1e-6, 0.05);
    let h3 = h_iso * h_iso * h_iso;
    let eps2_base = (P.venkat_k * P.venkat_k * P.venkat_k) * h3;
    let v_ref = max(P.mach, 0.1);
    let p_ref = max(0.5 * P.mach * P.mach, 0.05);
    let scales = array<f32, 5>(1.0, v_ref, v_ref, p_ref, max(P.nu_inf_ratio, 1.0));

    for (var k: u32 = 0u; k < 5u; k = k + 1u) {
        var g: vec2<f32>;
        if (k == 4u) {
            // Cancellation-free 48-bit Green-Gauss gradient for nu_hat (prevents quantization noise on stretched wake cells!)
            let nc = prim_nu[p];
            let df_ip = w_ip * ds_to_f32(ds_sub(prim_nu[p_ip], nc));
            let df_im = w_im * ds_to_f32(ds_sub(prim_nu[p_im], nc));
            let df_jp = w_jp * ds_to_f32(ds_sub(prim_nu[p_jp], nc));
            let df_jm = w_jm * ds_to_f32(ds_sub(prim_nu[p_jm], nc));
            g = (df_ip * si_r - df_im * si_l + df_jp * sj_t - df_jm * sj_b) / area;
        } else {
            let f_ip = (1.0 - w_ip) * qc[k] + w_ip * qip[k];
            let f_im = (1.0 - w_im) * qc[k] + w_im * qim[k];
            let f_jp = (1.0 - w_jp) * qc[k] + w_jp * qjp[k];
            let f_jm = (1.0 - w_jm) * qc[k] + w_jm * qjm[k];
            g = (f_ip * si_r - f_im * si_l + f_jp * sj_t - f_jm * sj_b) / area;
        }
        grad[p * 5u + k] = g;

        var phi = 1.0;
        if (P.limiter_on == 1u) {
            let vmax = max(max(max(qc[k], qim[k]), max(qip[k], qjm[k])), qjp[k]);
            let vmin = min(min(min(qc[k], qim[k]), min(qip[k], qjm[k])), qjp[k]);
            let du_max = vmax - qc[k];
            let du_min = vmin - qc[k];
            let sc = scales[k];
            let eps2 = eps2_base * sc * sc;
            phi = min(phi, venkat(du_max, du_min, w_im * dot(g, d_im), eps2));
            phi = min(phi, venkat(du_max, du_min, w_ip * dot(g, d_ip), eps2));
            phi = min(phi, venkat(du_max, du_min, w_jm * dot(g, d_jm), eps2));
            phi = min(phi, venkat(du_max, du_min, w_jp * dot(g, d_jp), eps2));
            phi = clamp(phi, 0.0, 1.0);
        }
        lim[p * 5u + k] = phi;
    }
}

// Pass 2b: Mirror gradients & limiters across C-grid wake cut for exact 2nd-order conservation
@compute @workgroup_size(64)
fn pass_bc_grad_wake(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    if (i >= P.ni) { return; }
    if (P.bc_bottom == 4u && (i < P.i_wall_start || i >= P.i_wall_end)) {
        let ip = i + 2u;
        let im = (P.ni - 1u - i) + 2u;
        let p_dst = pidx(ip, 1u);
        let p_src = pidx(im, 2u);
        for (var k: u32 = 0u; k < 5u; k = k + 1u) {
            grad[p_dst * 5u + k] = grad[p_src * 5u + k];
            lim[p_dst * 5u + k] = lim[p_src * 5u + k];
        }
    }
}

// Reconstruct left/right perturbation states at a face using 3rd-order stretched-grid kappa-MUSCL
// (kappa=1/3 on smooth grids; smoothly reverts to strictly dissipative kappa=0 on >1.4:1 stretched outer cells)
fn recon(pL: u32, pR: u32, is_bdy_L: bool, is_bdy_R: bool) -> array<array<f32, 5>, 2> {
    var dqL = load_dprim(pL);
    var dqR = load_dprim(pR);
    let dqL0 = dqL;
    let dqR0 = dqR;
    let dx = geom[pR].xy - geom[pL].xy;
    let aL = max(geom[pL].z, 1e-20);
    let aR = max(geom[pR].z, 1e-20);
    let inv_a = 1.0 / max(aL + aR, 1e-20);
    let wL = clamp(aL * inv_a, 0.35, 0.65);
    let wR = 1.0 - wL;
    let aratio = max(aL, aR) / max(min(aL, aR), 1e-20);
    let kappa = (1.0 / 3.0) * clamp((1.55 - aratio) / 0.25, 0.0, 1.0);
    if (!is_bdy_L) {
        for (var k: u32 = 0u; k < 4u; k = k + 1u) {
            let slope = (1.0 - kappa) * dot(grad[pL * 5u + k], dx) + kappa * (dqR0[k] - dqL0[k]);
            dqL[k] = dqL0[k] + wL * lim[pL * 5u + k] * slope;
        }
    }
    if (!is_bdy_R) {
        for (var k: u32 = 0u; k < 4u; k = k + 1u) {
            let slope = (1.0 - kappa) * dot(grad[pR * 5u + k], dx) + kappa * (dqR0[k] - dqL0[k]);
            dqR[k] = dqR0[k] - wR * lim[pR * 5u + k] * slope;
        }
    }
    dqL[0] = max(dqL[0], -0.9999);
    dqR[0] = max(dqR[0], -0.9999);
    dqL[3] = max(dqL[3], -0.95 * P.p_inf);
    dqR[3] = max(dqR[3], -0.95 * P.p_inf);
    return array<array<f32, 5>, 2>(dqL, dqR);
}

struct FluxDS {
    f0: vec2<f32>,
    f1: vec2<f32>,
    f2: vec2<f32>,
    f3: vec2<f32>,
    f4: vec2<f32>,
    spec: f32,
};

// Exact double-single solid-wall perturbation flux: (F_wall - F(Q_inf)) . S
fn solid_wall_dflux(pg: f32, s4: vec4<f32>, a0: f32) -> FluxDS {
    let sx = vec2<f32>(s4.x, s4.z);
    let sy = vec2<f32>(s4.y, s4.w);
    let u_inf = vec2<f32>(P.u_inf, P.u_inf_lo);
    let v_inf = vec2<f32>(P.v_inf, P.v_inf_lo);
    let vns_inf = ds_add(ds_mul(u_inf, sx), ds_mul(v_inf, sy));
    let gm1 = P.gamma - 1.0;
    let q2_inf = ds_add(ds_mul(u_inf, u_inf), ds_mul(v_inf, v_inf));
    let h_inf_vol = ds_add(ds_mul_f(q2_inf, 0.5), vec2<f32>((P.gamma / gm1) * P.p_inf, 0.0));
    let nu0 = nu_inf_val();

    let f0 = vec2<f32>(-vns_inf.x, -vns_inf.y);
    let f1 = ds_sub(ds_mul_f(sx, pg), ds_mul(u_inf, vns_inf));
    let f2 = ds_sub(ds_mul_f(sy, pg), ds_mul(v_inf, vns_inf));
    let f3 = ds_mul(vec2<f32>(-h_inf_vol.x, -h_inf_vol.y), vns_inf);
    let f4 = ds_mul_f(f0, nu0);
    return FluxDS(f0, f1, f2, f3, f4, a0 * length(s4.xy));
}

// Exact perturbation inviscid flux dF = (F(Q) - F(Q_inf)) . S accumulated in double-single
fn inviscid_flux(dqL: array<f32, 5>, dqR: array<f32, 5>, s4: vec4<f32>, cell_l: u32, cell_r: u32) -> FluxDS {
    let s = s4.xy;
    let len = length(s);
    if (len < 1e-20) {
        let z = vec2<f32>(0.0, 0.0);
        return FluxDS(z, z, z, z, z, 0.0);
    }
    let n = s / len;
    let gm1 = P.gamma - 1.0;
    let sx = vec2<f32>(s4.x, s4.z);
    let sy = vec2<f32>(s4.y, s4.w);
    let u_inf_ds = vec2<f32>(P.u_inf, P.u_inf_lo);
    let v_inf_ds = vec2<f32>(P.v_inf, P.v_inf_lo);
    let q2_inf_ds = ds_add(ds_mul(u_inf_ds, u_inf_ds), ds_mul(v_inf_ds, v_inf_ds));
    let p_inf_h = (P.gamma / gm1) * P.p_inf;
    let h_inf_vol = ds_add(ds_mul_f(q2_inf_ds, 0.5), vec2<f32>(p_inf_h, 0.0));
    let vns_inf = ds_add(ds_mul(u_inf_ds, sx), ds_mul(v_inf_ds, sy));

    let drL = dqL[0]; let duL = dqL[1]; let dvL = dqL[2]; let pgL = dqL[3];
    let drR = dqR[0]; let duR = dqR[1]; let dvR = dqR[2]; let pgR = dqR[3];
    let rL = 1.0 + drL; let uL = P.u_inf + duL; let vL = P.v_inf + dvL; let pL = P.p_inf + pgL;
    let rR = 1.0 + drR; let uR = P.u_inf + duR; let vR = P.v_inf + dvR; let pR = P.p_inf + pgR;

    let vnL = uL * n.x + vL * n.y;
    let vnR = uR * n.x + vR * n.y;
    let keL = 0.5 * (uL * uL + vL * vL);
    let keR = 0.5 * (uR * uR + vR * vR);
    let aL = sqrt(P.gamma * pL / rL);
    let aR = sqrt(P.gamma * pR / rR);
    let HL = (P.gamma / gm1) * (pL / rL) + keL;
    let HR = (P.gamma / gm1) * (pR / rR) + keR;

    // Cancellation-free kinetic/gauge energy perturbations: d_eg = pg/(gamma-1) + d_ke
    let q2_inf = ds_to_f32(q2_inf_ds);
    let dkeL = 0.5 * drL * q2_inf + rL * (P.u_inf * duL + P.v_inf * dvL + 0.5 * (duL * duL + dvL * dvL));
    let dkeR = 0.5 * drR * q2_inf + rR * (P.u_inf * duR + P.v_inf * dvR + 0.5 * (duR * duR + dvR * dvR));
    let degL = pgL / gm1 + dkeL;
    let degR = pgR / gm1 + dkeR;

    // Roe averages
    let srL = sqrt(rL);
    let srR = sqrt(rR);
    let inv_sr = 1.0 / (srL + srR);
    let rho = srL * srR;
    let u = (srL * uL + srR * uR) * inv_sr;
    let v = (srL * vL + srR * vR) * inv_sr;
    let H = (srL * HL + srR * HR) * inv_sr;
    let ke = 0.5 * (u * u + v * v);
    let a2 = max(gm1 * (H - ke), 1e-6);
    let a = sqrt(a2);
    let vn = u * n.x + v * n.y;
    let spec = (abs(vn) + a) * len;

    // Double-single central perturbation fluxes dF_L . S and dF_R . S (ZERO freestream cancellation!)
    let dvnsL = ds_add(ds_mul_f(sx, duL), ds_mul_f(sy, dvL));
    let dfL0 = ds_add(ds_mul_f(vns_inf, drL), ds_mul_f(dvnsL, rL));
    let dfL1 = ds_add(ds_add(ds_mul_f(dfL0, uL), ds_mul_f(vns_inf, duL)), ds_mul_f(sx, pgL));
    let dfL2 = ds_add(ds_add(ds_mul_f(dfL0, vL), ds_mul_f(vns_inf, dvL)), ds_mul_f(sy, pgL));
    let dhL_vol = degL + pgL;
    let dfL3 = ds_add(ds_mul(dvnsL, ds_add(h_inf_vol, vec2<f32>(dhL_vol, 0.0))), ds_mul_f(vns_inf, dhL_vol));

    let dvnsR = ds_add(ds_mul_f(sx, duR), ds_mul_f(sy, dvR));
    let dfR0 = ds_add(ds_mul_f(vns_inf, drR), ds_mul_f(dvnsR, rR));
    let dfR1 = ds_add(ds_add(ds_mul_f(dfR0, uR), ds_mul_f(vns_inf, duR)), ds_mul_f(sx, pgR));
    let dfR2 = ds_add(ds_add(ds_mul_f(dfR0, vR), ds_mul_f(vns_inf, dvR)), ds_mul_f(sy, pgR));
    let dhR_vol = degR + pgR;
    let dfR3 = ds_add(ds_mul(dvnsR, ds_add(h_inf_vol, vec2<f32>(dhR_vol, 0.0))), ds_mul_f(vns_inf, dhR_vol));

    var f0: vec2<f32>; var f1: vec2<f32>; var f2: vec2<f32>; var f3: vec2<f32>;
    if (P.flux_kind == 1u) {
        // HLLC perturbation flux (exact shock-capturing with double-single freestream subtraction)
        let sL = min(vnL - aL, vn - a);
        let sR = max(vnR + aR, vn + a);
        let mL = rL * (sL - vnL);
        let mR = rR * (sR - vnR);
        let sM = (pgR - pgL + mL * vnL - mR * vnR) / min(mL - mR, -1e-12);
        let egL = pgL / gm1 + rL * keL;
        let egR = pgR / gm1 + rR * keR;
        if (sL >= 0.0) {
            f0 = dfL0; f1 = dfL1; f2 = dfL2; f3 = dfL3;
        } else if (sR <= 0.0) {
            f0 = dfR0; f1 = dfR1; f2 = dfR2; f3 = dfR3;
        } else if (sM >= 0.0) {
            let w = min(sL - sM, -1e-12);
            let rs = rL * (sL - vnL) / w;
            let pgs = pgL + rL * (vnL - sL) * (vnL - sM);
            let egs = ((sL - vnL) * egL - pgL * vnL + pgs * sM + p_inf_h * (sM - vnL)) / w;
            f0 = ds_add(dfL0, vec2<f32>(sL * (rs - rL) * len, 0.0));
            f1 = ds_add(dfL1, vec2<f32>(sL * (rs * (uL + (sM - vnL) * n.x) - rL * uL) * len, 0.0));
            f2 = ds_add(dfL2, vec2<f32>(sL * (rs * (vL + (sM - vnL) * n.y) - rL * vL) * len, 0.0));
            f3 = ds_add(dfL3, vec2<f32>(sL * (egs - egL) * len, 0.0));
        } else {
            let w = max(sR - sM, 1e-12);
            let rs = rR * (sR - vnR) / w;
            let pgs = pgR + rR * (vnR - sR) * (vnR - sM);
            let egs = ((sR - vnR) * egR - pgR * vnR + pgs * sM + p_inf_h * (sM - vnR)) / w;
            f0 = ds_add(dfR0, vec2<f32>(sR * (rs - rR) * len, 0.0));
            f1 = ds_add(dfR1, vec2<f32>(sR * (rs * (uR + (sM - vnR) * n.x) - rR * uR) * len, 0.0));
            f2 = ds_add(dfR2, vec2<f32>(sR * (rs * (vR + (sM - vnR) * n.y) - rR * vR) * len, 0.0));
            f3 = ds_add(dfR3, vec2<f32>(sR * (egs - egR) * len, 0.0));
        }
    } else {
        // Roe with Rieper (2011) low-Mach fix + full consistent Roe energy dissipation diss3
        let d_rho = drR - drL;
        let d_p = pgR - pgL;
        let du = duR - duL;
        let dv = dvR - dvL;
        let d_vn = du * n.x + dv * n.y;
        let d_vtx = du - d_vn * n.x;
        let d_vty = dv - d_vn * n.y;

        // Pure Rieper (2011) low-Mach Roe fix (scales normal jump only -> fast far-wake convergence + low stagnation error)
        let m_loc = sqrt(2.0 * ke) / a;
        let z = min(1.0, max(m_loc, 0.01));
        let d_vn_eff = z * d_vn;

        let eps_e = 0.05 * a;
        var l_m = abs(vn - a);
        if (l_m < eps_e) { l_m = 0.5 * (l_m * l_m / eps_e + eps_e); }
        var l_p = abs(vn + a);
        if (l_p < eps_e) { l_p = 0.5 * (l_p * l_p / eps_e + eps_e); }
        let l_0 = abs(vn);

        let a_m = (d_p - rho * a * d_vn_eff) / (2.0 * a2);
        let a_0 = d_rho - d_p / a2;
        let a_p = (d_p + rho * a * d_vn_eff) / (2.0 * a2);

        let diss0 = (l_m * a_m + l_0 * a_0 + l_p * a_p) * len;
        let diss1 = (l_m * a_m * (u - a * n.x) + l_0 * (a_0 * u + rho * d_vtx) + l_p * a_p * (u + a * n.x)) * len;
        let diss2 = (l_m * a_m * (v - a * n.y) + l_0 * (a_0 * v + rho * d_vty) + l_p * a_p * (v + a * n.y)) * len;
        let diss3 = (l_m * a_m * (H - a * vn) + l_0 * (a_0 * ke + rho * (u * d_vtx + v * d_vty)) + l_p * a_p * (H + a * vn)) * len;

        f0 = ds_mul_f(ds_sub(ds_add(dfL0, dfR0), vec2<f32>(diss0, 0.0)), 0.5);
        f1 = ds_mul_f(ds_sub(ds_add(dfL1, dfR1), vec2<f32>(diss1, 0.0)), 0.5);
        f2 = ds_mul_f(ds_sub(ds_add(dfL2, dfR2), vec2<f32>(diss2, 0.0)), 0.5);
        f3 = ds_mul_f(ds_sub(ds_add(dfL3, dfR3), vec2<f32>(diss3, 0.0)), 0.5);
    }

    // SA-neg upwind perturbation convective flux:
    // F4 - F4_inf = (f0_tot * (nu_inf + dnu) - vns_inf * nu_inf) = f0 * nu_inf + f0_tot * dnu_upwind
    let nu0 = nu_inf_val();
    // SA uses first-order upwinding. Keep both words of the cell value and
    // mass flux through the product instead of rounding at each face.
    let f0_tot = ds_add(vns_inf, f0);
    let sa_upw = prim_nu[select(cell_r, cell_l, f0_tot.x >= 0.0)];
    let f4 = ds_add(ds_mul_f(f0, nu0), ds_mul(f0_tot, sa_upw));
    return FluxDS(f0, f1, f2, f3, f4, spec);
}

// Viscous flux across face between pL and pR (with thin-layer normal correction for stretched BL cells)
fn viscous_flux(pL: u32, pR: u32, s4: vec4<f32>, is_wall_L: bool, is_wall_R: bool) -> array<f32, 6> {
    if (P.viscous == 0u) {
        return array<f32, 6>(0.0, 0.0, 0.0, 0.0, 0.0, 0.0);
    }
    let s = s4.xy;
    let len = length(s);
    if (len < 1e-20) {
        return array<f32, 6>(0.0, 0.0, 0.0, 0.0, 0.0, 0.0);
    }
    let dqL = load_dprim(pL);
    let dqR = load_dprim(pR);
    let nu0 = nu_inf_val();

    let rho_f = max(1.0 + 0.5 * (dqL[0] + dqR[0]), 1e-4);
    let u_f = select(P.u_inf + 0.5 * (dqL[1] + dqR[1]), 0.0, is_wall_L || is_wall_R);
    let v_f = select(P.v_inf + 0.5 * (dqL[2] + dqR[2]), 0.0, is_wall_L || is_wall_R);
    let pg_f = 0.5 * (dqL[3] + dqR[3]);
    let nu_f = select(nu0 + 0.5 * (dqL[4] + dqR[4]), 0.0, is_wall_L || is_wall_R);

    let mu_l = suth_mu(rho_f, pg_f);
    let mu_t = sa_mu_t(rho_f, nu_f, mu_l);
    let mu_eff = mu_l + mu_t;
    let gm1 = P.gamma - 1.0;
    let k_eff = (mu_l / P.prandtl + mu_t / P.prandtl_t) / gm1;

    let dx = geom[pR].xy - geom[pL].xy;
    let dlen2 = max(dot(dx, dx), 1e-24);
    let dlen = sqrt(dlen2);
    let e_vec = dx / dlen;

    var gu = 0.5 * (grad[pL * 5u + 1u] + grad[pR * 5u + 1u]);
    var gv = 0.5 * (grad[pL * 5u + 2u] + grad[pR * 5u + 2u]);
    var gnu = 0.5 * (grad[pL * 5u + 4u] + grad[pR * 5u + 4u]);
    if (is_wall_L) {
        gu = grad[pR * 5u + 1u]; gv = grad[pR * 5u + 2u]; gnu = grad[pR * 5u + 4u];
    } else if (is_wall_R) {
        gu = grad[pL * 5u + 1u]; gv = grad[pL * 5u + 2u]; gnu = grad[pL * 5u + 4u];
    }

    // Exact directional derivative jump: 48-bit ds_sub for nu_hat eliminates 1e-4 wake diffusion quantization floor!
    let dnu_rl = ds_to_f32(ds_sub(prim_nu[pR], prim_nu[pL]));
    gu = gu + ((dqR[1] - dqL[1]) / dlen - dot(gu, e_vec)) * e_vec;
    gv = gv + ((dqR[2] - dqL[2]) / dlen - dot(gv, e_vec)) * e_vec;
    gnu = gnu + (dnu_rl / dlen - dot(gnu, e_vec)) * e_vec;

    // Cancellation-free temperature difference: dT = T_R - T_L = (gamma*p_R/rho_R - 1) - (gamma*p_L/rho_L - 1)
    let rL = max(1.0 + dqL[0], 1e-4);
    let rR = max(1.0 + dqR[0], 1e-4);
    let dtL = (P.gamma * dqL[3] - dqL[0]) / rL;
    let dtR = (P.gamma * dqR[3] - dqR[0]) / rR;
    var gt = ((dtR - dtL) / dlen) * e_vec;
    if (is_wall_L || is_wall_R) {
        gt = vec2<f32>(0.0, 0.0); // adiabatic wall
    }

    let div_v = gu.x + gv.y;
    let txx = mu_eff * (2.0 * gu.x - (2.0 / 3.0) * div_v);
    let tyy = mu_eff * (2.0 * gv.y - (2.0 / 3.0) * div_v);
    let txy = mu_eff * (gu.y + gv.x);

    let fv1 = txx * s.x + txy * s.y;
    let fv2 = txy * s.x + tyy * s.y;
    let fv3 = u_f * fv1 + v_f * fv2 + k_eff * dot(gt, s);

    var fv4 = 0.0;
    var sa_diff = 0.0;
    if (P.viscous == 2u) {
        let fn_v = sa_fn(nu_f, rho_f, mu_l);
        let diff_c = max((mu_l + rho_f * nu_f * P.mu_inf * fn_v) / (2.0 / 3.0), 0.1 * mu_l);
        fv4 = diff_c * dot(gnu, s);
        sa_diff = diff_c * (len * len) / (rho_f * max(dot(s, dx), 1e-20));
    }

    let v_spec = max(4.0 / 3.0 * mu_eff, P.gamma * k_eff) * (len * len) / (rho_f * max(abs(dot(s, dx)), 1e-20));
    return array<f32, 6>(fv1, fv2, fv3, fv4, v_spec, sa_diff);
}

// Pass 3: Compute cell residuals R = sum(dF_inv - F_visc) - Source_SA in double-single + spectral radii
@compute @workgroup_size(16, 16)
fn pass_residual(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    let j = gid.y;
    if (i >= P.ni || j >= P.nj) { return; }
    let ip = i + 2u;
    let jp = j + 2u;
    let p = pidx(ip, jp);
    let c = cidx(i, j);

    let is_bdy_l = (i == 0u && P.bc_left != 3u);
    let is_bdy_r = (i == P.ni - 1u && P.bc_right != 3u);
    let is_solid_b = (j == 0u && (P.bc_bottom == 1u || P.bc_bottom == 2u || P.bc_bottom == 7u || (P.bc_bottom == 4u && i >= P.i_wall_start && i < P.i_wall_end)));
    let is_wall_b = (j == 0u && P.viscous > 0u && P.wall_slip == 0u && (P.bc_bottom == 1u || (P.bc_bottom == 4u && i >= P.i_wall_start && i < P.i_wall_end)));
    let is_bdy_b = (j == 0u && !(P.bc_bottom == 4u && (i < P.i_wall_start || i >= P.i_wall_end)));
    let is_solid_t = (j == P.nj - 1u && (P.bc_top == 1u || P.bc_top == 2u || P.bc_top == 7u));
    let is_wall_t = (j == P.nj - 1u && P.viscous > 0u && P.wall_slip == 0u && P.bc_top == 1u);
    let is_bdy_t = (j == P.nj - 1u);

    let pL = pidx(ip - 1u, jp);
    let pR = pidx(ip + 1u, jp);
    let pB = pidx(ip, jp - 1u);
    let pT = pidx(ip, jp + 1u);

    let si_l = s_i[i * P.nj + j];
    let si_r = s_i[(i + 1u) * P.nj + j];
    let sj_b = s_j[i * (P.nj + 1u) + j];
    let sj_t = s_j[i * (P.nj + 1u) + j + 1u];

    let q_il = recon(pL, p, is_bdy_l, false);
    let q_ir = recon(p, pR, false, is_bdy_r);
    let fl = inviscid_flux(q_il[0], q_il[1], si_l, pL, p);
    let fr = inviscid_flux(q_ir[0], q_ir[1], si_r, p, pR);

    var fb: FluxDS;
    if (is_solid_b) {
        let dq0 = load_dprim(p);
        let a0 = sqrt(P.gamma * max(P.p_inf + dq0[3], 0.05 * P.p_inf) / max(1.0 + dq0[0], 1e-4));
        fb = solid_wall_dflux(dq0[3], sj_b, a0);
    } else {
        let q_jb = recon(pB, p, is_bdy_b, false);
        fb = inviscid_flux(q_jb[0], q_jb[1], sj_b, pB, p);
    }

    var ft: FluxDS;
    if (is_solid_t) {
        let dq0 = load_dprim(p);
        let a0 = sqrt(P.gamma * max(P.p_inf + dq0[3], 0.05 * P.p_inf) / max(1.0 + dq0[0], 1e-4));
        ft = solid_wall_dflux(dq0[3], sj_t, a0);
    } else {
        let q_jt = recon(p, pT, false, is_bdy_t);
        ft = inviscid_flux(q_jt[0], q_jt[1], sj_t, p, pT);
    }

    let vl = viscous_flux(pL, p, si_l, false, false);
    let vr = viscous_flux(p, pR, si_r, false, false);
    let vb = viscous_flux(pB, p, sj_b, is_wall_b, false);
    let vt = viscous_flux(p, pT, sj_t, false, is_wall_t);

    // Double-single residual summation eliminates catastrophic cancellation across opposing faces
    var r0 = ds_to_f32(ds_add(ds_sub(fr.f0, fl.f0), ds_sub(ft.f0, fb.f0)));
    var r1 = ds_to_f32(ds_sub(ds_add(ds_sub(fr.f1, fl.f1), ds_sub(ft.f1, fb.f1)), vec2<f32>((vr[0] - vl[0]) + (vt[0] - vb[0]), 0.0)));
    var r2 = ds_to_f32(ds_sub(ds_add(ds_sub(fr.f2, fl.f2), ds_sub(ft.f2, fb.f2)), vec2<f32>((vr[1] - vl[1]) + (vt[1] - vb[1]), 0.0)));
    var r3 = ds_to_f32(ds_sub(ds_add(ds_sub(fr.f3, fl.f3), ds_sub(ft.f3, fb.f3)), vec2<f32>((vr[2] - vl[2]) + (vt[2] - vb[2]), 0.0)));
    let v4_ds = ds_add(
        ds_sub(vec2<f32>(vr[3], 0.0), vec2<f32>(vl[3], 0.0)),
        ds_sub(vec2<f32>(vt[3], 0.0), vec2<f32>(vb[3], 0.0)),
    );
    var r4 = ds_to_f32(ds_sub(ds_add(ds_sub(fr.f4, fl.f4), ds_sub(ft.f4, fb.f4)), v4_ds));

    let area = max(geom[p].z, 1e-20);
    if (P.axisym == 1u) {
        let r_cyl = max(geom[p].y, 1e-6);
        let dq = load_dprim(p);
        let rho = max(1.0 + dq[0], 1e-4);
        let vx = P.u_inf + dq[1];
        let vy = P.v_inf + dq[2];
        let vr_r = vy / r_cyl;
        let gm1_a = P.gamma - 1.0;
        let eg = dq[3] / gm1_a + 0.5 * rho * (vx * vx + vy * vy);
        let h_tot = eg + dq[3] + (P.gamma / gm1_a) * P.p_inf;
        r0 += rho * vr_r * area;
        r1 += rho * vx * vr_r * area;
        r2 += rho * vy * vr_r * area;
        r3 += h_tot * vr_r * area;
    }

    // SA-neg turbulence source terms (production - destruction + cb2/sigma * |grad nu~|^2)
    var sa_d_diag = 0.0;
    var sa_p_diag = 0.0;
    if (P.viscous == 2u) {
        let dq = load_dprim(p);
        let rho = max(1.0 + dq[0], 1e-4);
        let nu_h = nu_inf_val() + dq[4];
        let nu_t = nu_h * P.mu_inf;
        let mu_l = suth_mu(rho, dq[3]);
        let nu_l = mu_l / rho;
        let d_wall = max(geom[p].w, 1e-7);

        let gu = grad[p * 5u + 1u];
        let gv = grad[p * 5u + 2u];
        let gnu = grad[p * 5u + 4u];
        let omega = abs(gv.x - gu.y);

        let cb1 = 0.1355;
        let sigma = 2.0 / 3.0;
        let cb2 = 0.622;
        let kappa = 0.41;
        let cw1 = cb1 / (kappa * kappa) + (1.0 + cb2) / sigma;
        let cw2 = 0.3;
        let cw3_6 = 64.0;

        var prod = 0.0;
        var dest = 0.0;
        if (nu_h >= 0.0) {
            let chi = nu_t / max(nu_l, 1e-12);
            let fv1 = sa_fv1(chi);
            let fv2 = 1.0 - chi / (1.0 + chi * fv1);
            let k2d2 = (kappa * d_wall) * (kappa * d_wall);
            let s_bar = nu_t * fv2 / k2d2;
            var s_t = omega + s_bar;
            if (s_bar < -0.7 * omega) {
                s_t = omega + omega * (0.49 * omega + 0.9 * s_bar) / max(-0.5 * omega - s_bar, 1e-12);
            }
            s_t = max(s_t, 1e-10);
            let r_val = min(nu_t / (s_t * k2d2), 10.0);
            let g_val = r_val + cw2 * (pow(r_val, 6.0) - r_val);
            let fw = g_val * pow((1.0 + cw3_6) / (pow(g_val, 6.0) + cw3_6), 1.0 / 6.0);
            prod = cb1 * s_t * nu_h;
            dest = cw1 * fw * nu_t * nu_h / (d_wall * d_wall);
            sa_d_diag = 2.0 * cw1 * fw * abs(nu_t) / (d_wall * d_wall) * area;
            sa_p_diag = cb1 * s_t * area;
        } else {
            prod = cb1 * omega * nu_h;
            dest = -cw1 * nu_t * nu_h / (d_wall * d_wall);
            sa_d_diag = cw1 * abs(nu_t) / (d_wall * d_wall) * area;
            sa_p_diag = cb1 * omega * area;
        }
        let cross = (cb2 / sigma) * rho * P.mu_inf * dot(gnu, gnu);
        r4 -= (rho * (prod - dest) + cross) * area;
        // Nonlinear diffusion + cross-diffusion advection wave speed stabilizes implicit SA in sharp wakes
        let si_mid = 0.5 * (si_l.xy + si_r.xy);
        let sj_mid = 0.5 * (sj_b.xy + sj_t.xy);
        sa_d_diag += ((1.0 + 2.0 * cb2) / sigma) * P.mu_inf * (abs(dot(gnu, si_mid)) + abs(dot(gnu, sj_mid)));
    }

    let b = c * 5u;
    res[b] = r0;
    res[b + 1u] = r1;
    res[b + 2u] = r2;
    res[b + 3u] = r3;
    res[b + 4u] = r4;

    let lam_i = 0.5 * (fl.spec + fr.spec) + (vl[4] + vr[4]);
    let lam_j = 0.5 * (fb.spec + ft.spec) + (vb[4] + vt[4]);
    let wall_sa_b = select(0.0, 2.0 * vb[5], is_wall_b);
    let wall_sa_t = select(0.0, 2.0 * vt[5], is_wall_t);
    // Store exact bottom-face SA diffusion vb[5] in z (zero double-averaging mismatch on stretched wake grids!)
    diag[c] = vec4<f32>(lam_i, lam_j, vb[5], sa_d_diag + 0.5 * sa_p_diag + wall_sa_b + wall_sa_t + vl[5] + vr[5]);
}

// Pass 4: Fast Single-Pass Wake-Coupled Symmetric j-Line IRS (Flow) + Segregated Implicit j-Line Diffusion (SA) + Double-Single RK4!
@compute @workgroup_size(64)
fn pass_line_implicit(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    if (i >= P.ni) { return; }
    let nj = P.nj;
    let coupled_wake = (P.bc_bottom == 4u && 2u * nj <= 256u);
    let is_wake_lo = (P.bc_bottom == 4u && i < P.i_wall_start);
    let is_wake_hi = (P.bc_bottom == 4u && i >= P.i_wall_end);
    if (coupled_wake && is_wake_hi) { return; }

    let do_coupled = (coupled_wake && is_wake_lo);
    let i_hi = P.ni - 1u - i;
    let n_line = select(nj, 2u * nj, do_coupled);
    let cfl_i = min(max(P.cfl, 0.05), 0.85);
    let cfl_j = select(min(max(P.cfl * 2.5, 0.05), 2.5), min(max(P.cfl, 0.05), 0.85), (!coupled_wake && (is_wake_lo || is_wake_hi)));
    let cfl_sa = min(max(P.cfl * 1.8, 0.05), 2.0);

    var eps_arr: array<f32, 256>;
    var inv_dt_arr: array<f32, 256>;
    var inv_dt_sa_arr: array<f32, 256>;
    var sa_diff_arr: array<f32, 256>;
    var sa_ext_arr: array<f32, 256>;
    var sa_mkm_arr: array<f32, 256>;
    var sa_mkp_arr: array<f32, 256>;
    var cp_f: array<f32, 256>;
    var cp_s: array<f32, 256>;
    var d0: array<f32, 256>;
    var d1: array<f32, 256>;
    var d2: array<f32, 256>;
    var d3: array<f32, 256>;
    var d4: array<f32, 256>;

    for (var k: u32 = 0u; k < n_line; k = k + 1u) {
        let ci = select(i, select(i, i_hi, k >= nj), do_coupled);
        let cj = select(k, select(nj - 1u - k, k - nj, k >= nj), do_coupled);
        let dg = diag[cidx(ci, cj)];
        let lam_i = dg.x;
        let lam_j = dg.y;
        let inv_dt = lam_i / cfl_i + lam_j / cfl_j;
        let cfl_j_eff = lam_j / max(inv_dt, 1e-20);
        let ratio = cfl_j_eff / 0.80;
        eps_arr[k] = 0.35 * max(ratio * ratio - 1.0, 0.0);
        inv_dt_arr[k] = inv_dt;

        // Implicit j-line SA convection + diffusion unlocks true O(1) streamwise CFL_i across high-AR 50c wakes!
        let p_c = pidx(ci + 2u, cj + 2u);
        let dq = prim[p_c];
        let ux = P.u_inf + dq.y;
        let uy = P.v_inf + dq.z;
        let si_c = 0.5 * (s_i[ci * nj + cj].xy + s_i[(ci + 1u) * nj + cj].xy);
        let sj_b_v = s_j[ci * (nj + 1u) + cj].xy;
        let sj_t_v = s_j[ci * (nj + 1u) + cj + 1u].xy;
        let conv_sa_i = abs(ux * si_c.x + uy * si_c.y);
        inv_dt_sa_arr[k] = max(conv_sa_i / cfl_sa, 1e-6 * inv_dt);
        // Outward volumetric flux (u . s_out) toward k-1 and k+1 along the line
        let s_out_km = select(-sj_b_v, sj_t_v, do_coupled && k < nj);
        let s_out_kp = select(sj_t_v, -sj_b_v, do_coupled && k < nj);
        sa_mkm_arr[k] = ux * s_out_km.x + uy * s_out_km.y;
        sa_mkp_arr[k] = ux * s_out_kp.x + uy * s_out_kp.y;
        sa_diff_arr[k] = dg.z;
        sa_ext_arr[k] = dg.w;
    }

    let a_rk = P.rk_alpha;
    for (var k: u32 = 0u; k < n_line; k = k + 1u) {
        let ci = select(i, select(i, i_hi, k >= nj), do_coupled);
        let cj = select(k, select(nj - 1u - k, k - nj, k >= nj), do_coupled);
        let b = cidx(ci, cj) * 5u;

        let e_b = select(0.5 * (eps_arr[k - 1u] + eps_arr[k]), 0.0, k == 0u);
        let e_t = select(0.5 * (eps_arr[k] + eps_arr[k + 1u]), 0.0, k == n_line - 1u);
        let dia_f = 1.0 + e_b + e_t;

        let dt_f = a_rk / max(inv_dt_arr[k], 1e-20);
        let r0 = -dt_f * res[b];
        let r1 = -dt_f * res[b + 1u];
        let r2 = -dt_f * res[b + 2u];
        let r3 = -dt_f * res[b + 3u];

        // Exact M-matrix implicit j-line SA diffusion + upwind convection
        var sd_b_raw = 0.0;
        var sd_t_raw = 0.0;
        if (k > 0u) {
            if (do_coupled) {
                sd_b_raw = select(sa_diff_arr[k - 1u], sa_diff_arr[k], k > nj);
            } else {
                sd_b_raw = sa_diff_arr[k];
            }
        }
        if (k + 1u < n_line) {
            if (do_coupled) {
                sd_t_raw = select(sa_diff_arr[k], sa_diff_arr[k + 1u], k >= nj);
            } else {
                sd_t_raw = sa_diff_arr[k + 1u];
            }
        }
        let m_km = sa_mkm_arr[k];
        let m_kp = sa_mkp_arr[k];
        let c_in_b = select(0.0, max(-m_km, 0.0), k > 0u);
        let c_in_t = select(0.0, max(-m_kp, 0.0), k + 1u < n_line);
        let c_out_j = max(max(m_km, 0.0) + max(m_kp, 0.0), c_in_b + c_in_t);
        let sd_b = sd_b_raw + c_in_b;
        let sd_t = sd_t_raw + c_in_t;
        let dia_s = inv_dt_sa_arr[k] + sd_b_raw + sd_t_raw + c_out_j + sa_ext_arr[k];
        let r4 = -a_rk * res[b + 4u];

        if (k == 0u) {
            let inv_df = 1.0 / max(dia_f, 1e-20);
            cp_f[0] = -e_t * inv_df;
            d0[0] = r0 * inv_df;
            d1[0] = r1 * inv_df;
            d2[0] = r2 * inv_df;
            d3[0] = r3 * inv_df;

            let inv_ds = 1.0 / max(dia_s, 1e-20);
            cp_s[0] = -sd_t * inv_ds;
            d4[0] = r4 * inv_ds;
        } else {
            let mf = 1.0 / max(dia_f + e_b * cp_f[k - 1u], 1e-20);
            cp_f[k] = -e_t * mf;
            d0[k] = (r0 + e_b * d0[k - 1u]) * mf;
            d1[k] = (r1 + e_b * d1[k - 1u]) * mf;
            d2[k] = (r2 + e_b * d2[k - 1u]) * mf;
            d3[k] = (r3 + e_b * d3[k - 1u]) * mf;

            let ms = 1.0 / max(dia_s + sd_b * cp_s[k - 1u], 1e-20);
            cp_s[k] = -sd_t * ms;
            d4[k] = (r4 + sd_b * d4[k - 1u]) * ms;
        }
    }

    var x0 = 0.0; var x1 = 0.0; var x2 = 0.0; var x3 = 0.0; var x4 = 0.0;
    var col_res2_lo = 0.0;
    var col_res2_hi = 0.0;
    var eq_lo = array<f32, 5>();
    var eq_hi = array<f32, 5>();
    var clip_lo = 0.0;
    var clip_hi = 0.0;

    for (var kk: u32 = 0u; kk < n_line; kk = kk + 1u) {
        let k = n_line - 1u - kk;
        if (kk == 0u) {
            x0 = d0[k]; x1 = d1[k]; x2 = d2[k]; x3 = d3[k]; x4 = d4[k];
        } else {
            x0 = d0[k] - cp_f[k] * x0;
            x1 = d1[k] - cp_f[k] * x1;
            x2 = d2[k] - cp_f[k] * x2;
            x3 = d3[k] - cp_f[k] * x3;
            x4 = d4[k] - cp_s[k] * x4;
        }

        let in_hi = (do_coupled && k >= nj);
        let ci = select(i, i_hi, in_hi);
        let cj = select(k, select(nj - 1u - k, k - nj, in_hi), do_coupled);
        let p = pidx(ci + 2u, cj + 2u);
        let c = cidx(ci, cj);

        let du_base = load_du0(p);
        let dq_old = dcons_to_dprim(du_base);
        let rho_old = max(1.0 + dq_old[0], 1e-4);
        let p_old = P.p_inf + dq_old[3];

        let du_cand = array<vec2<f32>, 5>(
            ds_add(du_base[0], vec2<f32>(x0, 0.0)),
            ds_add(du_base[1], vec2<f32>(x1, 0.0)),
            ds_add(du_base[2], vec2<f32>(x2, 0.0)),
            ds_add(du_base[3], vec2<f32>(x3, 0.0)),
            ds_add(du_base[4], vec2<f32>(x4, 0.0)),
        );
        let dq_cand = dcons_to_dprim(du_cand);
        let drho_rel = abs(x0) / rho_old;
        let dp_rel = abs(dq_cand[3] - dq_old[3]) / max(p_old, 1e-4);
        let max_rel = max(drho_rel, dp_rel);
        let w = select(1.0, min(1.0, P.relax_max / max(max_rel, 1e-12)), max_rel > P.relax_max);

        var du_new = array<vec2<f32>, 5>(
            ds_add(du_base[0], vec2<f32>(w * x0, 0.0)),
            ds_add(du_base[1], vec2<f32>(w * x1, 0.0)),
            ds_add(du_base[2], vec2<f32>(w * x2, 0.0)),
            ds_add(du_base[3], vec2<f32>(w * x3, 0.0)),
            select(vec2<f32>(0.0, 0.0), ds_add(du_base[4], vec2<f32>(w * x4, 0.0)), P.viscous == 2u),
        );
        var did_clip = false;
        if (ds_to_f32(du_new[0]) < -0.95) {
            du_new[0] = vec2<f32>(-0.95, 0.0);
            did_clip = true;
        }
        let dq_new = dcons_to_dprim(du_new);
        if (dq_new[3] < -0.90 * P.p_inf) {
            let rho_n = max(1.0 + dq_new[0], 0.05);
            let q2_inf = P.u_inf * P.u_inf + P.v_inf * P.v_inf;
            let dke_n = 0.5 * dq_new[0] * q2_inf + rho_n * (P.u_inf * dq_new[1] + P.v_inf * dq_new[2] + 0.5 * (dq_new[1] * dq_new[1] + dq_new[2] * dq_new[2]));
            let min_deg = (-0.90 * P.p_inf) / (P.gamma - 1.0) + dke_n;
            du_new[3] = vec2<f32>(min_deg, 0.0);
            did_clip = true;
        }
        store_du(p, du_new);

        let rb = c * 5u;
        let r2_cell = res[rb] * res[rb] + res[rb + 1u] * res[rb + 1u] + res[rb + 2u] * res[rb + 2u];
        if (in_hi) {
            col_res2_hi += r2_cell;
            if (did_clip) { clip_hi += 1.0; }
            for (var component = 0u; component < 5u; component++) {
                let imbalance = res[rb + component];
                eq_hi[component] += imbalance * imbalance;
            }
        } else {
            col_res2_lo += r2_cell;
            if (did_clip) { clip_lo += 1.0; }
            for (var component = 0u; component < 5u; component++) {
                let imbalance = res[rb + component];
                eq_lo[component] += imbalance * imbalance;
            }
        }
    }

    let ip = i + 2u;
    var fxp = 0.0; var fyp = 0.0; var fxv = 0.0; var fyv = 0.0; var mz = 0.0; var yp = 0.0;
    let is_wall = (P.bc_bottom == 1u || P.bc_bottom == 2u || (P.bc_bottom == 4u && i >= P.i_wall_start && i < P.i_wall_end));
    if (is_wall) {
        let p0 = pidx(ip, 2u);
        let dq0 = dcons_to_dprim(load_du(p0));
        let rho0 = max(1.0 + dq0[0], 1e-4);
        let vx0 = P.u_inf + dq0[1];
        let vy0 = P.v_inf + dq0[2];
        let sj0 = s_j[i * (P.nj + 1u) + 0u].xy;
        fxp = -dq0[3] * sj0.x;
        fyp = -dq0[3] * sj0.y;

        if (P.viscous > 0u && P.wall_slip == 0u) {
            let slen = max(length(sj0), 1e-20);
            let n_in = sj0 / slen;
            let d_n = max(geom[p0].w, 1e-7);
            let mu_w = suth_mu(rho0, dq0[3]);
            let vn = vx0 * n_in.x + vy0 * n_in.y;
            let utx = vx0 - vn * n_in.x;
            let uty = vy0 - vn * n_in.y;
            let taux = mu_w * utx / d_n;
            let tauy = mu_w * uty / d_n;
            fxv = taux * slen;
            fyv = tauy * slen;
            let tau_w = sqrt(taux * taux + tauy * tauy);
            let u_tau = sqrt(tau_w / rho0);
            yp = rho0 * u_tau * d_n / max(mu_w, 1e-12);
        }
        let xy = geom[p0].xy;
        mz = (xy.x - 0.25) * (fyp + fyv) - xy.y * (fxp + fxv);
    }

    let ob = i * 13u;
    line_out[ob + 0u] = fxp;
    line_out[ob + 1u] = fyp;
    line_out[ob + 2u] = fxv;
    line_out[ob + 3u] = fyv;
    line_out[ob + 4u] = mz;
    line_out[ob + 5u] = col_res2_lo;
    line_out[ob + 6u] = yp;
    for (var component = 0u; component < 5u; component++) {
        line_out[ob + 7u + component] = eq_lo[component];
    }
    line_out[ob + 12u] = clip_lo;

    if (do_coupled) {
        let ob_hi = i_hi * 13u;
        line_out[ob_hi + 0u] = 0.0;
        line_out[ob_hi + 1u] = 0.0;
        line_out[ob_hi + 2u] = 0.0;
        line_out[ob_hi + 3u] = 0.0;
        line_out[ob_hi + 4u] = 0.0;
        line_out[ob_hi + 5u] = col_res2_hi;
        line_out[ob_hi + 6u] = 0.0;
        for (var component = 0u; component < 5u; component++) {
            line_out[ob_hi + 7u + component] = eq_hi[component];
        }
        line_out[ob_hi + 12u] = clip_hi;
    }
}

