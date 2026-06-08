"""MCP Code Interpreter server.

Exposes three families of tools over the Model Context Protocol
using the streamable HTTP transport so the same binary can be
deployed to Azure Container Apps and reached by any MCP client.

Tool surface
============

Stateless execution (always on):

- ``execute_python(code: str)`` — spawn a fresh, locked-down
  Python interpreter, run ``code``, return stdout/stderr/exit
  code.

Stateful kernel execution (off when ``MCP_CI_ENABLE_KERNEL=false``):

- ``create_kernel_session()`` — start a long-lived IPython kernel
  and return its session ID.
- ``execute_in_session(session_id, code)`` — run ``code`` in that
  kernel so that ``import`` and variable bindings persist between
  calls.
- ``close_kernel_session(session_id)`` — shut the kernel down.

The server also exposes ``GET /healthz`` for ACA readiness probes.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import AsyncIterator
from typing import Annotated

import uvicorn
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, Field
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from .config import SandboxConfig, ServerConfig
from .kernel import KernelSessionManager
from .middleware import BackendAuthMiddleware
from .sandbox import Sandbox


class ExecutionPayload(BaseModel):
    """Structured response for ``execute_python``."""

    stdout: str
    stderr: str
    exit_code: int
    duration_seconds: float
    timed_out: bool
    truncated: bool


class KernelPayload(BaseModel):
    """Structured response for kernel execution calls."""

    stdout: str
    stderr: str
    result_repr: str | None
    status: str
    error_name: str | None
    error_value: str | None
    duration_seconds: float


class SessionInfo(BaseModel):
    """Response for ``create_kernel_session``."""

    session_id: str = Field(
        description=(
            "Opaque identifier to pass to subsequent "
            "``execute_in_session`` and ``close_kernel_session`` calls."
        )
    )


def build_server(
    sandbox_cfg: SandboxConfig | None = None,
) -> tuple[FastMCP, KernelSessionManager | None]:
    """Construct a FastMCP server with all tools registered.

    Returns the server and the kernel manager (if enabled) so the
    enclosing ASGI app can wire its lifespan/shutdown hooks.
    """

    sandbox_cfg = sandbox_cfg or SandboxConfig.from_env()
    server_cfg = ServerConfig.from_env()
    sandbox = Sandbox(sandbox_cfg)
    kernels: KernelSessionManager | None = None

    mcp = FastMCP(
        "mcp-code-interpreter",
        instructions=(
            "Sandboxed Python interpreter exposed over MCP. Use "
            "``execute_python`` for one-shot snippets and the "
            "``*_kernel_session`` tools when you need a persistent REPL "
            "across multiple calls."
        ),
        stateless_http=True,
        json_response=True,
        host=server_cfg.host,
        port=server_cfg.port,
        log_level=server_cfg.log_level,
    )

    @mcp.tool(
        title="Execute Python (stateless)",
        description=(
            "Run a Python snippet in a fresh, sandboxed interpreter. "
            "Each call gets a clean process with CPU/memory/time limits "
            "and no carry-over from prior calls."
        ),
    )
    async def execute_python(
        code: Annotated[
            str,
            Field(
                description="Python source to execute as a complete program.",
                min_length=1,
            ),
        ],
    ) -> ExecutionPayload:
        result = await sandbox.run(code)
        return ExecutionPayload(
            stdout=result.stdout,
            stderr=result.stderr,
            exit_code=result.exit_code,
            duration_seconds=result.duration_seconds,
            timed_out=result.timed_out,
            truncated=result.truncated,
        )

    if sandbox_cfg.enable_kernel:
        kernels = KernelSessionManager(sandbox_cfg)

        @mcp.tool(
            title="Create kernel session",
            description=(
                "Start a long-lived IPython kernel and return its "
                "session ID. Use it when you need variables, imports, "
                "or open file handles to persist across calls."
            ),
        )
        async def create_kernel_session() -> SessionInfo:
            assert kernels is not None
            session_id = await kernels.create()
            return SessionInfo(session_id=session_id)

        @mcp.tool(
            title="Execute in kernel session",
            description=(
                "Execute ``code`` inside the kernel identified by "
                "``session_id``. State persists between calls."
            ),
        )
        async def execute_in_session(
            session_id: Annotated[
                str, Field(description="ID returned by create_kernel_session.")
            ],
            code: Annotated[
                str, Field(description="Python code to execute.", min_length=1)
            ],
        ) -> KernelPayload:
            assert kernels is not None
            result = await kernels.execute(session_id, code)
            return KernelPayload(
                stdout=result.stdout,
                stderr=result.stderr,
                result_repr=result.result_repr,
                status=result.status,
                error_name=result.error_name,
                error_value=result.error_value,
                duration_seconds=result.duration_seconds,
            )

        @mcp.tool(
            title="Close kernel session",
            description="Shut the kernel down and reclaim its resources.",
        )
        async def close_kernel_session(
            session_id: Annotated[
                str, Field(description="ID returned by create_kernel_session.")
            ],
        ) -> dict[str, bool]:
            assert kernels is not None
            closed = await kernels.close(session_id)
            return {"closed": closed}

    return mcp, kernels


def build_asgi_app() -> Starlette:
    """Build the production ASGI app: MCP at ``/mcp``, health at ``/healthz``."""

    mcp, kernels = build_server()
    sandbox_cfg = SandboxConfig.from_env()

    async def healthz(_request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    @contextlib.asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncIterator[None]:
        async with mcp.session_manager.run():
            try:
                yield
            finally:
                if kernels is not None:
                    await kernels.shutdown_all()

    app = Starlette(
        routes=[
            Route("/healthz", healthz, methods=["GET"]),
            Mount("/", app=mcp.streamable_http_app()),
        ],
        lifespan=lifespan,
    )

    # Wrap with backend-auth enforcement when a shared secret is configured.
    # The middleware is a no-op when the token is empty, so local dev and
    # gateway-less deployments keep working unchanged.
    if sandbox_cfg.backend_auth_token:
        return BackendAuthMiddleware(app, sandbox_cfg.backend_auth_token)  # type: ignore[return-value]
    return app


def main() -> None:
    """CLI entry point invoked by the container."""

    server_cfg = ServerConfig.from_env()
    logging.basicConfig(
        level=server_cfg.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    app = build_asgi_app()
    uvicorn.run(
        app,
        host=server_cfg.host,
        port=server_cfg.port,
        log_level=server_cfg.log_level.lower(),
    )


if __name__ == "__main__":  # pragma: no cover
    main()
