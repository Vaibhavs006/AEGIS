"""Integration and end-to-end tests through the HTTP API."""

from __future__ import annotations

import io
import json
import zipfile

from fastapi.testclient import TestClient

from app.experiments.datasets import generate_frame
from tests.conftest import OBJECTIVE, wait_for

FAST = {"budget": {"max_hypotheses": 2, "optuna_trials": 2, "replication_splits": 3}}


def new_project(client: TestClient, **extra) -> dict:
    body = {"name": "API project", "objective": OBJECTIVE, **extra}
    response = client.post("/api/v1/projects", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_health_and_system(client: TestClient) -> None:
    health = client.get("/api/v1/health").json()
    assert health["status"] == "ok" and health["checks"]["database"] == "ok"
    system = client.get("/api/v1/system").json()
    assert system["llm_provider"] == "mock" and system["sandbox"]["policy"]["network"] == "none"
    assert "anthropic_api_key" not in json.dumps(system).lower().replace("anthropic_key_configured", "")
    assert {t["name"] for t in system["tools"]} >= {"sandbox_run", "web_search"}


def test_project_validation_and_pagination(client: TestClient) -> None:
    bad = client.post("/api/v1/projects", json={"name": "x", "objective": "too short"})
    assert bad.status_code == 422 and bad.json()["error"] == "validation_error"
    missing = client.post(
        "/api/v1/projects",
        json={"name": "abc", "objective": OBJECTIVE, "dataset_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert missing.status_code == 422
    created = [new_project(client, name=f"paged {i}") for i in range(3)]
    page = client.get("/api/v1/projects", params={"limit": 2, "offset": 0}).json()
    assert len(page["items"]) == 2 and page["total"] >= 3 and page["items"][0]["id"] == created[-1]["id"]
    assert client.get("/api/v1/projects", params={"limit": 0}).status_code == 422
    assert client.get(f"/api/v1/projects/{created[0]['id']}").json()["name"] == "paged 0"
    not_found = client.get("/api/v1/runs/00000000-0000-0000-0000-000000000000")
    assert not_found.status_code == 404 and not_found.json()["error"] == "http_error"


def test_end_to_end_research_run(client: TestClient) -> None:
    """Create a project, start a workflow, watch it, inspect the experiment, review and report."""
    project = new_project(client, dataset_preset="synthetic_imbalanced_leaky")
    started = client.post(f"/api/v1/projects/{project['id']}/runs", json=FAST)
    assert started.status_code == 202
    run_id = started.json()["id"]
    run = wait_for(client, run_id, {"succeeded", "failed", "cancelled"})
    assert run["status"] == "succeeded", run["error"]
    assert run["summary"]["headline"] and run["usage"]["agent_executions"] > 10

    graph = client.get(f"/api/v1/runs/{run_id}/tasks").json()
    keys = {t["key"] for t in graph["tasks"]}
    assert {"charter", "plan", "research", "exp_baseline", "evaluation", "review", "report"} <= keys
    assert all(e["source"] in keys and e["target"] in keys for e in graph["edges"]) and graph["checkpoints"] > 5
    evaluation = next(t for t in graph["tasks"] if t["key"] == "evaluation")
    assert evaluation["assigned_agent"] and evaluation["routing"]["strategy"] and evaluation["evaluation"]["passed"]

    agents = client.get(f"/api/v1/runs/{run_id}/agents").json()
    names = {a["name"] for a in agents["agents"]}
    assert len(names) >= 8 and any(a["is_dynamic"] and a["spawn_reason"] for a in agents["agents"])
    root = next(a for a in agents["agents"] if a["parent_id"] is None)
    assert root["name"] == "commander" and all(a["parent_id"] == root["id"] for a in agents["agents"] if a is not root)
    assert {m["type"] for m in agents["messages"]} >= {"task_assignment", "result_handoff"}

    history = client.get(f"/api/v1/runs/{run_id}/events/history").json()["events"]
    types = {e["type"] for e in history}
    assert {"task.status", "agent.message", "experiment.finished", "workflow.status", "graph.updated"} <= types
    assert [e["seq"] for e in history] == sorted(e["seq"] for e in history)
    with client.stream("GET", f"/api/v1/runs/{run_id}/events", params={"after": history[-3]["seq"]}) as stream:
        body = "".join(stream.iter_text())
    assert body.count("\nevent: ") >= 2 and "event: end" in body and history[0]["id"] not in body

    lab = client.get(f"/api/v1/runs/{run_id}/experiments").json()
    assert lab["dataset"]["kind"] == "synthetic" and lab["budget"]["used"] > 0
    baseline = next(e for e in lab["experiments"] if e["kind"] == "baseline")
    run0 = baseline["runs"][0]
    assert run0["simulated"] is True and run0["verified_metrics"]["max_abs_discrepancy"] < 1e-9
    assert "post_outcome_flag" in run0["config"]["excluded_features"]  # the planted leak was excluded
    code = next(a for a in run0["artifacts"] if a["kind"] == "code")
    assert "LogisticRegression" in client.get(code["download_url"].replace("/download", "/content")).json()["text"]

    evidence = client.get(f"/api/v1/runs/{run_id}/evidence").json()
    assert evidence["sources"] and all(s["url"] is None and s["citation"] for s in evidence["sources"])
    assert all(h["validation_strategy"] and h["evidence"] for h in evidence["hypotheses"])
    refs = {s["ref"] for s in evidence["sources"]}
    assert all(c["source_ref"] in refs for c in evidence["claims"] if c["kind"] == "retrieved_fact")

    artifacts = client.get(f"/api/v1/runs/{run_id}/artifacts").json()
    by_kind = {a["kind"]: a for a in artifacts}
    assert {"report", "package", "chart", "evaluation"} <= set(by_kind)
    report = client.get(by_kind["report"]["download_url"].replace("/download", "/content")).json()["text"]
    assert "## Adversarial review" in report and "Synthetic data" in report and "post_outcome_flag" in report
    package = client.get(by_kind["package"]["download_url"])
    names = zipfile.ZipFile(io.BytesIO(package.content)).namelist()
    assert "README.md" in names and "sandbox/Dockerfile" in names and any(n.endswith("experiment.py") for n in names)
    assert len(client.get(f"/api/v1/runs/{run_id}/artifacts", params={"include_runs": True}).json()) > len(artifacts)

    overview = client.get("/api/v1/overview").json()
    assert overview["workflows"]["succeeded"] >= 1 and overview["experiments"]["simulated_runs"] > 0
    assert client.get("/api/v1/memory", params={"query": "leaking feature"}).json()["items"]
    assert client.get("/api/v1/routing").json()["policy"]["version"] >= 1
    reliability = client.get("/api/v1/agents/reliability").json()
    assert all(r["calibration"]["available"] is False for r in reliability)  # no labelled confidence yet
    assert client.get(f"/api/v1/runs/{run_id}/audit").json()
    assert client.post(f"/api/v1/runs/{run_id}/cancel").status_code == 409


def test_pause_resume_and_cancel_through_the_api(client: TestClient) -> None:
    project = new_project(client)
    run_id = client.post(f"/api/v1/projects/{project['id']}/runs", json=FAST).json()["id"]
    assert client.post(f"/api/v1/runs/{run_id}/resume").status_code == 409
    paused = client.post(f"/api/v1/runs/{run_id}/pause")
    if paused.status_code == 200:  # the run may already have moved past "running"
        state = wait_for(client, run_id, {"paused", "succeeded"})
        if state["status"] == "paused":
            assert client.post(f"/api/v1/runs/{run_id}/resume").status_code == 200
    assert wait_for(client, run_id, {"succeeded"})["status"] == "succeeded"

    second = client.post(f"/api/v1/projects/{project['id']}/runs", json=FAST).json()["id"]
    client.post(f"/api/v1/runs/{second}/cancel")
    final = wait_for(client, second, {"cancelled", "succeeded"})
    if final["status"] == "cancelled":
        tasks = client.get(f"/api/v1/runs/{second}/tasks").json()["tasks"]
        assert not [t for t in tasks if t["status"] in ("queued", "running", "retrying")]


def test_dataset_upload_and_artifact_path_safety(client: TestClient) -> None:
    csv = generate_frame("synthetic_imbalanced", seed=21, n_rows=700).to_csv(index=False).encode()
    ok = client.post(
        "/api/v1/datasets/upload", files={"file": ("mine.csv", csv, "text/csv")}, data={"target": "target"}
    )
    assert ok.status_code == 201 and ok.json()["kind"] == "uploaded"
    bad = client.post("/api/v1/datasets/upload", files={"file": ("mine.csv", csv, "text/csv")}, data={"target": "nope"})
    assert bad.status_code == 422
    project = new_project(client, dataset_id=ok.json()["id"])
    assert project["dataset_id"] == ok.json()["id"]

    import pytest
    from fastapi import HTTPException

    from app.api.v1.catalog import _safe_path

    with pytest.raises(HTTPException):
        _safe_path("/etc/passwd")


def test_rate_limiter_blocks_excess_requests() -> None:
    from fastapi import FastAPI

    from app.security.ratelimit import RateLimitMiddleware

    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, per_minute=3)

    @app.get("/ping")
    def ping() -> dict[str, bool]:
        return {"ok": True}

    with TestClient(app) as limited:
        codes = [limited.get("/ping").status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_benchmark_catalogue(client: TestClient) -> None:
    data = client.get("/api/v1/benchmarks").json()
    assert data["suite"]["task_count"] >= 30 and all(n > 0 for n in data["suite"]["categories"].values())
    assert [c["name"] for c in data["configurations"]] == [
        "single_agent",
        "fixed_team",
        "dynamic_team",
        "adaptive_aegis",
    ]
    assert len(data["ablations"]) == 5 and data["limitations"]
    assert client.post("/api/v1/benchmarks/runs", json={"configurations": ["nope"]}).status_code == 422
