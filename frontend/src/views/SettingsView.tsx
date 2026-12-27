import { RefreshCw } from "lucide-react";
import type { ReactNode } from "react";
import { Button, ErrorBanner, Skeleton, StateDot } from "../components/ui";
import type { SystemStatus } from "../types/api";

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[12rem_minmax(0,1fr)] gap-3 border-b border-seam py-2 text-[13px]">
      <dt className="text-ash-500">{label}</dt>
      <dd className="min-w-0 text-ash-100">{children}</dd>
    </div>
  );
}

export function SettingsView({ status, error, onRefresh }: { status: SystemStatus | null; error: string | null; onRefresh: () => void }) {
  return (
    <div className="mx-auto w-full max-w-3xl px-6 py-8">
      <div className="flex items-baseline justify-between">
        <h1 className="text-xl font-semibold text-ash-50">System status</h1>
        <Button variant="ghost" icon={<RefreshCw className="size-3.5" aria-hidden />} onClick={onRefresh}>Refresh</Button>
      </div>
      <p className="mt-1 text-[13px] text-ash-300">Read-only. Configuration lives in <code className="font-mono text-steel">.env</code> (see <code className="font-mono">.env.example</code>); restart the backend after changing it.</p>
      {error && <div className="mt-4"><ErrorBanner message={error} /></div>}
      {!status && !error && <Skeleton className="mt-6 h-64" />}
      {status && (
        <>
          <h2 className="mt-8 mb-1 text-[15px] font-semibold text-ash-50">Language model</h2>
          <dl>
            <Row label={`${status.llm.provider_name} API key`}><span className="flex items-center gap-2"><StateDot state={status.llm.configured ? "verified" : "unworked"} />{status.llm.configured ? "configured" : "not set — investigations are disabled"}</span></Row>
            <Row label="Model"><span className="font-mono">{status.llm.model}</span></Row>
          </dl>
          <h2 className="mt-8 mb-1 text-[15px] font-semibold text-ash-50">Retrieval</h2>
          <dl>
            <Row label="Embedding model"><span className="font-mono">{status.models.embedding}</span> {status.models.loaded.embedder ? "(loaded)" : "(loads on first use)"}</Row>
            <Row label="Reranker"><span className="font-mono">{status.models.reranker}</span> {status.models.loaded.reranker ? "(loaded)" : "(loads on first use)"}</Row>
            <Row label="Device"><span className="font-mono">{status.models.device}</span></Row>
            <Row label="Agent search mode"><span className="font-mono">{status.retrieval.agent_search_mode}</span></Row>
          </dl>
          <h2 className="mt-8 mb-1 text-[15px] font-semibold text-ash-50">Sandbox</h2>
          <dl>
            <Row label="Docker"><span className="flex items-center gap-2"><StateDot state={status.sandbox.available ? "verified" : "unworked"} />{status.sandbox.available ? `available (server ${status.sandbox.server_version})` : status.sandbox.error}</span></Row>
            <Row label="Runner image"><span className="font-mono">{status.sandbox.runner_image}</span> {status.sandbox.runner_image_present ? "(built)" : "(not built)"}</Row>
            {!status.sandbox.runner_image_present && <Row label="Build it with"><code className="font-mono text-steel">{status.sandbox.build_command}</code></Row>}
          </dl>
          <h2 className="mt-8 mb-1 text-[15px] font-semibold text-ash-50">Limits</h2>
          <dl>
            {Object.entries(status.limits).map(([key, value]) => (
              <Row key={key} label={key.replace(/_/g, " ")}><span className="font-mono">{Array.isArray(value) ? value.join(", ") : String(value)}</span></Row>
            ))}
          </dl>
        </>
      )}
    </div>
  );
}
