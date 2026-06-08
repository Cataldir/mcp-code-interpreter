"""Smoke tests for the subprocess sandbox.

These run on Linux/macOS only; the Windows fallback skips rlimit
enforcement, so a few assertions are relaxed accordingly.
"""

from __future__ import annotations

import sys

import pytest

from mcp_code_interpreter.config import SandboxConfig
from mcp_code_interpreter.sandbox import Sandbox


@pytest.fixture()
def cfg(tmp_path) -> SandboxConfig:
    return SandboxConfig(
        timeout_seconds=5,
        cpu_seconds=3,
        memory_bytes=256 * 1024 * 1024,
        file_size_bytes=4 * 1024 * 1024,
        nofile=64,
        output_byte_cap=8 * 1024,
        workdir_root=str(tmp_path),
        enable_kernel=False,
        max_kernel_sessions=1,
        kernel_idle_ttl_seconds=60,
    )


async def test_runs_simple_code(cfg: SandboxConfig) -> None:
    result = await Sandbox(cfg).run("print('hello')")
    assert result.exit_code == 0
    assert result.stdout.strip() == "hello"
    assert result.stderr == ""
    assert result.timed_out is False


async def test_captures_stderr(cfg: SandboxConfig) -> None:
    result = await Sandbox(cfg).run(
        "import sys; sys.stderr.write('boom'); sys.exit(2)"
    )
    assert result.exit_code == 2
    assert "boom" in result.stderr


async def test_timeout_kills_runaway(cfg: SandboxConfig) -> None:
    code = "while True:\n    pass\n"
    result = await Sandbox(cfg).run(code)
    assert result.timed_out is True
    assert result.exit_code != 0


@pytest.mark.skipif(sys.platform == "win32", reason="rlimits POSIX-only")
async def test_memory_rlimit_enforced(cfg: SandboxConfig) -> None:
    # Try to allocate ~512 MiB, twice the configured cap, then sleep.
    code = (
        "import time\n"
        "buf = bytearray(512 * 1024 * 1024)\n"
        "time.sleep(0.1)\n"
        "print(len(buf))\n"
    )
    result = await Sandbox(cfg).run(code)
    assert result.exit_code != 0


async def test_output_truncation(cfg: SandboxConfig) -> None:
    code = "print('x' * (20 * 1024))"  # 20 KiB, cap is 8 KiB
    result = await Sandbox(cfg).run(code)
    assert result.exit_code == 0
    assert result.truncated is True
    assert "[truncated" in result.stdout


async def test_workdir_isolation(cfg: SandboxConfig, tmp_path) -> None:
    # Ensure each call gets a clean cwd: write a marker, then a second
    # call should not see it.
    write_code = "open('marker.txt', 'w').write('x')"
    list_code = "import os; print(sorted(os.listdir('.')))"
    await Sandbox(cfg).run(write_code)
    result = await Sandbox(cfg).run(list_code)
    assert result.exit_code == 0
    assert "marker.txt" not in result.stdout
    assert "main.py" in result.stdout
