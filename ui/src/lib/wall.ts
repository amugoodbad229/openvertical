/** Draws every simulation of a run at once: one graphics device for any number of panes. Browsers allow about sixteen WebGL pictures on a page; this needs one. */
import { decode, type Volume } from "./inspection.ts";
export { inspect } from "./inspection.ts";
import { Ray, Triangle, Vector2, AmbientLight, Box3, BufferAttribute, BufferGeometry, DataTexture, DirectionalLight, DoubleSide, LinearFilter, Mesh, PerspectiveCamera, Scene, SRGBColorSpace, Vector3 } from "three";
import { CanvasTarget, MeshBasicNodeMaterial, MeshStandardNodeMaterial, WebGPURenderer } from "three/webgpu";
import { attribute, Fn, mix, normalLocal, positionLocal, texture, uniform, vec2 } from "three/tsl";

/** What a simulation says about its picture (ovfield.py). */
export interface Fact { name: string; unit: string; low: number; high: number; times: number[]; note: string; tool?: string; method?: string; magnify?: number; shapes?: boolean; fastest?: number; colors?: string[]; around?: number[] | null }
/** A surface with a shape of its own in one moment, as in the file: place, value, normal, shade and velocity of every point in `step` bytes. Older files have twelve, without the last. */
export interface Shape { step: number; data: Uint16Array; ways: Int8Array; order: Uint32Array; start: number[]; size: number[] }
export interface Field { volume?: Volume; fact: Fact; points: Float32Array; normals: Float32Array; order: Uint32Array; values: Float32Array[]; moves: Float32Array[]; shapes: Shape[];
  /** Pictures the solver has drawn itself: one for every time, then the last moment from all round. */
  film: Uint8Array<ArrayBuffer>[] }
/** How everybody looks at their picture: turned and brought closer from where it starts. */
export interface Look { turn: number; tilt: number; zoom: number }
export const LOOK: Look = { turn: 0, tilt: 0, zoom: 1 };

/** Domain-standard researcher colormaps: ParaView Coolwarm for signed fields, Inferno for thermal, FEA Rainbow for stress/deflection, CFD Turbo for Mach/velocity/pressure, and Viridis fallback. */
const RAMPS = {
  amount: ["#3b528b", "#2c728e", "#21918c", "#28ae80", "#5ec962", "#addc30", "#fde725"],
  signed: ["#2166ac", "#67a9cf", "#d8dce2", "#ef8a62", "#b2182b"],
  thermal: ["#3d2180", "#822470", "#d44945", "#f89712", "#faee78"],
  fea: ["#1d4ed8", "#0284c7", "#10b981", "#eab308", "#ef4444"],
  cfd: ["#242982", "#1e6bd6", "#1cb8e0", "#2de094", "#a8ee3b", "#f8a623", "#dc3414"],
};
const isSigned = (low: number, high: number) => low < 0 && high > 0 && Math.min(-low, high) > 0.05 * (high - low);
export const ramp = (low: number, high: number, name = "", unit = "") => {
  if (isSigned(low, high)) return RAMPS.signed;
  const n = name.toLowerCase(), u = unit.trim().toLowerCase();
  if (/temp|heat|thermal/.test(n) || u === "k" || u === "°c" || u === "c") return RAMPS.thermal;
  if (/stress|strain|deflect|displace|mode/.test(n) || u === "mpa" || u === "gpa" || u === "mm") return RAMPS.fea;
  if (/mach|speed|vel|flow|press|cp/.test(n) || u === "m/s" || u === "pa" || u === "kpa") return RAMPS.cfd;
  return RAMPS.amount;
};
/** Clean physical quantity name without solver prefixes or inline formulas. */
export const cleanQuantity = (name: string) => {
  const s = name
    .replace(/\b(hypersonic|supersonic|transonic|dsmc|cfd|fea|rans|les|lbm|xlb)\b/gi, "")
    .replace(/\b(dCD\/dn|dCL\/dn|on the vortices)\b/gi, "")
    .replace(/\bwing bend\b/gi, "")
    .replace(/\s+/g, " ")
    .trim();
  if (!s) return name.trim();
  if (/^mach$/i.test(s)) return "Mach Number";
  if (/^flow speed$/i.test(s)) return "Flow Speed";
  return s[0].toUpperCase() + s.slice(1);
};
/** Zero has to be in the middle of a scale that goes both ways, and an amount that almost starts at zero does so there. */
export const span = (low: number, high: number): [number, number] => { const most = Math.max(-low, high); return isSigned(low, high) ? [-most, most] : [low > 0 && low < 0.05 * high ? 0 : low, high > low ? high : low + 1]; };

export function read(file: ArrayBuffer): Field {
  const view = new DataView(file), size = view.getUint32(12, true);
  const doc = JSON.parse(new TextDecoder().decode(new Uint8Array(file, 20, size)));
  const start = 28 + size;
  // The GLB owns the bytes for the lifetime of this field. Only the selected JPEG needs a Blob.
  const part = (i: number) => {
    const { byteOffset = 0, byteLength } = doc.bufferViews[i];
    if (!Number.isSafeInteger(byteOffset) || byteOffset < 0 || !Number.isSafeInteger(byteLength) || byteLength < 0) throw new Error("Invalid field buffer");
    return new Uint8Array(file, start + byteOffset, byteLength);
  };
  const take = (i: number) => part(doc.accessors[i].bufferView);
  const floats = (i: number) => { const v = take(i); return new Float32Array(file, v.byteOffset, v.byteLength / 4); };
  const indicesOf = (i: number) => { const v = take(i); return new Uint32Array(file, v.byteOffset, v.byteLength / 4); };
  const { attributes, indices } = doc.meshes[0].primitives[0];
  const shapes = (doc.nodes as { mesh: number; translation: number[]; scale: number[] }[]).slice(1).map((node): Shape => {
    const own = doc.meshes[node.mesh].primitives[0], data = take(own.attributes.POSITION);
    const step = doc.bufferViews[doc.accessors[own.attributes.POSITION].bufferView].byteStride ?? 12;
    return { step, data: new Uint16Array(file, data.byteOffset, data.byteLength / 2), ways: new Int8Array(file, data.byteOffset, data.byteLength), order: indicesOf(own.indices), start: node.translation, size: node.scale };
  });
  const fact = doc.asset.extras.field as Fact;
  const each = (name: string) => fact.times.map((_, i) => attributes[`${name}_${i}`]).filter((i) => i !== undefined).map(floats);
  const film = ((doc.images ?? []) as { bufferView: number }[]).map((i) => part(i.bufferView));
  const { times, around } = fact, values = each("_FIELD"), moves = each("_MOVE");
  const frames = around ? (around.length - 1) * around[0] : 0;
  if (!times.length || times.some((t, i) => !Number.isFinite(t) || (i > 0 && t < times[i - 1])) ||
    (around && (around.length < 2 || !Number.isInteger(around[0]) || around[0] < 1)) ||
    (film.length ? film.length - frames : shapes.length || values.length) !== times.length ||
    (moves.length && moves.length !== times.length)) throw new Error("Incomplete simulation samples");
  const volume = doc.asset.extras.field.volume ? decode(doc.asset.extras.field.volume, part) : undefined;
  return { volume, fact, points: floats(attributes.POSITION), normals: floats(attributes.NORMAL), order: indicesOf(indices), values, moves, shapes, film };
}

/** Use the actual sampling times. A shortened final solver step need not match the others. */
export function interval(times: number[], at: number) {
  const last = times.length - 1, t = times[0] + (times[last] - times[0]) * Math.min(1, Math.max(0, at));
  let i = 0, j = last;
  while (j - i > 1) {
    const mid = (i + j) >>> 1;
    if (times[mid] <= t) i = mid;
    else j = mid;
  }
  const k = times[j] > times[i] ? (t - times[i]) / (times[j] - times[i]) : 0;
  return { i, j, k, t, nearest: k < 0.5 ? i : j };
}

export function sampleStep(times: number[], at: number, direction: number) {
  const last = times.length - 1, duration = times[last] - times[0];
  if (!(duration > 0)) return 0;
  const { i, j, k } = interval(times, at);
  const next = direction < 0 ? (k < 1e-6 ? i - 1 : i) : (k > 1 - 1e-6 ? j + 1 : j);
  return (times[Math.max(0, Math.min(last, next))] - times[0]) / duration;
}

/** Which picture of a film is seen: the one at `at`, or with a look the last moment from the side that is nearest to it. */
export function taken({ times, around }: Fact, at: number, look?: Look) {
  if (!look || !around) return interval(times, at).nearest;
  const [many, ...tilts] = around, off = tilts.map((t) => Math.abs(t - FILMED.tilt - look.tilt)), side = Math.round((look.turn / 2 / Math.PI) * many);
  return times.length + off.indexOf(Math.min(...off)) * many + (((side % many) + many) % many);
}
/** Where a film is taken from (ovair.py). */
const FILMED = { turn: -0.6, tilt: 0.4 };

/** What a picture is framed on: the body, and as much behind it as shows what it does to the air. */
export function frame({ points, shapes, moves }: Field): [number[], number[]] {
  const low = [Infinity, Infinity, Infinity], high = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < points.length; i++) { low[i % 3] = Math.min(low[i % 3], points[i]); high[i % 3] = Math.max(high[i % 3], points[i]); }
  // Everywhere it goes: cloth that falls ends far from where it began.
  for (const move of moves) for (let i = 0; i < points.length; i++) { low[i % 3] = Math.min(low[i % 3], points[i] + move[i]); high[i % 3] = Math.max(high[i % 3], points[i] + move[i]); }
  const last = shapes.at(-1), long = Math.max(...high.map((v, i) => v - low[i]));
  if (last) for (let i = 0; i < 3; i++) {
    const [a, b] = [low[i], high[i]];
    low[i] = Math.min(a, Math.max(last.start[i], a - 0.1 * long));
    high[i] = Math.max(b, Math.min(last.start[i] + last.size[i], b + (i ? 0.1 : 1.2) * long));
  }
  return [low, high];
}

/** Which way a surface faces once it has moved. Points that a sharp edge splits stay apart, as they were. */
export function facing({ points, order }: Pick<Field, "points" | "order">, move: Float32Array) {
  const at = points.map((p, i) => p + move[i]), out = new Float32Array(points.length);
  for (let t = 0; t < order.length; t += 3) {
    const [a, b, c] = [order[t] * 3, order[t + 1] * 3, order[t + 2] * 3];
    const ux = at[b] - at[a], uy = at[b + 1] - at[a + 1], uz = at[b + 2] - at[a + 2], vx = at[c] - at[a], vy = at[c + 1] - at[a + 1], vz = at[c + 2] - at[a + 2];
    const x = uy * vz - uz * vy, y = uz * vx - ux * vz, z = ux * vy - uy * vx;
    for (const i of [a, b, c]) { out[i] += x; out[i + 1] += y; out[i + 2] += z; }
  }
  for (let i = 0; i < out.length; i += 3) {
    const long = Math.hypot(out[i], out[i + 1], out[i + 2]) || 1;
    for (let k = 0; k < 3; k++) out[i + k] /= long;
  }
  return out;
}

const maps = new Map<string[], DataTexture>();
function map(colors: string[]) {
  const old = maps.get(colors);
  if (old) return old;
  const rgb = colors.map((c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16))), n = 256, data = new Uint8Array(n * 4);
  for (let i = 0; i < n; i++) {
    const at = (i / (n - 1)) * (rgb.length - 1), k = Math.min(rgb.length - 2, Math.floor(at));
    for (let c = 0; c < 3; c++) data[i * 4 + c] = rgb[k][c] + (rgb[k + 1][c] - rgb[k][c]) * (at - k);
    data[i * 4 + 3] = 255;
  }
  const made = new DataTexture(data, n, 1);
  Object.assign(made, { colorSpace: SRGBColorSpace, minFilter: LinearFilter, magFilter: LinearFilter, needsUpdate: true });
  maps.set(colors, made);
  return made;
}

/** One pane: its own scene, camera and canvas. */
export class Pane {
  look = LOOK;
  /** Where in its times it stands, 0 to 1. */
  at = 0;
  /** A film shows its last moment from the side it was turned to, until time goes on. */
  turned = false;
  /** The picture of a film that is on its way. */
  private coming: Promise<ImageBitmap> | null = null;
  private projected = "";
  /** Higher DPI when zoomed into a single pane for crisp fine-mesh inspection. */
  highRes = false;
  visible = true;
  private scene = new Scene();
  private camera = new PerspectiveCamera(28, 1, 0.001, 100);
  private low = uniform(0);
  private high = uniform(1);
  private field: Field | null = null;
  private mesh: Mesh<BufferGeometry, MeshStandardNodeMaterial | MeshBasicNodeMaterial> | null = null;
  /** The body in the middle of surfaces that change their shape. */
  private body: Mesh<BufferGeometry, MeshStandardNodeMaterial> | null = null;
  private shown = -1;
  /** Seconds between the moment that is shown and the surface it is made of. */
  private since = uniform(0);
  private middle = new Vector3();
  private reach = 1;
  private isFlat = false;
  private flatSize: [number, number] = [1, 1];
  private home = { turn: 0.75, tilt: 0.45 };
  private target: CanvasTarget | null = null;
  private dirty = true;
  private colors: string[] = [];
  /** Takes movement back that was drawn larger than in the other panes. */
  private less = uniform(1);
  private blend = uniform(0);
  private samples = [0, 1];
  readonly canvas: HTMLCanvasElement;
  constructor(canvas: HTMLCanvasElement) {
    this.canvas = canvas;
    const sun = new DirectionalLight("#fff", 1.5), back = new DirectionalLight("#fff", 0.5);
    sun.position.set(-0.45, 0.75, 0.8); back.position.set(0.9, -0.1, 0.45);
    this.camera.add(sun, back, sun.target, back.target);
    this.scene.add(new AmbientLight("#fff", 1.7), this.camera);
  }
  /** Intersect the displayed positions, including the same deformation and time blend as the shader. */
  probe(clientX:number, clientY:number) {
    const f=this.field;
    if(!f || f.film.length || f.shapes.length) return null;
    const rect=this.canvas.getBoundingClientRect();
    const ndc=new Vector2((clientX-rect.left)*2/rect.width-1,1-(clientY-rect.top)*2/rect.height);
    const origin=this.camera.position.clone();
    const ray=new Ray(origin,new Vector3(ndc.x,ndc.y,0.5).unproject(this.camera).sub(origin).normalize());
    const {i,j,k}=interval(f.fact.times,this.at);
    const mixAt=(a:Float32Array[],idx:number)=>a[i][idx]+(a[j][idx]-a[i][idx])*k;
    const vertex=(v:Vector3,id:number)=>{
      v.fromArray(f.points,3*id);
      if(f.moves.length)for(let a=0;a<3;a++)v.setComponent(a,v.getComponent(a)+this.less.value*mixAt(f.moves,id*3+a));
    };
    const a=new Vector3(), b=new Vector3(), c=new Vector3(), hit=new Vector3(), weights=new Vector3();
    let best=Infinity, result=null;
    for(let t=0;t<f.order.length;t+=3){
      const x=f.order[t], y=f.order[t+1], z=f.order[t+2];
      vertex(a,x);vertex(b,y);vertex(c,z);
      if(!ray.intersectTriangle(a,b,c,false,hit))continue;
      const distance=hit.distanceToSquared(origin);
      if(distance>=best || !Triangle.getBarycoord(hit,a,b,c,weights))continue;
      best=distance;
      result={point:hit.clone(),value:weights.x*mixAt(f.values,x)+weights.y*mixAt(f.values,y)+weights.z*mixAt(f.values,z)};
    }
    return result;
  }
  show(field: Field, [low, high]: [number, number], colors: string[], less = 1) {
    this.low.value = low; this.high.value = high; this.less.value = less;
    if (field !== this.field || colors !== this.colors) {
      this.clear();
      this.colors = colors;
      this.field = field;
      this.dirty = true;
      if (field.film.length) return;
      const shape = new BufferGeometry(), { shapes } = field;
      // Room for the largest moment: the others use a part of it.
      const room = Math.max(0, ...shapes.map((s) => (s.data.length * 2) / s.step)), corners = Math.max(0, ...shapes.map((s) => s.order.length));
      shape.setAttribute("position", new BufferAttribute(room ? new Float32Array(room * 3) : field.points, 3));
      shape.setAttribute("normal", new BufferAttribute(room ? new Float32Array(room * 3) : field.moves.length ? facing(field, field.moves[0]) : field.normals, 3));
      shape.setAttribute("amount", new BufferAttribute(room ? new Float32Array(room) : field.values[0], 1));
      if (room) {
        shape.setAttribute("shade", new BufferAttribute(new Float32Array(room), 1));
        shape.setAttribute("drift", new BufferAttribute(new Float32Array(room * 3), 3));
      } else {
        this.samples = [0, 1];
        if (field.values.length > 1) shape.setAttribute("nextAmount", new BufferAttribute(field.values[1], 1));
        if (field.moves.length) shape.setAttribute("moved", new BufferAttribute(field.moves[0], 3));
        if (field.moves.length > 1) {
          shape.setAttribute("nextMove", new BufferAttribute(field.moves[1], 3));
          shape.setAttribute("nextNormal", new BufferAttribute(facing(field, field.moves[1]), 3));
        }
      }
      shape.setIndex(new BufferAttribute(room ? new Uint32Array(corners) : field.order, 1));
      if (room) {
        const still = new BufferGeometry();
        still.setAttribute("position", new BufferAttribute(field.points, 3));
        still.setAttribute("normal", new BufferAttribute(field.normals, 3));
        still.setIndex(new BufferAttribute(field.order, 1));
        this.body = new Mesh(still, new MeshStandardNodeMaterial({ color: "#8d949d", roughness: 0.7, metalness: 0, side: DoubleSide }));
        this.scene.add(this.body);
      }
      const [near, far] = frame(field), box = new Box3(new Vector3(...near), new Vector3(...far)), size = box.getSize(new Vector3());
      box.getCenter(this.middle);
      this.reach = size.length() / 2 || 1;
      // A slice is looked at straight on, whichever way it lies, and drawn unlit so colors match the colorbar exactly.
      const thin = 0.01 * size.length();
      if (size.z < thin) {
        this.isFlat = true; this.flatSize = [size.x, size.y]; this.home = { turn: 0, tilt: 0 };
      } else if (size.x < thin) {
        this.isFlat = true; this.flatSize = [size.z, size.y]; this.home = { turn: Math.PI / 2, tilt: 0 };
      } else if (size.y < thin) {
        this.isFlat = true; this.flatSize = [size.x, size.z]; this.home = { turn: 0, tilt: 1.55 };
      } else {
        this.isFlat = false; this.flatSize = [1, 1]; this.home = room ? FILMED : { turn: 0.75, tilt: 0.45 };
      }
      const paint = this.isFlat && !room
        ? new MeshBasicNodeMaterial({ side: DoubleSide })
        : new MeshStandardNodeMaterial({ roughness: room ? 0.38 : 0.85, metalness: 0, side: DoubleSide });
      const first = attribute<"float">("amount", "float");
      const value = shape.hasAttribute("nextAmount") ? mix(first, attribute<"float">("nextAmount", "float"), this.blend) : first;
      const amount = value.sub(this.low).div(this.high.sub(this.low)).clamp(0.002, 0.998);
      const color = texture(map(colors), vec2(amount, 0.5));
      paint.colorNode = room ? color.mul(attribute<"float">("shade", "float").oneMinus()) : color;
      if (room) paint.positionNode = positionLocal.add(attribute<"vec3">("drift", "vec3").mul(this.since));
      else if (field.moves.length) {
        const move = attribute<"vec3">("moved", "vec3");
        const delta = field.moves.length > 1 ? mix(move, attribute<"vec3">("nextMove", "vec3"), this.blend) : move;
        const place = positionLocal.add(delta.mul(this.less));
        paint.positionNode = this.isFlat || field.moves.length < 2 ? place : Fn(() => {
          normalLocal.assign(mix(attribute<"vec3">("normal", "vec3"), attribute<"vec3">("nextNormal", "vec3"), this.blend).normalize());
          return place;
        })();
      }
      this.mesh = new Mesh(shape, paint);
      this.mesh.frustumCulled = false;
      this.scene.add(this.mesh);
    }
    this.dirty = true;
  }
  clear() {
    for (const mesh of [this.mesh, this.body]) if (mesh) { this.scene.remove(mesh); mesh.geometry.dispose(); mesh.material.dispose(); }
    this.mesh = this.body = this.field = null; this.shown = -1;
    this.coming = null; this.projected = "";
  }
  touch() { this.dirty = true; }
  seek(at: number, turned = false) {
    this.at = at; this.turned = turned;
    if (this.field && (this.field.fact.times.length > 1 || this.field.fact.around)) this.touch();
  }
  /** The moment between two that were computed. */
  private pose(field: Field, mesh: Mesh) {
    const { times } = field.fact, { i, j, k, t, nearest } = interval(times, this.at);
    if (field.shapes.length) {
      this.since.value = t - times[nearest];
      return this.turnTo(field, mesh.geometry, nearest);
    }
    if (i === j) return;
    // Even/odd samples use fixed GPU slots. Crossing a sample boundary only replaces one.
    this.blend.value = i % 2 ? 1 - k : k;
    for (const index of [i, j]) {
      const slot = index % 2;
      if (this.samples[slot] === index) continue;
      this.samples[slot] = index;
      const amount = mesh.geometry.getAttribute(slot ? "nextAmount" : "amount") as BufferAttribute;
      amount.array = field.values[index]; amount.needsUpdate = true;
      if (field.moves.length) {
        const move = mesh.geometry.getAttribute(slot ? "nextMove" : "moved") as BufferAttribute;
        move.array = field.moves[index]; move.needsUpdate = true;
        const normal = mesh.geometry.getAttribute(slot ? "nextNormal" : "normal") as BufferAttribute;
        normal.array = facing(field, field.moves[index]); normal.needsUpdate = true;
      }
    }
  }
  /** There is nothing between two shapes, so it is always the nearest one, carried along by its own air. */
  private turnTo({ fact, shapes }: Field, geometry: BufferGeometry, which: number) {
    if (which === this.shown) return;
    this.shown = which;
    const { step, data, ways, order, start, size } = shapes[which], n = (data.length * 2) / step, index = geometry.index as BufferAttribute;
    const [place, normal, amount, shade, move] = ["position", "normal", "amount", "shade", "drift"].map((k) => geometry.getAttribute(k) as BufferAttribute);
    for (let i = 0; i < n; i++) {
      for (let c = 0; c < 3; c++) {
        place.array[i * 3 + c] = start[c] + (data[(i * step) / 2 + c] / 65535) * size[c];
        normal.array[i * 3 + c] = ways[i * step + 8 + c] / 127;
        move.array[i * 3 + c] = step > 12 ? (ways[i * step + 12 + c] / 127) * (fact.fastest ?? 0) : 0;
      }
      amount.array[i] = fact.low + (data[(i * step) / 2 + 3] / 65535) * (fact.high - fact.low);
      shade.array[i] = ways[i * step + 11] / 127;
    }
    index.array.set(order);
    geometry.setDrawRange(0, order.length);
    for (const a of [place, normal, amount, shade, move, index]) {
      a.clearUpdateRanges();
      a.addUpdateRange(0, a === index ? order.length : n * a.itemSize);
      a.needsUpdate = true;
    }
  }
  private project({ film, fact }: Field, w: number, h: number) {
    if (this.coming) return;
    this.dirty = false;
    const index = taken(fact, this.at, this.turned ? this.look : undefined);
    const dense = Math.min(2, window.devicePixelRatio), width = Math.round(w * dense), height = Math.round(h * dense);
    const zoom = Math.max(1, this.look.zoom), key = [index, width, height, zoom].join("/");
    if (key === this.projected) return;
    const pending = this.coming = createImageBitmap(new Blob([film[index]], { type: "image/jpeg" }));
    void pending.then((image) => {
      try {
        if (this.coming !== pending || !this.visible) return;
        const copy = this.canvas.getContext("2d");
        if (!copy) return;
        if (this.canvas.width !== width) this.canvas.width = width;
        if (this.canvas.height !== height) this.canvas.height = height;
        const size = Math.min(width / image.width, height / image.height) * zoom, x = image.width * size, y = image.height * size;
        if (x < width || y < height) copy.clearRect(0, 0, width, height);
        copy.imageSmoothingQuality = "high";
        copy.drawImage(image, (width - x) / 2, (height - y) / 2, x, y);
        this.projected = key;
        this.canvas.removeAttribute("data-decode-error");
      } finally { image.close(); }
    }).catch(() => {
      if (this.coming !== pending) return;
      this.projected = key;
      this.canvas.getContext("2d")?.clearRect(0, 0, this.canvas.width, this.canvas.height);
      this.canvas.setAttribute("data-decode-error", "");
    }).finally(() => { if (this.coming === pending) this.coming = null; });
  }
  /** Draw the 3D/2D WebGPU scene at an explicit pixel size (used for both live draw and high-res PNG snapshots). */
  private renderAt(wall: Wall, w: number, h: number, dense: number) {
    if (!this.mesh || !this.field || !wall.renderer) return;
    this.pose(this.field, this.mesh);
    const { turn, tilt, zoom } = this.look, a = this.home.turn + turn, b = Math.min(1.55, Math.max(-1.55, this.home.tilt + tilt));
    const half = Math.tan((this.camera.fov * Math.PI) / 360);
    let far: number;
    if (this.isFlat && Math.abs(turn) < 0.15 && Math.abs(tilt) < 0.15) {
      const fitH = this.flatSize[1] / (2 * half);
      const fitW = this.flatSize[0] / (2 * half * (w / h));
      far = (Math.max(fitH, fitW) * 1.06) / zoom;
    } else {
      far = (this.reach * 0.96) / Math.sin(Math.atan(half * Math.min(1, w / h))) / zoom;
    }
    this.camera.aspect = w / h; this.camera.near = far / 200; this.camera.far = far + this.reach * 4;
    this.camera.position.set(Math.sin(a) * Math.cos(b), Math.sin(b), Math.cos(a) * Math.cos(b)).multiplyScalar(far).add(this.middle);
    this.camera.lookAt(this.middle); this.camera.updateProjectionMatrix();
    const { renderer } = wall;
    if (wall.many) {
      if (!this.target) this.target = new CanvasTarget(this.canvas);
      renderer.setCanvasTarget(this.target); // first, or the depth of the last pane stays at the old size
      if (this.target.getPixelRatio() !== dense) this.target.setPixelRatio(dense);
      if (this.canvas.width !== Math.floor(w * dense) || this.canvas.height !== Math.floor(h * dense)) this.target.setSize(w, h, false);
      renderer.render(this.scene, this.camera);
      return;
    }
    // Without WebGPU one picture is drawn after the other and copied to its place.
    const [x, y] = [Math.round(w * dense), Math.round(h * dense)];
    renderer.setPixelRatio(1); renderer.setSize(x, y, false);
    renderer.render(this.scene, this.camera);
    if (this.canvas.width !== x || this.canvas.height !== y) { this.canvas.width = x; this.canvas.height = y; }
    const copy = this.canvas.getContext("2d");
    copy?.clearRect(0, 0, x, y); copy?.drawImage(renderer.domElement, 0, 0);
  }
  draw(wall: Wall) {
    if (!this.visible || !this.dirty || !this.field) return;
    const { clientWidth: w, clientHeight: h } = this.canvas;
    if (this.field.film.length && w && h) return this.project(this.field, w, h);
    if (!this.mesh || !w || !h || !wall.renderer) return;
    this.dirty = false;
    const dense = this.highRes ? Math.min(2.5, Math.max(2, window.devicePixelRatio * 1.25)) : Math.min(2, window.devicePixelRatio);
    this.renderAt(wall, w, h, dense);
  }
  /** Export a crisp publication-grade PNG snapshot with title, 5-tick colorbar, units, tool, and method metadata. */
  async snapshot(wall: Wall | null, title: string, low: number, high: number, colors: string[], ticks: string[], subtitle: string, details = ""): Promise<Blob | null> {
    if (!this.field) return null;
    const pad = 36, headerH = 58, footerH = details ? 116 : 92;
    let srcW = 1600, srcH = 1000;
    let bitmap: ImageBitmap | null = null;
    const prevW = this.canvas.clientWidth, prevH = this.canvas.clientHeight;
    try {
      if (this.field.film.length) {
        const idx = taken(this.field.fact, this.at, this.turned ? this.look : undefined);
        bitmap = await createImageBitmap(new Blob([this.field.film[idx]], { type: "image/jpeg" }));
        srcW = bitmap.width; srcH = bitmap.height;
      } else if (wall && this.mesh) {
        if (this.isFlat && this.flatSize[1] > 0) {
          const aspect = Math.min(2.4, Math.max(0.65, this.flatSize[0] / this.flatSize[1]));
          srcW = 1600;
          srcH = Math.round(srcW / aspect);
        }
        this.renderAt(wall, srcW, srcH, 1);
      }
      const out = document.createElement("canvas");
      out.width = srcW + pad * 2;
      out.height = srcH + headerH + footerH;
      const ctx = out.getContext("2d");
      if (!ctx) return null;
      ctx.fillStyle = "#151517";
      ctx.fillRect(0, 0, out.width, out.height);
      // Title
      ctx.fillStyle = "#f4f4f5";
      ctx.font = "600 22px 'Geist Variable', 'Segoe UI', system-ui, sans-serif";
      ctx.textBaseline = "middle";
      ctx.fillText(title, pad, headerH / 2);
      // Field image (native resolution, zero upscaling)
      if (bitmap) {
        ctx.drawImage(bitmap, pad, headerH, srcW, srcH);
      } else {
        ctx.drawImage(this.canvas, pad, headerH, srcW, srcH);
      }
      // 5-tick publication colorbar with crisp white tick lines
      const barY = headerH + srcH + 16, barX = pad, barW = srcW, barH = 14;
      if (colors.length >= 2) {
        const grad = ctx.createLinearGradient(barX, 0, barX + barW, 0);
        colors.forEach((c, i) => grad.addColorStop(i / (colors.length - 1), c));
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.roundRect(barX, barY, barW, barH, 7);
        ctx.fill();
      }
      ctx.font = "500 14px 'Geist Mono Variable', Consolas, monospace";
      const lastTick = Math.max(1, ticks.length - 1);
      ticks.forEach((lbl, i) => {
        const x = barX + (barW * i) / lastTick;
        if (i > 0 && i < lastTick) {
          ctx.fillStyle = "#f4f4f5";
          ctx.fillRect(Math.round(x) - 1, barY - 3, 2, barH + 6);
        }
        ctx.fillStyle = "#c8c8cd";
        ctx.textAlign = i === 0 ? "left" : i === lastTick ? "right" : "center";
        ctx.fillText(lbl, x, barY + barH + 18);
      });
      if (low < 0 && high > 0) {
        const zx = barX + (barW * -low) / (high - low);
        ctx.fillStyle = "#f4f4f5";
        ctx.fillRect(Math.round(zx) - 1, barY - 3, 2, barH + 6);
      }
      ctx.textAlign = "left";
      if (subtitle) {
        ctx.fillStyle = "#e4e4e7";
        ctx.font = "500 15px 'Geist Variable', 'Segoe UI', system-ui, sans-serif";
        ctx.fillText(subtitle, pad, barY + barH + 44);
      }
      if (details) {
        ctx.fillStyle = "#8a8a93";
        ctx.font = "400 13px 'Geist Variable', 'Segoe UI', system-ui, sans-serif";
        ctx.fillText(details, pad, barY + barH + 68);
      }
      return await new Promise<Blob | null>((resolve) => out.toBlob(resolve, "image/png"));
    } finally {
      bitmap?.close();
      if (!this.field.film.length && wall && prevW && prevH) {
        this.dirty = true;
        this.renderAt(wall, prevW, prevH, Math.min(2, window.devicePixelRatio));
      }
    }
  }
}

export class Wall {
  renderer: WebGPURenderer | null = null;
  /** Every pane is a picture of its own on the graphics card. */
  many = false;
  panes = new Set<Pane>();
  private frame = 0;
  private gone = false;
  constructor(before: (passed: number) => void) {
    const renderer = new WebGPURenderer({ antialias: true, alpha: true });
    void renderer.init().then(() => {
      if (this.gone) return renderer.dispose();
      this.renderer = renderer;
      this.many = (renderer.backend as { isWebGPUBackend?: boolean }).isWebGPUBackend === true;
      renderer.setClearColor(0, 0);
      let last = performance.now();
      const beat = (now: number) => {
        before(Math.min(0.1, (now - last) / 1000)); last = now;
        this.panes.forEach((p) => p.draw(this));
        this.frame = requestAnimationFrame(beat);
      };
      this.frame = requestAnimationFrame(beat);
    });
  }
  close() { this.gone = true; cancelAnimationFrame(this.frame); this.panes.forEach((p) => p.clear()); this.renderer?.dispose(); }
}
