# Deploy standalone remote Mi Home HTTP MCP

This repository ships a two-process layout under `remote/` that does not depend on
PersonalHub-MCP gateway aggregation.

## Processes

1. **Broker singleton** — owns the in-process Mi Home adapter and a private Unix socket:

   ```bash
   python -m mijia_mcp_http.mijia_broker \
     --app /path/to/mijia/app \
     --socket-dir /path/to/mijia/run
   ```

   `--app` must be the MijiaMCP install root (contains `mcp_server/`). The broker
   enforces an exclusive lock, refuses parallel direct `mcp_server` processes, and
   serializes mutating work through `ExclusiveOperationGate`.

2. **Public HTTP MCP** — loopback-only Streamable HTTP with Cloudflare Access JWT:

   ```bash
   python -m mijia_mcp_http --config /path/to/mijia-mcp.json
   ```

   Listens on `127.0.0.1:3001/mcp` by default (see config). Proxies tool calls to the
   broker over the Unix socket. Remote tool names are prefixed with `mijia_`; login and
   admin tools are not exposed remotely.

## Configuration

Copy `deploy/mijia-mcp.example.json`, set Access `issuer`, `audience`, and `email`,
and point `mijia_socket` at `broker.sock` in `--socket-dir`. Restrict the file to
mode `0600`.

## Cloudflare Tunnel

Create a dedicated Access application for the public hostname (for example
`mijia-mcp.matrixfly.org`) and route it to `http://127.0.0.1:3001`. Clients should use:

`https://mijia-mcp.matrixfly.org/mcp`

Auth fails closed: **401** without a valid JWT, **503** when JWKS cannot be fetched.

## macOS launchd

Install plists from `deploy/`:

- `local.personal.mijia-broker` — broker; `--app` → Services `.../mijia/app`
- `local.personal.mijia-mcp` — HTTP on port 3001

Adjust paths in the plists to match your Services layout (`.../mijia/http` for the
`remote/` venv and `PYTHONPATH`).

**Stop order:** unload or stop **HTTP first**, then the **broker**, so in-flight MCP
sessions finish before the adapter shuts down.

## Local stdio clients

Continue using `python -m mijia_mcp_http.mijia_stdio_bridge /path/to/broker.sock`
against the same broker socket; do not start a second broker.

## Python environment

From `remote/`:

```bash
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m unittest discover -s tests -p 'test_*.py'
```