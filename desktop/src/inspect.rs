//! Extra binary views in an ovfield GLB. Positions are glTF metres, scalar values retain their units.
use super::*;
type P = [f32; 3];
#[derive(Clone, Copy, Default, PartialEq)]
pub(super) enum Mode {
    #[default]
    Smooth,
    Element,
    Critical,
    Principal,
    Slice(usize),
    Iso,
    Vectors,
}
#[derive(Clone, Copy, PartialEq)]
pub(super) struct View {
    pub mode: Mode,
    pub level: i32,
    pub deform: f32,
}
impl Default for View {
    fn default() -> Self {
        Self {
            mode: Mode::Smooth,
            level: 50,
            deform: 1.,
        }
    }
}
pub(super) struct Volume {
    points: Vec<P>,
    cells: Vec<[usize; 4]>,
    nodal: Vec<f32>,
    values: Vec<f32>,
    principal: Option<Vec<f32>>,
    motion: Option<Vec<P>>,
    vectors: Option<Vec<P>>,
    unit: String,
    peak: f64,
    location: Option<[f64; 3]>,
    peak_cell: usize,
    limit: Option<f64>,
    violations: Vec<bool>,
    bounds: [P; 2],
    skin: std::sync::OnceLock<Vec<(usize, [usize; 3])>>,
}
fn sub(a: P, b: P) -> P {
    std::array::from_fn(|j| a[j] - b[j])
}
fn shift(a: P, b: P, k: f32) -> P {
    std::array::from_fn(|j| a[j] + b[j] * k)
}
fn cross(a: P, b: P) -> P {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}
fn dot3(a: P, b: P) -> f32 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}
fn norm(p: P) -> f32 {
    p[0].hypot(p[1]).hypot(p[2])
}
fn unit(p: P) -> P {
    let n = norm(p).max(f32::MIN_POSITIVE);
    p.map(|x| x / n)
}
fn prism(pts: &mut Vec<P>, norms: &mut Vec<P>, a: P, b: P, radius: f32) {
    let dir = sub(b, a);
    if norm(dir) < 1e-12 {
        return;
    }
    let axis = unit(dir);
    let u = unit(cross(
        axis,
        if axis[0].abs() < 0.9 {
            [1., 0., 0.]
        } else {
            [0., 1., 0.]
        },
    ));
    let w = cross(axis, u);
    let ring: [P; 3] = std::array::from_fn(|k| {
        let ang = k as f32 * std::f32::consts::TAU / 3.;
        let (s, c) = ang.sin_cos();
        std::array::from_fn(|j| (u[j] * c + w[j] * s) * radius)
    });
    for k in 0..3 {
        let j = (k + 1) % 3;
        let (a0, a1) = (shift(a, ring[k], 1.), shift(a, ring[j], 1.));
        let (b0, b1) = (shift(b, ring[k], 1.), shift(b, ring[j], 1.));
        let n = unit(cross(sub(b0, a0), sub(a1, a0)));
        pts.extend([a0, b0, b1, a0, b1, a1]);
        norms.extend([n; 6]);
    }
}
impl Volume {
    pub fn read(
        v: &Value,
        bytes: &[u8],
        part: impl Fn(&Value) -> Option<std::ops::Range<usize>>,
    ) -> Option<Self> {
        if v["version"] != 1 {
            return None;
        }
        let words = |key: &str| {
            let data = bytes.get(part(&v[key])?)?;
            (data.len() % 4 == 0).then(|| {
                data.chunks_exact(4)
                    .map(|b| u32::from_le_bytes(b.try_into().unwrap()))
            })
        };
        let scalars = |key: &str, n: usize| {
            let a = words(key)?.map(f32::from_bits).collect::<Vec<_>>();
            (a.len() == n && a.iter().all(|x| x.is_finite())).then_some(a)
        };
        let triples = |key: &str, n: usize| {
            Some(
                scalars(key, n * 3)?
                    .chunks_exact(3)
                    .map(|a| [a[0], a[1], a[2]])
                    .collect::<Vec<_>>(),
            )
        };
        let n = words("points")?.len() / 3;
        let points = triples("points", n)?;
        let ids = words("cells")?.map(|x| x as usize).collect::<Vec<_>>();
        if ids.len() % 4 != 0 || ids.iter().any(|&j| j >= n) {
            return None;
        }
        let cells = ids
            .chunks_exact(4)
            .map(|x| [x[0], x[1], x[2], x[3]])
            .collect::<Vec<_>>();
        let e = cells.len();
        let peak_cell = v["peakCell"].as_u64()? as usize;
        if peak_cell >= e {
            return None;
        }
        let limit = v["limit"].as_f64();
        let violations = if limit.is_some() {
            let a = words("exceeded")?.map(|x| x != 0).collect::<Vec<_>>();
            if a.len() != e
                || a.iter().filter(|x| **x).count() != v["violations"].as_u64()? as usize
            {
                return None;
            }
            a
        } else {
            vec![false; e]
        };
        let mut bounds = [[f32::MAX; 3], [f32::MIN; 3]];
        for p in &points {
            for j in 0..3 {
                bounds[0][j] = bounds[0][j].min(p[j]);
                bounds[1][j] = bounds[1][j].max(p[j]);
            }
        }
        Some(Self {
            points,
            cells,
            nodal: scalars("nodal", n)?,
            values: scalars("element", e)?,
            principal: if v.get("principal").is_some() {
                Some(scalars("principal", e)?)
            } else {
                None
            },
            motion: if v.get("motion").is_some() {
                Some(triples("motion", n)?)
            } else {
                None
            },
            vectors: if v.get("vectors").is_some() {
                Some(triples("vectors", e)?)
            } else {
                None
            },
            unit: v["vectorUnit"].as_str().unwrap_or("").into(),
            peak: v["peak"].as_f64()?,
            location: serde_json::from_value(v["peak_m"].clone()).ok(),
            peak_cell,
            limit,
            violations,
            bounds,
            skin: std::sync::OnceLock::new(),
        })
    }
    fn skin(&self) -> &[(usize, [usize; 3])] {
        self.skin.get_or_init(|| {
            const FACES: [[usize; 3]; 4] = [[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]];
            let mut all = Vec::with_capacity(self.cells.len() * 4);
            for (i, &c) in self.cells.iter().enumerate() {
                for f in FACES {
                    let tri = [c[f[0]], c[f[1]], c[f[2]]];
                    let mut key = tri;
                    key.sort_unstable();
                    all.push((key, i, tri));
                }
            }
            all.sort_unstable_by_key(|x| x.0);
            let mut out = Vec::new();
            let mut k = 0;
            while k < all.len() {
                let mut end = k + 1;
                while end < all.len() && all[end].0 == all[k].0 {
                    end += 1;
                }
                if end == k + 1 {
                    out.push((all[k].1, all[k].2));
                }
                k = end;
            }
            out
        })
    }
    fn ghost_shell(&self, v: View) -> (Vec<P>, Vec<P>, Vec<u32>) {
        let vertex = |j: usize| {
            self.motion
                .as_ref()
                .map_or(self.points[j], |d| shift(self.points[j], d[j], v.deform))
        };
        let skin = self.skin();
        let mut pts = Vec::with_capacity(skin.len() * 3);
        let mut norms = Vec::with_capacity(skin.len() * 3);
        for &(_, f) in skin {
            let p = f.map(vertex);
            let n = cross(sub(p[1], p[0]), sub(p[2], p[0]));
            if norm(n) == 0. {
                continue;
            }
            pts.extend(p);
            norms.extend([unit(n); 3]);
        }
        let order = (0..pts.len() as u32).collect();
        (pts, norms, order)
    }
    fn crosshair(&self, v: View, diag: f32) -> (Vec<P>, Vec<P>, Vec<u32>) {
        let vertex = |j: usize| {
            self.motion
                .as_ref()
                .map_or(self.points[j], |d| shift(self.points[j], d[j], v.deform))
        };
        let c = self.cells[self.peak_cell].map(vertex);
        let center: P = std::array::from_fn(|k| c.iter().map(|q| q[k]).sum::<f32>() / 4.);
        let (inner, outer, radius) = (diag * 0.028, diag * 0.082, diag * 0.0042);
        let mut pts = Vec::new();
        let mut norms = Vec::new();
        for axis in [[1., 0., 0.], [0., 1., 0.], [0., 0., 1.]] {
            prism(&mut pts, &mut norms, shift(center, axis, inner), shift(center, axis, outer), radius);
            prism(&mut pts, &mut norms, shift(center, axis, -inner), shift(center, axis, -outer), radius);
        }
        let order = (0..pts.len() as u32).collect();
        (pts, norms, order)
    }
    pub fn range(&self, mode: Mode) -> (f32, f32) {
        let (mut a, mut b) = (f32::MAX, f32::MIN);
        let add = |x: f32| {
            a = a.min(x);
            b = b.max(x)
        };
        match mode {
            Mode::Principal => self.principal.iter().flatten().copied().for_each(add),
            Mode::Vectors => self
                .vectors
                .iter()
                .flatten()
                .copied()
                .map(norm)
                .for_each(add),
            Mode::Slice(_) | Mode::Iso => self.nodal.iter().copied().for_each(add),
            _ => self.values.iter().copied().for_each(add),
        }
        (a, b)
    }
    pub fn unit<'a>(&'a self, mode: Mode, base: &'a str) -> &'a str {
        if mode == Mode::Vectors {
            &self.unit
        } else {
            base
        }
    }
    pub fn summary(&self, base: &str) -> String {
        let coord = self
            .location
            .map(|[x, y, z]| {
                format!(
                    " at ({:.2}, {:.2}, {:.2}) mm",
                    x * 1000.,
                    y * 1000.,
                    z * 1000.
                )
            })
            .unwrap_or_default();
        let limit = self
            .limit
            .map(|v| {
                format!(
                    " · limit {v:.4} {base} ({} violations)",
                    self.violations.iter().filter(|x| **x).count()
                )
            })
            .unwrap_or_default();
        format!("Raw peak {:.5} {base}{coord}{limit}", self.peak)
    }
    pub fn label(&self, view: View, base: &str) -> String {
        match view.mode {
            Mode::Smooth => format!("Surface · deformation ×{}", view.deform),
            Mode::Critical => {
                let coord = self
                    .location
                    .map(|[x, y, z]| {
                        format!(
                            " at ({:.4}, {:.4}, {:.4}) mm",
                            x * 1000.,
                            y * 1000.,
                            z * 1000.
                        )
                    })
                    .unwrap_or_default();
                let limit = self
                    .limit
                    .map(|v| {
                        format!(
                            " · {} cells above {v:.5} {base}",
                            self.violations.iter().filter(|x| **x).count()
                        )
                    })
                    .unwrap_or_default();
                format!("Peak {:.6} {base}{coord}{limit}", self.peak)
            }
            Mode::Principal => "Maximum principal stress · cell maximum".into(),
            Mode::Element => "Cell maxima · no nodal averaging".into(),
            Mode::Vectors => format!("Vectors · magnitude in {}", self.unit),
            Mode::Slice(a) => format!(
                "{} section · {}% · nodal interpolation",
                ["X", "Z", "Y"][a],
                view.level
            ),
            Mode::Iso => {
                let (a, b) = self.range(view.mode);
                format!(
                    "Isosurface · {:.6} {base}",
                    a + (b - a) * view.level as f32 / 100.
                )
            }
        }
    }
    pub fn model(&self, v: View, (lo, hi, colors): (f32, f32, &[[u8; 3]])) -> Option<Model> {
        let mut points = Vec::new();
        let mut normals = Vec::new();
        let mut uv = Vec::new();
        let mut tri = |p: [P; 3], vals: [f32; 3]| {
            let n = cross(sub(p[1], p[0]), sub(p[2], p[0]));
            if norm(n) == 0. {
                return;
            }
            points.extend(p);
            normals.extend([unit(n); 3]);
            uv.extend(vals.map(|x| [(x - lo) / (hi - lo), shade(0.)]));
        };
        let diag = norm(sub(self.bounds[1], self.bounds[0])).max(f32::MIN_POSITIVE);
        let vertex = |j: usize| {
            self.motion
                .as_ref()
                .map_or(self.points[j], |d| shift(self.points[j], d[j], v.deform))
        };
        if matches!(v.mode, Mode::Element | Mode::Principal) {
            let data = if v.mode == Mode::Principal {
                self.principal.as_deref()?
            } else {
                &self.values
            };
            for &(i, f) in self.skin() {
                tri(f.map(vertex), [data[i]; 3]);
            }
        } else {
            let frac = v.level as f32 / 100.;
            let (min, max) = self.range(v.mode);
            let length = diag * 0.036;
            // Uniform 3D spatial voxel selection for vectors so arrows distribute evenly with zero clumps.
            let selected_vecs: Option<std::collections::HashSet<usize>> = if v.mode == Mode::Vectors {
                self.vectors.as_ref().map(|vs| {
                    let bins = 6.0f32;
                    let span: P = std::array::from_fn(|k| (self.bounds[1][k] - self.bounds[0][k]).max(1e-9));
                    let mut best: std::collections::HashMap<[i32; 3], (usize, f32)> = std::collections::HashMap::new();
                    let mut global_peak: Option<(usize, f32)> = None;
                    for (idx, (&cell, &q)) in self.cells.iter().zip(vs.iter()).enumerate() {
                        let mag = norm(q);
                        if mag <= 0. { continue; }
                        if global_peak.is_none_or(|(_, pm)| mag > pm) { global_peak = Some((idx, mag)); }
                        let p = cell.map(vertex);
                        let mid: P = std::array::from_fn(|k| p.iter().map(|a| a[k]).sum::<f32>() / 4.);
                        let key: [i32; 3] = std::array::from_fn(|k| (((mid[k] - self.bounds[0][k]) / span[k]) * bins).floor() as i32);
                        best.entry(key).and_modify(|e| { if mag > e.1 { *e = (idx, mag); } }).or_insert((idx, mag));
                    }
                    let mut set: std::collections::HashSet<usize> = best.values().map(|(i, _)| *i).collect();
                    if let Some((pi, _)) = global_peak { set.insert(pi); }
                    set
                })
            } else {
                None
            };
            for (i, &cell) in self.cells.iter().enumerate() {
                if v.mode == Mode::Critical && !self.violations[i] && i != self.peak_cell {
                    continue;
                }
                let p = cell.map(vertex);
                let s = cell.map(|j| self.nodal[j]);
                match v.mode {
                    Mode::Slice(_) | Mode::Iso => {
                        let d = if let Mode::Slice(a) = v.mode {
                            let pos = self.bounds[0][a]
                                + (self.bounds[1][a] - self.bounds[0][a])
                                    * if a == 2 { 1. - frac } else { frac };
                            p.map(|q| q[a] - pos)
                        } else {
                            s.map(|x| x - (min + (max - min) * frac))
                        };
                        // Partition the four vertices. A 2/2 split makes a quad in cyclic edge order.
                        let mut pos = [0; 4];
                        let mut neg = [0; 4];
                        let (mut a, mut b) = (0, 0);
                        for j in 0..4 {
                            if d[j] >= 0. {
                                pos[a] = j;
                                a += 1
                            } else {
                                neg[b] = j;
                                b += 1
                            }
                        }
                        if a == 0 || b == 0 {
                            continue;
                        }
                        if a == 3 {
                            std::mem::swap(&mut pos, &mut neg);
                        }
                        let desired = match v.mode {
                            Mode::Slice(0) => Some([1., 0., 0.]),
                            Mode::Slice(1) => Some([0., 1., 0.]),
                            Mode::Slice(_) => Some([0., 0., 1.]),
                            _ => {
                                let (e1, e2, e3) = (sub(p[1], p[0]), sub(p[2], p[0]), sub(p[3], p[0]));
                                let det = dot3(e1, cross(e2, e3));
                                if det.abs() > 1e-24 {
                                    let inv = 1. / det;
                                    let (c1, c2, c3) = (cross(e2, e3), cross(e3, e1), cross(e1, e2));
                                    let (d1, d2, d3) = (s[1] - s[0], s[2] - s[0], s[3] - s[0]);
                                    Some(std::array::from_fn(|k| {
                                        (c1[k] * d1 + c2[k] * d2 + c3[k] * d3) * inv
                                    }))
                                } else {
                                    None
                                }
                            }
                        };
                        let cut = |x: usize, y: usize| {
                            let (j, k) = (pos[x], neg[y]);
                            let t = d[j] / (d[j] - d[k]);
                            (shift(p[j], sub(p[k], p[j]), t), s[j] + (s[k] - s[j]) * t)
                        };
                        let mut emit = |r: [(P, f32); 3]| {
                            let mut u = r.map(|x| x.0);
                            let mut w = r.map(|x| x.1);
                            let n = cross(sub(u[1], u[0]), sub(u[2], u[0]));
                            if let Some(g) = desired
                                && dot3(n, g) < 0.
                            {
                                u.swap(1, 2);
                                w.swap(1, 2);
                            }
                            tri(u, w);
                        };
                        emit([
                            cut(0, 0),
                            cut(0, 1),
                            if a == 2 { cut(1, 1) } else { cut(0, 2) },
                        ]);
                        if a == 2 {
                            emit([cut(0, 0), cut(1, 1), cut(1, 0)]);
                        }
                    }
                    Mode::Vectors => {
                        if !selected_vecs.as_ref().is_some_and(|s| s.contains(&i)) {
                            continue;
                        }
                        let q = self.vectors.as_ref()?[i];
                        let mag = norm(q);
                        if mag == 0. {
                            continue;
                        }
                        let frac_mag = mag / max;
                        let len = length * (0.45 + 0.55 * frac_mag);
                        let axis = unit(q);
                        let mid =
                            std::array::from_fn(|j| p.iter().map(|a| a[j]).sum::<f32>() / 4.);
                        // Anchor inward so outward boundary flux arrows stay cleanly inside the shell silhouette.
                        let root = shift(mid, axis, -0.90 * len);
                        let tip = shift(mid, axis, 0.10 * len);
                        let side = unit(cross(
                            axis,
                            if axis[0].abs() < 0.9 {
                                [1., 0., 0.]
                            } else {
                                [0., 1., 0.]
                            },
                        ));
                        let r_shaft = len * 0.095;
                        let r_head = len * 0.22;
                        let neck = shift(root, axis, len * 0.60);
                        for dir in [side, cross(axis, side)] {
                            tri(
                                [tip, shift(neck, dir, r_head), shift(neck, dir, -r_head)],
                                [mag; 3],
                            );
                            tri(
                                [shift(root, dir, r_shaft), shift(root, dir, -r_shaft), neck],
                                [mag; 3],
                            );
                            tri(
                                [shift(root, dir, r_shaft), neck, shift(neck, dir, r_shaft)],
                                [mag; 3],
                            );
                            tri(
                                [shift(root, dir, -r_shaft), shift(neck, dir, -r_shaft), neck],
                                [mag; 3],
                            );
                        }
                    }
                    _ => {
                        let scalar = self.values[i];
                        for face in [[0, 2, 1], [0, 1, 3], [1, 2, 3], [0, 3, 2]] {
                            tri(face.map(|j| p[j]), [scalar; 3]);
                        }
                        // On very fine meshes a single peak sub-tet is tiny; add a clear peak marker octahedron at peak_cell.
                        if v.mode == Mode::Critical && i == self.peak_cell {
                            let c: P = std::array::from_fn(|k| p.iter().map(|a| a[k]).sum::<f32>() / 4.);
                            let r = diag * 0.016;
                            let v6 = [
                                [c[0] + r, c[1], c[2]], [c[0] - r, c[1], c[2]],
                                [c[0], c[1] + r, c[2]], [c[0], c[1] - r, c[2]],
                                [c[0], c[1], c[2] + r], [c[0], c[1], c[2] - r],
                            ];
                            let peak_val = self.peak as f32;
                            for f in [[0,2,4],[2,1,4],[1,3,4],[3,0,4],[2,0,5],[1,2,5],[3,1,5],[0,3,5]] {
                                tri(f.map(|j| v6[j]), [peak_val; 3]);
                            }
                        }
                    }
                }
            }
        }
        if v.mode == Mode::Iso && !points.is_empty() {
            let center: P = std::array::from_fn(|k| 0.5 * (self.bounds[0][k] + self.bounds[1][k]));
            let mut outward = 0.0f32;
            for t in (0..points.len()).step_by(3) {
                let c: P = std::array::from_fn(|k| {
                    (points[t][k] + points[t + 1][k] + points[t + 2][k]) / 3.
                });
                outward += dot3(sub(c, center), normals[t]);
            }
            let flip = if outward < 0. { -1. } else { 1. };
            let scale = 1. / (diag * 1e-4);
            let key = |p: P| p.map(|x| (x * scale).round() as i64);
            let mut acc: std::collections::HashMap<[i64; 3], P> = std::collections::HashMap::new();
            for t in (0..points.len()).step_by(3) {
                let area_n = cross(
                    sub(points[t + 1], points[t]),
                    sub(points[t + 2], points[t]),
                )
                .map(|x| x * flip);
                for k in 0..3 {
                    let e = acc.entry(key(points[t + k])).or_insert([0.; 3]);
                    for j in 0..3 {
                        e[j] += area_n[j];
                    }
                }
            }
            for (p, n) in points.iter().zip(normals.iter_mut()) {
                if let Some(&sum) = acc.get(&key(*p))
                    && norm(sum) > 0.
                {
                    *n = unit(sum);
                }
            }
        }
        let order = (0..points.len() as u32).collect::<Vec<_>>();
        let rest = if matches!(v.mode, Mode::Slice(_)) {
            &points[..]
        } else {
            &self.bounds[..]
        };
        let mut model = Model::coloured(rest, &points, &normals, &order, &uv, ramp(colors))?;
        if v.mode == Mode::Critical {
            let (xp, xn, xo) = self.crosshair(v, diag);
            if !xp.is_empty() {
                model = model.around(&xp, &xn, &xo);
            }
        }
        if matches!(v.mode, Mode::Critical | Mode::Iso | Mode::Vectors) {
            let (gp, gn, go) = self.ghost_shell(v);
            if !gp.is_empty() {
                model = model.ghost(&gp, &gn, &go);
            }
        }
        Some(model)
    }
}
impl View {
    pub fn change(&mut self, key: &str, field: &Field) -> bool {
        let vol = field.volume.as_ref();
        match key {
            "0" => *self = Self::default(),
            "d" if !field.moves.is_empty() => {
                self.deform = match self.deform {
                    1. => 0.,
                    0. => 10.,
                    10. => 100.,
                    _ => 1.,
                }
            }
            "e" if vol.is_some() => self.mode = Mode::Element,
            "c" if vol.is_some() => self.mode = Mode::Critical,
            "p" if vol.is_some_and(|v| v.principal.is_some()) => self.mode = Mode::Principal,
            "v" if vol.is_some_and(|v| v.vectors.is_some()) => self.mode = Mode::Vectors,
            "x" | "y" | "z" if vol.is_some() => {
                self.mode = Mode::Slice(match key {
                    "x" => 0,
                    "y" => 2,
                    _ => 1,
                })
            }
            "i" if vol.is_some() => self.mode = Mode::Iso,
            "[" | "]" if matches!(self.mode, Mode::Slice(_) | Mode::Iso) => {
                self.level = (self.level + if key == "[" { -5 } else { 5 }).clamp(1, 99)
            }
            _ => return false,
        }
        true
    }
}
