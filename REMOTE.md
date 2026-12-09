# Remote HTTP MCP (standalone)

| Item | Value |
|---|---|
| Client URL | `https://mcp.matrixfly.org/MijiaMCP` |
| Local bind | `127.0.0.1:3001/MijiaMCP` |
| Auth | Cloudflare Access JWT (`Cf-Access-Jwt-Assertion`) |
| Tool prefix | `mijia_` (whitelist in `remote/mijia_mcp_http/policy.py`) |

Package: `remote/` (`mijia-mcp-http`). Full steps: [docs/deploy-remote.md](docs/deploy-remote.md).

Do not run a second broker while the singleton is active.
