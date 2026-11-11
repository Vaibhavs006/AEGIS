# Agent design

## One runtime, data-driven definitions

An agent is an `AgentDefinition` row (`app/agents/definitions.py` seeds them):

| Field | Meaning |
|---|---|
| `role`, `objective`, `system_prompt` | Who the agent is |
| `capabilities` | Task categories it may perform |
| `allowed_tools` | Tools it may call (checked on every call) |
| `grantable_tools`, `can_spawn` | What it may give to agents it creates (Commander only) |
| `model_tier` | planning / research / specialist / evaluation / review, resolved to a model by settings |
| `parameters` | Behavioural knobs read by skills (`leakage_depth`, `bootstrap_samples`, `max_trials`, ...) |
| `budget`, `evaluation_criterion` | Resource ceiling and how the agent is judged |

`app/agents/runtime.py` executes every agent the same way: look up the skill for the task
category, run it with a `SkillContext` (metered model calls, permissioned tool calls, access
to earlier task results), then validate the output against the task's contract.

## Roles

| Agent | Tasks | Tools | Notes |
|---|---|---|---|
| Commander | charter | memory_search | Root of the hierarchy; forms the team, expands and refines the graph, never does specialist work |
| Strategic Planner | planning | none | Emits a `PlanOutput`; rejected unless it is a valid DAG |
| Research Analyst | research, reporting | kb_search, memory_search, artifact_write | Summary is rejected if it cites a source that was not retrieved |
| Hypothesis Scientist | hypothesis, experiment_design | memory_search | Hypotheses need variables, comparison, confounders and a validation strategy |
| Experiment Engineer | dataset_prep, experiment, replication, optimization | sandbox_run, hyperparameter_search | Short search only (`max_trials: 3`) |
| Evaluation Scientist | evaluation, data_quality | verify_metrics, leakage_audit, memory_search | Quick leakage audit, 500 bootstrap resamples |
| Adversarial Reviewer | adversarial_review | verify_metrics, leakage_audit, sandbox_run | Twelve independent checks; own bootstrap seed |
| Memory Curator | memory_curation | memory_write, memory_search | Stores outcomes, best parameters, technique results, leaks |

### Dynamic specialists

The Commander may create specialists from a catalogue (`SPECIALIST_TEMPLATES`):
Optimization, Dataset Quality, Statistical Analysis, Literature Review, Visualization.
Creation is bounded by `app/agents/registry.py::spawn_specialist`:

* only an agent with `can_spawn` may create agents, and spawned agents never can;
* tools and capabilities must be a subset of the template and of the creator's `grantable_tools`;
* parameters must be known to the template; budgets may not exceed the template ceiling;
* `max_agents` and `max_delegation_depth` are enforced; every decision is written to the audit log.

Specialists are created after planning (when the plan justifies them) and at run time (the
Statistical Analysis Specialist is created when a review demands replication).

## Contracts

All inputs and outputs are Pydantic models in `app/schemas/contracts.py` with
`extra="forbid"`: `ProjectCharter`, `PlanOutput`, `ResearchSummary`, `HypothesisSet`,
`ExperimentPlan`, `ExperimentResult`, `DatasetReport`, `LeakageReport`, `EvaluationReport`,
`ReviewReport`, `MemoryCurationReport`, `ReportOutput`. A task stores exactly what its
contract allows.

## Communication

Agents do not converse freely. Coordination uses:

* **typed messages** (`agent_messages`): `task_assignment`, `result_handoff`,
  `failure_notification`, `review_finding`, `agent_spawned`, `directive`;
* **shared workflow state**: task rows with owner, dependencies, status, retries, result and
  evaluation; later tasks read earlier results through `SkillContext.result()`;
* **the event log** (`workflow_events`), mirrored to the UI over SSE.

## What the model does and does not decide

| Decided by the provider (mock rules or an LLM) | Decided by deterministic code |
|---|---|
| Charter, task graph, team proposal | Graph validation, limits, spawn permission |
| Research synthesis, hypotheses, experiment plan | Citation check against retrieved sources, exclusion of leaking features |
| Narrative paragraphs | Metrics, intervals, claims, verdicts, review findings, routing rewards |

With the Anthropic provider, retrieved documents and other untrusted content are passed inside
`<untrusted_data>` delimiters with an instruction not to follow anything inside them; the
structural checks above apply regardless of what the model returns.

## Adversarial review

The reviewer does not read the evaluator's conclusions as evidence. It recomputes:

1. reported metrics from stored predictions;
2. that compared models used identical test rows;
3. a deep leakage audit of its own, compared with the features the experiments used;
4. implausibly high scores;
5. the selection rule (validation data, and the stated winner);
6. every claim's interval, with a different bootstrap seed, or the replication statistics;
7. whether positive claims rest on a single partition;
8. multiple comparisons;
9. omitted or undisclosed failed experiments;
10. the generalisation gap;
11. required disclosures (synthetic data, simulated runs);
12. a forced re-execution of the selected run.

A blocking finding makes the verdict `revise`. Two actions are automated: `replicate`
(repeat the baseline, the selected model and supported candidates over new partitions, then
compare with a corrected resampled t-test) and `exclude_features` (redesign and rerun the
experiments). Refinement is limited by `max_refinement_rounds`; findings that remain are
printed in the report as unresolved.
