"""A single local Mi Home adapter shared by local and remote MCP sessions."""

import argparse
import asyncio
import contextvars
import fcntl
import io
import logging
import os
import secrets
import shlex
import signal
import socket
import stat
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import uvicorn
from starlette.responses import JSONResponse, Response

from .broker_gate import BrokerUnavailable, ExclusiveOperationGate
from .logging_utils import configure_logging, suppress_vendor_handlers
from .private_state import (
    DeviceSpecCache,
    connect_using_saved_login,
    open_private_json,
    private_directory_fd,
    save_vendor_state_atomically,
    write_private_bytes_atomically,
)

_LOG = logging.getLogger("mijia_mcp_http.mijia_broker")
_EXPLICIT_REAUTH = contextvars.ContextVar("mijia_explicit_reauth", default=False)


def bounded_requests(original):
    def request(session, method, url, **kwargs):
        if kwargs.get("timeout") is None:
            kwargs["timeout"] = (10, 60)
        return original(session, method, url, **kwargs)

    return request


def has_direct_instances(output: str, uid: int) -> bool:
    for line in output.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) != 3 or parts[0] != str(uid):
            continue
        command = parts[2]
        executable = Path(command.split(None, 1)[0]).name.lower()
        if not executable.startswith("python"):
            continue
        try:
            arguments = shlex.split(command)
        except ValueError:
            if "mcp_server" in command:
                return True
            continue
        if any(
            item.endswith("/mcp_server/mcp_server.py")
            or item in ("mcp_server/mcp_server.py", "mcp_server.mcp_server")
            for item in arguments[1:]
        ):
            return True
    return False


def refuse_active_direct_instances() -> None:
    try:
        result = subprocess.run(
            ["/bin/ps", "-ax", "-o", "uid=", "-o", "pid=", "-o", "command="],
            check=True, capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as error:
        _LOG.error("Direct Mi Home processes could not be checked; the broker was not started.")
        raise BrokerUnavailable("Cannot check for direct Mi Home processes.") from error
    if has_direct_instances(result.stdout, os.getuid()):
        _LOG.error("Direct Mi Home processes must be stopped before the broker starts.")
        raise BrokerUnavailable("A direct Mi Home process is still active.")


@contextmanager
def private_listener(directory: Path):
    directory = Path(directory)
    if not directory.is_absolute():
        raise ValueError("The broker directory must be absolute.")
    directory_fd = private_directory_fd(directory)
    try:
        lock_fd = os.open(
            "broker.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC,
            0o600, dir_fd=directory_fd,
        )
        try:
            info = os.fstat(lock_fd)
            current = os.stat("broker.lock", dir_fd=directory_fd, follow_symlinks=False)
            if (
                not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) & 0o077
                or (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino)
            ):
                raise PermissionError("The broker lock must be a private, owned regular file.")
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise BrokerUnavailable("Another Mi Home broker holds the instance lock.") from error
            try:
                os.stat("broker.sock", dir_fd=directory_fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise BrokerUnavailable("A broker socket already exists; it was not removed.")

            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            identity = None
            try:
                path = directory / "broker.sock"
                listener.bind(str(path))
                endpoint = os.stat("broker.sock", dir_fd=directory_fd, follow_symlinks=False)
                if not stat.S_ISSOCK(endpoint.st_mode) or endpoint.st_uid != os.getuid():
                    raise PermissionError("The new broker endpoint is not an owned socket.")
                identity = endpoint.st_dev, endpoint.st_ino
                os.chmod(path, 0o600)
                listener.listen(32)
                listener.setblocking(False)
                yield listener, path
            finally:
                listener.close()
                if identity is not None:
                    try:
                        endpoint = os.stat("broker.sock", dir_fd=directory_fd, follow_symlinks=False)
                    except FileNotFoundError:
                        pass
                    else:
                        if (endpoint.st_dev, endpoint.st_ino) != identity:
                            raise RuntimeError("The broker socket changed; its replacement was not removed.")
                        os.unlink("broker.sock", dir_fd=directory_fd)
        finally:
            os.close(lock_fd)
    finally:
        os.close(directory_fd)


class BrokerRequestLimiter:
    def __init__(self, app, *, maximum: int):
        if maximum < 1:
            raise ValueError("The broker request limit must be positive.")
        self.app = app
        self.maximum = maximum
        self.active = 0

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if self.active >= self.maximum:
            await JSONResponse(
                {"error": "broker_busy", "detail": "This request was not started."},
                status_code=503, headers={"Cache-Control": "no-store"},
            )(scope, receive, send)
            return
        self.active += 1
        try:
            await self.app(scope, receive, send)
        finally:
            self.active -= 1


class NoServerEventStream:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] in ("GET", "HEAD"):
            await Response(
                "Standalone event streams are not supported.",
                status_code=405, headers={"Allow": "POST, DELETE", "Cache-Control": "no-store"},
            )(scope, receive, send)
            return
        await self.app(scope, receive, send)


class BrokerServer(uvicorn.Server):
    @contextmanager
    def capture_signals(self):
        yield


def install_gate(mcp, gate: ExclusiveOperationGate) -> None:
    @mcp._mcp_server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        reauth = (
            name in ("reconnect_service", "prepare_login")
            and arguments.get("force_reauth") is True
        )
        token = _EXPLICIT_REAUTH.set(reauth)
        try:
            return await gate.run(mcp.call_tool, name, arguments)
        finally:
            _EXPLICIT_REAUTH.reset(token)

    @mcp._mcp_server.read_resource()
    async def read_resource(uri):
        return await gate.run(mcp.read_resource, uri)


def configure_mijia(app: Path, *, service_log_dir: Path | None = None):
    """Load the existing server while preventing implicit login-state replacement."""
    app = Path(app)
    if not app.is_absolute() or not (app / "mcp_server" / "mcp_server.py").is_file():
        raise ValueError("The Mi Home app must be an absolute existing app directory.")
    for name in ("MIJIA_DATA_DIR", "MIJIA_CACHE_DIR", "MIJIA_LOG_DIR"):
        configured = os.environ.get(name)
        path = Path(configured) if configured else None
        if path is None or not path.is_absolute() or ".." in path.parts:
            raise ValueError(f"{name} must name an absolute private directory.")
        directory_fd = private_directory_fd(path)
        os.close(directory_fd)
    sys.path.insert(0, str(app))

    import utils.logger as local_logger

    def setup_safe_logging(log_level="INFO", log_dir=None):
        directory = service_log_dir or (
            Path(log_dir) if log_dir is not None else Path(os.environ["MIJIA_LOG_DIR"])
        )
        return configure_logging(log_dir=directory, level=log_level)

    local_logger.setup_logging = setup_safe_logging
    import adapter.mijia_adapter as adapter_module
    import mijiaAPI.devices as devices
    import requests
    suppress_vendor_handlers()
    import mcp_server.mcp_server as server
    from qrcode import QRCode

    requests.Session.request = bounded_requests(requests.Session.request)

    class Safety:
        auth_state_safe = True

    safety = Safety()
    vendor_api = adapter_module.mijiaAPI
    original_device_info = adapter_module._get_device_info
    cache = DeviceSpecCache()

    class BrokerAPI(vendor_api):
        def __init__(self, path: str, fd: int | None):
            source = f"/dev/fd/{fd}" if fd is not None else str(
                Path(path).with_name(f".new-login-{secrets.token_hex(16)}")
            )
            super().__init__(source)
            self.auth_data_path = Path(path)

        def _save_auth_data(self):
            try:
                save_vendor_state_atomically(self)
            except Exception:
                safety.auth_state_safe = False
                raise

        def login(self, *args, **kwargs):
            login_data = self._get_qr_login_data()
            if login_data.get("refreshed"):
                return self.auth_data
            self._print_qr(login_data["loginUrl"])
            return self._complete_qr_login(login_data)

    class BrokerAdapter(adapter_module.MijiaAdapter):
        def _patch_qr_display(self):
            def display(login_url: str, box_size: int = 10) -> None:
                qr = QRCode(border=1, box_size=box_size)
                qr.add_data(login_url)
                image = io.BytesIO()
                qr.make_image().save(image, format="PNG")
                directory = self._auth_manager.get_file_path().parent
                write_private_bytes_atomically(directory / "qr.png", image.getvalue())
                page = (
                    '<!doctype html><meta charset="utf-8"><title>Mi Home login</title>'
                    '<h1>Mi Home login</h1><p>Scan the QR code in the Mi Home app.</p>'
                    '<img src="qr.png" alt="Mi Home login QR code">'
                )
                write_private_bytes_atomically(directory / "qr.html", page.encode("utf-8"))
                self._last_qr_login_url = login_url
                self._last_qr_generated_at = datetime.now().isoformat()
                self.open_qr_artifacts()

            BrokerAPI._print_qr = staticmethod(display)

        def open_qr_artifacts(self) -> bool:
            login_url = self._last_qr_login_url
            self._last_qr_login_url = None
            try:
                return super().open_qr_artifacts()
            finally:
                self._last_qr_login_url = login_url

        def has_valid_auth_data(self) -> bool:
            if self._auth_data:
                return self._auth_manager.validate(dict(self._auth_data))
            try:
                with open_private_json(self._auth_manager.get_file_path()) as (data, _fd, _directory):
                    data.pop("_metadata", None)
                    return self._auth_manager.validate(data)
            except (OSError, ValueError) as error:
                _LOG.warning("Saved login cannot be read safely: %s", type(error).__name__)
                return False

        async def connect(self) -> bool:
            try:
                if not _EXPLICIT_REAUTH.get():
                    return await connect_using_saved_login(self, BrokerAPI)
                path = self._auth_manager.get_file_path()
                directory = private_directory_fd(path.parent)
                try:
                    try:
                        os.stat(path.name, dir_fd=directory, follow_symlinks=False)
                    except FileNotFoundError:
                        pass
                    else:
                        raise RuntimeError("The existing login was not cleared; no new login was started.")
                finally:
                    os.close(directory)
                api = BrokerAPI(str(path), None)
                auth_data = api.login()
                if not api.available:
                    raise RuntimeError("The new login could not be verified; it was not removed.")
                self._api, self._auth_data, self._connected = api, auth_data, True
                return True
            except Exception as error:
                self._api, self._auth_data, self._connected = None, None, False
                _LOG.error("Mi Home connection failed without automatic login: %s", type(error).__name__)
                return False

    def device_info(spec_type, cache_path=None):
        directory = adapter_module.cache_directory()
        return cache.load(
            spec_type, directory, expected_version=devices.device_info_version,
            fetch=lambda name: original_device_info(name, cache_path=None),
        )

    adapter_module.mijiaAPI = BrokerAPI
    devices.get_device_info = device_info
    server._adapter = BrokerAdapter()
    gate = ExclusiveOperationGate(health_check=lambda: safety.auth_state_safe)
    install_gate(server.mcp, gate)
    server.mcp.settings.stateless_http = True
    server.mcp.settings.max_request_body_size = 1024 * 1024
    return server.mcp, gate


async def serve(mcp, gate: ExclusiveOperationGate, directory: Path) -> None:
    app = BrokerRequestLimiter(NoServerEventStream(mcp.streamable_http_app()), maximum=16)
    webserver = BrokerServer(uvicorn.Config(
        app, log_level="warning", access_log=False, log_config=None, timeout_graceful_shutdown=300,
    ))
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, setattr, webserver, "should_exit", True)
    try:
        with private_listener(directory) as (listener, _path):
            try:
                await webserver.serve(sockets=[listener])
            finally:
                await gate.close()
    finally:
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.remove_signal_handler(sig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local shared Mi Home MCP broker.")
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--socket-dir", type=Path, required=True)
    parser.add_argument("--log-dir", type=Path)
    arguments = parser.parse_args()
    os.umask(0o077)
    configure_logging(log_dir=arguments.log_dir)
    try:
        refuse_active_direct_instances()
        mcp, gate = configure_mijia(arguments.app, service_log_dir=arguments.log_dir)
        asyncio.run(serve(mcp, gate, arguments.socket_dir))
    except Exception as error:
        _LOG.error("Service startup failed: %s", type(error).__name__)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
