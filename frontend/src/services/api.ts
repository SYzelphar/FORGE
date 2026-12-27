// Thin client for the FORGE API. Every request goes through `request`, which turns the backend's
// error envelope {"error": {code, message, details}} into an ApiError the UI can display as-is.
import type {
  AgentEvent,
  FileDetail,
  GeneratedTest,
  Investigation,
  RepoGraph,
  Repository,
  RetrievalMode,
  SearchResponse,
  SymbolInfo,
  SystemStatus,
  TestRun,
  TreeNode,
} from "../types/api";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public code: string,
    public details: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new ApiError("Cannot reach the FORGE backend. Is it running on port 8000?", 0, "network_error");
  }
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const error = body?.error;
    throw new ApiError(error?.message ?? `Request failed (${response.status})`, response.status, error?.code ?? "http_error", error?.details ?? {});
  }
  return body as T;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  systemStatus: () => request<SystemStatus>("/api/system/status"),

  listRepositories: () => request<Repository[]>("/api/repositories"),
  getRepository: (id: string) => request<Repository>(`/api/repositories/${id}`),
  deleteRepository: (id: string) => request<void>(`/api/repositories/${id}`, { method: "DELETE" }),
  reindex: (id: string) => request<Repository>(`/api/repositories/${id}/reindex`, { method: "POST" }),
  uploadRepository: (file: File, name: string) => {
    const form = new FormData();
    form.append("file", file);
    if (name.trim()) form.append("name", name.trim());
    return request<Repository>("/api/repositories/upload", { method: "POST", body: form });
  },
  addGitRepository: (url: string, branch: string, name: string) =>
    request<Repository>("/api/repositories/git", json("POST", { url, branch: branch || null, name: name || null })),

  tree: (id: string) => request<TreeNode>(`/api/repositories/${id}/tree`),
  graph: (id: string) => request<RepoGraph>(`/api/repositories/${id}/graph`),
  file: (id: string, path: string) => request<FileDetail>(`/api/repositories/${id}/file?path=${encodeURIComponent(path)}`),
  symbols: (id: string, q: string, kind?: string) =>
    request<SymbolInfo[]>(`/api/repositories/${id}/symbols?q=${encodeURIComponent(q)}${kind ? `&kind=${kind}` : ""}&limit=40`),

  search: (id: string, query: string, mode: RetrievalMode, topK: number) =>
    request<SearchResponse>(`/api/repositories/${id}/search`, json("POST", { query, mode, top_k: topK })),

  startInvestigation: (id: string, body: Record<string, unknown>) =>
    request<Investigation>(`/api/repositories/${id}/investigations`, json("POST", body)),
  listInvestigations: (id: string) => request<Investigation[]>(`/api/repositories/${id}/investigations`),
  getInvestigation: (id: string) => request<Investigation>(`/api/investigations/${id}`),
  stopInvestigation: (id: string) => request<Investigation>(`/api/investigations/${id}/stop`, { method: "POST" }),

  getGeneratedTest: (id: string) => request<GeneratedTest>(`/api/generated-tests/${id}`),
  updateGeneratedTest: (id: string, code: string) => request<GeneratedTest>(`/api/generated-tests/${id}`, json("PUT", { code })),
  runGeneratedTest: (id: string) => request<TestRun>(`/api/generated-tests/${id}/run`, { method: "POST" }),
  runExistingTests: (id: string, path: string) => request<TestRun>(`/api/repositories/${id}/test-runs`, json("POST", { path })),
  prepareSandbox: (id: string) => request<TestRun>(`/api/repositories/${id}/sandbox/prepare`, { method: "POST" }),
  listTestRuns: (id: string) => request<TestRun[]>(`/api/repositories/${id}/test-runs`),
  getTestRun: (id: string) => request<TestRun>(`/api/test-runs/${id}`),
};

/** Subscribe to an investigation's Server-Sent Events. Returns an unsubscribe function. */
export function subscribeToEvents(
  investigationId: string,
  afterId: number,
  onEvent: (event: AgentEvent) => void,
  onEnd: (status: string) => void,
  onError: () => void,
): () => void {
  const source = new EventSource(`/api/investigations/${investigationId}/events?after=${afterId}`);
  source.onmessage = (message) => onEvent(JSON.parse(message.data) as AgentEvent);
  source.addEventListener("end", (message) => {
    onEnd(JSON.parse((message as MessageEvent).data).status);
    source.close();
  });
  source.onerror = () => {
    // EventSource reconnects on its own (resuming from Last-Event-ID); report only a closed stream.
    if (source.readyState === EventSource.CLOSED) onError();
  };
  return () => source.close();
}
