import { useEffect, useRef } from "react";
import { playTeam, type Scene } from "@/lib/bots";

/** The four workers in a row, playing a scene. */
export function Team({ scene, size }: { scene: Scene; size: number }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => (canvas.current ? playTeam(canvas.current, scene, size) : undefined), [scene, size]);
  return <div aria-hidden="true" className="relative mx-auto max-w-full" style={{ width: 672, height: size }}>
    <canvas ref={canvas} className="pointer-events-none absolute left-0 max-w-none" style={{ top: -size, width: 672, height: size * 2.3 }} />
  </div>;
}
