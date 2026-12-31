import { Component, Suspense, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { GizmoHelper, GizmoViewport, Html, OrbitControls, useGLTF } from "@react-three/drei";
import { AnimationMixer, Box3, DirectionalLight, Matrix4, PerspectiveCamera, Plane, Quaternion, Vector3, type AnimationClip, type EventDispatcher, type Mesh, type MeshStandardMaterial, type Object3D } from "three";
import { Contour, glass } from "@/components/studio/Contour";
import { LISTED, PartsPanel, useLit } from "@/components/studio/Parts";
import { Player, START, type Motion, type Playing } from "@/components/studio/Player";
import type { BuildFrame } from "@/lib/api";
import { ChevronLeft, ChevronRight, Download, LayoutBento, LayoutGrid, Package, Pause, Play, UnfoldVertical } from "@/lib/keyline";
import { apart, flat, placed, together, type Spot, type Unit, type Way } from "@/lib/teardown";

const NONE: Set<string> = new Set();
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
/** A part in several colours is several meshes under one name; three.js writes names with underscores and keeps the real one here. */
const named = (mesh: Object3D): string => mesh.userData.name ?? mesh.parent?.userData.name ?? (mesh.name || mesh.uuid);
const isGhost = (name: string) => name.startsWith("Reference ");
const isCopper = (name: string) => {
  const n = name.toLowerCase();
  return [".cu", "copper", "trace", "pad", "via"].some((s) => n.includes(s));
};
/** The circuit board a part belongs to, when several files were joined. */
const boardOf = (node: Object3D): string | undefined => {
  for (let up: Object3D | null = node; up; up = up.parent) {
    if (!up.userData.file) continue;
    if (up.userData.file !== "pcb.glb") { let populated = false; up.traverse((n) => { populated ||= !!n.userData.reference; }); if (!populated) return; }
    const name = named(up);
    return name === "pcb" ? "Circuit board" : name;
  }
};

/** A path or a block that is still being made: from each moment on, how many of its corners are there. */
interface Growing { mesh: Mesh; at: number[]; count: number[] }
const grown = ({ at, count }: Growing, now: number) => {
  let low = 0, high = at.length;
  while (low < high) { const half = (low + high) >> 1; if (at[half] <= now + 1e-6) low = half + 1; else high = half; }
  return low ? count[low - 1] : 0;
};

interface Rest { mesh: Mesh; world: Matrix4; back: Matrix4 }
interface Piece extends Unit { rests: Rest[] }

/** The parts as they come apart: a populated board stays whole inside a product, and comes apart when it is looked at alone. */
function pieces(scene: Object3D): Piece[] {
  scene.updateMatrixWorld(true);
  const found = new Map<string, Piece>(), box = new Box3();
  scene.traverse((node) => {
    const mesh = node as Mesh;
    if (!mesh.isMesh || isGhost(named(mesh))) return;
    // Kept on the mesh, because moving the parts changes what could be read later.
    const rest = (mesh.userData.rest ??= { mesh, world: mesh.matrixWorld.clone(), back: (mesh.parent as Object3D).matrixWorld.clone().invert() }) as Rest;
    const facts = mesh.userData.reference ? mesh.userData : mesh.parent?.userData ?? {};
    const board = boardOf(mesh), key = board ?? named(mesh);
    mesh.geometry.boundingBox ?? mesh.geometry.computeBoundingBox();
    box.copy(mesh.geometry.boundingBox as Box3).applyMatrix4(rest.world);
    const old = found.get(key);
    if (old) {
      old.rests.push(rest);
      for (const i of [0, 1, 2] as const) { old.min[i] = Math.min(old.min[i], box.min.getComponent(i)); old.max[i] = Math.max(old.max[i], box.max.getComponent(i)); }
    } else found.set(key, { key, label: !board && facts.value ? String(facts.value) : key, same: !board && facts.reference ? `${facts.value} ${facts.footprint}` : "", min: box.min.toArray() as Spot, max: box.max.toArray() as Spot, rests: [rest] });
  });
  return [...found.values()].map((p) => ({ ...p, same: p.same || p.key.replace(/[\s_-]*\(?\d+\)?$/, "") + p.max.map((v, i) => (v - p.min[i]).toPrecision(2)).sort().join() }));
}

const ease = (t: number) => (t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2);
interface Flight { from: { at: Vector3; turn: Quaternion }; to: { at: Vector3; turn: Quaternion }; now: { at: Vector3; turn: Quaternion }; wait: number }

/** A floor or a table under everything else: it does not count for how near the view is. */
const isFloor = (one: Box3, all: Box3) => { const a = one.getSize(new Vector3()), b = all.getSize(new Vector3()); return a.y < 0.04 * Math.max(a.x, a.z) && a.x * a.z > 0.5 * b.x * b.z; };

function Model({ url, still, wire, xray, room, left, alone, hidden, way, playing, section, lit, isolate, copper, onPick, captureRef, onRead, probe }: {
  url: string; /** The view stays while what stands on the same floor changes. */ still: boolean; wire: boolean; /** Everything but the lit parts is glass. */ xray: boolean; /** Pixels at the right, and at the left, that something else covers. */ room: number; left: number; alone: boolean; hidden: Set<string>; way: Way; playing: RefObject<Playing>;
  section: [number, number] | null; /** Parts with a contour. */ lit: Set<string>; isolate: boolean; copper: boolean;
  onPick: (name: string, point: Vector3) => void;
  captureRef: RefObject<((caption?: { title: string; subtitle: string; filename: string }) => void) | null>;
  onRead: (parts: string[], motion: Motion | null) => void; probe?: View["probe"];
}) {
  const { scene, animations, parser } = useGLTF(url);
  const clip = (animations as AnimationClip[])[0];
  const controls = useThree((state) => state.controls) as unknown as (EventDispatcher<{ start: object }> & { target: Vector3 }) | null;
  const camera = useThree((state) => state.camera) as PerspectiveCamera;
  const gl = useThree((state) => state.gl);
  const rootScene = useThree((state) => state.scene);
  const size = useThree((state) => state.size), shape = Math.max(1, size.width - room - left) / Math.max(1, size.height);
  const sun = useMemo(() => { const light = new DirectionalLight("#fff", 2); light.castShadow = true; light.shadow.mapSize.set(2048, 2048); light.shadow.radius = 5; return light; }, []);
  const film = useMemo(() => {
    if (!clip) return null;
    const mixer = new AnimationMixer(scene), action = mixer.clipAction(clip);
    action.play().paused = true;
    const ways = new Set(clip.tracks.map((t) => t.name.split(".")[0]));
    const moving: Object3D[] = [];
    scene.traverse((node) => { if ((ways.has(node.name) || ways.has(node.uuid)) && !isGhost(node.userData.name ?? "")) moving.push(node); });
    return { mixer, action, moving, last: null as Vector3 | null };
  }, [scene, clip]);
  const growing = useMemo(() => {
    const found: Growing[] = [];
    scene.traverse((node) => { const grows = node.userData.grows; if ((node as Mesh).isMesh && Array.isArray(grows?.at) && grows.at.length === grows.count?.length) found.push({ mesh: node as Mesh, ...grows }); });
    return found;
  }, [scene]);
  const units = useMemo(() => (clip ? [] : pieces(scene)), [scene, clip]);
  const plan = useMemo(() => {
    const poses = way === "flat" ? flat(units, shape) : way === "apart" ? apart(units) : together(units);
    const box = new Box3();
    if (units.length) units.forEach((u, i) => { const p = placed(u, poses[i]); box.expandByPoint(new Vector3(...p.min)); box.expandByPoint(new Vector3(...p.max)); });
    else if (film) { // the whole way of a moving part has to fit in the view
      const each = new Map<Object3D, Box3>(), one = new Box3();
      for (let i = 0; i <= 24; i++) {
        film.action.time = (film.action.getClip().duration * i) / 24; film.mixer.update(0); scene.updateMatrixWorld(true);
        scene.traverse((node) => { const mesh = node as Mesh; if (mesh.isMesh) { mesh.geometry.boundingBox ?? mesh.geometry.computeBoundingBox(); each.set(node, (each.get(node) ?? new Box3()).union(one.copy(mesh.geometry.boundingBox!).applyMatrix4(mesh.matrixWorld))); } });
      }
      const all = [...each.values()].reduce((sum, b) => sum.union(b), new Box3()), near = [...each.values()].filter((b) => !isFloor(b, all));
      for (const b of near.length ? near : [all]) box.union(b);
    }
    else box.setFromObject(scene);
    // One name for each group of equal parts, below it.
    const names = new Map<string, { label: string; count: number; x: [number, number]; z: number; keys: string[] }>();
    if (way === "flat") units.forEach((u, i) => {
      const p = placed(u, poses[i]), old = names.get(u.same);
      if (!old) names.set(u.same, { label: u.label.replace(/ 1$/, ""), count: 1, x: [p.min[0], p.max[0]], z: p.max[2], keys: [u.key] });
      else { old.count += 1; old.keys.push(u.key); old.x = [Math.min(old.x[0], p.min[0]), Math.max(old.x[1], p.max[0])]; old.z = Math.max(old.z, p.max[2]); }
    });
    return { poses, box, names: [...names.values()] };
  }, [units, way, shape, scene, film]);

  const flights = useRef(new Map<string, Flight>());
  const clock = useRef({ t: 0, arrive: false });
  const eye = useRef<{ t: number; from: [Vector3, Vector3]; to: [Vector3, Vector3] } | null>(null);
  const [landed, setLanded] = useState(false);
  const ground = useRef(""), beside = useRef(left);
  useEffect(() => {
    clock.current = { t: 0, arrive: true };
    setLanded(false);
    const order = plan.poses.map((_, i) => i).sort((a, b) => plan.poses[b].at[1] - plan.poses[a].at[1]);
    units.forEach((u, i) => {
      const at = new Vector3(...plan.poses[i].at), [x, y, z] = plan.poses[i].turn;
      const turn = new Quaternion().setFromRotationMatrix(new Matrix4().makeBasis(new Vector3(...x), new Vector3(...y), new Vector3(...z)));
      const now = flights.current.get(u.key)?.now ?? { at: at.clone(), turn: turn.clone() };
      flights.current.set(u.key, { from: { at: now.at.clone(), turn: now.turn.clone() }, to: { at, turn }, now, wait: calm() ? 0 : (order.indexOf(i) / Math.max(12, units.length)) * 0.5 });
    });
  }, [plan, units]);

  // Look at all of it: from a corner, or straight down on what lies on the table.
  useEffect(() => {
    if (!controls || plan.box.isEmpty()) return;
    const seen = plan.box.clone(), deep = seen.max.z - seen.min.z;
    if (way === "flat") { seen.max.z += deep * 0.14; seen.min.z -= deep * 0.03; } // room for the names and the switch
    const centre = seen.getCenter(new Vector3()), half = seen.getSize(new Vector3()).multiplyScalar(0.5), round = half.length() || 1;
    const towards = (way === "flat" ? new Vector3(0, 1, 0.09) : new Vector3(1, way === "apart" ? 0.45 : 0.75, 1)).normalize();
    const right = new Vector3(0, 1, 0).cross(towards).normalize(), up = towards.clone().cross(right), slope = Math.tan((camera.fov * Math.PI) / 360);
    let far = 0;
    for (const x of [-1, 1]) for (const y of [-1, 1]) for (const z of [-1, 1]) {
      const corner = new Vector3(half.x * x, half.y * y, half.z * z);
      far = Math.max(far, corner.dot(towards) + Math.max(Math.abs(corner.dot(up)) / slope, Math.abs(corner.dot(right)) / slope / shape));
    }
    const at = centre.clone().addScaledVector(towards, far * 1.14);
    camera.near = far / 100; camera.far = far * 60; camera.updateProjectionMatrix();
    sun.position.copy(centre).addScaledVector(new Vector3(-0.45, 1, 0.35).normalize(), round * 3);
    sun.target.position.copy(centre); sun.target.updateMatrixWorld();
    Object.assign(sun.shadow.camera, { left: -round * 1.2, right: round * 1.2, top: round * 1.2, bottom: -round * 1.2, near: round * 0.5, far: round * 6 });
    sun.shadow.camera.updateProjectionMatrix(); sun.shadow.normalBias = round * 0.002;
    // What is covered at the sides is left free: the middle of the view moves over.
    if (room !== left) camera.setViewOffset(size.width, size.height, (room - left) / 2, 0, size.width, size.height); else camera.clearViewOffset();
    // Folding the list moves the picture over and leaves the view as it is.
    const folded = beside.current !== left; beside.current = left;
    const first = eye.current === null, below = `${half.x.toPrecision(4)} ${half.z.toPrecision(4)} ${shape}`;
    const leave = () => { if (eye.current) eye.current.t = 2; }; // whoever takes the model in hand keeps their view
    controls.addEventListener("start", leave);
    const over = () => controls.removeEventListener("start", leave);
    if (folded && !first && way !== "flat") return over;
    if (still && (ground.current === below || (film && eye.current?.t === 2))) return over; // a recording grows while it is looked at
    ground.current = below;
    eye.current = { t: first || calm() ? 1 : 0, from: [camera.position.clone(), controls.target.clone()], to: [at, centre] };
    return over;
  }, [plan, way, shape, size, room, left, camera, controls, sun, still, film]);

  useEffect(() => {
    const names = new Set<string>();
    scene.traverse((node) => { if ((node as Mesh).isMesh) names.add(named(node)); });
    const told = (parser.json.animations?.[0]?.extras ?? {}) as Partial<Motion>;
    const times = told.times ?? [];
    onRead([...names].filter((n) => !isGhost(n)), clip ? {
      length: clip.duration, times, ghost: [...names].some(isGhost),
      signals: (told.signals ?? []).filter((s) => times.length > 1 && s.values.length === times.length && s.values.some((v) => v !== null)),
    } : null);
  }, [scene, clip, parser, onRead]);
  const clear = useMemo(glass, []);
  useEffect(() => () => clear.dispose(), [clear]);
  scene.traverse((node) => {
    const mesh = node as Mesh;
    if (!mesh.isMesh) return;
    mesh.castShadow = mesh.receiveShadow = way === "flat";
    const material = mesh.material as MeshStandardMaterial;
    if (mesh.material === clear) clear.wireframe = wire;
    if (!material.isMeshStandardMaterial) return;
    // CAD exporters omit metalness, which glTF reads as fully metallic: black without an environment map.
    material.metalness = Math.min(material.metalness, 0.2);
    material.wireframe = wire;
    // A ghost in the same place as the real part stays behind it instead of flickering through.
    if (material.transparent) Object.assign(material, { polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 2 });
  });
  useEffect(() => {
    const back: (() => void)[] = [];
    if (lit.size && xray) scene.traverse((node) => {
      const mesh = node as Mesh, plain = mesh.material as MeshStandardMaterial;
      if (!mesh.isMesh || lit.has(named(mesh)) || isGhost(named(mesh))) return;
      mesh.material = clear;
      back.push(() => { plain.wireframe = clear.wireframe; mesh.material = plain; });
    });
    return () => back.forEach((undo) => undo());
  }, [scene, lit, xray, clear]);
  const clipPlane = useMemo(() => {
    if (!section || plan.box.isEmpty()) return null;
    const [axis, level] = section;
    const center = plan.box.getCenter(new Vector3());
    const reach = plan.box.getSize(new Vector3()).length() * 0.5 || 1;
    const normal = axis === 0 ? new Vector3(-1, 0, 0) : axis === 1 ? new Vector3(0, -1, 0) : new Vector3(0, 0, 1);
    return new Plane(normal, -normal.dot(center) + (level / 100) * reach);
  }, [section, plan]);
  useEffect(() => {
    gl.localClippingEnabled = clipPlane !== null;
    const planes = clipPlane ? [clipPlane] : [];
    scene.traverse((node) => {
      const mesh = node as Mesh;
      if (!mesh.isMesh) return;
      const mat = mesh.material as MeshStandardMaterial;
      mat.clippingPlanes = planes;
      mat.clipShadows = true;
    });
    return () => {
      scene.traverse((node) => {
        const mesh = node as Mesh;
        if (!mesh.isMesh) return;
        (mesh.material as MeshStandardMaterial).clippingPlanes = [];
      });
    };
  }, [gl, scene, clipPlane, lit, xray]); // after the glass is in, so that they are cut open too
  useEffect(() => {
    captureRef.current = (caption?: { title: string; subtitle: string; filename: string }) => {
      gl.render(rootScene, camera);
      rootScene.userData.contour?.();
      const src = gl.domElement;
      if (!caption) {
        src.toBlob((blob) => {
          if (!blob) return;
          const href = URL.createObjectURL(blob), a = document.createElement("a");
          a.href = href; a.download = "model.png"; a.click();
          setTimeout(() => URL.revokeObjectURL(href), 1000);
        }, "image/png");
        return;
      }
      const pad = 32, headerH = 54, footerH = 44;
      const out = document.createElement("canvas");
      out.width = src.width + pad * 2;
      out.height = src.height + headerH + footerH;
      const ctx = out.getContext("2d");
      if (!ctx) return;
      ctx.fillStyle = "#151517";
      ctx.fillRect(0, 0, out.width, out.height);
      ctx.fillStyle = "#f4f4f5";
      ctx.font = "600 20px 'Geist Variable', 'Segoe UI', system-ui, sans-serif";
      ctx.textBaseline = "middle";
      ctx.fillText(caption.title, pad, headerH / 2);
      ctx.drawImage(src, pad, headerH);
      ctx.fillStyle = "#b8b8c0";
      ctx.font = "400 14px 'Geist Mono Variable', Consolas, monospace";
      ctx.fillText(caption.subtitle, pad, headerH + src.height + footerH / 2);
      out.toBlob((blob) => {
        if (!blob) return;
        const href = URL.createObjectURL(blob), a = document.createElement("a");
        a.href = href; a.download = caption.filename; a.click();
        setTimeout(() => URL.revokeObjectURL(href), 1000);
      }, "image/png");
    };
    return () => { captureRef.current = null; };
  }, [gl, rootScene, camera, captureRef]);

  useEffect(() => {
    if (!probe) return;
    probe.current = (name) => {
      const found: Mesh[] = [];
      scene.traverse((node) => { if ((node as Mesh).isMesh && named(node) === name) found.push(node as Mesh); });
      if (!found.length) return null;
      if (!film) { // CAD stands still: its middle and its size as it was built, however it is laid out now
        const all = new Box3();
        for (const mesh of found) { const rest = mesh.userData.rest as Rest | undefined; if (!rest) return null; all.union(new Box3().copy(mesh.geometry.boundingBox!).applyMatrix4(rest.world)); }
        const at = all.getCenter(new Vector3()), size = all.getSize(new Vector3());
        return { at: new Vector3(at.x, -at.z, at.y), size: new Vector3(size.x, size.z, size.y) };
      }
      // Told in the axes it was written in, not in those of the 3D view.
      const top = scene.children[0], box = new Box3(); // any other file than a recording is Y-up, which CAD calls Z
      const back = top?.name === "Scene" ? top.getWorldQuaternion(new Quaternion()).invert() : new Quaternion(Math.SQRT1_2, 0, 0, Math.SQRT1_2);
      for (const mesh of found) { mesh.geometry.computeBoundingBox(); box.union(mesh.geometry.boundingBox!); }
      return { at: found[0].getWorldPosition(new Vector3()).applyQuaternion(back), turn: found[0].getWorldQuaternion(new Quaternion()).premultiply(back), size: box.getSize(new Vector3()).multiply(found[0].getWorldScale(new Vector3())) };
    };
    return () => { probe.current = null; };
  }, [scene, probe, film]);

  useFrame((_, passed) => {
    const play = playing.current, step = Math.min(passed, 0.05), look = eye.current;
    scene.traverse((node) => {
      if ((node as Mesh).isMesh) {
        const name = named(node);
        const filtered = (isolate && lit.size > 0 && !lit.has(name)) || (copper && !isCopper(name));
        node.visible = isGhost(name) ? play.ghost : !hidden.has(name) && !filtered;
      }
    });
    if (film) for (const one of growing) {
      const count = grown(one, play.at);
      one.mesh.geometry.setDrawRange(0, count);
      one.mesh.visible &&= count > 0;
    }
    if (look && look.t <= 1 && controls) {
      look.t = look.t === 1 ? 1 : Math.min(1, look.t + step / 1.1);
      camera.position.lerpVectors(look.from[0], look.to[0], ease(look.t));
      controls.target.lerpVectors(look.from[1], look.to[1], ease(look.t));
      if (look.t === 1) look.t = 2;
    }
    if (clock.current.arrive) {
      const t = (clock.current.t += step);
      let flying = false;
      const lift = plan.box.getSize(new Vector3()).length() * 0.05, move = new Matrix4(), off = new Matrix4();
      for (const u of units) {
        const f = flights.current.get(u.key);
        if (!f) continue;
        const k = calm() ? 1 : Math.min(1, Math.max(0, (t - f.wait) / 0.85));
        flying ||= k < 1;
        f.now.at.lerpVectors(f.from.at, f.to.at, ease(k));
        if (way !== "apart") f.now.at.y += Math.sin(Math.PI * k) * lift * (f.from.at.distanceToSquared(f.to.at) > 0 ? 1 : 0);
        f.now.turn.slerpQuaternions(f.from.turn, f.to.turn, ease(k));
        move.makeRotationFromQuaternion(f.now.turn).setPosition(f.now.at).multiply(off.makeTranslation(-(u.min[0] + u.max[0]) / 2, -(u.min[1] + u.max[1]) / 2, -(u.min[2] + u.max[2]) / 2));
        for (const { mesh, world, back } of u.rests) {
          mesh.matrixAutoUpdate = false;
          mesh.matrix.copy(back).multiply(move).multiply(world);
          mesh.matrixWorldNeedsUpdate = true;
        }
      }
      if (!flying) { clock.current.arrive = false; setLanded(true); }
    }
    if (!film || !clip) return;
    if (play.on && !play.led) {
      play.at += Math.min(passed, 0.25) * play.speed;
      if (play.at >= clip.duration) { play.on = play.loop; play.at = play.loop ? play.at % clip.duration : clip.duration; }
    }
    film.action.time = play.at;
    film.mixer.update(0);
    if (!play.follow || !controls || !film.moving.length) { film.last = null; return; }
    const heart = film.moving.reduce((sum, node) => sum.add(node.getWorldPosition(new Vector3())), new Vector3()).divideScalar(film.moving.length);
    const move = heart.clone().sub(film.last ?? controls.target);
    controls.target.add(move);
    camera.position.add(move);
    film.last = heart;
  });
  const wide = plan.box.getSize(new Vector3()).length();
  return <>
    <primitive object={scene} onClick={(e: { delta: number; stopPropagation: () => void; intersections: { object: Object3D; point: Vector3 }[] }) => {
      if (e.delta >= 3) return;
      const hit = e.intersections.find((h) => {
        const m = h.object as Mesh;
        return m.isMesh && m.visible && !isGhost(named(m)) && (!clipPlane || clipPlane.distanceToPoint(h.point) >= -1e-6);
      });
      if (!hit) return;
      e.stopPropagation();
      onPick(named(hit.object), hit.point.clone());
    }} />
    <primitive object={sun} /><primitive object={sun.target} />
    {!!lit.size && <Contour scene={scene} lit={lit} named={named} cut={clipPlane} alone={alone} />}
    {way === "flat" && <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -wide * 0.001, 0]} receiveShadow><planeGeometry args={[wide * 4, wide * 4]} /><shadowMaterial opacity={0.5} /></mesh>}
    {landed && plan.names.map((n) => !n.keys.every((k) => hidden.has(k)) && <Html key={n.keys[0]} position={[(n.x[0] + n.x[1]) / 2, 0, n.z + wide * 0.006]} zIndexRange={[5, 0]} wrapperClass="pointer-events-none">
      <p className="ov-appear w-max max-w-28 -translate-x-1/2 text-center text-[10px] leading-tight text-ink-2">{n.label}{n.count > 1 && <span className="text-ink-4"> ×{n.count}</span>}</p></Html>)}
  </>;
}

class Unreadable extends Component<{ url: string; children: ReactNode }, { bad: boolean }> {
  state = { bad: false };
  static getDerivedStateFromError() { return { bad: true }; }
  componentDidUpdate(before: { url: string }) { if (this.state.bad && before.url !== this.props.url) this.setState({ bad: false }); }
  render() { return this.state.bad ? <p className="p-4 text-xs text-fail">This model file could not be read.</p> : this.props.children; }
}

/** Where a part is now, in metres with z up, and how it is turned if it can move. */
export interface Pose { at: Vector3; turn?: Quaternion; size: Vector3 }
export interface View { hidden: Set<string>; /** With a contour. */ lit: Set<string>; xray: boolean; /** Pixels at the right, and at the left, that something else covers. */ room: number; left: number; /** A part was clicked, or nothing was. */ onSelect: (name: string | null) => void; probe: RefObject<((name: string) => Pose | null) | null> }

const WAYS = [["together", "Assembled", Package], ["apart", "Exploded", UnfoldVertical], ["flat", "Laid out", LayoutBento]] as const;

/** One 3D file: turned by hand, taken apart, laid out, or played when it moves. A newer version of it flows in where the old one stood. */
export function Model3D({ url, start = "together", clock, title = "Model", history, resolveUrl, onTouch, view }: {
  url: string; start?: Way; /** Where a motion stands, for something else that plays along. */ clock?: RefObject<Playing>;
  title?: string; history?: BuildFrame[]; resolveUrl?: (file: string) => string;
  /** Takes the clicks, in metres with y up, instead of measuring. The model is then one scene, not parts to take apart. */ onTouch?: (name: string, at: [number, number, number]) => void;
  /** What is shown and picked is kept by the page around it, which then has the controls too. */ view?: View;
}) {
  const [wire, setWire] = useState(false), [xray, setXray] = useState(true);
  const [way, setWay] = useState<Way>(start);
  const [parts, setParts] = useState<string[]>([]);
  const [motion, setMotion] = useState<Motion | null>(null);
  const own = useRef<Playing>({ ...START, on: !calm() }), playing = clock ?? own;
  // A part that was not there in the version before stands out for a moment.
  const [fresh, setFresh] = useState(NONE);
  const known = useRef(NONE);
  const [read] = useState(() => (names: string[], found: Motion | null) => {
    setParts(names); setMotion(found);
    const more = found || !known.current.size ? [] : names.filter((n) => !known.current.has(n));
    known.current = new Set(names);
    setFresh(more.length ? new Set(more) : NONE);
  });
  useEffect(() => {
    if (!fresh.size) return;
    const id = window.setTimeout(() => setFresh(NONE), 2500);
    return () => window.clearTimeout(id);
  }, [fresh]);
  const [section, setSection] = useState<[number, number] | null>(null);
  // A click lights a part, another one on it puts it out.
  const all = useLit(), picked = useMemo(() => new Set(parts.filter((p) => all.lit.has(p))), [parts, all.lit]), lit = view?.lit ?? (picked.size ? picked : fresh);
  const select = view?.onSelect ?? ((name: string | null) => (name === null ? all.clear() : all.pick(name, [name])));
  const ownProbe = useRef<((name: string) => Pose | null) | null>(null), box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0), [chosen, setListed] = useState<boolean | null>(null);
  const many = parts.length > 1 && !onTouch && !view, listed = many && (chosen ?? width >= 700), left = view?.left ?? (listed ? LISTED : 0);
  useLayoutEffect(() => {
    const seen = new ResizeObserver(([e]) => setWidth(e.contentRect.width));
    setWidth(box.current!.clientWidth); seen.observe(box.current!);
    return () => seen.disconnect();
  }, []);
  const [isolate, setIsolate] = useState(false);
  const [copper, setCopper] = useState(false);
  const [message, setMessage] = useState("");
  const [live, setLive] = useState(true);
  const [frameIdx, setFrameIdx] = useState(0);
  const [replaying, setReplaying] = useState(false);
  const baseUrl = url.split("?")[0];
  const [prevBaseUrl, setPrevBaseUrl] = useState(baseUrl);
  if (prevBaseUrl !== baseUrl) {
    setPrevBaseUrl(baseUrl);
    setSection(null); all.clear(); setIsolate(false); setCopper(false); setMessage("");
    setLive(true); setFrameIdx(0); setReplaying(false);
  }
  const anchor = useRef<Vector3 | null>(null);
  const captureRef = useRef<((caption?: { title: string; subtitle: string; filename: string }) => void) | null>(null);
  useEffect(() => { anchor.current = null; known.current = NONE; }, [baseUrl]);
  const frames = history && history.length > 1 && resolveUrl ? history : null;
  const clampedIdx = frames ? (live ? frames.length - 1 : Math.min(frameIdx, frames.length - 1)) : 0;
  const currentFrame = frames ? frames[clampedIdx] : null;
  const activeUrl = frames && !live && resolveUrl ? resolveUrl(frames[clampedIdx].file) : url;
  useEffect(() => {
    if (!replaying || !frames) return;
    const id = window.setInterval(() => {
      setLive(false);
      setFrameIdx((old) => (old + 1) % frames.length);
    }, 1100);
    return () => window.clearInterval(id);
  }, [replaying, frames]);
  const exportSnapshot = () => {
    const stepText = currentFrame ? `Step ${clampedIdx + 1} / ${frames!.length} · ${currentFrame.label}` : "Latest build";
    const subtitle = [stepText, message].filter(Boolean).join(" · ");
    const slug = `${title}_${currentFrame ? `step_${clampedIdx + 1}` : "snapshot"}`.toLowerCase().replace(/[^a-z0-9]+/g, "_");
    captureRef.current?.({ title: `${title} — OpenVertical`, subtitle, filename: `${slug}.png` });
  };
  const handlePick = (name: string, point: Vector3) => {
    if (onTouch) { onTouch(name, point.toArray()); return; }
    if (view) { select(name); return; } // in a recording a click lights a part and nothing else
    playing.current.on = false;
    select(name);
    if (anchor.current) {
      const mm = anchor.current.distanceTo(point) * 1000;
      anchor.current = null;
      setMessage(`${name} · distance ${mm.toFixed(4)} mm`);
    } else {
      anchor.current = point;
      setMessage(`${name} · (${(point.x * 1000).toFixed(3)}, ${(-point.z * 1000).toFixed(3)}, ${(point.y * 1000).toFixed(3)}) mm`);
    }
  };
  const handleKey = (key: string): boolean => {
    if (key === "x" || key === "y" || key === "z") {
      const axis = key === "x" ? 0 : key === "y" ? 2 : 1;
      setSection([axis, 0]); anchor.current = null; setMessage(`${key.toUpperCase()} section · 0%`);
      return true;
    }
    if ((key === "[" || key === "]") && section) {
      const next = Math.max(-100, Math.min(100, section[1] + (key === "[" ? -5 : 5)));
      const label = ["X", "Z", "Y"][section[0]];
      setSection([section[0], next]); anchor.current = null; setMessage(`${label} section · ${next}%`);
      return true;
    }
    if (key === "i" && lit.size) {
      const next = !isolate;
      setIsolate(next); setCopper(false); anchor.current = null; setMessage(next ? `Isolated · ${[...lit].join(", ")}` : "");
      return true;
    }
    if (key === "c") {
      const next = !copper;
      if (next && !parts.some(isCopper)) {
        setCopper(false); setMessage("No separate copper geometry in this model");
        return true;
      }
      setCopper(next); setIsolate(false); anchor.current = null; setMessage(next ? "Copper layers" : "");
      return true;
    }
    if (key === "s") {
      exportSnapshot();
      return true;
    }
    if (key === "0" || key === "escape") {
      setSection(null); setIsolate(false); setCopper(false); select(null); anchor.current = null; setMessage("");
      return true;
    }
    return false;
  };
  return (
    <div className="flex h-full flex-col"><div ref={box} tabIndex={0} className="relative min-h-0 flex-1 outline-none" onPointerDown={(e) => { if ((e.target as HTMLElement).tagName === "CANVAS") e.currentTarget.focus({ preventScroll: true }); }} onKeyDown={(e) => {
      if (e.altKey || e.ctrlKey || e.metaKey || /^(INPUT|TEXTAREA|SELECT)$/.test((e.target as HTMLElement).tagName)) return;
      if (handleKey(e.key.toLowerCase())) { e.preventDefault(); e.stopPropagation(); }
    }}>
      <Unreadable key={onTouch || view ? "scene" : activeUrl} url={activeUrl}>
        <Canvas shadows="soft" camera={{ position: [1, 0.8, 1], fov: 35 }} onPointerMissed={() => { anchor.current = null; select(null); setIsolate(false); setMessage(""); }}>
          <ambientLight intensity={1.1} />
          <directionalLight position={[-4, 2, -3]} intensity={0.8} />
          <Suspense fallback={null}><Model url={activeUrl} still={!!onTouch || !!view} wire={wire} xray={view ? view.xray : xray && picked.size > 0} room={view?.room ?? 0} left={left} alone={!!onTouch} hidden={view?.hidden ?? NONE} way={way} playing={playing} section={section} lit={lit} isolate={isolate} copper={copper} onPick={handlePick} captureRef={captureRef} onRead={read} probe={view?.probe ?? ownProbe} /></Suspense>
          <OrbitControls makeDefault />
          {/* Files are Y-up, while CAD calls that direction Z. */}
          {!onTouch && <GizmoHelper alignment="bottom-left" margin={[52, 52]}><GizmoViewport scale={30} labels={["X", "Z", "−Y"]} axisColors={["#ff2060", "#2080ff", "#20df80"]} /></GizmoHelper>}
        </Canvas>
      </Unreadable>
      {message && <div className={"pointer-events-none absolute top-2.5 -translate-x-1/2 rounded-md bg-ground/90 px-2 py-1 text-xs text-ink"} style={{ left: `calc(50% + ${left / 2}px)` }}>{message}</div>}
      {parts.length > 1 && !motion && !onTouch && <div role="group" aria-label="View of the parts" className="absolute bottom-3 flex -translate-x-1/2 gap-0.5 rounded-full border border-line bg-surface-0/90 p-1" style={{ left: `calc(50% + ${left / 2}px)` }}>
        {WAYS.map(([id, label, Icon]) => <button key={id} type="button" aria-pressed={way === id} onClick={() => setWay(id)}
          className={"flex items-center gap-1.5 whitespace-nowrap rounded-full px-3 py-1.5 text-[11px] font-medium " + (way === id ? "bg-ink text-ground" : "text-ink-3 hover:text-ink")}><Icon size={13} />{label}</button>)}
      </div>}
      {many && <PartsPanel names={parts} own={{ ...all, lit }} xray={xray} onXray={() => setXray(!xray)} listed={listed} onList={() => setListed(!listed)} playing={playing} probe={ownProbe} />}
      {!onTouch && !view && <button type="button" aria-label="Wireframe" title="Wireframe" aria-pressed={wire} onClick={() => setWire(!wire)}
        className="absolute right-3 top-3 grid size-8 place-items-center rounded-xl border border-line bg-surface-0/90 text-ink-3 hover:text-ink aria-pressed:bg-surface-3 aria-pressed:text-ink"><LayoutGrid size={14} /></button>}
    </div>{motion && !view && <Player motion={motion} playing={playing} />}
    {!motion && frames && (
      <div className="flex shrink-0 items-center gap-2 border-t border-line bg-surface-0 px-3.5 py-2">
        <button type="button" aria-label={replaying ? "Pause build replay" : "Replay build"} onClick={() => { setLive(false); setReplaying((on) => !on); }}
          className="grid size-[30px] place-items-center rounded-full bg-ink text-ground hover:bg-ink-2">
          {replaying ? <Pause className="size-3.5" /> : <Play className="size-3.5 fill-current" />}
        </button>
        <button type="button" aria-label="Previous build step" className="grid size-7 place-items-center rounded-lg text-ink-3 hover:bg-surface-2"
          onClick={() => { setReplaying(false); setLive(false); setFrameIdx(Math.max(0, clampedIdx - 1)); }}><ChevronLeft size={15} /></button>
        <button type="button" aria-label="Next build step" className="grid size-7 place-items-center rounded-lg text-ink-3 hover:bg-surface-2"
          onClick={() => { setReplaying(false); setLive(false); setFrameIdx(Math.min(frames.length - 1, clampedIdx + 1)); }}><ChevronRight size={15} /></button>
        <input type="range" min={0} max={frames.length - 1} step={1} value={clampedIdx} aria-label="Build history step" className="ov-range min-w-0 flex-1"
          onChange={(e) => { setReplaying(false); setLive(false); setFrameIdx(Number(e.target.value)); }} />
        <span className="max-w-44 truncate text-[11px] tabular-nums text-ink-3" title={currentFrame?.label}>{clampedIdx + 1} / {frames.length}{currentFrame ? ` · ${currentFrame.label}` : ""}</span>
        <button type="button" aria-pressed={live} onClick={() => { setReplaying(false); setLive(true); setFrameIdx(frames.length - 1); }}
          className={"rounded-full px-2.5 py-0.5 text-[11px] font-medium " + (live ? "bg-surface-3 text-ink" : "text-ink-3 hover:bg-surface-2 hover:text-ink")}>Live</button>
        <button type="button" title="Download research-paper PNG of this frame" aria-label="Download frame PNG" onClick={exportSnapshot}
          className="grid size-7 place-items-center rounded-lg border border-line bg-surface-2 text-ink-2 hover:text-ink"><Download size={14} /></button>
      </div>
    )}</div>
  );
}
