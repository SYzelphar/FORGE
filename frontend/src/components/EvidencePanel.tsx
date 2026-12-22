// Evidence: every item the LLM was allowed to cite, with its exact location and scores.
import { ArrowUp, ChevronDown, ChevronRight } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { countKinds, fileKind, kindBg, kindText } from "../lib/fileKind";
import { lineRange } from "../lib/format";
import { reducedMotion } from "../lib/motion";
import type { Evidence } from "../types/api";
import { CodeBlock } from "./CodeBlock";
import { cx, FileMark, PanelHeader, Tag } from "./ui";

const META_KINDS = new Set(["outline", "dependencies", "callers"]);

const KIND_LABEL: Record<string, string> = {
  file_range: "file lines",
  call_site: "call site",
  review_target: "code under review",
  class_header: "class header",
  class_part: "class body",
  module: "module code",
  outline: "file outline",
  dependencies: "file dependencies",
};

/** A stack-trace frame mapped to a repository file (deterministic, from the debug intake). */
export interface FrameLine {
  path: string;
  line: number;
}

function EvidenceCard({ item, focused, focusTick, frameLines, onFocus, onBack }: { item: Evidence; focused: boolean; focusTick: number; frameLines: number[]; onFocus: (id: string) => void; onBack?: () => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLLIElement>(null);
  // focusTick re-runs this on every citation click, including a second click on the same chip.
  useEffect(() => {
    if (focused) {
      setOpen(true);
      // Wide layout: the panel scrolls on its own, so move it as little as possible. Narrow layout: the
      // panel sits below the answer, so bring the card to the top where its code and "Back" are visible.
      const narrow = !window.matchMedia("(min-width: 80rem)").matches;
      ref.current?.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: narrow ? "start" : "nearest" });
    }
  }, [focused, focusTick]);
  const isMeta = META_KINDS.has(item.kind ?? "");
  return (
    <li
      ref={ref}
      id={`evidence-${item.id}`}
      className={cx("rounded-md border bg-iron-850 transition-colors duration-200", focused ? "border-steel" : "border-seam")}
    >
      <button
        type="button"
        onClick={() => {
          setOpen((v) => !v);
          onFocus(item.id);
        }}
        aria-expanded={open}
        className="flex w-full items-start gap-2 px-3 py-2 text-left"
      >
        {open ? <ChevronDown className="mt-0.5 size-3.5 shrink-0 text-ash-500" aria-hidden /> : <ChevronRight className="mt-0.5 size-3.5 shrink-0 text-ash-500" aria-hidden />}
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-2">
            <span className={cx("font-mono text-xs font-semibold", kindText[fileKind(item.file_path)])}>{item.id}</span>
            <span className="truncate font-mono text-xs text-ash-100" title={`${item.file_path}:${lineRange(item.start_line, item.end_line)}`}>
              {item.file_path}:{lineRange(item.start_line, item.end_line)}
            </span>
          </span>
          <span className="mt-0.5 flex flex-wrap items-center gap-x-2 text-2xs text-ash-500">
            {item.symbol && <span className="max-w-full truncate font-mono text-xs text-ash-300" title={item.symbol}>{item.symbol}</span>}
            <span>{KIND_LABEL[item.kind ?? ""] ?? (item.kind ?? "code").replace(/_/g, " ")}</span>
            <span>via {item.source.replace(/_/g, " ")}</span>
            {frameLines.length > 0 && <span className="text-steel">stack trace line {frameLines.join(", ")}</span>}
            {item.cited && <Tag className="border-sea/50 text-sea">cited</Tag>}
          </span>
        </span>
      </button>
      {open && (
        <div className="unfold px-3 pb-3">
          {/* Below 1280px the panel sits under the answer, so opening a citation scrolls far away; this returns. */}
          {focused && onBack && (
            <button type="button" onClick={onBack} className="mb-2 inline-flex items-center gap-1 text-xs text-steel hover:text-ash-50 xl:hidden">
              <ArrowUp className="size-3.5" aria-hidden />
              Back to the answer
            </button>
          )}
          {item.score != null && (
            <p className="mb-2 font-mono text-2xs text-ash-500">
              {item.score_type ?? "score"} {item.score.toFixed(3)} · research round {item.round}
            </p>
          )}
          {isMeta ? (
            <pre className="overflow-x-auto rounded-md border border-seam bg-iron-950 p-2 font-mono text-xs leading-[1.6] whitespace-pre text-ash-300">{item.content}</pre>
          ) : (
            <CodeBlock content={item.content} startLine={item.start_line} path={item.file_path} maxLines={focused ? undefined : 40} highlight={frameLines.map((n) => [n, n] as [number, number])} />
          )}
        </div>
      )}
    </li>
  );
}

export function EvidencePanel({
  evidence,
  pendingLocations,
  focusedId,
  focusTick = 0,
  onFocus,
  onBack,
  frames = [],
}: {
  evidence: Evidence[];
  pendingLocations: string[];
  focusedId: string | null;
  focusTick?: number;
  onFocus: (id: string) => void;
  onBack?: () => void;
  frames?: FrameLine[];
}) {
  const cited = evidence.filter((e) => e.cited).length;
  const linesIn = (item: Evidence) =>
    Array.from(new Set(frames.filter((f) => f.path === item.file_path && f.line >= item.start_line && f.line <= item.end_line).map((f) => f.line))).sort((a, b) => a - b);
  return (
    <section className="flex min-h-0 flex-col" aria-label="Evidence">
      <PanelHeader title="Evidence">
        {evidence.length > 0 && (
          <span className="text-2xs text-ash-500">
            {evidence.length} items · {cited} cited
          </span>
        )}
      </PanelHeader>
      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        {evidence.length === 0 && pendingLocations.length === 0 && (
          <p className="px-1 text-[13px] text-ash-500">Retrieved code appears here with file paths, line ranges and retrieval scores.</p>
        )}
        {evidence.length === 0 && pendingLocations.length > 0 && (
          <div>
            <p className="mb-2 px-1 text-xs text-ash-500">Found so far (full evidence when the investigation finishes):</p>
            <ul className="space-y-1 px-1 font-mono text-xs text-ash-300">
              {pendingLocations.map((loc) => (
                <li key={loc} className="flex items-center gap-2">
                  <FileMark path={loc.replace(/:[\d-]+$/, "")} />
                  <span className="truncate">{loc}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
        {evidence.length > 0 && (
          <p className="mb-2.5 flex flex-wrap gap-x-4 gap-y-1 px-1 text-xs text-ash-300">
            {countKinds(evidence.map((e) => e.file_path)).map((k) => (
              <span key={k.kind} className="flex items-center gap-1.5"><span className={cx("size-2 rounded-[2px]", kindBg[k.kind])} aria-hidden />{k.count} from {k.label.toLowerCase()}</span>
            ))}
          </p>
        )}
        <ul className="space-y-2">
          {evidence.map((item) => (
            <EvidenceCard key={item.id} item={item} focused={focusedId === item.id} focusTick={focusTick} frameLines={linesIn(item)} onFocus={onFocus} onBack={onBack} />
          ))}
        </ul>
      </div>
    </section>
  );
}
