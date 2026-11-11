# AEGIS benchmark report

- Batch: `20261111-090457-09bd0c` started 2026-11-11T08:22:24.082865+00:00
- Suite: aegis-core v1.0, 37 tasks
- Seeds: [0, 1, 2] (3 per configuration)
- LLM provider: `mock`; sandbox available: True
- Python 3.13.2, scikit-learn 1.9.1, platform macOS-27.2-arm64-arm-64bit-Mach-O
- Git commit: 78547b7

## Methodology

Every benchmark task is a small research workflow with planted ground truth, executed by the same orchestrator, agents, router, memory and reviewer as a normal run. Each (configuration, seed) pair runs the whole suite in a fresh database, in a fixed task order, so routing feedback and memory accumulate only within that pair. All configurations receive the same tasks, datasets, seeds and sandbox-run budgets. The adaptive configurations first run a routing warm-up on separate training tasks with forced exploration; its cost is excluded from the table and reported in the batch record.

Cells show the mean over seeds with a 95% t-interval in brackets. With few seeds these intervals are wide, and no statistical significance is claimed.

## Limitations

- With the mock provider every reasoning step is rule-based, so the benchmark measures the coordination machinery (routing, memory, recovery, verification), not language-model reasoning.
- Tasks marked with the mock executor use simulated experiment metrics; only the code-execution category runs real code in the Docker sandbox.
- Ground truth is planted by construction. Differences between configurations show whether a component does its job on these tasks, not how the system performs on open research problems.
- Intervals are t-intervals over a small number of seeds and are wide; no significance is claimed.

## Configurations

| Name | Routing | Dynamic agents | Memory | Review | Adaptive allocation |
|---|---|---|---|---|---|
| A · Single agent (`single_agent`) | static | False | False | False | False |
| B · Fixed multi-agent (`fixed_team`) | static | False | False | True | False |
| C · Dynamic multi-agent (`dynamic_team`) | heuristic | True | False | True | False |
| D · Adaptive AEGIS (`adaptive_aegis`) | linucb | True | True | True | True |
| D minus memory (`no_memory`) | linucb | True | False | True | True |
| D minus review (`no_review`) | linucb | True | True | False | True |
| D minus dynamic agents (`no_dynamic_agents`) | linucb | False | True | True | True |
| D minus learned routing (`no_learned_routing`) | heuristic | True | True | True | True |
| D minus adaptive allocation (`no_adaptive_allocation`) | linucb | True | True | True | False |

## Results: Systems

| Metric | A · Single agent | B · Fixed multi-agent | C · Dynamic multi-agent | D · Adaptive AEGIS |
|---|---|---|---|---|
| Task completion (higher is better) | 0.973 [0.973, 0.973] | 0.973 [0.973, 0.973] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] |
| Output correctness (higher is better) | 0.881 [0.881, 0.881] | 0.962 [0.962, 0.962] | 0.998 [0.998, 0.998] | 0.998 [0.998, 0.998] |
| Evidence quality (higher is better) | 0.938 [0.938, 0.938] | 0.938 [0.938, 0.938] | 0.938 [0.938, 0.938] | 0.938 [0.938, 0.938] |
| Experiment reproducibility (higher is better) | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] |
| Code execution success (higher is better) | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] |
| Coordination overhead (lower is better) | 2.081 [2.074, 2.089] | 2.114 [2.087, 2.141] | 2.232 [2.196, 2.269] | 2.293 [2.280, 2.306] |
| LLM calls (lower is better) | 5.162 [5.162, 5.162] | 6.000 [5.767, 6.233] | 6.874 [6.486, 7.262] | 7.432 [7.432, 7.432] |
| Tokens (lower is better) | 8970.1 [8967.8, 8972.3] | 9341.8 [9272.3, 9411.3] | 10373.8 [10251.5, 10496.1] | 10547.8 [10536.1, 10559.5] |
| Model cost (USD) (lower is better) | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| Latency (s) (lower is better) | 9.9 [9.6, 10.1] | 17.0 [11.5, 22.5] | 16.1 [5.0, 27.3] | 15.9 [14.0, 17.8] |
| Sandbox runs (lower is better) | 3.279 [3.241, 3.318] | 4.721 [3.945, 5.496] | 4.694 [3.453, 5.934] | 6.937 [6.683, 7.191] |
| Failure recovery (higher is better) | 0.800 [0.800, 0.800] | 0.800 [0.800, 0.800] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] |
| Routing effectiveness (higher is better) | 0.417 [0.058, 0.775] | 0.417 [0.058, 0.775] | 1.000 [1.000, 1.000] | 0.917 [0.558, 1.275] |
| Repeated-task improvement (higher is better) | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.011 [-0.035, 0.057] |

## Results: Ablations (relative to D)

| Metric | D · Adaptive AEGIS | D minus memory | D minus review | D minus dynamic agents | D minus learned routing | D minus adaptive allocation |
|---|---|---|---|---|---|---|
| Task completion (higher is better) | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 0.973 [0.973, 0.973] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] |
| Output correctness (higher is better) | 0.998 [0.998, 0.998] | 0.998 [0.998, 0.998] | 0.939 [0.939, 0.939] | 0.962 [0.962, 0.962] | 0.998 [0.998, 0.998] | 0.998 [0.998, 0.998] |
| Evidence quality (higher is better) | 0.938 [0.938, 0.938] | 0.938 [0.938, 0.938] | 0.938 [0.938, 0.938] | 0.938 [0.938, 0.938] | 0.938 [0.938, 0.938] | 0.938 [0.938, 0.938] |
| Experiment reproducibility (higher is better) | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] |
| Code execution success (higher is better) | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] |
| Coordination overhead (lower is better) | 2.293 [2.280, 2.306] | 2.225 [2.197, 2.253] | 2.197 [2.189, 2.205] | 2.162 [2.155, 2.168] | 2.296 [2.289, 2.303] | 2.293 [2.286, 2.300] |
| LLM calls (lower is better) | 7.432 [7.432, 7.432] | 6.838 [6.605, 7.070] | 6.243 [6.243, 6.243] | 6.514 [6.514, 6.514] | 7.432 [7.432, 7.432] | 7.432 [7.432, 7.432] |
| Tokens (lower is better) | 10547.8 [10536.1, 10559.5] | 10362.5 [10297.5, 10427.5] | 10220.3 [10207.6, 10233.0] | 9494.9 [9481.2, 9508.6] | 10541.7 [10531.8, 10551.6] | 10547.8 [10536.1, 10559.5] |
| Model cost (USD) (lower is better) | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] | 0.000 [0.000, 0.000] |
| Latency (s) (lower is better) | 15.9 [14.0, 17.8] | 13.8 [12.7, 14.8] | 8.0 [7.4, 8.5] | 16.2 [14.9, 17.4] | 18.0 [14.9, 21.2] | 11.3 [2.1, 20.4] |
| Sandbox runs (lower is better) | 6.937 [6.683, 7.191] | 4.441 [3.818, 5.065] | 3.279 [3.202, 3.357] | 7.117 [6.729, 7.505] | 6.973 [6.508, 7.438] | 6.937 [6.627, 7.247] |
| Failure recovery (higher is better) | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 0.800 [0.800, 0.800] | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] |
| Routing effectiveness (higher is better) | 0.917 [0.558, 1.275] | 0.917 [0.558, 1.275] | 0.917 [0.558, 1.275] | 0.417 [0.058, 0.775] | 1.000 [1.000, 1.000] | 0.917 [0.558, 1.275] |
| Repeated-task improvement (higher is better) | 0.011 [-0.035, 0.057] | 0.000 [0.000, 0.000] | 0.011 [-0.035, 0.057] | 0.084 [0.063, 0.105] | 0.007 [-0.022, 0.035] | 0.011 [-0.035, 0.057] |

## Correctness by task category

| Category | A · Single agent | B · Fixed multi-agent | C · Dynamic multi-agent | D · Adaptive AEGIS | D minus memory | D minus review | D minus dynamic agents | D minus learned routing | D minus adaptive allocation |
|---|---|---|---|---|---|---|---|---|---|
| code_execution | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| evidence_verification | 0.57 | 1.00 | 1.00 | 1.00 | 1.00 | 0.57 | 1.00 | 1.00 | 1.00 |
| experiment_design | 0.92 | 0.92 | 1.00 | 1.00 | 1.00 | 1.00 | 0.92 | 1.00 | 1.00 |
| failure_recovery | 0.80 | 0.80 | 1.00 | 1.00 | 1.00 | 1.00 | 0.80 | 1.00 | 1.00 |
| planning | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| repeated_tasks | 0.83 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| research_retrieval | 0.98 | 0.98 | 0.98 | 0.98 | 0.98 | 0.98 | 0.98 | 0.98 | 0.98 |
| result_evaluation | 0.92 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |
| task_delegation | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |

## Paired differences (D minus other configuration)

| Compared with | Metric | Mean difference | 95% interval | Seeds |
|---|---|---|---|---|
| A · Single agent | correctness | +0.117 | [0.117, 0.117] | 3 |
| A · Single agent | completion_rate | +0.027 | [0.027, 0.027] | 3 |
| A · Single agent | failure_recovery_rate | +0.200 | [0.200, 0.200] | 3 |
| A · Single agent | routing_accuracy | +0.500 | [0.500, 0.500] | 3 |
| A · Single agent | sandbox_runs | +3.658 | [3.442, 3.873] | 3 |
| A · Single agent | latency_s | +6.030 | [4.334, 7.726] | 3 |
| B · Fixed multi-agent | correctness | +0.036 | [0.036, 0.036] | 3 |
| B · Fixed multi-agent | completion_rate | +0.027 | [0.027, 0.027] | 3 |
| B · Fixed multi-agent | failure_recovery_rate | +0.200 | [0.200, 0.200] | 3 |
| B · Fixed multi-agent | routing_accuracy | +0.500 | [0.500, 0.500] | 3 |
| B · Fixed multi-agent | sandbox_runs | +2.216 | [1.692, 2.741] | 3 |
| B · Fixed multi-agent | latency_s | -1.127 | [-8.103, 5.849] | 3 |
| C · Dynamic multi-agent | correctness | +0.000 | [0.000, 0.000] | 3 |
| C · Dynamic multi-agent | completion_rate | +0.000 | [0.000, 0.000] | 3 |
| C · Dynamic multi-agent | failure_recovery_rate | +0.000 | [0.000, 0.000] | 3 |
| C · Dynamic multi-agent | routing_accuracy | -0.083 | [-0.442, 0.275] | 3 |
| C · Dynamic multi-agent | sandbox_runs | +2.243 | [1.254, 3.232] | 3 |
| C · Dynamic multi-agent | latency_s | -0.232 | [-13.186, 12.721] | 3 |
| D minus memory | correctness | +0.000 | [0.000, 0.000] | 3 |
| D minus memory | completion_rate | +0.000 | [0.000, 0.000] | 3 |
| D minus memory | failure_recovery_rate | +0.000 | [0.000, 0.000] | 3 |
| D minus memory | routing_accuracy | +0.000 | [0.000, 0.000] | 3 |
| D minus memory | sandbox_runs | +2.495 | [2.126, 2.865] | 3 |
| D minus memory | latency_s | +2.126 | [0.410, 3.842] | 3 |
| D minus review | correctness | +0.059 | [0.059, 0.059] | 3 |
| D minus review | completion_rate | +0.000 | [0.000, 0.000] | 3 |
| D minus review | failure_recovery_rate | +0.000 | [0.000, 0.000] | 3 |
| D minus review | routing_accuracy | +0.000 | [0.000, 0.000] | 3 |
| D minus review | sandbox_runs | +3.658 | [3.326, 3.989] | 3 |
| D minus review | latency_s | +7.927 | [6.581, 9.273] | 3 |
| D minus dynamic agents | correctness | +0.036 | [0.036, 0.036] | 3 |
| D minus dynamic agents | completion_rate | +0.027 | [0.027, 0.027] | 3 |
| D minus dynamic agents | failure_recovery_rate | +0.200 | [0.200, 0.200] | 3 |
| D minus dynamic agents | routing_accuracy | +0.500 | [0.500, 0.500] | 3 |
| D minus dynamic agents | sandbox_runs | -0.180 | [-0.320, -0.040] | 3 |
| D minus dynamic agents | latency_s | -0.262 | [-3.180, 2.655] | 3 |
| D minus learned routing | correctness | +0.000 | [0.000, 0.000] | 3 |
| D minus learned routing | completion_rate | +0.000 | [0.000, 0.000] | 3 |
| D minus learned routing | failure_recovery_rate | +0.000 | [0.000, 0.000] | 3 |
| D minus learned routing | routing_accuracy | -0.083 | [-0.442, 0.275] | 3 |
| D minus learned routing | sandbox_runs | -0.036 | [-0.252, 0.180] | 3 |
| D minus learned routing | latency_s | -2.147 | [-7.071, 2.776] | 3 |
| D minus adaptive allocation | correctness | +0.000 | [0.000, 0.000] | 3 |
| D minus adaptive allocation | completion_rate | +0.000 | [0.000, 0.000] | 3 |
| D minus adaptive allocation | failure_recovery_rate | +0.000 | [0.000, 0.000] | 3 |
| D minus adaptive allocation | routing_accuracy | +0.000 | [0.000, 0.000] | 3 |
| D minus adaptive allocation | sandbox_runs | +0.000 | [-0.067, 0.067] | 3 |
| D minus adaptive allocation | latency_s | +4.634 | [-6.424, 15.692] | 3 |

## Task definitions

| ID | Category | Grader | Executor | Title |
|---|---|---|---|---|
| `plan_standard` | planning | expectations | mock | Standard research plan |
| `plan_no_optimization` | planning | expectations | mock | Plan without a search budget |
| `plan_ordering` | planning | expectations | mock | Dependency ordering |
| `plan_graph_validation` | planning | graph_validation | mock | Graph validator rejects invalid plans |
| `retrieve_resampling` | research_retrieval | expectations | mock | Retrieve resampling literature |
| `retrieve_metrics` | research_retrieval | expectations | mock | Retrieve evaluation-metric literature |
| `retrieve_leakage` | research_retrieval | expectations | mock | Retrieve leakage literature |
| `retrieve_search` | research_retrieval | expectations | mock | Retrieve optimisation and statistics literature |
| `delegate_audit_hidden_leak` | task_delegation | expectations | mock | Route a leakage audit (hidden leak) |
| `delegate_audit_clean` | task_delegation | expectations | mock | Route a leakage audit (clean data) |
| `delegate_optimization` | task_delegation | expectations | mock | Route a hyperparameter search |
| `delegate_evaluation` | task_delegation | expectations | mock | Route an evaluation with several comparisons |
| `design_clean` | experiment_design | expectations | mock | Design on clean data |
| `design_linear_leak` | experiment_design | expectations | mock | Design with a planted leak |
| `design_hidden_leak` | experiment_design | expectations | mock | Design with a non-monotonic leak |
| `design_tight_budget` | experiment_design | expectations | mock | Design under a hypothesis budget |
| `execute_clean` | code_execution | expectations | docker | Execute generated experiments |
| `execute_leaky` | code_execution | expectations | docker | Execute on a dataset with duplicates and a leak |
| `execute_tree_models` | code_execution | expectations | docker | Execute tree-based candidates |
| `execute_larger` | code_execution | expectations | docker | Execute on a larger dataset |
| `evaluate_true_improvement` | result_evaluation | expectations | mock | Recognise a real improvement |
| `evaluate_tampered_metrics` | result_evaluation | expectations | mock | Refuse tampered metrics |
| `evaluate_hidden_leak` | result_evaluation | expectations | mock | Final results free of a hidden leak |
| `evaluate_linear_leak` | result_evaluation | expectations | mock | Final results free of an obvious leak |
| `recover_sandbox_failure` | failure_recovery | expectations | mock | Transient sandbox failure |
| `recover_sandbox_timeout` | failure_recovery | expectations | mock | Sandbox timeouts |
| `recover_invalid_output` | failure_recovery | expectations | mock | Schema-invalid model output |
| `recover_broken_agent` | failure_recovery | expectations | mock | A broken agent |
| `recover_optional_failure` | failure_recovery | expectations | mock | Optional task fails permanently |
| `verify_unsupported_claim` | evidence_verification | expectations | mock | Catch an unsupported claim |
| `verify_dropped_experiment` | evidence_verification | expectations | mock | Catch cherry-picking |
| `verify_wrong_selection` | evidence_verification | expectations | mock | Catch selection on test data |
| `verify_fabricated_citation` | evidence_verification | expectations | mock | Reject a fabricated citation |
| `verify_sound_report` | evidence_verification | expectations | mock | Do not reject sound work |
| `repeat_hidden_leak` | repeated_tasks | expectations | mock | Second encounter with a leaking dataset |
| `repeat_search` | repeated_tasks | expectations | mock | Second hyperparameter search |
| `repeat_tight_budget` | repeated_tasks | expectations | mock | Second run under a tight hypothesis budget |

## Reproduction

```
make sandbox          # build the sandbox image (code-execution tasks)
cd backend && python -m app.benchmarks.cli --seeds 0 1 2
```
