"""Application settings. Every value can be overridden with an AEGIS_* environment variable."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Limits(BaseSettings):
    """Hard bounds on autonomous behaviour. None of these can be raised by an agent."""

    model_config = SettingsConfigDict(env_prefix="AEGIS_LIMIT_", extra="ignore")

    max_agents: int = Field(12, description="Agent instances per workflow, core team included.")
    max_delegation_depth: int = Field(2, description="Commander is depth 0.")
    max_task_retries: int = 2
    max_tasks: int = Field(60, description="Tasks per workflow, dynamic ones included.")
    max_refinement_rounds: int = 2
    max_parallel_tasks: int = 2
    max_runtime_s: int = Field(1800, description="Wall clock per workflow.")
    max_tokens: int = Field(400_000, description="LLM tokens per workflow.")
    max_experiment_runs: int = Field(60, description="Sandbox executions per workflow.")
    task_timeout_s: int = 600


class SandboxPolicy(BaseSettings):
    """Execution policy for generated experiment code."""

    model_config = SettingsConfigDict(env_prefix="AEGIS_SANDBOX_", extra="ignore")

    image: str = "aegis-sandbox:0.1"
    cpus: float = 1.0
    memory_mb: int = 1024
    pids_limit: int = 128
    timeout_s: int = 180
    network: Literal["none"] = Field("none", description="Network is always disabled.")
    tmpfs_mb: int = 64
    max_log_bytes: int = 200_000


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AEGIS_", env_file=(REPO_ROOT / ".env"), extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    database_url: str = f"sqlite:///{REPO_ROOT / 'data' / 'aegis.db'}"
    redis_url: str = "redis://localhost:6379/0"
    data_dir: Path = REPO_ROOT / "data"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # inline: workflows run on a background thread of the API process.
    # celery: workflows are queued to a Celery worker through Redis.
    execution_mode: Literal["inline", "celery"] = "inline"
    # docker: real sandbox. mock: simulated results, flagged as such, for tests only.
    executor: Literal["docker", "mock"] = "docker"

    llm_provider: Literal["mock", "anthropic"] = "mock"
    anthropic_api_key: str | None = None
    model_planning: str = "claude-opus-5-5"
    model_research: str = "claude-sonnet-5-5"
    model_specialist: str = "claude-haiku-5-5"
    model_evaluation: str = "claude-sonnet-5-5"
    model_review: str = "claude-opus-5-5"

    embedding_provider: Literal["hashing", "sentence-transformers"] = "hashing"
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dim: int = 384

    research_provider: Literal["local_kb"] = "local_kb"
    rate_limit_per_minute: int = 240
    otel_enabled: bool = False
    log_json: bool = False

    limits: Limits = Field(default_factory=Limits)
    sandbox: SandboxPolicy = Field(default_factory=SandboxPolicy)

    @property
    def artifacts_dir(self) -> Path:
        return self.data_dir / "artifacts"

    @property
    def datasets_dir(self) -> Path:
        return self.data_dir / "datasets"

    @property
    def workspaces_dir(self) -> Path:
        return self.data_dir / "workspaces"

    def model_for(self, tier: str) -> str:
        return {
            "planning": self.model_planning,
            "research": self.model_research,
            "specialist": self.model_specialist,
            "evaluation": self.model_evaluation,
            "review": self.model_review,
        }.get(tier, self.model_specialist)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    for path in (settings.artifacts_dir, settings.datasets_dir, settings.workspaces_dir):
        path.mkdir(parents=True, exist_ok=True)
    return settings
