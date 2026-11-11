"""Benchmark command line: `python -m app.benchmarks.cli --seeds 0 1 2`."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from sqlalchemy import select


def main(argv: list[str] | None = None) -> int:
    from app.benchmarks import configs, harness, report, service
    from app.benchmarks.tasks import CATEGORIES, SUITE_NAME, SUITE_VERSION, describe, load_tasks
    from app.config import REPO_ROOT, get_settings

    parser = argparse.ArgumentParser(description="Run the AEGIS benchmark suite.")
    parser.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2])
    parser.add_argument("--configurations", nargs="+", default=list(configs.ALL), choices=list(configs.ALL))
    parser.add_argument("--categories", nargs="+", default=None, choices=CATEGORIES)
    parser.add_argument("--workers", type=int, default=max(1, min(4, (os.cpu_count() or 2) // 2)))
    parser.add_argument(
        "--output-dir", default=None, help="where to write the report (default: benchmark-suite/reports)"
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    main_url, main_data = settings.database_url, settings.data_dir
    tasks = load_tasks()
    print(f"{len(tasks)} tasks x {len(args.configurations)} configurations x {len(args.seeds)} seeds, "
          f"{args.workers} workers", flush=True)  # fmt: skip
    batch_id, results, env = harness.run_batch(
        args.seeds, args.configurations, args.categories, args.workers, main_data / "benchmarks"
    )

    # Store results in the application database so the API and UI can show them.
    os.environ["AEGIS_DATABASE_URL"] = main_url
    os.environ["AEGIS_DATA_DIR"] = str(main_data)
    get_settings.cache_clear()
    from app.database import models as m
    from app.database.base import create_all, reset_engine, session_scope

    reset_engine(main_url)
    if main_url.startswith("sqlite"):
        create_all()
    with session_scope() as session:
        suite = session.scalar(
            select(m.BenchmarkSuite).where(
                m.BenchmarkSuite.name == SUITE_NAME, m.BenchmarkSuite.version == SUITE_VERSION
            )
        )
        if suite is None:
            suite = m.BenchmarkSuite(name=SUITE_NAME, version=SUITE_VERSION)
            session.add(suite)
        suite.description = "Reproducible tasks with planted ground truth."
        suite.task_count = len(tasks)
        suite.tasks = [describe(t) for t in tasks]
        session.flush()
        rows = []
        for result in results:
            row = m.BenchmarkRun(
                suite_id=suite.id, batch_id=batch_id, configuration=result["configuration"], flags=result["flags"],
                seed=result["seed"], metrics=result["metrics"], per_task=result["per_task"],
                environment={**env, "warmup": result["warmup"], "wall_seconds": result["wall_seconds"],
                             "categories": args.categories},
            )  # fmt: skip
            session.add(row)
            rows.append(row)
        session.flush()
        summary = report.summarise_batch(batch_id, rows)
    out_dir = Path(args.output_dir) if args.output_dir else REPO_ROOT / "benchmark-suite" / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    text = report.markdown(summary, [describe(t) for t in tasks], service.LIMITATIONS)
    (out_dir / f"{batch_id}.md").write_text(text)
    (out_dir / f"{batch_id}.json").write_text(json.dumps({"summary": summary, "runs": results}, indent=1, default=str))
    (out_dir / "LATEST.md").write_text(text)
    print(f"report: {out_dir / f'{batch_id}.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
