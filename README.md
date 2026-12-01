# AEGIS

**Autonomous multi-agent research system for machine-learning experimentation.**

Give AEGIS an objective. A team of agents plans the work, forms hypotheses, runs real
experiments in a locked-down Docker sandbox, evaluates the results, and has an adversarial
reviewer try to break the conclusions before a reproducible report is written.

![Live workflow: the task graph of a finished run](docs/images/workflow.png)

> **Read this first.** AEGIS runs without any API key using a deterministic, rule-based mock
> in place of a language model. Every result shown here was produced that way. It shows that
> the orchestration, verification and recovery machinery works; it says nothing about LLM
> reasoning quality. The Anthropic provider is implemented but has not been run against the
> live API.

## What it does

1. Turns the objective into a project charter with measurable success criteria.
2. Builds a dependency-aware task graph and staffs a team, spawning specialists when the plan needs them.
3. Retrieves evidence with provenance and proposes testable hypotheses.
4. Generates experiment code and runs it in an isolated container.
5. Recomputes every metric from stored predictions and compares models with a baseline.
6. Lets an adversarial reviewer audit leakage, claims and reproducibility, and demand replication or redesign.
7. Stores lessons in organisational memory and writes a report with a reproducibility package.

## Demo result

On a **synthetic** imbalanced dataset (about 3% positives) with a deliberately planted leaking column:

- The leaking column was detected and excluded from every experiment.
- The first review rejected conclusions that rested on a single data split and requested replication.
- The Commander spawned a statistics specialist, replicated over 5 splits, and the second review accepted.
- The selected model, tuned gradient boosting, scored **PR-AUC 0.365 against 0.155** for the logistic regression baseline.
  3 of 8 improvement claims were supported.

These numbers describe the synthetic generator only, not any real-world population.

## Screenshots

| Agent organisation | Experiment laboratory |
|---|---|
| ![Agent hierarchy with spawned specialists](docs/images/agents.png) | ![Experiments with verified metrics](docs/images/experiments.png) |

![Benchmark centre](docs/images/benchmarks.png)

## Highlights

| | |
|---|---|
| **Coordination** | LangGraph workflow, validated task DAG, explicit task lifecycle, typed messages, pause / resume / cancel, bounded retries and rerouting |
| **Agents** | 8 core roles and 5 on-demand specialists, defined as data; spawn limits and permissioned tools |
| **ML intelligence** | LinUCB contextual-bandit routing, Optuna search, integer-program budget allocation, leakage audit, corrected resampled t-test |
| **Security** | Generated code runs with no network, a read-only filesystem, no capabilities and CPU, memory and time limits; no host fallback |
| **Memory** | Episodic, semantic, procedural and performance memory with deduplication and versioning (PostgreSQL + pgvector) |
| **Interface** | React + TypeScript with live updates over Server-Sent Events |

## Architecture

```mermaid
flowchart LR
  UI[React UI] -->|REST + SSE| API[FastAPI]
  API --> WF[LangGraph workflow<br/>Commander]
  WF --> AG[Agents]
  AG --> LLM[Provider<br/>mock or Anthropic]
  AG --> TOOLS[Permissioned tools]
  TOOLS --> SB[Docker sandbox]
  TOOLS --> MEM[Memory]
  WF --> RT[LinUCB router]
  MEM --> DB[(PostgreSQL + pgvector<br/>or SQLite)]
  WF --> DB
```

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Quick start

Requires Python 3.12+, Node 20+ and a running Docker.

```bash
make setup
```

```bash
make sandbox
```

Then use three terminals:

```bash
make backend
```

```bash
make frontend
```

```bash
make demo
```

Open http://localhost:5173. The demo takes a few minutes.

### Full stack in Docker

PostgreSQL, Redis, API, Celery worker and UI, served at http://localhost:8080:

```bash
cp .env.example .env
```

```bash
make up
```

The Compose setup mounts the Docker socket so the worker can start sandboxes. That is fine on
your own machine but **not safe on a shared or public host**. See [docs/SECURITY.md](docs/SECURITY.md).

## Benchmark

37 tasks with planted ground truth, 3 seeds, mock provider. Experiment metrics are simulated
except in the code-execution tasks, which use the real sandbox.

| Configuration | Correctness | Failure recovery |
|---|---|---|
| Single agent | 0.881 | 0.80 |
| Fixed multi-agent team | 0.962 | 0.80 |
| Dynamic team | 0.998 | 1.00 |
| Adaptive AEGIS | 0.998 | 1.00 |

- **Helped:** removing the adversarial reviewer drops correctness to 0.939. Dynamic specialists are needed to find a hidden leak and to replace a broken agent.
- **Did not help:** learned routing did not beat heuristic routing, adaptive budget allocation had no measurable effect, and memory showed no gain on the repeat-task metric while using more sandbox runs.

Several differences follow from how the tasks are built, and no statistical significance is
claimed. Full methodology and limitations: [docs/BENCHMARKS.md](docs/BENCHMARKS.md).

```bash
make benchmark
```

## Configuration

All settings are `AEGIS_*` environment variables, documented in [.env.example](.env.example).
To use real models set `AEGIS_LLM_PROVIDER=anthropic` and `AEGIS_ANTHROPIC_API_KEY`.
This costs money and is untested.

## Tests

```bash
make test
```

```bash
make lint
```

`make test-postgres` runs the backend suite against PostgreSQL after `make infra`. There are
66 backend tests, including real-container isolation tests, and 11 frontend tests.

## Project layout

```
backend/              FastAPI app, agents, orchestration, routing, memory, evaluation, tests, migrations
frontend/             React + TypeScript UI
experiment-sandbox/   Image that runs generated experiment code
benchmark-suite/      Task definitions and reports
docs/                 Design and methodology
scripts/              Demo runner
```

## Documentation

[Architecture](docs/ARCHITECTURE.md) ·
[Agent design](docs/AGENT_DESIGN.md) ·
[API](docs/API.md) ·
[Database](docs/DATABASE.md) ·
[Security](docs/SECURITY.md) ·
[Benchmarks](docs/BENCHMARKS.md) ·
[Evaluation methodology](docs/EVALUATION_METHODOLOGY.md) ·
[Research roadmap](docs/RESEARCH_ROADMAP.md)

## Known limitations

- No authentication or multi-user support.
- The Anthropic provider is untested against the live API; sentence-transformer embeddings are optional and untested.
- The research knowledge base is a small bundled set of paraphrased paper summaries; there is no live web search.
- Calibration statistics are implemented, but no agent emits confidence values yet.
- No reinforcement learning is implemented.
- Cancelling a run does not interrupt a container that is already running.
- Benchmarks run from a source checkout, not from the Docker image.
