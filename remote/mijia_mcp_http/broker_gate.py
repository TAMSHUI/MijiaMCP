"""Serialize work against the single in-process Mi Home adapter."""

import asyncio
import logging
from typing import Awaitable, Callable, ParamSpec, TypeVar

import anyio

_LOG = logging.getLogger(__name__)
_P = ParamSpec("_P")
_T = TypeVar("_T")


class BrokerBusy(RuntimeError):
    pass


class BrokerUnavailable(RuntimeError):
    pass


class ExclusiveOperationGate:
    def __init__(self, *, health_check: Callable[[], bool] | None = None) -> None:
        self._active = False
        self._closing = False
        self._quarantined = False
        self._tasks: set[asyncio.Task] = set()
        self._health_check = health_check

    def _check_health(self) -> None:
        if self._health_check is not None:
            try:
                healthy = self._health_check()
            except Exception as error:
                self._quarantined = True
                raise BrokerUnavailable("The shared service health check failed.") from error
            if not healthy:
                self._quarantined = True
        if self._quarantined:
            raise BrokerUnavailable(
                "The shared service state is uncertain and quarantined; "
                "an operation may have executed. Do not retry automatically."
            )

    async def run(self, handler: Callable[_P, Awaitable[_T]], *args: _P.args, **kwargs: _P.kwargs) -> _T:
        await anyio.lowlevel.checkpoint_if_cancelled()
        if self._closing:
            raise BrokerUnavailable("The service is shutting down; this operation was not started.")
        self._check_health()
        if self._active:
            raise BrokerBusy("Another operation is in progress; this operation was not started.")
        self._active = True

        async def execute() -> _T:
            try:
                try:
                    result = await asyncio.to_thread(lambda: asyncio.run(handler(*args, **kwargs)))
                except BaseException as error:
                    try:
                        self._check_health()
                    except BrokerUnavailable as unavailable:
                        raise unavailable from error
                    raise
                self._check_health()
                return result
            finally:
                self._active = False

        try:
            task = asyncio.create_task(execute())
        except BaseException:
            self._active = False
            raise
        self._tasks.add(task)

        def finished(done: asyncio.Task) -> None:
            self._tasks.discard(done)
            if done.cancelled():
                _LOG.error("A started broker operation was interrupted; its outcome may be unknown.")
            elif (error := done.exception()) is not None:
                _LOG.error("A broker operation failed: %s", type(error).__name__)

        task.add_done_callback(finished)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            _LOG.warning("A caller disconnected; the started broker operation is still tracked.")
            raise

    async def close(self) -> None:
        self._closing = True
        if self._tasks:
            await asyncio.shield(asyncio.gather(*self._tasks, return_exceptions=True))
