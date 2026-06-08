"""Stateless subprocess-based Python sandbox.

Each invocation spawns a fresh Python interpreter in a dedicated
working directory with POSIX resource limits applied. Output is
captured, truncated, and returned to the caller. On Windows the
``resource`` module is unavailable, so the limits degrade to a
hard wall-clock timeout only — the sandbox is intended to run
inside a Linux container.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass

from .config import SandboxConfig

try:
    import resource  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - non-POSIX fallback
    resource = None  # type: ignore[assignment]


@dataclass(frozen=True)
class ExecutionResult:
    """Result of one sandboxed Python execution."""

    stdout: str
    stderr: str
    exit_code: int
    duration_seconds: float
    timed_out: bool
    truncated: bool


def _build_preexec(cfg: SandboxConfig):  # pragma: no cover - POSIX-only
    """Return a closure that applies rlimits in the child process."""

    if resource is None:
        return None

    def _apply_limits() -> None:
        # New session so a kill on the child reaches its descendants.
        os.setsid()
        resource.setrlimit(
            resource.RLIMIT_CPU, (cfg.cpu_seconds, cfg.cpu_seconds)
        )
        resource.setrlimit(
            resource.RLIMIT_AS, (cfg.memory_bytes, cfg.memory_bytes)
        )
        resource.setrlimit(
            resource.RLIMIT_FSIZE,
            (cfg.file_size_bytes, cfg.file_size_bytes),
        )
        resource.setrlimit(
            resource.RLIMIT_NOFILE, (cfg.nofile, cfg.nofile)
        )
        # No core dumps.
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    return _apply_limits


def _truncate(data: bytes, cap: int) -> tuple[str, bool]:
    if len(data) <= cap:
        return data.decode("utf-8", errors="replace"), False
    head = data[:cap]
    return (
        head.decode("utf-8", errors="replace")
        + f"\n... [truncated {len(data) - cap} bytes]",
        True,
    )


class Sandbox:
    """Spawn-and-discard Python sandbox."""

    def __init__(self, cfg: SandboxConfig) -> None:
        self._cfg = cfg
        os.makedirs(cfg.workdir_root, exist_ok=True)

    async def run(self, code: str) -> ExecutionResult:
        """Run ``code`` as a fresh Python program and capture I/O."""

        workdir = tempfile.mkdtemp(prefix="run-", dir=self._cfg.workdir_root)
        script_path = os.path.join(workdir, "main.py")
        with open(script_path, "w", encoding="utf-8") as handle:
            handle.write(code)

        env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": workdir,
            "TMPDIR": workdir,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUNBUFFERED": "1",
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
        }

        preexec = _build_preexec(self._cfg)
        kwargs: dict = {
            "cwd": workdir,
            "env": env,
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
        }
        if preexec is not None:
            kwargs["preexec_fn"] = preexec

        start = time.monotonic()
        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",
                "-B",
                script_path,
                **kwargs,
            )
        except OSError as exc:
            shutil.rmtree(workdir, ignore_errors=True)
            return ExecutionResult(
                stdout="",
                stderr=f"sandbox: failed to spawn interpreter: {exc}",
                exit_code=-1,
                duration_seconds=0.0,
                timed_out=False,
                truncated=False,
            )

        timed_out = False
        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(), timeout=self._cfg.timeout_seconds
            )
        except asyncio.TimeoutError:
            timed_out = True
            stdout_b, stderr_b = b"", b""
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            try:
                stdout_b, stderr_b = await asyncio.wait_for(
                    proc.communicate(), timeout=2.0
                )
            except asyncio.TimeoutError:
                pass
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

        duration = time.monotonic() - start
        stdout, t1 = _truncate(stdout_b, self._cfg.output_byte_cap)
        stderr, t2 = _truncate(stderr_b, self._cfg.output_byte_cap)
        exit_code = proc.returncode if proc.returncode is not None else -1

        return ExecutionResult(
            stdout=stdout,
            stderr=stderr,
            exit_code=exit_code,
            duration_seconds=duration,
            timed_out=timed_out,
            truncated=t1 or t2,
        )
