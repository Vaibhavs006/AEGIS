"""Run the AEGIS demonstration scenario against a running backend and print what happened.

    python scripts/demo.py [--api http://localhost:8000] [--executor mock] [--preset ...]

Uses only the Python standard library.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

OBJECTIVE = (
    "Investigate whether different machine-learning approaches can improve classification "
    "performance on a highly imbalanced dataset. Develop a baseline, generate hypotheses, "
    "optimize suitable models, compare results, check for data leakage and produce a "
    "reproducible technical report."
)


def call(api: str, method: str, path: str, body: dict | None = None) -> dict | list:
    request = urllib.request.Request(
        f"{api}/api/v1{path}",
        data=json.dumps(body).encode() if body is not None else None,
        headers={"content-type": "application/json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        sys.exit(f"{method} {path} failed: {exc.code} {exc.read().decode()[:300]}")
    except urllib.error.URLError as exc:
        sys.exit(f"cannot reach the backend at {api}: {exc.reason}. Start it with `make backend`.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--executor", choices=["docker", "mock"], default=None)
    parser.add_argument("--preset", default="synthetic_imbalanced_leaky")
    args = parser.parse_args()

    health = call(args.api, "GET", "/health")
    print(f"backend: {health['status']}  provider={health['llm_provider']}  sandbox={health['checks']['sandbox']}")
    project = call(args.api, "POST", "/projects", {"name": "Imbalanced classification study (demo)",
                                                   "objective": OBJECTIVE, "dataset_preset": args.preset})
    run = call(args.api, "POST", f"/projects/{project['id']}/runs", {"executor": args.executor} if args.executor else {})
    run_id = run["id"]
    print(f"project {project['id']}\nrun     {run_id}\nUI      http://localhost:5173/workflow?run={run_id}\n")

    cursor, status = 0, run["status"]
    while status not in ("succeeded", "failed", "cancelled"):
        time.sleep(1.5)
        for event in call(args.api, "GET", f"/runs/{run_id}/events/history?after={cursor}")["events"]:
            cursor = event["seq"]
            payload = event["payload"]
            if event["type"] == "task.status" and payload["to"] in ("running", "succeeded", "failed", "retrying"):
                print(f"  task {payload['key']:<34} {payload['to']}")
            elif event["type"] == "agent.message" and payload["type"] in ("agent_spawned", "review_finding", "directive"):
                print(f"  [{payload['type']}] {payload['from']} -> {payload['to']}: {json.dumps(payload['payload'])[:140]}")
            elif event["type"] == "experiment.finished":
                print(f"  experiment {payload['experiment']:<28} {payload['status']} test={payload['test']}")
        status = call(args.api, "GET", f"/runs/{run_id}")["status"]

    final = call(args.api, "GET", f"/runs/{run_id}")
    print(f"\nstatus: {final['status']}  {final.get('error') or ''}")
    print(f"headline: {final['summary'].get('headline')}")
    print(f"review rounds: {final['summary'].get('review_rounds')}  final verdict: {final['summary'].get('final_review_verdict')}")
    print(f"usage: {json.dumps(final['usage'])}")
    for artifact in call(args.api, "GET", f"/runs/{run_id}/artifacts"):
        print(f"  artifact {artifact['name']:<32} {artifact['size_bytes']:>8} bytes  {args.api}{artifact['download_url']}")


if __name__ == "__main__":
    main()
