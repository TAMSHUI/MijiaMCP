# MijiaMCP

Canonical repository for the Mi Home MCP server formerly kept under
`PersonalHub-MCP/mijia/`.

The Access-protected remote mount `/mijia/mcp` and the shared Unix-socket broker
live in [`PersonalHub-MCP`](https://github.com/TAMSHUI/PersonalHub-MCP)
(`gateway/mcp_gateway/mijia_broker.py`). This repository is the Mi Home FastMCP
application source of truth (MIT-derived upstream lineage preserved in `LICENSE`).

GitHub: https://github.com/TAMSHUI/MijiaMCP

See `README.md` for local STDIO usage. Do not run multiple direct mijia processes
alongside the shared broker.

Sibling Microsoft 365 MCP source: [`M365MCP`](https://github.com/TAMSHUI/M365MCP).
