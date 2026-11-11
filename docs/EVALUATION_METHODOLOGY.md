# Evaluation methodology

This document covers how AEGIS evaluates the experiments it runs. How AEGIS itself is
evaluated is in BENCHMARKS.md.

## Experimental protocol

* **Split.** Stratified 60/20/20 train/validation/test. The partition depends only on
  `split_seed`, so every experiment sharing it is trained and scored on identical rows; each
  run records a SHA-256 of its test indices and the reviewer checks they match.
* **Preprocessing.** Median imputation and scaling for numeric columns, most-frequent
  imputation and one-hot encoding for categorical ones, fitted on the training partition only.
* **Resampling** (random over- or undersampling) is applied to the training partition only.
* **Selection.** Model and threshold selection use the validation partition. The test
  partition is used for reporting. Hyperparameter search optimises validation score.
* **Baseline.** Unweighted logistic regression on the same features and partition.
* **Leaking features** flagged by the audit are excluded from every experiment.

## Metrics

PR-AUC (average precision) is the primary metric for imbalanced problems; ROC-AUC, F1,
precision, recall, balanced accuracy, MCC and Brier score are recorded for train, validation
and test. Every run writes its validation and test predictions, and
`app/evaluation/verification.py` recomputes all metrics from them. A discrepancy above 1e-6
fails the evaluation task.

## Comparing a candidate with the baseline

| Design | Method | Interval |
|---|---|---|
| Single partition | Paired, class-stratified bootstrap over shared test rows | Percentile interval of the metric difference |
| Repeated partitions (after review) | Corrected resampled t-test (Nadeau and Bengio, 2003): variance scaled by `1/k + n_test/n_train` | t-interval with `k-1` degrees of freedom |

A claim of improvement is **supported** only when the interval lies above zero. When the
Statistical Analysis Specialist evaluates, the level is Bonferroni-adjusted for the number of
comparisons. Once replication exists, a comparison that was not replicated is reported as
provisional and never as supported.

Success criteria from the charter are evaluated on the selected model: the required gain must
be reached *and* supported.

### Caveats that apply to every report

* A single-partition interval reflects test-set sampling only.
* With few replication splits and Bonferroni correction the corrected t-test has little
  power; real effects can remain "inconclusive". Five splits is the default.
* Validation scores of tuned models are optimistic; the report prints test scores separately.
* Test partitions of rare-event data contain few positives (43 in the demonstration dataset);
  the report states the count.

## Leakage audit

`app/evaluation/leakage.py` works on the stored dataset.

| Check | Depth | Flags |
|---|---|---|
| Target copy | quick | Column identical to the target |
| Single-feature ROC-AUC | quick | ≥ 0.95 critical, ≥ 0.90 major |
| Name hint | quick | Names suggesting post-outcome information (minor) |
| Non-linear single feature | deep | Cross-validated depth-3 tree on one feature with ROC-AUC ≥ 0.95 |
| Duplicate rows | deep | More than 0.5% exact duplicates |
| Pure category | deep | A category value that is almost always positive |
| Identifier-like | deep | Unique per row |

Critical features are excluded from modelling. The reviewer always runs the deep audit itself.
These are screening heuristics: a 0.95 threshold can exclude a legitimately strong feature and
cannot detect leakage that needs domain knowledge (for example temporal leakage).

## Hyperparameter optimisation

Optuna runs outside the sandbox and each trial is one sandbox execution. TPE (three random
start-up trials) and random search get the same number of trials and the same seed, and both
best-so-far curves are stored and shown. With the default handful of trials the two are not
expected to differ, and the report says so. TPE can be warm-started from the best
configuration of the same model family stored in procedural memory.

## Reproducibility

Each run stores its generated script, configuration, seeds, dataset checksum, interpreter and
library versions, sandbox policy, logs, metrics and predictions. The reviewer re-executes the
selected configuration and requires identical metrics. Exact reproduction holds for the same
image on the same architecture; across architectures or library versions small numeric
differences are possible.

## Routing reward

```
reward = clip(0.3*success + 0.5*quality - 0.1*min(latency/timeout, 1) - 0.1*min(work/60, 1), 0, 1)
work   = sandbox seconds + 600 * model cost in USD
```

`quality` is the task's acceptance score: audit coverage for data-quality tasks, validation
gain for optimisation (0.5 for no gain, 1.0 at +0.05), share of successful runs for
replication, 1.0 for a schema-valid accepted output otherwise. It is multiplied by 0.2 when
the reviewer finds a leak the audit missed and by 0.5 when the reviewer cannot support a
claim. Agent self-reported confidence is never an input. Rewards are recorded at
finalisation, each update creates a new policy version, and LinUCB is used for a task category
only after four verified outcomes exist for it; before that the heuristic router decides.

## Reliability and calibration

`GET /api/v1/agents/reliability` reports, per agent definition: completion rate, validation
error rate, reviewer rejection rate, mean quality and reward, latency, and cost. Brier score
and expected calibration error are computed from pairs of stated confidence and ground-truth
correctness, and only when at least 30 such pairs exist. No current skill emits a confidence,
so calibration is reported as unavailable. The functions are implemented and tested; wiring
confidence-bearing outputs into them is future work.

## Synthetic data

Demonstration datasets come from `sklearn.datasets.make_classification` with documented
parameters and optional planted leaks. Reports, the UI and the evaluation limitations label
them as synthetic, and the reviewer fails a report that omits the label.
