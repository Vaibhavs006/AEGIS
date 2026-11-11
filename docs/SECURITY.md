# Security and reliability

## Threat model

AEGIS writes and runs code, reads external documents and user datasets, and lets agents
create other agents. The main risks are: generated code harming the host or leaking data;
untrusted text steering an agent; agents escalating their own permissions; unbounded loops
and spend; fabricated evidence reaching a report.

## Sandboxed execution

Generated experiment code runs only through `app/execution/docker_sandbox.py`:

| Control | Setting |
|---|---|
| Network | `--network none` (not configurable) |
| Filesystem | `--read-only` root, `/tmp` tmpfs with `noexec` |
| Mounts | code and dataset read-only; one writable output directory per run |
| Identity | `--user 65534:65534`, `--cap-drop ALL`, `--security-opt no-new-privileges` |
| Resources | CPU, memory (swap disabled), PID limit, wall-clock timeout with `docker kill` |
| Environment | no host variables are passed; the Docker CLI itself receives only `PATH`, `HOME`, `DOCKER_*` |
| Dependencies | fixed by `experiment-sandbox/requirements.txt`; nothing can be installed at run time |
| Interpreter | `python -I` (isolated mode) |

`tests/test_sandbox_and_benchmark.py` verifies network, write and credential isolation and
the time and memory limits against a real container.

If Docker or the image is unavailable the run fails with `SandboxUnavailable`. The mock
executor exists for tests; it never executes code and marks every result `simulated`, which
the UI and the report display. There is no host-execution fallback.

Note that the *script template* is rendered from a validated `ExperimentSpec`; column names
from uploaded datasets are restricted to a safe character set, and the spec is embedded as a
JSON string literal, not interpolated into code.

### Compose deployment trade-off

In `docker-compose.yml` the backend and worker reach the host Docker daemon through a mounted
socket in order to start sandbox containers. Access to the Docker socket is equivalent to root
on the host. This is acceptable for a single-user workstation deployment and **not** for a
shared or internet-facing one; there, run the worker on a dedicated VM or replace the adapter
with a remote sandbox service (`Executor` is the interface to implement).

## Tools and permissions

Every side effect goes through `ToolRegistry.call` (`app/security/tools.py`):

1. the tool must be in the agent definition's `allowed_tools`;
2. arguments are validated against the tool's Pydantic model;
3. tools marked `requires_approval` create an `approval_requests` row and block the task
   until a person decides through `POST /api/v1/approvals/{id}/decision`;
4. the decision (allowed or denied) is written to `audit_log`.

Agents hold no reference to tool handlers and cannot modify definitions. Spawned agents cannot
spawn or grant tools (see AGENT_DESIGN.md). The only external tool, `web_search`, is registered
but has no provider configured and always requires approval.

## Untrusted content

Retrieved documents, dataset contents and tool output are data. `app/security/sanitize.py`
flags instruction-like phrases (recorded in the audit log and on the evidence row) and wraps
content in delimiters it cannot close. Independent of any model behaviour:

* a research summary citing a source that was not retrieved is rejected;
* hypotheses may cite only stored sources;
* experiment designs must exclude every feature flagged as leaking;
* reports are generated from database rows, not from model text.

## Bounded autonomy

Limits are ceilings in settings (`AEGIS_LIMIT_*`). A run request can lower them, never raise
them: agents per workflow, delegation depth, retries per task, tasks per workflow, refinement
rounds, parallel tasks, wall-clock runtime, tokens, sandbox runs. The dispatch loop also has
an iteration cap.

## Secrets

Configuration comes from environment variables; `.env` is git-ignored and `.env.example`
contains no secrets. `GET /api/v1/system` reports only whether a key is configured. The
Anthropic provider is constructed only when `AEGIS_LLM_PROVIDER=anthropic` and refuses to
start without a key.

## API

Input validation by Pydantic, uniform `{error, detail}` responses, a per-client rate limit,
artifact downloads restricted to the artifact directory, upload size and shape limits, and
CORS limited to configured origins. **There is no authentication or multi-tenancy**: deploy
behind a trusted network boundary.

## Reliability

* Task retries are bounded and a failed attempt's agent is excluded when another capable
  agent exists.
* Failures of optional tasks (optimisation, memory curation, candidate experiments) do not
  stop a workflow; the report states what is missing.
* Dependants of a failed task are blocked with the reason, then cancelled at finalisation.
* Pause and cancel take effect at checkpoints between task batches.
* `app/evaluation/anomaly.py` applies rules (timeouts, repeated failures, latency outliers)
  and an Isolation Forest once 50 historical executions exist.

## Known gaps

No authentication; in-memory rate limiting (per process); the Docker socket mount in Compose;
a running sandbox container is not interrupted by cancel (it is bounded by its timeout); no
per-agent enforcement of `budget.max_sandbox_runs` beyond the workflow-level budget.
