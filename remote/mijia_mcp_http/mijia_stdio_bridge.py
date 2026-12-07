"""Forward local MCP stdio clients to the private Mi Home broker."""

import argparse
import asyncio
import logging
import math
from pathlib import Path

import anyio
import httpx
import mcp.types as types
from mcp import ClientSession, McpError
from mcp.client.streamable_http import streamable_http_client
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from .logging_utils import configure_logging
from .runtime import validate_broker_socket

_LOG = logging.getLogger("mijia_mcp_http.mijia_stdio_bridge")


def make_bridge(upstream: ClientSession, initialized: types.InitializeResult, timeout: float) -> Server:
    capabilities = initialized.capabilities
    if (
        capabilities.logging is not None or capabilities.completions is not None
        or capabilities.tasks is not None or capabilities.experimental or capabilities.model_extra
        or (capabilities.tools is not None and capabilities.tools.listChanged)
        or (
            capabilities.resources is not None
            and (capabilities.resources.subscribe or capabilities.resources.listChanged)
        )
        or (capabilities.prompts is not None and capabilities.prompts.listChanged)
    ):
        raise RuntimeError("The bridge cannot safely forward the broker's advertised capabilities.")
    implementation = initialized.serverInfo
    bridge = Server(
        implementation.name, version=implementation.version, instructions=initialized.instructions,
        website_url=implementation.websiteUrl, icons=implementation.icons,
    )
    mappings = {}
    if capabilities.tools is not None:
        mappings.update({
            types.ListToolsRequest: types.ListToolsResult,
            types.CallToolRequest: types.CallToolResult,
        })
    if capabilities.resources is not None:
        mappings.update({
            types.ListResourcesRequest: types.ListResourcesResult,
            types.ListResourceTemplatesRequest: types.ListResourceTemplatesResult,
            types.ReadResourceRequest: types.ReadResourceResult,
        })
    if capabilities.prompts is not None:
        mappings.update({
            types.ListPromptsRequest: types.ListPromptsResult,
            types.GetPromptRequest: types.GetPromptResult,
        })

    send_lock = asyncio.Lock()
    uncertain = False

    def handler_for(result_type):
        async def handler(request):
            nonlocal uncertain
            if uncertain:
                raise McpError(types.ErrorData(
                    code=0, message="A previous request has an unknown outcome; reconnect and check its result.",
                ))
            if isinstance(request, (types.CallToolRequest, types.ReadResourceRequest)) and send_lock.locked():
                raise McpError(types.ErrorData(
                    code=0, message="Another request is in progress; this operation was not started.",
                ))
            async with send_lock:
                if uncertain:
                    raise McpError(types.ErrorData(
                        code=0,
                        message="A previous request has an unknown outcome; reconnect and check its result.",
                    ))
                body = request.model_dump(
                    by_alias=True, mode="json", exclude_none=True, exclude={"jsonrpc", "id"},
                )
                forwarded = type(request).model_validate(body)
                try:
                    async with asyncio.timeout(timeout):
                        result = await upstream.send_request(types.ClientRequest(forwarded), result_type)
                except McpError as error:
                    if error.error.code != types.CONNECTION_CLOSED:
                        raise
                    uncertain = True
                    raise McpError(types.ErrorData(
                        code=types.CONNECTION_CLOSED,
                        message="The broker disconnected; a request may have run. Check before retrying.",
                    )) from error
                except (anyio.BrokenResourceError, anyio.ClosedResourceError, anyio.EndOfStream) as error:
                    uncertain = True
                    raise McpError(types.ErrorData(
                        code=types.CONNECTION_CLOSED,
                        message="The broker disconnected; a request may have run. Check before retrying.",
                    )) from error
                except (asyncio.CancelledError, TimeoutError) as error:
                    uncertain = True
                    _LOG.warning("A bridge request was interrupted; its outcome may be unknown.")
                    if isinstance(error, TimeoutError):
                        raise McpError(types.ErrorData(
                            code=408, message="The request may have run. Check its result before retrying.",
                        )) from error
                    raise
            return types.ServerResult(result)

        return handler

    for request_type, result_type in mappings.items():
        bridge.request_handlers[request_type] = handler_for(result_type)
    return bridge


async def run(path: Path, timeout: float) -> None:
    validate_broker_socket(path)
    transport = httpx.AsyncHTTPTransport(uds=str(path))
    async with httpx.AsyncClient(
        transport=transport,
        timeout=httpx.Timeout(connect=5, read=timeout + 10, write=15, pool=5),
        trust_env=False,
    ) as http_client:
        async with streamable_http_client(
            "http://localhost:8000/mcp", http_client=http_client,
        ) as (read, write, _get_session_id):
            async with ClientSession(read, write) as upstream:
                initialized = await upstream.initialize()
                bridge = make_bridge(upstream, initialized, timeout)
                async with stdio_server() as (stdin, stdout):
                    await bridge.run(stdin, stdout, bridge.create_initialization_options())


def main() -> None:
    parser = argparse.ArgumentParser(description="Connect a local MCP client to the Mi Home broker.")
    parser.add_argument("socket", type=Path)
    parser.add_argument("--timeout", type=float, default=120)
    arguments = parser.parse_args()
    if not math.isfinite(arguments.timeout) or not 0 < arguments.timeout <= 300:
        parser.error("--timeout must be between 0 and 300 seconds.")
    configure_logging()
    try:
        asyncio.run(run(arguments.socket, arguments.timeout))
    except Exception as error:
        _LOG.error("Service startup failed: %s", type(error).__name__)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
