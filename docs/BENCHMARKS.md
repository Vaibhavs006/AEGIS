# Benchmarks

The benchmark asks one question per component: *does it do its job on tasks with planted
ground truth, and at what cost?* It is not evidence about open-ended research ability.
The full generated report, with every table and per-task definition, is
[`benchmark-suite/reports/LATEST.md`](../benchmark-suite/reports/LATEST.md); the raw per-task
records are in the `.json` file next to it.

## Suite

37 tasks in `benchmark-suite/tasks/*.json`, each a small research workflow executed by the
normal orchestrator, agents, router, memory and reviewer.

| Category | Tasks | What is planted | Grader checks |
|---|---|---|---|
| planning | 4 | Budgets that change the required plan; malformed graphs | Plan coverage and ordering; validator rejects cycles, dangling and duplicate tasks |
| research_retrieval | 4 | Objectives with a hand-judged set of relevant sources | Recall of expected sources; no source cited that was not retrieved |
| task_delegation | 4 | Tasks with more than one capable agent | Routed agent's measured reward within 0.02 of the best agent's (measured by forcing each agent) |
| experiment_design | 4 | Linear and non-monotonic target leaks; tight budgets | Shared split, one candidate per hypothesis, leaking columns excluded |
| code_execution | 4 | Real generated scripts, run in Docker | Clean exit, metrics reproduced from predictions, exact reproduction on re-execution |
| result_evaluation | 4 | A truly better model; tampered metrics; leaks | Supported claim; tampered numbers never reach a report; final experiments leak-free |
| failure_recovery | 5 | Sandbox failures and timeouts, invalid model output, a broken agent, a permanently failing optional task | Workflow still meets its goal |
| evidence_verification | 5 | Unsupported claim, omitted experiments, selection on test data, fabricated citation, and a sound report as control | Review flags the planted flaw; sound work is accepted |
| repeated_tasks | 3 | The same task twice in one database | Change from the first to the second attempt |

Adding a task is adding a JSON object; expectations are declarative (`app/benchmarks/graders.py`).

## Configurations

| | Routing | Dynamic agents | Memory | Review | Adaptive allocation |
|---|---|---|---|---|---|
| A · Single agent | static | no | no | no | no |
| B · Fixed multi-agent | static | no | no | yes | no |
| C · Dynamic multi-agent | heuristic | yes | no | yes | no |
| D · Adaptive AEGIS | LinUCB | yes | yes | yes | yes |

Five ablations remove one component from D: memory, review, dynamic agents, learned routing
(heuristic instead), adaptive allocation (first-come instead).

## Protocol

* Each (configuration, seed) pair runs the whole suite in its own process and a fresh
  database, in a fixed task order. Routing feedback and memory accumulate only within a pair.
* All configurations get identical tasks, datasets, seeds and sandbox-run budgets. Each task
  has its own dataset seed, so memory can only carry knowledge between tasks through what it
  actually stored.
* LinUCB configurations first run a routing warm-up: 16 workflows on separate training tasks
  with round-robin exploration; memory is cleared afterwards. Warm-up cost is recorded per
  run and excluded from the tables.
* Delegation ground truth is measured, not asserted: for each delegation task every capable
  agent is forced in turn and its reward recorded.
* Code-execution tasks use the Docker sandbox. All other tasks use the mock executor, whose
  metrics are simulated. If Docker is unavailable the code-execution tasks are skipped and
  listed, never estimated.
* Cells are means over seeds with a 95% t-interval; paired differences use the same seeds.

## Results (batch `20261111-090457-09bd0c`, 3 seeds, mock provider, Docker available)

| Metric | A | B | C | D |
|---|---|---|---|---|
| Task completion | 0.973 | 0.973 | 1.000 | 1.000 |
| Output correctness | 0.881 | 0.962 | 0.998 | 0.998 |
| Evidence quality (retrieval recall) | 0.938 | 0.938 | 0.938 | 0.938 |
| Reproducibility (real sandbox) | 1.000 | 1.000 | 1.000 | 1.000 |
| Code execution success (real sandbox) | 1.000 | 1.000 | 1.000 | 1.000 |
| Failure recovery | 0.800 | 0.800 | 1.000 | 1.000 |
| Routing effectiveness | 0.417 | 0.417 | 1.000 | 0.917 |
| Coordination overhead (messages per task) | 2.08 | 2.11 | 2.23 | 2.29 |
| LLM calls per benchmark task | 5.16 | 6.00 | 6.87 | 7.43 |
| Sandbox runs per benchmark task | 3.28 | 4.72 | 4.69 | 6.94 |
| Repeated-task improvement | 0.000 | 0.000 | 0.000 | 0.011 |

| Ablation of D | Correctness | Failure recovery | Routing | Sandbox runs |
|---|---|---|---|---|
| D (full) | 0.998 | 1.000 | 0.917 | 6.94 |
| without memory | 0.998 | 1.000 | 0.917 | 4.44 |
| without review | 0.939 | 1.000 | 0.917 | 3.28 |
| without dynamic agents | 0.962 | 0.800 | 0.417 | 7.12 |
| without learned routing | 0.998 | 1.000 | 1.000 | 6.97 |
| without adaptive allocation | 0.998 | 1.000 | 0.917 | 6.94 |

### What the results show

* **Adversarial review earns its cost.** Removing it lowers correctness from 0.998 to 0.939;
  the loss is entirely in evidence verification (0.57 instead of 1.00): unsupported claims,
  omitted experiments and selection on test data go unnoticed. It costs about twice the
  sandbox runs.
* **Dynamic specialists matter.** Without them a non-monotonic leak is missed at design time
  (the quick audit cannot see it) and a broken agent cannot be replaced, so recovery drops
  from 1.0 to 0.8.
* **A single agent is cheapest and least correct** (0.881): it misses the hidden leak and has
  no independent check on its own evaluation.

### What the results do not show

* **Learned routing did not beat heuristic routing.** LinUCB matched the heuristic on three
  of four delegation tasks and chose a worse agent for the optimisation task on one seed
  (0.917 against 1.000; the interval spans zero). With four delegation tasks and agents whose
  rewards are often near-tied, this benchmark cannot show a benefit, and currently shows none.
* **Adaptive allocation had no measurable effect.** At these budgets the integer program and
  first-come allocation grant the same units.
* **Memory showed no benefit on the headline metrics** and raised sandbox use from 4.4 to 6.9
  runs per task. Repeated-task improvement is 0.011 with an interval spanning zero. Inspection
  of the per-task records shows why the metric is flat: memory already changes the *first*
  attempt, because technique outcomes stored by earlier tasks reorder which hypotheses get
  tested. On the tight-budget task the selected model's validation score was 0.66 to 0.71 with
  memory against 0.33 to 0.42 without, on simulated metrics. That is a cross-task effect the
  suite does not yet score, so it is reported here as an observation, not a result.
* **Planning, retrieval, reproducibility and execution success are identical across
  configurations.** Those tasks check components that do not differ between configurations.

## Limitations

* The commit hash recorded in this batch (`78547b7`) comes from an unrelated enclosing
  repository: the batch ran before this project had its own. It does not identify AEGIS code.

* With the mock provider every reasoning step is rule-based. The benchmark measures the
  coordination machinery, not language-model reasoning. Running it with
  `AEGIS_BENCHMARK_PROVIDER=anthropic` is supported by the harness but has not been done.
* Outside code execution, experiment metrics are simulated by the mock executor.
* Ground truth is planted by construction, and several differences follow directly from what
  a configuration contains (a configuration without a reviewer cannot pass a test of the
  reviewer). The numbers confirm that components work and quantify their cost; they are not
  a discovery about multi-agent systems.
* The pipeline is deterministic given a seed, so many intervals have zero width. That reflects
  determinism, not certainty; three seeds is too few for inference and no significance is claimed.
* Latency was measured while other jobs ran on the same machine and is indicative only.
* Routing accuracy rests on four tasks; one decision moves it by 0.083 per seed.

## Reproduction

```
make sandbox
make benchmark                       # all configurations, seeds 0 1 2, about 30 minutes
cd backend && python -m app.benchmarks.cli --seeds 0 --configurations single_agent adaptive_aegis
cd backend && python -m app.benchmarks.cli --categories failure_recovery evidence_verification
```

Results are written to `benchmark-suite/reports/` and to the application database, where the
Benchmark centre displays them.
