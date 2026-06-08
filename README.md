# mcp-code-interpreter

A sandboxed Python **code interpreter** exposed as a [Model Context Protocol](https://modelcontextprotocol.io) (MCP) server, designed to run on **Azure Container Apps**.

It gives any MCP client — Claude Desktop, the MCP Inspector, VS Code agents, custom orchestrators — a remote `execute_python` tool that runs untrusted code inside a hardened subprocess sandbox, plus optional stateful Jupyter-kernel sessions for multi-turn analysis.

> **Status:** initial release. Not a managed offering. Review the [security model](#security-model) before exposing it to untrusted callers.

---

## Features

- **Streamable HTTP transport.** Production-grade MCP transport with stateless request handling, suitable for horizontal scaling on Container Apps.
- **Two tool surfaces.**
  - `execute_python` — fire-and-forget execution. Each call spawns a fresh subprocess. No state survives.
  - `create_kernel_session` / `execute_in_session` / `close_kernel_session` — stateful Jupyter kernel pool for incremental, notebook-style workflows. Sessions are reaped after an idle TTL.
- **Defense-in-depth.** POSIX `rlimit` caps on CPU, address space, file size, open files, and core dumps; isolated working directory per call; output truncation; wall-clock timeout enforced from the parent.
- **Health probes.** `/healthz` for ACA liveness/readiness.
- **One-command deploy.** `azd up` provisions a Container Apps environment, a User-Assigned Managed Identity with `AcrPull`, an Azure Container Registry, Log Analytics, and the container app itself.
- **Pluggable CI.** GitHub Actions workflow uses `az acr build` and OIDC federated credentials — no long-lived secrets in the repo.

---

## Quick start

### 1. Run locally

```bash
git clone https://github.com/Cataldir/mcp-code-interpreter.git
cd mcp-code-interpreter
uv venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\Activate.ps1
uv pip install -e ".[dev]"
mcp-code-interpreter
```

The server listens on `http://127.0.0.1:8000`. The MCP endpoint is `http://127.0.0.1:8000/mcp`.

### 2. Connect with the MCP Inspector

```bash
npx @modelcontextprotocol/inspector
```

Pick **Streamable HTTP** transport and point it at `http://127.0.0.1:8000/mcp`.

### 3. Connect from Claude Desktop

`claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "code-interpreter": {
      "url": "http://127.0.0.1:8000/mcp",
      "transport": "streamable-http"
    }
  }
}
```

Restart Claude Desktop. The interpreter shows up as `execute_python` (and the kernel-session tools when enabled).

---

## Tools

### `execute_python`

Stateless one-shot execution. Each call gets a fresh interpreter and working directory.

| Field | Type | Description |
| --- | --- | --- |
| `code` | string | Python source to run. |

Returns `stdout`, `stderr`, `exit_code`, `duration_seconds`, `timed_out`, and a `truncated` flag.

### Kernel-session tools (when `MCP_CI_ENABLE_KERNEL=true`)

| Tool | Purpose |
| --- | --- |
| `create_kernel_session` | Allocate a new Jupyter kernel and return its `session_id`. |
| `execute_in_session(session_id, code)` | Run code in an existing kernel. State (variables, imports, files) persists across calls. |
| `close_kernel_session(session_id)` | Release the kernel and its resources. |

Idle sessions are evicted after `MCP_CI_KERNEL_IDLE_TTL` seconds, and the pool is capped at `MCP_CI_MAX_SESSIONS`.

---

## Configuration

All knobs are environment variables, prefixed `MCP_CI_`. Defaults are conservative.

| Variable | Default | Description |
| --- | --- | --- |
| `MCP_CI_HOST` | `0.0.0.0` | Bind address. |
| `MCP_CI_PORT` | `8000` | Listen port. |
| `MCP_CI_LOG_LEVEL` | `INFO` | Uvicorn log level. |
| `MCP_CI_TIMEOUT_SECONDS` | `30` | Per-call wall-clock cap. |
| `MCP_CI_CPU_SECONDS` | `20` | POSIX `RLIMIT_CPU` for the child. |
| `MCP_CI_MEMORY_BYTES` | `536870912` (512 MiB) | `RLIMIT_AS` for the child. |
| `MCP_CI_FILE_SIZE_BYTES` | `67108864` (64 MiB) | `RLIMIT_FSIZE` for the child. |
| `MCP_CI_NOFILE` | `128` | `RLIMIT_NOFILE` for the child. |
| `MCP_CI_OUTPUT_BYTE_CAP` | `262144` (256 KiB) | Max bytes returned per stream. |
| `MCP_CI_WORKDIR_ROOT` | `/workspace` | Where per-call temp dirs are created. |
| `MCP_CI_ENABLE_KERNEL` | `true` | Register the stateful kernel tools. |
| `MCP_CI_MAX_SESSIONS` | `8` | Concurrent kernel sessions cap. |
| `MCP_CI_KERNEL_IDLE_TTL` | `900` | Idle kernel reap window (seconds). |
| `MCP_CI_BACKEND_AUTH_TOKEN` | _(unset)_ | When set, every HTTP request (except `/healthz`) must carry `X-Backend-Auth: <token>`. The Bicep `deployApim=true` path wires this end-to-end. |

---

## Fronting with Azure APIM (AI Gateway)

The server is designed to run **adaptable to the Azure API Management AI Gateway layer**. Two deployment shapes are supported, both from the same Bicep:

### Mode A — Direct (default)

```bash
azd up
```

Container App is reachable on its public FQDN. No auth, no rate limit. Good for local trials, dev sandboxes, and quick demos.

### Mode B — Behind APIM AI Gateway

```bash
azd env set DEPLOY_APIM true
azd env set APIM_PUBLISHER_EMAIL "you@example.com"
azd env set APIM_PUBLISHER_NAME "Your Org"
azd up
```

(or edit [`infra/main.bicepparam`](infra/main.bicepparam) to set `deployApim = true`.)

What that adds:

- An **APIM service** (Consumption SKU by default; switch to `StandardV2` for production) with a system-assigned managed identity.
- An **MCP Code Interpreter API** with operations for `POST /mcp`, `GET /mcp`, `DELETE /mcp` (the three verbs streamable HTTP uses).
- A policy applied at the API scope:
  - `set-backend-service` forwards to the Container App's HTTPS FQDN.
  - `set-header` injects `X-Backend-Auth` carrying a shared secret known only to APIM and the server.
  - `rate-limit-by-key` (60 calls / 60s by default) keyed on subscription key (or caller IP if no subscription).
  - `quota-by-key` (10 000 calls / 30 days by default).
  - `forward-request buffer-response="false" timeout="600"` so SSE streams from `GET /mcp` flow through without buffering.
- A **product + subscription** so callers get an `Ocp-Apim-Subscription-Key` to authenticate.
- The Container App receives the same shared secret as a **Container Apps secret** and exposes it through `MCP_CI_BACKEND_AUTH_TOKEN`. The ASGI [`BackendAuthMiddleware`](src/mcp_code_interpreter/middleware.py) rejects every request that doesn't carry the matching header (constant-time comparison via `hmac.compare_digest`). `GET /healthz` is the only exception.

After `azd up` the outputs include both endpoints:

```
mcpEndpoint:        https://<aca-fqdn>/mcp              # direct, but now requires X-Backend-Auth
apimMcpEndpoint:    https://<apim>.azure-api.net/mcp/mcp # gateway, requires Ocp-Apim-Subscription-Key
```

Call it like this:

```bash
SUB_KEY=$(az apim subscription show \
  --resource-group "$RG" \
  --service-name "$APIM_NAME" \
  --sid mcp-default \
  --query primaryKey -o tsv)

curl -X POST https://<apim>.azure-api.net/mcp/mcp \
  -H "Ocp-Apim-Subscription-Key: $SUB_KEY" \
  -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{...}}'
```

### Extending the gateway

The policy ships with the rate-limit / quota / backend-auth essentials. Layer in additional **AI Gateway policies** by editing [`infra/modules/mcp-api.bicep`](infra/modules/mcp-api.bicep):

- `validate-jwt` — require Entra ID tokens instead of (or alongside) subscription keys.
- `llm-content-safety` — scan the `code` payload through Azure AI Content Safety before it reaches the sandbox.
- `ip-filter` — restrict access to known caller ranges.
- Diagnostic settings to an Application Insights instance for token-level observability.

The Container App keeps a public ingress in Mode B because Consumption-tier APIM does not have stable outbound IPs. The `X-Backend-Auth` enforcement is the **defence-in-depth** that makes "APIM-only" a real constraint. For stricter isolation, move to `StandardV2` APIM in a VNet, swap the Container App ingress to `internal`, and put both in the same VNet — the same Bicep with two-line changes.

---

## Deploying to Azure Container Apps

### Prerequisites

- An Azure subscription you can deploy to.
- [Azure Developer CLI](https://learn.microsoft.com/azure/developer/azure-developer-cli/) (`azd`) installed.
- Docker (for the local build) **or** rely on `az acr build` from CI.

### Deploy

```bash
az login
azd auth login
azd env new mcp-code-interpreter-dev
azd up
```

`azd up` creates:

- A Log Analytics workspace.
- An Azure Container Registry (Basic SKU, admin disabled, anonymous pull disabled).
- A User-Assigned Managed Identity, granted `AcrPull` on the registry.
- A Container Apps Environment using Log Analytics for logs.
- The Container App itself: external ingress on port `8000`, the managed identity attached, HTTP scale rule, liveness/readiness probes on `/healthz`.

When `azd up` finishes it prints the MCP endpoint, e.g.:

```
mcpEndpoint: https://mcpci-app-abc123.kindforest-12345678.eastus.azurecontainerapps.io/mcp
```

### Wire CI for image updates

`.github/workflows/build-and-deploy.yml` builds the image with `az acr build` and updates the Container App to the new tag.

Set these GitHub repository secrets:

| Secret | Value |
| --- | --- |
| `AZURE_CLIENT_ID` | Federated app registration client ID. |
| `AZURE_TENANT_ID` | Tenant ID. |
| `AZURE_SUBSCRIPTION_ID` | Subscription ID. |
| `AZURE_RESOURCE_GROUP` | The resource group `azd up` created. |
| `AZURE_CONTAINER_REGISTRY` | Registry **name** (not login server). |
| `AZURE_CONTAINER_APP_NAME` | Container App name from the `azd` output. |

And configure the federated credential on the app registration with `repo:Cataldir/mcp-code-interpreter:ref:refs/heads/main`.

---

## Security model

- **Defense in depth, not isolation.** The sandbox uses subprocess isolation plus POSIX `rlimit`. It is **not** equivalent to a microVM (Firecracker, gVisor) or a hardened V8 isolate. Treat it as a hardened-runner for *cooperative* untrusted code, not as a multi-tenant escape boundary.
- **Networking.** The container itself has public egress unless you front it with a VNet-integrated Container Apps environment or attach an egress firewall. If you need to deny egress from executed code specifically, run the server inside a network policy (e.g. `iptables -A OUTPUT -j REJECT` in the container entrypoint before launching the server).
- **Process group.** Children run in their own `setsid()` group so `kill` from the parent reaches the whole tree on timeout.
- **No shell.** Code is written to a file and executed with `python -I -B`. The interpreter runs in isolated mode and ignores user site-packages.
- **No long-lived secrets.** The Container App pulls images using its User-Assigned Managed Identity. CI authenticates with OIDC federation.
- **Gateway enforcement.** Setting `MCP_CI_BACKEND_AUTH_TOKEN` (automatic when `deployApim=true`) makes the ASGI middleware reject every request without a matching `X-Backend-Auth` header, even on the Container App's direct FQDN. The APIM AI Gateway in [Mode B](#mode-b--behind-apim-ai-gateway) layers JWT validation, rate limiting, quotas, and content safety on top.

---

## Architecture

```
client ──► HTTPS ──► Container Apps ingress ──► uvicorn ──► Starlette
                                                              │
                                                              ├── /healthz
                                                              └── /mcp ──► MCP server
                                                                              │
                                                          ┌───────────────────┴───────────────────┐
                                                          │                                       │
                                                  execute_python                          kernel-session tools
                                                          │                                       │
                                                subprocess + rlimits                  AsyncKernelManager pool
```

---

## Development

```bash
uv venv .venv
source .venv/bin/activate
uv pip install -e ".[dev]"
ruff check .
pytest
```

The sandbox tests use POSIX `rlimit` and run end-to-end on Linux/macOS. On Windows the `resource`-dependent assertions skip; everything else still runs.

---

## License

MIT © Ricardo Cataldi
