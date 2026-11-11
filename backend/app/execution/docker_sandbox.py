"""Docker sandbox for generated experiment code.

Isolation applied to every run: no network, read-only root filesystem, read-only code and
dataset mounts, one writable output directory, unprivileged user, all capabilities dropped,
no privilege escalation, and CPU, memory, process and wall-clock limits. The container
receives no host environment variables and no credentials.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
import uuid

import structlog

from app.config import SandboxPolicy, get_settings
from app.execution.base import ExecutionRequest, ExecutionResult, Executor, SandboxUnavailable

log = structlog.get_logger(__name__)
_HOST_ENV_ALLOWLIST = ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG")


class DockerSandbox(Executor):
    name = "docker"
    simulated = False

    def __init__(self, policy: SandboxPolicy | None = None) -> None:
        self.policy = policy or get_settings().sandbox
        self._env = {k: os.environ[k] for k in _HOST_ENV_ALLOWLIST if k in os.environ}

    def available(self) -> tuple[bool, str]:
        if shutil.which("docker") is None:
            return False, "docker CLI not found"
        try:
            probe = subprocess.run(
                ["docker", "images", "--quiet", self.policy.image],
                capture_output=True,
                text=True,
                timeout=20,
                env=self._env,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            return False, f"docker daemon unreachable: {exc}"
        if probe.returncode != 0:
            return False, f"docker daemon not reachable: {probe.stderr.strip()[:200]}"
        if not probe.stdout.strip():
            return False, f"sandbox image '{self.policy.image}' not found; run `make sandbox`"
        return True, probe.stdout.strip()

    def command(self, request: ExecutionRequest, name: str) -> list[str]:
        policy = self.policy
        code_dir = request.output_dir.parent / "code"
        return [
            "docker", "run", "--rm", "--name", name,
            "--network", policy.network,
            "--cpus", str(policy.cpus),
            "--memory", f"{policy.memory_mb}m",
            "--memory-swap", f"{policy.memory_mb}m",
            "--pids-limit", str(policy.pids_limit),
            "--read-only",
            "--tmpfs", f"/tmp:rw,noexec,nosuid,size={policy.tmpfs_mb}m",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--user", "65534:65534",
            "--env", "HOME=/tmp",
            "--volume", f"{code_dir}:/code:ro",
            "--volume", f"{request.dataset_path}:/data/dataset.csv:ro",
            "--volume", f"{request.output_dir}:/out:rw",
            "--workdir", "/out",
            policy.image,
            "/code/experiment.py",
        ]  # fmt: skip

    def run(self, request: ExecutionRequest) -> ExecutionResult:
        ok, reason = self.available()
        if not ok:
            raise SandboxUnavailable(reason)
        code_dir = request.output_dir.parent / "code"
        code_dir.mkdir(parents=True, exist_ok=True)
        request.output_dir.mkdir(parents=True, exist_ok=True)
        request.output_dir.chmod(0o777)  # the container user is not the host user
        (code_dir / "experiment.py").write_text(request.code)
        name = f"aegis-{uuid.uuid4().hex[:12]}"
        timeout = request.timeout_s or self.policy.timeout_s
        started = time.perf_counter()
        timed_out = False
        try:
            proc = subprocess.run(
                self.command(request, name),
                capture_output=True,
                text=True,
                timeout=timeout,
                env=self._env,
                check=False,
            )
            exit_code, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            subprocess.run(["docker", "kill", name], capture_output=True, env=self._env, check=False)
            exit_code = 124
            stdout = (exc.stdout or b"").decode(errors="replace") if exc.stdout else ""
            stderr = f"timed out after {timeout}s"
            log.warning("sandbox.timeout", container=name, timeout_s=timeout)
        limit = self.policy.max_log_bytes
        return ExecutionResult(
            exit_code=exit_code,
            stdout=stdout[-limit:],
            stderr=stderr[-limit:],
            duration_s=time.perf_counter() - started,
            timed_out=timed_out,
            executor=self.name,
            simulated=False,
            policy=self.policy.model_dump(),
        )
