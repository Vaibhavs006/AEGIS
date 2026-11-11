# Database

PostgreSQL with pgvector is the target; SQLite is supported for tests and local runs
(embeddings stored as JSON, similarity computed in Python). Models: `backend/app/database/models.py`.
Migrations: Alembic, `backend/migrations` (`make migrate`; CI runs `alembic check`).
UUID primary keys, UTC timestamps, foreign keys with indexes, and CHECK constraints on every status column.

| Table | Holds |
|---|---|
| `projects`, `datasets` | Objective, constraints, budget; content-addressed datasets with checksum and profile |
| `workflows`, `workflow_states`, `workflow_events` | Run status, config, charter, usage; checkpoints; append-only event log |
| `tasks`, `task_dependencies` | Task DAG with status, routing decision, retries, result, evaluation |
| `agent_definitions`, `agent_instances`, `agent_executions`, `agent_messages` | Versioned definitions, per-run hierarchy, per-attempt usage, typed messages |
| `evidence_sources`, `hypotheses`, `hypothesis_evidence` | Provenance and support/contradict links |
| `experiments`, `experiment_runs`, `experiment_artifacts` | Specs, runs (hash, seeds, metrics, verified metrics, environment), file references |
| `evaluation_results` | Reserved for per-check evaluation records (evaluations are currently stored on tasks) |
| `memory_items` | Four memory kinds, embedding, content hash, version chain, quality, expiry |
| `routing_policies`, `routing_feedback` | Versioned bandit state; verified rewards with features |
| `benchmark_suites`, `benchmark_runs` | Suite definition; metrics and per-task records per configuration and seed |
| `approval_requests`, `generated_artifacts`, `audit_log` | Human approvals, deliverables, security decisions |

A finished workflow can be reconstructed from `workflows`, `workflow_states`, `tasks`,
`agent_executions`, `agent_messages` and `workflow_events`. Large outputs (predictions, logs,
code, reports) are files under `AEGIS_DATA_DIR/artifacts`; tables store paths, sizes and hashes.
