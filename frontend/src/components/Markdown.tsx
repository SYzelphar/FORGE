// Renders model-written Markdown safely (react-markdown never injects raw HTML) and turns evidence
// citations like [E3] into buttons that open the cited lines in the evidence panel.
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

// [E3] and the combined form models also write: [E1, E5]
const CITATION = /\[(E\d+(?:\s*,\s*E\d+)*)\](?!\()/g;

export function EvidenceChip({ id, onOpen, known = true }: { id: string; onOpen?: (id: string) => void; known?: boolean }) {
  return (
    <button
      type="button"
      onClick={() => onOpen?.(id)}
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

export function Markdown({ text, onEvidence, knownIds }: { text: string; onEvidence?: (id: string) => void; knownIds?: Set<string> }) {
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
