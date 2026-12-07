"""Start the loopback-only Mi Home HTTP MCP server after reading private configuration."""

import argparse
import asyncio
import contextlib
import logging
import os
from pathlib import Path

import httpx
import uvicorn

from .access import CloudflareAccessVerifier
from .config import MijiaHttpConfig
from .gateway import create_gateway
from .logging_utils import configure_logging
from .runtime import backend_session, validate_broker_socket

_LOG = logging.getLogger("mijia_mcp_http.startup")


def preflight(config: MijiaHttpConfig) -> None:
    validate_broker_socket(config.mijia_socket)


async def run(config: MijiaHttpConfig) -> None:
    preflight(config)
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(10, connect=5), follow_redirects=False, trust_env=False,
    ) as client:
        verifier = CloudflareAccessVerifier(
            issuer=config.issuer, audience=config.audience, email=config.email, client=client,
            leeway=config.jwt_leeway,
        )

        @contextlib.asynccontextmanager
        async def make_session():
            async with backend_session(mijia_socket=config.mijia_socket) as state:
                yield state

        app = create_gateway(
            verifier, make_session,
            allowed_hosts=(config.public_host, f"127.0.0.1:{config.port}"),
            allowed_origins=("https://claude.ai",),
            max_sessions=config.max_sessions,
            session_idle=config.session_idle,
            session_lifetime=config.session_lifetime,
        )
        server = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=config.port, workers=1, access_log=False,
            log_config=None, log_level="warning", limit_concurrency=24,
            timeout_keep_alive=5, timeout_graceful_shutdown=300,
        ))
        await server.serve()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the authenticated Mi Home HTTP MCP server.")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--log-dir", type=Path)
    arguments = parser.parse_args()
    os.umask(0o077)
    configure_logging(log_dir=arguments.log_dir)
    try:
        config = MijiaHttpConfig.load(arguments.config)
        asyncio.run(run(config))
    except Exception as error:
        _LOG.error("Service startup failed: %s", type(error).__name__)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()