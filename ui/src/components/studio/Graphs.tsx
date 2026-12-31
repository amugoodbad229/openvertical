import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { scaleLinear, scaleLog } from "d3-scale";
import { fileUrl, num, type Detail } from "@/lib/api";
import { graph, off, range, reads, type Graph, type Line } from "@/lib/graph";
import { Download, Maximize2, Minimize2 } from "@/lib/keyline";

const PICTURE = /\.(png|jpe?g|svg|gif|html)$/i;
const stem = (name: string) => name.replace(/\.[^.]+$/, "");
const words = (name: string) => { const own = stem(name).split("/").pop()!.replace(/[_-]+/g, " "); return own[0].toUpperCase() + own.slice(1); };
const color = (l: Line) => `var(--line-${(l.color % 5) + 1})`;
const DASH = ["", "7 4", "8 3 2 3", "2 4"];

/** The graphs and the pictures a run left. What belongs to a graph is not a picture of its own. */
export function figures(files: string[]) {
  const graphs = files.filter((n) => /^graphs\/[^/]+\.json$/.test(n)), drawn = new Set(graphs.map(stem));
  return { graphs, pictures: files.filter((n) => PICTURE.test(n) && !n.startsWith("view/") && !drawn.has(stem(n))) };
}

const quiet = "rounded px-1.5 py-0.5 text-[11px] text-ink-3 hover:bg-surface-3 hover:text-ink";
function Card({ title, links, big, onBig, children }: { title: string; links: ReactNode; big: boolean; onBig?: () => void; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex min-h-0 min-w-0 flex-col overflow-hidden rounded-xl border border-line bg-surface-1">
      <header className="flex h-8 shrink-0 items-center gap-0.5 border-b border-line/50 pl-3 pr-1.5 text-[11.5px]">
        <span title={title} className="min-w-0 flex-1 truncate font-medium text-ink-2">{title}</span>{links}
        {onBig && <button type="button" aria-label={`${big ? "Make smaller:" : "Enlarge"} ${title}`} onClick={onBig} className={quiet}>{big ? <Minimize2 size={12} /> : <Maximize2 size={12} />}</button>}
      </header>
      <div className="relative min-h-0 flex-1">{children}</div>
    </section>
  );
}

/** Fills the page with one of them, or shows them all. */
function Wall({ names, tall, children }: { names: string[]; tall: string; children: (name: string, big: boolean, turn: () => void) => ReactNode }) {
  const [picked, setPicked] = useState(""), big = names.includes(picked) || names.length === 1;
  return (
    <div onKeyDown={(e) => { if (e.key === "Escape") setPicked(""); }} className="@container h-full overflow-y-auto bg-ground p-2">
      <div className={big ? "grid h-full" : `grid min-h-full gap-2 ${tall} @3xl:grid-cols-2 @7xl:grid-cols-3`}>
        {(names.includes(picked) ? [picked] : names).map((name) => children(name, big, () => setPicked(picked === name ? "" : name)))}
      </div>
    </div>
  );
}

function Chart({ graph: g }: { graph: Graph }) {
  const box = useRef<HTMLDivElement>(null), [[W, H], setSize] = useState([0, 0]), [at, setAt] = useState<number | null>(null);
  useEffect(() => {
    const seen = new ResizeObserver(([e]) => setSize([e.contentRect.width, e.contentRect.height]));
    seen.observe(box.current!);
    return () => seen.disconnect();
  }, []);
  const L = 54, R = 14, T = 8, B = 38, logX = g.log.includes("x"), logY = g.log.includes("y");
  const [x, y] = useMemo(() => [
    (logX ? scaleLog() : scaleLinear()).domain(range(g.lines, "x", logX)).range([L, Math.max(L + 1, W - R)]),
    (logY ? scaleLog() : scaleLinear()).domain(range(g.lines, "y", logY)).range([Math.max(T + 1, H - B), T]),
  ], [g, W, H, logX, logY]);
  // Drawn once; only the marker moves over them. shortcut: every point is drawn, thin them out once graphs come with more than about 20,000.
  const marks = useMemo(() => g.lines.map((l) => l.points
    ? <g key={l.name} stroke={color(l)} strokeWidth={1.6}>{l.x.map((v, i) => <g key={i}>
      {l.error && <path d={`M${x(v)} ${y(l.y[i] + l.error[i])}V${logY && l.y[i] <= l.error[i] ? H - B : y(l.y[i] - l.error[i])}`} strokeWidth={1} opacity={0.35} />}
      <circle cx={x(v)} cy={y(l.y[i])} r={3.6} fill="var(--color-surface-1)" /></g>)}</g>
    : <path key={l.name} d={"M" + l.x.map((v, i) => `${x(v).toFixed(1)} ${y(l.y[i]).toFixed(1)}`).join("L")} fill="none" stroke={color(l)} strokeWidth={2} strokeDasharray={DASH[l.color % 4]} strokeLinejoin="round" />), [g, x, y, H, logY]);
  const few = (scale: typeof x, count: number) => { const t = scale.ticks(count), tens = t.filter((v) => Number.isInteger(+Math.log10(v).toFixed(6))); return t.length <= count * 1.6 ? t : tens.length > 1 ? tens : t.filter((_, i) => i % Math.ceil(t.length / count) === 0); };
  // Beside a measured point the marker goes to it, so that both numbers are for the same place.
  const move = (e: React.PointerEvent<HTMLDivElement>) => {
    const px = e.clientX - e.currentTarget.getBoundingClientRect().left;
    const close = g.lines.filter((l) => l.points).flatMap((l) => l.x).reduce<number | null>((best, v) => (Math.abs(x(v) - px) < (best === null ? 9 : Math.abs(x(best) - px)) ? v : best), null);
    setAt(px < L || px > W - R ? null : close ?? x.invert(px));
  };
  return (
    <div className="absolute inset-0 flex flex-col">
      <ul className="flex max-h-[40%] shrink-0 flex-wrap gap-x-4 gap-y-0.5 overflow-y-auto px-3 pt-1.5 text-[11px] text-ink-3">
        {g.lines.map((l) => { const v = at === null ? null : reads(l, at, Math.abs(x.invert(x(at) + 0.5) - at)); return (
          <li key={l.name} className="flex items-center gap-1.5">
            <svg width="16" height="8" aria-hidden stroke={color(l)}>{l.points ? <circle cx="8" cy="4" r="3" fill="none" strokeWidth="1.6" /> : <path d="M0 4H16" strokeWidth="2" strokeDasharray={DASH[l.color % 4]} />}</svg>
            <span>{l.name}</span>
            {v !== null && <span className="font-mono tabular-nums text-ink">{num(v)}</span>}
            {at === null && l.miss && <span className="text-ink-2" title={`Typical distance of ${l.of} from the measured points (root mean square), in % of the largest of them. ${l.miss.points} of ${l.miss.all} points can be compared.`}>{off(l)}</span>}
          </li>); })}
      </ul>
      <div ref={box} onPointerMove={move} onPointerLeave={() => setAt(null)} className="relative min-h-0 flex-1">
        {W > 0 && <svg width={W} height={H} role="img" aria-label={`${g.title}: ${g.y} against ${g.x}`} className="absolute inset-0 text-[10px]">
          {few(y, Math.max(3, H / 45)).map((t) => <g key={t}><path d={`M${L} ${y(t)}H${W - R}`} stroke="var(--color-line)" strokeWidth={t === 0 ? 2 : 1} />
            <text x={L - 7} y={y(t) + 3.5} textAnchor="end" fill="var(--color-ink-4)">{logY ? num(t) : y.tickFormat(Math.max(3, H / 45))(t)}</text></g>)}
          {few(x, Math.max(3, W / 80)).map((t) => <g key={t}><path d={`M${x(t)} ${H - B}v4`} stroke="var(--color-line-strong)" /><text x={x(t)} y={H - B + 15} textAnchor="middle" fill="var(--color-ink-4)">{logX ? num(t) : x.tickFormat(Math.max(3, W / 80))(t)}</text></g>)}
          <path d={`M${L} ${H - B}H${W - R}`} stroke="var(--color-line-strong)" />
          <text x={(L + W - R) / 2} y={H - 6} textAnchor="middle" fill="var(--color-ink-3)">{g.x}</text>
          <text transform={`translate(11 ${(T + H - B) / 2}) rotate(-90)`} textAnchor="middle" fill="var(--color-ink-3)">{g.y}</text>
          {marks}
          {at !== null && <g pointerEvents="none"><path d={`M${x(at)} ${T}V${H - B}`} stroke="var(--color-ink-3)" />
            {g.lines.map((l) => { const v = reads(l, at, Math.abs(x.invert(x(at) + 0.5) - at)); return v !== null && <circle key={l.name} cx={x(at)} cy={y(v)} r={l.points ? 5 : 3} fill={color(l)} />; })}
            <rect x={x(at) - 24} y={H - B + 4} width={48} height={15} rx={3} fill="var(--color-surface-3)" /><text x={x(at)} y={H - B + 15} textAnchor="middle" fill="var(--color-ink)">{num(at)}</text></g>}
        </svg>}
      </div>
    </div>
  );
}

const KINDS = ["pdf", "png", "svg", "csv"];
/** One button for the files a paper needs, as far as they are there. */
function Files({ run, name, title }: { run: Detail; name: string; title: string }) {
  const [open, setOpen] = useState(false), files = KINDS.map((kind) => ({ file: `${stem(name)}.${kind}`, kind })).filter((f) => run.files.includes(f.file));
  if (!files.length) return null;
  return (
    <div className="relative" onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false); }}
      onKeyDown={(e) => { if (open && e.key === "Escape") { e.stopPropagation(); setOpen(false); e.currentTarget.querySelector("button")!.focus(); } }}>
      <button type="button" aria-expanded={open} aria-label={`Download ${title}`} onClick={(e) => { e.currentTarget.focus(); setOpen(!open); }} className={`block ${quiet} ${open ? "bg-surface-3 text-ink" : ""}`}><Download size={12} /></button>
      {open && <ul className="absolute left-1/2 top-full z-20 mt-1 -translate-x-1/2 rounded-md border border-line bg-surface-2 p-0.5 shadow-lg">{files.map((f) =>
        <li key={f.file}><a href={fileUrl(run.id, f.file)} download onClick={() => setOpen(false)} className="block rounded px-1.5 py-0.5 text-center text-[11px] text-ink-2 hover:bg-surface-3 hover:text-ink">{f.kind}</a></li>)}</ul>}
    </div>
  );
}

function Drawn({ run, name, big, onBig }: { run: Detail; name: string; big: boolean; onBig?: () => void }) {
  const [text, setText] = useState<string | null>(null), url = `${fileUrl(run.id, name)}?v=${run.versions?.[name] ?? 0}`;
  useEffect(() => {
    const stop = new AbortController();
    fetch(url, { signal: stop.signal }).then((r) => (r.ok ? r.text() : "")).then(setText).catch(() => { if (!stop.signal.aborted) setText(""); });
    return () => stop.abort();
  }, [url]);
  const g = useMemo(() => (text === null ? null : graph(text)), [text]);
  return (
    <Card title={g?.title || words(name)} big={big} onBig={onBig}
      links={<Files run={run} name={name} title={g?.title || words(name)} />}>
      {g ? <Chart graph={g} /> : text !== null && <p className="p-3 text-xs text-ink-4">This graph could not be read.</p>}
    </Card>
  );
}

export const Graphs = ({ run, names }: { run: Detail; names: string[] }) => <Wall names={names} tall="auto-rows-[minmax(270px,1fr)]">{(name, big, turn) =>
  <Drawn key={name} run={run} name={name} big={big} onBig={names.length > 1 ? turn : undefined} />}</Wall>;

/** A picture for a paper has far more points than the page: a click shows them one to one, right where it was. */
function Picture({ src, name }: { src: string; name: string }) {
  const [near, setNear] = useState<[number, number] | null>(null), box = useRef<HTMLDivElement>(null);
  useEffect(() => { const b = box.current; if (near && b) b.scrollTo(b.scrollWidth * near[0] - b.clientWidth / 2, b.scrollHeight * near[1] - b.clientHeight / 2); }, [near]);
  return (
    <div ref={box} className="absolute inset-0 grid overflow-auto p-2">
      <button type="button" aria-label={near ? `Show all of ${name}` : `Look closely at ${name}`} aria-pressed={!!near} className={near ? "cursor-zoom-out" : "min-h-0 cursor-zoom-in"}
        onClick={(e) => { if (near) return setNear(null); const r = e.currentTarget.querySelector("img")!.getBoundingClientRect(); setNear(e.detail ? [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height] : [0.5, 0.5]); }}>
        <img src={src} alt={words(name)} className={near ? "max-w-none rounded" : "m-auto max-h-full max-w-full rounded"} /></button>
    </div>
  );
}

export const Pictures = ({ run, names }: { run: Detail; names: string[] }) => <Wall names={names} tall="auto-rows-[300px]">{(name, big, turn) => {
  const src = `${fileUrl(run.id, name)}?v=${run.versions?.[name] ?? 0}`, page = /\.html$/i.test(name);
  return <Card key={name} title={words(name)} big={big} onBig={names.length > 1 ? turn : undefined} links={<Files run={run} name={name} title={words(name)} />}>
    {/* A page brings its own program of more than a megabyte, so it is only started when somebody wants to see it. */}
    {page ? (big ? <iframe title={words(name)} src={src} sandbox="allow-scripts allow-downloads" className="h-full w-full border-0 bg-surface-0" />
      : <button type="button" onClick={turn} className="absolute inset-0 text-xs text-ink-3 hover:bg-surface-2 hover:text-ink">Open</button>)
      : big ? <Picture src={src} name={name} />
      : <button type="button" onClick={turn} aria-label={`Enlarge ${words(name)}`} className="absolute inset-0 grid p-2"><img src={src} alt="" loading="lazy" decoding="async" className="m-auto max-h-full max-w-full rounded" /></button>}
  </Card>;
}}</Wall>;
