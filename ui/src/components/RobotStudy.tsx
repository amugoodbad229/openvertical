import { useEffect, useState } from "react";
import { API_BASE } from "@/lib/studio";

const path = API_BASE + "/artifacts/panda_study/";

interface Result {
  duration_s: number;
  joints: number;
  peak_joint_torque_nm: number;
  rms_tracking_error_rad: number;
  end_effector_path_m: number;
}

export function RobotStudy() {
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const abort = new AbortController();
    fetch(path + "summary.json", { signal: abort.signal })
      .then((response) => {
        if (!response.ok) throw new Error("No study found");
        return response.json() as Promise<Result>;
      })
      .then(setResult)
      .catch(() => { if (!abort.signal.aborted) setError(true); });
    return () => abort.abort();
  }, []);
  if (!result) return <p role="status" className="p-6 text-sm text-ink-2">{error ? "Saved robot study unavailable." : "Loading robot study…"}</p>;
  const metrics = [
    ["Joint tracking error (RMS)", result.rms_tracking_error_rad.toFixed(4) + " rad"],
    ["Largest simulated joint torque", result.peak_joint_torque_nm.toFixed(2) + " N·m"],
    ["End-effector travel", result.end_effector_path_m.toFixed(3) + " m"],
    ["Duration", result.duration_s.toFixed(1) + " s"],
  ];
  return (
    <section aria-labelledby="panda-study-title" className="min-h-0 flex-1 overflow-y-auto p-4 md:p-7">
      <div className="mx-auto max-w-6xl space-y-5">
        <header>
          <p className="mb-1 text-[11px] font-medium text-ink-3">Reference study · Robot dynamics</p>
          <h1 id="panda-study-title" className="text-2xl font-semibold tracking-tight text-ink">Panda arm tracking</h1>
          <p className="mt-1 text-sm text-ink-2">Track a scripted joint trajectory on a seven-axis robot.</p>
        </header>
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_16rem]">
          <video className="w-full rounded-lg border border-line bg-surface-1" controls muted playsInline preload="metadata"
            src={path + "replay.mp4"} aria-label="Panda arm joint-tracking simulation replay" />
          <aside className="rounded-lg border border-line bg-surface-1 p-4">
            <h2 className="text-sm font-semibold">Tracking results</h2>
            <dl className="mt-4 space-y-3">
              {metrics.map(([name, value]) => <div key={name}>
                <dt className="text-[11px] text-ink-3">{name}</dt><dd className="ov-num text-sm text-ink">{value}</dd>
              </div>)}
            </dl>
          </aside>
        </div>
        <p className="text-xs text-ink-3">Saved simulation with no payload. Not a physical robot test or a learned policy.</p>
      </div>
    </section>
  );
}
