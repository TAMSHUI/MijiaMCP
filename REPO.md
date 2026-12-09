# MijiaMCP

Canonical repository for the Mi Home MCP server formerly kept under
`PersonalHub-MCP/mijia/`.

This repository is the Mi Home application **and** the standalone remote HTTP MCP
(`remote/mijia_mcp_http/`): Cloudflare Access JWT, Streamable HTTP on loopback, and
the shared Unix-socket broker. It does not require PersonalHub-MCP gateway aggregation.
See [REMOTE.md](REMOTE.md) and [docs/deploy-remote.md](docs/deploy-remote.md).

GitHub: https://github.com/TAMSHUI/MijiaMCP

See `README.md` for local STDIO usage. Do not run multiple direct mijia processes
alongside the shared broker.

Sibling Microsoft 365 MCP source: [`M365MCP`](https://github.com/TAMSHUI/M365MCP).
