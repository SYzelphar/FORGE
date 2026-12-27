import { ChevronDown, ChevronRight, CircleCheck, CircleX, TriangleExclamationPoint } from "lucide-react";
import { useState, type ReactNode } from "react";
import { CodeBlock } from "../components/CodeBlock";
import { DiffView } from "../components/DiffView";
import { CitedText, citedIds, EvidenceChip, Markdown, type OpenEvidence } from "../components/Markdown";
import { CopyButton, cx, ErrorBanner, FileMark, Notice, SectionHeading, Skeleton, StateDot, Tag, temperText } from "../components/ui";
import { confidenceTemper, lineRange, number, verdictLabel, verdictTemper } from "../lib/format";
import type { Claim, Investigation, InvestigationResult, ReviewFinding } from "../types/api";
import { GeneratedTestPanel } from "./GeneratedTestPanel";

type Open = OpenEvidence;

// "absence" reads better to a user as what it means: the thing asked about was not in the searched code.
const CLAIM_KIND_LABEL: Record<Claim["kind"], string> = { fact: "fact", inference: "inference", hypothesis: "hypothesis", absence: "not found" };

function Citations({ ids, onEvidence, known }: { ids: string[]; onEvidence: Open; known: Set<string> }) {
  return (
    <>
      {ids.map((id) => (
        <EvidenceChip key={id} id={id} onOpen={onEvidence} known={known.has(id)} />
      ))}
    </>
  );
}

function ConfidenceLine({ result, metrics }: { result: InvestigationResult; metrics: Record<string, any> }) {
  const state = confidenceTemper(result.confidence?.level);
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-seam bg-iron-850 p-4 sm:flex-row sm:items-start sm:gap-6">
      <div className="flex shrink-0 items-center gap-2">
        <StateDot state={state} />
        <span className={cx("text-[13px] font-semibold", temperText[state])}>{result.confidence?.level ?? "—"} confidence</span>
      </div>
      <ul className="min-w-0 flex-1 space-y-0.5 text-xs text-ash-300">
        {result.confidence?.reasons.map((reason, i) => <li key={i}>{reason}</li>)}
      </ul>
      <dl className="grid shrink-0 grid-cols-2 gap-x-4 gap-y-0.5 font-mono text-2xs text-ash-500 sm:text-right">
        <dt>rounds</dt><dd className="text-ash-300">{result.rounds}</dd>
        <dt>tool calls</dt><dd className="text-ash-300">{metrics.tool_calls ?? result.tool_calls.length}{metrics.rejected_tool_calls ? ` (${metrics.rejected_tool_calls} rejected)` : ""}</dd>
        <dt>LLM calls</dt><dd className="text-ash-300">{metrics.llm_calls ?? "—"}</dd>
        <dt>tokens</dt><dd className="text-ash-300">{number(metrics.total_tokens)}</dd>
        {metrics.estimated_cost_usd != null && (<><dt>est. cost</dt><dd className="text-ash-300">${metrics.estimated_cost_usd.toFixed(4)}</dd></>)}
        <dt>time</dt><dd className="text-ash-300">{metrics.wall_time_ms ? `${(metrics.wall_time_ms / 1000).toFixed(1)} s` : "—"}</dd>
      </dl>
    </div>
  );
}

function ClaimsList({ claims, onEvidence, known }: { claims: Claim[]; onEvidence: Open; known: Set<string> }) {
  // Problems are disclosed by default; a fully supported answer keeps its ledger one click away.
  const allSupported = claims.every((c) => c.verdict === "supported");
  const [open, setOpen] = useState(!allSupported);
  if (!claims.length) return null;
  const counts = new Map<string, number>();
  claims.forEach((c) => counts.set(c.verdict ?? "", (counts.get(c.verdict ?? "") ?? 0) + 1));
  return (
    <>
      <SectionHeading aside={<span className="text-xs text-ash-500">each statement checked against its cited evidence</span>}>Claims</SectionHeading>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-controls="claims-ledger"
        className="flex w-full flex-wrap items-center gap-x-4 gap-y-1 rounded-md border border-seam px-3 py-2 text-left text-[13px] text-ash-100 transition-colors duration-150 hover:border-seam-strong hover:bg-iron-850"
      >
        <span className="flex items-center gap-1.5 font-semibold">
          {open ? <ChevronDown className="size-3.5 text-ash-500" aria-hidden /> : <ChevronRight className="size-3.5 text-ash-500" aria-hidden />}
          {claims.length} {claims.length === 1 ? "claim" : "claims"} checked
        </span>
        {Array.from(counts.entries()).map(([verdict, n]) => (
          <span key={verdict} className="flex items-center gap-1.5">
            <StateDot state={verdictTemper(verdict)} />
            <span className={temperText[verdictTemper(verdict)]}>{n} {verdictLabel(verdict).toLowerCase()}</span>
          </span>
        ))}
        <span className="ml-auto text-xs text-ash-500">{open ? "Hide" : "Show"} each claim</span>
      </button>
      {open && (
        <ul id="claims-ledger" className="unfold mt-2 divide-y divide-seam rounded-md border border-seam">
          {claims.map((claim, i) => {
            const state = verdictTemper(claim.verdict);
            return (
              <li key={i} className="flex gap-3 px-3 py-2.5">
                <span className="pt-1.5"><StateDot state={state} /></span>
                <div className="min-w-0 max-w-prose flex-1">
                  <p className="text-[13px] text-ash-100">
                    <CitedText text={claim.statement} onEvidence={onEvidence} knownIds={known} /> <Citations ids={claim.evidence_ids.filter((id) => !citedIds(claim.statement).has(id))} onEvidence={onEvidence} known={known} />
                  </p>
                  <p className="mt-1 max-w-prose text-xs text-ash-300">
                    <span className="text-2xs font-semibold tracking-wide text-ash-500 uppercase">{CLAIM_KIND_LABEL[claim.kind] ?? claim.kind}</span>
                    {" · "}
                    <span className={temperText[state]}>{verdictLabel(claim.verdict)}</span>
                    {claim.verdict_explanation && <>{". "}<CitedText text={claim.verdict_explanation} onEvidence={onEvidence} knownIds={known} /></>}
                  </p>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </>
  );
}

function VerificationIssues({ result }: { result: InvestigationResult }) {
  const issues = result.verification?.issues ?? [];
  if (!issues.length) return null;
  return (
    <>
      <SectionHeading>Verification checks that failed</SectionHeading>
      <ul className="space-y-1 text-[13px]">
        {issues.map((issue, i) => (
          <li key={i} className="flex gap-2">
            {issue.severity === "error" ? <CircleX className="mt-0.5 size-3.5 shrink-0 text-crack" aria-hidden /> : <TriangleExclamationPoint className="mt-0.5 size-3.5 shrink-0 text-straw" aria-hidden />}
            <span className="text-ash-100">
              <span className="font-mono text-2xs text-ash-500 uppercase">{issue.check}</span> {issue.message}
            </span>
          </li>
        ))}
      </ul>
    </>
  );
}

function Bullets({ title, items, onEvidence, known }: { title: string; items?: string[]; onEvidence?: Open; known?: Set<string> }) {
  if (!items?.length) return null;
  return (
    <>
      <SectionHeading>{title}</SectionHeading>
      <ul className="max-w-prose list-disc space-y-1 pl-5 text-[13px] text-ash-100">
        {items.map((item, i) => <li key={i}><CitedText text={item} onEvidence={onEvidence} knownIds={known} /></li>)}
      </ul>
    </>
  );
}

function DebugBody({ result, onEvidence, known }: { result: InvestigationResult; onEvidence: Open; known: Set<string> }) {
  const frames = (result.signals?.frames as any[] | undefined) ?? [];
  const fix = result.proposed_fix;
  return (
    <>
      <SectionHeading>Problem</SectionHeading>
      <p className="max-w-prose text-[14px] text-ash-100"><CitedText text={result.problem_summary} onEvidence={onEvidence} knownIds={known} /></p>
      {(result.signals?.exception_type || frames.length > 0) && (
        <>
          <SectionHeading aside={<span className="text-xs text-ash-500">extracted deterministically, before any LLM call</span>}>Error signals</SectionHeading>
          {result.signals?.exception_type && (
            <p className="mb-2 font-mono text-[13px] text-crack">
              {result.signals.exception_type}
              {result.signals.exception_message ? `: ${result.signals.exception_message}` : ""}
            </p>
          )}
          {frames.length > 0 && (
            <table className="w-full text-xs">
              <thead className="text-left text-ash-500">
                <tr><th className="py-1 font-semibold">Frame</th><th className="font-semibold">Function</th><th className="font-semibold">Repository file</th></tr>
              </thead>
              <tbody className="font-mono">
                {frames.map((f, i) => (
                  <tr key={i} className="border-t border-seam">
                    <td className="max-w-40 truncate py-1 pr-3 text-ash-500" title={`${f.raw_path}:${f.line}`}>{f.raw_path}:{f.line}</td>
                    <td className="wrap-anywhere pr-3 text-ash-300">{f.function ?? "—"}</td>
                    <td className={cx("wrap-anywhere", f.repo_path ? "text-steel" : "text-ash-500")}>{f.repo_path ? `${f.repo_path}:${f.line}` : f.external ? "library (external)" : "not in repository"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
      {result.root_causes && result.root_causes.length > 0 && (
        <>
          <SectionHeading>Likely root causes</SectionHeading>
          <ol className="space-y-3">
            {result.root_causes.map((cause, i) => (
              <li key={i} className="rounded-md border border-seam bg-iron-850 p-3">
                <p className="max-w-prose text-[13px] font-semibold text-ash-50">
                  <span className="mr-2 font-mono text-2xs text-ash-500 uppercase">{cause.likelihood}</span>
                  <CitedText text={cause.hypothesis} onEvidence={onEvidence} knownIds={known} />
                </p>
                <p className="mt-1 max-w-prose text-[13px] text-ash-300">
                  <CitedText text={cause.reasoning} onEvidence={onEvidence} knownIds={known} /> <Citations ids={cause.evidence_ids.filter((id) => !citedIds(cause.hypothesis, cause.reasoning).has(id))} onEvidence={onEvidence} known={known} />
                </p>
              </li>
            ))}
          </ol>
        </>
      )}
      {fix && (
        <>
          <SectionHeading aside={<Tag className="border-straw/50 text-straw">not applied to the repository</Tag>}>Proposed fix</SectionHeading>
          <p className="mb-3 max-w-prose text-[13px] text-ash-100"><CitedText text={fix.explanation} onEvidence={onEvidence} knownIds={known} /></p>
          {fix.edits.map((edit, i) => (
            <div key={i} className="mb-3">
              <div className="mb-1 flex items-end justify-between gap-3">
                <p className="min-w-0 max-w-prose text-xs text-ash-300">
                  <span className="font-mono text-steel">{edit.file_path}:{lineRange(edit.start_line, edit.end_line)}</span>
                  {edit.explanation && <> · <CitedText text={edit.explanation} onEvidence={onEvidence} knownIds={known} /></>}
                </p>
                <CopyButton text={edit.diff} label="Copy patch" className="shrink-0" />
              </div>
              <DiffView diff={edit.diff} />
            </div>
          ))}
          {fix.edits.length === 0 && <p className="text-[13px] text-ash-500">No verified edit was proposed.</p>}
          {fix.rejected_edits.length > 0 && (
            <Notice tone="caution">
              <p className="mb-1 font-semibold">Rejected edits (the original code was not found exactly once in the file)</p>
              <ul className="list-disc space-y-0.5 pl-5 text-xs">
                {fix.rejected_edits.map((r, i) => <li key={i}><span className="font-mono">{r.file_path}</span>: {r.reason}</li>)}
              </ul>
            </Notice>
          )}
        </>
      )}
      {result.affected_files && result.affected_files.length > 0 && (
        <>
          <SectionHeading aside={<span className="text-xs text-ash-500">from the call and import graph</span>}>Files affected by the fix</SectionHeading>
          <ul className="space-y-1 text-xs">
            {result.affected_files.map((f) => (
              <li key={f.path} className="flex flex-wrap items-center gap-x-3"><FileMark path={f.path} className="-mr-1.5" /><span className="font-mono text-ash-100">{f.path}</span><span className="text-ash-500">{f.reasons.join(", ")}</span></li>
            ))}
          </ul>
        </>
      )}
      <Bullets title="Possible side effects" items={result.side_effects} onEvidence={onEvidence} known={known} />
      <Bullets title="How to verify" items={result.verification_steps} onEvidence={onEvidence} known={known} />
    </>
  );
}

function FindingRow({ finding, onEvidence, known }: { finding: ReviewFinding; onEvidence: Open; known: Set<string> }) {
  return (
    <li className="rounded-md border border-seam bg-iron-850 p-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-[13px] font-semibold text-ash-50"><CitedText text={finding.title} onEvidence={onEvidence} knownIds={known} /></span>
        <span className="font-mono text-2xs text-ash-500 uppercase">{finding.severity} · {finding.category.replace("_", " ")}</span>
        <FileMark path={finding.file_path} className="self-center" /><span className="-ml-1.5 font-mono text-xs text-steel">{finding.file_path}:{lineRange(finding.start_line, finding.end_line)}</span>
        <span className="ml-auto text-2xs text-ash-500">{finding.source === "static_rule" ? `AST rule ${finding.rule}` : "LLM review"}</span>
      </div>
      <p className="mt-1.5 max-w-prose text-[13px] text-ash-300"><CitedText text={finding.explanation} onEvidence={onEvidence} knownIds={known} /></p>
      {(finding.code_quote || finding.code) && <CodeBlock content={finding.code_quote ?? finding.code ?? ""} startLine={finding.start_line} path={finding.file_path} className="mt-2" />}
      {finding.suggestion && <p className="mt-2 max-w-prose text-xs text-ash-300"><span className="font-semibold text-ash-100">Suggestion:</span> <CitedText text={finding.suggestion} onEvidence={onEvidence} knownIds={known} /></p>}
      {finding.source === "llm_review" && (
        <p className="mt-2 flex flex-wrap gap-x-3 text-2xs text-ash-500">
          <span className={finding.quote_verified ? "text-sea" : "text-crack"}>{finding.quote_verified ? "quote found at cited lines" : "quote not found at cited lines"}</span>
          <span className={temperText[verdictTemper(finding.verdict)]}>{verdictLabel(finding.verdict)}</span>
          {finding.downgraded_reason && <span className="text-straw">moved to potential: {finding.downgraded_reason}</span>}
        </p>
      )}
    </li>
  );
}

// The most serious finding first; within a severity, the order FORGE reported them in.
const SEVERITY = ["high", "medium", "low"];
const bySeverity = (findings: ReviewFinding[]) => [...findings].sort((a, b) => SEVERITY.indexOf(a.severity) - SEVERITY.indexOf(b.severity));

function ReviewBody({ result, onEvidence, known }: { result: InvestigationResult; onEvidence: Open; known: Set<string> }) {
  return (
    <>
      <SectionHeading>Summary</SectionHeading>
      <p className="max-w-prose text-[14px] text-ash-100"><CitedText text={result.summary} onEvidence={onEvidence} knownIds={known} /></p>
      {result.syntax_error && <div className="mt-3"><Notice tone="caution">{result.syntax_error}</Notice></div>}
      <SectionHeading aside={<span className="text-xs text-ash-500">proven by an AST rule, or quoted, located and judged supported</span>}>
        Confirmed problems ({result.confirmed_findings?.length ?? 0})
      </SectionHeading>
      {result.confirmed_findings?.length ? (
        <ul className="space-y-2">{bySeverity(result.confirmed_findings).map((f, i) => <FindingRow key={i} finding={f} onEvidence={onEvidence} known={known} />)}</ul>
      ) : (
        <p className="text-[13px] text-ash-500">No confirmed problems.</p>
      )}
      <SectionHeading aside={<span className="text-xs text-ash-500">depend on context the reviewer could not see</span>}>
        Potential risks ({result.potential_risks?.length ?? 0})
      </SectionHeading>
      {result.potential_risks?.length ? (
        <ul className="space-y-2">{bySeverity(result.potential_risks).map((f, i) => <FindingRow key={i} finding={f} onEvidence={onEvidence} known={known} />)}</ul>
      ) : (
        <p className="text-[13px] text-ash-500">No potential risks reported.</p>
      )}
    </>
  );
}

export function InvestigationResultView({
  investigation,
  onEvidence,
  sandboxNote,
  fresh = false,
}: {
  investigation: Investigation | null;
  onEvidence: Open;
  /** This run finished while it was being watched: its parts arrive in reading order, once. */
  fresh?: boolean;
  sandboxNote?: ReactNode;
}) {
  if (!investigation) return <Skeleton className="h-40" />;
  const result = investigation.result;
  if (investigation.status === "stopped") return <Notice>You stopped this investigation, so there is no answer. Use Edit and rerun to try again, or change the request first.</Notice>;
  if (investigation.status === "running" || !result) {
    if (investigation.status === "failed") return <ErrorBanner title="Investigation failed" message={investigation.error ?? "Unknown error"} />;
    return <p className="text-[13px] text-ash-300">The answer appears here once every claim has been checked.</p>;
  }
  const known = new Set(result.evidence.map((e) => e.id));
  return (
    <div className={fresh ? "arrive" : undefined}>
      {result.status === "failed" && <div className="mb-4"><ErrorBanner title="The investigation could not finish" message={result.error ?? investigation.error ?? "Unknown error"} /></div>}
      {result.status === "completed" && <ConfidenceLine result={result} metrics={investigation.metrics ?? {}} />}
      {result.warnings?.map((w, i) => <div key={i} className="mt-3"><Notice tone="caution">{w}</Notice></div>)}

      {result.status === "completed" && (
        <div className="mt-6">
          {result.task_type === "ask" && result.answer_markdown && <Markdown text={result.answer_markdown} onEvidence={onEvidence} knownIds={known} />}
          {result.task_type === "debug" && <DebugBody result={result} onEvidence={onEvidence} known={known} />}
          {result.task_type === "review" && <ReviewBody result={result} onEvidence={onEvidence} known={known} />}
          {result.task_type === "testgen" && <GeneratedTestPanel result={result} sandboxNote={sandboxNote} />}

          {result.unverified_claims && result.unverified_claims.length > 0 && (
            <div className="mt-5">
              <Notice tone="caution">
                <p className="mb-1 flex items-center gap-1.5 font-semibold"><TriangleExclamationPoint className="size-3.5 text-straw" aria-hidden />Statements FORGE could not verify</p>
                <ul className="max-w-prose list-disc space-y-0.5 pl-5 text-[13px]">{result.unverified_claims.map((c, i) => <li key={i}><CitedText text={c.statement} onEvidence={onEvidence} knownIds={known} /></li>)}</ul>
              </Notice>
            </div>
          )}
          <Bullets title="Missing information" items={result.missing_information ?? result.verification?.missing_information} onEvidence={onEvidence} known={known} />
          <ClaimsList claims={result.claims ?? []} onEvidence={onEvidence} known={known} />
          <VerificationIssues result={result} />
          {result.verification && !result.verification.issues.length && (
            <p className="mt-4 flex items-center gap-1.5 text-xs text-sea"><CircleCheck className="size-3.5" aria-hidden />All deterministic checks passed (citations, paths, line ranges{result.task_type === "debug" ? ", edits" : ""}).</p>
          )}
        </div>
      )}
    </div>
  );
}
