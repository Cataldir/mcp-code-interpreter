"""Configuration parsing tests."""

from __future__ import annotations

import os

from mcp_code_interpreter.config import SandboxConfig, ServerConfig


def test_sandbox_defaults(monkeypatch) -> None:
    for var in list(os.environ):
        if var.startswith("MCP_CI_"):
            monkeypatch.delenv(var, raising=False)
    cfg = SandboxConfig.from_env()
    assert cfg.timeout_seconds == 30
    assert cfg.cpu_seconds == 20
    assert cfg.memory_bytes == 512 * 1024 * 1024
    assert cfg.enable_kernel is True
    assert cfg.backend_auth_token == ""


def test_sandbox_overrides(monkeypatch) -> None:
    monkeypatch.setenv("MCP_CI_TIMEOUT_SECONDS", "7")
    monkeypatch.setenv("MCP_CI_MEMORY_BYTES", "12345")
    monkeypatch.setenv("MCP_CI_ENABLE_KERNEL", "false")
    monkeypatch.setenv("MCP_CI_BACKEND_AUTH_TOKEN", "abc123")
    cfg = SandboxConfig.from_env()
    assert cfg.timeout_seconds == 7
    assert cfg.memory_bytes == 12345
    assert cfg.enable_kernel is False
    assert cfg.backend_auth_token == "abc123"


def test_server_defaults(monkeypatch) -> None:
    for var in ("MCP_CI_HOST", "MCP_CI_PORT", "MCP_CI_TRANSPORT", "MCP_CI_LOG_LEVEL"):
        monkeypatch.delenv(var, raising=False)
    cfg = ServerConfig.from_env()
    assert cfg.host == "0.0.0.0"
    assert cfg.port == 8000
    assert cfg.transport == "streamable-http"
    assert cfg.log_level == "INFO"
