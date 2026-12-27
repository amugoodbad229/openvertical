import { Component, Suspense, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { GizmoHelper, GizmoViewport, Html, OrbitControls, useGLTF } from "@react-three/drei";
import { AnimationMixer, Box3, DirectionalLight, Matrix4, PerspectiveCamera, Quaternion, Vector3, type AnimationClip, type EventDispatcher, type Mesh, type MeshStandardMaterial, type Object3D } from "three";
import { Player, START, type Motion, type Playing } from "@/components/studio/Player";
import { LayoutBento, Package, UnfoldVertical } from "@/lib/keyline";
import { apart, flat, placed, together, type Spot, type Unit, type Way } from "@/lib/teardown";

const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
/** A part in several colours is several meshes under one name; three.js writes names with underscores and keeps the real one here. */
const named = (mesh: Object3D): string => mesh.userData.name ?? mesh.parent?.userData.name ?? (mesh.name || mesh.uuid);
const isGhost = (name: string) => name.startsWith("Reference ");
/** The circuit board a part belongs to, when several files were joined. */
const boardOf = (node: Object3D): string | undefined => {
  for (let up: Object3D | null = node; up; up = up.parent) {
    if (!up.userData.file) continue;
    if (up.userData.file !== "pcb.glb") { let populated = false; up.traverse((n) => { populated ||= !!n.userData.reference; }); if (!populated) return; }
    const name = named(up);
    return name === "pcb" ? "Circuit board" : name;
  }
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

function Model({ url, wire, hidden, way, playing, onRead }: {
  url: string; wire: boolean; hidden: Set<string>; way: Way; playing: RefObject<Playing>; onRead: (parts: string[], motion: Motion | null) => void;
}) {
  const { scene, animations, parser } = useGLTF(url);
  const clip = (animations as AnimationClip[])[0];
  const controls = useThree((state) => state.controls) as unknown as (EventDispatcher<{ start: object }> & { target: Vector3 }) | null;
  const camera = useThree((state) => state.camera) as PerspectiveCamera;
  const shape = useThree((state) => state.size.width / Math.max(1, state.size.height));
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
  const units = useMemo(() => (clip ? [] : pieces(scene)), [scene, clip]);
  const plan = useMemo(() => {
    const poses = way === "flat" ? flat(units, shape) : way === "apart" ? apart(units) : together(units);
    const box = new Box3();
    if (units.length) units.forEach((u, i) => { const p = placed(u, poses[i]); box.expandByPoint(new Vector3(...p.min)); box.expandByPoint(new Vector3(...p.max)); });
    else box.setFromObject(scene);
    // One name for each group of equal parts, below it.
    const names = new Map<string, { label: string; count: number; x: [number, number]; z: number; keys: string[] }>();
    if (way === "flat") units.forEach((u, i) => {
      const p = placed(u, poses[i]), old = names.get(u.same);
      if (!old) names.set(u.same, { label: u.label.replace(/ 1$/, ""), count: 1, x: [p.min[0], p.max[0]], z: p.max[2], keys: [u.key] });
      else { old.count += 1; old.keys.push(u.key); old.x = [Math.min(old.x[0], p.min[0]), Math.max(old.x[1], p.max[0])]; old.z = Math.max(old.z, p.max[2]); }
    });
    return { poses, box, names: [...names.values()] };
  }, [units, way, shape, scene]);

  const flights = useRef(new Map<string, Flight>());
  const clock = useRef({ t: 0, arrive: false });
  const eye = useRef<{ t: number; from: [Vector3, Vector3]; to: [Vector3, Vector3] } | null>(null);
  const [landed, setLanded] = useState(false);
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
    const first = eye.current === null;
    eye.current = { t: first || calm() ? 1 : 0, from: [camera.position.clone(), controls.target.clone()], to: [at, centre] };
    const leave = () => { if (eye.current) eye.current.t = 2; }; // whoever takes the model in hand keeps their view
    controls.addEventListener("start", leave);
    return () => controls.removeEventListener("start", leave);
  }, [plan, way, shape, camera, controls, sun]);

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
  scene.traverse((node) => {
    const mesh = node as Mesh;
    if (!mesh.isMesh) return;
    mesh.castShadow = mesh.receiveShadow = way === "flat";
    const material = mesh.material as MeshStandardMaterial;
    if (!material.isMeshStandardMaterial) return;
    // CAD exporters omit metalness, which glTF reads as fully metallic: black without an environment map.
    material.metalness = Math.min(material.metalness, 0.2);
    material.wireframe = wire;
    // A ghost in the same place as the real part stays behind it instead of flickering through.
    if (material.transparent) Object.assign(material, { polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 2 });
  });
  useFrame((_, passed) => {
    const play = playing.current, step = Math.min(passed, 0.05), look = eye.current;
    scene.traverse((node) => { if ((node as Mesh).isMesh) { const name = named(node); node.visible = isGhost(name) ? play.ghost : !hidden.has(name); } });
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
    if (play.on) {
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
    <primitive object={scene} />
    <primitive object={sun} /><primitive object={sun.target} />
    {way === "flat" && <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -wide * 0.001, 0]} receiveShadow><planeGeometry args={[wide * 4, wide * 4]} /><shadowMaterial opacity={0.5} /></mesh>}
    {landed && plan.names.map((n) => !n.keys.every((k) => hidden.has(k)) && <Html key={n.keys[0]} position={[(n.x[0] + n.x[1]) / 2, 0, n.z + wide * 0.006]} zIndexRange={[5, 0]} wrapperClass="pointer-events-none">
      <p className="ov-appear w-max max-w-28 -translate-x-1/2 text-center text-[10px] leading-tight text-ink-2">{n.label}{n.count > 1 && <span className="text-ink-4"> ×{n.count}</span>}</p></Html>)}
  </>;
}

class Unreadable extends Component<{ children: ReactNode }, { bad: boolean }> {
  state = { bad: false };
  static getDerivedStateFromError() { return { bad: true }; }
  render() { return this.state.bad ? <p className="p-4 text-xs text-fail">This model file could not be read.</p> : this.props.children; }
}

const WAYS = [["together", "Assembled", Package], ["apart", "Exploded", UnfoldVertical], ["flat", "Laid out", LayoutBento]] as const;

/** One 3D file: turned by hand, taken apart, laid out, or played when it moves. A newer version of it flows in where the old one stood. */
export function Model3D({ url, start = "together", clock }: { url: string; start?: Way; /** Where a motion stands, for something else that plays along. */ clock?: RefObject<Playing> }) {
  const [wire, setWire] = useState(false);
  const [way, setWay] = useState<Way>(start);
  const [parts, setParts] = useState<string[]>([]);
  const [motion, setMotion] = useState<Motion | null>(null);
  const own = useRef<Playing>({ ...START, on: !calm() }), playing = clock ?? own;
  const [read] = useState(() => (names: string[], found: Motion | null) => { setParts(names); setMotion(found); });
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const toggle = (name: string) => setHidden((old) => { const next = new Set(old); if (!next.delete(name)) next.add(name); return next; });
  return (
    <div className="flex h-full flex-col"><div className="relative min-h-0 flex-1">
      <Unreadable key={url}>
        <Canvas shadows="soft" camera={{ position: [1, 0.8, 1], fov: 35 }}>
          <ambientLight intensity={1.1} />
          <directionalLight position={[-4, 2, -3]} intensity={0.8} />
          <Suspense fallback={null}><Model url={url} wire={wire} hidden={hidden} way={way} playing={playing} onRead={read} /></Suspense>
          <OrbitControls makeDefault />
          <GizmoHelper alignment="bottom-left" margin={[52, 52]}><GizmoViewport scale={30} /></GizmoHelper>
        </Canvas>
      </Unreadable>
      {parts.length > 1 && !motion && <div role="group" aria-label="View of the parts" className="absolute bottom-3 left-1/2 flex -translate-x-1/2 gap-0.5 rounded-full border border-line bg-surface-0/90 p-1">
        {WAYS.map(([id, label, Icon]) => <button key={id} type="button" aria-pressed={way === id} onClick={() => setWay(id)}
          className={"flex items-center gap-1.5 whitespace-nowrap rounded-full px-3 py-1.5 text-[11px] font-medium " + (way === id ? "bg-ink text-ground" : "text-ink-3 hover:text-ink")}><Icon size={13} />{label}</button>)}
      </div>}
      <div className="absolute right-2 top-2 flex max-h-[80%] w-36 flex-col gap-1 rounded-md border border-line bg-surface-0/90 p-2 text-[11px]">
        <label className="flex items-center gap-1.5"><input type="checkbox" checked={wire} onChange={(e) => setWire(e.target.checked)} />Wireframe</label>
        {parts.length > 1 && <details className="flex min-h-0 flex-col border-t border-line pt-1">
          <summary className="cursor-pointer text-ink-4">{parts.length} parts</summary>
          <ul className="max-h-[50vh] space-y-0.5 overflow-y-auto">
            {parts.map((name, i) => <li key={name}><label className="flex items-center gap-1.5">
              <input type="checkbox" checked={!hidden.has(name)} onChange={() => toggle(name)} />
              <span className="truncate">{name.length === 36 ? `Part ${i + 1}` : name}</span>
            </label></li>)}
          </ul>
        </details>}
      </div>
    </div>{motion && <Player motion={motion} playing={playing} />}</div>
  );
}
