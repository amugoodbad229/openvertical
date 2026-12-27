import Markdown from "react-markdown";
import gfm from "remark-gfm";
import { fileUrl } from "@/lib/api";

const STYLE = "space-y-3 break-words leading-relaxed text-ink-2 [&_a]:text-copper [&_a]:underline [&_code]:font-mono [&_code]:text-xs [&_h1]:text-lg [&_h1]:font-semibold [&_h1]:text-ink [&_h2]:mt-5 [&_h2]:text-base [&_h2]:font-semibold [&_h2]:text-ink [&_h3]:font-semibold [&_h3]:text-ink [&_li]:ml-5 [&_ol>li]:list-decimal [&_pre]:overflow-x-auto [&_pre]:rounded-md [&_pre]:bg-surface-1 [&_pre]:p-3 [&_strong]:text-ink [&_table]:block [&_table]:overflow-x-auto [&_td]:border [&_td]:border-line [&_td]:px-2 [&_td]:py-1 [&_th]:border [&_th]:border-line [&_th]:bg-surface-1 [&_th]:px-2 [&_th]:py-1 [&_th]:text-left [&_ul>li]:list-disc";

/** Markdown written by an agent. Links leave the app in a new tab; images come from the run's folder. */
export function Prose({ text, run, className = "" }: { text: string; run: string; className?: string }) {
  return (
    <div className={`${STYLE} ${className}`}>
      <Markdown remarkPlugins={[gfm]} components={{
        a: ({ href, children }) => <a href={href} target="_blank" rel="noreferrer">{children}</a>,
        img: ({ src, alt }) => <img alt={alt} src={fileUrl(run, String(src))} />,
      }}>{text}</Markdown>
    </div>
  );
}
