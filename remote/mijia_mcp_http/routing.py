"""Per-client routing for the Mi Home broker backend."""

import asyncio
import logging
from typing import Any

import jsonschema
import mcp.types as types
from referencing import Registry

from .policy import tools_for

_LOG = logging.getLogger(__name__)


class SessionPrincipalMismatch(RuntimeError):
    pass


def failure(message: str) -> types.CallToolResult:
    return types.CallToolResult(
        isError=True, content=[types.TextContent(type="text", text=message)],
    )


class GatewaySession:
    """Keep backend references within one MCP session."""

    def __init__(
        self, mijia, *, direct_timeout: float = 120, close_grace: float = 3,
    ) -> None:
        self.mijia = mijia
        self.direct_timeout = direct_timeout
        self.close_grace = close_grace
        self.principal: str | None = None
        self.tools: list[types.Tool] = []
        self.routes: dict[str, tuple[str, str]] = {}
        self.validators: dict[str, Any] = {}
        self._active: asyncio.Task | None = None
        self._quarantined = False
        self._closed = False

    async def initialize(self) -> None:
        mijia_tools = (await self.mijia.list_tools()).tools
        self.tools, self.routes = tools_for(mijia_tools)
        for tool in self.tools:
            validator = jsonschema.validators.validator_for(tool.inputSchema)
            validator.check_schema(tool.inputSchema)
            self.validators[tool.name] = validator(tool.inputSchema, registry=Registry())

    def bind(self, principal: str) -> None:
        if not isinstance(principal, str) or not principal:
            raise SessionPrincipalMismatch("An authenticated principal is required.")
        if self.principal is None:
            self.principal = principal
        elif self.principal != principal:
            raise SessionPrincipalMismatch("The MCP session belongs to another principal.")

    def _namespace_available(self) -> str | None:
        if self._closed:
            return "The gateway session is closing; the operation was not started."
        if self._quarantined:
            return "A previous operation has an unknown outcome; reconnect before retrying."
        if self._active is not None and not self._active.done():
            return "Another operation is in progress; this operation was not started."
        return None

    async def _direct(self, backend: str, arguments: dict) -> types.CallToolResult:
        unavailable = self._namespace_available()
        if unavailable:
            return failure(unavailable)
        task = asyncio.create_task(self.mijia.call_tool(backend, arguments))
        self._active = task

        def finished(done: asyncio.Task) -> None:
            if self._active is done:
                self._active = None
            if done.cancelled():
                _LOG.error("Mi Home backend request was interrupted.")
            elif (error := done.exception()) is not None:
                _LOG.error("Mi Home backend request failed: %s", type(error).__name__)

        task.add_done_callback(finished)
        try:
            async with asyncio.timeout(self.direct_timeout):
                return await asyncio.shield(task)
        except asyncio.CancelledError:
            self._quarantined = True
            _LOG.warning("Caller disconnected; the started request is still tracked.")
            raise
        except TimeoutError:
            self._quarantined = True
            _LOG.error("Mi Home request timed out; its outcome is unknown.")
            return failure("The operation may have run; check the actual result before retrying.")
        except Exception as error:
            self._quarantined = True
            _LOG.error("Mi Home request failed with an unknown outcome: %s", type(error).__name__)
            return failure("The backend failed and the operation may have run; check before retrying.")

    async def call(self, principal: str, name: str, arguments: dict[str, Any]) -> types.CallToolResult:
        try:
            self.bind(principal)
        except SessionPrincipalMismatch as error:
            return failure(str(error))
        route = self.routes.get(name)
        if route is None:
            return failure("Unknown or disallowed tool; the operation was not started.")
        try:
            self.validators[name].validate(arguments)
        except jsonschema.ValidationError:
            return failure("Invalid tool arguments; the operation was not started.")
        namespace, backend = route
        if namespace != "mijia":
            return failure("Unknown or disallowed tool; the operation was not started.")
        return await self._direct(backend, arguments)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._active is not None and not self._active.done():
            try:
                async with asyncio.timeout(self.close_grace):
                    await asyncio.shield(self._active)
            except TimeoutError:
                _LOG.error("Backend work is still running; its outcome may be unknown.")