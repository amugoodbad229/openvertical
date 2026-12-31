import { useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { Euler } from "three";
import type { Pose } from "@/components/studio/Model3D";
import type { Playing } from "@/components/studio/Player";
import { num } from "@/lib/api";
import { ChevronDown, ChevronRight, ScanEye, Search, X } from "@/lib/keyline";
import { last, tree, type Branch } from "@/lib/recording";

/** How much of a 3D view the open list covers at its left. */
export const LISTED = 252;

/** The moment on screen, for what has to follow it. Only what uses this is drawn again, never the whole page. */
export function useMoment(playing: RefObject<Playing>) {
  const [at, setAt] = useState(playing.current.at);
  useEffect(() => {
    let frame = 0;
    const look = () => { setAt(playing.current.at); frame = requestAnimationFrame(look); };
    look();
    return () => cancelAnimationFrame(frame);
  }, [playing]);
  return at;
}

export const Facts = ({ rows }: { rows: ([string, ReactNode] | false | null | undefined | "" | 0)[] }) => <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-[11.5px]">
  {rows.map((r) => !!r && <div key={r[0]} className="contents"><dt className="text-ink-4">{r[0]}</dt><dd className="min-w-0 break-words text-right font-mono tabular-nums text-ink-2">{r[1]}</dd></div>)}</dl>;

/** Where a part is at this moment, how it is turned and how large it is. */
function Where({ path, parts, playing, probe }: { path: string; parts: number; playing: RefObject<Playing>; probe: RefObject<((name: string) => Pose | null) | null> }) {
  useMoment(playing);
  const pose = probe.current?.(path), turn = pose?.turn && new Euler().setFromQuaternion(pose.turn, "ZYX"), mm = (v: number) => num(Math.abs(v) < 5e-7 ? 0 : v * 1000);
  return <Facts rows={[parts > 1 && ["Parts", parts], pose && [turn ? "x, y, z" : "Centre", <>{mm(pose.at.x)}, {mm(pose.at.y)}, {mm(pose.at.z)} mm</>], turn && ["Turn", <>{[turn.x, turn.y, turn.z].map((r) => num(Math.round((r * 1800) / Math.PI) / 10)).join(", ")}°</>], pose && ["Size", <>{mm(pose.size.x)} × {mm(pose.size.y)} × {mm(pose.size.z)} mm</>]]} />;
}

/** Every part under its path. A click lights it with everything below it, another one puts it out. `hidden`: what the recording itself does not show. */
function Parts({ branches, count, hidden, lit, picked, onPick }: { branches: Branch[]; count: number; hidden: Set<string>; lit: Set<string>; picked: string; onPick: (branch: Branch) => void }) {
  const [words, setWords] = useState(""), [open, setOpen] = useState<Record<string, boolean>>({});
  const list = useRef<HTMLUListElement>(null), wanted = words.trim().toLowerCase();
  useEffect(() => { list.current?.querySelector(`[data-path="${CSS.escape(picked)}"]`)?.scrollIntoView({ block: "nearest" }); }, [picked]);
  const row = (b: Branch, depth: number): ReactNode => {
    if (wanted && !b.leaves.some((p) => p.toLowerCase().includes(wanted))) return null;
    const many = b.children.length > 0, on = b.leaves.filter((p) => lit.has(p)).length, all = on === b.leaves.length, holds = on > 0 && !all;
    const unfolded = many && (wanted ? true : open[b.path] ?? (holds || (depth === 0 && branches.length <= 6 && b.children.length <= 12)));
    const dim = lit.size ? !on : b.leaves.every((p) => hidden.has(p));
    return <li key={b.path}>
      <div role="treeitem" aria-expanded={many ? unfolded : undefined} aria-selected={all} data-path={b.path} className={"flex h-6 items-center rounded-md pr-2 text-[11.5px] " + (all ? "bg-surface-3 font-medium text-ink" : dim ? "text-ink-4 hover:bg-surface-2" : "text-ink-2 hover:bg-surface-2")} style={{ paddingLeft: 4 + depth * 12 }}>
        <button type="button" tabIndex={many ? 0 : -1} aria-label={unfolded ? "Fold" : "Unfold"} onClick={() => setOpen({ ...open, [b.path]: !unfolded })} className={"grid size-4 shrink-0 place-items-center text-ink-4 " + (many ? "" : "invisible")}>{unfolded ? <ChevronDown size={11} /> : <ChevronRight size={11} />}</button>
        <button type="button" title={b.path} onClick={() => onPick(b)} className="flex h-full min-w-0 flex-1 items-center gap-1.5 text-left"><span className="truncate">{b.label}</span>{many && !unfolded && <span className="shrink-0 text-ink-4">{b.leaves.length}</span>}</button>
        {on > 0 && <span aria-hidden className={"size-2 shrink-0 rounded-full border border-contour " + (all ? "bg-contour" : "")} />}
      </div>
      {unfolded && <ul role="group">{b.children.map((c) => row(c, depth + 1))}</ul>}
    </li>;
  };
  return <>
    {count > 12 && <label className="flex shrink-0 items-center gap-2 px-3 py-1.5 text-ink-4"><Search size={12} /><input aria-label="Search parts" value={words} onChange={(e) => setWords(e.target.value)} placeholder="Search" className="w-full bg-transparent text-[11.5px] text-ink placeholder:text-ink-4 focus:outline-none" /></label>}
    <ul ref={list} role="tree" aria-multiselectable aria-label="Parts" className="min-h-0 flex-1 overflow-y-auto px-1.5 pb-2">{branches.map((b) => row(b, 0))}</ul>
  </>;
}

const float = "rounded-xl border border-line bg-surface-0/90 shadow-[0_8px_24px_-12px_#000] backdrop-blur";
const knob = "flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-xs text-ink-2 hover:bg-surface-2 hover:text-ink aria-pressed:bg-surface-3 aria-pressed:text-ink";

export interface Lit { lit: Set<string>; /** The part, or the group of parts, that was lit last. */ picked: string; pick: (path: string, leaves: string[]) => void; clear: () => void }
/** What is lit in a 3D view: a click lights a part or a group, another one puts it out. */
export function useLit(): Lit {
  const [{ lit, picked }, setLit] = useState<{ lit: Set<string>; picked: string }>({ lit: new Set(), picked: "" });
  return {
    lit, picked, clear: () => setLit({ lit: new Set(), picked: "" }),
    pick: (path, leaves) => setLit((was) => {
      const next = new Set(was.lit), off = leaves.every((p) => next.has(p));
      for (const p of leaves) if (off) next.delete(p); else next.add(p);
      return { lit: next, picked: off ? [...next].at(-1) ?? "" : path };
    }),
  };
}

const NONE: Set<string> = new Set();
/** The parts of a model, listed on its 3D view, and where the one that was lit last is. The same for a recording and for CAD. */
export function PartsPanel({ names, hidden = NONE, own, xray, onXray, listed, onList, playing, probe }: {
  names: string[]; /** What the file itself does not show. */ hidden?: Set<string>; own: Lit; xray: boolean; onXray: () => void; listed: boolean; onList: () => void; playing: RefObject<Playing>; probe: RefObject<((name: string) => Pose | null) | null>;
}) {
  const { lit, picked, pick, clear } = own, branches = useMemo(() => tree(names.map((path) => ({ path, kind: "part" as const })))
    .map((b) => (/^[0-9a-f-]{36}$/i.test(b.path) ? { ...b, label: `Part ${names.indexOf(b.path) + 1}` } : b)), [names]); // a part without a name has only a long number
  const find = (list: Branch[]): Branch | undefined => { for (const b of list) { const hit = b.path === picked ? b : find(b.children); if (hit) return hit; } };
  const branch = picked ? find(branches) : undefined;
  return (
    <div className="pointer-events-none absolute bottom-24 left-3 top-3 flex w-60 flex-col items-start gap-2 [&>*]:pointer-events-auto">
      <div className={float + " flex min-h-0 flex-col overflow-hidden " + (listed ? "w-full" : "shrink-0")}>
        <div className="flex shrink-0 gap-0.5 p-1"><button type="button" aria-expanded={listed} onClick={onList} className={knob + " flex-1"}>{listed ? <ChevronDown size={13} /> : <ChevronRight size={13} />}Parts <span className="text-ink-4">{names.length}</span></button>
          <button type="button" aria-pressed={xray} title="Everything around the picked parts is glass" onClick={onXray} className={knob}><ScanEye size={13} />X-ray</button></div>
        {listed && <Parts branches={branches} count={names.length} hidden={hidden} lit={lit} picked={picked} onPick={(b) => pick(b.path, b.leaves)} />}
      </div>
      {branch && <div className={float + " w-full shrink-0 p-3"}><div className="mb-2 flex items-start gap-2"><span aria-hidden className="mt-1 size-2.5 shrink-0 rounded-full border-2 border-contour" /><p className="min-w-0 flex-1 break-words text-xs font-medium">{last(branch.label)}</p>
        <button type="button" aria-label="Clear the selection" title="Clear the selection" onClick={clear} className="text-ink-4 hover:text-ink"><X size={13} /></button></div>
        <Where path={picked} parts={branch.leaves.length} playing={playing} probe={probe} /></div>}
    </div>
  );
}
