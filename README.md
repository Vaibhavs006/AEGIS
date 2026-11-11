# AEGIS

Autonomous multi-agent research system for machine-learning experimentation. Give it an
objective; it writes a charter, plans a task graph, staffs specialist agents, retrieves
evidence, forms hypotheses, runs experiments in a Docker sandbox, evaluates them, has an
adversarial reviewer re-derive the evidence, refines where the review demands it, stores what
it learned and writes a reproducible report.

It runs fully without an API key: the default provider is a deterministic rule-based mock.
Results obtained that way say nothing about language-model reasoning; see docs/BENCHMARKS.md.

## Quick start (host)

Requires Python 3.12+, Node 20+, Docker.

```
make setup        # virtualenv + npm ci
make sandbox      # build the experiment sandbox image
make backend      # API on :8000 (SQLite, inline execution)
make frontend     # UI on :5173   (second terminal)
make demo         # run the demonstration scenario (third terminal, about 4 minutes)
```

## Full stack in Docker

```
cp .env.example .env
make up           # PostgreSQL+pgvector, Redis, API, Celery worker, UI on http://localhost:8080
python3 scripts/demo.py --api http://localhost:8080
```

## Configuration

All settings are `AEGIS_*` environment variables, documented in `.env.example`. To use real
models set `AEGIS_LLM_PROVIDER=anthropic` and `AEGIS_ANTHROPIC_API_KEY` (this integration is
implemented but has not been exercised against the live API).

## Tests and checks

```
make test             # backend (66 tests) + frontend (11 tests)
make test-postgres    # backend suite on PostgreSQL + pgvector (after `make infra`)
make lint
make benchmark        # 37 tasks x 9 configurations x 3 seeds
```

## Layout

`backend/app` (api, agents, orchestration, coordination, routing, memory, experiments,
evaluation, benchmarks, execution, providers, security, database, schemas, services, research),
`backend/tests`, `backend/migrations`, `frontend/`, `experiment-sandbox/`, `benchmark-suite/`,
`docs/`, `scripts/`.

## Documentation

[Architecture](docs/ARCHITECTURE.md) · [Agents](docs/AGENT_DESIGN.md) · [API](docs/API.md) ·
[Database](docs/DATABASE.md) · [Security](docs/SECURITY.md) · [Benchmarks](docs/BENCHMARKS.md) ·
[Evaluation methodology](docs/EVALUATION_METHODOLOGY.md) · [Research roadmap](docs/RESEARCH_ROADMAP.md)

## Known limitations

No authentication. Anthropic provider untested live. Sentence-transformer embeddings optional
and untested. The Compose deployment mounts the Docker socket. Benchmarks must be run from a
source checkout. See docs/SECURITY.md and docs/BENCHMARKS.md for the full lists.
