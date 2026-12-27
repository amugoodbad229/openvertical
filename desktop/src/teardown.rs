//! Where every part goes when a model is taken apart. Coordinates are those of the model, y up.

use std::cmp::Ordering;

pub type Spot = [f32; 3];
/// What moves as one: a part, or the whole circuit board inside a product.
#[derive(Clone)]
pub struct Unit {
    pub key: String,
    /// What it is called where it lies, such as "10uF".
    pub label: String,
    /// Equal ones lie side by side under one name.
    pub same: String,
    pub min: Spot,
    pub max: Spot,
}
/// `turn` holds the columns of a rotation about the part's own middle, `at` where that middle ends up.
#[derive(Clone, Copy)]
pub struct Pose {
    pub at: Spot,
    pub turn: [Spot; 3],
}
#[derive(Clone, Copy, PartialEq, Default)]
pub enum Way {
    #[default]
    Together,
    Apart,
    Flat,
}

const STILL: [Spot; 3] = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]];

impl Unit {
    fn size(&self) -> Spot {
        [0, 1, 2].map(|i| self.max[i] - self.min[i])
    }
    pub fn middle(&self) -> Spot {
        [0, 1, 2].map(|i| (self.min[i] + self.max[i]) / 2.0)
    }
    /// The box around it in its new place.
    pub fn placed(&self, pose: &Pose) -> (Spot, Spot) {
        let s = self.size();
        let half = [0, 1, 2].map(|r| (0..3).map(|c| pose.turn[c][r].abs() * s[c]).sum::<f32>() / 2.0);
        ([0, 1, 2].map(|i| pose.at[i] - half[i]), [0, 1, 2].map(|i| pose.at[i] + half[i]))
    }
}

pub fn poses(units: &[Unit], way: Way, wide: f32) -> Vec<Pose> {
    match way {
        Way::Together => units.iter().map(|u| Pose { at: u.middle(), turn: STILL }).collect(),
        Way::Apart => apart(units),
        Way::Flat => flat(units, wide),
    }
}

fn largest(list: impl Iterator<Item = f32>) -> f32 {
    list.fold(f32::MIN, f32::max)
}

/// Lift everything off in the order it comes apart. The largest part stays; what lies under it goes down.
fn apart(units: &[Unit]) -> Vec<Pose> {
    if units.is_empty() {
        return Vec::new();
    }
    let area = |u: &Unit| u.size()[0] * u.size()[2];
    let most = largest(units.iter().map(area));
    let (low, high): (Vec<f32>, Vec<f32>) = units.iter().map(|u| (u.min[1], u.max[1])).unzip();
    let across = largest(units.iter().map(|u| u.size()[0].max(u.size()[2])));
    let tall = largest(high.iter().copied()) + largest(low.iter().map(|v| -v));
    let (gap, near) = ((across * 0.12).max(tall * 0.18), tall * 0.02);
    let wide: Vec<bool> = units.iter().map(|u| area(u) > most * 0.35).collect();
    // A wide part takes its place from its underside, a small one from its top: a screw belongs above the lid it goes through.
    let level = |i: usize| if wide[i] { low[i] } else { high[i] };
    let mut order: Vec<usize> = (0..units.len()).collect();
    order.sort_by(|a, b| level(*a).total_cmp(&level(*b)).then(wide[*b].cmp(&wide[*a])));
    let base = order.iter().copied().find(|i| wide[*i]).unwrap_or(order[0]);
    let mut shift = vec![0.0f32; units.len()];
    let over = |a: usize, b: usize| [0, 2].iter().all(|k| units[a].min[*k] < units[b].max[*k] && units[b].min[*k] < units[a].max[*k]);
    let mut done = vec![base];
    let mut below: Vec<usize> = (0..units.len()).filter(|i| *i != base && high[*i] <= low[base] + near).collect();
    below.sort_by(|a, b| high[*b].total_cmp(&high[*a]));
    for &i in &below {
        shift[i] = done.iter().filter(|d| **d == base || over(i, **d)).map(|d| low[*d] + shift[*d] - gap - high[i]).fold(0.0, f32::min);
        done.push(i);
    }
    for &i in &order {
        if done.contains(&i) {
            continue;
        }
        // Equal parts at one height, such as the screws of a lid, rise together.
        let alike: Vec<usize> = order.iter().copied().filter(|j| !done.contains(j) && units[*j].same == units[i].same && (low[*j] - low[i]).abs() < near.max(f32::MIN_POSITIVE)).collect();
        let rise = alike.iter().flat_map(|j| done.iter().filter(|d| !below.contains(*d) && (**d == base || over(*j, **d))).map(|d| high[*d] + shift[*d] + gap - low[*j]).collect::<Vec<_>>()).fold(0.0, f32::max);
        for j in alike {
            shift[j] = rise;
            done.push(j);
        }
    }
    units.iter().zip(shift).map(|(u, up)| { let [x, y, z] = u.middle(); Pose { at: [x, y + up, z], turn: STILL } }).collect()
}

struct Lying { unit: usize, w: f32, h: f32, d: f32, turn: [Spot; 3] }
/// A group is a small block of its own, as square as it gets.
struct Block { parts: Vec<Lying>, w: f32, d: f32, between: f32, columns: usize, wide: f32, deep: f32 }
struct Column { wide: f32, deep: f32, blocks: Vec<Block> }
struct Shelf { wide: f32, deep: f32, columns: Vec<Column> }

/// Lay every part on a table: thin side up, square to the edges, equal ones together. `wide` is the shape of the picture.
fn flat(units: &[Unit], wide: f32) -> Vec<Pose> {
    let mut groups: Vec<(&str, Vec<Lying>)> = Vec::new();
    for (unit, u) in units.iter().enumerate() {
        let s = u.size();
        let up = (0..3).min_by(|a, b| s[*a].total_cmp(&s[*b])).unwrap_or(1);
        // What lies already stays as it was designed, so its writing can be read. The rest is turned thin side up, longest side upright.
        let (mut turn, [mut w, h, mut d]) = match up {
            0 => ([[0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]], [s[1], s[0], s[2]]),
            2 => ([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]], [s[0], s[2], s[1]]),
            _ => (STILL, s),
        };
        if up != 1 && w > d * 1.02 {
            turn = turn.map(|[x, y, z]| [z, y, -x]);
            (w, d) = (d, w);
        }
        let one = Lying { unit, w, h, d, turn };
        match groups.iter_mut().find(|(same, _)| *same == u.same) {
            Some((_, group)) => group.push(one),
            None => groups.push((&u.same, vec![one])),
        }
    }
    let gap = groups.iter().flat_map(|(_, g)| g).map(|l| l.w * l.d).sum::<f32>().sqrt() * 0.07;
    let mut left: Vec<Block> = groups.into_iter().map(|(_, parts)| {
        let (w, d, between) = (largest(parts.iter().map(|p| p.w)), largest(parts.iter().map(|p| p.d)), gap * 0.4);
        let columns = ((parts.len() as f32 * d / w.max(1e-9)).sqrt().round() as usize).clamp(1, parts.len());
        let rows = parts.len().div_ceil(columns);
        Block { w, d, between, columns, wide: columns as f32 * (w + between) - between, deep: rows as f32 * (d + between) - between, parts }
    }).collect();
    left.sort_by(|a, b| b.deep.total_cmp(&a.deep).then_with(|| b.wide.partial_cmp(&a.wide).unwrap_or(Ordering::Equal)));
    // Room for the name below a narrow group, so that neighbours do not write over each other. Letters are about a hundredth of the picture wide.
    let table = (left.iter().map(|b| (b.wide + gap) * (b.deep + gap)).sum::<f32>() * wide).sqrt();
    for b in &mut left {
        let letters = units[b.parts[0].unit].label.chars().count().min(18) + if b.parts.len() > 1 { 3 } else { 0 };
        b.wide = b.wide.max(letters as f32 * table * 0.0135 - gap);
    }
    let total: f32 = left.iter().map(|b| (b.wide + gap) * (b.deep + gap)).sum();
    let line = left.first().map_or(0.0, |b| b.wide).max((total * wide).sqrt() * 1.05);
    // Rows of columns: under a short block goes the next one that still fits the depth of the row.
    let mut rows: Vec<Shelf> = Vec::new();
    while !left.is_empty() {
        let mut row = Shelf { deep: left[0].deep, wide: -gap, columns: Vec::new() };
        let mut n = 0;
        while n < left.len() {
            if !row.columns.is_empty() && row.wide + gap + left[n].wide > line {
                n += 1;
                continue;
            }
            let first = left.remove(n);
            let mut column = Column { wide: first.wide, deep: first.deep, blocks: vec![first] };
            let mut m = n;
            while m < left.len() {
                let next = &left[m];
                if column.deep + gap + next.deep <= row.deep * 1.001 && next.wide <= column.wide * 1.25 + gap && row.wide + gap + column.wide.max(next.wide) <= line {
                    let next = left.remove(m);
                    column.deep += gap + next.deep;
                    column.wide = column.wide.max(next.wide);
                    column.blocks.push(next);
                } else {
                    m += 1;
                }
            }
            row.wide += gap + column.wide;
            row.columns.push(column);
        }
        rows.push(row);
    }
    let mut out = vec![Pose { at: [0.0; 3], turn: STILL }; units.len()];
    let mut z = -(rows.iter().map(|r| r.deep + gap).sum::<f32>() - gap) / 2.0;
    for row in &rows {
        let mut x = -row.wide / 2.0;
        for column in &row.columns {
            let mut top = z + (row.deep - column.deep) / 2.0;
            for b in &column.blocks {
                let inner = b.columns as f32 * (b.w + b.between) - b.between;
                for (n, p) in b.parts.iter().enumerate() {
                    let (c, r) = ((n % b.columns) as f32, (n / b.columns) as f32);
                    out[p.unit] = Pose { at: [x + (column.wide - inner) / 2.0 + c * (b.w + b.between) + b.w / 2.0, p.h / 2.0, top + r * (b.d + b.between) + b.d / 2.0], turn: p.turn };
                }
                top += b.deep + gap;
            }
            x += column.wide + gap;
        }
        z += row.deep + gap;
    }
    out
}

/// One name for each group of equal parts, below it.
pub struct Label {
    pub words: String,
    pub count: usize,
    pub units: Vec<usize>,
    x: [f32; 2],
    z: f32,
}
impl Label {
    pub fn spot(&self) -> Spot {
        [(self.x[0] + self.x[1]) / 2.0, 0.0, self.z]
    }
}
pub fn labels(units: &[Unit], poses: &[Pose]) -> Vec<Label> {
    let mut out: Vec<(&str, Label)> = Vec::new();
    for (i, (u, pose)) in units.iter().zip(poses).enumerate() {
        let (min, max) = u.placed(pose);
        match out.iter_mut().find(|(same, _)| *same == u.same) {
            Some((_, l)) => {
                l.count += 1;
                l.units.push(i);
                l.x = [l.x[0].min(min[0]), l.x[1].max(max[0])];
                l.z = l.z.max(max[2]);
            }
            None => out.push((&u.same, Label { words: u.label.strip_suffix(" 1").unwrap_or(&u.label).to_owned(), count: 1, units: vec![i], x: [min[0], max[0]], z: max[2] })),
        }
    }
    out.into_iter().map(|(_, l)| l).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn unit(key: &str, min: Spot, max: Spot, same: &str) -> Unit {
        Unit { key: key.into(), label: key.into(), same: same.into(), min, max }
    }
    fn grip() -> Vec<Unit> {
        let mut out = vec![
            unit("Housing", [-24.0, 0.0, -42.0], [24.0, 17.0, 42.0], "Housing"), unit("Lid", [-24.0, 17.0, -42.0], [24.0, 19.4, 42.0], "Lid"),
            unit("Battery", [-15.0, 2.5, -35.0], [15.0, 7.5, -1.0], "Battery"), unit("Board", [-18.0, 4.7, 5.0], [18.0, 16.2, 29.0], "Board"), unit("Foot", [-3.0, -2.0, -3.0], [3.0, 0.0, 3.0], "Foot"),
        ];
        for (x, z) in [(-19.0, -37.0), (-19.0, 37.0), (19.0, -37.0), (19.0, 37.0)] {
            out.push(unit(&format!("Screw {}", out.len() - 4), [x - 2.1, 10.4, z - 2.1], [x + 2.1, 21.0, z + 2.1], "Screw"));
        }
        out
    }

    #[test]
    fn taken_apart_the_order_is_that_of_the_assembly() {
        let units = grip();
        let at: Vec<f32> = poses(&units, Way::Apart, 1.5).iter().zip(&units).map(|(p, u)| u.placed(p).0[1]).collect();
        let height = |key: &str| at[units.iter().position(|u| u.key == key).unwrap()];
        assert_eq!(height("Housing"), 0.0);
        assert!(height("Foot") < -2.0 && height("Battery") > 17.0 && height("Board") > 17.0);
        assert!(height("Lid") > height("Battery") && height("Lid") > height("Board") && height("Screw 4") > height("Lid"));
        assert_eq!(height("Screw 1"), height("Screw 4"));
    }

    #[test]
    fn laid_flat_every_part_lies_on_the_table_apart_from_the_others() {
        let units = grip();
        let poses = poses(&units, Way::Flat, 1.5);
        let at: Vec<(Spot, Spot)> = poses.iter().zip(&units).map(|(p, u)| u.placed(p)).collect();
        for (i, (min, max)) in at.iter().enumerate() {
            let s = [0, 1, 2].map(|k| max[k] - min[k]);
            assert!(min[1].abs() < 1e-4 && s[1] <= s[0].min(s[2]) + 1e-4, "{}", units[i].key);
            if units[i].same == "Screw" { assert!(s[2] > s[0]); }
            for (a, b) in &at[i + 1..] { assert!([0, 2].iter().any(|k| max[*k] <= a[*k] + 1e-4 || b[*k] <= min[*k] + 1e-4)); }
            let [x, y, z] = poses[i].turn;
            assert_eq!(x[0] * (y[1] * z[2] - y[2] * z[1]) - y[0] * (x[1] * z[2] - x[2] * z[1]) + z[0] * (x[1] * y[2] - x[2] * y[1]), 1.0); // no mirror image
        }
        let names = labels(&units, &poses);
        // Two small neighbours leave room for each other's names.
        let small = [unit("Lid screw M3x8", [0.0, 0.0, 0.0], [1.0, 1.0, 4.0], "a"), unit("Board screw M2x6", [0.0, 0.0, 0.0], [1.0, 1.0, 4.0], "b"), unit("Case", [0.0; 3], [60.0, 5.0, 40.0], "c")];
        let at = super::poses(&small, Way::Flat, 1.5);
        assert!((at[0].at[0] - at[1].at[0]).abs() > 7.0 || (at[0].at[2] - at[1].at[2]).abs() > 4.0);
        assert_eq!(names.iter().map(|l| (l.words.as_str(), l.count)).collect::<Vec<_>>(), [("Housing", 1), ("Lid", 1), ("Battery", 1), ("Board", 1), ("Foot", 1), ("Screw", 4)]);
        assert!(super::poses(&[], Way::Flat, 1.5).is_empty() && super::poses(&[], Way::Apart, 1.5).is_empty());
    }
}
