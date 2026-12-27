import { useEffect, useMemo, useRef, useState } from "react";
import { Download, Loader2, Pause, Play, Repeat, ShieldCheck, SkipBack, SkipForward, Waves } from "@/lib/keyline";
import { API_BASE } from "@/lib/studio";

interface StringStat {
  label: string;
  value: string;
}

interface StringSimulation {
  id: string;
  title: string;
  subtitle: string;
  frames: number;
  fps: number;
  duration_s: number;
  width: number;
  height: number;
  frame_pattern: string;
  source_frames: number;
  stats: StringStat[];
  description: string;
}

interface StringManifest {
  generated_at: string;
  simulations: StringSimulation[];
}

const SPEEDS = [0.5, 1, 2] as const;

function phaseLabel(sim: StringSimulation, frame: number): string {
  const ratio = frame / Math.max(1, sim.frames - 1);
  if (sim.id === "bread-tear") {
    if (ratio < 0.35) return "Grasp";
    if (ratio < 0.62) return "Lift";
    if (ratio < 0.8) return "Pull";
    return "Tear";
  }
  if (sim.id === "fluid") {
    if (ratio < 0.2) return "Release";
    if (ratio < 0.6) return "Slosh";
    return "Settle";
  }
  if (sim.id === "pour") {
    if (ratio < 0.2) return "Settle";
    if (ratio < 0.72) return "Pour";
    return "Splash";
  }
  return "Contact pull";
}

function SimulationPlot({ scene, title, frame }: { scene: string; title: string; frame: number }) {
  const viewer = useRef<HTMLIFrameElement>(null);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  useEffect(() => {
    const listen = (event: MessageEvent) => {
      if (event.origin !== window.location.origin || event.source !== viewer.current?.contentWindow ||
          event.data?.scene !== scene) return;
      if (event.data.type === "openvertical-chart-ready") setStatus("ready");
      if (event.data.type === "openvertical-chart-error") setStatus("error");
    };
    window.addEventListener("message", listen);
    const timeout = window.setTimeout(() => setStatus((value) => value === "loading" ? "error" : value), 12000);
    return () => {
      window.removeEventListener("message", listen);
      window.clearTimeout(timeout);
    };
  }, [scene]);
  useEffect(() => {
    if (status === "ready") {
      viewer.current?.contentWindow?.postMessage({ type: "openvertical-frame", frame }, window.location.origin);
    }
  }, [frame, status]);
  return (
    <>
      <iframe ref={viewer} src={"/engineering-plots/viewer.html?scene=" + encodeURIComponent(scene)}
        title={title + " interactive plot"} className="block h-[clamp(19rem,46vh,36rem)] w-full border-0" />
      {status !== "ready" && <p role="status" className="absolute inset-0 grid place-items-center bg-surface-0 text-xs text-ink-3">
        {status === "error" ? "Interactive plot unavailable. Download the replay below." : "Loading plot…"}
      </p>}
    </>
  );
}

export function StringLab({ onOpenVerification }: { onOpenVerification: () => void }) {
  const [manifest, setManifest] = useState<StringManifest | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState("bread-tear");
  const [frame, setFrame] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [speed, setSpeed] = useState<(typeof SPEEDS)[number]>(1);
  const [loop, setLoop] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    fetch(API_BASE + "/artifacts/string_world_ui/index.json")
      .then(async (response) => {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return (await response.json()) as StringManifest;
      })
      .then((data) => {
        if (cancelled) return;
        setManifest(data);
        setSelectedId((current) =>
          data.simulations.some((item) => item.id === current) ? current : data.simulations[0]?.id ?? current,
        );
        setError(null);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Could not load simulations");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const selected = useMemo(
    () => manifest?.simulations.find((item) => item.id === selectedId) ?? manifest?.simulations[0] ?? null,
    [manifest, selectedId],
  );

  useEffect(() => {
    if (!selected) return;
    setFrame(0);
    setPlaying(true);
  }, [selected]);

  useEffect(() => {
    if (!playing || !selected) return;
    const interval = Math.max(30, 1000 / (selected.fps * speed));
    const timer = window.setInterval(() => {
      setFrame((current) => {
        if (current >= selected.frames - 1) return loop ? 0 : current;
        return current + 1;
      });
    }, interval);
    return () => window.clearInterval(timer);
  }, [playing, selected, speed, loop]);

  useEffect(() => {
    if (!loop && selected && frame >= selected.frames - 1) setPlaying(false);
  }, [frame, loop, selected]);

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && ["INPUT", "TEXTAREA", "SELECT", "BUTTON", "A"].includes(target.tagName)) return;
      if (!selected) return;
      if (event.code === "Space") {
        event.preventDefault();
        setPlaying((value) => !value);
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        setFrame((value) => Math.min(selected.frames - 1, value + 1));
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        setFrame((value) => Math.max(0, value - 1));
      } else if (event.key === "Home") {
        event.preventDefault();
        setFrame(0);
      } else if (event.key === "End") {
        event.preventDefault();
        setFrame(selected.frames - 1);
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [selected]);

  if (loading && !manifest) {
    return (
      <section className="flex min-h-0 flex-1 items-center justify-center p-6 text-xs text-ink-3">
        <Loader2 className="mr-2 size-4 animate-spin text-copper" /> Loading Simulations
      </section>
    );
  }

  if (error || !manifest || !selected) {
    return (
      <section className="flex min-h-0 flex-1 items-center justify-center p-6 text-xs text-ink-3">
        <div className="rounded-lg border border-warn/30 bg-warn/5 px-4 py-3 text-warn">
          Simulations unavailable{error ? " (" + error + ")" : ""}.
        </div>
      </section>
    );
  }

  const currentSeconds = frame / selected.fps;
  const phase = phaseLabel(selected, frame);

  return (
    <section className="min-h-0 flex-1 overflow-y-auto p-4">
      <div className="mx-auto flex max-w-[1240px] flex-col gap-4">
        <header className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="ov-kicker">RECORDED RUNS</div>
            <h2 className="mt-1 flex items-center gap-2 text-[18px] font-semibold tracking-[-0.015em]">
              <Waves className="size-4.5 text-copper" /> Engineering simulations
            </h2>
            <p className="mt-1 text-xs leading-relaxed text-ink-3">
              {manifest.simulations.length} saved runs. Choose a simulation, then play or scrub the timeline.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={onOpenVerification}
              className="flex h-8 items-center gap-1.5 rounded-md border border-line px-2.5 text-[11px] text-ink-2 hover:bg-surface-2"
            >
              <ShieldCheck className="size-3.5 text-pass" /> Verification
            </button>
          </div>
        </header>

        <div className="grid grid-cols-2 gap-2 xl:grid-cols-4">
          {manifest.simulations.map((sim) => {
            const active = sim.id === selected.id;
            return (
              <button
                key={sim.id}
                type="button"
                aria-pressed={active}
                onClick={() => setSelectedId(sim.id)}
                className={
                  "rounded-lg border px-3 py-2.5 text-left transition-colors " +
                  (active ? "border-copper/60 bg-surface-2" : "border-line bg-surface-0 hover:bg-surface-1")
                }
              >
                <span className="flex items-center justify-between gap-2">
                  <span className="text-[12px] font-medium text-ink">{sim.title}</span>
                  <span className="font-mono text-[9.5px] text-ink-4">{sim.frames}f</span>
                </span>
                <span className="mt-1 block truncate text-[10px] text-ink-3">{sim.subtitle}</span>
                <span className="mt-2 flex items-center justify-between gap-2 text-[9.5px] text-ink-4">
                  <span>Replay</span>
                  <span className="font-mono">{sim.duration_s.toFixed(1)}s</span>
                </span>
              </button>
            );
          })}
        </div>

        <div className="overflow-hidden rounded-lg border border-line bg-surface-0">
          <div className="ov-study-view relative">
            <SimulationPlot key={selected.id} scene={selected.id} title={selected.title} frame={frame} />
            <div className="pointer-events-none absolute left-3 top-3 flex items-center gap-2 rounded-md border border-line/80 bg-ground/70 px-2.5 py-1.5 text-[10px] backdrop-blur-md">
              <span className="font-medium text-ink">{selected.title}</span>
              <span className="text-ink-4">·</span>
              <span className="text-copper-2">{phase}</span>
            </div>
            <div className="pointer-events-none absolute right-3 top-3 rounded-md border border-line/80 bg-ground/70 px-2.5 py-1.5 font-mono text-[10px] text-ink-2 backdrop-blur-md">
              {String(frame + 1).padStart(2, "0")} / {selected.frames}
            </div>
          </div>

          <div className="border-t border-line p-3">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => setPlaying((value) => !value)}
                aria-label={playing ? "Pause simulation" : "Play simulation"}
                title={playing ? "Pause (Space)" : "Play (Space)"}
                className="flex size-8 items-center justify-center rounded-md bg-copper text-primary-foreground hover:bg-copper-2"
              >
                {playing ? <Pause className="size-3.5" /> : <Play className="size-3.5" />}
              </button>
              <button
                type="button"
                onClick={() => setFrame((value) => Math.max(0, value - 1))}
                aria-label="Previous frame"
                title="Previous frame (Left)"
                className="flex size-8 items-center justify-center rounded-md border border-line text-ink-2 hover:bg-surface-2"
              >
                <SkipBack className="size-3.5" />
              </button>
              <button
                type="button"
                onClick={() => setFrame((value) => Math.min(selected.frames - 1, value + 1))}
                aria-label="Next frame"
                title="Next frame (Right)"
                className="flex size-8 items-center justify-center rounded-md border border-line text-ink-2 hover:bg-surface-2"
              >
                <SkipForward className="size-3.5" />
              </button>

              <input
                type="range"
                className="ov-range min-w-[160px] flex-1"
                min={0}
                max={selected.frames - 1}
                value={frame}
                onPointerDown={() => setPlaying(false)}
                onChange={(event) => setFrame(Number(event.target.value))}
                aria-label="Simulation frame"
              />
              <span className="font-mono text-[10px] text-ink-3">
                {currentSeconds.toFixed(2)} / {selected.duration_s.toFixed(2)} s
              </span>

              <div className="flex items-center gap-0.5 rounded-md border border-line bg-ground p-0.5">
                {SPEEDS.map((value) => (
                  <button
                    key={value}
                    type="button"
                    onClick={() => setSpeed(value)}
                    className={
                      "h-6 rounded px-1.5 font-mono text-[10px] transition-colors " +
                      (speed === value ? "bg-surface-3 text-ink" : "text-ink-4 hover:text-ink-2")
                    }
                  >
                    {value}×
                  </button>
                ))}
              </div>
              <button
                type="button"
                onClick={() => setLoop((value) => !value)}
                aria-label="Loop playback"
                aria-pressed={loop}
                title={loop ? "Loop on" : "Loop off"}
                className={
                  "flex size-8 items-center justify-center rounded-md border transition-colors " +
                  (loop ? "border-copper/50 bg-surface-2 text-copper" : "border-line text-ink-4 hover:text-ink-2")
                }
              >
                <Repeat className="size-3.5" />
              </button>
            </div>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-5">
          {selected.stats.map((stat) => (
            <div key={stat.label} className="rounded-md border border-line bg-surface-0 px-3 py-2">
              <div className="text-[9.5px] text-ink-4">{stat.label}</div>
              <div className="mt-0.5 font-mono text-[12px] font-medium text-ink-2">{stat.value}</div>
            </div>
          ))}
        </div>

        <div className="flex flex-wrap items-start justify-between gap-3 text-[10.5px] leading-relaxed text-ink-3">
          <p className="max-w-3xl">{selected.id === "filament"
            ? "The plot follows the cable nodes as the pads pull the cable."
            : selected.id === "bread-tear"
              ? "Colors distinguish the two main fragments and crumbs. The plot shows material points only."
              : selected.description} Scroll to zoom or drag to pan. Dense frames show a sampled projection.</p>
          <div className="flex shrink-0 items-center gap-3 text-ink-4">
            <span className="hidden sm:inline">Space play/pause · ←/→ step · Home/End jump</span>
            <a
              href={API_BASE + "/artifacts/string_world_ui/" + selected.id + "/replay.gif"}
              download={selected.id + ".gif"}
              className="flex items-center gap-1 text-copper hover:text-copper-2"
            >
              <Download className="size-3" /> Download replay
            </a>
          </div>
        </div>
      </div>
    </section>
  );
}
