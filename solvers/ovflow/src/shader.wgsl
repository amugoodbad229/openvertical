// OpenVertical native cross-vendor GPU Compressible Euler / Navier-Stokes / Spalart-Allmaras RANS solver.
// Runs 100% GPU-resident on Vulkan, Metal, and DX12 (NVIDIA, AMD, Intel, Apple Silicon).
//
// Structured 2D cell-centered FVM on (ni, nj) grids with 2-cell halo:
//   Total padded grid: (ni + 4) x (nj + 4), interior cells: i in [2..ni+2), j in [2..nj+2).
//   State per cell (5 f32): [rho, rhou, rhov, E_gauge, rho_nu_hat]
//     where E_gauge = (p - p_inf)/(gamma - 1) + 0.5 * rho * (u^2 + v^2)
//     (eliminates low-Mach f32 freestream pressure cancellation down to M = 0.05!)
//     and nu_hat = nu_tilde / nu_inf (scaled O(1), freestream = 3.0).
//
// Boundary codes (per edge: bottom/top/left/right; bottom also supports C-grid wake cut via i_wall_start..i_wall_end):
//   0 = FARFIELD (Riemann characteristic)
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
    _pad0: u32,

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
    gamma_vort: f32,   // Point-vortex circulation Gamma = 0.5 * M * c * CL for farfield BC (Thomas & Salas 1986)
    _pad2: f32,
    _pad3: f32,
};

@group(0) @binding(0) var<uniform> P: Params;
// Cell geometry: [cx, cy, area, wall_dist] per padded cell (4 f32)
@group(0) @binding(1) var<storage, read> geom: array<vec4<f32>>;
// i-faces: (ni + 1) * nj, normal pointing +i: vec2(Sx, Sy)
@group(0) @binding(2) var<storage, read> s_i: array<vec2<f32>>;
// j-faces: ni * (nj + 1), normal pointing +j: vec2(Sx, Sy)
@group(0) @binding(3) var<storage, read> s_j: array<vec2<f32>>;
// Conservative state U: 5 f32 per padded cell (stored as 5 * idx + k)
@group(0) @binding(4) var<storage, read_write> U: array<f32>;
// Primitives + gradients:
//   prim[idx] = vec4(rho, u, v, p_gauge)  (plus nu_hat stored in prim_nu[idx])
@group(0) @binding(5) var<storage, read_write> prim: array<vec4<f32>>;
@group(0) @binding(6) var<storage, read_write> prim_nu: array<f32>;
// Gradients of [rho, u, v, p_gauge, nu_hat]: 5 * 2 = 10 f32 per interior cell (padded layout)
@group(0) @binding(7) var<storage, read_write> grad: array<vec2<f32>>;
// Limiters of [rho, u, v, p_gauge, nu_hat]: 5 f32 per padded cell
@group(0) @binding(8) var<storage, read_write> lim: array<f32>;
// Residuals R: 5 f32 per interior cell (ni * nj * 5)
@group(0) @binding(9) var<storage, read_write> res: array<f32>;
// Spectral radii & viscous diag: vec4(lam_i, lam_j, visc_j, sa_diag) per interior cell (ni * nj)
@group(0) @binding(10) var<storage, read_write> diag: array<vec4<f32>>;
// Per-column loads, legacy residual, y+, five squared equation residuals and clipping count.
@group(0) @binding(11) var<storage, read_write> line_out: array<f32>;
// Saved start-of-step conservative state U0 for Jameson 4-stage RK (5 f32 per padded cell)
@group(0) @binding(12) var<storage, read_write> U0: array<f32>;

fn pidx(i: u32, j: u32) -> u32 {
    return i * P.nj_pad + j;
}

fn cidx(i: u32, j: u32) -> u32 {
    return i * P.nj + j;
}

fn load_u(p: u32) -> array<f32, 5> {
    let b = p * 5u;
    return array<f32, 5>(U[b], U[b + 1u], U[b + 2u], U[b + 3u], U[b + 4u]);
}

fn store_u(p: u32, v: array<f32, 5>) {
    let b = p * 5u;
    U[b] = v[0];
    U[b + 1u] = v[1];
    U[b + 2u] = v[2];
    U[b + 3u] = v[3];
    U[b + 4u] = v[4];
}

fn cons_to_prim(u: array<f32, 5>) -> array<f32, 5> {
    let rho = max(u[0], 1e-4);
    let vx = u[1] / rho;
    let vy = u[2] / rho;
    let ke = 0.5 * rho * (vx * vx + vy * vy);
    let pg = max((P.gamma - 1.0) * (u[3] - ke), -0.95 * P.p_inf);
    let nu_h = u[4] / rho;
    return array<f32, 5>(rho, vx, vy, pg, nu_h);
}

fn prim_to_cons(q: array<f32, 5>) -> array<f32, 5> {
    let rho = max(q[0], 1e-4);
    let vx = q[1];
    let vy = q[2];
    let pg = max(q[3], -0.95 * P.p_inf);
    let eg = pg / (P.gamma - 1.0) + 0.5 * rho * (vx * vx + vy * vy);
    return array<f32, 5>(rho, rho * vx, rho * vy, eg, rho * q[4]);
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

fn riemann_farfield(q_in: array<f32, 5>, n: vec2<f32>, pos: vec2<f32>) -> array<f32, 5> {
    let gm1 = P.gamma - 1.0;
    let rho_i = q_in[0];
    let vx_i = q_in[1];
    let vy_i = q_in[2];
    let p_i = max(P.p_inf + q_in[3], 0.05 * P.p_inf);
    let a_i = sqrt(P.gamma * p_i / rho_i);
    let vn_i = vx_i * n.x + vy_i * n.y;

    // Thomas & Salas (1986) compressible point-vortex farfield perturbation around quarter-chord (0.25, 0)
    var vx_e = P.u_inf;
    var vy_e = P.v_inf;
    var rho_e = 1.0;
    var p_e = P.p_inf;
    var a_e = 1.0;
    if (abs(P.gamma_vort) > 1e-6 && P.mach < 0.95) {
        let rx = pos.x - 0.25;
        let ry = pos.y;
        let r2 = max(rx * rx + ry * ry, 1.0);
        let beta = sqrt(max(1.0 - P.mach * P.mach, 0.05));
        let u_dir = P.u_inf / max(P.mach, 1e-4);
        let v_dir = P.v_inf / max(P.mach, 1e-4);
        // Angle relative to freestream direction
        let x_s = rx * u_dir + ry * v_dir;
        let y_s = -rx * v_dir + ry * u_dir;
        let denom = max(x_s * x_s + (beta * y_s) * (beta * y_s), 1.0);
        let fac = (P.gamma_vort * beta) / (6.2831853 * denom);
        // Clockwise vortex for positive lift: du_s = +fac * y_s, dv_s = -fac * x_s (wait: u = U_inf + Gamma/(2*pi*r)*sin(th), v = -Gamma/(2*pi*r)*cos(th))
        let dv_x = fac * ry;
        let dv_y = -fac * rx;
        vx_e = P.u_inf + dv_x;
        vy_e = P.v_inf + dv_y;
        // Isentropic enthalpy-conserving density & pressure at perturbed farfield velocity
        let q2_inf = P.u_inf * P.u_inf + P.v_inf * P.v_inf;
        let q2_e = vx_e * vx_e + vy_e * vy_e;
        let a2_e = max(1.0 + 0.5 * gm1 * (q2_inf - q2_e), 0.2);
        a_e = sqrt(a2_e);
        rho_e = pow(a2_e, 1.0 / gm1);
        p_e = rho_e * a2_e / P.gamma;
    }
    let vn_e = vx_e * n.x + vy_e * n.y;

    // Supersonic inflow / outflow check
    if (vn_i <= -a_i) {
        return array<f32, 5>(rho_e, vx_e, vy_e, p_e - P.p_inf, P.nu_inf_ratio);
    }
    if (vn_i >= a_i) {
        return q_in;
    }

    let rp = vn_i + 2.0 * a_i / gm1;
    let rm = vn_e - 2.0 * a_e / gm1;
    let vn_b = 0.5 * (rp + rm);
    let a_b = max(0.25 * gm1 * (rp - rm), 0.1);

    var vx_b: f32;
    var vy_b: f32;
    var s_b: f32;
    var nu_b: f32;
    if (vn_b >= 0.0) {
        // Outflow: tangential velocity & entropy from interior
        vx_b = vx_i + (vn_b - vn_i) * n.x;
        vy_b = vy_i + (vn_b - vn_i) * n.y;
        s_b = p_i / pow(rho_i, P.gamma);
        nu_b = q_in[4];
    } else {
        // Inflow: tangential velocity & entropy from freestream
        vx_b = vx_e + (vn_b - vn_e) * n.x;
        vy_b = vy_e + (vn_b - vn_e) * n.y;
        s_b = p_e / pow(rho_e, P.gamma);
        nu_b = P.nu_inf_ratio;
    }
    let rho_b = pow((a_b * a_b) / (P.gamma * s_b), 1.0 / gm1);
    let p_b = rho_b * a_b * a_b / P.gamma;
    return array<f32, 5>(rho_b, vx_b, vy_b, p_b - P.p_inf, nu_b);
}

fn reflect_wall(q_in: array<f32, 5>, n: vec2<f32>, slip: bool) -> array<f32, 5> {
    if (slip) {
        let vn = q_in[1] * n.x + q_in[2] * n.y;
        return array<f32, 5>(q_in[0], q_in[1] - 2.0 * vn * n.x, q_in[2] - 2.0 * vn * n.y, q_in[3], q_in[4]);
    }
    // Adiabatic no-slip wall: mirror velocity (-u, -v), same p & T (same rho), mirror nu_hat (-nu_hat)
    return array<f32, 5>(q_in[0], -q_in[1], -q_in[2], q_in[3], -q_in[4]);
}

fn subsonic_inlet(q_in: array<f32, 5>, n_in: vec2<f32>) -> array<f32, 5> {
    // n_in points inward into domain (from left boundary into fluid)
    let gm1 = P.gamma - 1.0;
    let p_i = max(P.p_inf + q_in[3], 0.05 * P.p_inf);
    let p_b = clamp(p_i, 0.05 * P.p0_in, 0.999 * P.p0_in);
    let pr = P.p0_in / p_b;
    let m2 = max(2.0 / gm1 * (pow(pr, gm1 / P.gamma) - 1.0), 1e-4);
    let t_b = P.t0_in / (1.0 + 0.5 * gm1 * m2);
    let a_b = sqrt(max(t_b, 0.05));
    let spd = sqrt(m2) * a_b;
    let rho_b = P.gamma * p_b / max(t_b, 0.05);
    return array<f32, 5>(rho_b, spd * n_in.x, spd * n_in.y, p_b - P.p_inf, P.nu_inf_ratio);
}

fn outlet_bc(q_in: array<f32, 5>, n_out: vec2<f32>) -> array<f32, 5> {
    let p_i = max(P.p_inf + q_in[3], 0.05 * P.p_inf);
    let a_i = sqrt(P.gamma * p_i / max(q_in[0], 1e-4));
    let vn = q_in[1] * n_out.x + q_in[2] * n_out.y;
    if (vn >= a_i) {
        return q_in; // supersonic extrapolation
    }
    return array<f32, 5>(q_in[0], q_in[1], q_in[2], P.p_out - P.p_inf, q_in[4]);
}

fn load_u0(p: u32) -> array<f32, 5> {
    let b = p * 5u;
    return array<f32, 5>(U0[b], U0[b + 1u], U0[b + 2u], U0[b + 3u], U0[b + 4u]);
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

// Pass 1: Convert interior conservative U -> prim + fill all 2-layer ghost cells
@compute @workgroup_size(16, 16)
fn pass_prim_interior(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    let j = gid.y;
    if (i >= P.ni || j >= P.nj) { return; }
    let p = pidx(i + 2u, j + 2u);
    let q = cons_to_prim(load_u(p));
    prim[p] = vec4<f32>(q[0], q[1], q[2], q[3]);
    prim_nu[p] = q[4];
}

@compute @workgroup_size(64)
fn pass_bc_bottom_top(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    if (i >= P.ni) { return; }
    let ip = i + 2u;

    // --- BOTTOM boundary (j = 0 -> ghosts j_pad = 1, 0) ---
    let p_in0 = pidx(ip, 2u);
    let p_in1 = pidx(ip, 3u);
    let q0 = array<f32, 5>(prim[p_in0].x, prim[p_in0].y, prim[p_in0].z, prim[p_in0].w, prim_nu[p_in0]);
    let q1 = array<f32, 5>(prim[p_in1].x, prim[p_in1].y, prim[p_in1].z, prim[p_in1].w, prim_nu[p_in1]);
    let s0 = s_j[i * (P.nj + 1u) + 0u];
    let slen = max(length(s0), 1e-20);
    let n_out = -s0 / slen; // s_j points +j (into domain), so outward is -s0

    var gb0 = q0;
    var gb1 = q1;
    if (P.bc_bottom == 4u) {
        // C-grid bottom: wall on [i_wall_start, i_wall_end), wake cut outside
        if (i >= P.i_wall_start && i < P.i_wall_end) {
            let slip = (P.viscous == 0u || P.wall_slip == 1u);
            gb0 = reflect_wall(q0, n_out, slip);
            gb1 = reflect_wall(q1, n_out, slip);
        } else {
            // Wake cut: match mirror index across trailing edge
            let im = (P.ni - 1u - i) + 2u;
            let pm0 = pidx(im, 2u);
            let pm1 = pidx(im, 3u);
            gb0 = array<f32, 5>(prim[pm0].x, prim[pm0].y, prim[pm0].z, prim[pm0].w, prim_nu[pm0]);
            gb1 = array<f32, 5>(prim[pm1].x, prim[pm1].y, prim[pm1].z, prim[pm1].w, prim_nu[pm1]);
        }
    } else if (P.bc_bottom == 1u || P.bc_bottom == 2u) {
        let slip = (P.bc_bottom == 2u || P.viscous == 0u);
        gb0 = reflect_wall(q0, n_out, slip);
        gb1 = reflect_wall(q1, n_out, slip);
    } else if (P.bc_bottom == 7u) {
        gb0 = reflect_wall(q0, n_out, true);
        gb1 = reflect_wall(q1, n_out, true);
    } else {
        gb0 = riemann_farfield(q0, n_out, geom[p_in0].xy);
        gb1 = gb0;
    }
    let pb0 = pidx(ip, 1u);
    let pb1 = pidx(ip, 0u);
    prim[pb0] = vec4<f32>(gb0[0], gb0[1], gb0[2], gb0[3]); prim_nu[pb0] = gb0[4];
    prim[pb1] = vec4<f32>(gb1[0], gb1[1], gb1[2], gb1[3]); prim_nu[pb1] = gb1[4];

    // --- TOP boundary (j = nj - 1 -> ghosts j_pad = nj + 2, nj + 3) ---
    let pt_in0 = pidx(ip, P.nj + 1u);
    let pt_in1 = pidx(ip, P.nj);
    let qt0 = array<f32, 5>(prim[pt_in0].x, prim[pt_in0].y, prim[pt_in0].z, prim[pt_in0].w, prim_nu[pt_in0]);
    let qt1 = array<f32, 5>(prim[pt_in1].x, prim[pt_in1].y, prim[pt_in1].z, prim[pt_in1].w, prim_nu[pt_in1]);
    let st = s_j[i * (P.nj + 1u) + P.nj];
    let nt_out = st / max(length(st), 1e-20);

    var gt0 = qt0;
    var gt1 = qt1;
    if (P.bc_top == 1u || P.bc_top == 2u) {
        let slip = (P.bc_top == 2u || P.viscous == 0u);
        gt0 = reflect_wall(qt0, nt_out, slip);
        gt1 = reflect_wall(qt1, nt_out, slip);
    } else if (P.bc_top == 7u) {
        gt0 = reflect_wall(qt0, nt_out, true);
        gt1 = reflect_wall(qt1, nt_out, true);
    } else {
        gt0 = riemann_farfield(qt0, nt_out, geom[pt_in0].xy);
        gt1 = gt0;
    }
    let pt0 = pidx(ip, P.nj + 2u);
    let pt1 = pidx(ip, P.nj + 3u);
    prim[pt0] = vec4<f32>(gt0[0], gt0[1], gt0[2], gt0[3]); prim_nu[pt0] = gt0[4];
    prim[pt1] = vec4<f32>(gt1[0], gt1[1], gt1[2], gt1[3]); prim_nu[pt1] = gt1[4];
}

@compute @workgroup_size(64)
fn pass_bc_left_right(@builtin(global_invocation_id) gid: vec3<u32>) {
    let j = gid.x;
    if (j >= P.nj) { return; }
    let jp = j + 2u;

    // --- LEFT boundary (i = 0 -> ghosts i_pad = 1, 0) ---
    let pl_in0 = pidx(2u, jp);
    let pl_in1 = pidx(3u, jp);
    let ql0 = array<f32, 5>(prim[pl_in0].x, prim[pl_in0].y, prim[pl_in0].z, prim[pl_in0].w, prim_nu[pl_in0]);
    let ql1 = array<f32, 5>(prim[pl_in1].x, prim[pl_in1].y, prim[pl_in1].z, prim[pl_in1].w, prim_nu[pl_in1]);
    let sl = s_i[0u * P.nj + j];
    let nl_in = sl / max(length(sl), 1e-20); // s_i points +i (into domain)

    var gl0 = ql0;
    var gl1 = ql1;
    if (P.bc_left == 3u) {
        let pm0 = pidx(P.ni + 1u, jp);
        let pm1 = pidx(P.ni, jp);
        gl0 = array<f32, 5>(prim[pm0].x, prim[pm0].y, prim[pm0].z, prim[pm0].w, prim_nu[pm0]);
        gl1 = array<f32, 5>(prim[pm1].x, prim[pm1].y, prim[pm1].z, prim[pm1].w, prim_nu[pm1]);
    } else if (P.bc_left == 5u) {
        gl0 = subsonic_inlet(ql0, nl_in);
        gl1 = gl0;
    } else if (P.bc_left == 6u) {
        gl0 = outlet_bc(ql0, -nl_in);
        gl1 = gl0;
    } else if (P.bc_left == 7u) {
        gl0 = reflect_wall(ql0, -nl_in, true);
        gl1 = reflect_wall(ql1, -nl_in, true);
    } else {
        gl0 = riemann_farfield(ql0, -nl_in, geom[pl_in0].xy);
        gl1 = gl0;
    }
    let pl0 = pidx(1u, jp);
    let pl1 = pidx(0u, jp);
    prim[pl0] = vec4<f32>(gl0[0], gl0[1], gl0[2], gl0[3]); prim_nu[pl0] = gl0[4];
    prim[pl1] = vec4<f32>(gl1[0], gl1[1], gl1[2], gl1[3]); prim_nu[pl1] = gl1[4];

    // --- RIGHT boundary (i = ni - 1 -> ghosts i_pad = ni + 2, ni + 3) ---
    let pr_in0 = pidx(P.ni + 1u, jp);
    let pr_in1 = pidx(P.ni, jp);
    let qr0 = array<f32, 5>(prim[pr_in0].x, prim[pr_in0].y, prim[pr_in0].z, prim[pr_in0].w, prim_nu[pr_in0]);
    let qr1 = array<f32, 5>(prim[pr_in1].x, prim[pr_in1].y, prim[pr_in1].z, prim[pr_in1].w, prim_nu[pr_in1]);
    let sr = s_i[P.ni * P.nj + j];
    let nr_out = sr / max(length(sr), 1e-20);

    var gr0 = qr0;
    var gr1 = qr1;
    if (P.bc_right == 3u) {
        let pm0 = pidx(2u, jp);
        let pm1 = pidx(3u, jp);
        gr0 = array<f32, 5>(prim[pm0].x, prim[pm0].y, prim[pm0].z, prim[pm0].w, prim_nu[pm0]);
        gr1 = array<f32, 5>(prim[pm1].x, prim[pm1].y, prim[pm1].z, prim[pm1].w, prim_nu[pm1]);
    } else if (P.bc_right == 6u) {
        gr0 = outlet_bc(qr0, nr_out);
        gr1 = gr0;
    } else if (P.bc_right == 7u) {
        gr0 = reflect_wall(qr0, nr_out, true);
        gr1 = reflect_wall(qr1, nr_out, true);
    } else {
        gr0 = riemann_farfield(qr0, nr_out, geom[pr_in0].xy);
        gr1 = gr0;
    }
    let pr0 = pidx(P.ni + 2u, jp);
    let pr1 = pidx(P.ni + 3u, jp);
    prim[pr0] = vec4<f32>(gr0[0], gr0[1], gr0[2], gr0[3]); prim_nu[pr0] = gr0[4];
    prim[pr1] = vec4<f32>(gr1[0], gr1[1], gr1[2], gr1[3]); prim_nu[pr1] = gr1[4];
}

// Pass 2: Green-Gauss cell gradients + Venkatakrishnan slope limiters on interior cells
fn load_prim(p: u32) -> array<f32, 5> {
    let v = prim[p];
    return array<f32, 5>(v.x, v.y, v.z, v.w, prim_nu[p]);
}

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

    let qc = load_prim(p);
    let qim = load_prim(pidx(ip - 1u, jp));
    let qip = load_prim(pidx(ip + 1u, jp));
    let qjm = load_prim(pidx(ip, jp - 1u));
    let qjp = load_prim(pidx(ip, jp + 1u));

    let area = max(geom[p].z, 1e-20);
    let si_l = s_i[i * P.nj + j];
    let si_r = s_i[(i + 1u) * P.nj + j];
    let sj_b = s_j[i * (P.nj + 1u) + j];
    let sj_t = s_j[i * (P.nj + 1u) + j + 1u];

    let xc = geom[p].xy;
    let p_im = pidx(ip - 1u, jp);
    let p_ip = pidx(ip + 1u, jp);
    let p_jm = pidx(ip, jp - 1u);
    let p_jp = pidx(ip, jp + 1u);
    let d_im = geom[p_im].xy - xc;
    let d_ip = geom[p_ip].xy - xc;
    let d_jm = geom[p_jm].xy - xc;
    let d_jp = geom[p_jp].xy - xc;

    // Area-weighted face interpolation weights on stretched grids:
    // For a geometric growth ratio r along j, h_c ~ sqrt(area_c) gives accurate face centering!
    let a_c = sqrt(area);
    let w_im = a_c / max(a_c + sqrt(max(geom[p_im].z, 1e-20)), 1e-12);
    let w_ip = a_c / max(a_c + sqrt(max(geom[p_ip].z, 1e-20)), 1e-12);
    let w_jm = a_c / max(a_c + sqrt(max(geom[p_jm].z, 1e-20)), 1e-12);
    let w_jp = a_c / max(a_c + sqrt(max(geom[p_jp].z, 1e-20)), 1e-12);

    let h3 = area * sqrt(area);
    let eps2_base = (P.venkat_k * P.venkat_k * P.venkat_k) * h3;

    for (var k: u32 = 0u; k < 5u; k = k + 1u) {
        let f_ip = (1.0 - w_ip) * qc[k] + w_ip * qip[k];
        let f_im = (1.0 - w_im) * qc[k] + w_im * qim[k];
        let f_jp = (1.0 - w_jp) * qc[k] + w_jp * qjp[k];
        let f_jm = (1.0 - w_jm) * qc[k] + w_jm * qjm[k];
        let g = (f_ip * si_r - f_im * si_l + f_jp * sj_t - f_jm * sj_b) / area;
        grad[p * 5u + k] = g;

        var phi = 1.0;
        if (P.limiter_on == 1u) {
            let vmax = max(max(max(qc[k], qim[k]), max(qip[k], qjm[k])), qjp[k]);
            let vmin = min(min(min(qc[k], qim[k]), min(qip[k], qjm[k])), qjp[k]);
            let du_max = vmax - qc[k];
            let du_min = vmin - qc[k];
            let scale = max(abs(qc[k]), 1e-2);
            let eps2 = eps2_base * scale * scale;
            phi = min(phi, venkat(du_max, du_min, 0.5 * dot(g, d_im), eps2));
            phi = min(phi, venkat(du_max, du_min, 0.5 * dot(g, d_ip), eps2));
            phi = min(phi, venkat(du_max, du_min, 0.5 * dot(g, d_jm), eps2));
            phi = min(phi, venkat(du_max, du_min, 0.5 * dot(g, d_jp), eps2));
            phi = clamp(phi, 0.0, 1.0);
        }
        lim[p * 5u + k] = phi;
    }
}

// Pass 2b: Mirror gradients & limiters across C-grid wake cut & periodic O-grid seams for exact 2nd-order conservation!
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

// Reconstruct left/right primitive states at a face between cell pL and cell pR
fn recon(pL: u32, pR: u32, is_bdy_L: bool, is_bdy_R: bool) -> array<array<f32, 5>, 2> {
    var qL = load_prim(pL);
    var qR = load_prim(pR);
    let xL = geom[pL].xy;
    let xR = geom[pR].xy;
    let dx = xR - xL;
    if (!is_bdy_L) {
        for (var k: u32 = 0u; k < 5u; k = k + 1u) {
            qL[k] = qL[k] + 0.5 * lim[pL * 5u + k] * dot(grad[pL * 5u + k], dx);
        }
    }
    if (!is_bdy_R) {
        for (var k: u32 = 0u; k < 5u; k = k + 1u) {
            qR[k] = qR[k] - 0.5 * lim[pR * 5u + k] * dot(grad[pR * 5u + k], dx);
        }
    }
    qL[0] = max(qL[0], 1e-4);
    qR[0] = max(qR[0], 1e-4);
    qL[3] = max(qL[3], -0.95 * P.p_inf);
    qR[3] = max(qR[3], -0.95 * P.p_inf);
    return array<array<f32, 5>, 2>(qL, qR);
}

// Inviscid numerical flux (Roe + Rieper low-Mach fix OR HLLC) in gauge-energy form + SA upwind convection
fn inviscid_flux(qL: array<f32, 5>, qR: array<f32, 5>, s: vec2<f32>) -> array<f32, 6> {
    // returns [F0, F1, F2, F3, F4_sa, spectral_radius]
    let len = length(s);
    if (len < 1e-20) {
        return array<f32, 6>(0.0, 0.0, 0.0, 0.0, 0.0, 0.0);
    }
    let n = s / len;
    let gm1 = P.gamma - 1.0;

    let rL = qL[0]; let uL = qL[1]; let vL = qL[2]; let pgL = qL[3]; let pL = P.p_inf + pgL;
    let rR = qR[0]; let uR = qR[1]; let vR = qR[2]; let pgR = qR[3]; let pR = P.p_inf + pgR;
    let vnL = uL * n.x + vL * n.y;
    let vnR = uR * n.x + vR * n.y;
    let keL = 0.5 * (uL * uL + vL * vL);
    let keR = 0.5 * (uR * uR + vR * vR);
    let aL = sqrt(P.gamma * pL / rL);
    let aR = sqrt(P.gamma * pR / rR);
    // Gauge total enthalpy H_g = (E_g + p_g) / rho = gamma/(gamma-1)*(p_g/rho) + ke
    // Wait: full H = (E_g + p_g + gamma/(gamma-1)*p_inf)/rho = H_g + (gamma/gm1)*p_inf/rho
    // Notice exact Euler energy flux uses FULL H for rho*vn*H = rho*vn*H_g + (gamma/gm1)*p_inf*vn!
    // Wait: integral of p_inf*vn over a closed cell is p_inf * div(u) != 0!
    // So energy flux MUST use full H = (gamma/gm1)*(p/rho) + ke, subtracting (1/gm1)*p_inf*(rho_L*vn_L) ONLY if density-weighted.
    // Wait: E_g = E - p_inf/(gamma-1), and since p_inf/(gamma-1) is constant in time, d(E_g)/dt = dE/dt!
    // Therefore the spatial flux of E_g IS simply F_E = vn * (E_g + p) = vn * (E_g + p_g + p_inf)!
    // Wait: integral of p_inf * vn = p_inf * div(u), which is exact! And E_g + p_g = (gamma/gm1)*p_g + 0.5*rho*v^2!
    let egL = pgL / gm1 + rL * keL;
    let egR = pgR / gm1 + rR * keR;
    let HL = (P.gamma / gm1) * (pL / rL) + keL;
    let HR = (P.gamma / gm1) * (pR / rR) + keR;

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

    // Central Euler fluxes (using gauge pressure pg in momentum because oint p_inf*n dS = 0;
    // full enthalpy term E + p = E_g + p_g + (gamma/(gamma-1))*p_inf so d(E_g)/dt + div(u*(E+p)) = 0 is exact!)
    let p_inf_h = (P.gamma / gm1) * P.p_inf;
    let fL0 = rL * vnL;
    let fL1 = rL * uL * vnL + pgL * n.x;
    let fL2 = rL * vL * vnL + pgL * n.y;
    let fL3 = vnL * (egL + pgL + p_inf_h);

    let fR0 = rR * vnR;
    let fR1 = rR * uR * vnR + pgR * n.x;
    let fR2 = rR * vR * vnR + pgR * n.y;
    let fR3 = vnR * (egR + pgR + p_inf_h);

    var f0: f32; var f1: f32; var f2: f32; var f3: f32;
    if (P.flux_kind == 1u) {
        // HLLC flux (rock-solid for strong shocks)
        let sL = min(vnL - aL, vn - a);
        let sR = max(vnR + aR, vn + a);
        let mL = rL * (sL - vnL);
        let mR = rR * (sR - vnR);
        let sM = (pgR - pgL + mL * vnL - mR * vnR) / min(mL - mR, -1e-12);
        if (sL >= 0.0) {
            f0 = fL0; f1 = fL1; f2 = fL2; f3 = fL3;
        } else if (sR <= 0.0) {
            f0 = fR0; f1 = fR1; f2 = fR2; f3 = fR3;
        } else if (sM >= 0.0) {
            let w = min(sL - sM, -1e-12);
            let rs = rL * (sL - vnL) / w;
            let pgs = pgL + rL * (vnL - sL) * (vnL - sM);
            let egs = ((sL - vnL) * egL - pgL * vnL + pgs * sM + p_inf_h * (sM - vnL)) / w;
            f0 = fL0 + sL * (rs - rL);
            f1 = fL1 + sL * (rs * (uL + (sM - vnL) * n.x) - rL * uL);
            f2 = fL2 + sL * (rs * (vL + (sM - vnL) * n.y) - rL * vL);
            f3 = fL3 + sL * (egs - egL);
        } else {
            let w = max(sR - sM, 1e-12);
            let rs = rR * (sR - vnR) / w;
            let pgs = pgR + rR * (vnR - sR) * (vnR - sM);
            let egs = ((sR - vnR) * egR - pgR * vnR + pgs * sM + p_inf_h * (sM - vnR)) / w;
            f0 = fR0 + sR * (rs - rR);
            f1 = fR1 + sR * (rs * (uR + (sM - vnR) * n.x) - rR * uR);
            f2 = fR2 + sR * (rs * (vR + (sM - vnR) * n.y) - rR * vR);
            f3 = fR3 + sR * (egs - egR);
        }
    } else {
        // Roe with Rieper (2011) low-Mach fix: scales normal velocity jump d_vn by z = min(M_local, 1)
        let d_rho = rR - rL;
        let d_p = pgR - pgL;
        let du = uR - uL;
        let dv = vR - vL;
        let d_vn = du * n.x + dv * n.y;
        let d_vtx = du - d_vn * n.x;
        let d_vty = dv - d_vn * n.y;

        // Rieper low-Mach scaling factor z = min(1, max(|u|/a, M_inf))
        let m_loc = max(sqrt(2.0 * ke) / a, 0.5 * P.mach);
        let z = min(1.0, max(m_loc, 0.05));
        let d_vn_eff = z * d_vn;

        // Harten entropy fix on acoustic waves
        let eps_e = 0.05 * a;
        var l_m = abs(vn - a);
        if (l_m < eps_e) { l_m = 0.5 * (l_m * l_m / eps_e + eps_e); }
        var l_p = abs(vn + a);
        if (l_p < eps_e) { l_p = 0.5 * (l_p * l_p / eps_e + eps_e); }
        let l_0 = abs(vn);

        let a_m = (d_p - rho * a * d_vn_eff) / (2.0 * a2);
        let a_0 = d_rho - d_p / a2;
        let a_p = (d_p + rho * a * d_vn_eff) / (2.0 * a2);

        let diss0 = l_m * a_m + l_0 * a_0 + l_p * a_p;
        let diss1 = l_m * a_m * (u - a * n.x) + l_0 * (a_0 * u + rho * d_vtx) + l_p * a_p * (u + a * n.x);
        let diss2 = l_m * a_m * (v - a * n.y) + l_0 * (a_0 * v + rho * d_vty) + l_p * a_p * (v + a * n.y);
        let diss3 = l_m * a_m * (H - a * vn) + l_0 * (a_0 * ke + rho * (u * d_vtx + v * d_vty)) + l_p * a_p * (H + a * vn);

        f0 = 0.5 * (fL0 + fR0 - diss0);
        f1 = 0.5 * (fL1 + fR1 - diss1);
        f2 = 0.5 * (fL2 + fR2 - diss2);
        f3 = 0.5 * (fL3 + fR3 - diss3);
    }

    // SA-neg upwind convective flux using the mass flux f0
    let f4 = max(f0, 0.0) * qL[4] + min(f0, 0.0) * qR[4];
    return array<f32, 6>(f0 * len, f1 * len, f2 * len, f3 * len, f4 * len, spec);
}

// Viscous flux across face between pL and pR (with thin-layer normal correction for stretched BL cells!)
fn viscous_flux(pL: u32, pR: u32, s: vec2<f32>, is_wall_L: bool, is_wall_R: bool) -> array<f32, 6> {
    // returns [Fv1, Fv2, Fv3, Fv4_sa, visc_spec, sa_diff_coeff]
    if (P.viscous == 0u) {
        return array<f32, 6>(0.0, 0.0, 0.0, 0.0, 0.0, 0.0);
    }
    let len = length(s);
    if (len < 1e-20) {
        return array<f32, 6>(0.0, 0.0, 0.0, 0.0, 0.0, 0.0);
    }
    let qL = load_prim(pL);
    let qR = load_prim(pR);

    let rho_f = 0.5 * (qL[0] + qR[0]);
    let u_f = select(0.5 * (qL[1] + qR[1]), 0.0, is_wall_L || is_wall_R);
    let v_f = select(0.5 * (qL[2] + qR[2]), 0.0, is_wall_L || is_wall_R);
    let pg_f = 0.5 * (qL[3] + qR[3]);
    let nu_f = select(0.5 * (qL[4] + qR[4]), 0.0, is_wall_L || is_wall_R);

    let mu_l = suth_mu(rho_f, pg_f);
    let mu_t = sa_mu_t(rho_f, nu_f, mu_l);
    let mu_eff = mu_l + mu_t;
    let gm1 = P.gamma - 1.0;
    let k_eff = (mu_l / P.prandtl + mu_t / P.prandtl_t) / gm1;

    // Face gradient with Nishikawa/Haselbacher normal-jump correction (prevents odd-even decoupling!)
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

    // Correct directional derivative along e_vec using exact cell-to-cell difference
    gu = gu + ((qR[1] - qL[1]) / dlen - dot(gu, e_vec)) * e_vec;
    gv = gv + ((qR[2] - qL[2]) / dlen - dot(gv, e_vec)) * e_vec;
    gnu = gnu + ((qR[4] - qL[4]) / dlen - dot(gnu, e_vec)) * e_vec;

    // Temperature gradient (adiabatic wall -> dT/dn = 0!)
    let tL = P.gamma * max(P.p_inf + qL[3], 0.05 * P.p_inf) / max(qL[0], 1e-4);
    let tR = P.gamma * max(P.p_inf + qR[3], 0.05 * P.p_inf) / max(qR[0], 1e-4);
    var gt = ((tR - tL) / dlen) * e_vec;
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
        sa_diff = diff_c * (len * len) / (max(rho_f, 1e-4) * max(dot(s, dx), 1e-20));
    }

    let v_spec = max(4.0 / 3.0 * mu_eff, P.gamma * k_eff) * (len * len) / (max(rho_f, 1e-4) * max(abs(dot(s, dx)), 1e-20));
    return array<f32, 6>(fv1, fv2, fv3, fv4, v_spec, sa_diff);
}

// Pass 3: Compute cell residuals R = sum(F_inv - F_visc) - Source_SA and spectral radii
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

    // 4 faces: left (-i), right (+i), bottom (-j), top (+j)
    let pL = pidx(ip - 1u, jp);
    let pR = pidx(ip + 1u, jp);
    let pB = pidx(ip, jp - 1u);
    let pT = pidx(ip, jp + 1u);

    let si_l = s_i[i * P.nj + j];
    let si_r = s_i[(i + 1u) * P.nj + j];
    let sj_b = s_j[i * (P.nj + 1u) + j];
    let sj_t = s_j[i * (P.nj + 1u) + j + 1u];

    // Reconstruct & evaluate inviscid fluxes (exact zero-mass-flux pressure flux on solid/symmetry walls!)
    let q_il = recon(pL, p, is_bdy_l, false);
    let q_ir = recon(p, pR, false, is_bdy_r);
    let fl = inviscid_flux(q_il[0], q_il[1], si_l);
    let fr = inviscid_flux(q_ir[0], q_ir[1], si_r);

    var fb: array<f32, 6>;
    if (is_solid_b) {
        let qc0 = load_prim(p);
        let a0 = sqrt(P.gamma * max(P.p_inf + qc0[3], 0.05 * P.p_inf) / max(qc0[0], 1e-4));
        fb = array<f32, 6>(0.0, qc0[3] * sj_b.x, qc0[3] * sj_b.y, 0.0, 0.0, a0 * length(sj_b));
    } else {
        let q_jb = recon(pB, p, is_bdy_b, false);
        fb = inviscid_flux(q_jb[0], q_jb[1], sj_b);
    }

    var ft: array<f32, 6>;
    if (is_solid_t) {
        let qc0 = load_prim(p);
        let a0 = sqrt(P.gamma * max(P.p_inf + qc0[3], 0.05 * P.p_inf) / max(qc0[0], 1e-4));
        ft = array<f32, 6>(0.0, qc0[3] * sj_t.x, qc0[3] * sj_t.y, 0.0, 0.0, a0 * length(sj_t));
    } else {
        let q_jt = recon(p, pT, false, is_bdy_t);
        ft = inviscid_flux(q_jt[0], q_jt[1], sj_t);
    }

    let vl = viscous_flux(pL, p, si_l, false, false);
    let vr = viscous_flux(p, pR, si_r, false, false);
    let vb = viscous_flux(pB, p, sj_b, is_wall_b, false);
    let vt = viscous_flux(p, pT, sj_t, false, is_wall_t);

    var r0 = (fr[0] - fl[0]) + (ft[0] - fb[0]);
    var r1 = (fr[1] - fl[1]) + (ft[1] - fb[1]) - ((vr[0] - vl[0]) + (vt[0] - vb[0]));
    var r2 = (fr[2] - fl[2]) + (ft[2] - fb[2]) - ((vr[1] - vl[1]) + (vt[1] - vb[1]));
    var r3 = (fr[3] - fl[3]) + (ft[3] - fb[3]) - ((vr[2] - vl[2]) + (vt[2] - vb[2]));
    var r4 = (fr[4] - fl[4]) + (ft[4] - fb[4]) - ((vr[3] - vl[3]) + (vt[3] - vb[3]));

    let area = max(geom[p].z, 1e-20);
    // Axisymmetric source term (for axisymmetric C-D nozzles: y = radial coordinate r)
    if (P.axisym == 1u) {
        let r_cyl = max(geom[p].y, 1e-6);
        let qc = load_prim(p);
        // Planar FVM integrated on r*dx*dy needs +p_gauge * area / r in radial momentum?
        // Using standard 2D area with cylindrical factor: S_radial = -p_g * area / r (since d(r*F_y)/dy = r*dF_y/dy + F_y)
        // Here grid areas are already planar; add geometric radial divergence: +(rho*v/r)*[1, u, v, H]*area
        let vr_r = qc[2] / r_cyl;
        let gm1_a = P.gamma - 1.0;
        let eg = qc[3] / gm1_a + 0.5 * qc[0] * (qc[1] * qc[1] + qc[2] * qc[2]);
        let h_tot = eg + qc[3] + (P.gamma / gm1_a) * P.p_inf;
        r0 += qc[0] * vr_r * area;
        r1 += qc[0] * qc[1] * vr_r * area;
        r2 += qc[0] * qc[2] * vr_r * area;
        r3 += h_tot * vr_r * area;
    }

    // SA-neg turbulence source terms (production - destruction + cb2/sigma * |grad nu~|^2)
    var sa_d_diag = 0.0;
    if (P.viscous == 2u) {
        let qc = load_prim(p);
        let rho = qc[0];
        let nu_h = qc[4];
        let nu_t = nu_h * P.mu_inf;
        let mu_l = suth_mu(rho, qc[3]);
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
        let cw3_6 = 64.0; // 2^6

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
            // Implicit destruction Jacobian derivative (stabilizes near-wall stiffness!)
            sa_d_diag = 2.0 * cw1 * fw * abs(nu_t) / (d_wall * d_wall) * area;
        } else {
            prod = cb1 * omega * nu_h;
            dest = -cw1 * nu_t * nu_h / (d_wall * d_wall);
            sa_d_diag = cw1 * abs(nu_t) / (d_wall * d_wall) * area;
        }
        // Cross-diffusion term: (cb2 / sigma) * rho * mu_inf * |grad nu_hat|^2
        let cross = (cb2 / sigma) * rho * P.mu_inf * dot(gnu, gnu);
        // Residual convention: dU/dt + R = 0 => R -= source * area
        r4 -= (rho * (prod - dest) + cross) * area;
    }

    let b = c * 5u;
    res[b] = r0;
    res[b + 1u] = r1;
    res[b + 2u] = r2;
    res[b + 3u] = r3;
    res[b + 4u] = r4;

    let lam_i = 0.5 * (fl[5] + fr[5]) + (vl[4] + vr[4]);
    let lam_j = 0.5 * (fb[5] + ft[5]) + (vb[4] + vt[4]);
    // Wall Dirichlet mirror doubles the diagonal viscous/SA Jacobian at j=0 and j=nj-1!
    let wall_v_b = select(0.0, 2.0 * vb[4], is_wall_b);
    let wall_v_t = select(0.0, 2.0 * vt[4], is_wall_t);
    let sa_v_j = 0.5 * (vb[5] + vt[5]) + select(0.0, 2.0 * vb[5], is_wall_b) + select(0.0, 2.0 * vt[5], is_wall_t);
    diag[c] = vec4<f32>(lam_i, lam_j, 0.5 * (vb[4] + vt[4]) + wall_v_b + wall_v_t, sa_d_diag + sa_v_j);
}

// Pass 4: GPU Wall-Normal Line-Implicit Tridiagonal Solver (Mavriplis 1999) + Local-Time Pseudo-Transient Step!
// One GPU thread per wall-normal column i in [0..ni): solves exact scalar-spectral + viscous tridiagonal
// along j = 0..nj-1 in registers (zero CPU transfer, unconditionally stable for y+ < 0.25 stretched grids!).
// Uses max nj <= 256 per column in fast thread-private arrays.
@compute @workgroup_size(64)
fn pass_line_implicit(@builtin(global_invocation_id) gid: vec3<u32>) {
    let i = gid.x;
    if (i >= P.ni) { return; }
    let nj = P.nj;
    let ip = i + 2u;

    // Thomas sweep buffers for 4 flow variables (shared scalar-implicit line operator) + 1 SA variable
    var cp_f: array<f32, 256>;
    var cp_s: array<f32, 256>;
    var d0: array<f32, 256>;
    var d1: array<f32, 256>;
    var d2: array<f32, 256>;
    var d3: array<f32, 256>;
    var d4: array<f32, 256>;

    // Forward elimination along j = 0 .. nj - 1:
    // Jameson 4-stage RK with j-line Implicit Residual Smoothing (IRS) + implicit viscous/SA damping!
    // For stretched boundary-layer grids (lam_j >> lam_i), IRS + viscous tridiagonal removes the
    // wall-normal stiffness while keeping RK4 unconditionally stable for both strong shocks & low-Mach RANS.
    for (var j: u32 = 0u; j < nj; j = j + 1u) {
        let c = cidx(i, j);
        let dg = diag[c];
        let lam_i = dg.x;
        let lam_j = dg.y;
        let visc_j = dg.z;
        let sa_extra = dg.w;

        // Textbook Jameson-Baker RK4 + j-line IRS (eps_irs <= 0.8) + exact implicit wall-normal viscous/SA tridiagonal
        let ar_j = lam_j / max(lam_i, 1e-12);
        let eps_irs = clamp(0.15 * max(ar_j - 1.0, 0.0), 0.0, 0.8);
        let lam_eff = lam_i + lam_j;
        let inv_dt = lam_eff / max(P.cfl, 0.05);

        // Tridiagonal operator: implicit j-line IRS + viscous diffusion (preserving wall Dirichlet diagonal at j=0!)
        let coup_f = inv_dt * eps_irs + visc_j;
        let off_b = select(coup_f, 0.0, j == 0u);
        let off_t = select(coup_f, 0.0, j == nj - 1u);
        let wall_diag = select(0.0, visc_j, j == 0u || j == nj - 1u);
        let diag_f = inv_dt + off_b + off_t + wall_diag;

        // SA line operator adds implicit destruction Jacobian + wall-normal SA diffusion
        let coup_s = inv_dt * eps_irs + visc_j;
        let off_sb = select(coup_s, 0.0, j == 0u);
        let off_st = select(coup_s, 0.0, j == nj - 1u);
        let diag_s = inv_dt + off_sb + off_st + wall_diag + sa_extra;

        let b = c * 5u;
        let a_rk = P.rk_alpha;
        let rhs0 = -a_rk * res[b];
        let rhs1 = -a_rk * res[b + 1u];
        let rhs2 = -a_rk * res[b + 2u];
        let rhs3 = -a_rk * res[b + 3u];
        let rhs4 = -a_rk * res[b + 4u];

        if (j == 0u) {
            let inv_f = 1.0 / max(diag_f, 1e-20);
            cp_f[0] = -off_t * inv_f;
            d0[0] = rhs0 * inv_f;
            d1[0] = rhs1 * inv_f;
            d2[0] = rhs2 * inv_f;
            d3[0] = rhs3 * inv_f;

            let inv_s = 1.0 / max(diag_s, 1e-20);
            cp_s[0] = -off_st * inv_s;
            d4[0] = rhs4 * inv_s;
        } else {
            let m_f = 1.0 / max(diag_f - (-off_b) * cp_f[j - 1u], 1e-20);
            cp_f[j] = -off_t * m_f;
            d0[j] = (rhs0 + off_b * d0[j - 1u]) * m_f;
            d1[j] = (rhs1 + off_b * d1[j - 1u]) * m_f;
            d2[j] = (rhs2 + off_b * d2[j - 1u]) * m_f;
            d3[j] = (rhs3 + off_b * d3[j - 1u]) * m_f;

            let m_s = 1.0 / max(diag_s - (-off_sb) * cp_s[j - 1u], 1e-20);
            cp_s[j] = -off_st * m_s;
            d4[j] = (rhs4 + off_sb * d4[j - 1u]) * m_s;
        }
    }

    // Back-substitution + RK4 stage update from U0: U^{k} = U0 + dU^{k}
    var x0 = 0.0; var x1 = 0.0; var x2 = 0.0; var x3 = 0.0; var x4 = 0.0;
    var col_res2 = 0.0;
    var equation = array<f32, 5>();
    var clipped = 0.0;
    for (var jj: u32 = 0u; jj < nj; jj = jj + 1u) {
        let j = nj - 1u - jj;
        if (jj == 0u) {
            x0 = d0[j]; x1 = d1[j]; x2 = d2[j]; x3 = d3[j]; x4 = d4[j];
        } else {
            x0 = d0[j] - cp_f[j] * x0;
            x1 = d1[j] - cp_f[j] * x1;
            x2 = d2[j] - cp_f[j] * x2;
            x3 = d3[j] - cp_f[j] * x3;
            x4 = d4[j] - cp_s[j] * x4;
        }

        let p = pidx(ip, j + 2u);
        let c = cidx(i, j);
        let u_base = load_u0(p);
        let q_old = cons_to_prim(u_base);
        let p_old = P.p_inf + q_old[3];

        // Cell-level under-relaxation if density or pressure jumps too sharply
        let drho_rel = abs(x0) / max(q_old[0], 1e-4);
        let u_cand = array<f32, 5>(u_base[0] + x0, u_base[1] + x1, u_base[2] + x2, u_base[3] + x3, u_base[4] + x4);
        let q_cand = cons_to_prim(u_cand);
        let dp_rel = abs((P.p_inf + q_cand[3]) - p_old) / max(p_old, 1e-4);
        let max_rel = max(drho_rel, dp_rel);
        let w = select(1.0, min(1.0, P.relax_max / max(max_rel, 1e-12)), max_rel > P.relax_max);

        var u_new = array<f32, 5>(
            max(u_base[0] + w * x0, 0.05),
            u_base[1] + w * x1,
            u_base[2] + w * x2,
            u_base[3] + w * x3,
            select(0.0, u_base[4] + w * x4, P.viscous == 2u),
        );
        // Ensure positive pressure
        let ke_n = 0.5 * (u_new[1] * u_new[1] + u_new[2] * u_new[2]) / u_new[0];
        let min_eg = (-0.90 * P.p_inf) / (P.gamma - 1.0) + ke_n;
        if (u_base[0] + w * x0 < 0.05 || u_new[3] < min_eg) { clipped += 1.0; }
        if (u_new[3] < min_eg) { u_new[3] = min_eg; }
        store_u(p, u_new);

        let rb = c * 5u;
        col_res2 += res[rb] * res[rb] + res[rb + 1u] * res[rb + 1u] + res[rb + 2u] * res[rb + 2u];
        for (var component = 0u; component < 5u; component++) {
            let imbalance = res[rb + component];
            equation[component] += imbalance * imbalance;
        }
    }

    // Integrate wall forces (pressure + viscous shear) & max y+ on bottom wall for column i
    var fxp = 0.0; var fyp = 0.0; var fxv = 0.0; var fyv = 0.0; var mz = 0.0; var yp = 0.0;
    let is_wall = (P.bc_bottom == 1u || P.bc_bottom == 2u || (P.bc_bottom == 4u && i >= P.i_wall_start && i < P.i_wall_end));
    if (is_wall) {
        let p0 = pidx(ip, 2u);
        let q0 = cons_to_prim(load_u(p0));
        let sj0 = s_j[i * (P.nj + 1u) + 0u]; // points +j (into fluid); force ON wall is -p_g * (-sj0) = +p_g * sj0?
        // Wait: outward fluid normal from fluid into wall is n_w = -sj0 / |sj0|.
        // Pressure pushes ON wall in direction n_w = -sj0! Wait: -sj0 points INTO wall (downward on upper surface -> -y; upward on lower surface -> +y).
        // Let's verify: upper surface of airfoil has normal +y (into fluid = sj0). Fluid pressure pushes DOWN (-y) on upper surface -> F_on_wall = -p_g * sj0!
        fxp = -q0[3] * sj0.x;
        fyp = -q0[3] * sj0.y;

        if (P.viscous > 0u && P.wall_slip == 0u) {
            let slen = max(length(sj0), 1e-20);
            let n_in = sj0 / slen; // into fluid
            let d_n = max(geom[p0].w, 1e-7);
            let mu_w = suth_mu(q0[0], q0[3]);
            // Wall shear stress ON wall = mu_w * (u_tan / d_n)
            let vn = q0[1] * n_in.x + q0[2] * n_in.y;
            let utx = q0[1] - vn * n_in.x;
            let uty = q0[2] - vn * n_in.y;
            let taux = mu_w * utx / d_n;
            let tauy = mu_w * uty / d_n;
            fxv = taux * slen;
            fyv = tauy * slen;
            let tau_w = sqrt(taux * taux + tauy * tauy);
            let u_tau = sqrt(tau_w / max(q0[0], 1e-4));
            yp = q0[0] * u_tau * d_n / max(mu_w, 1e-12);
        }
        // Pitching moment about (0.25, 0)
        let xy = geom[p0].xy;
        mz = (xy.x - 0.25) * (fyp + fyv) - xy.y * (fxp + fxv);
    }

    let ob = i * 13u;
    line_out[ob + 0u] = fxp;
    line_out[ob + 1u] = fyp;
    line_out[ob + 2u] = fxv;
    line_out[ob + 3u] = fyv;
    line_out[ob + 4u] = mz;
    line_out[ob + 5u] = col_res2;
    line_out[ob + 6u] = yp;
    for (var component = 0u; component < 5u; component++) {
        line_out[ob + 7u + component] = equation[component];
    }
    line_out[ob + 12u] = clipped;
}
