/** Response shapes of the AEGIS REST API (backend/app/api/v1, backend/app/schemas). */

export type Json = string | number | boolean | null | Json[] | { [key: string]: Json };
export type Dict = Record<string, unknown>;

export type WorkflowStatus = "pending" | "running" | "paused" | "succeeded" | "failed" | "cancelled";
export type TaskStatus = "queued" | "running" | "blocked" | "retrying" | "succeeded" | "failed" | "cancelled";
export type Severity = "info" | "minor" | "major" | "critical";

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

// ------------------------------------------------------------------ system

export interface Health {
  status: string;
  checks: Record<string, string>;
  version: string;
  llm_provider: string;
  executor: string;
}

export interface SandboxPolicy {
  image?: string;
  cpus?: number;
  memory_mb?: number;
  pids_limit?: number;
  timeout_s?: number;
  network?: string;
  tmpfs_mb?: number;
  max_log_bytes?: number;
}

export interface ToolInfo {
  name: string;
  description: string;
  requires_approval: boolean;
  external: boolean;
  input_schema: Dict;
}

export interface SpecialistTemplate {
  template: string;
  role: string;
  objective: string;
  tools: string[];
  capabilities: string[];
  parameters: Dict;
}

export interface SystemInfo {
  environment: string;
  llm_provider: string;
  anthropic_key_configured: boolean;
  models: Record<string, string>;
  executor: string;
  sandbox: { available: boolean; detail: string; policy: SandboxPolicy };
  execution_mode: string;
  database: string;
  embedding_provider: string;
  research_provider: string;
  limits: Record<string, number>;
  tools: ToolInfo[];
  specialist_templates: SpecialistTemplate[];
}

export interface OverviewRun {
  id: string;
  project_id: string;
  project: string | null;
  status: WorkflowStatus;
  phase: string;
  headline: string | null;
  final_review_verdict: string | null;
  error: string | null;
  created_at: string;
  finished_at: string | null;
  wall_seconds: number | null;
  executor: string | null;
  provider: string | null;
}

export interface Overview {
  projects: number;
  demo_projects: number;
  workflows: { total: number } & Record<WorkflowStatus, number>;
  tasks: { total: number; by_status: Record<string, number>; completion_rate: number | null };
  agents: { active: number; instances: number; definitions: number };
  experiments: { experiments: number; sandbox_runs: number; sandbox_seconds: number; simulated_runs: number };
  resources: { llm_calls: number; tokens: number; cost_usd: number; agent_sandbox_seconds: number };
  memory_items: number;
  routing_policy_version: number | null;
  latest_runs: OverviewRun[];
}

// ------------------------------------------------------------------ projects and runs

export interface RunFeatures {
  single_agent: boolean;
  dynamic_agents: boolean;
  memory: boolean;
  review: boolean;
  adaptive_allocation: boolean;
}

export interface RunConfig {
  provider?: string;
  executor?: string;
  routing?: string;
  features?: Partial<RunFeatures>;
  limits?: Record<string, number>;
  budget?: Record<string, number>;
  dataset?: Dict;
  split_seed?: number;
  search_seed?: number;
  allocation?: Allocation | null;
  [key: string]: unknown;
}

export interface SuccessCriterion {
  metric: string;
  comparator: string;
  threshold: number;
  description: string;
}

export interface Charter {
  title?: string;
  objective_summary?: string;
  problem_type?: string;
  primary_metric?: string;
  success_criteria?: SuccessCriterion[];
  deliverables?: string[];
  constraints?: string[];
  requires_leakage_check?: boolean;
  out_of_scope?: string[];
}

export interface RunSummaryInfo {
  headline?: string | null;
  task_counts?: Record<string, number>;
  review_rounds?: number;
  final_review_verdict?: string | null;
  selected?: string | null;
  design?: string | null;
  criteria_met?: Record<string, boolean>;
  supported_claims?: number;
  claims?: number;
  anomalies?: unknown;
  routing_feedback?: unknown;
}

export interface RunUsage {
  agent_executions?: number;
  llm_calls?: number;
  input_tokens?: number;
  output_tokens?: number;
  cost_usd?: number;
  sandbox_seconds?: number;
  tool_calls?: number;
  messages?: number;
  wall_seconds?: number | null;
  tokens_estimated?: boolean;
}

export interface Run {
  id: string;
  project_id: string;
  status: WorkflowStatus;
  control: string;
  phase: string;
  config: RunConfig;
  charter: Charter;
  summary: RunSummaryInfo;
  usage: RunUsage;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  project_name: string | null;
  task_counts: Record<string, number>;
}

export interface Project {
  id: string;
  name: string;
  objective: string;
  constraints: Dict;
  budget: Record<string, number>;
  dataset_id: string | null;
  is_demo: boolean;
  created_at: string;
  run_count: number;
  latest_run: Run | null;
}

export interface ProjectCreate {
  name: string;
  objective: string;
  constraints?: Dict;
  budget?: Record<string, number>;
  dataset_id?: string | null;
  dataset_preset?: string | null;
}

export interface RunCreate {
  routing?: "static" | "heuristic" | "linucb";
  features?: RunFeatures;
  budget?: Record<string, number>;
  limits?: Record<string, number>;
  executor?: "docker" | "mock";
}

// ------------------------------------------------------------------ datasets

export interface DatasetProfile {
  n_rows?: number;
  n_features?: number;
  positive_rate?: number;
  class_counts?: Record<string, number>;
  missing_fraction?: number;
  feature_types?: Record<string, number>;
  columns?: string[];
}

export interface Dataset {
  id: string;
  name: string;
  kind: string;
  checksum: string;
  target: string;
  n_rows?: number;
  n_features?: number;
  profile: DatasetProfile | null;
  generator: Dict | null;
  created_at?: string;
}

export interface DatasetPreset {
  description: string;
  n_rows: number;
  positive_rate: number;
  leaky: boolean;
}

export interface DatasetsOut {
  datasets: Dataset[];
  presets: Record<string, DatasetPreset>;
}

// ------------------------------------------------------------------ tasks

export interface LinUcbScore {
  mean: number;
  bonus: number;
  ucb: number;
}

export interface RoutingDecision {
  strategy?: string;
  agent?: string;
  attempt?: number;
  candidates?: string[];
  features?: number[];
  reason?: string;
  scores?: Record<string, number | LinUcbScore>;
  policy_version?: number;
  observed?: number;
  cold_start?: string;
  post_processed?: boolean;
  [key: string]: unknown;
}

export interface TaskEvaluation {
  passed?: boolean;
  score?: number;
  checks?: Record<string, boolean>;
  [key: string]: unknown;
}

export interface Task {
  id: string;
  workflow_id: string;
  key: string;
  title: string;
  description: string;
  category: string;
  status: TaskStatus;
  priority: number;
  complexity: number;
  input_schema: string;
  output_schema: string;
  input: Dict;
  acceptance_criteria: string[];
  result: Dict | null;
  evaluation: TaskEvaluation | null;
  routing: RoutingDecision;
  retry_count: number;
  max_retries: number;
  timeout_s: number;
  created_by: string;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  assigned_agent: string | null;
  depends_on: string[];
}

export interface TaskEdge {
  source: string;
  target: string;
}

export interface TaskGraph {
  tasks: Task[];
  edges: TaskEdge[];
  checkpoints: number;
}

// ------------------------------------------------------------------ agents

export interface AgentTaskRef {
  key: string;
  title: string;
  status: TaskStatus;
  category: string;
}

export interface AgentStats {
  executions: number;
  succeeded: number;
  failed: number;
  llm_calls: number;
  tokens: number;
  tool_calls: number;
  sandbox_seconds: number;
  cost_usd: number;
  mean_latency_ms: number | null;
}

export interface Agent {
  id: string;
  name: string;
  role: string;
  objective: string;
  status: "idle" | "busy" | "retired";
  depth: number;
  parent_id: string | null;
  is_dynamic: boolean;
  spawn_reason: string | null;
  capabilities: string[];
  allowed_tools: string[];
  model_tier: string;
  parameters: Dict;
  budget: Dict;
  evaluation_criterion: string;
  current_task: string | null;
  tasks: AgentTaskRef[];
  stats: AgentStats;
  created_at: string;
}

export interface AgentMessage {
  id: string;
  type: string;
  sender: string;
  recipient: string;
  task: string | null;
  payload: Dict;
  created_at: string;
}

export interface AgentsOut {
  agents: Agent[];
  messages: AgentMessage[];
  limits: Record<string, number>;
}

// ------------------------------------------------------------------ events

export interface RunEvent {
  id: string;
  seq: number;
  type: string;
  payload: Dict;
  created_at: string;
}

// ------------------------------------------------------------------ experiments

export type SplitMetrics = Record<string, number>;

export interface RunMetrics {
  train?: SplitMetrics;
  val?: SplitMetrics;
  test?: SplitMetrics;
  threshold?: number;
  fit_seconds?: number;
  n_features_in?: number;
  n_fit_rows?: number;
  features_used?: string[];
  test_index_sha256?: string;
  [key: string]: unknown;
}

export interface VerifiedMetrics {
  val?: SplitMetrics;
  test?: SplitMetrics;
  max_abs_discrepancy?: number;
  [key: string]: unknown;
}

export interface RunEnvironment {
  executor?: string;
  simulated?: boolean;
  policy?: SandboxPolicy;
  dataset?: { id?: string; checksum?: string; name?: string };
  declared_dependencies?: string[];
  runtime?: Dict;
  [key: string]: unknown;
}

export interface Artifact {
  id: string;
  name: string;
  kind: string;
  media_type: string;
  size_bytes: number;
  sha256: string;
  meta: Dict;
  created_at: string;
  source: "generated" | "experiment";
  run_id?: string | null;
  experiment_key?: string | null;
  download_url: string;
}

export interface ArtifactContent {
  name: string;
  kind: string;
  text: string | null;
  truncated: boolean;
  media_type: string;
}

export interface ExperimentRun {
  id: string;
  status: string;
  seed: number;
  split_seed: number | null;
  trial_number: number | null;
  sampler: string | null;
  config: Dict;
  metrics: RunMetrics | null;
  verified_metrics: VerifiedMetrics | null;
  environment: RunEnvironment | null;
  run_hash: string | null;
  code_sha256: string | null;
  executor: string;
  simulated: boolean;
  reused_from: string | null;
  duration_s: number | null;
  exit_code: number | null;
  error: string | null;
  started_at: string;
  artifacts: Artifact[];
}

export interface ExperimentSearch {
  sampler?: string;
  n_trials?: number;
  seed?: number;
  metric?: string;
  best_so_far?: number[];
  warm_start?: unknown;
  source?: string;
  [key: string]: unknown;
}

export interface Experiment {
  id: string;
  key: string;
  name: string;
  kind: string;
  generation: number;
  hypothesis: string | null;
  spec: Dict;
  search: ExperimentSearch;
  created_at: string;
  runs: ExperimentRun[];
}

export interface Allocation {
  reproductions?: number;
  replication_splits?: number;
  optimization_trials?: number;
  method?: string;
  budget_at_allocation?: number;
  [key: string]: unknown;
}

export interface LeakageFinding {
  check: string;
  severity: Severity;
  feature: string | null;
  detail: string;
  statistic: number | null;
}

export interface LeakageReport {
  depth: string;
  findings: LeakageFinding[];
  excluded_features: string[];
  checks_run: string[];
}

export interface ModelComparison {
  experiment_key: string;
  name: string;
  n_seeds: number;
  val_metric: number;
  test_metric: number;
  test_metrics: Record<string, number>;
  delta_vs_baseline: number | null;
  ci_low: number | null;
  ci_high: number | null;
  ci_method: string | null;
  significant: boolean | null;
  metrics_verified: boolean;
  max_metric_discrepancy: number;
}

export interface HypothesisVerdict {
  hypothesis_key: string;
  status: string;
  rationale: string;
}

export interface Claim {
  text: string;
  experiment_key: string;
  metric: string;
  delta: number;
  ci_low: number | null;
  ci_high: number | null;
  supported: boolean;
  basis: string;
}

export interface EvaluationReport {
  primary_metric: string;
  baseline_key: string;
  selected_key: string;
  selection_basis: string;
  comparisons: ModelComparison[];
  hypothesis_verdicts: HypothesisVerdict[];
  claims: Claim[];
  design: string;
  n_splits: number;
  failed_runs: string[];
  narrative: string;
  limitations: string[];
  bootstrap_samples: number;
  multiple_comparison_correction: string | null;
  criteria_met: Record<string, boolean>;
}

export interface ReviewFinding {
  check: string;
  severity: Severity;
  claim: string | null;
  detail: string;
  evidence: Dict;
  required_action: string | null;
}

export interface ReviewReport {
  verdict: string;
  findings: ReviewFinding[];
  required_actions: string[];
  checks_run: string[];
  reproduction: Dict;
  narrative: string;
}

export interface EvaluationEntry {
  task: string;
  result: Dict;
}

export interface ExperimentsOut {
  experiments: Experiment[];
  dataset: Dataset | null;
  evaluations: EvaluationEntry[];
  allocation: Allocation | null;
  budget: { max_experiment_runs: number | null; used: number };
}

// ------------------------------------------------------------------ evidence and memory

export interface EvidenceSource {
  id: string;
  ref: string;
  title: string;
  citation: string;
  url: string | null;
  provider: string;
  snippet: string;
  quality: number;
  relevance: number;
  retrieved_at: string;
  meta: { techniques?: string[]; query?: string; flagged_patterns?: string[]; paraphrased_summary?: boolean } & Dict;
}

export interface Hypothesis {
  id: string;
  key: string;
  statement: string;
  status: string;
  independent_variable: string;
  dependent_variable: string;
  comparison: string;
  expected_outcome: string;
  confounders: string[];
  validation_strategy: string;
  verdict: ({ technique?: string; metric?: string; rationale?: string; generation?: number } & Dict) | null;
  experiments: string[];
  evidence: { ref: string; title: string; stance: string }[];
}

export interface EvidenceClaim {
  source_ref: string;
  title: string;
  citation: string;
  claim: string;
  kind: "retrieved_fact" | "interpretation" | "unverified";
  relevance: number;
  quality: number;
  techniques: string[];
  cautions: string[];
}

export interface EvidenceOut {
  sources: EvidenceSource[];
  hypotheses: Hypothesis[];
  claims: EvidenceClaim[];
  limitations: string[];
}

export interface MemoryItem {
  id: string;
  kind: string;
  title: string;
  content: string;
  meta: Dict;
  tags: string[];
  version: number;
  status: string;
  source: string | null;
  source_quality: number | null;
  access_count: number;
  embedder: string | null;
  supersedes_id: string | null;
  workflow_id: string | null;
  project_id: string | null;
  expires_at: string | null;
  created_at: string;
  score: number | null;
  similarity: number | null;
}

export interface MemoryOut {
  items: MemoryItem[];
  total: number;
  counts: Record<string, number>;
  mode: "browse" | "search";
  weights?: Record<string, number>;
}

// ------------------------------------------------------------------ approvals and audit

export interface Approval {
  id: string;
  action: string;
  reason: string;
  payload: Dict;
  status: "pending" | "approved" | "denied";
  decided_by: string | null;
  created_at: string;
}

export interface AuditEntry {
  actor: string;
  action: string;
  allowed: boolean;
  detail: Dict | null;
  created_at: string;
}

// ------------------------------------------------------------------ intelligence

export interface RoutingState {
  policy: {
    name: string;
    version: number;
    algorithm: string;
    params: Dict;
    n_updates: number;
    pulls: Record<string, number> | unknown;
  } | null;
  versions: { version: number; n_updates: number; is_active: boolean; created_at: string }[];
  feedback: { category: string; agent: string; strategy: string; n: number; mean_reward: number }[];
  reward: { formula: string; weights: Record<string, number> };
  cold_start_threshold: number;
  feature_names: string[];
}

export interface Calibration {
  available: boolean;
  n: number;
  reason?: string;
  brier?: number;
  ece?: number;
  mean_confidence?: number;
  accuracy?: number;
}

export interface AgentReliability {
  agent: string;
  executions: number;
  completion_rate: number | null;
  validation_error_rate: number | null;
  reviewer_rejection_rate: number | null;
  mean_quality: number | null;
  mean_reward: number | null;
  mean_latency_ms: number | null;
  p95_latency_ms: number | null;
  total_cost_usd: number;
  sandbox_seconds: number;
  calibration: Calibration;
  verified_outcomes: number;
}

// ------------------------------------------------------------------ benchmarks

export interface MeanCi {
  mean: number | null;
  low: number | null;
  high: number | null;
  n: number;
}

export interface BenchmarkTask {
  id: string;
  category: string;
  title: string;
  description: string;
  grader: string;
  executor: string;
  episodes?: number;
  faults?: unknown;
  dataset?: unknown;
  expect?: unknown;
}

export interface BenchmarkConfiguration {
  name: string;
  label: string;
  description: string;
  routing: string;
  single_agent: boolean;
  dynamic_agents: boolean;
  memory: boolean;
  review: boolean;
  adaptive_allocation: boolean;
  kind: "system" | "ablation";
}

export interface BenchmarkMetric {
  key: string;
  label: string;
  higher_is_better: boolean;
  description: string;
}

export interface BenchmarkComparison extends MeanCi {
  a: string;
  b: string;
  metric: string;
  method: string;
}

export interface BenchmarkBatch {
  batch_id: string;
  started_at: string;
  seeds: number[];
  configurations: string[];
  n_runs: number;
  environment: Dict;
  results: Record<string, Record<string, MeanCi>>;
  by_category: Record<string, Record<string, { correctness: number; completion_rate: number; n: number }>>;
  comparisons: BenchmarkComparison[];
  skipped_tasks: string[];
}

export interface BenchmarksOut {
  suite: { name: string; version: string; description: string; task_count: number; categories: Record<string, number> };
  tasks: BenchmarkTask[];
  configurations: BenchmarkConfiguration[];
  ablations: BenchmarkConfiguration[];
  metrics: BenchmarkMetric[];
  batches: BenchmarkBatch[];
  running: boolean;
  limitations: string[];
  reproduce: string;
}

export interface BenchmarkPerTask {
  task_id: string;
  category: string;
  score?: number;
  completed?: number | boolean;
  skipped?: boolean;
  [key: string]: unknown;
}

export interface BenchmarkBatchDetail {
  batch_id: string;
  summary: BenchmarkBatch;
  runs: {
    configuration: string;
    seed: number;
    status: string;
    flags: Dict;
    metrics: Record<string, number | null>;
    per_task: BenchmarkPerTask[];
    environment: Dict;
  }[];
}
