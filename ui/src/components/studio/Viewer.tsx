import { useState } from "react";
import { Board } from "@/components/studio/Board";
import { Model3D } from "@/components/studio/Model3D";
import { Simulations, simulations } from "@/components/studio/Simulations";
import { fileUrl, type Detail } from "@/lib/api";

const VIEWS = /\.(glb|html|png|jpe?g|svg|gif|mp4|webm)$/i;
/** What a goal can make, by the names its files have. The whole product comes first. */
const MODELS = [["assembly.glb", "Assembly"], ["cad.glb", "CAD"], ["pcb.glb", "PCB"], ["touch.glb", "Touch sensor"], ["motion.glb", "Motion"]];

const WALL = /^simulation(_.*)?\.glb$/;

/** What there is to look at in a run. */
export function shows(run: Detail) {
  const board = run.files.some((n) => n.startsWith("view/pcb/"));
  const models = MODELS.filter(([file]) => run.files.includes(file) || (file === "pcb.glb" && board))
    // A second board or any other model the agent made comes after these, under its own name.
    .concat(run.files.filter((n) => /^[^/]+\.glb$/i.test(n) && !WALL.test(n) && !MODELS.some(([file]) => file === n)).map((n) => [n, n[0].toUpperCase() + n.slice(1, -4).replace(/[_-]/g, " ")]));
  const others = run.files.filter((name) => VIEWS.test(name) && !WALL.test(name) && !name.startsWith("view/") && !models.some(([file]) => file === name));
  const own = run.runs.find((r) => r.id === run.id), working = run.stage === "simulate" && run.status === "running";
  const many = !!own && (working || Object.keys(own.fields ?? {}).length > 0) && simulations(own).length > 0;
  return { board, models, others, working, many, any: many || !!models.length || !!others.length };
}

/** `sims`: the simulations come up first even when they are done. */
export function Viewer({ run, sims = false }: { run: Detail; sims?: boolean }) {
  const { board, models, others, working, many } = shows(run);
  const [picked, setPicked] = useState("");
  const [listed, setListed] = useState(false);
  // While they run they come up by themselves; afterwards the product does.
  const wall = many && (picked === "simulations" || (!picked && !listed && (sims || working || !models.length)));
  const plots = !wall && (listed || !models.length);
  const model = models.find(([file]) => file === picked) ?? models[0];
  const open = model && !plots ? model[0] : others.includes(picked) ? picked : others.find((n) => n.endsWith(".glb")) ?? others[0] ?? "";
  // A file that is made again gets a new address, so the newest one is always on screen.
  const src = (name: string) => `${fileUrl(run.id, name)}?v=${run.versions?.[name] ?? 0}`;
  if (!open && !wall) return <p className="p-6 text-xs text-ink-3">No models or plots yet.</p>;
  const url = src(open);
  const chip = (on: boolean) => "shrink-0 rounded-full px-3 py-1 text-xs " + (on ? "bg-surface-3 font-medium text-ink" : "text-ink-3 hover:text-ink");
  return (
    <div className="flex h-full min-h-0 flex-col">
      {(!!models.length || (many && !!others.length)) && <div role="group" aria-label="Models" className="flex shrink-0 items-center gap-1 overflow-x-auto border-b border-line px-3 py-1.5">
        {many && <button type="button" aria-pressed={wall} onClick={() => { setPicked("simulations"); setListed(false); }} className={chip(wall)}>Simulations</button>}
        {models.map(([file, label]) => <button key={file} type="button" aria-pressed={!wall && !plots && file === open} onClick={() => { setPicked(file); setListed(false); }} className={chip(!wall && !plots && file === open)}>{label}</button>)}
        {!!others.length && <button type="button" aria-pressed={plots} onClick={() => setListed(true)} className={chip(plots)}>Plots <span className="text-ink-4">{others.length}</span></button>}
      </div>}
      {wall ? <div className="min-h-0 flex-1"><Simulations run={run} narrow={sims} /></div> : <div className="flex min-h-0 flex-1">
        {plots && <ul className="w-44 shrink-0 space-y-0.5 overflow-y-auto border-r border-line p-2">
          {others.map((name) => (
            <li key={name}><button type="button" aria-pressed={name === open} onClick={() => setPicked(name)}
              className={"block w-full truncate rounded px-2 py-1 text-left text-[11px] " + (name === open ? "bg-surface-3 text-ink" : "text-ink-3 hover:bg-surface-2")}
              title={name}>{name}</button></li>
          ))}
        </ul>}
        <div className="min-h-0 min-w-0 flex-1 bg-surface-1">
          {open === "pcb.glb" && board && !plots ? <Board run={run} src={src} />
            : /\.glb$/i.test(open) ? <Model3D key={open} url={url} />
            : /\.html$/i.test(open) ? <iframe key={url} title={open} src={url} sandbox="allow-scripts allow-downloads" className="h-full w-full border-0 bg-surface-0" />
            : /\.(mp4|webm)$/i.test(open) ? <video key={url} src={url} controls loop className="h-full w-full object-contain" />
            : <img src={url} alt={open} className="h-full w-full object-contain p-3" />}
        </div>
      </div>}
    </div>
  );
}
