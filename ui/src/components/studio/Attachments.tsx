import { useCallback, useEffect, useState } from "react";
import { API_BASE } from "@/lib/studio";
import { fileUrl, type Run } from "@/lib/api";
import { FileText, Loader2, X } from "@/lib/keyline";

const PICTURE = /\.(png|jpe?g|gif|webp|avif|bmp|svg)$/i;
const size = (bytes: number) => (bytes < 1e6 ? `${Math.max(1, Math.round(bytes / 1e3))} KB` : `${(bytes / 1e6).toFixed(1)} MB`);
const kind = (name: string) => (name.includes(".") ? name.split(".").pop()!.slice(0, 5).toUpperCase() : "FILE");

export interface Attached { key: number; name: string; note: string; id?: string; failed?: boolean; preview?: string }
let next = 0;

/** Files waiting in the chat box. Each one is sent to the service at once, so sending the message is instant. */
export function useAttachments() {
  const [files, setFiles] = useState<Attached[]>([]);
  const add = useCallback((list: Iterable<File>) => {
    for (const file of list) {
      const key = next++;
      const change = (patch: Partial<Attached>) => setFiles((all) => all.map((f) => (f.key === key ? { ...f, ...patch } : f)));
      setFiles((all) => [...all, { key, name: file.name, note: size(file.size), preview: PICTURE.test(file.name) ? URL.createObjectURL(file) : undefined }]);
      fetch(`${API_BASE}/api/attachments?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file })
        .then(async (r) => { const d = await r.json(); if (!r.ok) throw new Error(d.message); change({ id: d.id }); })
        // A dropped folder cannot be read as a file; the browser reports that as a failed request.
        .catch((e: Error) => change({ failed: true, note: e instanceof TypeError ? "Could not be read" : e.message }));
    }
  }, []);
  const remove = (key: number) => setFiles((all) => all.filter((f) => f.key !== key));
  return { files, add, remove, clear: () => setFiles([]) };
}

function Card({ name, note, preview, failed, waiting, onRemove, href }: {
  name: string; note: string; preview?: string; failed?: boolean; waiting?: boolean; onRemove?: () => void; href?: string;
}) {
  const body = <>
    <span className="relative flex size-9 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-surface-3 text-ink-2">
      {preview ? <img src={preview} alt="" className="size-full object-cover" /> : <FileText size={17} />}
      {waiting && <span className="absolute inset-0 flex items-center justify-center bg-ground/60"><Loader2 size={15} className="animate-spin" /></span>}
    </span>
    <span className="min-w-0 pr-1 text-left"><span className="block truncate text-xs font-medium text-ink">{name}</span>
      <span className={"block truncate text-[11px] " + (failed ? "text-fail" : "text-ink-4")}>{failed ? note : `${kind(name)}${note && ` · ${note}`}`}</span></span>
  </>;
  const frame = "group relative flex max-w-56 items-center gap-2 rounded-xl border bg-surface-2 p-1.5 " + (failed ? "border-fail/50" : "border-line");
  if (href) return <a href={href} target="_blank" rel="noreferrer" className={frame + " hover:border-line-strong"}>{body}</a>;
  return <li className={"ov-land " + frame}>{body}
    <button type="button" aria-label={`Remove ${name}`} onClick={onRemove} className="flex size-5 shrink-0 items-center justify-center rounded-full text-ink-3 hover:bg-surface-3 hover:text-ink"><X size={12} /></button></li>;
}

export function Tray({ files, onRemove }: { files: Attached[]; onRemove: (key: number) => void }) {
  if (!files.length) return null;
  return <ul aria-label="Attached files" className="flex flex-wrap gap-2 px-3 pt-3">
    {files.map((f) => <Card key={f.key} name={f.name} note={f.note} preview={f.preview} failed={f.failed} waiting={!f.id && !f.failed} onRemove={() => onRemove(f.key)} />)}</ul>;
}

/** The files that went with a message. */
export function Sent({ run }: { run: Run }) {
  if (!run.attachments?.length) return null;
  return <div className="flex flex-wrap gap-2">
    {run.attachments.map((name) => <Card key={name} name={name} note="" href={fileUrl(run.id, `attachments/${name}`)}
      preview={PICTURE.test(name) ? fileUrl(run.id, `attachments/${name}`) : undefined} />)}</div>;
}

/** True while files are dragged over the window. They can be dropped anywhere in it. */
export function useFileDrop(add: (files: Iterable<File>) => void, here = true) {
  const [over, setOver] = useState(false);
  useEffect(() => {
    if (!here) return;
    let depth = 0;
    const files = (e: DragEvent) => !!e.dataTransfer?.types.includes("Files");
    const enter = (e: DragEvent) => { if (files(e)) { depth++; setOver(true); } };
    const leave = (e: DragEvent) => { if (files(e) && --depth <= 0) { depth = 0; setOver(false); } };
    const move = (e: DragEvent) => { if (files(e)) { e.preventDefault(); e.dataTransfer!.dropEffect = "copy"; } };
    const drop = (e: DragEvent) => { if (!files(e)) return; e.preventDefault(); depth = 0; setOver(false); add([...e.dataTransfer!.files]); };
    const on = { dragenter: enter, dragleave: leave, dragover: move, drop } as const;
    for (const [name, handler] of Object.entries(on)) window.addEventListener(name, handler as EventListener);
    return () => { for (const [name, handler] of Object.entries(on)) window.removeEventListener(name, handler as EventListener); };
  }, [add, here]);
  return over;
}
