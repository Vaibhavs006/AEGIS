# API

Base path `/api/v1`. Interactive docs: `/api/docs`; schema: `/api/openapi.json` (authoritative).
Errors are `{"error": <code>, "detail": ...}`. List endpoints take `limit` (1-200) and `offset`.
There is no authentication (see SECURITY.md).

| Method | Path | Purpose |
|---|---|---|
| GET | `/health`, `/system`, `/overview` | Dependency checks, safe configuration, dashboard aggregates |
| POST / GET | `/projects`, `/projects/{id}` | Create, list, retrieve projects |
| POST | `/projects/{id}/runs` | Start a workflow (`routing`, `features`, `budget`, `limits`, `executor`) |
| GET | `/runs`, `/runs/{id}` | List runs; status, charter, usage, summary |
| POST | `/runs/{id}/pause` · `/resume` · `/cancel` | Control at the next checkpoint (409 if not applicable) |
| GET | `/runs/{id}/tasks` | Task graph: tasks, edges, checkpoint count |
| GET | `/runs/{id}/agents`, `/runs/{id}/messages` | Hierarchy, stats, typed messages |
| GET | `/runs/{id}/events` | Server-Sent Events; resume with `Last-Event-ID` or `?after=`; ends with `end` |
| GET | `/runs/{id}/events/history` | Past events, pageable by `after` |
| GET | `/runs/{id}/experiments` | Experiments, runs, metrics, verification, environment, evaluations |
| GET | `/runs/{id}/artifacts` | Deliverables (`include_runs=true` adds per-run files) |
| GET | `/runs/{id}/evidence`, `/approvals`, `/audit` | Sources and hypotheses, approval requests, audit log |
| POST | `/approvals/{id}/decision` | Approve or deny a gated action |
| GET | `/artifacts/{generated|experiment}/{id}/content` · `/download` | Artifact text or file |
| GET / POST | `/datasets`, `/datasets/upload` | Presets and stored datasets; CSV upload (multipart `file`, `target`, `name`) |
| GET | `/memory` | Browse or similarity-search (`query`, `kind`) organisational memory |
| GET | `/routing`, `/agents/reliability` | Bandit policy and feedback; reliability and calibration |
| GET / POST | `/benchmarks`, `/benchmarks/batches/{id}`, `/benchmarks/runs` | Suite, results, start a batch |

Event types on the stream: `workflow.status`, `workflow.control`, `task.status`,
`agent.message`, `graph.updated`, `experiment.started`, `experiment.finished`,
`commander.allocation`, `commander.refinement_skipped`, `agent.spawn_rejected`,
`routing.policy_updated`, `team.formed`.
