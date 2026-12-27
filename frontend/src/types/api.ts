// Types mirroring the FastAPI responses (backend/app/api/routes.py). Kept loose where the backend
// returns task-specific result dicts.

export type RepoStatus = "pending" | "indexing" | "ready" | "failed";

export interface RepositoryStats {
  files_indexed?: number;
  files_parsed?: number;
  files_with_syntax_errors?: number;
  total_lines?: number;
  languages?: Record<string, number>;
  chunk_types?: Record<string, number>;
  skipped?: Record<string, number>;
  file_limit_reached?: boolean;
  timings?: Record<string, number>;
  embedding_model?: string;
  files?: number;
  symbols?: number;
  chunks?: number;
  imports?: number;
  calls?: number;
  resolved_imports?: number;
  resolved_calls?: number;
  failure_details?: Record<string, unknown>;
}

export interface Repository {
  id: string;
  name: string;
  source_type: "zip" | "git" | "local";
  source_ref: string;
  status: RepoStatus;
  stage: string | null;
  progress: number;
  message: string | null;
  error: string | null;
  stats: RepositoryStats;
  created_at: string;
  updated_at: string;
  indexed_at: string | null;
}

export interface TreeNode {
  name: string;
  path: string;
  type: "dir" | "file";
  children?: TreeNode[];
  language?: string;
  lines?: number;
  symbols?: number;
  chunks?: number;
  parsed?: boolean;
  parse_error?: string | null;
}

/** Files and the resolved imports/calls between them; `total_files` exceeds nodes.length when capped. */
export interface RepoGraph {
  nodes: { path: string; language: string; lines: number; symbols: number; used_by: number; uses: number }[];
  edges: { source: string; target: string; imports: number; calls: number }[];
  total_files: number;
}

export interface SymbolInfo {
  id: number;
  name: string;
  qualified_name: string;
  kind: string;
  start_line: number;
  end_line: number;
  signature: string | null;
  path?: string;
  language?: string;
}

export interface FileDetail {
  path: string;
  language: string;
  line_count: number;
  parsed: boolean;
  parse_error: string | null;
  content: string;
  symbols: SymbolInfo[];
  imports: { module: string; names: string; level: number; line: number; resolved_path: string | null }[];
  imported_by: { path: string; line: number; module: string; names: string }[];
}

export type RetrievalMode = "auto" | "semantic" | "keyword" | "hybrid" | "hybrid_rerank";

export interface SearchHit {
  chunk_id: number;
  path: string;
  language: string;
  start_line: number;
  end_line: number;
  chunk_type: string;
  symbol: string | null;
  symbol_kind: string | null;
  content: string;
  score: number;
  score_type: string;
  retrievers: string[];
  semantic_score: number | null;
  semantic_rank: number | null;
  bm25_score: number | null;
  bm25_rank: number | null;
  rrf_score: number | null;
  rerank_score: number | null;
}

export interface SearchResponse {
  repository: string;
  query: string;
  identifiers: string[];
  has_exact_terms: boolean;
  mode: RetrievalMode;
  resolved_mode: RetrievalMode;
  timings_ms: Record<string, number>;
  candidates_considered: number;
  results: SearchHit[];
}

export type TaskType = "ask" | "debug" | "review" | "testgen";

export interface Evidence {
  id: string;
  file_path: string;
  start_line: number;
  end_line: number;
  content: string;
  symbol: string | null;
  kind: string | null;
  language: string | null;
  score: number | null;
  score_type: string | null;
  source: string;
  round: number;
  cited?: boolean;
}

export interface Claim {
  statement: string;
  kind: "fact" | "inference" | "hypothesis" | "absence";
  evidence_ids: string[];
  verdict: "supported" | "partially_supported" | "unsupported" | null;
  verdict_explanation: string | null;
}

export interface VerificationIssue {
  check: string;
  severity: "error" | "warning";
  message: string;
}

export interface Confidence {
  level: "high" | "medium" | "low";
  reasons: string[];
}

export interface ToolCallRecord {
  tool: string;
  args: Record<string, unknown>;
  ok: boolean;
  summary: string;
  error: string | null;
  evidence: string[];
  duration_ms: number;
  round: number;
}

/** The finalizer's output; task-specific keys are optional. */
export interface InvestigationResult {
  status: "completed" | "failed";
  task_type: TaskType;
  error?: string;
  rounds: number;
  tool_calls: ToolCallRecord[];
  evidence: Evidence[];
  claims?: Claim[];
  unverified_claims?: Claim[];
  confidence: Confidence;
  verification?: {
    issues: VerificationIssue[];
    verdicts: { claim_index: number; verdict: string; explanation: string }[];
    judge_ran: boolean;
    missing_information: string[];
  };
  insufficient_evidence?: boolean;
  warnings?: string[];
  // ask
  answer_markdown?: string;
  missing_information?: string[];
  // debug
  problem_summary?: string;
  signals?: Record<string, any>;
  relevant_locations?: { evidence_id: string; location: string | null; why_relevant: string }[];
  root_causes?: { hypothesis: string; likelihood: string; reasoning: string; evidence_ids: string[] }[];
  proposed_fix?: {
    explanation: string;
    edits: { file_path: string; start_line: number; end_line: number; diff: string; explanation: string }[];
    rejected_edits: { file_path: string; reason: string; explanation: string }[];
    applied_to_repository: boolean;
  };
  affected_files?: { path: string; reasons: string[] }[];
  side_effects?: string[];
  verification_steps?: string[];
  // review
  summary?: string;
  target?: Record<string, any>;
  syntax_error?: string | null;
  confirmed_findings?: ReviewFinding[];
  potential_risks?: ReviewFinding[];
  // testgen
  target_summary?: string;
  test_cases?: { name: string; category: string; description: string }[];
  test_code?: string;
  file_name?: string;
  validation?: { ok: boolean; errors: string[]; warnings: string[]; test_functions: string[]; repo_imports: string[] };
  assumptions?: string[];
  suspected_bugs?: string[];
  execution?: { status: string; note: string };
  generated_test_id?: string;
}

export interface ReviewFinding {
  title: string;
  category: string;
  severity: string;
  status: string;
  file_path: string;
  start_line: number;
  end_line: number;
  code_quote?: string;
  code?: string;
  explanation: string;
  suggestion?: string;
  source: "static_rule" | "llm_review";
  rule?: string;
  quote_verified: boolean;
  verdict: string | null;
  verdict_explanation?: string | null;
  downgraded_reason?: string;
}

export interface AgentEvent {
  id: number;
  ts: string;
  node: string;
  event_type: string;
  message: string;
  data: Record<string, any> | null;
}

export interface Investigation {
  id: string;
  repo_id: string;
  task_type: TaskType;
  title: string;
  request: Record<string, any>;
  status: "running" | "completed" | "failed" | "stopped";
  error: string | null;
  metrics: Record<string, any>;
  created_at: string;
  finished_at: string | null;
  result?: InvestigationResult | null;
  events?: AgentEvent[];
  confidence?: string | null;
}

export interface GeneratedTest {
  id: string;
  repo_id: string;
  investigation_id: string | null;
  target: string;
  file_name: string;
  code: string;
  validation: { ok?: boolean; errors?: string[]; warnings?: string[]; edited_by_user?: boolean };
  created_at: string;
  updated_at: string;
}

export interface TestRun {
  id: string;
  repo_id: string;
  generated_test_id: string | null;
  kind: "generated" | "existing" | "prepare";
  target: string;
  status: "queued" | "running" | "passed" | "failed" | "error" | "timeout";
  exit_code: number | null;
  summary: Record<string, any> | null;
  cases: { name: string; classname: string; time_s: number; outcome: string; message: string | null }[] | null;
  stdout: string | null;
  stderr: string | null;
  command: string[] | null;
  created_at: string;
  finished_at: string | null;
}

export interface SandboxStatus {
  available: boolean;
  server_version: string | null;
  error: string | null;
  runner_image: string;
  runner_image_present: boolean;
  build_command: string;
  hint?: string | null; // set when FORGE runs in a container without Docker access (compose.yaml)
}

export interface SystemStatus {
  llm: { provider: string; provider_name: string; configured: boolean; model: string; setup_hint?: string };
  models: { embedding: string; reranker: string; device: string; loaded: { embedder: boolean; reranker: boolean } };
  retrieval: { agent_search_mode: string; fusion_query_aware: boolean; rerank_fusion: boolean };
  sandbox: SandboxStatus;
  limits: Record<string, any>;
}
