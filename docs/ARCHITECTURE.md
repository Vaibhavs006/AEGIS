# Architecture

AEGIS is a hierarchical, event-driven multi-agent system specialised in machine-learning
experimentation. One Commander staffs a team, a planner produces a task DAG, specialist
agents execute tasks through a permissioned tool registry, generated experiment code runs
only in a Docker sandbox, and an adversarial reviewer independently re-derives the evidence
before a report is written.

## Layers

```mermaid
flowchart TB
  subgraph F[Layer F · User interface]
    UI[React + React Flow + Plotly]
  end
  subgraph API[REST API · FastAPI /api/v1]
    REST[projects · runs · tasks · agents · experiments · artifacts · benchmarks]
    SSE[Server-Sent Events]
  end
  subgraph B[Layer B · Coordination]
    WF[LangGraph workflow<br/>intake → dispatch ⇄ supervise → finalize]
    CMD[Commander logic<br/>plan materialisation · team formation · expansion · refinement]
    GRAPH[Task DAG + lifecycle state machine]
    BUS[Typed messages + event log]
    ALLOC[Budget allocation · integer program]
  end
  subgraph A[Layer A · Intelligence]
    AG[Data-driven agents + skills]
    LLM[Provider interface<br/>mock · Anthropic]
  end
  subgraph E[Layer E · Learning and evaluation]
    ROUTER[Router: static · heuristic · LinUCB]
    REL[Reliability + calibration]
    ANOM[Anomaly detection]
    BENCH[Benchmark harness]
  end
  subgraph C[Layer C · Execution]
    TOOLS[Typed tool registry + permission checks]
    SANDBOX[Docker sandbox<br/>no network · read-only · limits]
    TRACK[Experiment tracker + Optuna]
    KB[Research provider]
  end
  subgraph D[Layer D · Memory]
    MEM[Episodic · semantic · procedural · performance]
    PG[(PostgreSQL + pgvector)]
  end
  UI --> REST
  UI --> SSE
  REST --> WF
  WF --> CMD --> GRAPH
  WF --> AG
  AG --> LLM
  AG --> TOOLS
  WF --> ROUTER
  TOOLS --> SANDBOX
  TOOLS --> TRACK
  TOOLS --> KB
  TOOLS --> MEM
  MEM --> PG
  GRAPH --> PG
  BUS --> PG
  SSE --> PG
  ROUTER --> PG
  WF --> REL
```

| Layer | Code | Responsibility |
|---|---|---|
| A Intelligence | `app/agents`, `app/providers` | Structured reasoning steps behind a provider interface; skills per task category |
| B Coordination | `app/orchestration`, `app/coordination` | Workflow graph, task DAG, lifecycle, routing calls, messages, recovery, budgets |
| C Execution | `app/execution`, `app/experiments`, `app/research`, `app/security/tools.py` | Tools, sandbox, experiment tracking, research retrieval |
| D Memory | `app/memory` | Embeddings, deduplicated and versioned storage, scored retrieval |
| E Learning and evaluation | `app/routing`, `app/evaluation`, `app/benchmarks` | Bandit routing, metrics, leakage audit, reliability, anomaly detection, benchmark |
| F Interface | `frontend/` | Nine views over the REST API and the event stream |

## Workflow

```mermaid
stateDiagram-v2
  [*] --> intake
  intake --> dispatch
  dispatch --> supervise
  supervise --> dispatch: runnable tasks remain
  supervise --> finalize: nothing left to run
  supervise --> [*]: paused / cancelled / awaiting approval
  finalize --> [*]
```

* **intake** creates the team and the two bootstrap tasks (`charter`, `plan`), and turns
  tasks left `running` by an interrupted process into `retrying`.
* **dispatch** runs up to `max_parallel_tasks` ready tasks concurrently. Each task is routed,
  executed with bounded retries, checked by deterministic acceptance checks, and handed off.
* **supervise** is the Commander's checkpoint. It materialises the plan into tasks, forms the
  team of specialists, expands the experiment design into one task per experiment, allocates
  the sandbox budget, decides on refinement after a review, applies pause and cancel requests
  and limits, and writes a checkpoint row.
* **finalize** records verified routing feedback, updates the bandit policy, and stores usage
  and the summary.

All durable state is in the database and every node is idempotent, so resuming a workflow is
running the graph again: completed tasks are skipped and identical experiment runs are reused.

### The task graph of the demonstration scenario

```mermaid
flowchart LR
  charter --> plan --> research & dataset_prep
  dataset_prep --> data_quality
  research & dataset_prep --> hypotheses
  hypotheses & data_quality --> experiment_design
  experiment_design --> exp_baseline & exp_candidates
  exp_baseline & exp_candidates --> optimization --> evaluation --> review
  review -- "revise: replicate" --> r1_replication --> r1_evaluation --> r1_review
  review -- "revise: exclude features" --> r1_experiment_design
  r1_review --> memory_curation --> report
```

Tasks to the right of `experiment_design` and the refinement rounds are added at run time by
the Commander. Every insertion is validated (acyclic, within `max_tasks`).

### Task lifecycle

`QUEUED → RUNNING → SUCCEEDED | FAILED | CANCELLED`, with `RETRYING` after a failed attempt
and `BLOCKED` while an approval is pending or after a dependency failed. Transitions are
declared in `app/coordination/lifecycle.py`; anything else raises `InvalidTransition`.

## Significant design decisions

| # | Decision | Reason |
|---|---|---|
| 1 | Agents are data (`AgentDefinition` rows), executed by one runtime; behaviour differs through `parameters` and allowed tools | New specialists need no new class; permissions are inspectable |
| 2 | The database is the single source of workflow state; LangGraph holds only a cursor | Resume, pause and crash recovery become the same operation; no second checkpoint store to keep consistent |
| 3 | The mock provider is an explicit rule-based policy over a structured `context`, not canned text | The whole system runs and is testable without an API key, and identical inputs give identical runs |
| 4 | Evaluation, leakage checks, statistics and acceptance checks are deterministic code; the model writes narrative only | Conclusions do not depend on a model's self-assessment |
| 5 | Generated code runs only through an `Executor`; without Docker the system fails rather than falling back to the host | Arbitrary host execution is the main risk of a system that writes code |
| 6 | Experiment identity is `sha256(dataset checksum, generated code)` | Retries and resumed workflows never repeat an identical run |
| 7 | SQLite is supported next to PostgreSQL through portable column types | Tests and a zero-dependency local run; pgvector is used when available |
| 8 | Events are tailed from a table by the SSE endpoint | Works unchanged when workflows run in a Celery worker; no extra pub/sub channel |
| 9 | Relations between projects, hypotheses, evidence, experiments and findings are relational tables | No measured need for a graph database |
| 10 | Routing feedback is recorded only at finalisation, after review | Rewards reflect verified outcomes, including reviewer contradictions |
| 11 | PyTorch and sentence-transformers are an optional extra; the default embedder is feature hashing | Keeps the default install small; semantic embeddings are a configuration switch |

## Process topology

* **Inline mode** (default): the API process runs each workflow on a background thread.
  Workflows found `running` at startup are marked `paused` and can be resumed.
* **Celery mode**: the API enqueues `aegis.run_workflow`; one worker process runs one workflow
  at a time per concurrency slot. The API and workers share only the database and Redis.
* **Benchmark**: a separate CLI process; every (configuration, seed) pair gets its own process
  and scratch database.
