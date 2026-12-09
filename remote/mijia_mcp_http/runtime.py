"""Local Mi Home broker connection used by the authenticated HTTP server."""

import contextlib
import logging
import os
import stat
from datetime import timedelta
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from .routing import GatewaySession

_LOG = logging.getLogger(__name__)


def validate_broker_socket(path: Path) -> None:
    if not path.is_absolute():
        raise ValueError("The Mi Home broker socket path must be absolute.")
    directory = path.parent.lstat()
    endpoint = path.lstat()
    if (
        not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.getuid()
        or stat.S_IMODE(directory.st_mode) & 0o077
        or not stat.S_ISSOCK(endpoint.st_mode) or endpoint.st_uid != os.getuid()
        or stat.S_IMODE(endpoint.st_mode) & 0o077
    ):
        raise PermissionError("The Mi Home broker socket and directory must be private and owned.")


@contextlib.asynccontextmanager
async def backend_session(*, mijia_socket: Path, direct_timeout: float = 120):
    validate_broker_socket(mijia_socket)
    state: GatewaySession | None = None

    async with contextlib.AsyncExitStack() as stack:
        transport = httpx.AsyncHTTPTransport(uds=str(mijia_socket))
        http_client = await stack.enter_async_context(httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(connect=5, read=150, write=15, pool=5),
            trust_env=False,
        ))
        read, write, _get_session_id = await stack.enter_async_context(
            streamable_http_client("http://localhost:8000/mcp", http_client=http_client),
        )
        mijia = await stack.enter_async_context(ClientSession(
            read, write, read_timeout_seconds=timedelta(seconds=150),
        ))
        await mijia.initialize()
        state = GatewaySession(mijia, direct_timeout=direct_timeout)
        await state.initialize()
        try:
            yield state
        finally:
            await state.close()