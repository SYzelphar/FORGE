// Renders model-written text safely (react-markdown never injects raw HTML) and turns evidence
// citations like [E3] into buttons that open the cited lines in the evidence panel. Every
// model-written string goes through Markdown or CitedText, so a citation is never left as plain text.
import { createContext, useContext, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { fileKind, kindNoun, kindText, type FileKind } from "../lib/fileKind";
import { lineRange } from "../lib/format";
import { highlight } from "../lib/highlight";
import type { Evidence } from "../types/api";
import { CodeBlock, CodeLine } from "./CodeBlock";
import { cx } from "./ui";

/** The open run's evidence, so any citation can preview the code it points at. */
export const EvidenceContext = createContext<ReadonlyMap<string, Evidence>>(new Map());

const PEEK_WIDTH = 520;
const PEEK_LINES = 11;
let lastPeek = 0; // moving from one citation to the next skips the wait

function EvidencePeek({ item, chip, id }: { item: Evidence; chip: HTMLElement; id: string }) {
  const at = chip.getBoundingClientRect();
  const width = Math.min(PEEK_WIDTH, window.innerWidth - 24);
  const left = Math.max(12, Math.min(at.left - 24, window.innerWidth - width - 12));
  const above = at.top > window.innerHeight * 0.55;
  return createPortal(
    <div
      id={id}
      role="tooltip"
      className="peek pointer-events-none fixed z-50 overflow-hidden rounded-lg border border-seam-strong bg-iron-800"
      style={{ left, width, ...(above ? { bottom: window.innerHeight - at.top + 8 } : { top: at.bottom + 8 }), transformOrigin: `${at.left - left}px ${above ? "100%" : "0"}` }}
    >
      <p className="truncate px-3 py-2 font-mono text-xs text-ash-100">
        <span className={cx("font-semibold", kindText[fileKind(item.file_path)])}>{item.id}</span> {item.file_path}:{lineRange(item.start_line, item.end_line)}
        {item.symbol && <span className="text-ash-500"> {item.symbol}</span>}
      </p>
      <CodeBlock content={item.content} startLine={item.start_line} path={item.file_path} maxLines={PEEK_LINES} className="overflow-hidden! rounded-none border-x-0 border-b-0" />
    </div>,
    document.body,
  );
}

// [E3] and the combined form models also write: [E1, E5]
const CITATION = /\[(E\d+(?:\s*,\s*E\d+)*)\](?!\()/g;

// A citation wears the colour of the file it points at: an answer leaning on tests or docs shows it.
const CHIP: Record<FileKind, string> = {
  code: "border-file-code/50 bg-file-code/12 text-file-code hover:border-file-code hover:bg-file-code/28",
  test: "border-file-test/50 bg-file-test/12 text-file-test hover:border-file-test hover:bg-file-test/28",
  doc: "border-file-doc/50 bg-file-doc/12 text-file-doc hover:border-file-doc hover:bg-file-doc/28",
  config: "border-file-config/50 bg-file-config/12 text-file-config hover:border-file-config hover:bg-file-config/28",
};

/** Opens an evidence item; `from` is the chip that was clicked, so narrow layouts can return to it. */
export type OpenEvidence = (id: string, from?: HTMLElement) => void;

export function EvidenceChip({ id, onOpen, known = true }: { id: string; onOpen?: OpenEvidence; known?: boolean }) {
  const item = useContext(EvidenceContext).get(id);
  const kind = item ? fileKind(item.file_path) : "code";
  const chip = useRef<HTMLButtonElement>(null);
  const timer = useRef(0);
  const peekId = useId();
  const [peek, setPeek] = useState(false);
  const show = () => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setPeek(true), Date.now() - lastPeek < 400 ? 0 : 220);
  };
  const hide = () => {
    window.clearTimeout(timer.current);
    if (peek) lastPeek = Date.now();
    setPeek(false);
  };
  useEffect(() => () => window.clearTimeout(timer.current), []);
  useEffect(() => {
    if (!peek) return;
    const close = () => setPeek(false);
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close();
    window.addEventListener("scroll", close, true);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("scroll", close, true);
      window.removeEventListener("keydown", onKey);
    };
  }, [peek]);
  return (
    <>
    <button
      ref={chip}
      type="button"
      onClick={(e) => { hide(); onOpen?.(id, e.currentTarget); }}
      onPointerEnter={(e) => e.pointerType === "mouse" && show()}
      onPointerLeave={hide}
      onFocus={(e) => e.currentTarget.matches(":focus-visible") && show()}
      onBlur={hide}
      aria-label={known ? `Show evidence ${id}, from a ${kindNoun[kind]} file` : `${id} is not in the evidence list`}
      aria-describedby={peek ? peekId : undefined}
      className={
        known
          ? cx("mx-0.5 inline-flex items-center rounded border px-1 font-mono text-[11px] leading-4 transition duration-150 hover:text-ash-50 active:scale-95", CHIP[kind])
          : "mx-0.5 inline-flex items-center rounded border border-crack/60 px-1 font-mono text-[11px] leading-4 text-crack line-through"
      }
    >
      {id}
    </button>
    {peek && item && chip.current && <EvidencePeek item={item} chip={chip.current} id={peekId} />}
    </>
  );
}

/** The evidence ids a text already cites inline, so a separate chip list does not repeat them. */
export function citedIds(...texts: (string | null | undefined)[]): Set<string> {
  const ids = new Set<string>();
  for (const text of texts) for (const m of (text ?? "").matchAll(CITATION)) m[1].split(",").forEach((id) => ids.add(id.trim()));
  return ids;
}

// The same citations, or a `code span`, which models write in plain text fields too.
const INLINE = new RegExp(`${CITATION.source}|\`(?!\\[E\\d)([^\`\\n]+)\``, "g");

/** Plain (non-Markdown) model text with its [E#] citations rendered as evidence chips and `code` as code. */
export function CitedText({ text, onEvidence, knownIds }: { text: string | null | undefined; onEvidence?: OpenEvidence; knownIds?: Set<string> }) {
  if (!text) return null;
  const parts: ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(INLINE)) {
    const at = match.index ?? 0;
    if (at > last) parts.push(text.slice(last, at));
    last = at + match[0].length;
    if (match[2] !== undefined) {
      parts.push(<code key={at} className="inline-code">{match[2]}</code>);
      continue;
    }
    for (const id of match[1].split(",").map((s) => s.trim())) {
      parts.push(<EvidenceChip key={`${at}-${id}`} id={id} onOpen={onEvidence} known={!knownIds || knownIds.has(id)} />);
    }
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
          code: ({ className, children }) => {
            const language = /language-(\w+)/.exec(className ?? "")?.[1];
            const text = String(children).replace(/\n$/, "");
            const coloured = language ? highlight(text.split("\n"), language) : null;
            if (!coloured) return <code className={className}>{children}</code>;
            return <code className={className}>{text.split("\n").map((line, i) => <span key={i}>{i > 0 && "\n"}<CodeLine text={line} pieces={coloured[i]} /></span>)}</code>;
          },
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
