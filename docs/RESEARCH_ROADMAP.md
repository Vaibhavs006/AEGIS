# Research roadmap

No novelty or state-of-the-art claim is made for AEGIS. The components (LinUCB, TPE, corrected
resampled t-tests, reviewer agents, vector memory) are established techniques; no literature
review of multi-agent research systems has been carried out for this project. What AEGIS
offers is an instrumented system in which the questions below can be tested, with ablation
switches and a harness already in place.

## Status of the evidence

| Question | Current evidence (BENCHMARKS.md) | Verdict |
|---|---|---|
| Q1 Dynamic vs static teams | Dynamic 0.998 vs fixed 0.962 correctness; recovery 1.0 vs 0.8 | Supported on planted tasks, by construction of the tasks |
| Q2 Bandit routing vs heuristic | LinUCB 0.917 vs heuristic 1.000 routing accuracy, interval spans zero | Not supported |
| Q3 Memory and repeated tasks | Repeat improvement 0.011, interval spans zero; more sandbox runs | Not supported by the metric; an unscored cross-task effect was observed |
| Q4 Adversarial verification | Evidence-verification score 1.00 with review, 0.57 without | Supported on planted flaws |
| Q5 Coordination overhead | 2.08 to 2.29 messages per task across configurations | Measured, not yet studied as a function of scale |

All of it was obtained with the rule-based mock provider.

## Q1. Does dynamic agent formation outperform static teams on complex research tasks?

*Hypothesis.* Creating specialists on demand improves correctness on tasks whose difficulty is
not known at planning time, at a bounded cost.
*What is missing.* The current tasks favour dynamic teams because a specific specialist is
needed. A fair test needs tasks where a static team with the same total capability exists.
*Next experiment.* Add a "static-plus" configuration containing all specialists from the
start; compare correctness and cost against on-demand creation over 50+ tasks.

## Q2. Can contextual-bandit routing reduce cost without lowering quality?

*Hypothesis.* Given agents with real cost and quality differences, LinUCB learns
context-dependent assignments that a fixed heuristic misses.
*What is missing.* Agents in mock mode differ in few ways and rewards are often near-tied, so
there is little to learn; four delegation tasks cannot separate policies.
*Next experiments.* (a) Run with real models per tier, where cost differs by an order of
magnitude; (b) at least 30 delegation tasks across categories; (c) report cumulative regret
curves against heuristic, epsilon-greedy and Thompson sampling baselines; (d) off-policy
evaluation from logged feedback (propensities must be logged first).

## Q3. Does persistent organisational memory improve repeated-task performance?

*Hypothesis.* Stored leaks, technique outcomes and hyperparameters reduce cost-to-result on
later related tasks.
*What is missing.* The repeat metric compares two attempts within a suite in which memory has
already transferred knowledge between different tasks, so it understates the effect and
ignores the extra cost memory causes.
*Next experiments.* Score cross-task transfer directly (same task with and without a
pre-populated memory); report quality per sandbox run; test negative transfer by populating
memory from a dataset with opposite technique outcomes; compare the hashing embedder with
sentence-transformer embeddings for retrieval precision.

## Q4. Does independent adversarial verification reduce unsupported conclusions?

*Hypothesis.* A reviewer that recomputes evidence catches flaws an evaluator's self-check
does not.
*What is missing.* Planted flaws are the ones the checks were written for. False-positive
rate is measured on a single control task.
*Next experiments.* A held-out flaw set written by someone other than the check author;
flaws introduced by an LLM evaluator rather than by fault injection; a larger set of sound
reports to estimate the false-positive rate; cost-benefit of each of the twelve checks.

## Q5. How does coordination overhead scale with agent count and task complexity?

*Next experiments.* Sweep `max_agents`, `max_parallel_tasks` and plan size; measure messages,
model calls, wall-clock and idle time per task; fit the scaling relation and find the point
where adding agents stops reducing latency.

## Engineering prerequisites for the above

1. Run the benchmark with the Anthropic provider and report cost alongside quality.
2. Grow the suite to 100 tasks, including real public datasets with documented leaks.
3. Log routing propensities and emit calibrated confidence from evaluation skills, which
   enables off-policy evaluation and the calibration statistics already implemented.
4. More seeds, and a stochastic component (bootstrap and search seeds are already varied;
   an LLM provider adds real variance).

## Extension point: learned coordination policies

No reinforcement learning is implemented. The data needed for offline RL is already logged:
state (`workflow_states`, task features), action (routing decisions, refinement choices,
allocations) and reward (`routing_feedback`, workflow outcomes). `app/routing/router.py`
selects a strategy by name, so a learned policy plugs in as another strategy. A credible
project would need thousands of logged workflows, a held-out evaluation set and comparison
against the bandit and heuristic baselines before any claim.
