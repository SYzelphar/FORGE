// Renders model-written text safely (react-markdown never injects raw HTML) and turns evidence
// citations like [E3] into buttons that open the cited lines in the evidence panel. Every
// model-written string goes through Markdown or CitedText, so a citation is never left as plain text.
import type { ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

// [E3] and the combined form models also write: [E1, E5]
const CITATION = /\[(E\d+(?:\s*,\s*E\d+)*)\](?!\()/g;

/** Opens an evidence item; `from` is the chip that was clicked, so narrow layouts can return to it. */
export type OpenEvidence = (id: string, from?: HTMLElement) => void;

export function EvidenceChip({ id, onOpen, known = true }: { id: string; onOpen?: OpenEvidence; known?: boolean }) {
  return (
    <button
      type="button"
      onClick={(e) => onOpen?.(id, e.currentTarget)}
      title={known ? `Show evidence ${id}` : `${id} is not in the evidence list`}
      className={
        known
          ? "mx-0.5 inline-flex items-center rounded border border-temper/50 bg-temper/10 px-1 font-mono text-[11px] leading-4 text-steel hover:bg-temper/20"
          : "mx-0.5 inline-flex items-center rounded border border-crack/60 px-1 font-mono text-[11px] leading-4 text-crack line-through"
      }
    >
      {id}
    </button>
  );
}

/** The evidence ids a text already cites inline, so a separate chip list does not repeat them. */
export function citedIds(...texts: (string | null | undefined)[]): Set<string> {
  const ids = new Set<string>();
  for (const text of texts) for (const m of (text ?? "").matchAll(CITATION)) m[1].split(",").forEach((id) => ids.add(id.trim()));
  return ids;
}

/** Plain (non-Markdown) model text with its [E#] citations rendered as evidence chips. */
export function CitedText({ text, onEvidence, knownIds }: { text: string | null | undefined; onEvidence?: OpenEvidence; knownIds?: Set<string> }) {
  if (!text) return null;
  const parts: ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(CITATION)) {
    const at = match.index ?? 0;
    if (at > last) parts.push(text.slice(last, at));
    for (const id of match[1].split(",").map((s) => s.trim())) {
      parts.push(<EvidenceChip key={`${at}-${id}`} id={id} onOpen={onEvidence} known={!knownIds || knownIds.has(id)} />);
    }
    last = at + match[0].length;
  }
  parts.push(text.slice(last));
  return <>{parts}</>;
}

export function Markdown({ text, onEvidence, knownIds }: { text: string; onEvidence?: OpenEvidence; knownIds?: Set<string> }) {
  const linked = text.replace(CITATION, (_match, ids: string) =>
    ids
      .split(",")
      .map((id) => id.trim())
      .map((id) => `[${id}](#evidence-${id})`)
      .join(""),
  );
  return (
    <div className="prose-forge text-[14px] text-ash-100">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children }) => {
            if (href?.startsWith("#evidence-")) {
              const id = href.slice("#evidence-".length);
              return <EvidenceChip id={id} onOpen={onEvidence} known={!knownIds || knownIds.has(id)} />;
            }
            return (
              <a href={href} target="_blank" rel="noreferrer noopener">
                {children}
              </a>
            );
          },
        }}
      >
        {linked}
      </ReactMarkdown>
    </div>
  );
}
