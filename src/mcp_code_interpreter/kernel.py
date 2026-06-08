"""Stateful Jupyter kernel sessions.

Backed by ``jupyter_client``. Each session owns a long-lived
IPython kernel reachable via a session ID, enabling notebook-style
multi-turn execution where variables persist between calls.

The kernel itself inherits the container's OS-level isolation
(non-root user, read-only rootfs, no egress, rlimits applied by
the container runtime). It does *not* enforce per-call rlimits,
since the kernel is a long-running process — operators must size
the container resources accordingly.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from .config import SandboxConfig

try:
    from jupyter_client.manager import AsyncKernelManager
except ImportError:  # pragma: no cover - optional dependency
    AsyncKernelManager = None  # type: ignore[assignment]


@dataclass
class KernelExecutionResult:
    """Outcome of a single kernel ``execute`` request."""

    stdout: str
    stderr: str
    result_repr: str | None
    status: str  # "ok" | "error" | "timeout"
    error_name: str | None
    error_value: str | None
    duration_seconds: float


@dataclass
class _Session:
    session_id: str
    manager: Any
    client: Any
    last_used: float = field(default_factory=time.monotonic)


class KernelSessionManager:
    """Owns a pool of long-lived IPython kernels."""

    def __init__(self, cfg: SandboxConfig) -> None:
        if AsyncKernelManager is None:
            raise RuntimeError(
                "jupyter_client is not installed; install the 'kernel' extra"
            )
        self._cfg = cfg
        self._sessions: dict[str, _Session] = {}
        self._lock = asyncio.Lock()

    async def create(self) -> str:
        """Start a new kernel and return its session ID."""

        async with self._lock:
            await self._evict_idle_locked()
            if len(self._sessions) >= self._cfg.max_kernel_sessions:
                raise RuntimeError(
                    "kernel session limit reached; close an existing "
                    "session before opening a new one"
                )
            session_id = uuid.uuid4().hex
            manager = AsyncKernelManager(kernel_name="python3")
            await manager.start_kernel(cwd=self._cfg.workdir_root)
            client = manager.client()
            client.start_channels()
            await client.wait_for_ready(timeout=30)
            self._sessions[session_id] = _Session(
                session_id=session_id, manager=manager, client=client
            )
            return session_id

    async def close(self, session_id: str) -> bool:
        """Shut down ``session_id`` if it exists. Idempotent."""

        async with self._lock:
            sess = self._sessions.pop(session_id, None)
        if sess is None:
            return False
        await _shutdown(sess)
        return True

    async def execute(
        self, session_id: str, code: str
    ) -> KernelExecutionResult:
        """Execute ``code`` in the named kernel and aggregate I/O."""

        async with self._lock:
            sess = self._sessions.get(session_id)
            if sess is None:
                raise KeyError(f"unknown session: {session_id}")
            sess.last_used = time.monotonic()
            client = sess.client

        start = time.monotonic()
        msg_id = client.execute(code, store_history=True)

        stdout_parts: list[str] = []
        stderr_parts: list[str] = []
        result_repr: str | None = None
        status = "ok"
        error_name: str | None = None
        error_value: str | None = None
        deadline = start + self._cfg.timeout_seconds

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                status = "timeout"
                break
            try:
                msg = await client.get_iopub_msg(timeout=min(remaining, 1.0))
            except Exception:  # noqa: BLE001 - jupyter raises bare Empty
                continue
            if msg.get("parent_header", {}).get("msg_id") != msg_id:
                continue
            mtype = msg.get("msg_type")
            content = msg.get("content", {})
            if mtype == "stream":
                if content.get("name") == "stderr":
                    stderr_parts.append(content.get("text", ""))
                else:
                    stdout_parts.append(content.get("text", ""))
            elif mtype in ("execute_result", "display_data"):
                data = content.get("data", {})
                result_repr = (
                    data.get("text/plain") or data.get("text/markdown")
                )
            elif mtype == "error":
                status = "error"
                error_name = content.get("ename")
                error_value = content.get("evalue")
                stderr_parts.extend(content.get("traceback", []))
            elif mtype == "status":
                if content.get("execution_state") == "idle":
                    break

        if status == "timeout":
            # Interrupt the kernel so the next call has a clean slate.
            await sess.manager.interrupt_kernel()

        return KernelExecutionResult(
            stdout=_join(stdout_parts, self._cfg.output_byte_cap),
            stderr=_join(stderr_parts, self._cfg.output_byte_cap),
            result_repr=result_repr,
            status=status,
            error_name=error_name,
            error_value=error_value,
            duration_seconds=time.monotonic() - start,
        )

    async def shutdown_all(self) -> None:
        """Best-effort shutdown of every active kernel."""

        async with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for sess in sessions:
            await _shutdown(sess)

    async def _evict_idle_locked(self) -> None:
        ttl = self._cfg.kernel_idle_ttl_seconds
        if ttl <= 0:
            return
        now = time.monotonic()
        expired = [
            sess
            for sess in self._sessions.values()
            if now - sess.last_used > ttl
        ]
        for sess in expired:
            self._sessions.pop(sess.session_id, None)
            await _shutdown(sess)


def _join(parts: list[str], cap: int) -> str:
    text = "".join(parts)
    if len(text.encode("utf-8", errors="replace")) <= cap:
        return text
    encoded = text.encode("utf-8", errors="replace")
    head = encoded[:cap].decode("utf-8", errors="replace")
    return head + f"\n... [truncated {len(encoded) - cap} bytes]"


async def _shutdown(sess: _Session) -> None:
    try:
        sess.client.stop_channels()
    except Exception:  # noqa: BLE001
        pass
    try:
        await sess.manager.shutdown_kernel(now=True)
    except Exception:  # noqa: BLE001
        pass
