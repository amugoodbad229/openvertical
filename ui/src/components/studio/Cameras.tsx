import { useEffect, useRef, useState } from "react";
import { send } from "@/lib/api";
import { API_BASE } from "@/lib/studio";
import { Lock, RotateCw } from "@/lib/keyline";

const URL_ = `${API_BASE}/api/cameras`;
/** One place on the robot, and the camera that is there. */
export interface Place { id: string; name: string; device: string | null; camera: string | null; rotate: number; /** Exposure, gain and white balance stay as they are. */ fixed: boolean; error: string | null; state: "none" | "starting" | "live" | "lost"; /** Pictures a second. */ rate: number }
interface Told { on: boolean; /** Nothing until they were looked for. */ devices: { id: string; name: string }[] | null; places: Place[]; take: { run: string; /** Nothing while it is being prepared. */ seconds: number | null; missed: number } | null }

/** Where each camera goes on a robot with two arms, as on Flash ALOHA and Live Imitation. */
const WHERE: Record<string, string> = { left: "On the left wrist, looking along the fingers.", overhead: "On a stand above both arms, looking down at the work.", right: "On the right wrist, looking along the fingers." };
const pause = (ms: number) => new Promise((done) => setTimeout(done, ms));
const minutes = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

/** How the cameras are doing. They are on only for as long as somebody asks with `look`. */
export function useCameras(look: boolean): [Told | null, (told: Told) => void] {
  const [told, setTold] = useState<Told | null>(null);
  useEffect(() => {
    let here = true;
    void (async () => {
      while (here) {
        try {
          const now = look ? await send<Told>(`${URL_}/watch`, {}) : (await (await fetch(URL_)).json()) as Told;
          if (here) setTold(now);
        } catch { /* the page says that the service is away */ }
        await pause(look ? 500 : 5000);
      }
    })();
    return () => { here = false; };
  }, [look]);
  return [told, setTold];
}

/** What a camera sees now. */
export function Live({ place }: { place: Place }) {
  const spot = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    let here = true, seen = 0;
    void (async () => {
      while (here) {
        try {
          const answer = await fetch(`${URL_}/${place.id}/picture?after=${seen}`);
          if (answer.status !== 200) { seen = 0; await pause(200); continue; }
          seen = Number(answer.headers.get("X-Number"));
          const picture = await createImageBitmap(await answer.blob()), canvas = spot.current;
          if (canvas) {
            if (canvas.width !== picture.width || canvas.height !== picture.height) Object.assign(canvas, { width: picture.width, height: picture.height });
            canvas.getContext("2d")!.drawImage(picture, 0, 0);
          }
          picture.close();
        } catch { await pause(500); }
      }
    })();
    return () => { here = false; };
  }, [place.id, place.device]);
  return <span className="absolute inset-0 block">
    <canvas ref={spot} role="img" aria-label={`${place.name}, live`} className={"h-full w-full object-contain " + (place.state === "live" ? "" : "opacity-25")} />
    {place.state !== "live" && <span className="absolute inset-0 grid place-items-center text-xs">{place.state === "lost" ? <b className="font-semibold text-fail">Not connected</b> : <span className="text-ink-3">Starting</span>}</span>}
  </span>;
}

const tool = "grid size-7 shrink-0 place-items-center rounded-lg text-ink-3 hover:bg-surface-3 hover:text-ink aria-pressed:bg-surface-3 aria-pressed:text-ink disabled:opacity-40";

function Spot({ place, told, onTold, onError }: { place: Place; told: Told; onTold: (told: Told) => void; onError: (words: string) => void }) {
  const tell = (change: object) => { onError(""); void send<Told>(`${URL_}/${place.id}`, change).then(onTold).catch((e: Error) => onError(e.message)); };
  const found = told.devices ?? [], taken = (id: string) => told.places.find((p) => p.device === id && p.id !== place.id);
  const called = (d: { id: string; name: string }) => { const same = found.filter((o) => o.name === d.name); return d.name + (same.length > 1 ? ` ${same.indexOf(d) + 1}` : ""); };
  return <section aria-label={place.name} className={"flex min-h-0 min-w-0 flex-col overflow-hidden rounded-xl border border-line bg-surface-1 " + (place.id === "overhead" ? "lg:col-start-1 lg:row-span-2 lg:row-start-1" : "")}>
    <header className="flex h-10 shrink-0 items-center gap-1 pl-3 pr-1.5">
      <h2 className="mr-auto min-w-0 truncate text-[13px] font-semibold">{place.name}</h2>
      {place.state === "live" && <span title="Pictures a second" className="px-1 font-mono text-[11px] tabular-nums text-ink-4">{place.rate}/s</span>}
      <select aria-label={`Camera for ${place.name}`} disabled={!!told.take} value={place.device ?? ""} onChange={(e) => tell({ device: e.target.value || null })}
        className="h-7 min-w-0 max-w-44 truncate rounded-lg border border-line-strong bg-surface-1 px-1.5 text-xs text-ink-2 hover:bg-surface-3">
        <option value="">{place.device ? "No camera" : "Choose a camera"}</option>
        {place.device && !found.some((d) => d.id === place.device) && <option value={place.device}>{place.camera}</option>}
        {found.map((d) => <option key={d.id} value={d.id}>{called(d)}{taken(d.id) ? `, now ${taken(d.id)!.name}` : ""}</option>)}
      </select>
      {place.device && <><button type="button" aria-label="Turn the picture" title="Turn the picture" onClick={() => tell({ rotate: (place.rotate + 90) % 360 })} className={tool}><RotateCw size={14} /></button>
        <button type="button" aria-label="Hold exposure and colour" aria-pressed={place.fixed} title="Holds exposure, gain and white balance where they are now, so that the pictures a policy learns from stay alike" disabled={place.state !== "live"} onClick={() => tell({ fixed: !place.fixed })} className={tool}><Lock size={14} /></button></>}
    </header>
    <div className="relative min-h-0 flex-1 bg-ground">
      {place.device ? <Live place={place} /> : <div className="absolute inset-0 flex flex-col items-center justify-center gap-5 overflow-y-auto p-4 text-center text-xs text-ink-3">
        {place.id === "overhead" && <img src="/cameras/setup.svg" alt="Two robot arms at a table, a camera on each wrist and one on a stand between them that looks down" className="w-full max-w-lg" />}
        <p>{WHERE[place.id]}</p></div>}
      {place.error && <p role="alert" className="absolute inset-x-0 bottom-0 bg-ground/80 px-3 py-1.5 text-xs text-warn">{place.error}</p>}
    </div>
  </section>;
}

/** The cameras of a real robot, live, and recorded as a run. */
export function CamerasPage({ onRun }: { onRun: (id: string) => void }) {
  const [told, setTold] = useCameras(true), [error, setError] = useState(""), take = told?.take;
  const say = (e: Error) => setError(e.message), live = told?.places.some((p) => p.state === "live");
  const none = told?.devices && !told.devices.length;
  return <main className="flex min-h-0 min-w-0 flex-1 flex-col">
    <div className="flex h-12 shrink-0 items-center gap-3 border-b border-line px-4 text-xs">
      <h1 className="text-sm font-semibold">Cameras</h1>
      <p role="status" className={"min-w-0 truncate " + (error ? "text-fail" : "text-ink-3")}>{error || (!told?.devices ? "Looking for cameras" : none ? "No camera found. Plug in a USB camera." : told.places.some((p) => p.device) ? "" : "Three USB cameras, such as the Arducam of Flash ALOHA or a Logitech C922.")}</p>
      <span className="ml-auto flex shrink-0 items-center gap-3">
        {!!take?.missed && <span className="text-warn">{take.missed} pictures missed</span>}
        {take && <span className="font-mono tabular-nums text-ink-2">{take.seconds === null ? "Getting ready" : minutes(take.seconds)}</span>}
        <button type="button" disabled={!take && !live} onClick={() => { setError(""); void (take ? send<{ run: string }>(`${URL_}/record`, { on: false }).then(({ run }) => onRun(run)) : send<Told>(`${URL_}/record`, { on: true }).then(setTold)).catch(say); }}
          className="flex h-8 items-center gap-2 rounded-lg bg-ink px-3.5 font-medium text-ground hover:bg-ink-2 disabled:opacity-40"><span className={"size-2.5 bg-fail " + (take ? "rounded-[2px]" : "rounded-full")} />{take ? "Stop" : "Record"}</button>
      </span>
    </div>
    {told && <div className="grid min-h-0 flex-1 auto-rows-[minmax(200px,1fr)] gap-2 overflow-y-auto p-2 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] lg:grid-rows-2">{told.places.map((p) => <Spot key={p.id} place={p} told={told} onTold={setTold} onError={setError} />)}</div>}
  </main>;
}
