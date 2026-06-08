"""Runtime configuration loaded from environment variables.

All values are intentionally conservative defaults so that an
operator who deploys with `azd up` and does nothing else gets a
hardened sandbox out of the box.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class SandboxConfig:
    """Resource limits applied to every code execution."""

    # Wall-clock timeout for a single execution.
    timeout_seconds: int
    # CPU seconds (soft + hard rlimit when available).
    cpu_seconds: int
    # Maximum address space the child process can allocate (bytes).
    memory_bytes: int
    # Maximum file size the child may create (bytes).
    file_size_bytes: int
    # Maximum number of open file descriptors.
    nofile: int
    # Maximum bytes returned per stream (truncated beyond).
    output_byte_cap: int
    # Working directory root for each execution.
    workdir_root: str
    # When true, the stateful Jupyter kernel tool is registered.
    enable_kernel: bool
    # Maximum number of concurrent kernel sessions.
    max_kernel_sessions: int
    # Kernel idle TTL in seconds; sessions older than this are reaped.
    kernel_idle_ttl_seconds: int
    # Shared secret an upstream gateway must inject as X-Backend-Auth.
    # Empty disables backend-auth enforcement (suitable for local dev and
    # for deployments without an APIM/Cloudflare front-end).
    backend_auth_token: str

    @classmethod
    def from_env(cls) -> "SandboxConfig":
        return cls(
            timeout_seconds=_env_int("MCP_CI_TIMEOUT_SECONDS", 30),
            cpu_seconds=_env_int("MCP_CI_CPU_SECONDS", 20),
            memory_bytes=_env_int("MCP_CI_MEMORY_BYTES", 512 * 1024 * 1024),
            file_size_bytes=_env_int(
                "MCP_CI_FILE_SIZE_BYTES", 64 * 1024 * 1024
            ),
            nofile=_env_int("MCP_CI_NOFILE", 128),
            output_byte_cap=_env_int(
                "MCP_CI_OUTPUT_BYTE_CAP", 256 * 1024
            ),
            workdir_root=os.environ.get(
                "MCP_CI_WORKDIR_ROOT", "/workspace"
            ),
            enable_kernel=_env_bool("MCP_CI_ENABLE_KERNEL", True),
            max_kernel_sessions=_env_int("MCP_CI_MAX_SESSIONS", 8),
            kernel_idle_ttl_seconds=_env_int(
                "MCP_CI_KERNEL_IDLE_TTL", 900
            ),
            backend_auth_token=os.environ.get("MCP_CI_BACKEND_AUTH_TOKEN", ""),
        )


@dataclass(frozen=True)
class ServerConfig:
    """Network and transport settings for the MCP server."""

    host: str
    port: int
    transport: str  # "streamable-http" | "stdio"
    log_level: str

    @classmethod
    def from_env(cls) -> "ServerConfig":
        return cls(
            host=os.environ.get("MCP_CI_HOST", "0.0.0.0"),
            port=_env_int("MCP_CI_PORT", 8000),
            transport=os.environ.get(
                "MCP_CI_TRANSPORT", "streamable-http"
            ),
            log_level=os.environ.get("MCP_CI_LOG_LEVEL", "INFO"),
        )
