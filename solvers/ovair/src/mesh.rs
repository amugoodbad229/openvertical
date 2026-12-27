//! Fast multi-threaded binary STL loader, BVH, watertight voxelizer, and curved-wall distance/normal query.

use rayon::prelude::*;
use std::fs::File;
use std::io::{BufReader, Read};
use std::path::Path;

#[derive(Clone, Copy, Debug)]
pub struct Tri {
    pub a: [f32; 3],
    pub b: [f32; 3],
    pub c: [f32; 3],
}

#[derive(Clone, Copy, Debug)]
struct Aabb {
    min: [f32; 3],
    max: [f32; 3],
}

impl Aabb {
    fn empty() -> Self {
        Self { min: [f32::INFINITY; 3], max: [f32::NEG_INFINITY; 3] }
    }
    fn include_pt(&mut self, p: [f32; 3]) {
        for k in 0..3 {
            if p[k] < self.min[k] { self.min[k] = p[k]; }
            if p[k] > self.max[k] { self.max[k] = p[k]; }
        }
    }
    fn include_box(&mut self, o: &Aabb) {
        for k in 0..3 {
            if o.min[k] < self.min[k] { self.min[k] = o.min[k]; }
            if o.max[k] > self.max[k] { self.max[k] = o.max[k]; }
        }
    }
    fn dist2_point(&self, p: [f32; 3]) -> f32 {
        let mut d2 = 0.0;
        for k in 0..3 {
            let v = if p[k] < self.min[k] {
                self.min[k] - p[k]
            } else if p[k] > self.max[k] {
                p[k] - self.max[k]
            } else {
                0.0
            };
            d2 += v * v;
        }
        d2
    }
    fn intersect_ray(&self, orig: [f32; 3], inv_dir: [f32; 3], max_t: f32) -> bool {
        let mut tmin = 0.0f32;
        let mut tmax = max_t;
        for k in 0..3 {
            let t1 = (self.min[k] - orig[k]) * inv_dir[k];
            let t2 = (self.max[k] - orig[k]) * inv_dir[k];
            let lo = t1.min(t2);
            let hi = t1.max(t2);
            tmin = tmin.max(lo);
            tmax = tmax.min(hi);
            if tmax < tmin {
                return false;
            }
        }
        true
    }
}

struct Node {
    bbox: Aabb,
    left: u32,  // if count == 0: left child index; else start tri index
    right: u32, // if count == 0: right child index; else tri count
    is_leaf: bool,
}

pub struct MeshBvh {
    pub tris: Vec<Tri>,
    nodes: Vec<Node>,
    pub bbox_min: [f32; 3],
    pub bbox_max: [f32; 3],
}

#[inline]
fn sub(a: [f32; 3], b: [f32; 3]) -> [f32; 3] { [a[0] - b[0], a[1] - b[1], a[2] - b[2]] }
#[inline]
fn dot(a: [f32; 3], b: [f32; 3]) -> f32 { a[0] * b[0] + a[1] * b[1] + a[2] * b[2] }
#[inline]
fn cross(a: [f32; 3], b: [f32; 3]) -> [f32; 3] {
    [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
}

fn ray_tri(orig: [f32; 3], dir: [f32; 3], t: &Tri, max_t: f32) -> Option<f32> {
    let e1 = sub(t.b, t.a);
    let e2 = sub(t.c, t.a);
    let p = cross(dir, e2);
    let det = dot(e1, p);
    if det.abs() < 1e-12 { return None; }
    let inv_det = 1.0 / det;
    let tv = sub(orig, t.a);
    let u = dot(tv, p) * inv_det;
    if !(-1e-6..=1.0 + 1e-6).contains(&u) { return None; }
    let q = cross(tv, e1);
    let v = dot(dir, q) * inv_det;
    if v < -1e-6 || u + v > 1.0 + 1e-6 { return None; }
    let dist = dot(e2, q) * inv_det;
    if dist >= 0.0 && dist <= max_t { Some(dist) } else { None }
}

/// Exact closest point on triangle (Ericson, Real-Time Collision Detection).
fn closest_point_tri(p: [f32; 3], tri: &Tri) -> [f32; 3] {
    let a = tri.a;
    let b = tri.b;
    let c = tri.c;
    let ab = sub(b, a);
    let ac = sub(c, a);
    let ap = sub(p, a);
    let d1 = dot(ab, ap);
    let d2 = dot(ac, ap);
    if d1 <= 0.0 && d2 <= 0.0 { return a; }

    let bp = sub(p, b);
    let d3 = dot(ab, bp);
    let d4 = dot(ac, bp);
    if d3 >= 0.0 && d4 <= d3 { return b; }

    let vc = d1 * d4 - d3 * d2;
    if vc <= 0.0 && d1 >= 0.0 && d3 <= 0.0 {
        let v = d1 / (d1 - d3);
        return [a[0] + v * ab[0], a[1] + v * ab[1], a[2] + v * ab[2]];
    }

    let cp = sub(p, c);
    let d5 = dot(ab, cp);
    let d6 = dot(ac, cp);
    if d6 >= 0.0 && d5 <= d6 { return c; }

    let vb = d5 * d2 - d1 * d6;
    if vb <= 0.0 && d2 >= 0.0 && d6 <= 0.0 {
        let w = d2 / (d2 - d6);
        return [a[0] + w * ac[0], a[1] + w * ac[1], a[2] + w * ac[2]];
    }

    let va = d3 * d6 - d5 * d4;
    if va <= 0.0 && (d4 - d3) >= 0.0 && (d5 - d6) >= 0.0 {
        let w = (d4 - d3) / ((d4 - d3) + (d5 - d6));
        return [b[0] + w * (c[0] - b[0]), b[1] + w * (c[1] - b[1]), b[2] + w * (c[2] - b[2])];
    }

    let denom = 1.0 / (va + vb + vc);
    let v = vb * denom;
    let w = vc * denom;
    [
        a[0] + ab[0] * v + ac[0] * w,
        a[1] + ab[1] * v + ac[1] * w,
        a[2] + ab[2] * v + ac[2] * w,
    ]
}

impl MeshBvh {
    /// Load binary STL (in cell coordinates, matching FluidX3D / ovair.py).
    pub fn load_binary_stl(path: &Path) -> Result<Self, String> {
        let f = File::open(path).map_err(|e| format!("Cannot open {}: {e}", path.display()))?;
        let mut r = BufReader::new(f);
        let mut hdr = [0u8; 84];
        r.read_exact(&mut hdr).map_err(|e| format!("Short STL header: {e}"))?;
        let count = u32::from_le_bytes([hdr[80], hdr[81], hdr[82], hdr[83]]) as usize;
        let mut tris = Vec::with_capacity(count);
        let mut rec = [0u8; 50];
        for _ in 0..count {
            r.read_exact(&mut rec).map_err(|e| format!("Short STL body: {e}"))?;
            let f32_at = |off: usize| f32::from_le_bytes([rec[off], rec[off + 1], rec[off + 2], rec[off + 3]]);
            tris.push(Tri {
                a: [f32_at(12), f32_at(16), f32_at(20)],
                b: [f32_at(24), f32_at(28), f32_at(32)],
                c: [f32_at(36), f32_at(40), f32_at(44)],
            });
        }
        Ok(Self::build(tris))
    }

    pub fn build(mut tris: Vec<Tri>) -> Self {
        let mut nodes = Vec::with_capacity(tris.len().max(1) * 2);
        if tris.is_empty() {
            return Self { tris, nodes, bbox_min: [0.0; 3], bbox_max: [0.0; 3] };
        }
        let n = tris.len();
        Self::build_rec(&mut tris, 0, n, &mut nodes);
        let root_box = nodes[0].bbox;
        Self { tris, nodes, bbox_min: root_box.min, bbox_max: root_box.max }
    }

    fn build_rec(tris: &mut [Tri], start: usize, end: usize, nodes: &mut Vec<Node>) -> u32 {
        let my_idx = nodes.len() as u32;
        let mut bbox = Aabb::empty();
        let mut cbox = Aabb::empty();
        for t in &tris[start..end] {
            bbox.include_pt(t.a);
            bbox.include_pt(t.b);
            bbox.include_pt(t.c);
            let cen = [
                (t.a[0] + t.b[0] + t.c[0]) * (1.0 / 3.0),
                (t.a[1] + t.b[1] + t.c[1]) * (1.0 / 3.0),
                (t.a[2] + t.b[2] + t.c[2]) * (1.0 / 3.0),
            ];
            cbox.include_pt(cen);
        }
        let count = end - start;
        nodes.push(Node { bbox, left: start as u32, right: count as u32, is_leaf: true });
        if count <= 4 {
            return my_idx;
        }
        let ext = [cbox.max[0] - cbox.min[0], cbox.max[1] - cbox.min[1], cbox.max[2] - cbox.min[2]];
        let axis = if ext[0] >= ext[1] && ext[0] >= ext[2] {
            0
        } else if ext[1] >= ext[2] {
            1
        } else {
            2
        };
        if ext[axis] < 1e-9 {
            return my_idx;
        }
        let mid_val = 0.5 * (cbox.min[axis] + cbox.max[axis]);
        let mut i = start;
        let mut j = end;
        while i < j {
            let t = &tris[i];
            let c = (t.a[axis] + t.b[axis] + t.c[axis]) * (1.0 / 3.0);
            if c < mid_val {
                i += 1;
            } else {
                j -= 1;
                tris.swap(i, j);
            }
        }
        let mid = if i == start || i == end { (start + end) / 2 } else { i };
        let l = Self::build_rec(tris, start, mid, nodes);
        let r = Self::build_rec(tris, mid, end, nodes);
        let mut combined = Aabb::empty();
        combined.include_box(&nodes[l as usize].bbox);
        combined.include_box(&nodes[r as usize].bbox);
        nodes[my_idx as usize] = Node { bbox: combined, left: l, right: r, is_leaf: false };
        my_idx
    }

    /// Closest hit distance along `dir` (unit vector) within `[0, max_t]`.
    pub fn ray_closest(&self, orig: [f32; 3], dir: [f32; 3], max_t: f32) -> Option<f32> {
        if self.nodes.is_empty() { return None; }
        let inv_dir = [
            if dir[0].abs() > 1e-12 { 1.0 / dir[0] } else { 1e30 },
            if dir[1].abs() > 1e-12 { 1.0 / dir[1] } else { 1e30 },
            if dir[2].abs() > 1e-12 { 1.0 / dir[2] } else { 1e30 },
        ];
        let mut best = max_t;
        let mut hit = false;
        let mut stack = [0u32; 64];
        let mut sp = 1usize;
        stack[0] = 0;
        while sp > 0 {
            sp -= 1;
            let node = &self.nodes[stack[sp] as usize];
            if !node.bbox.intersect_ray(orig, inv_dir, best) { continue; }
            if node.is_leaf {
                let s = node.left as usize;
                let e = s + node.right as usize;
                for tri in &self.tris[s..e] {
                    if let Some(d) = ray_tri(orig, dir, tri, best) {
                        best = d;
                        hit = true;
                    }
                }
            } else {
                stack[sp] = node.left;
                stack[sp + 1] = node.right;
                sp += 2;
            }
        }
        if hit { Some(best) } else { None }
    }

    /// Count ray-mesh crossings along `dir` (with slightly perturbed irrational direction to avoid edge hits).
    fn ray_parity(&self, orig: [f32; 3], dir: [f32; 3]) -> bool {
        if self.nodes.is_empty() { return false; }
        let inv_dir = [1.0 / dir[0], 1.0 / dir[1], 1.0 / dir[2]];
        let mut hits = 0u32;
        let mut stack = [0u32; 64];
        let mut sp = 1usize;
        stack[0] = 0;
        while sp > 0 {
            sp -= 1;
            let node = &self.nodes[stack[sp] as usize];
            if !node.bbox.intersect_ray(orig, inv_dir, 1e20) { continue; }
            if node.is_leaf {
                let s = node.left as usize;
                let e = s + node.right as usize;
                for tri in &self.tris[s..e] {
                    if ray_tri(orig, dir, tri, 1e20).is_some() {
                        hits += 1;
                    }
                }
            } else {
                stack[sp] = node.left;
                stack[sp + 1] = node.right;
                sp += 2;
            }
        }
        (hits & 1) == 1
    }

    /// Watertight inside check using 3 non-axis-aligned rays (majority vote avoids edge/vertex degeneracies).
    pub fn is_inside(&self, p: [f32; 3]) -> bool {
        for k in 0..3 {
            if p[k] < self.bbox_min[k] || p[k] > self.bbox_max[k] {
                return false;
            }
        }
        let d0 = [0.9998477, 0.0131721, 0.0114893];
        let d1 = [0.0127319, 0.9998295, 0.0133671];
        let d2 = [0.0119421, 0.0137123, 0.9998346];
        let c = self.ray_parity(p, d0) as u8 + self.ray_parity(p, d1) as u8 + self.ray_parity(p, d2) as u8;
        c >= 2
    }

    /// Closest point on the mesh within `max_dist`.
    pub fn closest_point(&self, p: [f32; 3], max_dist: f32) -> Option<[f32; 3]> {
        if self.nodes.is_empty() { return None; }
        let mut best_d2 = max_dist * max_dist;
        let mut best_pt = [0.0f32; 3];
        let mut found = false;
        let mut stack = [0u32; 64];
        let mut sp = 1usize;
        stack[0] = 0;
        while sp > 0 {
            sp -= 1;
            let node = &self.nodes[stack[sp] as usize];
            if node.bbox.dist2_point(p) > best_d2 { continue; }
            if node.is_leaf {
                let s = node.left as usize;
                let e = s + node.right as usize;
                for tri in &self.tris[s..e] {
                    let q = closest_point_tri(p, tri);
                    let d = sub(p, q);
                    let d2 = dot(d, d);
                    if d2 < best_d2 {
                        best_d2 = d2;
                        best_pt = q;
                        found = true;
                    }
                }
            } else {
                let dl = self.nodes[node.left as usize].bbox.dist2_point(p);
                let dr = self.nodes[node.right as usize].bbox.dist2_point(p);
                // Push farther first so closer pops first
                if dl < dr {
                    if dr <= best_d2 { stack[sp] = node.right; sp += 1; }
                    if dl <= best_d2 { stack[sp] = node.left; sp += 1; }
                } else {
                    if dl <= best_d2 { stack[sp] = node.left; sp += 1; }
                    if dr <= best_d2 { stack[sp] = node.right; sp += 1; }
                }
            }
        }
        if found { Some(best_pt) } else { None }
    }

    /// Voxelize mesh into `kind` array (`x + nx * (y + ny * z)`), marking inside cells as 1 (BODY).
    /// Mesh coordinates are in cell-center units: cell `(x, y, z)` center is at `(x as f32, y as f32, z as f32)`.
    pub fn voxelize(&self, nx: usize, ny: usize, nz: usize, kind: &mut [u8]) -> usize {
        if self.tris.is_empty() { return 0; }
        let x0 = (self.bbox_min[0].floor() as isize - 1).clamp(0, nx as isize) as usize;
        let x1 = (self.bbox_max[0].ceil() as isize + 2).clamp(0, nx as isize) as usize;
        let y0 = (self.bbox_min[1].floor() as isize - 1).clamp(0, ny as isize) as usize;
        let y1 = (self.bbox_max[1].ceil() as isize + 2).clamp(0, ny as isize) as usize;
        let z0 = (self.bbox_min[2].floor() as isize - 1).clamp(0, nz as isize) as usize;
        let z1 = (self.bbox_max[2].ceil() as isize + 2).clamp(0, nz as isize) as usize;

        let stride_z = nx * ny;
        let hits: Vec<usize> = (z0..z1)
            .into_par_iter()
            .flat_map_iter(|z| {
                let mut local = Vec::new();
                for y in y0..y1 {
                    let base = y * nx + z * stride_z;
                    for x in x0..x1 {
                        if self.is_inside([x as f32, y as f32, z as f32]) {
                            local.push(base + x);
                        }
                    }
                }
                local
            })
            .collect();
        for &idx in &hits {
            kind[idx] = 1;
        }
        hits.len()
    }

    /// Build sparse near-wall arrays (`near_at`, `near_far` packed 7 u32/cell, `near_skin` vec4/cell).
    /// Also sets bit 3 (`NEAR = 8`) in `kind` for every fluid cell adjacent to any `BODY`/`ROAD`/`FLOOR`.
    pub fn build_near(
        &self,
        nx: usize,
        ny: usize,
        nz: usize,
        kind: &mut [u8],
        curved: bool,
    ) -> (Vec<u32>, Vec<u32>, Vec<[f32; 4]>) {
        let stride_z = nx * ny;
        // Identify all non-solid cells adjacent to any solid/road/floor (bits 0..1 != 0)
        let near_indices: Vec<u32> = (0..nz)
            .into_par_iter()
            .flat_map_iter(|z| {
                let mut local = Vec::new();
                for y in 0..ny {
                    let row = y * nx + z * stride_z;
                    for x in 0..nx {
                        let idx = row + x;
                        if (kind[idx] & 3) != 0 {
                            continue;
                        }
                        let mut touches = false;
                        'outer: for dx in -1isize..=1 {
                            let ax = (x as isize + dx).rem_euclid(nx as isize) as usize;
                            for dy in -1isize..=1 {
                                let ay = (y as isize + dy).rem_euclid(ny as isize) as usize;
                                for dz in -1isize..=1 {
                                    let az = (z as isize + dz).rem_euclid(nz as isize) as usize;
                                    if (kind[ax + ay * nx + az * stride_z] & 3) != 0 {
                                        touches = true;
                                        break 'outer;
                                    }
                                }
                            }
                        }
                        if touches {
                            local.push(idx as u32);
                        }
                    }
                }
                local
            })
            .collect();

        for &idx in &near_indices {
            kind[idx as usize] |= 8;
        }

        let m = near_indices.len();
        if m == 0 {
            return (Vec::new(), Vec::new(), Vec::new());
        }

        let results: Vec<([u32; 7], [f32; 4])> = near_indices
            .par_iter()
            .map(|&idx_u32| {
                let idx = idx_u32 as usize;
                let x = idx % nx;
                let t = idx / nx;
                let y = t % ny;
                let z = t / ny;
                let mut far_bytes = [0u8; 28];
                let mut skin = [0.0f32; 4];

                if curved && !self.tris.is_empty() {
                    let here = [x as f32, y as f32, z as f32];
                    for q in 0usize..27 {
                        let cx = (q / 9) as isize - 1;
                        let cy = ((q / 3) % 3) as isize - 1;
                        let cz = (q % 3) as isize - 1;
                        let ax = x as isize + cx;
                        let ay = y as isize + cy;
                        let az = z as isize + cz;
                        if ax < 0 || ay < 0 || az < 0 || ax >= nx as isize || ay >= ny as isize || az >= nz as isize {
                            continue;
                        }
                        let nidx = ax as usize + ay as usize * nx + az as usize * stride_z;
                        if (kind[nidx] & 3) != 1 {
                            continue;
                        }
                        let len = ((cx * cx + cy * cy + cz * cz) as f32).sqrt();
                        let dir = [cx as f32 / len, cy as f32 / len, cz as f32 / len];
                        let way = match self.ray_closest(here, dir, 1.01 * len) {
                            Some(dist) => dist / len,
                            None => 0.5,
                        };
                        far_bytes[q] = (way.clamp(0.02, 1.0) * 255.0) as u8;
                    }
                    if let Some(pt) = self.closest_point(here, 3.0) {
                        let gap = sub(here, pt);
                        let dist = dot(gap, gap).sqrt();
                        if dist > 0.02 {
                            skin = [gap[0] / dist, gap[1] / dist, gap[2] / dist, dist];
                        }
                    }
                }

                let mut packed = [0u32; 7];
                for w in 0..7 {
                    packed[w] = u32::from_le_bytes([
                        far_bytes[w * 4],
                        far_bytes[w * 4 + 1],
                        far_bytes[w * 4 + 2],
                        far_bytes[w * 4 + 3],
                    ]);
                }
                (packed, skin)
            })
            .collect();

        let mut near_far = Vec::with_capacity(m * 7);
        let mut near_skin = Vec::with_capacity(m);
        for (p, s) in results {
            near_far.extend_from_slice(&p);
            near_skin.push(s);
        }
        (near_indices, near_far, near_skin)
    }
}
